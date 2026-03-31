import { post } from "../api/client.js";

const DISMISSED_KEY = "govdash_dismissed_alerts";

interface ScraperAlertData {
  source: string;
  state: string;
  reason: string;
  failures: number;
  broken_since: string | null;
}

interface GovernorChangeData {
  state: string;
  state_name: string;
  detected_name: string;
  count: number;
  current_governor: string;
  term_ended: string | null;
}

interface TransitionWarningData {
  state: string;
  state_name: string;
  governor: string;
  term_end: string;
  days_remaining: number;
}

interface ManualUpdateData {
  state: string;
  state_name: string;
  governor: string;
  term_end: string;
  days_overdue: number;
}

let activeOverlay: HTMLElement | null = null;

function getDismissed(): Set<string> {
  try {
    const raw = sessionStorage.getItem(DISMISSED_KEY);
    return raw ? new Set(JSON.parse(raw) as string[]) : new Set();
  } catch {
    return new Set();
  }
}

function addDismissed(key: string): void {
  const set = getDismissed();
  set.add(key);
  sessionStorage.setItem(DISMISSED_KEY, JSON.stringify([...set]));
}

function removeModal(): void {
  if (activeOverlay) {
    activeOverlay.remove();
    activeOverlay = null;
  }
}

function createModal(content: HTMLElement, dismissKey?: string): void {
  removeModal();

  const overlay = document.createElement("div");
  overlay.className = "scraper-alert-overlay";

  const modal = document.createElement("div");
  modal.className = "scraper-alert-modal";

  const closeBtn = document.createElement("button");
  closeBtn.className = "scraper-alert-close";
  closeBtn.textContent = "\u00D7";
  closeBtn.addEventListener("click", () => {
    if (dismissKey) addDismissed(dismissKey);
    removeModal();
  });

  modal.appendChild(closeBtn);
  modal.appendChild(content);
  overlay.appendChild(modal);
  document.body.appendChild(overlay);
  activeOverlay = overlay;
}

export function showScraperAlert(data: ScraperAlertData): void {
  const key = `scraper_alert:${data.source}`;
  if (getDismissed().has(key)) return;

  const content = document.createElement("div");
  content.className = "scraper-alert-content";
  content.innerHTML = `
    <h2 class="scraper-alert-title scraper-alert-title--error">Scraper Broken</h2>
    <div class="scraper-alert-body">
      <p><strong>Source:</strong> ${esc(data.source)}</p>
      <p><strong>State:</strong> ${esc(data.state)}</p>
      <p><strong>Reason:</strong> ${esc(data.reason)}</p>
      <p><strong>Consecutive Failures:</strong> ${data.failures}</p>
      ${data.broken_since ? `<p><strong>Broken Since:</strong> ${esc(data.broken_since)}</p>` : ""}
      <p class="scraper-alert-note">
        The scraper has failed ${data.failures} consecutive times and has been
        marked as broken. Data from this source will not be updated until the
        issue is resolved. The system will automatically recover when the site
        becomes reachable again.
      </p>
    </div>
  `;
  createModal(content, key);
}

export function showScraperRecovery(data: { state: string; state_name: string; source: string }): void {
  removeModal();

  const content = document.createElement("div");
  content.className = "scraper-alert-content";
  content.innerHTML = `
    <h2 class="scraper-alert-title scraper-alert-title--success">Scraper Recovered</h2>
    <div class="scraper-alert-body">
      <p><strong>${esc(data.state_name)} (${esc(data.state)})</strong> scraper has recovered.</p>
      <p>A full reconciliation is running to backfill any data missed during the outage.</p>
    </div>
  `;
  createModal(content);
  setTimeout(removeModal, 8000);
}

export function showGovernorTransitionWarning(data: TransitionWarningData): void {
  const key = `transition_warning:${data.state}`;
  if (getDismissed().has(key)) return;

  const content = document.createElement("div");
  content.className = "scraper-alert-content";
  content.innerHTML = `
    <h2 class="scraper-alert-title scraper-alert-title--warning">Governor Term Ending</h2>
    <div class="scraper-alert-body">
      <p><strong>${esc(data.state_name)}</strong> Governor <strong>${esc(data.governor)}</strong>'s
      term ends <strong>${esc(data.term_end)}</strong> (${data.days_remaining} days).</p>
      <p>The system will automatically detect the new governor from incoming press releases.</p>
    </div>
  `;
  createModal(content, key);
}

export function showGovernorChangeDetected(data: GovernorChangeData): void {
  const content = document.createElement("div");
  content.className = "scraper-alert-content";

  const termEnd = data.term_ended ?? "unknown";

  content.innerHTML = `
    <h2 class="scraper-alert-title scraper-alert-title--info">New Governor Detected</h2>
    <div class="scraper-alert-body">
      <p>New <strong>${esc(data.state_name)}</strong> Governor detected in press releases:
      <strong>"${esc(data.detected_name)}"</strong> (appeared in ${data.count}+ titles since ${esc(termEnd)}).</p>
      <p>Current config: <strong>${esc(data.current_governor)}</strong></p>
      <div class="scraper-alert-form">
        <label>Full Name:
          <input type="text" id="gov-confirm-name" value="${esc(data.detected_name)}" />
        </label>
        <label>Start Date:
          <input type="date" id="gov-confirm-date" />
        </label>
        <div class="scraper-alert-actions">
          <button id="gov-confirm-btn" class="btn btn--primary">Confirm</button>
          <button id="gov-dismiss-btn" class="btn btn--secondary">Dismiss</button>
        </div>
      </div>
    </div>
  `;

  createModal(content);

  const dateInput = content.querySelector<HTMLInputElement>("#gov-confirm-date");
  if (dateInput && data.term_ended) {
    const d = new Date(data.term_ended);
    d.setDate(d.getDate() + 1);
    dateInput.value = d.toISOString().slice(0, 10);
  }

  content.querySelector("#gov-confirm-btn")?.addEventListener("click", async () => {
    const nameInput = content.querySelector<HTMLInputElement>("#gov-confirm-name");
    const fullName = nameInput?.value?.trim();
    const startDate = dateInput?.value;

    if (!fullName || !startDate) return;

    try {
      await post("/admin/governor-confirm", {
        state_abbr: data.state,
        governor_full_name: fullName,
        start_date: startDate,
      });
      removeModal();
    } catch (err) {
      console.error("Governor confirm failed", err);
    }
  });

  content.querySelector("#gov-dismiss-btn")?.addEventListener("click", () => {
    addDismissed(`governor_change:${data.state}`);
    removeModal();
  });
}

export function showManualUpdateNeeded(data: ManualUpdateData): void {
  const key = `manual_update:${data.state}`;
  if (getDismissed().has(key)) return;

  const content = document.createElement("div");
  content.className = "scraper-alert-content";
  content.innerHTML = `
    <h2 class="scraper-alert-title scraper-alert-title--warning">Manual Governor Update Needed</h2>
    <div class="scraper-alert-body">
      <p><strong>${esc(data.state_name)}</strong> governor <strong>${esc(data.governor)}</strong>'s
      term ended ${data.days_overdue} days ago.</p>
      <p>No new governor has been automatically detected from press releases.
      Please update the governor configuration manually.</p>
    </div>
  `;
  createModal(content, key);
}

function esc(s: string): string {
  const el = document.createElement("span");
  el.textContent = s;
  return el.innerHTML;
}
