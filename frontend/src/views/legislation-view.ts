import { fetchBills, fetchJurisdictions } from "../api/endpoints.js";
import { applyEventDate, truncate } from "../utils/format.js";
import type { Bill, Jurisdiction } from "../types/api.js";

const STALE_INTRODUCED_DAYS = 90;
const STALE_INTRODUCED_MS = STALE_INTRODUCED_DAYS * 24 * 60 * 60 * 1000;

function isStaleIntroduced(bill: Bill): boolean {
  if (bill.status !== "introduced") return false;
  if (!bill.last_action_date) return false;
  const last = new Date(bill.last_action_date).getTime();
  if (Number.isNaN(last)) return false;
  return Date.now() - last > STALE_INTRODUCED_MS;
}

const STAGE_CONFIG: { label: string; dbStatuses: string[] }[] = [
  { label: "Introduced",    dbStatuses: ["introduced", "n/a"] },
  { label: "In Committee",  dbStatuses: ["in_committee"] },
  { label: "Passed Chamber", dbStatuses: ["engrossed"] },
  { label: "Passed Both",   dbStatuses: ["enrolled"] },
  { label: "Enacted/Signed", dbStatuses: ["passed"] },
  { label: "Vetoed/Dead",   dbStatuses: ["vetoed", "failed"] },
];

const BILLS_PER_COLUMN = 50;

function billUrl(bill: Bill): string | null {
  if (bill.full_text_url) return bill.full_text_url;

  const num = encodeURIComponent(bill.bill_number.replace(/ /g, "+"));
  if (bill.source_id.startsWith("legiscan:")) {
    return `https://legiscan.com/search?keyword=${num}`;
  }
  if (bill.source_id.startsWith("openstates:")) {
    return `https://legiscan.com/search?keyword=${num}`;
  }
  if (bill.source_id.startsWith("congress:")) {
    return `https://www.congress.gov/search?q=${num}`;
  }
  return null;
}

export async function renderLegislationView(container: HTMLElement): Promise<void> {
  container.innerHTML = '<div class="loading">Loading legislation...</div>';

  let selectedJurisdiction: number | null = null;
  let jurisdictions: Jurisdiction[] = [];

  try {
    jurisdictions = await fetchJurisdictions();
  } catch {
    /* use empty array */
  }

  async function loadAndRender(): Promise<void> {
    const baseParams: Record<string, string | number | undefined> = {
      limit: BILLS_PER_COLUMN,
      jurisdiction_id: selectedJurisdiction ?? undefined,
    };

    const columnResults = await Promise.all(
      STAGE_CONFIG.map(async (stage) => {
        if (stage.dbStatuses.length === 0) return { stage, bills: [] as Bill[] };

        const perStatus = await Promise.all(
          stage.dbStatuses.map((s) =>
            fetchBills({ ...baseParams, status: s }).catch(() => [] as Bill[]),
          ),
        );
        return { stage, bills: perStatus.flat() };
      }),
    );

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

    const kanban = document.createElement("div");
    kanban.className = "kanban";

    for (const { stage, bills } of columnResults) {
      const col = document.createElement("div");
      col.className = "kanban__column";

      col.innerHTML = `
        <div class="kanban__column-header">
          <span class="kanban__column-title">${stage.label}</span>
          <span class="kanban__column-count">${bills.length}</span>
        </div>
      `;

      const body = document.createElement("div");
      body.className = "kanban__column-body";

      for (const bill of bills) {
        const url = billUrl(bill);
        const card = document.createElement("div");
        card.className = `kanban__card${url ? " kanban__card--linked" : ""}`;

        const titleEl = document.createElement("div");
        titleEl.className = "kanban__card-title";
        titleEl.textContent = `${bill.bill_number}: ${truncate(bill.title, 80)}`;

        if (isStaleIntroduced(bill)) {
          const stale = document.createElement("span");
          stale.className = "kanban__card-stale";
          stale.title = `No action in ${STALE_INTRODUCED_DAYS}+ days — likely dormant`;
          stale.setAttribute("aria-label", "Stale: no recent action");
          stale.textContent = "\u26A0";
          titleEl.appendChild(document.createTextNode(" "));
          titleEl.appendChild(stale);
        }

        if (url) {
          const ext = document.createElement("span");
          ext.className = "kanban__card-ext";
          ext.title = "Open source";
          ext.textContent = "\u2197";
          titleEl.appendChild(document.createTextNode(" "));
          titleEl.appendChild(ext);
        }

        const meta = document.createElement("div");
        meta.className = "kanban__card-meta";
        const dateSpan = document.createElement("span");
        applyEventDate(dateSpan, bill.introduced_date, bill.last_action_date);
        meta.appendChild(dateSpan);
        meta.appendChild(document.createTextNode(` \u00B7 ${bill.chamber ?? "\u2014"}`));

        card.appendChild(titleEl);
        card.appendChild(meta);

        if (url) {
          card.addEventListener("click", () => window.open(url, "_blank", "noopener"));
        }
        body.appendChild(card);
      }

      if (bills.length === 0) {
        body.innerHTML = '<div class="empty"><div class="empty__text">No bills</div></div>';
      }

      col.appendChild(body);
      kanban.appendChild(col);
    }

    container.appendChild(kanban);
  }

  await loadAndRender();
}
