from __future__ import annotations

import json
import os
import shutil
import subprocess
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

    def test_installed_cli_reads_tables_from_checkout_not_site_packages(self) -> None:
        # Unlike source/editable tests, the imported CLI lives away from config/,
        # matching the non-editable pip installation used by GitHub Actions.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            installed = root / "site-packages"
            shutil.copytree(ROOT / "cli", installed / "cli", ignore=shutil.ignore_patterns("__pycache__"))
            script = root / "probe.py"
            script.write_text("""
import json
from pathlib import Path
from cli import industries, marketplace, personas
print(json.dumps({
    'modulePath': industries.__file__,
    'industryPath': str(industries.DEFAULT_PATH),
    'personaPath': str(personas.DEFAULT_PATH),
    'configPath': str(marketplace.CONFIG_PATH),
    'industryCount': len(industries.load_industries()),
    'personaCount': len(personas.load_personas()['personas']),
}))
""", encoding="utf-8")
            env = dict(os.environ, PYTHONPATH=str(installed))
            env.pop("MK_CONFIG_PATH", None)
            for cwd in (ROOT, ROOT / ".github" / "workflows"):
                with self.subTest(cwd=cwd):
                    result = subprocess.run([sys.executable, str(script)], cwd=cwd, env=env,
                                            text=True, capture_output=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    data = json.loads(result.stdout)
                    self.assertEqual(Path(data["modulePath"]), installed / "cli" / "industries.py")
                    self.assertEqual(Path(data["industryPath"]), ROOT / "config" / "industries.json")
                    self.assertEqual(Path(data["personaPath"]), ROOT / "config" / "personas.json")
                    self.assertEqual(data["industryCount"], 28)
                    self.assertGreater(data["personaCount"], 0)

            # Explicit config selection must govern the taxonomy tables too,
            # even when there is no checkout in the current directory.
            config = root / "selected-config"
            shutil.copytree(ROOT / "config", config)
            env["MK_CONFIG_PATH"] = str(config / "marketplace.json")
            result = subprocess.run([sys.executable, str(script)], cwd=root, env=env,
                                    text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(Path(data["industryPath"]), config / "industries.json")
            self.assertEqual(Path(data["personaPath"]), config / "personas.json")


if __name__ == "__main__":
    unittest.main()
