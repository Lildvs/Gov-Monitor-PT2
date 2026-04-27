import { fetchMilitaryDirectives, fetchPressEvents, fetchOrganizations } from "../api/endpoints.js";
import { formatDate, truncate, statusColor } from "../utils/format.js";
import type { MilitaryDirective, PressEvent, Organization } from "../types/api.js";

const BRANCHES = [
  { label: "All Branches", filter: null },
  { label: "Army", filter: "Army" },
  { label: "Navy", filter: "Navy" },
  { label: "Marines", filter: "Marine" },
  { label: "Air Force", filter: "Air Force" },
  { label: "Space Force", filter: "Space Force" },
  { label: "Coast Guard", filter: "Coast Guard" },
  { label: "DoD", filter: "Defense" },
];

export async function renderMilitaryView(container: HTMLElement): Promise<void> {
  const initLoading = document.createElement("div");
  initLoading.className = "loading";
  initLoading.textContent = "Loading military data\u2026";
  container.replaceChildren(initLoading);

  let selectedBranch: string | null = null;
  let orgs: Organization[] = [];

  try {
    orgs = await fetchOrganizations({ limit: 200 });
  } catch {
    /* empty */
  }

  const milOrgs = orgs.filter(
    (o) => o.org_type === "military_branch" || o.org_type === "department" && o.name.includes("Defense"),
  );

  function findOrgForBranch(branchFilter: string | null): number | undefined {
    if (!branchFilter) return undefined;
    const match = milOrgs.find((o) => o.name.includes(branchFilter));
    return match?.id;
  }

  async function loadAndRender(): Promise<void> {
    const orgId = findOrgForBranch(selectedBranch);
    const params = { limit: 100, organization_id: orgId };

    let directives: MilitaryDirective[] = [];
    let press: PressEvent[] = [];

    try {
      [directives, press] = await Promise.all([
        fetchMilitaryDirectives(params),
        fetchPressEvents(params),
      ]);
    } catch {
      /* empty */
    }

    container.replaceChildren();

    const tabBar = document.createElement("div");
    tabBar.className = "filter-bar";
    tabBar.style.gap = "4px";

    for (const branch of BRANCHES) {
      const btn = document.createElement("button");
      btn.className = "filter-bar__select";
      btn.textContent = branch.label;
      const isActive = selectedBranch === branch.filter;
      if (isActive) {
        btn.style.background = "var(--color-military)";
        btn.style.color = "#fff";
        btn.style.borderColor = "var(--color-military)";
      }
      btn.addEventListener("click", () => {
        selectedBranch = branch.filter;
        loadAndRender();
      });
      tabBar.appendChild(btn);
    }

    container.appendChild(tabBar);

    const header = document.createElement("div");
    header.className = "view-header";
    const headerTitle = document.createElement("div");
    headerTitle.className = "view-header__title";
    headerTitle.textContent = selectedBranch
      ? `Military Dashboard \u2014 ${selectedBranch}`
      : "Military Dashboard";
    const headerCount = document.createElement("div");
    headerCount.className = "view-header__count";
    headerCount.textContent = `${directives.length} directives \u00b7 ${press.length} press`;
    header.append(headerTitle, headerCount);
    container.appendChild(header);

    if (directives.length === 0 && press.length === 0) {
      const empty = document.createElement("div");
      empty.className = "empty";
      const emptyIcon = document.createElement("div");
      emptyIcon.className = "empty__icon";
      emptyIcon.textContent = "\uD83C\uDF96";
      const emptyText = document.createElement("div");
      emptyText.className = "empty__text";
      emptyText.textContent = "No military data found";
      empty.append(emptyIcon, emptyText);
      container.appendChild(empty);
      return;
    }

    const grid = document.createElement("div");
    grid.className = "card-grid";

    for (const d of directives) {
      const card = document.createElement("div");
      card.className = "card";
      card.style.borderLeftColor = "var(--color-military)";
      card.style.borderLeftWidth = "3px";

      const cardHeader = document.createElement("div");
      cardHeader.className = "card__header";

      const cardTitle = document.createElement("div");
      cardTitle.className = "card__title";
      cardTitle.textContent = d.directive_number
        ? `${d.directive_number}: ${truncate(d.title, 100)}`
        : truncate(d.title, 100);

      const badge = document.createElement("span");
      badge.className = "card__badge";
      badge.style.background = `${statusColor(d.status)}30`;
      badge.style.color = statusColor(d.status);
      badge.textContent = d.status;

      cardHeader.append(cardTitle, badge);
      card.appendChild(cardHeader);

      if (d.summary) {
        const summaryDiv = document.createElement("div");
        summaryDiv.className = "card__summary";
        summaryDiv.textContent = truncate(d.summary, 180);
        card.appendChild(summaryDiv);
      }

      const meta = document.createElement("div");
      meta.className = "card__meta";

      const typeSpan = document.createElement("span");
      typeSpan.className = "card__meta-item";
      typeSpan.textContent = `Type: ${d.directive_type}`;
      meta.appendChild(typeSpan);

      const effectiveSpan = document.createElement("span");
      effectiveSpan.className = "card__meta-item";
      effectiveSpan.textContent = `Effective: ${formatDate(d.effective_date)}`;
      meta.appendChild(effectiveSpan);

      if (d.supersedes) {
        const supersedesSpan = document.createElement("span");
        supersedesSpan.className = "card__meta-item";
        supersedesSpan.textContent = `Supersedes: ${d.supersedes}`;
        meta.appendChild(supersedesSpan);
      }

      card.appendChild(meta);

      if (d.source_url) {
        card.addEventListener("click", () => window.open(d.source_url!, "_blank", "noopener"));
      }
      grid.appendChild(card);
    }

    for (const p of press) {
      const card = document.createElement("div");
      card.className = "card";
      card.style.borderLeftColor = "var(--color-press)";
      card.style.borderLeftWidth = "3px";

      const cardHeader = document.createElement("div");
      cardHeader.className = "card__header";

      const cardTitle = document.createElement("div");
      cardTitle.className = "card__title";
      cardTitle.textContent = truncate(p.title, 100);

      cardHeader.appendChild(cardTitle);

      if (p.event_type) {
        const badge = document.createElement("span");
        badge.className = "card__badge";
        badge.style.background = "var(--color-press)";
        badge.style.color = "#fff";
        badge.style.fontSize = "9px";
        badge.textContent = p.event_type;
        cardHeader.appendChild(badge);
      }

      card.appendChild(cardHeader);

      if (p.summary) {
        const summaryDiv = document.createElement("div");
        summaryDiv.className = "card__summary";
        summaryDiv.textContent = truncate(p.summary, 180);
        card.appendChild(summaryDiv);
      }

      const meta = document.createElement("div");
      meta.className = "card__meta";

      const sourceSpan = document.createElement("span");
      sourceSpan.className = "card__meta-item";
      sourceSpan.textContent = `Source: ${p.source ?? "\u2014"}`;
      meta.appendChild(sourceSpan);

      const pubSpan = document.createElement("span");
      pubSpan.className = "card__meta-item";
      pubSpan.textContent = `Published: ${formatDate(p.published_at)}`;
      meta.appendChild(pubSpan);

      card.appendChild(meta);

      if (p.url) {
        card.addEventListener("click", () => window.open(p.url!, "_blank", "noopener"));
      }
      grid.appendChild(card);
    }

    container.appendChild(grid);
  }

  await loadAndRender();
}
