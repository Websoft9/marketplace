# App-specific offer settings

Shared AWS and Azure templates render every application. Some applications need a
different label, sentence or version wording. Those settings are declared per
application in a repository file; they are not facts and do not belong in
Contentful.

## Ownership

| Source | Owns |
| --- | --- |
| Contentful catalog item | Application facts: `trademark`, `overview`, `keywords`, `usecases`, `relatedApps`, `summary`, `hasenterprise`, `entityId`, `targets`, `offerCodes` |
| `data/listing/templates/` | Offer structure and default copy |
| `data/listing/vendor.json` | Shared vendor statements |
| `data/listing/app-special-cases.json` | Per-application rendering flags and wording |
| `config/os-catalog.json` | Shared OS family names, displays and recognized aliases; not per-application offer declarations |
| `catalog.contentOverrides` | Last-resort literal override; reviewed per listing |

`hasenterprise` stays a fact: "a separately licensed commercial edition
exists". It must not decide how the open-source edition is named.

## File

`data/listing/app-special-cases.json`, schema version 1, keyed by catalog
application id:

```json
{
  "schemaVersion": 1,
  "apps": {
    "odoo": { "multiVersion": true },
    "mongodb": { "multiVersion": true, "editionLabel": "Community Server", "titleTrademark": "Document DB" },
    "redis": { "multiVersion": true, "editionLabel": "Open Source" },
    "graylog": { "editionLabel": "Open" },
    "haproxy": { "multiVersion": true, "multiOffers": ["Ubuntu", "Debian"] },
    "wordpress": { "multiOffers": ["", "Multisite"] },
    "chroma": { "consoleExample": "Open WebUI" }
  }
}
```

Supported slots (all optional):

| Slot | Type | Meaning | Default when absent |
| --- | --- | --- | --- |
| `editionLabel` | string | Name of the edition this offer provides. Empty string means no label at all | `Community Edition` when `hasenterprise` is true, otherwise empty |
| `pricingLead` | string | First sentence of the "What you pay for" section | `<trademark> <editionLabel>` when a label exists, otherwise `No separate license fee is charged for the application.` |
| `titleTrademark` | string | Brand name used in the public offer title (`ProductTitle` for AWS, listing `title` for Azure) when the marketplace title cannot use `catalog.trademark`; plan names, aliases and other fields keep the catalog value | `catalog.trademark` |
| `consoleExample` | string | One application the Console app store verifiably offers for this image, appended to the included-apps bullet as `, such as <name>` | no example; the bullet still states the app-store capability |
| `multiVersion` | boolean | Require multiple Azure version plans and advertise version selection when the versions source has two or more values | `false` |
| `multiOffers` | string[] | Offer variants published for this application. Each entry is an OS family (`Ubuntu`, `Debian`), a non-OS label (`Multisite`), a combination (`Ubuntu; Multisite`), or the empty string for the base offer with no extra label. Use `[""]` for a base-only application and `["", "Multisite"]` when both a base and a labeled offer exist. | no declared variant set; the resolver may still discover variants from the listing |

Only applications with `multiOffers` support an explicit `--offer` selection,
including `base`. This restriction also applies when `--code` requests a forced
override. Without an explicit selection the resolver can discover OS variants
from live listings; non-OS labels require a declared label in the title, not a
summary statement that the application supports the feature.

OS names/aliases are loaded from [the shared OS catalog](os-catalog.md), not a
code-side table. Version examples in that file do not permit OS version suffixes
in `multiOffers`; offer variants still use the family name only.

Do not add per-application slots that duplicate catalog facts. Add a slot only
when the shared template or version source cannot express the difference.

`multiVersion` is the single gate for multiple Azure version plans and for
multi-version copy. It is a curation flag, not a derived fact: adding a version to
`apps-verson.json` must not silently change published wording or the number of
plans. Without it an application has exactly one version plan and advertises one
version. With it, every eligible version becomes a plan and is advertised.
Application versions and OS variants are independent axes and are never
cross-combined. OS-variant plans (`Ubuntu`, `Debian`, and legacy OS-named IDs)
are structure, not application versions, and do not require this flag. They are
only allowed for single-version applications. A multi-version application uses
one OS per offer; its version plans must not multiply by OS. Existing offers that
already manage more than one version slot (`standard`, `release-2`, … or an
authored mapping) must set the flag or be reduced to one version plan before an
update; the update adapters reject the mismatch.

## Rendering contract

`render()` in `cli/offer.py` resolves the entry before formatting placeholders
and exposes an `editions` namespace:

- `label` / `labelSpaced` / `hasLabel`
- `pricingLead`

Templates reference those values and do not concatenate or branch on edition
names. The three edition-dependent strings in `data/listing/templates/aws-ami.json`
use this namespace instead of `catalog.hasenterprise`.

It also exposes a `branding` namespace with `titleTrademark`, which defaults to
`catalog.trademark`. Only the public offer title uses it (AWS `ProductTitle`,
Azure listing `title`); plan names, the long description, pricing copy and
trademark statement keep the catalog trademark. Offer-code title variants insert
their labels after `titleTrademark`, not after the catalog value.

A `console` namespace exposes `example` and `exampleSuffix` (`, such as <name>`
or an empty string) for the one verified app-store example. The Azure included
apps bullet always states the app-store capability, so applications without an
example still describe the same feature; the example may only name an
application the Console app store actually offers for that image, and the
rendered bullet stays at or under 110 characters.

The Azure draft adapter uses the same edition/branding helpers and shared
`version_values()` display logic. Its public offer title uses special branding,
while plan names, the offer alias (`<catalog trademark> with Websoft9`) and body
use the real trademark. `versions.included` adds a single eligible release or the curated
multi-version selection suffix to its HTML description. Console releases keep
their complete patch version and are separate from application version choices.

`multiVersion` is read directly by `render()`; it enables the multi-version
`{versions.choice}` wording and the `... for selection` suffix when the versions
source provides at least two values. The Azure update adapters apply the same
flag before plan generation through `plan_versions()`, so copy and plans use the
same eligible set. Values that name a commercial edition
(`enterprise` or a standalone `ee` token, such as `5.26-enterprise` or
`5.26-ee`) are excluded before this count because the offer provides the
open-source edition.

The resolved edition values for an application are part of `sourceHash`, so
editing its label or pricing sentence makes an existing reviewed plan stale.

## Validation

`mk offer build` fails when:

- the file has an unknown `schemaVersion`, a non-object entry or a wrong slot type;
- an entry uses an unsupported slot;
- a `multiOffers` entry has an empty `;` part, names more than one OS, or uses an OS family with a version;
- a text override is empty or has surrounding whitespace;
- the rendered offer still contains an unresolved placeholder or two consecutive
  spaces.

Entries for applications not yet in the catalog are allowed, so a new application
can be prepared before its catalog item exists. Remove the entry when an
application is retired.

## Out of scope

- Structural differences (extra sections, different order): use a separate
  template file whose `templateId` matches the catalog item, or extend the
  shared template. Do not fork the template for wording.
- New Contentful fields for presentation copy.
- `contentOverrides.LongDescription`: it desynchronises the review preview from
  the submitted content, because `preview.longDescriptionSections` is rendered
  before overrides are applied.
