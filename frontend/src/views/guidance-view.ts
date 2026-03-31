import { fetchGuidanceDocuments, fetchOrganizations } from "../api/endpoints.js";
import { renderOrgFilter } from "../components/org-filter.js";
import { renderCardList, toCardData, formatDate } from "./card-list-view.js";
import type { Organization, GuidanceDocument } from "../types/api.js";

export async function renderGuidanceView(container: HTMLElement): Promise<void> {
  container.innerHTML = '<div class="loading">Loading guidance documents...</div>';

  let selectedOrg: number | null = null;
  let orgs: Organization[] = [];

  try {
    orgs = await fetchOrganizations({ limit: 200 });
  } catch {
    /* empty */
  }

  async function loadAndRender(): Promise<void> {
    let docs: GuidanceDocument[] = [];
    try {
      docs = await fetchGuidanceDocuments({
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
    label.textContent = "Agency";
    filterBar.appendChild(label);

    renderOrgFilter(filterBar, orgs, selectedOrg, (id) => {
      selectedOrg = id;
      loadAndRender();
    });

    container.appendChild(filterBar);

    renderCardList(
      container,
      "Guidance Documents",
      "📋",
      toCardData(docs, (d) => ({
        title: d.title,
        badge: d.status,
        summary: d.summary,
        meta: [
          { label: "Agency", value: d.agency ?? "—" },
          { label: "Type", value: d.document_type ?? "—" },
          { label: "Published", value: formatDate(d.published_date) },
        ],
        url: d.url,
      })),
    );
  }

  await loadAndRender();
}
