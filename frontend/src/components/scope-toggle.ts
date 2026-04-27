import type { Scope } from "../api/endpoints.js";

export type ScopeChangeHandler = (next: Scope) => void;

const LABELS: Record<Scope, string> = {
  all: "All",
  federal: "Federal",
  states: "States",
};

const ORDER: Scope[] = ["all", "federal", "states"];

/**
 * Renders a 3-way segmented control for jurisdictional scope filtering and
 * appends it (with its own label) to the supplied filter-bar container.
 *
 * The component is purely presentational; it owns no state itself — the caller
 * passes the current value and receives a callback when the user changes it.
 */
export function renderScopeToggle(
  container: HTMLElement,
  current: Scope,
  onChange: ScopeChangeHandler,
): HTMLElement {
  const label = document.createElement("span");
  label.className = "filter-bar__label";
  label.textContent = "Scope";
  container.appendChild(label);

  const group = document.createElement("div");
  group.className = "scope-toggle";
  group.setAttribute("role", "group");
  group.setAttribute("aria-label", "Jurisdictional scope");

  for (const scope of ORDER) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "scope-toggle__btn";
    btn.textContent = LABELS[scope];
    btn.dataset.scope = scope;
    btn.setAttribute("aria-pressed", scope === current ? "true" : "false");
    if (scope === current) {
      btn.classList.add("scope-toggle__btn--active");
    }
    btn.addEventListener("click", () => {
      if (scope === current) return;
      onChange(scope);
    });
    group.appendChild(btn);
  }

  container.appendChild(group);
  return group;
}
