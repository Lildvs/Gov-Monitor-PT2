import { fetchOrganizations } from "../api/endpoints.js";
import type { Organization } from "../types/api.js";

export async function renderOrganizationsView(container: HTMLElement): Promise<void> {
  container.innerHTML = '<div class="loading">Loading organizations...</div>';

  let allOrgs: Organization[] = [];
  try {
    allOrgs = await fetchOrganizations({ limit: 1000 });
  } catch {
    /* empty */
  }

  container.innerHTML = "";

  const filterBar = document.createElement("div");
  filterBar.className = "filter-bar";

  const label = document.createElement("span");
  label.className = "filter-bar__label";
  label.textContent = "Type";
  filterBar.appendChild(label);

  const types = [...new Set(allOrgs.map((o) => o.org_type))].sort();
  const typeSelect = document.createElement("select");
  typeSelect.className = "filter-bar__select";
  typeSelect.innerHTML = '<option value="">All Types</option>';
  for (const t of types) {
    const opt = document.createElement("option");
    opt.value = t;
    opt.textContent = t;
    typeSelect.appendChild(opt);
  }
  filterBar.appendChild(typeSelect);

  container.appendChild(filterBar);

  const header = document.createElement("div");
  header.className = "view-header";
  header.innerHTML = `
    <div class="view-header__title">Organization Browser</div>
    <div class="view-header__count">${allOrgs.length} organizations</div>
  `;
  container.appendChild(header);

  const treeContainer = document.createElement("div");
  treeContainer.className = "org-tree";
  container.appendChild(treeContainer);

  function buildTree(parentId: number | null, filterType: string): Organization[] {
    return allOrgs
      .filter((o) => o.parent_id === parentId)
      .filter((o) => !filterType || o.org_type === filterType)
      .sort((a, b) => a.name.localeCompare(b.name));
  }

  function renderNode(org: Organization, depth: number): HTMLElement {
    const children = allOrgs.filter((o) => o.parent_id === org.id);
    const hasChildren = children.length > 0;

    const node = document.createElement("div");
    node.className = "org-tree__node";
    node.style.marginLeft = `${depth * 20}px`;

    const toggle = document.createElement("div");
    toggle.className = "org-tree__toggle";

    const arrow = document.createElement("span");
    arrow.className = "org-tree__arrow";
    arrow.textContent = hasChildren ? "▶" : "·";

    const name = document.createElement("span");
    name.className = "org-tree__name";
    name.textContent = org.name;

    const abbr = document.createElement("span");
    abbr.className = "org-tree__abbr";
    abbr.textContent = org.abbreviation ? ` (${org.abbreviation})` : "";

    const typeBadge = document.createElement("span");
    typeBadge.className = "org-tree__type";
    typeBadge.textContent = org.org_type;

    toggle.appendChild(arrow);
    toggle.appendChild(name);
    toggle.appendChild(abbr);
    toggle.appendChild(typeBadge);
    node.appendChild(toggle);

    if (hasChildren) {
      const childContainer = document.createElement("div");
      childContainer.className = "org-tree__children";

      toggle.addEventListener("click", () => {
        const isExpanded = childContainer.classList.contains("org-tree__children--expanded");
        if (isExpanded) {
          childContainer.classList.remove("org-tree__children--expanded");
          arrow.classList.remove("org-tree__arrow--expanded");
        } else {
          if (childContainer.children.length === 0) {
            for (const child of children.sort((a, b) => a.name.localeCompare(b.name))) {
              childContainer.appendChild(renderNode(child, depth + 1));
            }
          }
          childContainer.classList.add("org-tree__children--expanded");
          arrow.classList.add("org-tree__arrow--expanded");
        }
      });

      node.appendChild(childContainer);
    }

    return node;
  }

  function renderTree(filterType: string): void {
    treeContainer.innerHTML = "";
    const roots = buildTree(null, filterType);

    if (roots.length === 0) {
      treeContainer.innerHTML = `
        <div class="empty">
          <div class="empty__icon">🏢</div>
          <div class="empty__text">No organizations found</div>
        </div>
      `;
      return;
    }

    for (const root of roots) {
      treeContainer.appendChild(renderNode(root, 0));
    }
  }

  typeSelect.addEventListener("change", () => renderTree(typeSelect.value));
  renderTree("");
}
