/* inGrid 扩展 — background service worker。
 * 接收 content script 的页面源码，POST 到后端 /api/scans/page。
 * 后端地址与 API Token 在扩展 popup 中配置（chrome.storage.sync）。
 * 多用户版本：送审任务按 Bearer Token 归属到对应用户；未配置令牌会得到 401。
 */
const DEFAULT_BACKEND = "http://localhost:18271";

async function config() {
  const { backendUrl, apiToken } = await chrome.storage.sync.get(["backendUrl", "apiToken"]);
  return {
    base: (backendUrl || DEFAULT_BACKEND).replace(/\/+$/, ""),
    token: (apiToken || "").trim(),
  };
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || msg.type !== "scan-page") return false;
  (async () => {
    try {
      const { base, token } = await config();
      if (!token) {
        throw new Error("未配置 API Token — 点击扩展图标，在弹窗中粘贴控制台生成的 Token");
      }
      const resp = await fetch(base + "/api/scans/page", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Authorization": "Bearer " + token,
        },
        body: JSON.stringify({ url: msg.url, html: msg.html }),
      });
      if (!resp.ok) {
        if (resp.status === 401) throw new Error("Token 无效或已撤销，请重新配置");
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
