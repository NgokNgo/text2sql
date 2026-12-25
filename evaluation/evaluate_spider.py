#!/usr/bin/env python3
"""Evaluate saved Text-to-SQL predictions on Spider 1.0 test.

Metrics:
  - EM (reference): normalized SQL string exact match (case/whitespace/trailing ;).
  - SQL validity: predicted SQL executes on the matching SQLite DB read-only.
  - Execution Accuracy (EX): predicted result matches gold result.
      * If gold SQL has a top-level ORDER BY: row order must match.
      * Otherwise: compare row multisets (duplicates counted), ignore order.
      * Floats rounded to 6 decimals; columns/values must match exactly otherwise.
  - Breakdowns: by query complexity kind (gold SQL) and database; failure reasons.
  - Paired comparison between experiments (both/only A/only B/neither correct).

Default: auto-discovers experiments/outputs/*/*/spider_test/t4/predictions.jsonl,
writes evaluation/spider_test_metrics.json + .md and per-example details next to
each predictions.jsonl (evaluation_details.jsonl).

Run:
  python evaluation/evaluate_spider.py
  python evaluation/evaluate_spider.py --prediction b0_direct=path/to/predictions.jsonl ...
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from scripts.analyze_spider import query_features
except Exception:  # pragma: no cover - fallback if scripts layout changes
    query_features = None

DEFAULT_DB_ROOT = ROOT / "database" / "spider"
DEFAULT_OUT_JSON = ROOT / "evaluation" / "spider_test_metrics.json"
DEFAULT_OUT_MD = ROOT / "evaluation" / "spider_test_metrics.md"
KIND_ORDER = ["simple_select", "order_limit", "aggregation", "join", "nested", "set_operation"]

DENY_FUNCTIONS = frozenset({
    "load_extension", "readfile", "writefile", "edit", "fts3_tokenizer",
})

_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
}
if hasattr(sqlite3, "SQLITE_RECURSIVE"):
    _ALLOWED_ACTIONS.add(sqlite3.SQLITE_RECURSIVE)


def _authorizer(action, arg1, arg2, db_name, source):
    if action in _ALLOWED_ACTIONS:
        if action == sqlite3.SQLITE_FUNCTION and str(arg2 or "").lower() in DENY_FUNCTIONS:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def normalize_sql_text(sql: str) -> str:
    text = (sql or "").strip()
    text = re.sub(r";+\s*$", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip().lower()


def has_top_level_order_by(sql: str) -> bool:
    """Detect ORDER BY at paren depth 0, outside quotes and comments."""
    depth = 0
    i = 0
    n = len(sql)
    in_single = in_double = in_backtick = False
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if in_single:
            if ch == "'" and nxt == "'":
                i += 2
                continue
            if ch == "'":
                in_single = False
            i += 1
            continue
        if in_double:
            if ch == '"' and nxt == '"':
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue
        if in_backtick:
            if ch == "`":
                in_backtick = False
            i += 1
            continue
        if ch == "-" and nxt == "-":
            nl = sql.find("\n", i + 2)
            i = n if nl < 0 else nl + 1
            continue
        if ch == "/" and nxt == "*":
            end = sql.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        if ch == "'":
            in_single = True
        elif ch == '"':
            in_double = True
        elif ch == "`":
            in_backtick = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and ch.isalpha():
            j = i
            while j < n and (sql[j].isalnum() or sql[j] == "_"):
                j += 1
            if sql[i:j].upper() == "ORDER":
                k = j
                while k < n and sql[k].isspace():
                    k += 1
                if sql[k:k + 2].upper() == "BY" and (
                    k + 2 >= n or not (sql[k + 2].isalnum() or sql[k + 2] == "_")
                ):
                    return True
            i = j - 1
        i += 1
    return False


def canonical_value(value):
    if value is None:
        return ("null", None)
    if isinstance(value, bool):
        return ("int", 1 if value else 0)
    if isinstance(value, int):
        return ("int", value)
    if isinstance(value, float):
        if math.isnan(value):
            return ("float", "nan")
        if math.isinf(value):
            return ("float", "inf" if value > 0 else "-inf")
        rounded = round(value, 6)
        if rounded == 0:
            rounded = 0.0
        return ("float", rounded)
    if isinstance(value, str):
        return ("str", value)
    if isinstance(value, bytes):
        return ("bytes", value.hex())
    return ("other", repr(value))


def canonical_rows(rows) -> list[tuple]:
    return [tuple(canonical_value(cell) for cell in row) for row in rows]


def classify_exec_error(message: str) -> str:
    if not message:
        return "unknown"
    if message == "empty_sql":
        return "empty_sql"
    if message == "timeout":
        return "timeout"
    low = message.lower()
    if "no such table" in low:
        return "no_such_table"
    if "no such column" in low:
        return "no_such_column"
    if "syntax error" in low:
        return "syntax_error"
    if "not authorized" in low:
        return "not_authorized"
    if "interrupted" in low:
        return "timeout"
    return "other_error"


def execute_sqlite(db_path: Path, sql: str, timeout: float = 10.0) -> dict:
    if not isinstance(sql, str) or not sql.strip():
        return {"ok": False, "rows": None, "error": "empty_sql", "error_type": "empty_sql"}
    if not db_path.is_file():
        return {"ok": False, "rows": None, "error": f"missing_db:{db_path}",
                "error_type": "missing_db"}
    conn = None
    deadline = None
    try:
        conn = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=2)
        conn.execute("PRAGMA query_only = ON")
        try:
            conn.enable_load_extension(False)
        except AttributeError:
            pass
        conn.set_authorizer(_authorizer)
        deadline = time.monotonic() + timeout
        conn.set_progress_handler(lambda: int(time.monotonic() >= deadline), 10000)
        cursor = conn.execute(sql)
        rows = cursor.fetchall()
        return {"ok": True, "rows": rows, "error": None, "error_type": None}
    except sqlite3.Error as exc:
        message = str(exc)
        timed_out = (
            deadline is not None
            and time.monotonic() >= deadline
            and "interrupted" in message.lower()
        )
        if timed_out:
            message = "timeout"
        return {"ok": False, "rows": None, "error": message,
                "error_type": classify_exec_error(message)}
    except (sqlite3.Warning, UnicodeError, ValueError, OverflowError) as exc:
        message = str(exc)
        return {"ok": False, "rows": None, "error": message,
                "error_type": classify_exec_error(message)}
    finally:
        if conn is not None:
            conn.close()


def results_match(gold_rows, pred_rows, *, order_sensitive: bool) -> tuple[bool, str | None]:
    gold_norm = canonical_rows(gold_rows)
    pred_norm = canonical_rows(pred_rows)
    if len(gold_norm) != len(pred_norm):
        return False, "row_count_mismatch"
    if gold_norm and pred_norm and len(gold_norm[0]) != len(pred_norm[0]):
        return False, "column_count_mismatch"
    if order_sensitive:
        same = gold_norm == pred_norm
    else:
        same = Counter(gold_norm) == Counter(pred_norm)
    if same:
        return True, None
    return False, "value_mismatch"


def percent(count: int, total: int) -> float | None:
    return round(100.0 * count / total, 2) if total else None


def mean_or_none(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def discover_predictions() -> dict[str, Path]:
    outputs = ROOT / "experiments" / "outputs"
    found: dict[str, Path] = {}
    for path in sorted(outputs.glob("*/*/*/t4/predictions.jsonl")):
        try:
            rel = path.relative_to(outputs)
        except ValueError:
            continue
        exp_name = rel.parts[0]
        found[exp_name] = path
    return found


def load_predictions(path: Path) -> list[dict]:
    records: list[dict] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"JSONL loi tai {path}:{line_number}: {exc}") from exc
            records.append(item)
    return records


def evaluate_experiment(
    name: str,
    pred_path: Path,
    examples: list[dict],
    predictions_by_id: dict[str, dict],
    db_root: Path,
    timeout: float,
    progress_every: int = 250,
) -> tuple[dict, list[dict]]:
    details: list[dict] = []
    started = time.monotonic()

    for index, item in enumerate(examples, start=1):
        record = predictions_by_id[str(item["id"])]
        gold_sql = str(item.get("gold_sql") or record.get("gold_sql") or "")
        pred_sql = str(record.get("pred_sql") or "")
        db_id = str(item["db_id"])
        db_path = db_root / db_id / f"{db_id}.sqlite"
        order_sensitive = has_top_level_order_by(gold_sql)
        kind = "unknown"
        if query_features is not None:
            try:
                kind = query_features({"query": gold_sql})["kind"]
            except Exception:
                kind = "unknown"

        gold_exec = item["gold_result"]
        gold_ok = gold_exec["ok"]
        pred_exec = execute_sqlite(db_path, pred_sql, timeout=timeout)

        ex_match = False
        pred_error_type = None
        mismatch_type = None
        if pred_exec["ok"] and gold_ok:
            ex_match, mismatch_type = results_match(
                gold_exec["rows"], pred_exec["rows"], order_sensitive=order_sensitive
            )
        elif not pred_exec["ok"]:
            pred_error_type = pred_exec["error_type"]
        elif not gold_ok:
            pred_error_type = "gold_error"

        gold_rows_raw = gold_exec.get("rows") if gold_ok else None
        pred_rows_raw = pred_exec.get("rows") if pred_exec["ok"] else None
        gold_row_count = len(gold_rows_raw) if gold_ok and gold_rows_raw is not None else None
        pred_row_count = len(pred_rows_raw) if pred_exec["ok"] and pred_rows_raw is not None else None
        ex_match = bool(ex_match)
        em_match = bool(gold_sql and pred_sql and normalize_sql_text(gold_sql) == normalize_sql_text(pred_sql))
        detail = {
            "id": str(record["id"]),
            "experiment": name,
            "db_id": db_id,
            "question": record.get("question") or item.get("question"),
            "gold_sql": gold_sql,
            "pred_sql": pred_sql,
            "kind": kind,
            "order_sensitive": order_sensitive,
            "parse_ok": bool(record.get("parse_ok", False)),
            "finish_reason": record.get("finish_reason"),
            "truncated": record.get("finish_reason") == "length",
            "prompt_tokens": record.get("prompt_tokens"),
            "output_tokens": record.get("output_tokens"),
            "latency_ms": record.get("latency_ms"),
            "gold_executable": bool(gold_ok),
            "gold_error": gold_exec.get("error"),
            "gold_row_count": gold_row_count,
            "pred_row_count": pred_row_count,
            "pred_executable": bool(pred_exec["ok"]),
            "pred_error": pred_exec.get("error"),
            "pred_error_type": pred_error_type,
            "em_match": em_match,
            "ex_match": ex_match,
            "mismatch_type": mismatch_type,
        }
        details.append(detail)
        if progress_every and index % progress_every == 0:
            print(f"[{name}] {index}/{len(examples)} ({time.monotonic() - started:.1f}s)",
                  file=sys.stderr, flush=True)

    total = len(details)
    gold_executable = sum(1 for d in details if d["gold_executable"])
    pred_executable = sum(1 for d in details if d["pred_executable"])
    em_count = sum(1 for d in details if d["em_match"])
    ex_count = sum(1 for d in details if d["ex_match"])
    truncated = sum(1 for d in details if d["truncated"])
    parse_ok = sum(1 for d in details if d["parse_ok"])

    error_counter = Counter(
        d["pred_error_type"] for d in details if d["pred_error_type"] is not None
    )
    mismatch_counter = Counter(
        d["mismatch_type"] for d in details if d["mismatch_type"] is not None
    )
    message_counter = Counter(
        d["pred_error"] for d in details if d["pred_error"]
    )

    def summarize_group(items: list[dict]) -> dict:
        n = len(items)
        valid = sum(1 for d in items if d["pred_executable"])
        ex = sum(1 for d in items if d["ex_match"])
        em = sum(1 for d in items if d["em_match"])
        trunc = sum(1 for d in items if d["truncated"])
        return {
            "total": n,
            "pred_executable": valid,
            "sql_validity_percent": percent(valid, n),
            "ex_count": ex,
            "ex_percent": percent(ex, n),
            "em_count": em,
            "em_percent": percent(em, n),
            "truncated": trunc,
            "truncated_percent": percent(trunc, n),
        }

    by_kind = {}
    for kind in KIND_ORDER:
        items = [d for d in details if d["kind"] == kind]
        if items:
            by_kind[kind] = summarize_group(items)
    unknown_items = [d for d in details if d["kind"] == "unknown"]
    if unknown_items:
        by_kind["unknown"] = summarize_group(unknown_items)

    by_db = {}
    for db_id in sorted({d["db_id"] for d in details}):
        by_db[db_id] = summarize_group([d for d in details if d["db_id"] == db_id])

    truncated_ex = sum(1 for d in details if d["truncated"] and d["ex_match"])
    gold_empty_items = [d for d in details if d.get("gold_row_count") == 0]
    gold_nonempty_items = [
        d for d in details
        if isinstance(d.get("gold_row_count"), int) and d["gold_row_count"] > 0
    ]
    ex_on_empty_gold = sum(1 for d in gold_empty_items if d["ex_match"])
    ex_on_nonempty_gold = sum(1 for d in gold_nonempty_items if d["ex_match"])
    prompt_tokens = [d["prompt_tokens"] for d in details if isinstance(d["prompt_tokens"], (int, float))]
    output_tokens = [d["output_tokens"] for d in details if isinstance(d["output_tokens"], (int, float))]
    latency = [d["latency_ms"] for d in details if isinstance(d["latency_ms"], (int, float))]

    aggregate = {
        "total": total,
        "gold_executable": gold_executable,
        "pred_executable": pred_executable,
        "sql_validity_count": pred_executable,
        "sql_validity_percent": percent(pred_executable, total),
        "parse_ok_count": parse_ok,
        "parse_ok_percent": percent(parse_ok, total),
        "em_count": em_count,
        "em_percent": percent(em_count, total),
        "ex_count": ex_count,
        "ex_percent": percent(ex_count, total),
        "truncated_count": truncated,
        "truncated_percent": percent(truncated, total),
        "truncated_ex_count": truncated_ex,
        "gold_empty_result_count": len(gold_empty_items),
        "ex_count_gold_empty": ex_on_empty_gold,
        "ex_percent_gold_empty": percent(ex_on_empty_gold, len(gold_empty_items)),
        "ex_count_gold_nonempty": ex_on_nonempty_gold,
        "ex_percent_gold_nonempty": percent(ex_on_nonempty_gold, len(gold_nonempty_items)),
        "pred_error_count": sum(error_counter.values()),
        "mismatch_count": sum(mismatch_counter.values()),
        "error_types": dict(error_counter.most_common()),
        "mismatch_types": dict(mismatch_counter.most_common()),
        "error_messages_top": [[msg, count] for msg, count in message_counter.most_common(15)],
        "by_kind": by_kind,
        "by_db": by_db,
        "usage": {
            "prompt_tokens_mean": mean_or_none(prompt_tokens),
            "output_tokens_mean": mean_or_none(output_tokens),
            "latency_ms_mean": mean_or_none(latency),
            "latency_total_seconds": round(sum(latency) / 1000.0, 1) if latency else None,
        },
        "predictions_file": str(pred_path),
    }
    print(
        f"[{name}] done: total={total} EM={em_count} ({aggregate['em_percent']}%) "
        f"EX={ex_count} ({aggregate['ex_percent']}%) validity={pred_executable} "
        f"({aggregate['sql_validity_percent']}%) in {time.monotonic() - started:.1f}s",
        file=sys.stderr, flush=True,
    )
    return aggregate, details


def fetch_gold_results(items: list[dict], db_root: Path, timeout: float) -> None:
    """Execute gold SQL once per example, attaching result to item dict."""
    started = time.monotonic()
    for idx, item in enumerate(items, start=1):
        db_id = str(item["db_id"])
        db_path = db_root / db_id / f"{db_id}.sqlite"
        item["gold_result"] = execute_sqlite(db_path, str(item.get("gold_sql") or ""), timeout=timeout)
        if idx % 500 == 0:
            print(f"[gold] {idx}/{len(items)} ({time.monotonic() - started:.1f}s)",
                  file=sys.stderr, flush=True)
    ok = sum(1 for item in items if item["gold_result"]["ok"])
    print(f"[gold] executable {ok}/{len(items)} ({time.monotonic() - started:.1f}s)",
          file=sys.stderr, flush=True)


def render_markdown(result: dict) -> str:
    meta = result["meta"]
    exps = result["experiments"]
    names = list(exps.keys())
    lines: list[str] = []
    lines.append("# Spider 1.0 test – baseline metrics")
    lines.append("")
    lines.append(f"- **Dataset:** `{meta['dataset']}` – {meta['num_examples']:,} câu "
                 f"(gold executable: {meta['gold_executable']}/{meta['num_examples']})")
    lines.append(f"- **Experiments:** " + ", ".join(
        f"`{name}` ({exps[name].get('model') or '?'}, prompt `{exps[name].get('prompt') or '?'}`)"
        for name in names
    ))
    lines.append(f"- **Evaluated at (UTC):** {meta['evaluated_at_utc']}")
    lines.append("")
    lines.append("## Định nghĩa metric")
    lines.append("")
    lines.append("- **EM (reference):** normalized SQL string exact match "
                 "(lowercase, gộp whitespace, bỏ dấu `;` cuối).")
    lines.append("- **SQL validity:** SQL dự đoán thực thi được trên SQLite DB tương ứng "
                 "(read-only, authorizer chỉ cho SELECT/READ/FUNCTION, timeout).")
    lines.append("- **Execution Accuracy (EX):** kết quả thực thi của SQL dự đoán khớp gold SQL. "
                 "Nếu gold SQL có `ORDER BY` top-level thì so khớp thứ tự dòng; nếu không thì so "
                 "multiset các dòng (không phân biệt thứ tự). Float làm tròn 6 chữ số; số cột và "
                 "giá trị phải khớp.")
    lines.append("")

    # Main metrics table
    lines.append("## Kết quả tổng quan")
    lines.append("")
    header = ["Experiment", "Total", "EM (ref)", "EX (main)", "SQL validity", "Truncated", "Errors"]
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "|".join(["---"] * len(header)) + "|")
    for name in names:
        e = exps[name]
        lines.append(
            f"| `{name}` | {e['total']:,} | {e['em_count']:,} ({e['em_percent']}%) | "
            f"**{e['ex_count']:,} ({e['ex_percent']}%)** | "
            f"{e['pred_executable']:,} ({e['sql_validity_percent']}%) | "
            f"{e['truncated_count']} ({e['truncated_percent']}%) | {e['pred_error_count']} |"
        )
    lines.append("")
    lines.append("**Lưu ý về kết quả rỗng (empty result):** EX tính cả các câu mà cả gold và prediction "
                 "đều trả về 0 dòng. Số liệu tách riêng:")
    lines.append("")
    lines.append("| Experiment | Gold rỗng | EX đúng trên gold rỗng | Gold không rỗng | EX đúng trên gold không rỗng |")
    lines.append("|---|---:|---:|---:|---:|")
    for name in names:
        e = exps[name]
        lines.append(
            f"| `{name}` | {e['gold_empty_result_count']} | "
            f"{e['ex_count_gold_empty']} ({e['ex_percent_gold_empty']}%) | "
            f"{e['total'] - e['gold_empty_result_count']} | "
            f"{e['ex_count_gold_nonempty']} ({e['ex_percent_gold_nonempty']}%) |"
        )
    lines.append("")
    lines.append("| Experiment | Parse OK | Prompt tokens (mean) | Output tokens (mean) | Latency/câu (ms) | Tổng thời gian generate (s) |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for name in names:
        e = exps[name]
        u = e["usage"]
        lines.append(
            f"| `{name}` | {e['parse_ok_count']:,} ({e['parse_ok_percent']}%) | "
            f"{u['prompt_tokens_mean']} | {u['output_tokens_mean']} | {u['latency_ms_mean']} | "
            f"{u['latency_total_seconds']} |"
        )
    lines.append("")

    # Comparison
    comparison = result.get("comparison")
    if comparison and len(names) == 2:
        a, b = names
        c = comparison
        lines.append("## So sánh cặp (EX)")
        lines.append("")
        lines.append("| | Số câu | Tỉ lệ |")
        lines.append("|---|---:|---:|")
        lines.append(f"| Cả hai đúng | {c['both_correct']} | {percent(c['both_correct'], c['total'])}% |")
        lines.append(f"| Chỉ `{a}` đúng | {c['only_first']} | {percent(c['only_first'], c['total'])}% |")
        lines.append(f"| Chỉ `{b}` đúng | {c['only_second']} | {percent(c['only_second'], c['total'])}% |")
        lines.append(f"| Cả hai sai | {c['neither']} | {percent(c['neither'], c['total'])}% |")
        lines.append(f"| Chênh EX (`{b}` − `{a}`) | | {c['delta_ex_pp']:+.2f} pp |")
        lines.append(f"| Chênh EM (`{b}` − `{a}`) | | {c['delta_em_pp']:+.2f} pp |")
        lines.append("")

    # By kind
    lines.append("## Breakdown theo nhóm truy vấn (phân loại gold SQL)")
    lines.append("")
    kinds = []
    for name in names:
        for kind in exps[name]["by_kind"]:
            if kind not in kinds:
                kinds.append(kind)
    header = ["Kind", "Questions"] + [f"`{name}` EX" for name in names] + [f"`{name}` EM" for name in names]
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "|".join(["---"] + ["---:"] * (len(header) - 1)) + "|")
    for kind in kinds:
        total = max((exps[name]["by_kind"].get(kind, {}).get("total", 0) for name in names), default=0)
        cells = [f"`{kind}`", str(total)]
        for name in names:
            e = exps[name]["by_kind"].get(kind)
            cells.append(f"{e['ex_percent']}% ({e['ex_count']}/{e['total']})" if e else "—")
        for name in names:
            e = exps[name]["by_kind"].get(kind)
            cells.append(f"{e['em_percent']}% ({e['em_count']}/{e['total']})" if e else "—")
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")

    # Errors
    lines.append("## Phân tích lỗi")
    lines.append("")
    for name in names:
        e = exps[name]
        lines.append(f"### `{name}`")
        lines.append("")
        lines.append(f"- SQL không thực thi được: **{e['pred_error_count']}** / {e['total']}")
        if e["error_types"]:
            lines.append("  - Theo loại: " + ", ".join(f"`{k}`={v}" for k, v in e["error_types"].items()))
        if e["error_messages_top"]:
            top = e["error_messages_top"][:5]
            lines.append("  - Message phổ biến: " + "; ".join(
                f"`{str(msg)[:100]}` ×{count}" for msg, count in top
            ))
        lines.append(f"- Thực thi được nhưng kết quả sai: **{e['mismatch_count']}** "
                     f"(" + ", ".join(f"`{k}`={v}" for k, v in e["mismatch_types"].items()) + ")")
        lines.append(f"- Bị cắt do `max_new_tokens`: **{e['truncated_count']}** câu "
                     f"(EX đúng ở {e['truncated_ex_count']}/{e['truncated_count']})")
        lines.append("")

    # Per-db (compact table)
    all_dbs = sorted({db for name in names for db in exps[name]["by_db"]})
    if all_dbs:
        lines.append("## Breakdown theo database")
        lines.append("")
        header = ["Database", "Questions"] + [f"`{name}` EX" for name in names] + [f"`{name}` EM" for name in names]
        lines.append("| " + " | ".join(header) + " |")
        lines.append("|" + "|".join(["---"] + ["---:"] * (len(header) - 1)) + "|")
        for db in all_dbs:
            total = max((exps[name]["by_db"].get(db, {}).get("total", 0) for name in names), default=0)
            cells = [f"`{db}`", str(total)]
            for name in names:
                e = exps[name]["by_db"].get(db)
                cells.append(f"{e['ex_percent']}% ({e['ex_count']}/{e['total']})" if e else "—")
            for name in names:
                e = exps[name]["by_db"].get(db)
                cells.append(f"{e['em_percent']}% ({e['em_count']}/{e['total']})" if e else "—")
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")

    # Example failures
    examples = result.get("failure_examples", {})
    if examples:
        lines.append("## Ví dụ lỗi tiêu biểu")
        lines.append("")
        for name, items in examples.items():
            if not items:
                continue
            lines.append(f"### `{name}`")
            lines.append("")
            for item in items:
                lines.append(f"- `{item['id']}` (`{item['db_id']}`): {str(item.get('question') or '')[:180]}")
                lines.append(f"  - Gold: `{str(item.get('gold_sql') or '')[:250]}`")
                lines.append(f"  - Pred: `{str(item.get('pred_sql') or '')[:250]}`")
                if item.get("pred_error"):
                    lines.append(f"  - Error: `{str(item['pred_error'])[:200]}`")
                else:
                    lines.append(f"  - Mismatch: `{item.get('mismatch_type')}`")
            lines.append("")

    lines.append("## Ghi chú")
    lines.append("")
    lines.append("- Kết quả chi tiết từng câu nằm cạnh `predictions.jsonl` của mỗi experiment: "
                 "`evaluation_details_<experiment>.jsonl`.")
    lines.append("- Metric JSON đầy đủ (kể cả per-DB) ở `evaluation/spider_test_metrics.json`.")
    lines.append("- Đây là zero-shot base model (không adapter, không fine-tune) trên Spider 1.0 test.")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate Spider text-to-SQL predictions.")
    parser.add_argument(
        "--prediction", action="append", default=[],
        metavar="NAME=PATH",
        help="Experiment prediction JSONL; co the lap lai. Bo trong de auto-discover.",
    )
    parser.add_argument("--db-root", type=Path, default=DEFAULT_DB_ROOT)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--timeout", type=float, default=10.0, help="Timeout moi query (giay).")
    parser.add_argument("--no-details", action="store_true", help="Khong ghi evaluation_details.jsonl.")
    args = parser.parse_args(argv)

    if args.prediction:
        pred_map: dict[str, Path] = {}
        for spec in args.prediction:
            if "=" not in spec:
                print(f"[error] --prediction phai co dang NAME=PATH: {spec}", file=sys.stderr)
                return 1
            name, raw_path = spec.split("=", 1)
            pred_map[name.strip()] = Path(raw_path).expanduser().resolve()
    else:
        pred_map = discover_predictions()
    if not pred_map:
        print("[error] Khong tim thay predictions.jsonl nao.", file=sys.stderr)
        return 2

    db_root = args.db_root.expanduser().resolve()
    experiments_data: dict[str, dict[str, dict]] = {}
    all_ids: set[str] = set()
    model_info: dict[str, dict] = {}
    for name, path in pred_map.items():
        if not path.is_file():
            print(f"[error] Khong thay predictions: {path}", file=sys.stderr)
            return 2
        records = load_predictions(path)
        by_id = {str(record["id"]): record for record in records}
        if len(by_id) != len(records):
            print(f"[warn] {name}: co id trung trong {path}", file=sys.stderr)
        experiments_data[name] = by_id
        all_ids.update(by_id)
        # metadata from predictions / run summary
        first = next(iter(by_id.values())) if by_id else {}
        model_info[name] = {
            "model": first.get("model"),
            "prompt": first.get("prompt"),
            "dataset": first.get("dataset"),
            "predictions_file": str(path),
        }
        summary_path = path.parent / "summary.json"
        if summary_path.is_file():
            try:
                summary = json.loads(summary_path.read_text(encoding="utf-8"))
                model_info[name]["summary"] = summary
                model_info[name]["model"] = model_info[name].get("model") or summary.get("model")
                model_info[name]["prompt"] = model_info[name].get("prompt") or summary.get("prompt")
            except (OSError, json.JSONDecodeError):
                pass

    # Build canonical item list (prefer predictions ids, sorted by index when available)
    ordered_ids = []
    for name, by_id in experiments_data.items():
        for id_ in by_id:
            if id_ not in ordered_ids:
                ordered_ids.append(id_)
    first_name = next(iter(experiments_data))
    first_records = experiments_data[first_name]

    items: list[dict] = []
    for id_ in ordered_ids:
        rec = first_records.get(id_)
        if rec is None:
            # find in other experiment
            for name, by_id in experiments_data.items():
                if id_ in by_id:
                    rec = by_id[id_]
                    break
        if rec is None:
            continue
        items.append({
            "id": id_,
            "db_id": rec.get("db_id"),
            "index": rec.get("index"),
            "question": rec.get("question"),
            "gold_sql": rec.get("gold_sql") or "",
        })
    items.sort(key=lambda item: (item.get("index") if isinstance(item.get("index"), int) else 10**9, item["id"]))

    print(f"Loaded {len(items)} examples, experiments={list(pred_map)}", file=sys.stderr, flush=True)
    fetch_gold_results(items, db_root, timeout=args.timeout)
    gold_executable = sum(1 for item in items if item["gold_result"]["ok"])

    results: dict[str, dict] = {}
    details_all: dict[str, list[dict]] = {}
    for name, by_id in experiments_data.items():
        examples_for_exp = [item for item in items if item["id"] in by_id]
        if len(examples_for_exp) != len(by_id):
            print(f"[warn] {name}: {len(examples_for_exp)} items co gold vs {len(by_id)} predictions",
                  file=sys.stderr)
        summary, details = evaluate_experiment(
            name, pred_map[name], examples_for_exp, by_id, db_root, timeout=args.timeout
        )
        summary.update(model_info[name])
        results[name] = summary
        details_all[name] = details
        if not args.no_details:
            detail_slug = re.sub(r"[^A-Za-z0-9._-]+", "_", name)
            detail_path = pred_map[name].parent / f"evaluation_details_{detail_slug}.jsonl"
            with detail_path.open("w", encoding="utf-8") as handle:
                for detail in details:
                    handle.write(json.dumps(detail, ensure_ascii=False) + "\n")
            print(f"[details] {detail_path}", file=sys.stderr, flush=True)

    names = list(results)
    comparison = None
    if len(names) == 2:
        a, b = names
        det_a = {d["id"]: d for d in details_all[a]}
        det_b = {d["id"]: d for d in details_all[b]}
        common = [item["id"] for item in items if item["id"] in det_a and item["id"] in det_b]
        both = sum(1 for id_ in common if det_a[id_]["ex_match"] and det_b[id_]["ex_match"])
        only_a = sum(1 for id_ in common if det_a[id_]["ex_match"] and not det_b[id_]["ex_match"])
        only_b = sum(1 for id_ in common if not det_a[id_]["ex_match"] and det_b[id_]["ex_match"])
        neither = len(common) - both - only_a - only_b
        comparison = {
            "first": a,
            "second": b,
            "total": len(common),
            "both_correct": both,
            "only_first": only_a,
            "only_second": only_b,
            "neither": neither,
            "delta_ex_pp": round(results[b]["ex_percent"] - results[a]["ex_percent"], 2),
            "delta_em_pp": round(results[b]["em_percent"] - results[a]["em_percent"], 2),
            "examples_only_first": [
                {
                    "id": id_,
                    "db_id": det_a[id_]["db_id"],
                    "question": det_a[id_]["question"],
                    "gold_sql": det_a[id_]["gold_sql"],
                    "pred_sql_a": det_a[id_]["pred_sql"],
                    "pred_sql_b": det_b[id_]["pred_sql"],
                    "error_b": det_b[id_].get("pred_error") or det_b[id_].get("mismatch_type"),
                }
                for id_ in common if det_a[id_]["ex_match"] and not det_b[id_]["ex_match"]
            ][:10],
            "examples_only_second": [
                {
                    "id": id_,
                    "db_id": det_b[id_]["db_id"],
                    "question": det_b[id_]["question"],
                    "gold_sql": det_b[id_]["gold_sql"],
                    "pred_sql_a": det_a[id_]["pred_sql"],
                    "pred_sql_b": det_b[id_]["pred_sql"],
                    "error_a": det_a[id_].get("pred_error") or det_a[id_].get("mismatch_type"),
                }
                for id_ in common if not det_a[id_]["ex_match"] and det_b[id_]["ex_match"]
            ][:10],
        }

    failure_examples: dict[str, list[dict]] = {}
    for name in names:
        failures = [d for d in details_all[name] if not d["ex_match"]]
        failures.sort(key=lambda d: (0 if not d["pred_executable"] else 1, d["id"]))
        failure_examples[name] = [
            {
                "id": d["id"],
                "db_id": d["db_id"],
                "question": d["question"],
                "gold_sql": d["gold_sql"],
                "pred_sql": d["pred_sql"],
                "pred_error": d["pred_error"],
                "mismatch_type": d["mismatch_type"],
                "kind": d["kind"],
            }
            for d in failures[:8]
        ]

    result = {
        "meta": {
            "dataset": next((info.get("dataset") for info in model_info.values() if info.get("dataset")), "spider_test"),
            "num_examples": len(items),
            "gold_executable": gold_executable,
            "db_root": str(db_root),
            "evaluated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "query_timeout_seconds": args.timeout,
            "definitions": {
                "em": "normalized SQL string exact match: lowercase, collapse whitespace, strip trailing semicolons",
                "sql_validity": "predicted SQL executes on matching SQLite DB read-only with authorizer SELECT/READ/FUNCTION and timeout",
                "execution_accuracy": "result comparison: order-sensitive iff gold SQL has top-level ORDER BY; otherwise row multiset; floats rounded 6 decimals; column count and values must match",
            },
        },
        "experiments": results,
        "comparison": comparison,
        "failure_examples": failure_examples,
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    report = render_markdown(result)
    args.out_md.parent.mkdir(parents=True, exist_ok=True)
    args.out_md.write_text(report, encoding="utf-8")
    print(f"[saved] {args.out_json}", file=sys.stderr)
    print(f"[saved] {args.out_md}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
