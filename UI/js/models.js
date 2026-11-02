/* inGrid — Models page controller（Improvement.md §6：大模型配置独立页）。
 * 文本模型 / 视觉模型 / OCR 三段，各自支持「同类型多配置」：卡片列表展示每条端点，
 * 弹窗编辑字段。服务端按优先级轮询并在连续失败后自动熔断冷却，页头模型池开关控制
 * 是否启用轮询故障转移（关闭时只使用当前激活配置，行为与单配置一致）。
 */
(function () {
  'use strict';

  var ui = window.CP.ui;
  var svc = window.CP.settingsService;
  var store = window.CP.store;
  var esc = ui.esc;
  function byId(id) { return ui.byId(id); }
  function t(k) { return window.CP.i18n && window.CP.i18n.t ? window.CP.i18n.t(k) : k; }

  var KINDS = ['llm', 'vision', 'ocr'];
  var TAB_LABEL = { llm: 'Text Model (LLM)', vision: 'Vision Model', ocr: 'OCR Engine' };
  /* 与后端 db.PROFILE_DEFAULTS 保持一致 */
  var DEFAULTS = { llm: { timeout: 120, retries: 2 }, vision: { timeout: 45, retries: 0 }, ocr: { timeout: 60, retries: 1 } };

  var state = { settings: null, pool: null };
  var ready = false;

  /* ---------------- 数据访问 ---------------- */

  function profiles(kind) {
    var all = (state.settings && state.settings.llmProfiles) || {};
    return (all[kind] || []).slice();
  }

  function findProfile(kind, id) {
    var list = profiles(kind);
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i];
    return null;
  }

  function health(id) {
    if (!state.pool) return null;
    for (var k = 0; k < KINDS.length; k++) {
      var items = state.pool[KINDS[k]] || [];
      for (var i = 0; i < items.length; i++) if (items[i].id === id) return items[i];
    }
    return null;
  }

  function activeId(kind) {
    var a = (state.settings && state.settings.activeProfile) || {};
    return a[kind] || '';
  }

  function note(text) {
    var n = byId('models-note');
    if (n) n.textContent = text;
  }

  /* 整包保存：设置页的其他段落原样带回，避免覆盖。 */
  function persist() {
    if (!ready) return Promise.resolve();
    var payload = JSON.parse(JSON.stringify(state.settings));
    return svc.saveSettings(payload).then(function (saved) {
      state.settings = saved;
      render();
      ui.toast(t('Settings saved'));
    }).catch(function (err) {
      ui.toast(t('Save failed: ') + err.message);
      return load();
    });
  }

  function load() {
    return svc.getSettings().then(function (s) {
      state.settings = s;
      return svc.poolStatus().catch(function () { return null; });
    }).then(function (pool) {
      state.pool = pool;
      ready = true;
      render();
    }).catch(function (err) { note(t('Failed to load settings: ') + err.message); });
  }

  function refreshPool() {
    return svc.poolStatus().then(function (p) { state.pool = p; render(); })
      .catch(function (e) { ui.toast(t('Failed to refresh status: ') + e.message); });
  }

  /* ---------------- 渲染 ---------------- */

  function render() {
    var enabled = !!((state.settings || {}).modelPool || {}).enabled;
    var toggle = byId('pool-enabled');
    if (toggle) toggle.checked = enabled;
    var badge = byId('pool-state');
    if (badge) {
      badge.textContent = enabled ? t('Enabled') : t('Disabled');
      badge.className = 'badge ' + (enabled ? 'badge-success' : 'badge-pending');
    }
    KINDS.forEach(function (kind) { renderList(kind); });
    ui.refreshIcons();
  }

  function renderList(kind) {
    var host = byId(kind + '-profiles');
    if (!host) return;
    var list = profiles(kind);
    var active = activeId(kind);
    host.innerHTML = list.map(function (p) { return cardHtml(kind, p, active, list.length); }).join('');
  }

  function cardHtml(kind, p, active, total) {
    var h = health(p.id) || {};
    var badges = '';
    if (p.id === active) badges += '<span class="badge badge-primary">' + esc(t('Active')) + '</span>';
    if (!p.enabled) badges += '<span class="badge badge-pending">' + esc(t('Disabled')) + '</span>';
    if (h.tripped) {
      badges += '<span class="badge badge-error">' + esc(t('Circuit open')) +
        (h.cooldownRemaining ? ' · ' + h.cooldownRemaining + 's' : '') + '</span>';
    } else if (h.fails) {
      badges += '<span class="badge badge-warning">' + h.fails + ' ' + esc(t('failures')) + '</span>';
    }
    var canDelete = total > 1;
    return '<div class="profile-card' + (p.enabled ? '' : ' off') + '" data-kind="' + esc(kind) + '">' +
      '<div class="profile-body">' +
        '<div class="profile-title"><span class="cell-title">' + esc(p.name || p.model || p.provider) + '</span>' + badges + '</div>' +
        '<div class="profile-sub mono">' + esc(p.provider || '—') + ' · ' + esc(p.model || t('Not configured')) + '</div>' +
        (p.baseUrl ? '<div class="profile-sub mono">' + esc(p.baseUrl) + '</div>' : '') +
      '</div>' +
      '<div class="profile-side">' +
        '<span class="tiny">' + esc(t('Priority')) + ' ' + (p.priority || 0) + '</span>' +
        '<span class="tiny">' + (p.timeout || 0) + 's / ' + (p.retries || 0) + '×</span>' +
        '<label class="switch" title="' + esc(t('Enabled')) + '"><input type="checkbox" data-toggle="' + esc(p.id) + '"' +
          (p.enabled ? ' checked' : '') + '><span class="track"></span></label>' +
      '</div>' +
      '<div class="profile-actions">' +
        (p.id !== active ? '<button type="button" class="btn btn-secondary btn-sm" data-activate="' + esc(p.id) + '">' + esc(t('Set as active')) + '</button>' : '') +
        ((h.tripped || h.fails) ? '<button type="button" class="btn btn-secondary btn-sm" data-reset="' + esc(p.id) + '">' + esc(t('Reset')) + '</button>' : '') +
        '<button type="button" class="btn btn-secondary btn-sm" data-test="' + esc(p.id) + '">' + esc(t('Test Connection')) + '</button>' +
        '<button type="button" class="icon-btn" data-edit="' + esc(p.id) + '" title="' + esc(t('Edit')) + '"><i class="ic ic-sm" data-lucide="pencil"></i></button>' +
        '<button type="button" class="icon-btn danger" data-delete="' + esc(p.id) + '"' +
          (canDelete ? '' : ' disabled title="' + esc(t('At least one configuration is required')) + '"') +
          '><i class="ic ic-sm" data-lucide="trash-2"></i></button>' +
      '</div>' +
    '</div>';
  }

  /* ---------------- 交互 ---------------- */

  function onClick(e) {
    var card = e.target.closest('.profile-card');
    if (card) {
      var kind = card.getAttribute('data-kind'), btn;
      if ((btn = e.target.closest('[data-activate]'))) return activate(kind, btn.getAttribute('data-activate'));
      if ((btn = e.target.closest('[data-reset]'))) return resetProfile(btn.getAttribute('data-reset'));
      if ((btn = e.target.closest('[data-test]'))) return testOne(kind, btn.getAttribute('data-test'), btn);
      if ((btn = e.target.closest('[data-edit]'))) return openEditor(kind, btn.getAttribute('data-edit'));
      if ((btn = e.target.closest('[data-delete]'))) return removeProfile(kind, btn.getAttribute('data-delete'));
    }
    var add = e.target.closest('[data-add]');
    if (add) return openEditor(add.getAttribute('data-add'), null);
    var tab = e.target.closest('.model-tab');
    if (tab) return switchTab(tab.getAttribute('data-tab'));
  }

  function onChange(e) {
    var card = e.target.closest('.profile-card');
    if (card && e.target.matches('[data-toggle]')) {
      return toggleProfile(card.getAttribute('data-kind'), e.target.getAttribute('data-toggle'), e.target.checked);
    }
    if (e.target.id === 'pool-enabled') return togglePool(e.target.checked);
  }

  function activate(kind, id) {
    state.settings.activeProfile[kind] = id;
    return persist();
  }

  function toggleProfile(kind, id, enabled) {
    var p = findProfile(kind, id);
    if (!p) return;
    p.enabled = enabled;
    return persist();
  }

  function togglePool(enabled) {
    state.settings.modelPool = { enabled: !!enabled };
    return persist();
  }

  function resetProfile(id) {
    return svc.poolReset({ profileId: id }).then(function () {
      ui.toast(t('Status reset'));
      return refreshPool();
    }).catch(function (e) { ui.toast(t('Restore failed: ') + e.message); });
  }

  function removeProfile(kind, id) {
    if (!window.confirm(t('Delete this configuration?'))) return;
    var list = profiles(kind).filter(function (p) { return p.id !== id; });
    state.settings.llmProfiles[kind] = list;
    var active = state.settings.activeProfile || {};
    if (active[kind] === id) active[kind] = list.length ? list[0].id : '';
    state.settings.activeProfile = active;
    return persist();
  }

  function testOne(kind, id, btn) {
    var p = findProfile(kind, id);
    if (!p) return;
    if (kind === 'vision' && !window.confirm(t('This will send a program-generated test image to the current vision API and may incur model charges. Continue?'))) return;
    // apiKey 为脱敏串时后端会回退到已存密钥，前端无需持有明文
    runTest(kind, btn, { profileId: p.id, provider: p.provider, baseUrl: p.baseUrl, model: p.model, apiKey: p.apiKey }, null);
  }

  function runTest(kind, btn, config, resultEl) {
    var orig = btn ? btn.innerHTML : '';
    if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> ' + t('Testing…'); }
    if (resultEl) resultEl.textContent = t('Testing…');
    return svc.testConnection(kind, config).then(function (res) {
      if (!res) throw new Error(t('Test API returned no result.'));
      var msg = (res.ok ? t('Success: ') : t('Failed: ')) + res.message + (res.latencyMs != null ? ' (' + res.latencyMs + 'ms)' : '');
      if (resultEl) resultEl.textContent = msg;
      ui.toast(kind.toUpperCase() + ': ' + msg);
    }).catch(function (err) {
      if (resultEl) resultEl.textContent = t('Test failed: ') + err.message;
      ui.toast(t('Test failed: ') + err.message);
    }).finally(function () {
      if (btn) { btn.disabled = false; btn.innerHTML = orig; ui.refreshIcons(); }
    });
  }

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

  /* ---------------- 编辑弹窗 ---------------- */

  function dialog(html, wide) {
    var mask = document.createElement('div');
    mask.className = 'dialog-mask';
    mask.innerHTML = '<div class="dialog' + (wide ? ' dialog-wide' : '') + '" role="dialog" aria-modal="true">' + html + '</div>';
    document.body.appendChild(mask);
    mask.addEventListener('click', function (e) { if (e.target === mask) mask.remove(); });
    return mask;
  }

  function blank(kind) {
    var d = DEFAULTS[kind], max = 0;
    profiles(kind).forEach(function (p) { max = Math.max(max, Number(p.priority) || 0); });
    return {
      id: store.uid('PRF'), name: '', provider: svc.PROVIDERS[kind][0], apiKey: '', baseUrl: '', model: '',
      timeout: d.timeout, retries: d.retries, priority: max + 1, enabled: true
    };
  }

  function openEditor(kind, id) {
    var isNew = !id;
    var p = isNew ? blank(kind) : findProfile(kind, id);
    if (!p) return;
    var mask = dialog(formHtml(kind, p, isNew), true);
    wireForm(mask, kind, p, isNew);
    ui.refreshIcons();
  }

  function field(label, control, full) {
    return '<div class="field' + (full ? ' full' : '') + '"><label class="label">' + esc(label) + '</label>' + control + '</div>';
  }

  function formHtml(kind, p, isNew) {
    var providers = svc.PROVIDERS[kind].map(function (x) {
      return '<option' + (x === p.provider ? ' selected' : '') + '>' + esc(x) + '</option>';
    }).join('');
    var masked = typeof p.apiKey === 'string' && p.apiKey.indexOf('****') === 0;
    var keepHint = masked ? '<span class="hint">' + esc(t('Saved — leave blank to keep it')) + '</span>' : '';
    return '<div class="stack">' +
      '<div class="stack">' +
        '<span class="meta">' + esc(t('Model Configuration')) + '</span>' +
        '<span class="section-title">' + esc(isNew ? t('Add configuration') : t('Edit')) + ' · ' + esc(t(TAB_LABEL[kind])) + '</span>' +
      '</div>' +
      '<div class="form-grid">' +
        field(t('Name'), '<input class="input" id="pf-name" type="text" autocomplete="off" value="' + esc(p.name) + '">') +
        field(t('Provider'), '<select class="select" id="pf-provider">' + providers + '</select>') +
        field(t('Model'),
          '<div class="flex items-center gap-2">' +
            '<div class="model-combo">' +
              '<input class="input mono" id="pf-model" type="text" autocomplete="off" role="combobox" aria-expanded="false" aria-controls="pf-model-menu" value="' + esc(p.model) + '" placeholder="gpt-4o-mini">' +
              '<button type="button" class="model-combo-toggle" id="pf-model-toggle" tabindex="-1" aria-expanded="false" aria-label="' + esc(t('Fetch models')) + '"><i class="ic ic-sm" data-lucide="chevron-down"></i></button>' +
              '<div class="model-combo-menu hidden" id="pf-model-menu" role="listbox"></div>' +
            '</div>' +
            '<button type="button" class="btn btn-secondary" id="pf-fetch">' + esc(t('Fetch models')) + '</button>' +
          '</div>', true) +
        field(t('Base URL'), '<input class="input mono" id="pf-base" type="text" autocomplete="off" value="' + esc(p.baseUrl) + '" placeholder="https://api.openai.com/v1">', true) +
        field(t('API Key'), '<input class="input mono" id="pf-key" type="password" autocomplete="off"' +
          (masked ? ' placeholder="' + esc(t('Saved — leave blank to keep it')) + '"' : ' placeholder="sk-..."') + '>' + keepHint, true) +
        field(t('Timeout (seconds)'), '<input class="input" id="pf-timeout" type="number" min="1" value="' + (p.timeout || DEFAULTS[kind].timeout) + '">') +
        field(t('Retries'), '<input class="input" id="pf-retries" type="number" min="0" value="' + (p.retries || 0) + '">') +
        field(t('Priority'), '<input class="input" id="pf-priority" type="number" min="0" value="' + (p.priority || 0) + '">') +
        field(t('Enabled'), '<label class="switch"><input type="checkbox" id="pf-enabled"' + (p.enabled ? ' checked' : '') + '><span class="track"></span></label>') +
      '</div>' +
      '<div class="hint" id="pf-result" role="status" aria-live="polite"></div>' +
      '<div class="row-actions">' +
        '<button type="button" class="btn btn-secondary" id="pf-test"><i class="ic" data-lucide="plug-zap"></i> ' + esc(t('Test Connection')) + '</button>' +
        '<button type="button" class="btn btn-secondary" id="pf-cancel">' + esc(t('Cancel')) + '</button>' +
        '<button type="button" class="btn btn-primary" id="pf-save"><i class="ic" data-lucide="save"></i> ' + esc(t('Save')) + '</button>' +
      '</div>' +
    '</div>';
  }

  function clamp(v, min) {
    var n = parseInt(v, 10);
    return (isNaN(n) || n < min) ? min : n;
  }

  function wireForm(mask, kind, p, isNew) {
    var q = function (id) { return mask.querySelector('#' + id); };
    var setResult = function (text) { q('pf-result').textContent = text; };
    var readCfg = function () {
      return {
        profileId: isNew ? undefined : p.id,
        provider: q('pf-provider').value,
        baseUrl: q('pf-base').value.trim(),
        model: q('pf-model').value.trim(),
        apiKey: q('pf-key').value.trim() || p.apiKey
      };
    };

    /* 模型下拉：自绘候选列表（原生 <datalist> 在弹窗里点不开） */
    var modelInput = q('pf-model');
    var menu = q('pf-model-menu');
    var toggle = q('pf-model-toggle');
    var fetched = [];

    function setMenuOpen(open) {
      menu.classList.toggle('hidden', !open);
      toggle.setAttribute('aria-expanded', String(open));
      modelInput.setAttribute('aria-expanded', String(open));
    }

    function isMenuOpen() { return !menu.classList.contains('hidden'); }

    function renderMenu() {
      if (!fetched.length) {
        menu.innerHTML = '<div class="model-combo-empty">' + esc(t('Click "Fetch models" first, then select')) + '</div>';
        return;
      }
      menu.innerHTML = fetched.map(function (m) {
        return '<button type="button" class="model-combo-item" role="option" data-model="' + esc(m) + '"' +
          (m === modelInput.value ? ' aria-selected="true"' : '') + '>' + esc(m) + '</button>';
      }).join('');
    }

    toggle.addEventListener('click', function (e) {
      e.stopPropagation();
      if (isMenuOpen()) { setMenuOpen(false); return; }
      renderMenu();
      setMenuOpen(true);
    });

    modelInput.addEventListener('click', function () {
      if (isMenuOpen()) return;
      renderMenu();
      setMenuOpen(true);
    });

    modelInput.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') setMenuOpen(false);
    });

    menu.addEventListener('click', function (e) {
      var item = e.target.closest('[data-model]');
      if (!item) return;
      modelInput.value = item.getAttribute('data-model');
      setMenuOpen(false);
    });

    /* 点击弹窗内其他位置收起候选（mask 覆盖整屏，弹窗外的点击会直接关闭弹窗） */
    mask.addEventListener('click', function (e) {
      if (!e.target.closest('.model-combo')) setMenuOpen(false);
    });

    q('pf-fetch').addEventListener('click', function () {
      var btn = q('pf-fetch');
      btn.disabled = true;
      setResult(t('Loading…'));
      svc.listModels(kind, readCfg()).then(function (res) {
        fetched = ((res && res.models) || []).slice();
        renderMenu();
        if (res && res.ok) {
          setResult(fetched.length ? t('Model list fetched') + ' (' + fetched.length + ')' : t('No models returned by the provider'));
          if (fetched.length) setMenuOpen(true); // 拉取成功即展开，直接可点选
        } else {
          setResult(t('Fetch failed: ') + ((res && res.message) || t('Unknown error')));
        }
      }).catch(function (e) { setResult(t('Fetch failed: ') + e.message); })
        .finally(function () { btn.disabled = false; });
    });

    q('pf-test').addEventListener('click', function () {
      if (kind === 'vision' && !window.confirm(t('This will send a program-generated test image to the current vision API and may incur model charges. Continue?'))) return;
      runTest(kind, q('pf-test'), readCfg(), q('pf-result'));
    });

    q('pf-cancel').addEventListener('click', function () { mask.remove(); });

    q('pf-save').addEventListener('click', function () {
      var next = {
        id: p.id,
        name: q('pf-name').value.trim() || q('pf-model').value.trim() || q('pf-provider').value,
        provider: q('pf-provider').value,
        baseUrl: q('pf-base').value.trim(),
        model: q('pf-model').value.trim(),
        apiKey: q('pf-key').value.trim() || p.apiKey,
        timeout: clamp(q('pf-timeout').value, 1),
        retries: clamp(q('pf-retries').value, 0),
        priority: clamp(q('pf-priority').value, 0),
        enabled: q('pf-enabled').checked
      };
      var list = profiles(kind), idx = -1;
      for (var i = 0; i < list.length; i++) if (list[i].id === p.id) idx = i;
      if (idx >= 0) list[idx] = next; else list.push(next);
      state.settings.llmProfiles[kind] = list;
      if (!state.settings.activeProfile[kind]) state.settings.activeProfile[kind] = next.id;
      mask.remove();
      persist();
    });
  }

  /* ---------------- 初始化 ---------------- */

  function init() {
    ui.setActiveNav('models');
    var content = document.querySelector('.content');
    if (content) {
      content.addEventListener('click', onClick);
      content.addEventListener('change', onChange);
    }
    var refresh = byId('pool-refresh');
    if (refresh) refresh.addEventListener('click', refreshPool);
    load();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
