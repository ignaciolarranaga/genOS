"""Unit tests for manifest_checks.py (standard library only).

Run: python3 -I -B -m unittest discover -s evals/fixtures/appspec -p 'test_*.py'
"""

import copy
import json
import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import manifest_checks as mc  # noqa: E402

FIXTURES = HERE / "v0"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def load_spec(name):
    return load(name)


class ManifestTest(unittest.TestCase):
    def setUp(self):
        self.manifest = load("expectations.json")

    def errors(self, manifest=None):
        return mc.check_manifest(self.manifest if manifest is None else manifest)

    def assert_rejected(self, fragment, manifest=None):
        errors = self.errors(manifest)
        self.assertTrue(any(fragment in e for e in errors), errors)

    def entry(self, layer):
        return next(e for e in self.manifest["fixtures"] if e["layer"] == layer)

    def test_committed_manifest_is_sound(self):
        self.assertEqual(self.errors(), [])

    def test_non_object_and_empty_roots(self):
        for bad in ([], None, "x", {}):
            with self.subTest(bad=bad):
                self.assertTrue(mc.check_manifest(bad))
        self.manifest["fixtures"] = []
        self.assert_rejected("non-empty list")

    def test_schema_identity_and_root_keys(self):
        self.manifest["schema"] = "schemas/other.json"
        self.assert_rejected("schema must be")
        self.manifest = load("expectations.json")
        self.manifest["extra"] = 1
        self.assert_rejected("keys must be exactly")

    def test_duplicate_fixture_rejected(self):
        self.manifest["fixtures"].append(copy.deepcopy(self.manifest["fixtures"][0]))
        self.assert_rejected("listed 2 times")

    def test_every_layer_must_be_covered(self):
        for layer in mc.LAYER_KEYS:
            with self.subTest(layer=layer):
                manifest = load("expectations.json")
                manifest["fixtures"] = [e for e in manifest["fixtures"] if e["layer"] != layer]
                self.assert_rejected(f"no fixtures for layer {layer!r}", manifest)

    def test_missing_required_key_rejected_for_every_layer(self):
        for layer, (required, _optional) in mc.LAYER_KEYS.items():
            for key in sorted(required - {"layer"}):
                with self.subTest(layer=layer, key=key):
                    self.setUp()
                    del self.entry(layer)[key]
                    self.assert_rejected("missing")

    def test_unknown_key_rejected_for_every_layer(self):
        for layer in mc.LAYER_KEYS:
            with self.subTest(layer=layer):
                self.setUp()
                self.entry(layer)["expected"] = "pass"
                self.assert_rejected("unknown keys ['expected']")
        self.setUp()
        self.entry("valid")["keyword"] = "enum"
        self.assert_rejected("unknown keys ['keyword']")

    def test_layer_and_directory_must_agree(self):
        entry = self.entry("semantic")
        entry["layer"] = "valid"
        del entry["code"], entry["path"]
        self.assert_rejected("must live in valid/")

    def test_malformed_fields_rejected(self):
        cases = [
            ("valid", "layer", "unknown", "layer must be one of"),
            ("valid", "layer", ["valid"], "layer must be one of"),
            ("valid", "fixture", "../schemas/appspec-v0.schema.json", "fixture must match"),
            ("valid", "fixture", "valid/Expense.json", "fixture must match"),
            ("valid", "fixture", ["valid/a.json"], "fixture must match"),
            ("valid", "reason", "", "reason must be"),
            ("valid", "reason", None, "reason must be"),
            ("schema", "instancePath", "capabilities/2", "instancePath must be"),
            ("schema", "instancePath", 2, "instancePath must be"),
            ("schema", "keyword", "", "keyword must be"),
            ("schema", "keyword", "en um", "keyword must be"),
            ("semantic", "code", "type_mismatch", "code must match"),
            ("semantic", "code", None, "code must match"),
            ("semantic", "path", "/actions/0/../x", "path must be"),
        ]
        for layer, key, bad, fragment in cases:
            with self.subTest(layer=layer, key=key, bad=bad):
                self.setUp()
                self.entry(layer)[key] = bad
                self.assert_rejected(fragment)

    def test_non_object_entry_rejected(self):
        self.manifest["fixtures"].append("valid/x.json")
        self.assert_rejected("must be an object")


class BehaviorManifestTest(unittest.TestCase):
    def setUp(self):
        self.manifest = load("expectations.json")
        self.behavior = load("behavior.json")

    def errors(self):
        return mc.check_behavior_manifest(self.behavior, self.manifest, load_spec)

    def assert_rejected(self, fragment):
        errors = self.errors()
        self.assertTrue(any(fragment in e for e in errors), errors)

    @property
    def first(self):
        return self.behavior["scenarios"][0]

    def test_committed_behavior_is_sound(self):
        self.assertEqual(self.errors(), [])

    def test_absent_or_empty_scenarios_rejected(self):
        for bad in (None, [], {}, "x"):
            with self.subTest(bad=bad):
                self.setUp()
                self.behavior["scenarios"] = bad
                self.assert_rejected("scenarios must be a non-empty list")
        self.setUp()
        del self.behavior["scenarios"]
        self.assert_rejected("scenarios must be a non-empty list")
        for bad in ([], None, "x"):
            with self.subTest(root=bad):
                self.assertTrue(mc.check_behavior_manifest(bad, self.manifest, load_spec))

    def test_duplicate_scenario_id_rejected(self):
        self.behavior["scenarios"].append(copy.deepcopy(self.first))
        self.assert_rejected("duplicate scenario id")

    def test_scenario_keys_must_be_exact(self):
        for key in sorted(mc.SCENARIO_KEYS):
            with self.subTest(missing=key):
                self.setUp()
                del self.first[key]
                self.assertTrue(self.errors())
        self.setUp()
        self.first["skip"] = True
        self.assert_rejected("keys must be exactly")

    def test_expect_keys_must_be_exact(self):
        for key in sorted(mc.EXPECT_KEYS):
            with self.subTest(missing=key):
                self.setUp()
                del self.first["expect"][key]
                self.assert_rejected("expect keys must be exactly")
        self.setUp()
        self.first["expect"]["ignored"] = 1
        self.assert_rejected("expect keys must be exactly")

    def test_fixture_must_be_a_listed_valid_fixture(self):
        for bad in (
            "invalid-semantic/duplicate-action-id.json",
            "valid/not-listed.json",
            "../../../schemas/appspec-v0.schema.json",
            None,
            ["valid/table-tennis.json"],
        ):
            with self.subTest(bad=bad):
                self.setUp()
                self.first["fixture"] = bad
                self.assert_rejected("fixture must be one of the listed valid fixtures")

    def test_unknown_references_rejected(self):
        self.first["dispatch"].append("launchRockets")
        self.assert_rejected("unknown actions ['launchRockets']")
        self.setUp()
        self.first["expect"]["state"]["score"] = 3
        self.assert_rejected("unknown state ['score']")
        self.setUp()
        self.first["expect"]["recordCount"]["game"] = 0
        self.assert_rejected("unknown entities ['game']")

    def test_scenario_must_assert_something(self):
        self.first["expect"]["state"] = {}
        self.first["expect"]["recordCount"] = {}
        self.assert_rejected("must assert at least one")

    def test_malformed_expectations_rejected(self):
        cases = [
            ("rejected", [99], "strictly increasing indexes"),
            ("rejected", [-1], "strictly increasing indexes"),
            ("rejected", [4, 4], "strictly increasing indexes"),
            ("rejected", [True], "list of integers"),
            ("rejected", "4", "list of integers"),
            ("state", [], "expect.state must be an object"),
            ("state", {"a": [3]}, "declared state types"),
            ("state", {"a": True}, "declared state types"),
            ("state", {"a": 3.0}, "declared state types"),
            ("state", {"a": "3"}, "declared state types"),
            ("state", {"a": None}, "declared state types"),
            ("state", {"phase": "finished"}, "declared state types"),
            ("state", {"phase": 0}, "declared state types"),
            ("recordCount", {"match": -1}, "non-negative integers"),
            ("recordCount", {"match": True}, "non-negative integers"),
            ("recordCount", None, "recordCount must be an object"),
        ]
        for key, bad, fragment in cases:
            with self.subTest(key=key, bad=bad):
                self.setUp()
                self.first["expect"][key] = bad
                self.assert_rejected(fragment)

    def test_state_type_matching(self):
        self.assertTrue(mc.matches_state_type(3, {"type": "integer"}))
        self.assertFalse(mc.matches_state_type(True, {"type": "integer"}))
        self.assertTrue(mc.matches_state_type(False, {"type": "boolean"}))
        self.assertFalse(mc.matches_state_type(0, {"type": "boolean"}))
        self.assertTrue(mc.matches_state_type("x", {"type": "string"}))
        self.assertTrue(mc.matches_state_type("wonA", {"type": "enum", "values": ["wonA"]}))
        self.assertFalse(mc.matches_state_type("wonA", {"type": "enum"}))
        self.assertFalse(mc.matches_state_type(1, {"type": "decimal"}))

    def test_same_value_does_not_coerce(self):
        for actual, expected in ((True, 1), (1, True), (0, False), (1, 1.0), ("1", 1), (None, False)):
            with self.subTest(actual=actual, expected=expected):
                self.assertFalse(mc.same_value(actual, expected))
        for value in (0, 3, True, "playing", None):
            with self.subTest(value=value):
                self.assertTrue(mc.same_value(value, value))

    def test_malformed_dispatch_rejected(self):
        for bad in ([], None, "pointA", [1], ["pointA"] * (mc.MAX_DISPATCH + 1)):
            with self.subTest(bad=bad if not isinstance(bad, list) or len(bad) < 5 else "too long"):
                self.setUp()
                self.first["dispatch"] = bad
                self.assert_rejected("dispatch must be")

    def test_guarded_fixture_without_scenario_rejected(self):
        self.behavior["scenarios"] = [
            s for s in self.behavior["scenarios"] if s["fixture"] != "valid/table-tennis.json"
        ]
        self.behavior["scenarios"] = self.behavior["scenarios"] or [None]
        self.assertTrue(self.errors())
        # With only an unguarded fixture covered, the guarded one is reported.
        errors = mc.check_behavior_manifest(
            {"scenarios": [{"id": "x", "fixture": "valid/expense-log.json", "reason": "r",
                            "dispatch": ["deleteExpense"],
                            "expect": {"rejected": [0], "state": {}, "recordCount": {"expense": 0}}}]},
            self.manifest,
            load_spec,
        )
        self.assertTrue(any("guarded valid fixture valid/table-tennis.json" in e for e in errors), errors)

    def test_at_least_one_rejection_scenario_required(self):
        for scenario in self.behavior["scenarios"]:
            scenario["expect"]["rejected"] = []
        self.assert_rejected("no scenario expects a rejection")

    def test_unloadable_fixture_reported_not_raised(self):
        def broken(name):
            raise ValueError("bad json")

        errors = mc.check_behavior_manifest(self.behavior, self.manifest, broken)
        self.assertTrue(any("cannot load" in e for e in errors), errors)

    def test_checks_do_not_mutate_input(self):
        before = (copy.deepcopy(self.manifest), copy.deepcopy(self.behavior))
        mc.check_manifest(self.manifest)
        self.errors()
        self.assertEqual((self.manifest, self.behavior), before)


if __name__ == "__main__":
    unittest.main()
