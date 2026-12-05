/* inGrid — LLM 输入规则页（Improvement.md §5）。
 * 规则 CRUD（优先级/启用/条件/绑定知识库/审查侧重）、复制、删除、干跑测试。
 */
(function () {
  'use strict';

  var ui = window.CP.ui, api = window.CP.api;
  var esc = ui.esc, byId = ui.byId;
  function t(k) { return window.CP.i18n ? window.CP.i18n.t(k) : k; }

  var state = { rules: [], kbs: [], focus: null };

  function dialog(html, wide) {
    var mask = document.createElement('div');
    mask.className = 'dialog-mask';
    mask.innerHTML = '<div class="dialog" role="dialog" aria-modal="true" style="max-width:' + (wide ? '44rem' : '36rem') + '">' + html + '</div>';
    document.body.appendChild(mask);
    mask.addEventListener('click', function (e) { if (e.target === mask) mask.remove(); });
    return mask;
  }

  function kbName(id) {
    var kb = state.kbs.find(function (k) { return k.id === id; });
    return kb ? kb.name : id;
  }

  function csv(value) {
    return String(value || '').split(/[,，]/).map(function (s) { return s.trim(); }).filter(Boolean);
  }

  function condBadges(rule) {
    var out = [];
    function push(label, values) {
      if (values && values.length) out.push('<span class="badge badge-sevinfo">' + esc(label) + ': ' + esc(values.join(' / ')) + '</span>');
    }
    push(t('Platforms'), rule.platforms);
    push(t('Markets'), rule.markets);
    push(t('Categories'), rule.categories);
    push(t('Languages'), rule.languages);
    return out.length ? '<div class="rule-conditions">' + out.join('') + '</div>'
      : '<span class="tag">' + esc(t('Applies to everything')) + '</span>';
  }

  /* ---------------- 列表 ---------------- */
  function loadRules() {
    return api.get('/api/rules').then(function (rules) {
      state.rules = rules || [];
      renderRules();
    }).catch(function (e) { ui.toast(e.message); });
  }

  function renderRules() {
    byId('rule-empty').hidden = state.rules.length > 0;
    byId('rule-body').innerHTML = state.rules.map(function (r) {
      return '<tr data-rule="' + esc(r.id) + '">' +
        '<td><label class="switch"><input type="checkbox" data-toggle="' + esc(r.id) + '"' + (r.enabled ? ' checked' : '') + '><span class="track"></span></label></td>' +
        '<td class="num">' + r.priority + '</td>' +
        '<td><div class="cell-title">' + esc(r.name) + '</div>' +
          (r.description ? '<div class="tiny" style="color:var(--color-text-muted)">' + esc(r.description) + '</div>' : '') +
          (r.promptHint ? '<div class="tiny" style="color:var(--color-text-muted)">' + esc(t('Focus')) + ': ' + esc(r.promptHint.slice(0, 80)) + (r.promptHint.length > 80 ? '…' : '') + '</div>' : '') + '</td>' +
        '<td>' + condBadges(r) + '</td>' +
        '<td>' + ((r.kbIds || []).length
          ? (r.kbIds || []).map(function (id) { return '<span class="tag">' + esc(kbName(id)) + '</span>'; }).join(' ')
          : '<span class="tiny" style="color:var(--color-text-muted)">—</span>') + '</td>' +
        '<td class="num">v' + r.version + '</td>' +
        '<td><div class="rule-actions">' +
          '<button type="button" class="btn btn-secondary" data-act="test" data-id="' + esc(r.id) + '"><i class="ic ic-sm" data-lucide="flask-conical"></i> ' + esc(t('Test')) + '</button>' +
          '<button type="button" class="btn btn-secondary" data-act="edit" data-id="' + esc(r.id) + '"><i class="ic ic-sm" data-lucide="pencil"></i> ' + esc(t('Edit')) + '</button>' +
          '<button type="button" class="btn btn-secondary" data-act="dup" data-id="' + esc(r.id) + '"><i class="ic ic-sm" data-lucide="copy"></i> ' + esc(t('Duplicate')) + '</button>' +
          '<button type="button" class="btn btn-danger" data-act="del" data-id="' + esc(r.id) + '"><i class="ic ic-sm" data-lucide="trash-2"></i> ' + esc(t('Delete')) + '</button>' +
        '</div></td></tr>';
    }).join('');
    ui.refreshIcons();
    focusDeepLink();
  }

  /* 顶栏全局搜索跳转过来时带上 ?rule=：定位并短暂高亮该规则 */
  function focusDeepLink() {
    if (!state.focus) return;
    var id = state.focus;
    state.focus = null;
    var body = byId('rule-body');
    var row = body && body.querySelector('[data-rule="' + id + '"]');
    if (!row) return;
    row.classList.add('row-focus');
    if (row.scrollIntoView) row.scrollIntoView({ block: 'center' });
    setTimeout(function () { row.classList.remove('row-focus'); }, 2600);
  }

  function findRule(id) {
    return state.rules.find(function (r) { return r.id === id; }) || null;
  }

  /* ---------------- 新建 / 编辑弹窗 ---------------- */
  function kbCheckList(selected) {
    if (!state.kbs.length) return '<p class="hint">' + esc(t('No knowledge bases yet. Create one on the Knowledge Base page first.')) + '</p>';
    return '<div class="kb-check-list">' + state.kbs.map(function (kb) {
      var checked = (selected || []).indexOf(kb.id) >= 0;
      return '<label><input type="checkbox" name="kb" value="' + esc(kb.id) + '"' + (checked ? ' checked' : '') + '>' +
        '<span>' + esc(kb.name) + '</span>' +
        (kb.scope === 'public' ? '<span class="badge badge-sevinfo">' + esc(t('public')) + '</span>' : '') + '</label>';
    }).join('') + '</div>';
  }

  function openEditor(rule) {
    var isEdit = !!rule;
    var r = rule || { name: '', description: '', priority: 100, enabled: true, platforms: [], markets: [], categories: [], languages: [], kbIds: [], promptHint: '' };
    var mask = dialog(
      '<div class="card-head"><span class="section-title">' + esc(isEdit ? t('Edit rule') : t('New rule')) + '</span></div>' +
      '<div class="rule-form">' +
      '<div class="field"><label class="label">' + esc(t('Name')) + ' *</label><input class="input" id="rf-name" value="' + esc(r.name) + '" maxlength="120"></div>' +
      '<div class="field"><label class="label">' + esc(t('Priority (lower runs first)')) + '</label><input class="input" id="rf-priority" type="number" value="' + r.priority + '"></div>' +
      '<div class="field span-2"><label class="label">' + esc(t('Description')) + '</label><input class="input" id="rf-desc" value="' + esc(r.description || '') + '" maxlength="500"></div>' +
      '<div class="field"><label class="label">' + esc(t('Platforms (comma separated, e.g. Amazon, Temu)')) + '</label><input class="input" id="rf-platforms" value="' + esc((r.platforms || []).join(', ')) + '"></div>' +
      '<div class="field"><label class="label">' + esc(t('Markets (comma separated, e.g. US, EU)')) + '</label><input class="input" id="rf-markets" value="' + esc((r.markets || []).join(', ')) + '"></div>' +
      '<div class="field"><label class="label">' + esc(t('Categories (comma separated, e.g. skincare, baby & mom)')) + '</label><input class="input" id="rf-categories" value="' + esc((r.categories || []).join(', ')) + '"></div>' +
      '<div class="field"><label class="label">' + esc(t('Languages (comma separated, e.g. zh, en)')) + '</label><input class="input" id="rf-languages" value="' + esc((r.languages || []).join(', ')) + '"></div>' +
      '<div class="field span-2"><label class="label">' + esc(t('Knowledge bases to inject when matched')) + '</label>' + kbCheckList(r.kbIds) + '</div>' +
      '<div class="field span-2"><label class="label">' + esc(t('Review focus hint (injected into LLM prompt, max 500 chars)')) + '</label>' +
      '<textarea class="input" id="rf-hint" rows="3" maxlength="500" placeholder="' + esc(t('e.g. Focus on FDA disclaimer compliance for supplements')) + '">' + esc(r.promptHint || '') + '</textarea></div>' +
      '</div>' +
      '<p class="image-error hidden" id="rf-error" role="alert"></p>' +
      '<div class="row-actions"><button type="button" class="btn btn-ghost" id="rf-cancel">' + esc(t('Cancel')) + '</button>' +
      '<button type="button" class="btn btn-primary" id="rf-save">' + esc(t('Save')) + '</button></div>',
      true);
    ui.refreshIcons();
    mask.querySelector('#rf-cancel').addEventListener('click', function () { mask.remove(); });
    mask.querySelector('#rf-save').addEventListener('click', function () {
      var err = mask.querySelector('#rf-error');
      err.classList.add('hidden');
      var name = mask.querySelector('#rf-name').value.trim();
      if (!name) { err.textContent = t('Name is required'); err.classList.remove('hidden'); return; }
      var kbIds = Array.prototype.slice.call(mask.querySelectorAll('input[name="kb"]:checked')).map(function (c) { return c.value; });
      var payload = {
        name: name,
        description: mask.querySelector('#rf-desc').value.trim(),
        priority: parseInt(mask.querySelector('#rf-priority').value, 10) || 100,
        platforms: csv(mask.querySelector('#rf-platforms').value),
        markets: csv(mask.querySelector('#rf-markets').value),
        categories: csv(mask.querySelector('#rf-categories').value),
        languages: csv(mask.querySelector('#rf-languages').value),
        kbIds: kbIds,
        promptHint: mask.querySelector('#rf-hint').value.trim()
      };
      var req = isEdit ? api.put('/api/rules/' + encodeURIComponent(r.id), payload) : api.post('/api/rules', payload);
      req.then(function () {
        mask.remove();
        ui.toast(t('Saved'));
        loadRules();
      }).catch(function (e) { err.textContent = e.message; err.classList.remove('hidden'); });
    });
  }

  /* ---------------- 测试弹窗（干跑，不执行扫描） ---------------- */
  function openTest(rule) {
    var mask = dialog(
      '<div class="card-head"><span class="section-title">' + esc(t('Test rule matching')) + '</span></div>' +
      '<p class="hint">' + esc(t('Dry-run only: shows which rules / knowledge bases a scan with this context would use. No scan is executed.')) + '</p>' +
      '<div class="rule-form">' +
      '<div class="field"><label class="label">' + esc(t('Platform')) + '</label><input class="input" id="tf-platform" value="' + esc((rule.platforms || [])[0] || '') + '" placeholder="Amazon"></div>' +
      '<div class="field"><label class="label">' + esc(t('Market')) + '</label><input class="input" id="tf-market" value="' + esc((rule.markets || [])[0] || '') + '" placeholder="US / EU / JP"></div>' +
      '<div class="field"><label class="label">' + esc(t('Language')) + '</label><input class="input" id="tf-language" placeholder="zh / en"></div>' +
      '<div class="field span-2"><label class="label">' + esc(t('Target / product name')) + '</label><input class="input" id="tf-target" placeholder="' + esc(t('e.g. whitening cream, US store')) + '"></div>' +
      '</div>' +
      '<div class="row-actions"><button type="button" class="btn btn-ghost" id="tf-cancel">' + esc(t('Close')) + '</button>' +
      '<button type="button" class="btn btn-primary" id="tf-run"><i class="ic ic-sm" data-lucide="flask-conical"></i> ' + esc(t('Run test')) + '</button></div>' +
      '<div id="tf-result" class="stack" style="gap:0.5rem;margin-top:0.7rem"></div>',
      true);
    ui.refreshIcons();
    mask.querySelector('#tf-cancel').addEventListener('click', function () { mask.remove(); });
    mask.querySelector('#tf-run').addEventListener('click', function () {
      var context = {
        platform: mask.querySelector('#tf-platform').value.trim(),
        market: mask.querySelector('#tf-market').value.trim(),
        language: mask.querySelector('#tf-language').value.trim(),
        target: mask.querySelector('#tf-target').value.trim(),
        productName: mask.querySelector('#tf-target').value.trim()
      };
      api.post('/api/rules/test', { ruleId: rule.id, context: context }).then(function (res) {
        var html;
        if (res.matched) {
          html = '<div class="test-result"><span class="badge badge-success">' + esc(t('Matched')) + '</span> ' +
            esc((res.matchedRules || []).map(function (m) { return m.name + ' v' + m.version; }).join('、') || rule.name) + '</div>' +
            ((res.knowledgeBases || []).length
              ? '<div class="test-result">' + esc(t('Knowledge bases injected')) + ': ' + res.knowledgeBases.map(function (k) { return '<span class="tag">' + esc(k.name) + '</span>'; }).join(' ') + '</div>'
              : '') +
            (res.promptHint ? '<div class="test-result">' + esc(t('Review focus injected')) + ': ' + esc(res.promptHint) + '</div>' : '');
        } else {
          html = '<div class="test-result"><span class="badge badge-warning">' + esc(t('Not matched')) + '</span> ' + esc(res.reason || t('This rule does not apply to the given context; scans would use the default configuration.')) + '</div>';
        }
        mask.querySelector('#tf-result').innerHTML = html;
      }).catch(function (e) { ui.toast(e.message); });
    });
  }

  /* ---------------- 事件 ---------------- */
  function init() {
    ui.setActiveNav('rules');
    try { state.focus = new URLSearchParams(window.location.search).get('rule') || null; } catch (e) {}
    window.CP.auth.ensure().then(function () {
      api.get('/api/kb').then(function (kbs) { state.kbs = kbs || []; }).catch(function () {});
      loadRules();
    });

    byId('btn-create').addEventListener('click', function () { openEditor(null); });

    byId('rule-body').addEventListener('change', function (e) {
      var toggle = e.target.closest('input[data-toggle]');
      if (!toggle) return;
      api.put('/api/rules/' + encodeURIComponent(toggle.getAttribute('data-toggle')), { enabled: toggle.checked })
        .then(function () { ui.toast(t('Saved')); loadRules(); })
        .catch(function (err) { ui.toast(err.message); toggle.checked = !toggle.checked; });
    });

    byId('rule-body').addEventListener('click', function (e) {
      var btn = e.target.closest('button[data-act]');
      if (!btn) return;
      var rule = findRule(btn.getAttribute('data-id'));
      if (!rule) return;
      var act = btn.getAttribute('data-act');
      if (act === 'edit') openEditor(rule);
      else if (act === 'test') openTest(rule);
      else if (act === 'dup') {
        btn.disabled = true;
        api.post('/api/rules/' + encodeURIComponent(rule.id) + '/duplicate', {})
          .then(function () { ui.toast(t('Duplicated')); loadRules(); })
          .catch(function (err) { ui.toast(err.message); btn.disabled = false; });
      } else if (act === 'del') {
        var mask = dialog(
          '<div class="card-head"><span class="section-title">' + esc(t('Delete rule')) + '</span></div>' +
          '<p class="hint">' + esc(t('Historical tasks keep their matched-rule snapshot; deleting only affects future scans.')) + '</p>' +
          '<div class="row-actions"><button type="button" class="btn btn-ghost" id="rd-cancel">' + esc(t('Cancel')) + '</button>' +
          '<button type="button" class="btn btn-danger" id="rd-ok">' + esc(t('Delete')) + '</button></div>');
        mask.querySelector('#rd-cancel').addEventListener('click', function () { mask.remove(); });
        mask.querySelector('#rd-ok').addEventListener('click', function () {
          api.del('/api/rules/' + encodeURIComponent(rule.id))
            .then(function () { mask.remove(); ui.toast(t('Deleted')); loadRules(); })
            .catch(function (err) { ui.toast(err.message); });
        });
      }
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
