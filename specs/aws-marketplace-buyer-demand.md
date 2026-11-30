# AWS Marketplace Open-Source Image Buyer Demand

> 中文版：[aws-marketplace-buyer-demand.zh-CN.md](aws-marketplace-buyer-demand.zh-CN.md)

## Purpose and status

This is an evidence review, not primary research. It collects the public data that
explains why AWS customers buy open-source software images (AMIs) from AWS
Marketplace and what they expect the image to solve. It is input to listing copy,
positioning and pricing reviews; it is not a forecast and not a substitute for
first-party funnel data.

**There is no public report that isolates AMI or open-source-image demand.** AWS
does not publish category-level sales, and the analyst studies below cover
Marketplace procurement or open-source consumption as a whole. Treat every number
as directional and attribute it to its source. Re-check before using a figure in
external material; sources checked 2026-11-28.

## Bottom line

Buyers are not paying for "open source". They are paying for four things:

1. **A payment path they already have budget for** — committed spend, consolidated
   invoice, standard contract.
2. **A compliance and security baseline** — hardened image, known CVE posture,
   patch cadence, audit evidence.
3. **Time to a working system** — one-click or CloudFormation deployment, no stack
   assembly, no tuning.
4. **An accountable owner** — LTS, support response, upgrade path, current version.

"Open source" and "free" are price anchors, not differentiators: the buyer can
always get the same software elsewhere at zero license cost. The differentiators
are 2, 3 and 4.

## How to read the evidence

| Layer | Question it answers | Sources | Strength | Main caveat |
| --- | --- | --- | --- | --- |
| 1. Channel | Why buy through Marketplace at all? | Forrester TEI (AWS-commissioned, May 2025), IDC India (Oct 2025), Canalys | Strong for procurement behavior | Commissioned by AWS; not AMI-specific |
| 2. Product | Why pay for an image instead of building one? | AWS APN build-vs-buy, Linux Foundation, OpenLogic/Perforce, CIS, Chainguard, Datadog | Moderate; consistent across independent sources | General OSS and image-security research, not Marketplace purchase data |
| 3. Friction | What is still missing? | AWS Marketplace policy and version docs, BYOL guidance, listing structure | Weak; inferred from platform rules | No buyer survey measures these directly |

## Layer 1 — Why buyers use Marketplace

Forrester's Total Economic Impact study (May 2025, commissioned by AWS) is the most
detailed buyer-side public dataset. It combines six decision-maker interviews with
a 419-respondent survey of SMB and public-sector organizations, and models a
composite 10,000-employee enterprise.

Reported outcomes: 377% ROI, NPV $744K, payback under six months, 70% reduction in
solution discovery time, 60% faster procurement, 30% faster time to market, and an
average 20 days saved per new SaaS deployment including security checks.

The survey's top three reasons for adopting Marketplace were **faster procurement
(67%), shorter pre-purchase time (58%) and cost savings (52%)**. The qualitative
findings are about contracts, invoices and approvals, not about software features:
standard contracts, private offers, one consolidated invoice, and purchases that
draw down existing AWS commitments.

One interview is directly relevant to images: an IT-services procurement lead said
their organization automatically approved development tools "like Amazon Machine
Images on AWS Marketplace because AWS means less risk for us", and that buying
there meant the tool was "already there, and it's already installed".

Market-size context:

- Canalys projects enterprise software sales through hyperscaler marketplaces at
  **$85B by 2028**, up from $16B in 2023.
- IDC (India, October 2025): **100%** of surveyed public-cloud users use cloud
  marketplaces, **80%** plan to increase marketplace spending in 2025, and **40%**
  route 26–50% of cloud spend through marketplaces; AWS positions the channel as
  replacing 6–9 month procurement cycles.

Interpretation: the channel's job is to make a purchase **approvable and payable**.
An AMI offer inherits that job; it does not create it.

## Layer 2 — Why buy an image instead of building one

AWS's own build-vs-buy analysis for CIS Hardened Images is the clearest statement
of the image value proposition. Buying gives automatic OS patching, benchmark
updates handled by the publisher, no hardening scripts to own, and no dependency
on the people who wrote them. Building requires per-OS work, script development,
testing against multiple AMIs, Inspector or CIS-CAT validation, and repeated
effort whenever a benchmark version changes.

Buyer expectations for open source in production are high and unmet in-house
(Linux Foundation, *State of Global Open Source*, 2025, with Canonical):

| Expectation for production open source | Share of respondents |
| --- | --- |
| Response time under 12 hours from a support provider | 71% |
| Long-term support (LTS) guarantees | 53% |
| Rapid security patching | 47% |
| Paid support essential for mission-critical workloads | 54% |

Only 34% of organizations have a defined open-source strategy, and the Linux
Foundation concludes that most expect enterprise-grade behavior while
under-investing in governance and security practice.

OpenLogic/Perforce's 2025 open-source support survey points the same way: patching
was the top requested service (more than 50% of respondents), while only 13% can
patch in-house and only 19% have an LTS provider.

The risk side is documented by Datadog's AMI security research: golden images
embed their patch level and configuration into every instance launched from them,
public or community images can carry secrets or malicious content, and name
confusion attacks target image discovery. Datadog's recommendations — trusted
publisher, allowlist, routine scanning, rebuild cadence — are exactly the controls
a curated Marketplace image is supposed to provide.

Commercial proof points from listings themselves: CIS sells hardened images at
about $0.02 per compute hour, and Chainguard's listing leads with daily rebuilds
and near-zero CVEs. Both sell maintenance, not software.

## Layer 3 — What buyers still do not get

This layer is inferred from platform rules and listing structure because no survey
measures it directly. Public review evidence consistent with it is summarised in
[`aws-marketplace-review-signals.md`](aws-marketplace-review-signals.md) (132 reviews
from 34 listings, collected 2026-11-28).

- **Version freshness.** AWS restricts or temporarily removes versions that fall
  out of compliance, and archives unused AMI/container versions after two years.
  Buyers who pin an AMI ID in infrastructure-as-code need a current, predictable
  version line; a stale listing is a support incident waiting to happen.
- **Residual operations.** An AMI removes build and configuration work, not
  operations. The buyer still patches, backs up, scales and monitors. Listings that
  imply otherwise create refund and support friction.
- **Licensing clarity.** BYOL versus license-included changes who the buyer's
  counterparty is and whether spend draws down commitments. AWS maintains separate
  BYOL guidance and even a migration path, which signals how often buyers get this
  wrong.
- **Verifiable claims.** Buyers cannot check patch cadence or SLA from a listing
  today; "hardened" and "secure" are unverifiable adjectives. The evidence that
  would pass a security review — benchmark, scan date, patch policy, response
  target — is rarely published in a structured way.

## Jobs to be done

Synthesis of the three layers. The middle column is the buyer's actual question;
the right column maps it to fields this repository already renders.

| Job | Buyer question | Evidence | Where the listing must answer it |
| --- | --- | --- | --- |
| Get budget approved | "Can I pay for this from money already committed?" | Forrester TEI; IDC; Deployed on AWS / committed-spend rules | Pricing model, private offer, billing copy |
| Pass security review | "Will this survive our review and an audit?" | CIS/AWS build-vs-buy; Datadog; Linux Foundation | `Highlights`, `LongDescription`, `AdditionalResources` |
| Reach a working system | "How long until it is usable?" | Forrester deployment-efficiency findings; AWS one-click positioning | `ProductTitle`, `ShortDescription` |
| Have someone to call | "Who fixes it and how fast?" | Linux Foundation 71%/53%; OpenLogic | `SupportDescription`, SLA line |
| Trust the version | "Is this current, and how do I upgrade?" | AWS version-restriction and archiving rules; Datadog version drift | Version display, release notes, image guide |

## Commercial mechanics worth knowing

- Since **1 May 2025**, AWS shows a **"Deployed on AWS"** badge, and only products
  deployed on AWS continue to count toward additional customer benefits including
  committed-spend drawdown. AMIs run inside the buyer's AWS account, which is the
  case AWS describes as deployed on AWS; the buyer guide states that products
  deployed on AWS "typically qualify", with eligibility determined per product.
- Private offers and free trials are part of the same procurement story: they let a
  buyer start inside the approved channel instead of running a separate vendor
  onboarding.
- Third-party analysis reports a 20% AWS listing fee for server products (AMI,
  container, ML), versus low single digits for SaaS. This figure is **not verified**
  against the current AWS fee schedule and must be confirmed before any pricing
  decision. If accurate, it explains why standalone open-source images are rarely
  monetized on license alone and why support or subscription bundling is common.

## Limitations

- Forrester TEI, IDC and Canalys studies are **commissioned by AWS**; they measure
  Marketplace value, not category demand, and their ROI figures are modeled.
- The 419-respondent survey covers SMB and public sector, not enterprise buyers as
  a whole.
- Linux Foundation and OpenLogic data describe open-source practice generally, not
  purchases made through Marketplace.
- No source separates paid from free AMI listings, or measures conversion by
  listing content. Assumptions about what copy changes accomplish remain untested
  until first-party data exists.

## What would change this conclusion

- AWS publishing AMI/container category revenue or buyer counts.
- First-party funnel data showing that free listings convert on content alone.
- Container or SaaS delivery displacing AMIs as the default self-managed format.
- A policy change to committed-spend eligibility for images.

## Implications for this repository

- **Product freshness is demand-side work, not catalog hygiene.** Version currency,
  patch cadence and upgrade path are the evidence buyers use to justify a purchase
  and pass review. See [`product-freshness-workflow.md`](product-freshness-workflow.md).
- **Listing content should carry the four jobs explicitly.** The rendered fields in
  [`marketplace-product-content.md`](marketplace-product-content.md) already have
  slots for highlights, support detail, learning resources and version display;
  what is missing is the evidence behind the claims (benchmark, scan date, patch
  policy, response target).
- **Lead with maintenance and outcome, not with "open source" or "free".** The
  community edition is the price anchor; support, hardening, current version and
  deployment speed are the offer.
- **Do not claim compliance that is not evidenced.** FedRAMP, STIG and CIS claims
  need a named benchmark and a verification date, or they create exactly the
  procurement risk the buyer is trying to avoid.

## Source references (checked 2026-11-28)

- Forrester, *The Total Economic Impact of AWS Marketplace* (May 2025, commissioned
  by AWS): <https://tei.forrester.com/go/aws/marketplace/>
- AWS, TEI summary: <https://aws.amazon.com/blogs/awsmarketplace/economic-impact-of-using-aws-marketplace-a-commissioned-study-by-forrester-consulting/>
- AWS APN, *How to Decide Between Building or Buying a CIS Hardened Image*:
  <https://aws.amazon.com/blogs/apn/how-to-decide-between-building-or-buying-a-cis-hardened-image/>
- Linux Foundation with Canonical, *The State of Global Open Source* (2025):
  <https://canonical.com/blog/state-of-global-open-source-2025>
- OpenLogic/Perforce, *2025 State of Open Source Support*:
  <https://openlogic.com/system/files/2025-05/report-openlogic-2025-state-of-open-source-support.pdf>
- Datadog, *Amazon EC2 security: How misconfigured and public AMIs expand your cloud
  attack surface*: <https://www.datadoghq.com/blog/ec2-ami-risks/>
- IDC, *AWS Marketplace Launch in India* (October 2025, IDC #AP53841125):
  <https://aws.amazon.com/resources/analyst-reports/idc/apac-ar-report-ardm-25-aws-marketplace-launch-in-india>
- Canalys, hyperscaler marketplace forecast:
  <https://www.canalys.com/newsroom/hyperscaler-cloud-marketplace>
- AWS, "Deployed on AWS" badge announcement (February 2025):
  <https://aws.amazon.com/blogs/awsmarketplace/aws-marketplace-announces-upcoming-expansion-to-saas-product-catalog/>
- AWS Marketplace Buyer Guide, committed spend eligibility:
  <https://docs.aws.amazon.com/marketplace/latest/buyerguide/multi-product-solutions-buyer-faq.html>
- AWS Marketplace, single-AMI version restriction:
  <https://docs.aws.amazon.com/marketplace/latest/userguide/single-ami-versions.html>
- AWS Marketplace, product and AMI policies:
  <https://docs.aws.amazon.com/marketplace/latest/userguide/product-and-ami-policies.html>
- Coriol, *What we found looking at 300+ cloud marketplace listings* (2026), source
  for the reported 20% server listing fee — unverified:
  <https://coriol.co/research/marketplace_research_2026.pdf>
