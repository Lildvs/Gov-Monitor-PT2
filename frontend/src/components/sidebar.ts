import type { ViewId } from "../types/api.js";

interface NavItem {
  id: ViewId;
  icon: string;
  label: string;
  section?: string;
}

const NAV_ITEMS: NavItem[] = [
  { id: "map", icon: "🗺", label: "US Map Overview", section: "Dashboard" },
  { id: "legislation", icon: "📜", label: "Legislation" },
  { id: "executive", icon: "✍", label: "Executive Orders" },
  { id: "regulatory", icon: "⚖", label: "Regulatory", section: "Federal" },
  { id: "judicial", icon: "🏛", label: "Judicial" },
  { id: "guidance", icon: "📋", label: "Guidance Docs" },
  { id: "press", icon: "📰", label: "Press Events", section: "Media" },
  { id: "interviews", icon: "🎤", label: "Interviews" },
  { id: "military", icon: "🎖", label: "Military", section: "Defense & Intel" },
  { id: "contracts", icon: "💰", label: "Contract Awards" },
  { id: "testimony", icon: "🏛", label: "Testimony" },
  { id: "organizations", icon: "🏢", label: "Organizations", section: "Registry" },
  { id: "search", icon: "🔍", label: "Search", section: "Tools" },
  { id: "worker-health", icon: "🔧", label: "Worker Health" },
];

export type NavClickHandler = (view: ViewId) => void;

export function renderSidebar(
  container: HTMLElement,
  activeView: ViewId,
  onClick: NavClickHandler,
): void {
  container.innerHTML = "";

  for (const item of NAV_ITEMS) {
    if (item.section) {
      const sec = document.createElement("div");
      sec.className = "sidebar__section";
      sec.textContent = item.section;
      container.appendChild(sec);
    }

    const el = document.createElement("div");
    el.className = `sidebar__item${item.id === activeView ? " sidebar__item--active" : ""}`;
    el.innerHTML = `
      <span class="sidebar__icon">${item.icon}</span>
      <span>${item.label}</span>
    `;
    el.addEventListener("click", () => onClick(item.id));
    container.appendChild(el);
  }
}
