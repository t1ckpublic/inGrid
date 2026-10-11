/* Compliance Scanner — scan task API (Agent backend).
 * Same window.CP.scanService surface as before, now backed by real REST calls.
 * The scan engine runs server-side; CP.scanEngine.bootstrap is a no-op shim.
 */
(function () {
  'use strict';

  var api = window.CP.api;

  var EXACT_STAGES = window.CP.store.exactStages();
  var PRODUCT_STAGES = [
    'Page fetch', 'Product extraction', 'Text extraction', 'Image extraction',
    'OCR', 'Content analysis', 'Compliance analysis', 'Finding generation'
  ];

  window.CP = window.CP || {};
  window.CP.scanService = {
    EXACT_STAGES: EXACT_STAGES,
    PRODUCT_STAGES: PRODUCT_STAGES,
    createExactScan: function (target) {
      return api.post('/api/scans/exact', { target: target });
    },
    createSearchScan: function (platform, keyword) {
      return api.post('/api/scans/search', { platform: platform, keyword: keyword });
    },
    createImageScan: function (files, fields) {
      var body = new FormData();
      files.forEach(function (file) { body.append('files', file, file.name); });
      ['productName', 'brand', 'description', 'platform'].forEach(function (key) {
        body.append(key, (fields && fields[key]) || '');
      });
      return api.post('/api/scans/images', body);
    },
    getTasks: function () {
      return api.get('/api/scans');
    },
    getTask: function (taskId) {
      return api.get('/api/scans/' + encodeURIComponent(taskId));
    },
    getStatus: function (taskId) {
      return api.get('/api/scans/' + encodeURIComponent(taskId) + '/status');
    },
    stopScan: function (taskId) {
      return api.post('/api/scans/' + encodeURIComponent(taskId) + '/stop');
    },
    resumeScan: function (taskId) {
      return api.post('/api/scans/' + encodeURIComponent(taskId) + '/resume');
    },
    deleteTask: function (taskId) {
      return api.del('/api/scans/' + encodeURIComponent(taskId)).then(function () { return true; });
    },
    /* 文本直审：OCR + LLM/RAG 之外的快速规则审查通道 */
    quickReview: function (text, platform) {
      return api.post('/api/review', { text: text, platform: platform });
    }
  };
  /* The engine lives server-side now; keep the shim for js/common.js. */
  window.CP.scanEngine = { bootstrap: function () {} };
})();
