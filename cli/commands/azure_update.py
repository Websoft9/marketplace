"""Action-facing plan/apply commands for existing VMLab offers."""

from __future__ import annotations

import fcntl
import json
import re
import time
from contextlib import ExitStack
from pathlib import Path

import click

from .. import azure_offer_update as service, azure_market, catalog_data, catalog_file, offer_resolve, azure_submission_state
from ..marketplace import CATALOG_URL, VERSIONS_URL
from ..marketplace import load_json
from ..offer import ROOT, load_special_cases


# A completed configure job may need a moment for read-back to reflect edits.
# Do not spend the full wait budget on a deterministic field mismatch.
READBACK_GRACE_SECONDS = 30


def single_app(_ctx, _param, value):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", value or ""):
        raise click.BadParameter("exactly one application id is required")
    return value


def inputs(fn):
    for option in (
        click.option("--app", required=True, callback=single_app),
        click.option("--catalog", required=True, metavar="SOURCE"),
        click.option("--versions", default=VERSIONS_URL, metavar="SOURCE"),
        click.option("--product-catalog", default=CATALOG_URL, metavar="SOURCE"),
        click.option("--update-type", type=click.Choice(service.MODES), default="Product information",
                     help="Both choices refresh offer configuration; published plans use filtered version selection."),
    ):
        fn = option(fn)
    return fn


def sources(app, catalog, versions, product_catalog):
    _, items = catalog_data.load_catalog(catalog)
    if app not in items:
        raise ValueError("application is not in the pulled catalog")
    identities = offer_resolve.load_identities(product_catalog, load_special_cases())
    if app not in identities:
        raise ValueError("application is not in the identity catalog")
    values = service.updates.explicit_versions(catalog_data.load_versions(versions).get(app, []))
    return items[app], values, identities


def declared_multi_offers(app):
    return (load_special_cases().get(app) or {}).get("multiOffers")


@click.group("azure-update")
def azure_update_command():
    """Update existing VMLab offers, including drafts; never publish."""


@azure_update_command.command("snapshot-identities")
@click.option("--source", default=CATALOG_URL)
@click.option("--output", required=True, type=click.Path(dir_okay=False, path_type=Path))
def snapshot_command(source, output):
    """Snapshot public identity fields so approval and apply use the same catalog."""
    try:
        rows = load_json(source)
        rows = [{"key": row["key"], "trademark": row.get("trademark")} for row in rows]
        text = json.dumps(rows, indent=2, ensure_ascii=False) + "\n"
        # Validate the exact snapshot, not a second live read of the source.
        import tempfile
        with tempfile.TemporaryDirectory(dir="/tmp/opencode") as directory:
            path = Path(directory) / "identities.json"
            path.write_text(text)
            offer_resolve.load_identities(str(path), load_special_cases())
        catalog_file.replace(output, text, expected=catalog_file.read_bytes(output))
    except (ValueError, OSError) as error:
        raise click.ClickException(str(error)) from None


@azure_update_command.command("plan")
@inputs
@click.option("--code", "--offer-id", default=None, help="Explicit offer ID (required for drafts) or VMLab publisher code.")
@click.option("--label", "--offer", "label", default=None, metavar="LABEL",
              help="Force one non-OS copy label (for example Multisite) or base/Remove label. "
                   "Operating-system labels are not supported for Azure.")
@click.option("--output", required=True, type=click.Path(dir_okay=False, path_type=Path))
def plan_command(app, catalog, versions, product_catalog, update_type, code, label, output):
    try:
        if code:
            service.offer_id(code)
        item, values, identities = sources(app, catalog, versions, product_catalog)
        multi_offers = declared_multi_offers(app)
        service.label_value(item, label, multi_offers)
        token = azure_market._access_token(60, "azure-vmlab")
        plan, _ = service.prepare(item, values, identities, update_type, token, code,
                                  label=label, multi_offers=multi_offers)
        catalog_file.replace(output, json.dumps(plan, indent=2, ensure_ascii=False) + "\n",
                             expected=catalog_file.read_bytes(output))
        click.echo(json.dumps({"planHash": plan["planHash"], "targets": len(plan["targets"]), "submitted": False}))
    except (ValueError, OSError, azure_market.InventoryError) as error:
        raise click.ClickException(str(error)) from None


@azure_update_command.command("report")
@click.option("--input", "input_path", required=True, type=click.Path(exists=True, dir_okay=False, path_type=Path))
def report_command(input_path):
    try:
        plan = json.loads(input_path.read_text())
        click.echo(service.markdown(plan), nl=False)
    except (ValueError, OSError, KeyError, TypeError) as error:
        raise click.ClickException(f"invalid Azure plan report ({type(error).__name__})") from None


@azure_update_command.command("apply")
@inputs
@click.option("--plan", "plan_path", required=True, type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--approve-plan-hash", required=True)
@click.option("--output", required=True, type=click.Path(dir_okay=False, path_type=Path), help="Sanitized receipt for this execution.")
def apply_command(app, catalog, versions, product_catalog, update_type, plan_path, approve_plan_hash, output):
    try:
        item, values, identities = sources(app, catalog, versions, product_catalog)
        plan = json.loads(plan_path.read_text())
        service.validate_plan(plan, approve_plan_hash, item, values, identities, update_type)
        result = {"platform": "azure-vmlab", "app": app, "planHash": plan["planHash"],
                  "publicationRequested": False, "status": "NOT_SUBMITTED", "targets": []}
        previous = catalog_file.read_bytes(output)

        def persist():
            nonlocal previous
            text = json.dumps(result, indent=2) + "\n"
            catalog_file.replace(output, text, expected=previous)
            previous = text.encode()

        token = azure_market._access_token(60, "azure-vmlab")
        with ExitStack() as stack:
            directory = ROOT / "data/.work/azure-vmlab"
            directory.mkdir(parents=True, exist_ok=True)
            for target_row in sorted(plan["targets"], key=lambda row: row["offerId"]):
                external = service.offer_id(target_row["offerId"])
                lock = stack.enter_context((directory / f"{external}-update.lock").open("a"))
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise ValueError("another offer update is in progress") from None
            persist()  # Replace an old output with this execution, before preparation.
            fresh, payloads = service.prepare(item, values, identities, update_type, token, plan.get("explicitCode"),
                                              label=plan.get("label"),
                                              multi_offers=declared_multi_offers(app))
            if fresh.get("label") != plan.get("label"):
                raise ValueError("reviewed label changed since planning; no write performed")
            if [row["offerId"] for row in fresh["targets"]] != [row["offerId"] for row in plan["targets"]]:
                raise ValueError("offer target set changed since review; no write performed")
            for reviewed, current in zip(plan["targets"], fresh["targets"]):
                service.validate_overwrite(reviewed, current)
            result["status"] = "PREPARED"
            for reviewed, target_row, payload in zip(plan["targets"], fresh["targets"], payloads):
                try:
                    tree, state, _, _ = service.target(target_row["offerId"], token, include_plan_evidence=True)
                    if state != reviewed["publicationState"] or tree["root"] != reviewed["productId"]:
                        raise ValueError("offer identity or write scope changed")
                    if (service.updates.snapshot(tree) != target_row["snapshotHash"]
                            or (state == "published" and service.selection.EVIDENCE_KEY in tree)):
                        # Draft drift is expected: rebuild over the latest resource
                        # IDs/preserved fields, rather than replaying stale data.
                        target_row, payload = service.prepare_offer(
                            tree, state, reviewed["offerId"], item, values, update_type,
                            label=plan.get("label"))
                        service.validate_overwrite(reviewed, target_row)
                except (ValueError, azure_market.InventoryError) as error:
                    result["status"] = "PARTIAL" if result["targets"] else "NOT_SUBMITTED"
                    result["failedOfferId"] = target_row["offerId"]
                    result["failureCode"] = ("approved-overwrite-changed"
                                             if "approved overwrite content changed" in str(error)
                                             else "recheck-failed")
                    persist()
                    click.echo(json.dumps(result, indent=2))
                    raise click.ClickException("offer recheck failed before submission; remaining writes stopped") from None
                record = {"offerId": target_row["offerId"], "productId": target_row["productId"],
                          "publicationState": state, "payloadHash": target_row["payloadHash"],
                          "planHash": plan["planHash"], "platform": "azure-vmlab",
                          "verificationExpectations": service.verification_expectations(payload, tree),
                          "customerLeads": target_row.get("customerLeads"),
                           "planStructure": target_row.get("planStructure", {}),
                           "planSelectionHash": target_row.get("planSelectionHash"),
                          "categorySource": target_row.get("categorySource"),
                          "requestState": "prepared-outcome-unknown"}
                result["targets"].append(record)
                persist()  # Current execution receipt, not a future execution gate.
                try:
                    response = service.draft._post_validated(payload, token)
                except ValueError:
                    result["status"] = "OUTCOME_UNKNOWN"
                    persist()
                    click.echo(json.dumps(result, indent=2))
                    raise click.ClickException("configure outcome is uncertain; this execution is not confirmed; see its receipt") from None
                record.update({**response, "requestState": "accepted"})
                persist()
            result["status"] = "SUBMITTED"
            result["planStructureAdjustmentRequired"] = any(
                row.get("planStructure", {}).get("structureAdjustmentRequired") for row in result["targets"])
            persist()
            click.echo(json.dumps(result, indent=2))
    except (ValueError, OSError, azure_market.InventoryError) as error:
        raise click.ClickException(str(error)) from None


@azure_update_command.command("status")
@click.option("--receipt", required=True, type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--github-state", is_flag=True, help="Legacy opt-in diagnostics for archived state-branch records only.")
@click.option("--job-id", default=None, help="Reconcile one unknown target using its manually inspected configure job ID.")
@click.option("--approve-plan-hash", default=None, help="Required when attaching a job ID to an unknown outcome.")
@click.option("--wait-seconds", type=click.IntRange(0, 1200), default=0,
              help="Bounded wait for this execution; pending at the deadline returns failure.")
@click.option("--best-effort", is_flag=True,
              help="Exit 0 when the accepted request is pending or reads are unconfirmed; real validation failures still fail.")
def status_command(receipt, github_state, job_id, approve_plan_hash, wait_seconds, best_effort):
    """Read configure status and verify edited/preserved fields; never submit."""
    try:
        old = receipt.read_bytes()
        result = json.loads(old)
        if (result.get("platform") != "azure-vmlab" or not result.get("targets")
                or not re.fullmatch(r"[0-9a-f]{64}", str(result.get("planHash", "")))):
            raise ValueError("invalid Azure submission receipt")
        if job_id and (len(result["targets"]) != 1 or approve_plan_hash != result.get("planHash")):
            raise ValueError("job reconciliation requires one target and explicit approval of its plan hash")
        if job_id and not service.draft.JOB_ID.fullmatch(job_id):
            raise ValueError("invalid configure job ID")
        remote = azure_submission_state.GitHubState() if github_state else None
        if remote:
            remote.load()
        token = azure_market._access_token(60, "azure-vmlab")
        deadline = time.monotonic() + wait_seconds

        def fields_verified(checked):
            return bool(checked.get("resourceFieldsVerified") or (
                checked.get("nonSecretFieldsVerified") and checked.get("maskedSecretFields")))

        records = []
        transient_reads = (azure_market.InventoryError, service.pricing.StatusReadError)
        for record in result["targets"]:
            # v1 receipts stored planHash only on the envelope. They can still
            # establish terminal job state, but cannot prove fields without hashes.
            if "planHash" not in record:
                record = {**record, "planHash": result["planHash"]}
            if record.get("planHash") != result.get("planHash"):
                raise ValueError("receipt target plan identity differs")
            if job_id:
                if record.get("jobId") and record["jobId"] != job_id:
                    raise ValueError("cannot replace an accepted job ID")
                detail = azure_market._request_json(azure_market.API_BASE + f"/configure/{job_id}?$version=" + azure_market.API_VERSION,
                                                    timeout=60, token=token, context="Verify reconciled configure job")
                products = [row for row in detail.get("resources", []) if row.get("id") == record["productId"]
                            and row.get("identity") == {"externalId": record["offerId"]}]
                if len(products) != 1:
                    raise ValueError("reconciled job does not identify this product")
                record = {**record, "jobId": job_id, "requestState": "accepted"}
            checked, deferred = None, None
            completed_since = None
            while True:
                now = time.monotonic()
                if wait_seconds and now >= deadline:
                    if checked is None:
                        deferred = "verification-read-failed"
                    elif checked.get("jobStatus") != "completed":
                        deferred = "job-not-finished"
                    else:
                        deferred = "fields-not-verified"
                    break
                # Reads are idempotent: bound each attempt and retry within the budget.
                remaining = max(1, int(min(60, deadline - now))) if wait_seconds else 60
                try:
                    checked = service.verify_record(record, token, timeout=max(5, min(60, remaining // 3 or 5)))
                    deferred = None
                except transient_reads:
                    if not wait_seconds:
                        raise
                    checked, deferred = None, "verification-read-failed"
                if checked is not None:
                    if checked.get("jobStatus") != "completed":
                        completed_since = None
                    else:
                        completed_since = now if completed_since is None else completed_since
                        if fields_verified(checked):
                            break
                        # A failed/cancelled job without the image-only exception is
                        # terminal. A completed success, or the image exception, gets
                        # a short read-back grace before an unmatched field is final.
                        terminal = checked.get("jobResult") != "succeeded" and not checked.get(
                            "onlyImagePrerequisitesFailed")
                        if terminal or not wait_seconds or now - completed_since >= READBACK_GRACE_SECONDS:
                            break
                if not wait_seconds:
                    break
                time.sleep(min(10, max(0, deadline - time.monotonic())))
            if deferred:
                checked = {**(checked or record), "verificationDeferred": True,
                           "verificationReason": deferred}
            records.append(checked)
            if remote:
                remote.save(record["offerId"], checked)
        result["targets"] = records
        result["verificationDeferred"] = any(row.get("verificationDeferred") for row in records)
        result["planStructureAdjustmentRequired"] = any(
            row.get("planStructure", {}).get("structureAdjustmentRequired") for row in records)
        if result["verificationDeferred"] or any(row.get("jobStatus") != "completed" for row in records):
            result["status"] = "PENDING"
        elif all(row.get("draftSavedImageRequired") or (
                row.get("jobValidationPassed") and (row.get("resourceFieldsVerified") or (
                    row.get("nonSecretFieldsVerified") and row.get("maskedSecretFields")))) for row in records) and any(
                row.get("draftSavedImageRequired") for row in records):
            result["status"] = "DRAFT_SAVED_IMAGE_REQUIRED"
            result["publicationReady"] = False
        elif all(row.get("jobValidationPassed") and row.get("nonSecretFieldsVerified") for row in records) and any(
                row.get("maskedSecretFields") for row in records):
            result["status"] = "VERIFIED_WITH_MASKED_SECRETS"
        else:
            result["status"] = "VERIFIED" if all(row.get("resourceFieldsVerified") and row.get("jobValidationPassed")
                                                 for row in records) else "REVIEW_REQUIRED"
        catalog_file.replace(receipt, json.dumps(result, indent=2) + "\n", expected=old)
        click.echo(json.dumps({**result, "targets": [{key: value for key, value in row.items()
                                                    if key != "verificationExpectations"} for row in records]}, indent=2))
        if result["status"] == "REVIEW_REQUIRED":
            raise click.ClickException("configure completed but business validation or field verification failed; "
                                        "inspect this execution's receipt")
        if result["status"] == "PENDING" and wait_seconds and not best_effort:
            raise click.ClickException("configure is still pending or its read-back is unconfirmed at the wait deadline; "
                                       "run Azure Offer Status with this receipt for strict verification")
        if result["status"] == "PENDING" and best_effort:
            click.echo("WARNING: the request was accepted, but this execution's final result is not confirmed yet. "
                       "Run Azure Offer Status with this receipt to verify it later.", err=True)
    except (ValueError, OSError, azure_market.InventoryError) as error:
        raise click.ClickException(str(error)) from None


@azure_update_command.command("state-status")
@click.option("--offer-id", required=True)
@click.option("--plan-hash", required=True)
@click.option("--job-id", default=None)
@click.option("--output", required=True, type=click.Path(dir_okay=False, path_type=Path))
def state_status_command(offer_id, plan_hash, job_id, output):
    """Inspect/reconcile a durable request from any runner; never submit."""
    try:
        external = service.offer_id(offer_id)
        if not re.fullmatch(r"[0-9a-f]{64}", plan_hash):
            raise ValueError("invalid reviewed plan hash")
        history = azure_submission_state.GitHubState().load()
        records = [row for row in history.get(external, []) if row.get("planHash") == plan_hash]
        if not records:
            raise ValueError("no durable submission record for this offer and plan")
        result = {"platform": "azure-vmlab", "planHash": plan_hash, "targets": [records[-1]], "publicationRequested": False}
        catalog_file.replace(output, json.dumps(result, indent=2) + "\n", expected=catalog_file.read_bytes(output))
        click.get_current_context().invoke(status_command, receipt=output, github_state=True,
                                           job_id=job_id, approve_plan_hash=plan_hash, wait_seconds=0,
                                           best_effort=False)
    except (ValueError, OSError, azure_market.InventoryError) as error:
        raise click.ClickException(str(error)) from None
