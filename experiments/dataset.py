"""Dataset loading for Spider-format JSON files."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path

from .config import ConfigError, resolve_project_path


@dataclass(frozen=True)
class Example:
    id: str
    index: int
    db_id: str
    question: str
    gold_sql: str


def load_tables_map(tables_file: str | Path) -> dict[str, dict]:
    path = resolve_project_path(tables_file)
    if not path.is_file():
        raise ConfigError(f"Khong tim thay tables metadata: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ConfigError(f"tables metadata phai la JSON list: {path}")
    result: dict[str, dict] = {}
    for item in data:
        if not isinstance(item, dict) or "db_id" not in item:
            raise ConfigError(f"Entry tables metadata khong hop le trong {path}")
        result[item["db_id"]] = item
    return result


def load_examples(dataset_cfg: dict) -> tuple[list[Example], dict[str, dict], Path]:
    """Load examples, schema metadata and db root.

    Example id uses the dataset name plus the original index in the questions
    file, so it stays stable across limit/shuffle settings and resume runs.
    """
    questions_path = resolve_project_path(dataset_cfg["questions_file"])
    if not questions_path.is_file():
        raise ConfigError(f"Khong tim thay file cau hoi: {questions_path}")
    raw_data = json.loads(questions_path.read_text(encoding="utf-8"))
    if not isinstance(raw_data, list):
        raise ConfigError(f"File cau hoi phai la JSON list: {questions_path}")

    dataset_name = str(dataset_cfg.get("name") or questions_path.stem)
    items: list[tuple[int, dict]] = list(enumerate(raw_data))

    db_ids = dataset_cfg.get("db_ids")
    if db_ids is not None:
        if isinstance(db_ids, str):
            db_ids = [s.strip() for s in db_ids.split(",") if s.strip()]
        allowed = set(db_ids)
        items = [(idx, raw) for idx, raw in items if raw.get("db_id") in allowed]

    if dataset_cfg.get("shuffle"):
        seed = int(dataset_cfg.get("sample_seed", 42))
        random.Random(seed).shuffle(items)

    limit = dataset_cfg.get("limit")
    if limit is not None:
        limit_int = int(limit)
        if limit_int < 0:
            raise ConfigError("dataset.limit phai >= 0 hoac null.")
        items = items[:limit_int]

    tables_map = load_tables_map(dataset_cfg["tables_file"])
    db_root = resolve_project_path(dataset_cfg["db_root"])
    if not db_root.is_dir():
        raise ConfigError(f"Khong tim thay thu muc database: {db_root}")

    examples: list[Example] = []
    for original_index, raw in items:
        if not isinstance(raw, dict):
            raise ConfigError(f"Cau hoi index {original_index} khong phai mapping.")
        db_id = raw.get("db_id")
        question = raw.get("question")
        if not db_id or not isinstance(question, str) or not question.strip():
            raise ConfigError(f"Cau hoi index {original_index} thieu db_id/question.")
        if db_id not in tables_map:
            raise ConfigError(
                f"db_id '{db_id}' (index {original_index}) khong co trong tables metadata."
            )
        db_file = db_root / db_id / f"{db_id}.sqlite"
        if not db_file.is_file():
            raise ConfigError(f"Khong tim thay SQLite DB: {db_file}")
        gold_sql = raw.get("query")
        if gold_sql is None:
            gold_sql = ""
        if not isinstance(gold_sql, str):
            raise ConfigError(f"query index {original_index} phai la string.")
        examples.append(
            Example(
                id=f"{dataset_name}::{original_index}",
                index=original_index,
                db_id=str(db_id),
                question=question.strip(),
                gold_sql=gold_sql,
            )
        )
    return examples, tables_map, db_root
