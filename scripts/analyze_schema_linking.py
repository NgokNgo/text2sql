#!/usr/bin/env python3
"""Thong ke muc do giam schema context cua schema linking tren dataset test."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.config import resolve_experiment
from experiments.dataset import load_examples
from experiments.schema_linking import PromptContextBuilder


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="exp_b2_schema_linked")
    parser.add_argument("--out-json", type=Path, default=ROOT / "docs" / "schema_linking_analysis.json")
    parser.add_argument("--out-md", type=Path, default=ROOT / "docs" / "schema_linking_analysis.md")
    args = parser.parse_args()

    cfg = resolve_experiment(args.config)
    examples, tables_map, _db_root = load_examples(cfg["dataset"])
    builder = PromptContextBuilder(tables_map, cfg.get("schema_linking"))

    sel_tables, sel_cols = [], []
    full_tables, full_cols = [], []
    fallbacks = 0
    table_dist: dict[int, int] = {}
    examples_info = []
    for ex in examples:
        info = builder.link(ex.db_id, ex.question)
        sel_tables.append(info["selected_table_count"])
        sel_cols.append(info["selected_column_count"])
        full_tables.append(info["total_tables"])
        full_cols.append(info["total_columns"])
        fallbacks += int(bool(info["fallback_used"]))
        table_dist[info["selected_table_count"]] = table_dist.get(info["selected_table_count"], 0) + 1
        examples_info.append({
            "id": ex.id,
            "db_id": ex.db_id,
            "question": ex.question,
            "selected_tables": info["selected_tables"],
            "selected_column_count": info["selected_column_count"],
            "total_tables": info["total_tables"],
            "total_columns": info["total_columns"],
            "fallback_used": info["fallback_used"],
        })

    def mean(values):
        return round(statistics.fmean(values), 2) if values else 0.0

    reduction_tables = round(100 * (1 - sum(sel_tables) / max(1, sum(full_tables))), 2)
    reduction_cols = round(100 * (1 - sum(sel_cols) / max(1, sum(full_cols))), 2)
    result = {
        "experiment": cfg["experiment"]["name"],
        "dataset": cfg["dataset"]["name"],
        "examples": len(examples),
        "fallback_count": fallbacks,
        "fallback_percent": round(100 * fallbacks / max(1, len(examples)), 2),
        "tables_per_question": {
            "selected_mean": mean(sel_tables), "full_mean": mean(full_tables),
            "reduction_percent": reduction_tables,
        },
        "columns_per_question": {
            "selected_mean": mean(sel_cols), "full_mean": mean(full_cols),
            "reduction_percent": reduction_cols,
        },
        "selected_table_distribution": {str(k): table_dist[k] for k in sorted(table_dist)},
        "examples_sample": examples_info[:20],
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# Schema linking (B2) – thống kê mức giảm context",
        "",
        f"- Dataset: `{result['dataset']}` – {result['examples']:,} câu",
        f"- Cấu hình: `experiments/configs/exp_b2_schema_linked.yaml` "
        f"(max_tables={cfg['schema_linking'].get('max_tables')}, "
        f"max_columns_per_table={cfg['schema_linking'].get('max_columns_per_table')}, "
        f"small_table_columns={cfg['schema_linking'].get('small_table_columns')}, "
        f"fk_bridge_hops={cfg['schema_linking'].get('fk_bridge_hops')})",
        f"- Fallback full schema (không match được token nào): **{fallbacks}** câu "
        f"({result['fallback_percent']}%)",
        "",
        "| Chỉ số / câu hỏi | Full schema | Linked schema | Giảm |",
        "|---|---:|---:|---:|",
        f"| Số bảng | {mean(full_tables)} | {mean(sel_tables)} | **{reduction_tables}%** |",
        f"| Số cột | {mean(full_cols)} | {mean(sel_cols)} | **{reduction_cols}%** |",
        "",
        "Phân bố số bảng được chọn / câu hỏi:",
        "",
        "| Số bảng | Số câu |",
        "|---:|---:|",
    ]
    for k, v in sorted(table_dist.items()):
        lines.append(f"| {k} | {v} |")
    lines.append("")
    lines.append("Token prompt (tokenizer Qwen2.5-Coder-3B-Instruct, test 2,147 câu): "
                 "B2 linked mean **235.48**, p95 **385**, max **419** "
                 "(so với B0 full schema: mean 336.54, p95 900.7, max 924; giảm ~30% token input). "
                 "Chi tiết xem `docs/length_stats/b2_schema_linked__qwen2.5-coder-3b__spider_test.md`.")
    lines.append("")
    args.out_md.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {args.out_json} and {args.out_md}")
    print(json.dumps({k: v for k, v in result.items() if k != "examples_sample"}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
