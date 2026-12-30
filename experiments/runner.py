"""Run baseline inference over a dataset and save resumable JSONL outputs."""

from __future__ import annotations

import copy
import json
import logging
import os
import platform
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .config import (
    ConfigError,
    PROJECT_ROOT,
    config_signature,
    output_dir_for,
    save_resolved_config,
    slug,
)
from .dataset import load_examples
from .extract import extract_sql
from .model import generate_batch, load_model
from .prompts import build_messages
from .schema_linking import PromptContextBuilder
from .stats import describe

logger = logging.getLogger("experiments")

_ANSI_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _git_commit() -> str | None:
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if completed.returncode == 0:
            return completed.stdout.strip()
    except Exception:
        pass
    return None


def _configure_logging(log_path: Path, *, mode: str) -> None:
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        try:
            handler.close()
        finally:
            logger.removeHandler(handler)
    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    file_handler = logging.FileHandler(log_path, mode=mode, encoding="utf-8")
    file_handler.setFormatter(formatter)
    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)


def _close_logging() -> None:
    for handler in list(logger.handlers):
        try:
            handler.flush()
            handler.close()
        finally:
            logger.removeHandler(handler)
    logger.propagate = True


def _read_predictions(path: Path) -> tuple[list[dict], int]:
    """Read JSONL predictions, counting malformed lines."""
    records: list[dict] = []
    bad_lines = 0
    if not path.is_file():
        return records, bad_lines
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                bad_lines += 1
                continue
            if isinstance(item, dict) and item.get("id"):
                records.append(item)
            else:
                bad_lines += 1
    return records, bad_lines


def _repair_predictions_file(path: Path, records: list[dict]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    tmp.replace(path)


def _check_resume_config(out_dir: Path, cfg: dict, *, force: bool) -> None:
    if force:
        return
    resolved_path = out_dir / "resolved_config.yaml"
    if not resolved_path.is_file():
        return
    try:
        previous = yaml.safe_load(resolved_path.read_text(encoding="utf-8")) or {}
        previous_sig = config_signature(previous)
    except Exception:
        return
    if previous_sig != config_signature(cfg):
        raise ConfigError(
            f"Thu muc output da co run voi cau hinh khac: {out_dir}\n"
            "Dung --run-tag TAG moi hoac --force de ghi de (mat ket qua cu)."
        )


def _base_record(example, cfg: dict) -> dict:
    return {
        "id": example.id,
        "index": example.index,
        "db_id": example.db_id,
        "question": example.question,
        "gold_sql": example.gold_sql,
        "experiment": cfg["experiment"]["name"],
        "model": cfg["model"].get("name"),
        "dataset": cfg["dataset"].get("name"),
        "prompt": cfg["prompt"].get("name"),
    }


def _error_record(example, cfg: dict, exc: Exception) -> dict:
    record = _base_record(example, cfg)
    record.update(
        {
            "raw_output": "",
            "pred_sql": "",
            "parse_ok": False,
            "extract_method": "error",
            "prompt_tokens": None,
            "output_tokens": None,
            "finish_reason": "error",
            "latency_ms": 0.0,
            "error": _ANSI_RE.sub("", str(exc))[:2000],
            "timestamp": _utc_now(),
        }
    )
    return record


def _success_record(example, cfg: dict, generated: dict, latency_ms: float) -> dict:
    extracted = extract_sql(generated.get("raw_output", ""), cfg["prompt"])
    record = _base_record(example, cfg)
    record.update(
        {
            "raw_output": generated.get("raw_output", ""),
            "pred_sql": extracted["pred_sql"],
            "parse_ok": extracted["parse_ok"],
            "extract_method": extracted["extract_method"],
            "prompt_tokens": generated.get("prompt_tokens"),
            "output_tokens": generated.get("output_tokens"),
            "finish_reason": generated.get("finish_reason"),
            "latency_ms": round(latency_ms, 2),
            "error": None,
            "timestamp": _utc_now(),
        }
    )
    return record


def _summarize(records: list[dict], examples: list, cfg: dict, pred_path: Path) -> dict:
    by_id: dict[str, dict] = {}
    for record in records:
        by_id[record["id"]] = record
    values = list(by_id.values())
    expected_ids = {example.id for example in examples}
    completed_ids = set(by_id) & expected_ids
    errors = sum(1 for r in values if r.get("error"))
    parse_ok = sum(1 for r in values if r.get("parse_ok"))
    truncated = sum(1 for r in values if r.get("finish_reason") == "length")
    prompt_tokens = [r["prompt_tokens"] for r in values if isinstance(r.get("prompt_tokens"), (int, float))]
    output_tokens = [r["output_tokens"] for r in values if isinstance(r.get("output_tokens"), (int, float))]
    latency = [r["latency_ms"] for r in values if isinstance(r.get("latency_ms"), (int, float))]
    return {
        "experiment": cfg["experiment"]["name"],
        "model": cfg["model"].get("name"),
        "dataset": cfg["dataset"].get("name"),
        "prompt": cfg["prompt"].get("name"),
        "output_file": str(pred_path),
        "total_examples": len(examples),
        "completed": len(completed_ids),
        "missing": len(expected_ids - completed_ids),
        "errors": errors,
        "parse_ok": parse_ok,
        "parse_ok_rate_percent": round(100 * parse_ok / len(values), 2) if values else None,
        "truncated": truncated,
        "truncated_rate_percent": round(100 * truncated / len(values), 2) if values else None,
        "prompt_tokens": describe(prompt_tokens),
        "output_tokens": describe(output_tokens),
        "latency_ms": describe(latency),
        "generation": copy.deepcopy(cfg["generation"]),
        "finished_at": _utc_now(),
    }


def run_experiment(cfg: dict, *, force: bool = False) -> dict:
    """Run one experiment config, resuming from existing predictions if any."""
    out_dir = output_dir_for(cfg)
    out_dir.mkdir(parents=True, exist_ok=True)
    pred_path = out_dir / "predictions.jsonl"
    summary_path = out_dir / "summary.json"
    meta_path = out_dir / "run_meta.json"
    resolved_path = out_dir / "resolved_config.yaml"
    log_path = out_dir / "run.log"

    _check_resume_config(out_dir, cfg, force=force)
    _configure_logging(log_path, mode="w" if force else "a")

    examples, tables_map, _db_root = load_examples(cfg["dataset"])
    resume = bool(cfg["runtime"].get("resume", True)) and not force
    existing_records, bad_lines = _read_predictions(pred_path)
    if bad_lines:
        logger.warning("Phat hien %d dong JSONL loi trong %s; se sua file.", bad_lines, pred_path)
        _repair_predictions_file(pred_path, existing_records)

    if force and pred_path.is_file():
        pred_path.unlink()
        existing_records = []
        if summary_path.is_file():
            summary_path.unlink()

    done_ids = {r["id"] for r in existing_records} if resume else set()
    if not resume and pred_path.is_file() and not force:
        raise ConfigError(
            f"resume=false nhung file da ton tai: {pred_path}. Dung --force de ghi de."
        )
    pending = [ex for ex in examples if ex.id not in done_ids]

    save_resolved_config(cfg, resolved_path)
    meta: dict = {}
    if meta_path.is_file() and not force:
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            meta = {}
    meta.setdefault("started_at", _utc_now())
    meta.update(
        {
            "experiment": cfg["experiment"]["name"],
            "model": cfg["model"].get("name"),
            "model_path": cfg["model"].get("path"),
            "dataset": cfg["dataset"].get("name"),
            "dataset_file": cfg["dataset"].get("questions_file"),
            "prompt": cfg["prompt"].get("name"),
            "output_dir": str(out_dir),
            "command": sys.argv,
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "git_commit": _git_commit(),
            "total_examples": len(examples),
            "resumed_completed": len(done_ids),
            "updated_at": _utc_now(),
        }
    )
    _write_json(meta_path, meta)

    logger.info("Experiment: %s | model=%s | dataset=%s | prompt=%s",
                cfg["experiment"]["name"], cfg["model"].get("name"),
                cfg["dataset"].get("name"), cfg["prompt"].get("name"))
    logger.info("Output: %s", out_dir)
    logger.info("Dataset: %d cau | da co %d | con lai %d",
                len(examples), len(examples) - len(pending), len(pending))

    if pending:
        loaded = load_model(cfg["model"])
        logger.info("Model loaded tren device=%s (dtype theo config=%s)",
                    loaded.device, cfg["model"].get("dtype"))
        builder = PromptContextBuilder(
            tables_map, cfg.get("schema_linking"), cfg.get("value_linking")
        )
        batch_size = max(1, int(cfg["runtime"].get("batch_size", 1)))
        save_every = max(1, int(cfg["runtime"].get("save_every", 50)))
        log_every = max(1, int(cfg["runtime"].get("log_every", 10)))
        total_pending = len(pending)
        processed = 0
        error_count = 0
        start_time = time.monotonic()
        last_log = 0

        with pred_path.open("a", encoding="utf-8") as handle:
            for offset in range(0, total_pending, batch_size):
                batch = pending[offset:offset + batch_size]

                def process_batch(current_batch: list) -> list[dict]:
                    messages = [
                        build_messages(cfg["prompt"], builder.get(ex.db_id, ex.question, gold_sql=ex.gold_sql), ex.question)
                        for ex in current_batch
                    ]
                    t0 = time.perf_counter()
                    generated_rows = generate_batch(
                        loaded,
                        messages,
                        cfg["generation"],
                        max_context_tokens=cfg["model"].get("max_context_tokens"),
                    )
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    if len(generated_rows) != len(current_batch):
                        raise RuntimeError(
                            f"Model tra ve {len(generated_rows)} ket qua cho {len(current_batch)} cau."
                        )
                    per_item_ms = elapsed_ms / max(1, len(current_batch))
                    return [
                        _success_record(ex, cfg, generated, per_item_ms)
                        for ex, generated in zip(current_batch, generated_rows)
                    ]

                try:
                    records = process_batch(batch)
                except Exception as exc:
                    if len(batch) == 1:
                        logger.warning("Loi o %s: %s", batch[0].id, exc)
                        records = [_error_record(batch[0], cfg, exc)]
                    else:
                        logger.warning("Loi ca batch (%d cau): %s. Thu lai tung cau.", len(batch), exc)
                        records = []
                        for ex in batch:
                            try:
                                records.append(process_batch([ex])[0])
                            except Exception as single_exc:
                                logger.warning("Loi o %s: %s", ex.id, single_exc)
                                records.append(_error_record(ex, cfg, single_exc))

                for record in records:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                    if record.get("error"):
                        error_count += 1
                handle.flush()
                processed += len(batch)
                if processed % save_every < len(batch) or processed == total_pending:
                    os.fsync(handle.fileno())

                if processed == total_pending or processed - last_log >= log_every:
                    elapsed = time.monotonic() - start_time
                    rate = processed / elapsed if elapsed > 0 else 0.0
                    remaining = total_pending - processed
                    eta = remaining / rate if rate > 0 else None
                    logger.info(
                        "Progress %d/%d (%.1f%%) | errors=%d | %.2f cau/s | ETA=%s",
                        processed, total_pending, 100.0 * processed / total_pending,
                        error_count, rate, f"{eta:.0f}s" if eta is not None else "?",
                    )
                    last_log = processed

    records, bad_lines = _read_predictions(pred_path)
    if bad_lines:
        _repair_predictions_file(pred_path, records)
    summary = _summarize(records, examples, cfg, pred_path)
    _write_json(summary_path, summary)
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else meta
    meta["completed"] = summary["completed"]
    meta["total_examples"] = summary["total_examples"]
    meta["updated_at"] = _utc_now()
    _write_json(meta_path, meta)

    logger.info(
        "Xong: completed=%d/%d | errors=%d | parse_ok=%s%% | truncated=%s%%",
        summary["completed"], summary["total_examples"], summary["errors"],
        summary["parse_ok_rate_percent"], summary["truncated_rate_percent"],
    )
    logger.info("Predictions: %s", pred_path)
    logger.info("Summary: %s", summary_path)
    _close_logging()
    return summary
