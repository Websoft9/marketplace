# New VMLab Azure VM drafts

## Scope

`mk offer azure-draft create` creates a **new** `azureVirtualMachine` product
and an `azureVM`, `en-us` listing in the VMLab Partner Center account. The
separate `complete --app <id>` command adds approved setup fields to a never-published
application draft. `configure-plan` then applies explicitly requested CSP,
price, trial, reservation and technical settings. All use Product Ingestion
API version `2026-11-01` and never publish: no submission or lifecycle resources
are sent. None uploads VM images or adds image versions. A saved draft is not
deployable or ready for publication until image requirements and capability
checks are completed separately.

## Authoring

`data/listing/templates/azure-ami-vmlab.json` remains an authoring template, not an
API payload. The adapter renders selected catalog facts with the independent
`vmlab` profile in `vendor.json`, escapes description text as HTML, and maps
copy to Azure's `title`, `searchResultSummary`, `shortDescription`,
`description`, `generalLinks`, `privacyPolicyLink` and `globalSupportWebsite`.
No AWS field names are interpreted as Azure fields.

Azure templates are seller-specific files. The current VMLab workflow uses
`azure-ami-vmlab.json`; a future Websoft9 workflow can use a separate
`azure-ami-websoft9.json` with independently maintained copy and configuration.
No template inheritance or seller override layer is required. That future
template/account routing is not implemented by this rename.

The offer alias is `{catalog.trademark} with Websoft9`, independent of public
title branding. Long description follows `list-sample.md`: intro, Use cases,
What is included, Built for ownership, Usage instructions, Data & update control,
Security, Free 24/7 support and Trademark statement. Sections contain escaped paragraph text and,
where needed, `items` rendered as HTML `ul`/`li`; set `"ordered": true` to render the
list as `ol`/`li`. Source HTML is never trusted. Optional `afterText` follows a
section's list. The generic public offer title uses
`branding.titleTrademark`; plan names, aliases and body copy keep
`catalog.trademark`.

AWS and Azure share `version_values`, `edition_values`, `branding_values` and
`app-special-cases.json`. Edition labels default to Community Edition only
when `hasenterprise` is explicitly true; exceptions such as Community Server,
Open Source, Open and Standalone override that label. Only the public offer
title uses special branding (for example Document DB); plan names, aliases and
body retain MongoDB.
`multiVersion` enables slash-separated versions only with at least two
distinct non-commercial display versions. `latest`, enterprise and standalone
`ee` builds are excluded; app versions retain at most two dotted components
and duplicates collapse. Single-version apps show the first eligible release
without advertising selection. Bundled components and use cases use explicit
join filters and empty lists do not leave dangling separators.
The adapter maps published catalog fields `hasEnterprise`, `useCases` and
`relatedAppsCollection.items[].trademark` to canonical `hasenterprise`,
`usecases` and `relatedApps` when the canonical fields are absent. Explicit
canonical values take precedence. Empty text-only sections are omitted.

Component copy renders `catalog.BundledComponents`, the factual data pulled from
the Contentful `component` field, and never `relatedApps`: `relatedApps` is an
external requires/complement relationship and is not evidence that the image
contains the application. Nginx and Docker Compose stay in the plan sentence and
the renderer drops self-references plus those runtime names from
`BundledComponents`, so the list never repeats them. An empty list renders only
the guide pointer in the long description and no component clause in the plan
description.

The Websoft9 Console bullet always states the app-store capability, so every
application describes it in the same way, including applications with no
related apps. `app-special-cases.json` may add one verified `consoleExample`
for an application, rendered as `, such as <name>`; the example must be an
application the Console app store actually offers for that image, and the
rendered bullet stays at or under 110 characters.

`create --versions <URL-or-file>` defaults to the shared version source. The
`websoft9` entry supplies the Console release, preserving its complete patch
version. `--websoft9-version 2.2.8` explicitly overrides that release when it
matches the actual image. Missing releases are omitted rather than invented.
These are authoring inputs, not evidence of VM image contents. The current
public source had no Websoft9 release on 2026-11-28. Template `reviewNotes`
retain hardening/automation/AIOps capability review requirements.

The current Azure copy does not display the Websoft9 Console version.

The 2026-11-28 copy-template changes were local only. Previously saved drafts,
payloads and receipts were not rewritten or resubmitted.

Application facts default to the published catalog URL from
`config/sources.json`; this does not change the temporary Contentful catalog.
`--catalog` can select a local catalog. The title is application-neutral.
Required source fields are
`id`, `trademark` and `overview`; `summary` is required only when used by the template.
Optional null use-case/related-app arrays are absent rather than malformed arrays.
The source-backed `azure-catalog-fallbacks.json` supplies FFmpeg's overview only when
missing and never overrides explicit catalog content. No Contentful write occurs.

OS copy is authored once in the template's `os` data (`version: "26.04"`,
`suffix: "LTS"`). The `os` namespace exposes `name`, `version`, `suffix` and
`display` (currently `Ubuntu 26.04 LTS`). The name comes from the shared OS
catalog using `planConfiguration.operatingSystem.type`; both Plan name and
description use `{os.display}`. Catalog `versionExamples` are not release data
and never supply a missing version. These authoring fields are not added to
Azure's technical `operatingSystem` API object and do not verify or upgrade an
image. Changing OS vendor still requires technical capability/schema review.

Reusable platform text, reseller disclosure and privacy/support links were
observed on live VMLab WordPress and Mattermost listings on 2026-11-27. Their
URLs are recorded in the vendor profile and template. Source listings are not
proof of a new offer's image, hardening, SLA or fees. Authored claims remain
subject to the template's review notes. Private support/engineering contacts are
omitted during initial creation rather than copied or invented. `complete` reads
user-authored common contacts/CSP/preview audience from the VMLab profile's
`azureConfiguration` in `vendor.json`. Raw configure payloads are not persisted;
receipts use field hashes. The common metadata was explicitly seeded from neo4j
on 2026-12-05; reference offers are not runtime metadata sources.

## Listing field contract

`cli/azure_draft.py` declares the English VM listing field map in
`LISTING_FIELDS`, the Azure counterpart of the AWS adapter's `FIELD_SPECS`.
`validate_listing` enforces it for authored copy and for stored drafts, so a
per-product copy file does not need to repeat limits or rules.

| Authored key | Partner Center / API field | Limit | Rendered as |
| --- | --- | --- | --- |
| `name` | `title` | 200 characters, no emoji | Offer title |
| `searchResultsSummary` | `searchResultSummary` | 150 | Search result line |
| `shortDescription` | `shortDescription` | 256 | One paragraph on the details page |
| `descriptionSections` | `description` | 5,000 including HTML | `<p><b>` headings, `<p>`, `<ul><li>` / `<ol><li>` |
| `usefulLinks` | `generalLinks` | — | Link list |
| `privacyPolicyUrl` | `privacyPolicyLink` | HTTPS URL | Separate field |
| `supportWebsite` | `globalSupportWebsite` | HTTPS URL | Separate field |

Plan picker copy follows the same kind of limits: `name` ≤ 200 characters (the
plan label customers choose), `summary` ≤ 150 (the Marketplace line for that
plan) and `description` unbounded (Azure Portal plan details). The VM schema
does not restate them; confirm in Partner Center. Plan copy uses the same
two-component application display version as the search summary and short
description, so all three customer-facing fields agree. The compact search
summary fallback keeps that version instead of dropping it when the primary
sentence is too long.

The plan description describes the plan, not the offer: it names the image
contents and the operating model, keeps the plan's own display version so
version plans are distinguishable, and leaves the OS, software price and trial
to fields Partner Center renders itself. Because Partner Center expects plan
copy to explain what differs between plans, rendering fails when two plans
would share identical `summary` or `description` text.

Sources: the VM Offer listing page fixes Name at 200 characters or fewer and
forbids emojis; the `2026-11-01` listing schema enforces only `title` ≤ 200 and
leaves the other description strings unbounded. The 150 / 256 / 5,000 limits
are the Microsoft Marketplace listing limits for the search summary, short and
long description, not values that the VM-specific schema restates.
Confirm them in Partner Center before submitting, because the VM page itself
does not repeat them. The description HTML follows Microsoft's supported tag
list, with `p`/`b` for bold section headings, `p` for text and `ul`/`li` for
unordered lists or `ol`/`li` when the section sets `"ordered": true`.

Consequences of that field map, implemented by the adapter instead of restated
in each copy file:

- There are no Highlights, Keywords or free-text support fields. Feature
  callouts belong in a Description section, discovery uses title, search
  summary and categories, and support text lives in the Description plus the
  support website.
- The description is assembled from sections; source text is HTML-escaped.
  The renderer emits only the supported tags above. Microsoft also supports
  other inline formatting, but the renderer does not emit it, so
  authored Markdown would reach the page as literal text. Numbered source
  prefixes such as `1.` are not needed: mark the section ordered and the
  renderer emits an `ol`.
- `validate_listing` (called by `validate_payload`) rejects unsupported tags,
  over-limit or empty fields, emoji in the title, and links that are not
  unsigned HTTPS URLs.

Contractions and possessives such as `What's` or `app's` render as HTML entities,
so the adapter prints a non-blocking warning with a full-form suggestion (`what
is`, or `the ... of ...`). Prefer wording without apostrophes; a warning never
stops rendering.

Copy review is not machine-checkable. Bracketed values such as `[N]` or
`[$X per core per hour]` are unfilled inputs, and every factual claim must be
confirmed before submission. Delete a sentence that is not true rather than
softening it. The Azure template records outstanding claims in `reviewNotes`.

## Commands

### Refresh copy and version plans

`azure-draft update` refreshes an existing, never-published offer's English copy
and updates exactly mapped existing plans for distinct explicit non-commercial versions.
`latest` is ignored; if no eligible release remains, offer-level copy is
refreshed and Plans are left untouched. Plan count and copy follow the catalog's
`multiVersion` flag: without it the app has exactly one version plan and one
advertised version; with it every eligible release becomes a plan and is
advertised. Application versions and OS variants are never cross-combined:
OS-variant plans are not version slots and are only allowed for single-version
applications. A multi-version app uses one OS per offer; selected version plans
on different OS families are rejected. An existing offer that manages more than
one version slot but has no flag is rejected before any write, so plans and
listing copy cannot silently diverge. Plan names, summaries and
descriptions use the same two-component application display version as the offer
copy; exact releases are recorded in receipts; Plan IDs are stable source-position
slots, not versions.

A version tag is never rejected for its shape. A leading `v` is removed, along
with non-meaningful trailing segments such as `-lts`, `-latest`, `-management`,
`-jupyter`, `-apache`, `-ce`, `-community`, `-xe`, `-cli`, `-rc.x`, build/serial
tails and OS base-image codenames. Meaningful segments such as `jdk21` and
date-based releases stay. Branch labels such as `main` are accepted. If two
distinct tags clean to one label, the original tags are kept for those Plans;
if two labels share the two-component display, the full label is used for the
colliding Plans. No version collision blocks the update. Each Plan renders the
shared name, summary and description template with only its own version; its
name includes the OS. Overlong summaries use the template's explicit compact
fallback, then undergo the same character-limit validation.

The first selected version maps to `standard`, then `release-2`, `release-3`, ….
Existing legacy IDs are retained through `config/azure-plan-mappings.json`, never
guessed from old names or lexically sorted. Both update adapters share this exact
mapping policy. Missing, surplus, unmapped or ambiguous plans are reported in
`planStructure`; only matched existing overviews are updated. Pricing, technical
configuration and existing images remain untouched by this copy-only command.
It never creates a plan, even when none exist. `complete` is the separate initial
configuration operation: when no plans exist it creates exactly one overview per
selected version with stable slot IDs. Plan count changes after that require
separately approved structural maintenance, not a daily update.

```sh
# Read-only preview; checks seller ownership, app identity and current schemas.
mk --env-file .secrets/azure-vmlab.env offer azure-draft update \
  --app activepieces --offer-id ap7k3m9x

# Save only the draft's copy and version Plans.
mk --env-file .secrets/azure-vmlab.env offer azure-draft update \
  --app activepieces --offer-id ap7k3m9x --submit

mk --env-file .secrets/azure-vmlab.env offer azure-draft update-status \
  --offer-id ap7k3m9x --receipt <receipt-path-returned-by-update>
```

Updates reject uploaded images, published targets, foreign resources and
unauthorized field changes. An offer-scoped lock prevents concurrent CLI writes;
the live snapshot is checked again before one non-retried POST. Rotating signed
Logo URLs are compared by resource path, excluding temporary query credentials.
Unique receipts
contain only public Plan metadata and field hashes, never raw backend data.
An unverified/unknown prior update blocks another update; a confirmed failure
before POST is recorded as `not-submitted` and does not block a later attempt.
Status reads once and
verifies both edited fields and untouched resources. Field persistence and API
business-validation success are reported separately; no submission, lifecycle,
image upload, support/contact replacement or private-audience synchronization is
authorized. After an update, its `update-status` receipt supersedes earlier copy
snapshots for verification.

Performance: one `update` invocation verifies seller ownership and resolves the
product once. Before POST it still freshly reads that product's draft tree and
submission state and rechecks app identity, transaction eligibility and snapshot
equality. It does not repeat seller/public catalog discovery at this stage.
Public schemas are cached only in the command's in-memory `UpdateContext`; each
payload is validated again, and a new invocation fetches fresh schemas. Standalone
`post` callers without a matching verified context retain full discovery checks.
No credentials or backend resources are cached on disk, and no safety check or
POST retry behavior is relaxed.

### Initial creation and legacy setup

```sh
# Render locally only; no seller authentication or seller write.
mk offer azure-draft create --app activepieces --offer-id ap7k3m9x

# Explicitly create the draft, with isolated VMLab credentials.
mk --env-file .secrets/azure-vmlab.env offer azure-draft create \
  --app activepieces --offer-id ap7k3m9x --submit

# Read job status and, when successful, verify the saved draft fields.
mk --env-file .secrets/azure-vmlab.env offer azure-draft status \
  --offer-id ap7k3m9x

# Read-only setup inspection (uses local metadata; does not write remotely).
mk --env-file .secrets/azure-vmlab.env offer azure-draft complete \
  --app activepieces --offer-id ap7k3m9x

# Explicitly save approved setup fields in the existing draft.
mk --env-file .secrets/azure-vmlab.env offer azure-draft complete \
  --app activepieces --offer-id ap7k3m9x --submit

# Check completion and verify hashes of saved fields without exposing values.
mk --env-file .secrets/azure-vmlab.env offer azure-draft complete-status \
  --offer-id ap7k3m9x

# Save explicit plan settings; CSP business metadata is in listing/vendor.json.
mk --env-file .secrets/azure-vmlab.env offer azure-draft configure-plan \
  --offer-id ap7k3m9x --submit

# Verify the latest plan change, including CSP fields, without printing contacts.
mk --env-file .secrets/azure-vmlab.env offer azure-draft configure-plan-status \
  --offer-id ap7k3m9x

# After inspecting the previous job, save only revised recommendations/CSP opt-in.
mk --env-file .secrets/azure-vmlab.env offer azure-draft refine-plan \
  --offer-id ap7k3m9x --submit
mk --env-file .secrets/azure-vmlab.env offer azure-draft refine-plan-status \
  --offer-id ap7k3m9x
```

The Offer ID is exactly eight lowercase ASCII letters/digits and is supplied
explicitly. It is immutable after creation and must not be confused with the
server-generated durable product UUID.

## Safety and recovery

- Use only `AZURE_VMLAB_*`; no fallback to Websoft9 credentials.
- Before writing, verify an authenticated live product against VMLab's public
  publisher catalog, then query the candidate ID across offer types. An
  existing ID blocks creation instead of updating that offer.
- Closed resource/field allowlists reject publishing, lifecycle changes,
  private audience synchronization and image writes. The plan command permits
  only the specifically requested rate, trial and reservation discounts.
- POST is attempted once, never automatically retried. Redirects are blocked.
- Payload and sanitized receipt live under ignored
  `data/.work/azure-vmlab/<offer-id>-{draft,receipt}.json`. Persist request intent
  before POST and job ID immediately after acceptance. The receipt prevents
  repeat submission. A differing local payload is not overwritten.
- On a timeout or missing job ID, inspect Partner Center before retrying.
  Do not remove the receipt merely to force another POST. The server might
  already have created the offer.
- Status performs a bounded read, not a waiting loop. Successful completion is
  followed by draft resource-tree read-back and field-by-field comparison with
  the hash-protected local payload. Only sanitized status/identity data is
  retained; tokens and raw seller trees/contacts are never stored or printed.
- Draft vendor copy remains subject to its review notes. Saving a draft does
  not override review requirements or authorize publication.

## Approved draft setup

`cli/azure_draft_setup.py` implements a separate closed setup with nine offer/logo
resources plus two overview resources per selected version (eleven total for one version):

- `property`: `standardMicrosoft`, empty general/custom amendments and custom
  terms, plus **IT & Management Tools → Business Applications** only when the
  draft has no category selection. An existing selection is preserved; the
  template categories are a fill for blank drafts, not a replacement. The
  template category IDs are confirmed against VMLab Mattermost and the current
  Microsoft taxonomy; this category supports Azure portal discovery.
  `complete` reports `categorySource` as `preserved` or `template`, and only a
  structurally unusable existing value stops the run for manual review. A
  category without a subcategory is valid (Partner Center returns an empty
  subcategory list) and is preserved verbatim.
- `listing`: preserve current public copy and add support, engineering and CSP
  contacts/marketing URL from local `vendor.json`, never from reference offers.
- `price-and-availability-offer`: exactly one `subscription` preview audience,
  authored as one labelled subscription in local vendor configuration.
  This is **Preview Audience**, not plan private audiences. No private-audience
  synchronization resource is permitted.
- `plan`: `standard`, `release-2`, `release-3`, …, one per eligible selected
  application version, alias rendered from that version and OS, Azure Global only.
  Each `plan-listing` supplies its English name, summary and description and is
  verified against its own plan identity, independent of read-back order.
  No pricing or technical configuration is inferred from another offer.
- Three `listing-asset` resources: Large, Medium and Small logo slots use their
  own authorized source URLs on every update:
  `vmlab-logo-216.png`, `vmlab-logo-90.png` and `vmlab-logo-48.png` under
  `https://libs.websoft9.com/marketplace/azure/`. An existing slot is deleted
  (`lifecycleState: deleted`) and re-created without a durable ID so Partner
  Center ingests the current image. Uploaded image bytes are not verified; no
  external token is forwarded.
- `commercial-marketplace-setup` and `reseller`: apply the template's explicit
  transactability and CSP/reseller policies, preserving other existing fields.
- `requestPrivateOfferEnabled` defaults to true. `customer-leads` selects Azure
  Table using `vmlabdata`/key1 metadata from the vendor profile. Completion fetches
  the key through ARM using the existing VMLab service principal, never a stored
  connection string. Account-scoped ListKeys is sufficient; adding read enables the
  Table/shared-key preflight. Permission profiles and masked-secret verification are
  documented in [azure-offer-update.md](azure-offer-update.md#azure-table-leads-and-runtime-credentials).
  Initial `create` still saves copy only and never persists a lead connection string.

The template's `draftSetup` contains configuration policy only. Contacts and the
subscription are maintained in `vendors[id=vmlab].azureConfiguration`. Invalid or
missing local metadata stops setup with a field-specific error. The target
must match the explicit application in the authenticated account with no prior preview
or live submissions and no existing plans. Setup cannot overwrite existing
plans or edit previously published products.

Before writing, apply the closed resource/field allowlist and validate all
resources against current public Microsoft schemas. Persist only sanitized
metadata, source image hash and field hashes in
`data/.work/azure-vmlab/<offer-id>-setup-receipt.json`, then issue one POST.
Never persist the raw setup payload. Repeat setup is blocked by its receipt;
status reads verify the saved field hashes and retain no raw private values.
Do not treat a running job as a completed upload or successful update.

## Explicit plan configuration

`cli/azure_draft_plan.py` operates on the single unpublished `standard`
plan of the explicitly selected VM draft, with no uploaded image versions. It preserves
existing contacts, markets, audience and public content, except for correcting
the stale claim that the draft has no software price. Four resources are sent:
English listing, plan pricing, technical configuration and plan listing.

User-authored CSP business values are maintained in `data/listing/vendor.json`
under `vendors[id=vmlab].azureConfiguration`: `cloudSolutionProviderContact`
with `name`, `email`, `phone` (digits and spaces), and
`cloudSolutionProviderMarketingMaterials` with an unsigned HTTPS URL.
`configure-plan` reads this metadata through the template's `vendorId`; the
former `--csp-config` env-file option is removed. No CSP environment inputs or
backend fallback are used. Empty fields are allowed in staged vendor data but
block CSP-consuming commands until confirmed values are supplied. Raw backend
contact/audience data remains in memory. The supplied CSP email spelling is
preserved, not automatically corrected.

Authoring and validation now read the same current template settings; rate, trial,
reservations, recommended sizes, ports and capabilities are not separately fixed
in the validator. Replacement price copy and plan template copy use those settings.
Initial creation also validates current public schemas before POST. Legacy write
stages share an offer-scoped lock and check prior terminal job state before writing.

The current, explicitly approved configuration is stored as public fields in
the Azure template's `planConfiguration`:

- PAYG, `perCore`, USD **0.027/vCPU/hour**. USD is the documented implicit base
  currency for this input mode; no unsupported currency field is sent.
- Trial: `month`, `1`. Software reservations: `year`, `1`, 10% savings and
  `year`, `3`, 40% savings. This is software pricing; infrastructure/third-party
  charges are separate, including during the software trial.
- `x64Gen2`, SKU `standard`, security type `trusted`; OS family `linux`, vendor
  `ubuntu`. No Ubuntu release or image source is invented.
- Recommended sizes, revised on 2026-11-28, in order:
  `d2alds-standard-v7`, `d2ads-standard-v7`, `d4alds-standard-v7`,
  `d4ads-standard-v7`, `e2ads-standard-v7`. These use Marketplace size
  identifiers, not ARM names such as `Standard_D2alds_v7`. Microsoft documents
  these v7 series as requiring OS images with NVMe support; actual image
  compatibility and regional availability remain unverified.
- Ports: HTTP 80, HTTP 443, Websoft9 Console 9000 and Applications 9001–9010,
  all protocol `both`. Port 9000 is a management endpoint: restrict actual
  deployment access as appropriate; editing this listing does not modify NSGs.
- Supports extensions, backup, accelerated networking, NVMe, cloud-init,
  Microsoft Entra login and remote connection are enabled as requested draft
  capabilities, **not as verified image capabilities**.
- `networkVirtualAppliance`, `supportsHibernation`, and
  `requiresCustomArmTemplate` are false by explicit user agreement. Activepieces
  is not an NVA; current Azure docs state Linux hibernation is incompatible
  with Trusted Launch.
- VM image versions remain empty. Capability flags require actual image tests
  before publication. No resource deployment, image upload or launch occurs.

There is no independent price-increase direction field in the current resource
schema. This is initial pricing of an unpublished plan, not an increase of a
live plan; the receipt explicitly records `priceChangeDirectionApplicable:
false` rather than inventing an API field or claiming it was saved.

The same one-POST/no-retry and protected receipt rules apply. Only hashes and
sanitized metadata are stored in `<offer-id>-plan-receipt.json`. Once plan
configuration supersedes the earlier listing snapshot, use
`configure-plan-status`; earlier snapshot verification commands direct the
caller to the latest stage rather than reporting an expected content change as
an unexplained failure.

Schema validation is not full business validation. Azure can persist some or
all draft fields while returning `jobResult: failed`, for example when an
image type has no actual image version. Status preserves that failure, reads
back requested fields, and reports field verification separately from job
validation. Do not retry the whole payload blindly after such a partial
save. Integral JSON floats in reservation savings are normalized for
comparison (10.0 equals the submitted 10); this never changes the price.

### Scoped refinement

`refine-plan` is a new, separately receipted change, not a retry of the failed
price/technical request. It first verifies the previous job is terminal and
its saved fields still match, then rechecks account ownership, never-published
status and the single image-free standard plan. Only technical configuration
and `reseller` resources are sent. Technical fields are preserved except for
the five approved recommended sizes; the existing SKU allows only `trusted`.
The current schema has no independent default-security field, so no such
field is invented. Reseller state changes from `notSet` to `all`, with empty
audiences, mapping to **Any partner in the CSP program**. CSP contacts and
marketing URL are not changed; opt-in does not publish the offer.

Request intent and sanitized hashes are saved to
`<offer-id>-refinement-receipt.json` before one POST. Old plan receipts remain
intact. `refine-plan-status` verifies the technical/reseller fields and the
unchanged previous listing/pricing fields; `configure-plan-status` directs
callers to this newer snapshot once a refinement receipt exists.

## Verified creation

On 2026-11-27, the Activepieces draft with external Offer ID `ap7k3m9x` was
created in VMLab. Configure job `d5981df4-f6c8-4917-b470-6a61c0212759`
completed with `succeeded`; draft resource-tree read-back matched all submitted
English listing fields. Durable product ID:
`product/0c143bb0-fe9f-41a0-8f15-0a34f308ec1b`.
At initial creation only product/listing resources were submitted; no
publication was requested.

The subsequent approved setup job `74e549ac-eb8c-4cd1-ba51-7da9c93f5aba`
completed with `succeeded` on 2026-11-27. Read-back verified the unamended
standard contract, selected category, both contact records, exactly one
VMLab preview subscription, the `standard` plan overview and three logo
slots. Azure normalizes the imported logo's friendly name to its filename;
verification handles only this observed normalization. The source image is
216×216. Logo image bytes are not verified after upload.
Plan durable ID:
`plan/0c143bb0-fe9f-41a0-8f15-0a34f308ec1b/ebc4a2e6-d09f-4d4b-b2af-b3085c7b5c01`.
At that setup stage, VM image/versions and pricing were still unconfigured.
The offer remained draft.

The plan configuration job `806b4cb0-8fa7-4630-bae5-b5a5604b4ca3` completed on
2026-11-27 with **failed** business validation: each image type requires at
least one active or deprecated VM image, and x64 Gen2 currently has none.
Nevertheless, resource-tree read-back verified all requested CSP, pricing,
trial, reservation and technical fields, plus the corrected listing copy.
The receipt records `planConfigurationVerified: true` separately from
`jobValidationPassed: false`. No retry or image upload was performed; a valid
Activepieces image and version must be supplied before validation/publication
can be completed. The offer remains draft.

On 2026-11-28, refinement job `4f8e3761-2b97-40ef-9623-657ff3c2d2a9`
completed with **failed** business validation. Its only two business errors
were the same missing-image errors described above. Read-back verified the
five v7 recommendations in order, the sole `trusted` security type, and
`resellerChannelState: all` with no specific partner audience. Previous
pricing, trial, reservations, contacts and listing copy also remained matched
to their original field hashes. The new receipt again separates saved fields
(`planConfigurationVerified: true`) from complete business validation
(`jobValidationPassed: false`). No image was added or offer published.

## Official references

- https://learn.microsoft.com/en-us/partner-center/marketplace-offers/product-ingestion-api
- https://learn.microsoft.com/en-us/partner-center/marketplace-offers/azure-vm-offer-listing
- https://learn.microsoft.com/en-us/partner-center/marketplace-offers/supported-html-tags
- https://schema.mp.microsoft.com/schema/product/2026-11-01
- https://schema.mp.microsoft.com/schema/listing/2026-11-01
- https://schema.mp.microsoft.com/schema/configure/2026-11-01
- https://schema.mp.microsoft.com/schema/property/2026-11-01
- https://schema.mp.microsoft.com/schema/price-and-availability-offer/2026-11-01
- https://schema.mp.microsoft.com/schema/plan/2026-11-01
- https://schema.mp.microsoft.com/schema/plan-listing/2026-11-01
- https://schema.mp.microsoft.com/schema/listing-asset/2026-11-01
- https://learn.microsoft.com/en-us/partner-center/marketplace-offers/marketplace-categories-industries
- https://learn.microsoft.com/en-us/partner-center/marketplace-offers/azure-vm-plan-pricing-and-availability
- https://learn.microsoft.com/en-us/partner-center/marketplace-offers/azure-vm-plan-technical-configuration
- https://learn.microsoft.com/en-us/azure/virtual-machines/trusted-launch
- https://schema.mp.microsoft.com/schema/reseller/2026-11-01
- https://learn.microsoft.com/en-us/partner-center/marketplace-offers/azure-vm-resell-csp
- https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/general-purpose/daldsv7-series
- https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/general-purpose/dadsv7-series
- https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/memory-optimized/eadsv7-series
