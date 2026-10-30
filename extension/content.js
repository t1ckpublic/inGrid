/* inGrid 扩展 — content script。
 * 在商品页左侧注入悬浮按钮；点击收集当前页 HTML，经 background 送回后端。
 * 用 Shadow DOM 隔离样式，避免被宿主页面 CSS 污染。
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

  var host = document.createElement('div');
  host.id = 'cp-scan-host';
  var shadow = host.attachShadow({ mode: 'open' });

  shadow.innerHTML =
    '<style>' +
    ':host { all: initial; }' +
    '.wrap { position: fixed; left: 0; top: 50%; transform: translateY(-50%); z-index: 2147483646;' +
    '  font-family: -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; }' +
    '.btn { display: grid; place-items: center; width: 40px; height: 40px; padding: 0;' +
    '  border: none; border-radius: 0 12px 12px 0; cursor: pointer;' +
    '  background: #141416; box-shadow: 2px 4px 16px rgba(0,0,0,.35);' +
    '  transition: background .18s ease, width .18s ease; }' +
    '.btn:hover { background: #665efd; width: 46px; }' +
    '.btn:disabled { cursor: default; opacity: .8; }' +
    '.logo { width: 22px; height: 22px; display: block;' +
    '  filter: brightness(0) invert(1); }' +  /* 品牌黑标反白，深色按钮底上可见 */
    '.btn:hover .logo { filter: brightness(0) invert(1); }' +
    '.spin { display: inline-block; vertical-align: -2px; width: 12px; height: 12px; border: 2px solid rgba(255,255,255,.35); border-top-color: #fff;' +
    '  border-radius: 50%; animation: cpspin .7s linear infinite; }' +
    '@keyframes cpspin { to { transform: rotate(360deg); } }' +
    '.toast { position: fixed; left: 12px; top: calc(50% + 34px); transform: none; z-index: 2147483646;' +
    '  max-width: 300px; padding: 10px 12px; border-radius: 10px; font-size: 12px; line-height: 1.6;' +
    '  background: #141416; color: #e7e9ee; box-shadow: 2px 4px 16px rgba(0,0,0,.4);' +
    '  opacity: 0; transition: opacity .2s ease; pointer-events: none; }' +
    '.toast.show { opacity: 1; pointer-events: auto; }' +
    '.toast a { color: #8f86ff; text-decoration: none; }' +
    '.toast a:hover { text-decoration: underline; }' +
    '.toast.err { background: #3a1520; color: #ffb3c0; }' +
    '</style>' +
    '<div class="wrap">' +
    '  <button class="btn" type="button" title="把当前页面送回 inGrid 审查" aria-label="合规审查">' +
    '    <img class="logo" alt="">' +
    '  </button>' +
    '</div>' +
    '<div class="toast" role="status"></div>';

  var btn = shadow.querySelector('.btn');
  var logo = shadow.querySelector('.logo');
  logo.src = chrome.runtime.getURL('icons/icon48.png');
  var toast = shadow.querySelector('.toast');
  var busy = false;
  var toastTimer = null;

  /* sticky=true 时不自动淡出：用于「滚动加载…」这类需要持续到下一步结果出现的提示，
   * 每次 captureAndSend 的结束分支都会再调一次 showToast 把它替换掉。 */
  function showToast(html, isErr, sticky) {
    toast.className = 'toast show' + (isErr ? ' err' : '');
    toast.innerHTML = html;
    if (toastTimer) clearTimeout(toastTimer);
    if (sticky) { toastTimer = null; return; }
    toastTimer = setTimeout(function () { toast.classList.remove('show'); }, 6000);
  }

  function setBusy(on) {
    busy = on;
    btn.disabled = on;
    if (on) {
      btn.innerHTML = '<span class="spin"></span>';
    } else {
      btn.innerHTML = '<img class="logo" alt="">';
      logo = btn.querySelector('.logo');
      logo.src = chrome.runtime.getURL('icons/icon48.png');
    }
  }

  /* 抓取前先自动滚动整页：淘宝/天猫/京东的图文详情、Shopee 画廊多图等是懒渲染的，
   * 不滚动就不在 DOM 里，outerHTML 自然抓不到。逐步滚到底部（页面高度稳定为止），
   * 停顿让懒加载图完成渲染，再回顶部抓取。最多约 15 秒兜底。 */
  function autoScrollThenCapture(done) {
    var y = 0;
    var rounds = 0;
    var lastHeight = -1;
    var stable = 0;
    function step() {
      var doc = document.documentElement;
      var height = Math.max(doc.scrollHeight, document.body ? document.body.scrollHeight : 0);
      window.scrollTo(0, y);
      y += Math.round(window.innerHeight * 0.8);
      rounds += 1;
      if (height === lastHeight) stable += 1;
      else { stable = 0; lastHeight = height; }
      var reachedEnd = y >= height && stable >= 2; // 到底且高度不再增长（防无限流推荐页）
      if (reachedEnd || rounds >= 40) {
        setTimeout(function () {
          window.scrollTo(0, 0);
          done();
        }, 1200); // 给懒加载图留渲染时间
        return;
      }
      setTimeout(step, 320);
    }
    step();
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

  btn.addEventListener('click', function () {
    if (busy) return;
    setBusy(true);
    // 按钮已改为纯图标（无 .label 文本节点），滚动提示改由 toast 呈现并保持显示
    showToast('<span class="spin"></span>滚动加载…', false, true);
    autoScrollThenCapture(captureAndSend);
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
