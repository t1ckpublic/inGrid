/* inGrid — Settings page controller.
 * 偏好 / Compliance Agent / Scanner / API Token。
 * 模型配置（LLM / Vision / OCR）已迁至 models.html（Improvement.md §6）；
 * 保存时从缓存带回模型段落，避免覆盖。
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
  var cached = null;       // 服务端完整设置（模型段落原样带回）

  function load() {
    return svc.getSettings().then(function (s) {
      cached = s;
      el('agent-endpoint').value = s.agent.endpoint || '';
      el('agent-key').value = s.agent.apiKey || '';
      el('scanner-timeout').value = s.scanner.timeout;
      el('scanner-retry').value = s.scanner.retryCount;
      el('scanner-concurrent').value = s.scanner.concurrentTasks;
      el('scanner-delay').value = s.scanner.requestDelay;
      el('scanner-max-images').value = s.scanner.maxImages || 24;
      el('scanner-exclude-urls').value = s.scanner.excludeUrlPatterns || '';
      el('scanner-exclude-keywords').value = s.scanner.excludeTextKeywords || '';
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
    var base = cached || {};
    return {
      /* 模型段落在 models.html 维护，这里原样带回（含同类型多配置与模型池开关） */
      llm: base.llm || {},
      vision: base.vision || {},
      ocr: base.ocr || {},
      llmProfiles: base.llmProfiles || { llm: [], vision: [], ocr: [] },
      activeProfile: base.activeProfile || { llm: '', vision: '', ocr: '' },
      modelPool: base.modelPool || { enabled: false },
      agent: { endpoint: val('agent-endpoint'), apiKey: val('agent-key'), status: 'unknown' },
      scanner: {
        timeout: parseInt(val('scanner-timeout'), 10) || 30000,
        retryCount: parseInt(val('scanner-retry'), 10) || 3,
        concurrentTasks: parseInt(val('scanner-concurrent'), 10) || 4,
        requestDelay: parseInt(val('scanner-delay'), 10) || 500,
        maxImages: Math.max(1, Math.min(parseInt(val('scanner-max-images'), 10) || 24, 40)),
        excludeUrlPatterns: val('scanner-exclude-urls'),
        excludeTextKeywords: val('scanner-exclude-keywords')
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
      note(t('Auto-saved') + ' ' + hh + ':' + mm + ' · ' + t('Changes are saved automatically.'));
      if (!silent) ui.toast(t('Settings saved'));
    }).catch(function (err) {
      note(t('Save failed: ') + err.message);
      ui.toast(t('Save failed, please try again.'));
    });
  }

  /* 防抖自动保存 */
  function scheduleAutoSave() {
    if (!ready) return;
    clearTimeout(saveTimer);
    note(t('Saving…'));
    saveTimer = setTimeout(function () { persist(true); }, 700);
  }

  /* 离开页面兜底保存（keepalive 保证请求发出；带 CSRF 头，否则被 403 拒绝） */
  function persistOnLeave() {
    if (!ready) return;
    var session = window.CP.session;
    if (!session || !session.csrf) return;
    try {
      fetch('/api/settings', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': session.csrf },
        body: JSON.stringify(collect()),
        keepalive: true
      });
    } catch (e) {}
  }

  function testAgent() {
    var btn = el('test-agent');
    if (btn.disabled || !ready) return;
    var config = { endpoint: val('agent-endpoint'), apiKey: val('agent-key') };
    var orig = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner"></span> ' + t('Testing…');
    svc.testConnection('agent', config).then(function (res) {
      if (!res) throw new Error(t('Test API returned no result.'));
      renderAgentStatus(res.ok ? 'connected' : 'failed');
      var message = (res.ok ? t('Success: ') : t('Failed: ')) + res.message + (res.latencyMs != null ? ' (' + res.latencyMs + 'ms)' : '');
      ui.toast('Agent: ' + message);
    }).catch(function (err) {
      renderAgentStatus('failed');
      ui.toast(t('Test failed: ') + err.message);
    }).finally(function () {
      btn.disabled = false;
      btn.innerHTML = orig;
      ui.refreshIcons();
    });
  }

  function init() {
    ui.setActiveNav('settings');
    load().then(function () {
      ready = true;
    }).catch(function (err) { note(t('Failed to load settings: ') + err.message); });

    el('save').addEventListener('click', function () { if (ready) persist(false); });
    el('test-agent').addEventListener('click', testAgent);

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

/* ---- API Token 管理（浏览器扩展用） ---- */
(function () {
  'use strict';
  var card = document.getElementById('api-tokens-card');
  if (!card) return;
  var ui = window.CP.ui;
  var listEl = document.getElementById('token-list');
  var newWrap = document.getElementById('token-new');
  var newValue = document.getElementById('token-new-value');

  function t(k) { return (window.CP.i18n && window.CP.i18n.t) ? window.CP.i18n.t(k) : k; }

  function render(tokens) {
    listEl.innerHTML = '';
    if (!tokens || !tokens.length) {
      listEl.innerHTML = '<div class="empty" style="padding:1.2rem"><span class="subtitle">' +
        ui.esc(t('No tokens yet — generate one for the browser extension')) + '</span></div>';
      return;
    }
    tokens.forEach(function (tok) {
      var row = document.createElement('div');
      row.className = 'row';
      row.innerHTML =
        '<div class="cell-main"><span class="cell-title">' + ui.esc(tok.name || 'token') + '</span>' +
        '<span class="cell-sub">' + ui.esc(tok.id) + ' · ' + ui.esc(t('Created')) + ' ' + ui.esc(ui.fmtTime(tok.created_at)) +
        (tok.last_used_at ? ' · ' + ui.esc(t('Last used')) + ' ' + ui.esc(ui.fmtAgo(tok.last_used_at)) : '') + '</span></div>' +
        '<button type="button" class="icon-btn danger" title="' + ui.esc(t('Revoke')) + '"><i class="ic" data-lucide="trash-2"></i></button>';
      row.querySelector('button').addEventListener('click', function () {
        window.CP.api.del('/api/auth/tokens/' + encodeURIComponent(tok.id)).then(function () {
          ui.toast(t('Token revoked'));
          load();
        }).catch(function (e) { ui.toast(e.message || String(e)); });
      });
      listEl.appendChild(row);
    });
    ui.refreshIcons();
  }

  function load() {
    window.CP.api.get('/api/auth/tokens').then(render).catch(function () { render([]); });
  }

  document.getElementById('token-create').addEventListener('click', function () {
    window.CP.api.post('/api/auth/tokens', { name: 'browser-extension' }).then(function (tok) {
      newValue.value = tok.token;
      newWrap.classList.remove('hidden');
      load();
    }).catch(function (e) { ui.toast(e.message || String(e)); });
  });

  document.getElementById('token-copy').addEventListener('click', function () {
    newValue.select();
    var done = function () { ui.toast(t('Copied')); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(newValue.value).then(done, function () { document.execCommand('copy'); done(); });
    } else {
      document.execCommand('copy');
      done();
    }
  });

  load();
})();

/* ---- 二次验证（TOTP） ---- */
(function () {
  'use strict';
  var card = document.getElementById('twofa-card');
  if (!card) return;
  var ui = window.CP.ui;
  function t(k) { return (window.CP.i18n && window.CP.i18n.t) ? window.CP.i18n.t(k) : k; }
  function el(id) { return ui.byId(id); }

  var offWrap = el('twofa-off');
  var setupWrap = el('twofa-setup');
  var onWrap = el('twofa-on');
  var statusEl = el('twofa-status');

  function renderStatus(enabled) {
    statusEl.innerHTML = enabled
      ? '<span class="live-dot ok"></span><span>' + t('On') + '</span>'
      : '<span class="live-dot"></span><span>' + t('Off') + '</span>';
    offWrap.classList.toggle('hidden', enabled);
    onWrap.classList.toggle('hidden', !enabled);
    if (!enabled) setupWrap.classList.add('hidden');
    ui.refreshIcons();
  }

  function showRecovery(codes) {
    var wrap = el('twofa-recovery-wrap');
    wrap.classList.remove('hidden');
    wrap.innerHTML = '<div class="field"><label class="label">' + t('Recovery codes (copy now — shown once)') + '</label>' +
      '<pre class="mono" style="padding:0.75rem;background:var(--muted);border-radius:8px;line-height:1.9">' +
      ui.esc((codes || []).join('\n')) + '</pre></div>';
  }

  function load() {
    window.CP.api.get('/api/auth/2fa/status').then(function (res) {
      renderStatus(!!res.enabled);
    }).catch(function () { renderStatus(false); });
  }

  el('twofa-enable').addEventListener('click', function () {
    window.CP.api.post('/api/auth/2fa/setup', {}).then(function (res) {
      offWrap.classList.add('hidden');
      setupWrap.classList.remove('hidden');
      el('twofa-qr').src = res.qrDataUri;
      el('twofa-secret').value = res.secret;
      el('twofa-code').value = '';
    }).catch(function (e) { ui.toast(e.message || String(e)); });
  });

  el('twofa-cancel').addEventListener('click', function () {
    setupWrap.classList.add('hidden');
    renderStatus(false);
    load();
  });

  el('twofa-confirm').addEventListener('click', function () {
    var code = el('twofa-code').value.trim();
    if (!/^\d{6}$/.test(code)) { ui.toast(t('Enter the 6-digit code')); return; }
    window.CP.api.post('/api/auth/2fa/confirm', { code: code }).then(function (res) {
      setupWrap.classList.add('hidden');
      renderStatus(true);
      showRecovery(res.recoveryCodes);
      ui.toast(t('Two-factor authentication enabled'));
    }).catch(function (e) { ui.toast(e.message || String(e)); });
  });

  el('twofa-disable').addEventListener('click', function () {
    window.CP.api.post('/api/auth/2fa/disable', {}).then(function () {
      el('twofa-recovery-wrap').classList.add('hidden');
      renderStatus(false);
      ui.toast(t('Two-factor authentication disabled'));
    }).catch(function (e) { ui.toast(e.message || String(e)); });
  });

  el('twofa-regen').addEventListener('click', function () {
    window.CP.api.post('/api/auth/2fa/recovery', {}).then(function (res) {
      showRecovery(res.recoveryCodes);
      ui.toast(t('Recovery codes regenerated'));
    }).catch(function (e) { ui.toast(e.message || String(e)); });
  });

  el('twofa-copy').addEventListener('click', function () {
    var v = el('twofa-secret');
    v.select();
    var done = function () { ui.toast(t('Copied')); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(v.value).then(done, function () { document.execCommand('copy'); done(); });
    } else { document.execCommand('copy'); done(); }
  });

  load();
})();
