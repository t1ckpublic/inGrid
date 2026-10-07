/* Compliance Scanner — New scan page controller.
 * Launcher form stays visible after starting a scan, so multiple scans can
 * run in parallel. Live progress lives on the Projects page; this page only
 * shows a running-tasks banner. Quick text review is unchanged.
 */
(function () {
  'use strict';

  var ui = window.CP.ui;
  var scan = window.CP.scanService;
  var store = window.CP.store;

  var state = { mode: 'exact', bannerTimer: null };

  function el(id) { return ui.byId(id); }

  function t(k) {
    var i18n = window.CP.i18n;
    return (i18n && i18n.t) ? i18n.t(k) : k;
  }

  /* ---------- mode switch ---------- */
  function setMode(mode) {
    state.mode = mode;
    el('form-exact').classList.toggle('hidden', mode !== 'exact');
    el('form-search').classList.toggle('hidden', mode !== 'search');
    var btns = el('mode-switch').querySelectorAll('button');
    for (var i = 0; i < btns.length; i++) {
      btns[i].classList.toggle('active', btns[i].getAttribute('data-mode') === mode);
    }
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

  /* ---------- launch ---------- */
  async function startExact(url) {
    var task = await scan.createExactScan(url);
    if (!task || !task.id) { ui.toast(t('Failed to start scan')); return; }
    el('exact-url').value = '';
    ui.toast(t('Scan started'));
    refreshBanner();
  }
  async function startSearch(platform, keyword) {
    var task = await scan.createSearchScan(platform, keyword);
    if (!task || !task.id) { ui.toast(t('Failed to start scan')); return; }
    el('search-keyword').value = '';
    ui.toast(t('Scan started'));
    refreshBanner();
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
    el('search-platform').innerHTML = html;
    var reviewSel = el('review-platform');
    if (reviewSel) reviewSel.innerHTML = html;
  }

  function init() {
    ui.setActiveNav('new');
    populatePlatforms();
    setMode('exact');

    var btns = el('mode-switch').querySelectorAll('button');
    for (var i = 0; i < btns.length; i++) {
      btns[i].addEventListener('click', function () { setMode(this.getAttribute('data-mode')); });
    }

    el('form-exact').addEventListener('submit', function (e) {
      e.preventDefault();
      var url = el('exact-url').value.trim();
      if (!url) { ui.toast(t('Enter a target URL')); return; }
      startExact(url);
    });

    el('form-search').addEventListener('submit', function (e) {
      e.preventDefault();
      var platform = el('search-platform').value;
      var kw = el('search-keyword').value.trim();
      if (!kw) { ui.toast(t('Enter a search keyword')); return; }
      startSearch(platform, kw);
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
