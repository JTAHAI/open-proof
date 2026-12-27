"""Offline negative controls. Pass the probe's own output folder."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

from .audit import ARMS, audit, cases, unique
from .public_pairs import descriptor


class CheckReceipts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.receipts = list(map(json.loads, (cls.root / "observations.jsonl").read_bytes().splitlines()))

    def test_complete_inventory(self):
        checked = audit(self.root)
        self.assertEqual(checked["pairs"], 40)
        self.assertEqual(checked["claimed_statuses_per_arm"], {"passed": 35, "failed": 5})
        self.assertEqual(checked["calls_per_arm"], 157)
        self.assertEqual(checked["checkpoint_count_per_arm"], 117)
        self.assertFalse(checked["scored"] or checked["fault_injection"])

    def test_missing(self):
        with self.assertRaises(ValueError):
            cases(self.receipts[1:])

    def test_reuse(self):
        with self.assertRaises(ValueError):
            cases([self.receipts[0], *self.receipts[:-1]])

    def test_reorder(self):
        with self.assertRaises(ValueError):
            cases(self.receipts[::-1])

    def test_disagree(self):
        for key in ("files_sha256", "notes_sha256", "requests_sha256", "checkpoints_sha256"):
            with self.subTest(key=key):
                changed = deepcopy(self.receipts)
                changed[0][ARMS[1]][key] = "0" * 64
                with self.assertRaises(ValueError):
                    cases(changed)

    def test_false_success_both_arms(self):
        changed = deepcopy(self.receipts)
        for name in ARMS:
            changed[11][name]["status"] = "passed"
        with self.assertRaisesRegex(ValueError, "incorrect public"):
            cases(changed)

    def test_same_bad_checkpoint(self):
        changed = deepcopy(self.receipts)
        for name in ARMS:
            changed[21][name]["checkpoints_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "checkpoint sequence"):
            cases(changed)

    def test_extra_call(self):
        changed = deepcopy(self.receipts)
        for name in ARMS:
            changed[0][name]["model_calls"] += 1
        with self.assertRaisesRegex(ValueError, "number of requests"):
            cases(changed)

    def test_duplicate_model_step(self):
        with self.assertRaisesRegex(ValueError, "duplicate request"):
            descriptor(dict(status="passed", notes="sample", calls=[["one"], ["one"]],
                            files={"sample": "sample"}, checkpoints=[]))

    def test_duplicate_json_field(self):
        with self.assertRaises(ValueError):
            json.loads('{"status": "failed", "status": "passed"}', object_pairs_hook=unique)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Supply a public_pairs output directory.")
    CheckReceipts.root = Path(sys.argv.pop())
    unittest.main(verbosity=2)
