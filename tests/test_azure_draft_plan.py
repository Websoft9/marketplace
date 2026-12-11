from __future__ import annotations

import copy
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cli import azure_draft, azure_draft_plan as service, azure_draft_setup as setup
from cli.offer import read_json
from tests.test_azure_draft_setup import PRODUCT, CONTACT, JOB, target_tree


PLAN = "plan/" + PRODUCT.split("/", 1)[1] + "/44444444-4444-4444-4444-444444444444"


def missing_image_errors():
    return [{"code": "badRequest", "message": "Invalid resource.",
             "resourceId": "virtual-machine-plan-technical-configuration/" + PRODUCT.split("/", 1)[1],
             "details": [
                 {"code": "businessValidationError", "message": "This plan image type x64Gen2 requires at least one VM image."},
                 {"code": "businessValidationError", "message": "Each image type in this plan must have at least one VM image. Upload an image or remove the empty image type."},
             ]}]


def plan_tree():
    tree = target_tree()
    setup.resource(tree, "listing", kind="azureVM", languageId="en-us").update({
        "supportContact": copy.deepcopy(CONTACT), "engineeringContact": copy.deepcopy(CONTACT),
    })
    # Simulate the legacy saved copy that configure-plan was designed to correct.
    setup.resource(tree, "listing", kind="azureVM", languageId="en-us")["description"] += (
        "<p>This draft does not set a software price or include an upstream commercial subscription.</p>")
    tree["resources"].extend([
        {"$schema": azure_draft.schema("plan"), "id": PLAN, "product": PRODUCT, "identity": {"externalId": "standard"}},
        {"$schema": azure_draft.schema("plan-listing"), "id": "plan-listing/" + PLAN.split("/", 1)[1] + "/public/main/default/en-us",
         "product": PRODUCT, "plan": PLAN, "kind": "azureVM-plan", "languageId": "en-us", "name": "Activepieces Self-Hosted",
         "summary": "No-code automation", "description": "Operating system, image version and software pricing must be configured separately."},
        {"$schema": azure_draft.schema("price-and-availability-plan"), "id": "price-and-availability-plan/" + PLAN.split("/", 1)[1],
         "product": PRODUCT, "plan": PLAN, "visibility": "visible", "markets": ["us", "gb"],
         "pricing": {"licenseModel": "payAsYouGo", "corePricing": {"priceInputOption": "perMarketAndCoreSize", "prices": []}},
         "trial": None, "softwareReservation": [], "audience": "public", "privateAudiences": []},
        {"$schema": azure_draft.schema("virtual-machine-plan-technical-configuration"),
         "id": "virtual-machine-plan-technical-configuration/" + PLAN.split("/", 1)[1], "product": PRODUCT, "plan": PLAN,
         "operatingSystem": {"family": "windows"}, "recommendedVmSizes": [], "openPorts": [], "vmProperties": {},
         "skus": [{"imageType": "x64Gen2", "skuId": "standard", "securityType": ["none"]}], "vmImageVersions": []},
    ])
    return tree


class AzureDraftPlanTests(unittest.TestCase):
    def metadata(self):
        document = read_json(azure_draft.DATA / "vendor.json")
        document["vendors"][1]["azureConfiguration"] = {
            "cloudSolutionProviderContact": copy.deepcopy(CONTACT),
            "cloudSolutionProviderMarketingMaterials": "https://example.com/partners",
        }
        return document

    def read_metadata(self, document):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "vendor.json").write_text(json.dumps(document), encoding="utf-8")
            with mock.patch.object(azure_draft, "DATA", directory):
                return service.contact_from_metadata()

    def test_csp_metadata_selects_template_vendor_and_ignores_environment(self):
        document = self.metadata()
        with mock.patch.dict(os.environ, {"AZURE_VMLAB_CSP_EMAIL": "ignored@example.com"}):
            contact, url = self.read_metadata(document)
        self.assertEqual(contact, CONTACT)
        self.assertEqual(url, "https://example.com/partners")

    def test_csp_metadata_rejects_missing_invalid_and_signed_values(self):
        for field, value in (("name", ""), ("email", "not-an-email"), ("phone", "+1234")):
            document = self.metadata()
            document["vendors"][1]["azureConfiguration"]["cloudSolutionProviderContact"][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "azureConfiguration.cloudSolutionProviderContact"):
                self.read_metadata(document)
        for value in ("", "http://example.com", "https://example.com?sig=private", "https://user:password@example.com"):
            document = self.metadata()
            document["vendors"][1]["azureConfiguration"]["cloudSolutionProviderMarketingMaterials"] = value
            with self.subTest(url=value), self.assertRaisesRegex(ValueError, "azureConfiguration.cloudSolutionProviderMarketingMaterials") as error:
                self.read_metadata(document)
            if value:
                self.assertNotIn(value, str(error.exception))
        document = self.metadata()
        del document["vendors"][1]["azureConfiguration"]
        with self.assertRaisesRegex(ValueError, "azureConfiguration requires"):
            self.read_metadata(document)

    def test_csp_metadata_rejects_unexpected_nested_fields(self):
        document = self.metadata()
        document["vendors"][1]["azureConfiguration"]["token"] = "not-a-credential-store"
        with self.assertRaisesRegex(ValueError, "azureConfiguration requires"):
            self.read_metadata(document)

    def test_configure_plan_help_no_longer_requires_csp_env_file(self):
        from click.testing import CliRunner
        from cli.cli import cli
        result = CliRunner().invoke(cli, ["offer", "azure-draft", "configure-plan", "--help"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertNotIn("--csp-config", result.output)

    def setUp(self):
        self.tree = plan_tree()
        self.settings = read_json(azure_draft.TEMPLATE)["planConfiguration"]
        self.payload = service.build(self.tree, CONTACT, "https://example.com/partners", self.settings)

    def test_requested_pricing_trial_and_reservations(self):
        listing, pricing, technical = self.payload["resources"][:3]
        self.assertEqual(pricing["pricing"]["corePricing"], {"priceInputOption": "perCore", "pricePerCore": 0.027})
        self.assertEqual(pricing["trial"], {"type": "month", "value": 1})
        self.assertEqual(pricing["softwareReservation"], [{"type": "year", "term": 1, "percentageSave": 10},
                                                        {"type": "year", "term": 3, "percentageSave": 40}])
        self.assertEqual(pricing["markets"], ["us", "gb"])
        self.assertEqual(listing["cloudSolutionProviderContact"], CONTACT)
        self.assertEqual(technical["vmImageVersions"], [])

    def test_authoring_and_validation_use_changed_template_business_values(self):
        settings = copy.deepcopy(self.settings)
        settings["pricing"]["corePricing"]["pricePerCore"] = 0.031
        settings["trial"] = {"type": "month", "value": 2}
        settings["recommendedVmSizes"] = ["d2s-standard-v5"]
        template = read_json(azure_draft.TEMPLATE)
        template["planConfiguration"] = settings
        with mock.patch.object(service, "read_json", return_value=template):
            payload = service.build(self.tree, CONTACT, "https://example.com/partners", settings)
            service.validate(payload, PRODUCT, PLAN)
            description = payload["resources"][0]["description"]
            self.assertIn("Software pricing and trials are configured on the plan", description)
            self.assertNotIn("USD", description)
            self.assertNotIn("2 month", description)
            self.assertEqual(payload["resources"][2]["recommendedVmSizes"], ["d2s-standard-v5"])

    def test_technical_sizes_order_ports_and_safety_exceptions(self):
        technical = self.payload["resources"][2]
        self.assertEqual(technical["operatingSystem"], {"family": "linux", "type": "ubuntu"})
        self.assertEqual(technical["skus"][0]["securityType"], ["trusted"])
        self.assertEqual(technical["recommendedVmSizes"], service.RECOMMENDED_VM_SIZES)
        self.assertEqual([p["portRange"] for p in technical["openPorts"]], ["80", "443", "9000", "9001-9010"])
        self.assertTrue(all(p["protocol"] == "both" for p in technical["openPorts"]))
        self.assertEqual({k for k,v in technical["vmProperties"].items() if not v},
                         {"networkVirtualAppliance", "supportsHibernation", "requiresCustomArmTemplate"})

    def test_preserves_existing_listing_and_does_not_mutate_input(self):
        before = copy.deepcopy(self.tree)
        service.build(self.tree, CONTACT, "https://example.com/partners", self.settings)
        self.assertEqual(self.tree, before)
        expected = setup.resource(self.tree, "listing", kind="azureVM", languageId="en-us")
        for field in ("supportContact", "engineeringContact", "title"):
            self.assertEqual(self.payload["resources"][0][field], expected[field])
        self.assertIn("does not set a software price", expected["description"])
        self.assertNotIn("does not set a software price", self.payload["resources"][0]["description"])
        self.assertNotIn("USD", self.payload["resources"][0]["description"])
        self.assertIn("image version must be supplied", self.payload["resources"][3]["description"])

    def test_rejects_unauthorized_rate_or_fields(self):
        bad = copy.deepcopy(self.payload)
        bad["resources"][1]["pricing"]["corePricing"]["pricePerCore"] = 0.1
        with self.assertRaises(ValueError):service.validate(bad, PRODUCT, PLAN)
        bad = copy.deepcopy(self.payload)
        bad["resources"][1]["priceChangeDirection"] = "increase"
        with self.assertRaises(ValueError):service.validate(bad, PRODUCT, PLAN)
        bad = copy.deepcopy(self.payload)
        bad["resources"].append({"$schema": azure_draft.schema("submission")})
        with self.assertRaises(ValueError):service.validate(bad, PRODUCT, PLAN)

    def test_rejects_incompatible_hibernation_and_nva(self):
        for field in ("supportsHibernation", "networkVirtualAppliance", "requiresCustomArmTemplate"):
            bad = copy.deepcopy(self.payload)
            bad["resources"][2]["vmProperties"][field] = True
            with self.subTest(field=field), self.assertRaises(ValueError):
                service.validate(bad, PRODUCT, PLAN)

    def test_rejects_existing_images_and_paid_china_market(self):
        technical = setup.resource(self.tree, "virtual-machine-plan-technical-configuration")
        technical["vmImageVersions"] = [{"versionNumber": "1.0.0"}]
        with self.assertRaisesRegex(ValueError, "image versions already exist"):
            service.build(self.tree, CONTACT, "https://example.com/partners", self.settings)
        bad = copy.deepcopy(self.payload)
        bad["resources"][1]["markets"].append("cn")
        with self.assertRaisesRegex(ValueError, "China"):
            service.validate(bad, PRODUCT, PLAN)

    def test_saved_expectations_do_not_expose_contacts(self):
        receipt = json.dumps(setup.verification_expectations(self.payload))
        for value in CONTACT.values():self.assertNotIn(value, receipt)

    def refinement_tree(self):
        tree = copy.deepcopy(self.tree)
        technical = setup.resource(tree, "virtual-machine-plan-technical-configuration")
        technical.update(copy.deepcopy(self.payload["resources"][2]))
        technical["recommendedVmSizes"] = ["d2s-standard-v5"]
        tree["resources"].append({"$schema": azure_draft.schema("reseller"),
                                  "id": "reseller/" + PRODUCT.split("/", 1)[1], "product": PRODUCT,
                                  "resellerChannelState": "notSet", "audiences": []})
        return tree

    def test_refinement_only_changes_recommendations_and_csp_opt_in(self):
        tree = self.refinement_tree()
        before = copy.deepcopy(tree)
        payload = service.build_refinement(tree)
        self.assertEqual(tree, before)
        self.assertEqual(len(payload["resources"]), 2)
        technical, reseller = payload["resources"]
        self.assertEqual(technical["recommendedVmSizes"], service.RECOMMENDED_VM_SIZES)
        self.assertEqual(technical["skus"][0]["securityType"], ["trusted"])
        self.assertEqual(reseller["resellerChannelState"], "all")
        self.assertEqual(reseller["audiences"], [])
        original = setup.resource(tree, "virtual-machine-plan-technical-configuration")
        for key in ("openPorts", "vmProperties", "operatingSystem", "vmImageVersions"):
            self.assertEqual(technical[key], original[key])

    def test_refinement_rejects_unrequested_mutations(self):
        tree = self.refinement_tree()
        for field, value in (("openPorts", []), ("vmImageVersions", [{"versionNumber": "1.0.0"}]),
                             ("skus", [{"imageType": "x64Gen2", "skuId": "standard", "securityType": ["none"]}])):
            payload = service.build_refinement(tree)
            payload["resources"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                service.validate_refinement(payload, tree)
        payload = service.build_refinement(tree)
        payload["resources"].append({"$schema": azure_draft.schema("submission")})
        with self.assertRaises(ValueError):service.validate_refinement(payload, tree)

    def test_refinement_blocks_existing_images(self):
        tree = self.refinement_tree()
        setup.resource(tree, "virtual-machine-plan-technical-configuration")["vmImageVersions"] = [{"versionNumber": "1.0.0"}]
        with self.assertRaises(ValueError):service.build_refinement(tree)

    @mock.patch("urllib.request.build_opener")
    def test_failed_status_retains_safe_codes_without_private_messages(self, opener):
        raw = {"jobStatus": "completed", "jobResult": "failed", "errors": [{
            "code": "badRequest", "message": "private signed URL and example@example.com",
            "details": [{"code": "businessValidationError", "message": "private contact"}],
        }]}
        opener.return_value.open.return_value.__enter__.return_value = io.StringIO(json.dumps(raw))
        status = service.read_status(JOB, "secret-token")
        self.assertEqual(status["errorCodes"], ["badRequest", "businessValidationError"])
        self.assertEqual(status["jobResult"], "failed")
        self.assertNotIn("private", json.dumps(status))
        self.assertNotIn("example@example.com", json.dumps(status))

    def test_status_diagnostics_only_accepts_known_technical_image_prerequisites(self):
        errors = missing_image_errors()
        diagnostics = service.status_diagnostics(errors)
        self.assertTrue(diagnostics["onlyImagePrerequisitesFailed"])
        self.assertEqual(diagnostics["validationIssues"], ["EMPTY_VM_IMAGE_TYPE", "VM_IMAGE_REQUIRED"])
        for extra in (
            {"code": "badRequest", "message": "One of the SkuIds should match plan Id private-plan"},
            {"code": "businessValidationError", "message": "private contact and signed URL"},
            {"code": "schemaValidationError", "message": "Unknown validation"},
            {"code": "badRequest", "message": "Invalid resource.", "details": "malformed"},
            None,
        ):
            with self.subTest(extra=extra):
                diagnostics = service.status_diagnostics(errors + [extra])
                self.assertFalse(diagnostics["onlyImagePrerequisitesFailed"])
                self.assertNotIn("private", json.dumps(diagnostics))
        errors[0]["resourceId"] = "listing/" + PRODUCT.split("/", 1)[1]
        self.assertFalse(service.status_diagnostics(errors)["onlyImagePrerequisitesFailed"])
        self.assertFalse(service.status_diagnostics([])["onlyImagePrerequisitesFailed"])
        self.assertFalse(service.status_diagnostics({})["onlyImagePrerequisitesFailed"])

    def test_status_diagnostics_does_not_ignore_unknown_parent_or_sibling(self):
        for mutate in ("parent", "sibling", "unknown-code"):
            errors = missing_image_errors()
            if mutate == "parent":
                errors[0]["message"] = "private arbitrary failure"
            elif mutate == "sibling":
                errors[0]["details"].append({"code": "businessValidationError", "message": "private other failure"})
            else:
                errors[0]["details"][0]["code"] = "unexpectedCode"
            with self.subTest(mutate=mutate):
                diagnostics = service.status_diagnostics(errors)
                self.assertFalse(diagnostics["onlyImagePrerequisitesFailed"])
                self.assertIn("UNKNOWN_VALIDATION_ERROR", diagnostics["validationIssues"])
                self.assertNotIn("private", json.dumps(diagnostics))

    @mock.patch.object(service, "read_status")
    @mock.patch.object(setup, "get_tree")
    def test_readback_verification(self, get_tree, request):
        request.return_value = {"jobStatus": "completed", "jobResult": "succeeded"}
        get_tree.return_value = {"root": PRODUCT, "target": {"targetType": "draft"}, "resources": copy.deepcopy(self.payload["resources"])}
        result = service.verify(JOB, PRODUCT, setup.verification_expectations(self.payload), "token")
        self.assertTrue(result["planConfigurationVerified"])
        self.assertFalse(result["imageCapabilitiesVerified"])
        saved = get_tree.return_value["resources"][1]["softwareReservation"]
        saved[0]["percentageSave"] = 10.0
        saved[1]["percentageSave"] = 40.0
        request.return_value = {"jobStatus": "completed", "jobResult": "failed", "errorCodes": ["businessValidationError"]}
        result = service.verify(JOB, PRODUCT, setup.verification_expectations(self.payload), "token")
        self.assertTrue(result["planConfigurationVerified"])
        self.assertFalse(result["jobValidationPassed"])
        get_tree.return_value["resources"][1]["trial"] = None
        with self.assertRaisesRegex(ValueError, "trial"):
            service.verify(JOB, PRODUCT, setup.verification_expectations(self.payload), "token")


if __name__ == "__main__":
    unittest.main()
