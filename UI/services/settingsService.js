/* Compliance Scanner — settings API (Agent backend).
 * testConnection performs a REAL probe: LLM -> GET {baseUrl}/models,
 * OCR -> built-in RapidOCR engine status, Agent -> self health-check.
 */
(function () {
  'use strict';

  var api = window.CP.api;

  var PROVIDERS = {
    llm: ['OpenAI', 'Anthropic', 'Azure OpenAI', 'Google Gemini', 'Custom'],
    ocr: ['Built-in RapidOCR', 'Google Cloud Vision', 'Azure Computer Vision', 'Amazon Textract', 'Custom']
  };

  window.CP = window.CP || {};
  window.CP.settingsService = {
    PROVIDERS: PROVIDERS,
    getSettings: function () {
      return api.get('/api/settings').then(function (s) {
        return s || window.CP.store.defaultSettings();
      });
    },
    saveSettings: function (settings) {
      return api.put('/api/settings', settings);
    },
    testConnection: function (kind, config) {
      var payload = { kind: kind };
      if (config) {
        payload.provider = config.provider;
        payload.baseUrl = config.baseUrl;
        payload.endpoint = config.endpoint;
        payload.apiKey = config.apiKey;
        payload.model = config.model;
      }
      return api.post('/api/settings/test', payload);
    }
  };
})();
