"""Unit tests for experiment framework pieces (no model/torch required)."""

from __future__ import annotations

import unittest

from experiments.config import config_signature, output_dir_for, resolve_experiment
from experiments.dataset import load_examples
from experiments.extract import extract_cot, extract_direct, extract_sql
from experiments.prompts import build_messages
from experiments.schema import build_schema_context
from experiments.stats import describe


class SchemaTests(unittest.TestCase):
    def test_full_schema_context(self):
        schema = {
            "table_names": ["singer", "concert"],
            "table_names_original": ["singer", "concert"],
            "column_names": [[-1, "*"], [0, "singer id"], [0, "name"], [1, "concert id"], [1, "singer id"]],
            "column_names_original": [[-1, "*"], [0, "singer_id"], [0, "name"], [1, "concert_id"], [1, "singer_id"]],
            "column_types": ["text", "number", "text", "number", "number"],
            "primary_keys": [1, 3],
            "foreign_keys": [[4, 1]],
        }
        text = build_schema_context("concert_singer", schema)
        self.assertIn("Database: concert_singer", text)
        self.assertIn("Table: singer", text)
        self.assertIn("- singer_id: number [PK]", text)
        self.assertIn("- name: text", text)
        self.assertIn("FK -> singer.singer_id", text)
        self.assertIn("Foreign keys:", text)
        self.assertNotIn('"*"', text)


class PromptTests(unittest.TestCase):
    def test_build_messages(self):
        cfg = {"system": "sys {schema}", "user": "Schema:\n{schema}\nQ: {question}"}
        messages = build_messages(cfg, "TABLE x", "how many?")
        self.assertEqual(messages[0]["role"], "system")
        self.assertEqual(messages[0]["content"], "sys {schema}")
        self.assertEqual(messages[1]["content"], "Schema:\nTABLE x\nQ: how many?")


class ExtractTests(unittest.TestCase):
    def test_direct_plain(self):
        out = extract_direct("SELECT count(*) FROM singer;")
        self.assertEqual(out["pred_sql"], "SELECT count(*) FROM singer")
        self.assertTrue(out["parse_ok"])

    def test_direct_fence_and_prose(self):
        out = extract_direct("Here is the query:\n```sql\nSELECT name FROM singer WHERE name = 'a;b'\n```")
        self.assertEqual(out["pred_sql"], "SELECT name FROM singer WHERE name = 'a;b'")
        self.assertTrue(out["parse_ok"])
        self.assertEqual(out["extract_method"], "code_fence")

    def test_direct_empty(self):
        out = extract_direct("   ")
        self.assertFalse(out["parse_ok"])
        self.assertEqual(out["extract_method"], "empty")

    def test_cot_final_marker(self):
        raw = (
            "Reasoning:\nWe need singer names.\n\n"
            "Final SQL:\n```sql\nSELECT name FROM singer ORDER BY age DESC\n```"
        )
        out = extract_cot(raw)
        self.assertEqual(out["pred_sql"], "SELECT name FROM singer ORDER BY age DESC")
        self.assertTrue(out["parse_ok"])
        self.assertEqual(out["extract_method"], "final_marker_fence")

    def test_cot_last_fence_without_marker(self):
        raw = "Thinking...\n```sql\nSELECT 1\n```\nMore...\n```sql\nSELECT 2\n```"
        out = extract_cot(raw)
        self.assertEqual(out["pred_sql"], "SELECT 2")
        self.assertEqual(out["extract_method"], "last_code_fence")

    def test_extract_sql_dispatch(self):
        self.assertEqual(extract_sql("SELECT 1", {"output_mode": "direct"})["pred_sql"], "SELECT 1")
        self.assertEqual(extract_sql("Final SQL:\nSELECT 3", {"output_mode": "cot"})["pred_sql"], "SELECT 3")


class ConfigTests(unittest.TestCase):
    def test_resolve_default_config(self):
        cfg = resolve_experiment("exp_b0_direct")
        self.assertEqual(cfg["experiment"]["name"], "b0_direct")
        self.assertEqual(cfg["prompt"]["name"], "direct_sql")
        self.assertEqual(cfg["generation"]["max_new_tokens"], 192)
        out = output_dir_for(cfg)
        self.assertIn("b0_direct", out.parts)
        self.assertEqual(output_dir_for(cfg, root_override="tmp/out").name, "spider_test")

    def test_overrides_and_signature(self):
        cfg1 = resolve_experiment("exp_b0_direct", set_values={"dataset.limit": 2})
        cfg2 = resolve_experiment("exp_b0_direct", set_values={"dataset.limit": 3})
        self.assertEqual(cfg1["dataset"]["limit"], 2)
        self.assertNotEqual(config_signature(cfg1), config_signature(cfg2))
        cfg3 = resolve_experiment("exp_b1_cot")
        self.assertEqual(cfg3["prompt"]["output_mode"], "cot")


class DatasetTests(unittest.TestCase):
    def test_load_limited_examples(self):
        examples, tables_map, db_root = load_examples(
            {"name": "spider_dev", "questions_file": "data/dev.json",
             "tables_file": "data/tables.json", "db_root": "database/spider", "limit": 2}
        )
        self.assertEqual(len(examples), 2)
        self.assertEqual(examples[0].id, "spider_dev::0")
        self.assertIn(examples[0].db_id, tables_map)
        self.assertTrue((db_root / examples[0].db_id / f"{examples[0].db_id}.sqlite").is_file())


class StatsTests(unittest.TestCase):
    def test_describe(self):
        dist = describe([1, 2, 3, 4, 5])
        self.assertEqual(dist["count"], 5)
        self.assertEqual(dist["median"], 3)
        self.assertEqual(dist["max"], 5)
        self.assertEqual(describe([]), {"count": 0})


if __name__ == "__main__":
    unittest.main()
