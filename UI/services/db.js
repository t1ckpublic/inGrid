/* inGrid — API client core + shared constants.
 * Replaces the old localStorage store: all data now lives in the Agent backend.
 * Exposes window.CP.store (constants + no-op legacy hooks) and window.CP.api.
 * Plain JavaScript (no ES modules).
 */
(function () {
  'use strict';

  var PLATFORMS = ['Amazon', 'eBay', 'Shopee', 'Lazada', 'Shopify', 'Temu', 'Walmart', 'AliExpress', 'Etsy', 'Rakuten', 'Mercari', 'Coupang', 'Flipkart', 'Allegro', 'MercadoLibre', 'OTTO', 'Zalando', 'Ozon', 'Wildberries', 'Taobao', 'Tmall', 'JD'];

  var SEVERITY_ORDER = { Critical: 0, High: 1, Medium: 2, Low: 3, Info: 4 };
  function severityRank(sev) { return SEVERITY_ORDER[sev] != null ? SEVERITY_ORDER[sev] : 5; }

  function uid(prefix) { return prefix + '-' + Math.random().toString(36).slice(2, 7).toUpperCase(); }
  function now() { return Date.now(); }

  function defaultSettings() {
    return {
      llm: { provider: 'OpenAI', apiKey: '', baseUrl: 'https://api.openai.com/v1', model: 'gpt-4o-mini' },
      vision: { provider: 'OpenAI-compatible', apiKey: '', baseUrl: '', model: '' },
      ocr: { provider: 'Built-in RapidOCR', apiKey: '', baseUrl: '', model: 'ch_PP-OCRv4' },
      agent: { endpoint: window.location.origin + '/api', apiKey: '', status: 'unknown' },
      scanner: { timeout: 30000, retryCount: 3, concurrentTasks: 4, requestDelay: 500 }
    };
  }

  function exactStages() {
    return ['URL validation', 'Page discovery', 'Product identification', 'Product information extraction',
      'Image extraction', 'OCR processing', 'AI compliance analysis', 'Report generation']
      .map(function (name) { return { name: name, status: 'pending', startedAt: null, finishedAt: null }; });
  }

  /* ---------------- REST helper ---------------- */
  function request(method, path, body) {
    var opts = { method: method, headers: { 'Accept': 'application/json' } };
    if (body !== undefined) {
      if (typeof FormData !== 'undefined' && body instanceof FormData) {
        opts.body = body; // boundary 由浏览器自动生成
      } else {
        opts.headers['Content-Type'] = 'application/json';
        opts.body = JSON.stringify(body);
      }
    }
    return fetch(path, opts).then(function (res) {
      if (res.status === 404 && method === 'GET') return null;
      if (!res.ok) {
        return res.json().catch(function () { return {}; }).then(function (data) {
          var detail = data.detail;
          var message = typeof detail === 'string' ? detail : Array.isArray(detail)
            ? detail.map(function (item) { return item.msg || '请求参数无效'; }).join('; ') : 'HTTP ' + res.status;
          var error = new Error(message);
          error.status = res.status;
          throw error;
        });
      }
      return res.json();
    });
  }

  window.CP = window.CP || {};
  window.CP.store = {
    uid: uid, now: now,
    PLATFORMS: PLATFORMS,
    severityRank: severityRank,
    defaultSettings: defaultSettings,
    exactStages: exactStages,
    /* legacy hooks kept as no-ops so js/common.js works unchanged */
    seedIfEmpty: function () {},
    riskOf: function () { return 'none'; }
  };
  window.CP.api = {
    get: function (path) { return request('GET', path); },
    post: function (path, body) { return request('POST', path, body); },
    put: function (path, body) { return request('PUT', path, body); },
    del: function (path) { return request('DELETE', path); }
  };
})();
