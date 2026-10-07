/* Compliance Scanner — Report detail page controller.
 * Renders scan info, statistics, product list, OCR and findings.
 */
(function () {
  'use strict';

  var ui = window.CP.ui;
  var reports = window.CP.reportService;

  function el(id) { return ui.byId(id); }

  function t(k) {
    var i18n = window.CP.i18n;
    return (i18n && i18n.t) ? i18n.t(k) : k;
  }

  var taskId = new URLSearchParams(window.location.search).get('id');

  function findingCard(f) {
    var sev = (f.severity || 'info').toLowerCase();
    return '<div class="finding ' + sev + '">' +
      '<div class="finding-head">' +
      '  <div class="stack"><span class="finding-title">' + ui.esc(f.title) + '</span>' +
      '    <span class="tag">' + ui.esc(f.category) + '</span></div>' +
      '  <div class="flex items-center gap-2">' + ui.sevBadge(f.severity) + '<span class="tag">' + ui.esc(f.status) + '</span></div>' +
      '</div>' +
      '<p class="finding-body" style="margin:0">' + ui.esc(f.description) + '</p>' +
      '<div class="evidence">' + ui.esc(f.evidence) + '</div>' +
      '<div class="kv">' +
      '  <div class="kv-item"><span class="kv-key">' + t('Regulation') + '</span><span class="kv-val">' + ui.esc(f.regulation) + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">' + t('Source') + '</span><span class="kv-val mono">' + ui.esc(f.source) + '</span></div>' +
      '  <div class="kv-item full"><span class="kv-key">' + t('Recommendation') + '</span><span class="kv-val">' + ui.esc(f.recommendation) + '</span></div>' +
      '</div>' +
      '</div>';
  }

  function renderFindings(findings) {
    if (!findings || !findings.length) {
      return '<div class="empty"><i class="ic ic-lg" data-lucide="shield-check"></i><span>' + t('No compliance findings') + '</span></div>';
    }
    var html = '<div class="stack">';
    for (var i = 0; i < findings.length; i++) html += findingCard(findings[i]);
    return html + '</div>';
  }

  /* ---------- 图片与 OCR 渲染辅助 ---------- */
  function imageUrl(p, file) {
    return '/api/products/' + encodeURIComponent(p.id) + '/images/' + encodeURIComponent(file);
  }

  /* 图片加载后按真实宽高比切换框型：横图宽框、竖图高框、方图保持默认 */
  function fitThumb(img) {
    var t = img.closest('.thumb');
    if (!t || !img.naturalWidth || !img.naturalHeight) return;
    var ratio = img.naturalWidth / img.naturalHeight;
    t.classList.remove('wide', 'tall');
    if (ratio > 1.3) t.classList.add('wide');
    else if (ratio < 0.77) t.classList.add('tall');
  }

  function fitThumbs(root) {
    var imgs = (root || document).querySelectorAll('.thumb img');
    for (var i = 0; i < imgs.length; i++) {
      (function (img) {
        if (img.complete && img.naturalWidth) fitThumb(img);
        else img.addEventListener('load', function () { fitThumb(img); });
      })(imgs[i]);
    }
  }

  function imageFiles(p) {
    return (p && p.data && p.data.imageFiles) || [];
  }

  /* 有实际识别内容的 OCR 块（过滤无可读文字的图片，避免显示 unknown 空卡） */
  function visibleOcr(p) {
    return (p.ocr || []).filter(function (o) {
      return (o.text && o.text.trim()) || (o.regions || []).length;
    });
  }

  /* OCR 块 imageId（IMG-N）→ 对应图片文件（与后端保存顺序一一对应） */
  function ocrImageFile(p, imageId) {
    var files = imageFiles(p);
    var m = /(\d+)\s*$/.exec(imageId || '');
    var idx = m ? parseInt(m[1], 10) - 1 : -1;
    return (idx >= 0 && idx < files.length) ? files[idx] : null;
  }

  function renderOcr(p) {
    var blocks = visibleOcr(p);
    if (!blocks.length) return '';
    var html = '<div class="ocr-grid">';
    for (var i = 0; i < blocks.length; i++) {
      var o = blocks[i];
      var regions = '';
      for (var j = 0; j < (o.regions || []).length; j++) {
        var r = o.regions[j];
        regions += '<span class="region-chip">' + ui.esc(r.text) + ' <b class="num">' + Math.round((r.confidence || 0) * 100) + '%</b></span>';
      }
      var file = ocrImageFile(p, o.imageId);
      var thumb = file
        ? '<div class="thumb"><img src="' + ui.esc(imageUrl(p, file)) + '" alt="' + ui.esc(o.imageId) + '" loading="lazy" style="width:100%;height:100%;object-fit:contain;display:block"></div>'
        : '<div class="thumb"><i class="ic" data-lucide="scan-line"></i></div>';
      html += '<div class="ocr-card">' +
        thumb +
        '<div class="ocr-meta"><span>' + ui.esc(o.imageId) + '</span><span>' + ui.esc(o.language) + ' · ' + Math.round((o.confidence || 0) * 100) + '%</span></div>' +
        '<div class="ocr-text">' + ui.esc(o.text) + '</div>' +
        '<div class="summary-strip">' + regions + '</div>' +
        '</div>';
    }
    return html + '</div>';
  }

  function renderImages(p) {
    var d = (p && p.data) || {};
    var files = imageFiles(p);
    var html = '<div class="thumb-row">';
    if (files.length) {
      for (var i = 0; i < files.length; i++) {
        html += '<div class="thumb"><img src="' + ui.esc(imageUrl(p, files[i])) + '" alt="product image ' + (i + 1) + '" loading="lazy" style="width:100%;height:100%;object-fit:contain;display:block"></div>';
      }
      return html + '</div>';
    }
    /* 旧记录兜底：无 imageFiles 时按数量显示占位图标 */
    var n = d.images || 0;
    if (!n) return '';
    for (var k = 0; k < Math.min(n, 4); k++) {
      html += '<div class="thumb"><i class="ic" data-lucide="image"></i></div>';
    }
    return html + '</div>';
  }

  function renderProductInfo(p) {
    var d = p.data || {};
    var specs = '';
    for (var i = 0; i < (d.specs || []).length; i++) {
      specs += '<div class="kv-item"><span class="kv-key">' + ui.esc(d.specs[i].key) + '</span><span class="kv-val">' + ui.esc(d.specs[i].value) + '</span></div>';
    }
    return '' +
      '<div class="card">' +
      '  <div class="card-head"><div class="stack"><span class="meta">' + t('Product Information') + '</span>' +
      '    <span class="section-title">' + ui.esc(d.name || p.name) + '</span>' +
      '    <span class="subtitle">' + ui.esc(d.brand || '') + ' \u00b7 ' + ui.esc(d.sku || '') + '</span></div>' +
      '    <div class="flex items-center gap-2">' + ui.statusBadge(p.status) + ui.riskBadge(p.riskLevel) + '</div>' +
      '  </div>' +
      '  <hr class="hr">' +
      '  <div class="kv">' +
      '    <div class="kv-item"><span class="kv-key">' + t('Price') + '</span><span class="kv-val mono num">' + ui.esc(d.price || '\u2014') + '</span></div>' +
      '    <div class="kv-item"><span class="kv-key">' + t('Platform') + '</span><span class="kv-val">' + ui.esc(p.platform || '\u2014') + '</span></div>' +
      '    <div class="kv-item full"><span class="kv-key">' + t('URL') + '</span><span class="kv-val mono">' + ui.esc(p.url) + '</span></div>' +
      '    <div class="kv-item full"><span class="kv-key">' + t('Description') + '</span><span class="kv-val">' + ui.esc(d.description || '') + '</span></div>' +
      '  </div>' +
      '  <div class="summary-strip mt-2">' +
      (d.bullets || []).map(function (b) { return '<span class="tag">' + ui.esc(b) + '</span>'; }).join('') +
      '  </div>' +
      '  ' + (specs ? '<hr class="hr"><div class="kv">' + specs + '</div>' : '') +
      '  <hr class="hr">' + renderImages(p) +
      '</div>';
  }

  function sectionTitle(icon, label) {
    return '<h2 class="section-h mb-2"><i class="ic" data-lucide="' + icon + '"></i>' + label + '</h2>';
  }

  /* ---------- AI 审核修改意见（合规改写） ---------- */
  function renderRewrite(rw) {
    if (!rw || (!rw.title && !(rw.bullets || []).length && !rw.description)) return '';
    var engineTag = rw.engine === 'llm'
      ? '<span class="tag"><i class="ic ic-sm" data-lucide="sparkles"></i> LLM ' + ui.esc('\u751f\u6210') + '</span>'
      : '<span class="tag"><i class="ic ic-sm" data-lucide="wrench"></i> Rules ' + ui.esc('\u751f\u6210') + '</span>';
    var html = '<div class="card">' +
      '<div class="card-head"><div class="stack"><span class="meta">' + t('Revision Suggestions') + '</span>' +
      '  <span class="section-title">AI \u5ba1\u6838\u4fee\u6539\u610f\u89c1</span>' +
      '  <span class="subtitle">\u57fa\u4e8e\u5ba1\u67e5\u53d1\u73b0\u751f\u6210\u7684\u5408\u89c4\u6539\u5199\u7248\u672c\uff0c\u53ef\u76f4\u63a5\u66ff\u6362\u4e0a\u67b6\u6587\u6848</span></div>' +
      engineTag + '</div><hr class="hr"><div class="stack">';
    if (rw.title) {
      html += '<div class="kv-item full"><span class="kv-key">\u5efa\u8bae\u6807\u9898</span><div class="code">' + ui.esc(rw.title) + '</div></div>';
    }
    if ((rw.bullets || []).length) {
      html += '<div class="kv-item full"><span class="kv-key">\u5efa\u8bae\u4e94\u70b9</span><div class="code">' +
        rw.bullets.map(function (b, i) { return ui.esc((i + 1) + '. ' + b); }).join('\n') + '</div></div>';
    }
    if (rw.description) {
      html += '<div class="kv-item full"><span class="kv-key">\u5efa\u8bae\u63cf\u8ff0</span><div class="code">' + ui.esc(rw.description) + '</div></div>';
    }
    if ((rw.notes || []).length) {
      html += '<div class="stack">' + rw.notes.map(function (n) {
        return '<div class="evidence">' + ui.esc(n) + '</div>';
      }).join('') + '</div>';
    }
    return html + '</div></div>';
  }

  /* ---------- exact report ---------- */
  function renderExact(detail) {
    var task = detail.task;
    var p = detail.products[0];
    /* 标题优先显示商品名，抽取失败时退回目标链接 */
    var productName = (p && p.data && p.data.name && p.data.name !== p.url) ? p.data.name
      : (p && p.name && p.name !== p.url) ? p.name : '';
    var headline = productName || task.target || '—';
    var html = '';
    html += '<div class="card">' +
      '<div class="card-head"><div class="stack"><span class="meta">' + t('Scan Information') + '</span>' +
      '  <span class="section-title">' + ui.esc(headline) + '</span></div>' +
      '  ' + ui.statusBadge(task.status) + '</div>' +
      '<hr class="hr">' +
      '<div class="kv">' +
      '  <div class="kv-item"><span class="kv-key">' + t('Scan Type') + '</span><span class="kv-val">' + t('Exact') + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">' + t('Status') + '</span><span class="kv-val">' + ui.esc(t(task.status)) + '</span></div>' +
      '  <div class="kv-item full"><span class="kv-key">' + t('URL') + '</span><span class="kv-val mono">' + ui.esc(task.target || '—') + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">' + t('Start Time') + '</span><span class="kv-val">' + ui.fmtTime(task.startedAt) + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">' + t('End Time') + '</span><span class="kv-val">' + ui.fmtTime(task.finishedAt) + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">' + t('Duration') + '</span><span class="kv-val">' + (task.startedAt && task.finishedAt ? ui.fmtDuration(task.finishedAt - task.startedAt) : '—') + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">' + t('Findings') + '</span><span class="kv-val num">' + (task.findingsCount || 0) + '</span></div>' +
      '</div></div>';

    if (p) {
      html += '<hr class="hr">' + renderProductInfo(p);
      if (visibleOcr(p).length) html += '<hr class="hr">' + sectionTitle('scan-line', t('OCR Results')) + renderOcr(p);
    }
    html += '<hr class="hr">' + sectionTitle('shield-alert', t('Findings')) + renderFindings(detail.findings);
    if (p && p.rewrite) html += '<hr class="hr">' + renderRewrite(p.rewrite);
    return html;
  }

  /* ---------- search report ---------- */
  function renderSearch(detail) {
    var task = detail.task;
    var d = task.discovery || {};
    var ss = detail.scanStats || {};
    var fs = detail.findingsStats || {};
    var sev = ['Critical', 'High', 'Medium', 'Low', 'Info'];

    var html = '';
    html += '<div class="card">' +
      '<div class="card-head"><div class="stack"><span class="meta">' + t('Scan Information') + '</span>' +
      '  <span class="section-title">' + ui.esc(task.platform || '') + ' \u00b7 \u201c' + ui.esc(task.keyword || '') + '\u201d</span></div>' +
      '  ' + ui.statusBadge(task.status) + '</div>' +
      '<hr class="hr">' +
      '<div class="kv">' +
      '  <div class="kv-item"><span class="kv-key">' + t('Scan Type') + '</span><span class="kv-val">' + t('Search') + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">' + t('Platform') + '</span><span class="kv-val">' + ui.esc(task.platform || '\u2014') + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">' + t('Keyword') + '</span><span class="kv-val">' + ui.esc(task.keyword || '\u2014') + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">' + t('Status') + '</span><span class="kv-val">' + ui.esc(t(task.status)) + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">' + t('Start Time') + '</span><span class="kv-val">' + ui.fmtTime(task.startedAt) + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">' + t('End Time') + '</span><span class="kv-val">' + ui.fmtTime(task.finishedAt) + '</span></div>' +
      '</div></div>';

    html += '<hr class="hr"><div class="grid-3">' +
      '<div class="stat-card"><span class="meta">' + t('Search pages') + '</span><span class="metric-value num">' + (d.searchPages || 0) + '</span></div>' +
      '<div class="stat-card"><span class="meta">' + t('Discovered') + '</span><span class="metric-value num">' + (d.productsDiscovered || 0) + '</span></div>' +
      '<div class="stat-card"><span class="meta">' + t('Duplicates / Invalid') + '</span><span class="metric-value num">' + (d.duplicates || 0) + ' / ' + (d.invalidResults || 0) + '</span></div>' +
      '</div>';

    html += '<hr class="hr"><div class="grid-3">' +
      '<div class="stat-card"><span class="meta">' + t('Completed') + '</span><span class="metric-value num">' + (ss.completed || 0) + '</span></div>' +
      '<div class="stat-card"><span class="meta">' + t('Scanning') + '</span><span class="metric-value num">' + (ss.scanning || 0) + '</span></div>' +
      '<div class="stat-card"><span class="meta">' + t('Pending / Failed') + '</span><span class="metric-value num">' + (ss.pending || 0) + ' / ' + (ss.failed || 0) + '</span></div>' +
      '</div>';

    html += '<hr class="hr">' + sectionTitle('shield-alert', t('Findings by Severity'));
    var chips = '';
    for (var s = 0; s < sev.length; s++) {
      chips += '<span class="badge ' + (sev[s] === 'Critical' ? 'badge-crit' : sev[s] === 'High' ? 'badge-high' : sev[s] === 'Medium' ? 'badge-med' : sev[s] === 'Low' ? 'badge-low' : 'badge-sevinfo') + '">' + t(sev[s]) + ' <b class="num">' + (fs[sev[s]] || 0) + '</b></span>';
    }
    html += '<div class="summary-strip">' + chips + '</div>';

    // product list
    html += '<hr class="hr">' + sectionTitle('package', t('Discovered Products'));
    var rows = '';
    for (var i = 0; i < detail.products.length; i++) {
      var p = detail.products[i];
      rows += '<tr class="row-link" data-prod="' + ui.esc(p.id) + '">' +
        '<td><div class="cell-main"><span class="cell-title">' + ui.esc(p.name) + '</span><span class="cell-sub mono">' + ui.esc(p.id) + '</span></div></td>' +
        '<td class="mono"><span class="truncate" style="max-width:220px;display:inline-block">' + ui.esc(p.url) + '</span></td>' +
        '<td>' + ui.statusBadge(p.status) + '</td>' +
        '<td>' + ui.riskBadge(p.riskLevel) + '</td>' +
        '<td class="num">' + (p.findingCount || 0) + '</td>' +
        '</tr>';
    }
    html += '<div class="table-wrap"><table class="table"><thead><tr><th>' + t('Product') + '</th><th>' + t('URL') + '</th><th>' + t('Status') + '</th><th>' + t('Risk') + '</th><th>' + t('Findings') + '</th></tr></thead><tbody>' + rows + '</tbody></table></div>';

    return html;
  }

  /* ---------- product detail view ---------- */
  async function showProduct(productId) {
    var detail = await reports.getReportDetail(taskId);
    var p = null;
    for (var i = 0; i < detail.products.length; i++) {
      if (detail.products[i].id === productId) { p = detail.products[i]; break; }
    }
    if (!p) return;
    var findings = detail.findings.filter(function (f) { return f.productId === productId; });
    el('report-view').classList.add('hidden');
    var pv = el('product-view');
    pv.classList.remove('hidden');
    el('product-body').innerHTML = renderProductInfo(p) +
      (visibleOcr(p).length ? '<hr class="hr">' + sectionTitle('scan-line', 'OCR Results') + renderOcr(p) : '') +
      '<hr class="hr">' + sectionTitle('shield-alert', 'Findings') + renderFindings(findings) +
      (p.rewrite ? '<hr class="hr">' + renderRewrite(p.rewrite) : '');
    ui.refreshIcons();
    fitThumbs(el('product-body'));
    window.scrollTo(0, 0);
  }

  function showReport() {
    el('product-view').classList.add('hidden');
    el('report-view').classList.remove('hidden');
    window.scrollTo(0, 0);
  }

  async function init() {
    ui.setActiveNav('reports');
    el('back-reports').addEventListener('click', function () { window.location.href = 'reports.html'; });
    el('back-report').addEventListener('click', showReport);

    if (!taskId) {
      el('report-view').innerHTML = '<div class="empty"><i class="ic ic-lg" data-lucide="file-text"></i><span>Select a report from the Reports page</span></div>';
      return;
    }

    var detail = await reports.getReportDetail(taskId);
    if (!detail) {
      el('report-view').innerHTML = '<div class="empty"><i class="ic ic-lg" data-lucide="file-x"></i><span>Report not found</span></div>';
      return;
    }

    var htmlBtn = el('html-report');
    if (htmlBtn) {
      htmlBtn.href = reports.htmlReportUrl(taskId);
      htmlBtn.classList.remove('hidden');
    }

    el('report-view').innerHTML = (detail.task.type === 'exact') ? renderExact(detail) : renderSearch(detail);
    ui.refreshIcons();
    fitThumbs(el('report-view'));

    el('report-view').addEventListener('click', function (e) {
      var row = e.target.closest('[data-prod]');
      if (row) showProduct(row.getAttribute('data-prod'));
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
