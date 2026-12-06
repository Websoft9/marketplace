# Platform: azure-vmlab

- Key: `azure-vmlab` (VMLab Azure Marketplace)
- Listing URL: `https://azuremarketplace.microsoft.com/en-us/marketplace/apps/{code}`
- Codes look like `publisher.offer`, for example `vmlabinc1613642184700.odoo`.
- This platform shares the Azure Marketplace pages and templates with
  [`azure.md`](azure.md); all page notes and per-check limits there apply.

## Page notes

- See [`azure.md`](azure.md). The page is a single-page app and often returns a
  generic title or HTTP 403 to automated fetches.

## Per-check notes

- `codes`: the code prefix is the publisher, not the application. Match the
  application using `matrix.json`, never by parsing the code.
- `status`, `versions`, `content`: same expected `unverified` outcomes as
  [`azure.md`](azure.md).

## Do not

- Do not use the Azure Partner Center or any authenticated seller API.
- Do not infer delisting from a 403 or a blocked page.
