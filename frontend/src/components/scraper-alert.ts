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

interface FeedDeadData {
  state: string;
  state_name: string;
  feed_url: string;
  parse_mode: string;
  reason: string;
  source?: string;
}

let activeOverlay: HTMLElement | null = null;
let modalPriority = false;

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
    modalPriority = false;
  }
}

function createModal(content: HTMLElement, dismissKey?: string, priority = false): void {
  if (modalPriority && activeOverlay && !priority) return;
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
  modalPriority = priority;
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

interface GovernorUpdateModalArgs {
  stateAbbr: string;
  stateName: string;
  currentGovernor: string;
  headline: string;
  headlineClass: string;
  contextHtml: string;
  suggestedName: string;
  suggestedDate: string;
  dismissKey: string;
  affectedStrings: string[];
}

function showGovernorUpdateModal(args: GovernorUpdateModalArgs): void {
  if (getDismissed().has(args.dismissKey)) return;

  const affectedList = args.affectedStrings
    .map((s) => `<li>${esc(s)}</li>`)
    .join("");

  const content = document.createElement("div");
  content.className = "scraper-alert-content";
  content.innerHTML = `
    <h2 class="scraper-alert-title ${args.headlineClass}">${esc(args.headline)}</h2>
    <div class="scraper-alert-body">
      ${args.contextHtml}
      <div class="scraper-alert-affected">
        <p class="scraper-alert-affected__label">Confirming will update the following:</p>
        <ul class="scraper-alert-affected__list">${affectedList}</ul>
      </div>
      <div class="scraper-alert-form">
        <label>New Governor Full Name:
          <input type="text" id="gov-confirm-name" value="${esc(args.suggestedName)}"
            placeholder="e.g. Jane A. Smith" />
        </label>
        <label>Start Date:
          <input type="date" id="gov-confirm-date" value="${esc(args.suggestedDate)}" />
        </label>
        <div class="scraper-alert-actions">
          <button id="gov-confirm-btn" class="btn btn--primary">Confirm &amp; Update</button>
          <button id="gov-dismiss-btn" class="btn btn--secondary">Dismiss</button>
        </div>
      </div>
    </div>
  `;

  createModal(content, args.dismissKey, true);

  const nameInput = content.querySelector<HTMLInputElement>("#gov-confirm-name");
  const dateInput = content.querySelector<HTMLInputElement>("#gov-confirm-date");
  const formDiv = content.querySelector<HTMLElement>(".scraper-alert-form");

  function showFormStatus(message: string, isError: boolean): void {
    let statusEl = content.querySelector<HTMLElement>(".gov-form-status");
    if (!statusEl) {
      statusEl = document.createElement("p");
      statusEl.className = "gov-form-status";
      formDiv?.appendChild(statusEl);
    }
    statusEl.textContent = message;
    statusEl.style.color = isError ? "#dc3545" : "#28a745";
    statusEl.style.fontWeight = "600";
    statusEl.style.marginTop = "8px";
  }

  content.querySelector("#gov-confirm-btn")?.addEventListener("click", async () => {
    const fullName = nameInput?.value?.trim();
    const startDate = dateInput?.value;

    if (!fullName) {
      showFormStatus("Please enter the governor's full name.", true);
      nameInput?.focus();
      return;
    }
    if (!startDate) {
      showFormStatus("Please select a start date.", true);
      dateInput?.focus();
      return;
    }

    const btn = content.querySelector<HTMLButtonElement>("#gov-confirm-btn");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Saving\u2026";
    }
    showFormStatus("Saving to database\u2026", false);

    try {
      await post("/admin/governor-confirm", {
        state_abbr: args.stateAbbr,
        governor_full_name: fullName,
        start_date: startDate,
      });
      showFormStatus(
        `Saved: ${fullName} set as governor of ${args.stateName}.`,
        false,
      );
      addDismissed(args.dismissKey);
      setTimeout(removeModal, 2000);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      console.error("Governor confirm failed", err);
      showFormStatus(`Save failed: ${msg}. Please try again.`, true);
      if (btn) {
        btn.disabled = false;
        btn.textContent = "Retry";
      }
    }
  });

  content.querySelector("#gov-dismiss-btn")?.addEventListener("click", () => {
    addDismissed(args.dismissKey);
    removeModal();
  });
}

const AFFECTED_STRINGS: string[] = [
  "Governor label on press events",
  "Governor label on executive orders",
  "Governor scraper configuration",
  "Pending governor detection state",
  "Data source term-end tracking",
];

export function showGovernorTransitionWarning(data: TransitionWarningData): void {
  showGovernorUpdateModal({
    stateAbbr: data.state,
    stateName: data.state_name,
    currentGovernor: data.governor,
    headline: "Governor Term Ending",
    headlineClass: "scraper-alert-title--warning",
    contextHtml: `
      <p><strong>${esc(data.state_name)}</strong> Governor <strong>${esc(data.governor)}</strong>'s
      term ends <strong>${esc(data.term_end)}</strong> (${data.days_remaining} days remaining).</p>
      <p>If you already know the incoming governor, enter their name below to
      update all related records immediately.</p>
    `,
    suggestedName: "",
    suggestedDate: data.term_end,
    dismissKey: `transition_warning:${data.state}`,
    affectedStrings: AFFECTED_STRINGS,
  });
}

export function showGovernorChangeDetected(data: GovernorChangeData): void {
  const termEnd = data.term_ended ?? "unknown";
  const suggestedDate = data.term_ended
    ? (() => {
        const d = new Date(data.term_ended);
        d.setDate(d.getDate() + 1);
        return d.toISOString().slice(0, 10);
      })()
    : "";

  showGovernorUpdateModal({
    stateAbbr: data.state,
    stateName: data.state_name,
    currentGovernor: data.current_governor,
    headline: "New Governor Detected",
    headlineClass: "scraper-alert-title--info",
    contextHtml: `
      <p>A new <strong>${esc(data.state_name)}</strong> governor has been detected
      in press releases: <strong>"${esc(data.detected_name)}"</strong>
      (appeared in ${data.count}+ titles since ${esc(termEnd)}).</p>
      <p>Current config: <strong>${esc(data.current_governor)}</strong></p>
      <p>Confirm the name and start date below to update all related records.</p>
    `,
    suggestedName: data.detected_name,
    suggestedDate: suggestedDate,
    dismissKey: `governor_change:${data.state}`,
    affectedStrings: AFFECTED_STRINGS,
  });
}

export function showManualUpdateNeeded(data: ManualUpdateData): void {
  showGovernorUpdateModal({
    stateAbbr: data.state,
    stateName: data.state_name,
    currentGovernor: data.governor,
    headline: "Governor Update Required",
    headlineClass: "scraper-alert-title--warning",
    contextHtml: `
      <p><strong>${esc(data.state_name)}</strong> Governor <strong>${esc(data.governor)}</strong>'s
      term ended <strong>${data.days_overdue} days ago</strong>.</p>
      <p>No new governor has been automatically detected from press releases.
      Enter the new governor's information below to update all related records.</p>
    `,
    suggestedName: "",
    suggestedDate: data.term_end,
    dismissKey: `manual_update:${data.state}`,
    affectedStrings: AFFECTED_STRINGS,
  });
}

export function showFeedDeadAlert(data: FeedDeadData): void {
  const label = data.state_name || data.source || data.state || "Unknown";
  const abbr = data.state || data.source || "";
  const key = `feed_dead:${abbr || data.feed_url}`;
  if (getDismissed().has(key)) return;

  const isWaf = (data.reason || "").toLowerCase().includes("bot protection")
    || (data.reason || "").toLowerCase().includes("waf challenge");

  const content = document.createElement("div");
  content.className = "scraper-alert-content";
  content.innerHTML = `
    <h2 class="scraper-alert-title scraper-alert-title--error">
      ${isWaf ? "Feed Blocked by Bot Protection" : "Data Feed Down"}
    </h2>
    <div class="scraper-alert-body">
      <p><strong>Source:</strong> ${esc(label)}${abbr && abbr !== label ? ` (${esc(abbr)})` : ""}</p>
      <p><strong>Feed URL:</strong>
        <code class="scraper-alert-url">${esc(data.feed_url)}</code>
      </p>
      ${data.parse_mode ? `<p><strong>Mode:</strong> ${esc(data.parse_mode)}</p>` : ""}
      <p><strong>Issue:</strong> ${esc(data.reason)}</p>
      <p class="scraper-alert-note">
        ${isWaf
          ? `This source's website has bot protection that blocks automated
             requests. The scraper needs to be switched to browser-based mode
             to bypass this protection. No data will be collected from this
             source until this is resolved.`
          : `The RSS/data feed for this source is no longer responding. The feed
             URL may have changed after a website redesign. No new data will
             be collected from this source until the feed URL is updated or an
             alternative data source is configured.`
        }
      </p>
    </div>
  `;
  createModal(content, key);
}

function esc(s: string): string {
  const el = document.createElement("span");
  el.textContent = s;
  return el.innerHTML;
}
