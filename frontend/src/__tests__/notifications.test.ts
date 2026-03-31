import { describe, it, expect, beforeEach, vi } from "vitest";
import { initNotifications, showNotification } from "../components/notifications.js";

describe("notifications", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
    vi.useFakeTimers();
  });

  it("initNotifications creates banner element", () => {
    initNotifications();
    const banner = document.querySelector(".notification-banner");
    expect(banner).not.toBeNull();
  });

  it("showNotification adds a notification element", () => {
    initNotifications();
    showNotification({ type: "data_update", source: "congress_gov", count: 5 });

    const notification = document.querySelector(".notification");
    expect(notification).not.toBeNull();
    expect(notification?.textContent).toContain("congress_gov");
    expect(notification?.textContent).toContain("data_update");
    expect(notification?.textContent).toContain("5");
  });

  it("notification is removed after timeout", () => {
    initNotifications();
    showNotification({ type: "data_update", source: "test" });

    expect(document.querySelectorAll(".notification").length).toBe(1);

    vi.advanceTimersByTime(6000);
    expect(document.querySelectorAll(".notification").length).toBe(0);
  });
});
