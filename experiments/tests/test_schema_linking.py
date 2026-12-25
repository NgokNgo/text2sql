"""Tests for lexical schema linking / linked prompt context."""

from __future__ import annotations

import unittest

from experiments.config import resolve_experiment
from experiments.schema import build_schema_context
from experiments.schema_linking import (
    PromptContextBuilder,
    identifier_stems,
    link_schema,
    question_stems,
)


def _schema():
    tables = ["singer", "concert", "stadium", "wide_report"]
    columns = [[-1, "*"]]
    column_types = ["text"]

    def add(table_id, pairs):
        for name, dtype in pairs:
            columns.append([table_id, name])
            column_types.append(dtype)

    add(0, [("singer_id", "number"), ("name", "text"), ("country", "text"), ("age", "number")])
    add(1, [("concert_id", "number"), ("singer_id", "number"), ("stadium_id", "number"), ("year", "number")])
    add(2, [("stadium_id", "number"), ("name", "text"), ("capacity", "number")])
    add(3, [
        ("report_id", "number"), ("report_title", "text"),
        ("monthly_total", "number"), ("manager_notes", "text"),
        ("region", "text"), ("district", "text"),
        ("created_at", "time"), ("updated_at", "time"),
        ("status", "text"), ("checksum", "text"),
    ])
    return {
        "db_id": "demo",
        "table_names": tables,
        "table_names_original": tables,
        "column_names": columns,
        "column_names_original": columns,
        "column_types": column_types,
        "primary_keys": [1, 5, 10, 12],
        "foreign_keys": [[6, 1], [7, 9]],
    }


class TokenTests(unittest.TestCase):
    def test_identifier_stems(self):
        self.assertEqual(identifier_stems("Club_ID"), ["club", "id"])
        self.assertEqual(identifier_stems("Win_Count"), ["win", "count"])
        self.assertIn("order", identifier_stems("Order_Items"))
        self.assertIn("student", question_stems("How many students are there?"))
        self.assertIn("releas", question_stems("Which films were released in 2020?"))
        self.assertEqual(identifier_stems("Release_Date")[0], "releas")
        self.assertNotIn("many", question_stems("How many students?"))


class SchemaLinkTests(unittest.TestCase):
    def test_bridge_tables_and_column_pruning(self):
        schema = _schema()
        result = link_schema(
            "demo", schema,
            "What are the names of singers who performed in stadiums with capacity over 10000?",
        )
        self.assertFalse(result["fallback_used"])
        self.assertIn("singer", result["selected_tables"])
        self.assertIn("stadium", result["selected_tables"])
        # bridge table between singer and stadium via concert FK path
        self.assertIn("concert", result["selected_tables"])
        self.assertNotIn("wide_report", result["selected_tables"])
        text = result["text"]
        self.assertIn("Table: singer", text)
        self.assertIn("Table: stadium", text)
        self.assertIn("Foreign keys:", text)
        self.assertNotIn("wide_report", text)

    def test_wide_table_prunes_columns(self):
        schema = _schema()
        result = link_schema("demo", schema, "Show report title and monthly total by status in wide report")
        self.assertIn("wide_report", result["selected_tables"])
        cols = result["selected_columns"]["wide_report"]
        self.assertIn("report_title", cols)
        self.assertIn("monthly_total", cols)
        self.assertIn("status", cols)
        self.assertIn("report_id", cols)  # PK kept
        self.assertNotIn("manager_notes", cols)
        self.assertNotIn("checksum", cols)
        self.assertLess(len(cols), 10)

    def test_fallback_full_schema(self):
        schema = _schema()
        result = link_schema("demo", schema, "zzzz qqqq xxxx")
        self.assertTrue(result["fallback_used"])
        self.assertEqual(
            result["text"],
            build_schema_context("demo", schema),
        )

    def test_prompt_context_builder_dispatch(self):
        schema = _schema()
        disabled = PromptContextBuilder({"demo": schema}, {"enabled": False})
        self.assertEqual(disabled.get("demo", "any question"), build_schema_context("demo", schema))
        enabled = PromptContextBuilder({"demo": schema}, {"enabled": True})
        linked = enabled.get("demo", "Show singer names")
        self.assertIn("Table: singer", linked)
        self.assertNotIn("wide_report", linked)

    def test_experiment_config_has_linking_section(self):
        cfg = resolve_experiment("exp_b2_schema_linked")
        self.assertTrue(cfg["schema_linking"]["enabled"])
        self.assertEqual(cfg["prompt"]["output_mode"], "direct")
        self.assertEqual(cfg["schema_linking"]["max_tables"], 5)
        plain = resolve_experiment("exp_b0_direct")
        self.assertEqual(plain["schema_linking"], {})


if __name__ == "__main__":
    unittest.main()
