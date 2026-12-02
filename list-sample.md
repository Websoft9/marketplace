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

Odoo is an open-source ERP and CRM platform covering sales, inventory, purchasing, invoicing, manufacturing, projects, point of sale, e-commerce and website. This Azure image runs Odoo 20 Community built for production in your own subscription, rebuilt monthly and versioned per release. Operate it over SSH with the native Docker CLI, or from the Websoft9 Console, whichever your team prefers.

### Why it stays yours

- Stock Odoo Community: pure upstream release, unmodified core, standard addons paths.
- Your database, your data: bundled PostgreSQL or your own managed instance; database and filestore stay in your account.
- Upgrade on your schedule: every release is versioned and dated, with documented upgrade and rollback steps.
- No Console dependency: Odoo runs as a plain Docker Compose stack, so stopping the Console does not stop Odoo.
- Bring your own tools: your modules, AI agents and automation connect through standard interfaces, scoped to what you allow.

### What is included

- Odoo 20 Community, from the upstream release.
- PostgreSQL on the same VM; you can point Odoo at a managed instance instead.
- Nginx, Docker Engine and Docker Compose.
- Websoft9 Console for lifecycle operations — optional.

### Usage instructions

1. Launch the instance and note its public IP.
2. Open https://<public-ip>:9000 and finish the Console setup wizard; the Console then configures HTTPS for the application.
3. Initialize Odoo in the Console — it creates the database and shows the app URL.

### Your data and updates

The image is kept current, and your data stays with you.

- Updates: monthly rebuilds; security fixes in 5 business days; validated updates, no rebuild.
- Database: built in on the VM, or use Azure Database instead.
- Application data: stored in the Docker volume odoo_data.
- Backups: scheduled in the web console — volume-level and incremental; verify a restore before production.

### Security

- Runs as a single-tenant VM in your subscription; no shared hosts or databases.
- Exposed ports 80/443, 9000 for console (optional); the database port is not internet-facing.
- You create the Odoo administrator on first launch; SSH is key-based and root login is disabled.
- Your data, backups and logs stay in your subscription; Azure disk encryption, NSG and RBAC apply as usual.

### Free 24/7 support

Free 24/7 support, Covers the image, first login, bundled components and upgrades. Not covered: custom development, third-party modules, changes outside the VM.

### Trademark statement

Odoo is a trademark of its respective owner. This image is independently provided by VMLAB INC. and is not affiliated with, sponsored by, or endorsed by the trademark owner. Websoft9 is a trademark of Websoft9 Inc. VMLab is an authorized reseller of Websoft9.

## Highlights (Azure has no Highlights field)

- Kept current, not just packaged. Rebuilt on a published schedule, every release dated; upgrades follow written steps with rollback.
- Your data, your database. PostgreSQL on the VM or on Azure Database for PostgreSQL; uploaded files on a separate managed disk.
- Your implementer can work as usual. The Odoo tools, add-ons and file layout stay unchanged; SSH optional.

## Plan

### Plan name

Odoo 20 Community on Ubuntu 26.04 LTS

### Plan summary

Odoo 20 Community on Azure infrastructure. Operate it over SSH with native Docker commands, or through the optional Websoft9 Console.

### Plan description

Ubuntu 26.04 LTS (Gen2, Trusted Launch). Odoo 20 Community Edition with PostgreSQL, Nginx and Docker Compose. Ports 80/443 for the application, 22 for SSH, 9000 for the optional Console. Odoo Enterprise modules and managed databases are not included. Billed per vCPU hour after a one-month trial.
