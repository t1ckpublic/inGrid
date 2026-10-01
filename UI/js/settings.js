/* Compliance Scanner — Settings page controller.
 * Edits LLM / OCR / Compliance Agent / Scanner configuration and tests connections.
 */
(function () {
  'use strict';

  var ui = window.CP.ui;
  var svc = window.CP.settingsService;

  function el(id) { return ui.byId(id); }
  function val(id) { return el(id).value; }

  function populateProviders() {
    svc.getSettings().then(function (s) {
      var llm = svc.PROVIDERS.llm;
      var ocr = svc.PROVIDERS.ocr;
      el('llm-provider').innerHTML = llm.map(function (p) { return '<option>' + ui.esc(p) + '</option>'; }).join('');
      el('ocr-provider').innerHTML = ocr.map(function (p) { return '<option>' + ui.esc(p) + '</option>'; }).join('');
      el('llm-provider').value = s.llm.provider;
      el('ocr-provider').value = s.ocr.provider;
    });
  }

  function load() {
    svc.getSettings().then(function (s) {
      el('llm-provider').value = s.llm.provider;
      el('llm-key').value = s.llm.apiKey || '';
      el('llm-base').value = s.llm.baseUrl || '';
      el('llm-model').value = s.llm.model || '';
      el('ocr-provider').value = s.ocr.provider;
      el('ocr-key').value = s.ocr.apiKey || '';
      el('ocr-base').value = s.ocr.baseUrl || '';
      el('ocr-model').value = s.ocr.model || '';
      el('agent-endpoint').value = s.agent.endpoint || '';
      el('agent-key').value = s.agent.apiKey || '';
      el('scanner-timeout').value = s.scanner.timeout;
      el('scanner-retry').value = s.scanner.retryCount;
      el('scanner-concurrent').value = s.scanner.concurrentTasks;
      el('scanner-delay').value = s.scanner.requestDelay;
      renderAgentStatus(s.agent.status || 'unknown');
    });
  }

  function renderAgentStatus(status) {
    var wrap = el('agent-status');
    var map = {
      ok: ['live-dot ok', 'Connected'],
      connected: ['live-dot ok', 'Connected'],
      unknown: ['live-dot', 'Not tested'],
      error: ['live-dot err', 'Failed'],
      failed: ['live-dot err', 'Failed']
    };
    var m = map[status] || ['live-dot', 'Not tested'];
    wrap.innerHTML = '<span class="' + m[0] + '"></span><span>' + m[1] + '</span>';
  }

  function collect() {
    return {
      llm: {
        provider: val('llm-provider'), apiKey: val('llm-key'),
        baseUrl: val('llm-base'), model: val('llm-model')
      },
      ocr: {
        provider: val('ocr-provider'), apiKey: val('ocr-key'),
        baseUrl: val('ocr-base'), model: val('ocr-model')
      },
      agent: { endpoint: val('agent-endpoint'), apiKey: val('agent-key'), status: 'unknown' },
      scanner: {
        timeout: parseInt(val('scanner-timeout'), 10) || 30000,
        retryCount: parseInt(val('scanner-retry'), 10) || 3,
        concurrentTasks: parseInt(val('scanner-concurrent'), 10) || 4,
        requestDelay: parseInt(val('scanner-delay'), 10) || 500
      }
    };
  }

  function testConnection(kind) {
    var config;
    var btn = el('test-' + kind);
    if (kind === 'agent') config = { endpoint: val('agent-endpoint'), apiKey: val('agent-key') };
    else config = {
      provider: val(kind + '-provider'),
      baseUrl: val(kind + '-base'),
      endpoint: val(kind + '-base'),
      apiKey: val(kind + '-key'),
      model: val(kind + '-model')
    };
    var orig = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner"></span> Testing…';
    svc.testConnection(kind, config).then(function (res) {
      btn.disabled = false;
      btn.innerHTML = orig;
      if (kind === 'agent') renderAgentStatus(res.ok ? 'connected' : 'failed');
      ui.toast((kind === 'agent' ? 'Agent' : kind.toUpperCase()) + ': ' + res.message + ' (' + res.latencyMs + 'ms)');
      ui.refreshIcons();
    });
  }

  function save() {
    svc.saveSettings(collect()).then(function () {
      ui.toast('Settings saved');
    });
  }

  function init() {
    ui.setActiveNav('settings');
    populateProviders();
    load();

    el('save').addEventListener('click', save);
    el('test-llm').addEventListener('click', function () { testConnection('llm'); });
    el('test-ocr').addEventListener('click', function () { testConnection('ocr'); });
    el('test-agent').addEventListener('click', function () { testConnection('agent'); });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
