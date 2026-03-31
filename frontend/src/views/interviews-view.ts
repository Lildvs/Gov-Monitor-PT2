import { fetchInterviews, fetchOrganizations } from "../api/endpoints.js";
import { renderOrgFilter } from "../components/org-filter.js";
import { renderCardList, toCardData, formatDate } from "./card-list-view.js";
import type { Organization, Interview } from "../types/api.js";

export async function renderInterviewsView(container: HTMLElement): Promise<void> {
  container.innerHTML = '<div class="loading">Loading interviews...</div>';

  let selectedOrg: number | null = null;
  let orgs: Organization[] = [];

  try {
    orgs = await fetchOrganizations({ limit: 200 });
  } catch {
    /* empty */
  }

  async function loadAndRender(): Promise<void> {
    let items: Interview[] = [];
    try {
      items = await fetchInterviews({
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
      "Interviews & Transcripts",
      "🎤",
      toCardData(items, (i) => ({
        title: i.title,
        summary: i.summary,
        meta: [
          { label: "Source", value: i.source ?? "—" },
          { label: "Published", value: formatDate(i.published_date) },
        ],
        url: i.transcript_url ?? i.video_url,
      })),
    );
  }

  await loadAndRender();
}
