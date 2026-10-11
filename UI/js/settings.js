/* Compliance Scanner — Settings page controller.
 * Edits LLM / OCR / Compliance Agent / Scanner / Preferences configuration.
 * 自动保存：编辑后防抖保存；离开页面（pagehide）兜底保存。
 */
(function () {
  'use strict';

  var ui = window.CP.ui;
  var svc = window.CP.settingsService;

  function el(id) { return ui.byId(id); }
  function val(id) { return el(id).value; }

  function t(k) {
    var i18n = window.CP.i18n;
    return (i18n && i18n.t) ? i18n.t(k) : k;
  }

  var ready = false;       // 初始加载完成前不触发自动保存
  var saveTimer = null;

  function populateProviders() {
    ['llm', 'vision', 'ocr'].forEach(function (kind) {
      el(kind + '-provider').innerHTML = svc.PROVIDERS[kind].map(function (p) {
        return '<option>' + ui.esc(p) + '</option>';
      }).join('');
    });
  }

  function load() {
    return svc.getSettings().then(function (s) {
      el('llm-provider').value = s.llm.provider;
      el('llm-key').value = s.llm.apiKey || '';
      el('llm-base').value = s.llm.baseUrl || '';
      el('llm-model').value = s.llm.model || '';
      el('vision-provider').value = s.vision.provider;
      el('vision-key').value = s.vision.apiKey || '';
      el('vision-base').value = s.vision.baseUrl || '';
      el('vision-model').value = s.vision.model || '';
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
      el('ui-language').value = (s.ui && s.ui.language) || 'en';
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
    wrap.innerHTML = '<span class="' + m[0] + '"></span><span>' + t(m[1]) + '</span>';
  }

  function collect() {
    return {
      llm: {
        provider: val('llm-provider'), apiKey: val('llm-key'),
        baseUrl: val('llm-base'), model: val('llm-model')
      },
      vision: {
        provider: val('vision-provider'), apiKey: val('vision-key'),
        baseUrl: val('vision-base'), model: val('vision-model')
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
      },
      ui: { language: val('ui-language') || 'en' }
    };
  }

  function note(text) {
    var n = el('autosave-note');
    if (n) n.textContent = text;
  }

  function persist(silent) {
    return svc.saveSettings(collect()).then(function () {
      var ts = new Date();
      var hh = String(ts.getHours()).padStart(2, '0');
      var mm = String(ts.getMinutes()).padStart(2, '0');
      note(t('Auto-saved') + ' ' + hh + ':' + mm + ' \u00b7 ' + t('Changes are saved automatically.'));
      if (!silent) ui.toast(t('Settings saved'));
    }).catch(function (err) {
      note('保存失败：' + err.message);
      ui.toast('保存失败，请重试。');
    });
  }

  /* 防抖自动保存 */
  function scheduleAutoSave() {
    if (!ready) return;
    clearTimeout(saveTimer);
    note(t('Saving\u2026'));
    saveTimer = setTimeout(function () { persist(true); }, 700);
  }

  /* 离开页面兜底保存（keepalive 保证请求发出） */
  function persistOnLeave() {
    if (!ready) return;
    try {
      fetch('/api/settings', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(collect()),
        keepalive: true
      });
    } catch (e) {}
  }

  function testConnection(kind) {
    var config;
    var btn = el('test-' + kind);
    if (btn.disabled || !ready) return;
    if (kind === 'vision' && !window.confirm('\u5c06\u5411\u5f53\u524d\u89c6\u89c9 API \u53d1\u9001\u7a0b\u5e8f\u751f\u6210\u7684\u6d4b\u8bd5\u56fe\u7247\uff0c\u53ef\u80fd\u4ea7\u751f\u6a21\u578b\u8d39\u7528\u3002\u662f\u5426\u7ee7\u7eed\uff1f')) return;
    if (kind === 'agent') config = { endpoint: val('agent-endpoint'), apiKey: val('agent-key') };
    else config = {
      provider: val(kind + '-provider'), baseUrl: val(kind + '-base'),
      endpoint: val(kind + '-base'), apiKey: val(kind + '-key'), model: val(kind + '-model')
    };
    var orig = btn.innerHTML;
    var result = kind === 'vision' ? el('vision-test-result') : null;
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner"></span> ' + t('Testing\u2026');
    if (result) result.textContent = '\u6b63\u5728\u9a8c\u8bc1\u56fe\u7247\u7406\u89e3\u80fd\u529b\u2026';
    svc.testConnection(kind, config).then(function (res) {
      if (!res) throw new Error('\u6d4b\u8bd5\u63a5\u53e3\u672a\u8fd4\u56de\u7ed3\u679c\u3002');
      if (kind === 'agent') renderAgentStatus(res.ok ? 'connected' : 'failed');
      var message = (res.ok ? '\u6210\u529f\uff1a' : '\u5931\u8d25\uff1a') + res.message + (res.latencyMs != null ? ' (' + res.latencyMs + 'ms)' : '');
      if (result) result.textContent = message;
      ui.toast((kind === 'agent' ? 'Agent' : kind.toUpperCase()) + ': ' + message);
    }).catch(function (err) {
      if (kind === 'agent') renderAgentStatus('failed');
      if (result) result.textContent = '\u6d4b\u8bd5\u5931\u8d25\uff1a' + err.message;
      ui.toast('\u6d4b\u8bd5\u5931\u8d25\uff1a' + err.message);
    }).finally(function () {
      btn.disabled = false;
      btn.innerHTML = orig;
      ui.refreshIcons();
    });
  }

  function init() {
    ui.setActiveNav('settings');
    populateProviders();
    load().then(function () {
      ready = true;
    }).catch(function (err) { note('设置加载失败：' + err.message); });

    el('save').addEventListener('click', function () { if (ready) persist(false); });
    el('test-vision').addEventListener('click', function () { testConnection('vision'); });
    el('test-llm').addEventListener('click', function () { testConnection('llm'); });
    el('test-ocr').addEventListener('click', function () { testConnection('ocr'); });
    el('test-agent').addEventListener('click', function () { testConnection('agent'); });

    /* 自动保存：任意字段编辑后防抖保存 */
    var content = document.querySelector('.content');
    content.addEventListener('input', scheduleAutoSave);
    content.addEventListener('change', scheduleAutoSave);

    /* 语言切换即时生效（自动保存会带上 ui.language） */
    el('ui-language').addEventListener('change', function () {
      if (window.CP.i18n) window.CP.i18n.setLang(this.value);
    });

    /* 离开页面兜底保存 */
    window.addEventListener('pagehide', persistOnLeave);
    window.addEventListener('beforeunload', persistOnLeave);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
