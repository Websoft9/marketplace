from __future__ import annotations

import json
import uuid
import fcntl
import re
from functools import wraps
from pathlib import Path

import click

from .. import azure_draft, azure_draft_setup, azure_draft_plan, azure_draft_update, azure_market, catalog_data, catalog_file
from ..marketplace import CATALOG_URL, VERSIONS_URL
from ..offer import ROOT, digest


def guarded_submission(function):
    """Share the offer lock/history across legacy creation and configuration stages."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        if not kwargs.get("submit"):
            return function(*args, **kwargs)
        external = kwargs["offer_id"]
        if not azure_draft.OFFER_ID.fullmatch(external):
            raise click.ClickException("invalid offer id")
        directory = ROOT / "data/.work/azure-vmlab"
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / f"{external}-update.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise click.ClickException("another offer write is in progress") from None
            try:
                own_stage = {"create_command": "receipt", "complete_command": "setup-receipt",
                             "configure_plan_command": "plan-receipt", "refine_plan_command": "refinement-receipt"}[function.__name__]
                if (directory / f"{external}-{own_stage}.json").exists():
                    raise ValueError("receipt already exists; inspect status; never replay this stage")
                paths = list(directory.glob(f"{external}-action-*.json"))
                paths += list(directory.glob(f"{external}-update-*.json"))
                paths += [directory / f"{external}-{stage}.json" for stage in
                          ("receipt", "setup-receipt", "plan-receipt", "refinement-receipt")]
                token = None
                for path in paths:
                    if not path.exists():
                        continue
                    record = json.loads(path.read_text())
                    if record.get("requestState") == "not-submitted":
                        continue
                    if not record.get("jobId"):
                        raise ValueError("prior offer write outcome unknown; inspect its receipt before another write")
                    token = token or azure_market._access_token(60, "azure-vmlab")
                    state = azure_draft_plan.read_status(record["jobId"], token)
                    if state.get("jobStatus") != "completed" or state.get("jobResult") not in {"succeeded", "failed"}:
                        raise ValueError("prior offer write is still running; inspect status before another write")
                return function(*args, **kwargs)
            except (ValueError, OSError, azure_market.InventoryError) as error:
                raise click.ClickException(str(error)) from None
    return wrapped


@click.group("azure-draft")
def azure_draft_command():
    """Create/configure VMLab VM drafts; never publish or upload VM images."""


@azure_draft_command.command("create")
@click.option("--app", required=True, help="One application ID in the published catalog.")
@click.option("--offer-id", required=True, help="Exactly 8 lowercase letters or digits; immutable after creation.")
@click.option("--catalog", default=CATALOG_URL, metavar="SOURCE", help="Published catalog URL or local JSON.")
@click.option("--versions", default=VERSIONS_URL, metavar="SOURCE", help="Application/Websoft9 version source URL or local JSON.")
@click.option("--websoft9-version", default=None, help="Explicit Console release included in the image; overrides the versions source.")
@click.option("--submit", is_flag=True, help="Create the draft in VMLab Partner Center. Otherwise render locally only.")
@guarded_submission
def create_command(app, offer_id, catalog, versions, websoft9_version, submit):
    try:
        _, by_id = catalog_data.load_catalog(catalog)
        if app not in by_id:
            raise ValueError(f"application {app!r} is not in the catalog")
        version_map = catalog_data.load_versions(versions)
        platform_versions = version_map.get("websoft9", [])
        platform_version = next((v for v in platform_versions if v.casefold() != "latest" and azure_draft.is_community_version(v)), "")
        if websoft9_version is not None:
            if not websoft9_version.strip() or websoft9_version != websoft9_version.strip() or websoft9_version.casefold() == "latest":
                raise ValueError("Websoft9 version must be an explicit non-empty release without surrounding whitespace")
            platform_version = websoft9_version
        payload = azure_draft.build(
            by_id[app], offer_id,
            version_options=azure_draft_update.explicit_versions(version_map.get(app, [])),
            websoft9_version=platform_version)
        path = ROOT / "data" / ".work" / "azure-vmlab" / f"{offer_id}-draft.json"
        receipt_path = path.with_name(f"{offer_id}-receipt.json")
        if receipt_path.exists():
            raise ValueError("receipt already exists; use azure-draft status; do not submit again")
        text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        old = catalog_file.read_bytes(path)
        if old is not None and old != text.encode():
            raise ValueError("local draft differs; refusing to overwrite it")
        if old is None:
            catalog_file.replace(path, text, expected=None)
        result = {"platform": "azure-vmlab", "app": app, "offerId": offer_id,
                  "payloadPath": str(path), "payloadHash": digest(payload), "submitted": False}
        if submit:
            token = azure_market._access_token(60, "azure-vmlab")
            azure_draft.preflight(token, offer_id)
            # Persist intent before the POST. A crash/timeout must not cause a blind repeat.
            result["requestState"] = "prepared-outcome-unknown"
            receipt_text = json.dumps(result, indent=2) + "\n"
            catalog_file.replace(receipt_path, receipt_text, expected=None)
            response = azure_draft.post_configure(payload, token)
            result.update(response)
            result.update({"submitted": True, "requestState": "accepted"})
            catalog_file.replace(receipt_path, json.dumps(result, indent=2) + "\n",
                                 expected=receipt_text.encode())
            result["receiptPath"] = str(receipt_path)
        click.echo(json.dumps(result, indent=2))
    except (ValueError, OSError, azure_market.InventoryError) as error:
        raise click.ClickException(str(error)) from None


@azure_draft_command.command("update")
@click.option("--app", required=True, help="Application ID matching the existing offer.")
@click.option("--offer-id", required=True, help="Existing, never-published VM draft ID.")
@click.option("--catalog", default=CATALOG_URL, metavar="SOURCE", help="Published catalog URL or local JSON.")
@click.option("--versions", default=VERSIONS_URL, metavar="SOURCE", help="Explicit application versions; latest is excluded.")
@click.option("--submit", is_flag=True, help="Save draft copy and version plans; never publish.")
def update_command(app, offer_id, catalog, versions, submit):
    """Refresh copy and explicitly matched existing plans; never add or delete plans."""
    lock = None
    try:
        if not azure_draft.OFFER_ID.fullmatch(offer_id):
            raise ValueError("invalid offer id")
        directory = ROOT / "data" / ".work" / "azure-vmlab"
        if submit:
            directory.mkdir(parents=True, exist_ok=True)
            lock = (directory / f"{offer_id}-update.lock").open("a")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("another draft update is in progress") from None
        # A new operation must not conceal a prior timed-out or unverified write.
        for path in directory.glob(f"{offer_id}-update-*.json"):
            if not re.fullmatch(re.escape(offer_id) + r"-update-[0-9a-f]{32}\.json", path.name):
                continue
            previous = json.loads(path.read_text())
            if not previous.get("resourceFieldsVerified") and previous.get("requestState") != "not-submitted":
                raise ValueError("unverified update receipt exists; use update-status before updating again")
        _, by_id = catalog_data.load_catalog(catalog)
        if app not in by_id:
            raise ValueError(f"application {app!r} is not in the catalog")
        values = azure_draft_update.explicit_versions(catalog_data.load_versions(versions).get(app, []))
        token = azure_market._access_token(60, "azure-vmlab")
        context = azure_draft_update.UpdateContext()
        tree, payload, metadata = azure_draft_update.prepare(offer_id, by_id[app], values, token, context=context)
        azure_draft_update.validate(payload, tree, by_id[app], values, offer_id)
        azure_draft_setup.validate_current_schemas(payload, documents=context.schemas)
        if submit:
            path = directory / f"{offer_id}-update-{uuid.uuid4().hex}.json"
            record = {**metadata, "requestState": "prepared-outcome-unknown",
                      "verificationExpectations": azure_draft_update.expectations(payload, tree)}
            text = json.dumps(record, indent=2) + "\n"
            catalog_file.replace(path, text, expected=None)
            try:
                response = azure_draft_update.post(payload, tree, by_id[app], values, offer_id, token, context=context)
            except azure_draft_update.PreflightError:
                record["requestState"] = "not-submitted"
                catalog_file.replace(path, json.dumps(record, indent=2) + "\n", expected=text.encode())
                raise
            record.update(response)
            record["requestState"] = "accepted"
            catalog_file.replace(path, json.dumps(record, indent=2) + "\n", expected=text.encode())
            metadata.update({**response, "submitted": True, "receiptPath": str(path)})
        else:
            metadata["submitted"] = False
        click.echo(json.dumps(metadata, indent=2))
    except (ValueError, OSError, azure_market.InventoryError) as error:
        raise click.ClickException(str(error)) from None
    finally:
        if lock is not None:
            lock.close()


@azure_draft_command.command("update-status")
@click.option("--offer-id", required=True, help="Offer ID used by update.")
@click.option("--receipt", required=True, type=click.Path(path_type=Path, exists=True), help="Sanitized receipt from update.")
def update_status_command(offer_id, receipt):
    """Read job status once and verify all requested and preserved resource fields."""
    try:
        old = receipt.read_bytes()
        record = json.loads(old)
        if (not azure_draft.OFFER_ID.fullmatch(offer_id) or record.get("platform") != "azure-vmlab"
                or record.get("offerId") != offer_id):
            raise ValueError("update receipt identity mismatch")
        if not record.get("jobId"):
            raise ValueError("update outcome is unknown; inspect Partner Center before retrying")
        token = azure_market._access_token(60, "azure-vmlab")
        status = azure_draft_update.verify(record, token)
        record.update(status)
        catalog_file.replace(receipt, json.dumps(record, indent=2) + "\n", expected=old)
        click.echo(json.dumps({k: v for k, v in record.items() if k != "verificationExpectations"}, indent=2))
    except (ValueError, OSError, azure_market.InventoryError) as error:
        raise click.ClickException(str(error)) from None


@azure_draft_command.command("complete")
@click.option("--app", required=True, help="Application matching the existing draft.")
@click.option("--catalog", default=CATALOG_URL)
@click.option("--versions", default=VERSIONS_URL)
@click.option("--offer-id", required=True, help="Existing, never-published VM draft ID.")
@click.option("--submit", is_flag=True, help="Save draft setup. Without this flag only inspect and validate.")
@guarded_submission
def complete_command(app, catalog, versions, offer_id, submit):
    """Set template terms, categories, vendor contacts/audience, logos and plan overview."""
    try:
        if not azure_draft.OFFER_ID.fullmatch(offer_id):
            raise ValueError("invalid offer id")
        path = ROOT / "data" / ".work" / "azure-vmlab" / f"{offer_id}-setup-receipt.json"
        if path.exists():
            raise ValueError("setup receipt already exists; use complete-status before any further action")
        token = azure_market._access_token(60, "azure-vmlab")
        _, applications = catalog_data.load_catalog(catalog)
        if app not in applications:
            raise ValueError("application is not in the catalog")
        payload, metadata = azure_draft_setup.prepare(offer_id, token, item=applications[app],
                                                    values=catalog_data.load_versions(versions).get(app, []))
        if submit:
            record = {**metadata, "requestState": "prepared-outcome-unknown",
                      "verificationExpectations": azure_draft_setup.verification_expectations(payload)}
            text = json.dumps(record, indent=2) + "\n"
            catalog_file.replace(path, text, expected=None)
            response = azure_draft_setup.post(payload, token, offer_id=offer_id, snapshot_hash=metadata.get("snapshotHash"))
            record.update(response)
            record["requestState"] = "accepted"
            catalog_file.replace(path, json.dumps(record, indent=2) + "\n", expected=text.encode())
            metadata.update(response)
            metadata.update({"submitted": True, "receiptPath": str(path)})
        else:
            metadata["submitted"] = False
        click.echo(json.dumps(metadata, indent=2))
    except (ValueError, OSError, azure_market.InventoryError) as error:
        raise click.ClickException(str(error)) from None


@azure_draft_command.command("complete-status")
@click.option("--offer-id", required=True, help="Offer ID used by complete.")
def complete_status_command(offer_id):
    """Verify saved draft setup without exposing copied private fields."""
    try:
        if not azure_draft.OFFER_ID.fullmatch(offer_id):
            raise ValueError("invalid offer id")
        if (ROOT / "data" / ".work" / "azure-vmlab" / f"{offer_id}-plan-receipt.json").exists():
            raise ValueError("setup snapshot has a subsequent plan change; use configure-plan-status")
        path = ROOT / "data" / ".work" / "azure-vmlab" / f"{offer_id}-setup-receipt.json"
        old = path.read_bytes()
        record = json.loads(old)
        if record.get("platform") != "azure-vmlab" or record.get("offerId") != offer_id:
            raise ValueError("setup receipt identity mismatch")
        if not record.get("jobId"):
            raise ValueError("setup outcome is unknown; inspect Partner Center before any retry")
        token = azure_market._access_token(60, "azure-vmlab")
        status = azure_draft_setup.verify(record["jobId"], record["productId"],
                                         record["verificationExpectations"], token,
                                         source_sha256=record["logoSourceSha256"])
        record.update(status)
        catalog_file.replace(path, json.dumps(record, indent=2) + "\n", expected=old)
        click.echo(json.dumps({k: v for k, v in record.items() if k != "verificationExpectations"}, indent=2))
    except (ValueError, OSError, azure_market.InventoryError) as error:
        raise click.ClickException(str(error)) from None


@azure_draft_command.command("status")
@click.option("--offer-id", required=True, help="The 8-character offer ID used by create.")
def status_command(offer_id):
    try:
        if not azure_draft.OFFER_ID.fullmatch(offer_id):
            raise ValueError("invalid offer id")
        directory = ROOT / "data" / ".work" / "azure-vmlab"
        if (directory / f"{offer_id}-plan-receipt.json").exists():
            raise ValueError("initial copy has a subsequent plan change; use configure-plan-status")
        receipt_path = directory / f"{offer_id}-receipt.json"
        old = receipt_path.read_bytes()
        receipt = json.loads(old)
        payload = json.loads((directory / f"{offer_id}-draft.json").read_text(encoding="utf-8"))
        azure_draft.validate_payload(payload)
        if (receipt.get("platform") != "azure-vmlab" or receipt.get("offerId") != offer_id
                or receipt.get("payloadHash") != digest(payload)
                or payload["resources"][0]["identity"]["externalId"] != offer_id):
            raise ValueError("receipt/payload identity or hash mismatch")
        if not receipt.get("jobId"):
            raise ValueError("request outcome is unknown; inspect the offer in Partner Center before any retry")
        token = azure_market._access_token(60, "azure-vmlab")
        status = azure_draft.inspect_job(receipt["jobId"], offer_id, token, payload)
        receipt.update(status)
        catalog_file.replace(receipt_path, json.dumps(receipt, indent=2) + "\n", expected=old)
        click.echo(json.dumps(receipt, indent=2))
    except (ValueError, OSError, azure_market.InventoryError) as error:
        raise click.ClickException(str(error)) from None


@azure_draft_command.command("configure-plan")
@click.option("--offer-id", required=True, help="Existing unpublished VM offer ID.")
@click.option("--submit", is_flag=True, help="Save the requested price, trial, reservations, CSP and technical draft settings.")
@guarded_submission
def configure_plan_command(offer_id, submit):
    """Configure the standard plan without publishing or adding VM image versions."""
    try:
        if not azure_draft.OFFER_ID.fullmatch(offer_id):
            raise ValueError("invalid offer id")
        path = ROOT / "data" / ".work" / "azure-vmlab" / f"{offer_id}-plan-receipt.json"
        if path.exists():
            raise ValueError("plan receipt already exists; use configure-plan-status before further action")
        token = azure_market._access_token(60, "azure-vmlab")
        payload, metadata = azure_draft_plan.prepare(offer_id, token)
        if submit:
            record = {**metadata, "requestState": "prepared-outcome-unknown",
                      "verificationExpectations": azure_draft_setup.verification_expectations(payload)}
            text = json.dumps(record, indent=2) + "\n"
            catalog_file.replace(path, text, expected=None)
            response = azure_draft_plan.post(payload, token)
            record.update(response)
            record["requestState"] = "accepted"
            catalog_file.replace(path, json.dumps(record, indent=2) + "\n", expected=text.encode())
            metadata.update(response)
            metadata.update({"submitted": True, "receiptPath": str(path)})
        else:
            metadata["submitted"] = False
        click.echo(json.dumps(metadata, indent=2))
    except (ValueError, OSError, azure_market.InventoryError) as error:
        raise click.ClickException(str(error)) from None


@azure_draft_command.command("configure-plan-status")
@click.option("--offer-id", required=True, help="Offer ID used by configure-plan.")
def configure_plan_status_command(offer_id):
    """Verify saved prices and technical settings without exposing contacts."""
    try:
        if not azure_draft.OFFER_ID.fullmatch(offer_id):
            raise ValueError("invalid offer id")
        if (ROOT / "data" / ".work" / "azure-vmlab" / f"{offer_id}-refinement-receipt.json").exists():
            raise ValueError("plan snapshot has a subsequent refinement; use refine-plan-status")
        path = ROOT / "data" / ".work" / "azure-vmlab" / f"{offer_id}-plan-receipt.json"
        old = path.read_bytes()
        record = json.loads(old)
        if record.get("platform") != "azure-vmlab" or record.get("offerId") != offer_id:
            raise ValueError("plan receipt identity mismatch")
        if not record.get("jobId"):
            raise ValueError("plan outcome is unknown; inspect Partner Center before retrying")
        token = azure_market._access_token(60, "azure-vmlab")
        status = azure_draft_plan.verify(record["jobId"], record["productId"], record["verificationExpectations"], token)
        record.update(status)
        catalog_file.replace(path, json.dumps(record, indent=2) + "\n", expected=old)
        click.echo(json.dumps({k: v for k, v in record.items() if k != "verificationExpectations"}, indent=2))
    except (ValueError, OSError, azure_market.InventoryError) as error:
        raise click.ClickException(str(error)) from None


@azure_draft_command.command("refine-plan")
@click.option("--offer-id", required=True)
@click.option("--submit", is_flag=True, help="Save only the approved v7 size recommendations and CSP opt-in.")
@guarded_submission
def refine_plan_command(offer_id, submit):
    """Refine an inspected plan without retrying the previous configuration."""
    try:
        if not azure_draft.OFFER_ID.fullmatch(offer_id):
            raise ValueError("invalid offer id")
        directory = ROOT / "data" / ".work" / "azure-vmlab"
        path = directory / f"{offer_id}-refinement-receipt.json"
        if path.exists():
            raise ValueError("refinement receipt exists; use refine-plan-status; do not resubmit")
        previous = json.loads((directory / f"{offer_id}-plan-receipt.json").read_bytes())
        if previous.get("platform") != "azure-vmlab" or previous.get("offerId") != offer_id or not previous.get("jobId"):
            raise ValueError("previous plan receipt identity or outcome is invalid")
        token = azure_market._access_token(60, "azure-vmlab")
        status = azure_draft_plan.verify(previous["jobId"], previous["productId"], previous["verificationExpectations"], token)
        if not status.get("planConfigurationVerified"):
            raise ValueError("previous job is not complete and its saved fields are not verified")
        tree = azure_draft_plan.get_target(offer_id, token)
        if tree["root"] != previous["productId"]:
            raise ValueError("refinement target differs from previous plan")
        payload = azure_draft_plan.build_refinement(tree)
        azure_draft_setup.validate_current_schemas(payload)
        expectations = azure_draft_setup.verification_expectations(payload)
        kinds = {e["selector"]["resource"] for e in expectations}
        expectations += [e for e in previous["verificationExpectations"] if e["selector"]["resource"] not in kinds]
        metadata = {"platform": "azure-vmlab", "offerId": offer_id, "productId": tree["root"],
                    "planId": "standard", "payloadHash": digest(payload), "previousJobId": previous["jobId"],
                    "securityType": azure_draft_plan.plan_settings()["securityType"],
                    "recommendedVmSizes": azure_draft_plan.plan_settings()["recommendedVmSizes"],
                    "resellerChannelState": azure_draft_plan.read_json(azure_draft.TEMPLATE)["resellConfiguration"]["resellerChannelState"],
                    "vmImageVersionsIncluded": 0,
                    "imageCapabilitiesVerified": False, "submitted": False}
        if submit:
            record = {**metadata, "requestState": "prepared-outcome-unknown", "verificationExpectations": expectations}
            text = json.dumps(record, indent=2) + "\n"
            catalog_file.replace(path, text, expected=None)
            response = azure_draft_plan.post_refinement(payload, tree, token)
            record.update({**response, "requestState": "accepted", "submitted": True})
            catalog_file.replace(path, json.dumps(record, indent=2) + "\n", expected=text.encode())
            metadata.update({**response, "submitted": True, "receiptPath": str(path)})
        click.echo(json.dumps(metadata, indent=2))
    except (ValueError, OSError, azure_market.InventoryError) as error:
        raise click.ClickException(str(error)) from None


@azure_draft_command.command("refine-plan-status")
@click.option("--offer-id", required=True)
def refine_plan_status_command(offer_id):
    """Verify refined settings and preserved pricing/listing fields."""
    try:
        if not azure_draft.OFFER_ID.fullmatch(offer_id):
            raise ValueError("invalid offer id")
        path = ROOT / "data" / ".work" / "azure-vmlab" / f"{offer_id}-refinement-receipt.json"
        old = path.read_bytes()
        record = json.loads(old)
        if record.get("platform") != "azure-vmlab" or record.get("offerId") != offer_id or not record.get("jobId"):
            raise ValueError("refinement identity or outcome unknown; inspect Partner Center before retrying")
        token = azure_market._access_token(60, "azure-vmlab")
        record.update(azure_draft_plan.verify(record["jobId"], record["productId"], record["verificationExpectations"], token))
        catalog_file.replace(path, json.dumps(record, indent=2) + "\n", expected=old)
        click.echo(json.dumps({k: v for k, v in record.items() if k != "verificationExpectations"}, indent=2))
    except (ValueError, OSError, azure_market.InventoryError) as error:
        raise click.ClickException(str(error)) from None
