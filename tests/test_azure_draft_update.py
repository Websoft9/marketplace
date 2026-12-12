from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from click.testing import CliRunner

from cli import azure_draft as draft, azure_draft_update as service, azure_draft_setup as setup
from cli.cli import cli
from cli.commands import azure_draft as commands
from cli.offer import digest
from tests.test_azure_draft import ITEM
from tests.test_azure_draft_plan import plan_tree, PLAN
from tests.test_azure_draft_setup import PRODUCT, JOB, CONTACT


def tree_fixture():
    tree = plan_tree()
    tree["resources"].append({"$schema": draft.schema("product"), "id": PRODUCT,
                              "identity": {"externalId": "test1234"}, "type": "azureVirtualMachine",
                              "alias": "Activepieces with Websoft9"})
    return tree


def apply_payload(tree, payload):
    result = copy.deepcopy(tree)
    refs = {}
    for i, row in enumerate(payload["resources"]):
        if service.kind(row) == "plan" and "resourceName" in row:
            refs[row["resourceName"]] = f"plan/{PRODUCT.split('/')[1]}/00000000-0000-0000-0000-{i:012d}"
    for i, row in enumerate(payload["resources"]):
        saved = service.clean(row)
        if isinstance(saved.get("plan"), dict):
            saved["plan"] = refs[saved["plan"]["resourceName"]]
        if "id" not in saved:
            saved["id"] = (refs[row["resourceName"]] if service.kind(row) == "plan"
                           else f"{service.kind(row)}/{saved['plan'].split('/',1)[1]}")
        result["resources"] = [r for r in result["resources"] if r.get("id") != saved["id"]]
        result["resources"].append(saved)
    return result


class AzureDraftUpdateTests(unittest.TestCase):
    def setUp(self):
        policy = mock.patch.object(draft, "multi_version_enabled", return_value=True)
        policy.start()
        self.addCleanup(policy.stop)
        self.tree = tree_fixture()
        self.values = ["latest", "0.92.3", "0.91.0", "0.92.3"]
        self.payload, self.mapping = service.build(self.tree, ITEM, self.values, "test1234")

    def test_versions_exclude_latest_commercial_and_duplicates(self):
        self.assertEqual(service.explicit_versions(["latest", "Latest", "1.2.3", "1.2.4", "1.2.3", "1.2-ee"]),
                         ["1.2.3", "1.2.4"])
        for values in (["latest"], [], ["1.2-enterprise"]):
            self.assertEqual(service.explicit_versions(values), [])

    def test_release_tags_with_a_leading_v_are_accepted_and_normalized(self):
        self.assertEqual(service.explicit_versions(["v3.16.0", "v0.64-lts", "v2026.9.24", "latest"]),
                         ["3.16.0", "0.64", "2026.9.24"])
        self.assertEqual(service.explicit_versions(["v3.16.0", "3.16.0"]), ["3.16.0"])
        self.assertEqual(service.explicit_versions(["main"]), ["main"])
        self.assertEqual(service.explicit_versions(["stable-11248"]), ["stable-11248"])
        self.assertEqual(service.explicit_versions(["pg18-trixie"]), ["pg18"])

    def test_non_meaningful_suffixes_are_removed(self):
        self.assertEqual(
            service.explicit_versions([
                "4.4-management", "13.0-latest", "2.21.0-jupyter", "latest-jupyter",
                "9.0-cli-ls84", "19.5.1-ce.0", "26.9.0.129388-community",
                "21.3.0-xe", "12.2-0", "8.3-apache", "11.0-jdk21-temurin",
                "0.1.7-rc.2", "2.0-rc.1",
            ]),
            ["4.4", "13.0", "2.21.0", "9.0", "19.5.1", "26.9.0.129388",
             "21.3.0", "12.2", "8.3", "11.0-jdk21", "0.1.7", "2.0"])

    def test_meaningful_suffixes_stay_and_collisions_keep_source_tags(self):
        self.assertEqual(
            service.explicit_versions(["11.0-jdk21-temurin", "11.0-jdk17-temurin"]),
            ["11.0-jdk21", "11.0-jdk17"])
        self.assertEqual(service.explicit_versions(["2026-05-20.143"]), ["2026-05-20"])
        self.assertEqual(service.explicit_versions(["8.3-apache", "8.3-fpm"]),
                         ["8.3-apache", "8.3-fpm"])

    def test_each_display_version_gets_a_plan_for_a_multiversion_app(self):
        result = service.render_plans({**ITEM, "hasEnterprise": True}, ["0.92.3", "0.91.0", "latest"])
        self.assertEqual(len(result), 2)
        self.assertIn("Activepieces 0.92 Community Edition", result[0]["name"])
        self.assertIn("Activepieces 0.91 Community Edition", result[1]["name"])
        self.assertNotIn("0.92.3", result[0]["name"])
        self.assertNotIn("0.92.3", result[0]["description"])
        self.assertNotEqual(result[0]["id"], result[1]["id"])
        for plan in result:
            self.assertIn("Ubuntu 26.04 LTS", plan["name"])
            self.assertLessEqual(len(plan["summary"]), 150)
            self.assertNotIn("latest", plan["name"])
            self.assertNotIn("for selection", plan["description"])
            self.assertNotIn("{", plan["description"])

    def test_plan_names_keep_catalog_trademark_when_offer_title_uses_branding(self):
        item = {**ITEM, "id": "mongodb", "trademark": "MongoDB", "hasenterprise": True}
        listing = draft.build(item, "test1234", version_options=["8.0.1"])["resources"][1]
        self.assertTrue(listing["title"].startswith("Document DB on Azure"))
        result = service.render_plans(item, ["8.0.1"])
        self.assertEqual(len(result), 1)
        self.assertIn("MongoDB 8.0 Community Server", result[0]["name"])
        for field in ("name", "summary", "description"):
            self.assertNotIn("Document DB", result[0][field])

    def test_single_version_policy_returns_only_the_primary_release(self):
        with mock.patch.object(draft, "multi_version_enabled", return_value=False):
            self.assertEqual(service.plan_versions(ITEM, ["0.93.0", "0.92.3"]), ["0.93.0"])
            self.assertEqual(len(service.render_plans(ITEM, service.plan_versions(ITEM, ["0.93.0", "0.92.3"]))), 1)

    def test_multiple_existing_plans_require_the_multiversion_flag(self):
        with mock.patch.object(draft, "multi_version_enabled", return_value=False):
            with self.assertRaisesRegex(ValueError, "manages more than one version plan"):
                service.require_plan_policy(ITEM, {"surplusPlans": ["release-2"]}, "test1234")
        with mock.patch.object(draft, "multi_version_enabled", return_value=True):
            service.require_plan_policy(ITEM, {"surplusPlans": ["release-2"]}, "test1234")
        with mock.patch.object(draft, "multi_version_enabled", return_value=False):
            service.require_plan_policy(
                ITEM, {"surplusPlans": ["activepieces-ubuntu", "activepieces-debian"]}, "test1234"
            )

    def test_multiversion_plans_must_not_combine_with_os_variants(self):
        tree = {"resources": [
            {"$schema": draft.schema("plan"), "id": "plan/a", "identity": {"externalId": "standard"}},
            {"$schema": draft.schema("plan-listing"), "plan": "plan/a",
             "name": "Kafka 4.4 on Ubuntu 26.04 LTS"},
            {"$schema": draft.schema("plan"), "id": "plan/b", "identity": {"externalId": "release-2"}},
            {"$schema": draft.schema("plan-listing"), "plan": "plan/b",
             "name": "Kafka 4.3 on CentOS 9"},
        ]}
        plans = [row for row in tree["resources"] if service.kind(row) == "plan"]
        with mock.patch.object(draft, "multi_version_enabled", return_value=True):
            with self.assertRaisesRegex(ValueError, "must use one OS"):
                service.require_plan_os_axis(ITEM, [tree], plans, "ubuntu")
            tree["resources"][3]["name"] = "Kafka 4.3 on Ubuntu 26.04 LTS"
            service.require_plan_os_axis(ITEM, [tree], plans, "ubuntu")
        with mock.patch.object(draft, "multi_version_enabled", return_value=False):
            tree["resources"][3]["name"] = "Kafka 4.3 on CentOS 9"
            service.require_plan_os_axis(ITEM, [tree], plans, "ubuntu")

    def test_patch_versions_sharing_one_display_version_are_disambiguated(self):
        result = service.render_plans({**ITEM, "hasEnterprise": True}, ["0.92.3", "0.92.4"])
        self.assertEqual(len(result), 2)
        self.assertIn("0.92.3", result[0]["name"])
        self.assertIn("0.92.4", result[1]["name"])
        self.assertNotEqual(result[0]["id"], result[1]["id"])
        result = service.render_plans({**ITEM, "hasEnterprise": True}, ["2.12.0", "2.12.1"])
        self.assertIn("2.12.0", result[0]["name"])
        self.assertIn("2.12.1", result[1]["name"])

    def test_no_explicit_version_produces_no_plans(self):
        self.assertEqual(service.render_plans({**ITEM, "hasEnterprise": True}, ["latest"]), [])
        payload, mapping = service.build(self.tree, ITEM, ["latest"], "test1234")
        self.assertEqual(mapping, [])
        self.assertFalse(any(service.kind(row) in {"plan", "plan-listing"} for row in payload["resources"]))

    def test_plan_summary_keeps_display_version_even_in_fallback(self):
        result = service.render_plans({**ITEM, "hasEnterprise": True}, ["0.92.3"])[0]
        self.assertIn("Activepieces 0.92 Community Edition", result["summary"])
        self.assertLessEqual(len(result["summary"]), 150)
        long_name = {**ITEM, "hasEnterprise": True, "trademark": "WordPress with Cache"}
        result = service.render_plans(long_name, ["6.8.2"])[0]
        self.assertIn("WordPress with Cache 6.8 Community Edition", result["summary"])
        self.assertLessEqual(len(result["summary"]), 150)

    def test_plan_ids_are_stable_slots_not_version_or_hash_based(self):
        first = service.render_plans(ITEM, ["1.2.3", "1.1.0", "1.0.0"])
        second = service.render_plans(ITEM, ["2.3.4", "2.2.0", "2.1.0"])
        self.assertEqual([row["id"] for row in first], ["standard", "release-2", "release-3"])
        self.assertEqual([row["id"] for row in first], [row["id"] for row in second])

    def test_os_release_is_rendered_in_the_plan_name_only(self):
        template = json.loads(draft.TEMPLATE.read_text())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "template.json"
            for release in ("26.04", "24.04"):
                template["os"]["version"] = release
                path.write_text(json.dumps(template))
                rendered = service.render_plans(ITEM, ["0.92.3"], template_path=path)[0]
                display = f"Ubuntu {release} LTS"
                self.assertIn(display, rendered["name"])
                self.assertNotIn(display, rendered["description"])
                self.assertNotIn("{os.", rendered["name"] + rendered["description"])
            template["planConfiguration"]["operatingSystem"]["type"] = "debian"
            template["os"] = {"version": "13", "suffix": ""}
            path.write_text(json.dumps(template))
            rendered = service.render_plans(ITEM, ["0.92.3"], template_path=path)[0]
            self.assertIn("Debian 13", rendered["name"])
            self.assertNotIn("Ubuntu", rendered["name"])

    def test_plan_descriptions_render_bundled_components_and_differ_by_version(self):
        item = {**ITEM, "BundledComponents": ["PostgreSQL", "Nginx", "Docker"]}
        result = service.render_plans(item, ["1.2.3", "1.1.0"])
        self.assertIn("Activepieces 1.2, PostgreSQL, Nginx and Docker Compose", result[0]["description"])
        self.assertNotIn("Nginx, Nginx", result[0]["description"])
        self.assertNotEqual(result[0]["description"], result[1]["description"])

    def test_duplicate_plan_copy_is_rejected(self):
        template = json.loads(draft.TEMPLATE.read_text())
        template["draftSetup"]["plan"]["description"] = "One fixed description."
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "template.json"
            path.write_text(json.dumps(template))
            with self.assertRaisesRegex(ValueError, "distinct description"):
                service.render_plans(ITEM, ["1.2.3", "1.1.0"], template_path=path)

    def test_os_release_cannot_be_guessed_from_version_examples(self):
        template = json.loads(draft.TEMPLATE.read_text())
        for source in (None, {"version": "latest", "suffix": "LTS"}, {"suffix": "LTS"}):
            template["os"] = source
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, "template.os"):
                draft.os_values(template)
        template["os"] = {"version": "26.04", "suffix": "LTS"}
        template["planConfiguration"]["operatingSystem"]["type"] = "unknown"
        with self.assertRaisesRegex(ValueError, "OS catalog"):
            draft.os_values(template)

    def test_reuses_standard_and_preserves_prices_contacts_and_input(self):
        original = copy.deepcopy(self.tree)
        self.assertEqual(self.mapping[0]["id"], "standard")
        self.assertFalse(self.mapping[0]["created"])
        self.assertEqual(len(self.mapping), 1)
        self.assertEqual(self.payload["resources"][0]["supportContact"], CONTACT)
        original_price = setup.resource(self.tree, "price-and-availability-plan", plan=PLAN)
        self.assertFalse(any(service.kind(row) in {"price-and-availability-plan", "virtual-machine-plan-technical-configuration"}
                             for row in self.payload["resources"]))
        self.assertEqual(setup.resource(self.tree, "price-and-availability-plan", plan=PLAN), original_price)
        self.assertEqual(self.tree, original)
        self.assertFalse(any(service.kind(row) in {"submission", "reseller", "listing-asset"} for row in self.payload["resources"]))

    def test_repeat_does_not_create_duplicate_plans(self):
        saved = apply_payload(self.tree, self.payload)
        payload, mapping = service.build(saved, ITEM, self.values, "test1234")
        self.assertEqual([p["id"] for p in mapping], [p["id"] for p in self.mapping])
        self.assertTrue(all(not p["created"] for p in mapping))
        self.assertFalse(any("resourceName" in r for r in payload["resources"]))

    def test_standard_tracks_first_selected_release_without_name_matching_or_creation(self):
        saved = apply_payload(self.tree, self.payload)
        _, mapping = service.build(saved, ITEM, ["0.93.0", "0.92.3", "0.91.0"], "test1234")
        self.assertFalse(mapping[0]["created"])
        self.assertEqual(mapping[0]["id"], "standard")
        self.assertEqual(mapping[0]["version"], "0.93.0")
        self.assertEqual(len(mapping), 1)

    def test_unrelated_plans_are_preserved(self):
        self.tree["resources"].append({"$schema": draft.schema("plan"), "id": PLAN + "other", "product": PRODUCT,
                                       "identity": {"externalId": "custom"}, "alias": "Custom"})
        payload, _ = service.build(self.tree, ITEM, self.values, "test1234")
        self.assertFalse(any(r.get("id") == PLAN + "other" for r in payload["resources"]))
        checks = service.expectations(payload, self.tree)
        self.assertTrue(any(c["selector"].get("id") == PLAN + "other" for c in checks))

    def test_update_never_creates_overviews_without_a_baseline(self):
        self.tree["resources"] = [r for r in self.tree["resources"] if service.kind(r) not in {
            "plan", "plan-listing", "price-and-availability-plan", "virtual-machine-plan-technical-configuration"}]
        payload, mapping = service.build(self.tree, ITEM, ["0.92.3"], "test1234")
        self.assertEqual(mapping, [])
        self.assertEqual(len(payload["resources"]), 1)

    def test_closed_scope_rejects_injected_changes(self):
        for field, value in (("lifecycleState", "deleted"), ("extra", True)):
            payload = copy.deepcopy(self.payload)
            payload["resources"][1][field] = value
            with self.assertRaisesRegex(ValueError, "unauthorized"):
                service.validate(payload, self.tree, ITEM, self.values, "test1234")
        payload = copy.deepcopy(self.payload)
        payload["resources"].append({"$schema": draft.schema("submission"), "product": PRODUCT})
        with self.assertRaisesRegex(ValueError, "unauthorized"):
            service.validate(payload, self.tree, ITEM, self.values, "test1234")

    def test_rejects_foreign_or_published_targets_and_preserves_uploaded_images(self):
        with self.assertRaisesRegex(ValueError, "identity"):
            service.build(self.tree, ITEM, self.values, "other123")
        self.tree["resources"].append({"$schema": draft.schema("submission"), "target": {"targetType": "live"}})
        with self.assertRaisesRegex(ValueError, "never-published"):
            service.build(self.tree, ITEM, self.values, "test1234")
        self.tree["resources"].pop()
        setup.resource(self.tree, "virtual-machine-plan-technical-configuration", plan=PLAN)["vmImageVersions"] = [{"versionNumber": "1.0.0"}]
        payload, _ = service.build(self.tree, ITEM, self.values, "test1234")
        self.assertFalse(any(service.kind(row) == "virtual-machine-plan-technical-configuration" for row in payload["resources"]))

    def test_hash_only_receipt_and_multiplan_readback(self):
        checks = service.expectations(self.payload, self.tree)
        for value in CONTACT.values():
            self.assertNotIn(value, json.dumps(checks))
        receipt = {"offerId": "test1234", "productId": PRODUCT, "jobId": JOB, "verificationExpectations": checks}
        saved = apply_payload(self.tree, self.payload)
        with mock.patch.object(service.plans, "read_status", return_value={"jobStatus": "completed", "jobResult": "failed"}), \
             mock.patch.object(setup, "get_tree", return_value=saved):
            result = service.verify(receipt, "secret-token")
            self.assertTrue(result["resourceFieldsVerified"])
            self.assertFalse(result["jobValidationPassed"])
            setup.resource(saved, "plan-listing", plan=PLAN)["name"] = "Wrong version"
            with self.assertRaisesRegex(ValueError, "read-back mismatch"):
                service.verify(receipt, "secret-token")

    def test_stale_snapshot_blocks_post(self):
        fresh = copy.deepcopy(self.tree)
        fresh["resources"][0]["title"] = "Changed remotely"
        with mock.patch.object(service.plans, "get_target", return_value=fresh), \
             mock.patch.object(draft, "_post_validated") as post:
            with self.assertRaisesRegex(ValueError, "changed since"):
                service.post(self.payload, self.tree, ITEM, self.values, "test1234", "secret-token")
            post.assert_not_called()

    def test_prepared_context_reuses_discovery_but_refreshes_draft(self):
        context = service.UpdateContext()
        with mock.patch.object(service.plans, "get_target", return_value=self.tree) as discovery, \
             mock.patch.object(service.plans, "refresh_target", return_value=self.tree) as refresh, \
             mock.patch.object(setup, "validate_current_schemas") as schemas, \
             mock.patch.object(draft, "_post_validated", return_value={"jobId": JOB}) as post:
            tree, payload, _ = service.prepare("test1234", ITEM, self.values, "token", context=context)
            service.post(payload, tree, ITEM, self.values, "test1234", "token", context=context)
            self.assertEqual(discovery.call_count, 1)
            refresh.assert_called_once_with("test1234", PRODUCT, "token", 60, expected_trademark="Activepieces")
            self.assertIs(schemas.call_args.kwargs["documents"], context.schemas)
            post.assert_called_once()

    def test_prepared_context_does_not_bypass_snapshot_guard(self):
        context = service.UpdateContext(verified_identity=("test1234", PRODUCT, "Activepieces"))
        changed = copy.deepcopy(self.tree)
        changed["resources"][0]["title"] = "Changed remotely"
        with mock.patch.object(service.plans, "refresh_target", return_value=changed), \
             mock.patch.object(service.plans, "get_target") as discovery, \
             mock.patch.object(draft, "_post_validated") as post:
            with self.assertRaisesRegex(service.PreflightError, "changed since"):
                service.post(self.payload, self.tree, ITEM, self.values, "test1234", "token", context=context)
            discovery.assert_not_called()
            post.assert_not_called()

    def test_unverified_or_mismatched_context_requires_full_discovery(self):
        contexts = [None, service.UpdateContext(),
                    service.UpdateContext(verified_identity=("other123", PRODUCT, "Activepieces"))]
        for context in contexts:
            with self.subTest(context=context), \
                 mock.patch.object(service.plans, "get_target", return_value=self.tree) as discovery, \
                 mock.patch.object(service.plans, "refresh_target") as refresh, \
                 mock.patch.object(setup, "validate_current_schemas"), \
                 mock.patch.object(draft, "_post_validated"):
                service.post(self.payload, self.tree, ITEM, self.values, "test1234", "token", context=context)
                discovery.assert_called_once()
                refresh.assert_not_called()

    def test_refresh_rechecks_identity_transaction_and_publication_without_inventory(self):
        tree = copy.deepcopy(self.tree)
        tree["resources"].append({"$schema": draft.schema("commercial-marketplace-setup"),
                                  "product": PRODUCT, "sellThroughMicrosoft": True})
        with mock.patch.object(setup, "get_tree", return_value=tree) as read, \
             mock.patch.object(service.plans.azure, "_pages", return_value=[]) as submissions, \
             mock.patch.object(service.plans.azure, "_seller_products") as inventory, \
             mock.patch.object(service.plans.azure, "_public_codes") as public:
            self.assertEqual(service.plans.refresh_target("test1234", PRODUCT, "token"), tree)
            read.assert_called_once_with(PRODUCT, "token", 60)
            inventory.assert_not_called()
            public.assert_not_called()
            submissions.return_value = [{"target": {"targetType": "live"}}]
            with self.assertRaisesRegex(ValueError, "never-published"):
                service.plans.refresh_target("test1234", PRODUCT, "token")
            submissions.return_value = []
            setup.resource(tree, "commercial-marketplace-setup")["sellThroughMicrosoft"] = False
            with self.assertRaisesRegex(ValueError, "transactions"):
                service.plans.refresh_target("test1234", PRODUCT, "token")
            setup.resource(tree, "product")["identity"] = {"externalId": "other123"}
            with self.assertRaisesRegex(ValueError, "requested application's"):
                service.plans.refresh_target("test1234", PRODUCT, "token")

    def test_schema_cache_downloads_once_but_validates_each_payload(self):
        configure_uri = draft.schema("configure")
        plan_uri = draft.schema("plan")
        payload = {"$schema": configure_uri, "resources": [{"$schema": plan_uri, "alias": "Valid"}]}
        docs = {
            configure_uri: {"$id": configure_uri, "$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object"},
            plan_uri: {"$id": plan_uri, "$schema": "https://json-schema.org/draft/2020-12/schema",
                       "type": "object", "properties": {"alias": {"type": "string"}}},
        }
        cache = {}
        with mock.patch.object(setup.azure, "_request_json", side_effect=lambda uri, **kwargs: docs[uri]) as request:
            setup.validate_current_schemas(payload, documents=cache)
            setup.validate_current_schemas(payload, documents=cache)
            self.assertEqual(request.call_count, 2)
            payload["resources"][0]["alias"] = 123
            with self.assertRaisesRegex(ValueError, "schema validation failed"):
                setup.validate_current_schemas(payload, documents=cache)
            self.assertEqual(request.call_count, 2)
            # A fresh operation must fetch fresh schema documents.
            payload["resources"][0]["alias"] = "Valid"
            setup.validate_current_schemas(payload, documents={})
            self.assertEqual(request.call_count, 4)

    def test_schema_cache_downloads_new_schema_and_checks_cached_identity(self):
        configure_uri = draft.schema("configure")
        plan_uri = draft.schema("plan")
        cache = {configure_uri: {"$id": configure_uri, "$schema": "https://json-schema.org/draft/2020-12/schema"}}
        payload = {"$schema": configure_uri, "resources": [{"$schema": plan_uri}]}
        with mock.patch.object(setup.azure, "_request_json", return_value={
            "$id": plan_uri, "$schema": "https://json-schema.org/draft/2020-12/schema"}) as request:
            setup.validate_current_schemas(payload, documents=cache)
            request.assert_called_once_with(plan_uri, timeout=60, context="Read public setup schema")
            cache[configure_uri]["$id"] = "https://example.com/wrong"
            with self.assertRaisesRegex(ValueError, "identity mismatch"):
                setup.validate_current_schemas(payload, documents=cache)

    def test_rotating_asset_signatures_do_not_change_resource_identity(self):
        old = copy.deepcopy(self.tree)
        old["resources"].append({"$schema": draft.schema("listing-asset"), "id": "listing-asset/example",
                                  "product": PRODUCT, "url": "https://example.com/logo.png?sig=secret-one"})
        fresh = copy.deepcopy(old)
        fresh["resources"][-1]["url"] = "https://example.com/logo.png?sig=secret-two"
        self.assertEqual(service.snapshot(old), service.snapshot(fresh))
        checks = service.expectations(self.payload, old)
        self.assertNotIn("secret-one", json.dumps(checks))
        saved = apply_payload(fresh, self.payload)
        receipt = {"offerId": "test1234", "productId": PRODUCT, "jobId": JOB, "verificationExpectations": checks}
        with mock.patch.object(service.plans, "read_status", return_value={"jobStatus": "completed", "jobResult": "succeeded"}), \
             mock.patch.object(setup, "get_tree", return_value=saved):
            self.assertTrue(service.verify(receipt, "token")["resourceFieldsVerified"])
        fresh["resources"][-1]["url"] = "https://example.com/other-logo.png?sig=secret-two"
        self.assertNotEqual(service.snapshot(old), service.snapshot(fresh))

    def test_pending_update_blocks_repeat(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)):
            directory = Path(tmp) / "data/.work/azure-vmlab"
            directory.mkdir(parents=True)
            (directory / ("test1234-update-" + "a" * 32 + ".json")).write_text(json.dumps({"requestState": "accepted"}))
            result = CliRunner().invoke(cli, ["offer", "azure-draft", "update", "--app", "activepieces", "--offer-id", "test1234"])
            self.assertNotEqual(result.exit_code, 0)
            self.assertIn("unverified update", result.output)

    def test_cli_submit_persists_intent_before_one_post_and_no_private_payload(self):
        metadata = {"platform": "azure-vmlab", "offerId": "test1234", "app": "activepieces",
                    "productId": PRODUCT, "plans": self.mapping, "payloadHash": digest(self.payload)}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)), \
             mock.patch.object(commands.catalog_data, "load_catalog", return_value=({}, {"activepieces": ITEM})), \
             mock.patch.object(commands.catalog_data, "load_versions", return_value={"activepieces": self.values}), \
             mock.patch.object(commands.azure_market, "_access_token", return_value="secret-token"), \
             mock.patch.object(service, "prepare", return_value=(self.tree, self.payload, metadata)), \
             mock.patch.object(setup, "validate_current_schemas"), \
             mock.patch.object(service, "post") as post:
            def submit(*args, **kwargs):
                receipts = list((Path(tmp) / "data/.work/azure-vmlab").glob("test1234-update-*.json"))
                self.assertEqual(len(receipts), 1)
                pending = json.loads(receipts[0].read_text())
                self.assertEqual(pending["requestState"], "prepared-outcome-unknown")
                return {"jobId": JOB, "jobStatus": "running", "jobResult": "pending"}
            post.side_effect = submit
            args = ["offer", "azure-draft", "update", "--app", "activepieces", "--offer-id", "test1234", "--submit"]
            result = CliRunner().invoke(cli, args)
            self.assertEqual(result.exit_code, 0, result.output)
            context = service.prepare.call_args.kwargs["context"]
            self.assertIs(post.call_args.kwargs["context"], context)
            self.assertIs(setup.validate_current_schemas.call_args.kwargs["documents"], context.schemas)
            path = Path(json.loads(result.output)["receiptPath"])
            for value in (*CONTACT.values(), "secret-token"):
                self.assertNotIn(value, path.read_text())
            self.assertEqual(json.loads(path.read_text())["requestState"], "accepted")
            repeated = CliRunner().invoke(cli, args)
            self.assertNotEqual(repeated.exit_code, 0)
            self.assertEqual(post.call_count, 1)

    def test_pending_status_does_not_read_or_claim_verified_fields(self):
        with mock.patch.object(service.plans, "read_status", return_value={"jobStatus": "running", "jobResult": "pending"}), \
             mock.patch.object(setup, "get_tree") as read:
            result = service.verify({"jobId": JOB}, "secret-token")
            self.assertNotIn("resourceFieldsVerified", result)
            read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
