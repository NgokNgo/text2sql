"""Extract executable SQL from raw model output."""

from __future__ import annotations

import re

_SQL_START_RE = re.compile(r"\b(SELECT|WITH)\b", re.IGNORECASE)
_FENCE_RE = re.compile(r"```(?:sql|sqlite)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)
_MARKER_RE = re.compile(
    r"(?:final\s+sql(?:\s+query)?|sql\s+query|final\s+answer)\s*:?\s*",
    re.IGNORECASE,
)


def _truncate_at_semicolon(sql: str) -> str:
    in_single = in_double = False
    i = 0
    length = len(sql)
    while i < length:
        ch = sql[i]
        if ch == "'" and not in_double:
            if in_single and i + 1 < length and sql[i + 1] == "'":
                i += 2
                continue
            in_single = not in_single
        elif ch == '"' and not in_single:
            if in_double and i + 1 < length and sql[i + 1] == '"':
                i += 2
                continue
            in_double = not in_double
        elif ch == ";" and not in_single and not in_double:
            return sql[:i]
        i += 1
    return sql


def _clean_candidate(sql: str) -> str:
    sql = sql.strip()
    # fence leftover
    fence = _FENCE_RE.search(sql)
    if fence:
        sql = fence.group(1).strip()
    sql = re.sub(r"^\s*(?:SQL|Query|Answer|Final SQL)\s*:\s*", "", sql, flags=re.I)
    sql = sql.strip()
    sql = _truncate_at_semicolon(sql).strip()
    return sql


def _result(sql: str, method: str) -> dict:
    starts_like_sql = bool(_SQL_START_RE.match(sql.strip()))
    return {
        "pred_sql": sql,
        "parse_ok": bool(sql.strip()) and starts_like_sql,
        "extract_method": method,
    }


def extract_direct(raw_text: str) -> dict:
    if not raw_text or not raw_text.strip():
        return _result("", "empty")
    text = raw_text.strip()
    fence = _FENCE_RE.search(text)
    if fence:
        return _result(_clean_candidate(fence.group(1)), "code_fence")
    sql_match = _SQL_START_RE.search(text)
    if sql_match:
        return _result(_clean_candidate(text[sql_match.start():]), "first_sql_keyword")
    return _result(_clean_candidate(text), "raw")


def extract_cot(raw_text: str) -> dict:
    if not raw_text or not raw_text.strip():
        return _result("", "empty")
    text = raw_text.strip()
    markers = list(_MARKER_RE.finditer(text))
    if markers:
        tail = text[markers[-1].end():].strip()
        fence = _FENCE_RE.search(tail)
        if fence:
            return _result(_clean_candidate(fence.group(1)), "final_marker_fence")
        sql_match = _SQL_START_RE.search(tail)
        if sql_match:
            return _result(_clean_candidate(tail[sql_match.start():]), "final_marker_sql")
        return _result(_clean_candidate(tail), "final_marker_raw")

    fences = list(_FENCE_RE.finditer(text))
    if fences:
        return _result(_clean_candidate(fences[-1].group(1)), "last_code_fence")
    sql_matches = list(_SQL_START_RE.finditer(text))
    if sql_matches:
        return _result(_clean_candidate(text[sql_matches[-1].start():]), "last_sql_keyword")
    return _result(_clean_candidate(text), "raw")


def extract_sql(raw_text: str, prompt_cfg: dict) -> dict:
    mode = str(prompt_cfg.get("output_mode", "direct")).lower()
    if mode == "cot":
        return extract_cot(raw_text)
    return extract_direct(raw_text)
