from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cli import industries  # noqa: E402


class IndustryTableTests(unittest.TestCase):
    def test_default_table_exposes_expected_ids(self) -> None:
        table = industries.load_industries()
        ids = {item["id"] for item in table}
        self.assertEqual(len(table), 28)
        self.assertIn("retail", ids)
        self.assertIn("manufacturing", ids)
        self.assertEqual(industries.industry_ids(), frozenset(ids))
        self.assertEqual(industries.industry_names()["retail"], "Retail")

    def test_table_rejects_duplicate_ids_and_titles_as_ids(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "industries.json"
            path.write_text(json.dumps([
                {"id": "retail", "name": "Retail"},
                {"id": "retail", "name": "Duplicate"},
            ]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate industry id"):
                industries.load_industries(path)
            path.write_text(json.dumps([
                {"id": "Retail", "name": "Retail"},
            ]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "lowercase slug"):
                industries.load_industries(path)
            path.write_text(json.dumps([
                {"id": "retail"},
            ]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "no string name"):
                industries.load_industries(path)


if __name__ == "__main__":
    unittest.main()
