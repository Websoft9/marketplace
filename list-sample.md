ProductTitle
Odoo 20 Community Edition on AWS - Backups and Upgrades
ShortDescription
Deploy Odoo 20 Community Edition on AWS from the official release, installed in
your own account. The database, uploaded files, HTTPS and nightly backups are
ready before you sign in, and everything sits on storage you control. You reach
a working Odoo login screen in about [N] minutes from a browser — no SSH and no
default password.

Odoo 18 and 19 are still inside Odoo's support window; 17 has left it, so new
installations start on 20. Runs on any 64-bit x86 or Arm instance with at least
[2 vCPU, 8 GB memory and 50 GB disk]. Business-day support with a 24-hour
response target and a published escalation path.
Highlights
1. Kept current, not just packaged.
The image is rebuilt on a published schedule, every release is dated, and upgrading a running installation follows written steps with rollback.
2. Your data, your database.
Run PostgreSQL on the instance, or point Odoo at your own Amazon RDS. Uploaded files sit on a separate disk, and the backup has been restored in testing — not just switched on.
3. Your implementer can work as usual.
Odoo's own tools, add-ons and file layout are unchanged, so existing runbooks and custom modules carry over. Day-to-day operation needs no SSH, and support is answered by people who work with Odoo every day.
LongDescription
Who it's for
Odoo is an open-source ERP and CRM platform covering sales, inventory, purchasing, invoicing, manufacturing, projects, point of sale, ecommerce and website. This image is for small and mid-sized teams that want it running in their own AWS account without building the stack from scratch.
Odoo partners and in-house IT teams that need an installation their own modules, runbooks and upgrade habits still fit.
Teams that already keep their database on Amazon RDS, or already have security, backup and access policies the instance has to slot into.
What is included
Odoo 20 Community Edition, installed from Odoo's official release, with PostgreSQL [16.x], Nginx, Docker and the Websoft9 Console.
Odoo runs as a Docker Compose stack and does not depend on the Console: stopping the Console does not stop Odoo. The Console handles domain binding and certificates, backups, monitoring and upgrades. You can also manage the stack with Docker Compose directly.
What you pay for
This offer provides the Community Edition only. It does not include Odoo Enterprise modules or any paid Odoo app.
The software fee is [$X per hour or $Y per month per server] and covers the Console, the operations toolset, and business-day support with a 24-hour response target. AWS infrastructure charges are billed separately by AWS. Trial: [N days], ending on [date], with no automatic charge without notice.
Getting started
Most teams are looking at a working Odoo login screen within [N] minutes of launch.
1. Launch the AMI with a key pair you control.
2. Open https://[ip]/ in a browser and create the administrator account on the first visit. There is no default password and nothing to install first. Until a domain is bound, the certificate is self-signed, so your browser warns once — this is expected.
3. To use your own domain, add a DNS record pointing at the instance and enter the domain in the Console; the certificate is issued and renewed automatically. If you already run a load balancer, terminate TLS there instead — the Console is one option, not a requirement.
No SSH is needed for any of this.
One thing to set up before going live: an SMTP provider for outgoing email. Odoo's notifications and scheduled actions depend on it.
Where your data lives
You choose where the database runs: on the instance, or on an Amazon RDS instance you already own — the guide covers what to change. Uploaded files always sit on a separate disk in your AWS account.
With RDS, database backups are handled by RDS; uploaded files still need their own backup, and the two must be captured at the same point in time to restore cleanly. On the instance, backups run [nightly] and are kept for [N] days. Last full restore test: [date]; the steps are in the image guide.
Updates and upgrades
Last rebuild: [date]. New versions ship [monthly], and within [5] business days of a critical security fix.
Running servers are not patched in place. You either launch the current version and migrate, or follow the in-place steps, with a snapshot to roll back to. Custom add-ons keep their standard location and survive the upgrade.
Major-version upgrades: [18 → 19 → 20 tested on date / handled through Odoo's official upgrade service].
Component versions for each image release are listed in the image guide.
Security
Built on [Ubuntu 24.04 LTS] from the official release, with only the required services exposed, key-only SSH, no shared passwords, and automatic security updates.
Every release is scanned with [Amazon Inspector] before publication. Last scan: [date]; summary at [link]. The image works with AWS's own tools — Systems Manager, Inspector and GuardDuty — with no extra agent to install.
Support
Email [address] or open a ticket in the Websoft9 Console; the instance ID is attached automatically. Hours: [business days, 09:00–18:00 UTC+8, excluding public holidays].
Response targets: service down or data loss — [8] business hours; major function broken — [1] business day; how-to questions — [2] business days; security reports — [1] business day.
Covered: launch and first login, bundled components, upgrade guidance, defect triage. Not covered: custom development, third-party modules, and changes outside the instance. If a ticket goes unanswered, reply ESCALATE and it moves to the on-call engineer.
Trademark statement
Generated from vendor.json → trademarkStatement. Do not write separately.
SearchKeywords
Odoo, Odoo 20, Odoo Community, ERP, open source ERP, CRM,
accounting, invoicing, inventory, purchasing, manufacturing,
point of sale, ecommerce, self-hosted ERP, AWS ERP
15 items, ~180 characters.
SupportDescription
Documentation: https://support.websoft9.com/en/docs/odoo
Email: help@websoft9.com
Console: open a ticket from the Websoft9 Console; the instance ID is attached automatically.
Hours: business days, 09:00-18:00 UTC+8, excluding public holidays.

Response targets: service down or data loss 8 business hours; major function broken
1 business day; how-to 2 business days; security reports 1 business day.

Covered: launch and first login, bundled components, upgrade guidance, defect triage.
Not covered: custom development, third-party modules, changes outside the instance.
Escalation: reply ESCALATE; a service-down ticket without a workaround after 2 business
days goes to the on-call engineer.