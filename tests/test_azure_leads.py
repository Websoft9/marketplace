from __future__ import annotations

import base64
import copy
import io
import json
import unittest
from unittest import mock

from cli import azure_leads as service, azure_market
from tests.test_azure_draft_setup import PRODUCT, SUBSCRIPTION, LEAD_CONNECTION

RESOURCE = f"/subscriptions/{SUBSCRIPTION}/resourceGroups/lead-data/providers/Microsoft.Storage/storageAccounts/vmlabdata"
KEY = base64.b64encode(b"fixture-only-storage-key".ljust(64, b"x")).decode()


class AzureLeadsTests(unittest.TestCase):
    def config(self):
        return {"leadDestination": "table", "storageAccount": {"name": "vmlabdata", "keyName": "key1", "endpointSuffix": "core.windows.net"}}

    def account(self):
        return {"id": RESOURCE, "name": "vmlabdata", "properties": {"provisioningState": "Succeeded",
                "primaryEndpoints": {"table": "https://vmlabdata.table.core.windows.net/"}, "allowSharedKeyAccess": True}}

    def test_automatic_discovery_and_key1_without_secret_persistence(self):
        pages = [[{"subscriptionId": SUBSCRIPTION, "state": "Enabled"}],
                 [{"id": RESOURCE, "name": "vmlabdata", "type": "Microsoft.Storage/storageAccounts"}]]
        raw = {"keys": [{"keyName": "key2", "permissions": "FULL", "value": "ignored-key2"},
                        {"keyName": "key1", "permissions": "FULL", "value": KEY}]}
        with mock.patch.object(service, "metadata", return_value=self.config()), \
             mock.patch.object(azure_market, "_access_token", return_value="arm-only-token") as token, \
             mock.patch.object(azure_market, "_pages", side_effect=pages) as listing, \
             mock.patch.object(azure_market, "_request_json", return_value=self.account()), \
             mock.patch("urllib.request.build_opener") as opener:
            opener.return_value.open.return_value.__enter__.return_value = io.StringIO(json.dumps(raw))
            value, metadata = service.connection()
            self.assertEqual(value, LEAD_CONNECTION)
            self.assertEqual(metadata["storageAccountName"], "vmlabdata")
            self.assertEqual(metadata["storageKeyName"], "key1")
            self.assertNotIn(KEY, json.dumps(metadata))
            self.assertNotIn(RESOURCE, json.dumps(metadata))
            self.assertEqual(listing.call_count, 2)
            token.assert_called_once_with(60, "azure-vmlab", scope="https://management.azure.com/.default")
            request = opener.return_value.open.call_args.args[0]
            self.assertEqual(request.get_method(), "POST")
            self.assertIn("/listKeys?api-version=2025-06-01", request.full_url)
            self.assertNotIn("regenerate", request.full_url)
            self.assertEqual(request.get_header("Authorization"), "Bearer arm-only-token")
            opener.return_value.open.assert_called_once()

    def test_key_only_role_reads_key_but_marks_account_properties_unverified(self):
        raw = {"keys": [{"keyName": "key1", "permissions": "Full", "value": KEY}]}
        denied = azure_market.InventoryError("Read lead storage account: request failed (HTTP 403; attempts=1/3)")
        with mock.patch.object(service, "metadata", return_value=self.config()), \
             mock.patch.object(azure_market, "_access_token", return_value="token"), \
             mock.patch.object(service, "account_resource", return_value=RESOURCE), \
             mock.patch.object(azure_market, "_request_json", side_effect=denied), \
             mock.patch("urllib.request.build_opener") as opener:
            opener.return_value.open.return_value.__enter__.return_value = io.StringIO(json.dumps(raw))
            value, metadata = service.connection()
            self.assertEqual(value, LEAD_CONNECTION)
            self.assertFalse(metadata["storageAccountPropertiesVerified"])
            self.assertEqual(metadata["storageKeyName"], "key1")
            self.assertNotIn(KEY, json.dumps(metadata))
            opener.return_value.open.assert_called_once()

    def test_explicit_resource_id_avoids_subscription_wide_discovery(self):
        with mock.patch.object(azure_market, "_pages") as pages:
            self.assertEqual(service.account_resource({**self.config()["storageAccount"], "resourceId": RESOURCE}, "token", 60), RESOURCE)
            pages.assert_not_called()
        for value in ("https://evil.example/account", RESOURCE.replace("vmlabdata", "otheraccount"), RESOURCE + "?key=private"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                service.validate_resource_id(value, "vmlabdata")

    def test_metadata_rejects_inline_connection_keys_and_wrong_destination(self):
        for field, value in (("accountKey", "private-key"), ("storageAccountConnectionString", "private-connection"),
                             ("keyName", "key2"), ("endpointSuffix", "evil.example")):
            document = self.config()
            document["storageAccount"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError) as error:
                service.validate_metadata(document)
            self.assertNotIn(value, str(error.exception))
        with self.assertRaises(ValueError):
            service.validate_metadata({**self.config(), "leadDestination": "blob"})

    def test_invalid_missing_duplicate_keys_and_read_permissions_fail_closed(self):
        cases = ({"keys": []}, {"keys": [{"keyName": "key1", "permissions": "Read", "value": KEY}]},
                 {"keys": [{"keyName": "key1", "permissions": "Full", "value": "bad-private-key"}]},
                 {"keys": [{"keyName": "key1", "permissions": "Full", "value": KEY}] * 2})
        for raw in cases:
            with self.subTest(raw=raw), mock.patch.object(service, "metadata", return_value=self.config()), \
                 mock.patch.object(azure_market, "_access_token", return_value="token"), \
                 mock.patch.object(service, "account_resource", return_value=RESOURCE), \
                 mock.patch.object(azure_market, "_request_json", return_value=self.account()), \
                 mock.patch("urllib.request.build_opener") as opener:
                opener.return_value.open.return_value.__enter__.return_value = io.StringIO(json.dumps(raw))
                with self.assertRaisesRegex(ValueError, "listKeys/action") as error:
                    service.connection()
                self.assertNotIn("bad-private-key", str(error.exception))
                self.assertNotIn(KEY, str(error.exception))
                opener.return_value.open.assert_called_once()
        with mock.patch.object(service, "metadata", return_value=self.config()), \
             mock.patch.object(azure_market, "_access_token", side_effect=ValueError("private credentials")):
            with self.assertRaises(ValueError) as error:
                service.connection()
            self.assertNotIn("private credentials", str(error.exception))

    def test_non_table_or_shared_key_disabled_accounts_stop_before_key_read(self):
        for property_name, value in (("allowSharedKeyAccess", False), ("primaryEndpoints", {}), ("provisioningState", "Creating")):
            account = self.account()
            account["properties"][property_name] = value
            with mock.patch.object(service, "metadata", return_value=self.config()), \
                 mock.patch.object(azure_market, "_access_token", return_value="token"), \
                 mock.patch.object(service, "account_resource", return_value=RESOURCE), \
                 mock.patch.object(azure_market, "_request_json", return_value=account), \
                 mock.patch("urllib.request.build_opener") as opener:
                with self.assertRaises(ValueError):
                    service.connection()
                opener.assert_not_called()

    def test_lead_resource_replaces_other_destination_and_preserves_identity(self):
        existing = {"$schema": service.draft.schema("customer-leads"), "id": "customer-leads/" + PRODUCT.split("/")[1],
                    "product": PRODUCT, "leadDestination": "dynamics", "dynamicsLeadConfiguration": {"password": "old-private-secret"}}
        tree = {"root": PRODUCT, "resources": [existing]}
        before = copy.deepcopy(tree)
        with mock.patch.object(service, "metadata", return_value=self.config()):
            resource = service.resource(tree, LEAD_CONNECTION)
            self.assertEqual(resource["id"], existing["id"])
            self.assertEqual(resource["leadDestination"], "table")
            self.assertNotIn("dynamicsLeadConfiguration", resource)
            self.assertEqual(tree, before)
            for value in (service.MASK, None, LEAD_CONNECTION.replace("vmlabdata", "wrongaccount")):
                with self.assertRaises(ValueError):
                    service.resource(tree, value)
            tree["resources"].append(existing)
            with self.assertRaisesRegex(ValueError, "duplicate"):
                service.resource(tree, LEAD_CONNECTION)
