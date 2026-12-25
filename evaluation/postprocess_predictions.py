#!/usr/bin/env python3
"""Schema-aware postprocessing for saved Text-to-SQL predictions.

Runs entirely locally on existing predictions (no model inference):
  - If predicted SQL already executes, keep it unchanged.
  - If SQLite reports `no such column`, try repairing the qualifier/column using
    schema metadata and tables visible in the SQL (qualified reassignment,
    unknown alias resolution where unambiguous, conservative fuzzy column repair).
  - If SQLite reports `no such table`, map to a schema table only when matching
    is unambiguous (singular/plural, case, close edit distance).
  - Only accept a repair if the rewritten SQL executes successfully. Otherwise
    the original prediction is preserved.

Example:
  python evaluation/postprocess_predictions.py \
      --predictions experiments/outputs/b0_direct/qwen2.5-coder-3b/spider_test/t4/predictions.jsonl \
      --output experiments/outputs/b0_direct/qwen2.5-coder-3b/spider_test/t4_postproc/predictions.jsonl
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluation.evaluate_spider import execute_sqlite  # noqa: E402
from experiments.schema_linking import _stem  # noqa: E402

KEYWORDS_AFTER_TABLE = {
    "on", "using", "where", "group", "order", "having", "limit", "union",
    "intersect", "except", "join", "inner", "left", "right", "full", "cross",
    "natural", "as", "set", "values", "returning", "window", "offset",
}
ALIAS_KEYWORDS = KEYWORDS_AFTER_TABLE | {"select", "from", "and", "or", "not"}
TABLE_ALIAS_RE = re.compile(
    r"\b(?:FROM|JOIN)\s+(?P<table>\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|[A-Za-z_][\w]*)"
    r"(?:\s+(?:AS\s+)?(?P<alias>\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|[A-Za-z_][\w]*))?",
    re.IGNORECASE,
)


def _unquote(name: str) -> str:
    text = str(name).strip()
    if len(text) >= 2 and ((text[0] == text[-1] and text[0] in "\"`") or (text[0] == "[" and text[-1] == "]")):
        return text[1:-1]
    return text


def _quote_identifier(name: str) -> str:
    return name


def _schema_tables(schema: dict) -> dict[str, list[str]]:
    tables: dict[str, list[str]] = {}
    table_names = schema.get("table_names_original") or schema.get("table_names") or []
    columns = schema.get("column_names_original") or schema.get("column_names") or []
    for tid, table in enumerate(table_names):
        table_name = str(table)
        if table_name.lower().startswith("sqlite_"):
            continue
        cols = [
            str(col[1]) for col in columns
            if int(col[0]) == tid and int(col[0]) >= 0
        ]
        tables[table_name] = cols
    return tables


def parse_aliases(sql: str, schema_tables: dict[str, list[str]]) -> tuple[dict[str, list[str]], list[tuple[str, str]]]:
    """Return alias_lower -> list of actual schema tables, and ordered (alias, table)."""
    lower_to_actual = {name.lower(): name for name in schema_tables}
    aliases: dict[str, list[str]] = {}
    ordered: list[tuple[str, str]] = []
    for match in TABLE_ALIAS_RE.finditer(sql):
        raw_table = _unquote(match.group("table"))
        table = lower_to_actual.get(raw_table.lower())
        if table is None:
            continue
        raw_alias = match.group("alias")
        alias = _unquote(raw_alias) if raw_alias else table
        if raw_alias and alias.lower() in ALIAS_KEYWORDS:
            alias = table
        key = alias.lower()
        if table not in aliases.setdefault(key, []):
            aliases[key].append(table)
            ordered.append((alias, table))
    return aliases, ordered


def _replace_ref(sql: str, old_ref: str, new_ref: str) -> str:
    # Match optional quoting around alias.col; generated SQL is mostly unquoted.
    old_parts = old_ref.split(".")
    if len(old_parts) == 2:
        alias, col = old_parts
        pattern = re.compile(
            rf"(?<![\w.])[\"`\[]?{re.escape(alias)}[\"`\]]?\s*\.\s*[\"`\[]?{re.escape(col)}[\"`\]]?(?![\w])",
            re.IGNORECASE,
        )
        return pattern.sub(new_ref, sql)
    return re.sub(rf"(?<![\w.]){re.escape(old_ref)}(?![\w])", new_ref, sql, flags=re.IGNORECASE)


def _replace_identifier(sql: str, old: str, new: str) -> str:
    pattern = re.compile(
        rf"(?<![\w.])[\"`\[]?{re.escape(old)}[\"`\]]?(?![\w])",
        re.IGNORECASE,
    )
    return pattern.sub(new, sql)


def _column_similarity(missing: str, candidate: str) -> float:
    a = missing.lower()
    b = candidate.lower()
    if a == b:
        return 100.0
    sa = _stem(a)
    sb = _stem(b)
    if sa == sb:
        return 90.0
    a_tokens = {t for t in re.split(r"[^a-z0-9]+", a) if t}
    b_tokens = {t for t in re.split(r"[^a-z0-9]+", b) if t}
    a_tok = {_stem(t) for t in a_tokens if len(t) > 1}
    b_tok = {_stem(t) for t in b_tokens if len(t) > 1}
    if a_tok and a_tok <= b_tok:
        return 80.0 + 2.0 * len(a_tok)
    if b_tok and b_tok <= a_tok:
        return 70.0 + 2.0 * len(b_tok)
    ratio = difflib.SequenceMatcher(None, sa, sb).ratio()
    return 60.0 * ratio if ratio >= 0.82 else 0.0


def _find_column_candidates(
    col_ref: str,
    sql: str,
    schema_tables: dict[str, list[str]],
) -> tuple[str | None, str]:
    """Return (new_reference, reason) or (None, reason)."""
    aliases, ordered = parse_aliases(sql, schema_tables)
    parts = [_unquote(p) for p in col_ref.split(".") if p]
    if len(parts) == 2:
        qualifier, col_name = parts
        q_key = qualifier.lower()
        alias_tables = aliases.get(q_key, [])
        # 1) exact column in another alias/table visible in the query
        exact_candidates: list[tuple[str, str, str]] = []
        for alias, table in ordered:
            for actual_col in schema_tables.get(table, []):
                if actual_col.lower() == col_name.lower():
                    exact_candidates.append((alias, table, actual_col))
        if exact_candidates:
            # If the current qualifier maps to a table that doesn't have the column,
            # prefer candidates from other aliases (unique or deterministic).
            if alias_tables:
                filtered = [c for c in exact_candidates if c[1] != alias_tables[0]]
            else:
                filtered = exact_candidates
            chosen = filtered[0] if filtered else exact_candidates[0]
            # If multiple different alias candidates, prefer unique table candidate
            unique_by_alias = []
            seen = set()
            for item in (filtered or exact_candidates):
                if item[0].lower() not in seen:
                    seen.add(item[0].lower())
                    unique_by_alias.append(item)
            if len(unique_by_alias) == 1:
                alias, _table, actual_col = unique_by_alias[0]
                return f"{alias}.{actual_col}", f"requalify {col_ref} -> {alias}.{actual_col}"
            # Multiple candidates: only accept if all map to same actual table/column and
            # pick first (deterministic). This can still help undefined alias T2.
            tables_set = {item[1] for item in unique_by_alias}
            if len(tables_set) == 1:
                alias, _table, actual_col = unique_by_alias[0]
                return f"{alias}.{actual_col}", (
                    f"requalify {col_ref} -> {alias}.{actual_col} (same table aliases)"
                )
            alias, _table, actual_col = unique_by_alias[0]
            return f"{alias}.{actual_col}", f"requalify-multi {col_ref} -> {alias}.{actual_col}"

        # 2) fuzzy column repair (careful): search alias tables present in query first
        candidate_scores: list[tuple[float, str, str, str, str]] = []
        for alias, table in ordered:
            for actual_col in schema_tables.get(table, []):
                score = _column_similarity(col_name, actual_col)
                if score > 0:
                    candidate_scores.append((score, alias, table, actual_col, f"{alias}.{actual_col}"))
        if candidate_scores:
            candidate_scores.sort(key=lambda item: (-item[0], item[1], item[3]))
            best = candidate_scores[0]
            if best[0] >= 70.0 and (len(candidate_scores) == 1 or best[0] > candidate_scores[1][0] + 5.0):
                return best[4], f"fuzzy-column {col_ref} -> {best[4]} (score={best[0]:.1f})"

        # 3) If qualifier is unknown and only one table in schema has a fuzzy/exact match
        if not alias_tables:
            # exact schema-wide unique match can be qualified with a visible alias
            schema_exact_tables = [
                table for table, cols in schema_tables.items()
                for col in cols if col.lower() == col_name.lower()
            ]
            if len(set(schema_exact_tables)) == 1:
                target_table = schema_exact_tables[0]
                for alias, table in ordered:
                    if table == target_table:
                        actual_col = next(
                            col for col in schema_tables[table] if col.lower() == col_name.lower()
                        )
                        return f"{alias}.{actual_col}", f"requalify {col_ref} -> {alias}.{actual_col}"
        return None, "no-column-repair"
    return None, "unqualified-or-complex-column"


def _repair_missing_table(missing_table: str, schema_tables: dict[str, list[str]]) -> tuple[str | None, str]:
    lower_map = {name.lower(): name for name in schema_tables}
    key = missing_table.lower()
    if key in lower_map:
        return lower_map[key], f"table-case {missing_table} -> {lower_map[key]}"
    stem_map = {}
    for name in schema_tables:
        stem_map.setdefault(_stem(name.lower()), []).append(name)
    candidates = stem_map.get(_stem(key), [])
    if len(candidates) == 1:
        return candidates[0], f"table-stem {missing_table} -> {candidates[0]}"
    close = sorted(
        schema_tables,
        key=lambda name: -difflib.SequenceMatcher(None, key, name.lower()).ratio(),
    )
    if close:
        best = close[0]
        score = difflib.SequenceMatcher(None, key, best.lower()).ratio()
        second = difflib.SequenceMatcher(None, key, close[1].lower()).ratio() if len(close) > 1 else 0.0
        if score >= 0.84 and (not close[1] or score > second + 0.06):
            return best, f"table-fuzzy {missing_table} -> {best} ({score:.2f})"
    return None, "no-table-repair"


def postprocess_sql(
    sql: str,
    schema_tables: dict[str, list[str]],
    db_path: Path,
    *,
    timeout: float = 5.0,
    max_steps: int = 4,
) -> tuple[str, list[str], bool, str | None]:
    """Return (new_sql, ops, executable, final_error)."""
    original = sql
    current = sql.strip()
    if not current:
        return original, [], False, "empty_sql"
    first = execute_sqlite(db_path, current, timeout=timeout)
    if first["ok"]:
        return current, [], True, None
    ops: list[str] = []
    last_error = first.get("error")
    for _ in range(max_steps):
        err_type = first.get("error_type")
        message = first.get("error") or ""
        if err_type == "no_such_column":
            match = re.search(r"no such column:\s*(.+)$", message, re.IGNORECASE)
            if not match:
                break
            col_ref = _unquote(match.group(1).strip())
            new_ref, reason = _find_column_candidates(col_ref, current, schema_tables)
            if not new_ref:
                ops.append("skip:" + reason)
                break
            updated = _replace_ref(current, col_ref, new_ref)
            if updated == current:
                break
            ops.append(reason)
            current = updated
        elif err_type == "no_such_table":
            match = re.search(r"no such table:\s*(.+)$", message, re.IGNORECASE)
            if not match:
                break
            table_ref = _unquote(match.group(1).strip().split(".")[-1])
            new_table, reason = _repair_missing_table(table_ref, schema_tables)
            if not new_table:
                ops.append("skip:" + reason)
                break
            updated = _replace_identifier(current, table_ref, new_table)
            if updated == current:
                break
            ops.append(reason)
            current = updated
        else:
            break
        first = execute_sqlite(db_path, current, timeout=timeout)
        last_error = first.get("error")
        if first["ok"]:
            return current, ops, True, None
    return original, ops + ([f"failed:{last_error}"] if last_error else []), False, last_error


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Postprocess saved predictions using schema metadata.")
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tables", type=Path, default=ROOT / "data" / "test_tables.json")
    parser.add_argument("--db-root", type=Path, default=ROOT / "database" / "spider")
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--max-steps", type=int, default=4)
    args = parser.parse_args(argv)

    tables_data = json.loads(args.tables.expanduser().resolve().read_text(encoding="utf-8"))
    schemas = {item["db_id"]: _schema_tables(item) for item in tables_data}
    db_root = args.db_root.expanduser().resolve()

    records = []
    with args.predictions.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                records.append(json.loads(line))
    args.output.parent.mkdir(parents=True, exist_ok=True)

    total = 0
    before_ok = 0
    after_ok = 0
    repaired = 0
    ops_counter: Counter = Counter()
    output_records = []
    for record in records:
        total += 1
        sql = str(record.get("pred_sql") or "")
        db_id = str(record.get("db_id") or "")
        schema_tables = schemas.get(db_id, {})
        db_path = db_root / db_id / f"{db_id}.sqlite"
        new_sql, ops, executable, _err = postprocess_sql(
            sql, schema_tables, db_path, timeout=args.timeout, max_steps=args.max_steps
        )
        original_check = execute_sqlite(db_path, sql, timeout=args.timeout) if sql else {"ok": False}
        if original_check["ok"]:
            before_ok += 1
        if executable:
            after_ok += 1
        if new_sql != sql and executable:
            repaired += 1
            for op in ops:
                ops_counter[op.split(" ")[0].split(":")[0]] += 1
        out = dict(record)
        out["original_pred_sql"] = sql
        out["pred_sql"] = new_sql
        out["postprocess_applied"] = bool(new_sql != sql and executable)
        out["postprocess_ops"] = ops
        output_records.append(out)

    with args.output.open("w", encoding="utf-8") as handle:
        for record in output_records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    report = {
        "source_predictions": str(args.predictions),
        "output_predictions": str(args.output),
        "evaluated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tables_file": str(args.tables),
        "total": total,
        "executable_before": before_ok,
        "executable_after": after_ok,
        "repaired_count": repaired,
        "ops_summary": dict(ops_counter.most_common()),
    }
    report_path = args.output.parent / "postprocess_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Saved: {args.output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
