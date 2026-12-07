// Installed-PWA detection → a root class (html.pwa): CSS keys installed-app-only ergonomics off
// the CLASS, not the media query directly, because headless Chromium can't emulate
// display-mode — this makes the standalone layout drivable by the agent's eye (console-shot
// --standalone forces the class) while production derives it from the real media state.
if (window.matchMedia?.("(display-mode: standalone)").matches) {
  document.documentElement.classList.add("pwa");
}
// Web-console push plumbing: (re)register the service worker at boot so a subscribed device
// picks up sw.js updates on every visit — NOT only when the bell is touched. Browsers only: the
// desktop shell notifies through the OS, and jsdom/older browsers simply skip. Registration is
// idempotent; failures are non-fatal chrome.
if (!inShell() && "serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}
import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import { syncClock } from "./api";
import { initTheme } from "./theme";
import { inShell } from "./transport";

// Theme boot — index.html's inline script already stamped data-theme pre-paint; this re-applies
// through the module (same resolution), registers the OS-scheme listener, and points the
// theme-color metas at the active chassis.
initTheme();

// The clock is set before the first render: under a sample pack the server pins "now" to the
// moment the pack describes, and a widget that stamped its first fetch with the browser's time
// would read months stale once the pin arrived. A server that cannot answer leaves the real clock.
void syncClock().finally(() => {
  ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
    <React.StrictMode>
      <App />
    </React.StrictMode>,
  );
});
