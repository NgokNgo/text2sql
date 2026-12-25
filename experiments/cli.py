"""Command-line interface for experiments.

Examples:
  python -m experiments.cli lengths --config exp_b0_direct
  python -m experiments.cli run --config exp_b0_direct
  python -m experiments.cli run --config exp_b0_direct --model qwen2.5-coder-7b --dataset spider_test
  python -m experiments.cli run-suite --config suite_baselines
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Any

from .config import (
    CONFIGS_DIR,
    PROJECT_ROOT,
    ConfigError,
    load_yaml_file,
    parse_cli_value,
    resolve_experiment,
)
from .model import ModelError

logger = logging.getLogger("experiments")


def _parse_set_values(items: list[str] | None) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for item in items or []:
        if "=" not in item:
            raise ConfigError(f"--set phai co dang key=value: {item!r}")
        key, raw_value = item.split("=", 1)
        key = key.strip()
        if not key:
            raise ConfigError(f"--set thieu key: {item!r}")
        values[key] = parse_cli_value(raw_value)
    return values


def _add_common_overrides(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--model", help="Ten hoac path config model (thay cho config experiment).")
    parser.add_argument("--dataset", help="Ten hoac path config dataset.")
    parser.add_argument("--prompt", help="Ten hoac path config prompt.")
    parser.add_argument("--limit", type=int, default=None, help="Gioi han so cau hoi.")
    parser.add_argument("--device", help="Override model.device (auto/cpu/cuda/cuda:0).")
    parser.add_argument("--dtype", help="Override model.dtype (auto/float32/float16/bfloat16).")
    parser.add_argument(
        "--set", action="append", default=[], metavar="KEY=VALUE",
        help="Override bat ky key nao trong config resolved, vd: generation.max_new_tokens=256",
    )


def _resolve_from_args(args) -> dict:
    set_values = _parse_set_values(getattr(args, "set", None))
    if getattr(args, "limit", None) is not None:
        set_values["dataset.limit"] = args.limit
    if getattr(args, "device", None):
        set_values["model.device"] = args.device
    if getattr(args, "dtype", None):
        set_values["model.dtype"] = args.dtype
    if getattr(args, "max_new_tokens", None) is not None:
        set_values["generation.max_new_tokens"] = args.max_new_tokens
    if getattr(args, "output_root", None):
        set_values["runtime.output_root"] = args.output_root
    if getattr(args, "run_tag", None):
        set_values["runtime.run_tag"] = args.run_tag
    if getattr(args, "no_resume", False):
        set_values["runtime.resume"] = False
    if getattr(args, "load_in_4bit", False):
        set_values["model.load_in_4bit"] = True
    return resolve_experiment(
        args.config,
        model=args.model,
        dataset=args.dataset,
        prompt=args.prompt,
        set_values=set_values,
    )


def _find_suite_file(source: str) -> Path:
    raw = Path(source)
    candidates = [
        raw,
        PROJECT_ROOT / raw,
        CONFIGS_DIR / raw,
        CONFIGS_DIR / f"{source}.yaml",
        CONFIGS_DIR / f"suite_{source}.yaml",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ConfigError(f"Khong tim thay suite config: {source}")


def _cmd_lengths(args) -> int:
    from .stats import run_length_analysis

    cfg = _resolve_from_args(args)
    report = run_length_analysis(
        cfg,
        out_dir=args.out_dir,
        pilot_n=args.pilot,
        pilot_max_new_tokens=args.pilot_max_new_tokens,
        pilot_seed=args.pilot_seed,
    )
    print(f"Markdown: {report['markdown_path']}")
    print(f"JSON    : {report['json_path']}")
    input_dist = report["input_tokens"]["dist"]
    print(
        "Input tokens: "
        f"mean={input_dist.get('mean')} p95={input_dist.get('p95')} max={input_dist.get('max')} "
        f"| exceeding_context={report['input_tokens']['num_exceeding_context']}"
    )
    rec = report["recommendations"]
    print(
        "Recommended max_new_tokens: "
        f"direct={rec['direct_max_new_tokens']['recommended']} | "
        f"cot={rec['cot_max_new_tokens']['recommended']}"
    )
    return 0


def _cmd_run(args) -> int:
    from .runner import run_experiment

    cfg = _resolve_from_args(args)
    summary = run_experiment(cfg, force=bool(args.force))
    print(f"Predictions: {Path(summary['output_file'])}")
    print(
        f"Completed: {summary['completed']}/{summary['total_examples']} "
        f"| errors={summary['errors']} | parse_ok={summary['parse_ok_rate_percent']}% "
        f"| truncated={summary['truncated_rate_percent']}%"
    )
    return 0


def _cmd_run_suite(args) -> int:
    from .runner import run_experiment

    suite_path = _find_suite_file(args.config)
    suite = load_yaml_file(suite_path)
    entries = suite.get("experiments")
    if not isinstance(entries, list) or not entries:
        raise ConfigError(f"Suite config phai co list 'experiments': {suite_path}")
    if isinstance(args.config, str):
        pass  # keep existing CLI shape

    # Resolve each suite entry relative to the configs directory.
    original_config = args.config
    failed = 0
    for entry in entries:
        if not isinstance(entry, str):
            raise ConfigError(f"Suite entry phai la ten experiment: {entry!r}")
        args.config = entry
        try:
            cfg = _resolve_from_args(args)
            summary = run_experiment(cfg, force=bool(args.force))
            print(
                f"[suite] {entry}: completed {summary['completed']}/{summary['total_examples']} "
                f"| errors={summary['errors']}"
            )
        except Exception as exc:
            failed += 1
            logger.error("Suite entry '%s' loi: %s", entry, exc)
            if not args.continue_on_error:
                args.config = original_config
                raise
        finally:
            args.config = original_config
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m experiments.cli",
        description="Chay baseline experiments Text-to-SQL (Spider 1.0).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    lengths = subparsers.add_parser("lengths", help="Thong ke do dai token va goi y max_new_tokens.")
    lengths.add_argument("--config", required=True, help="Ten/path experiment config.")
    _add_common_overrides(lengths)
    lengths.add_argument("--out-dir", default="docs/length_stats")
    lengths.add_argument("--pilot", type=int, default=0, help="So mau pilot reasoning (can model weights).")
    lengths.add_argument("--pilot-max-new-tokens", type=int, default=1024)
    lengths.add_argument("--pilot-seed", type=int, default=42)
    lengths.set_defaults(func=_cmd_lengths)

    run = subparsers.add_parser("run", help="Chay inference cho mot experiment (resume duoc).")
    run.add_argument("--config", required=True, help="Ten/path experiment config.")
    _add_common_overrides(run)
    run.add_argument("--max-new-tokens", type=int, default=None)
    run.add_argument("--output-root", default=None)
    run.add_argument("--run-tag", default=None)
    run.add_argument("--load-in-4bit", action="store_true")
    run.add_argument("--no-resume", action="store_true")
    run.add_argument("--force", action="store_true", help="Ghi de ket qua cu trong thu muc output.")
    run.set_defaults(func=_cmd_run)

    suite = subparsers.add_parser("run-suite", help="Chay nhieu experiment theo suite config.")
    suite.add_argument("--config", required=True, help="Ten/path suite config, vd suite_baselines.")
    _add_common_overrides(suite)
    suite.add_argument("--max-new-tokens", type=int, default=None)
    suite.add_argument("--output-root", default=None)
    suite.add_argument("--run-tag", default=None)
    suite.add_argument("--load-in-4bit", action="store_true")
    suite.add_argument("--no-resume", action="store_true")
    suite.add_argument("--force", action="store_true")
    suite.add_argument("--continue-on-error", action="store_true")
    suite.set_defaults(func=_cmd_run_suite)
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%H:%M:%S",
    )
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ConfigError, ModelError) as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
