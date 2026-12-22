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

    def test_checker_does_not_mutate_input(self):
        data = load()
        before = copy.deepcopy(data)
        check_golden.check_dataset(data)
        self.assertEqual(data, before)


if __name__ == "__main__":
    unittest.main()
