import { fetchExecutiveOrders, fetchJurisdictions } from "../api/endpoints.js";
import { applyEventDate, truncate, statusColor } from "../utils/format.js";
import type { ExecutiveOrder, Jurisdiction } from "../types/api.js";

function populateEoTitle(titleEl: HTMLElement, eo: ExecutiveOrder): void {
  const abbr = eo.jurisdiction_abbreviation;
  const suffix = abbr === "US" ? "US Fed" : (abbr ?? "");

  const titleStartsWithEO = /^executive order\b/i.test(eo.title);
  titleEl.textContent = eo.order_number && !titleStartsWithEO
    ? `EO ${eo.order_number}: ${truncate(eo.title, 110)}`
    : truncate(eo.title, 120);

  if (suffix) {
    const span = document.createElement("span");
    span.className = "timeline__jurisdiction";
    span.textContent = `- ${suffix}`;
    titleEl.append(" ", span);
  }
}

export async function renderExecutiveView(container: HTMLElement): Promise<void> {
  const initLoading = document.createElement("div");
  initLoading.className = "loading";
  initLoading.textContent = "Loading executive orders\u2026";
  container.replaceChildren(initLoading);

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

    container.replaceChildren();

    const filterBar = document.createElement("div");
    filterBar.className = "filter-bar";

    const jLabel = document.createElement("span");
    jLabel.className = "filter-bar__label";
    jLabel.textContent = "Jurisdiction";
    filterBar.appendChild(jLabel);

    const jSelect = document.createElement("select");
    jSelect.className = "filter-bar__select";
    const defaultOpt = document.createElement("option");
    defaultOpt.value = "";
    defaultOpt.textContent = "All Jurisdictions";
    jSelect.appendChild(defaultOpt);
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
    const headerTitle = document.createElement("div");
    headerTitle.className = "view-header__title";
    headerTitle.textContent = "Executive Orders Timeline";
    const headerCount = document.createElement("div");
    headerCount.className = "view-header__count";
    headerCount.textContent = `${orders.length} orders`;
    header.append(headerTitle, headerCount);
    container.appendChild(header);

    if (orders.length === 0) {
      const empty = document.createElement("div");
      empty.className = "empty";
      const emptyIcon = document.createElement("div");
      emptyIcon.className = "empty__icon";
      emptyIcon.textContent = "\u270D";
      const emptyText = document.createElement("div");
      emptyText.className = "empty__text";
      emptyText.textContent = "No executive orders found";
      empty.append(emptyIcon, emptyText);
      container.appendChild(empty);
      return;
    }

    const timeline = document.createElement("div");
    timeline.className = "timeline";

    for (const eo of orders) {
      const item = document.createElement("div");
      item.className = "timeline__item";

      const marker = document.createElement("div");
      marker.className = "timeline__marker";
      const dateEl = document.createElement("div");
      dateEl.className = "timeline__date";
      const dot = document.createElement("div");
      dot.className = "timeline__dot";
      const line = document.createElement("div");
      line.className = "timeline__line";
      marker.append(dateEl, dot, line);

      const content = document.createElement("div");
      content.className = "timeline__content";
      if (eo.full_text_url) content.classList.add("timeline__content--linked");

      const titleDiv = document.createElement("div");
      titleDiv.className = "timeline__title";
      populateEoTitle(titleDiv, eo);
      content.appendChild(titleDiv);

      if (eo.summary) {
        const summaryDiv = document.createElement("div");
        summaryDiv.className = "timeline__summary";
        summaryDiv.textContent = truncate(eo.summary, 200);
        content.appendChild(summaryDiv);
      }

      const meta = document.createElement("div");
      meta.className = "timeline__meta";
      const badge = document.createElement("span");
      badge.className = "card__badge";
      badge.style.background = `${statusColor(eo.status)}30`;
      badge.style.color = statusColor(eo.status);
      badge.textContent = eo.status;
      meta.appendChild(badge);

      if (eo.federal_register_number) {
        const frSpan = document.createElement("span");
        frSpan.textContent = `FR# ${eo.federal_register_number}`;
        meta.appendChild(frSpan);
      }

      if (eo.governor_label) {
        const govSpan = document.createElement("span");
        govSpan.className = "timeline__governor";
        govSpan.textContent = eo.governor_label;
        meta.appendChild(govSpan);
      }

      content.appendChild(meta);
      item.append(marker, content);

      applyEventDate(dateEl, eo.signing_date, eo.created_at);

      if (eo.full_text_url) {
        content.addEventListener("click", () => window.open(eo.full_text_url!, "_blank", "noopener"));
      }

      timeline.appendChild(item);
    }

    container.appendChild(timeline);
  }

  await loadAndRender();
}
