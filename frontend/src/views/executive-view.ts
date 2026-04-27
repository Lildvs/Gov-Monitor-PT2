import { fetchExecutiveOrders, fetchJurisdictions } from "../api/endpoints.js";
import { applyEventDate, truncate, statusColor } from "../utils/format.js";
import type { ExecutiveOrder, Jurisdiction } from "../types/api.js";

function eoDisplayTitle(eo: ExecutiveOrder): string {
  const abbr = eo.jurisdiction_abbreviation;
  const suffix = abbr === "US" ? "US Fed" : (abbr ?? "");

  let label: string;
  const titleStartsWithEO = /^executive order\b/i.test(eo.title);

  if (eo.order_number && !titleStartsWithEO) {
    label = `EO ${eo.order_number}: ${truncate(eo.title, 110)}`;
  } else {
    label = truncate(eo.title, 120);
  }

  return suffix ? `${label} <span class="timeline__jurisdiction">- ${suffix}</span>` : label;
}

export async function renderExecutiveView(container: HTMLElement): Promise<void> {
  container.innerHTML = '<div class="loading">Loading executive orders...</div>';

  let selectedJurisdiction: number | null = null;
  let jurisdictions: Jurisdiction[] = [];

  try {
    jurisdictions = await fetchJurisdictions();
  } catch {
    /* empty */
  }

  async function loadAndRender(): Promise<void> {
    let orders: ExecutiveOrder[] = [];
    try {
      orders = await fetchExecutiveOrders({
        limit: 200,
        jurisdiction_id: selectedJurisdiction ?? undefined,
      });
    } catch {
      /* empty */
    }

    orders.sort((a, b) => {
      const da = a.signing_date ?? a.created_at;
      const db = b.signing_date ?? b.created_at;
      return new Date(db).getTime() - new Date(da).getTime();
    });

    container.innerHTML = "";

    const filterBar = document.createElement("div");
    filterBar.className = "filter-bar";

    const jLabel = document.createElement("span");
    jLabel.className = "filter-bar__label";
    jLabel.textContent = "Jurisdiction";
    filterBar.appendChild(jLabel);

    const jSelect = document.createElement("select");
    jSelect.className = "filter-bar__select";
    jSelect.innerHTML = '<option value="">All Jurisdictions</option>';
    for (const j of jurisdictions) {
      const o = document.createElement("option");
      o.value = String(j.id);
      o.textContent = `${j.abbreviation} - ${j.name}`;
      if (selectedJurisdiction === j.id) o.selected = true;
      jSelect.appendChild(o);
    }
    jSelect.addEventListener("change", () => {
      selectedJurisdiction = jSelect.value ? Number(jSelect.value) : null;
      loadAndRender();
    });
    filterBar.appendChild(jSelect);

    container.appendChild(filterBar);

    const header = document.createElement("div");
    header.className = "view-header";
    header.innerHTML = `
      <div class="view-header__title">Executive Orders Timeline</div>
      <div class="view-header__count">${orders.length} orders</div>
    `;
    container.appendChild(header);

    if (orders.length === 0) {
      container.innerHTML += `
        <div class="empty">
          <div class="empty__icon">&#x270D;</div>
          <div class="empty__text">No executive orders found</div>
        </div>
      `;
      return;
    }

    const timeline = document.createElement("div");
    timeline.className = "timeline";

    for (const eo of orders) {
      const summaryHtml = eo.summary
        ? `<div class="timeline__summary">${truncate(eo.summary, 200)}</div>`
        : "";

      const item = document.createElement("div");
      item.className = "timeline__item";
      item.innerHTML = `
        <div class="timeline__marker">
          <div class="timeline__date"></div>
          <div class="timeline__dot"></div>
          <div class="timeline__line"></div>
        </div>
        <div class="timeline__content${eo.full_text_url ? " timeline__content--linked" : ""}">
          <div class="timeline__title">${eoDisplayTitle(eo)}</div>
          ${summaryHtml}
          <div class="timeline__meta">
            <span class="card__badge" style="background: ${statusColor(eo.status)}30; color: ${statusColor(eo.status)}">${eo.status}</span>
            ${eo.federal_register_number ? `<span>FR# ${eo.federal_register_number}</span>` : ""}
            ${eo.governor_label ? `<span class="timeline__governor">${eo.governor_label}</span>` : ""}
          </div>
        </div>
      `;

      const dateEl = item.querySelector<HTMLElement>(".timeline__date");
      if (dateEl) applyEventDate(dateEl, eo.signing_date, eo.created_at);

      if (eo.full_text_url) {
        const content = item.querySelector(".timeline__content");
        content?.addEventListener("click", () => window.open(eo.full_text_url!, "_blank", "noopener"));
      }

      timeline.appendChild(item);
    }

    container.appendChild(timeline);
  }

  await loadAndRender();
}
