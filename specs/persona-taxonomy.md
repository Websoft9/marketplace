# Persona taxonomy (local candidate table)

`config/personas.json` is the local, English-authoritative persona table. It is
a **candidate dataset** and is not pushed to Contentful yet. The table exists so
the taxonomy can be reviewed, tested and assigned before a Contentful content
type and product fields are created.

The Chinese review sample is `data/samples/personas.zh-CN.json`. It is a
translation overlay keyed by persona id, following the existing
`config/industries.json` / `data/samples/industries.zh-CN.json` pattern.

## Three layers

| Layer | Field group | Purpose | Example |
| --- | --- | --- | --- |
| Job family | `groups` | Coarse navigation and filtering | `engineering-it` |
| Generic role | `roles` | Cross-industry role shown on product pages | `developer`, `accountant` |
| Industry persona | `personas` | Industry-specific role for vertical pages | `teacher`, `policy-analyst` |

The generic role list deliberately excludes industry-native roles, seniority,
employment mode and technology stacks. Personas are the exception layer and are
only meaningful together with a buyer industry.

Buyer industries come from [`config/industries.json`](../config/industries.json)
and stay a separate dimension. A persona must reference one or more existing
industry ids.

## Schema

### Top level

| Key | Type | Required | Notes |
| --- | --- | --- | --- |
| `schemaVersion` | integer | yes | Currently `1`. |
| `groups` | array | yes | Non-empty; unique `id`. |
| `roles` | array | yes | Non-empty; unique `id`. |
| `personas` | array | yes | Non-empty; unique `id`. |

### Group

| Key | Type | Required | Notes |
| --- | --- | --- | --- |
| `id` | string | yes | Lowercase slug. |
| `name` | string | yes | English display name. |
| `description` | string | no | Short purpose statement. |

### Role

| Key | Type | Required | Notes |
| --- | --- | --- | --- |
| `id` | string | yes | Lowercase slug; must not collide with a persona id. |
| `name` | string | yes | English display name. |
| `group` | string | yes | Must reference a group `id`. |
| `tier` | string | yes | `core` or `specialist`. |
| `description` | string | yes | What the role does and what it is not. |
| `aliases` | array of strings | no | Search synonyms. |

### Persona

| Key | Type | Required | Notes |
| --- | --- | --- | --- |
| `id` | string | yes | Lowercase slug; must not collide with a role id. |
| `name` | string | yes | English display name. |
| `industries` | array of strings | yes | 1–3 existing industry ids; no duplicates. |
| `roles` | array of strings | no | 0–3 generic role ids. Empty is allowed for clinical or end-user personas with no generic equivalent. |
| `personaType` | string | yes | `practitioner`, `end-user`, `administrator` or `buyer`. |
| `status` | string | yes | `active`, `candidate` or `draft`. |
| `description` | string | yes | Use case and boundary; must say what the persona is not. |
| `aliases` | array of strings | no | Search synonyms. |

## Status lifecycle

| Status | Meaning | Production use |
| --- | --- | --- |
| `active` | Reviewed and approved for a vertical page or detail page. | Yes |
| `candidate` | Plausible and mapped, pending evidence and coverage review. | No, unless explicitly promoted |
| `draft` | Long-tail or low-confidence entry kept for future review. | No |

Active personas are currently limited to Education and Public Sector, plus the
shared `researcher` persona that also applies to Life Sciences. Every industry
is covered, but all other entries are `candidate` or `draft` so the table has
complete coverage without pretending the assignments are production-ready.

## Coverage and cardinality

- Every buyer industry in `config/industries.json` must have at least one
  persona. `load_personas()` fails if coverage is missing; use
  `require_coverage=False` only when inspecting a partial draft.
- A product may reference at most two personas. The first is the primary
  persona; the second is optional.
- Personas are not a global filter. They are shown on vertical pages and,
  optionally, on a product detail page under “Typical users”.
- Generic roles remain the global filter and the only role dimension in the
  public catalog artifact.

## Validation

`cli/personas.py` validates the table and exposes the shared loaders:

```python
from cli import personas

table = personas.load_personas()
personas.personas_for_industry("education")
personas.roles_by_group()
personas.persona_ids()
personas.role_ids()
personas.uncovered_industries()
```

The loader checks:

- schema version, required fields and lowercase slug ids;
- duplicate group, role and persona ids;
- role group references and allowed tiers;
- persona industry and role references;
- allowed persona types and statuses;
- duplicate industries or roles inside one persona;
- persona/role id collisions;
- full industry coverage.

Run the focused tests with:

```sh
python3 -m unittest tests.test_personas
```

## Adding or changing an entry

1. Pick an existing industry id from `config/industries.json`. Do not add a
   free-form industry here.
2. Prefer an existing generic role mapping. If no generic role fits, leave
   `roles` empty and explain the gap in `description`.
3. Set `status` to `candidate` or `draft` until the entry has evidence and a
   reviewer.
4. Add Chinese `name` and `description` to the sample overlay.
5. Run `python3 -m unittest tests.test_personas`.

## Later Contentful migration

When the table is approved for Contentful, use a content type separate from
`aboutAppPersonnel`:

- `aboutIndustryPersona` with `key`, `title`, `description`, `personaType`,
  `industries` (links to `delivery`), `roles` (links to `aboutAppPersonnel`),
  `aliases`, `position` and `enabled`;
- `product.industryPersona` as an array of links, maximum two;
- cross-field validation in the CLI: persona industries must intersect product
  industries, enabled personas only, no duplicates, and product industry must
  be present when personas are used.

The local JSON remains the review source until that migration is explicitly
approved.
