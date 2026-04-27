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

  const sourceDiv = document.createElement("div");
  sourceDiv.className = "notification__source";
  sourceDiv.textContent = msg.source;

  const infoDiv = document.createElement("div");
  infoDiv.textContent = msg.count ? `${msg.type} (${msg.count} new)` : msg.type;

  el.append(sourceDiv, infoDiv);

  banner.appendChild(el);

  setTimeout(() => el.remove(), 5000);
}
