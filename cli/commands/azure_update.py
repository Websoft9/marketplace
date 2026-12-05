"""Action-facing plan/apply commands for existing VMLab offers."""

from __future__ import annotations

import fcntl
import json
import re
import os
from contextlib import ExitStack
from pathlib import Path

import click

from .. import azure_offer_update as service, azure_market, catalog_data, catalog_file, offer_resolve, azure_submission_state
from ..marketplace import CATALOG_URL, VERSIONS_URL
from ..marketplace import load_json
from ..offer import ROOT, load_special_cases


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
                     help="Both choices refresh full template configuration; published plans are excluded."),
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
@click.option("--output", required=True, type=click.Path(dir_okay=False, path_type=Path))
def plan_command(app, catalog, versions, product_catalog, update_type, code, output):
    try:
        if code:
            service.offer_id(code)
        item, values, identities = sources(app, catalog, versions, product_catalog)
        token = azure_market._access_token(60, "azure-vmlab")
        plan, _ = service.prepare(item, values, identities, update_type, token, code)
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
@click.option("--output", required=True, type=click.Path(dir_okay=False, path_type=Path), help="Sanitized durable submission receipt.")
@click.option("--github-state", is_flag=True, help="Use the pre-initialized durable state branch (required in Actions).")
def apply_command(app, catalog, versions, product_catalog, update_type, plan_path, approve_plan_hash, output, github_state):
    try:
        if output.exists():
            raise ValueError("apply receipt already exists; inspect its job IDs; never blindly replay a submission")
        item, values, identities = sources(app, catalog, versions, product_catalog)
        plan = json.loads(plan_path.read_text())
        service.validate_plan(plan, approve_plan_hash, item, values, identities, update_type)
        if os.environ.get("GITHUB_ACTIONS") == "true" and not github_state:
            raise ValueError("Actions Azure apply requires durable --github-state")
        remote = azure_submission_state.GitHubState() if github_state else None
        history = remote.load() if remote else {}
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
                ledger = directory / f"{external}-action-{plan['planHash']}.json"
                if ledger.exists():
                    raise ValueError("this reviewed plan already has submission intent; inspect its receipt before retrying")
                records = list(history.get(external, []))
                records += [json.loads(path.read_text()) for path in directory.glob(f"{external}-action-*.json")]
                # Later acceptance/status records supersede the intent for the
                # same request, but never supersede a different unknown request.
                requests = {record.get("planHash", record.get("payloadHash")): record for record in records}
                for record in requests.values():
                    if record.get("planHash") == plan["planHash"]:
                        raise ValueError("this reviewed plan already has durable submission intent; inspect status")
                    if record.get("requestState") == "not-submitted":
                        continue
                    checked = service.verify_record(record, token)
                    if checked.get("jobStatus") != "completed" or checked.get("jobResult") not in {"succeeded", "failed"}:
                        raise ValueError("prior offer submission is still running; inspect status before another write")
                for path in directory.glob(f"{external}-update-*.json"):
                    if not re.fullmatch(re.escape(external) + r"-update-[0-9a-f]{32}\.json", path.name):
                        continue
                    record = json.loads(path.read_text())
                    if not record.get("resourceFieldsVerified") and record.get("requestState") != "not-submitted":
                        raise ValueError("unverified draft update receipt exists; inspect update-status before another write")
                for stage in ("receipt", "setup-receipt", "plan-receipt", "refinement-receipt"):
                    path = directory / f"{external}-{stage}.json"
                    if not path.exists():
                        continue
                    record = json.loads(path.read_text())
                    if not record.get("jobId"):
                        raise ValueError("prior draft operation outcome unknown; inspect its receipt before another write")
                    checked = service.pricing.read_status(record["jobId"], token)
                    if checked.get("jobStatus") != "completed" or checked.get("jobResult") not in {"succeeded", "failed"}:
                        raise ValueError("prior draft operation is still running; inspect status before another write")
            fresh, payloads = service.prepare(item, values, identities, update_type, token, plan.get("explicitCode"))
            if fresh != plan:
                raise ValueError(
                    "offer state, configuration or target set changed since review; no write performed. "
                    "Existing drafts are updated in place: re-run plan against the current draft and "
                    "review the new plan hash before applying again")
            result = {"platform": "azure-vmlab", "app": app, "planHash": plan["planHash"],
                      "publicationRequested": False, "status": "PREPARED", "targets": []}
            previous = None

            def persist():
                nonlocal previous
                text = json.dumps(result, indent=2) + "\n"
                catalog_file.replace(output, text, expected=previous)
                previous = text.encode()

            for target_row, payload in zip(plan["targets"], payloads):
                try:
                    tree, state, _, _ = service.target(target_row["offerId"], token)
                    if state != target_row["publicationState"] or service.updates.snapshot(tree) != target_row["snapshotHash"]:
                        raise ValueError("offer changed")
                except (ValueError, azure_market.InventoryError):
                    result["status"] = "PARTIAL" if result["targets"] else "NOT_SUBMITTED"
                    result["failedOfferId"] = target_row["offerId"]
                    persist()
                    click.echo(json.dumps(result, indent=2))
                    raise click.ClickException("offer recheck failed before submission; remaining writes stopped") from None
                record = {"offerId": target_row["offerId"], "productId": target_row["productId"],
                          "publicationState": state, "payloadHash": target_row["payloadHash"],
                          "planHash": plan["planHash"], "platform": "azure-vmlab",
                          "verificationExpectations": service.verification_expectations(payload, tree),
                          "logoSourceSha256": target_row.get("logoSourceSha256"),
                          "customerLeads": target_row.get("customerLeads"),
                          "requestState": "prepared-outcome-unknown"}
                result["targets"].append(record)
                persist()  # Crash/timeout recovery intent BEFORE a single non-retried POST.
                ledger = directory / f"{target_row['offerId']}-action-{plan['planHash']}.json"
                intent = json.dumps(record, indent=2) + "\n"
                catalog_file.replace(ledger, intent, expected=None)
                if remote:
                    remote.save(record["offerId"], record)
                try:
                    response = service.draft._post_validated(payload, token)
                except ValueError:
                    result["status"] = "OUTCOME_UNKNOWN"
                    persist()
                    click.echo(json.dumps(result, indent=2))
                    raise click.ClickException("configure outcome is uncertain; inspect Partner Center and the receipt before retrying") from None
                record.update({**response, "requestState": "accepted"})
                catalog_file.replace(ledger, json.dumps(record, indent=2) + "\n", expected=intent.encode())
                persist()
                if remote:
                    remote.save(record["offerId"], record)
            result["status"] = "SUBMITTED"
            persist()
            click.echo(json.dumps(result, indent=2))
    except (ValueError, OSError, azure_market.InventoryError) as error:
        raise click.ClickException(str(error)) from None


@azure_update_command.command("status")
@click.option("--receipt", required=True, type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--github-state", is_flag=True)
@click.option("--job-id", default=None, help="Reconcile one unknown target using its manually inspected configure job ID.")
@click.option("--approve-plan-hash", default=None, help="Required when attaching a job ID to an unknown outcome.")
def status_command(receipt, github_state, job_id, approve_plan_hash):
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
        records = []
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
            checked = service.verify_record(record, token)
            records.append(checked)
            ledger = ROOT / "data/.work/azure-vmlab" / f"{record['offerId']}-action-{record['planHash']}.json"
            if ledger.exists():
                catalog_file.replace(ledger, json.dumps(checked, indent=2) + "\n", expected=ledger.read_bytes())
            if remote:
                remote.save(record["offerId"], checked)
        result["targets"] = records
        if any(row.get("jobStatus") != "completed" for row in records):
            result["status"] = "PENDING"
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
                                       "inspect the receipt; do not blindly retry")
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
                                           job_id=job_id, approve_plan_hash=plan_hash)
    except (ValueError, OSError, azure_market.InventoryError) as error:
        raise click.ClickException(str(error)) from None
