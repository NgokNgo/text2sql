"""Chay 2 baseline (B0 direct + B1 CoT) cho Spider test tren GPU Kaggle.

Helper doc lap, chi dung thu vien chuan (co the import torch de phat hien GPU).
Neu co >= 2 GPU: B0 chay tren cuda:0 va B1 chay tren cuda:1 song song.
Neu co 1 GPU: chay tuan tu B0 roi B1 tren cuda:0.
Sau khi chay xong: in summary ngan gon va zip thu muc output de tai ve.

Vi du:
  python kaggle/run_baselines.py --work-dir /kaggle/working/text2sql \
      --output-root /kaggle/working/experiments_outputs --run-tag t4
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

DEFAULT_WORK_DIR = "/kaggle/working/text2sql"
DEFAULT_OUTPUT_ROOT = "/kaggle/working/experiments_outputs"
DATASET_NAME = "spider_test"
DTYPE = "float16"
LOG_EVERY = 10

ARTIFACT_NAMES = {
    "predictions.jsonl",
    "summary.json",
    "run.log",
    "run_meta.json",
    "resolved_config.yaml",
}
ALLOWED_SUFFIXES = {".jsonl", ".json", ".log", ".yaml", ".yml", ".txt", ".md"}


@dataclass(frozen=True)
class RunSpec:
    label: str
    experiment: str
    config: str
    device: str
    batch_size: int


def _slug(value: str) -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value).strip())
    return text.strip("._-") or "item"


def build_run_command(
    *,
    python_executable: str,
    work_dir: Path,
    output_root: Path,
    experiment: str,
    config: str,
    dataset: str = DATASET_NAME,
    run_tag: str,
    device: str,
    dtype: str = DTYPE,
    batch_size: int,
    limit: int | None = None,
    model_source: str | None = None,
    force: bool = False,
    log_every: int = LOG_EVERY,
) -> list[str]:
    """Tao argv cho `python -m experiments.cli run` (khong dung shell)."""
    cmd = [
        str(python_executable),
        "-m",
        "experiments.cli",
        "run",
        "--config",
        str(config),
        "--dataset",
        str(dataset),
        "--run-tag",
        str(run_tag),
        "--device",
        str(device),
        "--dtype",
        str(dtype),
        "--output-root",
        str(output_root),
        "--set",
        f"runtime.batch_size={int(batch_size)}",
        "--set",
        f"runtime.log_every={int(log_every)}",
    ]
    if limit is not None:
        cmd.extend(["--limit", str(int(limit))])
    if model_source:
        cmd.extend(["--set", f"model.path={model_source}"])
    if force:
        cmd.append("--force")
    return cmd


def detect_gpus() -> tuple[list[str], str]:
    """Tra ve (danh sach ten GPU, nguon phat hien). Uu tien torch, fallback nvidia-smi."""
    try:
        import torch  # type: ignore

        if torch.cuda.is_available():
            count = int(torch.cuda.device_count())
            if count > 0:
                names: list[str] = []
                for index in range(count):
                    try:
                        names.append(str(torch.cuda.get_device_name(index)))
                    except Exception:
                        names.append(f"cuda:{index}")
                return names, "torch"
    except Exception:
        pass

    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if result.returncode == 0:
            names = [line.strip() for line in result.stdout.splitlines() if line.strip()]
            if names:
                return names, "nvidia-smi"
    except Exception:
        pass
    return [], "none"


def _child_env(work_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(work_dir) + ((os.pathsep + existing) if existing else "")
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    return env


def _start_process(cmd: list[str], work_dir: Path, env: dict[str, str]) -> subprocess.Popen:
    return subprocess.Popen(
        cmd,
        cwd=str(work_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )


def _stream_output(proc: subprocess.Popen, label: str, lock: threading.Lock | None = None) -> None:
    """Doc stdout/stderr (da gop) theo tung dong, them prefix [B0]/[B1], flush ngay."""
    prefix = f"[{label}] "
    assert proc.stdout is not None

    def emit(text: str) -> None:
        if lock is None:
            print(text, flush=True)
        else:
            with lock:
                print(text, flush=True)

    try:
        for line in iter(proc.stdout.readline, ""):
            emit(prefix + line.rstrip("\r\n"))
    finally:
        try:
            proc.stdout.close()
        except Exception:
            pass


def _run_parallel(items: list[tuple[RunSpec, list[str]]], work_dir: Path, env: dict[str, str]) -> dict[str, int]:
    lock = threading.Lock()
    processes: dict[str, subprocess.Popen] = {}
    threads: dict[str, threading.Thread] = {}

    for spec, cmd in items:
        print(f"[launch] {spec.label} ({spec.experiment}) tren {spec.device}: {' '.join(cmd)}", flush=True)
        proc = _start_process(cmd, work_dir, env)
        processes[spec.label] = proc
        thread = threading.Thread(
            target=_stream_output,
            args=(proc, spec.label, lock),
            name=f"reader-{spec.label}",
            daemon=True,
        )
        thread.start()
        threads[spec.label] = thread

    codes: dict[str, int] = {}
    for label, proc in processes.items():
        codes[label] = proc.wait()
    for label, thread in threads.items():
        thread.join()
    for label, code in codes.items():
        print(f"[done] {label} exit code = {code}", flush=True)
    return codes


def _run_sequential(items: list[tuple[RunSpec, list[str]]], work_dir: Path, env: dict[str, str]) -> dict[str, int]:
    codes: dict[str, int] = {}
    for spec, cmd in items:
        print(f"[launch] {spec.label} ({spec.experiment}) tren {spec.device}: {' '.join(cmd)}", flush=True)
        proc = _start_process(cmd, work_dir, env)
        _stream_output(proc, spec.label)
        codes[spec.label] = proc.wait()
        print(f"[done] {spec.label} exit code = {codes[spec.label]}", flush=True)
    return codes


def find_summary(output_root: Path, experiment: str, run_tag: str) -> tuple[Path, dict] | None:
    """Tim summary.json moi nhat cua experiment + run_tag trong output_root."""
    if not output_root.is_dir():
        return None
    experiment_slug = _slug(experiment)
    tag_slug = _slug(run_tag)
    candidates: list[tuple[float, Path, dict]] = []
    for path in output_root.rglob("summary.json"):
        if path.parent.name != tag_slug:
            continue
        try:
            rel_parts = path.relative_to(output_root).parts
        except ValueError:
            continue
        if len(rel_parts) < 5 or rel_parts[0] != experiment_slug:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(data, dict) or data.get("experiment") != experiment:
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0.0
        candidates.append((mtime, path, data))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    _mtime, path, data = candidates[-1]
    return path, data


def _mean_of(stats: object) -> float | None:
    if not isinstance(stats, dict) or not stats.get("count"):
        return None
    value = stats.get("mean")
    return float(value) if isinstance(value, (int, float)) else None


def print_summary(label: str, experiment: str, output_root: Path, run_tag: str) -> None:
    found = find_summary(output_root, experiment, run_tag)
    if not found:
        print(
            f"[summary] {label} {experiment}: chua co summary.json cho run-tag '{run_tag}'.",
            flush=True,
        )
        return
    path, data = found
    parse_ok = data.get("parse_ok_rate_percent")
    truncated = data.get("truncated_rate_percent")
    latency_mean = _mean_of(data.get("latency_ms"))
    output_tokens_mean = _mean_of(data.get("output_tokens"))
    prompt_tokens_mean = _mean_of(data.get("prompt_tokens"))
    print(
        f"[summary] {label} {experiment}: completed={data.get('completed')}/{data.get('total_examples')} "
        f"| errors={data.get('errors')} "
        f"| parse_ok={parse_ok if parse_ok is not None else 'n/a'}% "
        f"| truncated={truncated if truncated is not None else 'n/a'}% "
        f"| latency_ms_mean={latency_mean if latency_mean is not None else 'n/a'} "
        f"| output_tokens_mean={output_tokens_mean if output_tokens_mean is not None else 'n/a'} "
        f"| prompt_tokens_mean={prompt_tokens_mean if prompt_tokens_mean is not None else 'n/a'}",
        flush=True,
    )
    print(f"[summary] file: {path}", flush=True)


def zip_outputs(output_root: Path, zip_path: Path) -> Path:
    """Zip cac artifact nho (jsonl/json/log/yaml) trong output_root vao zip_path."""
    output_root = Path(output_root).resolve()
    zip_path = Path(zip_path).resolve()
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    temp = zip_path.with_name(zip_path.name + ".tmp")
    if temp.exists():
        temp.unlink()

    count = 0
    skipped = 0
    raw_bytes = 0
    with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        if output_root.is_dir():
            for path in sorted(output_root.rglob("*")):
                if not path.is_file():
                    continue
                if path.resolve() in (zip_path, temp):
                    continue
                if path.name not in ARTIFACT_NAMES and path.suffix.lower() not in ALLOWED_SUFFIXES:
                    skipped += 1
                    continue
                arcname = path.relative_to(output_root).as_posix()
                archive.write(path, arcname)
                count += 1
                raw_bytes += path.stat().st_size
    os.replace(temp, zip_path)
    zip_size = zip_path.stat().st_size
    skip_note = f", bo qua {skipped} file khac" if skipped else ""
    print(
        f"[zip] {zip_path} ({zip_size / 1e6:.2f} MB, {count} file, raw {raw_bytes / 1e6:.2f} MB{skip_note})",
        flush=True,
    )
    return zip_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Chay B0 direct + B1 CoT tren GPU (song song neu co >=2 GPU).",
    )
    parser.add_argument("--work-dir", default=DEFAULT_WORK_DIR, help="Thu muc repo text2sql (cwd cho subprocess).")
    parser.add_argument("--output-root", default=DEFAULT_OUTPUT_ROOT, help="Thu muc goc chua output cua experiments.")
    parser.add_argument("--run-tag", default="t4", help="run_tag truyen vao experiments.cli.")
    parser.add_argument(
        "--model-source",
        default=None,
        help="Thu muc model local (absolute) hoac HF repo id; neu co se truyen --set model.path=...",
    )
    parser.add_argument("--limit", type=int, default=None, help="Gioi han so cau hoi (smoke test).")
    parser.add_argument("--batch-b0", type=int, default=4, help="runtime.batch_size cho B0.")
    parser.add_argument("--batch-b1", type=int, default=4, help="runtime.batch_size cho B1.")
    parser.add_argument(
        "--zip-path",
        default=None,
        help="Duong dan file zip output (mac dinh: <parent output-root>/text2sql_<run-tag>_outputs.zip).",
    )
    parser.add_argument("--force", action="store_true", help="Ghi de output cu (truyen --force cho experiments.cli).")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        work_dir = Path(args.work_dir).expanduser().resolve()
        output_root = Path(args.output_root).expanduser().resolve()
    except OSError as exc:
        print(f"[error] Duong dan khong hop le: {exc}", file=sys.stderr)
        return 1
    run_tag = str(args.run_tag).strip()
    if not run_tag:
        print("[error] --run-tag khong duoc rong.", file=sys.stderr)
        return 1
    zip_path = (
        Path(args.zip_path).expanduser().resolve()
        if args.zip_path
        else output_root.parent / f"text2sql_{_slug(run_tag)}_outputs.zip"
    )
    if int(args.batch_b0) <= 0 or int(args.batch_b1) <= 0:
        print("[error] --batch-b0 va --batch-b1 phai > 0.", file=sys.stderr)
        return 1
    if args.limit is not None and int(args.limit) <= 0:
        print("[error] --limit phai > 0.", file=sys.stderr)
        return 1
    model_source = str(args.model_source).strip() if args.model_source else None
    if model_source is None or model_source == "":
        model_source = None

    if not work_dir.is_dir() or not (work_dir / "experiments" / "cli.py").is_file():
        print(
            f"[error] Khong tim thay repo experiments trong --work-dir={work_dir} "
            "(can co experiments/cli.py).",
            file=sys.stderr,
        )
        return 1

    gpus, gpu_source = detect_gpus()
    print(f"[info] Work dir  : {work_dir}", flush=True)
    print(f"[info] Output root: {output_root}", flush=True)
    print(f"[info] Run tag   : {run_tag}", flush=True)
    print(f"[info] Zip path  : {zip_path}", flush=True)
    print(f"[info] Model     : {model_source or '(theo config experiment)'}", flush=True)
    if not gpus:
        print(
            "[error] Khong phat hien GPU CUDA nao. Tren Kaggle: Settings -> Accelerator -> GPU T4 x2, "
            "sau do chay lai notebook/cell.",
            file=sys.stderr,
        )
        return 1
    print(f"[info] GPU ({len(gpus)}, phat hien boi {gpu_source}):", flush=True)
    for index, name in enumerate(gpus):
        print(f"  - cuda:{index}: {name}", flush=True)

    parallel = len(gpus) >= 2
    device_b0 = "cuda:0"
    device_b1 = "cuda:1" if parallel else "cuda:0"
    specs = [
        RunSpec(label="B0", experiment="b0_direct", config="exp_b0_direct", device=device_b0, batch_size=int(args.batch_b0)),
        RunSpec(label="B1", experiment="b1_cot", config="exp_b1_cot", device=device_b1, batch_size=int(args.batch_b1)),
    ]

    items: list[tuple[RunSpec, list[str]]] = []
    for spec in specs:
        cmd = build_run_command(
            python_executable=sys.executable,
            work_dir=work_dir,
            output_root=output_root,
            experiment=spec.experiment,
            config=spec.config,
            dataset=DATASET_NAME,
            run_tag=run_tag,
            device=spec.device,
            dtype=DTYPE,
            batch_size=spec.batch_size,
            limit=args.limit,
            model_source=model_source,
            force=bool(args.force),
        )
        items.append((spec, cmd))

    env = _child_env(work_dir)
    started = time.time()
    if parallel:
        print("[info] Chay song song B0 (cuda:0) + B1 (cuda:1).", flush=True)
        codes = _run_parallel(items, work_dir, env)
    else:
        print("[info] Chi co 1 GPU: chay tuan tu B0 roi B1 tren cuda:0.", flush=True)
        codes = _run_sequential(items, work_dir, env)
    elapsed = time.time() - started
    print(f"[info] Tong thoi gian chay: {elapsed:.1f}s", flush=True)

    for spec in specs:
        print_summary(spec.label, spec.experiment, output_root, run_tag)

    if output_root.is_dir():
        zip_outputs(output_root, zip_path)
    else:
        print(f"[warn] Chua co thu muc output {output_root}; van tao zip rong.", flush=True)
        zip_outputs(output_root, zip_path)

    failed = [label for label, code in codes.items() if code != 0]
    if failed:
        print(f"[error] Run that bai: {', '.join(failed)} (exit code khac 0).", file=sys.stderr)
        return 1
    print(f"[done] Ca B0 va B1 thanh cong. Zip: {zip_path}", flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n[abort] Da dung boi nguoi dung.", file=sys.stderr)
        sys.exit(130)
