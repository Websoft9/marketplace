# Odoo on Azure — listing copy

*Field limits, rendering rules and review requirements:
[`specs/azure-vm-draft.md`](specs/azure-vm-draft.md).*

## Name

Odoo on Azure - Self-Hosted ERP, Ready in Minutes

## Search results summary

Set up Odoo 20 Community Edition from the browser with optional SSH; manage HTTPS, backups and monitoring in a web console, with SLA-backed support.

## Short description

Pre-configured, customizable, secure, one-click to deploy Odoo 20 Community Edition from the browser with optional SSH; manage HTTPS, backups and monitoring in a web console, with SLA-backed support.

## Description

Odoo is an open-source ERP and CRM platform covering sales, inventory, purchasing, invoicing, manufacturing, projects, point of sale, e-commerce and website. This ready-to-deploy Azure image runs Odoo Community on a VM in your own subscription — regularly updated, hardened, and built for production. Operate it from the Web Console or from CLI, whichever your team prefers.

### Why it stays yours

- Stock Odoo Community: pure upstream release, unmodified core, standard addons paths.
- Your database, your data: bundled PostgreSQL or your own managed instance; database and filestore stay in your account.
- Upgrade on your schedule: every release is versioned and dated, with documented upgrade and rollback steps.
- No Console dependency: Odoo runs as a plain Docker Compose stack, so stopping the Console does not stop Odoo.
- Bring your own tools: your modules, AI agents and automation connect through standard interfaces, scoped to what you allow.

#### What's included

- Odoo 20 Community, from the upstream release.
- PostgreSQL on the same VM; you can point Odoo at a managed instance instead.
- Nginx, Docker Engine and Docker Compose.
- Websoft9 Console for lifecycle operations — optional.
- Updates and new releases are included in the subscription.

Not included: Odoo Enterprise (paid edition) and third-party paid modules.


#### Usage instructions

1. Launch the instance and note its public IP.
2. Open http://<public-ip>:9000 and finish the setup wizard.
3. Initialize Odoo in the Websoft9 Console — it creates the database and shows the app URL.

#### Where your data lives

The database runs on the VM, or on Azure Database for PostgreSQL if you already have it; the guide covers the change. Uploaded files sit on a separate managed disk in your subscription.

With a managed database, Azure handles database backups; uploaded files still need their own, and both must be captured at the same point in time. On the VM, backups run [nightly], kept for [N] days. Last full restore test: [date].

#### Updates and upgrades

Last rebuild [date]. New versions ship [monthly], and within [5] business days of a critical security fix. Running VMs are not patched in place:

- deploy the current version and migrate, or
- follow the in-place steps, with a snapshot to roll back to.

Major versions: [18 → 19 → 20 tested on date / through Odoo's official upgrade service]. The same image and patch cadence apply on AWS; versions per release are in the image guide.

#### Security

- Built on Canonical's official Ubuntu [24.04]; every component from its own upstream release; nothing copied from a third-party image.
- No shared or default credential ships in the image. You set the administrator account and SSH key (or password) at deployment, so there is no shared default login.
- The default admin account is not root, root login over SSH is refused, and build-time keys and logs are removed.
- Odoo uses its own database user, not the superuser. Uploaded files sit outside the web root; the database listens locally unless you point Odoo at a managed database.
- Every release is scanned before publication (last scan [date]); works with Defender for Cloud and Azure Monitor, no extra agent.

#### Support

Email [address] or open a Console ticket; the VM resource ID is attached automatically. [Business days, 09:00–18:00 UTC+8].

- Service down or data loss: [8] business hours
- Major function broken: [1] business day
- How-to: [2] business days
- Security reports: [1] business day

Covers the image, first login, bundled components and upgrades. Not covered: custom development, third-party modules, changes outside the VM. Reply ESCALATE if a ticket goes unanswered.


Free 24/7 support

Free 24/7 support, maintenance and updates are included with every deployment.

Disclaimer

Nextcloud is open source under the GNU Affero General Public License v3. This offer is not affiliated with, endorsed by, or sponsored by Nextcloud GmbH, the Nextcloud project or any third party. The software is provided "as is" without warranty, and you must comply with the license. Free 24/7 support is provided by WIEWAVE (the publisher), not the upstream project.

## Highlights (Optional)

- Kept current, not just packaged. Rebuilt on a published schedule, every release dated; upgrades follow written steps with rollback.
- Your data, your database. PostgreSQL on the VM or on Azure Database for PostgreSQL; uploaded files on a separate managed disk; backups restore-tested.
- Your implementer can work as usual. Odoo's tools, add-ons and file layout unchanged; no SSH for daily use; support from people who work with Odoo.