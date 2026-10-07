/* Compliance Scanner — Projects page controller.
 * Lists every scan task with live status; each row carries a "View Report"
 * button on the right. Polls while any task is running.
 */
(function () {
  'use strict';

  var ui = window.CP.ui;
  var scan = window.CP.scanService;

  var state = { tasks: [], timer: null };

  function el(id) { return ui.byId(id); }

  function t(k) {
    var i18n = window.CP.i18n;
    return (i18n && i18n.t) ? i18n.t(k) : k;
  }

  function typeBadge(type) {
    return type === 'exact'
      ? '<span class="tag"><i class="ic ic-sm" data-lucide="link-2"></i> ' + t('Exact') + '</span>'
      : '<span class="tag"><i class="ic ic-sm" data-lucide="search"></i> ' + t('Search') + '</span>';
  }

  /* 目标列：精确扫描优先显示商品名，取不到再退回链接；长 URL 一律单行截断防止撑破表格 */
  function targetCell(r) {
    if (r.type === 'exact') {
      var label = r.productName || r.target || '—';
      var titleHtml = r.productName
        ? '<span class="cell-title">' + ui.esc(label) + '</span>'
        : '<span class="cell-title mono truncate" style="max-width:260px;display:inline-block" title="' + ui.esc(label) + '">' + ui.esc(label) + '</span>';
      return '<div class="cell-main">' + titleHtml +
        '<span class="cell-sub mono truncate" style="max-width:260px;display:inline-block">' + ui.esc(r.target || '') + '</span></div>';
    }
    return '<div class="cell-main"><span class="cell-title">' + ui.esc(r.keyword || '—') + '</span>' +
      '<span class="cell-sub">' + ui.esc(r.platform || '') + '</span></div>';
  }

  function actionCell(r) {
    var html = '<div class="row-actions">';
    if (r.status === 'running') {
      html += '<button class="icon-btn" data-stop="' + ui.esc(r.id) + '" title="' + t('Stop Scan') + '" aria-label="' + t('Stop Scan') + '"><i class="ic" data-lucide="square"></i></button>';
    } else if (r.status === 'stopped') {
      html += '<button class="icon-btn" data-resume="' + ui.esc(r.id) + '" title="' + t('Resume Scan') + '" aria-label="' + t('Resume Scan') + '"><i class="ic" data-lucide="play"></i></button>';
    }
    html += '<a class="btn btn-sm btn-secondary" href="report-detail.html?id=' + encodeURIComponent(r.id) + '">' +
      '<i class="ic" data-lucide="file-text"></i> <span>' + t('View Report') + '</span></a>';
    return html + '</div>';
  }

  function render() {
    var tasks = state.tasks;
    if (!tasks.length) {
      el('table').innerHTML = '<div class="empty"><i class="ic ic-lg" data-lucide="activity"></i><span>' + t('No scans yet — launch one from the New page') + '</span></div>';
      el('count').textContent = '';
      ui.refreshIcons();
      return;
    }
    var rows = '';
    for (var i = 0; i < tasks.length; i++) {
      var r = tasks[i];
      rows += '<tr>' +
        '<td>' + typeBadge(r.type) + '</td>' +
        '<td>' + targetCell(r) + '</td>' +
        '<td>' + ui.statusBadge(r.status) + '</td>' +
        '<td style="min-width:130px"><div class="flex items-center gap-2">' +
          '<div class="progress inline grow' + (r.status === 'running' ? ' running' : '') + (r.status === 'completed' ? ' success' : '') + '"><span style="width:' + (r.progress || 0) + '%"></span></div>' +
          '<span class="mono num tiny" style="white-space:nowrap;flex:none">' + (r.progress || 0) + '%</span></div></td>' +
        '<td class="num">' + (r.findingCount || 0) + '</td>' +
        '<td class="mono num">' + ui.fmtTime(r.startedAt || r.createdAt) + '</td>' +
        '<td>' + actionCell(r) + '</td>' +
        '</tr>';
    }
    el('table').innerHTML = '<div class="table-wrap"><table class="table"><thead><tr>' +
      '<th>' + t('Type') + '</th><th>' + t('Target / Keyword') + '</th><th>' + t('Status') + '</th>' +
      '<th>' + t('Progress') + '</th><th>' + t('Findings') + '</th><th>' + t('Started') + '</th><th></th>' +
      '</tr></thead><tbody>' + rows + '</tbody></table></div>';
    el('count').textContent = tasks.length + ' ' + t('tasks');
    ui.refreshIcons();
  }

  function anyRunning() {
    return state.tasks.some(function (r) { return r.status === 'running'; });
  }

  async function load() {
    var tasks = await scan.getTasks();
    if (tasks) {
      state.tasks = tasks;
      render();
    }
    /* 有运行中的任务时保持轮询，全部终态后停表 */
    if (anyRunning()) {
      if (!state.timer) state.timer = setInterval(load, 1200);
    } else if (state.timer) {
      clearInterval(state.timer);
      state.timer = null;
    }
  }

  function init() {
    ui.setActiveNav('projects');
    load();

    el('table').addEventListener('click', async function (e) {
      var stopBtn = e.target.closest('[data-stop]');
      if (stopBtn) {
        await scan.stopScan(stopBtn.getAttribute('data-stop'));
        ui.toast(t('Scan stopped — partial results preserved'));
        load();
        return;
      }
      var resumeBtn = e.target.closest('[data-resume]');
      if (resumeBtn) {
        await scan.resumeScan(resumeBtn.getAttribute('data-resume'));
        ui.toast(t('Scan resumed'));
        load();
      }
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
