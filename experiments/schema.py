"""Build full database schema context for Spider metadata."""

from __future__ import annotations


def _table_names(schema: dict) -> list[str]:
    names = schema.get("table_names_original") or schema.get("table_names") or []
    return [str(name) for name in names]


def _column_names(schema: dict) -> list[list]:
    cols = schema.get("column_names_original") or schema.get("column_names") or []
    return [list(col) for col in cols]


def build_schema_context(db_id: str, schema: dict) -> str:
    """Return a compact, complete schema description for one database.

    Uses original (physical) SQLite names so generated SQL can execute directly.
    Includes all tables/columns, column types, primary keys and foreign keys.
    """
    tables = _table_names(schema)
    columns = _column_names(schema)
    types = list(schema.get("column_types") or [])
    primary_keys = set(schema.get("primary_keys") or [])
    foreign_keys = [list(fk) for fk in (schema.get("foreign_keys") or []) if len(fk) == 2]

    def col_ref(col_index: int) -> tuple[str, str]:
        if 0 <= col_index < len(columns):
            table_id, col_name = columns[col_index][0], columns[col_index][1]
            if 0 <= int(table_id) < len(tables):
                return tables[int(table_id)], str(col_name)
        return "?", f"col_{col_index}"

    fk_by_col: dict[int, list[tuple[str, str]]] = {}
    for col_index, ref_index in foreign_keys:
        ref_table, ref_col = col_ref(int(ref_index))
        fk_by_col.setdefault(int(col_index), []).append((ref_table, ref_col))

    lines = [f"Database: {db_id}", f"Tables ({len(tables)}):"]
    for table_id, table_name in enumerate(tables):
        lines.append(f"Table: {table_name}")
        table_columns = [
            (col_index, col)
            for col_index, col in enumerate(columns)
            if int(col[0]) == table_id
        ]
        if not table_columns:
            lines.append("  (no columns)")
            continue
        for col_index, col in table_columns:
            col_name = str(col[1])
            col_type = str(types[col_index]) if col_index < len(types) else "unknown"
            markers: list[str] = []
            if col_index in primary_keys:
                markers.append("PK")
            for ref_table, ref_col in fk_by_col.get(col_index, []):
                markers.append(f"FK -> {ref_table}.{ref_col}")
            suffix = f" [{', '.join(markers)}]" if markers else ""
            lines.append(f"  - {col_name}: {col_type}{suffix}")

    if foreign_keys:
        lines.append("Foreign keys:")
        for col_index, ref_index in foreign_keys:
            src_table, src_col = col_ref(int(col_index))
            ref_table, ref_col = col_ref(int(ref_index))
            lines.append(f"  - {src_table}.{src_col} = {ref_table}.{ref_col}")

    return "\n".join(lines)


class SchemaContextBuilder:
    """Cache full schema contexts by db_id."""

    def __init__(self, tables_map: dict[str, dict]):
        self.tables_map = tables_map
        self._cache: dict[str, str] = {}

    def get(self, db_id: str) -> str:
        if db_id not in self._cache:
            if db_id not in self.tables_map:
                raise KeyError(f"Khong co schema metadata cho db_id '{db_id}'.")
            self._cache[db_id] = build_schema_context(db_id, self.tables_map[db_id])
        return self._cache[db_id]
