"""Unit tests for the GO-006 benchmark tools' pure functions.

No model, engine, network or third-party package is needed:
    python3 -I -B -m unittest discover -s tools/inference-bench -p 'test_*.py'
"""

import contextlib
import io
import json
import os
import pathlib
import stat
import sys
import tempfile
import textwrap
import time
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import bench  # noqa: E402
import check_references  # noqa: E402
import summarize  # noqa: E402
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


class TimingConsistencyTest(unittest.TestCase):
    RESULTS = HERE.parents[1] / "docs" / "research" / "go-006-results"

    def test_rules(self):
        ok = {"wall_s": 2.7, "prompt_ms": 95.0, "eval_ms": 1590.0, "total_ms": 1790.0}
        self.assertTrue(bench.timings_consistent(ok))
        self.assertFalse(bench.timings_consistent({**ok, "eval_ms": 704418.36}))
        self.assertFalse(bench.timings_consistent({**ok, "prompt_ms": 231493.79}))
        self.assertFalse(bench.timings_consistent({**ok, "total_ms": 500.0}))
        self.assertTrue(bench.timings_consistent({"wall_s": 2.0, "prompt_ms": 0.0, "eval_ms": 2040.0}))  # tolerance
        self.assertIsNone(bench.timings_consistent({"wall_s": 0.6}))

    def test_eval_regex_never_reads_the_prompt_line(self):
        stderr = ("eval time =  1000.00 ms /   10 runs\n"
                  "prompt eval time =  50.00 ms /   600 tokens\n"
                  "total time =  1100.00 ms /   610 tokens\n")
        t = bench.parse_timings(stderr)
        self.assertEqual((t["eval_ms"], t["prompt_ms"], t["total_ms"]), (1000.0, 50.0, 1100.0))
        only_prompt = bench.parse_timings("prompt eval time =  50.00 ms /   600 tokens\n")
        self.assertNotIn("eval_ms", only_prompt)

    def test_inconsistent_run_gets_no_throughput(self):
        args = type("A", (), {"grammar_schema": None, "n_predict": 1500, "sandbox_no_network": False})()
        result = bench.RunResult(0, False, b'{"a": 1}',
                                 b"eval time = 704418.36 ms / 345 runs\nprompt eval time = 92.59 ms / 615 tokens\n",
                                 wall_s=2.67)
        record, _ = bench.evaluate(result, args, None, {}, "B07")
        self.assertFalse(record["timings_consistent"])
        self.assertNotIn("tokens_per_s", record)
        self.assertEqual(record["eval_ms"], 704418.36)  # raw value kept for audit

    def test_committed_records_regression(self):
        """The anomalies found in review are detected, and only they are excluded."""
        records = {}
        for path in sorted(self.RESULTS.glob("*.jsonl")):
            for line in path.read_text().splitlines():
                r = json.loads(line)
                records[(path.stem, r["intent"])] = r
        flagged = {key for key, r in records.items() if bench.timings_consistent(r) is False}
        self.assertIn(("q05-gramnorm", "B07"), flagged)
        self.assertIn(("q15-gramnorm", "B05"), flagged)
        self.assertEqual(len(flagged), 6)
        for key, r in records.items():
            if key not in flagged and "eval_ms" in r:
                self.assertLessEqual(r.get("prompt_ms", 0) + r["eval_ms"],
                                     r["wall_s"] * 1000 + bench.TIMING_TOLERANCE_MS, key)
        s = summarize.summarize([r for (f, _), r in records.items() if f == "q05-gramnorm"])
        self.assertEqual(s["timing_excluded"], 1)
        self.assertGreater(s["tok_s_median"], 100)  # the 0.5 tok/s artifact is gone


class ExtractJsonTest(unittest.TestCase):
    def test_strict_json_accepted(self):
        self.assertEqual(bench.extract_json('  {"a": 1}\n'), ({"a": 1}, True))

    def test_markdown_fenced_output_is_rejected(self):
        # GO-006 finding 1: fenced output must count as a failure.
        self.assertEqual(bench.extract_json('```json\n{"a": 1}\n```'), (None, False))

    def test_prose_and_truncation_rejected(self):
        self.assertEqual(bench.extract_json('Here you go: {"a": 1}'), (None, False))
        self.assertEqual(bench.extract_json('{"a": '), (None, False))

    def test_non_finite_numbers_rejected(self):
        for text in ('{"a": NaN}', '{"a": Infinity}', '[-Infinity]', '{"a": 1e999}', '-1e400'):
            with self.subTest(text=text):
                self.assertEqual(bench.extract_json(text), (None, False))
        self.assertEqual(bench.extract_json('{"a": 1.5e3}'), ({"a": 1500.0}, True))

    def test_duplicate_keys_rejected_at_any_depth(self):
        for text in ('{"a": 1, "a": 2}', '{"x": {"id": "p", "id": "q"}}', '[{"k": 1, "k": 1}]'):
            with self.subTest(text=text):
                self.assertEqual(bench.extract_json(text), (None, False))

    def test_more_malformed_outputs_rejected(self):
        for text in ('\ufeff{"a": 1}', '{"a": 1} trailing', '{"a": 1}}', "", "   ", "[end of text]",
                     "[" * 100000 + "]" * 100000, '{"a": 1,}', "{'a': 1}", '{"a": 01}'):
            with self.subTest(text=text[:20]):
                self.assertEqual(bench.extract_json(text), (None, False))

    def test_two_values_rejected(self):
        self.assertEqual(bench.extract_json('{"a": 1}\n{"a": 2}'), (None, False))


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
        schema = {"properties": {"a": True}, "items": True, "oneOf": [True, {"not": True}]}
        self.assertEqual(
            mgs.normalize(schema), {"properties": {"a": {}}, "items": {}, "oneOf": [{}, {"not": {}}]}
        )

    def test_true_valued_data_keywords_untouched(self):
        schema = {
            "type": "object",
            "properties": {
                "confirm": {"const": True},
                "tags": {"type": "array", "uniqueItems": True, "items": {"enum": [True, False]}},
                "flag": {"type": "boolean", "default": True},
            },
        }
        self.assertEqual(mgs.normalize(schema), schema)
        self.assertEqual(mgs.make_profile(schema), schema)

    def test_additional_properties_false_kept_other_false_rejected(self):
        self.assertEqual(mgs.normalize({"additionalProperties": False}), {"additionalProperties": False})
        for schema in ({"items": False}, {"properties": {"a": False}}, False):
            with self.subTest(schema=schema), self.assertRaises(mgs.Unsupported):
                mgs.normalize(schema)

    def test_unsupported_keywords_rejected(self):
        for schema in (
            {"if": {}, "then": {}},
            {"dependentRequired": {"a": ["b"]}},
            {"properties": {"a": {"format": "email"}}},
            {"$dynamicRef": "#x"},
            {"oneOf": []},
            {"properties": []},
            {"items": 3},
        ):
            with self.subTest(schema=schema), self.assertRaises(mgs.Unsupported):
                mgs.normalize(schema)

    def test_bounds_are_capped_not_raised(self):
        capped = mgs.cap_bounds({"maxItems": 1000, "properties": {"x": {"maxLength": 4096, "maxProperties": 3}}}, 8, 60)
        self.assertEqual(capped, {"maxItems": 8, "properties": {"x": {"maxLength": 60, "maxProperties": 3}}})

    def test_bounds_inside_data_are_not_capped(self):
        schema = {"properties": {"maxItems": {"const": 1000}}, "enum": [{"maxLength": 4096}]}
        self.assertEqual(mgs.cap_bounds(schema, 8, 60), schema)

    def test_cap_below_minimum_rejected(self):
        for schema in ({"minItems": 9, "maxItems": 20}, {"properties": {"s": {"minLength": 61}}}):
            with self.subTest(schema=schema), self.assertRaises(mgs.Unsupported):
                mgs.cap_bounds(schema, 8, 60)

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
        self.assertEqual(a["properties"]["op"], {"const": "a"})      # const ∈ enum: exact intersection
        self.assertEqual(b["required"], ["id", "op"])
        self.assertEqual(b["properties"]["id"], {"type": "string"})

    def test_conflicting_parent_and_branch_constraints_are_intersected(self):
        def one(parent, branch):
            schema = {"properties": {"p": parent}, "oneOf": [{"properties": {"p": branch}}]}
            return mgs.push_into_one_of(schema)["oneOf"][0]["properties"]["p"]

        self.assertEqual(one({"enum": ["a", "b", "c"]}, {"enum": ["c", "b", "z"]}), {"enum": ["c", "b"]})
        self.assertEqual(one({"type": "string"}, {"maxLength": 5}), {"type": "string", "maxLength": 5})
        self.assertEqual(one({"type": "string"}, {"type": "string"}), {"type": "string"})
        # The branch must not replace (widen) the parent: both constraints survive.
        self.assertEqual(one({"type": "integer", "maximum": 10}, {"minimum": 0}),
                         {"type": "integer", "maximum": 10, "minimum": 0})

    def test_unsatisfiable_or_non_mergeable_conflicts_rejected(self):
        for parent, branch in (
            ({"type": "string"}, {"type": "integer"}),
            ({"enum": ["a"]}, {"const": "z"}),
            ({"enum": ["a"]}, {"enum": ["b"]}),
            ({"maximum": 10}, {"maximum": 5}),
            ({"$ref": "#/$defs/x"}, {"const": "a"}),
            ({"properties": {"k": {}}}, {"type": "object"}),
        ):
            schema = {"properties": {"p": parent}, "oneOf": [{"properties": {"p": branch}}]}
            with self.subTest(parent=parent, branch=branch), self.assertRaises(mgs.Unsupported):
                mgs.push_into_one_of(schema)

    def test_parent_keywords_that_cannot_be_pushed_down_rejected(self):
        schema = {"properties": {"a": {}}, "additionalProperties": False, "oneOf": [{"properties": {}}]}
        with self.assertRaises(mgs.Unsupported):
            mgs.push_into_one_of(schema)

    def test_input_is_not_mutated(self):
        schema = {"required": ["id"], "properties": {"id": True}, "oneOf": [{"properties": {"id": True}}],
                  "maxItems": 100}
        before = json.dumps(schema, sort_keys=True)
        mgs.make_profile(schema)
        self.assertEqual(json.dumps(schema, sort_keys=True), before)

    def test_stages_reproduce_report_variants(self):
        schema = {"properties": {"a": True}, "maxItems": 100, "required": ["a"], "oneOf": [{"properties": {}}]}
        self.assertEqual(mgs.make_profile(schema, through="true")["maxItems"], 100)
        self.assertIn("required", mgs.make_profile(schema, through="caps"))
        self.assertEqual(mgs.make_profile(schema, through="caps")["maxItems"], 8)
        self.assertNotIn("required", mgs.make_profile(schema, through="oneof"))

    def test_cli_round_trip_and_unsupported_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = pathlib.Path(tmp, "s.json"), pathlib.Path(tmp, "o.json")
            src.write_text(json.dumps({"type": "array", "maxItems": 999, "items": True}))
            self.assertEqual(mgs.main(["x", str(src), str(dst)]), 0)
            self.assertEqual(json.loads(dst.read_text()), {"type": "array", "maxItems": 8, "items": {}})
            src.write_text(json.dumps({"if": True}))
            dst.unlink()
            self.assertEqual(mgs.main(["x", str(src), str(dst)]), 1)
            self.assertFalse(dst.exists())


try:
    from jsonschema import Draft202012Validator
except ImportError:  # optional: run with a venv that has jsonschema to enable
    Draft202012Validator = None

# A synthetic schema using every construct the transform rewrites, shaped like AppSpec.
DIFF_SCHEMA = {
    "$defs": {
        "id": {"type": "string", "pattern": "^[a-z][a-zA-Z0-9]*$", "maxLength": 40},
        "action": {
            "type": "object",
            "required": ["id", "op"],
            "properties": {"id": {"$ref": "#/$defs/id"}, "op": {"enum": ["create", "delete", "set"]},
                           "kind": {"enum": ["a", "b", "c"]}},
            "oneOf": [
                {"required": ["entity"], "additionalProperties": False,
                 "properties": {"id": True, "op": {"const": "create"}, "entity": {"$ref": "#/$defs/id"},
                                "kind": {"enum": ["b", "c", "z"]}}},
                {"required": ["confirm"], "additionalProperties": False,
                 "properties": {"id": True, "op": {"const": "delete"}, "confirm": {"const": True}}},
                {"required": ["value"], "additionalProperties": False,
                 "properties": {"id": True, "op": {"const": "set"}, "value": {"type": "integer", "maximum": 9}}},
            ],
        },
    },
    "type": "object",
    "required": ["actions"],
    "additionalProperties": False,
    "properties": {
        "actions": {"type": "array", "maxItems": 1000, "items": {"$ref": "#/$defs/action"}},
        "tags": {"type": "array", "uniqueItems": True, "maxItems": 5, "items": {"type": "string", "maxLength": 4096}},
        "extra": True,
    },
}


def diff_instances():
    """Valid and invalid documents, including the edge cases the review asked about."""
    ok_actions = [
        {"id": "add", "op": "create", "entity": "item"},
        {"id": "add", "op": "create", "entity": "item", "kind": "b"},
        {"id": "rm", "op": "delete", "confirm": True},
        {"id": "s", "op": "set", "value": 3},
    ]
    bad_actions = [
        {"op": "create", "entity": "item"},                          # parent required id
        {"id": "add", "entity": "item"},                             # parent required op
        {"id": "Add", "op": "create", "entity": "item"},             # parent id pattern
        {"id": "add", "op": "create", "entity": "item", "kind": "a"},  # in parent enum only
        {"id": "add", "op": "create", "entity": "item", "kind": "z"},  # in branch enum only
        {"id": "rm", "op": "delete", "confirm": 1},                  # const true is not 1
        {"id": "rm", "op": "delete", "confirm": {}},                 # const true is not {}
        {"id": "rm", "op": "delete"},
        {"id": "s", "op": "create", "value": 3},
        {"id": "s", "op": "set", "value": 10},
        {"id": "s", "op": "set", "value": 3, "entity": "x"},
        {"id": "add", "op": "remove", "entity": "item"},
    ]
    docs = [{"actions": [a]} for a in ok_actions + bad_actions]
    docs += [
        {"actions": []},
        {"actions": [], "tags": ["x", "x"]},          # uniqueItems true must survive
        {"actions": [], "tags": ["x", "y"]},
        {"actions": [], "extra": {"anything": [1]}},  # true subschema
        {"actions": [], "unknown": 1},
        {"actions": [ok_actions[0]] * 9},             # beyond the 8-item cap
        {"actions": [], "tags": ["x" * 61]},          # beyond the 60-char cap
        {},
    ]
    return docs


@unittest.skipUnless(Draft202012Validator, "jsonschema not installed")
class DifferentialProfileTest(unittest.TestCase):
    """Compare acceptance of the full schema and each profile stage on the same documents."""

    def accepts(self, schema, doc):
        return Draft202012Validator(schema).is_valid(doc)

    def test_true_and_oneof_stages_preserve_acceptance(self):
        normalized = mgs.normalize(DIFF_SCHEMA)
        pushed = mgs.push_into_one_of(normalized)
        for doc in diff_instances():
            with self.subTest(doc=doc):
                expected = self.accepts(DIFF_SCHEMA, doc)
                self.assertEqual(self.accepts(normalized, doc), expected)
                self.assertEqual(self.accepts(pushed, doc), expected)

    def test_caps_only_narrow(self):
        profile = mgs.make_profile(DIFF_SCHEMA)
        narrowed = 0
        for doc in diff_instances():
            with self.subTest(doc=doc):
                if self.accepts(profile, doc):
                    self.assertTrue(self.accepts(DIFF_SCHEMA, doc))
                elif self.accepts(DIFF_SCHEMA, doc):
                    narrowed += 1
        self.assertEqual(narrowed, 2)  # exactly the 9-action and 61-char documents

    def test_old_transform_bug_is_caught(self):
        # Regression: rewriting `"const": true` to `{}` changes acceptance.
        broken = json.loads(json.dumps(DIFF_SCHEMA))
        broken["$defs"]["action"]["oneOf"][1]["properties"]["confirm"] = {"const": {}}
        doc = {"actions": [{"id": "rm", "op": "delete", "confirm": True}]}
        self.assertNotEqual(self.accepts(broken, doc), self.accepts(DIFF_SCHEMA, doc))


FAKE_ENGINE = textwrap.dedent("""\
    import os, subprocess, sys, time
    mode = __MODE__
    args = sys.argv[1:]
    if mode == "ok":
        sys.stdout.write('{"schemaVersion": 0}')
        sys.stderr.write("common_perf_print:        eval time =  10.00 ms /   12 runs\\n")
    elif mode == "grammar_fail":
        sys.stderr.write("parse: error parsing grammar\\nfailed to parse grammar\\n")
        sys.stdout.write('{"schemaVersion": 0}')
    elif mode == "convert_fail":
        sys.stderr.write("error: JSON schema conversion failed\\n")
        sys.exit(1)
    elif mode == "fenced":
        sys.stdout.write('```json\\n{}\\n```')
    elif mode == "length":
        sys.stdout.write('{"a": ')
        sys.stderr.write("common_perf_print:        eval time =  10.00 ms /   {n} runs\\n".format(n=args[args.index("-n") + 1]))
    elif mode == "sleep":
        time.sleep(60)
    elif mode == "flood":
        while True:
            sys.stdout.write("x" * 65536)
            sys.stdout.flush()
    elif mode == "badutf8":
        sys.stdout.buffer.write(b'{"a": "\\xff"}')
    elif mode == "orphan":
        # A grandchild that inherits stdout and outlives the engine.
        subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)"])
        time.sleep(60)
    # Report which prompt file was used so the test can check cleanup.
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "seen.txt"), "a") as f:
        f.write(args[args.index("-f") + 1] + "\\n")
""")


class FakeEngineMixin:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def fake(self, mode: str) -> pathlib.Path:
        path = self.tmp / f"fake-{mode}"
        path.write_text(f"#!{sys.executable} -I\n" + FAKE_ENGINE.replace("__MODE__", repr(mode)))
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path


class RunBoundedTest(FakeEngineMixin, unittest.TestCase):
    def test_success_is_captured(self):
        result = bench.run_bounded([str(self.fake("ok")), "-f", "p", "-n", "5"], timeout=30)
        self.assertEqual(result.exit_code, 0)
        self.assertFalse(result.timed_out)
        self.assertEqual(result.overflow, set())
        self.assertEqual(result.stdout, b'{"schemaVersion": 0}')

    def test_timeout_kills_and_reaps(self):
        started = time.monotonic()
        result = bench.run_bounded([str(self.fake("sleep")), "-f", "p"], timeout=1)
        self.assertTrue(result.timed_out)
        self.assertIsNone(result.exit_code)
        self.assertLess(time.monotonic() - started, 15)

    def test_output_is_bounded_and_process_killed(self):
        result = bench.run_bounded([str(self.fake("flood")), "-f", "p"], timeout=30, max_bytes=100_000)
        self.assertIn("stdout", result.overflow)
        self.assertLessEqual(len(result.stdout), 100_000)
        self.assertFalse(result.timed_out)

    def test_grandchild_holding_pipes_is_killed_with_the_group(self):
        started = time.monotonic()
        result = bench.run_bounded([str(self.fake("orphan")), "-f", "p"], timeout=1)
        self.assertTrue(result.timed_out)
        self.assertNotIn("pipe_not_closed", result.overflow)
        self.assertLess(time.monotonic() - started, 15)


class ClassifyTest(unittest.TestCase):
    def result(self, **kw):
        base = {"exit_code": 0, "timed_out": False, "stdout": b"", "stderr": b""}
        base.update(kw)
        return bench.RunResult(**base)

    def test_status_precedence(self):
        ok_timings = {"grammar_failed": False, "eval_tokens": 10}
        cases = [
            (self.result(spawn_failed=True, exit_code=None), True, False, ok_timings, "spawn_failed"),
            (self.result(timed_out=True, exit_code=None), True, True, ok_timings, "timeout"),
            (self.result(overflow={"stdout"}), True, True, ok_timings, "output_overflow"),
            (self.result(exit_code=1), True, False, ok_timings, "nonzero_exit"),
            (self.result(), True, True, {"grammar_failed": True, "eval_tokens": 10}, "grammar_failed"),
            (self.result(), False, True, {"grammar_failed": True, "eval_tokens": 10}, "ok"),
            (self.result(), True, False, {"grammar_failed": False, "eval_tokens": 1500}, "length_limit"),
            (self.result(), True, False, ok_timings, "invalid_json"),
            (self.result(), True, True, ok_timings, "ok"),
        ]
        for result, constrained, parsed, timings, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(bench.classify(result, constrained, parsed, timings, 1500), expected)


class HarnessEndToEndTest(FakeEngineMixin, unittest.TestCase):
    """Drive bench.main with a fake engine: real subprocess path, no model, no network."""

    def run_main(self, mode, grammar=True, extra=()):
        model = self.tmp / "model.gguf"
        model.write_bytes(b"not a model")
        schema = self.tmp / "schema.json"
        schema.write_text('{"type": "object"}')
        out = self.tmp / f"{mode}.jsonl"
        argv = ["bench", "--llama-bin", str(self.fake(mode)), "--model", str(model),
                "--model-sha256", bench.sha256(model), "--full-schema", str(schema),
                "--no-time-wrapper", "--limit", "1", "--n-predict", "50", "--timeout", "2",
                "--max-output-bytes", "100000", "--out", str(out), *extra]
        if grammar:
            argv += ["--grammar-schema", str(schema)]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bench.main(argv), 0)
        records = [json.loads(line) for line in out.read_text().splitlines()]
        self.assertEqual(len(records), 1)
        return records[0]

    def test_statuses_from_fake_engine(self):
        expectations = {
            "ok": ("ok", True),
            "grammar_fail": ("grammar_failed", False),
            "convert_fail": ("nonzero_exit", False),
            "fenced": ("invalid_json", False),
            "length": ("length_limit", False),
            "sleep": ("timeout", False),
            "flood": ("output_overflow", False),
            "badutf8": ("invalid_json", False),
        }
        for mode, (status, constrained_ok) in expectations.items():
            with self.subTest(mode=mode):
                record = self.run_main(mode)
                self.assertEqual(record["status"], status)
                self.assertEqual(record["constrained_ok"], constrained_ok)
                self.assertIn("full_schema_sha256", record)
                self.assertEqual(record["grammar_schema_sha256"], record["full_schema_sha256"])

    def test_grammar_failure_with_valid_json_is_not_a_constrained_success(self):
        record = self.run_main("grammar_fail")
        self.assertTrue(record["json_parsed"])
        self.assertEqual(record["exit_code"], 0)
        self.assertFalse(record["constrained_ok"])

    def test_unconstrained_success_is_not_constrained_ok(self):
        record = self.run_main("ok", grammar=False)
        self.assertEqual(record["status"], "ok")
        self.assertFalse(record["constrained_ok"])
        self.assertIsNone(record["grammar_schema_sha256"])

    def test_prompt_files_are_cleaned_up_and_outputs_not_saved_by_default(self):
        self.run_main("ok")
        seen = (self.tmp / "seen.txt").read_text().split()
        self.assertTrue(seen)
        self.assertFalse(any(pathlib.Path(p).exists() for p in seen))
        self.assertEqual(sorted(p.name for p in self.tmp.glob("*.output.txt")), [])

    def test_missing_engine_is_classified_and_cleaned_up(self):
        model = self.tmp / "model.gguf"
        model.write_bytes(b"x")
        schema = self.tmp / "schema.json"
        schema.write_text('{"type": "object"}')
        out = self.tmp / "o.jsonl"
        before = set(pathlib.Path(tempfile.gettempdir()).glob("genos-bench-*"))
        with contextlib.redirect_stdout(io.StringIO()):
            rc = bench.main(["bench", "--llama-bin", str(self.tmp / "no-such-engine"), "--model", str(model),
                             "--model-sha256", bench.sha256(model), "--full-schema", str(schema),
                             "--grammar-schema", str(schema), "--no-time-wrapper", "--limit", "2",
                             "--out", str(out)])
        self.assertEqual(rc, 0)
        records = [json.loads(line) for line in out.read_text().splitlines()]
        self.assertEqual([r["status"] for r in records], ["spawn_failed", "spawn_failed"])
        self.assertFalse(any(r["constrained_ok"] for r in records))
        self.assertEqual(set(pathlib.Path(tempfile.gettempdir()).glob("genos-bench-*")), before)

    def test_checksum_mismatch_runs_nothing(self):
        model = self.tmp / "model.gguf"
        model.write_bytes(b"x")
        out = self.tmp / "o.jsonl"
        rc = bench.main(["bench", "--llama-bin", str(self.fake("ok")), "--model", str(model),
                         "--model-sha256", "0" * 64, "--full-schema", str(model), "--out", str(out)])
        self.assertEqual(rc, 2)
        self.assertFalse(out.exists())
        self.assertFalse((self.tmp / "seen.txt").exists())


CONSISTENT_SPEC = {
    "entities": [{"id": "expense", "fields": [{"id": "amount"}, {"id": "note"}]}],
    "state": [{"id": "total"}],
    "screens": [
        {"id": "home", "components": [
            {"kind": "list", "entity": "expense", "fields": ["amount"], "rowActions": ["remove"]},
            {"kind": "form", "entity": "expense", "action": "add", "fields": ["amount", "note"]},
            {"kind": "button", "action": "goHome"},
            {"kind": "stat", "value": {"kind": "aggregate", "fn": "sum", "entity": "expense", "field": "amount"}},
        ]}
    ],
    "actions": [
        {"id": "add", "op": "create", "entity": "expense",
         "values": {"amount": {"kind": "input", "field": "amount"}, "note": {"kind": "input", "field": "note"}}},
        {"id": "remove", "op": "delete", "entity": "expense", "confirm": True},
        {"id": "bump", "op": "setState", "state": "total",
         "value": {"kind": "binary", "op": "add", "left": {"kind": "state", "id": "total"},
                   "right": {"kind": "literal", "value": 1}}},
        {"id": "goHome", "op": "navigate", "screen": "home"},
        {"id": "both", "op": "sequence", "steps": ["add", "bump"]},
    ],
}


class ReferenceHeuristicTest(unittest.TestCase):
    def test_consistent_spec_has_no_problems(self):
        self.assertEqual(check_references.unresolved_references(CONSISTENT_SPEC), [])

    def test_each_dangling_reference_is_reported(self):
        mutations = [
            (lambda s: s["screens"][0]["components"][0].update(entity="income"), "unknown entity 'income'"),
            (lambda s: s["screens"][0]["components"][1]["fields"].append("date"), "unknown field 'date'"),
            (lambda s: s["screens"][0]["components"][0]["rowActions"].append("x"), "unknown action 'x'"),
            (lambda s: s["screens"][0]["components"][2].update(action="nope"), "unknown action 'nope'"),
            (lambda s: s["actions"][0]["values"].update(date={"kind": "literal", "value": 1}), "unknown field 'date'"),
            (lambda s: s["actions"][0]["values"]["amount"].update(field="amt"), "unknown field 'amt'"),
            (lambda s: s["actions"][2].update(state="score"), "unknown state 'score'"),
            (lambda s: s["actions"][2]["value"]["left"].update(id="score"), "unknown state 'score'"),
            (lambda s: s["actions"][3].update(screen="settings"), "unknown screen 'settings'"),
            (lambda s: s["actions"][4]["steps"].append("ghost"), "unknown action 'ghost'"),
            (lambda s: s["screens"][0]["components"][3]["value"].update(field="cost"), "unknown field 'cost'"),
        ]
        for mutate, fragment in mutations:
            with self.subTest(fragment=fragment):
                spec = json.loads(json.dumps(CONSISTENT_SPEC))
                mutate(spec)
                problems = check_references.unresolved_references(spec)
                self.assertTrue(any(fragment in p for p in problems), problems)

    def test_field_resolved_against_the_actions_entity(self):
        spec = json.loads(json.dumps(CONSISTENT_SPEC))
        spec["entities"].append({"id": "budget", "fields": [{"id": "limit"}]})
        spec["actions"][0]["values"]["limit"] = {"kind": "literal", "value": 5}
        self.assertTrue(check_references.unresolved_references(spec))

    def test_malformed_spec_does_not_crash(self):
        for spec in ({}, {"screens": [1, {"components": [None, {"kind": "list"}]}]}, {"actions": ["x", {}]}):
            with self.subTest(spec=spec):
                check_references.unresolved_references(spec)


class SummarizeTest(unittest.TestCase):
    def record(self, **kw):
        base = {"status": "ok", "constrained": True, "constrained_ok": True, "json_parsed": True,
                "schema_valid": True, "wall_s": 1.0, "model_sha256": "a" * 64, "grammar_schema_sha256": "b" * 64}
        base.update(kw)
        return base

    def test_schema_valid_fallback_is_not_counted_as_constrained_success(self):
        records = [self.record(), self.record(status="grammar_failed", constrained_ok=False)]
        s = summarize.summarize(records)
        self.assertEqual(s["constrained_ok"], 1)
        self.assertEqual(s["schema_valid"], 2)
        self.assertEqual(s["statuses"], {"grammar_failed": 1, "ok": 1})

    def test_unvalidated_and_unconstrained_runs(self):
        s = summarize.summarize([self.record(constrained=False, constrained_ok=False, schema_valid=None)])
        self.assertIsNone(s["constrained_ok"])
        self.assertFalse(s["schema_validated"])
        self.assertEqual(s["schema_valid"], 0)

    def test_nearest_rank_percentiles(self):
        values = [float(v) for v in range(1, 11)]
        self.assertEqual(summarize.nearest_rank(values, 50), 5.0)
        self.assertEqual(summarize.nearest_rank(values, 95), 10.0)
        self.assertIsNone(summarize.nearest_rank([], 50))


class IntentsFileTest(unittest.TestCase):
    def test_intents_are_unique_and_synthetic(self):
        data = json.loads((HERE / "intents-v0.json").read_text(encoding="utf-8"))
        ids = [i["id"] for i in data["intents"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(isinstance(i["text"], str) and i["text"].strip() for i in data["intents"]))
        self.assertNotRegex(json.dumps(data), r"[\w.+-]+@[\w-]+\.[\w.]+")


if __name__ == "__main__":
    unittest.main()
