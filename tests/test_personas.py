from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cli import industries, personas  # noqa: E402


class PersonaTableTests(unittest.TestCase):
    def setUp(self) -> None:
        self.table = personas.load_personas()

    def _write(self, directory: str, table: dict) -> Path:
        path = Path(directory) / "personas.json"
        path.write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
        return path

    def test_default_table_shape(self) -> None:
        self.assertEqual(self.table["schemaVersion"], 1)
        self.assertEqual(len(self.table["groups"]), 8)
        self.assertEqual(len(self.table["roles"]), 30)
        self.assertGreaterEqual(len(self.table["personas"]), 70)
        self.assertEqual(self.table["uncoveredIndustries"], [])

    def test_every_industry_has_a_persona(self) -> None:
        covered = {
            industry
            for persona in self.table["personas"]
            for industry in persona["industries"]
        }
        self.assertEqual(covered, set(industries.industry_ids()))

    def test_education_and_public_sector_are_active(self) -> None:
        active = {
            persona["id"]
            for persona in self.table["personas"]
            if persona["status"] == "active"
        }
        self.assertIn("teacher", active)
        self.assertIn("student", active)
        self.assertIn("policy-analyst", active)
        self.assertIn("procurement-officer", active)
        for persona in self.table["personas"]:
            if persona["status"] == "active":
                self.assertTrue(
                    {"education", "public-sector"} & set(persona["industries"]),
                    persona["id"],
                )

    def test_roles_reference_known_groups(self) -> None:
        group_ids = {group["id"] for group in self.table["groups"]}
        for role in self.table["roles"]:
            self.assertIn(role["group"], group_ids)
            self.assertIn(role["tier"], {"core", "specialist"})

    def test_personas_reference_known_industries_and_roles(self) -> None:
        role_ids = {role["id"] for role in self.table["roles"]}
        industry_ids = industries.industry_ids()
        for persona in self.table["personas"]:
            self.assertTrue(persona["industries"])
            self.assertTrue(set(persona["industries"]) <= industry_ids)
            self.assertTrue(set(persona["roles"]) <= role_ids)
            self.assertIn(persona["personaType"], personas.PERSONA_TYPES)
            self.assertIn(persona["status"], personas.PERSONA_STATUSES)

    def test_persona_and_role_ids_do_not_collide(self) -> None:
        role_ids = {role["id"] for role in self.table["roles"]}
        persona_ids = {persona["id"] for persona in self.table["personas"]}
        self.assertFalse(role_ids & persona_ids)

    def test_helpers(self) -> None:
        education = personas.personas_for_industry("education")
        self.assertTrue(education)
        self.assertTrue(all("education" in item["industries"] for item in education))
        grouped = personas.roles_by_group()
        self.assertEqual(set(grouped), {group["id"] for group in self.table["groups"]})
        self.assertTrue(all(grouped.values()))

    def test_rejects_duplicate_persona_id(self) -> None:
        table = copy.deepcopy(self.table)
        table["personas"].append(copy.deepcopy(table["personas"][0]))
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, table)
            with self.assertRaisesRegex(
                personas.PersonaTableError, "duplicate persona id"
            ):
                personas.load_personas(path)

    def test_rejects_unknown_industry(self) -> None:
        table = copy.deepcopy(self.table)
        table["personas"][0]["industries"] = ["unknown-industry"]
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, table)
            with self.assertRaisesRegex(
                personas.PersonaTableError, "unknown industry"
            ):
                personas.load_personas(path)

    def test_rejects_unknown_role(self) -> None:
        table = copy.deepcopy(self.table)
        table["personas"][0]["roles"] = ["unknown-role"]
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, table)
            with self.assertRaisesRegex(
                personas.PersonaTableError, "unknown role"
            ):
                personas.load_personas(path)

    def test_rejects_invalid_persona_type_and_status(self) -> None:
        for field, value, message in (
            ("personaType", "buyer-ish", "type must be one of"),
            ("status", "published", "status must be one of"),
        ):
            table = copy.deepcopy(self.table)
            table["personas"][0][field] = value
            with tempfile.TemporaryDirectory() as directory:
                path = self._write(directory, table)
                with self.assertRaisesRegex(personas.PersonaTableError, message):
                    personas.load_personas(path)

    def test_rejects_duplicate_industries_and_roles(self) -> None:
        table = copy.deepcopy(self.table)
        table["personas"][0]["industries"] = ["education", "education"]
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, table)
            with self.assertRaisesRegex(
                personas.PersonaTableError, "must not contain duplicates"
            ):
                personas.load_personas(path)

        table = copy.deepcopy(self.table)
        table["personas"][0]["roles"] = ["content-editor", "content-editor"]
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, table)
            with self.assertRaisesRegex(
                personas.PersonaTableError, "must not contain duplicates"
            ):
                personas.load_personas(path)

    def test_rejects_persona_id_colliding_with_role_id(self) -> None:
        table = copy.deepcopy(self.table)
        table["personas"][0]["id"] = "developer"
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, table)
            with self.assertRaisesRegex(
                personas.PersonaTableError, "collides with a generic role id"
            ):
                personas.load_personas(path)

    def test_reports_uncovered_industry_for_partial_tables(self) -> None:
        table = copy.deepcopy(self.table)
        table["personas"] = [
            item for item in table["personas"] if "retail" not in item["industries"]
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, table)
            with self.assertRaisesRegex(
                personas.PersonaTableError, "do not cover industries: retail"
            ):
                personas.load_personas(path)
            partial = personas.load_personas(path, require_coverage=False)
            self.assertIn("retail", partial["uncoveredIndustries"])

    def test_rejects_unknown_role_group_and_tier(self) -> None:
        table = copy.deepcopy(self.table)
        table["roles"][0]["group"] = "unknown-group"
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, table)
            with self.assertRaisesRegex(
                personas.PersonaTableError, "references unknown group"
            ):
                personas.load_personas(path)

        table = copy.deepcopy(self.table)
        table["roles"][0]["tier"] = "primary"
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(directory, table)
            with self.assertRaisesRegex(personas.PersonaTableError, "tier must be one of"):
                personas.load_personas(path)

    def test_chinese_sample_covers_all_personas(self) -> None:
        path = ROOT / "data" / "samples" / "personas.zh-CN.json"
        sample = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(set(sample), set(personas.persona_ids()))
        for persona_id, item in sample.items():
            self.assertTrue(item["name"].strip(), persona_id)
            self.assertTrue(item["description"].strip(), persona_id)


if __name__ == "__main__":
    unittest.main()
