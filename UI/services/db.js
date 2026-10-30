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
      /* 同类型多配置：每条 profile 为一个模型/引擎端点；activeProfile 指定主用配置 */
      llmProfiles: { llm: [], vision: [], ocr: [] },
      activeProfile: { llm: '', vision: '', ocr: '' },
      modelPool: { enabled: false },
      agent: { endpoint: window.location.origin + '/api', apiKey: '', status: 'unknown' },
      scanner: { timeout: 30000, retryCount: 3, concurrentTasks: 4, requestDelay: 500 }
    };
  }

  function exactStages() {
    return ['URL validation', 'Page discovery', 'Product identification', 'Product information extraction',
      'Image extraction', 'OCR processing', 'AI compliance analysis', 'Report generation']
      .map(function (name) { return { name: name, status: 'pending', startedAt: null, finishedAt: null }; });
  }

  /* ---------------- 会话与 REST helper ----------------
   * 所有 API 请求先确保已登录：未登录（401）跳转登录页并携带 next 回跳地址。
   * 写请求自动附带与会话绑定的 X-CSRF-Token。
   */
  var sessionPromise = null;

  function loginUrl() {
    var next = window.location.pathname.split('/').pop() + window.location.search;
    return 'login.html' + (next && next !== 'login.html' ? '?next=' + encodeURIComponent(next) : '');
  }

  function redirectToLogin() {
    sessionPromise = null;
    window.location.href = loginUrl();
  }

  function ensureSession() {
    if (!sessionPromise) {
      sessionPromise = fetch('/api/auth/me', { headers: { 'Accept': 'application/json' } })
        .then(function (res) {
          if (res.status === 401) {
            window.location.href = loginUrl();
            throw new Error('Not authenticated');
          }
          if (!res.ok) throw new Error('HTTP ' + res.status);
          return res.json();
        })
        .then(function (data) {
          window.CP.session = data;
          return data;
        })
        .catch(function (err) {
          sessionPromise = null;
          throw err;
        });
    }
    return sessionPromise;
  }

  function errorMessage(data, status) {
    var detail = data && data.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail)) {
      return detail.map(function (item) { return item.msg || '请求参数无效'; }).join('; ');
    }
    return 'HTTP ' + status;
  }

  /* 单个请求返回 401 只说明"这次调用未被认证"：先复核会话是否真的失效，
     确认真失效才跳登录页，避免个别接口的 401 把已登录用户直接踢出。 */
  function confirmSessionGone(error) {
    return fetch('/api/auth/me', { headers: { 'Accept': 'application/json' } })
      .then(function (probe) {
        if (probe.status === 401) redirectToLogin();
        throw error;
      })
      .catch(function () { throw error; });
  }

  function request(method, path, body) {
    return ensureSession().then(function (session) {
      var opts = { method: method, headers: { 'Accept': 'application/json' } };
      if (method !== 'GET' && session && session.csrf) {
        opts.headers['X-CSRF-Token'] = session.csrf;
      }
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
        if (res.ok) return res.json();
        return res.json().catch(function () { return {}; }).then(function (data) {
          var error = new Error(errorMessage(data, res.status));
          error.status = res.status;
          if (res.status === 401) return confirmSessionGone(error);
          throw error;
        });
      });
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
  window.CP.auth = {
    ensure: ensureSession,
    logout: function () {
      return request('POST', '/api/auth/logout').catch(function () {}).then(function () {
        sessionPromise = null;
        window.location.href = 'login.html';
      });
    }
  };
})();
