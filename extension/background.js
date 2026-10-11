/* Compliance Scanner 扩展 — background service worker。
 * 接收 content script 的页面源码，POST 到后端 /api/scans/page。
 * 后端地址默认 localhost:8080，可在扩展 popup 中修改（chrome.storage.sync）。
 */
const DEFAULT_BACKEND = "http://localhost:18271";

async function backendBase() {
  const { backendUrl } = await chrome.storage.sync.get("backendUrl");
  return (backendUrl || DEFAULT_BACKEND).replace(/\/+$/, "");
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || msg.type !== "scan-page") return false;
  (async () => {
    try {
      const base = await backendBase();
      const resp = await fetch(base + "/api/scans/page", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: msg.url, html: msg.html }),
      });
      if (!resp.ok) {
        const detail = await resp.text().catch(() => "");
        throw new Error("HTTP " + resp.status + (detail ? " · " + detail.slice(0, 120) : ""));
      }
      const task = await resp.json();
      sendResponse({
        ok: true,
        taskId: task.id,
        reportUrl: base + "/pages/report-detail.html?id=" + encodeURIComponent(task.id),
      });
    } catch (err) {
      sendResponse({ ok: false, error: String((err && err.message) || err) });
    }
  })();
  return true; // 异步 sendResponse
});
