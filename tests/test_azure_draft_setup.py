from __future__ import annotations

import copy
import base64
import hashlib
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from click.testing import CliRunner

from cli import azure_draft, azure_draft_setup as setup, azure_draft_update, azure_leads
from cli.cli import cli
from cli.commands import azure_draft as commands
from cli.offer import read_json


PRODUCT = "product/11111111-1111-1111-1111-111111111111"
SUBSCRIPTION = "22222222-2222-2222-2222-222222222222"
JOB = "33333333-3333-3333-3333-333333333333"
CONTACT = {"name": "Example Team", "email": "example@example.com", "phone": "1234567890"}
LEAD_CONNECTION = ("DefaultEndpointsProtocol=https;AccountName=vmlabdata;AccountKey="
                   + base64.b64encode(b"fixture-only-storage-key".ljust(64, b"x")).decode()
                   + ";EndpointSuffix=core.windows.net")


def target_tree():
    payload = azure_draft.build({"id": "activepieces", "trademark": "Activepieces", "summary": "Automation",
                                "overview": "No-code workflow automation."}, "ap7k3m9x")
    listing = payload["resources"][1]
    listing.pop("resourceName")
    listing.update({"product": PRODUCT, "id": "listing/" + PRODUCT.split("/", 1)[1] + "/public/main/default/en-us"})
    return {"root": PRODUCT, "target": {"targetType": "draft"}, "resources": [
        listing,
        {"$schema": azure_draft.schema("property"), "id": "property/" + PRODUCT.split("/", 1)[1] + "/public/main",
         "product": PRODUCT, "kind": "azureVM", "categories": {}, "termsConditions": "custom"},
        {"$schema": azure_draft.schema("price-and-availability-offer"),
         "id": "price-and-availability-offer/" + PRODUCT.split("/", 1)[1], "product": PRODUCT, "previewAudiences": []},
    ]}


class AzureDraftSetupTests(unittest.TestCase):
    def setUp(self):
        connection = mock.patch.object(azure_leads, "connection", return_value=(LEAD_CONNECTION, {"storageAccountName": "vmlabdata"}))
        connection.start()
        self.addCleanup(connection.stop)
        self.target = target_tree()
        self.settings = read_json(azure_draft.TEMPLATE)["draftSetup"]
        rendered = azure_draft_update.render_plans({"id": "activepieces", "trademark": "Activepieces",
                                                   "summary": "Automation", "overview": "No-code workflow automation."}, ["0.92.3"])[0]
        self.settings["plan"] = {"id": "standard", **{field: rendered[field] for field in azure_draft.PLAN_FIELDS}}
        self.contacts = {field: copy.deepcopy(CONTACT) for field in ("supportContact", "engineeringContact")}
        self.audience = {"type": "subscription", "id": SUBSCRIPTION, "label": "VMLab"}
        self.payload = setup.build(self.target, self.contacts, self.audience, self.settings, LEAD_CONNECTION)

    def references(self):
        reference = target_tree()
        listing = setup.resource(reference, "listing", kind="azureVM", languageId="en-us")
        listing.update(copy.deepcopy(self.contacts))
        availability = setup.resource(reference, "price-and-availability-offer")
        availability["previewAudiences"] = [self.audience, {"type": "subscription", "id": JOB, "label": "Other"}]
        return [copy.deepcopy(reference) for _ in range(3)]

    def test_authorized_scope_and_preserved_copy(self):
        self.assertEqual(len(self.payload["resources"]), 11)
        prop, listing, availability, plan, plan_listing = self.payload["resources"][:5]
        self.assertEqual(prop["termsConditions"], "standardMicrosoft")
        self.assertEqual(prop["customAmendments"], [])
        self.assertEqual(prop["standardContractAmendment"], "")
        self.assertEqual(listing["description"], self.target["resources"][0]["description"])
        self.assertEqual(availability["previewAudiences"], [self.audience])
        self.assertEqual(plan["identity"], {"externalId": "standard"})
        self.assertEqual(plan_listing["name"], "Activepieces 0.92 on Ubuntu 26.04 LTS")
        self.assertEqual([r["url"] for r in self.payload["resources"][5:8]], [setup.LOGO_URL] * 3)

    def test_existing_categories_are_preserved_and_a_blank_selection_uses_template(self):
        template = read_json(azure_draft.TEMPLATE)["draftSetup"]["categories"]
        existing = {"developer-tools": ["developerTools"], "databases": ["databaseTools"]}
        target = copy.deepcopy(self.target)
        setup.resource(target, "property")["categories"] = copy.deepcopy(existing)
        payload = setup.build(target, self.contacts, self.audience, self.settings, LEAD_CONNECTION)
        self.assertEqual(setup.resource(payload, "property")["categories"], existing)
        setup.validate(payload, PRODUCT, existing)
        blank = copy.deepcopy(self.target)
        setup.resource(blank, "property")["categories"] = {}
        payload = setup.build(blank, self.contacts, self.audience, self.settings, LEAD_CONNECTION)
        self.assertEqual(setup.resource(payload, "property")["categories"], template)
        setup.validate(payload, PRODUCT, template)
        # Partner Center stores a category without subcategory as an empty list.
        category_only = {"devops": [], "developer-tools": ["developerTools"]}
        target = copy.deepcopy(self.target)
        setup.resource(target, "property")["categories"] = copy.deepcopy(category_only)
        payload = setup.build(target, self.contacts, self.audience, self.settings, LEAD_CONNECTION)
        self.assertEqual(setup.resource(payload, "property")["categories"], category_only)
        setup.validate(payload, PRODUCT, category_only)
        for malformed in ({"bad": "x"}, ["x"], "x"):
            broken = copy.deepcopy(self.target)
            setup.resource(broken, "property")["categories"] = malformed
            with self.subTest(categories=malformed), self.assertRaisesRegex(ValueError, "categor"):
                setup.build(broken, self.contacts, self.audience, self.settings, LEAD_CONNECTION)

    def test_reference_consensus_and_one_vmlab_subscription(self):
        refs = self.references()
        contacts, audience = setup.reference_details(refs)
        self.assertEqual(contacts, self.contacts)
        self.assertEqual(audience, self.audience)
        setup.resource(refs[1], "listing", kind="azureVM", languageId="en-us")["supportContact"]["name"] = "Different"
        with self.assertRaisesRegex(ValueError, "differs"):
            setup.reference_details(refs)
        refs = self.references()
        setup.resource(refs[1], "price-and-availability-offer")["previewAudiences"][0]["id"] = JOB
        with self.assertRaisesRegex(ValueError, "subscriptions differ"):
            setup.reference_details(refs)

    def test_phone_normalizes_formatting_without_changing_digits(self):
        refs = self.references()
        for ref in refs:
            for field in ("supportContact", "engineeringContact"):
                setup.resource(ref, "listing", kind="azureVM", languageId="en-us")[field]["phone"] = "+1 (234) 567-890"
        contacts, _ = setup.reference_details(refs)
        self.assertEqual(contacts["supportContact"]["phone"].replace(" ", ""), "1234567890")

    def test_receipt_expectations_exclude_private_values(self):
        expectations = setup.verification_expectations(self.payload)
        encoded = json.dumps(expectations)
        for value in (*CONTACT.values(), SUBSCRIPTION):
            self.assertNotIn(value, encoded)
        self.assertNotIn("url", expectations[-1]["fieldHashes"])

    def test_plan_copy_limits(self):
        for field, limit in (("name", 200), ("summary", 150)):
            payload = copy.deepcopy(self.payload)
            payload["resources"][4][field] = "x" * (limit + 1)
            with self.assertRaisesRegex(ValueError, f"plan.{field} exceeds"):
                setup.validate(payload, PRODUCT)
        payload = copy.deepcopy(self.payload)
        payload["resources"][4]["description"] = "x" * 20000
        setup.validate(payload, PRODUCT)

    def test_reject_extra_resources_or_fields(self):
        for field in ("lifecycleState", "prices", "privateAudiences"):
            payload = copy.deepcopy(self.payload)
            payload["resources"][0][field] = "forbidden"
            with self.subTest(field=field), self.assertRaises(ValueError):
                setup.validate(payload, PRODUCT)
        payload = copy.deepcopy(self.payload)
        payload["resources"].append({"$schema": azure_draft.schema("submission")})
        with self.assertRaises(ValueError):
            setup.validate(payload, PRODUCT)

    def test_reject_wrong_product_contract_audience_and_logo(self):
        mutations = [
            lambda p: p["resources"][1].update(product="product/99999999-9999-9999-9999-999999999999"),
            lambda p: p["resources"][0].update(standardContractAmendment="Extra terms"),
            lambda p: p["resources"][2]["previewAudiences"].append(self.audience),
            lambda p: p["resources"][5].update(url="https://example.com/other.png"),
        ]
        for mutate in mutations:
            payload = copy.deepcopy(self.payload)
            mutate(payload)
            with self.assertRaises(ValueError):
                setup.validate(payload, PRODUCT)

    def test_existing_plan_blocks_setup(self):
        self.target["resources"].append({"$schema": azure_draft.schema("plan")})
        with self.assertRaisesRegex(ValueError, "already has plans"):
            setup.build(self.target, self.contacts, self.audience, self.settings)

    @mock.patch.object(setup.azure, "_request_json")
    def test_official_schema_failure_hides_private_instance(self, request):
        request.side_effect = lambda uri, **kwargs: {
            "$schema": "https://json-schema.org/draft/2020-12/schema", "$id": uri, "type": "string",
        }
        with self.assertRaises(ValueError) as caught:
            setup.validate_current_schemas(self.payload)
        for value in (*CONTACT.values(), SUBSCRIPTION):
            self.assertNotIn(value, str(caught.exception))
        for call in request.call_args_list:
            self.assertNotIn("token", call.kwargs)

    @mock.patch.object(setup.azure, "_pages", return_value=[{"target": {"targetType": "live"}, "status": "completed", "result": "succeeded"}])
    @mock.patch.object(setup.azure, "_live_product", return_value=object())
    @mock.patch.object(setup.azure, "_public_codes")
    @mock.patch.object(setup.azure, "_seller_products")
    @mock.patch.object(setup, "get_tree")
    def test_prepare_blocks_previously_published_offer(self, get_tree, seller, public, live, pages):
        prefix = setup.azure.supplier("azure-vmlab")[0] + "."
        seller.return_value = {prefix + "ap7k3m9x": {"id": PRODUCT}, prefix + "wordpress": {"id": PRODUCT}}
        public.return_value = {prefix + "wordpress"}
        tree = target_tree()
        tree["resources"].append({"$schema": azure_draft.schema("product"), "id": PRODUCT,
                                   "type": "azureVirtualMachine", "identity": {"externalId": "ap7k3m9x"},
                                   "alias": "Activepieces on Azure"})
        get_tree.return_value = tree
        with self.assertRaisesRegex(ValueError, "never-published"):
            setup.prepare("ap7k3m9x", "token")

    @mock.patch("urllib.request.build_opener")
    def test_uploaded_logo_verification_does_not_forward_token(self, opener):
        data = b"\x89PNG\r\n\x1a\n" + b"example logo"
        opener.return_value.open.return_value.__enter__.return_value = io.BytesIO(data)
        asset = {"url": "https://listingfile.ingestion.marketplace.microsoft.com/example?sig=private"}
        setup.verify_uploaded_logo(asset, hashlib.sha256(data).hexdigest())
        request = opener.return_value.open.call_args.args[0]
        self.assertIsNone(request.get_header("Authorization"))
        asset["url"] = "https://example.com/redirected?sig=private"
        with self.assertRaises(ValueError) as caught:
            setup.verify_uploaded_logo(asset, hashlib.sha256(data).hexdigest())
        self.assertNotIn("private", str(caught.exception))

    @mock.patch("urllib.request.build_opener")
    def test_logo_source_url_carries_the_content_hash(self, opener):
        data = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8 + struct.pack(">II", 216, 216) + b"logo"
        opener.return_value.open.return_value.__enter__.return_value = io.BytesIO(data)
        metadata = setup.fetch_logo()
        expected = hashlib.sha256(data).hexdigest()
        self.assertEqual(metadata["logoSource"], setup.LOGO_URL)
        self.assertEqual(metadata["logoSourceSha256"], expected)
        self.assertEqual(metadata["logoSourceUrl"], setup.LOGO_URL + "?sha256=" + expected)
        setup.validate_asset_url(metadata["logoSourceUrl"])
        with self.assertRaisesRegex(ValueError, "without credentials"):
            azure_draft.validate_url(metadata["logoSourceUrl"])

    @mock.patch("urllib.request.build_opener")
    def test_rendered_medium_and_small_logos_are_verified_by_their_slot_size(self, opener):
        def png(width, height, payload=b""):
            return b"\x89PNG\r\n\x1a\n" + b"\x00" * 8 + struct.pack(">II", width, height) + payload

        source = png(216, 216, b"source")
        source_hash = hashlib.sha256(source).hexdigest()
        cases = (
            ("azureLogoLarge", source, True),
            ("azureLogoMedium", png(90, 90, b"rendered"), True),
            ("azureLogoSmall", png(48, 48, b"rendered"), True),
            ("azureLogoMedium", source, True),
            ("azureLogoSmall", source, True),
            ("azureLogoMedium", png(91, 91, b"rendered"), False),
            ("azureLogoSmall", png(90, 90, b"rendered"), False),
            ("azureLogoMedium", png(90, 120, b"rendered"), False),
            ("azureLogoLarge", png(216, 216, b"different"), False),
            ("azureLogoLarge", png(200, 200, b"different"), False),
        )
        for logo_type, data, valid in cases:
            with self.subTest(logo_type=logo_type, size=struct.unpack(">II", data[16:24])):
                opener.return_value.open.return_value.__enter__.return_value = io.BytesIO(data)
                asset = {"url": "https://listingfile.ingestion.marketplace.microsoft.com/logo?sig=private",
                         "type": logo_type}
                if valid:
                    setup.verify_uploaded_logo(asset, source_hash)
                else:
                    with self.assertRaises(ValueError) as caught:
                        setup.verify_uploaded_logo(asset, source_hash)
                    self.assertNotIn("private", str(caught.exception))

    @mock.patch.object(setup.azure, "_request_json")
    @mock.patch.object(setup, "get_tree")
    def test_readback_checks_hashes_without_exposing_private_values(self, get_tree, request):
        request.return_value = {"jobStatus": "completed", "jobResult": "succeeded"}
        saved = copy.deepcopy(self.payload["resources"])
        saved[3]["id"] = "plan/" + PRODUCT.split("/", 1)[1] + "/44444444-4444-4444-4444-444444444444"
        saved[4]["plan"] = saved[3]["id"]
        get_tree.return_value = {"root": PRODUCT, "target": {"targetType": "draft"}, "resources": saved}
        for row in saved[5:8]:
            row["friendlyName"] = row["fileName"]
        result = setup.verify(JOB, PRODUCT, setup.verification_expectations(self.payload), "token")
        self.assertTrue(result["setupVerified"])
        self.assertEqual(result["logosVerified"], 3)
        saved[1]["supportContact"]["email"] = "changed@example.com"
        with self.assertRaises(ValueError) as caught:
            setup.verify(JOB, PRODUCT, setup.verification_expectations(self.payload), "token")
        self.assertNotIn("changed@example.com", str(caught.exception))

    @mock.patch.object(commands.azure_market, "_access_token", return_value="secret-token")
    @mock.patch.object(setup, "prepare")
    @mock.patch.object(setup, "post", return_value={"jobId": JOB, "jobStatus": "running", "jobResult": "pending"})
    def test_cli_stores_only_sanitized_receipt(self, post, prepare, token):
        prepare.return_value = (self.payload, {"platform": "azure-vmlab", "offerId": "ap7k3m9x", "productId": PRODUCT})
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)), \
             mock.patch.object(commands.catalog_data, "load_catalog", return_value=({}, {"activepieces": {"id": "activepieces"}})), \
             mock.patch.object(commands.catalog_data, "load_versions", return_value={"activepieces": ["0.92.3"]}):
            args = ["offer", "azure-draft", "complete", "--app", "activepieces", "--offer-id", "ap7k3m9x"]
            runner = CliRunner()
            result = runner.invoke(cli, args)
            self.assertEqual(result.exit_code, 0, result.output)
            post.assert_not_called()
            result = runner.invoke(cli, args + ["--submit"])
            self.assertEqual(result.exit_code, 0, result.output)
            receipt = Path(tmp) / "data/.work/azure-vmlab/ap7k3m9x-setup-receipt.json"
            for value in (SUBSCRIPTION, CONTACT["email"], CONTACT["phone"], "secret-token"):
                self.assertNotIn(value, receipt.read_text())
                self.assertNotIn(value, result.output)
            result = runner.invoke(cli, args + ["--submit"])
            self.assertNotEqual(result.exit_code, 0)
            self.assertEqual(post.call_count, 1)

    def test_generic_setup_uses_local_vendor_metadata_without_reference_reads(self):
        from cli import azure_offer_update as updates
        tree = target_tree()
        tree["resources"].append({"$schema": azure_draft.schema("product"), "id": PRODUCT,
                                  "identity": {"externalId": "test1234"}, "type": "azureVirtualMachine", "alias": "Neo4j with Websoft9"})
        item = {"id": "neo4j", "trademark": "Neo4j", "overview": "Graph database", "summary": "Graph database"}
        with mock.patch.object(updates, "target", return_value=(tree, "draft", "test1234", {})), \
             mock.patch.object(updates, "template_config", return_value=(self.contacts, self.audience, None)), \
             mock.patch.object(setup, "reference_details") as references, \
             mock.patch.object(setup, "fetch_logo", return_value={}):
            payload, metadata = setup.prepare("test1234", "token", item=item, values=["5.26"])
            references.assert_not_called()
            self.assertEqual(metadata["app"], "neo4j")
            self.assertIn("Neo4j", setup.resource(payload, "plan-listing")["name"])
            self.assertTrue(setup.resource(payload, "commercial-marketplace-setup")["sellThroughMicrosoft"])

    def test_initial_setup_creates_exactly_one_stable_slot_per_selected_version(self):
        from cli import azure_offer_update as updates
        item = {"id": "neo4j", "trademark": "Neo4j", "overview": "Graph database", "summary": "Graph database"}
        tree = target_tree()
        tree["resources"].append({"$schema": azure_draft.schema("product"), "id": PRODUCT,
                                  "identity": {"externalId": "test1234"}, "type": "azureVirtualMachine", "alias": "Neo4j with Websoft9"})
        for versions in (["5.26"], ["5.26", "4.4"], ["5.26", "4.4", "3.5"]):
            with self.subTest(versions=versions), \
                 mock.patch.object(updates, "target", return_value=(tree, "draft", "test1234", {})), \
                 mock.patch.object(updates, "template_config", return_value=(self.contacts, self.audience, None)), \
                 mock.patch.object(setup, "fetch_logo", return_value={}):
                payload, metadata = setup.prepare("test1234", "token", item=item, values=versions)
                expected_ids = ["standard", "release-2", "release-3"][:len(versions)]
                self.assertEqual(metadata["planIds"], expected_ids)
                self.assertEqual(len(payload["resources"]), 9 + len(versions) * 2)
                setup.validate(payload, PRODUCT)
                self.assertEqual([row["identity"]["externalId"] for row in payload["resources"]
                                  if row["$schema"] == azure_draft.schema("plan")], expected_ids)
                self.assertFalse(any(row["$schema"] == azure_draft.schema("submission") for row in payload["resources"]))
                saved = copy.deepcopy(payload["resources"])
                refs = {}
                for index, row in enumerate(saved):
                    if row["$schema"] == azure_draft.schema("plan"):
                        row["id"] = f"plan/{PRODUCT.split('/')[1]}/{index}"
                        refs[row["resourceName"]] = row["id"]
                for row in saved:
                    if isinstance(row.get("plan"), dict):
                        row["plan"] = refs[row["plan"]["resourceName"]]
                with mock.patch.object(setup.azure, "_request_json", return_value={"jobStatus": "completed", "jobResult": "succeeded"}), \
                     mock.patch.object(setup, "get_tree", return_value={"resources": list(reversed(saved))}):
                    checked = setup.verify(JOB, PRODUCT, setup.verification_expectations(payload), "token")
                    self.assertTrue(checked["setupVerified"])



if __name__ == "__main__":
    unittest.main()
