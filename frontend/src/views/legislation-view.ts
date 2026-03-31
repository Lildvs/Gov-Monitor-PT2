import { fetchBills, fetchOrganizations, fetchJurisdictions } from "../api/endpoints.js";
import { renderOrgFilter } from "../components/org-filter.js";
import { formatDate, truncate } from "../utils/format.js";
import type { Bill, Jurisdiction, Organization } from "../types/api.js";

const STAGES = ["Introduced", "In Committee", "Passed Chamber", "Passed Both", "Enacted/Signed", "Vetoed/Dead"];

function classifyBill(bill: Bill): string {
  const s = bill.status.toLowerCase();
  if (s.includes("enacted") || s.includes("signed")) return "Enacted/Signed";
  if (s.includes("vetoed") || s.includes("dead") || s.includes("failed")) return "Vetoed/Dead";
  if (s.includes("passed both") || s.includes("conference")) return "Passed Both";
  if (s.includes("passed")) return "Passed Chamber";
  if (s.includes("committee") || s.includes("referred")) return "In Committee";
  return "Introduced";
}

export async function renderLegislationView(container: HTMLElement): Promise<void> {
  container.innerHTML = '<div class="loading">Loading legislation...</div>';

  let selectedJurisdiction: number | null = null;
  let selectedOrg: number | null = null;
  let orgs: Organization[] = [];
  let jurisdictions: Jurisdiction[] = [];

  try {
    [orgs, jurisdictions] = await Promise.all([
      fetchOrganizations({ limit: 200 }),
      fetchJurisdictions(),
    ]);
  } catch {
    /* use empty arrays */
  }

  async function loadAndRender(): Promise<void> {
    const params: Record<string, number | undefined> = {
      limit: 200,
      jurisdiction_id: selectedJurisdiction ?? undefined,
      organization_id: selectedOrg ?? undefined,
    };

    let bills: Bill[] = [];
    try {
      bills = await fetchBills(params);
    } catch {
      /* empty */
    }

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

    const oLabel = document.createElement("span");
    oLabel.className = "filter-bar__label";
    oLabel.textContent = "Organization";
    filterBar.appendChild(oLabel);

    renderOrgFilter(filterBar, orgs, selectedOrg, (id) => {
      selectedOrg = id;
      loadAndRender();
    });

    container.appendChild(filterBar);

    const kanban = document.createElement("div");
    kanban.className = "kanban";

    for (const stage of STAGES) {
      const col = document.createElement("div");
      col.className = "kanban__column";

      const stageBills = bills.filter((b) => classifyBill(b) === stage);

      col.innerHTML = `
        <div class="kanban__column-header">
          <span class="kanban__column-title">${stage}</span>
          <span class="kanban__column-count">${stageBills.length}</span>
        </div>
      `;

      const body = document.createElement("div");
      body.className = "kanban__column-body";

      for (const bill of stageBills) {
        const card = document.createElement("div");
        card.className = "kanban__card";
        card.innerHTML = `
          <div class="kanban__card-title">${bill.bill_number}: ${truncate(bill.title, 80)}</div>
          <div class="kanban__card-meta">
            ${formatDate(bill.introduced_date)} · ${bill.chamber ?? "—"}
          </div>
        `;
        if (bill.full_text_url) {
          card.addEventListener("click", () => window.open(bill.full_text_url!, "_blank"));
        }
        body.appendChild(card);
      }

      if (stageBills.length === 0) {
        body.innerHTML = '<div class="empty"><div class="empty__text">No bills</div></div>';
      }

      col.appendChild(body);
      kanban.appendChild(col);
    }

    container.appendChild(kanban);
  }

  await loadAndRender();
}
