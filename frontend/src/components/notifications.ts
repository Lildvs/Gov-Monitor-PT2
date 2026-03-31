import type { WsMessage } from "../types/api.js";

let banner: HTMLElement | null = null;

export function initNotifications(): void {
  banner = document.createElement("div");
  banner.className = "notification-banner";
  document.body.appendChild(banner);
}

export function showNotification(msg: WsMessage): void {
  if (!banner) return;

  const el = document.createElement("div");
  el.className = "notification";
  el.innerHTML = `
    <div class="notification__source">${msg.source}</div>
    <div>${msg.type}${msg.count ? ` (${msg.count} new)` : ""}</div>
  `;

  banner.appendChild(el);

  setTimeout(() => el.remove(), 5000);
}
