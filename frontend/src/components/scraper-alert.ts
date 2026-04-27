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

function strong(text: string): HTMLElement {
  const el = document.createElement("strong");
  el.textContent = text;
  return el;
}

function labeledPara(label: string, value: string): HTMLParagraphElement {
  const p = document.createElement("p");
  p.append(strong(`${label}:`), " ", value);
  return p;
}

export function showScraperAlert(data: ScraperAlertData): void {
  const key = `scraper_alert:${data.source}`;
  if (getDismissed().has(key)) return;

  const content = document.createElement("div");
  content.className = "scraper-alert-content";

  const h2 = document.createElement("h2");
  h2.className = "scraper-alert-title scraper-alert-title--error";
  h2.textContent = "Scraper Broken";

  const body = document.createElement("div");
  body.className = "scraper-alert-body";

  body.append(
    labeledPara("Source", data.source),
    labeledPara("State", data.state),
    labeledPara("Reason", data.reason),
    labeledPara("Consecutive Failures", String(data.failures)),
  );

  if (data.broken_since) {
    body.appendChild(labeledPara("Broken Since", data.broken_since));
  }

  const note = document.createElement("p");
  note.className = "scraper-alert-note";
  note.textContent =
    `The scraper has failed ${data.failures} consecutive times and has been ` +
    "marked as broken. Data from this source will not be updated until the " +
    "issue is resolved. The system will automatically recover when the site " +
    "becomes reachable again.";
  body.appendChild(note);

  content.append(h2, body);
  createModal(content, key);
}

export function showScraperRecovery(data: { state: string; state_name: string; source: string }): void {
  removeModal();

  const content = document.createElement("div");
  content.className = "scraper-alert-content";

  const h2 = document.createElement("h2");
  h2.className = "scraper-alert-title scraper-alert-title--success";
  h2.textContent = "Scraper Recovered";

  const body = document.createElement("div");
  body.className = "scraper-alert-body";

  const p1 = document.createElement("p");
  p1.append(strong(`${data.state_name} (${data.state})`), " scraper has recovered.");

  const p2 = document.createElement("p");
  p2.textContent = "A full reconciliation is running to backfill any data missed during the outage.";

  body.append(p1, p2);
  content.append(h2, body);

  createModal(content);
  setTimeout(removeModal, 8000);
}

interface GovernorUpdateModalArgs {
  stateAbbr: string;
  stateName: string;
  currentGovernor: string;
  headline: string;
  headlineClass: string;
  contextEl: DocumentFragment;
  suggestedName: string;
  suggestedDate: string;
  dismissKey: string;
  affectedStrings: string[];
}

function showGovernorUpdateModal(args: GovernorUpdateModalArgs): void {
  if (getDismissed().has(args.dismissKey)) return;

  const content = document.createElement("div");
  content.className = "scraper-alert-content";

  const h2 = document.createElement("h2");
  h2.className = `scraper-alert-title ${args.headlineClass}`;
  h2.textContent = args.headline;

  const body = document.createElement("div");
  body.className = "scraper-alert-body";

  body.appendChild(args.contextEl);

  const affectedDiv = document.createElement("div");
  affectedDiv.className = "scraper-alert-affected";
  const affectedLabel = document.createElement("p");
  affectedLabel.className = "scraper-alert-affected__label";
  affectedLabel.textContent = "Confirming will update the following:";
  const affectedUl = document.createElement("ul");
  affectedUl.className = "scraper-alert-affected__list";
  for (const s of args.affectedStrings) {
    const li = document.createElement("li");
    li.textContent = s;
    affectedUl.appendChild(li);
  }
  affectedDiv.append(affectedLabel, affectedUl);
  body.appendChild(affectedDiv);

  const formDiv = document.createElement("div");
  formDiv.className = "scraper-alert-form";

  const nameLabel = document.createElement("label");
  nameLabel.append("New Governor Full Name:");
  const nameInput = document.createElement("input");
  nameInput.type = "text";
  nameInput.id = "gov-confirm-name";
  nameInput.value = args.suggestedName;
  nameInput.placeholder = "e.g. Jane A. Smith";
  nameLabel.appendChild(nameInput);

  const dateLabel = document.createElement("label");
  dateLabel.append("Start Date:");
  const dateInput = document.createElement("input");
  dateInput.type = "date";
  dateInput.id = "gov-confirm-date";
  dateInput.value = args.suggestedDate;
  dateLabel.appendChild(dateInput);

  const actionsDiv = document.createElement("div");
  actionsDiv.className = "scraper-alert-actions";
  const confirmBtn = document.createElement("button");
  confirmBtn.id = "gov-confirm-btn";
  confirmBtn.className = "btn btn--primary";
  confirmBtn.textContent = "Confirm & Update";
  const dismissBtn = document.createElement("button");
  dismissBtn.id = "gov-dismiss-btn";
  dismissBtn.className = "btn btn--secondary";
  dismissBtn.textContent = "Dismiss";
  actionsDiv.append(confirmBtn, dismissBtn);

  formDiv.append(nameLabel, dateLabel, actionsDiv);
  body.appendChild(formDiv);

  content.append(h2, body);
  createModal(content, args.dismissKey, true);

  function showFormStatus(message: string, isError: boolean): void {
    let statusEl = content.querySelector<HTMLElement>(".gov-form-status");
    if (!statusEl) {
      statusEl = document.createElement("p");
      statusEl.className = "gov-form-status";
      formDiv.appendChild(statusEl);
    }
    statusEl.textContent = message;
    statusEl.style.color = isError ? "#dc3545" : "#28a745";
    statusEl.style.fontWeight = "600";
    statusEl.style.marginTop = "8px";
  }

  confirmBtn.addEventListener("click", async () => {
    const fullName = nameInput.value.trim();
    const startDate = dateInput.value;

    if (!fullName) {
      showFormStatus("Please enter the governor's full name.", true);
      nameInput.focus();
      return;
    }
    if (!startDate) {
      showFormStatus("Please select a start date.", true);
      dateInput.focus();
      return;
    }

    confirmBtn.disabled = true;
    confirmBtn.textContent = "Saving\u2026";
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
      confirmBtn.disabled = false;
      confirmBtn.textContent = "Retry";
    }
  });

  dismissBtn.addEventListener("click", () => {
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
  const contextEl = document.createDocumentFragment();
  const p1 = document.createElement("p");
  p1.append(
    strong(data.state_name), " Governor ", strong(data.governor),
    "'s term ends ", strong(data.term_end),
    ` (${data.days_remaining} days remaining).`,
  );
  const p2 = document.createElement("p");
  p2.textContent =
    "If you already know the incoming governor, enter their name below to " +
    "update all related records immediately.";
  contextEl.append(p1, p2);

  showGovernorUpdateModal({
    stateAbbr: data.state,
    stateName: data.state_name,
    currentGovernor: data.governor,
    headline: "Governor Term Ending",
    headlineClass: "scraper-alert-title--warning",
    contextEl,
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

  const contextEl = document.createDocumentFragment();
  const p1 = document.createElement("p");
  p1.append(
    "A new ", strong(data.state_name),
    " governor has been detected in press releases: ",
    strong(`"${data.detected_name}"`),
    ` (appeared in ${data.count}+ titles since ${termEnd}).`,
  );
  const p2 = document.createElement("p");
  p2.append("Current config: ", strong(data.current_governor));
  const p3 = document.createElement("p");
  p3.textContent = "Confirm the name and start date below to update all related records.";
  contextEl.append(p1, p2, p3);

  showGovernorUpdateModal({
    stateAbbr: data.state,
    stateName: data.state_name,
    currentGovernor: data.current_governor,
    headline: "New Governor Detected",
    headlineClass: "scraper-alert-title--info",
    contextEl,
    suggestedName: data.detected_name,
    suggestedDate: suggestedDate,
    dismissKey: `governor_change:${data.state}`,
    affectedStrings: AFFECTED_STRINGS,
  });
}

export function showManualUpdateNeeded(data: ManualUpdateData): void {
  const contextEl = document.createDocumentFragment();
  const p1 = document.createElement("p");
  p1.append(
    strong(data.state_name), " Governor ", strong(data.governor),
    "'s term ended ", strong(`${data.days_overdue} days ago`), ".",
  );
  const p2 = document.createElement("p");
  p2.textContent =
    "No new governor has been automatically detected from press releases. " +
    "Enter the new governor's information below to update all related records.";
  contextEl.append(p1, p2);

  showGovernorUpdateModal({
    stateAbbr: data.state,
    stateName: data.state_name,
    currentGovernor: data.governor,
    headline: "Governor Update Required",
    headlineClass: "scraper-alert-title--warning",
    contextEl,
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

  const h2 = document.createElement("h2");
  h2.className = "scraper-alert-title scraper-alert-title--error";
  h2.textContent = isWaf ? "Feed Blocked by Bot Protection" : "Data Feed Down";

  const body = document.createElement("div");
  body.className = "scraper-alert-body";

  const pSource = document.createElement("p");
  pSource.append(strong("Source:"), " ", label);
  if (abbr && abbr !== label) {
    pSource.append(` (${abbr})`);
  }

  const pFeed = document.createElement("p");
  pFeed.append(strong("Feed URL:"), " ");
  const codeFeed = document.createElement("code");
  codeFeed.className = "scraper-alert-url";
  codeFeed.textContent = data.feed_url;
  pFeed.appendChild(codeFeed);

  body.append(pSource, pFeed);

  if (data.parse_mode) {
    body.appendChild(labeledPara("Mode", data.parse_mode));
  }

  body.appendChild(labeledPara("Issue", data.reason));

  const note = document.createElement("p");
  note.className = "scraper-alert-note";
  note.textContent = isWaf
    ? "This source's website has bot protection that blocks automated " +
      "requests. The scraper needs to be switched to browser-based mode " +
      "to bypass this protection. No data will be collected from this " +
      "source until this is resolved."
    : "The RSS/data feed for this source is no longer responding. The feed " +
      "URL may have changed after a website redesign. No new data will " +
      "be collected from this source until the feed URL is updated or an " +
      "alternative data source is configured.";
  body.appendChild(note);

  content.append(h2, body);
  createModal(content, key);
}
