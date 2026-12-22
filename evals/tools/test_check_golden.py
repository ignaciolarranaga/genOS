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
        for key, bad in (("cases", {}), ("cases", None), ("datasetVersion", ["0.1.0"]), ("datasetVersion", 1)):
            with self.subTest(key=key, bad=bad):
                data = load()
                data[key] = bad
                self.assertTrue(check_golden.check_dataset(data))

    def test_checker_does_not_mutate_input(self):
        data = load()
        before = copy.deepcopy(data)
        check_golden.check_dataset(data)
        self.assertEqual(data, before)


if __name__ == "__main__":
    unittest.main()
