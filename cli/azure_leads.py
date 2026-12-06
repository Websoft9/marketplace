"""Azure Table lead configuration; storage keys and connection strings stay in memory."""
from __future__ import annotations

import base64
import copy
import json
import re
import urllib.parse
import urllib.error
import urllib.request

from . import azure_draft as draft, azure_market as azure
from .offer import digest, read_json

ARM = "https://management.azure.com"
STORAGE_VERSION = "2025-06-01"
SUBSCRIPTION_VERSION = "2022-12-01"
MASK = "*********"
LOCATION = "data/listing/vendor.json vendors[id=vmlab].azureConfiguration.customerLeads"


class DiscoveryError(ValueError):
    """Authored count-only diagnostic, safe to expose without resource identities."""


def validate_metadata(value):
    if (not isinstance(value, dict) or set(value) != {"leadDestination", "storageAccount"}
            or value["leadDestination"] != "table" or not isinstance(value["storageAccount"], dict)):
        raise ValueError(f"{LOCATION} requires Azure Table destination and storageAccount metadata")
    account = value["storageAccount"]
    if (not {"name", "keyName", "endpointSuffix"} <= set(account)
            or set(account) - {"name", "keyName", "endpointSuffix", "resourceId"}
            or not isinstance(account["name"], str) or not re.fullmatch(r"[a-z0-9]{3,24}", account["name"])
            or account["keyName"] != "key1" or account["endpointSuffix"] != "core.windows.net"):
        raise ValueError(f"{LOCATION}.storageAccount requires account name, key1 and core.windows.net; no inline secrets")
    if "resourceId" in account:
        validate_resource_id(account["resourceId"], account["name"])
    return copy.deepcopy(value)


def metadata():
    template = read_json(draft.TEMPLATE)
    _, vendor = draft.select_vendor(read_json(draft.DATA / "vendor.json"), template.get("vendorId"))
    return validate_metadata(vendor.get("azureConfiguration", {}).get("customerLeads"))


def validate_resource_id(value, name, subscription=None):
    match = re.fullmatch(r"/subscriptions/([0-9a-fA-F-]{36})/resourceGroups/([A-Za-z0-9_.()-]+)/providers/"
                         r"Microsoft\.Storage/storageAccounts/([a-z0-9]{3,24})", value if isinstance(value, str) else "", re.IGNORECASE)
    if (not match or not draft.JOB_ID.fullmatch(match[1]) or match[3] != name
            or (subscription is not None and match[1].lower() != subscription.lower())):
        raise ValueError("lead storage account resource identity is missing, foreign or malformed")
    return value


def account_resource(account, token, timeout):
    if account.get("resourceId"):
        return validate_resource_id(account["resourceId"], account["name"])
    subscriptions = azure._pages(ARM + "/subscriptions", {"api-version": SUBSCRIPTION_VERSION}, "value", "nextLink",
                                 timeout=timeout, token=token, context="Discover lead storage subscriptions")
    matches = []
    enabled = 0
    for subscription in subscriptions:
        subscription_id = subscription.get("subscriptionId")
        if not isinstance(subscription_id, str) or not draft.JOB_ID.fullmatch(subscription_id):
            raise ValueError("lead storage subscription discovery returned malformed identity")
        if subscription.get("state") != "Enabled":
            continue
        enabled += 1
        rows = azure._pages(ARM + f"/subscriptions/{subscription_id}/providers/Microsoft.Storage/storageAccounts",
                            {"api-version": STORAGE_VERSION}, "value", "nextLink", timeout=timeout, token=token,
                            context="Discover lead storage accounts")
        for row in rows:
            if row.get("name") == account["name"]:
                if str(row.get("type", "")).lower() != "microsoft.storage/storageaccounts":
                    raise ValueError("lead storage account type differs")
                matches.append(validate_resource_id(row.get("id"), account["name"], subscription_id))
    if len(matches) != 1:
        raise DiscoveryError(f"matches={len(matches)}, enabled subscriptions visible={enabled}; "
                             "grant read access or configure the account resourceId")
    return matches[0]


def connection(timeout=60):
    """Read account/key1 using existing VMLab credentials; never log or persist keys."""
    config = metadata()
    account = config["storageAccount"]
    phase = "ARM authentication"
    try:
        token = azure._access_token(timeout, draft.PLATFORM, scope=ARM + "/.default")
        phase = "storage account discovery"
        resource_id = account_resource(account, token, timeout)
        encoded_id = urllib.parse.quote(resource_id, safe="/._-()")
        phase = "storage account read/validation"
        properties_verified = False
        try:
            resource = azure._request_json(ARM + encoded_id + "?" +
                                           urllib.parse.urlencode({"api-version": STORAGE_VERSION}),
                                           timeout=timeout, token=token, context="Read lead storage account")
        except azure.InventoryError as error:
            # A key-only role can read listKeys but not account properties. The
            # exact resourceId still scopes the key to this account; proceed but
            # never claim the endpoint/shared-key preflight was verified.
            if "HTTP 403" not in str(error):
                raise
        else:
            if resource.get("id", "").lower() != resource_id.lower() or resource.get("name") != account["name"]:
                raise ValueError("lead storage account response identity differs")
            properties = resource.get("properties", {})
            expected_table = f"https://{account['name']}.table.{account['endpointSuffix']}/"
            if (properties.get("provisioningState") != "Succeeded" or properties.get("allowSharedKeyAccess") is False
                    or properties.get("primaryEndpoints", {}).get("table") != expected_table):
                raise ValueError("lead account must support Azure Table, shared keys and the configured endpoint")
            properties_verified = True
        phase = "key1 listKeys read"
        request = urllib.request.Request(ARM + encoded_id + "/listKeys?" +
                                         urllib.parse.urlencode({"api-version": STORAGE_VERSION}),
                                         method="POST", data=b"{}", headers={"Authorization": "Bearer " + token,
                                                                             "Content-Type": "application/json", "Accept": "application/json"})
        # listKeys is a read action, not key regeneration. No redirects or retry.
        with urllib.request.build_opener(azure._NoRedirect()).open(request, timeout=timeout) as response:
            raw = json.load(response)
        keys = raw.get("keys") if isinstance(raw, dict) else None
        if not isinstance(keys, list):
            raise ValueError("malformed storage keys")
        selected = [key for key in keys if isinstance(key, dict) and key.get("keyName") == account["keyName"]]
        if len(selected) != 1 or str(selected[0].get("permissions", "")).casefold() != "full":
            raise ValueError("key1 is missing, duplicate or not full access")
        key = selected[0].get("value")
        if not isinstance(key, str) or not key or not re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", key):
            raise ValueError("key1 is malformed")
        if len(base64.b64decode(key, validate=True)) != 64:
            raise ValueError("key1 is not a storage account key")
    except Exception as error:
        status = f" HTTP {error.code}" if isinstance(error, urllib.error.HTTPError) else ""
        if isinstance(error, urllib.error.HTTPError):
            error.close()
        elif isinstance(error, azure.InventoryError):
            match = re.search(r"\bHTTP ([0-9]{3})\b", str(error))
            if match:
                status = " HTTP " + match[1]
        elif isinstance(error, DiscoveryError):
            status = "; " + str(error)
        raise ValueError(f"Could not obtain lead storage key1 automatically ({phase}{status}). Verify AZURE_VMLAB credentials, "
                         "account discovery/read permissions and Microsoft.Storage/storageAccounts/listKeys/action; "
                         "no inline key fallback or marketplace write performed.") from None
    value = f"DefaultEndpointsProtocol=https;AccountName={account['name']};AccountKey={key};EndpointSuffix={account['endpointSuffix']}"
    return value, {"leadDestination": "table", "storageAccountName": account["name"], "storageKeyName": account["keyName"],
                   "storageResourceIdHash": digest(resource_id.lower()), "connectionStringHash": digest(value),
                   "storageAccountPropertiesVerified": properties_verified}


def resource(tree, connection_string):
    """Replace prior destination configuration, preserving only the durable ID."""
    from .azure_draft_setup import resource as select
    from .azure_draft_update import kind
    config = metadata()["storageAccount"]
    prefix = f"DefaultEndpointsProtocol=https;AccountName={config['name']};AccountKey="
    suffix = ";EndpointSuffix=" + config["endpointSuffix"]
    if (not isinstance(connection_string, str) or not connection_string.startswith(prefix)
            or not connection_string.endswith(suffix)
            or not re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", connection_string[len(prefix):-len(suffix)])):
        raise ValueError("lead connection requires the runtime-fetched account/key; masked or inline metadata is not accepted")
    try:
        if len(base64.b64decode(connection_string[len(prefix):-len(suffix)], validate=True)) != 64:
            raise ValueError("invalid key size")
    except ValueError:
        raise ValueError("lead connection contains an invalid storage key") from None
    rows = [row for row in tree["resources"] if kind(row) == "customer-leads"]
    if len(rows) > 1:
        raise ValueError("duplicate customer leads resources")
    result = {"$schema": draft.schema("customer-leads"), "product": tree["root"], "leadDestination": "table",
              "tableLeadConfiguration": {"storageAccountConnectionString": connection_string}}
    if rows:
        result["id"] = select(tree, "customer-leads")["id"]
        owned = "customer-leads/" + tree["root"].split("/", 1)[1]
        if not isinstance(result["id"], str) or not (result["id"] == owned or result["id"].startswith(owned + "/")):
            raise ValueError("customer leads resource belongs to another product")
    return result
