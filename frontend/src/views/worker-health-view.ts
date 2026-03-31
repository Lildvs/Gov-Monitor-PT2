import { fetchWorkerHealth } from "../api/endpoints.js";
import { formatDateTime } from "../utils/format.js";
import type { WorkerHealthItem } from "../types/api.js";

export async function renderWorkerHealthView(container: HTMLElement): Promise<void> {
  container.innerHTML = '<div class="loading">Loading worker health...</div>';

  let workers: WorkerHealthItem[] = [];
  try {
    workers = await fetchWorkerHealth();
  } catch {
    /* empty */
  }

  container.innerHTML = "";

  const header = document.createElement("div");
  header.className = "view-header";
  header.innerHTML = `
    <div class="view-header__title">Worker Health Monitor</div>
    <div class="view-header__count">${workers.length} workers</div>
  `;
  container.appendChild(header);

  if (workers.length === 0) {
    container.innerHTML += `
      <div class="empty">
        <div class="empty__icon">🔧</div>
        <div class="empty__text">No worker status data available. Workers have not run yet.</div>
      </div>
    `;
    return;
  }

  const table = document.createElement("div");
  table.style.padding = "16px";
  table.style.overflowX = "auto";

  const tableHtml = `
    <table style="width:100%;border-collapse:collapse;font-size:12px;font-family:var(--font-mono)">
      <thead>
        <tr style="border-bottom:2px solid var(--border-color);text-align:left">
          <th style="padding:8px;color:var(--text-muted);text-transform:uppercase;font-size:10px;letter-spacing:1px">Source</th>
          <th style="padding:8px;color:var(--text-muted);text-transform:uppercase;font-size:10px;letter-spacing:1px">Status</th>
          <th style="padding:8px;color:var(--text-muted);text-transform:uppercase;font-size:10px;letter-spacing:1px">Last Poll</th>
          <th style="padding:8px;color:var(--text-muted);text-transform:uppercase;font-size:10px;letter-spacing:1px">Last Success</th>
          <th style="padding:8px;color:var(--text-muted);text-transform:uppercase;font-size:10px;letter-spacing:1px">Records</th>
          <th style="padding:8px;color:var(--text-muted);text-transform:uppercase;font-size:10px;letter-spacing:1px">Errors</th>
          <th style="padding:8px;color:var(--text-muted);text-transform:uppercase;font-size:10px;letter-spacing:1px">Freshness</th>
        </tr>
      </thead>
      <tbody>
        ${workers.map((w) => {
          const statusColor = w.status === "polling"
            ? "var(--color-info)"
            : w.is_stale
              ? "var(--color-error)"
              : "var(--color-active)";

          const statusDot = `<span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${statusColor};margin-right:6px;box-shadow:0 0 6px ${statusColor}"></span>`;

          const freshnessText = w.minutes_since_success !== null
            ? w.minutes_since_success < 60
              ? `${w.minutes_since_success}m ago`
              : `${Math.round(w.minutes_since_success / 60)}h ago`
            : "Never";

          const freshnessColor = w.is_stale ? "var(--color-error)" : "var(--color-active)";

          return `
            <tr style="border-bottom:1px solid var(--border-color)">
              <td style="padding:8px;font-weight:600">${w.source_name}</td>
              <td style="padding:8px">${statusDot}${w.status}</td>
              <td style="padding:8px;color:var(--text-secondary)">${formatDateTime(w.last_poll_at)}</td>
              <td style="padding:8px;color:var(--text-secondary)">${formatDateTime(w.last_success_at)}</td>
              <td style="padding:8px">${w.records_fetched.toLocaleString()}</td>
              <td style="padding:8px;color:${w.error_count > 0 ? 'var(--color-error)' : 'var(--text-muted)'}">${w.error_count}</td>
              <td style="padding:8px;color:${freshnessColor}">${freshnessText}</td>
            </tr>
          `;
        }).join("")}
      </tbody>
    </table>
  `;

  table.innerHTML = tableHtml;
  container.appendChild(table);
}
