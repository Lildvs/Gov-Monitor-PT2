export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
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
