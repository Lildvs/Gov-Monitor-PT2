export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

export interface EventDate {
  text: string;
  isFallback: boolean;
  tooltip: string;
}

const FALLBACK_TOOLTIP =
  "Approximate — source did not expose a real action date, so the date below is when this dashboard first scraped the record.";

export function resolveEventDate(
  actual: string | null | undefined,
  fallback: string | null | undefined,
): EventDate {
  if (actual) {
    return {
      text: formatDate(actual),
      isFallback: false,
      tooltip: "Date as reported by the source.",
    };
  }
  if (!fallback) {
    return { text: "—", isFallback: false, tooltip: "" };
  }
  return {
    text: `\u2248 ${formatDate(fallback)}`,
    isFallback: true,
    tooltip: FALLBACK_TOOLTIP,
  };
}

export function applyEventDate(
  el: HTMLElement,
  actual: string | null | undefined,
  fallback: string | null | undefined,
): void {
  const ev = resolveEventDate(actual, fallback);
  el.textContent = ev.text;
  if (ev.tooltip) el.title = ev.tooltip;
  el.classList.toggle("timeline__date--fallback", ev.isFallback);
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatCents(cents: number | null | undefined): string {
  if (cents == null) return "—";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(cents / 100);
}

export function truncate(text: string | null | undefined, max: number = 200): string {
  if (!text) return "";
  return text.length > max ? text.slice(0, max) + "…" : text;
}

export function statusColor(status: string): string {
  const lower = status.toLowerCase();
  if (lower.includes("active") || lower.includes("signed") || lower.includes("enacted"))
    return "var(--color-active)";
  if (lower.includes("pending") || lower.includes("introduced"))
    return "var(--color-pending)";
  if (lower.includes("vetoed") || lower.includes("rejected") || lower.includes("dead"))
    return "var(--color-error)";
  return "var(--color-neutral)";
}
