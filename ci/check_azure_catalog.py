"""Read-only whole-catalog Azure rendering check; no seller credentials or writes."""
from __future__ import annotations

import argparse
import contextlib
import io

from cli import azure_draft, azure_draft_update, catalog_data
from cli.marketplace import CATALOG_URL, VERSIONS_URL


def check(catalog, versions):
    _, applications = catalog_data.load_catalog(catalog)
    releases = catalog_data.load_versions(versions)
    errors = []
    for app, item in applications.items():
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                plan_versions = azure_draft_update.plan_versions(item, releases.get(app, []))
                azure_draft.build(item, "review00", version_options=plan_versions)
                azure_draft_update.render_plans(item, plan_versions)
        except (ValueError, KeyError, TypeError) as error:
            # Render errors contain only field paths and authored public metadata.
            errors.append({"app": app, "error": str(error)})
    return len(applications), errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", default=CATALOG_URL)
    parser.add_argument("--versions", default=VERSIONS_URL)
    args = parser.parse_args()
    count, errors = check(args.catalog, args.versions)
    for error in errors:
        print(f"{error['app']}: {error['error']}")
    print(f"Azure catalog render: {count} applications, {len(errors)} failures")
    return bool(errors)


if __name__ == "__main__":
    raise SystemExit(main())
