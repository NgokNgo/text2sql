"""Model loading and batched generation for experiments.

Heavy imports (torch, transformers) are lazy so config tools and tests do not
require the inference stack to be installed.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class ModelError(RuntimeError):
    pass


def _model_source(model_cfg: dict) -> str:
    raw = str(model_cfg["path"])
    path = Path(raw)
    if not path.is_absolute():
        candidate = PROJECT_ROOT / path
        if candidate.is_dir():
            return str(candidate)
    return raw


@dataclass
class LoadedModel:
    model: Any
    tokenizer: Any
    device: str
    model_cfg: dict


def load_tokenizer(model_cfg: dict):
    try:
        from transformers import AutoTokenizer
    except ImportError as exc:  # pragma: no cover
        raise ModelError(
            "Thieu transformers. Cai dat: pip install -r requirements.txt"
        ) from exc
    kwargs: dict[str, Any] = {
        "trust_remote_code": bool(model_cfg.get("trust_remote_code", False)),
        "local_files_only": bool(model_cfg.get("local_files_only", False)),
    }
    if model_cfg.get("revision"):
        kwargs["revision"] = model_cfg["revision"]
    try:
        tokenizer = AutoTokenizer.from_pretrained(_model_source(model_cfg), **kwargs)
    except Exception as exc:  # pragma: no cover - depends on environment/download
        raise ModelError(f"Khong the tai tokenizer '{model_cfg['path']}': {exc}") from exc
    if tokenizer.pad_token is None:
        if tokenizer.eos_token is None:
            raise ModelError("Tokenizer khong co pad_token/eos_token.")
        tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "left"
    return tokenizer


def _resolve_device(torch, device_cfg: str | None) -> str:
    value = str(device_cfg or "auto").strip()
    if value == "auto":
        if torch.cuda.is_available():
            return "cuda"
        if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            return "mps"
        return "cpu"
    if value.startswith("cuda") and not torch.cuda.is_available():
        raise ModelError("device cua model la cuda nhung torch.cuda.is_available() = False.")
    return value


def _resolve_dtype(torch, dtype_cfg: str, device: str):
    mapping = {
        "float32": torch.float32,
        "fp32": torch.float32,
        "float16": torch.float16,
        "fp16": torch.float16,
        "bfloat16": torch.bfloat16,
        "bf16": torch.bfloat16,
    }
    value = str(dtype_cfg or "auto").strip().lower()
    if value == "auto":
        if device.startswith("cuda"):
            if hasattr(torch.cuda, "is_bf16_supported") and torch.cuda.is_bf16_supported():
                return torch.bfloat16
            return torch.float16
        if device == "mps":
            return torch.float16
        return torch.bfloat16
    if value not in mapping:
        raise ModelError(
            f"dtype khong hop le: {dtype_cfg!r}. Chon auto/float32/float16/bfloat16."
        )
    return mapping[value]


def load_model(model_cfg: dict) -> LoadedModel:
    try:
        import torch
        from transformers import AutoModelForCausalLM
    except ImportError as exc:  # pragma: no cover
        raise ModelError(
            "Thieu torch/transformers. Cai dat: pip install -r requirements.txt"
        ) from exc

    tokenizer = load_tokenizer(model_cfg)
    device = _resolve_device(torch, model_cfg.get("device", "auto"))
    kwargs: dict[str, Any] = {
        "trust_remote_code": bool(model_cfg.get("trust_remote_code", False)),
        "local_files_only": bool(model_cfg.get("local_files_only", False)),
    }
    if model_cfg.get("revision"):
        kwargs["revision"] = model_cfg["revision"]
    if model_cfg.get("attn_implementation"):
        kwargs["attn_implementation"] = model_cfg["attn_implementation"]

    if bool(model_cfg.get("load_in_4bit", False)):
        if not device.startswith("cuda"):
            raise ModelError("load_in_4bit yeu cau device cuda + bitsandbytes.")
        try:
            import bitsandbytes  # noqa: F401
            from transformers import BitsAndBytesConfig
        except ImportError as exc:
            raise ModelError(
                "load_in_4bit can cai them bitsandbytes tren GPU CUDA."
            ) from exc
        kwargs["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch.float16,
        )
        kwargs["device_map"] = {"": device}
        model = AutoModelForCausalLM.from_pretrained(_model_source(model_cfg), **kwargs)
    else:
        dtype = _resolve_dtype(torch, model_cfg.get("dtype", "auto"), device)
        model = AutoModelForCausalLM.from_pretrained(
            _model_source(model_cfg), torch_dtype=dtype, **kwargs
        )
        model.to(device)

    model.eval()
    return LoadedModel(model=model, tokenizer=tokenizer, device=device, model_cfg=model_cfg)


def render_prompt(tokenizer, messages: list[dict]) -> str:
    if getattr(tokenizer, "chat_template", None):
        return tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
    parts = [f"{item['role']}: {item['content']}" for item in messages]
    parts.append("assistant:")
    return "\n\n".join(parts)


def count_text_tokens(tokenizer, text: str, *, add_special_tokens: bool = False) -> int:
    if not text:
        return 0
    encoded = tokenizer(
        text,
        add_special_tokens=add_special_tokens,
        return_attention_mask=False,
        return_token_type_ids=False,
    )["input_ids"]
    if encoded and isinstance(encoded[0], list):
        return len(encoded[0])
    return len(encoded)


def generate_batch(
    loaded: LoadedModel,
    messages_list: list[list[dict]],
    generation_cfg: dict,
    *,
    max_context_tokens: int | None = None,
) -> list[dict]:
    """Generate one completion per message list (left-padded batch)."""
    if not messages_list:
        return []
    import torch

    tokenizer = loaded.tokenizer
    model = loaded.model
    prompts = [render_prompt(tokenizer, messages) for messages in messages_list]

    max_new_tokens = int(generation_cfg.get("max_new_tokens", 256))
    do_sample = bool(generation_cfg.get("do_sample", False))
    num_return = int(generation_cfg.get("num_return_sequences", 1))
    if num_return != 1:
        raise ModelError("generate_batch hien chi ho tro num_return_sequences = 1.")

    encoded = tokenizer(
        prompts,
        return_tensors="pt",
        padding=True,
        truncation=False,
        add_special_tokens=False,
    )
    prompt_width = int(encoded["input_ids"].shape[1])
    context_limit = int(max_context_tokens or loaded.model_cfg.get("max_context_tokens", 0) or 0)
    if context_limit and prompt_width + max_new_tokens > context_limit:
        raise ModelError(
            f"Prompt dai {prompt_width} token + max_new_tokens {max_new_tokens} "
            f"vuot max_context_tokens {context_limit}."
        )

    encoded = {key: value.to(loaded.device) for key, value in encoded.items()}
    gen_kwargs: dict[str, Any] = {
        "max_new_tokens": max_new_tokens,
        "do_sample": do_sample,
        "num_return_sequences": 1,
        "pad_token_id": tokenizer.pad_token_id,
        "eos_token_id": tokenizer.eos_token_id,
    }
    if do_sample:
        temperature = generation_cfg.get("temperature")
        if temperature is None:
            raise ModelError("temperature can co khi do_sample=true.")
        gen_kwargs["temperature"] = float(temperature)
        if generation_cfg.get("top_p") is not None:
            gen_kwargs["top_p"] = float(generation_cfg["top_p"])
        if generation_cfg.get("top_k") is not None:
            gen_kwargs["top_k"] = int(generation_cfg["top_k"])

    seed = generation_cfg.get("seed")
    if seed is not None:
        torch.manual_seed(int(seed))
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(int(seed))

    with torch.inference_mode():
        outputs = model.generate(**encoded, **gen_kwargs)

    input_width = int(encoded["input_ids"].shape[1])
    generated = outputs[:, input_width:]
    eos_id = tokenizer.eos_token_id
    results: list[dict] = []
    for batch_index in range(len(prompts)):
        prompt_tokens = int(encoded["attention_mask"][batch_index].sum().item())
        token_row = generated[batch_index].tolist()
        if eos_id in token_row:
            eos_pos = token_row.index(eos_id)
            new_tokens = token_row[:eos_pos]
            finish_reason = "stop"
        else:
            new_tokens = token_row
            finish_reason = "length" if len(new_tokens) >= max_new_tokens else "stop"
        raw_output = tokenizer.decode(new_tokens, skip_special_tokens=True).strip()
        results.append(
            {
                "raw_output": raw_output,
                "prompt_tokens": prompt_tokens,
                "output_tokens": len(new_tokens),
                "finish_reason": finish_reason,
            }
        )
    return results
