from __future__ import annotations

import copy
import unittest
from unittest import mock

from cli import azure_plan_mapping as service, azure_draft

read_configuration = service.configuration

def tree(*ids):
    return {"resources": [{"$schema": azure_draft.schema("plan"), "id": f"plan/fixture/{index}",
                            "identity": {"externalId": plan_id}, "alias": "Old arbitrary version name"}
                           for index, plan_id in enumerate(ids)]}


def generated(*versions):
    return [{"id": service.slot_id(index), "version": version} for index, version in enumerate(versions)]


class AzurePlanMappingTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(service, "configuration", return_value={"schemaVersion": 1, "offers": {}})
        self.configuration = patch.start()
        self.addCleanup(patch.stop)

    def test_exact_slot_mapping_not_listing_name_or_resource_order(self):
        current = tree("release-3", "standard", "release-2")
        before = copy.deepcopy(current)
        assignments, report = service.match(current, "app", generated("6.0", "5.2", "4.2"), "offer")
        self.assertEqual([plan["identity"]["externalId"] for _, plan in assignments], ["standard", "release-2", "release-3"])
        self.assertFalse(report["structureAdjustmentRequired"])
        self.assertEqual(current, before)

    def test_growth_reports_missing_without_new_plans(self):
        assignments, report = service.match(tree("standard"), "app", generated("6.0", "5.2"), "offer")
        self.assertEqual(len(assignments), 1)
        self.assertEqual(report["missingPlans"][0]["slot"], "release-2")
        self.assertFalse(report["automaticCreation"])
        self.assertTrue(report["structureAdjustmentRequired"])

    def test_shrink_reports_surplus_without_duplicate_copy_or_deletion(self):
        assignments, report = service.match(tree("standard", "release-2", "release-3"), "app", generated("6.0"), "offer")
        self.assertEqual(len(assignments), 1)
        self.assertEqual(report["surplusPlans"], ["release-2", "release-3"])
        self.assertFalse(report["automaticDeletion"])

    def test_no_plans_or_no_explicit_versions_never_creates_or_deletes(self):
        assignments, report = service.match(tree(), "app", generated("6.0"), "offer")
        self.assertEqual(assignments, [])
        self.assertEqual(len(report["missingPlans"]), 1)
        assignments, report = service.match(tree("standard", "release-2"), "app", [], "offer")
        self.assertEqual(assignments, [])
        self.assertTrue(report["noExplicitVersions"])
        self.assertFalse(report["structureAdjustmentRequired"])

    def test_legacy_ids_require_authored_mapping_and_remain_unchanged(self):
        self.configuration.return_value["offers"]["offer"] = {"app": "app", "slots": {
            "standard": "legacy-main", "release-2": "v-5-2-17-863759ea"}}
        assignments, report = service.match(tree("v-5-2-17-863759ea", "legacy-main"), "app", generated("6.1", "5.3"), "offer")
        self.assertEqual([plan["identity"]["externalId"] for _, plan in assignments], ["legacy-main", "v-5-2-17-863759ea"])
        self.assertFalse(report["structureAdjustmentRequired"])

    def test_unknown_legacy_id_is_never_guessed_even_for_single_plan(self):
        assignments, report = service.match(tree("v-5-2-17-863759ea"), "app", generated("5.2"), "offer")
        self.assertEqual(assignments, [])
        self.assertEqual(report["unmappedPlans"], ["v-5-2-17-863759ea"])
        self.assertEqual(report["missingPlans"][0]["planId"], "standard")

    def test_duplicate_identity_or_duplicate_destination_skips_ambiguous_slots(self):
        assignments, report = service.match(tree("standard", "standard"), "app", generated("6.0"), "offer")
        self.assertEqual(assignments, [])
        self.assertEqual(report["skippedPlans"][0]["reason"], "ambiguous-plan-mapping")
        self.configuration.return_value["offers"]["offer"] = {"app": "app", "slots": {
            "standard": "standard", "release-2": "standard"}}
        assignments, report = service.match(tree("standard"), "app", generated("6.0", "5.2"), "offer")
        self.assertEqual(assignments, [])
        self.assertEqual(len(report["skippedPlans"]), 2)

    def test_wrong_app_mapping_skips_plans_not_offer(self):
        self.configuration.return_value["offers"]["offer"] = {"app": "other", "slots": {"standard": "standard"}}
        assignments, report = service.match(tree("standard"), "app", generated("6.0"), "offer")
        self.assertEqual(assignments, [])
        self.assertEqual(report["skippedPlans"][0]["reason"], "mapping-app-mismatch")

    def test_configuration_schema_and_slot_indexes(self):
        self.assertIn("eh5i8rwc", read_configuration()["offers"])
        for invalid in ({}, {"schemaVersion": 1, "offers": []},
                        {"schemaVersion": 1, "offers": {"offer": {"app": "app", "slots": {"release-1": "standard"}}}}):
            with self.subTest(invalid=invalid), mock.patch.object(service, "read_json", return_value=invalid), self.assertRaises(ValueError):
                read_configuration()
        self.assertEqual(service.slot_id(9), "release-10")
        for index in (-1, True, "1", None):
            with self.subTest(index=index), self.assertRaises(ValueError):
                service.slot_id(index)


if __name__ == "__main__":
    unittest.main()
