"""Phan tich dataset Spider 1.0 day du (ban phat hanh chinh thuc 2024).

Script chi dung thu vien chuan. Doc du lieu tu:
  data/{train_spider,train_others,dev,test}.json
  data/{tables,test_tables}.json
  database/spider/<db_id>/<db_id>.sqlite
va ghi ket qua vao docs/spider_1.0_stats.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DB_DIR = ROOT / "database" / "spider"
DEFAULT_OUT = ROOT / "docs" / "spider_1.0_stats.json"

SPLITS = {
    "train_spider": "train_spider.json",
    "train_others": "train_others.json",
    "dev": "dev.json",
    "test": "test.json",
}

AGG_RE = re.compile(r"\b(COUNT|SUM|AVG|MAX|MIN)\s*\(", re.I)
JOIN_RE = re.compile(r"\bJOIN\b", re.I)
WHERE_RE = re.compile(r"\bWHERE\b", re.I)
IN_RE = re.compile(r"\bIN\s*\(", re.I)
OR_RE = re.compile(r"\bOR\b", re.I)
AND_RE = re.compile(r"\bAND\b", re.I)


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    k = (len(ordered) - 1) * p / 100.0
    lo = int(k)
    hi = min(lo + 1, len(ordered) - 1)
    frac = k - lo
    return ordered[lo] * (1 - frac) + ordered[hi] * frac


def dist(values: list[float]) -> dict:
    if not values:
        return {"count": 0}
    return {
        "count": len(values),
        "mean": round(statistics.fmean(values), 2),
        "median": round(statistics.median(values), 2),
        "std": round(statistics.pstdev(values), 2),
        "p90": round(percentile(values, 90), 2),
        "p95": round(percentile(values, 95), 2),
        "min": min(values),
        "max": max(values),
    }


def normalize_question(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def query_features(example: dict) -> dict:
    q = example["query"]
    qu = q.upper()
    distinct = bool(re.search(r"\bSELECT\s+DISTINCT\b", qu))
    nested = qu.count("SELECT") > 1
    union = bool(re.search(r"\bUNION\b", qu))
    intersect = bool(re.search(r"\bINTERSECT\b", qu))
    except_ = bool(re.search(r"\bEXCEPT\b", qu))
    setop = union or intersect or except_
    has_agg = bool(AGG_RE.search(q))
    group_by = "GROUP BY" in qu
    having = "HAVING" in qu
    order_by = "ORDER BY" in qu
    limit = "LIMIT" in qu
    join = bool(JOIN_RE.search(q))
    where = bool(WHERE_RE.search(q))
    like = " LIKE " in qu
    in_ = bool(IN_RE.search(q))
    between = " BETWEEN " in qu
    exists = "EXISTS" in qu
    case = bool(re.search(r"\bCASE\b", qu))
    or_ = bool(OR_RE.search(q))
    and_ = bool(AND_RE.search(q))

    if setop:
        kind = "set_operation"
    elif nested:
        kind = "nested"
    elif join:
        kind = "join"
    elif has_agg or group_by or having:
        kind = "aggregation"
    elif order_by or limit:
        kind = "order_limit"
    else:
        kind = "simple_select"

    return {
        "distinct": distinct,
        "nested": nested,
        "union": union,
        "intersect": intersect,
        "except": except_,
        "set_operation": setop,
        "has_agg": has_agg,
        "group_by": group_by,
        "having": having,
        "order_by": order_by,
        "limit": limit,
        "join": join,
        "where": where,
        "like": like,
        "in": in_,
        "between": between,
        "exists": exists,
        "case": case,
        "or": or_,
        "and": and_,
        "kind": kind,
    }


def schema_stats(schemas: list[dict]) -> dict:
    tables, columns, pks, fks = [], [], [], []
    types = Counter()
    schema_chars, schema_ws, schema_lex = [], [], []
    sqlite_seq_dbs = 0
    for schema in schemas:
        n_tables = len(schema["table_names"])
        cols = [(tid, name) for tid, name in schema["column_names"] if tid >= 0]
        tables.append(n_tables)
        columns.append(len(cols))
        pks.append(len(schema["primary_keys"]))
        fks.append(len(schema["foreign_keys"]))
        for idx, (tid, _name) in enumerate(schema["column_names"]):
            if tid >= 0:
                types[schema["column_types"][idx]] += 1
        if any("sqlite" in t.lower() for t in schema.get("table_names_original", [])):
            sqlite_seq_dbs += 1
        lines = []
        for tid, tname in enumerate(schema["table_names"]):
            tcols = [name for ctid, name in cols if ctid == tid]
            lines.append(f"Table {tid}: {tname} | Columns: {', '.join(tcols)}")
        text = "\n".join(lines)
        schema_chars.append(len(text))
        schema_ws.append(len(text.split()))
        schema_lex.append(len(re.findall(r"\w+|[^\w\s]", text)))

    return {
        "num_databases": len(schemas),
        "tables_per_db": dist(tables),
        "columns_per_db": dist(columns),
        "columns_per_table_mean": round(
            sum(columns) / sum(tables), 2
        ) if sum(tables) else None,
        "primary_keys_per_db": dist(pks),
        "foreign_keys_per_db": dist(fks),
        "column_types": dict(sorted(types.items())),
        "sqlite_sequence_dbs": sqlite_seq_dbs,
        "schema_text_words_per_db": dist(schema_ws),
        "schema_text_lexical_tokens_per_db": dist(schema_lex),
        "schema_text_chars_per_db": dist(schema_chars),
    }


def check_sqlite(db_path: Path, timeout: float = 2.0) -> dict:
    """Kiem tra file sqlite (mo read-only) va tra ve thong tin co ban."""
    if not db_path.is_file():
        return {"ok": False, "error": "missing_file"}
    conn = None
    try:
        conn = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=2)
        conn.execute("PRAGMA query_only = ON")
        integrity = conn.execute("PRAGMA integrity_check").fetchone()
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
            if r[0] and not r[0].lower().startswith("sqlite_")
        ]
        rows = 0
        for table in tables:
            quoted = table.replace('"', '""')
            rows += conn.execute(f'SELECT count(*) FROM "{quoted}"').fetchone()[0]
        return {
            "ok": bool(integrity and integrity[0] == "ok"),
            "tables": tables,
            "rows": rows,
            "size_bytes": db_path.stat().st_size,
        }
    except sqlite3.Error as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        if conn is not None:
            conn.close()


def check_gold(db_path: Path, query: str, timeout: float = 2.0) -> tuple[bool, str | None]:
    """Thu thuc thi gold SQL (read-only, co timeout). Tra ve (ok, error)."""
    conn = None
    try:
        conn = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=1)
        conn.execute("PRAGMA query_only = ON")
        deadline = time.monotonic() + timeout
        conn.set_progress_handler(lambda: int(time.monotonic() >= deadline), 10000)
        cur = conn.execute(query)
        cur.fetchmany(101)
        return True, None
    except sqlite3.Error as exc:
        msg = str(exc)
        if time.monotonic() > 0 and "interrupted" in msg.lower():
            return False, "timeout"
        return False, msg
    finally:
        if conn is not None:
            conn.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--skip-gold", action="store_true")
    parser.add_argument("--gold-timeout", type=float, default=2.0)
    args = parser.parse_args()

    out: dict = {
        "release": {
            "name": "Spider 1.0 (official zip, Google Drive, ban 2024 co test set)",
            "source_url": "https://drive.google.com/file/d/1403EGqzIDoHMdQF4c9Bkyl7dZLZ5Wt6J/view",
            "zip_sha256": None,
            "data_files": {},
        }
    }

    # checksum zip neu con trong temp
    zip_candidates = [ROOT / "dist" / "spider_data.zip"]
    for zpath in zip_candidates:
        if zpath.is_file():
            h = hashlib.sha256()
            with open(zpath, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            out["release"]["zip_sha256"] = h.hexdigest()
            out["release"]["zip_bytes"] = zpath.stat().st_size

    for name in list(SPLITS.values()) + ["tables.json", "test_tables.json",
                                         "train_gold.sql", "dev_gold.sql",
                                         "test_gold.sql", "README.txt"]:
        p = DATA_DIR / name
        if p.is_file():
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            out["release"]["data_files"][name] = {
                "bytes": p.stat().st_size, "sha256": h,
            }

    # metadata schema
    tables_main = json.loads((DATA_DIR / "tables.json").read_text(encoding="utf-8"))
    tables_test = json.loads((DATA_DIR / "test_tables.json").read_text(encoding="utf-8"))
    main_map = {s["db_id"]: s for s in tables_main}
    test_map = {s["db_id"]: s for s in tables_test}
    merged_schemas = dict(test_map)
    for db_id, schema in main_map.items():
        merged_schemas.setdefault(db_id, schema)
    diffs = [db_id for db_id in main_map if db_id in test_map and main_map[db_id] != test_map[db_id]]
    missing_meta = sorted(set(main_map) - set(test_map))
    out["schema_metadata"] = {
        "tables_json_dbs": len(main_map),
        "test_tables_json_dbs": len(test_map),
        "union_dbs": len(merged_schemas),
        "tables_missing_from_test_tables": missing_meta,
        "schema_entries_differing_between_tables_and_test_tables": diffs,
        "all_dbs_schema": schema_stats(list(merged_schemas.values())),
        "train_dev_schema_166": schema_stats(list(main_map.values())),
    }

    # db integrity
    db_info: dict[str, dict] = {}
    for db_id in sorted(merged_schemas):
        db_path = DB_DIR / db_id / f"{db_id}.sqlite"
        info = check_sqlite(db_path)
        if info.get("ok"):
            meta = merged_schemas[db_id]
            meta_tables = {
                t.lower() for t in meta.get("table_names_original", [])
                if not t.lower().startswith("sqlite_")
            }
            actual_tables = {t.lower() for t in info["tables"]}
            info["table_set_matches_metadata"] = meta_tables == actual_tables
            info["metadata_only_tables"] = sorted(meta_tables - actual_tables)
            info["sqlite_only_tables"] = sorted(actual_tables - meta_tables)
        db_info[db_id] = info

    ok_dbs = [d for d in db_info.values() if d.get("ok")]
    mismatch = [db_id for db_id, d in db_info.items()
                if d.get("ok") and not d.get("table_set_matches_metadata", False)]
    orphan_dbs = sorted(set(db_info) - set(merged_schemas))
    out["database_files"] = {
        "expected_from_metadata": len(merged_schemas),
        "sqlite_files_found": len(list(DB_DIR.glob("*/*.sqlite"))),
        "sqlite_files_without_metadata": orphan_dbs,
        "integrity_ok": len(ok_dbs),
        "integrity_failed": {db_id: d.get("error") for db_id, d in db_info.items() if not d.get("ok")},
        "table_set_mismatch_count": len(mismatch),
        "table_set_mismatch_examples": {
            db_id: {
                "metadata_only": db_info[db_id].get("metadata_only_tables", []),
                "sqlite_only": db_info[db_id].get("sqlite_only_tables", []),
            }
            for db_id in mismatch[:10]
        },
        "total_rows_all_dbs": sum(d.get("rows", 0) for d in db_info.values()),
        "total_bytes": sum(d.get("size_bytes", 0) for d in db_info.values()),
        "rows_per_db": dist([d["rows"] for d in ok_dbs]) if ok_dbs else {"count": 0},
        "size_bytes_per_db": dist([d["size_bytes"] for d in ok_dbs]) if ok_dbs else {"count": 0},
    }

    # splits analysis
    split_stats: dict[str, dict] = {}
    all_examples: list[tuple[str, dict]] = []
    split_db_sets: dict[str, set[str]] = {}
    feature_flags = ["distinct", "nested", "union", "intersect", "except", "set_operation",
                     "has_agg", "group_by", "having", "order_by", "limit", "join",
                     "where", "like", "in", "between", "exists", "case", "or", "and"]
    kind_order = ["simple_select", "order_limit", "aggregation", "join", "nested", "set_operation"]

    for split, filename in SPLITS.items():
        data = json.loads((DATA_DIR / filename).read_text(encoding="utf-8"))
        dbs = sorted({x["db_id"] for x in data})
        split_db_sets[split] = set(dbs)
        qlens = [len(x.get("question_toks", x["question"].split())) for x in data]
        sqlens = [len(x.get("query_toks", x["query"].split())) for x in data]
        qchars = [len(x["question"]) for x in data]
        qchars_sql = [len(x["query"]) for x in data]
        kinds = Counter()
        flags = Counter()
        qwords = Counter()
        non_ascii = 0
        missing_fields = Counter()
        questions = []
        for ex in data:
            for key in ("db_id", "question", "query"):
                if not ex.get(key):
                    missing_fields[key] += 1
            feats = query_features(ex)
            kinds[feats["kind"]] += 1
            for flag in feature_flags:
                if feats[flag]:
                    flags[flag] += 1
            first = re.sub(r"[^a-z]", "", ex["question"].strip().lower().split()[0]) if ex["question"].strip() else ""
            qwords[first] += 1
            if any(ord(ch) > 127 for ch in ex["question"]):
                non_ascii += 1
            questions.append(normalize_question(ex["question"]))
            all_examples.append((split, ex))

        # duplicates / conflicts
        q_counts = Counter(questions)
        dup_q = sum(1 for c in q_counts.values() if c > 1)
        dup_q_extra = sum(c - 1 for c in q_counts.values() if c > 1)
        by_db_q = defaultdict(list)
        q_sql_pairs = Counter()
        query_pairs = Counter()
        for ex in data:
            by_db_q[(ex["db_id"], normalize_question(ex["question"]))].append(ex["query"])
            q_sql_pairs[(ex["db_id"], normalize_question(ex["question"]), ex["query"].strip())] += 1
            query_pairs[(ex["db_id"], re.sub(r"\s+", " ", ex["query"].strip()))] += 1
        conflicts = {k: v for k, v in by_db_q.items() if len(set(v)) > 1}
        # gold execution
        gold_result = None
        if not args.skip_gold:
            ok = 0
            errors = Counter()
            err_examples = []
            t0 = time.monotonic()
            for ex in data:
                db_path = DB_DIR / ex["db_id"] / f"{ex['db_id']}.sqlite"
                good, err = check_gold(db_path, ex["query"], args.gold_timeout)
                if good:
                    ok += 1
                else:
                    errors[err] += 1
                    if len(err_examples) < 10:
                        err_examples.append({
                            "db_id": ex["db_id"], "question": ex["question"],
                            "query": ex["query"], "error": err,
                        })
            gold_result = {
                "checked": len(data),
                "executable": ok,
                "executable_rate": round(100 * ok / len(data), 2) if data else None,
                "error_counts_top": errors.most_common(15),
                "error_examples": err_examples,
                "seconds": round(time.monotonic() - t0, 2),
            }

        split_stats[split] = {
            "file": filename,
            "examples": len(data),
            "databases": len(dbs),
            "examples_per_db": dist([sum(1 for x in data if x["db_id"] == db_id) for db_id in dbs]),
            "db_ids": dbs,
            "missing_required_fields": dict(missing_fields),
            "questions_with_non_ascii": non_ascii,
            "question_tokens": dist(qlens),
            "query_tokens": dist(sqlens),
            "question_chars": dist(qchars),
            "query_chars": dist(qchars_sql),
            "unique_questions_normalized": len(q_counts),
            "duplicate_question_texts": dup_q,
            "duplicate_question_extra_occurrences": dup_q_extra,
            "same_db_question_different_sql": len(conflicts),
            "same_db_question_different_sql_examples": [
                {"db_id": k[0], "question": k[1], "sqls": sorted(set(v))[:4]}
                for k, v in list(conflicts.items())[:10]
            ],
            "duplicate_db_plus_query_extra": sum(c - 1 for c in query_pairs.values() if c > 1),
            "feature_counts": {flag: flags[flag] for flag in feature_flags},
            "feature_percent": {
                flag: round(100 * flags[flag] / len(data), 2) if data else None
                for flag in feature_flags
            },
            "kind_counts": {k: kinds[k] for k in kind_order if kinds[k]},
            "kind_percent": {
                k: round(100 * kinds[k] / len(data), 2) if data else None
                for k in kind_order if kinds[k]
            },
            "question_first_word_top": qwords.most_common(15),
            "gold_execution": gold_result,
        }
        print(f"[{split}] examples={len(data)} dbs={len(dbs)} gold={gold_result['executable'] if gold_result else 'skipped'}", flush=True)

    # summary all
    n_all = len(all_examples)
    all_kinds = Counter(query_features(ex)["kind"] for _s, ex in all_examples)
    all_flags = Counter()
    for _s, ex in all_examples:
        feats = query_features(ex)
        for flag in feature_flags:
            if feats[flag]:
                all_flags[flag] += 1
    all_question_toks = [len(x.get("question_toks", x["question"].split())) for _s, x in all_examples]
    all_query_toks = [len(x.get("query_toks", x["query"].split())) for _s, x in all_examples]

    # db overlap across splits
    split_names = list(SPLITS)
    overlap = {}
    for i, a in enumerate(split_names):
        for b in split_names[i + 1:]:
            overlap[f"{a}&{b}"] = sorted(split_db_sets[a] & split_db_sets[b])
    data_db_ids = set().union(*split_db_sets.values())
    out["splits"] = split_stats
    out["all_splits"] = {
        "examples_sum": n_all,
        "unique_db_ids": len(data_db_ids),
        "db_ids_not_in_metadata": sorted(data_db_ids - set(merged_schemas)),
        "metadata_dbs_unused_by_any_split": sorted(set(merged_schemas) - data_db_ids),
        "db_overlap_between_splits": overlap,
        "feature_counts": {flag: all_flags[flag] for flag in feature_flags},
        "feature_percent": {
            flag: round(100 * all_flags[flag] / n_all, 2) if n_all else None
            for flag in feature_flags
        },
        "kind_counts": {k: all_kinds[k] for k in kind_order if all_kinds[k]},
        "kind_percent": {
            k: round(100 * all_kinds[k] / n_all, 2) if n_all else None
            for k in kind_order if all_kinds[k]
        },
        "question_tokens": dist(all_question_toks),
        "query_tokens": dist(all_query_toks),
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
