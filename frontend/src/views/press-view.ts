import { fetchPressEvents, fetchOrganizations } from "../api/endpoints.js";
import { renderOrgFilter } from "../components/org-filter.js";
import { renderCardList, toCardData, formatDate } from "./card-list-view.js";
import type { Organization, PressEvent } from "../types/api.js";

export async function renderPressView(container: HTMLElement): Promise<void> {
  container.innerHTML = '<div class="loading">Loading press events...</div>';

  let selectedOrg: number | null = null;
  let orgs: Organization[] = [];

  try {
    orgs = await fetchOrganizations({ limit: 200 });
  } catch {
    /* empty */
  }

  async function loadAndRender(): Promise<void> {
    let events: PressEvent[] = [];
    try {
      events = await fetchPressEvents({
        limit: 200,
        organization_id: selectedOrg ?? undefined,
      });
    } catch {
      /* empty */
    }

    container.innerHTML = "";

    const filterBar = document.createElement("div");
    filterBar.className = "filter-bar";

    const label = document.createElement("span");
    label.className = "filter-bar__label";
    label.textContent = "Organization";
    filterBar.appendChild(label);

    renderOrgFilter(filterBar, orgs, selectedOrg, (id) => {
      selectedOrg = id;
      loadAndRender();
    });

    container.appendChild(filterBar);

    renderCardList(
      container,
      "Press Events",
      "📰",
      toCardData(events, (e) => ({
        title: e.title,
        badge: e.event_type ?? undefined,
        summary: e.summary,
        meta: [
          { label: "Source", value: e.source ?? "—" },
          { label: "Published", value: formatDate(e.published_at) },
        ],
        url: e.url,
      })),
    );
  }

  await loadAndRender();
}
