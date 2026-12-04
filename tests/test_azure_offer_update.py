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
from tests.test_azure_draft_plan import plan_tree, PLAN
from tests.test_azure_draft_setup import PRODUCT, CONTACT, SUBSCRIPTION, JOB


IDENTITIES = {"activepieces": ["Activepieces"], "wordpress": ["WordPress"]}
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
    ])
    return tree


class AzureOfferUpdateTests(unittest.TestCase):
    def setUp(self):
        self.tree = fixture()

    def build(self, state="draft", mode="Product information", tree=None, values=VERSIONS):
        return service.build(tree or self.tree, state, "test1234", ITEM, values, mode, CONTACTS, AUDIENCE, ["us", "gb"])

    def test_published_product_information_never_sends_any_plan_resource(self):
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

    def test_published_assets_refresh_same_full_offer_configuration(self):
        payload, _ = self.build("published", "Asset")
        information, _ = self.build("published", "Product information")
        self.assertEqual(payload, information)
        logos = [row for row in payload["resources"] if service.updates.kind(row) == "listing-asset"]
        self.assertEqual(len(logos), 3)
        self.assertTrue(all(row["url"] == setup.LOGO_URL for row in logos))

    def test_published_overwrites_offer_settings_without_mutating_identity_or_plans(self):
        product = setup.resource(self.tree, "product")
        product["lifecycleState"] = "generallyAvailable"
        prop = setup.resource(self.tree, "property")
        prop.update({"termsOfUseUrl": "https://example.com/old-terms", "termsOfUse": "Old terms",
                     "standardContractAmendment": "Old amendment", "customAmendments": [{"text": "Old"}]})
        availability = setup.resource(self.tree, "price-and-availability-offer")
        availability["previewAudiences"] = [{"type": "subscription", "id": JOB, "label": "Old"}, AUDIENCE]
        listing = setup.resource(self.tree, "listing")
        listing["supportContact"] = {**CONTACT, "email": "old@example.com"}
        # Published plan/image settings may be incompatible with the draft
        # template: neither mode may inspect, repair or submit those resources.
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

    def test_full_update_requires_reference_configuration_in_every_state_and_mode(self):
        for state in ("draft", "published"):
            for mode in service.MODES:
                for contacts, audience in ((None, AUDIENCE), (CONTACTS, None)):
                    with self.subTest(state=state, mode=mode, contacts=bool(contacts), audience=bool(audience)):
                        with self.assertRaisesRegex(ValueError, "reviewed contact and audience"):
                            service.build(self.tree, state, "test1234", ITEM, VERSIONS, mode, contacts, audience)

    def test_scope_blocks_all_published_plan_children_and_operational_resources(self):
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

    def test_surplus_existing_plans_are_also_rewritten_never_deleted(self):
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
        payload, _ = self.build(values=["0.93.0"])
        listings = [row for row in payload["resources"] if service.updates.kind(row) == "plan-listing"]
        self.assertEqual(len(listings), 2)
        self.assertTrue(all("0.93" in row["name"] for row in listings))
        self.assertFalse(any("0.93.0" in row["name"] for row in listings))
        self.assertFalse(any("lifecycleState" in row for row in payload["resources"]))

    def test_images_preserved_not_copied_to_new_plans_or_exposed(self):
        technical = setup.resource(self.tree, "virtual-machine-plan-technical-configuration")
        technical["skus"][0]["securityType"] = ["trusted"]
        technical["vmImageVersions"] = [{"versionNumber": "1.0.0", "source": "private-image-uri"}]
        payload, _ = self.build()
        existing = setup.resource(payload, "virtual-machine-plan-technical-configuration", plan=PLAN)
        self.assertEqual(existing["vmImageVersions"], technical["vmImageVersions"])
        new = [row for row in payload["resources"] if service.updates.kind(row) == "virtual-machine-plan-technical-configuration"
               and isinstance(row["plan"], dict)]
        self.assertEqual(new[0]["vmImageVersions"], [])
        self.assertNotIn("private-image-uri", json.dumps(service.changes(payload, self.tree)))

    def test_no_explicit_version_leaves_plans_untouched(self):
        payload, _ = self.build(values=["latest"])
        kinds = [service.updates.kind(row) for row in payload["resources"]]
        self.assertNotIn("plan", kinds)
        self.assertNotIn("plan-listing", kinds)
        self.assertNotIn("price-and-availability-plan", kinds)
        self.assertNotIn("virtual-machine-plan-technical-configuration", kinds)
        self.assertIn("listing", kinds)

    def test_new_draft_without_existing_plans_gets_complete_configuration(self):
        self.tree["resources"] = [row for row in self.tree["resources"] if "plan" not in row and service.updates.kind(row) != "plan"]
        payload, _ = self.build()
        self.assertEqual(setup.resource(payload, "plan", identity={"externalId": "standard"})["alias"],
                         service.updates.render_plans(ITEM, VERSIONS)[0]["name"])
        self.assertEqual(len([row for row in payload["resources"] if service.updates.kind(row) == "price-and-availability-plan"]), 2)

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
                self.assertIn("private values redacted", text)

    def test_publication_evidence_fails_closed_and_existing_ids_are_supported(self):
        self.assertEqual(service.publication_state([{"target": {"targetType": "draft"}}]), "draft")
        self.assertEqual(service.publication_state([{"target": {"targetType": "live"}, "status": "completed", "result": "succeeded"}]), "published")
        for rows in ([], [{"target": {}}], [{"target": {"targetType": "preview"}}],
                     [{"target": {"targetType": "live"}, "status": "running"}]):
            with self.assertRaises(ValueError):
                service.publication_state(rows)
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

    def prepared(self, state="published"):
        with mock.patch.object(service, "resolve", return_value=["test1234"]), \
             mock.patch.object(service, "target", return_value=(self.tree, state, "test1234", {})), \
             mock.patch.object(service, "reference_config", return_value=(CONTACTS, AUDIENCE, ["us"])), \
             mock.patch.object(setup, "validate_current_schemas"), mock.patch.object(setup, "fetch_logo", return_value={}):
             return service.prepare(ITEM, VERSIONS, IDENTITIES, "Product information", "token", "test1234")

    def test_prepare_published_fetches_reviewed_configuration_and_logo_in_both_modes(self):
        for mode in service.MODES:
            for with_plans in (True, False):
                tree = copy.deepcopy(self.tree)
                if not with_plans:
                    tree["resources"] = [row for row in tree["resources"]
                                         if service.updates.kind(row) not in service.PLAN_RESOURCES]
                with self.subTest(mode=mode, with_plans=with_plans), \
                     mock.patch.object(service, "resolve", return_value=["test1234"]), \
                     mock.patch.object(service, "target", return_value=(tree, "published", "test1234", {})), \
                     mock.patch.object(service, "reference_config", return_value=(CONTACTS, AUDIENCE, None)) as references, \
                     mock.patch.object(setup, "validate_current_schemas") as schemas, \
                     mock.patch.object(setup, "fetch_logo", return_value={"logoSourceSha256": "reviewed-logo"}) as logo:
                    plan, payloads = service.prepare(ITEM, VERSIONS, IDENTITIES, mode, "token", "test1234")
                    references.assert_called_once_with({}, "token", 60, need_markets=False)
                    logo.assert_called_once_with(60)
                    schemas.assert_called_once_with(payloads[0], 60, documents={})
                    self.assertEqual(plan["targets"][0]["logoSourceSha256"], "reviewed-logo")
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
                intent = json.loads(output.read_text())
                self.assertEqual(intent["targets"][0]["requestState"], "prepared-outcome-unknown")
                self.assertEqual({service.updates.kind(row) for row in payload["resources"]}, service.OFFER_RESOURCES)
                return {"jobId": JOB, "jobStatus": "running", "jobResult": "pending"}
            post.side_effect = submit
            result = CliRunner().invoke(cli, args)
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(json.loads(output.read_text())["status"], "SUBMITTED")
            self.assertNotIn("secret-token", output.read_text())
            self.assertNotIn(CONTACT["email"], output.read_text())
            # A different output path must not bypass the plan's submission ledger.
            args[-1] = str(Path(tmp) / "another.json")
            result = CliRunner().invoke(cli, args)
            self.assertNotEqual(result.exit_code, 0)
            self.assertIn("submission intent", result.output)
            post.assert_called_once()

    def test_cli_stale_plan_never_posts(self):
        plan, payloads = self.prepared()
        fresh = copy.deepcopy(plan)
        fresh["targets"][0]["snapshotHash"] = "changed"
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)), \
             mock.patch.object(commands, "sources", return_value=(ITEM, VERSIONS, IDENTITIES)), \
             mock.patch.object(service.azure, "_access_token", return_value="secret-token"), \
             mock.patch.object(service, "prepare", return_value=(fresh, payloads)), \
             mock.patch.object(draft, "_post_validated") as post:
            path = Path(tmp) / "plan.json"
            path.write_text(json.dumps(plan))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "apply", "--app", "activepieces", "--catalog", "unused",
                                             "--plan", str(path), "--approve-plan-hash", plan["planHash"],
                                             "--output", str(Path(tmp) / "receipt.json")])
            self.assertNotEqual(result.exit_code, 0)
            self.assertIn("changed since review", result.output)
            post.assert_not_called()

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

    def test_reference_csp_uses_vendor_metadata_even_when_references_differ(self):
        refs = [fixture() for _ in range(3)]
        for tree in refs:
            setup.resource(tree, "listing").update(copy.deepcopy(CONTACTS))
            setup.resource(tree, "price-and-availability-offer")["previewAudiences"] = [AUDIENCE]
        prefix = service.azure.supplier("azure-vmlab")[0] + "."
        seller = {prefix + name: {"id": PRODUCT} for name in setup.REFERENCES}
        with mock.patch.object(service.pricing, "contact_from_metadata", return_value=(CONTACT, CONTACTS["cloudSolutionProviderMarketingMaterials"])), \
             mock.patch.object(setup, "get_tree", side_effect=refs):
            contacts, audience, markets = service.reference_config(seller, "token", need_markets=True)
            self.assertEqual(contacts, CONTACTS)
            self.assertEqual(audience, AUDIENCE)
            self.assertEqual(markets, ["us", "gb"])
        setup.resource(refs[1], "listing")["cloudSolutionProviderContact"]["email"] = "different@example.com"
        setup.resource(refs[2], "listing")["cloudSolutionProviderMarketingMaterials"] = "https://example.com/different"
        with mock.patch.object(service.pricing, "contact_from_metadata", return_value=(CONTACT, CONTACTS["cloudSolutionProviderMarketingMaterials"])), \
             mock.patch.object(setup, "get_tree", side_effect=refs):
            contacts, _, _ = service.reference_config(seller, "token")
            self.assertEqual(contacts["cloudSolutionProviderContact"], CONTACT)
            self.assertEqual(contacts["cloudSolutionProviderMarketingMaterials"], CONTACTS["cloudSolutionProviderMarketingMaterials"])

    def test_missing_csp_metadata_stops_before_reference_requests(self):
        with mock.patch.object(service.pricing, "contact_from_metadata", side_effect=ValueError(
                "data/listing/vendor.json vendors[id=vmlab].azureConfiguration.cloudSolutionProviderContact: missing fields")), \
             mock.patch.object(setup, "get_tree") as get_tree:
            with self.assertRaisesRegex(ValueError, r"vendor.json.*azureConfiguration.cloudSolutionProviderContact"):
                service.reference_config({}, "token")
            get_tree.assert_not_called()

    def test_csp_metadata_is_bound_to_approval_source_hash(self):
        before = service.source_hash(ITEM, VERSIONS, "Product information", IDENTITIES)
        original = service.read_json
        def changed(path):
            document = original(path)
            if path == draft.DATA / "vendor.json":
                document["vendors"][1]["azureConfiguration"]["cloudSolutionProviderContact"]["name"] = "Changed"
            return document
        with mock.patch.object(service, "read_json", side_effect=changed):
            self.assertNotEqual(before, service.source_hash(ITEM, VERSIONS, "Product information", IDENTITIES))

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
                self.assertEqual(receipt["targets"][0]["jobId"], JOB)
                self.assertEqual(post.call_count, 1 if failure == "recheck" else 2)
                for secret in ("private backend error", "secret-token", CONTACT["email"]):
                    self.assertNotIn(secret, output.read_text() + result.output)


if __name__ == "__main__":
    unittest.main()
