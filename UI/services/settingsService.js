/* inGrid — settings API (Agent backend).
 * 大模型配置支持同类型多配置（profiles）。testConnection 是真实探测：
 * LLM/远程 OCR -> GET {baseUrl}/models 或发测试图，视觉 -> 发程序生成的图片核对像素事实，
 * 内置 OCR -> 引擎自检，Agent -> 自身健康检查。
 */
(function () {
  'use strict';

  var api = window.CP.api;

  var PROVIDERS = {
    llm: ['OpenAI', 'Anthropic', 'Azure OpenAI', 'Google Gemini', 'Custom'],
    vision: ['OpenAI-compatible', 'Custom'],
    /* 只列真实接入的引擎：内置 RapidOCR 与 OpenAI 兼容远程视觉 OCR（§6.3 不虚构未接入的引擎） */
    ocr: ['Built-in RapidOCR', 'OpenAI-compatible']
  };

  function configPayload(kind, config) {
    var payload = { kind: kind };
    if (config) {
      ['provider', 'baseUrl', 'endpoint', 'apiKey', 'model', 'profileId'].forEach(function (key) {
        if (config[key] !== undefined && config[key] !== null) payload[key] = config[key];
      });
    }
    return payload;
  }

  window.CP = window.CP || {};
  window.CP.settingsService = {
    PROVIDERS: PROVIDERS,
    getSettings: function () {
      return api.get('/api/settings').then(function (s) {
        var fallback = window.CP.store.defaultSettings();
        s = s || fallback;
        s.vision = Object.assign({}, fallback.vision, s.vision || {});
        s.llmProfiles = s.llmProfiles || { llm: [], vision: [], ocr: [] };
        s.activeProfile = s.activeProfile || {};
        s.modelPool = s.modelPool || { enabled: false };
        return s;
      });
    },
    saveSettings: function (settings) {
      return api.put('/api/settings', settings);
    },
    testConnection: function (kind, config) {
      return api.post('/api/settings/test', configPayload(kind, config));
    },
    /* 拉取服务商模型列表（GET /models），供配置弹窗选择模型 ID */
    listModels: function (kind, config) {
      return api.post('/api/settings/models', configPayload(kind, config));
    },
    poolStatus: function () {
      return api.get('/api/settings/pool');
    },
    poolReset: function (payload) {
      return api.post('/api/settings/pool/reset', payload || {});
    }
  };
})();
