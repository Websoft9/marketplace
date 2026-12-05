import json
import tempfile
import unittest
from pathlib import Path

from ci.check_azure_catalog import check


class AzureCatalogCheckTests(unittest.TestCase):
    def test_whole_catalog_reports_all_failures_without_seller_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog = Path(tmp) / "catalog.json"
            versions = Path(tmp) / "versions.json"
            catalog.write_text(json.dumps([
                {"key": "ffmpeg", "trademark": "FFmpeg", "overview": None, "useCases": None},
                {"key": "missing", "trademark": "Missing", "overview": None},
                {"key": "invalid", "trademark": "Invalid", "overview": "Application", "useCases": "invalid"},
            ]))
            versions.write_text("[]")
            count, errors = check(str(catalog), str(versions))
            self.assertEqual(count, 3)
            self.assertEqual([row["app"] for row in errors], ["missing", "invalid"])
