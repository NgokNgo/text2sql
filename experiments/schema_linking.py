"""Lexical schema linking (a lightweight RAG over schema) for Text-to-SQL.

Given a question and Spider schema metadata, select eligible tables/columns:
  - Score tables by token overlap with table/column names, weighted by IDF.
  - Expand selected tables with shortest FK paths between them (bridge tables).
  - Keep matched columns + primary/foreign keys; small tables can keep all columns.
  - Fallback to full schema when nothing matches (or linking disabled).

This module only uses stdlib and works without a model / embedding service.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from typing import Any

from .schema import build_schema_context

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "max_tables": 5,
    "max_columns_per_table": 12,
    "small_table_columns": 8,
    "include_all_small_table_columns": True,
    "fk_expand": True,
    "fk_bridge_hops": 3,
    "fallback_full": True,
}

STOPWORDS = frozenset({
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "am", "do", "does", "did", "done", "have", "has", "had", "having",
    "of", "in", "on", "at", "to", "for", "from", "by", "with", "without",
    "as", "into", "onto", "than", "then", "that", "this", "these", "those",
    "it", "its", "they", "them", "their", "theirs", "he", "him", "his",
    "she", "her", "hers", "we", "us", "our", "you", "your", "i", "me", "my",
    "and", "or", "but", "not", "no", "nor", "so", "if", "while", "when",
    "where", "why", "how", "what", "which", "who", "whom", "whose",
    "many", "much", "more", "most", "less", "least", "some", "any", "all",
    "each", "every", "other", "others", "another", "same", "such", "only",
    "also", "about", "above", "below", "under", "over", "between", "among",
    "before", "after", "during", "through", "throughout", "up", "down",
    "out", "off", "again", "further", "once", "here", "there", "list",
    "show", "find", "give", "return", "display", "tell", "please", "can",
    "could", "would", "should", "will", "shall", "may", "might", "must",
    "per", "get", "make", "take", "using", "use", "used", "across", "within",
})


def _stem(token: str) -> str:
    token = token.lower().strip()
    if not token or len(token) <= 2 or token.isdigit():
        return token
    # plural forms
    if token.endswith("ies") and len(token) > 4:
        token = token[:-3] + "y"
    elif token.endswith(("sses", "shes", "ches", "xes", "zes")) and len(token) > 4:
        token = token[:-2]
    elif token.endswith("s") and not token.endswith(("ss", "us", "is")) and len(token) > 3:
        token = token[:-1]
    # verb / adjective endings
    for suffix in ("ing", "ed"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            token = token[:-len(suffix)]
            break
    # trailing silent e (release / released)
    if len(token) >= 5 and token.endswith("e"):
        token = token[:-1]
    return token


def question_stems(question: str) -> set[str]:
    return {
        _stem(word)
        for word in re.findall(r"[a-z0-9]+", question.lower())
        if word not in STOPWORDS and len(word) > 1
    }


def identifier_stems(name: Any) -> list[str]:
    """Split snake_case / camelCase / spaces into lowercased stems."""
    if name is None:
        return []
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(name))
    tokens = []
    for part in re.findall(r"[A-Za-z0-9]+", text.lower()):
        if len(part) <= 1 or part in STOPWORDS:
            continue
        tokens.append(_stem(part))
    return tokens


def _schema_tables(schema: dict) -> tuple[list[str], list[list], list[str], set[int], list[tuple[int, int]]]:
    tables = [str(x) for x in (schema.get("table_names_original") or schema.get("table_names") or [])]
    columns = [list(x) for x in (schema.get("column_names_original") or schema.get("column_names") or [])]
    types = list(schema.get("column_types") or [])
    pks = {int(x) for x in (schema.get("primary_keys") or [])}
    fks = [(int(x[0]), int(x[1])) for x in (schema.get("foreign_keys") or []) if len(x) == 2]
    return tables, columns, types, pks, fks


def _table_columns(columns: list[list], table_id: int) -> list[int]:
    return [
        idx for idx, col in enumerate(columns)
        if int(col[0]) == table_id
    ]


def _fk_links(columns: list[list], tables: list[str], fks: list[tuple[int, int]]):
    """Return per-table FK column indices, referenced column indices, and table adjacency."""
    adj: dict[int, set[int]] = {i: set() for i in range(len(tables))}
    fk_cols: dict[int, set[int]] = {i: set() for i in range(len(tables))}
    ref_cols: dict[int, set[int]] = {i: set() for i in range(len(tables))}
    valid_fks: list[tuple[int, int]] = []
    for src, dst in fks:
        if not (0 <= src < len(columns) and 0 <= dst < len(columns)):
            continue
        src_t = int(columns[src][0])
        dst_t = int(columns[dst][0])
        if not (0 <= src_t < len(tables) and 0 <= dst_t < len(tables)):
            continue
        valid_fks.append((src, dst))
        fk_cols[src_t].add(src)
        ref_cols[dst_t].add(dst)
        if src_t != dst_t:
            adj[src_t].add(dst_t)
            adj[dst_t].add(src_t)
    return adj, fk_cols, ref_cols, valid_fks


def _shortest_path(adj: dict[int, set[int]], start: int, goal: int, max_hops: int) -> list[int] | None:
    if start == goal:
        return [start]
    from collections import deque

    queue = deque([start])
    parent = {start: None}
    depth = {start: 0}
    while queue:
        node = queue.popleft()
        if depth[node] >= max_hops:
            continue
        for nxt in sorted(adj.get(node, ())):
            if nxt in parent:
                continue
            parent[nxt] = node
            depth[nxt] = depth[node] + 1
            if nxt == goal:
                path = [nxt]
                while parent[path[-1]] is not None:
                    path.append(parent[path[-1]])
                return list(reversed(path))
            queue.append(nxt)
    return None


def _render_linked_schema(
    db_id: str,
    tables: list[str],
    columns: list[list],
    types: list[str],
    pks: set[int],
    valid_fks: list[tuple[int, int]],
    selected_table_ids: list[int],
    selected_columns: dict[int, list[int]],
) -> str:
    selected_tables = set(selected_table_ids)
    selected_col_set = {
        (table_id, col_idx)
        for table_id, col_indices in selected_columns.items()
        for col_idx in col_indices
    }
    included_fks = [
        (src, dst) for src, dst in valid_fks
        if (int(columns[src][0]), src) in selected_col_set
        and (int(columns[dst][0]), dst) in selected_col_set
        and int(columns[src][0]) in selected_tables
        and int(columns[dst][0]) in selected_tables
    ]
    fk_by_col: dict[int, list[tuple[str, str]]] = {}
    for src, dst in included_fks:
        src_t = int(columns[src][0])
        dst_t = int(columns[dst][0])
        if 0 <= dst_t < len(tables):
            fk_by_col.setdefault(src, []).append((tables[dst_t], str(columns[dst][1])))

    lines = [f"Database: {db_id}", f"Tables ({len(selected_table_ids)}):"]
    for table_id in selected_table_ids:
        lines.append(f"Table: {tables[table_id]}")
        col_indices = selected_columns.get(table_id, [])
        if not col_indices:
            continue
        for col_idx in col_indices:
            col_name = str(columns[col_idx][1])
            col_type = str(types[col_idx]) if col_idx < len(types) else "unknown"
            markers = []
            if col_idx in pks:
                markers.append("PK")
            for ref_table, ref_col in fk_by_col.get(col_idx, []):
                markers.append(f"FK -> {ref_table}.{ref_col}")
            suffix = f" [{', '.join(markers)}]" if markers else ""
            lines.append(f"  - {col_name}: {col_type}{suffix}")

    if included_fks:
        lines.append("Foreign keys:")
        for src, dst in included_fks:
            src_t = int(columns[src][0])
            dst_t = int(columns[dst][0])
            if 0 <= src_t < len(tables) and 0 <= dst_t < len(tables):
                lines.append(
                    f"  - {tables[src_t]}.{columns[src][1]} = {tables[dst_t]}.{columns[dst][1]}"
                )
    return "\n".join(lines)


def _column_indices_by_name(schema: dict) -> dict[str, dict[str, int]]:
    tables, columns, _types, _pks, _fks = _schema_tables(schema)
    result: dict[str, dict[str, int]] = {}
    for tid, table in enumerate(tables):
        if table.lower().startswith("sqlite_"):
            continue
        mapping: dict[str, int] = {}
        for idx, col in enumerate(columns):
            if int(col[0]) == tid:
                mapping[str(col[1]).lower()] = idx
        result[table] = mapping
    return result


def extract_gold_schema(db_id: str, schema: dict, gold_sql: str) -> dict:
    """Extract tables and columns referenced by a gold SQL query (oracle).

    Uses sqlglot to parse/qualify the query against schema metadata; handles
    aliases, subqueries, CTEs and SELECT * expansion.
    """
    try:
        import sqlglot
        from sqlglot import exp
        from sqlglot.optimizer.qualify import qualify
        from sqlglot.optimizer.scope import traverse_scope
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("extract_gold_schema can sqlglot (pip install sqlglot).") from exc

    tables, columns, types, _pks, _fks = _schema_tables(schema)
    orig_tables = tables
    candidate_ids = [i for i, name in enumerate(orig_tables) if not name.lower().startswith("sqlite_")]
    lower_to_table = {orig_tables[i].lower(): orig_tables[i] for i in candidate_ids}
    schema_types: dict[str, dict[str, str]] = {}
    col_lower: dict[str, dict[str, str]] = {}
    col_order: dict[str, list[str]] = {}
    for tid in candidate_ids:
        table = orig_tables[tid]
        cols = _table_columns(columns, tid)
        schema_types[table] = {
            str(columns[c][1]): (str(types[c]) if c < len(types) else "text") for c in cols
        }
        col_lower[table] = {str(columns[c][1]).lower(): str(columns[c][1]) for c in cols}
        col_order[table] = [str(columns[c][1]) for c in cols]

    if not gold_sql or not gold_sql.strip():
        return {"tables": [], "columns": {}, "query": gold_sql or ""}

    expression = sqlglot.parse_one(gold_sql, read="sqlite")
    gold_tables: set[str] = set()
    for scope in traverse_scope(expression):
        for table in scope.tables:
            actual = lower_to_table.get(table.name.lower())
            if actual:
                gold_tables.add(actual)

    qualified = qualify(
        expression.copy(),
        schema=schema_types,
        dialect="sqlite",
        validate_qualify_columns=False,
        quote_identifiers=False,
        expand_stars=True,
    )
    gold_columns: dict[str, set[str]] = defaultdict(set)
    for scope in traverse_scope(qualified):
        source_tables: list[tuple[str, str]] = []
        for alias, source in scope.sources.items():
            if isinstance(source, exp.Table):
                actual = lower_to_table.get(source.name.lower())
                if actual:
                    source_tables.append((str(alias).lower(), actual))
        alias_map = dict(source_tables)
        for column in scope.columns:
            if column.name == "*":
                continue
            alias = column.table.lower() if column.table else ""
            table_name = alias_map.get(alias)
            if table_name is None:
                if column.table:
                    # Reference to a derived table/CTE alias; base columns are
                    # collected in the inner scope.
                    continue
                if getattr(column.this, "quoted", False):
                    # SQLite double-quoted string literal in gold SQL (e.g. "Nike").
                    continue
                candidates = {
                    tn for _al, tn in source_tables
                    if column.name.lower() in col_lower.get(tn, {})
                }
                if len(candidates) == 1:
                    table_name = next(iter(candidates))
            if table_name is None:
                continue
            actual_col = col_lower.get(table_name, {}).get(column.name.lower())
            if actual_col:
                gold_columns[table_name].add(actual_col)
                gold_tables.add(table_name)

    ordered_tables = [orig_tables[tid] for tid in candidate_ids if orig_tables[tid] in gold_tables]
    ordered_columns = {
        table: [col for col in col_order.get(table, []) if col in gold_columns.get(table, set())]
        for table in ordered_tables
    }
    return {"tables": ordered_tables, "columns": ordered_columns, "query": gold_sql}


def link_schema_gold(db_id: str, schema: dict, gold_sql: str, config: dict | None = None) -> dict:
    """Build oracle schema context from tables/columns referenced in gold SQL."""
    cfg = dict(DEFAULT_CONFIG)
    if config:
        cfg.update({k: v for k, v in config.items() if v is not None})
    tables, columns, types, pks, _fks = _schema_tables(schema)
    orig_tables = tables
    candidate_ids = [i for i, name in enumerate(orig_tables) if not name.lower().startswith("sqlite_")]
    total_tables = len(candidate_ids)
    total_columns = sum(len(_table_columns(columns, tid)) for tid in candidate_ids)
    extracted = extract_gold_schema(db_id, schema, gold_sql)
    gold_tables = extracted["tables"]
    if not gold_tables:
        if cfg.get("fallback_full", True):
            return {
                "text": build_schema_context(db_id, schema),
                "fallback_used": True,
                "oracle": True,
                "selected_tables": [orig_tables[tid] for tid in candidate_ids],
                "selected_columns": {
                    orig_tables[tid]: [str(columns[c][1]) for c in _table_columns(columns, tid)]
                    for tid in candidate_ids
                },
                "total_tables": total_tables,
                "total_columns": total_columns,
                "selected_table_count": total_tables,
                "selected_column_count": total_columns,
                "table_scores": {},
                "table_ranking": [],
                "gold_tables": [],
                "gold_columns": {},
            }
        raise ValueError(f"Khong trich duoc gold tables cho db_id={db_id}")

    table_to_id = {orig_tables[tid]: tid for tid in candidate_ids}
    col_indices = _column_indices_by_name(schema)
    selected_table_ids: list[int] = []
    selected_columns: dict[int, list[int]] = {}
    for table in gold_tables:
        tid = table_to_id.get(table)
        if tid is None:
            continue
        selected_table_ids.append(tid)
        col_ids = []
        for col in extracted["columns"].get(table, []):
            idx = col_indices.get(table, {}).get(col.lower())
            if idx is not None:
                col_ids.append(idx)
        selected_columns[tid] = [idx for idx in _table_columns(columns, tid) if idx in set(col_ids)]
    selected_table_ids.sort(key=lambda tid: tid)
    _adj, _fk_cols, _ref_cols, valid_fks = _fk_links(columns, orig_tables, _fks)
    text = _render_linked_schema(
        db_id, orig_tables, columns, types, pks, valid_fks,
        selected_table_ids, selected_columns,
    )
    selected_table_names = [orig_tables[tid] for tid in selected_table_ids]
    selected_col_names = {
        orig_tables[tid]: [str(columns[c][1]) for c in selected_columns.get(tid, [])]
        for tid in selected_table_ids
    }
    return {
        "text": text,
        "fallback_used": False,
        "oracle": True,
        "selected_tables": selected_table_names,
        "selected_columns": selected_col_names,
        "total_tables": total_tables,
        "total_columns": total_columns,
        "selected_table_count": len(selected_table_ids),
        "selected_column_count": sum(len(v) for v in selected_columns.values()),
        "table_scores": {},
        "table_ranking": [],
        "gold_tables": gold_tables,
        "gold_columns": extracted["columns"],
    }


def link_schema(
    db_id: str,
    schema: dict,
    question: str,
    config: dict | None = None,
    *,
    include_ranking: bool = False,
) -> dict:
    """Select relevant tables/columns and build linked schema context.

    Returns dict with: text, fallback_used, selected_tables, selected_columns,
    total_tables, total_columns, selected_column_count. When include_ranking is
    True, also returns full `table_ranking` with per-column scores/reasons.
    """
    cfg = dict(DEFAULT_CONFIG)
    if config:
        cfg.update({k: v for k, v in config.items() if v is not None})
    tables, columns, types, pks, fks = _schema_tables(schema)
    orig_tables = tables
    # Exclude SQLite internal tables from candidate selection.
    candidate_ids = [
        i for i, name in enumerate(orig_tables)
        if not name.lower().startswith("sqlite_")
    ]
    table_cols = {tid: _table_columns(columns, tid) for tid in candidate_ids}
    total_tables = len(candidate_ids)
    total_columns = sum(len(table_cols[tid]) for tid in candidate_ids)

    q_stems = question_stems(question)
    table_name_tokens: dict[int, list[str]] = {}
    column_tokens: dict[int, dict[int, list[str]]] = {}
    doc_freq: Counter = Counter()
    for tid in candidate_ids:
        name_tokens = identifier_stems(orig_tables[tid])
        # also normalized table name (table_names) if different? original is enough
        table_name_tokens[tid] = name_tokens
        col_tokens_for_table: dict[int, list[str]] = {}
        seen_for_table: set[str] = set(name_tokens)
        for cidx in table_cols[tid]:
            tokens = identifier_stems(columns[cidx][1])
            col_tokens_for_table[cidx] = tokens
            seen_for_table.update(tokens)
        column_tokens[tid] = col_tokens_for_table
        for token in seen_for_table:
            doc_freq[token] += 1

    idf = {
        token: math.log((total_tables + 1) / (doc_freq[token] + 1)) + 1.0
        for token in doc_freq
    }

    table_scores: dict[int, float] = {}
    for tid in candidate_ids:
        score = 0.0
        name_counts = Counter(table_name_tokens[tid])
        col_hits: dict[str, int] = Counter()
        for cidx, tokens in column_tokens[tid].items():
            for token in set(tokens):
                col_hits[token] += 1
        for token in q_stems:
            weight = idf.get(token, 1.0)
            name_mult = name_counts.get(token, 0)
            if name_mult:
                score += weight * (2.5 + 0.5 * (name_mult - 1))
            hits = col_hits.get(token, 0)
            if hits:
                score += weight * (1.0 + math.log1p(hits))
        if score > 0:
            table_scores[tid] = score

    if not table_scores:
        if cfg.get("fallback_full", True):
            full_text = build_schema_context(db_id, schema)
            return {
                "text": full_text,
                "fallback_used": True,
                "selected_tables": [orig_tables[tid] for tid in candidate_ids],
                "selected_columns": {
                    orig_tables[tid]: [str(columns[c][1]) for c in table_cols[tid]]
                    for tid in candidate_ids
                },
                "total_tables": total_tables,
                "total_columns": total_columns,
                "selected_table_count": total_tables,
                "selected_column_count": total_columns,
                "table_scores": {},
                "table_ranking": [],
            }
        raise ValueError(f"Khong co bang nao khop cau hoi cho db_id={db_id}")

    max_tables = max(1, int(cfg.get("max_tables", 5)))
    ranked = sorted(table_scores.items(), key=lambda item: (-item[1], item[0]))
    selected_ids = [tid for tid, _score in ranked[:max_tables]]

    # FK bridge tables: add intermediate tables on shortest paths between
    # selected tables, keeping total table count within max_tables.
    adj, fk_cols, ref_cols, valid_fks = _fk_links(columns, orig_tables, fks)
    if cfg.get("fk_expand", True) and len(selected_ids) >= 2:
        max_hops = max(1, int(cfg.get("fk_bridge_hops", 3)))
        bridge_candidates: list[int] = []
        ordered_selected = sorted(selected_ids)
        for i in range(len(ordered_selected)):
            for j in range(i + 1, len(ordered_selected)):
                path = _shortest_path(adj, ordered_selected[i], ordered_selected[j], max_hops)
                if path:
                    for tid in path[1:-1]:
                        if tid not in selected_ids and tid not in bridge_candidates:
                            bridge_candidates.append(tid)
        # Prefer bridge candidates with higher lexical score / lower degree.
        bridge_candidates.sort(key=lambda tid: (-table_scores.get(tid, 0.0), len(adj.get(tid, ())), tid))
        for tid in bridge_candidates:
            if len(selected_ids) >= max_tables:
                break
            selected_ids.append(tid)
    # Keep deterministic schema order for rendering.
    selected_ids = sorted(selected_ids)

    max_columns = max(1, int(cfg.get("max_columns_per_table", 12)))
    small_threshold = int(cfg.get("small_table_columns", 8))
    include_all_small = bool(cfg.get("include_all_small_table_columns", True))

    selected_columns: dict[int, list[int]] = {}
    for tid in selected_ids:
        all_cols = table_cols[tid]
        mandatory: set[int] = set()
        for cidx in all_cols:
            if cidx in pks or cidx in fk_cols.get(tid, ()) or cidx in ref_cols.get(tid, ()):
                mandatory.add(cidx)

        col_scores: dict[int, float] = {}
        for cidx in all_cols:
            tokens = column_tokens[tid].get(cidx, [])
            if not tokens:
                continue
            score = sum(idf.get(token, 1.0) for token in set(tokens) if token in q_stems)
            # also exact token hits with count (helps repeated meaningful tokens)
            if score > 0:
                col_scores[cidx] = score

        if include_all_small and len(all_cols) <= small_threshold:
            chosen = set(all_cols)
        else:
            chosen = set(mandatory)
            matched_ranked = sorted(
                ((score, cidx) for cidx, score in col_scores.items()),
                key=lambda item: (-item[0], item[1]),
            )
            for _score, cidx in matched_ranked:
                if len(chosen) >= max_columns:
                    break
                chosen.add(cidx)
            if not chosen:
                chosen = set(all_cols[:max_columns])
            elif len(chosen) > max_columns:
                # Keep mandatory columns first, then top scored columns.
                extra = [
                    (col_scores.get(cidx, 0.0), cidx)
                    for cidx in chosen if cidx not in mandatory
                ]
                extra.sort(key=lambda item: (-item[0], item[1]))
                keep = set(mandatory)
                for _score, cidx in extra:
                    if len(keep) >= max_columns:
                        break
                    keep.add(cidx)
                chosen = keep
        selected_columns[tid] = [cidx for cidx in all_cols if cidx in chosen]

    text = _render_linked_schema(
        db_id, orig_tables, columns, types, pks, valid_fks, selected_ids, selected_columns
    )
    selected_table_names = [orig_tables[tid] for tid in selected_ids]
    selected_col_names = {
        orig_tables[tid]: [str(columns[c][1]) for c in selected_columns.get(tid, [])]
        for tid in selected_ids
    }
    table_ranking: list[dict] = []
    if include_ranking:
        selected_set = set(selected_ids)
        ranked_all = sorted(
            candidate_ids,
            key=lambda tid: (-table_scores.get(tid, 0.0), tid),
        )
        for rank, tid in enumerate(ranked_all, start=1):
            name_tokens = table_name_tokens[tid]
            table_matched = sorted(set(name_tokens) & q_stems)
            chosen = set(selected_columns.get(tid, []))
            columns_info = []
            for cidx in table_cols[tid]:
                tokens = column_tokens[tid].get(cidx, [])
                matched = sorted(set(tokens) & q_stems)
                score = sum(idf.get(token, 1.0) for token in set(tokens) if token in q_stems)
                if cidx in chosen:
                    if cidx in pks:
                        reason = "PK"
                    elif cidx in fk_cols.get(tid, ()):
                        reason = "FK"
                    elif cidx in ref_cols.get(tid, ()):
                        reason = "referenced-key"
                    elif include_all_small and len(table_cols[tid]) <= small_threshold:
                        reason = "small-table-all-columns"
                    else:
                        reason = "lexical-match"
                else:
                    reason = "not-selected"
                columns_info.append({
                    "column": str(columns[cidx][1]),
                    "score": round(score, 3),
                    "matched_tokens": matched,
                    "selected": cidx in chosen,
                    "reason": reason,
                })
            table_ranking.append({
                "rank": rank,
                "table": orig_tables[tid],
                "score": round(table_scores.get(tid, 0.0), 3),
                "matched_tokens": table_matched,
                "selected": tid in selected_set,
                "total_columns": len(table_cols[tid]),
                "selected_column_count": len(selected_columns.get(tid, [])),
                "columns": columns_info,
            })

    return {
        "text": text,
        "fallback_used": False,
        "selected_tables": selected_table_names,
        "selected_columns": selected_col_names,
        "total_tables": total_tables,
        "total_columns": total_columns,
        "selected_table_count": len(selected_ids),
        "selected_column_count": sum(len(v) for v in selected_columns.values()),
        "table_scores": {str(orig_tables[tid]): round(score, 3) for tid, score in ranked[:10]},
        "table_ranking": table_ranking,
    }


def extract_gold_values(gold_sql: str) -> list[str]:
    """Extract literal values (strings/numbers) referenced by a gold SQL query.

    Powers the "gold value" oracle ceiling: schema linking only selects
    tables/columns, but the *cell values* a question refers to (e.g. "France",
    "1990", "rock") live in the data and are invisible to it. Listing them tells
    the model exactly which values the answer depends on. Requires sqlglot.
    """
    try:
        import sqlglot
        from sqlglot import exp
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("extract_gold_values can sqlglot (pip install sqlglot).") from exc

    if not gold_sql or not gold_sql.strip():
        return []
    try:
        expression = sqlglot.parse_one(gold_sql, read="sqlite")
    except Exception:
        return []

    # LIMIT/OFFSET are structural (row counts), not cell values -> exclude them
    # so a "LIMIT 1" hint does not leak an irrelevant number to the model.
    excluded: set[int] = set()
    for select in expression.find_all(exp.Select):
        for key in ("limit", "offset"):
            node = select.args.get(key)
            if node is not None:
                for literal in node.find_all(exp.Literal):
                    excluded.add(id(literal))

    values: list[str] = []
    seen: set[str] = set()
    for node in expression.find_all(exp.Literal):
        if id(node) in excluded:
            continue
        try:
            text = str(node.this)
        except Exception:
            continue
        if not text or text in seen:
            continue
        seen.add(text)
        values.append(text)
    return values


def _format_gold_values(values: list[str]) -> str:
    """Render extracted values as a compact 'Relevant values' block."""
    if not values:
        return ""
    lines = ["Relevant values:"]
    for value in values:
        # numbers/bools stay bare; anything else is quoted as a string literal.
        if re.fullmatch(r"-?\d+(\.\d+)?", value):
            lines.append(f"  - {value}")
        else:
            lines.append(f"  - {value!r}")
    return "\n" + "\n".join(lines)


class PromptContextBuilder:
    """Drop-in replacement for SchemaContextBuilder with optional linking."""

    def __init__(
        self,
        tables_map: dict[str, dict],
        linking_cfg: dict | None = None,
        value_cfg: dict | None = None,
    ):
        self.tables_map = tables_map
        self.linking_cfg = dict(linking_cfg or {})
        self.enabled = bool(self.linking_cfg.get("enabled", False))
        self.mode = str(self.linking_cfg.get("mode", "lexical")).strip().lower()
        if self.enabled and self.mode not in ("lexical", "gold_oracle"):
            raise ValueError(
                f"schema_linking.mode khong hop le: {self.mode!r} "
                "(chi ho tro 'lexical' hoac 'gold_oracle')."
            )
        self.value_cfg = dict(value_cfg or {})
        self.value_enabled = bool(self.value_cfg.get("enabled", False))
        self.value_mode = str(self.value_cfg.get("mode", "none")).strip().lower()
        self._full_cache: dict[str, str] = {}
        self._linked_cache: dict[tuple[str, str], dict] = {}

    def _full(self, db_id: str) -> str:
        if db_id not in self._full_cache:
            if db_id not in self.tables_map:
                raise KeyError(f"Khong co schema metadata cho db_id '{db_id}'.")
            self._full_cache[db_id] = build_schema_context(db_id, self.tables_map[db_id])
        return self._full_cache[db_id]

    def link(self, db_id: str, question: str, gold_sql: str | None = None) -> dict:
        if db_id not in self.tables_map:
            raise KeyError(f"Khong co schema metadata cho db_id '{db_id}'.")
        if self.mode == "gold_oracle":
            key = (db_id, gold_sql or "")
            if key not in self._linked_cache:
                self._linked_cache[key] = link_schema_gold(
                    db_id, self.tables_map[db_id], gold_sql or "", self.linking_cfg
                )
            return self._linked_cache[key]
        key = (db_id, question)
        if key not in self._linked_cache:
            self._linked_cache[key] = link_schema(
                db_id, self.tables_map[db_id], question, self.linking_cfg
            )
        return self._linked_cache[key]

    def get(self, db_id: str, question: str | None = None, gold_sql: str | None = None) -> str:
        if self.enabled:
            if self.mode == "gold_oracle":
                text = (
                    self._full(db_id)
                    if not gold_sql
                    else self.link(db_id, question or "", gold_sql=gold_sql)["text"]
                )
            elif question:
                text = self.link(db_id, question)["text"]
            else:
                text = self._full(db_id)
        else:
            text = self._full(db_id)

        # Optional "gold value" hint: append literal values referenced by gold SQL.
        if self.value_enabled and self.value_mode == "gold" and gold_sql:
            values = extract_gold_values(gold_sql)
            if values:
                text = text + _format_gold_values(values)
        return text
