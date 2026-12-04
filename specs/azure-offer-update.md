# Azure VMLab offer updates

`offer-update.yml` supports `cloud: azure-vmlab` through the separate
`mk offer azure-update plan|report|apply` adapter. This updates **existing** VM
offers, not offer creation. The AWS branch is unchanged. The Websoft9 Azure
publisher (`azure`) is not enabled for updates.

## Targets

- `appid` remains one application ID. `product_code` accepts an existing VMLab
  Offer ID or its full publisher code. Legacy IDs such as `wordpress` are supported;
  the eight-character creation convention is not imposed on existing offers.
- Without a code, only publicly visible, published VM offers are searched using
  the shared deterministic identity engine and a snapshotted public identity
  catalog. All unambiguous matches are included. **Draft offers require an explicit
  Offer ID**; they are never discovered by app name or alias.
- An explicit code is authoritative, as in AWS: it can reassign copy to the
  selected app, but cannot bypass authenticated seller ownership, VM identity,
  resource ownership or publication-state checks.
- Successful live submission evidence selects the published branch. Draft-only
  submissions select the full draft branch. Missing/unknown evidence, pending live
  submissions and preview-only offers stop the run. Absence from the storefront
  alone never proves that an offer is a draft.
- Label must remain **Auto**; VMLab uses its own template, not AWS variants.

## Draft: full template refresh

Both update-type choices refresh **all template-owned draft configuration**:

- Product alias and all English listing copy/links.
- Standard Microsoft terms, cleared amendments and template categories.
- Support, engineering and CSP contacts, CSP marketing URL, one VMLab preview
  subscription and template reseller/CSP opt-in.
- Plan aliases and all three English plan fields (`name`, `summary`, `description`),
  pricing, trial, reservations, OS, recommended sizes, ports and VM capabilities/SKU.
- All three authorized VMLab logo slots.

Old draft version wording is not parsed, diff-filtered or used to pin a plan.
Existing plan IDs are retained, with `standard` first and remaining IDs in stable
order; current explicit non-commercial releases supply the copy. Version tags are
cleaned (leading `v` and non-meaningful suffixes) but never rejected for shape;
if no explicit release remains, offer-level copy is refreshed and Plans are left
untouched. Missing plans are created for additional current releases. Surplus
existing plans are also refreshed using the first current release, rather than
retaining stale wording. No plan is deleted. All refreshed fields are sent even
if unchanged.

Markets are not authored by the template: existing plan markets and audiences are
preserved. New plans are public and use this offer's first plan's markets. When a
draft has no plans and explicit releases are available, populated, unanimous
public reference markets are required. Paid
China markets stop the run.

Support/engineering contacts and the VMLab-labelled preview subscription are
fetched afresh from VMLab WordPress, Mattermost and MongoDB references and must
agree. CSP business metadata is instead authored in `data/listing/vendor.json`,
under `vendors[id=vmlab].azureConfiguration`, selected by the template's
`vendorId: "vmlab"`. `cloudSolutionProviderContact` contains `name`, `email`,
`phone` (digits and spaces only); `cloudSolutionProviderMarketingMaterials`
contains an unsigned HTTPS URL without credentials. No CSP environment inputs
or reference-offer CSP fallback are used. The four fields contain user-confirmed
business values. Incomplete metadata is valid staging data,
but both draft and published offer refreshes stop with the configuration path
until all fields are populated and valid. CSP metadata is
included in the existing vendor/source approval hash; changes require a new plan.

Existing VM image versions are preserved exactly, never copied into new plans.
An existing image/SKU configuration incompatible with the template blocks refresh;
image migration is not authorized. New plans have no image versions. Template
capability flags and OS/version copy are authoring claims, not verified image facts.

## Published: full offer refresh, no plan writes

- **Product information** and **Asset** both refresh all non-plan template
  configuration. These choices remain accepted for workflow compatibility; they
  do not restrict the Azure refresh to copy or logos. AWS field-group behavior is
  unchanged.
- Product alias and all English Offer listing copy/links are refreshed, together
  with support, engineering and CSP contacts and the CSP marketing URL.
- Standard Microsoft terms and template categories replace the previous values;
  custom terms, standard-contract amendments and custom amendments are cleared.
- Preview Audience is **replaced**, not appended: exactly one reviewed VMLab
  subscription remains. Template reseller/CSP opt-in and all three authorized
  Offer logo slots are refreshed, even if unchanged.
- Contacts and the preview subscription use the same validated reference sources
  as draft refresh; CSP uses vendor metadata. Both modes fetch and bind the logo
  bytes to approval. Missing/invalid configuration stops planning before any write.
- Existing resource IDs and product identity remain unchanged. Fields not authored
  by the template are preserved, not invented from unrelated offers. Only the
  supported offer configuration resources (`product`, `listing`, `property`,
  `price-and-availability-offer`, `reseller`, `listing-asset`) are submitted;
  operational resources such as submissions are not configuration to replay.
- Neither mode sends a plan, plan-listing, plan pricing or plan technical resource,
  or any resource containing a `plan` reference.
  No draft/live plan is touched or created, even when a newer app version exists.
- The Action summary shows suggested **name**, **summary**, **description** for
  each current explicit non-commercial release, marked manual reference only and
  **not submitted**. They are also retained in the artifact's `recommendedPlans`.

## Credentials and approval

The workflow pulls Contentful facts, snapshots versions and public application
identities, uploads a sanitized review plan, then waits for the
`azure-vmlab-marketplace-production` Environment. Configure required reviewers and
a `main` branch restriction there.

Both Azure steps require `AZURE_VMLAB_TENANT_ID` and `AZURE_VMLAB_CLIENT_ID`
(variables or secrets), plus `AZURE_VMLAB_CLIENT_SECRET` (secret). Partner Center
must authorize the Entra application for Product Ingestion operations. Planning
performs no writes, but its credential is not necessarily read-only. CSP values
are repository business metadata, not authentication secrets. Plan and apply
must use the same reviewed metadata.
Environment credentials can override repository credentials but must access the
same publisher/resources. No fallback to `AZURE_*`, AWS roles, `azure/login`,
subscription deployment or Azure OIDC is used.

Artifacts contain public before/after fields and hashes for private contacts,
subscriptions, amendments and image sources. Raw resource trees/configure payloads
remain in memory. No raw backend data, signed asset query strings or tokens are
persisted. Source snapshots, template/vendor/identity hashes, payload hashes and
full resource snapshot hashes bind the review.

Apply acknowledges `planHash`, validates sources and rebuilds against authenticated
state. The full plan must match before **any** POST; each target's publication
state and snapshot are checked again immediately before submission. Signed logo
URL rotation is compared by resource path. Logo bytes are hashed during review and
checked again in apply preparation. An offer-scoped local lock and plan-specific
intent ledger prevent local duplicate submissions. Unverified local
`azure-draft update` receipts also block another write. An existing draft is
the update target, not a reason to bypass the plan check: plan and apply both
read the draft, so a mismatch means its state or configuration changed after
review. Start a new plan and review the new hash; do not ignore or force past
the existing draft.

Intent is persisted before each one-shot, non-retried configure POST; accepted job
IDs are saved immediately. The Action retains `azure-apply.json` even on failure.
Azure apply-job reruns are blocked because a fresh runner cannot prove that a prior
POST was not accepted. Inspect receipts and Partner Center, then start a **new**
workflow to generate/review a fresh plan. Never blindly retry a partial/unknown save.

**SUBMITTED means configure accepted the request, not successful validation or
publication.** Edits save Partner Center draft configuration, including for
published offers. No submission, lifecycle or private-audience-sync resources are
sent. No automatic preview/live publication, VM image upload, deployment, waiting
loop or field read-back occurs. Check job status/Partner Center separately; missing
image versions can fail business validation even after fields are saved.

## Local usage

```sh
mk offer azure-update snapshot-identities --output /tmp/opencode/product-identities.json
mk --env-file .secrets/azure-vmlab.env offer azure-update plan \
  --app activepieces --offer-id ap7k3m9x --catalog data/.work/catalog.json \
  --versions /tmp/opencode/apps-verson.json \
  --product-catalog /tmp/opencode/product-identities.json \
  --output /tmp/opencode/azure-plan.json
mk offer azure-update report --input /tmp/opencode/azure-plan.json
# After explicit review, use the exact hash in azure-plan.json.
mk --env-file .secrets/azure-vmlab.env offer azure-update apply \
  --app activepieces --catalog data/.work/catalog.json \
  --versions /tmp/opencode/apps-verson.json \
  --product-catalog /tmp/opencode/product-identities.json \
  --plan /tmp/opencode/azure-plan.json --approve-plan-hash <reviewed-hash> \
  --output /tmp/opencode/azure-apply.json
```

## Current API evidence

Verified against [Product Ingestion API documentation](https://learn.microsoft.com/en-us/partner-center/marketplace-offers/product-ingestion-api),
the [plan pricing schema](https://schema.mp.microsoft.com/schema/price-and-availability-plan/2026-11-01)
and [VM technical schema](https://schema.mp.microsoft.com/schema/virtual-machine-plan-technical-configuration/2026-11-01).
Without a submission resource, configure edits affect draft state only.
Draft and full-offer published fixture payloads for both update types were also
validated against current public Microsoft schemas. This is not a live account
write, business validation or image verification.
