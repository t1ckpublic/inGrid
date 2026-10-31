/* inGrid 扩展 — background service worker。
 * 两种直送模式：
 *   1) 页面直送：接收 content script 的页面源码，POST 到后端 /api/scans/page；
 *   2) 截图直送：滚动截取整页 → OffscreenCanvas 拼接长图 → 纵向切片 → POST 到
 *      /api/scans/images，后端走与手动上传图片相同的图片审查流水线。
 * 后端地址与 API Token 在扩展 popup 中配置（chrome.storage.sync）。
 * 多用户版本：送审任务按 Bearer Token 归属到对应用户；未配置令牌会得到 401。
 */
importScripts("capture-plan.js"); // CAPTURE_LIMITS / planCapture（纯函数，见该文件头部约束）

const DEFAULT_BACKEND = "http://localhost:18271";

/* 用户点了「终止」的标签页。captureSlices 每截一屏检查一次：命中就停在当前位置，
 * 已截好的切片照常提交（无限滚动页越往下越是推荐商品，没有审查价值）。
 * 每次「截图直送」开始时会清掉本标签页的标记，避免上一轮的终止误伤这一轮。 */
const abortedTabs = new Set();

async function config() {
  const { backendUrl, apiToken } = await chrome.storage.sync.get(["backendUrl", "apiToken"]);
  return {
    base: (backendUrl || DEFAULT_BACKEND).replace(/\/+$/, ""),
    token: (apiToken || "").trim(),
  };
}

/* ---------------- 页面直送 ---------------- */

async function sendPageScan(msg, base, token) {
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
  return resp.json();
}

/* ---------------- 截图直送 ---------------- */

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/* dataURL（captureVisibleTab 返回）→ Blob。service worker 无 DOM，不能走 <img>。 */
function dataUrlToBlob(dataUrl) {
  const comma = dataUrl.indexOf(",");
  const header = dataUrl.slice(0, comma);
  const mime = (header.match(/data:([^;]+)/) || [])[1] || "image/png";
  const binary = atob(dataUrl.slice(comma + 1));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return new Blob([bytes], { type: mime });
}

/* 让 content script 把页面滚到 y，并在下一帧后确认（忽略 content 未就绪等错误）。 */
function scrollTab(tabId, y) {
  return new Promise((resolve) => {
    chrome.tabs.sendMessage(tabId, { type: "capture-scroll", y }, () => {
      void chrome.runtime.lastError;
      resolve();
    });
  });
}

function reportProgress(tabId, text) {
  chrome.tabs.sendMessage(tabId, { type: "capture-progress", text }, () => {
    void chrome.runtime.lastError;
  });
}

/* 截取每一屏、按切片就地绘制、逐片转 JPEG。
 *
 * 不再先拼一张整页长图：整页长图在内存里要大几十到两百 MB（1600×32000×4B ≈ 205MB），
 * 低端机直接崩；改为「当前切片」按需创建、画满即转码释放，峰值只留一张切片
 * （1600×4000×4B ≈ 26MB）。band 与切片都按位置递增，画过的切片不会再被回头修改。
 *
 * 每截一屏前检查 abortedTabs：用户终止就跳出循环，已截好的切片照常返回，
 * 当前那片若没画满则裁到已绘制高度，不留一条白带。
 */
async function captureSlices(tab, metrics) {
  const plan = planCapture(metrics);
  const slice = CAPTURE_LIMITS.sliceHeight;
  const slices = [];
  let tile = null;
  let tileCtx = null;
  let tileIndex = -1;
  let drawnBottom = 0; // 当前片已绘制到的高度，用于中止时裁掉白尾
  let stopped = false;

  async function flushTile(cropHeight) {
    if (!tile) return;
    let out = tile;
    if (cropHeight > 0 && cropHeight < tile.height) {
      out = new OffscreenCanvas(tile.width, cropHeight);
      const ctx = out.getContext("2d");
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, out.width, out.height);
      ctx.drawImage(tile, 0, 0);
    }
    slices.push(await out.convertToBlob({ type: "image/jpeg", quality: 0.85 }));
    tile = null;
    tileCtx = null;
    tileIndex = -1;
    drawnBottom = 0;
  }

  try {
    for (let i = 0; i < plan.bands.length; i++) {
      if (abortedTabs.has(tab.id)) { stopped = true; break; }
      const band = plan.bands[i];
      reportProgress(tab.id, "滚动截图 " + (i + 1) + "/" + plan.bands.length + "…");
      await scrollTab(tab.id, band.scrollY);
      // captureVisibleTab 每秒最多 2 次（Chrome 硬限制），间隔取自 CAPTURE_LIMITS。
      await sleep(CAPTURE_LIMITS.shotIntervalMs);
      const shotUrl = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "png" });
      const bitmap = await createImageBitmap(dataUrlToBlob(shotUrl));

      // 截图为设备像素：用实际位图高度 / CSS 视口高度得到真实缩放比，避免 dpr 假设出错。
      const scale = bitmap.height / Math.max(1, metrics.viewportHeight);
      const bandTop = Math.round(band.cropTop * scale);

      for (const seg of sliceSegments(plan, band)) {
        if (seg.index !== tileIndex) {
          await flushTile(0); // 越过切片边界：上一片已画满，转码后即可释放
          tileIndex = seg.index;
          const height = Math.min(slice, plan.outHeight - seg.index * slice);
          tile = new OffscreenCanvas(plan.outWidth, Math.max(1, height));
          tileCtx = tile.getContext("2d");
          tileCtx.fillStyle = "#ffffff"; // 页面留白处统一到白底，避免 JPEG 出黑边
          tileCtx.fillRect(0, 0, tile.width, tile.height);
        }
        // seg 以输出像素计量：除回 ratio 得 CSS 像素，再乘 scale 得源图像素
        const srcOffset = Math.round((seg.offset / plan.ratio) * scale);
        const srcHeight = Math.max(1, Math.round((seg.height / plan.ratio) * scale));
        tileCtx.drawImage(bitmap, 0, bandTop + srcOffset, bitmap.width, srcHeight,
                          0, seg.localY, plan.outWidth, seg.height);
        drawnBottom = Math.max(drawnBottom, seg.localY + seg.height);
      }
      bitmap.close();
    }
    await flushTile(stopped ? drawnBottom : 0);
  } finally {
    abortedTabs.delete(tab.id);
  }
  return { plan: plan, slices: slices, stopped: stopped };
}

async function sendImageScan(tab, msg, base, token) {
  const { plan, slices, stopped } = await captureSlices(tab, msg.metrics);
  const meta = msg.meta || {};
  const form = new FormData();
  slices.forEach((blob, i) => form.append("files", blob, "shot-" + (i + 1) + ".jpg"));
  form.append("productName", String(meta.title || "").slice(0, 200));
  form.append("brand", "");
  form.append("description", String(meta.url || "").slice(0, 10000));
  form.append("platform", String(meta.platform || "Amazon").slice(0, 80));

  const resp = await fetch(base + "/api/scans/images", {
    method: "POST",
    headers: { "Authorization": "Bearer " + token }, // 不设 Content-Type，交给浏览器生成 boundary
    body: form,
  });
  if (!resp.ok) {
    if (resp.status === 401) throw new Error("Token 无效或已撤销，请重新配置");
    if (resp.status === 413) throw new Error("截图体积超出后端限制，请缩短页面后重试");
    const detail = await resp.text().catch(() => "");
    throw new Error("HTTP " + resp.status + (detail ? " · " + detail.slice(0, 120) : ""));
  }
  const task = await resp.json();
  task.__truncated = plan.truncated || stopped;
  return task;
}

/* ---------------- 消息分发 ---------------- */

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  // 用户的「终止」：只登记标记，由 captureSlices 在下一屏前收手（同步处理，无需响应）
  if (msg && msg.type === "capture-abort") {
    if (sender.tab) abortedTabs.add(sender.tab.id);
    return false;
  }
  if (!msg || (msg.type !== "scan-page" && msg.type !== "capture-shot")) return false;
  const tab = sender.tab;
  (async () => {
    try {
      // 新一次送审开始：清掉上一轮遗留的终止标记，避免误伤这一次
      if (tab) abortedTabs.delete(tab.id);
      const { base, token } = await config();
      if (!token) {
        throw new Error("未配置 API Token — 点击扩展图标，在弹窗中粘贴控制台生成的 Token");
      }
      if (msg.type === "capture-shot" && !tab) {
        throw new Error("无法定位当前标签页，请刷新页面后重试");
      }
      const task = msg.type === "capture-shot"
        ? await sendImageScan(tab, msg, base, token)
        : await sendPageScan(msg, base, token);
      sendResponse({
        ok: true,
        taskId: task.id,
        truncated: !!task.__truncated,
        reportUrl: base + "/pages/report-detail.html?id=" + encodeURIComponent(task.id),
      });
    } catch (err) {
      sendResponse({ ok: false, error: String((err && err.message) || err) });
    }
  })();
  return true; // 异步 sendResponse
});
