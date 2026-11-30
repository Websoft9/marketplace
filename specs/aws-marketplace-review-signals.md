# AWS Marketplace Review Signals for Open-Source Images

> Companion evidence to [aws-marketplace-buyer-demand.md](aws-marketplace-buyer-demand.md).
> 中文版：[aws-marketplace-review-signals.zh-CN.md](aws-marketplace-review-signals.zh-CN.md)

## What this is

A small, structured sample of **real, public AWS Marketplace customer reviews** for
open-source image listings (AMIs), collected to test the demand hypotheses in the
companion document. It is not a survey and not representative of all buyers.

Collection date: **2026-11-28**. Method: the public review page for each listing
(`/marketplace/reviews/reviews-list/<product-id>`) was queried for 140 AMI listings
found through 22 Marketplace searches (Websoft9, Bitnami, WordPress, Odoo, GitLab,
Nextcloud, Moodle, Magento, Ubuntu, LAMP, Docker, Open edX, PostgreSQL, MongoDB,
Redis, Kubernetes, pfSense, Jenkins, Grafana, and Linux distributions). 34 listings
had at least one review; **132 verified-customer reviews** were parsed.

Of those 132, **70 are long, structured "primary use case / most valuable / needs
improvement" reviews**, 60 of them dated 2026 and consistent with syndicated
analyst-style reviews. The other **62 are short organic reviews** from 2016–2024.
The two groups behave differently and are read separately below.

## Headline findings

1. **Ratings are bimodal.** Organic reviews are 32×5★, 9×4★, 4×3★, 5×2★, 12×1★.
   Images either work on first launch or fail before the buyer reaches the product.
   There is very little nuanced middle ground.
2. **The first 30 minutes decide the review.** Almost every 1★ organic review is
   about login, SSH, instance type, or a launch that never becomes usable — not
   about features.
3. **Support is decisive in both directions.** Buyers praise named, responsive
   support and punish advertised SLAs that are not met.
4. **Price fairness is judged against "free elsewhere".** Charging for an
   open-source component without visible added value produces 1★ reviews even when
   the image works.
5. **Buyers ask the maintenance question unprompted.** A 5★ review still asks how
   often the image is updated and whether there is a patching method — the demand
   thesis in one sentence.
6. **For OS images, buyers care about AWS-native compatibility** (SSM, GuardDuty,
   Compliance-as-Code, supported instance families), not only OS features.

## What buyers praise

Excerpts, reviewer handles omitted:

- "It's already fully configured and optimized so the amount of work on the actual
  server is minimal." — WordPress image, 5★
- "Purchased this to save myself the work of having to setup and update everything.
  They're also good at updating the image so you don't even have to run apt update
  on boot." — Ubuntu desktop image, 5★
- "Came out of the box with the major updates installed and security is just
  right." — Ubuntu desktop image, 5★
- "The instructions are thorough and cover more than just Magento setup … Support
  was fantastic and very prompt." — Magento stack, 5★
- "It was ready to use immediately — no manual setup or configuration needed." —
  WireGuard image, 5★
- "Works very well, updated kernel and packages. I had no issues connecting. This
  image is optimized for AWS." — Ubuntu 22.04, 5★

The recurring words are **time, pre-configured, updated, support**. Not "open
source", not "free".

## What buyers punish

**Access and first login**

- "It has not been possible to access the instance via ssh to port 22 with the user
  'ubuntu'. We already verified the correct configuration of the security group." —
  Ubuntu 22.04, 2★
- "Does not have a working user. Tried the first 8 characters. Then the first 8
  digits, skipping characters." — Ubuntu desktop image, 1★

**Instance types and region support**

- "This AMI does not support the smaller instance types that a large amount of
  people use … we are meeting as a company about this now and whether we want to
  adopt Rocky Linux or Alma/Amazon Linux instead." — Rocky Linux 8, 2★
- "It's a terrible oversight that m6a instances are not marked as supported." —
  Ubuntu 22.04, 1★

**Product identity**

- "Rather than being an ERP site it is a wordpress site … this is mislabeled." —
  ERPNext listing, 1★ (2024)

**Surprise charges and price fairness**

- "There's an added fee of $495.00 due in 5 days." — Odoo listing, 3★ (2024)
- "OpenLiteSpeed is the open source and freely available version … Paying $5 per
  month to use it is ridiculous." — WordPress/LiteSpeed listing, 1★
- "Tutor charged me $508 today for a service that hasn't worked for a second, even
  though it's still within the 30-day trial period." — Open edX, 1★

**Staleness and lack of updates**

- "It has become very obsolete and old, the lack of support and updates are making
  it totally unusable … not compatible with AMD instances or modern database
  instances." — WordPress image, 1★
- "How often is this updated, and do you have a patching method for a deployed
  instance?" — Snipe-IT, 5★

**Support and documentation**

- "Advertised '24/7/365 support'. I raised a ticket … 48 hours later I still
  haven't heard from them." — Ubuntu desktop image, 4★
- "No support or documentation to assist in fixing issue. Very difficult to find
  support." — Snipe-IT, 1★
- "The instructions were horrible." — Open edX, 1★

**Performance**

- "With minimal workload the server goes down … intermittent connections via ssh."
  — WordPress/LiteSpeed listing, 1★

## What buyers explicitly ask for

These are requests inside otherwise positive reviews, which makes them credible
feature gaps rather than complaints:

| Request | Where it appears |
| --- | --- |
| Patch/update method and cadence for a deployed instance | Snipe-IT 5★ |
| Supported instance families stated up front | Rocky Linux 2★, Ubuntu 1★ |
| Data location and control (database in buyer's account/RDS) | Odoo 3★ |
| Accurate support SLA | Ubuntu desktop 4★ |
| Complete, current setup instructions | Open edX 1★, Snipe-IT 1★ |
| AWS-native tooling compatibility (SSM, GuardDuty, Compliance-as-Code, CIS/STIG) | Rocky Linux 3★ |

## Crude theme frequency

Keyword matches across the 132 reviews (a review can match several themes). This is
a rough indicator, not a coded taxonomy.

| Theme | Reviews mentioning | Share |
| --- | --- | --- |
| Install / setup / deploy | 77 | 58% |
| Network / SSL / DNS / access | 70 | 53% |
| Reliability / crashes / performance | 42 | 32% |
| Support | 41 | 31% |
| Login / credentials / SSH | 28 | 21% |
| Security / hardening / compliance | 27 | 20% |
| Updates / version / patching | 26 | 20% |
| Price / billing / licence | 24 | 18% |
| Documentation / instructions | 17 | 13% |
| Backup / monitoring / scaling | 15 | 11% |

## The Websoft9 signal

Of the **22 Websoft9 listings checked, only 2 have any reviews**, and both are
critical:

- **Odoo on AWS**, 3★ (2024): community edition, but "the database is somewhere in
  the cloud, not in RDS where you control the data", plus a "$495.00" fee due in
  five days.
- **ERPNext on AWS**, 1★ (2024): the instance served a WordPress site instead of
  ERPNext — "this is mislabeled".

Two data points prove nothing statistically. They do show that when a review does
appear, it is about **accuracy, data control and cost transparency**, not feature
depth. Both listings should be re-checked against current content; the reviews are
from 2024 and may describe an earlier offer.

## Mapping to the four jobs

| Job | What reviews show | Listing action |
| --- | --- | --- |
| Payment path | Surprise charges and unclear renewal/trial terms create 1★ reviews | State what is included, what renews, trial end, and any third-party fee |
| Security baseline | Hardening is praised; compliance-as-code and AWS tool compatibility are requested | Name the benchmark, scan date and patch policy; state SSM/GuardDuty/Inspector support |
| Time to working system | "Out of the box" is the most common praise | Put exact first-login steps, default user, key pair and supported instance types in the listing |
| Accountable owner | Support quality decides 4★ vs 5★ and 1★ vs 2★ | Publish a realistic SLA with response target and escalation path; do not advertise 24/7 unless staffed |

## Limitations

- 132 reviews is a small, self-selected sample; unhappy buyers review more often.
- The sample over-represents OS images and paid listings; free community images
  rarely accumulate reviews.
- 70 of 132 reviews are 2026 syndicated-style entries; they read as solicited and
  emphasize different themes than organic reviews.
- Dates range from 2016 to 2026; some complaints may describe products that have
  since changed.
- Reviews measure friction after purchase, not demand. They cannot show conversion
  or willingness to pay.

## Sources (checked 2026-11-28)

Representative review pages (all public):

- Open edX: <https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-iji6gmbfbpi3o>
- WordPress powered by Amimoto: <https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-t2bj33h5corwa>
- Ubuntu Desktop 24.04 LTS: <https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-zbk3mpk2s6psk>
- Ubuntu 22.04 LTS: <https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-f2if34z3a4e3i>
- Rocky Linux 8: <https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-2otariyxb3mqu>
- Snipe-IT: <https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-ftyhmtw6fzyq6>
- Odoo on AWS (Websoft9): <https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-wianvmztse7da>
- ERPNext on AWS (Websoft9): <https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-rtwnv5bj57i5o>
- Magento stack: <https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-renigxwgg5boq>
- LAMP CentOS 10 Hardened: <https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-54f35ofhhvrdm>
- PostgreSQL on Ubuntu Hardened: <https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-34vbk56swxjtm>
- AlmaLinux 8 Hardened: <https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-o565xdlcedcqu>
- CIS Hardened Image Amazon Linux 2023: <https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-fqqp6ebucarnm>
- WordPress with OpenLiteSpeed: <https://aws.amazon.com/marketplace/reviews/reviews-list/prodview-welmqpneba3qa>
