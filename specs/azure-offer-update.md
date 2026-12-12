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
- Submission evidence is used **only to choose write scope**, not to manage prior
  requests: any live or preview evidence selects the filtered-plan branch,
  regardless of pending/failed outcomes. The internal `published` scope label thus
  also covers preview/live-attempt offers and is not a claim that they are public.
  Public/current product lifecycle evidence also selects that branch if the
  submission listing is empty. This branch reads authenticated live/preview
  trees to distinguish new Draft plans from existing published plans' draft copies.
  A confirmed draft resource tree with draft-only or empty submission evidence
  selects the full draft branch. Malformed target evidence still stops the run.
  Absence from the storefront alone never proves that an offer is a draft.
- Label is optional. `Auto` keeps automatic offer discovery and base template copy.
  `Remove label` writes base copy. A declared non-OS label such as `Multisite`
  changes the public offer title and offer alias only; plans and all other copy
  remain unchanged. Without `product_code`, a
  forced label narrows published-offer discovery to titles containing that
  label; base excludes labeled offers. With an explicit Offer ID it only forces
  copy. Operating-system labels (`Ubuntu`, `Debian`, or any OS family) are
  rejected because the Azure image OS is a plan/image fact, not a copy variant.
  An explicit label is bound to the approval hash; pre-label approval artifacts
  remain valid for Auto and require a fresh review only when a label is forced.
  Apply rechecks and drift rebuilds reuse the reviewed label, so the approved
  title/alias projection is preserved before submission.

## Draft: full template refresh

Both update-type choices refresh **all template-owned draft configuration**:

- Product alias and all English listing copy/links.
- Standard Microsoft terms and cleared amendments. An existing marketplace
  category selection is preserved; template categories fill only a blank one.
- Support, engineering and CSP contacts, CSP marketing URL, one VMLab preview
  subscription and template reseller/CSP opt-in.
- For exactly mapped existing plans: aliases and all three English plan fields (`name`, `summary`, `description`),
  pricing, trial, reservations, OS, recommended sizes, ports and VM capabilities/SKU.
- All three authorized VMLab logo slots.

Old draft version wording is not parsed, diff-filtered or used to pin a plan.
Existing plan IDs are retained; current explicit non-commercial releases supply
the copy through stable, explicitly defined source-order slots. Version tags are
cleaned (leading `v` and non-meaningful suffixes) but never rejected for shape;
if no explicit release remains, offer-level copy is refreshed and Plans are left
untouched. **A pure-draft offer with zero existing plans initializes one reviewed,
image-free Public draft plan per explicit release.** Once any plan exists, this
branch retains exact existing-plan mappings and does not automatically add plans.
It never deletes a plan or plan child resource.
One selected version targets one slot; multiple selected versions target one slot
each. Missing slots, surplus plans, unknown legacy IDs and ambiguous mappings are
reported, not repaired implicitly (except the zero-plan initialization above). Surplus plans stay untouched, never receive
duplicate first-version copy. All matched refreshed fields are sent even if unchanged.

### Stable Plan IDs and authored mappings

New initial configurations (`azure-draft complete`, only when no plans exist) use
`standard`, `release-2`, `release-3`, …, one overview per selected explicit version.
Slots refer to the source array's cleaned/deduplicated order; versions are not
lexically sorted and old plan names are never parsed for assignment. A patch,
minor or major version change updates the same position, not the resource ID.
Changing which release is primary requires deliberately ordering the source.
Zero-plan `azure-update` initialization uses these same source-order slot identities
so the next normal draft refresh does not swap their versions. Creation actions and
the review's `versionOrder` are processed numerically high to low, without renumbering
the slots: for source `[3.9, 3.10]`, creation visits `release-2 = 3.10` before
`standard = 3.9`. Labels are identities, not version rankings.

Stable IDs map to themselves by convention. Legacy IDs require explicit per-offer
configuration in `config/azure-plan-mappings.json`:

```json
{"schemaVersion": 1, "offers": {"eh5i8rwc": {
  "app": "django", "slots": {"standard": "standard", "release-2": "v-5-2-17-863759ea"}
}}}
```

This is authored product configuration, not submission memory. The Django entry
retains the existing IDs verified from its current draft on 2026-12-06. The `app`
binding prevents accidental cross-app plan rewrites. Duplicate destinations or
duplicate actual IDs skip ambiguous slots. Unknown/missing mappings never fall
back to a listing-name match or sorting existing plan IDs.

`planStructure` is retained in the review, summary and receipt: selected/actual
counts, exact `updatedPlans`, `missingPlans`, `surplusPlans`, `unmappedPlans` and
`skippedPlans`, plus `structureAdjustmentRequired`. Zero-plan initialization also
records `createdPlans`, `automaticCreation: true` and descending `versionOrder`.
Missing/incompatible plan
children or invalid plan schemas skip that plan group, not the valid offer-level
update. After initialization, growth never adds a plan; shrink never removes one. Manual structure
changes require a separate explicit operator decision. Successful saves can return
`planStructureAdjustmentRequired: true`; it is a follow-up report, not a failed
offer save. Field verification separately reports `offerFieldsVerified` and
`planFieldsVerified` (the masked lead secret remains explicitly unverified).

Mappings are included in the approval source hash. Authored plan fields are bound
to each mapped external ID so swapping two plans' release copy invalidates approval.

Each draft plan's technical `skuId` matches that plan's external ID, including
version plans (it is not always `standard`). A partial save may leave a technical
resource skeleton; rebuilding fills its template fields and an absent
`vmImageVersions` with `[]`, without copying or inventing VM images.

Existing plan markets, audiences and VM images are preserved. Zero-plan initialization
uses the same four-resource builder as published-offer shortages: Public audience,
visible availability, template pricing/technical settings, matching SKU ID and
`vmImageVersions: []`. Markets resolve as:

```text
config/azure-markets.json (official catalog) - template.planConfiguration.excludedMarkets
```

`config/azure-markets.json` is a reviewed snapshot of Microsoft's official
geographic-availability table: 142 unique lowercase ISO-2 codes, including `cn`.
The template currently excludes `cn`; paid VM plans must exclude it. Exclusions must
be unique lowercase two-letter codes present in the catalog, and cannot remove every
market. No other offer is read at runtime for this list. The official catalog and
the template's exclusion list are both approval-hashed; changing either requires a
new plan.

Initialization never uploads/copies images or publishes the offer. Each new plan's
four resources are schema-validated together; an invalid group is skipped while
valid offer/plan actions proceed. Orphaned plan children, mapping app mismatches,
duplicate destinations and mappings requesting non-stable new IDs require manual
review rather than guessed repairs. At most 100 plans are initialized. With no
explicit release, only offer configuration is refreshed.

The draft initialization policy is included in the approval source hash. New-plan
actions, stable IDs and versions also bind `planSelectionHash`; apply re-reads the
draft immediately before POST and rebuilds on snapshot drift. If another operation
has created a plan, creation cannot silently become an existing-plan update: re-plan
and review. Saved creations must not be replayed with the old approval. Status
resolves new plan/child resources by external ID, including missing-child checks and
the existing image-required draft outcome. Older approvals require a fresh plan.

Microsoft does not document a market-list API in Product Ingestion: the
`price-and-availability-market` schema only constrains an explicit string array, and
likely product-ingestion list routes returned 404. Partner Center's "offers for a
market" endpoint requires a country and is not a market catalog. The official Learn
table is therefore the canonical data source:
[Geographic availability and currency support](https://learn.microsoft.com/en-us/partner-center/marketplace-offers/marketplace-geo-availability-currencies).

Support/engineering contacts and the preview subscription are authored in
`data/listing/vendor.json`, under `vendors[id=vmlab].azureConfiguration.supportContact`,
`engineeringContact` and `previewAudiences`. Each contact
requires populated `name`, `email` and `phone` (digits and spaces only).
`previewAudiences` must contain exactly one object with `type: "subscription"`,
a valid subscription UUID in `id` and a populated `label`. Values and the label
are used as authored; no reference offer is read or used as fallback.
The shared values were seeded once, at the user's explicit request, from Offer ID
`neo4j`'s authenticated draft configuration on 2026-12-05. Exactly one subscription
was present; source labels and contact digits were preserved, with legacy phone
punctuation removed for validation. This is provenance, not a runtime dependency:
updates never fetch `neo4j` or any other offer for shared configuration.
CSP business metadata is authored in `data/listing/vendor.json`,
under `vendors[id=vmlab].azureConfiguration`, selected by the template's
`vendorId: "vmlab"`. `cloudSolutionProviderContact` contains `name`, `email`,
`phone` (digits and spaces only); `cloudSolutionProviderMarketingMaterials`
contains an unsigned HTTPS URL without credentials. No CSP environment inputs
or reference-offer CSP fallback are used. The CSP fields contain user-confirmed
business values. Incomplete metadata is valid staging data,
but both draft and published offer refreshes stop with the configuration path
until all fields are populated and valid. CSP metadata is
included in the existing vendor/source approval hash together with shared contacts
and preview audiences. Changes require a new plan. The template retains rendering
and configuration policies and selects the supplier by `vendorId`; it does not
duplicate shared contacts or subscriptions. The supplier's top-level `supportContact`
remains an email string for copy consumers, not a structured Azure contact or fallback.
`azure-draft complete` uses the same local metadata and now requires an explicit
application and release source. It is no longer Activepieces-only. The separate
copy/version-plan-only `azure-draft update` preserves existing contacts by design.

Existing VM image versions are preserved exactly, never copied into new plans.
An existing image/SKU configuration incompatible with the template blocks refresh;
image migration is not authorized. New plans have no image versions. Template
capability flags and OS/version copy are authoring claims, not verified image facts.

## Published: full offer refresh and filtered plan updates

- **Product information** and **Asset** both refresh all non-plan template
  configuration. These choices remain accepted for workflow compatibility; they
  do not restrict the Azure refresh to copy or logos. AWS field-group behavior is
  unchanged.
- Product alias and all English Offer listing copy/links are refreshed, together
  with support, engineering and CSP contacts and the CSP marketing URL.
- `commercial-marketplace-setup` is included: the template's
  `commercialMarketplaceSetup` defines `sellThroughMicrosoft: true` and
  `requestPrivateOfferEnabled: true`. Customer private-offer requests are enabled
  by default; this does not create private offers, plans or plan audiences.
  Incompatible non-transactable `callToAction` and
  `accessUrl` fields are removed; other existing setup fields are preserved;
  the supported authoring policy is a transactable VM. Changing commercial
  settings still requires live-account business validation, not just schemas.
- Standard Microsoft terms replace the previous values; custom terms,
  standard-contract amendments and custom amendments are cleared.
- Marketplace categories are **preserved when the draft already has a selection**
  and filled from the template only when none exist. The existing selection is
  never silently merged, narrowed or overwritten. A category with no subcategory
  is valid: Partner Center stores it as an empty subcategory list and the offer
  remains discoverable in that category, so the empty list is preserved too.
  Only structurally unusable values (not an object, blank ids, non-string
  entries) stop planning for manual review. Because preservation re-reads current state, the
  category value is not part of the approved overwrite projection; template
  category policy still binds approval through the template source hash. The
  review summary, plan metadata (`categorySource`) and receipts state whether
  categories will be `preserved` or taken from the `template`.
- Preview Audience is **replaced**, not appended: exactly one reviewed VMLab
  subscription remains. Template reseller/CSP opt-in and all three authorized
  Offer logo slots are refreshed, even if unchanged. An existing logo slot is
  replaced by submitting its `lifecycleState: deleted` resource and a new
  `listing-asset` without a durable ID in the same configure job; Partner Center
  ingests the current source URL for the new asset. Uploaded image bytes are not
  verified.
- Contacts, the preview subscription and CSP use the same validated vendor metadata
  as draft refresh. Missing/invalid configuration stops planning before any write.
- Customer leads use `leadDestination: "table"` and runtime-fetched `key1` from
  `vmlabdata`. `customer-leads` replaces the old destination configuration and
  preserves its existing durable ID, or creates the resource if missing.
- Existing resource IDs and product identity remain unchanged. Fields not authored
  by the template are preserved, not invented from unrelated offers. Only the
  supported offer configuration resources (`product`, `listing`, `property`,
  `price-and-availability-offer`, `reseller`, `listing-asset`,
  `commercial-marketplace-setup`, `customer-leads`) are submitted (ten offer-level
  resources including three logos, plus three logo deletions when the slots
  already exist), plus the explicitly selected plan groups below;
  operational resources such as submissions/private-audience synchronization
  are never replayed. Non-English listing content and non-logo assets are preserved.

### Candidate exclusions (published-offer branch)

Start with all existing plans and exclude:

- Names/aliases beginning with `LTS`, after trimming and case folding. Draft,
  preview and live names are checked, so a renamed draft cannot evade protection.
- Stopped-sale, deprecated, deleted or decommissioned/not-available plans in any
  fetched snapshot. Exclusion is read-only: it never submits a lifecycle change.
- Plan external IDs or technical `skuId` values containing an OS family name.
  `config/os-catalog.json` is the single vocabulary; slug separators, joined names
  and attached versions are supported (`ubuntu22`, `windows-server2022`). No OS
  version allowlist is used. Newly generated IDs are OS-free too.
- Non-Public or unverified audiences: the API evidence is
  `price-and-availability-plan.audience == "public"`, **not** visibility or publication
  status. A Public plan with `visibility: hidden` is not excluded just for being hidden.

Malformed/duplicate identities and missing English plan listings are also reported
and left untouched. All remaining plans are candidates, without a separate Live-only
gate. Membership in live/preview trees determines status; only a plan absent from
both authenticated snapshots is ranked as a new Draft plan. A published plan's draft
copy is not a new Draft plan. Snapshot read/identity failures stop preparation rather
than inventing state. A direct builder invocation without publication evidence
performs offer-only edits and explicitly reports `planWritesAllowed: false`.

### Version allocation and shortages

- Clean explicit community versions are processed from high to low by numeric
  version components (`3.10 > 3.9`), not lexical or source-array order. Dotted/date
  numeric stems are supported; equal numeric stems keep their source order, as do
  non-numeric labels placed after numeric releases. The existing display renderer
  is retained. With no explicit version, no plan is updated or created. This changes
  the published-offer branch only; pure-draft authored mappings retain source order.
- `multiVersion: true` is required for more than one version plan. Without it only
  the first ordered release is selected for plan and listing copy. An existing offer
  that manages more than one version slot stops before any write until the flag is
  set or the offer is reduced to one version plan; plans and copy cannot silently
  diverge. Application versions and OS variants are never cross-combined:
  OS-variant plans are not version slots and are only allowed for single-version
  applications. A multi-version app's selected version plans must all use the
  template OS family.
- Reserve full-version title matches globally before series matches. App name/ID,
  reviewed `titleTrademark` (for example `Document DB`), case, separators and
  attached versions are recognized (`odoo19` / `Odoo 19`). A reviewed branding
  name is matched together with the catalog trademark so changing plan copy from
  branded wording back to the catalog trademark updates existing plans instead of
  treating them as unknown. Numeric boundaries prevent `Odoo 1` from matching
  `Odoo 19`. A shared series that cannot uniquely distinguish target releases is
  reported as ambiguous, not guessed.
- Within equal-strength matches, new Draft plans precede Live/Preview candidates;
  within that pool, choose the newest creation time. For remaining unmatched releases,
  allocate remaining candidates by the same Draft-first/newest rule. Each existing
  plan can receive only one version. A single candidate needs no creation timestamp.
- Optional timezone-aware `plan.created` metadata is used only when actually returned
  and consistent across snapshots. The current public plan schema does **not** declare
  a creation timestamp, so its availability is not assumed. Missing, invalid,
  conflicting or tied dates needed for selection produce skipped actions, not ID/
  array-order/modified-time/submission-time fallbacks or unnecessary new plans.
- Once usable candidates are exhausted, create one new Draft plan per remaining
  release, in descending version order. Choose the first unused stable label from
  `standard`, `release-2`, `release-3`, …; do not generate `release-1`, version-bearing
  IDs or random IDs. Reserve IDs found in all draft/live/preview snapshots, including
  retired/excluded plans, plus IDs allocated earlier in the current request. The
  100-plan offer limit is respected; insufficient capacity requires manual review.
- Labels are immutable identities, not version rankings: `standard` does not promise
  to be the newest release. Existing IDs (including legacy/random/version-bearing
  IDs) stay unchanged. For example, `standard = Odoo 18`, `release-2 = Odoo 19` keeps
  those exact matches even though version processing visits 19 before 18. A new
  Odoo 20 can use `release-3`; sorting never swaps existing version assignments just
  to align ID numbering. Existing platform display-rank fields are not rewritten.
- Surplus and excluded plans remain unchanged, never receive duplicate copy and are
  never deleted or actually deprecated. This selection policy does not use the
  pure-draft branch's authored slot mappings.

Selected existing plans receive **alias and English name/summary/description only**.
Their pricing, trial, reservations, regions, markets, audiences, technical settings,
SKUs and images are preserved. A fallback can change version wording; the review shows
the previous name and states that the image's application version is **not verified**.
Excluding OS-bearing IDs does not prove that retained images match the new copy.

New plans receive the template's pricing, trial, reservations and technical defaults,
Public audience, visible availability, reviewed markets minus template exclusions,
matching technical SKU ID and `vmImageVersions: []`. No image is copied/uploaded and
the plan is not publication-ready. All four resources are schema-validated as a group;
an invalid group is skipped without preventing valid offer/plan actions.

Review/report/receipt `planStructure` adds `candidates` (status, creation time/source),
`versionOrder` (descending), `excludedPlans`, `createdPlans`, reasons for updates/skips
and preserved surplus IDs. The review explicitly displays the descending target
version sequence, independently of whether each action updates or creates a plan.
`planSelectionHash` binds the approved action/Plan-ID/version assignments, not old
names, ranking timestamps or other diagnostic metadata. Apply recomputes selection
immediately before submission even if the draft resource snapshot did not change;
changed assignments require a fresh review. Old pre-policy approvals are invalidated
by the source hash (selection policy version and OS catalog are included). After a
reviewed creation has already been saved, re-plan instead of replaying the old creation
approval; existing-copy reruns with unchanged assignments remain supported.
The ordering/label policy is version 2; pre-change approvals require a fresh plan.
Allocated labels are bound to approval: if another write occupies a label before
apply, the newly selected label cannot silently replace the reviewed one.

All changes still save **draft configuration only**, including edits to Live plans.
No submission/private-audience-sync or lifecycle resource is sent. Status resolves
new plan children by their allocated external IDs and verifies both edited and
preserved resources; missing plans/children are field mismatches, not hidden success.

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
subscriptions, custom terms/URLs, standard/custom amendments and image sources. Raw resource trees/configure payloads
remain in memory. No raw backend data, signed asset query strings or tokens are
persisted. Source snapshots, template/vendor/identity hashes, payload hashes and
authored overwrite hashes bind the review. Full draft snapshot/payload hashes are
diagnostic evidence, not cross-execution or old-draft prerequisites.

Each execution independently overwrites template-owned fields, even when unchanged.
Unpublished draft copy and prior Action/local receipts do not block it. Apply
acknowledges `planHash` and validates the exact source/template/vendor/identity
snapshots. Plan schema v2 binds `overwriteHash`: a projection of authored fields,
excluding old values, allocated resource IDs and preserved non-template fields.
Each updated plan's external ID is included in this projection; unmatched surplus
plans are not authored. Existing plan markets/audiences and image versions remain
preserved; authored mapping/catalog/template changes require a fresh review. Published
offer plan actions additionally bind the filtered version assignments described above.

Apply rebuilds against the current authenticated draft, verifies the target set,
product identity, write scope and authored overwrite hash before any POST.
Immediately before each submission it rechecks product/scope;
if the draft snapshot changed, it rebuilds against that latest tree and validates
the authored values again. It never replays old preserved fields or refuses an
update solely because the old draft changed. Identity/scope/source/asset/credential
changes still require a new review. Older v1 plans require a fresh v2 plan.

Azure `apply` jobs serialize per offer, keyed by the single offer ID resolved by
the plan (otherwise the application id for a multi-offer plan), with a bounded
multi-run queue; the read-only `plan` job and the separate status workflow do not
take that lock. Different offers are independent resource trees, so they plan and
apply in parallel. Two applies that resolve to the same single offer ID cannot
overlap, whether the explicit code or the app id selected it. Multi-offer plans
fall back to the app id and therefore serialize with other plans for that app.
Local CLI keeps an offer-scoped lock for concurrent processes only. Neither scans old ledgers/receipts nor reads/writes a
state branch. `apply` no longer accepts `--github-state`; repository Contents read
permission is sufficient. Rerunning an apply job is allowed: it performs another
independent overwrite using the approved source snapshots and current resource IDs.
If a draft snapshot changed between planning and apply, apply re-reads that latest
tree and rebuilds; it does not replay or reject solely because of drift. To use
new source content, start a new workflow and approval.

The current execution's sanitized receipt is saved before each one-shot configure
POST and accepted job IDs are saved immediately. An existing output receipt may
be replaced; it is not interpreted as history. The Action retains `azure-apply.json`
even on failure. An uncertain response stops this execution and is reported honestly,
but does not create a future execution lock. Concurrent or still-processing platform
requests can still cause a conflict; removing historical gates does not guarantee
platform acceptance. Configure POSTs are not automatically replayed after a timeout.

**SUBMITTED means configure accepted the request, not successful validation or
publication.** Edits save Partner Center draft configuration, including for
published offers. No submission, lifecycle or private-audience-sync resources are
sent. No automatic preview/live publication, VM image upload or deployment occurs.
After acceptance, the Action waits up to 600 seconds for this execution's configure
jobs and checks edited/preserved fields. A running job is polled until completion.
Once the job is completed, read-back mismatches get only a short 30-second grace
window to reflect eventual consistency; they must not consume the remaining wait
budget. A persistent mismatch, or a terminal failed/cancelled job, ends verification
as `REVIEW_REQUIRED` immediately after that grace. Reads are idempotent: a request
timeout, throttling or 5xx during status/read-back is retried inside the budget
instead of failing the run; each attempt's timeout is bounded by the remaining
budget. If the budget ends before the job finishes or before read-back succeeds, the
receipt is saved as `PENDING` with `verificationDeferred` and a specific
`verificationReason` (`job-not-finished`, `fields-not-verified` or
`verification-read-failed`), not hidden. The Action passes `--best-effort`, so an
accepted request whose verification merely ran out of time exits 0 with a warning;
a real job failure, business validation failure or field mismatch still exits
nonzero. Missing image versions can fail business validation even after fields are
saved; this is reported separately from actual field-save failures as described
below.

### Current-execution verification and optional diagnostics

`mk offer azure-update status --receipt <azure-apply.json> --wait-seconds 600` reads job status and
verifies edited and preserved configuration, including untouched plans/images.
Logo slots are replaced from their per-slot source URLs on every update but their
downloaded bytes are not verified. It reports `PENDING`, `VERIFIED`,
`VERIFIED_WITH_MASKED_SECRETS`, `DRAFT_SAVED_IMAGE_REQUIRED` or `REVIEW_REQUIRED`,
separating `jobValidationPassed` from `resourceFieldsVerified`. A terminal
verification/business failure returns nonzero after saving the sanitized result,
except for the narrowly verified image-free draft case below; `--best-effort`
never suppresses a confirmed field mismatch. `--wait-seconds 0` (CLI default)
makes a single diagnostic check and surfaces read errors; positive waits poll a
running job, retry transient read failures, and stop a completed job after the
30-second field grace. They return nonzero for an unconfirmed result unless
`--best-effort` is set. No publication is requested.

Field hashes still bind each submitted logo slot's type, file name and listing.
The asset URL itself and the ingested image bytes are not part of read-back
verification.

`Azure Offer Status` downloads the explicitly selected `receipt_artifact` from
`source_run_id`, then verifies that receipt with a 300-second wait. It requires
Actions read, not Contents write, and never uses the state branch. For an unknown
request, an explicitly inspected `--job-id` may be attached with
`--approve-plan-hash`; the returned product identity must match. This is optional
diagnosis of that execution, never a prerequisite for another overwrite.

`DRAFT_SAVED_IMAGE_REQUIRED` returns success **for draft authoring only**, not for
the configure job or publication. It requires all of the following:

- The completed job failed solely with recognized missing/empty-image-type
  business validation, wrapped as an invalid VM technical resource. All other
  errors (including SKU-ID mismatch), unknown messages and malformed error trees
  remain failures. Raw messages/instances are never retained; `validationIssues`
  contains fixed diagnostic codes only.
- This request deliberately authored image-free technical resources: every
  edited technical expectation explicitly hashes `vmImageVersions: []`.
- All edited and preserved non-secret fields read back correctly. A platform-masked
  lead connection string remains explicitly unverified; it does not count as a
  field mismatch. Missing/incorrect technical fields never pass this exception.

The receipt retains `jobResult: failed`, `jobValidationPassed: false`,
`publicationReady: false` and a warning to supply a valid image before publication.
No images are uploaded and no preview/live request is made. This distinguishes
saved-but-incomplete drafts from genuinely failed saves instead of hiding errors.

The old state branch is no longer required infrastructure and is not deleted by
this migration. `azure-update state-status` and `status --github-state` remain
explicit legacy diagnostics for previously recorded jobs only; neither is used by
the current workflows. Existing branches, ledgers and receipts are left untouched.

### Catalog completeness

Optional null use-case/related-app arrays are treated as absent; invalid non-array
values still fail. Azure validates summary only if the template consumes it.
`azure-catalog-fallbacks.json` contains a source-backed FFmpeg overview for its empty
public catalog fields, applied only when overview is missing; explicit catalog text
wins. The fallback document is approval-hashed and does not change Contentful.
`python -m ci.check_azure_catalog` and the weekly/manual `Azure Catalog Render Check`
validate every application against the current catalog and version source without
seller access. Other missing required content remains an error, never invented.

### Azure Table leads and runtime credentials

Local metadata lives in `data/listing/vendor.json`, under
`vendors[id=vmlab].azureConfiguration.customerLeads`:

```json
{
  "leadDestination": "table",
  "storageAccount": {
    "name": "vmlabdata",
    "keyName": "key1",
    "endpointSuffix": "core.windows.net"
  }
}
```

No key or connection string is accepted in this metadata or in a new GitHub Secret.
Plan/apply and generic draft completion use the existing isolated `AZURE_VMLAB_*`
service-principal credentials to acquire a **separate ARM token** (`management.azure.com`).
The `vmlabdata` account has a non-secret `resourceId` in this metadata, so direct
account-scoped access avoids subscription-wide discovery. The adapter calls Storage RP
`listKeys` on that exact resource and selects the named full-access `key1` (never array
order or key2; permissions are compared case-insensitively). This is a read action,
not key regeneration. No storage account, key, table, role assignment or lead data is
mutated by the client.

Two permission profiles are supported:

- **Key-only (minimum):** `Microsoft.Storage/storageAccounts/listKeys/action` at the
  account scope. This is sufficient to read key1 and submit leads. Account properties
  are not readable, so the Table endpoint and shared-key support cannot be preflighted;
  the review explicitly records `storageAccountPropertiesVerified: false` and warns.
- **Full preflight:** add `Microsoft.Storage/storageAccounts/read` at the same scope.
  The adapter then verifies the Table endpoint and that shared-key access is enabled
  before reading the key.

Subscription-level discovery instead requires `Microsoft.Resources/subscriptions/read`
plus storage-account list access. Partner Center permissions alone do not grant any ARM
permission. Prefer a narrow custom role; no Contributor/Owner or key-regeneration
permission is needed. The built-in **Storage Account Key Operator Service Role** grants
the needed `listKeys` but also `regeneratekey`; the adapter never regenerates keys.
Ensure the authenticated tenant/application can access the target account.

On 2026-12-06, a read-only local check succeeded in retrieving key1 for `vmlabdata`
with an account-scoped key-read role. Account-property read still returned HTTP 403,
so `storageAccountPropertiesVerified` was false; no Reader role was added and no
live configure was performed. The adapter fails closed and never falls back to a
connection string pasted into chat, a generic Azure account, or a stored key.
No role grants were executed by the repository code.

Raw keys/connection strings remain in memory and are sent only to the configure
endpoint. Review artifacts, receipts and durable state contain only the account/key
selector and hashes, not raw keys, connections, tokens or discovered subscription
IDs. Apply fetches fresh key1 and rebuilds the reviewed payload, so a key change
between plan and apply requires a new plan/approval. Keep the key stable during
asynchronous Marketplace processing; this is not an automatic rotation workflow.

The current customer-leads schema permits the read-only mask `*********` for a saved
connection string. Verification checks destination and visible configuration, but
does **not** claim a masked credential was compared exactly: it reports
`VERIFIED_WITH_MASKED_SECRETS`, `nonSecretFieldsVerified: true`,
`resourceFieldsVerified: false` and the masked field names when business validation
passes and all other checks match. Without a mask, exact secret hashes are compared.
This is not proof of lead delivery or Table network reachability. Marketplace's
lead validation/test-lead operation and publication remain separate, explicit steps.
Status checks never fetch storage keys or read customer lead records.

Sources verified: [customer-leads schema](https://schema.mp.microsoft.com/schema/customer-leads/2026-11-01),
[Azure Table lead configuration](https://learn.microsoft.com/en-us/partner-center/marketplace-offers/commercial-marketplace-lead-management-instructions-azure-table),
[Storage account ListKeys](https://learn.microsoft.com/en-us/rest/api/storagerp/storage-accounts/list-keys?view=rest-storagerp-2025-06-01)
and [Storage account List](https://learn.microsoft.com/en-us/rest/api/storagerp/storage-accounts/list?view=rest-storagerp-2025-06-01).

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

Add `--label Multisite` to force a declared non-OS variant, or `--label base`
(also accepted as `Remove label` in the Action) for base copy. The label changes
only the public offer title and offer alias; plan names and other copy are not
labeled. Without `--code`, the label narrows published-offer discovery; with
`--code`, it forces the title/alias for that offer. Plan and apply must use the
same plan artifact, so the reviewed label is carried into apply.

## Current API evidence

Verified against [Product Ingestion API documentation](https://learn.microsoft.com/en-us/partner-center/marketplace-offers/product-ingestion-api),
the [plan pricing schema](https://schema.mp.microsoft.com/schema/price-and-availability-plan/2026-11-01)
and [VM technical schema](https://schema.mp.microsoft.com/schema/virtual-machine-plan-technical-configuration/2026-11-01).
Without a submission resource, configure edits affect draft state only.
Draft and full-offer published fixture payloads for both update types were also
validated against current public Microsoft schemas. This is not a live account
write, business validation or image verification.
