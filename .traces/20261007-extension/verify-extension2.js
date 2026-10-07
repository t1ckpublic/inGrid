/* 扩展逻辑仿真验证（Chrome stable 已忽略 --load-extension，改为页面内仿真）：
 * - polyfill chrome.runtime.sendMessage → 真实 POST 后端 /api/scans/page
 * - 注入 content.js → 悬浮按钮出现 → 点击 → toast 显示任务号（走后端真实流水线）
 * - search.html 注入 marker 标记 → 「已安装」状态卡
 */
const puppeteer = require('puppeteer-core');
const fs = require('fs');
const path = require('path');
const ROOT = path.resolve(__dirname, '..');
const SHOTS = path.join(ROOT, '.traces', '20261007-extension');

const POLYFILL = `
window.chrome = { runtime: {
  getManifest: () => ({ version: '1.0.0' }),
  lastError: null,
  sendMessage: (msg, cb) => {
    fetch('http://localhost:8080/api/scans/page', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: msg.url, html: msg.html }),
    }).then(r => r.json().then(t => cb({ ok: r.ok, taskId: t.id,
      reportUrl: 'http://localhost:8080/pages/report-detail.html?id=' + t.id })))
      .catch(e => cb({ ok: false, error: String(e) }));
  },
}};
`;

(async () => {
  const browser = await puppeteer.launch({
    executablePath: 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    headless: true,
    defaultViewport: { width: 1360, height: 900 },
  });

  // ---- 1) demo 商品页：悬浮按钮 + 点击送审 ----
  const page = await browser.newPage();
  await page.evaluateOnNewDocument(POLYFILL);
  await page.goto('http://localhost:8080/demo/product.html', { waitUntil: 'networkidle0' });
  await page.evaluate(fs.readFileSync(path.join(ROOT, 'extension', 'content.js'), 'utf8'));
  await page.waitForSelector('#cp-scan-host', { timeout: 5000 });
  await page.screenshot({ path: path.join(SHOTS, 'sim-btn.png') });
  console.log('floating button injected: YES');

  await page.evaluate(() => {
    document.getElementById('cp-scan-host').shadowRoot.querySelector('.btn').click();
  });
  await page.waitForFunction(() => {
    const t = document.getElementById('cp-scan-host').shadowRoot.querySelector('.toast');
    return t.classList.contains('show') && /SCAN-/.test(t.textContent);
  }, { timeout: 20000 });
  const toastText = await page.evaluate(() =>
    document.getElementById('cp-scan-host').shadowRoot.querySelector('.toast').textContent);
  console.log('toast after click:', toastText.trim().replace(/\s+/g, ' '));
  await page.screenshot({ path: path.join(SHOTS, 'sim-btn-toast.png') });

  // ---- 2) 新建页：marker → 已安装 ----
  const page2 = await browser.newPage();
  await page2.evaluateOnNewDocument(`
    /* 仿真 marker.js：document_start 时 documentElement 可能未就绪，走同一兜底 */
    (function () {
      function mark() {
        document.documentElement.setAttribute('data-cp-extension', '1.0.0');
        window.dispatchEvent(new CustomEvent('cp-extension-ready', { detail: { version: '1.0.0' } }));
      }
      if (document.documentElement) mark();
      else document.addEventListener('DOMContentLoaded', mark, { once: true });
    })();
  `);
  await page2.goto('http://localhost:8080/pages/search.html', { waitUntil: 'networkidle0' });
  await page2.waitForFunction(() =>
    /已安装/.test(document.getElementById('ext-status').textContent), { timeout: 8000 });
  console.log('ext-status:', await page2.evaluate(() => document.getElementById('ext-status').textContent));
  await page2.screenshot({ path: path.join(SHOTS, 'sim-new-installed.png') });

  // ---- 3) 新建页：无标记 → 未安装 + 下载按钮 ----
  const page3 = await browser.newPage();
  await page3.goto('http://localhost:8080/pages/search.html', { waitUntil: 'networkidle0' });
  await page3.waitForFunction(() =>
    /未安装/.test(document.getElementById('ext-status').textContent), { timeout: 8000 });
  console.log('ext-status (clean):', await page3.evaluate(() => document.getElementById('ext-status').textContent));
  await page3.screenshot({ path: path.join(SHOTS, 'sim-new-not-installed.png') });

  await browser.close();
  console.log('ALL PASS');
})().catch(e => { console.error('FAIL:', e.message); process.exit(1); });
