"""Unit tests for the GO-006 benchmark tools' pure functions.

No model, engine, network or third-party package is needed:
    python3 -I -B -m unittest discover -s tools/inference-bench -p 'test_*.py'
"""

import json
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import bench  # noqa: E402
import make_generation_schema as mgs  # noqa: E402

STDERR_SAMPLE = """
common_perf_print: prompt eval time =     339.59 ms /   621 tokens (    0.55 ms per token)
common_perf_print:        eval time =    1217.31 ms /   255 runs   (    4.77 ms per token,   209.48 tokens per second)
        2.66 real         0.73 user         0.31 sys
          1005255680  maximum resident set size
"""


class ParseTimingsTest(unittest.TestCase):
    def test_parses_llama_and_time_output(self):
        t = bench.parse_timings(STDERR_SAMPLE)
        self.assertEqual(t["prompt_tokens"], 621)
        self.assertEqual(t["eval_tokens"], 255)
        self.assertAlmostEqual(t["tokens_per_s"], 209.5)
        self.assertAlmostEqual(t["peak_rss_mib"], 958.7)
        self.assertFalse(t["grammar_failed"])

    def test_detects_grammar_failures(self):
        self.assertTrue(bench.parse_timings("failed to parse grammar")["grammar_failed"])
        self.assertTrue(bench.parse_timings('error: JSON schema conversion failed:')["grammar_failed"])

    def test_missing_timings_yield_no_numbers(self):
        t = bench.parse_timings("")
        self.assertNotIn("tokens_per_s", t)
        self.assertNotIn("peak_rss_mib", t)

    def test_zero_eval_time_does_not_divide(self):
        t = bench.parse_timings("eval time =   0.00 ms /   0 runs")
        self.assertNotIn("tokens_per_s", t)


class ExtractJsonTest(unittest.TestCase):
    def test_strict_json_accepted(self):
        self.assertEqual(bench.extract_json('  {"a": 1}\n'), ({"a": 1}, True))

    def test_markdown_fenced_output_is_rejected(self):
        # GO-006 finding 1: fenced output must count as a failure.
        self.assertEqual(bench.extract_json('```json\n{"a": 1}\n```'), (None, False))

    def test_prose_and_truncation_rejected(self):
        self.assertEqual(bench.extract_json('Here you go: {"a": 1}'), (None, False))
        self.assertEqual(bench.extract_json('{"a": '), (None, False))


class ChatPromptTest(unittest.TestCase):
    def test_user_text_stays_in_user_turn(self):
        prompt = bench.chat_prompt("SYSTEM RULES", "user intent")
        system_part, user_part = prompt.split("<|im_start|>user\n", 1)
        self.assertIn("SYSTEM RULES", system_part)
        self.assertNotIn("user intent", system_part)
        self.assertTrue(user_part.startswith("user intent<|im_end|>"))
        self.assertTrue(prompt.endswith("<|im_start|>assistant\n"))


class Sha256Test(unittest.TestCase):
    def test_known_digest(self):
        with tempfile.NamedTemporaryFile(delete=False) as handle:
            handle.write(b"abc")
        try:
            self.assertEqual(
                bench.sha256(pathlib.Path(handle.name)),
                "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            )
        finally:
            pathlib.Path(handle.name).unlink()


class GenerationProfileTest(unittest.TestCase):
    def test_true_subschemas_become_empty(self):
        self.assertEqual(mgs.replace_true({"a": True, "b": [{"c": True}]}), {"a": {}, "b": [{"c": {}}]})

    def test_false_and_non_schema_booleans_untouched(self):
        self.assertEqual(mgs.replace_true({"a": False}), {"a": False})

    def test_bounds_are_capped_not_raised(self):
        capped = mgs.cap_bounds({"maxItems": 1000, "x": {"maxLength": 4096, "maxProperties": 3}}, 8, 60)
        self.assertEqual(capped, {"maxItems": 8, "x": {"maxLength": 60, "maxProperties": 3}})

    def test_parent_required_and_properties_pushed_into_branches(self):
        schema = {
            "required": ["id", "op"],
            "properties": {"id": {"type": "string"}, "op": {"enum": ["a", "b"]}},
            "oneOf": [
                {"required": ["x"], "properties": {"id": {}, "op": {"const": "a"}, "x": {}}},
                {"properties": {"op": {"const": "b"}}},
            ],
        }
        out = mgs.push_into_one_of(schema)
        self.assertNotIn("required", out)
        a, b = out["oneOf"]
        self.assertEqual(a["required"], ["id", "op", "x"])
        self.assertEqual(a["properties"]["id"], {"type": "string"})  # placeholder keeps parent definition
        self.assertEqual(a["properties"]["op"], {"const": "a"})      # branch override wins
        self.assertEqual(b["required"], ["id", "op"])
        self.assertEqual(b["properties"]["id"], {"type": "string"})

    def test_input_is_not_mutated(self):
        schema = {"required": ["id"], "properties": {"id": {}}, "oneOf": [{"properties": {}}]}
        before = json.dumps(schema, sort_keys=True)
        mgs.push_into_one_of(schema)
        self.assertEqual(json.dumps(schema, sort_keys=True), before)

    def test_cli_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = pathlib.Path(tmp, "s.json"), pathlib.Path(tmp, "o.json")
            src.write_text(json.dumps({"type": "array", "maxItems": 999, "items": True}))
            self.assertEqual(mgs.main(["x", str(src), str(dst)]), 0)
            self.assertEqual(json.loads(dst.read_text()), {"type": "array", "maxItems": 8, "items": {}})


class IntentsFileTest(unittest.TestCase):
    def test_intents_are_unique_and_synthetic(self):
        data = json.loads((HERE / "intents-v0.json").read_text(encoding="utf-8"))
        ids = [i["id"] for i in data["intents"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(isinstance(i["text"], str) and i["text"].strip() for i in data["intents"]))
        self.assertNotRegex(json.dumps(data), r"[\w.+-]+@[\w-]+\.[\w.]+")


if __name__ == "__main__":
    unittest.main()
