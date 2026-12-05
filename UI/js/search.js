/* inGrid — New scan page controller.
 * 新建扫描已重构为浏览器扩展「商品页直送」：本页负责扩展安装检测与下载指引。
 * 扩展送达的扫描在 Projects 页跟踪；本页保留 running-tasks banner 与 Quick Review。
 */
(function () {
  'use strict';

  var ui = window.CP.ui;
  var scan = window.CP.scanService;
  var store = window.CP.store;

  var state = { bannerTimer: null, imageTimer: null, images: [], imageBusy: false, imageTaskId: null, disposed: false };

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
      badge.textContent = t('Installed') + ' · v' + version;
      el('ext-version').textContent = version;
    } else {
      badge.className = 'badge badge-sevinfo';
      badge.textContent = t('Not installed');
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
      HIGH: ['badge-crit', t('HIGH Critical')],
      MEDIUM: ['badge-high', t('MEDIUM Moderate')],
      LOW: ['badge-low', t('LOW Low risk')],
      PASS: ['badge-success', t('PASS Passed')]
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
        ' · ' + t('Absence of findings does not guarantee safety: design-patent / trademark image comparison is not covered.') + '</div>';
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

  /* ---------- 本地图片上传 ---------- */
  function imageError(message) {
    el('image-error').textContent = message || '';
    el('image-error').classList.toggle('hidden', !message);
  }

  function releaseImages() {
    state.images.forEach(function (item) { URL.revokeObjectURL(item.url); });
    state.images = [];
  }

  function renderImagePreviews() {
    el('image-previews').innerHTML = state.images.map(function (item, i) {
      return '<figure class="image-preview"><img src="' + ui.esc(item.url) + '" alt="' + ui.esc(item.file.name) + '">' +
        '<figcaption><b>IMG-' + (i + 1) + '</b> · ' + ui.esc(item.file.name) + '</figcaption>' +
        '<button type="button" class="btn btn-sm btn-secondary" data-remove-image="' + i + '" aria-label="' + t('Remove') + ' ' + ui.esc(item.file.name) + '">' + t('Remove') + '</button></figure>';
    }).join('');
    var bytes = state.images.reduce(function (sum, item) { return sum + item.file.size; }, 0);
    el('image-count').textContent = state.images.length ? state.images.length + ' / 8 ' + t('images') + ' · ' + (bytes / 1048576).toFixed(2) + ' / 32 MiB' : t('No images selected yet');
    el('btn-images').disabled = state.imageBusy || !state.images.length;
  }

  async function addImages(files) {
    if (state.imageBusy) return;
    files = Array.prototype.slice.call(files || []);
    if (!files.length) return;
    state.imageBusy = true;
    el('image-fields').disabled = true;
    imageError('');
    var added = [];
    try {
      if (state.images.length + files.length > 8) throw new Error(t('Up to 8 images per batch.'));
      var bytes = state.images.reduce(function (sum, item) { return sum + item.file.size; }, 0);
      files.forEach(function (file) {
        if (['image/jpeg', 'image/png', 'image/webp'].indexOf(file.type) === -1) throw new Error(t('Only JPEG, PNG, WebP are supported: ') + file.name);
        if (!file.size || file.size > 8 * 1048576) throw new Error(t('Image cannot be empty and each image max 8 MiB: ') + file.name);
        bytes += file.size;
      });
      if (bytes > 32 * 1048576) throw new Error(t('Total size of this batch cannot exceed 32 MiB.'));
      for (var i = 0; i < files.length; i++) {
        var item = { file: files[i], url: URL.createObjectURL(files[i]) };
        added.push(item);
        await new Promise(function (resolve, reject) {
          var image = new Image();
          var timeout = setTimeout(function () { image.src = ''; reject(new Error(t('Image decoding timed out.'))); }, 10000);
          image.onload = function () {
            clearTimeout(timeout);
            if (!image.naturalWidth || !image.naturalHeight || image.naturalWidth * image.naturalHeight > 20000000) reject(new Error(t('Each image max 20MP.')));
            else resolve();
          };
          image.onerror = function () { clearTimeout(timeout); reject(new Error(t('Image cannot be decoded — remove the corrupted file.'))); };
          image.src = item.url;
        });
      }
      if (state.disposed) { added.forEach(function (item) { URL.revokeObjectURL(item.url); }); return; }
      state.images = state.images.concat(added);
    } catch (err) {
      added.forEach(function (item) { URL.revokeObjectURL(item.url); });
      imageError(err.message || t('Image validation failed.'));
    } finally {
      state.imageBusy = false;
      el('image-fields').disabled = false;
      el('image-files').value = '';
      renderImagePreviews();
    }
  }

  function imageTaskLinks(id) {
    return '<div class="summary-strip"><a class="btn btn-secondary btn-sm" href="report-detail.html?id=' + encodeURIComponent(id) + '">' + t('View full report') + '</a>' +
      '<a class="btn btn-secondary btn-sm" href="projects.html">' + t('Track / stop / resume on the Projects page') + '</a></div>';
  }

  async function pollImageTask() {
    if (state.disposed || !state.imageTaskId) return;
    var id = state.imageTaskId;
    var result = el('image-result');
    try {
      var response = await scan.getStatus(id);
      if (!response) throw new Error(t('Task does not exist or has been deleted.'));
      var task = response.task || response;
      var running = task.status === 'running' || task.status === 'pending' || task.status === 'queued';
      var stage = (task.stages || []).filter(function (s) { return s.status === 'running'; })[0];
      result.innerHTML = '<div class="flex items-center gap-2">' + (running ? '<span class="spinner"></span>' : '') +
        ui.statusBadge(task.status) + '<span>' + ui.esc(stage ? t(stage.name) : t('Image review task')) + ' · ' + Math.max(0, Math.min(100, Number(task.progress) || 0)) + '%</span></div>' +
        (task.error ? '<p class="image-error">' + ui.esc(task.error) + '</p>' : '') +
        '<p class="hint">' + t('Task completion does not mean all checks succeeded; see actual coverage and per-image status in the report.') + '</p>' + imageTaskLinks(id);
      if (running && !state.disposed) state.imageTimer = setTimeout(pollImageTask, 1500);
      else { state.imageBusy = false; el('image-fields').disabled = false; renderImagePreviews(); }
    } catch (err) {
      result.innerHTML = '<p class="image-error">' + t('Failed to update status: ') + ui.esc(err.message) + t('. The task may still be running in the background — do not resubmit.') + '</p>' + imageTaskLinks(id) +
        '<button class="btn btn-secondary btn-sm" type="button" id="retry-image-status">' + t('Retry status query') + '</button>';
      el('retry-image-status').addEventListener('click', pollImageTask);
    }
    ui.refreshIcons();
  }

  async function submitImages(e) {
    e.preventDefault();
    if (state.imageBusy) return;
    if (!state.images.length) { imageError(t('Select images to review first.')); return; }
    state.imageBusy = true;
    el('image-fields').disabled = true;
    imageError('');
    var result = el('image-result');
    result.classList.remove('hidden');
    result.innerHTML = '<div class="flex items-center gap-2"><span class="spinner"></span>' + t('Uploading and creating review task…') + '</div>';
    try {
      var task = await scan.createImageScan(state.images.map(function (item) { return item.file; }), {
        productName: el('image-product-name').value.trim(), brand: el('image-brand').value.trim(),
        description: el('image-description').value.trim(), platform: el('image-platform').value,
        market: el('image-market').value.trim()
      });
      task = task && (task.task || task);
      if (!task || !task.id) throw new Error(t('Server did not return a task ID — check the Projects page first to avoid duplicate uploads.'));
      state.imageTaskId = task.id;
      releaseImages();
      renderImagePreviews();
      pollImageTask();
      refreshBanner().catch(function () {});
    } catch (err) {
      result.textContent = t('Upload failed: ') + (err.message || t('Please try again later.')) + t(' If the network was interrupted, check the Projects page for a created task first.');
      state.imageBusy = false;
      el('image-fields').disabled = false;
      renderImagePreviews();
    }
  }

  function initImages() {
    el('image-platform').innerHTML = '<option value="">' + t('Unspecified') + '</option>' + store.PLATFORMS.map(function (p) { return '<option>' + ui.esc(p) + '</option>'; }).join('');
    el('image-files').addEventListener('change', function () { addImages(this.files); });
    el('image-previews').addEventListener('click', function (e) {
      var button = e.target.closest('[data-remove-image]');
      if (!button || state.imageBusy) return;
      var index = Number(button.getAttribute('data-remove-image'));
      URL.revokeObjectURL(state.images[index].url);
      state.images.splice(index, 1);
      imageError('');
      renderImagePreviews();
    });
    var zone = el('image-dropzone');
    ['dragenter', 'dragover'].forEach(function (event) { zone.addEventListener(event, function (e) { e.preventDefault(); if (!state.imageBusy) zone.classList.add('dragover'); }); });
    ['dragleave', 'drop'].forEach(function (event) { zone.addEventListener(event, function (e) { e.preventDefault(); zone.classList.remove('dragover'); }); });
    zone.addEventListener('drop', function (e) { if (e.dataTransfer) addImages(e.dataTransfer.files); });
    el('form-images').addEventListener('submit', submitImages);
    window.addEventListener('pagehide', function () {
      state.disposed = true;
      clearTimeout(state.imageTimer);
      clearInterval(state.bannerTimer);
      releaseImages();
    });
    window.addEventListener('pageshow', function (e) {
      if (!e.persisted) return;
      state.disposed = false;
      renderImagePreviews();
      if (state.imageTaskId) pollImageTask();
      refreshBanner().catch(function () {});
    });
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
    initImages();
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
