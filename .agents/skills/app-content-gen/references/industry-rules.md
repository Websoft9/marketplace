# Buyer industry rules

Read this file only when `industry` is selected. It defines how to assign the
buyer industries that a catalog application serves.

## Field contract

- `industry` is an array of **buyer-industry ids** from
  `config/industries.json`. The table is authoritative; do not add, rename or
  translate industries in generated data.
- Store ids such as `retail` and `manufacturing`, never display titles such as
  `Retail` or free-form labels such as `ecommerce`.
- Count depends on the product role:
  - **horizontal infrastructure**: exactly **1** id, usually
    `software-it-services`;
  - **business software**: **1–10** ids, using the vendor's official industry
    list when one exists;
  - **vertical solution**: **1–4** ids.
- The first id is the primary industry. Keep secondary ids in ascending id
  order so diffs are stable.
- `mk catalog verify --fields industry --profile generated` rejects unknown ids,
  titles, duplicates, empty arrays and more than ten ids.
- `mk catalog push` resolves each id to a linked `delivery` entry. A missing
  target entry is an error, not a new industry.

## Meaning

`industry` answers one question:

> Which buyer industries would recognize this application as a solution to a
> problem they have?

It does **not** describe:

- the application's functional category;
- the vendor's own industry;
- every industry that could technically run the software;
- a wish-list of target markets without evidence.

A software vendor is not automatically `software-it-services`. A generic
database is not automatically relevant to every industry in the table.

## Product roles

Decide the role before selecting industries, because the evidence and count
rules differ.

| Role | Examples | Industry source | Count |
| --- | --- | --- | --- |
| Horizontal infrastructure | databases, runtimes, message brokers, CI/CD, monitoring, identity, container platforms, AI inference | no official industry page needed | 1, usually `software-it-services` |
| Business software | CRM, ERP, CMS, ecommerce, helpdesk, marketing automation, PIM, document management, LMS, BI | vendor's official industries/solutions page; otherwise modules, workflows and public customer evidence | 1–10 |
| Vertical solution | an app built for one sector, such as a hospital system or a construction platform | official positioning and customer evidence | 1–4 |

A business application with an official industry list is not "horizontal
infrastructure". Do not collapse it to `software-it-services` just because it
is sold to many industries.

## Evidence and research budget

Use model knowledge first. These applications are well-known, and an exhaustive
website review is not required. The goal is a defensible classification, not a
citation for every label.

| Evidence | Use |
| --- | --- |
| Official positioning such as "for healthcare" or a named industry solution | Strong |
| Official customer story or case study in the industry | Strong |
| Official documentation with industry-specific compliance or workflow (HIPAA, ITAR, EDI, clinical trials, PCI scope) | Medium, combine with another signal |
| Marketplace category that explicitly names the industry | Medium |
| `keywords`, `usecases`, generic "can be used by" statements | Weak; not sufficient alone |
| Third-party listicles, competitor tags, assumptions from the app name | Not evidence |

Research budget:

- **Business software with an official industry page**: use that page as the
  authoritative vendor list. Do not substitute model memory when the vendor
  publishes such a page.
- **Business software without an official industry page**: infer from the
  product's modules, workflows, target users, official feature/audience pages,
  public customer stories, partner ecosystem or marketplace category. Inference
  is allowed but each industry needs a concrete basis; usually keep 2–6 ids, up
  to 10. Do not collapse to one id unless only one industry has a real basis.
- **Horizontal infrastructure**: no industry-page research is required. Use
  `software-it-services` unless there is specific vertical evidence.
- **Vertical solutions**: use the official positioning page and at most one
  customer story when the primary industry is unclear.
- Outside the above, use existing knowledge and the app's current catalog copy.
- Do not crawl documentation, blog indexes, review sites or many customer
  stories to manufacture support. One targeted page per app is the normal
  budget; if targeted checks do not settle it, infer from the product's
  workflows and report the confidence.

The run report should state the basis for the final labels, especially for
secondary industries and any low-confidence decision. Do not put evidence URLs
or rationale into the catalog.

## Selection procedure

1. **Classify the product role.** Horizontal infrastructure, business
   software, or vertical solution.
2. **Build the candidate set.**
   - Business software: read the vendor's official industries/solutions page
     and map every listed industry to a standard id. Keep the vendor order for
     priority. Drop terms that do not map instead of inventing an id.
   - Business software with no official industry page: infer from modules,
     workflows, target users, official feature/audience pages, public customer
     stories, partner ecosystem or marketplace category. Each inferred id needs
     a concrete basis; do not default to a single id when several workflows map
     to different industries.
   - Vertical solution: use official positioning and, if needed, one customer
     story.
   - Horizontal infrastructure: candidate is `software-it-services`; add a
     vertical only with specific evidence.
3. **Choose the primary industry.** Use the strongest signal:
   - the vendor's first or most prominent official industry;
   - explicit vertical positioning;
   - repeated customer evidence in one industry;
   - for horizontal infrastructure, `software-it-services` when the primary
     buyer is software, IT or platform teams.
   If no industry is defensible, leave the app out and report it; do not invent
   a primary.
4. **Choose secondary industries.**
   - Business software: include the mapped official industries, up to 10 total
     including the primary. When the official list maps to more than 10 distinct
     ids, keep the 10 most prominent using vendor order, dedicated sub-industry
     page count, or explicit category emphasis; report the omitted ids and the
     basis.
   - Vertical solution: add at most three more, each with its own independent
     basis.
   - Horizontal infrastructure: no secondaries unless there is separate vertical
     evidence.
5. **Resolve adjacent categories.** When the vendor explicitly combines or
   lists them separately, follow that evidence:
   - `banking` vs `capital-markets`;
   - `retail` vs `wholesale-distribution`;
   - `communications` vs `media-entertainment`;
   - `manufacturing` vs `high-tech` vs `chemicals`;
   - `life-sciences` vs `healthcare`.
   A combined vendor term such as "wholesale and retail" may legitimately map to
   both only when the page explicitly covers both.
6. **Order the result.** Primary first; secondary ids sorted ascending.
7. **Review the count.**
   - Horizontal infrastructure: exactly 1.
   - Business software: 1–10, with the official list as the main input.
   - Vertical solution: 1–4.
   The count is a ceiling, not a quota; do not invent labels to fill it. But do
   not under-report an official business-software list either.

## Mapping vendor terms to ids

Vendor pages rarely use our exact labels. Use this table as a starting point,
then confirm the term in context. Do not invent an id when no row applies.

| Vendor term | Standard id |
| --- | --- |
| e-commerce, ecommerce, online store, marketplace | `retail` |
| retail, retail trade | `retail` |
| wholesale, distribution, B2B distribution | `wholesale-distribution` |
| wholesale and retail trade | `wholesale-distribution` + `retail` when the page covers both |
| banking, credit unions | `banking` |
| capital markets, trading, investment banking | `capital-markets` |
| call centers, contact centers, telecom, VoIP | `communications` |
| manufacturing, industrial production | `manufacturing` |
| hardware, semiconductor, electronics manufacturing | `high-tech` |
| education, universities, schools, training | `education` |
| travel, tourism, agencies | `travel` |
| real estate, property, construction, facilities | `construction-real-estate` |
| healthcare, medical, hospitals, clinics | `healthcare` |
| life sciences, pharma, biotech, medical devices | `life-sciences` |
| insurance, reinsurance | `insurance` |
| energy, oil and gas, power generation | `energy` |
| utilities, water, electricity, waste | `utilities` |
| government, public sector, municipalities | `public-sector` |
| nonprofit, charity, NGO | `nonprofit` |
| professional services, consulting, legal, accounting | `professional-services` |
| software, SaaS, IT services, system integrators, MSP | `software-it-services` |
| media, publishing, broadcasting, entertainment | `media-entertainment` |
| consumer goods, FMCG, brands | `consumer-goods` |
| logistics, transportation, freight, transit | `transportation` |
| hospitality, hotels, restaurants, venues | `hospitality` |
| agriculture, farming, agribusiness | `agribusiness` |
| automotive, vehicles, dealerships | `automotive` |
| mining, metals, building materials | `mining-metals` |
| chemicals, petrochemicals, specialty materials | `chemicals` |
| aerospace, defense, aviation | `aerospace-defense` |

Terms that describe a department or function rather than a buyer industry
(for example "sales", "marketing", "support", "HR") are not industry ids by
themselves. Map them only when the vendor page frames them as an industry
segment; otherwise report the unmapped term.

## Horizontal products

Databases, runtimes, web servers, monitoring, identity, CI/CD and AI
infrastructure are usually horizontal.

- Use `software-it-services` when the product is sold primarily to software,
  IT or platform teams.
- Add a vertical industry only when the product has a specific industry
  solution, customer evidence or compliance story.
- Do not assign a long vertical list to a general-purpose component.
- If the product genuinely serves every industry, the correct model is a
  cross-industry concept, not a long industry array. Do not invent that concept
  in `industry`; report the limitation instead.

## Business software

CRM, ERP, CMS, ecommerce, helpdesk, marketing automation, PIM, document
management, LMS and BI are business software, even when they sell across many
industries.

- Check the vendor's official industries or solutions page once. Use its list as
  the main candidate set; do not collapse the app to `software-it-services` just
  because it is sold broadly.
- Map the listed terms with the table above. Keep the vendor order for priority.
- Keep up to 10 distinct mapped ids. If the official list maps to more than 10,
  keep the 10 most prominent and report the omitted ids and the basis.
- If the vendor has no industry page, infer from the product itself:
  - map core modules and workflows to the industry operations they support;
  - use official feature/audience pages, public customer stories, partner
    ecosystem or marketplace category when available;
  - keep the industries with a concrete basis, usually 2–6 and up to 10;
  - do not tag every industry that could technically use the product;
  - record each basis and a confidence level in the run report.
- Record the official URL and the mapped/omitted terms in the run report.

## Prohibitions

- Do not use an industry title instead of its id.
- Do not invent an industry that is not in `config/industries.json`.
- Do not use the vendor's own industry as the buyer industry.
- Do not infer industries only from keywords, use cases or feature lists.
- Do not tag an industry because a feature could theoretically be used there.
- Do not add tags to reach a requested count.
- Do not ignore an official industry list for business software.
- Do not exceed 10 ids; report any official list items omitted by the cap.
- Do not include two semantically overlapping industries without separate
  evidence.
- Do not claim regulated-industry fit from generic security features. HIPAA,
  PCI, ITAR, GxP and similar labels need explicit support, not "secure" or
  "self-hosted".
- Do not copy a competitor's industry tags.

## Examples

These examples illustrate the rule; they are not evidence for the named apps.

Good:

```json
["manufacturing", "retail", "wholesale-distribution"]
```

Why: a business application with official manufacturing, retail and
distribution positioning. Primary is manufacturing; secondary ids are sorted.

```json
["software-it-services"]
```

Why: a developer or infrastructure product sold mainly to software teams, with
no defensible vertical specialization.

Business software example: EspoCRM's official page
(`https://www.espocrm.com/zh/`) lists wholesale and retail trade, ecommerce,
banking, call centers, manufacturing, education, travel, real estate,
healthcare and insurance. Mapping them to standard ids and keeping the vendor's
first listed industry as primary gives:

```json
["wholesale-distribution", "banking", "communications", "construction-real-estate", "education", "healthcare", "insurance", "manufacturing", "retail", "travel"]
```

Why: ten distinct mapped ids, primary first, secondaries sorted. This is a
business software product with an official industry list; one id would be
under-reporting. If the list mapped to more than 10 ids, the first 10 in vendor
order would be kept and the omitted ids reported.

Bad:

```json
["Retail", "Manufacturing", "Healthcare", "Education", "Banking"]
```

Why: display titles instead of ids, five guessed industries, and no primary
signal.

```json
["healthcare", "banking", "insurance", "public-sector", "education"]
```

Why: a security or database product padded with regulated industries without
industry-specific evidence.

```json
["software-it-services", "retail", "manufacturing", "healthcare"]
```

Why: if `software-it-services` is the vendor's own sector, or if the other three
are only "could be used", the labels are not buyer-industry evidence.

## Review checklist

Before accepting an app:

- Every id exists in `config/industries.json`.
- The first id is the strongest, most specific primary industry.
- Each secondary id has an independent basis.
- No id is the vendor's own industry used as a catch-all.
- The count matches the role: 1 for horizontal infrastructure, 1–10 for
  business software, 1–4 for a vertical solution.
- Business software with an official industry page has that list mapped, not
  collapsed to one id.
- Business software without an official industry page has each inferred id
  backed by a module, workflow, audience or public customer evidence.
- Any official list item omitted because of the 10-id cap is reported.
- Adjacent categories are not both present without separate evidence.
- The run report records the official URL or inference basis, mapped/omitted
  terms and any low-confidence decision.
