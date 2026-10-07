/* Compliance Scanner — New scan page controller.
 * 新建扫描已重构为浏览器扩展「页面直送」：本页负责扩展安装检测与下载指引。
 * 扩展送达的扫描在 Projects 页跟踪；本页保留 running-tasks banner 与 Quick Review。
 */
(function () {
  'use strict';

  var ui = window.CP.ui;
  var scan = window.CP.scanService;
  var store = window.CP.store;

  var state = { bannerTimer: null };

  function el(id) { return ui.byId(id); }

  function t(k) {
    var i18n = window.CP.i18n;
    return (i18n && i18n.t) ? i18n.t(k) : k;
  }

  /* ---------- 扩展安装检测（marker.js 在 document_start 打上 data-cp-extension） ---------- */
  function renderExtStatus(version) {
    var installed = !!version;
    el('ext-installed').classList.toggle('hidden', !installed);
    el('ext-not-installed').classList.toggle('hidden', installed);
    var badge = el('ext-status');
    if (installed) {
      badge.className = 'badge badge-success';
      badge.textContent = '已安装 · v' + version;
      el('ext-version').textContent = version;
    } else {
      badge.className = 'badge badge-sevinfo';
      badge.textContent = '未安装';
    }
    ui.refreshIcons();
  }

  function detectExtension() {
    renderExtStatus(document.documentElement.getAttribute('data-cp-extension'));
  }

  /* ---------- running banner ---------- */
  async function refreshBanner() {
    var tasks = await scan.getTasks();
    tasks = tasks || [];
    var running = tasks.filter(function (r) { return r.status === 'running'; });
    var banner = el('running-banner');
    if (!running.length) {
      banner.classList.add('hidden');
      if (state.bannerTimer) { clearInterval(state.bannerTimer); state.bannerTimer = null; }
      return;
    }
    el('running-banner-text').textContent =
      running.length + ' ' + t('scan(s) running — track progress on the Projects page');
    banner.classList.remove('hidden');
    ui.refreshIcons();
    if (!state.bannerTimer) state.bannerTimer = setInterval(refreshBanner, 2000);
  }

  /* ---------- quick text review ---------- */
  function renderReview(res) {
    var levelMap = {
      HIGH: ['badge-crit', 'HIGH 严重'],
      MEDIUM: ['badge-high', 'MEDIUM 中等'],
      LOW: ['badge-low', 'LOW 低风险'],
      PASS: ['badge-success', 'PASS 通过']
    };
    var lv = levelMap[res.overall.level] || ['badge-sevinfo', res.overall.level];
    var counts = res.overall.counts || {};
    var html = '<div class="flex items-center gap-2" style="flex-wrap:wrap">' +
      '<span class="meta">' + t('Overall') + '</span><span class="badge ' + lv[0] + '">' + lv[1] + '</span>' +
      '<span class="badge badge-crit">' + t('High') + ' <b class="num">' + (counts.High || 0) + '</b></span>' +
      '<span class="badge badge-med">' + t('Medium') + ' <b class="num">' + (counts.Medium || 0) + '</b></span>' +
      '<span class="badge badge-low">' + t('Low') + ' <b class="num">' + (counts.Low || 0) + '</b></span>' +
      '<span class="badge badge-sevinfo">' + t('Info') + ' <b class="num">' + (counts.Info || 0) + '</b></span></div>';
    if (res.findings && res.findings.length) {
      for (var i = 0; i < Math.min(res.findings.length, 8); i++) {
        var f = res.findings[i];
        html += '<div class="finding ' + String(f.severity || 'info').toLowerCase() + '">' +
          '<div class="finding-head"><span class="finding-title">' + ui.esc(f.title) + '</span>' + ui.sevBadge(f.severity) + '</div>' +
          '<div class="evidence">' + ui.esc(f.evidence) + '</div>' +
          '<p class="finding-body" style="margin:0">' + ui.esc(f.recommendation) + '</p></div>';
      }
    } else {
      html += '<div class="empty"><i class="ic ic-lg" data-lucide="shield-check"></i><span>' + t('No findings — content passed the rule scan') + '</span></div>';
    }
    if (res.coverage) {
      html += '<div class="tiny">' + t('Path') + ': ' + ui.esc(res.coverage.path) +
        ' · 查不到不等于安全：未覆盖外观专利/图形商标图像比对。</div>';
    }
    return html;
  }

  async function runReview(text) {
    var box = el('review-result');
    box.classList.remove('hidden');
    box.innerHTML = '<div class="flex items-center gap-2"><span class="spinner"></span><span class="tiny">' + t('Reviewing…') + '</span></div>';
    try {
      var res = await scan.quickReview(text, el('review-platform').value);
      box.innerHTML = renderReview(res);
      ui.refreshIcons();
    } catch (err) {
      box.innerHTML = '<div class="empty"><span>' + ui.esc(err && err.message ? err.message : t('Review failed')) + '</span></div>';
    }
  }

  /* ---------- init ---------- */
  function populatePlatforms() {
    var list = store.PLATFORMS;
    var html = '';
    for (var i = 0; i < list.length; i++) {
      html += '<option value="' + ui.esc(list[i]) + '">' + ui.esc(list[i]) + '</option>';
    }
    var reviewSel = el('review-platform');
    if (reviewSel) reviewSel.innerHTML = html;
  }

  function init() {
    ui.setActiveNav('new');
    populatePlatforms();
    detectExtension();
    /* marker.js 在 document_start 注入，通常早于本脚本；事件兜底覆盖竞态 */
    window.addEventListener('cp-extension-ready', function (e) {
      renderExtStatus((e.detail && e.detail.version) || document.documentElement.getAttribute('data-cp-extension'));
    });

    var reviewForm = el('form-review');
    if (reviewForm) {
      reviewForm.addEventListener('submit', function (e) {
        e.preventDefault();
        var text = el('review-text').value.trim();
        if (!text) { ui.toast(t('Paste content to review')); return; }
        runReview(text);
      });
    }

    refreshBanner();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
