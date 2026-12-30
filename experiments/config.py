"""Config loading and override helpers for experiments.

Config layout (under experiments/configs/):
  models/<name>.yaml
  datasets/<name>.yaml
  prompts/<name>.yaml
  exp_<name>.yaml
  suite_<name>.yaml
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EXPERIMENTS_DIR = Path(__file__).resolve().parent
CONFIGS_DIR = EXPERIMENTS_DIR / "configs"


class ConfigError(ValueError):
    """Invalid or missing experiment configuration."""


def load_yaml_file(path: Path) -> dict:
    if not path.is_file():
        raise ConfigError(f"Khong tim thay file config: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML khong hop le trong {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"Config phai la YAML mapping: {path}")
    return data


def resolve_project_path(value: str | Path) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return PROJECT_ROOT / path


def _find_exp_file(name_or_path: str, configs_dir: Path = CONFIGS_DIR) -> Path:
    raw = Path(name_or_path)
    candidates = [
        raw,
        PROJECT_ROOT / raw,
        configs_dir / raw,
        configs_dir / f"{name_or_path}.yaml",
        configs_dir / f"exp_{name_or_path}.yaml",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ConfigError(
        f"Khong tim thay experiment config '{name_or_path}' "
        f"(da thu {configs_dir})."
    )


def _load_component(value: Any, folder: str, configs_dir: Path = CONFIGS_DIR) -> dict:
    if isinstance(value, dict):
        return copy.deepcopy(value)
    if not isinstance(value, str):
        raise ConfigError(f"Component config phai la ten/path hoac mapping: {value!r}")
    raw = Path(value)
    candidates = [
        raw,
        PROJECT_ROOT / raw,
        configs_dir / folder / raw,
        configs_dir / folder / f"{value}.yaml",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return load_yaml_file(candidate)
    raise ConfigError(
        f"Khong tim thay config '{value}' trong {configs_dir / folder}."
    )


def set_dotted(target: dict, dotted_key: str, value: Any) -> None:
    parts = dotted_key.split(".")
    if any(not part for part in parts):
        raise ConfigError(f"Key override khong hop le: {dotted_key!r}")
    current = target
    for part in parts[:-1]:
        child = current.get(part)
        if not isinstance(child, dict):
            child = {}
            current[part] = child
        current = child
    current[parts[-1]] = value


def parse_cli_value(text: str) -> Any:
    """Parse a CLI --set value using YAML scalar/list syntax when possible."""
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError:
        return text


def _validate(cfg: dict) -> None:
    for section in ("model", "dataset", "prompt", "generation", "runtime"):
        if section not in cfg or not isinstance(cfg[section], dict):
            raise ConfigError(f"Thieu section '{section}' trong config.")
    if not cfg["model"].get("path"):
        raise ConfigError("model.path khong duoc de trong.")
    for key in ("questions_file", "tables_file", "db_root"):
        if not cfg["dataset"].get(key):
            raise ConfigError(f"dataset.{key} khong duoc de trong.")
    if not cfg["prompt"].get("user"):
        raise ConfigError("prompt.user khong duoc de trong.")
    linking = cfg.get("schema_linking")
    if linking is not None and not isinstance(linking, dict):
        raise ConfigError("schema_linking phai la mapping.")
    value_linking = cfg.get("value_linking")
    if value_linking is not None and not isinstance(value_linking, dict):
        raise ConfigError("value_linking phai la mapping.")
    gen = cfg["generation"]
    if int(gen.get("max_new_tokens", 0)) <= 0:
        raise ConfigError("generation.max_new_tokens phai > 0.")
    if int(gen.get("num_return_sequences", 1)) != 1:
        raise ConfigError(
            "Baseline runner hien chi ho tro generation.num_return_sequences = 1."
        )
    if gen.get("do_sample") and gen.get("temperature") is None:
        raise ConfigError("generation.temperature can co khi do_sample = true.")
    mode = cfg["prompt"].get("output_mode", "direct")
    if mode not in ("direct", "cot"):
        raise ConfigError("prompt.output_mode phai la 'direct' hoac 'cot'.")


def resolve_experiment(
    name_or_path: str | Path,
    *,
    model: str | None = None,
    dataset: str | None = None,
    prompt: str | None = None,
    set_values: dict[str, Any] | None = None,
    configs_dir: Path = CONFIGS_DIR,
) -> dict:
    """Load and resolve an experiment config with its components.

    Returns a dict with sections: experiment, model, dataset, prompt,
    generation, runtime.
    """
    exp_file = _find_exp_file(str(name_or_path), configs_dir)
    exp = load_yaml_file(exp_file)
    exp_name = str(exp.get("name") or exp_file.stem)
    if "model" not in exp or "dataset" not in exp or "prompt" not in exp:
        raise ConfigError(f"{exp_file} phai co model, dataset, prompt.")

    model_cfg = _load_component(model if model is not None else exp["model"], "models", configs_dir)
    dataset_cfg = _load_component(dataset if dataset is not None else exp["dataset"], "datasets", configs_dir)
    prompt_cfg = _load_component(prompt if prompt is not None else exp["prompt"], "prompts", configs_dir)

    model_cfg.setdefault("name", Path(str(model_cfg.get("path", ""))).name or "model")
    dataset_cfg.setdefault("name", Path(str(dataset_cfg.get("questions_file", "dataset"))).stem)
    prompt_cfg.setdefault("name", "prompt")

    cfg = {
        "experiment": {"name": exp_name, "source": str(exp_file.relative_to(PROJECT_ROOT))
                       if exp_file.is_relative_to(PROJECT_ROOT) else str(exp_file)},
        "model": model_cfg,
        "dataset": dataset_cfg,
        "prompt": prompt_cfg,
        "generation": copy.deepcopy(exp.get("generation") or {}),
        "runtime": copy.deepcopy(exp.get("runtime") or {}),
        "schema_linking": copy.deepcopy(exp.get("schema_linking") or {}),
        "value_linking": copy.deepcopy(exp.get("value_linking") or {}),
    }
    cfg["generation"].setdefault("do_sample", False)
    cfg["generation"].setdefault("max_new_tokens", 256)
    cfg["generation"].setdefault("num_return_sequences", 1)
    cfg["runtime"].setdefault("output_root", "experiments/outputs")
    cfg["runtime"].setdefault("batch_size", 1)
    cfg["runtime"].setdefault("save_every", 50)
    cfg["runtime"].setdefault("log_every", 10)
    cfg["runtime"].setdefault("resume", True)
    cfg["model"].setdefault("device", "auto")
    cfg["model"].setdefault("dtype", "auto")
    cfg["model"].setdefault("load_in_4bit", False)
    cfg["model"].setdefault("max_context_tokens", 32768)

    for key, value in (set_values or {}).items():
        set_dotted(cfg, key, value)

    _validate(cfg)
    return cfg


def config_signature(cfg: dict) -> dict:
    """Phan config quyet dinh ket qua inference (dung de check resume)."""
    dataset = copy.deepcopy(cfg["dataset"])
    # shuffle/limit/db_ids affect which examples are selected
    generation = copy.deepcopy(cfg["generation"])
    return {
        "experiment": cfg["experiment"]["name"],
        "model": copy.deepcopy(cfg["model"]),
        "dataset": dataset,
        "prompt": copy.deepcopy(cfg["prompt"]),
        "generation": generation,
        "schema_linking": copy.deepcopy(cfg.get("schema_linking") or {}),
        "value_linking": copy.deepcopy(cfg.get("value_linking") or {}),
    }


def save_resolved_config(cfg: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def slug(value: str) -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value).strip())
    return text.strip("._-") or "item"


def output_dir_for(cfg: dict, root_override: str | Path | None = None) -> Path:
    root_value = root_override or cfg["runtime"].get("output_root", "experiments/outputs")
    root = resolve_project_path(root_value)
    model_name = slug(cfg["model"].get("name") or cfg["model"]["path"])
    dataset_name = slug(cfg["dataset"].get("name") or Path(cfg["dataset"]["questions_file"]).stem)
    directory = root / slug(cfg["experiment"]["name"]) / model_name / dataset_name
    run_tag = cfg["runtime"].get("run_tag")
    if run_tag:
        directory = directory / slug(str(run_tag))
    return directory
