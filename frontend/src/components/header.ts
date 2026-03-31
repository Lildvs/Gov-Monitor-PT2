export function renderHeader(container: HTMLElement): void {
  container.innerHTML = `
    <div class="header">
      <div class="header__title">GOV DASHBOARD</div>
      <div class="header__status">
        <div class="header__dot" id="ws-indicator"></div>
        <span id="ws-status">CONNECTING</span>
      </div>
    </div>
  `;
}

export function setWsStatus(connected: boolean): void {
  const dot = document.getElementById("ws-indicator");
  const label = document.getElementById("ws-status");
  if (dot) {
    dot.style.background = connected ? "var(--color-active)" : "var(--color-error)";
    dot.style.boxShadow = `var(--glow-spread) ${connected ? "var(--color-active)" : "var(--color-error)"}`;
  }
  if (label) {
    label.textContent = connected ? "LIVE" : "OFFLINE";
  }
}
