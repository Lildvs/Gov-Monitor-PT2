import type { Organization } from "../types/api.js";

export type OrgFilterChangeHandler = (orgId: number | null) => void;

export function renderOrgFilter(
  container: HTMLElement,
  organizations: Organization[],
  selected: number | null,
  onChange: OrgFilterChangeHandler,
): HTMLSelectElement {
  const select = document.createElement("select");
  select.className = "filter-bar__select";

  const optAll = document.createElement("option");
  optAll.value = "";
  optAll.textContent = "All Organizations";
  select.appendChild(optAll);

  const sorted = [...organizations].sort((a, b) => a.name.localeCompare(b.name));

  for (const org of sorted) {
    const opt = document.createElement("option");
    opt.value = String(org.id);
    opt.textContent = org.abbreviation ? `${org.abbreviation} - ${org.name}` : org.name;
    if (selected === org.id) opt.selected = true;
    select.appendChild(opt);
  }

  select.addEventListener("change", () => {
    const val = select.value;
    onChange(val ? Number(val) : null);
  });

  container.appendChild(select);
  return select;
}
