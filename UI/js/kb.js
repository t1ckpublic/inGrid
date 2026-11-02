/* inGrid — 法规知识库页（Improvement.md §4）。
 * 知识库 CRUD（个人/公共）、文档上传与索引状态、元数据与时效标记、检索测试。
 */
(function () {
  'use strict';

  var ui = window.CP.ui, api = window.CP.api;
  var esc = ui.esc, byId = ui.byId;
  function t(k) { return window.CP.i18n ? window.CP.i18n.t(k) : k; }

  var state = { kbs: [], current: null, docs: [], isAdmin: false };

  function statusBadge(doc) {
    if (doc.status === 'indexed') return '<span class="badge badge-success">' + esc(t('indexed')) + '</span>';
    if (doc.status === 'failed') return '<span class="badge badge-error" title="' + esc(doc.error || '') + '">' + esc(t('failed')) + '</span>';
    return '<span class="badge badge-warning">' + esc(t('pending')) + '</span>';
  }

  /* 顶栏全局搜索跳转过来时带上 ?kb=，优先选中该知识库 */
  function wantedKb() {
    try { return new URLSearchParams(window.location.search).get('kb') || ''; } catch (e) { return ''; }
  }

  /* ---------------- 知识库列表 ---------------- */
  function loadKbs(keepSelection) {
    return api.get('/api/kb').then(function (kbs) {
      state.kbs = kbs || [];
      if (!keepSelection || !state.kbs.some(function (k) { return state.current && k.id === state.current.id; })) {
        var wanted = wantedKb();
        state.current = state.kbs.filter(function (k) { return k.id === wanted; })[0] || state.kbs[0] || null;
      }
      renderKbList();
      renderKbOptions();
      renderKbHead();
      loadDocs();
    }).catch(function (e) { ui.toast(e.message); });
  }

  function renderKbList() {
    if (!state.kbs.length) {
      byId('kb-list').innerHTML = '<div class="empty"><i class="ic ic-lg" data-lucide="book-open"></i><span>' + esc(t('No knowledge bases yet')) + '</span></div>';
      ui.refreshIcons();
      return;
    }
    byId('kb-list').innerHTML = state.kbs.map(function (kb) {
      var active = state.current && kb.id === state.current.id;
      return '<div class="kb-item' + (active ? ' active' : '') + '" data-kb="' + esc(kb.id) + '" role="button" tabindex="0">' +
        '<div class="flex items-center gap-2"><span class="cell-title truncate">' + esc(kb.name) + '</span>' +
        (kb.scope === 'public'
          ? '<span class="badge badge-sevinfo" style="margin-left:auto">' + esc(t('public')) + '</span>'
          : '<span class="tag" style="margin-left:auto">' + esc(t('personal')) + '</span>') + '</div>' +
        '<div class="flex items-center gap-2" style="margin-top:0.2rem">' +
          '<span class="tiny" style="color:var(--color-text-muted)">' +
          kb.docCount + ' ' + esc(t('documents')) +
          (kb.failedCount ? ' · <span style="color:var(--state-error)">' + kb.failedCount + ' ' + esc(t('failed')) + '</span>' : '') +
          ' · ' + kb.chunkCount + ' ' + esc(t('chunks')) + '</span>' +
          (canManage(kb)
            ? '<button type="button" class="icon-btn kb-del" data-kb-del="' + esc(kb.id) + '" title="' + esc(t('Delete knowledge base')) + '" aria-label="' + esc(t('Delete knowledge base')) + '" style="margin-left:auto"><i class="ic ic-sm" data-lucide="trash-2"></i></button>'
            : '') +
        '</div></div>';
    }).join('');
    ui.refreshIcons();
  }

  /* 检索测试的知识库下拉：只列当前用户可见的知识库 */
  function renderKbOptions() {
    var sel = byId('search-kb');
    if (!sel) return;
    var current = sel.value;
    sel.innerHTML = '<option value="">' + esc(t('All my knowledge bases')) + '</option>' +
      state.kbs.map(function (kb) { return '<option value="' + esc(kb.id) + '">' + esc(kb.name) + '</option>'; }).join('');
    if (current && state.kbs.some(function (k) { return k.id === current; })) sel.value = current;
  }

  function renderKbHead() {
    var kb = state.current;
    byId('kb-title').textContent = kb ? kb.name : '—';
    byId('kb-desc').textContent = kb ? (kb.description || '') : '';
    byId('btn-upload').disabled = !kb || !canManage(kb);
  }

  function canManage(kb) {
    return kb.scope === 'public' ? state.isAdmin : true;
  }

  /* ---------------- 文档列表 ---------------- */
  function loadDocs() {
    var kb = state.current;
    if (!kb) {
      byId('doc-body').innerHTML = '<tr><td colspan="6"><div class="empty"><span>' + esc(t('Select or create a knowledge base')) + '</span></div></td></tr>';
      return;
    }
    api.get('/api/kb/' + encodeURIComponent(kb.id) + '/documents').then(function (docs) {
      state.docs = docs || [];
      if (!state.docs.length) {
        byId('doc-body').innerHTML = '<tr><td colspan="6"><div class="empty"><i class="ic ic-lg" data-lucide="file-text"></i><span>' + esc(t('No documents — upload regulations to enable retrieval')) + '</span></div></td></tr>';
        ui.refreshIcons();
        return;
      }
      byId('doc-body').innerHTML = state.docs.map(function (doc) {
        var dates = [doc.publishDate ? t('published') + ' ' + doc.publishDate : '',
                     doc.effectiveDate ? t('effective') + ' ' + doc.effectiveDate : '',
                     doc.lastIndexedAt ? t('indexed at') + ' ' + ui.fmtAgo(doc.lastIndexedAt) : ''].filter(Boolean).join('<br>');
        return '<tr>' +
          '<td><div class="cell-main"><span class="cell-title">' + esc(doc.title || doc.filename) +
            (doc.flaggedOutdated ? ' <span class="badge badge-warning">' + esc(t('possibly outdated')) + '</span>' : '') + '</span>' +
          '<span class="cell-sub mono">' + esc(doc.filename) + (doc.source ? ' · ' + esc(doc.source) : '') + '</span></div></td>' +
          '<td>' + esc(doc.market || '—') + (doc.language ? '<br><span class="tiny">' + esc(doc.language) + '</span>' : '') + '</td>' +
          '<td class="tiny">' + (dates || '—') + '</td>' +
          '<td>' + statusBadge(doc) + (doc.error ? '<br><span class="tiny" style="color:var(--state-error)">' + esc(doc.error) + '</span>' : '') + '</td>' +
          '<td class="num">' + (doc.chunkCount || 0) + '</td>' +
          '<td><div class="kb-doc-actions">' +
            '<button type="button" class="btn btn-ghost" data-act="view" data-id="' + esc(doc.id) + '">' + esc(t('View text')) + '</button>' +
            (canManage(kb) ?
              '<button type="button" class="btn btn-ghost" data-act="meta" data-id="' + esc(doc.id) + '">' + esc(t('Metadata')) + '</button>' +
              '<button type="button" class="btn btn-ghost" data-act="flag" data-id="' + esc(doc.id) + '">' + esc(doc.flaggedOutdated ? t('Unflag outdated') : t('Flag outdated')) + '</button>' +
              '<button type="button" class="btn btn-ghost" data-act="reindex" data-id="' + esc(doc.id) + '">' + esc(t('Reindex')) + '</button>' +
              '<button type="button" class="btn btn-danger" data-act="delete" data-id="' + esc(doc.id) + '">' + esc(t('Delete')) + '</button>' : '') +
          '</div></td></tr>';
      }).join('');
    }).catch(function (e) { ui.toast(e.message); });
  }

  function findDoc(id) {
    for (var i = 0; i < state.docs.length; i++) if (state.docs[i].id === id) return state.docs[i];
    return null;
  }

  /* ---------------- 弹窗 ---------------- */
  function dialog(html, wide) {
    var mask = document.createElement('div');
    mask.className = 'dialog-mask';
    mask.innerHTML = '<div class="dialog' + (wide ? ' dialog-wide' : '') + '" role="dialog" aria-modal="true">' + html + '</div>';
    document.body.appendChild(mask);
    mask.addEventListener('click', function (e) { if (e.target === mask) mask.remove(); });
    return mask;
  }

  function openCreateKb() {
    var mask = dialog(
      '<div class="card-head"><span class="section-title">' + esc(t('Create knowledge base')) + '</span></div>' +
      '<div class="field"><label class="label">' + esc(t('Name')) + '</label><input class="input" id="ck-name"></div>' +
      '<div class="field"><label class="label">' + esc(t('Description')) + '</label><textarea class="input" id="ck-desc" rows="2"></textarea></div>' +
      (state.isAdmin ? '<div class="field"><label class="label">' + esc(t('Scope')) + '</label>' +
        '<select class="input" id="ck-scope"><option value="personal">' + esc(t('personal')) + '</option><option value="public">' + esc(t('public (all users)')) + '</option></select></div>' : '') +
      '<p class="image-error hidden" id="ck-error" role="alert"></p>' +
      '<div class="row-actions"><button type="button" class="btn btn-ghost" id="ck-cancel">' + esc(t('Cancel')) + '</button>' +
      '<button type="button" class="btn btn-primary" id="ck-ok">' + esc(t('Create')) + '</button></div>');
    mask.querySelector('#ck-cancel').addEventListener('click', function () { mask.remove(); });
    mask.querySelector('#ck-ok').addEventListener('click', function () {
      var err = mask.querySelector('#ck-error');
      err.classList.add('hidden');
      api.post('/api/kb', {
        name: mask.querySelector('#ck-name').value.trim(),
        description: mask.querySelector('#ck-desc').value.trim(),
        scope: state.isAdmin ? mask.querySelector('#ck-scope').value : 'personal'
      }).then(function () {
        mask.remove(); ui.toast(t('Created')); loadKbs(false);
      }).catch(function (e) { err.textContent = e.message; err.classList.remove('hidden'); });
    });
  }

  function openUpload() {
    var kb = state.current;
    if (!kb) return;
    var mask = dialog(
      '<div class="card-head"><span class="section-title">' + esc(t('Upload document')) + ' · ' + esc(kb.name) + '</span></div>' +
      '<p class="hint">' + esc(t('PDF / TXT / Markdown / DOCX, max 10 MiB. Content is indexed as untrusted data.')) + '</p>' +
      '<div class="field"><input class="input" id="up-file" type="file" accept=".pdf,.txt,.md,.docx"></div>' +
      '<div class="form-grid">' +
      '<div class="field"><label class="label">' + esc(t('Regulation name')) + '</label><input class="input" id="up-title"></div>' +
      '<div class="field"><label class="label">' + esc(t('Source')) + '</label><input class="input" id="up-source" placeholder="' + esc(t('e.g. national legislature / EUR-Lex')) + '"></div>' +
      '<div class="field"><label class="label">' + esc(t('Market')) + '</label><input class="input" id="up-market" placeholder="e.g. EU / US / CN"></div>' +
      '<div class="field"><label class="label">' + esc(t('Language')) + '</label><input class="input" id="up-language" placeholder="e.g. zh / en / de"></div>' +
      '<div class="field"><label class="label">' + esc(t('Publish date')) + '</label><input class="input" id="up-publish" type="date"></div>' +
      '<div class="field"><label class="label">' + esc(t('Effective date')) + '</label><input class="input" id="up-effective" type="date"></div>' +
      '</div>' +
      '<div class="field"><label class="label">' + esc(t('Source URL')) + '</label><input class="input" id="up-url" placeholder="https://…"></div>' +
      '<p class="image-error hidden" id="up-error" role="alert"></p>' +
      '<div class="row-actions"><button type="button" class="btn btn-ghost" id="up-cancel">' + esc(t('Cancel')) + '</button>' +
      '<button type="button" class="btn btn-primary" id="up-ok">' + esc(t('Upload & index')) + '</button></div>', true);
    mask.querySelector('#up-cancel').addEventListener('click', function () { mask.remove(); });
    mask.querySelector('#up-ok').addEventListener('click', function () {
      var err = mask.querySelector('#up-error');
      err.classList.add('hidden');
      var file = mask.querySelector('#up-file').files[0];
      if (!file) { err.textContent = t('Please choose a file'); err.classList.remove('hidden'); return; }
      var fd = new FormData();
      fd.append('file', file);
      ['title', 'source', 'market', 'language', 'url'].forEach(function (k) {
        var v = mask.querySelector('#up-' + k).value.trim();
        if (v) fd.append(k === 'url' ? 'sourceUrl' : k, v);
      });
      if (mask.querySelector('#up-publish').value) fd.append('publishDate', mask.querySelector('#up-publish').value);
      if (mask.querySelector('#up-effective').value) fd.append('effectiveDate', mask.querySelector('#up-effective').value);
      var btn = mask.querySelector('#up-ok');
      btn.disabled = true;
      api.post('/api/kb/' + encodeURIComponent(kb.id) + '/documents', fd).then(function (doc) {
        mask.remove();
        if (doc.status === 'failed') ui.toast(t('Upload saved but indexing failed') + ': ' + (doc.error || ''));
        else ui.toast(t('Document indexed') + ' · ' + doc.chunkCount + ' ' + t('chunks'));
        loadKbs(true);
      }).catch(function (e) {
        btn.disabled = false; err.textContent = e.message; err.classList.remove('hidden');
      });
    });
  }

  function openMetadata(doc) {
    var mask = dialog(
      '<div class="card-head"><span class="section-title">' + esc(t('Metadata')) + ' · ' + esc(doc.filename) + '</span></div>' +
      '<div class="form-grid">' +
      '<div class="field"><label class="label">' + esc(t('Regulation name')) + '</label><input class="input" id="md-title" value="' + esc(doc.title || '') + '"></div>' +
      '<div class="field"><label class="label">' + esc(t('Source')) + '</label><input class="input" id="md-source" value="' + esc(doc.source || '') + '"></div>' +
      '<div class="field"><label class="label">' + esc(t('Market')) + '</label><input class="input" id="md-market" value="' + esc(doc.market || '') + '"></div>' +
      '<div class="field"><label class="label">' + esc(t('Language')) + '</label><input class="input" id="md-language" value="' + esc(doc.language || '') + '"></div>' +
      '<div class="field"><label class="label">' + esc(t('Publish date')) + '</label><input class="input" id="md-publish" type="date" value="' + esc(doc.publishDate || '') + '"></div>' +
      '<div class="field"><label class="label">' + esc(t('Effective date')) + '</label><input class="input" id="md-effective" type="date" value="' + esc(doc.effectiveDate || '') + '"></div>' +
      '</div>' +
      '<div class="field"><label class="label">' + esc(t('Source URL')) + '</label><input class="input" id="md-url" value="' + esc(doc.sourceUrl || '') + '"></div>' +
      '<label class="tiny flex items-center gap-2"><input type="checkbox" id="md-flag"' + (doc.flaggedOutdated ? ' checked' : '') + '> ' + esc(t('Flag as possibly outdated / needs verification')) + '</label>' +
      '<p class="image-error hidden" id="md-error" role="alert"></p>' +
      '<div class="row-actions"><button type="button" class="btn btn-ghost" id="md-cancel">' + esc(t('Cancel')) + '</button>' +
      '<button type="button" class="btn btn-primary" id="md-ok">' + esc(t('Save')) + '</button></div>', true);
    mask.querySelector('#md-cancel').addEventListener('click', function () { mask.remove(); });
    mask.querySelector('#md-ok').addEventListener('click', function () {
      var err = mask.querySelector('#md-error');
      err.classList.add('hidden');
      api.put('/api/kb/' + encodeURIComponent(state.current.id) + '/documents/' + encodeURIComponent(doc.id), {
        title: mask.querySelector('#md-title').value.trim(),
        source: mask.querySelector('#md-source').value.trim(),
        market: mask.querySelector('#md-market').value.trim(),
        language: mask.querySelector('#md-language').value.trim(),
        publishDate: mask.querySelector('#md-publish').value,
        effectiveDate: mask.querySelector('#md-effective').value,
        sourceUrl: mask.querySelector('#md-url').value.trim(),
        flaggedOutdated: mask.querySelector('#md-flag').checked
      }).then(function () {
        mask.remove(); ui.toast(t('Saved')); loadDocs();
      }).catch(function (e) { err.textContent = e.message; err.classList.remove('hidden'); });
    });
  }

  function openContent(doc) {
    api.get('/api/kb/' + encodeURIComponent(state.current.id) + '/documents/' + encodeURIComponent(doc.id) + '/content')
      .then(function (res) {
        var mask = dialog(
          '<div class="card-head"><span class="section-title">' + esc(doc.filename) + '</span></div>' +
          '<p class="hint">' + esc(t('Extracted original text (system extraction, not AI interpretation)')) + '</p>' +
          '<div class="kb-content-view">' + esc(res.content || t('No extracted content')) + '</div>' +
          '<div class="row-actions"><button type="button" class="btn btn-primary" id="cv-ok">' + esc(t('Done')) + '</button></div>', true);
        mask.querySelector('#cv-ok').addEventListener('click', function () { mask.remove(); });
      }).catch(function (e) { ui.toast(e.message); });
  }

  function confirmDeleteKb(kb) {
    var mask = dialog(
      '<div class="card-head"><span class="section-title">' + esc(t('Delete knowledge base')) + ' · ' + esc(kb.name) + '</span></div>' +
      '<p class="hint">' + esc(t('All documents and index chunks in it will be removed.')) + '</p>' +
      '<div class="row-actions"><button type="button" class="btn btn-ghost" id="dk-cancel">' + esc(t('Cancel')) + '</button>' +
      '<button type="button" class="btn btn-danger" id="dk-ok">' + esc(t('Delete')) + '</button></div>');
    mask.querySelector('#dk-cancel').addEventListener('click', function () { mask.remove(); });
    mask.querySelector('#dk-ok').addEventListener('click', function (e) {
      var btn = e.currentTarget;
      btn.disabled = true;
      api.del('/api/kb/' + encodeURIComponent(kb.id))
        .then(function () {
          mask.remove();
          ui.toast(t('Deleted'));
          if (state.current && state.current.id === kb.id) state.current = null;
          byId('search-results').innerHTML = '';
          loadKbs(false);
        })
        .catch(function (err) { btn.disabled = false; ui.toast(err.message); });
    });
  }

  /* ---------------- 检索测试 ---------------- */
  function runSearch() {
    var q = byId('search-q').value.trim();
    if (!q) return;
    var kbId = byId('search-kb').value;
    byId('search-results').innerHTML = '<div class="empty" role="status"><span class="spinner"></span></div>';
    api.get('/api/kb-search?q=' + encodeURIComponent(q) + (kbId ? '&kb_id=' + encodeURIComponent(kbId) : ''))
      .then(function (res) {
        if (!res.results.length) {
          byId('search-results').innerHTML = '<div class="empty"><i class="ic ic-lg" data-lucide="search-x"></i><span>' + esc(t('No matching chunks')) + '</span></div>';
          ui.refreshIcons();
          return;
        }
        byId('search-results').innerHTML = res.results.map(function (h) {
          return '<div class="kb-hit">' +
            '<div class="flex items-center gap-2" style="flex-wrap:wrap">' +
              '<span class="cell-title">' + esc(h.source || '') + '</span>' +
              '<span class="tag">' + esc(h.heading || '') + '</span>' +
              (h.builtin ? '<span class="badge badge-sevinfo">' + esc(t('built-in')) + '</span>' : '') +
              (h.flaggedOutdated ? '<span class="badge badge-warning">' + esc(t('possibly outdated')) + '</span>' : '') +
              '<span class="mono tiny" style="margin-left:auto">' + esc(String(h.score)) + '</span></div>' +
            '<div class="tiny" style="margin-top:0.3rem;color:var(--color-text-muted)">' + esc(h.snippet || '') + '</div></div>';
        }).join('');
        ui.refreshIcons();
      }).catch(function (e) { ui.toast(e.message); });
  }

  /* ---------------- 事件 ---------------- */
  function init() {
    ui.setActiveNav('kb');
    window.CP.auth.ensure().then(function (session) {
      state.isAdmin = session.user && session.user.role === 'admin';
      loadKbs(false);
    });
    byId('kb-list').addEventListener('click', function (e) {
      var del = e.target.closest('[data-kb-del]');
      if (del) {
        var target = state.kbs.find(function (k) { return k.id === del.getAttribute('data-kb-del'); });
        if (target) confirmDeleteKb(target);
        return;
      }
      var btn = e.target.closest('[data-kb]');
      if (!btn) return;
      state.current = state.kbs.find(function (k) { return k.id === btn.getAttribute('data-kb'); }) || null;
      renderKbList();
      renderKbHead();
      loadDocs();
    });
    byId('btn-create-kb').addEventListener('click', openCreateKb);
    byId('btn-upload').addEventListener('click', openUpload);
    byId('btn-search').addEventListener('click', runSearch);
    byId('search-q').addEventListener('keydown', function (e) { if (e.key === 'Enter') runSearch(); });

    byId('doc-body').addEventListener('click', function (e) {
      var btn = e.target.closest('button[data-act]');
      if (!btn) return;
      var doc = findDoc(btn.getAttribute('data-id'));
      if (!doc) return;
      var act = btn.getAttribute('data-act');
      if (act === 'view') openContent(doc);
      else if (act === 'meta') openMetadata(doc);
      else if (act === 'flag') {
        api.put('/api/kb/' + encodeURIComponent(state.current.id) + '/documents/' + encodeURIComponent(doc.id),
          { flaggedOutdated: !doc.flaggedOutdated })
          .then(function () { loadDocs(); })
          .catch(function (err) { ui.toast(err.message); });
      } else if (act === 'reindex') {
        btn.disabled = true;
        api.post('/api/kb/' + encodeURIComponent(state.current.id) + '/documents/' + encodeURIComponent(doc.id) + '/reindex', {})
          .then(function () { ui.toast(t('Reindexed')); loadKbs(true); })
          .catch(function (err) { ui.toast(err.message); btn.disabled = false; });
      } else if (act === 'delete') {
        var mask = dialog(
          '<div class="card-head"><span class="section-title">' + esc(t('Delete document')) + '</span></div>' +
          '<p class="hint">' + esc(t('The document and its index chunks will be removed.')) + '</p>' +
          '<div class="row-actions"><button type="button" class="btn btn-ghost" id="dd-cancel">' + esc(t('Cancel')) + '</button>' +
          '<button type="button" class="btn btn-danger" id="dd-ok">' + esc(t('Delete')) + '</button></div>');
        mask.querySelector('#dd-cancel').addEventListener('click', function () { mask.remove(); });
        mask.querySelector('#dd-ok').addEventListener('click', function () {
          api.del('/api/kb/' + encodeURIComponent(state.current.id) + '/documents/' + encodeURIComponent(doc.id))
            .then(function () { mask.remove(); ui.toast(t('Deleted')); loadKbs(true); })
            .catch(function (err) { ui.toast(err.message); });
        });
      }
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
