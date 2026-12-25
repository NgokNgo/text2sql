"""Prompt construction for baseline experiments."""

from __future__ import annotations


def build_messages(prompt_cfg: dict, schema_text: str, question: str) -> list[dict]:
    system = str(prompt_cfg.get("system") or "").strip()
    template = str(prompt_cfg.get("user") or "")
    if not template:
        raise ValueError("prompt.user khong duoc de trong.")
    user = template.replace("{schema}", schema_text).replace("{question}", question)
    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user})
    return messages
