/* inGrid — Models page controller（Improvement.md §6：大模型配置独立页）。
 * 文本模型 / 视觉模型 / OCR 三个标签页；保存时与缓存的其余设置段合并，
 * 不覆盖设置页维护的 Agent / Scanner / UI 配置。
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

  var ready = false;
  var saveTimer = null;
  var cached = null;  // 服务端完整设置，用于合并未在本页编辑的段落

  function populateProviders() {
    ['llm', 'vision', 'ocr'].forEach(function (kind) {
      el(kind + '-provider').innerHTML = svc.PROVIDERS[kind].map(function (p) {
        return '<option>' + ui.esc(p) + '</option>';
      }).join('');
    });
  }

  function load() {
    return svc.getSettings().then(function (s) {
      cached = s;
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
    });
  }

  function collect() {
    var base = cached || {};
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
      /* 其余段落原样带回，避免覆盖设置页的配置 */
      agent: base.agent || { endpoint: '', apiKey: '', status: 'unknown' },
      scanner: base.scanner || { timeout: 30000, retryCount: 3, concurrentTasks: 4, requestDelay: 500 },
      ui: base.ui || { language: 'en' }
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
      note(t('Auto-saved') + ' ' + hh + ':' + mm + ' · ' + t('Changes are saved automatically.'));
      if (!silent) ui.toast(t('Settings saved'));
    }).catch(function (err) {
      note('保存失败：' + err.message);
      ui.toast('保存失败，请重试。');
    });
  }

  function scheduleAutoSave() {
    if (!ready) return;
    clearTimeout(saveTimer);
    note(t('Saving…'));
    saveTimer = setTimeout(function () { persist(true); }, 700);
  }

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
    var btn = el('test-' + kind);
    if (btn.disabled || !ready) return;
    if (kind === 'vision' && !window.confirm('将向当前视觉 API 发送程序生成的测试图片，可能产生模型费用。是否继续？')) return;
    var config = {
      provider: val(kind + '-provider'), baseUrl: val(kind + '-base'),
      endpoint: val(kind + '-base'), apiKey: val(kind + '-key'), model: val(kind + '-model')
    };
    var orig = btn.innerHTML;
    var result = kind === 'vision' ? el('vision-test-result') : null;
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner"></span> ' + t('Testing…');
    if (result) result.textContent = '正在验证图片理解能力…';
    svc.testConnection(kind, config).then(function (res) {
      if (!res) throw new Error('测试接口未返回结果。');
      var message = (res.ok ? '成功：' : '失败：') + res.message + (res.latencyMs != null ? ' (' + res.latencyMs + 'ms)' : '');
      if (result) result.textContent = message;
      ui.toast(kind.toUpperCase() + ': ' + message);
    }).catch(function (err) {
      if (result) result.textContent = '测试失败：' + err.message;
      ui.toast('测试失败：' + err.message);
    }).finally(function () {
      btn.disabled = false;
      btn.innerHTML = orig;
      ui.refreshIcons();
    });
  }

  /* 标签页切换 */
  function switchTab(name) {
    var tabs = document.querySelectorAll('.model-tab');
    for (var i = 0; i < tabs.length; i++) {
      tabs[i].classList.toggle('active', tabs[i].getAttribute('data-tab') === name);
    }
    var panels = document.querySelectorAll('[data-panel]');
    for (var j = 0; j < panels.length; j++) {
      panels[j].classList.toggle('hidden', panels[j].getAttribute('data-panel') !== name);
    }
  }

  function init() {
    ui.setActiveNav('models');
    populateProviders();
    load().then(function () {
      ready = true;
    }).catch(function (err) { note('设置加载失败：' + err.message); });

    document.querySelector('.model-tabs').addEventListener('click', function (e) {
      var tab = e.target.closest('.model-tab');
      if (tab) switchTab(tab.getAttribute('data-tab'));
    });

    el('save').addEventListener('click', function () { if (ready) persist(false); });
    el('test-llm').addEventListener('click', function () { testConnection('llm'); });
    el('test-vision').addEventListener('click', function () { testConnection('vision'); });
    el('test-ocr').addEventListener('click', function () { testConnection('ocr'); });

    var content = document.querySelector('.content');
    content.addEventListener('input', scheduleAutoSave);
    content.addEventListener('change', scheduleAutoSave);

    window.addEventListener('pagehide', persistOnLeave);
    window.addEventListener('beforeunload', persistOnLeave);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
