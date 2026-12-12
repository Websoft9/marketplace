from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from click.testing import CliRunner

from cli import azure_offer_update as service, azure_draft as draft, azure_draft_setup as setup
from cli.cli import cli
from cli.commands import azure_update as commands
from cli.offer import digest, read_json
from cli.store_models import Product
from tests.test_azure_draft import ITEM
from tests.test_azure_draft_plan import plan_tree, PLAN, missing_image_errors
from tests.test_azure_draft_setup import PRODUCT, CONTACT, SUBSCRIPTION, JOB, LEAD_CONNECTION


IDENTITIES = {"activepieces": ["Activepieces"], "wordpress": ["WordPress"]}
WP_ITEM = {"id": "wordpress", "trademark": "WordPress", "summary": "Publishing platform",
           "overview": "Publish and manage websites."}
VERSIONS = ["0.93.0", "0.92.3"]
CONTACTS = {field: copy.deepcopy(CONTACT) for field in
            ("supportContact", "engineeringContact", "cloudSolutionProviderContact")}
CONTACTS["cloudSolutionProviderMarketingMaterials"] = "https://example.com/partners"
AUDIENCE = {"type": "subscription", "id": SUBSCRIPTION, "label": "VMLab"}


def fixture():
    tree = plan_tree()
    tree["resources"].extend([
        {"$schema": draft.schema("product"), "id": PRODUCT,
         "identity": {"externalId": "test1234"}, "type": "azureVirtualMachine", "alias": "Old alias"},
        {"$schema": draft.schema("reseller"), "id": "reseller/" + PRODUCT.split("/")[1],
         "product": PRODUCT, "resellerChannelState": "notSet", "audiences": []},
        {"$schema": draft.schema("commercial-marketplace-setup"), "id": "commercial-marketplace-setup/" + PRODUCT.split("/")[1],
         "product": PRODUCT, "sellThroughMicrosoft": True},
    ])
    return tree


class AzureOfferUpdateTests(unittest.TestCase):
    def setUp(self):
        self.tree = fixture()
        policy = mock.patch.object(draft, "multi_version_enabled", return_value=True)
        policy.start()
        self.addCleanup(policy.stop)
        environment = mock.patch.dict("os.environ", {"GITHUB_ACTIONS": "false"})
        environment.start()
        self.addCleanup(environment.stop)
        connection = mock.patch.object(service.azure_leads, "connection", return_value=(LEAD_CONNECTION, {"storageAccountName": "vmlabdata"}))
        connection.start()
        self.addCleanup(connection.stop)

    def build(self, state="draft", mode="Product information", tree=None, values=VERSIONS):
        return service.build(tree or self.tree, state, "test1234", ITEM, values, mode, CONTACTS, AUDIENCE, ["us", "gb"], LEAD_CONNECTION)

    def test_single_version_policy_uses_the_highest_published_release(self):
        with mock.patch.object(draft, "multi_version_enabled", return_value=False):
            payload, suggestions = self.build("published", values=["3.9", "3.10"])
        self.assertEqual([row["version"] for row in suggestions], ["3.10"])
        self.assertIn("3.10", payload["resources"][0]["shortDescription"])

    def test_published_without_plan_evidence_keeps_offer_only_scope(self):
        payload, suggestions = self.build("published")
        self.assertEqual({service.updates.kind(row) for row in payload["resources"]}, service.OFFER_RESOURCES)
        self.assertFalse(any("plan" in row for row in payload["resources"]))
        self.assertEqual(len(suggestions), 2)
        for suggestion in suggestions:
            self.assertTrue(set(draft.PLAN_FIELDS) <= suggestion.keys())
            self.assertIn(suggestion["displayVersion"], suggestion["name"])
            if suggestion["version"] != suggestion["displayVersion"]:
                self.assertNotIn(suggestion["version"], suggestion["name"])
        for field, value in CONTACTS.items():
            self.assertEqual(payload["resources"][0][field], value)
        self.assertTrue(setup.resource(payload, "commercial-marketplace-setup")["requestPrivateOfferEnabled"])
        self.assertEqual(setup.resource(payload, "customer-leads")["leadDestination"], "table")

    def test_existing_logos_are_replaced_by_delete_and_create(self):
        tree = copy.deepcopy(self.tree)
        listing = setup.resource(tree, "listing")
        asset_id = "listing-asset/" + PRODUCT.split("/", 1)[1] + "/public/main/default/en-us/azurelogolarge/1"
        tree["resources"].append({"$schema": draft.schema("listing-asset"), "id": asset_id,
                                  "product": PRODUCT, "listing": listing["id"], "kind": "azure",
                                  "languageId": "en-us", "type": "azureLogoLarge",
                                  "url": "https://listingfile.ingestion.marketplace.microsoft.com/old?sig=private",
                                  "fileName": "old.png", "friendlyName": "old.png"})
        payload, _ = self.build("published", tree=tree)
        deletes = [row for row in payload["resources"] if row.get("lifecycleState") == "deleted"]
        creates = [row for row in payload["resources"]
                   if service.updates.kind(row) == "listing-asset" and "lifecycleState" not in row]
        self.assertEqual([row["id"] for row in deletes], [asset_id])
        self.assertTrue(all("id" not in row for row in creates))
        self.assertEqual({row["type"] for row in creates}, set(setup.LOGO_TYPES))
        baseline, _ = self.build("published")
        self.assertEqual(service.overwrite_hash(payload), service.overwrite_hash(baseline))
        expectations = service.verification_expectations(payload, tree)
        asset_expectations = [entry for entry in expectations
                              if entry["selector"]["resource"] == "listing-asset"]
        self.assertEqual(len(asset_expectations), len(setup.LOGO_TYPES))
        self.assertTrue(all("id" not in entry["selector"] for entry in asset_expectations))

    def test_logo_delete_scope_rejects_another_product(self):
        row = {"$schema": draft.schema("listing-asset"),
               "id": "listing-asset/other-product/public/main/default/en-us/azurelogolarge/1",
               "product": PRODUCT, "listing": "listing/old", "kind": "azure", "languageId": "en-us",
               "type": "azureLogoLarge", "lifecycleState": "deleted"}
        with self.assertRaisesRegex(ValueError, "another product"):
            service.validate_scope([row], "published")

    def test_published_assets_refresh_same_full_offer_configuration(self):
        payload, _ = self.build("published", "Asset")
        information, _ = self.build("published", "Product information")
        self.assertEqual(payload, information)
        logos = [row for row in payload["resources"] if service.updates.kind(row) == "listing-asset"]
        self.assertEqual(len(logos), 3)
        self.assertTrue(all(row["url"] == setup.LOGO_URLS[row["type"]] for row in logos))

    def test_published_without_plan_evidence_preserves_identity_and_plans(self):
        product = setup.resource(self.tree, "product")
        product["lifecycleState"] = "generallyAvailable"
        prop = setup.resource(self.tree, "property")
        prop.update({"termsOfUseUrl": "https://example.com/old-terms", "termsOfUse": "Old terms",
                     "standardContractAmendment": "Old amendment", "customAmendments": [{"text": "Old"}]})
        availability = setup.resource(self.tree, "price-and-availability-offer")
        availability["previewAudiences"] = [{"type": "subscription", "id": JOB, "label": "Old"}, AUDIENCE]
        listing = setup.resource(self.tree, "listing")
        listing["supportContact"] = {**CONTACT, "email": "old@example.com"}
        # Without authenticated plan evidence neither mode may submit plan edits.
        setup.resource(self.tree, "virtual-machine-plan-technical-configuration")["vmImageVersions"] = [
            {"versionNumber": "1.0.0", "source": "private-image-uri"}]
        before = copy.deepcopy(self.tree)
        for mode in service.MODES:
            with self.subTest(mode=mode):
                payload, _ = self.build("published", mode)
                self.assertEqual(setup.resource(payload, "product")["alias"], "Activepieces with Websoft9")
                self.assertEqual(setup.resource(payload, "product")["identity"], product["identity"])
                self.assertNotIn("lifecycleState", setup.resource(payload, "product"))
                self.assertEqual(setup.resource(payload, "listing")["supportContact"], CONTACT)
                actual = setup.resource(payload, "property")
                self.assertEqual(actual["termsConditions"], "standardMicrosoft")
                self.assertEqual(actual["categories"], read_json(draft.TEMPLATE)["draftSetup"]["categories"])
                for field in ("termsOfUseUrl", "termsOfUse", "standardContractAmendment"):
                    self.assertEqual(actual[field], "")
                self.assertEqual(actual["customAmendments"], [])
                self.assertEqual(setup.resource(payload, "price-and-availability-offer")["previewAudiences"], [AUDIENCE])
                self.assertEqual(setup.resource(payload, "reseller")["resellerChannelState"], "all")
                self.assertFalse({service.updates.kind(row) for row in payload["resources"]} & service.PLAN_RESOURCES)
                self.assertEqual(self.tree, before)

    def test_existing_categories_are_preserved_and_only_a_blank_selection_gets_template(self):
        template = read_json(draft.TEMPLATE)["draftSetup"]["categories"]
        existing = {"developer-tools": ["developerTools"], "databases": ["databaseTools"]}
        for state in ("draft", "published"):
            with self.subTest(state=state, selection="existing"):
                tree = copy.deepcopy(self.tree)
                setup.resource(tree, "property")["categories"] = copy.deepcopy(existing)
                report = {}
                payload, _ = service.build(tree, state, "test1234", ITEM, VERSIONS, "Product information",
                                            CONTACTS, AUDIENCE, ["us"], LEAD_CONNECTION, plan_report=report)
                self.assertEqual(setup.resource(payload, "property")["categories"], existing)
                self.assertEqual(report["categorySource"], "preserved")
            with self.subTest(state=state, selection="empty"):
                tree = copy.deepcopy(self.tree)
                setup.resource(tree, "property")["categories"] = {}
                report = {}
                payload, _ = service.build(tree, state, "test1234", ITEM, VERSIONS, "Product information",
                                            CONTACTS, AUDIENCE, ["us"], LEAD_CONNECTION, plan_report=report)
                self.assertEqual(setup.resource(payload, "property")["categories"], template)
                self.assertEqual(report["categorySource"], "template")

    def test_preserved_categories_do_not_reenter_the_approved_overwrite_projection(self):
        tree = copy.deepcopy(self.tree)
        setup.resource(tree, "property")["categories"] = {"databases": ["databaseTools"]}
        first, _ = service.build(tree, "published", "test1234", ITEM, VERSIONS, "Product information",
                                 CONTACTS, AUDIENCE, ["us"], LEAD_CONNECTION)
        setup.resource(tree, "property")["categories"] = {"developer-tools": ["developerTools"]}
        second, _ = service.build(tree, "published", "test1234", ITEM, VERSIONS, "Product information",
                                  CONTACTS, AUDIENCE, ["us"], LEAD_CONNECTION)
        self.assertNotEqual(setup.resource(first, "property")["categories"],
                            setup.resource(second, "property")["categories"])
        self.assertEqual(service.overwrite_hash(first), service.overwrite_hash(second))

    def test_template_category_changes_still_require_a_new_review(self):
        before = service.source_hash(ITEM, VERSIONS, "Product information", IDENTITIES)
        original = service.read_json

        def changed(path):
            document = original(path)
            if path == draft.TEMPLATE:
                document["draftSetup"]["categories"] = {"other": ["otherTools"]}
            return document

        with mock.patch.object(service, "read_json", side_effect=changed):
            after = service.source_hash(ITEM, VERSIONS, "Product information", IDENTITIES)
        self.assertNotEqual(before, after)

    def test_category_without_subcategory_is_preserved_rather_than_rejected(self):
        tree = copy.deepcopy(self.tree)
        selection = {"devops": [], "developer-tools": ["developer-service"]}
        setup.resource(tree, "property")["categories"] = copy.deepcopy(selection)
        for state in ("draft", "published"):
            with self.subTest(state=state):
                report = {}
                payload, _ = service.build(copy.deepcopy(tree), state, "test1234", ITEM, VERSIONS,
                                           "Product information", CONTACTS, AUDIENCE, ["us"],
                                           LEAD_CONNECTION, plan_report=report)
                self.assertEqual(setup.resource(payload, "property")["categories"], selection)
                self.assertEqual(report["categorySource"], "preserved")

    def test_malformed_existing_categories_stop_before_any_payload(self):
        for value in ({"bad": "not-a-list"}, {"": ["x"]}, {"bad": [" "]}, ["x"], "x"):
            tree = copy.deepcopy(self.tree)
            setup.resource(tree, "property")["categories"] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "categories"):
                service.build(tree, "published", "test1234", ITEM, VERSIONS, "Product information",
                              CONTACTS, AUDIENCE, ["us"], LEAD_CONNECTION)

    def test_full_update_requires_configuration_in_every_state_and_mode(self):
        for state in ("draft", "published"):
            for mode in service.MODES:
                for contacts, audience in ((None, AUDIENCE), (CONTACTS, None)):
                    with self.subTest(state=state, mode=mode, contacts=bool(contacts), audience=bool(audience)):
                        with self.assertRaisesRegex(ValueError, "reviewed contact and audience"):
                            service.build(self.tree, state, "test1234", ITEM, VERSIONS, mode, contacts, audience)

    def test_scope_blocks_unauthorized_published_plans_and_operational_resources(self):
        for kind in service.PLAN_RESOURCES | {"submission", "unknown-resource",
                                              "price-and-availability-update-private-audiences"}:
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "forbidden"):
                service.validate_scope([{"$schema": draft.schema(kind)}], "published")
        for row in ({"$schema": draft.schema("listing-asset"), "plan": PLAN},
                    {"$schema": draft.schema("product"), "lifecycleState": "deleted"}):
            with self.assertRaisesRegex(ValueError, "forbidden"):
                service.validate_scope([row], "published")
        with self.assertRaisesRegex(ValueError, "unsupported publication state"):
            service.validate_scope([], "unknown")
        for kind in service.PLAN_RESOURCES:
            with self.subTest(new_plan_resource=kind), self.assertRaisesRegex(ValueError, "forbidden"):
                service.validate_scope([{"$schema": draft.schema(kind), "resourceName": "newPlan"}], "draft")

    def test_draft_refreshes_entire_template_even_in_asset_mode(self):
        for mode in service.MODES:
            payload, _ = self.build(mode=mode)
            kinds = [service.updates.kind(row) for row in payload["resources"]]
            self.assertTrue({"listing", "product", "property", "price-and-availability-offer", "reseller",
                             "plan", "plan-listing", "price-and-availability-plan",
                             "virtual-machine-plan-technical-configuration", "listing-asset"} <= set(kinds))
            self.assertFalse(set(kinds) & {"submission", "price-and-availability-update-private-audiences"})
            listing = payload["resources"][0]
            for field, value in CONTACTS.items():
                self.assertEqual(listing[field], value)
            self.assertEqual(setup.resource(payload, "price-and-availability-offer")["previewAudiences"], [AUDIENCE])
            self.assertEqual(setup.resource(payload, "property")["termsConditions"], "standardMicrosoft")
            self.assertEqual(setup.resource(payload, "reseller")["resellerChannelState"], "all")
            settings = read_json(draft.TEMPLATE)["planConfiguration"]
            for row in payload["resources"]:
                if service.updates.kind(row) == "price-and-availability-plan":
                    for key in ("pricing", "trial", "softwareReservation"):
                        self.assertEqual(row[key], settings[key])
                if service.updates.kind(row) == "virtual-machine-plan-technical-configuration":
                    for key in ("operatingSystem", "recommendedVmSizes", "openPorts", "vmProperties"):
                        self.assertEqual(row[key], settings[key])

    def test_old_standard_version_does_not_pin_copy_and_inputs_are_not_mutated(self):
        setup.resource(self.tree, "plan-listing")["name"] = "Activepieces 0.01.0 on Ubuntu 24.04 LTS"
        before = copy.deepcopy(self.tree)
        payload, _ = self.build()
        listing = setup.resource(payload, "plan-listing", plan=PLAN)
        self.assertIn("0.93", listing["name"])
        self.assertNotIn("0.93.0", listing["name"])
        self.assertNotIn("0.01.0", json.dumps(payload))
        self.assertEqual(self.tree, before)

    def test_surplus_existing_plans_are_preserved_not_rewritten_or_deleted(self):
        second = [copy.deepcopy(row) for row in self.tree["resources"] if row.get("plan") == PLAN or row.get("id") == PLAN]
        for row in second:
            row["id"] = row["id"].replace("44444444", "55555555")
            if "plan" in row:
                row["plan"] = row["plan"].replace("44444444", "55555555")
            if service.updates.kind(row) == "plan":
                row["identity"]["externalId"] = "old-release"
            if service.updates.kind(row) == "plan-listing":
                row["name"] = "Old release"
        self.tree["resources"].extend(second)
        report = {}
        payload, _ = service.build(self.tree, "draft", "test1234", ITEM, ["0.93.0"], "Product information",
                                    CONTACTS, AUDIENCE, ["us"], LEAD_CONNECTION, plan_report=report)
        listings = [row for row in payload["resources"] if service.updates.kind(row) == "plan-listing"]
        self.assertEqual(len(listings), 1)
        self.assertTrue(all("0.93" in row["name"] for row in listings))
        self.assertFalse(any("0.93.0" in row["name"] for row in listings))
        self.assertFalse(any("lifecycleState" in row for row in payload["resources"]))
        self.assertEqual(report["surplusPlans"], ["old-release"])
        self.assertTrue(report["structureAdjustmentRequired"])

    def test_images_preserved_not_copied_to_new_plans_or_exposed(self):
        technical = setup.resource(self.tree, "virtual-machine-plan-technical-configuration")
        technical["skus"][0]["securityType"] = ["trusted"]
        technical["vmImageVersions"] = [{"versionNumber": "1.0.0", "source": "private-image-uri"}]
        payload, _ = self.build()
        existing = setup.resource(payload, "virtual-machine-plan-technical-configuration", plan=PLAN)
        self.assertEqual(existing["vmImageVersions"], technical["vmImageVersions"])
        new = [row for row in payload["resources"] if service.updates.kind(row) == "virtual-machine-plan-technical-configuration"
               and isinstance(row["plan"], dict)]
        self.assertEqual(new, [])
        self.assertNotIn("private-image-uri", json.dumps(service.changes(payload, self.tree)))

    def test_no_explicit_version_leaves_plans_untouched(self):
        payload, _ = self.build(values=["latest"])
        kinds = [service.updates.kind(row) for row in payload["resources"]]
        self.assertNotIn("plan", kinds)
        self.assertNotIn("plan-listing", kinds)
        self.assertNotIn("price-and-availability-plan", kinds)
        self.assertNotIn("virtual-machine-plan-technical-configuration", kinds)
        self.assertIn("listing", kinds)

    def test_update_without_existing_plans_initializes_reviewed_image_free_plans(self):
        self.tree["resources"] = [row for row in self.tree["resources"] if "plan" not in row and service.updates.kind(row) != "plan"]
        report = {}
        payload, _ = service.build(self.tree, "draft", "test1234", ITEM, VERSIONS, "Product information",
                                    CONTACTS, AUDIENCE, None, LEAD_CONNECTION, plan_report=report)
        plans = [row for row in payload["resources"] if service.updates.kind(row) == "plan"]
        self.assertEqual([row["identity"]["externalId"] for row in plans], ["standard", "release-2"])
        self.assertEqual([entry["planId"] for entry in report["createdPlans"]], ["standard", "release-2"])
        self.assertFalse(report["missingPlans"])
        self.assertFalse(report["structureAdjustmentRequired"])
        for technical in (row for row in payload["resources"]
                          if service.updates.kind(row) == "virtual-machine-plan-technical-configuration"):
            self.assertEqual(technical["vmImageVersions"], [])
            self.assertEqual(technical["skus"][0]["skuId"], technical["plan"]["resourceName"])
        for price in (row for row in payload["resources"] if service.updates.kind(row) == "price-and-availability-plan"):
            self.assertEqual(price["audience"], "public")
            self.assertTrue(price["markets"])
            self.assertNotIn("cn", price["markets"])

    def test_plan_sku_matches_id_for_existing_and_initialized_plans(self):
        for no_plans in (False, True):
            tree = copy.deepcopy(self.tree)
            if no_plans:
                tree["resources"] = [row for row in tree["resources"] if service.updates.kind(row) not in service.PLAN_RESOURCES]
            else:
                # Recovery from a partial save can leave a technical skeleton.
                technical = setup.resource(tree, "virtual-machine-plan-technical-configuration")
                for key in ("skus", "vmImageVersions", "operatingSystem", "openPorts", "recommendedVmSizes"):
                    technical.pop(key, None)
            payload, _ = self.build(tree=tree)
            plans = {row.get("id", row.get("resourceName")): row["identity"]["externalId"] for row in payload["resources"]
                     if service.updates.kind(row) == "plan"}
            for technical in (row for row in payload["resources"] if service.updates.kind(row) == "virtual-machine-plan-technical-configuration"):
                ref = technical["plan"]
                if isinstance(ref, dict):
                    ref = ref["resourceName"]
                self.assertEqual(technical["skus"][0]["skuId"], plans[ref])
                self.assertEqual(technical["vmImageVersions"], [])
            self.assertEqual(len(plans), len(VERSIONS) if no_plans else 1)
            self.assertEqual(any("resourceName" in row or isinstance(row.get("plan"), dict)
                                 for row in payload["resources"]), no_plans)
            if not no_plans:
                technical["skus"][0]["skuId"] = "wrong-plan"
                with self.assertRaisesRegex(ValueError, "SKU must match"):
                    service.validate_scope(payload["resources"], "draft")

    def empty_tree(self):
        tree = copy.deepcopy(self.tree)
        tree["resources"] = [row for row in tree["resources"] if service.updates.kind(row) not in service.PLAN_RESOURCES]
        return tree

    def test_empty_draft_initializes_in_both_modes_without_explicit_version_does_not_create(self):
        tree = self.empty_tree()
        before = copy.deepcopy(tree)
        for mode in service.MODES:
            payload, _ = self.build(tree=tree, mode=mode, values=["3.10"])
            self.assertEqual(setup.resource(payload, "plan")["identity"], {"externalId": "standard"})
            payload, _ = self.build(tree=tree, mode=mode, values=["latest"])
            self.assertFalse(any(service.updates.kind(row) in service.PLAN_RESOURCES for row in payload["resources"]))
        self.assertEqual(tree, before)

    def test_empty_draft_creates_descending_without_changing_slots_on_next_update(self):
        tree = self.empty_tree()
        report = {}
        payload, _ = service.build(tree, "draft", "m0ee8nid", ITEM, ["3.9", "3.10"], "Asset",
                                    CONTACTS, AUDIENCE, None, LEAD_CONNECTION, plan_report=report)
        self.assertEqual(report["versionOrder"], ["3.10", "3.9"])
        self.assertEqual([(row["version"], row["planId"]) for row in report["createdPlans"]],
                         [("3.10", "release-2"), ("3.9", "standard")])
        saved = copy.deepcopy(tree)
        for row in payload["resources"]:
            if service.updates.kind(row) not in service.PLAN_RESOURCES:
                continue
            row = copy.deepcopy(row)
            if "resourceName" in row:
                row["id"] = "plan/" + row.pop("resourceName")
            else:
                row["plan"] = "plan/" + row["plan"]["resourceName"]
                row["id"] = service.updates.kind(row) + "/" + row["plan"].split("/")[1]
            saved["resources"].append(row)
        next_report = {}
        service.build(saved, "draft", "m0ee8nid", ITEM, ["3.9", "3.10"], "Asset",
                      CONTACTS, AUDIENCE, None, LEAD_CONNECTION, plan_report=next_report)
        self.assertEqual({row["planId"]: row["version"] for row in report["createdPlans"]},
                         {row["planId"]: row["version"] for row in next_report["updatedPlans"]})
        self.assertFalse(next_report.get("createdPlans"))

    def test_empty_draft_respects_mapping_guards_and_never_recreates_version_ids(self):
        tree = self.empty_tree()
        for app, slots in (("another-app", {}), (ITEM["id"], {"standard": "release-2", "release-2": "release-2"}),
                           (ITEM["id"], {"standard": "release-19-old", "release-2": "v18"})):
            config = {"schemaVersion": 1, "offers": {"test1234": {"app": app, "slots": slots}}}
            with self.subTest(config=config), mock.patch.object(service.updates.plan_mapping, "configuration", return_value=config):
                report = {}
                payload, _ = service.build(tree, "draft", "test1234", ITEM, VERSIONS, "Asset",
                                            CONTACTS, AUDIENCE, None, LEAD_CONNECTION, plan_report=report)
                self.assertFalse(any(service.updates.kind(row) in service.PLAN_RESOURCES for row in payload["resources"]))
                self.assertTrue(report["skippedPlans"])

    def test_empty_draft_orphan_children_require_manual_review(self):
        tree = self.empty_tree()
        tree["resources"].append(copy.deepcopy(setup.resource(self.tree, "plan-listing")))
        report = {}
        payload, _ = service.build(tree, "draft", "test1234", ITEM, VERSIONS, "Asset",
                                    CONTACTS, AUDIENCE, None, LEAD_CONNECTION, plan_report=report)
        self.assertFalse(any(service.updates.kind(row) in service.PLAN_RESOURCES for row in payload["resources"]))
        self.assertTrue(all(row["reason"] == "orphaned-plan-resources" for row in report["skippedPlans"]))

    def test_empty_draft_schema_failure_skips_whole_new_plan_group(self):
        tree = self.empty_tree()
        def validate(payload, *args, **kwargs):
            if len(payload["resources"]) == 4:
                raise ValueError("invalid plan fixture")
        with mock.patch.object(service, "template_config", return_value=(CONTACTS, AUDIENCE, None)), \
             mock.patch.object(setup, "validate_current_schemas", side_effect=validate):
            metadata, payload = service.prepare_offer(tree, "draft", "m0ee8nid", ITEM, ["19.0"], "Asset")
        self.assertEqual(metadata["planStructure"]["createdPlans"], [])
        self.assertEqual(metadata["planStructure"]["skippedPlans"][0]["reason"], "plan-schema-validation-failed")
        self.assertFalse(any(service.updates.kind(row) in service.PLAN_RESOURCES for row in payload["resources"]))

    def test_initialized_draft_readback_requires_new_plan_and_children(self):
        tree = self.empty_tree()
        payload, _ = self.build(tree=tree, values=["19.0"])
        expectations = service.verification_expectations(payload, tree)
        saved = copy.deepcopy(payload)
        for index, row in enumerate(saved["resources"]):
            if "resourceName" in row:
                row["id"] = "plan/" + row.pop("resourceName")
            if isinstance(row.get("plan"), dict):
                row["plan"] = "plan/" + row["plan"]["resourceName"]
                row["id"] = service.updates.kind(row) + f"/child-{index}"
        record = {"offerId": "test1234", "productId": PRODUCT, "jobId": JOB,
                  "verificationExpectations": expectations}
        with mock.patch.object(service.pricing, "read_status", return_value={"jobStatus": "completed", "jobResult": "succeeded"}), \
             mock.patch.object(setup, "get_tree", return_value=saved):
            self.assertTrue(service.verify_record(record, "token")["planFieldsVerified"])
            saved["resources"] = [row for row in saved["resources"] if service.updates.kind(row) != "plan-listing"]
            checked = service.verify_record(record, "token")
            self.assertFalse(checked["planFieldsVerified"])
            self.assertIn("plan-listing", checked["fieldMismatches"])

    def test_draft_initialization_policy_changes_require_fresh_approval(self):
        current = service.source_hash(ITEM, VERSIONS, "Asset", IDENTITIES)
        with mock.patch.object(service, "DRAFT_PLAN_POLICY_VERSION", 0):
            self.assertNotEqual(current, service.source_hash(ITEM, VERSIONS, "Asset", IDENTITIES))

    def test_explicit_label_changes_the_approval_source_hash_but_auto_stays_compatible(self):
        auto = service.source_hash(ITEM, VERSIONS, "Product information", IDENTITIES)
        self.assertEqual(auto, service.source_hash(ITEM, VERSIONS, "Product information", IDENTITIES, None))
        self.assertNotEqual(auto, service.source_hash(ITEM, VERSIONS, "Product information", IDENTITIES, ""))
        self.assertNotEqual(auto, service.source_hash(ITEM, VERSIONS, "Product information", IDENTITIES, "Multisite"))
        plan, _ = self.prepared()
        plan.pop("label")
        plan["planHash"] = digest({key: value for key, value in plan.items() if key != "planHash"})
        service.validate_plan(plan, plan["planHash"], ITEM, VERSIONS, IDENTITIES, "Product information")

    def test_empty_draft_apply_posts_creation_and_rejects_concurrent_plan_creation(self):
        tree = self.empty_tree()
        setup.resource(tree, "product")["identity"] = {"externalId": "m0ee8nid"}
        for concurrent in (False, True):
            with self.subTest(concurrent=concurrent), tempfile.TemporaryDirectory() as tmp, \
                 mock.patch.object(commands, "ROOT", Path(tmp)), \
                 mock.patch.object(commands, "sources", return_value=(ITEM, VERSIONS, IDENTITIES)), \
                 mock.patch.object(service, "target", return_value=(tree, "draft", "m0ee8nid", {})) as target, \
                 mock.patch.object(service, "template_config", return_value=(CONTACTS, AUDIENCE, None)), \
                 mock.patch.object(setup, "validate_current_schemas"), \
                 mock.patch.object(service.azure, "_access_token", return_value="token"), \
                 mock.patch.object(draft, "_post_validated", return_value={"jobId": JOB}) as post:
                plan, _ = service.prepare(ITEM, VERSIONS, IDENTITIES, "Asset", "token", "m0ee8nid")
                self.assertTrue(plan["targets"][0]["planSelectionHash"])
                if concurrent:
                    changed = copy.deepcopy(tree)
                    changed["resources"].extend(copy.deepcopy([
                        row for row in self.tree["resources"] if service.updates.kind(row) in service.PLAN_RESOURCES]))
                    target.side_effect = [(tree, "draft", "m0ee8nid", {}), (changed, "draft", "m0ee8nid", {})]
                path, receipt = Path(tmp) / "plan.json", Path(tmp) / "receipt.json"
                path.write_text(json.dumps(plan))
                result = CliRunner().invoke(cli, ["offer", "azure-update", "apply", "--app", ITEM["id"],
                                                 "--catalog", "unused", "--update-type", "Asset", "--plan", str(path),
                                                 "--approve-plan-hash", plan["planHash"], "--output", str(receipt)])
                if concurrent:
                    self.assertNotEqual(result.exit_code, 0)
                    post.assert_not_called()
                else:
                    self.assertEqual(result.exit_code, 0, result.output)
                    post.assert_called_once()
                    record = json.loads(receipt.read_text())["targets"][0]
                    self.assertEqual(len(record["planStructure"]["createdPlans"]), 2)
                    self.assertEqual(record["planSelectionHash"], plan["targets"][0]["planSelectionHash"])
                    self.assertTrue(any(row["selector"].get("planExternalId") == "standard"
                                        for row in record["verificationExpectations"]))
                    self.assertNotIn(LEAD_CONNECTION, receipt.read_text())
                    self.assertIn("Create draft `standard`", service.markdown(plan))

    def test_legacy_multiplan_mapping_preserves_ids_on_version_updates_and_shrink(self):
        tree = copy.deepcopy(self.tree)
        second = [copy.deepcopy(row) for row in tree["resources"] if row.get("plan") == PLAN or row.get("id") == PLAN]
        for row in second:
            row["id"] = row["id"].replace("44444444", "55555555")
            if "plan" in row:
                row["plan"] = row["plan"].replace("44444444", "55555555")
            if service.updates.kind(row) == "plan":
                row["identity"]["externalId"] = "v-old-legacy"
        tree["resources"].extend(second)
        config = {"schemaVersion": 1, "offers": {"test1234": {"app": ITEM["id"], "slots": {
            "standard": "standard", "release-2": "v-old-legacy"}}}}
        with mock.patch.object(service.updates.plan_mapping, "configuration", return_value=config):
            for versions in (VERSIONS, ["1.0.1", "0.99.0"], ["1.0.1"]):
                report = {}
                payload, _ = service.build(tree, "draft", "test1234", ITEM, versions, "Product information",
                                            CONTACTS, AUDIENCE, None, LEAD_CONNECTION, plan_report=report)
                plans = [row for row in payload["resources"] if service.updates.kind(row) == "plan"]
                self.assertEqual([row["identity"]["externalId"] for row in plans], ["standard", "v-old-legacy"][:len(versions)])
                self.assertFalse(any("resourceName" in row for row in payload["resources"]))
                technical = [row for row in payload["resources"] if service.updates.kind(row) == "virtual-machine-plan-technical-configuration"]
                self.assertEqual([row["skus"][0]["skuId"] for row in technical], [row["identity"]["externalId"] for row in plans])
                if len(versions) == 1:
                    self.assertEqual(report["surplusPlans"], ["v-old-legacy"])
                else:
                    self.assertFalse(report["structureAdjustmentRequired"])
                    altered = copy.deepcopy(payload)
                    copies = [row for row in altered["resources"] if service.updates.kind(row) == "plan-listing"]
                    copies[0]["name"], copies[1]["name"] = copies[1]["name"], copies[0]["name"]
                    self.assertNotEqual(service.overwrite_hash(payload), service.overwrite_hash(altered))

    def test_missing_or_ambiguous_mapping_does_not_block_offer_updates(self):
        for config in (
            {"schemaVersion": 1, "offers": {"test1234": {"app": "another-app", "slots": {"standard": "standard"}}}},
            {"schemaVersion": 1, "offers": {"test1234": {"app": ITEM["id"], "slots": {"standard": "standard", "release-2": "standard"}}}},
        ):
            with self.subTest(config=config), mock.patch.object(service.updates.plan_mapping, "configuration", return_value=config):
                report = {}
                payload, _ = service.build(self.tree, "draft", "test1234", ITEM, VERSIONS, "Product information",
                                            CONTACTS, AUDIENCE, None, LEAD_CONNECTION, plan_report=report)
                self.assertFalse({service.updates.kind(row) for row in payload["resources"]} & service.PLAN_RESOURCES)
                self.assertTrue(report["skippedPlans"])
                self.assertTrue(report["structureAdjustmentRequired"])
                self.assertEqual(setup.resource(payload, "product")["alias"], "Activepieces with Websoft9")

    def test_structure_report_is_retained_in_receipt_without_marking_saved_fields_failed(self):
        plan, payloads = self.prepared("draft")
        self.assertTrue(plan["targets"][0]["planStructure"]["structureAdjustmentRequired"])
        self.assertIn("Missing `release-2`", service.markdown(plan))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)), \
             mock.patch.object(commands, "sources", return_value=(ITEM, VERSIONS, IDENTITIES)), \
             mock.patch.object(service.azure, "_access_token", return_value="token"), \
             mock.patch.object(service, "prepare", return_value=(plan, payloads)), \
             mock.patch.object(service, "target", return_value=(self.tree, "draft", "test1234", {})), \
             mock.patch.object(draft, "_post_validated", return_value={"jobId": JOB}) as post:
            path, receipt = Path(tmp) / "plan.json", Path(tmp) / "receipt.json"
            path.write_text(json.dumps(plan))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "apply", "--app", ITEM["id"], "--catalog", "unused",
                                             "--plan", str(path), "--approve-plan-hash", plan["planHash"], "--output", str(receipt)])
            self.assertEqual(result.exit_code, 0, result.output)
            saved = json.loads(receipt.read_text())
            self.assertTrue(saved["planStructureAdjustmentRequired"])

            self.assertEqual(saved["targets"][0]["planStructure"]["missingPlans"][0]["planId"], "release-2")
            post.assert_called_once()
            checked = {**saved["targets"][0], "jobStatus": "completed", "jobResult": "succeeded",
                       "resourceFieldsVerified": True, "jobValidationPassed": True}
            with mock.patch.object(service, "verify_record", return_value=checked):
                result = CliRunner().invoke(cli, ["offer", "azure-update", "status", "--receipt", str(receipt)])
            self.assertEqual(result.exit_code, 0, result.output)
            saved = json.loads(receipt.read_text())
            self.assertEqual(saved["status"], "VERIFIED")
            self.assertTrue(saved["planStructureAdjustmentRequired"])

    def test_invalid_plan_schema_is_reported_without_blocking_valid_offer_payload(self):
        def schemas(payload, *args, **kwargs):
            if any(service.updates.kind(row) in service.PLAN_RESOURCES for row in payload["resources"]):
                raise ValueError("private schema failure must not be reported")
        with mock.patch.object(service, "template_config", return_value=(CONTACTS, AUDIENCE, None)), \
             mock.patch.object(setup, "validate_current_schemas", side_effect=schemas):
            metadata, payload = service.prepare_offer(self.tree, "draft", "test1234", ITEM, VERSIONS, "Product information")
        self.assertFalse({service.updates.kind(row) for row in payload["resources"]} & service.PLAN_RESOURCES)
        self.assertEqual(metadata["planStructure"]["updatedPlans"], [])
        self.assertEqual(metadata["planStructure"]["skippedPlans"][0]["reason"], "plan-schema-validation-failed")
        self.assertEqual(setup.resource(payload, "product")["alias"], "Activepieces with Websoft9")
        self.assertNotIn("private schema failure", json.dumps(metadata))

    def test_private_fields_and_signed_urls_never_appear_in_review(self):
        listing = setup.resource(self.tree, "listing")
        self.tree["resources"].append({"$schema": draft.schema("listing-asset"), "id": "listing-asset/" + PRODUCT.split("/")[1] + "/logo",
                                       "product": PRODUCT, "listing": listing["id"], "type": setup.LOGO_TYPES[0],
                                       "url": "https://example.com/logo.png?sig=super-secret-signature"})
        for state in ("draft", "published"):
            with self.subTest(state=state):
                payload, _ = self.build(state)
                report = {"updateType": "Product information", "planHash": "a" * 64, "targets": [
                    {"offerId": "test1234", "publicationState": state,
                     "changes": service.changes(payload, self.tree), "recommendedPlans": []}]}
                text = json.dumps(report) + service.markdown(report)
                for secret in (*CONTACT.values(), SUBSCRIPTION, "super-secret-signature"):
                    self.assertNotIn(secret, text)
                self.assertNotIn(LEAD_CONNECTION, text)
                self.assertIn("private values redacted", text)

    def test_publication_evidence_selects_scope_not_history_gates(self):
        self.assertEqual(service.publication_state([{"target": {"targetType": "draft"}}]), "draft")
        self.assertEqual(service.publication_state([{"target": {"targetType": "live"}, "status": "completed", "result": "succeeded"}]), "published")
        self.assertEqual(service.publication_state([]), "draft")
        for target in ("preview", "live"):
            for status in ("running", "failed", "unknown"):
                self.assertEqual(service.publication_state([{"target": {"targetType": target}, "status": status}]), "published")
        with self.assertRaises(ValueError):
            service.publication_state([{"target": {}}])
        prefix = service.azure.supplier("azure-vmlab")[0]
        self.assertEqual(service.offer_id(prefix + ".wordpress"), "wordpress")
        for code in ("foreign.test1234", "../escape", "app one", "test1234,other123"):
            with self.assertRaises(ValueError):
                service.offer_id(code)

    def test_auto_resolution_is_public_only_and_missing_draft_code_has_clear_error(self):
        prefix = service.azure.supplier("azure-vmlab")[0]
        products = [Product(code=prefix + ".test1234", entity_id=PRODUCT, title="Activepieces on Azure", summary="Automation")]
        with mock.patch.object(service.azure, "list_products", return_value=products) as query:
            self.assertEqual(service.resolve(ITEM, IDENTITIES, "token"), ["test1234"])
            query.assert_called_once_with(platform="azure-vmlab", timeout=60)
        with mock.patch.object(service.azure, "list_products", return_value=[]):
            with self.assertRaisesRegex(ValueError, "draft offers require an explicit offer id"):
                service.resolve(ITEM, IDENTITIES, "token")
        with mock.patch.object(service.azure, "list_products") as query:
            self.assertEqual(service.resolve(ITEM, IDENTITIES, "token", "test1234"), ["test1234"])
            query.assert_not_called()

    def test_label_selection_is_non_os_and_uses_published_title_evidence(self):
        prefix = service.azure.supplier("azure-vmlab")[0]
        products = [
            Product(code=prefix + ".wordpress", entity_id=PRODUCT, title="WordPress on Ubuntu 22.04",
                    summary="Publish sites"),
            Product(code=prefix + ".wordpressmultisite", entity_id=PRODUCT, title="WordPress Multisite on Ubuntu 22.04",
                    summary="Publish multiple sites"),
        ]
        multi_offers = ["", "Multisite"]
        with mock.patch.object(service.azure, "list_products", return_value=products):
            self.assertEqual(service.resolve(WP_ITEM, IDENTITIES, "token", multi_offers=multi_offers),
                             ["wordpress", "wordpressmultisite"])
            self.assertEqual(service.resolve(WP_ITEM, IDENTITIES, "token", label="Multisite",
                                             multi_offers=multi_offers), ["wordpressmultisite"])
            self.assertEqual(service.resolve(WP_ITEM, IDENTITIES, "token", label="Remove label",
                                             multi_offers=multi_offers), ["wordpress"])
            self.assertEqual(service.resolve(WP_ITEM, IDENTITIES, "token", label="base",
                                             multi_offers=multi_offers), ["wordpress"])
        self.assertIsNone(service.label_value(WP_ITEM, None, multi_offers))
        self.assertEqual(service.label_value(WP_ITEM, "Remove label", multi_offers), "")
        self.assertEqual(service.label_value(WP_ITEM, "multisite", multi_offers), "Multisite")
        for label in ("Ubuntu", "Ubuntu 22.04", "Debian", "Ubuntu; Multisite"):
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, "operating-system labels"):
                service.label_value(WP_ITEM, label, multi_offers)
        with self.assertRaisesRegex(ValueError, "not declared in multiOffers"):
            service.label_value(WP_ITEM, "Multisite", None)
        with mock.patch.object(service.azure, "list_products", return_value=[products[1]]):
            with self.assertRaisesRegex(ValueError, "matches label 'base'"):
                service.resolve(WP_ITEM, IDENTITIES, "token", label="Remove label", multi_offers=multi_offers)

    def test_label_changes_only_public_listing_title_and_offer_alias(self):
        drafted = service.build(self.tree, "draft", "test1234", WP_ITEM, VERSIONS, "Product information",
                                CONTACTS, AUDIENCE, ["us", "gb"], LEAD_CONNECTION, label="Multisite")
        payload = drafted[0]
        listing = setup.resource(payload, "listing", kind="azureVM", languageId="en-us")
        product = setup.resource(payload, "product")
        self.assertIn("WordPress Multisite on Azure", listing["title"])
        self.assertEqual(product["alias"], "WordPress Multisite with Websoft9")
        names = [row["name"] for row in payload["resources"]
                 if service.updates.kind(row) == "plan-listing"]
        self.assertTrue(names)
        self.assertTrue(all("WordPress Multisite" not in name for name in names))
        plan_aliases = [row["alias"] for row in payload["resources"]
                        if service.updates.kind(row) == "plan"]
        self.assertTrue(plan_aliases)
        self.assertTrue(all("WordPress Multisite" not in alias for alias in plan_aliases))
        base = service.build(self.tree, "draft", "test1234", WP_ITEM, VERSIONS, "Product information",
                             CONTACTS, AUDIENCE, ["us", "gb"], LEAD_CONNECTION, label="")[0]
        self.assertNotIn("Multisite", setup.resource(base, "listing", kind="azureVM", languageId="en-us")["title"])
        self.assertEqual(setup.resource(base, "product")["alias"], "WordPress with Websoft9")
        with self.assertRaisesRegex(ValueError, "operating-system labels"):
            service.build(self.tree, "draft", "test1234", WP_ITEM, VERSIONS, "Product information",
                          CONTACTS, AUDIENCE, ["us", "gb"], LEAD_CONNECTION, label="Ubuntu")

    def prepared(self, state="published"):
        with mock.patch.object(service, "resolve", return_value=["test1234"]), \
             mock.patch.object(service, "target", return_value=(self.tree, state, "test1234", {})), \
             mock.patch.object(service, "template_config", return_value=(CONTACTS, AUDIENCE, ["us"])), \
             mock.patch.object(setup, "validate_current_schemas"):
             return service.prepare(ITEM, VERSIONS, IDENTITIES, "Product information", "token", "test1234")

    def test_prepare_published_fetches_reviewed_configuration_in_both_modes(self):
        for mode in service.MODES:
            for with_plans in (True, False):
                tree = copy.deepcopy(self.tree)
                if not with_plans:
                    tree["resources"] = [row for row in tree["resources"]
                                         if service.updates.kind(row) not in service.PLAN_RESOURCES]
                with self.subTest(mode=mode, with_plans=with_plans), \
                     mock.patch.object(service, "resolve", return_value=["test1234"]), \
                     mock.patch.object(service, "target", return_value=(tree, "published", "test1234", {})), \
                     mock.patch.object(service, "template_config", return_value=(CONTACTS, AUDIENCE, None)) as metadata, \
                     mock.patch.object(setup, "validate_current_schemas") as schemas:
                    plan, payloads = service.prepare(ITEM, VERSIONS, IDENTITIES, mode, "token", "test1234")
                    metadata.assert_called_once_with(need_markets=False)
                    schemas.assert_called_once_with(payloads[0], 60, documents={})
                    self.assertFalse(plan["publicationRequested"])
                    self.assertEqual({row["resource"] for row in plan["targets"][0]["changes"]}, service.OFFER_RESOURCES)
                    self.assertIn("Preview audiences are replaced", service.markdown(plan))
                    self.assertIn("No plan will be created or updated", service.markdown(plan))

    def test_source_and_plan_hash_bind_review_and_report_shows_three_suggested_fields(self):
        plan, _ = self.prepared()
        service.validate_plan(plan, plan["planHash"], ITEM, VERSIONS, IDENTITIES, "Product information")
        report = service.markdown(plan)
        self.assertIn("NOT submitted", report)
        for field in draft.PLAN_FIELDS:
            self.assertIn(f"**{field}**", report)
        for changed in ({**ITEM, "summary": "Changed"},):
            with self.assertRaisesRegex(ValueError, "snapshot differs"):
                service.validate_plan(plan, plan["planHash"], changed, VERSIONS, IDENTITIES, "Product information")
        bad = copy.deepcopy(plan)
        bad["targets"][0]["publicationState"] = "draft"
        with self.assertRaises(ValueError):
            service.validate_plan(bad, plan["planHash"], ITEM, VERSIONS, IDENTITIES, "Product information")

    def test_cli_apply_rechecks_review_persists_intent_and_posts_once(self):
        plan, payloads = self.prepared()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)), \
             mock.patch.object(commands, "sources", return_value=(ITEM, VERSIONS, IDENTITIES)), \
             mock.patch.object(service.azure, "_access_token", return_value="secret-token"), \
             mock.patch.object(service, "prepare", return_value=(plan, payloads)), \
             mock.patch.object(service, "target", return_value=(self.tree, "published", "test1234", {})), \
             mock.patch.object(draft, "_post_validated") as post:
            plan_path, output = Path(tmp) / "plan.json", Path(tmp) / "receipt.json"
            plan_path.write_text(json.dumps(plan))
            args = ["offer", "azure-update", "apply", "--app", "activepieces", "--catalog", "unused",
                    "--plan", str(plan_path), "--approve-plan-hash", plan["planHash"], "--output", str(output)]
            def submit(payload, token):
                intent = json.loads(Path(args[-1]).read_text())
                self.assertEqual(intent["targets"][0]["requestState"], "prepared-outcome-unknown")
                self.assertEqual({service.updates.kind(row) for row in payload["resources"]}, service.OFFER_RESOURCES)
                return {"jobId": JOB, "jobStatus": "running", "jobResult": "pending"}
            post.side_effect = submit
            result = CliRunner().invoke(cli, args)
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(json.loads(output.read_text())["status"], "SUBMITTED")
            self.assertNotIn("secret-token", output.read_text())
            self.assertNotIn(CONTACT["email"], output.read_text())
            # A new execution may overwrite the same approved content, even with
            # the same receipt path. No cross-execution ledger is written.
            result = CliRunner().invoke(cli, args)
            self.assertEqual(result.exit_code, 0, result.output)
            args[-1] = str(Path(tmp) / "another.json")
            result = CliRunner().invoke(cli, args)
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(post.call_count, 3)
            self.assertFalse(list((Path(tmp) / "data/.work/azure-vmlab").glob("*-action-*.json")))

    def test_cli_apply_reuses_the_reviewed_non_os_label(self):
        with mock.patch.object(service, "resolve", return_value=["test1234"]), \
             mock.patch.object(service, "target", return_value=(self.tree, "published", "test1234", {})), \
             mock.patch.object(service, "template_config", return_value=(CONTACTS, AUDIENCE, ["us"])), \
             mock.patch.object(setup, "validate_current_schemas"):
            plan, payloads = service.prepare(ITEM, VERSIONS, IDENTITIES, "Product information", "token",
                                             "test1234", label="Multisite", multi_offers=["", "Multisite"])
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)), \
             mock.patch.object(commands, "sources", return_value=(ITEM, VERSIONS, IDENTITIES)), \
             mock.patch.object(commands, "declared_multi_offers", return_value=["", "Multisite"]) as offers, \
             mock.patch.object(service.azure, "_access_token", return_value="secret-token"), \
             mock.patch.object(service, "prepare", return_value=(plan, payloads)) as prepare, \
             mock.patch.object(service, "target", return_value=(self.tree, "published", "test1234", {})), \
             mock.patch.object(draft, "_post_validated", return_value={"jobId": JOB}):
            path, output = Path(tmp) / "plan.json", Path(tmp) / "receipt.json"
            path.write_text(json.dumps(plan))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "apply", "--app", "activepieces", "--catalog", "unused",
                                             "--plan", str(path), "--approve-plan-hash", plan["planHash"],
                                             "--output", str(output)])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(prepare.call_args.kwargs["label"], "Multisite")
            self.assertEqual(prepare.call_args.kwargs["multi_offers"], ["", "Multisite"])
            offers.assert_called_once_with("activepieces")

    def test_cli_apply_drift_rebuild_uses_the_reviewed_label(self):
        with mock.patch.object(service, "resolve", return_value=["test1234"]), \
             mock.patch.object(service, "target", return_value=(self.tree, "published", "test1234", {})), \
             mock.patch.object(service, "template_config", return_value=(CONTACTS, AUDIENCE, ["us"])), \
             mock.patch.object(setup, "validate_current_schemas"):
            plan, payloads = service.prepare(ITEM, VERSIONS, IDENTITIES, "Product information", "token",
                                             "test1234", label="Multisite", multi_offers=["", "Multisite"])
        fresh = copy.deepcopy(plan)
        fresh["targets"][0]["snapshotHash"] = "changed"
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)), \
             mock.patch.object(commands, "sources", return_value=(ITEM, VERSIONS, IDENTITIES)), \
             mock.patch.object(commands, "declared_multi_offers", return_value=["", "Multisite"]), \
             mock.patch.object(service.azure, "_access_token", return_value="secret-token"), \
             mock.patch.object(service, "prepare", return_value=(fresh, payloads)), \
             mock.patch.object(service, "target", return_value=(self.tree, "published", "test1234", {})), \
             mock.patch.object(service, "prepare_offer", return_value=(plan["targets"][0], payloads[0])) as rebuild, \
             mock.patch.object(draft, "_post_validated", return_value={"jobId": JOB}) as post:
            path, output = Path(tmp) / "plan.json", Path(tmp) / "receipt.json"
            path.write_text(json.dumps(plan))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "apply", "--app", "activepieces", "--catalog", "unused",
                                             "--plan", str(path), "--approve-plan-hash", plan["planHash"],
                                             "--output", str(output)])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(rebuild.call_args.kwargs["label"], "Multisite")
            post.assert_called_once_with(payloads[0], "secret-token")

    def test_cli_draft_snapshot_drift_does_not_block_overwrite(self):
        plan, payloads = self.prepared()
        fresh = copy.deepcopy(plan)
        fresh["targets"][0]["snapshotHash"] = "changed"
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)), \
             mock.patch.object(commands, "sources", return_value=(ITEM, VERSIONS, IDENTITIES)), \
              mock.patch.object(service.azure, "_access_token", return_value="secret-token"), \
              mock.patch.object(service, "prepare", return_value=(fresh, payloads)), \
              mock.patch.object(service, "target", return_value=(self.tree, "published", "test1234", {})), \
              mock.patch.object(service, "prepare_offer", return_value=(fresh["targets"][0], payloads[0])) as rebuild, \
              mock.patch.object(draft, "_post_validated", return_value={"jobId": JOB}) as post:
            path = Path(tmp) / "plan.json"
            path.write_text(json.dumps(plan))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "apply", "--app", "activepieces", "--catalog", "unused",
                                             "--plan", str(path), "--approve-plan-hash", plan["planHash"],
                                             "--output", str(Path(tmp) / "receipt.json")])
            self.assertEqual(result.exit_code, 0, result.output)
            rebuild.assert_called_once()
            post.assert_called_once_with(payloads[0], "secret-token")

    def test_target_rejects_unknown_missing_or_foreign_identity_without_writes(self):
        prefix = service.azure.supplier("azure-vmlab")[0] + "."
        seller = {prefix + "test1234": {"id": PRODUCT}, prefix + "wordpress": {"id": PRODUCT}}
        with mock.patch.object(service.azure, "_seller_products", return_value=seller), \
             mock.patch.object(service.azure, "_public_codes", return_value={prefix + "wordpress"}), \
             mock.patch.object(service.azure, "_live_product", return_value=object()), \
             mock.patch.object(setup, "get_tree", return_value=self.tree), \
             mock.patch.object(service.azure, "_pages", return_value=[{"target": {"targetType": "draft"}}]):
            self.assertEqual(service.target("test1234", "token")[1], "draft")
            with self.assertRaisesRegex(ValueError, "does not exist"):
                service.target("missing1", "token")
            self.tree["resources"][0]["product"] = "product/99999999-9999-9999-9999-999999999999"
            with self.assertRaisesRegex(ValueError, "ownership"):
                service.target("test1234", "token")

    def test_public_or_current_lifecycle_evidence_forbids_plans_with_empty_submissions(self):
        prefix = service.azure.supplier("azure-vmlab")[0] + "."
        for lifecycle in (None, "generallyAvailable"):
            tree = copy.deepcopy(self.tree)
            if lifecycle:
                setup.resource(tree, "product")["lifecycleState"] = lifecycle
            public = {prefix + ("wordpress" if lifecycle else "test1234")}
            with self.subTest(lifecycle=lifecycle), \
                 mock.patch.object(service.azure, "_seller_products", return_value={
                     prefix + "test1234": {"id": PRODUCT}, prefix + "wordpress": {"id": PRODUCT}}), \
                 mock.patch.object(service.azure, "_public_codes", return_value=public), \
                 mock.patch.object(service.azure, "_live_product", return_value=object()), \
                 mock.patch.object(setup, "get_tree", return_value=tree), \
                 mock.patch.object(service.azure, "_pages", return_value=[]):
                self.assertEqual(service.target("test1234", "token")[1], "published")

    def configured_template(self):
        template = read_json(draft.TEMPLATE)
        template["planConfiguration"]["excludedMarkets"] = ["cn"]
        return template

    def configured_vendor(self):
        document = read_json(draft.DATA / "vendor.json")
        vendor = next(row for row in document["vendors"] if row["id"] == "vmlab")
        vendor["azureConfiguration"] = {**copy.deepcopy(CONTACTS), "previewAudiences": [copy.deepcopy(AUDIENCE)]}
        return document

    def metadata_reader(self, template=None, vendor=None):
        original = service.read_json
        template = template if template is not None else self.configured_template()
        vendor = vendor if vendor is not None else self.configured_vendor()
        def read(path):
            if path == draft.TEMPLATE:
                return copy.deepcopy(template)
            if path == draft.DATA / "vendor.json":
                return copy.deepcopy(vendor)
            return original(path)
        return read

    def test_configuration_uses_template_and_vendor_without_backend_requests(self):
        template = self.configured_template()
        before = copy.deepcopy(template)
        document = self.configured_vendor()
        vendor_before = copy.deepcopy(document)
        with mock.patch.object(service, "read_json", side_effect=self.metadata_reader(template, document)) as read, \
             mock.patch.object(service, "market_catalog", return_value=["us", "gb", "cn"]), \
             mock.patch.object(service.pricing, "contact_from_metadata", return_value=(CONTACT, CONTACTS["cloudSolutionProviderMarketingMaterials"])) as vendor, \
             mock.patch.object(setup, "get_tree") as get_tree, \
             mock.patch.object(setup, "reference_details") as references:
            contacts, audience, markets = service.template_config(need_markets=True)
            self.assertEqual(read.call_args_list, [mock.call(draft.TEMPLATE), mock.call(draft.DATA / "vendor.json")])
            vendor.assert_called_once_with()
            get_tree.assert_not_called()
            references.assert_not_called()
            self.assertEqual(contacts, CONTACTS)
            self.assertEqual(audience, AUDIENCE)
            self.assertEqual(markets, ["us", "gb"])
            contacts["supportContact"]["name"] = "Changed"
            audience["label"] = "Changed"
            markets.append("fr")
            self.assertEqual(template, before)
            self.assertEqual(document, vendor_before)

    def test_invalid_vendor_configuration_has_safe_field_specific_errors(self):
        invalid = [("supportContact", None), ("engineeringContact", {**CONTACT, "email": "bad-private-email"}),
                   ("previewAudiences", []), ("previewAudiences", [AUDIENCE, AUDIENCE]),
                   ("previewAudiences", [{**AUDIENCE, "id": "private-invalid-id"}]),
                   ("previewAudiences", [{**AUDIENCE, "label": ""}])]
        for field, value in invalid:
            document = self.configured_vendor()
            next(row for row in document["vendors"] if row["id"] == "vmlab")["azureConfiguration"][field] = value
            with self.subTest(field=field, value=value), mock.patch.object(service, "read_json", side_effect=self.metadata_reader(vendor=document)), \
                 mock.patch.object(service.pricing, "contact_from_metadata", return_value=(CONTACT, CONTACTS["cloudSolutionProviderMarketingMaterials"])):
                with self.assertRaisesRegex(ValueError, rf"azureConfiguration.{field}") as caught:
                    service.template_config()
                self.assertNotIn("private-", str(caught.exception))
        for key, value in (("vendorId", "other"),):
            template = self.configured_template()
            template[key] = value
            with mock.patch.object(service, "read_json", side_effect=self.metadata_reader(template=template)):
                with self.assertRaisesRegex(ValueError, key):
                    service.template_config()

    def test_reviewed_template_markets_are_populated_for_new_draft_plans(self):
        markets = service.validate_markets(read_json(draft.TEMPLATE)["planConfiguration"])
        self.assertGreater(len(markets), 0)
        self.assertEqual(len(markets), len(set(markets)))
        self.assertNotIn("cn", markets)
        self.assertTrue(all(len(code) == 2 and code.islower() for code in markets))

    def test_excluded_markets_are_validated_for_new_draft_plans(self):
        invalid = (None, "cn", ["CN"], ["us", "us"], ["invalid"], [None], [], ["us"], ["zz"])
        for excluded in invalid:
            template = self.configured_template()
            template["planConfiguration"]["excludedMarkets"] = excluded
            with self.subTest(excluded=excluded), \
                 mock.patch.object(service, "read_json", side_effect=self.metadata_reader(template=template)), \
                 mock.patch.object(service, "market_catalog", return_value=["us", "gb", "cn"]), \
                 mock.patch.object(service.pricing, "contact_from_metadata", return_value=(CONTACT, CONTACTS["cloudSolutionProviderMarketingMaterials"])):
                self.assertIsNone(service.template_config()[2])
                with self.assertRaisesRegex(ValueError, "excludedMarkets|cn|market"):
                    service.template_config(need_markets=True)
        template = self.configured_template()
        with mock.patch.object(service, "read_json", side_effect=self.metadata_reader(template=template)), \
             mock.patch.object(service, "market_catalog", return_value=["us", "gb", "cn"]), \
             mock.patch.object(service.pricing, "contact_from_metadata", return_value=(CONTACT, CONTACTS["cloudSolutionProviderMarketingMaterials"])):
            self.assertEqual(service.template_config(need_markets=True)[2], ["us", "gb"])

    def test_prepare_uses_template_without_any_reference_offer_requests(self):
        template = self.configured_template()
        read = self.metadata_reader(template=template)
        for state in ("draft", "published"):
            for mode in service.MODES:
                for with_plans in (False, True):
                    tree = fixture()
                    if not with_plans:
                        tree["resources"] = [row for row in tree["resources"]
                                             if service.updates.kind(row) not in service.PLAN_RESOURCES]
                    with self.subTest(state=state, mode=mode, with_plans=with_plans), \
                         mock.patch.object(service, "read_json", side_effect=read), \
                         mock.patch.object(service.pricing, "contact_from_metadata", return_value=(CONTACT, CONTACTS["cloudSolutionProviderMarketingMaterials"])), \
                         mock.patch.object(service, "resolve", return_value=["test1234"]), \
                         mock.patch.object(service, "target", return_value=(tree, state, "test1234", {})), \
                         mock.patch.object(setup, "get_tree") as get_tree, \
                         mock.patch.object(setup, "reference_details") as references, \
                         mock.patch.object(setup, "validate_current_schemas"):
                        plan, payloads = service.prepare(ITEM, VERSIONS, IDENTITIES, mode, "token", "test1234")
                        get_tree.assert_not_called()
                        references.assert_not_called()
                        self.assertEqual(setup.resource(payloads[0], "listing")["supportContact"], CONTACT)
                        self.assertEqual(setup.resource(payloads[0], "price-and-availability-offer")["previewAudiences"], [AUDIENCE])
                        self.assertNotIn(SUBSCRIPTION, json.dumps(plan) + service.markdown(plan))

    def test_shared_vendor_metadata_changes_invalidate_review_hash(self):
        for field in ("supportContact", "engineeringContact", "previewAudiences"):
            document = self.configured_vendor()
            read = self.metadata_reader(vendor=document)
            with self.subTest(field=field), mock.patch.object(service, "read_json", side_effect=read):
                before = service.source_hash(ITEM, VERSIONS, "Product information", IDENTITIES)
                next(row for row in document["vendors"] if row["id"] == "vmlab")["azureConfiguration"][field] = "Changed"
                self.assertNotEqual(before, service.source_hash(ITEM, VERSIONS, "Product information", IDENTITIES))

    def test_missing_vendor_csp_configuration_never_uses_backend_fallback(self):
        with mock.patch.object(service, "read_json", side_effect=self.metadata_reader()), \
             mock.patch.object(service.pricing, "contact_from_metadata", side_effect=ValueError(
                 "data/listing/vendor.json vendors[id=vmlab].azureConfiguration.cloudSolutionProviderContact: missing fields")), \
             mock.patch.object(setup, "get_tree") as get_tree:
            with self.assertRaisesRegex(ValueError, r"vendor.json.*azureConfiguration.cloudSolutionProviderContact"):
                service.template_config()
            get_tree.assert_not_called()

    def test_vendor_csp_configuration_is_bound_to_approval_source_hash(self):
        before = service.source_hash(ITEM, VERSIONS, "Product information", IDENTITIES)
        original = service.read_json
        def changed(path):
            document = original(path)
            if path == draft.DATA / "vendor.json":
                document["vendors"][1]["azureConfiguration"]["cloudSolutionProviderContact"]["name"] = "Changed"
            return document
        with mock.patch.object(service, "read_json", side_effect=changed):
            self.assertNotEqual(before, service.source_hash(ITEM, VERSIONS, "Product information", IDENTITIES))

    def test_market_catalog_is_bound_to_approval_source_hash(self):
        before = service.source_hash(ITEM, VERSIONS, "Product information", IDENTITIES)
        original = service.read_json
        def changed(path):
            document = original(path)
            if path == service.MARKET_CATALOG:
                document["reviewedAt"] = "Changed"
            return document
        with mock.patch.object(service, "read_json", side_effect=changed):
            self.assertNotEqual(before, service.source_hash(ITEM, VERSIONS, "Product information", IDENTITIES))

    def test_vendor_selection_is_by_id_and_template_contacts_are_not_a_fallback(self):
        document = self.configured_vendor()
        document["vendors"].reverse()
        template = self.configured_template()
        template["draftSetup"]["supportContact"] = {**CONTACT, "name": "Wrong template contact"}
        read = self.metadata_reader(template, document)
        with mock.patch.object(service, "read_json", side_effect=read), \
             mock.patch.object(service.pricing, "read_json", side_effect=read):
            contacts, audience, _ = service.template_config()
            self.assertEqual(contacts, CONTACTS)
            self.assertEqual(audience, AUDIENCE)
            vendor = next(row for row in document["vendors"] if row["id"] == "vmlab")
            del vendor["azureConfiguration"]["supportContact"]
            with self.assertRaisesRegex(ValueError, "azureConfiguration.supportContact"):
                service.template_config()

    def test_shared_vendor_shapes_allow_staging_but_reject_unknown_fields(self):
        document = self.configured_vendor()
        vendor = next(row for row in document["vendors"] if row["id"] == "vmlab")
        for field in ("supportContact", "engineeringContact"):
            vendor["azureConfiguration"][field] = {"name": "", "email": "", "phone": ""}
        vendor["azureConfiguration"]["previewAudiences"] = []
        draft.select_vendor(document, "vmlab")
        for field, value in (("supportContact", "email-only"), ("engineeringContact", {"name": ""}),
                             ("previewAudiences", [{"id": "private-id"}]), ("token", "private-token")):
            changed = copy.deepcopy(document)
            next(row for row in changed["vendors"] if row["id"] == "vmlab")["azureConfiguration"][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "azureConfiguration") as caught:
                draft.select_vendor(changed, "vmlab")
            self.assertNotIn("private-", str(caught.exception))

    def test_partial_recheck_and_unknown_post_retain_sanitized_receipts(self):
        base, payloads = self.prepared()
        for failure in ("recheck", "post"):
            plan = copy.deepcopy(base)
            second = copy.deepcopy(plan["targets"][0])
            second["offerId"] = "other123"
            plan["targets"].append(second)
            plan["planHash"] = digest({key: value for key, value in plan.items() if key != "planHash"})
            rechecks = [(self.tree, "published", "test1234", {}),
                        ValueError("private backend error") if failure == "recheck" else (self.tree, "published", "other123", {})]
            posts = [{"jobId": JOB, "jobStatus": "running", "jobResult": "pending"}, ValueError("unknown response")]
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)), \
                 mock.patch.object(commands, "sources", return_value=(ITEM, VERSIONS, IDENTITIES)), \
                 mock.patch.object(service.azure, "_access_token", return_value="secret-token"), \
                 mock.patch.object(service, "prepare", return_value=(plan, payloads * 2)), \
                 mock.patch.object(service, "target", side_effect=rechecks), \
                 mock.patch.object(draft, "_post_validated", side_effect=posts) as post:
                path, output = Path(tmp) / "plan.json", Path(tmp) / "receipt.json"
                path.write_text(json.dumps(plan))
                result = CliRunner().invoke(cli, ["offer", "azure-update", "apply", "--app", "activepieces", "--catalog", "unused",
                                                 "--plan", str(path), "--approve-plan-hash", plan["planHash"], "--output", str(output)])
                self.assertNotEqual(result.exit_code, 0)
                receipt = json.loads(output.read_text())
                self.assertEqual(receipt["status"], "PARTIAL" if failure == "recheck" else "OUTCOME_UNKNOWN")
                if failure == "recheck":
                    self.assertEqual(receipt["failureCode"], "recheck-failed")
                self.assertEqual(receipt["targets"][0]["jobId"], JOB)
                self.assertEqual(post.call_count, 1 if failure == "recheck" else 2)
                for secret in ("private backend error", "secret-token", CONTACT["email"]):
                    self.assertNotIn(secret, output.read_text() + result.output)

    def test_contract_terms_and_amendments_are_hash_redacted(self):
        prop = setup.resource(self.tree, "property")
        fields = ("standardContractAmendment", "termsOfUse", "termsOfUseUrl", "customAmendments")
        for field in fields:
            prop[field] = ["PRIVATE-CONTRACT"] if field == "customAmendments" else "PRIVATE-CONTRACT"
        payload, _ = self.build("published")
        changes = service.changes(payload, self.tree)
        self.assertNotIn("PRIVATE-CONTRACT", json.dumps(changes))
        actual = next(row for row in changes if row["resource"] == "property")
        self.assertTrue(all(actual["fields"][field]["private"] for field in fields))

    def test_historical_live_failures_or_pending_requests_do_not_gate_offer_refresh(self):
        history = [{"target": {"targetType": "live"}, "status": "completed", "result": result}
                   for result in ("failed", "succeeded")]
        self.assertEqual(service.publication_state(history), "published")
        prefix = service.azure.supplier("azure-vmlab")[0] + "."
        history.append({"target": {"targetType": "live"}, "status": "running"})
        with mock.patch.object(service.azure, "_seller_products", return_value={prefix + "test1234": {"id": PRODUCT}}), \
             mock.patch.object(service.azure, "_public_codes", return_value={prefix + "test1234"}), \
             mock.patch.object(service.azure, "_live_product", return_value=object()), \
             mock.patch.object(setup, "get_tree", return_value=self.tree), \
             mock.patch.object(service.azure, "_pages", return_value=history), \
              mock.patch.object(service.azure, "_request_json") as live_query:
            self.assertEqual(service.target("test1234", "token")[1], "published")
            live_query.assert_not_called()

    def test_old_local_receipts_even_corrupt_unknown_history_are_ignored(self):
        plan, payloads = self.prepared()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)), \
             mock.patch.object(commands, "sources", return_value=(ITEM, VERSIONS, IDENTITIES)), \
              mock.patch.object(service.azure, "_access_token", return_value="token"), \
              mock.patch.object(service, "prepare", return_value=(plan, payloads)), \
              mock.patch.object(service, "target", return_value=(self.tree, "published", "test1234", {})), \
              mock.patch.object(service, "verify_record") as verify, \
              mock.patch.object(draft, "_post_validated", return_value={"jobId": JOB}) as post:
            directory = Path(tmp) / "data/.work/azure-vmlab"
            directory.mkdir(parents=True)
            old = {"offerId": "test1234", "productId": PRODUCT, "planHash": "b" * 64,
                   "requestState": "prepared-outcome-unknown"}
            (directory / ("test1234-action-" + "b" * 64 + ".json")).write_text(json.dumps(old))
            (directory / ("test1234-action-" + plan["planHash"] + ".json")).write_text("invalid old JSON")
            for stage in ("receipt", "setup-receipt", "plan-receipt", "refinement-receipt"):
                (directory / f"test1234-{stage}.json").write_text("invalid old JSON")
            (directory / ("test1234-update-" + "c" * 32 + ".json")).write_text("invalid old JSON")
            path = Path(tmp) / "plan.json"
            path.write_text(json.dumps(plan))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "apply", "--app", "activepieces", "--catalog", "unused",
                                             "--plan", str(path), "--approve-plan-hash", plan["planHash"],
                                             "--output", str(Path(tmp) / "receipt.json")])
            self.assertEqual(result.exit_code, 0, result.output)
            post.assert_called_once()
            verify.assert_not_called()

    def test_receipt_verify_reports_job_and_fields_separately_and_preserves_plans(self):
        payload, _ = self.build("published")
        expectations = service.verification_expectations(payload, self.tree)
        record = {"offerId": "test1234", "productId": PRODUCT, "jobId": JOB, "verificationExpectations": expectations}
        changed = {row.get("id") for row in payload["resources"] if row.get("id")}
        saved = {"resources": [copy.deepcopy(row) for row in self.tree["resources"] if row.get("id") not in changed]
                 + copy.deepcopy(payload["resources"])}
        with mock.patch.object(service.pricing, "read_status", return_value={"jobStatus": "completed", "jobResult": "failed"}), \
             mock.patch.object(setup, "get_tree", return_value=saved):
            status = service.verify_record(record, "token")
            self.assertTrue(status["resourceFieldsVerified"])
            self.assertFalse(status["jobValidationPassed"])
            setup.resource(saved, "plan")["alias"] = "unexpected-plan-write"
            status = service.verify_record(record, "token")
            self.assertFalse(status["resourceFieldsVerified"])
            self.assertIn("plan.preserved-resource", status["fieldMismatches"])
        self.assertNotIn(CONTACT["email"], json.dumps(expectations))

    def test_actions_apply_never_reads_or_writes_state_branch(self):
        plan, payloads = self.prepared()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)), \
              mock.patch.dict("os.environ", {"GITHUB_ACTIONS": "true", "GITHUB_RUN_ATTEMPT": "2"}), \
             mock.patch.object(commands, "sources", return_value=(ITEM, VERSIONS, IDENTITIES)), \
             mock.patch.object(service.azure, "_access_token", return_value="token"), \
             mock.patch.object(service, "prepare", return_value=(plan, payloads)), \
             mock.patch.object(service, "target", return_value=(self.tree, "published", "test1234", {})), \
              mock.patch.object(commands.azure_submission_state, "GitHubState", side_effect=ValueError("state unavailable")) as remote, \
             mock.patch.object(draft, "_post_validated") as post:
            def submit(*args):
                remote.assert_not_called()
                self.assertEqual(json.loads((Path(tmp) / "receipt.json").read_text())["targets"][0]["requestState"],
                                 "prepared-outcome-unknown")
                return {"jobId": JOB, "jobStatus": "running", "jobResult": "pending"}
            post.side_effect = submit
            path = Path(tmp) / "plan.json"
            path.write_text(json.dumps(plan))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "apply", "--app", "activepieces", "--catalog", "unused",
                                             "--plan", str(path), "--approve-plan-hash", plan["planHash"],
                                             "--output", str(Path(tmp) / "receipt.json")])
            self.assertEqual(result.exit_code, 0, result.output)
            remote.assert_not_called()

    def test_commercial_setup_policy_is_submitted_and_missing_policy_blocks(self):
        setup.resource(self.tree, "commercial-marketplace-setup").update(
            {"sellThroughMicrosoft": False, "callToAction": "freeTrial", "accessUrl": "https://example.com/trial"})
        payload, _ = self.build("published")
        self.assertTrue(setup.resource(payload, "commercial-marketplace-setup")["sellThroughMicrosoft"])
        self.assertNotIn("callToAction", setup.resource(payload, "commercial-marketplace-setup"))
        self.assertNotIn("accessUrl", setup.resource(payload, "commercial-marketplace-setup"))
        with mock.patch.object(setup, "commercial_configuration", side_effect=ValueError("missing commercial policy")):
            with self.assertRaisesRegex(ValueError, "missing commercial"):
                self.build("published")

    def test_changed_approved_content_still_blocks_without_history(self):
        plan, payloads = self.prepared()
        fresh = copy.deepcopy(plan)
        fresh["targets"][0]["overwriteHash"] = "changed"
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)), \
             mock.patch.object(commands, "sources", return_value=(ITEM, VERSIONS, IDENTITIES)), \
             mock.patch.object(service.azure, "_access_token", return_value="token"), \
              mock.patch.object(service, "prepare", return_value=(fresh, payloads)), \
             mock.patch.object(draft, "_post_validated") as post:
            path = Path(tmp) / "plan.json"
            path.write_text(json.dumps(plan))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "apply", "--app", "activepieces", "--catalog", "unused",
                                             "--plan", str(path), "--approve-plan-hash", plan["planHash"],
                                             "--output", str(Path(tmp) / "receipt.json")])
            self.assertNotEqual(result.exit_code, 0)
            self.assertIn("approved overwrite content changed", result.output)
            post.assert_not_called()

    def test_status_supports_legacy_offer_ids_and_terminal_failure_is_not_success(self):
        record = {"offerId": "graylog", "productId": PRODUCT, "planHash": "a" * 64,
                  "jobId": JOB, "requestState": "accepted"}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)), \
             mock.patch.object(service.azure, "_access_token", return_value="token"), \
             mock.patch.object(service, "verify_record", return_value={**record, "jobStatus": "completed", "jobResult": "failed",
                                                                        "jobValidationPassed": False, "resourceFieldsVerified": True}), \
             mock.patch.object(draft, "_post_validated") as post:
            path = Path(tmp) / "receipt.json"
            path.write_text(json.dumps({"platform": "azure-vmlab", "planHash": "a" * 64,
                                        "targets": [{key: value for key, value in record.items() if key != "planHash"}]}))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "status", "--receipt", str(path)])
            self.assertNotEqual(result.exit_code, 0)
            self.assertEqual(json.loads(path.read_text())["status"], "REVIEW_REQUIRED")
            self.assertIn("business validation", result.output)
            post.assert_not_called()

    def test_reconciliation_rejects_wrong_job_product_without_state_changes(self):
        record = {"offerId": "graylog", "productId": PRODUCT, "planHash": "a" * 64,
                  "requestState": "prepared-outcome-unknown"}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(service.azure, "_access_token", return_value="token"), \
             mock.patch.object(service.azure, "_request_json", return_value={"resources": []}), \
             mock.patch.object(service, "verify_record") as verify, \
             mock.patch.object(draft, "_post_validated") as post:
            path = Path(tmp) / "receipt.json"
            original = json.dumps({"platform": "azure-vmlab", "planHash": "a" * 64, "targets": [record]})
            path.write_text(original)
            result = CliRunner().invoke(cli, ["offer", "azure-update", "status", "--receipt", str(path),
                                             "--job-id", JOB, "--approve-plan-hash", "a" * 64])
            self.assertNotEqual(result.exit_code, 0)
            self.assertIn("does not identify this product", result.output)
            self.assertEqual(path.read_text(), original)
            verify.assert_not_called()
            post.assert_not_called()

    def test_masked_lead_credentials_are_not_claimed_as_exactly_verified(self):
        payload, _ = self.build("published")
        changed = {row.get("id") for row in payload["resources"] if row.get("id")}
        saved = {"resources": [copy.deepcopy(row) for row in self.tree["resources"] if row.get("id") not in changed]
                 + copy.deepcopy(payload["resources"])}
        setup.resource(saved, "customer-leads")["tableLeadConfiguration"]["storageAccountConnectionString"] = service.azure_leads.MASK
        record = {"offerId": "test1234", "productId": PRODUCT, "jobId": JOB, "planHash": "a" * 64,
                  "verificationExpectations": service.verification_expectations(payload, self.tree)}
        with mock.patch.object(service.pricing, "read_status", return_value={"jobStatus": "completed", "jobResult": "succeeded"}), \
             mock.patch.object(setup, "get_tree", return_value=saved):
            checked = service.verify_record(record, "token")
        self.assertFalse(checked["resourceFieldsVerified"])
        self.assertTrue(checked["nonSecretFieldsVerified"])
        self.assertTrue(checked["maskedSecretFields"])
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(service.azure, "_access_token", return_value="token"), \
             mock.patch.object(service, "verify_record", return_value=checked):
            path = Path(tmp) / "receipt.json"
            path.write_text(json.dumps({"platform": "azure-vmlab", "planHash": "a" * 64, "targets": [record]}))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "status", "--receipt", str(path)])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(json.loads(path.read_text())["status"], "VERIFIED_WITH_MASKED_SECRETS")
            self.assertNotIn(LEAD_CONNECTION, result.output + path.read_text())

    def test_storage_key_rotation_changes_the_reviewed_plan(self):
        with mock.patch.object(service, "resolve", return_value=["test1234"]), \
             mock.patch.object(service, "target", return_value=(self.tree, "published", "test1234", {})), \
             mock.patch.object(service, "template_config", return_value=(CONTACTS, AUDIENCE, None)), \
             mock.patch.object(setup, "validate_current_schemas"):
            first, _ = service.prepare(ITEM, VERSIONS, IDENTITIES, "Product information", "token", "test1234")
            import base64
            rotated = LEAD_CONNECTION.split("AccountKey=")[0] + "AccountKey=" + base64.b64encode(b"rotated-test-key".ljust(64, b"x")).decode() + ";EndpointSuffix=core.windows.net"
            with mock.patch.object(service.azure_leads, "connection", return_value=(rotated, {"storageAccountName": "vmlabdata"})):
                second, _ = service.prepare(ITEM, VERSIONS, IDENTITIES, "Product information", "token", "test1234")
        self.assertNotEqual(first["planHash"], second["planHash"])
        self.assertNotEqual(first["targets"][0]["payloadHash"], second["targets"][0]["payloadHash"])
        self.assertNotIn(rotated, json.dumps(second))

    def test_overwrite_hash_ignores_old_copy_ids_preserved_fields_and_surplus_plans(self):
        original, _ = self.build()
        setup.resource(self.tree, "listing")["title"] = "Different unpublished copy"
        setup.resource(self.tree, "listing")["unmanagedSetting"] = "latest preserved value"
        setup.resource(self.tree, "plan")["lifecycleState"] = "draft"
        changed, _ = self.build()
        self.assertNotEqual(digest(original), digest(changed))
        self.assertEqual(service.overwrite_hash(original), service.overwrite_hash(changed))
        self.assertNotIn("lifecycleState", setup.resource(changed, "plan", identity={"externalId": "standard"}))
        duplicate = copy.deepcopy(setup.resource(changed, "plan-listing", plan=PLAN))
        duplicate["id"] = "new-resource-id"
        duplicate["plan"] = PLAN
        changed["resources"].append(duplicate)
        self.assertEqual(service.overwrite_hash(original), service.overwrite_hash(changed))
        duplicate["name"] = "Unexpected authored value"
        self.assertNotEqual(service.overwrite_hash(original), service.overwrite_hash(changed))

    def test_apply_rebuilds_latest_draft_without_replaying_old_preserved_fields(self):
        plan, _ = self.prepared()
        latest = copy.deepcopy(self.tree)
        listing = setup.resource(latest, "listing")
        listing.update({"title": "Unpublished manual copy", "unmanagedSetting": "keep latest"})
        setup.resource(latest, "property")["categories"] = {"databases": ["databaseTools"]}
        latest_plans = [copy.deepcopy(row) for row in latest["resources"]
                        if service.updates.kind(row) in service.PLAN_RESOURCES]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)), \
             mock.patch.object(commands, "sources", return_value=(ITEM, VERSIONS, IDENTITIES)), \
             mock.patch.object(service.azure, "_access_token", return_value="token"), \
             mock.patch.object(service, "resolve", return_value=["test1234"]), \
             mock.patch.object(service, "target", side_effect=[(self.tree, "published", "test1234", {}),
                                                              (latest, "published", "test1234", {})]), \
             mock.patch.object(service, "template_config", return_value=(CONTACTS, AUDIENCE, None)), \
             mock.patch.object(setup, "validate_current_schemas"), \
             mock.patch.object(draft, "_post_validated", return_value={"jobId": JOB}) as post:
            path, output = Path(tmp) / "plan.json", Path(tmp) / "receipt.json"
            path.write_text(json.dumps(plan))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "apply", "--app", "activepieces", "--catalog", "unused",
                                             "--plan", str(path), "--approve-plan-hash", plan["planHash"], "--output", str(output)])
            self.assertEqual(result.exit_code, 0, result.output)
            payload = post.call_args.args[0]
            self.assertNotEqual(setup.resource(payload, "listing")["title"], "Unpublished manual copy")
            self.assertEqual(setup.resource(payload, "listing")["unmanagedSetting"], "keep latest")
            self.assertEqual(setup.resource(payload, "property")["categories"], {"databases": ["databaseTools"]})
            self.assertEqual(json.loads(output.read_text())["targets"][0]["categorySource"], "preserved")
            self.assertFalse({service.updates.kind(row) for row in payload["resources"]} & service.PLAN_RESOURCES)
            self.assertEqual([row for row in latest["resources"] if service.updates.kind(row) in service.PLAN_RESOURCES], latest_plans)
            self.assertEqual(json.loads(output.read_text())["targets"][0]["payloadHash"], digest(payload))

    def test_identity_and_scope_changes_still_require_review(self):
        plan, _ = self.prepared()
        reviewed = plan["targets"][0]
        for key, value in (("offerId", "other123"), ("productId", "product/other"),
                           ("publicationState", "draft")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "changed"):
                service.validate_overwrite(reviewed, {**reviewed, key: value})

    def test_status_wait_verifies_current_execution_without_state(self):
        record = {"offerId": "test1234", "productId": PRODUCT, "jobId": JOB, "planHash": "a" * 64}
        for completes in (True, False):
            with self.subTest(completes=completes), tempfile.TemporaryDirectory() as tmp, \
                 mock.patch.object(service.azure, "_access_token", return_value="token"), \
                 mock.patch.object(commands.time, "sleep") as sleep, \
                 mock.patch.object(commands.time, "monotonic", **({"return_value": 0} if completes else
                                                               {"side_effect": [0, 0, 0, 1]})), \
                 mock.patch.object(commands.azure_submission_state, "GitHubState") as remote:
                pending = {**record, "jobStatus": "running", "jobResult": "pending"}
                verified = {**record, "jobStatus": "completed", "jobResult": "succeeded",
                            "resourceFieldsVerified": True, "jobValidationPassed": True}
                with mock.patch.object(service, "verify_record", side_effect=[pending, verified] if completes else [pending]) as verify:
                    path = Path(tmp) / "receipt.json"
                    path.write_text(json.dumps({"platform": "azure-vmlab", "planHash": "a" * 64, "targets": [record]}))
                    result = CliRunner().invoke(cli, ["offer", "azure-update", "status", "--receipt", str(path), "--wait-seconds", "1"])
                    self.assertEqual(result.exit_code, 0 if completes else 1, result.output)
                    self.assertEqual(json.loads(path.read_text())["status"], "VERIFIED" if completes else "PENDING")
                    self.assertEqual(verify.call_count, 2 if completes else 1)
                    sleep.assert_called_once()
                    remote.assert_not_called()

    def test_status_wait_allows_successful_job_field_readback_to_catch_up(self):
        record = {"offerId": "test1234", "productId": PRODUCT, "jobId": JOB, "planHash": "a" * 64,
                  "jobStatus": "completed", "jobResult": "succeeded", "jobValidationPassed": True}
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(service.azure, "_access_token", return_value="token"), \
             mock.patch.object(commands.time, "sleep") as sleep, mock.patch.object(commands.time, "monotonic", return_value=0), \
             mock.patch.object(service, "verify_record", side_effect=[{**record, "resourceFieldsVerified": False},
                                                                    {**record, "resourceFieldsVerified": True}]):
            path = Path(tmp) / "receipt.json"
            path.write_text(json.dumps({"platform": "azure-vmlab", "planHash": "a" * 64, "targets": [record]}))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "status", "--receipt", str(path), "--wait-seconds", "30"])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(json.loads(path.read_text())["status"], "VERIFIED")
            sleep.assert_called_once()

    def test_status_wait_stops_at_grace_for_a_completed_field_mismatch(self):
        record = {"offerId": "test1234", "productId": PRODUCT, "jobId": JOB, "planHash": "a" * 64}
        mismatch = {**record, "jobStatus": "completed", "jobResult": "succeeded",
                    "jobValidationPassed": True, "resourceFieldsVerified": False,
                    "nonSecretFieldsVerified": False, "fieldMismatches": ["listing-asset.azureLogoLarge"]}
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(service.azure, "_access_token", return_value="token"), \
             mock.patch.object(commands.time, "sleep") as sleep, \
             mock.patch.object(commands.time, "monotonic", side_effect=[0, 0, 31, 31]), \
             mock.patch.object(service, "verify_record", return_value=mismatch) as verify:
            path = Path(tmp) / "receipt.json"
            path.write_text(json.dumps({"platform": "azure-vmlab", "planHash": "a" * 64, "targets": [record]}))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "status", "--receipt", str(path),
                                              "--wait-seconds", "600", "--best-effort"])
            self.assertEqual(result.exit_code, 1, result.output)
            receipt = json.loads(path.read_text())
            self.assertEqual(receipt["status"], "REVIEW_REQUIRED")
            self.assertFalse(receipt.get("verificationDeferred"))
            self.assertEqual(verify.call_count, 2)
            sleep.assert_called_once()
            self.assertLessEqual(sleep.call_args.args[0], 10)

    def test_status_wait_retries_a_transient_read_failure(self):
        record = {"offerId": "test1234", "productId": PRODUCT, "jobId": JOB, "planHash": "a" * 64}
        verified = {**record, "jobStatus": "completed", "jobResult": "succeeded",
                    "resourceFieldsVerified": True, "jobValidationPassed": True}
        read_error = service.azure.InventoryError("Read VMLab draft: request failed (TimeoutError; attempts=3/3)")
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(service.azure, "_access_token", return_value="token"), \
             mock.patch.object(commands.time, "sleep") as sleep, \
             mock.patch.object(commands.time, "monotonic", return_value=0), \
             mock.patch.object(service, "verify_record", side_effect=[read_error, verified]) as verify:
            path = Path(tmp) / "receipt.json"
            path.write_text(json.dumps({"platform": "azure-vmlab", "planHash": "a" * 64, "targets": [record]}))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "status", "--receipt", str(path), "--wait-seconds", "30"])
            self.assertEqual(result.exit_code, 0, result.output)
            receipt = json.loads(path.read_text())
            self.assertEqual(receipt["status"], "VERIFIED")
            self.assertFalse(receipt["verificationDeferred"])
            self.assertEqual(verify.call_count, 2)
            sleep.assert_called_once()
            self.assertNotIn("TimeoutError", path.read_text())

    def test_best_effort_exits_cleanly_when_reads_stay_unconfirmed_but_keeps_the_receipt(self):
        record = {"offerId": "test1234", "productId": PRODUCT, "jobId": JOB, "planHash": "a" * 64,
                  "jobStatus": "completed", "jobResult": "succeeded"}
        read_error = service.azure.InventoryError("Read VMLab draft: request failed (TimeoutError; attempts=3/3)")
        for best_effort, expected in ((True, 0), (False, 1)):
            with self.subTest(best_effort=best_effort), tempfile.TemporaryDirectory() as tmp, \
                 mock.patch.object(service.azure, "_access_token", return_value="token"), \
                 mock.patch.object(commands.time, "sleep"), \
                 mock.patch.object(commands.time, "monotonic", side_effect=[0, 0, 1, 1]), \
                 mock.patch.object(service, "verify_record", side_effect=read_error) as verify:
                path = Path(tmp) / "receipt.json"
                path.write_text(json.dumps({"platform": "azure-vmlab", "planHash": "a" * 64, "targets": [record]}))
                args = ["offer", "azure-update", "status", "--receipt", str(path), "--wait-seconds", "1"]
                if best_effort:
                    args.append("--best-effort")
                result = CliRunner().invoke(cli, args)
                self.assertEqual(result.exit_code, expected, result.output)
                receipt = json.loads(path.read_text())
                self.assertEqual(receipt["status"], "PENDING")
                self.assertTrue(receipt["verificationDeferred"])
                self.assertEqual(receipt["targets"][0]["verificationReason"], "verification-read-failed")
                self.assertEqual(receipt["targets"][0]["jobId"], JOB)
                self.assertNotIn("TimeoutError", path.read_text() + result.output)
                verify.assert_called_once()

    def test_best_effort_still_fails_a_real_business_validation_failure(self):
        record = {"offerId": "test1234", "productId": PRODUCT, "jobId": JOB, "planHash": "a" * 64,
                  "jobStatus": "completed", "jobResult": "failed", "jobValidationPassed": False,
                  "resourceFieldsVerified": False, "nonSecretFieldsVerified": False}
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(service.azure, "_access_token", return_value="token"), \
             mock.patch.object(service, "verify_record", return_value=record):
            path = Path(tmp) / "receipt.json"
            path.write_text(json.dumps({"platform": "azure-vmlab", "planHash": "a" * 64, "targets": [record]}))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "status", "--receipt", str(path),
                                             "--wait-seconds", "30", "--best-effort"])
            self.assertEqual(result.exit_code, 1, result.output)
            self.assertEqual(json.loads(path.read_text())["status"], "REVIEW_REQUIRED")

    def test_verified_empty_image_draft_is_saved_but_not_publication_ready(self):
        payload, _ = self.build(values=[VERSIONS[0]])
        changed = {row.get("id") for row in payload["resources"] if row.get("id")}
        saved = {"resources": [copy.deepcopy(row) for row in self.tree["resources"] if row.get("id") not in changed]
                 + copy.deepcopy(payload["resources"])}
        setup.resource(saved, "customer-leads")["tableLeadConfiguration"]["storageAccountConnectionString"] = service.azure_leads.MASK
        record = {"offerId": "test1234", "productId": PRODUCT, "jobId": JOB, "planHash": "a" * 64,
                  "verificationExpectations": service.verification_expectations(payload, self.tree)}
        status = {"jobStatus": "completed", "jobResult": "failed", **service.pricing.status_diagnostics(missing_image_errors())}
        for failure in (None, "field-mismatch", "unknown-validation", "existing-image", "no-proof-of-empty-image"):
            candidate = copy.deepcopy(saved)
            expected = copy.deepcopy(record)
            backend_status = copy.deepcopy(status)
            if failure == "field-mismatch":
                setup.resource(candidate, "virtual-machine-plan-technical-configuration")["openPorts"] = []
            elif failure == "unknown-validation":
                backend_status["onlyImagePrerequisitesFailed"] = False
            elif failure == "existing-image":
                image = [{"versionNumber": "1.0.0", "source": "private-image-source"}]
                setup.resource(candidate, "virtual-machine-plan-technical-configuration")["vmImageVersions"] = image
                for expectation in expected["verificationExpectations"]:
                    if expectation["selector"]["resource"] == "virtual-machine-plan-technical-configuration":
                        expectation["fieldHashes"]["vmImageVersions"] = digest(image)
            elif failure == "no-proof-of-empty-image":
                for expectation in expected["verificationExpectations"]:
                    if expectation["selector"]["resource"] == "virtual-machine-plan-technical-configuration":
                        expectation["fieldHashes"].pop("vmImageVersions")
            with self.subTest(failure=failure), mock.patch.object(service.pricing, "read_status", return_value=backend_status), \
                 mock.patch.object(setup, "get_tree", return_value=candidate):
                checked = service.verify_record(expected, "token")
                self.assertFalse(checked["jobValidationPassed"])
                self.assertEqual(checked["draftSavedImageRequired"], failure is None)
                with tempfile.TemporaryDirectory() as tmp, mock.patch.object(service.azure, "_access_token", return_value="token"), \
                     mock.patch.object(service, "verify_record", return_value=checked), mock.patch.object(draft, "_post_validated") as post:
                    path = Path(tmp) / "receipt.json"
                    path.write_text(json.dumps({"platform": "azure-vmlab", "planHash": "a" * 64, "targets": [expected]}))
                    result = CliRunner().invoke(cli, ["offer", "azure-update", "status", "--receipt", str(path)])
                    receipt = json.loads(path.read_text())
                    self.assertEqual(result.exit_code, 0 if failure is None else 1, result.output)
                    self.assertEqual(receipt["status"], "DRAFT_SAVED_IMAGE_REQUIRED" if failure is None else "REVIEW_REQUIRED")
                    if failure is None:
                        self.assertFalse(receipt["publicationReady"])
                        self.assertIn("VM image", receipt["targets"][0]["warning"])
                    self.assertNotIn(LEAD_CONNECTION, result.output + path.read_text())
                    post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
