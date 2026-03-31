import { fetchExecutiveOrders, fetchOrganizations } from "../api/endpoints.js";
import { renderOrgFilter } from "../components/org-filter.js";
import { formatDate, truncate, statusColor } from "../utils/format.js";
import type { ExecutiveOrder, Organization } from "../types/api.js";

export async function renderExecutiveView(container: HTMLElement): Promise<void> {
  container.innerHTML = '<div class="loading">Loading executive orders...</div>';

  let selectedOrg: number | null = null;
  let orgs: Organization[] = [];

  try {
    orgs = await fetchOrganizations({ limit: 200 });
  } catch {
    /* empty */
  }

  async function loadAndRender(): Promise<void> {
    let orders: ExecutiveOrder[] = [];
    try {
      orders = await fetchExecutiveOrders({
        limit: 200,
        organization_id: selectedOrg ?? undefined,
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

    const label = document.createElement("span");
    label.className = "filter-bar__label";
    label.textContent = "Issuing Agency";
    filterBar.appendChild(label);

    renderOrgFilter(filterBar, orgs, selectedOrg, (id) => {
      selectedOrg = id;
      loadAndRender();
    });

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
          <div class="empty__icon">✍</div>
          <div class="empty__text">No executive orders found</div>
        </div>
      `;
      return;
    }

    const timeline = document.createElement("div");
    timeline.className = "timeline";

    for (const eo of orders) {
      const item = document.createElement("div");
      item.className = "timeline__item";
      item.innerHTML = `
        <div class="timeline__marker">
          <div class="timeline__date">${formatDate(eo.signing_date)}</div>
          <div class="timeline__dot"></div>
          <div class="timeline__line"></div>
        </div>
        <div class="timeline__content">
          <div class="timeline__title">${eo.order_number ? `EO ${eo.order_number}: ` : ""}${truncate(eo.title, 120)}</div>
          <div class="timeline__summary">${truncate(eo.summary, 250)}</div>
          <div class="timeline__meta">
            <span class="card__badge" style="background: ${statusColor(eo.status)}30; color: ${statusColor(eo.status)}">${eo.status}</span>
            ${eo.federal_register_number ? `<span>FR# ${eo.federal_register_number}</span>` : ""}
          </div>
        </div>
      `;

      if (eo.full_text_url) {
        const content = item.querySelector(".timeline__content");
        content?.addEventListener("click", () => window.open(eo.full_text_url!, "_blank"));
      }

      timeline.appendChild(item);
    }

    container.appendChild(timeline);
  }

  await loadAndRender();
}
