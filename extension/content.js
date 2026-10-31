/* inGrid 扩展 — content script。
 * 在商品页左侧注入悬浮按钮组（Shadow DOM 隔离样式，避免被宿主页面 CSS 污染）：
 *   上：页面直送 —— 收集当前页 HTML，经 background 送回后端 /api/scans/page；
 *   下：截图直送 —— 滚动整页截图，经 background 拼接切片后送回 /api/scans/images（图片审查）。
 */
(function () {
  'use strict';
  if (window.top !== window) return; // 只在顶层框架注入
  if (document.getElementById('cp-scan-host')) return; // 防重复注入
  if (!isMarketplacePage()) return; // 非电商平台不显示按钮

  /* 电商平台域名识别：命中域名特征才注入悬浮按钮（含本地 demo 页用于演示） */
  function isMarketplacePage() {
    var host = (location.hostname || '').toLowerCase();
    if (!host) return false;
    // 本地控制台 demo 商品页（演示/测试用）
    if ((host === 'localhost' || host === '127.0.0.1') && location.pathname.indexOf('/demo/') === 0) return true;
    var PATTERNS = [
      'amazon.', 'ebay.', 'walmart.', 'shopee.', 'lazada.', 'temu.', 'myshopify.',
      'aliexpress.', 'alibaba.', '1688.', 'taobao.', 'tmall.', 'jd.com', 'pinduoduo.',
      'suning.', 'sunng.', 'vip.com',
      'etsy.', 'shein.', 'wish.', 'mercari.', 'rakuten.', 'bestbuy.', 'target.',
      'newegg.', 'costco.', 'flipkart.', 'coupang.', 'mercadolibre.', 'allegro.', 'otto.',
      'ozon.', 'wildberries.', 'zalando.', 'wayfair.', 'shopify.', 'dhgate.', 'banggood.'
    ];
    for (var i = 0; i < PATTERNS.length; i++) {
      if (host.indexOf(PATTERNS[i]) !== -1) return true;
    }
    return false;
  }

  /* 平台标签：仅用于送审任务的可读归属（后端 platform 字段） */
  function detectPlatform(host) {
    host = (host || '').toLowerCase();
    var MAP = [
      ['amazon', 'Amazon'], ['ebay', 'eBay'], ['walmart', 'Walmart'], ['shopee', 'Shopee'],
      ['lazada', 'Lazada'], ['temu', 'Temu'], ['aliexpress', 'AliExpress'], ['alibaba', 'Alibaba'],
      ['1688', '1688'], ['taobao', 'Taobao'], ['tmall', 'Tmall'], ['jd.com', 'JD'],
      ['pinduoduo', 'Pinduoduo'], ['etsy', 'Etsy'], ['shein', 'SHEIN'], ['wish', 'Wish'],
      ['mercari', 'Mercari'], ['rakuten', 'Rakuten'], ['coupang', 'Coupang'], ['shopify', 'Shopify'],
      ['localhost', 'Demo'], ['127.0.0.1', 'Demo']
    ];
    for (var i = 0; i < MAP.length; i++) {
      if (host.indexOf(MAP[i][0]) !== -1) return MAP[i][1];
    }
    return 'Amazon';
  }

  var PAGE_HTML =
    '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
    '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h5"/></svg>' +
    '<span class="lbl">页面直送</span>';
  var SHOT_HTML =
    '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
    '<path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>' +
    '<span class="lbl">截图直送</span>';
  var STOP_HTML =
    '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
    '<circle cx="12" cy="12" r="9"/><rect x="9" y="9" width="6" height="6" rx="1"/></svg>' +
    '<span class="lbl">终止</span>';

  var host = document.createElement('div');
  host.id = 'cp-scan-host';
  var shadow = host.attachShadow({ mode: 'open' });

  shadow.innerHTML =
    '<style>' +
    ':host { all: initial; }' +
    '.wrap { position: fixed; left: 0; top: 50%; transform: translateY(-50%); z-index: 2147483646;' +
    '  display: flex; flex-direction: column; gap: 6px;' +
    '  font-family: -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; }' +
    '.btn { display: flex; align-items: center; height: 40px; width: 40px; padding: 0 10px; overflow: hidden;' +
    '  border: none; border-radius: 0 12px 12px 0; cursor: pointer; white-space: nowrap;' +
    '  background: #141416; box-shadow: 2px 4px 16px rgba(0,0,0,.35);' +
    '  transition: background .18s ease, width .18s ease; }' +
    '.btn:hover { background: #665efd; width: 112px; }' +
    '.btn:disabled { cursor: default; opacity: .8; }' +
    /* 终止按钮：只在送审进行中出现，红色以区别于两个送审入口 */
    '.btn.act-stop { display: none; background: #b91c1c; }' +
    '.btn.act-stop.on { display: flex; }' +
    '.btn.act-stop:hover { background: #dc2626; width: 96px; }' +
    '.ico { width: 20px; height: 20px; flex: 0 0 20px; display: block; }' +
    '.lbl { margin-left: 8px; font-size: 12px; color: #fff; opacity: 0; transition: opacity .18s ease; }' +
    '.btn:hover .lbl { opacity: 1; }' +
    '.spin { display: inline-block; vertical-align: -2px; width: 16px; height: 16px; border: 2px solid rgba(255,255,255,.35); border-top-color: #fff;' +
    '  border-radius: 50%; animation: cpspin .7s linear infinite; }' +
    '@keyframes cpspin { to { transform: rotate(360deg); } }' +
    /* 顶到三个按钮（终止出现）时的下边缘之外，避免盖住按钮 */
    '.toast { position: fixed; left: 12px; top: calc(50% + 76px); transform: none; z-index: 2147483646;' +
    '  max-width: 300px; padding: 10px 12px; border-radius: 10px; font-size: 12px; line-height: 1.6;' +
    '  background: #141416; color: #e7e9ee; box-shadow: 2px 4px 16px rgba(0,0,0,.4);' +
    '  opacity: 0; transition: opacity .2s ease; pointer-events: none; }' +
    '.toast.show { opacity: 1; pointer-events: auto; }' +
    '.toast a { color: #8f86ff; text-decoration: none; }' +
    '.toast a:hover { text-decoration: underline; }' +
    '.toast.err { background: #3a1520; color: #ffb3c0; }' +
    '</style>' +
    '<div class="wrap">' +
    '  <button class="btn act-page" type="button" title="页面直送：把当前页面源码送回 inGrid 审查" aria-label="页面直送">' + PAGE_HTML + '</button>' +
    '  <button class="btn act-shot" type="button" title="截图直送：滚动截屏，按图片审查" aria-label="截图直送">' + SHOT_HTML + '</button>' +
    '  <button class="btn act-stop" type="button" title="终止：停止滚动加载，按当前已截取的内容提交" aria-label="终止">' + STOP_HTML + '</button>' +
    '</div>' +
    '<div class="toast" role="status"></div>';

  var btnPage = shadow.querySelector('.act-page');
  var btnShot = shadow.querySelector('.act-shot');
  var btnStop = shadow.querySelector('.act-stop');
  var toast = shadow.querySelector('.toast');
  var busy = false;
  var cancelled = false; // 用户点了「终止」：停止滚动加载，按当前位置收尾
  var toastTimer = null;

  /* sticky=true 时不自动淡出：用于「滚动加载…」这类需要持续到下一步结果出现的提示，
   * 每次流程结束分支都会再调一次 showToast 把它替换掉。 */
  function showToast(html, isErr, sticky) {
    toast.className = 'toast show' + (isErr ? ' err' : '');
    toast.innerHTML = html;
    if (toastTimer) clearTimeout(toastTimer);
    if (sticky) { toastTimer = null; return; }
    toastTimer = setTimeout(function () { toast.classList.remove('show'); }, 6000);
  }

  function setBusy(on, activeBtn) {
    busy = on;
    cancelled = false; // 新一轮开始，清掉上一轮的终止意图
    btnPage.disabled = on;
    btnShot.disabled = on;
    btnStop.classList.toggle('on', on);
    btnStop.disabled = false;
    if (on) {
      if (activeBtn) activeBtn.innerHTML = '<span class="spin"></span>';
    } else {
      btnPage.innerHTML = PAGE_HTML;
      btnShot.innerHTML = SHOT_HTML;
    }
  }

  /* 抓取前先自动滚动整页：淘宝/天猫/京东的图文详情、Shopee 画廊多图等是懒渲染的，
   * 不滚动就不在 DOM 里，outerHTML 自然抓不到。逐步滚到底部（页面高度稳定为止），
   * 停顿让懒加载图完成渲染，再回顶部。最多约 15 秒兜底。
   *
   * 无限滚动页（底部推荐商品）高度永远不稳定，会一直加载下去 —— 此时用户可点「终止」，
   * 立即停下，并把「当前可见底部」作为截取边界交给 done(cutoff)，把下方推荐内容排除在外。
   * done(cutoff)：cutoff > 0 表示用户终止，0 表示正常滚完。 */
  function autoScrollThenCapture(done) {
    var y = 0;
    var rounds = 0;
    var lastHeight = -1;
    var stable = 0;
    var finished = false;
    function finish() {
      if (finished) return; // 终止与兜底可能撞在一起，只收尾一次
      finished = true;
      // 先量边界再回顶：滚到中途被终止时，边界就是那一刻的可见底部
      var cutoff = cancelled
        ? Math.round((window.scrollY || window.pageYOffset || 0) + window.innerHeight)
        : 0;
      window.scrollTo(0, 0);
      done(cutoff);
    }
    function step() {
      if (cancelled) { finish(); return; }
      var doc = document.documentElement;
      var height = Math.max(doc.scrollHeight, document.body ? document.body.scrollHeight : 0);
      window.scrollTo(0, y);
      y += Math.round(window.innerHeight * 0.8);
      rounds += 1;
      if (height === lastHeight) stable += 1;
      else { stable = 0; lastHeight = height; }
      var reachedEnd = y >= height && stable >= 2; // 到底且高度不再增长（防无限流推荐页）
      if (reachedEnd || rounds >= 40) {
        setTimeout(finish, 1200); // 给懒加载图留渲染时间
        return;
      }
      setTimeout(step, 320);
    }
    step();
  }

  function pageHeight() {
    var doc = document.documentElement;
    return Math.max(doc.scrollHeight, document.body ? document.body.scrollHeight : 0);
  }

  function captureAndSend() {
    var html = '<!DOCTYPE html>\n' + document.documentElement.outerHTML;
    chrome.runtime.sendMessage(
      { type: 'scan-page', url: location.href, html: html },
      function (resp) {
        setBusy(false);
        if (chrome.runtime.lastError) {
          showToast('发送失败：' + chrome.runtime.lastError.message, true);
          return;
        }
        if (resp && resp.ok) {
          showToast('已提交扫描 <b>' + resp.taskId + '</b><br>' +
            '<a href="' + resp.reportUrl + '" target="_blank" rel="noopener">查看审查进度 →</a>');
        } else {
          showToast('发送失败：' + ((resp && resp.error) || '未知错误') +
            '<br>请确认后端已启动（默认 localhost:18271）', true);
        }
      }
    );
  }

  /* 截图直送：先滚动整页触发懒加载，再把视口尺寸/整页高度交给 background 规划并截屏。
   * cutoff > 0 表示用户中途终止：只截到该高度，底部还没滚到的推荐商品不再纳入。 */
  function captureShotAndSend() {
    var originY = window.scrollY || window.pageYOffset || 0;
    autoScrollThenCapture(function (cutoff) {
      var metrics = {
        viewportWidth: window.innerWidth,
        viewportHeight: window.innerHeight,
        totalHeight: pageHeight(),
        cutoff: cutoff || 0,
        dpr: window.devicePixelRatio || 1
      };
      var meta = { url: location.href, title: document.title || '', platform: detectPlatform(location.hostname) };
      chrome.runtime.sendMessage({ type: 'capture-shot', metrics: metrics, meta: meta }, function (resp) {
        window.scrollTo(0, originY);
        var stopped = cancelled; // setBusy(false) 会清掉标记，先存下来用于文案
        setBusy(false);
        if (chrome.runtime.lastError) {
          showToast('截图发送失败：' + chrome.runtime.lastError.message, true);
          return;
        }
        if (resp && resp.ok) {
          showToast('已提交截图审查 <b>' + resp.taskId + '</b>' +
            (resp.truncated
              ? '<br>' + (stopped ? '已按终止位置截取，未包含下方内容' : '页面过长，已截取前一段')
              : '') +
            '<br><a href="' + resp.reportUrl + '" target="_blank" rel="noopener">查看审查进度 →</a>');
        } else {
          showToast('截图发送失败：' + ((resp && resp.error) || '未知错误') +
            '<br>请确认后端已启动（默认 localhost:18271）', true);
        }
      });
    });
  }

  btnPage.addEventListener('click', function () {
    if (busy) return;
    setBusy(true, btnPage);
    showToast('<span class="spin"></span>滚动加载…', false, true);
    autoScrollThenCapture(function () { captureAndSend(); });
  });

  btnShot.addEventListener('click', function () {
    if (busy) return;
    setBusy(true, btnShot);
    showToast('<span class="spin"></span>滚动加载…', false, true);
    captureShotAndSend();
  });

  /* 终止：停止滚动加载。滚动加载阶段就地收尾（按当前可见底部截取）；
   * 截屏阶段则通知 background 在下一屏前收手，已截好的切片照常提交。 */
  btnStop.addEventListener('click', function () {
    if (!busy || cancelled) return;
    cancelled = true;
    btnStop.disabled = true;
    showToast('<span class="spin"></span>正在终止…', false, true);
    chrome.runtime.sendMessage({ type: 'capture-abort' }, function () {
      void chrome.runtime.lastError;
    });
  });

  /* background 驱动截图：逐屏滚动 + 进度回显 */
  chrome.runtime.onMessage.addListener(function (msg, sender, sendResponse) {
    if (!msg) return false;
    if (msg.type === 'capture-scroll') {
      var y = Math.max(0, Math.round(msg.y) || 0);
      // behavior:'instant' 覆盖站点可能设置的 scroll-behavior:smooth，避免截到中间帧
      window.scrollTo({ top: y, behavior: 'instant' });
      requestAnimationFrame(function () {
        requestAnimationFrame(function () { sendResponse({ ok: true }); });
      });
      return true;
    }
    if (msg.type === 'capture-progress') {
      showToast(String(msg.text || ''), false, true);
      return false;
    }
    return false;
  });

  /* document_idle 时 body 已就绪；兜底防 SPA/异常页面 DOM 未挂载 */
  function mount() {
    var parent = document.body || document.documentElement;
    if (parent && host.parentNode !== parent) parent.appendChild(host);
  }
  if (document.body || document.documentElement) mount();
  else document.addEventListener('DOMContentLoaded', mount, { once: true });

  /* Next.js App Router 等站点用 hydrateRoot(document) 接管整页（jp.mercari.com 即此类），
   * hydration 不匹配时会丢弃并重建整段 DOM，把 document_idle 时注入的按钮一并清掉，
   * 表现为「图标不出现」。监视 DOM，发现按钮被移除就重新挂载。
   * 回调只做一次 isConnected 判断，开销可忽略。 */
  if (typeof MutationObserver !== 'undefined') {
    new MutationObserver(function () {
      if (!host.isConnected) mount();
    }).observe(document.documentElement, { childList: true, subtree: true });
  }
})();
