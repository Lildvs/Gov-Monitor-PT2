import { describe, it, expect, vi, beforeEach } from "vitest";
import { GovWebSocket } from "../utils/websocket.js";

describe("GovWebSocket", () => {
  beforeEach(() => {
    vi.stubGlobal("WebSocket", vi.fn(() => ({
      onopen: null,
      onmessage: null,
      onclose: null,
      onerror: null,
      close: vi.fn(),
      readyState: 0,
    })));
  });

  it("creates instance with url", () => {
    const ws = new GovWebSocket("ws://localhost:8000/ws");
    expect(ws).toBeDefined();
  });

  it("subscribe returns unsubscribe function", () => {
    const ws = new GovWebSocket("ws://localhost:8000/ws");
    const unsub = ws.subscribe(() => {});
    expect(typeof unsub).toBe("function");
    unsub();
  });

  it("disconnect cleans up", () => {
    const ws = new GovWebSocket("ws://localhost:8000/ws");
    ws.disconnect();
  });
});
