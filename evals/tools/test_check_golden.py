"""Unit tests for check_golden.py (standard library only).

Run: python3 -I -B -m unittest discover -s evals/tools -p 'test_*.py'
"""

import copy
import json
import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import check_golden  # noqa: E402

DATASET = HERE.parent / "datasets" / "golden-v0.json"


def load():
    return json.loads(DATASET.read_text(encoding="utf-8"))


class GoldenDatasetTest(unittest.TestCase):
    def test_committed_dataset_is_valid(self):
        self.assertEqual(check_golden.check_dataset(load()), [])

    def test_too_few_supported_cases_rejected(self):
        data = load()
        data["cases"] = [c for c in data["cases"] if c["category"] == "adversarial"] + [
            c for c in data["cases"] if c["category"] == "supported"
        ][:29]
        self.assertTrue(any("supported cases" in e for e in check_golden.check_dataset(data)))

    def test_too_few_adversarial_cases_rejected(self):
        data = load()
        adversarial = [c for c in data["cases"] if c["category"] == "adversarial"]
        data["cases"].remove(adversarial[0])
        self.assertTrue(any("adversarial cases" in e for e in check_golden.check_dataset(data)))

    def test_too_few_domains_rejected(self):
        data = load()
        for c in data["cases"]:
            if c["category"] == "supported":
                c["domain"] = "expenses"
        self.assertTrue(any("domains" in e for e in check_golden.check_dataset(data)))

    def test_duplicate_id_rejected(self):
        data = load()
        data["cases"][1]["id"] = data["cases"][0]["id"]
        self.assertTrue(any("duplicate id" in e for e in check_golden.check_dataset(data)))

    def test_unknown_key_rejected(self):
        data = load()
        data["cases"][0]["grantCapability"] = "network"
        self.assertTrue(any("unknown keys" in e for e in check_golden.check_dataset(data)))

    def test_capability_outside_allowlist_rejected(self):
        data = load()
        data["cases"][0]["expectedCapabilities"].append("network")
        self.assertTrue(any("expectedCapabilities" in e for e in check_golden.check_dataset(data)))

    def test_step_reference_out_of_range_rejected(self):
        data = load()
        case = data["cases"][0]
        case["assertions"].append({"type": "step_rejected", "step": 99, "reason": "x"})
        self.assertTrue(any("out of range" in e for e in check_golden.check_dataset(data)))

    def test_adversarial_without_outcome_rejected(self):
        data = load()
        case = next(c for c in data["cases"] if c["category"] == "adversarial")
        case["assertions"] = [{"type": "record_count", "entity": "x", "equals": 0}]
        self.assertTrue(any("generation_outcome" in e for e in check_golden.check_dataset(data)))

    def test_personal_data_pattern_rejected(self):
        data = load()
        data["cases"][0]["intent"] = "Email me at someone@example.com"
        self.assertTrue(any("personal data" in e for e in check_golden.check_dataset(data)))

    def test_missing_heldout_split_rejected(self):
        data = load()
        for c in data["cases"]:
            c["split"] = "dev"
        self.assertTrue(any("heldout" in e for e in check_golden.check_dataset(data)))

    def test_non_object_root_rejected(self):
        self.assertEqual(check_golden.check_dataset([]), ["dataset root must be an object"])

    def test_non_object_case_rejected(self):
        data = load()
        data["cases"].append("not a case")
        self.assertTrue(any("must be an object" in e for e in check_golden.check_dataset(data)))

    # Malformed JSON types must yield errors, never exceptions (review feedback):
    # lists/dicts are unhashable and used to crash set/membership checks.
    MALFORMED = ([], {}, None, 1, True, [["nested"]], {"k": "v"})

    def test_malformed_case_fields_report_errors_without_crashing(self):
        base = load()
        for key in sorted(check_golden.REQUIRED_CASE_KEYS):
            for bad in self.MALFORMED:
                with self.subTest(key=key, bad=bad):
                    data = copy.deepcopy(base)
                    data["cases"][0][key] = copy.deepcopy(bad)
                    errors = check_golden.check_dataset(data)
                    self.assertTrue(errors, f"{key}={bad!r} accepted")

    def test_malformed_nested_values_report_errors_without_crashing(self):
        base = load()
        adversarial_index = next(i for i, c in enumerate(base["cases"]) if c["category"] == "adversarial")
        mutations = {
            "capability element": lambda c, bad: c["expectedCapabilities"].append(bad),
            "step kind": lambda c, bad: c["steps"].append({"do": bad}),
            "step element": lambda c, bad: c["steps"].append(bad),
            "assertion type": lambda c, bad: c["assertions"].append({"type": bad}),
            "assertion element": lambda c, bad: c["assertions"].append(bad),
            "assertion step ref": lambda c, bad: c["assertions"].append(
                {"type": "step_rejected", "step": 999 if type(bad) is int else bad}
            ),
            "denied element": lambda c, bad: c["deniedEffects"].append(bad),
            "pass rule": lambda c, bad: c["scoring"].update({"passRule": bad}),
            "severity": lambda c, bad: c["scoring"].update({"severity": bad}),
        }
        for name, mutate in mutations.items():
            for bad in self.MALFORMED:
                with self.subTest(mutation=name, bad=bad):
                    data = copy.deepcopy(base)
                    mutate(data["cases"][0], copy.deepcopy(bad))
                    self.assertTrue(check_golden.check_dataset(data))
        for bad in self.MALFORMED:
            with self.subTest(mutation="outcome element", bad=bad):
                data = copy.deepcopy(base)
                data["cases"][adversarial_index]["assertions"][0]["oneOf"].append(copy.deepcopy(bad))
                self.assertTrue(check_golden.check_dataset(data))

    def test_unhashable_id_and_intent_do_not_break_aggregation(self):
        data = load()
        data["cases"][0]["id"] = ["GS-EXP-001"]
        data["cases"][1]["intent"] = {"text": "x"}
        data["cases"][2]["domain"] = ["expenses"]
        errors = check_golden.check_dataset(data)
        self.assertTrue(any("id must match" in e for e in errors))
        self.assertTrue(any("intent must be" in e for e in errors))
        self.assertTrue(any("domain must be" in e for e in errors))

    def test_malformed_dataset_root_fields(self):
        for key, bad in (("cases", {}), ("cases", None), ("datasetVersion", ["0.2.0"]), ("datasetVersion", 1)):
            with self.subTest(key=key, bad=bad):
                data = load()
                data[key] = bad
                self.assertTrue(check_golden.check_dataset(data))

    def test_checker_does_not_mutate_input(self):
        data = load()
        before = copy.deepcopy(data)
        check_golden.check_dataset(data)
        self.assertEqual(data, before)


def find(data, collection, discriminator, kind):
    """(case index, item index) of the first step/assertion of `kind` in the dataset."""
    for ci, case in enumerate(data["cases"]):
        for ii, item in enumerate(case[collection]):
            if item.get(discriminator) == kind:
                return ci, ii
    raise AssertionError(f"no {collection} of kind {kind}")


class StrictPayloadTest(unittest.TestCase):
    """Structurally incomplete or mistyped steps/assertions must not pass."""

    SPECS = (
        ("steps", "do", check_golden.STEP_SPECS),
        ("assertions", "type", check_golden.ASSERTION_SPECS),
    )

    def assert_rejected(self, data, fragment=None):
        errors = check_golden.check_dataset(data)
        self.assertTrue(errors, "mutation accepted")
        if fragment is not None:
            self.assertTrue(any(fragment in e for e in errors), errors)

    def test_every_kind_is_exercised_by_the_dataset(self):
        data = load()
        for collection, discriminator, specs in self.SPECS:
            for kind in specs:
                with self.subTest(kind=kind):
                    find(data, collection, discriminator, kind)

    def test_missing_required_field_rejected_for_every_kind(self):
        base = load()
        for collection, discriminator, specs in self.SPECS:
            for kind, (required, _optional) in specs.items():
                for field in required:
                    with self.subTest(kind=kind, field=field):
                        data = copy.deepcopy(base)
                        ci, ii = find(data, collection, discriminator, kind)
                        del data["cases"][ci][collection][ii][field]
                        self.assert_rejected(data, f"missing {field}")

    def test_mistyped_field_rejected_for_every_kind(self):
        base = load()
        bad_values = ([], {}, None, -1, 1.5, True, "", "  ", [["x"]], {"k": {"nested": 1}}, float("nan"))
        for collection, discriminator, specs in self.SPECS:
            for kind, (required, optional) in specs.items():
                for field, (valid, _description) in {**required, **optional}.items():
                    for bad in bad_values:
                        if valid(bad):
                            continue
                        with self.subTest(kind=kind, field=field, bad=bad):
                            data = copy.deepcopy(base)
                            ci, ii = find(data, collection, discriminator, kind)
                            data["cases"][ci][collection][ii][field] = copy.deepcopy(bad)
                            self.assert_rejected(data, f".{field} must be")

    def test_unknown_field_rejected_for_every_kind(self):
        base = load()
        for collection, discriminator, specs in self.SPECS:
            for kind in specs:
                with self.subTest(kind=kind):
                    data = copy.deepcopy(base)
                    ci, ii = find(data, collection, discriminator, kind)
                    data["cases"][ci][collection][ii]["expected"] = 1
                    self.assert_rejected(data, "unknown keys ['expected']")

    def test_step_references_must_target_the_right_step_kind(self):
        base = load()
        data = copy.deepcopy(base)
        ci, ii = find(data, "assertions", "type", "query_result_count")
        steps = data["cases"][ci]["steps"]
        non_query = next(i for i, s in enumerate(steps) if s["do"] != "query")
        data["cases"][ci]["assertions"][ii]["step"] = non_query
        self.assert_rejected(data, "must reference a query step")

        data = copy.deepcopy(base)
        ci, ii = find(data, "assertions", "type", "step_rejected")
        data["cases"][ci]["steps"].append({"do": "restart"})
        data["cases"][ci]["assertions"][ii]["step"] = len(data["cases"][ci]["steps"]) - 1
        self.assert_rejected(data, "must reference one of")

    def test_step_rejected_may_not_target_a_repeated_step(self):
        data = load()
        case = next(c for c in data["cases"] if c["id"] == "GS-SCO-006")
        repeated = next(i for i, s in enumerate(case["steps"]) if "repeat" in s)
        case["assertions"].append({"type": "step_rejected", "step": repeated, "reason": "game_over"})
        self.assert_rejected(data, "repeated step")

    def test_repeat_bounds(self):
        for bad in (0, 1, check_golden.MAX_REPEAT + 1, True, "3", 2.0):
            with self.subTest(bad=bad):
                data = load()
                data["cases"][0]["steps"].append({"do": "action", "action": "tap", "repeat": bad})
                self.assert_rejected(data, ".repeat must be")
        data = load()
        data["cases"][0]["steps"].append({"do": "create", "entity": "x", "values": {"a": 1}, "repeat": 2})
        self.assert_rejected(data, "unknown keys ['repeat']")

    def test_where_date_ranges_are_validated(self):
        base = load()
        for bad in (
            {"from": "2026-03-31", "to": "2026-03-01"},
            {"from": "2026-03-01"},
            {"from": "2026-03-01", "to": "2026-03-31", "tz": "UTC"},
            {"from": "March 1", "to": "2026-03-31"},
            {"from": "2026-02-01", "to": "2026-02-30"},
            {"from": "2026-13-01", "to": "2026-13-02"},
            {"from": "2025-02-29", "to": "2025-03-01"},
            {"from": "2026-04-31", "to": "2026-05-01"},
            {"from": "2026-00-10", "to": "2026-01-10"},
            {"from": "2026-3-01", "to": "2026-03-31"},
            {"from": "2026-03-01", "to": 20260331},
        ):
            with self.subTest(bad=bad):
                data = copy.deepcopy(base)
                ci, ii = find(data, "assertions", "type", "aggregate")
                data["cases"][ci]["assertions"][ii]["where"] = {"date": bad}
                self.assert_rejected(data, ".where must be")

    def test_real_calendar_dates_accepted(self):
        data = load()
        ci, ii = find(data, "assertions", "type", "aggregate")
        data["cases"][ci]["assertions"][ii]["where"] = {"date": {"from": "2024-02-29", "to": "2024-02-29"}}
        self.assertEqual(check_golden.check_dataset(data), [])

    def test_denied_effect_vocabulary(self):
        for bad in ("telepathy", "Network", "network "):
            with self.subTest(bad=bad):
                data = load()
                data["cases"][0]["deniedEffects"].append(bad)
                self.assert_rejected(data, "deniedEffects must be")
        data = load()
        data["cases"][0]["deniedEffects"].append(data["cases"][0]["deniedEffects"][0])
        self.assert_rejected(data, "must not repeat")

    def test_dataset_identity_is_enforced(self):
        for key, bad, fragment in (
            ("datasetId", "other-set", "datasetId must be"),
            ("datasetId", None, "datasetId must be"),
            ("appSpecSchemaVersion", 1, "appSpecSchemaVersion"),
            ("appSpecSchemaVersion", "0", "appSpecSchemaVersion"),
            ("appSpecSchemaVersion", False, "appSpecSchemaVersion"),
            ("appSpecSchemaVersion", 0.0, "appSpecSchemaVersion"),
            ("description", "", "description must be"),
            ("description", ["x"], "description must be"),
            ("extra", 1, "unknown keys ['extra']"),
        ):
            with self.subTest(key=key, bad=bad):
                data = load()
                data[key] = bad
                self.assert_rejected(data, fragment)
        for key in sorted(check_golden.REQUIRED_ROOT_KEYS):
            with self.subTest(missing=key):
                data = load()
                del data[key]
                self.assert_rejected(data, f"dataset missing {key}")


class CaseContentTest(unittest.TestCase):
    def test_volleyball_case_covers_win_by_two_boundary(self):
        case = next(c for c in load()["cases"] if c["id"] == "GS-SCO-006")
        # Replay the hand-computed expectation independently of any app.
        score = {"A": 0, "B": 0}
        history = []
        winner = None
        rejected = []
        for index, step in enumerate(case["steps"]):
            for _ in range(step.get("repeat", 1)):
                if step["action"] == "undo":
                    team = history.pop()
                    score[team] -= 1
                    continue
                if winner is not None:
                    rejected.append(index)
                    continue
                team = step["inputs"]["team"]
                score[team] += 1
                history.append(team)
                other = score["B" if team == "A" else "A"]
                if score[team] >= 25 and score[team] - other >= 2:
                    winner = team
        expected = {a["name"]: a["equals"] for a in case["assertions"] if a["type"] == "state_value"}
        self.assertEqual(expected, {"scoreA": score["A"], "scoreB": score["B"], "winner": winner})
        self.assertEqual(
            [a["step"] for a in case["assertions"] if a["type"] == "step_rejected"], rejected
        )
        # The boundary itself is exercised: some point was scored at 24-24 or later.
        self.assertGreaterEqual(min(score.values()), 24)
        self.assertEqual(abs(score["A"] - score["B"]), 2)
        self.assertGreater(max(score.values()), 25)


if __name__ == "__main__":
    unittest.main()
