import { fetchTestimony, fetchOrganizations } from "../api/endpoints.js";
import { renderOrgFilter } from "../components/org-filter.js";
import { renderCardList, toCardData, formatDate } from "./card-list-view.js";
import type { Organization, CongressionalTestimony } from "../types/api.js";

export async function renderTestimonyView(container: HTMLElement): Promise<void> {
  container.innerHTML = '<div class="loading">Loading congressional testimony...</div>';

  let selectedOrg: number | null = null;
  let orgs: Organization[] = [];

  try {
    orgs = await fetchOrganizations({ limit: 200 });
  } catch {
    /* empty */
  }

  async function loadAndRender(): Promise<void> {
    let items: CongressionalTestimony[] = [];
    try {
      items = await fetchTestimony({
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
      "Congressional Testimony",
      "🏛",
      toCardData(items, (t) => ({
        title: t.title,
        summary: t.summary,
        meta: [
          { label: "Committee", value: t.committee },
          { label: "Witness", value: t.witness_name ?? "—" },
          { label: "Witness Title", value: t.witness_title ?? "—" },
          { label: "Date", value: formatDate(t.hearing_date) },
        ],
        url: t.transcript_url ?? t.video_url,
      })),
    );
  }

  await loadAndRender();
}
