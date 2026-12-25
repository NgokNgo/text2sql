"""Chuan bi thu muc staging cho 2 Kaggle dataset: text2sql-assets va text2sql-code.

Mac dinh stage vao:
  <root>/dist/kaggle_datasets/text2sql-assets/
      data/ (10 file Spider)
      database/spider/<db_id>/<db_id>.sqlite (206 DB)
      model/qwen2.5-coder-3b-instruct/ (config.json, *.safetensors, tokenizer...)
      MANIFEST.sha256
      dataset-metadata.json (neu biet username Kaggle)
  <root>/dist/kaggle_datasets/text2sql-code/
      experiments/ scripts/ kaggle/ docs/ requirements*.txt README.md ...
      dataset-metadata.json (neu biet username Kaggle)

Chi dung thu vien chuan. Script KHONG tu upload tru khi co --upload (can kaggle CLI + credentials).

Vi du:
  python scripts/prepare_kaggle_datasets.py
  python scripts/prepare_kaggle_datasets.py --assets
  python scripts/prepare_kaggle_datasets.py --data-only
  python scripts/prepare_kaggle_datasets.py --force
  python scripts/prepare_kaggle_datasets.py --username myuser --upload
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
ASSETS_SLUG = "text2sql-assets"
CODE_SLUG = "text2sql-code"
MODEL_RELATIVE = Path("model") / "qwen2.5-coder-3b-instruct"

EXPECTED_DATA_FILES = (
    "dev.json",
    "dev_gold.sql",
    "test.json",
    "test_tables.json",
    "train_others.json",
    "train_spider.json",
    "train_gold.sql",
    "test_gold.sql",
    "tables.json",
    "README.txt",
)
EXPECTED_DB_COUNT = 206

CODE_ROOT_DIRS = ("experiments", "scripts", "kaggle", "docs")
CODE_ROOT_FILES = (
    "requirements.txt",
    "requirements-kaggle.txt",
    "README.md",
    ".gitignore",
    ".env.example",
)
REQUIRED_CODE_FILES = (
    "experiments/cli.py",
    "experiments/runner.py",
    "experiments/config.py",
    "experiments/configs/exp_b0_direct.yaml",
    "experiments/configs/exp_b1_cot.yaml",
    "scripts/download_spider.py",
    "kaggle/run_baselines.py",
    "kaggle/run_all.ipynb",
    "requirements-kaggle.txt",
)
EXCLUDED_DIR_NAMES = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".ipynb_checkpoints",
    "dist",
    "artifacts",
    "node_modules",
}
EXCLUDED_FILE_NAMES = {".DS_Store", "Thumbs.db", ".env"}


class StageError(RuntimeError):
    pass


def format_size(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024.0 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{value:.1f} GB"


def dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                pass
    return total


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _copy_file(src: Path, dst: Path) -> None:
    """Uu tien hardlink (nhanh, khong ton them disk), fallback copy2 khac volume/OS."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _sqlite_files(base: Path) -> list[Path]:
    db_root = base / "database" / "spider"
    if not db_root.is_dir():
        return []
    return sorted(
        path
        for path in db_root.glob("*/*.sqlite")
        if path.is_file()
        and path.stat().st_size > 0
        and path.stem == path.parent.name
    )


def _missing_data_files(base: Path) -> list[str]:
    missing: list[str] = []
    for name in EXPECTED_DATA_FILES:
        path = base / "data" / name
        if not path.is_file() or path.stat().st_size <= 0:
            missing.append(name)
    return missing


def _model_status(model_dir: Path) -> tuple[bool, str]:
    if not model_dir.is_dir():
        return False, f"khong tim thay thu muc model: {model_dir}"
    if not (model_dir / "config.json").is_file():
        return False, f"thieu config.json trong {model_dir}"
    shards = sorted(p for p in model_dir.glob("*.safetensors") if p.is_file() and p.stat().st_size > 0)
    if not shards:
        return False, f"khong co file *.safetensors trong {model_dir}"
    return True, f"{len(shards)} shard safetensors"


def _assets_status(target: Path, require_model: bool) -> tuple[bool, str]:
    if not target.is_dir():
        return False, "chua ton tai"
    missing = _missing_data_files(target)
    if missing:
        return False, f"thieu/rong data: {missing[:3]}{'...' if len(missing) > 3 else ''}"
    dbs = _sqlite_files(target)
    if len(dbs) != EXPECTED_DB_COUNT:
        return False, f"database/spider co {len(dbs)}/{EXPECTED_DB_COUNT} file sqlite"
    if require_model:
        ok, reason = _model_status(target / MODEL_RELATIVE)
        if not ok:
            return False, f"model: {reason}"
    return True, "day du"


def _code_status(target: Path) -> tuple[bool, str]:
    if not target.is_dir():
        return False, "chua ton tai"
    missing = [name for name in REQUIRED_CODE_FILES if not (target / name).is_file()]
    if missing:
        return False, f"thieu file: {missing[:3]}{'...' if len(missing) > 3 else ''}"
    return True, "day du"


def resolve_username(explicit: str | None) -> str | None:
    if explicit and explicit.strip():
        return explicit.strip()
    env_user = os.environ.get("KAGGLE_USERNAME")
    if env_user and env_user.strip():
        return env_user.strip()
    candidates: list[Path] = []
    config_dir = os.environ.get("KAGGLE_CONFIG_DIR")
    if config_dir:
        candidates.append(Path(config_dir).expanduser() / "kaggle.json")
    candidates.append(Path.home() / ".kaggle" / "kaggle.json")
    for path in candidates:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        username = str(data.get("username") or "").strip()
        if username:
            return username
    return None


def has_kaggle_credentials() -> bool:
    if os.environ.get("KAGGLE_USERNAME") and os.environ.get("KAGGLE_KEY"):
        return True
    candidates: list[Path] = []
    config_dir = os.environ.get("KAGGLE_CONFIG_DIR")
    if config_dir:
        candidates.append(Path(config_dir).expanduser() / "kaggle.json")
    candidates.append(Path.home() / ".kaggle" / "kaggle.json")
    return any(path.is_file() for path in candidates)


def write_dataset_metadata(staging_dir: Path, slug: str, title: str, username: str) -> Path:
    metadata = {
        "title": title,
        "id": f"{username}/{slug}",
        "licenses": [{"name": "CC-BY-SA-4.0"}],
    }
    path = staging_dir / "dataset-metadata.json"
    path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def write_manifest(staging_dir: Path) -> tuple[Path, int]:
    manifest_path = staging_dir / "MANIFEST.sha256"
    files = sorted(
        path
        for path in staging_dir.rglob("*")
        if path.is_file() and path.name not in ("MANIFEST.sha256", "dataset-metadata.json")
    )
    lines: list[str] = []
    for path in files:
        relative = path.relative_to(staging_dir).as_posix()
        lines.append(f"{sha256_file(path)}  {relative}\n")
    manifest_path.write_text("".join(lines), encoding="utf-8", newline="\n")
    return manifest_path, len(files)


def _validate_assets_source(root: Path, *, data_only: bool) -> Path:
    missing = _missing_data_files(root)
    if missing:
        raise StageError(
            f"Thieu file Spider trong {root / 'data'}: {missing}. "
            "Chay truoc: python scripts/download_spider.py --root ."
        )
    dbs = _sqlite_files(root)
    if len(dbs) != EXPECTED_DB_COUNT:
        raise StageError(
            f"database/spider co {len(dbs)}/{EXPECTED_DB_COUNT} file sqlite hop le tai "
            f"{root / 'database' / 'spider'}. Chay: python scripts/download_spider.py --root ."
        )
    model_dir = root / MODEL_RELATIVE
    if not data_only:
        ok, reason = _model_status(model_dir)
        if not ok:
            raise StageError(
                f"Model local chua san sang: {reason}. "
                f"Can thu muc {model_dir} chua config.json + *.safetensors "
                "(hoac dung --data-only de stage khong kem model)."
            )
    return model_dir


def stage_assets(
    root: Path,
    out_dir: Path,
    *,
    data_only: bool,
    force: bool,
    username: str | None,
) -> Path:
    model_dir = _validate_assets_source(root, data_only=data_only)
    target = out_dir / ASSETS_SLUG
    require_model = not data_only
    valid, reason = _assets_status(target, require_model=require_model)

    if valid and not force:
        print(f"[skip] Assets da stage hop le: {target} ({reason}). Dung --force de lam moi.", flush=True)
    else:
        if target.exists():
            if force:
                print(f"[stage] --force: xoa va stage lai {target}", flush=True)
            else:
                print(f"[stage] Staging cu chua day du ({reason}); stage lai {target}", flush=True)
            shutil.rmtree(target)
        target.mkdir(parents=True, exist_ok=True)
        print(f"[stage] Copy data -> {target / 'data'} ...", flush=True)
        (target / "data").mkdir(parents=True, exist_ok=True)
        for name in EXPECTED_DATA_FILES:
            _copy_file(root / "data" / name, target / "data" / name)

        print(f"[stage] Copy database (206 sqlite) -> {target / 'database' / 'spider'} ...", flush=True)
        db_target = target / "database" / "spider"
        db_target.mkdir(parents=True, exist_ok=True)
        for source_db in _sqlite_files(root):
            relative_db = source_db.relative_to(root / "database" / "spider")
            _copy_file(source_db, db_target / relative_db)

        if not data_only:
            print(f"[stage] Copy model -> {target / MODEL_RELATIVE} ...", flush=True)
            model_target = target / MODEL_RELATIVE
            model_target.mkdir(parents=True, exist_ok=True)
            for source_file in sorted(model_dir.rglob("*")):
                if source_file.is_file():
                    relative_model = source_file.relative_to(model_dir)
                    _copy_file(source_file, model_target / relative_model)

        valid, reason = _assets_status(target, require_model=require_model)
        if not valid:
            raise StageError(f"Staging assets that bai ({reason}): {target}")
        print(f"[stage] Assets xong: {target} ({format_size(dir_size(target))})", flush=True)

    print("[manifest] Dang tinh SHA256 cac file trong assets staging ...", flush=True)
    manifest_path, hashed = write_manifest(target)
    print(f"[manifest] {manifest_path} ({hashed} file)", flush=True)

    if username:
        metadata_path = write_dataset_metadata(
            target, ASSETS_SLUG, "Text2SQL Spider 1.0 Assets", username
        )
        print(f"[metadata] {metadata_path}", flush=True)
    else:
        print(
            "[warn] Khong xac dinh duoc username Kaggle (--username / KAGGLE_USERNAME / "
            "~/.kaggle/kaggle.json) -> chua tao dataset-metadata.json.",
            flush=True,
        )
    return target


def _copy_code_tree(root: Path, target: Path) -> None:
    def copy_dir(src_dir: Path, dst_dir: Path, rel_prefix: Path) -> None:
        for entry in sorted(src_dir.iterdir(), key=lambda p: p.name):
            name = entry.name
            rel = rel_prefix / name
            if name in EXCLUDED_DIR_NAMES or name in EXCLUDED_FILE_NAMES:
                continue
            if name.endswith((".pyc", ".pyo")):
                continue
            if name.startswith(".env.") and name != ".env.example":
                continue
            if rel == Path("experiments") / "outputs":
                continue
            if entry.is_symlink() and entry.is_dir():
                continue
            if entry.is_dir():
                next_dir = dst_dir / name
                next_dir.mkdir(parents=True, exist_ok=True)
                copy_dir(entry, next_dir, rel)
            elif entry.is_file():
                dst_dir.mkdir(parents=True, exist_ok=True)
                _copy_file(entry, dst_dir / name)

    for dirname in CODE_ROOT_DIRS:
        source_dir = root / dirname
        if source_dir.is_dir():
            destination = target / dirname
            destination.mkdir(parents=True, exist_ok=True)
            copy_dir(source_dir, destination, Path(dirname))
    for filename in CODE_ROOT_FILES:
        source_file = root / filename
        if source_file.is_file():
            _copy_file(source_file, target / filename)


def stage_code(
    root: Path,
    out_dir: Path,
    *,
    force: bool,
    username: str | None,
) -> Path:
    target = out_dir / CODE_SLUG
    valid, reason = _code_status(target)
    if valid and not force:
        print(f"[skip] Code da stage hop le: {target} ({reason}). Dung --force de lam moi.", flush=True)
    else:
        if target.exists():
            if force:
                print(f"[stage] --force: xoa va stage lai {target}", flush=True)
            else:
                print(f"[stage] Staging code cu chua day du ({reason}); stage lai {target}", flush=True)
            shutil.rmtree(target)
        target.mkdir(parents=True, exist_ok=True)
        _copy_code_tree(root, target)
        valid, reason = _code_status(target)
        if not valid:
            raise StageError(
                f"Staging code thieu file bat buoc ({reason}): {target}. "
                "Kiem tra repo da co experiments/, scripts/, kaggle/ chua."
            )
        print(f"[stage] Code xong: {target} ({format_size(dir_size(target))})", flush=True)

    if username:
        metadata_path = write_dataset_metadata(
            target, CODE_SLUG, "Text2SQL Experiment Code", username
        )
        print(f"[metadata] {metadata_path}", flush=True)
    return target


def upload_dataset(staging_dir: Path, slug: str) -> bool:
    """Upload bang Kaggle CLI neu co CLI + credentials; khong bao gio tu cai."""
    kaggle_exe = shutil.which("kaggle")
    if not kaggle_exe:
        print(
            "[upload] Khong tim thay lenh 'kaggle'. Cai: pip install kaggle, roi chay lai voi --upload "
            "hoac upload thu cong qua Kaggle web.",
            flush=True,
        )
        return False
    if not has_kaggle_credentials():
        print(
            "[upload] Khong tim thay Kaggle credentials (~/.kaggle/kaggle.json hoac "
            "KAGGLE_USERNAME + KAGGLE_KEY). Upload thu cong qua Kaggle web.",
            flush=True,
        )
        return False
    if not (staging_dir / "dataset-metadata.json").is_file():
        print(
            f"[upload] Thieu {staging_dir / 'dataset-metadata.json'} (can --username hoac KAGGLE_USERNAME).",
            flush=True,
        )
        return False

    create_cmd = [kaggle_exe, "datasets", "create", "-p", str(staging_dir)]
    print(f"[upload] $ {' '.join(create_cmd)}", flush=True)
    created = subprocess.run(create_cmd, check=False)
    if created.returncode == 0:
        print(f"[upload] Da tao dataset {slug}.", flush=True)
        return True

    version_cmd = [
        kaggle_exe,
        "datasets",
        "version",
        "-p",
        str(staging_dir),
        "-m",
        "Update Spider assets/code snapshot",
    ]
    print(f"[upload] create that bai (co the dataset da ton tai); thu version:", flush=True)
    print(f"[upload] $ {' '.join(version_cmd)}", flush=True)
    versioned = subprocess.run(version_cmd, check=False)
    if versioned.returncode == 0:
        print(f"[upload] Da cap nhat version moi cho {slug}.", flush=True)
        return True
    print(f"[upload] Upload {slug} that bai (create={created.returncode}, version={versioned.returncode}).", flush=True)
    return False


def print_manual_upload_instructions(staged: list[tuple[Path, str]]) -> None:
    print("\n=== Upload len Kaggle ===", flush=True)
    print(
        "Cach 1 (web UI): kaggle.com -> Datasets -> New Dataset -> Upload folder staging tuong ung.\n"
        "Cach 2 (Kaggle CLI, can ~/.kaggle/kaggle.json hoac KAGGLE_USERNAME/KAGGLE_KEY):",
        flush=True,
    )
    for staging_dir, slug in staged:
        print(f'  kaggle datasets create -p "{staging_dir}"    # lan dau ({slug})', flush=True)
        print(
            f'  kaggle datasets version -p "{staging_dir}" -m "Update {slug}"    # cac lan sau',
            flush=True,
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Stage 2 thu muc Kaggle dataset (text2sql-assets, text2sql-code) vao dist/kaggle_datasets.",
    )
    parser.add_argument("--root", default=None, help="Repo root (mac dinh: thu muc cha cua scripts/).")
    parser.add_argument(
        "--out-dir",
        default=None,
        help="Thu muc chua staging (mac dinh: <root>/dist/kaggle_datasets).",
    )
    parser.add_argument("--assets", action="store_true", help="Stage text2sql-assets.")
    parser.add_argument("--code", action="store_true", help="Stage text2sql-code.")
    parser.add_argument(
        "--data-only",
        action="store_true",
        help="Stage assets chi gom data + database (khong co model, ~520MB); dung voi --assets hoac mac dinh.",
    )
    parser.add_argument("--force", action="store_true", help="Xoa staging cu va stage lai.")
    parser.add_argument(
        "--upload",
        action="store_true",
        help="Goi Kaggle CLI de upload sau khi stage (can credentials; neu thieu se bao loi).",
    )
    parser.add_argument("--username", default=None, help="Username Kaggle de tao dataset-metadata.json.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).expanduser().resolve() if args.root else DEFAULT_ROOT.resolve()
    out_dir = (
        Path(args.out_dir).expanduser().resolve()
        if args.out_dir
        else root / "dist" / "kaggle_datasets"
    )

    if not args.assets and not args.code:
        do_assets = True
        do_code = not args.data_only
    else:
        do_assets = bool(args.assets)
        do_code = bool(args.code)

    username = resolve_username(args.username)
    print(f"[info] Repo root : {root}", flush=True)
    print(f"[info] Staging   : {out_dir}", flush=True)
    print(
        f"[info] Chon stage: assets={do_assets} (data_only={args.data_only}) | code={do_code} | "
        f"username={username or '(chua co)'}",
        flush=True,
    )
    if not root.is_dir():
        print(f"[error] Khong tim thay repo root: {root}", file=sys.stderr)
        return 1

    staged: list[tuple[Path, str]] = []
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        if do_assets:
            assets_dir = stage_assets(
                root,
                out_dir,
                data_only=bool(args.data_only),
                force=bool(args.force),
                username=username,
            )
            staged.append((assets_dir, ASSETS_SLUG))
        if do_code:
            code_dir = stage_code(root, out_dir, force=bool(args.force), username=username)
            staged.append((code_dir, CODE_SLUG))
    except (StageError, OSError) as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1

    print("\n=== Ket qua staging ===", flush=True)
    for path, slug in staged:
        print(f"  - {slug}: {path} ({format_size(dir_size(path))})", flush=True)
        manifest = path / "MANIFEST.sha256"
        if manifest.is_file():
            print(f"    manifest: {manifest}", flush=True)
        metadata = path / "dataset-metadata.json"
        if metadata.is_file():
            print(f"    metadata: {metadata}", flush=True)

    print_manual_upload_instructions(staged)

    if not args.upload:
        return 0

    upload_ok = True
    for path, slug in staged:
        if not upload_dataset(path, slug):
            upload_ok = False
    if not upload_ok:
        print(
            "[error] Upload Kaggle that bai hoac thieu CLI/credentials. "
            "Thu muc staging van san sang de upload thu cong.",
            file=sys.stderr,
        )
        return 1
    print("[done] Upload Kaggle thanh cong.", flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n[abort] Da dung boi nguoi dung.", file=sys.stderr)
        sys.exit(130)
