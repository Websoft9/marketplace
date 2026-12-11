from __future__ import annotations

import os
import json
import re
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path


WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/offer-update.yml"


class ApplyWorkflowInputTests(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text()

    def test_form_has_five_compact_inputs_with_update_type_after_cloud(self):
        inputs = self.text.split("    inputs:\n", 1)[1].split("\npermissions:", 1)[0]
        self.assertEqual(re.findall(r"^      ([a-z_]+):$", inputs, re.MULTILINE),
                         ["appid", "cloud", "update_type", "product_code", "label"])
        self.assertIn('description: "appid, e.g. odoo"', inputs)
        self.assertIn('description: "cloud"', inputs)
        self.assertIn('description: "Offer code (required for drafts)"', inputs)
        self.assertIn('description: "Label: force a variant; Azure supports Auto, Remove label and Multisite"', inputs)
        mode = inputs.split("      update_type:\n", 1)[1].split("      product_code:", 1)[0]
        self.assertIn("type: choice", mode)
        self.assertIn("default: Product information", mode)
        self.assertEqual(re.findall(r"^          - (.+)$", mode, re.MULTILINE),
                         ["Product information", "Asset"])
        label = inputs.split("      label:\n", 1)[1]
        self.assertIn("default: Auto", label)
        self.assertIn("- Auto", label)
        self.assertIn("- Remove label", label)
        self.assertNotRegex(label, r"- (?:none|base)\b")
        self.assertNotIn("app_name", self.text)
        self.assertNotIn("APP_NAME", self.text)
        self.assertNotIn("--app-name", self.text)

    def test_all_consumers_use_the_renamed_input_keys(self):
        self.assertNotRegex(self.text, r"inputs\.(?:app|code|offer|app_name)\b")
        self.assertIn('run-name: "Apply ${{ inputs.update_type }} for ${{ inputs.appid }} to ${{ inputs.cloud }}"', self.text)
        self.assertEqual(self.text.count("UPDATE_TYPE: ${{ inputs.update_type }}"), 2)
        self.assertIn("CODE: ${{ inputs.product_code }}", self.text)
        self.assertIn("OFFER: ${{ inputs.label }}", self.text)
        self.assertEqual(self.text.count("APP: ${{ inputs.appid }}"), 2)
        self.assertEqual(self.text.count("offer-plan-${{ inputs.cloud }}-${{ inputs.appid }}"), 2)
        self.assertIn('args+=("--code=$CODE")', self.text)
        self.assertIn('args+=("--offer=$OFFER")', self.text)

    def test_label_requires_product_code_before_any_setup_or_cloud_access(self):
        block = self.text.split("      - name: Validate workflow inputs\n", 1)[1].split("      - name:", 1)[0]
        script = textwrap.dedent(block.split("run: |\n", 1)[1])
        self.assertLess(self.text.index("Validate workflow inputs"), self.text.index("Check out repository"))
        for label, code, expected in (("Auto", "", 0), ("", "", 0), ("Ubuntu", "", 1),
                                      ("Remove label", "", 1), ("Remove label", "  \t", 1),
                                      ("Remove label", "product-code", 0), ("Ubuntu", "product-code", 0),
                                      ("Multisite", "product-code", 0)):
            with self.subTest(label=label, code=code):
                result = subprocess.run(["bash", "-c", script], text=True, capture_output=True,
                                        env=dict(os.environ, CLOUD="aws", OFFER=label, CODE=code,
                                                 UPDATE_TYPE="Product information"), timeout=5)
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                if expected:
                    self.assertIn("Label requires a product code", result.stdout)

    def step_script(self, name):
        block = self.text.split(f"      - name: {name}\n", 1)[1].split("      - name:", 1)[0]
        return textwrap.dedent(block.split("run: |\n", 1)[1])

    def test_asset_requires_auto_label_and_rejects_unknown_mode_before_setup(self):
        script = self.step_script("Validate workflow inputs")
        for mode, label, expected in (("Asset", "Auto", 0), ("Asset", "", 0),
                                      ("Asset", "Ubuntu", 1), ("Asset", "Remove label", 1),
                                      ("Both", "Auto", 1)):
            with self.subTest(mode=mode, label=label):
                result = subprocess.run(["bash", "-e", "-c", script], text=True, capture_output=True,
                                        env=dict(os.environ, CLOUD="aws", UPDATE_TYPE=mode, OFFER=label, CODE="product-code"),
                                        timeout=5)
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

    def test_modes_build_plan_and_apply_mutually_exclusive_content_using_reviewed_artifacts(self):
        for mode in ("Product information", "Asset"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                run = root / "offer-run"
                run.mkdir()
                (run / "catalog.json").write_text('{"items": []}')
                (run / "apps-verson.json").write_text('{}')
                executable = root / "mk"
                executable.write_text(textwrap.dedent('''\
                    #!/usr/bin/env python3
                    import json, os, sys
                    from pathlib import Path
                    args = sys.argv[1:]
                    with open(os.environ["MK_CALLS"], "a") as log:
                        log.write(json.dumps(args) + "\\n")
                    if "--output" in args:
                        path = Path(args[args.index("--output") + 1])
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(json.dumps({"planHash": "a" * 64}))
                    elif args[:2] == ["offer", "apply"]:
                        print(json.dumps({"status": "SUBMITTED", "changeSetId": "cs-1"}))
                    else:
                        print("Submission summary")
                    '''))
                executable.chmod(0o755)
                env = dict(os.environ, PATH=directory + os.pathsep + os.environ["PATH"],
                           APP="odoo", CLOUD="aws", UPDATE_TYPE=mode,
                           MK_CALLS=str(root / "calls.jsonl"), GITHUB_STEP_SUMMARY=str(root / "summary.md"))
                for step in ("Build preview", "Generate revision-bound plan", "Submit reviewed plan"):
                    script = self.step_script(step).replace("/tmp/opencode/offer-run", str(run))
                    result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script],
                                            cwd=root, env=env, text=True, capture_output=True, timeout=10)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                calls = [json.loads(line) for line in (root / "calls.jsonl").read_text().splitlines()]
                build, plan, apply, report = calls
                self.assertEqual(plan[:2], ["offer", "plan"])
                self.assertIn("--all-codes", plan)
                self.assertEqual(apply[:2], ["offer", "apply"])
                self.assertEqual(apply[apply.index("--wait-seconds") + 1], "0")
                self.assertEqual(apply[apply.index("--plan") + 1], str(run / "plan.json"))
                self.assertEqual(report[:3], ["offer", "report", "apply"])
                if mode == "Asset":
                    self.assertEqual(build[:3], ["offer", "assets", "build"])
                    for args in (plan, apply):
                        self.assertEqual(args[args.index("--assets") + 1], str(run / "assets.json"))
                    self.assertEqual(apply[apply.index("--approve-plan-hash") + 1], "a" * 64)
                    self.assertEqual((run / "assets.json").read_text(), (run / "preview.json").read_text())
                else:
                    self.assertEqual(build[:2], ["offer", "build"])
                    self.assertFalse((run / "assets.json").exists())
                    for args in (plan, apply):
                        self.assertNotIn("--assets", args)
                        self.assertNotIn("--approve-plan-hash", args)
                self.assertIn(mode, (root / "summary.md").read_text())

    def test_shared_approval_artifacts_and_per_offer_lock_are_not_split_by_mode(self):
        self.assertNotIn("concurrency:", self.text.split("\njobs:\n", 1)[0])
        self.assertIn("group: marketplace-offer-apply-${{ inputs.cloud }}-${{ needs.plan.outputs.lock_key }}", self.text)
        self.assertIn("lock_key: ${{ steps.lock.outputs.key }}", self.text)
        self.assertNotIn("publisher", self.text)
        self.assertIn("cancel-in-progress: false", self.text)
        self.assertIn("queue: max", self.text)
        self.assertIn("needs: plan", self.text)
        self.assertIn("name: ${{ inputs.cloud }}-marketplace-production", self.text)
        self.assertEqual(self.text.count("name: offer-plan-${{ inputs.cloud }}-${{ inputs.appid }}-${{ github.run_id }}"), 2)
        self.assertIn("path: /tmp/opencode/offer-run/", self.text)
        plan_job = self.text.split("\n  plan:\n", 1)[1].split("\n  apply:\n", 1)[0]
        self.assertNotIn("concurrency:", plan_job)
        self.assertIn("Resolve apply lock key", plan_job)
        apply_job = self.text.split("\n  apply:\n", 1)[1]
        self.assertIn("concurrency:", apply_job)
        self.assertIn("Download reviewed plan", apply_job)
        self.assertNotIn("mk offer assets build", apply_job)
        self.assertNotIn("mk offer plan", apply_job)
        self.assertNotIn("mk asset screenshots", self.text)

    def test_apply_lock_key_is_the_single_resolved_offer_or_app_fallback(self):
        cases = (
            ("azure-vmlab", "graylog", [{"offerId": "graylog"}], "graylog"),
            ("azure-vmlab", "graylog",
             [{"offerId": "graylog"}, {"offerId": "graylog-debian"}], "graylog"),
            ("azure-vmlab", "graylog", [], "graylog"),
            ("aws", "odoo", [{"offerId": "ignored"}], "odoo"),
        )
        for cloud, app, targets, expected in cases:
            with self.subTest(cloud=cloud, targets=targets), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                run = root / "offer-run"
                run.mkdir()
                (run / "plan.json").write_text(json.dumps({"targets": targets}))
                output = root / "output"
                script = self.step_script("Resolve apply lock key").replace("/tmp/opencode/offer-run", str(run))
                result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script], text=True,
                                        capture_output=True,
                                        env=dict(os.environ, CLOUD=cloud, APP=app, GITHUB_OUTPUT=str(output)))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(output.read_text(), f"key={expected}\n")

    def test_multiline_shell_steps_have_valid_bash_syntax(self):
        steps = re.findall(r"^      - name: (.+)$", self.text, re.MULTILINE)
        for name in steps:
            block = self.text.split(f"      - name: {name}\n", 1)[1].split("      - name:", 1)[0]
            if "run: |\n" not in block:
                continue
            with self.subTest(step=name):
                result = subprocess.run(["bash", "-n"], input=self.step_script(name), text=True,
                                        capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_form_choices_translate_to_existing_cli_semantics(self):
        block = self.text.split("      - name: Resolve public offer targets from store facts\n", 1)[1]
        prefix = block.split("run: |\n", 1)[1].split("          mk offer resolve", 1)[0]
        script = textwrap.dedent(prefix) + '\nfor arg in "${args[@]}"; do printf "%s\\n" "$arg"; done\n'
        for label, code, expected in (
            ("Auto", "", []),
            ("Auto", "product-code", ["--code=product-code"]),
            ("", "product-code", ["--code=product-code"]),
            ("Remove label", "product-code", ["--code=product-code", "--offer=base"]),
            ("Ubuntu", "product-code", ["--code=product-code", "--offer=Ubuntu"]),
            ("Multisite", "product-code", ["--code=product-code", "--offer=Multisite"]),
        ):
            with self.subTest(label=label, code=code):
                result = subprocess.run(["bash", "-c", script], text=True, capture_output=True,
                                        env=dict(os.environ, OFFER=label, CODE=code), timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.splitlines(), expected)

    def test_azure_routes_away_from_all_aws_access_and_uses_same_approval(self):
        self.assertNotIn("AZURE_VMLAB_CSP_", self.text)
        self.assertIn("          - azure-vmlab", self.text)
        for name in ("Check cloud and plan role configuration", "Configure read-only AWS credentials",
                     "Snapshot public store inventory", "Resolve public offer targets from store facts",
                     "Build preview", "Generate revision-bound plan", "Summarize plan",
                     "Check cloud and apply role configuration", "Show actual OIDC subject",
                     "Configure write AWS credentials", "Submit reviewed plan"):
            block = self.text.split(f"      - name: {name}\n", 1)[1].split("      - name:", 1)[0]
            self.assertIn("if: inputs.cloud == 'aws'", block, name)
        for name in ("Plan existing Azure VMLab offer updates", "Submit reviewed Azure VMLab offer updates"):
            block = self.text.split(f"      - name: {name}\n", 1)[1].split("      - name:", 1)[0]
            self.assertIn("if: inputs.cloud == 'azure-vmlab'", block)
            self.assertIn("AZURE_VMLAB_CLIENT_SECRET:", block)
            self.assertNotIn("          AZURE_CLIENT_SECRET:", block)
        script = self.step_script("Submit reviewed Azure VMLab offer updates")
        self.assertIn('--approve-plan-hash "$plan_hash"', script)
        self.assertIn('--product-catalog /tmp/opencode/offer-run/product-identities.json', script)
        self.assertNotIn('"$GITHUB_RUN_ATTEMPT" != "1"', script)
        self.assertNotIn("--github-state", script)
        self.assertIn("mk offer azure-update status", script)
        self.assertIn("--wait-seconds 600 --best-effort", script)
        self.assertNotIn("AZURE_VMLAB_STATE_BRANCH:", self.text)
        self.assertNotIn("contents: write", self.text)
        self.assertIn("if: always() && inputs.cloud == 'azure-vmlab'", self.text)

    def test_azure_accepts_non_os_labels_and_rejects_os_labels_before_cloud_access(self):
        script = self.step_script("Validate workflow inputs")
        for mode, label, code, expected in (
                ("Product information", "Auto", "test1234", 0),
                ("Product information", "Remove label", "test1234", 0),
                ("Product information", "Multisite", "test1234", 0),
                ("Product information", "Multisite", "", 0),
                ("Product information", "Remove label", "", 0),
                ("Product information", "Ubuntu", "test1234", 1),
                ("Product information", "Debian", "test1234", 1),
                ("Asset", "Multisite", "test1234", 0),
                ("Asset", "Ubuntu", "test1234", 1)):
            result = subprocess.run(["bash", "-e", "-c", script], text=True, capture_output=True,
                                    env=dict(os.environ, CLOUD="azure-vmlab", OFFER=label, CODE=code,
                                             UPDATE_TYPE=mode), timeout=5)
            self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
            if expected:
                self.assertIn("operating-system labels", result.stdout)

    def test_azure_plan_step_forwards_labels_without_requiring_a_code(self):
        block = self.text.split("      - name: Plan existing Azure VMLab offer updates\n", 1)[1]
        prefix = block.split("run: |\n", 1)[1].split("          mk offer azure-update plan", 1)[0]
        script = textwrap.dedent(prefix) + '\nfor arg in "${args[@]}"; do printf "%s\\n" "$arg"; done\n'
        for label, code, expected in (
            ("Auto", "", []),
            ("Auto", "test1234", ["--code=test1234"]),
            ("Remove label", "test1234", ["--code=test1234", "--label=base"]),
            ("Remove label", "", ["--label=base"]),
            ("Multisite", "test1234", ["--code=test1234", "--label=Multisite"]),
            ("Multisite", "", ["--label=Multisite"]),
        ):
            with self.subTest(label=label, code=code):
                result = subprocess.run(["bash", "-c", script], text=True, capture_output=True,
                                        env=dict(os.environ, OFFER=label, CODE=code), timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.splitlines(), expected)

    def test_azure_status_workflow_reads_selected_receipt_not_state_branch(self):
        text = WORKFLOW.with_name("azure-offer-status.yml").read_text()
        self.assertIn("source_run_id:", text)
        self.assertIn("receipt_artifact:", text)
        self.assertIn("actions: read", text)
        self.assertIn("uses: actions/download-artifact@v8", text)
        self.assertIn("mk offer azure-update status", text)
        self.assertNotIn("state-status", text)
        self.assertNotIn("AZURE_VMLAB_STATE_BRANCH", text)
        self.assertNotIn("contents: write", text)
        self.assertNotIn("concurrency:", text)


if __name__ == "__main__":
    unittest.main()
