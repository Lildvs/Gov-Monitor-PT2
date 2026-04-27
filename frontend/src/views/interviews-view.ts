import { fetchInterviews, fetchInterviewsCount } from "../api/endpoints.js";
import { applyEventDate, formatDate, truncate } from "../utils/format.js";
import type { Interview } from "../types/api.js";

const PAGE_SIZE = 100;

function sortInterviewsNewestFirst(items: Interview[]): void {
  items.sort((a, b) => {
    const da = a.interview_date ?? a.created_at;
    const db = b.interview_date ?? b.created_at;
    return new Date(db).getTime() - new Date(da).getTime();
  });
}

function buildTimelineItem(item: Interview): HTMLElement {
  const wrap = document.createElement("div");
  wrap.className = "timeline__item";

  const marker = document.createElement("div");
  marker.className = "timeline__marker";

  const dateDiv = document.createElement("div");
  dateDiv.className = "timeline__date";
  // Primary date = real interview/airing date; fallback = first-uploaded (created_at)
  applyEventDate(dateDiv, item.interview_date, item.created_at);

  const dot = document.createElement("div");
  dot.className = "timeline__dot";

  const line = document.createElement("div");
  line.className = "timeline__line";

  marker.append(dateDiv, dot, line);

  const url = item.transcript_url ?? item.video_url;

  const content = document.createElement("div");
  content.className = "timeline__content";
  if (url) {
    content.classList.add("timeline__content--linked");
  }

  const titleRow = document.createElement("div");
  titleRow.className = "timeline__title";
  titleRow.textContent = truncate(item.title, 140);
  content.appendChild(titleRow);

  if (item.summary) {
    const sum = document.createElement("div");
    sum.className = "timeline__summary";
    sum.textContent = truncate(item.summary, 220);
    content.appendChild(sum);
  }

  const meta = document.createElement("div");
  meta.className = "timeline__meta";

  if (item.source) {
    const sourceSpan = document.createElement("span");
    sourceSpan.textContent = item.source;
    meta.appendChild(sourceSpan);
  }

  if (item.video_url && item.transcript_url) {
    const fmtSpan = document.createElement("span");
    fmtSpan.textContent = "Video + Transcript";
    meta.appendChild(fmtSpan);
  } else if (item.video_url) {
    const fmtSpan = document.createElement("span");
    fmtSpan.textContent = "Video";
    meta.appendChild(fmtSpan);
  } else if (item.transcript_url) {
    const fmtSpan = document.createElement("span");
    fmtSpan.textContent = "Transcript";
    meta.appendChild(fmtSpan);
  }

  // Surface the upload (ingest) date alongside the publish date so users can
  // see when each item was first captured by the dashboard.
  const addedSpan = document.createElement("span");
  addedSpan.textContent = `Added ${formatDate(item.created_at)}`;
  meta.appendChild(addedSpan);

  content.appendChild(meta);

  if (url) {
    const link = document.createElement("a");
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = item.transcript_url ? "Open Transcript \u2197" : "Watch Video \u2197";
    link.style.cssText =
      "display:inline-flex;align-items:center;gap:4px;color:var(--color-info);font-size:11px;text-decoration:none;margin-top:6px;font-family:var(--font-mono)";
    content.appendChild(link);

    content.addEventListener("click", (e) => {
      if ((e.target as HTMLElement).tagName === "A") return;
      window.open(url, "_blank", "noopener");
    });
  }

  wrap.append(marker, content);
  return wrap;
}

export async function renderInterviewsView(container: HTMLElement): Promise<void> {
  container.replaceChildren();
  const initialLoading = document.createElement("div");
  initialLoading.className = "loading";
  initialLoading.textContent = "Loading testimonies\u2026";
  container.appendChild(initialLoading);

  let items: Interview[] = [];
  let totalCount = 0;
  let offset = 0;
  let hasMore = true;

  try {
    const [batch, countResp] = await Promise.all([
      fetchInterviews({ limit: PAGE_SIZE, offset: 0 }),
      fetchInterviewsCount(),
    ]);
    items = batch;
    totalCount = countResp.total;
    offset = items.length;
    hasMore = offset < totalCount;
  } catch {
    /* empty */
  }

  sortInterviewsNewestFirst(items);

  container.replaceChildren();

  const header = document.createElement("div");
  header.className = "view-header";
  const titleEl = document.createElement("div");
  titleEl.className = "view-header__title";
  titleEl.textContent = "Testimonies";
  const countEl = document.createElement("span");
  countEl.className = "view-header__count";
  header.append(titleEl, countEl);
  container.appendChild(header);

  function updateCountLabel(): void {
    if (totalCount > offset) {
      countEl.textContent = `Showing ${offset} of ${totalCount.toLocaleString()}`;
    } else {
      countEl.textContent = `${offset.toLocaleString()} entries`;
    }
  }
  updateCountLabel();

  if (items.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty";
    const icon = document.createElement("div");
    icon.className = "empty__icon";
    icon.textContent = "\u{1F3A4}";
    const text = document.createElement("div");
    text.className = "empty__text";
    text.textContent = "No testimonies found";
    empty.append(icon, text);
    container.appendChild(empty);
    return;
  }

  const timeline = document.createElement("div");
  timeline.className = "timeline timeline--testimonies";

  for (const it of items) {
    timeline.appendChild(buildTimelineItem(it));
  }

  container.appendChild(timeline);

  if (hasMore) {
    const loadMoreBtn = document.createElement("button");
    loadMoreBtn.className = "jdp-load-more";
    loadMoreBtn.textContent = "Load more testimonies";
    container.appendChild(loadMoreBtn);

    loadMoreBtn.addEventListener("click", async () => {
      loadMoreBtn.disabled = true;
      loadMoreBtn.textContent = "Loading\u2026";

      try {
        const batch = await fetchInterviews({ limit: PAGE_SIZE, offset });
        sortInterviewsNewestFirst(batch);
        offset += batch.length;
        hasMore = batch.length >= PAGE_SIZE && offset < totalCount;

        for (const it of batch) {
          timeline.appendChild(buildTimelineItem(it));
        }

        updateCountLabel();

        if (!hasMore) {
          loadMoreBtn.remove();
        } else {
          loadMoreBtn.disabled = false;
          loadMoreBtn.textContent = "Load more testimonies";
        }
      } catch {
        loadMoreBtn.disabled = false;
        loadMoreBtn.textContent = "Failed \u2014 tap to retry";
      }
    });
  }
}
