import { describe, it, expect, beforeEach } from "vitest";
import { renderHeader, setWsStatus } from "../components/header.js";

describe("renderHeader", () => {
  let container: HTMLElement;

  beforeEach(() => {
    container = document.createElement("div");
    renderHeader(container);
  });

  it("renders header with title", () => {
    const title = container.querySelector(".header__title");
    expect(title?.textContent).toBe("GOV DASHBOARD");
  });

  it("renders ws status indicator", () => {
    const dot = container.querySelector("#ws-indicator");
    expect(dot).not.toBeNull();
  });

  it("renders ws status label", () => {
    const label = container.querySelector("#ws-status");
    expect(label?.textContent).toBe("CONNECTING");
  });
});

describe("setWsStatus", () => {
  beforeEach(() => {
    const container = document.createElement("div");
    container.innerHTML = `
      <div id="ws-indicator" style="background: red"></div>
      <span id="ws-status">CONNECTING</span>
    `;
    document.body.appendChild(container);
  });

  it("sets connected status", () => {
    setWsStatus(true);
    const label = document.getElementById("ws-status");
    expect(label?.textContent).toBe("LIVE");
  });

  it("sets disconnected status", () => {
    setWsStatus(false);
    const label = document.getElementById("ws-status");
    expect(label?.textContent).toBe("OFFLINE");
  });
});
