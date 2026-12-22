import csv
import tempfile
import unittest
from pathlib import Path

from prepare import LABELS, check, inventory, write


class PreparationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.images = self.root / "images"
        self.images.mkdir()

    def add_cycle(self, prefix):
        for i in range(1, 4):
            (self.images / f"{prefix}-{i}.jpg").write_bytes(b"x" * i)

    def test_invalid_sets(self):
        self.add_cycle("KD1")
        (self.images / "KD1-1.png").touch()
        (self.images / "KD2-1.jpg").touch()
        (self.images / "other.jpg").touch()
        rows, issues = inventory(self.images)
        self.assertEqual((len(rows), len(issues)), (0, 6))

    def test_timestamp_and_blank_label(self):
        for i in range(1, 4):
            (self.images / f"KD6_2026050607154{i}_0011_{i}.jpg").touch()
        rows, issues = inventory(self.images)
        self.assertEqual((len(rows), len(issues)), (1, 0))
        write(self.root / "labels.csv", LABELS, rows)
        with self.assertRaisesRegex(ValueError, "period"):
            check(self.images, self.root)

    def test_sample_and_totals(self):
        for i in range(40):
            self.add_cycle(f"KD{i:02}")
        rows, _ = inventory(self.images)
        for i, row in enumerate(rows):
            row[1:3] = ["day" if i < 20 else "night", str(i % 2)]
        write(self.root / "labels.csv", LABELS, rows)
        check(self.images, self.root)
        dest = next(self.root.glob("checked_*"))
        with (dest / "pi_sample.csv").open(encoding="utf-8-sig") as f:
            sample = list(csv.DictReader(f))
        self.assertEqual(len(sample), 90)
        self.assertEqual(len({r["cycle_id"] for r in sample}), 30)
        self.assertEqual(len({(r["period"], r["animal"]) for r in sample}), 4)
        self.assertIn("all,40,20,20,120,240", (dest / "counts.csv").read_text(encoding="utf8"))


if __name__ == "__main__":
    unittest.main()
