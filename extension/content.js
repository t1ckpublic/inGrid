/* inGrid 扩展 — content script。
 * 在商品页左侧注入悬浮按钮组（Shadow DOM 隔离样式，避免被宿主页面 CSS 污染）：
 *   直送 —— 先自动滚动整页触发懒加载，再把页面源码一次性提交到统一扫描入口；
 *          后端按用户已配置的模型决定实际审查方式（页面图片 OCR/视觉审查 + 网站文字审查 /
 *          内置规则匹配），扩展不再滚动截图；
 *   终止 —— 滚动加载进行中可提前收尾，按当前已加载的内容提交。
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

  var SEND_HTML =
    '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
    '<path d="M22 2 11 13"/><path d="M22 2 15 22l-4-9-9-4z"/></svg>' +
    '<span class="lbl">直送</span>';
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
    '  <button class="btn act-send" type="button" title="直送：滚动加载整页后把页面源码送回 inGrid 审查（按你配置的模型自动选择图片/文字审查方式）" aria-label="直送">' + SEND_HTML + '</button>' +
    '  <button class="btn act-stop" type="button" title="终止：停止滚动加载，按当前已加载的内容提交" aria-label="终止">' + STOP_HTML + '</button>' +
    '</div>' +
    '<div class="toast" role="status"></div>';

  var btnSend = shadow.querySelector('.act-send');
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
    btnSend.disabled = on;
    btnStop.classList.toggle('on', on);
    btnStop.disabled = false;
    if (on) {
      if (activeBtn) activeBtn.innerHTML = '<span class="spin"></span>';
    } else {
      btnSend.innerHTML = SEND_HTML;
    }
  }

  /* 抓取前先自动滚动整页：淘宝/天猫/京东的图文详情、Shopee 画廊多图等是懒渲染的，
   * 不滚动就不在 DOM 里，outerHTML 自然抓不到。逐步滚到底部（页面高度稳定为止），
   * 停顿让懒加载图完成渲染，再回顶部。最多约 15 秒兜底。
   *
   * 无限滚动页（底部推荐商品）高度永远不稳定，会一直加载下去 —— 此时用户可点「终止」，
   * 立即停下并按当前已加载的内容提交，下方推荐内容不再等待加载。 */
  function autoScrollThenCapture(done) {
    var y = 0;
    var rounds = 0;
    var lastHeight = -1;
    var stable = 0;
    var finished = false;
    function finish() {
      if (finished) return; // 终止与兜底可能撞在一起，只收尾一次
      finished = true;
      window.scrollTo(0, 0);
      done();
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

  /* 统一送审：先滚动整页触发懒加载，再把页面源码交给 background 直送后端。
   * 后端从页面源码中提取商品图片，按模型配置执行图片 OCR/视觉审查与网站文字审查。 */
  function captureUnifiedAndSend() {
    var originY = window.scrollY || window.pageYOffset || 0;
    autoScrollThenCapture(function () {
      var html = '<!DOCTYPE html>\n' + document.documentElement.outerHTML;
      var meta = { url: location.href, title: document.title || '', platform: detectPlatform(location.hostname) };
      chrome.runtime.sendMessage(
        { type: 'scan-unified', url: location.href, html: html, meta: meta },
        function (resp) {
          window.scrollTo(0, originY);
          setBusy(false);
          if (chrome.runtime.lastError) {
            showToast('发送失败：' + chrome.runtime.lastError.message, true);
            return;
          }
          if (resp && resp.ok) {
            var modeLabel = resp.mode === 'vision' ? '页面源码 + 图片视觉审查'
              : resp.mode === 'llm' ? '页面源码 + 图片文字审查'
                : '内置规则匹配';
            showToast('已提交扫描 <b>' + resp.taskId + '</b>（' + modeLabel + '）' +
              '<br><a href="' + resp.reportUrl + '" target="_blank" rel="noopener">查看审查进度 →</a>');
          } else {
            showToast('发送失败：' + ((resp && resp.error) || '未知错误') +
              '<br>请确认后端已启动（默认 localhost:18271）', true);
          }
        }
      );
    });
  }

  btnSend.addEventListener('click', function () {
    if (busy) return;
    setBusy(true, btnSend);
    showToast('<span class="spin"></span>滚动加载…', false, true);
    captureUnifiedAndSend();
  });

  /* 终止：停止滚动加载，按当前已加载的页面内容直接收尾提交。 */
  btnStop.addEventListener('click', function () {
    if (!busy || cancelled) return;
    cancelled = true;
    btnStop.disabled = true;
    showToast('<span class="spin"></span>正在终止…', false, true);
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
