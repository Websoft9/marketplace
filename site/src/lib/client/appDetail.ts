import { PLATFORMS } from "../config";
import { asWebsiteUrl } from "../value";
import { html, type SafeHtml } from "./dom";
import type { AppRow, CatalogProduct } from "../marketplace";

function textList(value: string[] | string | undefined): string[] {
  if (Array.isArray(value)) {
    return value.map((item) => item.trim()).filter(Boolean);
  }
  if (typeof value === "string") {
    return value
      .split(/[,;，；]/)
      .map((item) => item.trim())
      .filter(Boolean);
  }
  return [];
}

function copyButton(value: string, label: string): SafeHtml {
  return html`
    <button
      class="icon-copy-button"
      type="button"
      data-copy="${value}"
      aria-label="复制 ${label}"
      title="复制 ${label}"
    >
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="1.9"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <rect x="9" y="9" width="11" height="11" rx="2"></rect>
        <path d="M5 15V6a2 2 0 0 1 2-2h9"></path>
      </svg>
    </button>
  `;
}

/**
 * Builds the application detail content shared by the detail page and the
 * application list modal.
 */
export function appDetailMarkup(
  product: CatalogProduct,
  row: AppRow | undefined,
  availableKeys: Set<string>,
  detailHref: (key: string) => string,
): SafeHtml {
  const name = product.trademark ?? product.key;
  const summary = product.summary ?? product.overview ?? "";
  const logoUrl = asWebsiteUrl(product.logo?.imageurl);
  const overview = product.overview?.trim() ?? "";
  const description = product.description?.trim() ?? "";
  const useCases = textList(product.usecases ?? product.useCases);
  const keywords = textList(product.keywords);
  const categories = (product.catalogCollection?.items ?? [])
    .map((item) => item.title)
    .filter((title): title is string => Boolean(title));
  const versions = Array.from(
    new Set((product.distribution ?? []).flatMap((entry) => entry.value ?? [])),
  ).filter(Boolean);
  const distributions = (product.distribution ?? [])
    .map((entry) => entry.key)
    .filter((entryKey): entryKey is string => Boolean(entryKey));
  const website = asWebsiteUrl(product.websiteurl);
  const github = `https://github.com/Websoft9/docker-library/blob/main/apps/${encodeURIComponent(
    product.key,
  )}`;
  const relatedApps = (product.relatedAppsCollection?.items ?? []).filter(
    (item): item is { key: string; trademark: string } =>
      Boolean(item.key && item.trademark),
  );
  const platformLinks = row
    ? PLATFORMS.map((platform) => ({
        platform,
        links: row.links[platform.key] ?? [],
      })).filter((entry) => entry.links.length > 0)
    : [];

  return html`
    <header class="page-header detail-header">
      <div class="detail-identity">
        ${logoUrl
          ? html`<img
              class="detail-logo"
              src="${logoUrl}"
              alt="${name} logo"
              loading="lazy"
              referrerpolicy="no-referrer"
            />`
          : html`<span class="detail-logo detail-logo-fallback">${name.slice(0, 2)}</span>`}
        <div class="detail-heading">
          <span class="eyebrow">Application / Detail</span>
          <div class="detail-title-row">
            <h1>${name}</h1>
            <div class="detail-title-actions">
              ${website
                ? html`
                    <a
                      class="detail-icon-link"
                      href="${website}"
                      target="_blank"
                      rel="noreferrer"
                      aria-label="打开 ${name} 官网"
                      title="打开官网"
                    >
                      <svg
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="1.8"
                        stroke-linecap="round"
                        stroke-linejoin="round"
                        aria-hidden="true"
                      >
                        <circle cx="12" cy="12" r="9"></circle>
                        <path d="M3 12h18"></path>
                        <path d="M12 3a15 15 0 0 1 0 18a15 15 0 0 1 0-18"></path>
                      </svg>
                    </a>
                  `
                : ""}
              <a
                class="detail-icon-link"
                href="${github}"
                target="_blank"
                rel="noreferrer"
                aria-label="查看 ${product.key} 部署编排文件"
                title="查看部署编排文件"
              >
                <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                  <path d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12"></path>
                </svg>
              </a>
            </div>
          </div>
          ${summary
            ? html`
                <p class="lede detail-summary">
                  <span>${summary}</span>
                  ${copyButton(summary, "Summary")}
                </p>
              `
            : ""}
        </div>
      </div>
    </header>

    <div class="detail-grid">
      <div class="detail-main">
        ${overview || description
          ? html`
              <section class="panel detail-panel">
                ${overview
                  ? html`
                      <div class="detail-section">
                        <div class="detail-section-head">
                          <h3>Overview</h3>
                          ${copyButton(overview, "Overview")}
                        </div>
                        <p class="detail-copy">${overview}</p>
                      </div>
                    `
                  : ""}
                ${description
                  ? html`
                      <div class="detail-section">
                        <div class="detail-section-head">
                          <h3>Detail</h3>
                          ${copyButton(description, "Detail")}
                        </div>
                        <p class="detail-copy">${description}</p>
                      </div>
                    `
                  : ""}
              </section>
            `
          : ""}

        ${useCases.length > 0
          ? html`
              <section class="panel detail-panel">
                <div class="panel-heading">
                  <div>
                    <h2>Use Cases</h2>
                    <p>适合使用 ${name} 的典型场景。</p>
                  </div>
                  ${copyButton(useCases.join(", "), "Use Cases")}
                </div>
                <p class="detail-copy">${useCases.join(", ")}</p>
              </section>
            `
          : ""}

        ${keywords.length > 0
          ? html`
              <section class="panel detail-panel">
                <div class="panel-heading">
                  <div>
                    <h2>Keywords</h2>
                    <p>Marketplace 搜索关键词。</p>
                  </div>
                </div>
                <div class="chip-list">
                  ${keywords.map((keyword) => html`<span class="chip">${keyword}</span>`)}
                </div>
              </section>
            `
          : ""}
      </div>

      <aside class="detail-side">
        <section class="panel detail-panel">
          <div class="panel-heading">
            <div>
              <h2>详情</h2>
              <p>应用 key、版本和发行类型。</p>
            </div>
          </div>
          <dl class="detail-facts">
            <div>
              <dt>Key</dt>
              <dd>
                <span class="detail-fact-value">
                  <code>${product.key}</code>
                  ${copyButton(product.key, "应用 key")}
                </span>
              </dd>
            </div>
            ${versions.length > 0
              ? html`
                  <div>
                    <dt>Versions</dt>
                    <dd>${versions.join(", ")}</dd>
                  </div>
                `
              : ""}
            ${distributions.length > 0
              ? html`
                  <div>
                    <dt>Distribution</dt>
                    <dd>${distributions.join(", ")}</dd>
                  </div>
                `
              : ""}
          </dl>
        </section>

        ${categories.length > 0
          ? html`
              <section class="panel detail-panel">
                <div class="panel-heading">
                  <div>
                    <h2>分类</h2>
                    <p>应用目录中的分类。</p>
                  </div>
                </div>
                <div class="chip-list">
                  ${categories.map((category) => html`<span class="chip">${category}</span>`)}
                </div>
              </section>
            `
          : ""}

        ${platformLinks.length > 0
          ? html`
              <section class="panel detail-panel">
                <div class="panel-heading">
                  <div>
                    <h2>Marketplace</h2>
                    <p>该应用在各平台的上架链接。</p>
                  </div>
                </div>
                <div class="detail-marketplaces">
                  ${platformLinks.map(
                    ({ platform, links }) => html`
                      <div class="detail-marketplace">
                        <strong>${platform.label}：</strong>
                        ${links.map(
                          (link, index) => html`
                            <a
                              href="${link.url}"
                              target="_blank"
                              rel="noreferrer"
                              title="${link.code}"
                              aria-label="打开 ${platform.label} 商品 ${index + 1}（${link.code}）"
                            >[${index + 1}]</a>
                          `,
                        )}
                      </div>
                    `,
                  )}
                </div>
              </section>
            `
          : ""}

        ${relatedApps.length > 0
          ? html`
              <section class="panel detail-panel">
                <div class="panel-heading">
                  <div>
                    <h2>相关应用</h2>
                    <p>同一应用目录中的关联应用。</p>
                  </div>
                </div>
                <div class="chip-list">
                  ${relatedApps.map((app) =>
                    availableKeys.has(app.key)
                      ? html`<a
                          class="chip"
                          data-app-key="${app.key}"
                          href="${detailHref(app.key)}"
                        >${app.trademark}</a>`
                      : html`<span class="chip">${app.trademark}</span>`,
                  )}
                </div>
              </section>
            `
          : ""}
      </aside>
    </div>
  `;
}
