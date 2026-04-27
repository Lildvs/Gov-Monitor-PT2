import { fetchWorkerHealth } from "../api/endpoints.js";
import { formatDateTime } from "../utils/format.js";
import type { WorkerHealthItem } from "../types/api.js";

export async function renderWorkerHealthView(container: HTMLElement): Promise<void> {
  const loading = document.createElement("div");
  loading.className = "loading";
  loading.textContent = "Loading worker health...";
  container.replaceChildren(loading);

  let workers: WorkerHealthItem[] = [];
  try {
    workers = await fetchWorkerHealth();
  } catch {
    /* empty */
  }

  container.replaceChildren();

  const header = document.createElement("div");
  header.className = "view-header";

  const headerTitle = document.createElement("div");
  headerTitle.className = "view-header__title";
  headerTitle.textContent = "Worker Health Monitor";

  const headerCount = document.createElement("div");
  headerCount.className = "view-header__count";
  headerCount.textContent = `${workers.length} workers`;

  header.append(headerTitle, headerCount);
  container.appendChild(header);

  if (workers.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty";

    const emptyIcon = document.createElement("div");
    emptyIcon.className = "empty__icon";
    emptyIcon.textContent = "\uD83D\uDD27";

    const emptyText = document.createElement("div");
    emptyText.className = "empty__text";
    emptyText.textContent = "No worker status data available. Workers have not run yet.";

    empty.append(emptyIcon, emptyText);
    container.appendChild(empty);
    return;
  }

  const wrapper = document.createElement("div");
  wrapper.style.padding = "16px";
  wrapper.style.overflowX = "auto";

  const tableEl = document.createElement("table");
  tableEl.style.cssText = "width:100%;border-collapse:collapse;font-size:12px;font-family:var(--font-mono)";

  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  headRow.style.cssText = "border-bottom:2px solid var(--border-color);text-align:left";

  const thStyle = "padding:8px;color:var(--text-muted);text-transform:uppercase;font-size:10px;letter-spacing:1px";
  for (const label of ["Source", "Status", "Last Poll", "Last Success", "Records", "Errors", "Freshness"]) {
    const th = document.createElement("th");
    th.style.cssText = thStyle;
    th.textContent = label;
    headRow.appendChild(th);
  }

  thead.appendChild(headRow);
  tableEl.appendChild(thead);

  const tbody = document.createElement("tbody");

  for (const w of workers) {
    const statusClr = w.status === "polling"
      ? "var(--color-info)"
      : w.is_stale
        ? "var(--color-error)"
        : "var(--color-active)";

    const freshnessText = w.minutes_since_success !== null
      ? w.minutes_since_success < 60
        ? `${w.minutes_since_success}m ago`
        : `${Math.round(w.minutes_since_success / 60)}h ago`
      : "Never";

    const freshnessColor = w.is_stale ? "var(--color-error)" : "var(--color-active)";

    const tr = document.createElement("tr");
    tr.style.cssText = "border-bottom:1px solid var(--border-color)";

    const tdSource = document.createElement("td");
    tdSource.style.cssText = "padding:8px;font-weight:600";
    tdSource.textContent = w.source_name;

    const tdStatus = document.createElement("td");
    tdStatus.style.cssText = "padding:8px";
    const statusDot = document.createElement("span");
    statusDot.style.cssText = `display:inline-block;width:8px;height:8px;border-radius:50%;background:${statusClr};margin-right:6px;box-shadow:0 0 6px ${statusClr}`;
    tdStatus.appendChild(statusDot);
    tdStatus.append(w.status);

    const tdLastPoll = document.createElement("td");
    tdLastPoll.style.cssText = "padding:8px;color:var(--text-secondary)";
    tdLastPoll.textContent = formatDateTime(w.last_poll_at);

    const tdLastSuccess = document.createElement("td");
    tdLastSuccess.style.cssText = "padding:8px;color:var(--text-secondary)";
    tdLastSuccess.textContent = formatDateTime(w.last_success_at);

    const tdRecords = document.createElement("td");
    tdRecords.style.cssText = "padding:8px";
    tdRecords.textContent = w.records_fetched.toLocaleString();

    const tdErrors = document.createElement("td");
    tdErrors.style.cssText = `padding:8px;color:${w.error_count > 0 ? "var(--color-error)" : "var(--text-muted)"}`;
    tdErrors.textContent = String(w.error_count);

    const tdFreshness = document.createElement("td");
    tdFreshness.style.cssText = `padding:8px;color:${freshnessColor}`;
    tdFreshness.textContent = freshnessText;

    tr.append(tdSource, tdStatus, tdLastPoll, tdLastSuccess, tdRecords, tdErrors, tdFreshness);
    tbody.appendChild(tr);
  }

  tableEl.appendChild(tbody);
  wrapper.appendChild(tableEl);
  container.appendChild(wrapper);
}
