/* inGrid 扩展 — background service worker。
 * 页面直送：接收 content script 滚动加载后采集的页面源码，POST /api/scans/unified。
 *   后端从页面源码中提取商品图片，按用户已配置的模型自动决定审查方式：
 *   有视觉模型 → 图片送视觉模型 + OCR 图片文字送语言模型（双重检测）+ 网站文字送语言模型；
 *   只有语言模型 → OCR 图片文字送语言模型 + 网站文字送语言模型；
 *   无模型 → 内置规则库文字匹配。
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

/* 当前用户配置的模型决定扫描方式（vision / llm / rules），由后端判定；仅用于结果提示。 */
async function fetchScanMode(base, token) {
  const resp = await fetch(base + "/api/scans/mode", {
    headers: { "Authorization": "Bearer " + token },
  });
  if (!resp.ok) {
    if (resp.status === 401) throw new Error("Token 无效或已撤销，请重新配置");
    const detail = await resp.text().catch(() => "");
    throw new Error("HTTP " + resp.status + (detail ? " · " + detail.slice(0, 120) : ""));
  }
  return resp.json();
}

/* ---------------- 页面直送 ---------------- */

async function sendUnifiedScan(tab, msg, base, token) {
  const mode = await fetchScanMode(base, token);
  const meta = msg.meta || {};
  const form = new FormData();
  form.append("url", String(msg.url || meta.url || ""));
  // 页面源码以文件部件发送：普通文本字段受后端 multipart 1MB 上限约束，Blob 文件部件不受此限
  form.append("html", new Blob([String(msg.html || "")], { type: "text/html" }), "page.html");
  form.append("productName", String(meta.title || "").slice(0, 200));
  form.append("brand", "");
  form.append("description", String(meta.url || "").slice(0, 10000));
  form.append("platform", String(meta.platform || "Amazon").slice(0, 80));

  const resp = await fetch(base + "/api/scans/unified", {
    method: "POST",
    headers: { "Authorization": "Bearer " + token }, // 不设 Content-Type，交给浏览器生成 boundary
    body: form,
  });
  if (!resp.ok) {
    if (resp.status === 401) throw new Error("Token 无效或已撤销，请重新配置");
    if (resp.status === 413) throw new Error("提交体积超出后端限制，请缩短页面后重试");
    const detail = await resp.text().catch(() => "");
    throw new Error("HTTP " + resp.status + (detail ? " · " + detail.slice(0, 120) : ""));
  }
  const task = await resp.json();
  task.__mode = mode.mode;
  return task;
}

/* ---------------- 消息分发 ---------------- */

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || msg.type !== "scan-unified") return false;
  const tab = sender.tab;
  (async () => {
    try {
      const { base, token } = await config();
      if (!token) {
        throw new Error("未配置 API Token — 点击扩展图标，在弹窗中粘贴控制台生成的 Token");
      }
      const task = await sendUnifiedScan(tab, msg, base, token);
      sendResponse({
        ok: true,
        taskId: task.id,
        mode: task.__mode,
        reportUrl: base + "/pages/report-detail.html?id=" + encodeURIComponent(task.id),
      });
    } catch (err) {
      sendResponse({ ok: false, error: String((err && err.message) || err) });
    }
  })();
  return true; // 异步 sendResponse
});
