import { fetchContractAwards, fetchOrganizations } from "../api/endpoints.js";
import { renderOrgFilter } from "../components/org-filter.js";
import { renderCardList, toCardData, formatDate } from "./card-list-view.js";
import { formatCents } from "../utils/format.js";
import type { Organization, ContractAward } from "../types/api.js";

export async function renderContractsView(container: HTMLElement): Promise<void> {
  container.innerHTML = '<div class="loading">Loading contract awards...</div>';

  let selectedOrg: number | null = null;
  let orgs: Organization[] = [];

  try {
    orgs = await fetchOrganizations({ limit: 200 });
  } catch {
    /* empty */
  }

  async function loadAndRender(): Promise<void> {
    let awards: ContractAward[] = [];
    try {
      awards = await fetchContractAwards({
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
    label.textContent = "Awarding Agency";
    filterBar.appendChild(label);

    renderOrgFilter(filterBar, orgs, selectedOrg, (id) => {
      selectedOrg = id;
      loadAndRender();
    });

    container.appendChild(filterBar);

    renderCardList(
      container,
      "Contract Awards",
      "💰",
      toCardData(awards, (a) => ({
        title: a.title,
        summary: a.summary,
        meta: [
          { label: "Contract#", value: a.contract_number ?? "—" },
          { label: "Vendor", value: a.vendor_name ?? "—" },
          { label: "Amount", value: formatCents(a.award_amount_cents) },
          { label: "Date", value: formatDate(a.award_date) },
          { label: "NAICS", value: a.naics_code ?? "—" },
        ],
        url: a.source_url,
      })),
    );
  }

  await loadAndRender();
}
