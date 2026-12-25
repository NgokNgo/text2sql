"""Token-length statistics to choose input/output budgets per experiment."""

from __future__ import annotations

import copy
import json
import logging
import math
import random
import time
from pathlib import Path

from .config import ConfigError, output_dir_for, resolve_project_path, slug
from .dataset import load_examples
from .extract import extract_sql
from .model import (
    ModelError,
    count_text_tokens,
    generate_batch,
    load_model,
    load_tokenizer,
    render_prompt,
)
from .prompts import build_messages
from .schema_linking import PromptContextBuilder

logger = logging.getLogger("experiments")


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


def describe(values: list[float]) -> dict:
    if not values:
        return {"count": 0}
    return {
        "count": len(values),
        "mean": round(sum(values) / len(values), 2),
        "median": round(percentile(values, 50), 2),
        "std": round(
            math.sqrt(sum((v - sum(values) / len(values)) ** 2 for v in values) / len(values)),
            2,
        ),
        "p90": round(percentile(values, 90), 2),
        "p95": round(percentile(values, 95), 2),
        "p99": round(percentile(values, 99), 2),
        "min": min(values),
        "max": max(values),
    }


def _round_up(value: float, step: int = 32) -> int:
    return int(math.ceil(value / step) * step)


def _recommend_direct_max_new_tokens(sql_tokens: list[int]) -> dict:
    if not sql_tokens:
        return {"recommended": None, "note": "Khong co gold SQL de tinh."}
    stats = describe(sql_tokens)
    from_p99 = _round_up(max(128, stats["p99"] * 1.25))
    from_max = _round_up(max(128, stats["max"] * 1.25))
    return {
        "rule": "recommended = round_up_32(max(128, max * 1.25)); from_p99 la phuong an tiet kiem hon nhung co the cat duoi 1% dong dai",
        "from_p99": from_p99,
        "from_max": from_max,
        "recommended": from_max,
    }


def _write_markdown(report: dict, path: Path) -> None:
    lines: list[str] = []
    lines.append(f"# Length statistics: {report['experiment']}")
    lines.append("")
    lines.append(f"- **Model:** `{report['model']['name']}` (`{report['model']['path']}`)")
    lines.append(f"- **Dataset:** `{report['dataset']['name']}` - {report['examples']} cau hoi")
    lines.append(f"- **Prompt:** `{report['prompt']['name']}` (`output_mode={report['prompt'].get('output_mode', 'direct')}`)")
    lines.append(f"- **max_new_tokens hien tai:** {report['generation']['max_new_tokens']}")
    lines.append(f"- **max_context_tokens:** {report['model'].get('max_context_tokens')}")
    lines.append("")

    def table(title: str, dist: dict) -> None:
        lines.append(f"## {title}")
        lines.append("")
        if not dist or not dist.get("count"):
            lines.append("(khong co du lieu)")
            lines.append("")
            return
        lines.append("| count | mean | median | p90 | p95 | p99 | max |")
        lines.append("|---:|---:|---:|---:|---:|---:|---:|")
        lines.append(
            f"| {dist['count']} | {dist['mean']} | {dist['median']} | "
            f"{dist['p90']} | {dist['p95']} | {dist['p99']} | {dist['max']} |"
        )
        lines.append("")

    table("Input prompt tokens (full schema + cau hoi + chat template)", report["input_tokens"]["dist"])
    headroom = report["input_tokens"]["headroom_at_max_new_tokens"]
    lines.append(f"- So cau vuot context (`prompt_tokens + max_new_tokens > max_context_tokens`): **{report['input_tokens']['num_exceeding_context']}**")
    if headroom is not None:
        lines.append(f"- Headroom con lai sau khi tru max_new_tokens hien tai: **{headroom}** tokens")
    if report["input_tokens"].get("largest_prompts"):
        lines.append("- Top prompt dai nhat:")
        for item in report["input_tokens"]["largest_prompts"]:
            lines.append(f"  - `{item['id']}` ({item['db_id']}): {item['tokens']} tokens")
    lines.append("")

    table("Output tokens: gold SQL (tokenizer cua model)", report["gold_sql_tokens"])
    rec = report["recommendations"]
    lines.append("## De xuat")
    lines.append("")
    lines.append(f"- `max_new_tokens` cho direct SQL (B0): **{rec['direct_max_new_tokens']['recommended']}** "
                 f"(tu p99: {rec['direct_max_new_tokens']['from_p99']}, tu max: {rec['direct_max_new_tokens']['from_max']})")
    cot = rec["cot_max_new_tokens"]
    lines.append(f"- `max_new_tokens` cho reasoning (B1): **{cot.get('recommended')}** - {cot.get('note')}")
    lines.append("")

    pilot = report.get("pilot")
    if pilot:
        lines.append("## Pilot reasoning outputs")
        lines.append("")
        lines.append(f"- So mau: {pilot['n_requested']} (chay thanh cong: {pilot['n_ok']}, loi: {pilot['n_error']})")
        lines.append(f"- max_new_tokens pilot: {pilot['pilot_max_new_tokens']}")
        lines.append(f"- Ty le bi cat (`finish_reason=length`): {pilot['truncated_count']} ({pilot['truncated_rate_percent']}%)")
        table("Pilot output tokens (reasoning + SQL)", pilot["output_tokens"])
        if pilot.get("recommended_max_new_tokens") is not None:
            lines.append(f"- De xuat cap cho B1 tu pilot: **{pilot['recommended_max_new_tokens']}**")
        lines.append("")

    lines.append("## Ghi chu")
    lines.append("")
    lines.append("- Token duoc dem bang tokenizer that cua model; prompt gom chat template.")
    lines.append("- B0 (direct) co the chot `max_new_tokens` tu phan bo gold SQL.")
    lines.append("- B1 (reasoning) can chay pilot (`--pilot N`) de do do dai reasoning thuc te truoc khi chot cap.")
    lines.append(f"- File JSON day du: `{report.get('_json_path', '')}`")
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def _run_pilot(cfg: dict, examples: list, builder: PromptContextBuilder,
               tokenizer, pilot_n: int, pilot_max_new_tokens: int,
               pilot_seed: int, out_dir: Path) -> dict:
    logger.info("Pilot reasoning: tai model va chay %d mau (max_new_tokens=%d)...", pilot_n, pilot_max_new_tokens)
    loaded = load_model(cfg["model"])
    sample_size = min(pilot_n, len(examples))
    rng = random.Random(pilot_seed)
    sample = rng.sample(examples, sample_size)
    gen_cfg = copy.deepcopy(cfg["generation"])
    gen_cfg.update({
        "do_sample": False,
        "max_new_tokens": int(pilot_max_new_tokens),
        "num_return_sequences": 1,
    })
    records: list[dict] = []
    output_tokens: list[int] = []
    errors = 0
    truncated = 0
    for ex in sample:
        record = {
            "id": ex.id,
            "db_id": ex.db_id,
            "question": ex.question,
            "gold_sql": ex.gold_sql,
        }
        try:
            messages = build_messages(cfg["prompt"], builder.get(ex.db_id, ex.question), ex.question)
            result = generate_batch(
                loaded,
                [messages],
                gen_cfg,
                max_context_tokens=cfg["model"].get("max_context_tokens"),
            )[0]
            extracted = extract_sql(result["raw_output"], cfg["prompt"])
            record.update(result)
            record.update(extracted)
            output_tokens.append(int(result["output_tokens"]))
            if result["finish_reason"] == "length":
                truncated += 1
        except Exception as exc:  # keep pilot going for other samples
            errors += 1
            record.update({"error": str(exc), "raw_output": "", "pred_sql": "", "parse_ok": False})
        records.append(record)

    pilot_path = out_dir / f"pilot_{slug(cfg['experiment']['name'])}__{slug(cfg['model'].get('name', 'model'))}__{slug(cfg['dataset'].get('name', 'dataset'))}.jsonl"
    out_dir.mkdir(parents=True, exist_ok=True)
    pilot_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + ("\n" if records else ""),
        encoding="utf-8",
    )
    dist = describe(output_tokens)
    recommended = None
    if output_tokens:
        recommended = _round_up(max(512, percentile(output_tokens, 99) * 1.25))
    if truncated:
        recommended = max(int(recommended or 0), int(pilot_max_new_tokens) * 2)
    return {
        "n_requested": sample_size,
        "n_ok": len(output_tokens),
        "n_error": errors,
        "pilot_max_new_tokens": int(pilot_max_new_tokens),
        "pilot_seed": int(pilot_seed),
        "output_tokens": dist,
        "truncated_count": truncated,
        "truncated_rate_percent": round(100 * truncated / len(output_tokens), 2) if output_tokens else None,
        "recommended_max_new_tokens": recommended,
        "pilot_file": str(pilot_path),
    }


def run_length_analysis(
    cfg: dict,
    *,
    out_dir: str | Path = "docs/length_stats",
    pilot_n: int = 0,
    pilot_max_new_tokens: int = 1024,
    pilot_seed: int = 42,
) -> dict:
    dataset_cfg = cfg["dataset"]
    examples, tables_map, _db_root = load_examples(dataset_cfg)
    builder = PromptContextBuilder(tables_map, cfg.get("schema_linking"))
    tokenizer = load_tokenizer(cfg["model"])

    prompt_tokens: list[int] = []
    sql_tokens: list[int] = []
    top_prompts: list[dict] = []

    logger.info("Dang tinh token cho %d cau hoi...", len(examples))
    for count, ex in enumerate(examples, start=1):
        schema_text = builder.get(ex.db_id, ex.question)
        messages = build_messages(cfg["prompt"], schema_text, ex.question)
        rendered = render_prompt(tokenizer, messages)
        p_tokens = count_text_tokens(tokenizer, rendered, add_special_tokens=False)
        s_tokens = count_text_tokens(tokenizer, ex.gold_sql, add_special_tokens=False) if ex.gold_sql else 0
        prompt_tokens.append(p_tokens)
        sql_tokens.append(s_tokens)
        top_prompts.append({"id": ex.id, "db_id": ex.db_id, "tokens": p_tokens})
        if count % 1000 == 0:
            logger.info("  da xu ly %d/%d", count, len(examples))

    top_prompts.sort(key=lambda item: (-item["tokens"], item["id"]))
    max_new = int(cfg["generation"].get("max_new_tokens", 256))
    context_limit = cfg["model"].get("max_context_tokens")
    exceeding = 0
    headroom = None
    if context_limit:
        context_limit = int(context_limit)
        exceeding = sum(1 for p in prompt_tokens if p + max_new > context_limit)
        headroom = context_limit - max(prompt_tokens) - max_new if prompt_tokens else None

    pilot = None
    if pilot_n > 0:
        pilot = _run_pilot(
            cfg, examples, builder, tokenizer,
            int(pilot_n), int(pilot_max_new_tokens), int(pilot_seed),
            resolve_project_path(out_dir),
        )

    direct_rec = _recommend_direct_max_new_tokens(sql_tokens)
    if pilot and pilot.get("recommended_max_new_tokens") is not None:
        cot_rec = {
            "recommended": pilot["recommended_max_new_tokens"],
            "note": "tinh tu pilot reasoning outputs (p99 * 1.25, toi thieu 512; gap doi neu co truncation).",
        }
    else:
        cot_rec = {
            "recommended": None,
            "note": "chua co pilot reasoning; chay lai voi --pilot N de do do dai reasoning thuc te.",
        }

    report = {
        "experiment": cfg["experiment"]["name"],
        "model": {
            "name": cfg["model"].get("name"),
            "path": cfg["model"].get("path"),
            "max_context_tokens": context_limit,
        },
        "dataset": {
            "name": dataset_cfg.get("name"),
            "questions_file": dataset_cfg["questions_file"],
            "tables_file": dataset_cfg["tables_file"],
            "limit": dataset_cfg.get("limit"),
        },
        "prompt": {
            "name": cfg["prompt"].get("name"),
            "output_mode": cfg["prompt"].get("output_mode", "direct"),
        },
        "generation": cfg["generation"],
        "examples": len(examples),
        "input_tokens": {
            "dist": describe(prompt_tokens),
            "num_exceeding_context": exceeding,
            "headroom_at_max_new_tokens": headroom,
            "largest_prompts": top_prompts[:5],
        },
        "gold_sql_tokens": describe(sql_tokens),
        "recommendations": {
            "direct_max_new_tokens": direct_rec,
            "cot_max_new_tokens": cot_rec,
        },
        "pilot": pilot,
    }

    out_path = resolve_project_path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    base = f"{slug(cfg['experiment']['name'])}__{slug(cfg['model'].get('name', 'model'))}__{slug(cfg['dataset'].get('name', 'dataset'))}"
    json_path = out_path / f"{base}.json"
    md_path = out_path / f"{base}.md"
    report["_json_path"] = str(json_path)
    write_report = copy.deepcopy(report)
    write_report.pop("_json_path", None)
    json_path.write_text(json.dumps(write_report, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_markdown(report, md_path)
    # remove internal path from returned report? keep json_path separately
    report["json_path"] = str(json_path)
    report["markdown_path"] = str(md_path)
    report.pop("_json_path", None)
    logger.info("Da ghi length stats: %s va %s", json_path, md_path)
    return report
