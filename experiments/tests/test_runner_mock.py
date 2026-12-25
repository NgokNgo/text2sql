"""Runner tests with mocked generation (no real model/inference)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments.config import ConfigError, resolve_experiment
from experiments.runner import run_experiment


class _DummyModel:
    def __init__(self):
        self.device = "cpu"
        self.model_cfg = {}


def _fake_load_model(_cfg):
    return _DummyModel()


def _make_fake_generate(state: dict):
    def fake_generate(loaded, messages_list, generation_cfg, *, max_context_tokens=None):
        state["calls"] += 1
        results = []
        for _messages in messages_list:
            state["n"] = state.get("n", 0) + 1
            if state["n"] % 2 == 1:
                raw = "```sql\nSELECT count(*) FROM singer;\n```"
            else:
                raw = "I cannot answer this question."
            results.append(
                {
                    "raw_output": raw,
                    "prompt_tokens": 100 + state["n"],
                    "output_tokens": 5,
                    "finish_reason": "stop",
                }
            )
        return results

    return fake_generate


class RunnerMockTests(unittest.TestCase):
    def test_run_and_resume_without_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = resolve_experiment(
                "exp_b0_direct",
                set_values={"dataset.limit": 2, "runtime.output_root": tmp},
            )
            state = {"calls": 0}
            with patch("experiments.runner.load_model", _fake_load_model), patch(
                "experiments.runner.generate_batch", _make_fake_generate(state)
            ):
                summary = run_experiment(cfg)
                self.assertEqual(summary["completed"], 2)
                self.assertEqual(summary["errors"], 0)
                self.assertEqual(summary["parse_ok"], 1)
                out_dir = Path(summary["output_file"]).parent
                lines = Path(summary["output_file"]).read_text(encoding="utf-8").strip().splitlines()
                self.assertEqual(len(lines), 2)
                record = json.loads(lines[0])
                self.assertEqual(record["pred_sql"], "SELECT count(*) FROM singer")
                self.assertEqual(record["parse_ok"], True)
                self.assertTrue((out_dir / "resolved_config.yaml").is_file())
                self.assertTrue((out_dir / "summary.json").is_file())

                calls_after_first = state["calls"]
                summary_again = run_experiment(cfg)
                self.assertEqual(summary_again["completed"], 2)
                self.assertEqual(state["calls"], calls_after_first)  # resumed, no new inference

                cfg_diff = resolve_experiment(
                    "exp_b0_direct",
                    set_values={
                        "dataset.limit": 2,
                        "runtime.output_root": tmp,
                        "generation.max_new_tokens": 128,
                    },
                )
                with self.assertRaises(ConfigError):
                    run_experiment(cfg_diff)


if __name__ == "__main__":
    unittest.main()
