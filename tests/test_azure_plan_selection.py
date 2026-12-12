from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from click.testing import CliRunner

from cli import azure_offer_update as service, azure_plan_selection as selection
from cli.cli import cli
from cli.commands import azure_update as commands
from tests.test_azure_offer_update import fixture, ITEM, CONTACTS, AUDIENCE, LEAD_CONNECTION, JOB, PRODUCT, PLAN, IDENTITIES


def tree_with_plans(*specifications):
    tree = fixture()
    base = [row for row in tree["resources"] if service.updates.kind(row) in service.PLAN_RESOURCES]
    tree["resources"] = [row for row in tree["resources"] if row not in base]
    product = service.setup.resource(tree, "product")
    evidence = {target: {"root": PRODUCT, "target": {"targetType": target}, "resources": [copy.deepcopy(product)]}
                for target in ("live", "preview")}
    for index, specification in enumerate(specifications, 1):
        spec = {"status": "live", "name": "Activepieces", "audience": "public", **specification}
        guid = f"{index:08d}-1111-1111-1111-{index:012d}"
        group = copy.deepcopy(base)
        for row in group:
            row["id"] = row["id"].replace(PLAN.split("/")[-1], guid)
            if "plan" in row:
                row["plan"] = row["plan"].replace(PLAN.split("/")[-1], guid)
            kind = service.updates.kind(row)
            if kind == "plan":
                row.update(identity={"externalId": spec["id"]}, alias=spec["name"])
                if spec.get("created"):
                    row["created"] = spec["created"]
                if spec.get("lifecycle"):
                    row["lifecycleState"] = spec["lifecycle"]
            elif kind == "plan-listing":
                row["name"] = spec["name"]
            elif kind == "price-and-availability-plan":
                row["audience"] = spec["audience"]
                row["visibility"] = spec.get("visibility", "visible")
            elif kind == "virtual-machine-plan-technical-configuration":
                row["skus"][0]["skuId"] = spec.get("sku", spec["id"])
        tree["resources"].extend(group)
        if spec["status"] in evidence:
            evidence[spec["status"]]["resources"].extend(copy.deepcopy(group))
    tree[selection.EVIDENCE_KEY] = evidence
    return tree


class AzurePlanSelectionTests(unittest.TestCase):
    def setUp(self):
        policy = mock.patch.object(service.draft, "multi_version_enabled", return_value=True)
        policy.start()
        self.addCleanup(policy.stop)

    def select(self, tree, versions=("19.0",), item=ITEM):
        return selection.select(tree, item, service.updates.render_plans(item, versions))

    def build(self, tree, versions=("19.0",)):
        report = {}
        payload, _ = service.build(tree, "published", "test1234", ITEM, versions, "Product information",
                                   CONTACTS, AUDIENCE, None, LEAD_CONNECTION, plan_report=report)
        return payload, report

    def test_excludes_lts_retired_os_and_private_without_mutating_lifecycle(self):
        specs = [{"id": "lts", "name": "  lTs Activepieces"},
                 *({"id": state.lower(), "lifecycle": state} for state in selection.RETIRED),
                 {"id": "old-ubuntu22"}, {"id": "plain-id", "sku": "app_windows-server2022"},
                 {"id": "private", "audience": "private"},
                 {"id": "public", "visibility": "hidden"}]
        tree = tree_with_plans(*specs)
        original = copy.deepcopy(tree)
        assignments, additions, report = self.select(tree)
        self.assertEqual([row[1]["identity"]["externalId"] for row in assignments], ["public"])
        self.assertEqual(len(report["excludedPlans"]), len(specs) - 1)
        self.assertEqual(additions, [])
        self.assertEqual(tree, original)

    def test_os_slug_vocabulary_and_boundaries(self):
        for sku in ("odoo-ubuntu22", "app_debian_12", "mysql-centos7", "app-windowsserver2022",
                    "app-oracle-linux9", "app-rhel9", "app-almalinux10", "app-freebsd14", "wordpressubuntu22"):
            with self.subTest(sku=sku):
                self.assertTrue(selection.contains_os(sku))
        for sku in ("standard", "release-19", "app-susette", "myubuntuapp", "app-fedoraish"):
            self.assertFalse(selection.contains_os(sku), sku)

    def test_draft_and_live_lts_names_both_protect_plan(self):
        tree = tree_with_plans({"id": "old"})
        service.setup.resource(tree[selection.EVIDENCE_KEY]["live"], "plan-listing")["name"] = "LTS old name"
        assignments, additions, report = self.select(tree)
        self.assertFalse(assignments)
        self.assertEqual(report["excludedPlans"][0]["reason"], "lts-name")
        self.assertEqual(len(additions), 1)

    def test_draft_first_then_newest(self):
        tree = tree_with_plans({"id": "live-new", "created": "2026-12-08T00:00:00Z"},
                               {"id": "draft-old", "status": "draft", "created": "2026-10-01T00:00:00Z"},
                               {"id": "draft-new", "status": "draft", "created": "2026-11-01T00:00:00Z"})
        assignments, _, report = self.select(tree)
        self.assertEqual(assignments[0][1]["identity"]["externalId"], "draft-new")
        self.assertEqual(report["surplusPlans"], ["draft-old", "live-new"])
        self.assertEqual(report["candidates"][0]["createdSource"], "plan.created")

    def test_existing_live_draft_copy_is_not_a_new_draft_plan(self):
        tree = tree_with_plans({"id": "live-new", "created": "2026-12-08T00:00:00Z"},
                               {"id": "live-old", "created": "2026-10-01T00:00:00Z"})
        assignments, _, report = self.select(tree)
        self.assertEqual(assignments[0][1]["identity"]["externalId"], "live-new")
        self.assertTrue(all(row["status"] == "live" for row in report["candidates"]))

    def test_missing_equal_invalid_or_naive_creation_time_never_guesses_or_creates(self):
        for date in (None, "2026-01-01T00:00:00Z", "not-a-date", "2026-01-01T00:00:00"):
            tree = tree_with_plans({"id": "one", "created": date}, {"id": "two", "created": date})
            assignments, additions, report = self.select(tree)
            self.assertEqual((assignments, additions), ([], []))
            self.assertEqual(report["skippedPlans"][0]["reason"], "ambiguous-version-or-creation-time")

    def test_single_candidate_does_not_need_creation_time(self):
        assignments, additions, _ = self.select(tree_with_plans({"id": "only"}))
        self.assertEqual(len(assignments), 1)
        self.assertFalse(additions)

    def test_multiversion_matches_globally_before_draft_newest(self):
        tree = tree_with_plans({"id": "nineteen", "name": "Activepieces 19", "status": "live"},
                               {"id": "eighteen", "name": "Activepieces 18", "status": "draft"},
                               {"id": "seventeen", "name": "Activepieces 17", "status": "draft",
                                "created": "2026-12-08T00:00:00Z"})
        assignments, additions, report = self.select(tree, ("19.0", "18.0"))
        self.assertEqual([row[1]["identity"]["externalId"] for row in assignments], ["nineteen", "eighteen"])
        self.assertEqual(report["surplusPlans"], ["seventeen"])
        self.assertFalse(additions)

    def test_odoo_spacing_case_and_version_boundaries(self):
        item = {**ITEM, "id": "odoo", "trademark": "Odoo"}
        for title in ("Odoo 19", "odoo19", "ODOO-19.0", "Odoo v19"):
            tree = tree_with_plans({"id": "nineteen", "name": title}, {"id": "one", "name": "Odoo 1"})
            assignments, _, _ = self.select(tree, ("19.0", "1.0"), item)
            self.assertEqual([row[1]["identity"]["externalId"] for row in assignments], ["nineteen", "one"])

    def test_title_trademark_plan_names_still_match_existing_versions(self):
        item = {**ITEM, "id": "mongodb", "trademark": "MongoDB"}
        versions = ("9.0", "8.3", "8.0", "7.0")
        labels = ("standard", "release-2", "release-3", "release-4")
        tree = tree_with_plans(*[
            {"id": label, "name": f"Document DB {version} Community Server on Ubuntu 26.04 LTS"}
            for label, version in zip(labels, versions)])
        assignments, additions, report = self.select(tree, versions, item)
        self.assertEqual([row[1]["identity"]["externalId"] for row in assignments], list(labels))
        self.assertFalse(additions)
        self.assertFalse(report["skippedPlans"])
        self.assertEqual(report["surplusPlans"], [])

    def test_exact_match_reserved_before_series_and_ambiguous_series_reported(self):
        tree = tree_with_plans({"id": "series", "name": "Activepieces 19"},
                               {"id": "precise", "name": "Activepieces 19.1"})
        assignments, _, _ = self.select(tree, ("19.0", "19.1"))
        self.assertEqual([row[1]["identity"]["externalId"] for row in assignments], ["precise", "series"])
        tree = tree_with_plans({"id": "series", "name": "Activepieces 19"})
        assignments, additions, report = self.select(tree, ("19.0", "19.1"))
        self.assertFalse(assignments or additions)
        self.assertEqual(len(report["skippedPlans"]), 2)

    def test_shortage_creates_stable_os_free_label_and_skips_occupied_labels(self):
        tree = tree_with_plans({"id": "nineteen", "name": "Activepieces 19"})
        assignments, additions, report = self.select(tree, ("19.0", "18.0"))
        self.assertEqual(len(assignments), 1)
        self.assertEqual(len(additions), 1)
        external = additions[0][1]
        self.assertEqual(external, "standard")
        self.assertEqual(external, self.select(tree, ("19.0", "18.0"))[1][0][1])
        self.assertFalse(selection.contains_os(external))
        self.assertTrue(report["createdPlans"][0]["imageRequired"])
        conflict = tree_with_plans({"id": external, "name": "LTS preserve"})
        _, additions, report = self.select(conflict, ("18.0",))
        self.assertEqual(additions[0][1], "release-2")
        self.assertFalse(report["skippedPlans"])

    def test_numeric_version_order_descends_not_lexically(self):
        self.assertEqual(selection.order_versions(["3.9", "19.0", "3.10", "18", "3.10.2", "3.10.12"]),
                         ["19.0", "18", "3.10.12", "3.10.2", "3.10", "3.9"])
        self.assertEqual(selection.order_versions(["v3.9", "v3.10", "2026-01-02", "2026-12-01"]),
                         ["2026-12-01", "2026-01-02", "v3.10", "v3.9"])

    def test_equal_or_unknown_version_stems_remain_stable(self):
        versions = ["custom", "3.0-jdk17", "3", "named", "3.0.0-jdk21"]
        original = list(versions)
        self.assertEqual(selection.order_versions(versions),
                         ["3.0-jdk17", "3", "3.0.0-jdk21", "custom", "named"])
        self.assertEqual(versions, original)

    def test_sorted_processing_never_swaps_existing_version_assignments_or_ids(self):
        tree = tree_with_plans({"id": "standard", "name": "Activepieces 18"},
                               {"id": "release-2", "name": "Activepieces 19"})
        generated = service.updates.render_plans(ITEM, ["18.0", "19.0"])
        original = copy.deepcopy(generated)
        assignments, additions, report = selection.select(tree, ITEM, generated)
        self.assertEqual([(rendered["version"], plan["identity"]["externalId"]) for rendered, plan in assignments],
                         [("19.0", "release-2"), ("18.0", "standard")])
        self.assertEqual([(row["slot"], row["planId"]) for row in report["updatedPlans"]],
                         [("standard", "release-2"), ("release-2", "standard")])
        self.assertFalse(additions)
        self.assertEqual(generated, original)

    def test_empty_offer_allocates_labels_in_descending_version_order(self):
        assignments, additions, report = self.select(tree_with_plans(), ("3.9", "3.10", "19.0"))
        self.assertFalse(assignments)
        self.assertEqual([(rendered["version"], external) for rendered, external in additions],
                         [("19.0", "standard"), ("3.10", "release-2"), ("3.9", "release-3")])
        self.assertEqual([row["planId"] for row in report["createdPlans"]], ["standard", "release-2", "release-3"])
        self.assertEqual(report, self.select(tree_with_plans(), ("19.0", "3.9", "3.10"))[2])

    def test_new_ids_reserve_retired_excluded_and_snapshot_only_labels(self):
        tree = tree_with_plans({"id": "standard", "name": "LTS protected"},
                               {"id": "release-2", "lifecycle": "deprecated"},
                               {"id": "release-3", "audience": "private"},
                               {"id": "release-1", "name": "LTS legacy label"},
                               {"id": "release-4", "name": "LTS live-only"})
        fourth = service.setup.resource(tree, "plan", identity={"externalId": "release-4"})["id"]
        tree["resources"] = [row for row in tree["resources"] if row.get("id") != fourth and row.get("plan") != fourth]
        _, additions, report = self.select(tree, ("19.0", "18.0"))
        self.assertEqual([external for _, external in additions], ["release-5", "release-6"])
        self.assertFalse(report["skippedPlans"])

    def test_new_id_fills_unused_label_without_renaming_legacy_ids(self):
        tree = tree_with_plans({"id": "standard", "name": "Activepieces 19"},
                               {"id": "release-3", "name": "LTS protected"},
                               {"id": "random-legacy-id", "name": "Activepieces 18"})
        assignments, additions, _ = self.select(tree, ("18.0", "20.0", "19.0"))
        self.assertEqual([row[1]["identity"]["externalId"] for row in assignments], ["standard", "random-legacy-id"])
        self.assertEqual([(row[0]["version"], row[1]) for row in additions], [("20.0", "release-2")])

    def test_same_id_is_reused_on_future_version_refresh(self):
        tree = tree_with_plans({"id": "standard", "name": "Activepieces 18", "status": "draft"})
        assignments, additions, _ = self.select(tree, ("19.0",))
        self.assertEqual(assignments[0][1]["identity"]["externalId"], "standard")
        self.assertFalse(additions)

    def test_published_builder_sorts_suggestions_and_allocation_consistently(self):
        report = {}
        payload, rendered = service.build(tree_with_plans(), "published", "test1234", ITEM, ["3.9", "19.0", "3.10"],
                                          "Asset", CONTACTS, AUDIENCE, None, LEAD_CONNECTION, plan_report=report)
        self.assertEqual([row["version"] for row in rendered], ["19.0", "3.10", "3.9"])
        self.assertEqual([row["version"] for row in report["createdPlans"]], [row["version"] for row in rendered])
        plans = [row for row in payload["resources"] if service.updates.kind(row) == "plan"]
        self.assertEqual([row["identity"]["externalId"] for row in plans], ["standard", "release-2", "release-3"])
        self.assertEqual([row["alias"] for row in plans], [row["name"] for row in rendered])
        summary = service.markdown({"updateType": "Asset", "planHash": "a" * 64, "targets": [
            {"offerId": "test1234", "publicationState": "published", "planStructure": report,
             "changes": [], "recommendedPlans": []}]})
        self.assertIn("Target versions (high → low): `19.0` → `3.10` → `3.9`", summary)

    def test_existing_matches_are_reserved_before_new_highest_version_gets_a_label(self):
        tree = tree_with_plans({"id": "standard", "name": "Activepieces 18"},
                               {"id": "release-2", "name": "Activepieces 19"})
        assignments, additions, report = self.select(tree, ("18.0", "20.0", "19.0"))
        self.assertEqual([(row[0]["version"], row[1]["identity"]["externalId"]) for row in assignments],
                         [("19.0", "release-2"), ("18.0", "standard")])
        self.assertEqual([(row[0]["version"], row[1]) for row in additions], [("20.0", "release-3")])
        self.assertEqual(report["versionOrder"], ["20.0", "19.0", "18.0"])

    def test_concurrent_label_occupation_changes_assignment_and_requires_review(self):
        _, _, reviewed = self.select(tree_with_plans(), ("19.0",))
        _, _, current = self.select(tree_with_plans({"id": "standard", "name": "LTS do not touch"}), ("19.0",))
        self.assertEqual(reviewed["createdPlans"][0]["planId"], "standard")
        self.assertEqual(current["createdPlans"][0]["planId"], "release-2")
        with self.assertRaisesRegex(ValueError, "changed"):
            service.validate_overwrite({"planSelectionHash": selection.assignment_hash(reviewed)},
                                       {"planSelectionHash": selection.assignment_hash(current)})

    def test_policy_change_invalidates_old_source_and_assignment_approval(self):
        _, _, report = self.select(tree_with_plans(), ("19.0",))
        current_source = service.source_hash(ITEM, ["19.0"], "Asset", IDENTITIES)
        current_assignment = selection.assignment_hash(report)
        with mock.patch.object(selection, "POLICY_VERSION", 1):
            self.assertNotEqual(current_source, service.source_hash(ITEM, ["19.0"], "Asset", IDENTITIES))
            self.assertNotEqual(current_assignment, selection.assignment_hash(report))

    def test_no_explicit_versions_does_not_create_or_update(self):
        assignments, additions, report = self.select(tree_with_plans({"id": "only"}), ("latest",))
        self.assertEqual((assignments, additions), ([], []))
        self.assertTrue(report["noExplicitVersions"])

    def test_missing_publication_evidence_does_not_treat_everything_as_draft(self):
        tree = tree_with_plans({"id": "only"})
        del tree[selection.EVIDENCE_KEY]
        assignments, additions, report = self.select(tree)
        self.assertEqual((assignments, additions), ([], []))
        self.assertFalse(report["planWritesAllowed"])

    def test_published_edits_copy_only_and_preserves_every_other_resource(self):
        tree = tree_with_plans({"id": "only", "name": "Activepieces 18"})
        original = copy.deepcopy(tree)
        payload, report = self.build(tree)
        plan_rows = [row for row in payload["resources"] if service.updates.kind(row) in service.PLAN_RESOURCES]
        self.assertEqual([service.updates.kind(row) for row in plan_rows], ["plan", "plan-listing"])
        plan = service.setup.resource(payload, "plan")
        self.assertNotIn("lifecycleState", plan)
        self.assertIn("19", plan["alias"])
        expectations = service.verification_expectations(payload, tree)
        untouched = [row for row in expectations if row.get("preservedHash")]
        self.assertTrue({"price-and-availability-plan", "virtual-machine-plan-technical-configuration"}
                        <= {row["selector"]["resource"] for row in untouched})
        self.assertFalse(report["updatedPlans"][0]["imageVersionVerified"])
        self.assertEqual(tree, original)

    def test_new_plan_initializes_public_template_configuration_without_images(self):
        tree = tree_with_plans()
        payload, report = self.build(tree)
        external = report["createdPlans"][0]["planId"]
        price = service.setup.resource(payload, "price-and-availability-plan")
        technical = service.setup.resource(payload, "virtual-machine-plan-technical-configuration")
        self.assertEqual(price["audience"], "public")
        self.assertNotIn("cn", price["markets"])
        self.assertEqual(technical["vmImageVersions"], [])
        self.assertEqual(technical["skus"][0]["skuId"], external)
        self.assertEqual(technical["plan"], {"resourceName": external})
        self.assertFalse(any("lifecycleState" in row or service.updates.kind(row) == "submission" for row in payload["resources"]))
        service.validate_scope(payload["resources"], "published", report)
        with self.assertRaisesRegex(ValueError, "forbidden"):
            service.validate_scope(payload["resources"], "published")

    def test_scope_does_not_allow_price_or_technical_edits_to_existing_plans(self):
        tree = tree_with_plans({"id": "only"})
        payload, report = self.build(tree)
        for kind in ("price-and-availability-plan", "virtual-machine-plan-technical-configuration"):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "forbidden"):
                service.validate_scope(payload["resources"] + [service.setup.resource(tree, kind)], "published", report)

    def test_new_plan_expectations_resolve_allocated_ids_and_detect_missing_children(self):
        tree = tree_with_plans()
        payload, report = self.build(tree)
        expectations = service.verification_expectations(payload, tree)
        saved = copy.deepcopy(payload)
        refs = {row["resourceName"]: "plan/" + PRODUCT.split("/")[1] + "/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
                for row in saved["resources"] if "resourceName" in row}
        for index, row in enumerate(saved["resources"]):
            if "resourceName" in row:
                row["id"] = refs[row.pop("resourceName")]
            if isinstance(row.get("plan"), dict):
                row["plan"] = refs[row["plan"]["resourceName"]]
                row["id"] = service.updates.kind(row) + "/" + row["plan"].split("/", 1)[1] + f"/child-{index}"
        record = {"offerId": "test1234", "productId": PRODUCT, "jobId": JOB,
                  "verificationExpectations": expectations, "planStructure": report}
        with mock.patch.object(service.pricing, "read_status", return_value={"jobStatus": "completed", "jobResult": "succeeded"}), \
             mock.patch.object(service.setup, "get_tree", return_value=saved):
            self.assertTrue(service.verify_record(record, "token")["resourceFieldsVerified"])
            saved["resources"] = [row for row in saved["resources"] if service.updates.kind(row) != "plan"]
            result = service.verify_record(record, "token")
            self.assertFalse(result["resourceFieldsVerified"])

    def test_schema_failure_skips_new_group_without_blocking_offer(self):
        tree = tree_with_plans()
        def schemas(payload, *args, **kwargs):
            if any(service.updates.kind(row) in service.PLAN_RESOURCES for row in payload["resources"]):
                raise ValueError("private error")
        with mock.patch.object(service, "template_config", return_value=(CONTACTS, AUDIENCE, None)), \
             mock.patch.object(service.setup, "validate_current_schemas", side_effect=schemas):
            metadata, payload = service.prepare_offer(tree, "published", "test1234", ITEM, ["19.0"], "Asset",
                                                       leads_connection=LEAD_CONNECTION)
        self.assertFalse(metadata["planStructure"]["createdPlans"])
        self.assertTrue(metadata["planStructure"]["skippedPlans"])
        self.assertFalse({service.updates.kind(row) for row in payload["resources"]} & service.PLAN_RESOURCES)

    def test_selection_hash_and_new_markets_bind_approval(self):
        tree = tree_with_plans()
        first, _ = self.build(tree)
        second = copy.deepcopy(first)
        service.setup.resource(second, "price-and-availability-plan")["markets"] = ["us"]
        self.assertNotEqual(service.overwrite_hash(first), service.overwrite_hash(second))
        reviewed = {"offerId": "test1234", "planSelectionHash": "before"}
        with self.assertRaisesRegex(ValueError, "changed"):
            service.validate_overwrite(reviewed, {**reviewed, "planSelectionHash": "after"})

    def test_existing_copy_rerun_does_not_invalidate_assignment_approval(self):
        tree = tree_with_plans({"id": "only", "name": "Activepieces old name"})
        payload, report = self.build(tree)
        saved = copy.deepcopy(tree)
        changes = {row["id"]: row for row in payload["resources"] if "id" in row}
        saved["resources"] = [copy.deepcopy(changes.get(row.get("id"), row)) for row in tree["resources"]]
        again, next_report = self.build(saved)
        self.assertNotEqual(report["updatedPlans"][0]["reason"], next_report["updatedPlans"][0]["reason"])
        self.assertEqual(selection.assignment_hash(report), selection.assignment_hash(next_report))
        self.assertEqual(service.overwrite_hash(payload), service.overwrite_hash(again))

    def test_existing_published_regions_are_preserved_not_bound_as_authored_values(self):
        tree = tree_with_plans({"id": "only"})
        service.setup.resource(tree, "plan")["azureRegions"] = ["azureGlobal"]
        first, _ = self.build(tree)
        service.setup.resource(tree, "plan")["azureRegions"] = ["azureGlobal", "azureGovernment"]
        second, _ = self.build(tree)
        self.assertNotEqual(service.setup.resource(first, "plan")["azureRegions"],
                            service.setup.resource(second, "plan")["azureRegions"])
        self.assertEqual(service.overwrite_hash(first, "published"), service.overwrite_hash(second, "published"))

    def test_capacity_limit_and_reordered_api_results_do_not_change_selection(self):
        tree = tree_with_plans(*({"id": f"old-{index}", "name": "LTS protected"} for index in range(100)))
        assignments, additions, report = self.select(tree)
        self.assertFalse(assignments or additions)
        self.assertIn("capacity", report["skippedPlans"][0]["reason"])
        first = tree_with_plans({"id": "old", "created": "2025-01-01T00:00:00Z"},
                                {"id": "new", "created": "2026-01-01T00:00:00Z"})
        second = copy.deepcopy(first)
        second["resources"].reverse()
        self.assertEqual(self.select(first)[2], self.select(second)[2])

    def test_target_fetches_authenticated_live_and_preview_evidence_only_on_opt_in(self):
        tree = tree_with_plans({"id": "only"})
        prefix = service.azure.supplier("azure-vmlab")[0] + "."
        def request(url, **kwargs):
            target = parse_qs(urlsplit(url).query)["targetType"][0]
            return tree[selection.EVIDENCE_KEY][target]
        with mock.patch.object(service.azure, "_seller_products", return_value={prefix + "test1234": {"id": PRODUCT}}), \
             mock.patch.object(service.azure, "_public_codes", return_value={prefix + "test1234"}), \
             mock.patch.object(service.azure, "_live_product", return_value=object()), \
             mock.patch.object(service.setup, "get_tree", return_value=tree), \
             mock.patch.object(service.azure, "_pages", return_value=[{"target": {"targetType": target}} for target in ("live", "preview")]), \
             mock.patch.object(service.azure, "_request_json", side_effect=request) as query:
            returned, state, _, _ = service.target("test1234", "token", include_plan_evidence=True)
            self.assertEqual(state, "published")
            self.assertEqual(set(returned[selection.EVIDENCE_KEY]), {"live", "preview"})
            self.assertEqual(query.call_count, 2)
            self.assertTrue(all(call.kwargs["token"] == "token" for call in query.call_args_list))

    def test_apply_stops_before_post_if_plan_selection_changes(self):
        tree = tree_with_plans({"id": "old"})
        with mock.patch.object(service, "target", return_value=(tree, "published", "test1234", {})), \
             mock.patch.object(service, "template_config", return_value=(CONTACTS, AUDIENCE, None)), \
             mock.patch.object(service.setup, "validate_current_schemas"), \
             mock.patch.object(service.azure_leads, "connection", return_value=(LEAD_CONNECTION, {})):
            plan, payloads = service.prepare(ITEM, ["19.0"], IDENTITIES, "Asset", "token", "test1234")
        changed = copy.deepcopy(plan["targets"][0])
        changed["planSelectionHash"] = "changed"
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(commands, "ROOT", Path(tmp)), \
             mock.patch.object(commands, "sources", return_value=(ITEM, ["19.0"], IDENTITIES)), \
             mock.patch.object(service.azure, "_access_token", return_value="token"), \
             mock.patch.object(service, "prepare", return_value=(plan, payloads)), \
             mock.patch.object(service, "target", return_value=(tree, "published", "test1234", {})), \
             mock.patch.object(service, "prepare_offer", return_value=(changed, payloads[0])), \
             mock.patch.object(service.draft, "_post_validated") as post:
            path = Path(tmp) / "plan.json"
            path.write_text(json.dumps(plan))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "apply", "--app", ITEM["id"],
                                             "--catalog", "unused", "--update-type", "Asset", "--plan", str(path),
                                             "--approve-plan-hash", plan["planHash"], "--output", str(Path(tmp) / "receipt.json")])
            self.assertNotEqual(result.exit_code, 0)
            post.assert_not_called()

    def test_apply_rechecks_stable_selection_posts_once_and_retains_creation_report(self):
        tree = tree_with_plans({"id": "nineteen", "name": "Activepieces 19"})
        versions = ["19.0", "18.0"]
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(commands, "ROOT", Path(tmp)), \
             mock.patch.object(commands, "sources", return_value=(ITEM, versions, IDENTITIES)), \
             mock.patch.object(service, "target", return_value=(tree, "published", "test1234", {})) as target, \
             mock.patch.object(service, "template_config", return_value=(CONTACTS, AUDIENCE, None)), \
             mock.patch.object(service.setup, "validate_current_schemas"), \
             mock.patch.object(service.azure_leads, "connection", return_value=(LEAD_CONNECTION, {})), \
             mock.patch.object(service.azure, "_access_token", return_value="token"), \
             mock.patch.object(service.draft, "_post_validated", return_value={"jobId": JOB}) as post:
            plan, _ = service.prepare(ITEM, versions, IDENTITIES, "Asset", "token", "test1234")
            path, receipt = Path(tmp) / "plan.json", Path(tmp) / "receipt.json"
            path.write_text(json.dumps(plan))
            result = CliRunner().invoke(cli, ["offer", "azure-update", "apply", "--app", ITEM["id"],
                                             "--catalog", "unused", "--update-type", "Asset", "--plan", str(path),
                                             "--approve-plan-hash", plan["planHash"], "--output", str(receipt)])
            self.assertEqual(result.exit_code, 0, result.output)
            post.assert_called_once()
            self.assertTrue(all(call.kwargs["include_plan_evidence"] for call in target.call_args_list))
            saved = json.loads(receipt.read_text())
            self.assertEqual(saved["status"], "SUBMITTED")
            record = saved["targets"][0]
            self.assertEqual(len(record["planStructure"]["createdPlans"]), 1)
            self.assertEqual(record["planSelectionHash"], plan["targets"][0]["planSelectionHash"])
            self.assertNotIn(LEAD_CONNECTION, receipt.read_text())
            self.assertFalse(saved["publicationRequested"])
            summary = service.markdown(plan)
            self.assertIn("Create draft", summary)
            self.assertIn("image application version is NOT verified", summary)


if __name__ == "__main__":
    unittest.main()
