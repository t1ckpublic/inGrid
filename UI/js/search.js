/* Compliance Scanner — Search page controller.
 * Creates Exact/Search scans and renders live progress + product queue.
 */
(function () {
  'use strict';

  var ui = window.CP.ui;
  var scan = window.CP.scanService;
  var reports = window.CP.reportService;
  var store = window.CP.store;

  var state = { taskId: null, timer: null, mode: 'exact' };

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

  /* ---------- polling ---------- */
  function startPolling() {
    stopPolling();
    renderLive();
    state.timer = setInterval(renderLive, 650);
  }
  function stopPolling() {
    if (state.timer) { clearInterval(state.timer); state.timer = null; }
  }

  function stageGlyph(s) {
    if (s.status === 'completed') return '<span class="stage-glyph">\u2713</span>';
    if (s.status === 'running') return '<span class="stage-glyph">\u25cf</span>';
    if (s.status === 'failed') return '<span class="stage-glyph">\u00d7</span>';
    return '<span class="stage-glyph">\u25cb</span>';
  }

  function renderStages(stages) {
    if (!stages || !stages.length) return '';
    var html = '<div class="stage-list">';
    for (var i = 0; i < stages.length; i++) {
      var s = stages[i];
      var cls = 'stage-item';
      if (s.status === 'completed') cls += ' done';
      else if (s.status === 'running') cls += ' running';
      else if (s.status === 'failed') cls += ' failed';
      var name = s.status === 'pending' ? '<span class="stage-name muted">' + ui.esc(t(s.name)) + '</span>' : '<span class="stage-name">' + ui.esc(t(s.name)) + '</span>';
      html += '<div class="' + cls + '">' + stageGlyph(s) + name + '</div>';
    }
    html += '</div>';
    return html;
  }

  function renderQueue(products) {
    if (!products || !products.length) {
      return '<div class="empty"><i class="ic ic-lg" data-lucide="inbox"></i><span>' + t('No products discovered yet') + '</span></div>';
    }
    var rows = '';
    for (var i = 0; i < products.length; i++) {
      var p = products[i];
      var st = p.status;
      if (st === 'scanning') st = 'running';
      rows += '<tr>' +
        '<td><div class="cell-main"><span class="cell-title">' + ui.esc(p.name) + '</span><span class="cell-sub mono truncate">' + ui.esc(p.id) + '</span></div></td>' +
        '<td class="mono"><span class="truncate" style="max-width:180px;display:inline-block">' + ui.esc(p.url) + '</span></td>' +
        '<td>' + ui.statusBadge(p.status) + '</td>' +
        '<td style="width:120px"><div class="progress' + (p.status === 'scanning' ? ' running' : '') + (p.status === 'completed' ? ' success' : '') + '"><span style="width:' + (p.progress || 0) + '%"></span></div></td>' +
        '<td>' + ui.riskBadge(p.riskLevel) + '</td>' +
        '<td class="num">' + (p.findingCount || 0) + '</td>' +
        '</tr>';
    }
    return '<div class="table-wrap"><table class="table"><thead><tr>' +
      '<th>' + t('Product') + '</th><th>' + t('URL') + '</th><th>' + t('Status') + '</th><th>' + t('Progress') + '</th><th>' + t('Risk') + '</th><th>' + t('Findings') + '</th>' +
      '</tr></thead><tbody>' + rows + '</tbody></table></div>';
  }

  function actionButtons(status) {
    var html = '';
    if (status === 'running') {
      html += '<button class="btn btn-danger" id="btn-stop"><i class="ic" data-lucide="square"></i> ' + t('Stop Scan') + '</button>';
    } else if (status === 'stopped') {
      html += '<button class="btn btn-primary" id="btn-resume"><i class="ic" data-lucide="play"></i> ' + t('Resume Scan') + '</button>';
    }
    if (status === 'completed' || status === 'stopped' || status === 'failed') {
      html += '<a class="btn btn-ghost" id="btn-view" href="report-detail.html?id=' + encodeURIComponent(state.taskId) + '"><i class="ic" data-lucide="file-text"></i> ' + t('View Report') + '</a>';
    }
    return html;
  }

  function renderExact(status) {
    var target = status.target || '\u2014';
    var stage = status.currentStage || '\u2014';
    return '' +
      '<div class="card-head">' +
      '  <div class="stack"><span class="meta">' + t('Live Scan \u00b7 Exact') + '</span>' +
      '    <span class="section-title mono" style="word-break:break-all">' + ui.esc(target) + '</span></div>' +
      '  <div class="flex items-center gap-2">' + ui.statusBadge(status.status) + actionButtons(status.status) + '</div>' +
      '</div>' +
      '<hr class="hr">' +
      '<div class="grid-2">' +
      '  <div class="stack">' +
      '    <div class="flex items-center gap-3">' +
      '      <span class="meta">' + t('Progress') + '</span>' +
      '      <span class="mono num">' + (status.progress || 0) + '%</span>' +
      '      <span class="meta" style="margin-left:auto">' + t('Stage') + ': <b style="color:var(--foreground)">' + ui.esc(t(stage)) + '</b></span>' +
      '    </div>' +
      '    <div class="progress' + (status.status === 'running' ? ' running' : '') + '"><span style="width:' + (status.progress || 0) + '%"></span></div>' +
      '    ' + renderStages(status.stages) +
      '  </div>' +
      '  <div class="stack">' +
      '    <div class="kv">' +
      '      <div class="kv-item"><span class="kv-key">' + t('Scan Type') + '</span><span class="kv-val">' + t('Exact') + '</span></div>' +
      '      <div class="kv-item"><span class="kv-key">' + t('Findings') + '</span><span class="kv-val num">' + (status.counts.findings || 0) + '</span></div>' +
      '      <div class="kv-item"><span class="kv-key">' + t('Started') + '</span><span class="kv-val">' + ui.fmtTime(status.startedAt) + '</span></div>' +
      '      <div class="kv-item"><span class="kv-key">' + t('Status') + '</span><span class="kv-val">' + ui.esc(t(status.status)) + '</span></div>' +
      '    </div>' +
      '    <div class="ocr-block"><span class="ocr-meta">' + ui.esc(status.id) + '</span>' +
      '      <span class="ocr-text" style="color:var(--color-text-muted)">' + t('Exact scans analyze one URL through an 8-stage pipeline: validation \u2192 discovery \u2192 extraction \u2192 OCR \u2192 compliance \u2192 report.') + '</span></div>' +
      '  </div>' +
      '</div>';
  }

  function renderSearch(status) {
    var d = status.discovery || {};
    var c = status.counts;
    return '' +
      '<div class="card-head">' +
      '  <div class="stack"><span class="meta">' + t('Live Scan \u00b7 Search') + '</span>' +
      '    <span class="section-title">' + ui.esc(status.platform || '') + ' \u00b7 \u201c' + ui.esc(status.keyword || '') + '\u201d</span></div>' +
      '  <div class="flex items-center gap-2">' + ui.statusBadge(status.status) + actionButtons(status.status) + '</div>' +
      '</div>' +
      '<hr class="hr">' +
      '<div class="metrics-grid">' +
      '  <div class="stat-card"><span class="meta">' + t('Search pages') + '</span><span class="metric-value num">' + (d.searchPages || 0) + '</span><span class="stat-note">' + (d.discoveryDone ? t('Complete') : t('Discovering\u2026')) + '</span></div>' +
      '  <div class="stat-card"><span class="meta">' + t('Products discovered') + '</span><span class="metric-value num">' + (d.productsDiscovered || 0) + '</span><span class="stat-note">' + (d.duplicates || 0) + ' ' + t('duplicates') + '</span></div>' +
      '  <div class="stat-card"><span class="meta">' + t('Analyzed') + '</span><span class="metric-value num">' + (c.completed || 0) + '</span><span class="stat-note">' + (c.scanning || 0) + ' ' + t('scanning') + '</span></div>' +
      '  <div class="stat-card"><span class="meta">' + t('Pending / Failed') + '</span><span class="metric-value num">' + (c.pending || 0) + ' / ' + (c.failed || 0) + '</span><span class="stat-note">' + (c.findings || 0) + ' ' + t('findings') + '</span></div>' +
      '</div>' +
      '<div class="flex items-center gap-3">' +
      '  <span class="meta">' + t('Overall') + '</span>' +
      '  <div class="progress grow' + (status.status === 'running' ? ' running' : '') + '"><span style="width:' + (status.progress || 0) + '%"></span></div>' +
      '  <span class="mono num">' + (status.progress || 0) + '%</span>' +
      '</div>';
  }

  async function renderLive() {
    if (!state.taskId) return;
    var status = await scan.getStatus(state.taskId);
    if (!status) { stopPolling(); return; }
    var detail = await reports.getReportDetail(state.taskId);
    var products = detail ? detail.products : [];

    var html = (status.type === 'exact') ? renderExact(status) : (renderSearch(status) + '<hr class="hr">' + renderQueue(products));
    el('live-body').innerHTML = html;
    ui.refreshIcons();

    // bind buttons
    var stop = el('btn-stop');
    if (stop) stop.onclick = function () { stopScan(); };
    var resume = el('btn-resume');
    if (resume) resume.onclick = function () { resumeScan(); };

    // terminal states stop the ticker (resume restarts it)
    if (status.status !== 'running' && status.status !== 'scanning') {
      stopPolling();
      el('launcher').classList.remove('hidden');
    }
  }

  async function stopScan() {
    if (!state.taskId) return;
    await scan.stopScan(state.taskId);
    ui.toast(t('Scan stopped \u2014 partial results preserved'));
    renderLive();
  }

  async function resumeScan() {
    if (!state.taskId) return;
    await scan.resumeScan(state.taskId);
    ui.toast(t('Scan resumed'));
    startPolling();
  }

  /* ---------- launch ---------- */
  async function startExact(url) {
    var task = await scan.createExactScan(url);
    begin(task);
  }
  async function startSearch(platform, keyword) {
    var task = await scan.createSearchScan(platform, keyword);
    begin(task);
  }
  function begin(task) {
    state.taskId = task.id;
    el('launcher').classList.add('hidden');
    el('live').classList.remove('hidden');
    startPolling();
  }

  /* ---------- quick text review ---------- */
  function renderReview(res) {
    var levelMap = {
      HIGH: ['badge-crit', 'HIGH \u4e25\u91cd'],
      MEDIUM: ['badge-high', 'MEDIUM \u4e2d\u7b49'],
      LOW: ['badge-low', 'LOW \u4f4e\u98ce\u9669'],
      PASS: ['badge-success', 'PASS \u901a\u8fc7']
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
      html += '<div class="empty"><i class="ic ic-lg" data-lucide="shield-check"></i><span>' + t('No findings \u2014 content passed the rule scan') + '</span></div>';
    }
    if (res.coverage) {
      html += '<div class="tiny">' + t('Path') + ': ' + ui.esc(res.coverage.path) +
        ' \u00b7 \u67e5\u4e0d\u5230\u4e0d\u7b49\u4e8e\u5b89\u5168\uff1a\u672a\u8986\u76d6\u5916\u89c2\u4e13\u5229/\u56fe\u5f62\u5546\u6807\u56fe\u50cf\u6bd4\u5bf9\u3002</div>';
    }
    return html;
  }

  async function runReview(text) {
    var box = el('review-result');
    box.classList.remove('hidden');
    box.innerHTML = '<div class="flex items-center gap-2"><span class="spinner"></span><span class="tiny">' + t('Reviewing\u2026') + '</span></div>';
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

  async function resumeRunningIfAny() {
    var tasks = await scan.getTasks();
    tasks = tasks || [];
    for (var i = 0; i < tasks.length; i++) {
      if (tasks[i].status === 'running') {
        state.taskId = tasks[i].id;
        el('launcher').classList.add('hidden');
        el('live').classList.remove('hidden');
        startPolling();
        return;
      }
    }
  }

  function init() {
    ui.setActiveNav('search');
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

    resumeRunningIfAny();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
