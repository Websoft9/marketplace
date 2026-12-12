from __future__ import annotations

import contextlib
import copy
import html
import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from click.testing import CliRunner

from cli import azure_draft as service, azure_market
from cli.cli import cli
from cli.commands import azure_draft as commands


JOB = "12345678-1234-1234-1234-123456789abc"
PRODUCT = "product/abcdef12-1234-1234-1234-123456789abc"
ITEM = {"id": "activepieces", "trademark": "Activepieces",
        "summary": "No-code automation and AI workflow platform",
        "overview": "Build workflows connecting apps, APIs and webhooks."}


class AzureDraftTests(unittest.TestCase):
    def test_optional_null_arrays_and_reviewed_ffmpeg_fallback(self):
        item = {"id": "ffmpeg", "trademark": "FFmpeg", "overview": None, "summary": None,
                "useCases": None, "relatedApps": None}
        payload = service.build(item, "test1234")
        self.assertIn("multimedia framework", payload["resources"][1]["description"])
        item["overview"] = "Explicit catalog overview."
        payload = service.build(item, "test1234")
        self.assertIn("Explicit catalog overview", payload["resources"][1]["description"])
        self.assertNotIn("multimedia framework", payload["resources"][1]["description"])
        item["useCases"] = "not-an-array"
        with self.assertRaisesRegex(ValueError, "usecases"):
            service.build(item, "test1234")
        with self.assertRaisesRegex(ValueError, "overview"):
            service.build({"id": "unknown", "trademark": "Unknown", "overview": None}, "test1234")

    def setUp(self):
        self.payload = service.build(ITEM, "ap7k3m9x")

    def test_payload_has_only_new_product_and_listing(self):
        product, listing = self.payload["resources"]
        self.assertEqual(product["identity"], {"externalId": "ap7k3m9x"})
        self.assertEqual(product["type"], "azureVirtualMachine")
        self.assertEqual(product["alias"], "Activepieces with Websoft9")
        self.assertEqual(listing["kind"], "azureVM")
        self.assertEqual(listing["product"], {"resourceName": "newProduct"})
        self.assertIn("VMLAB INC.", listing["description"])
        self.assertIn("authorized reseller", listing["description"])
        self.assertNotIn("24-hour", listing["description"])
        self.assertNotIn("supportContact", listing)

    def test_invalid_offer_ids(self):
        for value in ("short", "longer123", "ABC12345", "ap-12345", "../abcde"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                service.build(ITEM, value)

    def test_bold_headings_and_no_console_version(self):
        listing = service.build(ITEM, "test1234", websoft9_version="2.2.8")["resources"][1]
        self.assertIn("<p><b>Built for ownership</b></p>", listing["description"])
        self.assertNotIn("<h3>", listing["description"])
        self.assertIn("Optional Websoft9 Console: lifecycle operations plus extra apps from its app store.",
                      listing["description"])
        self.assertNotIn("2.2.8", listing["description"])
        service.validate_listing(listing)

    def test_usage_instructions_render_as_an_ordered_list(self):
        listing = service.build(ITEM, "test1234")["resources"][1]
        self.assertIn("<p><b>Usage instructions</b></p>\n<ol><li>Launch the instance and note its public IP.</li>",
                      listing["description"])
        self.assertNotIn("1. Launch", listing["description"])
        service.validate_listing(listing)

    def test_apostrophe_style_warns_with_compliant_wording(self):
        with tempfile.TemporaryDirectory() as tmp:
            template = json.loads(service.TEMPLATE.read_text())
            template["listingCopy"]["descriptionSections"][0]["text"] = "What's included: the app's data. Don't worry."
            path = Path(tmp) / "template.json"
            path.write_text(json.dumps(template))
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                listing = service.build(ITEM, "test1234", template_path=path)["resources"][1]
            warning = stderr.getvalue()
            self.assertIn('"What\'s" -> "what is"', warning)
            self.assertIn('"Don\'t" -> "do not"', warning)
            self.assertIn('possessive "app\'s"', warning)
            # Warnings never block rendering: the text is still escaped normally.
            self.assertIn("What&#x27;s included", listing["description"])

    def test_bold_heading_escapes_source_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            template = json.loads(service.TEMPLATE.read_text())
            template["listingCopy"]["descriptionSections"][2]["heading"] = "{catalog.overview}"
            path = Path(tmp) / "template.json"
            path.write_text(json.dumps(template))
            listing = service.build({**ITEM, "overview": "<script>unsafe</script>"}, "test1234", template_path=path)["resources"][1]
            self.assertIn("<p><b>&lt;script&gt;unsafe&lt;/script&gt;</b></p>", listing["description"])

    def test_escape_source_html(self):
        item = {**ITEM, "overview": "<script>unsafe</script> & text"}
        self.assertIn("&lt;script&gt;", service.build(item, "ap7k3m9x")["resources"][1]["description"])

    def test_odoo_edition_multiversion_and_platform_release(self):
        item = {**ITEM, "id": "odoo", "trademark": "Odoo", "hasenterprise": True,
                "usecases": ["Enterprise Operation", "Sales management"], "BundledComponents": ["PostgreSQL"]}
        payload = service.build(item, "odoo1234", version_options=["latest", "19", "18", "17", "16", "15", "19-enterprise"],
                                websoft9_version="2.2.8")
        listing = payload["resources"][1]
        self.assertEqual(payload["resources"][0]["alias"], "Odoo with Websoft9")
        self.assertIn("Odoo Community Edition 19/18/17/16/15 for selection", listing["description"])
        self.assertIn("Enterprise Operation, Sales management.", listing["description"])
        self.assertIn("Bundled components: PostgreSQL", listing["description"])
        self.assertIn("Odoo 19, 18, 17, 16, or 15 Community Edition", listing["shortDescription"])
        self.assertNotIn("Websoft9 2.2.8", listing["description"])
        self.assertNotIn("19-enterprise", listing["description"])
        self.assertIn("<ul><li>", listing["description"])
        self.assertIn("<ol><li>", listing["description"])
        for heading in ("Use cases", "What is included", "Built for ownership", "Usage instructions",
                        "Data & update control", "Security", "Free 24/7 support", "Trademark statement"):
            self.assertIn(f"<p><b>{html.escape(heading)}</b></p>", listing["description"])

    def test_kafka_multiversion_copy_matches_the_plan_versions(self):
        item = {**ITEM, "id": "kafka", "trademark": "Kafka", "hasenterprise": False}
        listing = service.build(
            item, "kafka123", version_options=["4.4.0", "4.3.2", "4.2.2", "4.1.0", "4.0.1"]
        )["resources"][1]
        self.assertIn("Kafka 4.4/4.3/4.2/4.1/4.0 for selection", listing["description"])
        self.assertIn("Kafka 4.4/4.3/4.2/4.1/4.0 for selection", listing["searchResultSummary"])
        self.assertIn("Kafka 4.4, 4.3, 4.2, 4.1, or 4.0", listing["shortDescription"])
        for field in ("searchResultSummary", "shortDescription"):
            self.assertNotIn("4.4.0", listing[field])
            self.assertNotIn("4.3.2", listing[field])
        self.assertLessEqual(len(listing["searchResultSummary"]), 150)
        self.assertLessEqual(len(listing["shortDescription"]), 256)

    def test_search_summary_and_short_description_share_display_version(self):
        item = {**ITEM, "hasEnterprise": True}
        listing = service.build(item, "test1234", version_options=["0.92.3"])["resources"][1]
        self.assertIn("Activepieces Community Edition 0.92", listing["searchResultSummary"])
        self.assertIn("Activepieces 0.92 Community Edition", listing["shortDescription"])
        for field in ("searchResultSummary", "shortDescription"):
            self.assertNotIn("0.92.3", listing[field])
        self.assertLessEqual(len(listing["searchResultSummary"]), 150)
        odoo = {"id": "odoo", "trademark": "Odoo", "summary": "ERP", "overview": "ERP.", "hasEnterprise": True}
        multi = service.build(odoo, "test1234", version_options=["19.0.1", "18.0.2"])["resources"][1]
        self.assertIn("Odoo Community Edition 19.0/18.0 for selection", multi["searchResultSummary"])
        self.assertIn("Odoo 19.0 or 18.0 Community Edition", multi["shortDescription"])
        for field in ("searchResultSummary", "shortDescription"):
            self.assertNotIn("19.0.1", multi[field])

    def test_long_name_search_summary_fallback_keeps_display_version(self):
        item = {"id": "wordpresspro", "trademark": "WordPress with Cache",
                "summary": "Caching", "overview": "Cache.", "hasEnterprise": True}
        listing = service.build(item, "test1234", version_options=["6.8.2"])["resources"][1]
        self.assertIn("WordPress with Cache Community Edition 6.8", listing["searchResultSummary"])
        self.assertIn("WordPress with Cache 6.8 Community Edition", listing["shortDescription"])
        for field in ("searchResultSummary", "shortDescription"):
            self.assertNotIn("6.8.2", listing[field])
        self.assertLessEqual(len(listing["searchResultSummary"]), 150)

    def test_branding_and_edition_exceptions_keep_real_trademark_in_alias_and_body(self):
        for app, trademark, edition in (("mongodb", "MongoDB", "Community Server"), ("redis", "Redis", "Open Source"),
                                         ("graylog", "Graylog", "Open"), ("milvus", "Milvus", "Standalone")):
            with self.subTest(app=app):
                payload = service.build({**ITEM, "id": app, "trademark": trademark, "hasenterprise": True}, "test1234")
                self.assertEqual(payload["resources"][0]["alias"], f"{trademark} with Websoft9")
                self.assertIn(f"{trademark} {edition}", payload["resources"][1]["description"])
                self.assertNotIn("Community Edition", payload["resources"][1]["description"])
                if app == "mongodb":self.assertTrue(payload["resources"][1]["title"].startswith("Document DB on Azure"))

    def test_version_filtering_deduplication_and_single_version(self):
        item = {**ITEM, "id": "odoo", "hasenterprise": False}
        listing = service.build(item, "test1234", version_options=["latest", "19.0.1", "19.0.2", "18.0.3", "17-ee"])["resources"][1]
        self.assertIn("19.0/18.0 for selection", listing["description"])
        self.assertNotIn("Community Edition", listing["description"])
        single = service.build(ITEM, "test1234", version_options=["latest", "0.50-ee", "0.50.1", "0.49.2"])["resources"][1]
        self.assertIn("Activepieces 0.50, from the upstream release.", single["description"])
        self.assertNotIn("for selection", single["description"])
        self.assertNotIn("  ", single["description"])
        self.assertNotIn("2.2.8", single["description"])

    def test_published_catalog_names_and_canonical_precedence(self):
        item = {**ITEM, "hasEnterprise": True, "useCases": ["Automation"],
                "BundledComponents": ["PostgreSQL"]}
        listing = service.build(item, "test1234")["resources"][1]
        self.assertIn("Activepieces Community Edition", listing["description"])
        self.assertIn("Bundled components: PostgreSQL", listing["description"])
        canonical = {**item, "hasenterprise": False, "relatedApps": [], "usecases": [],
                     "BundledComponents": []}
        description = service.build(canonical, "test1234")["resources"][1]["description"]
        self.assertNotIn("Community Edition", description)
        self.assertNotIn("PostgreSQL", description)
        self.assertNotIn("<p><b>Use cases</b></p>", description)
        self.assertNotIn("<p>.</p>", description)

    def test_bundled_components_are_facts_and_related_apps_never_render(self):
        item = {**ITEM, "BundledComponents": ["PostgreSQL", "Nginx", "Docker", "PostgreSQL",
                                              "Activepieces"], "relatedApps": ["Dify"]}
        description = service.build(item, "test1234")["resources"][1]["description"]
        self.assertIn("<li>Bundled components: PostgreSQL</li>", description)
        self.assertNotIn("Dify", description)
        self.assertNotIn("PostgreSQL, PostgreSQL", description)
        empty = service.build({**ITEM, "BundledComponents": []}, "test1234")["resources"][1]["description"]
        self.assertIn("See the application guide for bundled component details.", empty)
        self.assertNotIn("Bundled components:", empty)
        with self.assertRaisesRegex(ValueError, "BundledComponents"):
            service.build({**ITEM, "BundledComponents": "PostgreSQL"}, "test1234")

    def test_console_bullet_keeps_the_app_store_and_one_verified_example(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "special.json"
            path.write_text(json.dumps({"schemaVersion": 1, "apps": {
                "activepieces": {"consoleExample": "Open WebUI"}}}))
            listing = service.build(ITEM, "test1234", special_cases_path=path)["resources"][1]
        bullet = ("Optional Websoft9 Console: lifecycle operations plus extra apps "
                  "from its app store, such as Open WebUI.")
        self.assertIn(f"<li>{bullet}</li>", listing["description"])
        self.assertLessEqual(len(bullet), 110)

    def test_listing_field_contract(self):
        for field, maximum in (("title", 200), ("searchResultSummary", 150),
                               ("shortDescription", 256), ("description", 5000)):
            with self.subTest(field=field):
                payload = service.build(ITEM, "test1234")
                payload["resources"][1][field] = "x" * (maximum + 1)
                with self.assertRaisesRegex(ValueError, field):
                    service.validate_payload(payload)
        payload = service.build(ITEM, "test1234")
        payload["resources"][1]["description"] = "<p>text</p><script>unsafe</script>"
        with self.assertRaisesRegex(ValueError, "unsupported HTML: script"):
            service.validate_payload(payload)
        payload = service.build(ITEM, "test1234")
        payload["resources"][1]["title"] = "Activepieces \U0001F680"
        with self.assertRaisesRegex(ValueError, "emoji"):
            service.validate_payload(payload)

    def test_list_items_escape_source_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            template = json.loads(service.TEMPLATE.read_text())
            template["listingCopy"]["descriptionSections"][1]["items"] = ["{catalog.overview}"]
            path = Path(tmp) / "template.json"
            path.write_text(json.dumps(template))
            listing = service.build({**ITEM, "overview": "<img onerror=unsafe>"}, "test1234", template_path=path)["resources"][1]
            self.assertIn("<li>&lt;img onerror=unsafe&gt;</li>", listing["description"])

    def test_reject_missing_catalog_facts(self):
        with self.assertRaisesRegex(ValueError, "catalog.overview"):
            service.build({**ITEM, "overview": ""}, "ap7k3m9x")

    def test_reject_publish_and_other_write_resources(self):
        for kind in ("submission", "plan", "price-and-availability-update-private-audiences"):
            payload = copy.deepcopy(self.payload)
            payload["resources"].append({"$schema": service.schema(kind)})
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                service.validate_payload(payload)
        payload = copy.deepcopy(self.payload)
        payload["resources"][0]["lifecycleState"] = "deleted"
        with self.assertRaises(ValueError):
            service.validate_payload(payload)

    def test_reject_signed_or_credentialed_links(self):
        for url in ("http://example.com", "https://example.com?token=secret", "https://user:password@example.com"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                service.validate_url(url)

    @mock.patch.object(azure_market, "_pages", return_value=[])
    @mock.patch.object(azure_market, "_live_product", return_value=object())
    @mock.patch.object(azure_market, "_public_codes", return_value={"vmlab.wordpress"})
    @mock.patch.object(azure_market, "_seller_products", return_value={"vmlab.wordpress": {}})
    def test_preflight_ownership_and_collision(self, seller, public, live, pages):
        service.preflight("secret-token", "ap7k3m9x")
        self.assertEqual(seller.call_args.args[-1], "azure-vmlab")
        pages.return_value = [{"identity": {"externalId": "ap7k3m9x"}}]
        with self.assertRaisesRegex(ValueError, "already exists"):
            service.preflight("secret-token", "ap7k3m9x")
        public.return_value = set()
        with self.assertRaisesRegex(ValueError, "ownership"):
            service.preflight("secret-token", "ap7k3m9x")

    @mock.patch("urllib.request.build_opener")
    def test_post_uses_json_and_does_not_retry(self, opener):
        opener.return_value.open.side_effect = urllib.error.HTTPError(
            "https://graph.microsoft.com", 503, "secret-token", {}, io.BytesIO(b"private response"))
        with self.assertRaises(ValueError) as caught:
            with mock.patch("cli.azure_draft_setup.validate_current_schemas"):
                service.post_configure(self.payload, "secret-token")
        self.assertNotIn("secret-token", str(caught.exception))
        self.assertNotIn("private response", str(caught.exception))
        self.assertEqual(opener.return_value.open.call_count, 1)
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertEqual(json.loads(request.data), self.payload)

    @mock.patch.object(azure_market, "_request_json")
    def test_completed_job_verifies_draft_listing(self, request):
        listing = copy.deepcopy(self.payload["resources"][1])
        listing["product"] = PRODUCT
        tree = {"root": PRODUCT, "target": {"targetType": "draft"}, "resources": [listing]}
        responses = [{"jobStatus": "completed", "jobResult": "succeeded"},
                     {"resources": [{"id": PRODUCT, "type": "azureVirtualMachine",
                                     "identity": {"externalId": "ap7k3m9x"}}]}, tree]
        request.side_effect = responses
        result = service.inspect_job(JOB, "ap7k3m9x", "token", self.payload)
        self.assertTrue(result["listingVerified"])
        self.assertEqual(result["targetType"], "draft")
        listing["title"] = "Different listing"
        request.side_effect = responses
        with self.assertRaisesRegex(ValueError, "does not match"):
            service.inspect_job(JOB, "ap7k3m9x", "token", self.payload)
        tree["target"] = {"targetType": "live"}
        request.side_effect = responses
        with self.assertRaisesRegex(ValueError, "requested draft"):
            service.inspect_job(JOB, "ap7k3m9x", "token", self.payload)

    @mock.patch.object(azure_market, "_request_json", return_value={"jobStatus": "running", "jobResult": "pending"})
    def test_pending_job_does_not_claim_success(self, request):
        self.assertEqual(service.inspect_job(JOB, "ap7k3m9x", "token"),
                         {"jobStatus": "running", "jobResult": "pending"})
        self.assertEqual(request.call_count, 1)

    @mock.patch.object(commands.catalog_data, "load_catalog", return_value=({}, {"activepieces": ITEM}))
    @mock.patch.object(commands.catalog_data, "load_versions", return_value={"activepieces": ["0.50.1"], "websoft9": ["2.2.8"]})
    @mock.patch.object(azure_market, "_access_token", return_value="secret-token")
    @mock.patch.object(service, "preflight")
    @mock.patch.object(service, "post_configure", return_value={"jobId": JOB, "jobStatus": "running", "jobResult": "pending"})
    def test_cli_dry_run_submit_receipt_and_repeat_guard(self, post, preflight, token, versions, catalog):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)):
            args = ["offer", "azure-draft", "create", "--app", "activepieces", "--offer-id", "ap7k3m9x"]
            runner = CliRunner()
            result = runner.invoke(cli, args)
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertFalse(json.loads(result.output)["submitted"])
            token.assert_not_called()
            post.assert_not_called()
            saved = json.loads((Path(tmp) / "data/.work/azure-vmlab/ap7k3m9x-draft.json").read_text())
            self.assertNotIn("2.2.8", saved["resources"][1]["description"])
            result = runner.invoke(cli, args + ["--submit"])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertTrue(json.loads(result.output)["submitted"])
            token.assert_called_once_with(60, "azure-vmlab")
            receipt = Path(tmp) / "data/.work/azure-vmlab/ap7k3m9x-receipt.json"
            self.assertNotIn("secret-token", receipt.read_text())
            result = runner.invoke(cli, args + ["--submit"])
            self.assertNotEqual(result.exit_code, 0)
            self.assertIn("receipt already exists", result.output)
            self.assertEqual(post.call_count, 1)

    @mock.patch.object(commands.catalog_data, "load_catalog", return_value=({}, {"activepieces": ITEM}))
    @mock.patch.object(commands.catalog_data, "load_versions", return_value={})
    def test_cli_explicit_platform_release(self, versions, catalog):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commands, "ROOT", Path(tmp)):
            result = CliRunner().invoke(cli, ["offer", "azure-draft", "create", "--app", "activepieces",
                                             "--offer-id", "test1234", "--websoft9-version", "2.2.8"])
            self.assertEqual(result.exit_code, 0, result.output)
            payload = json.loads((Path(tmp) / "data/.work/azure-vmlab/test1234-draft.json").read_text())
            self.assertNotIn("2.2.8", payload["resources"][1]["description"])


if __name__ == "__main__":
    unittest.main()
