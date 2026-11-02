/* inGrid — shared UI helpers (window.CP.ui).
 * Plain JavaScript, file:// safe. Bootstraps mock store + engine.
 */
(function () {
  'use strict';

  var store = window.CP.store;
  store.seedIfEmpty();
  if (window.CP.scanEngine) window.CP.scanEngine.bootstrap();

  var SEV_CLASS = { Critical: 'badge-crit', High: 'badge-high', Medium: 'badge-med', Low: 'badge-low', Info: 'badge-sevinfo' };
  var RISK_CLASS = { critical: 'risk-crit', high: 'risk-high', medium: 'risk-med', low: 'risk-low', none: 'risk-none' };
  var RISK_LABEL = { critical: 'Critical', high: 'High', medium: 'Medium', low: 'Low', none: 'None' };

  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function t(k) {
    var i18n = window.CP.i18n;
    return (i18n && i18n.t) ? i18n.t(k) : k;
  }

  function pad(n) { return n < 10 ? '0' + n : '' + n; }

  function fmtTime(ts) {
    if (!ts) return '\u2014';
    var d = new Date(ts);
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
  }

  function fmtAgo(ts) {
    if (!ts) return '\u2014';
    var s = Math.max(0, Math.floor((Date.now() - ts) / 1000));
    if (s < 60) return s + t('s ago');
    var m = Math.floor(s / 60); if (m < 60) return m + t('m ago');
    var h = Math.floor(m / 60); if (h < 24) return h + t('h ago');
    return Math.floor(h / 24) + t('d ago');
  }

  function fmtDuration(ms) {
    if (ms == null) return '\u2014';
    var s = Math.max(0, Math.floor(ms / 1000));
    var m = Math.floor(s / 60); s = s % 60;
    var h = Math.floor(m / 60); m = m % 60;
    if (h) return h + t('h') + ' ' + m + t('m');
    if (m) return m + t('m') + ' ' + s + t('s');
    return s + t('s');
  }

  function statusBadge(status) {
    var map = {
      running: ['badge-running', 'Running'],
      completed: ['badge-success', 'Completed'],
      stopped: ['badge-warning', 'Stopped'],
      failed: ['badge-error', 'Failed'],
      pending: ['badge-pending', 'Pending'],
      scanning: ['badge-running', 'Scanning']
    };
    var m = map[status] || ['badge-pending', status || '\u2014'];
    return '<span class="badge ' + m[0] + '"><span class="dot"></span>' + esc(t(m[1])) + '</span>';
  }

  function sevBadge(sev) {
    var c = SEV_CLASS[sev] || 'badge-sevinfo';
    return '<span class="badge ' + c + '">' + esc(t(sev || 'Info')) + '</span>';
  }

  function riskBadge(risk) {
    var c = RISK_CLASS[risk] || 'risk-none';
    return '<span class="badge ' + c + '">' + esc(t(RISK_LABEL[risk] || 'None')) + '</span>';
  }

  function riskBar(risk) {
    var c = RISK_CLASS[risk] || 'risk-none';
    return '<div class="riskbar ' + c + '"><span style="width:100%"></span></div>';
  }

  var toastTimer = null;
  function toast(msg) {
    var el = document.getElementById('toast');
    if (!el) {
      el = document.createElement('div');
      el.className = 'toast';
      el.id = 'toast';
      el.innerHTML = '<i class="ic" data-lucide="check-circle-2"></i><span></span>';
      document.body.appendChild(el);
      if (window.lucide) lucide.createIcons();
    }
    el.querySelector('span').textContent = msg;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove('show'); }, 2600);
  }

  function refreshIcons(root) { if (window.lucide) lucide.createIcons(); }

  function setActiveNav(key) {
    var links = document.querySelectorAll('.nav-link');
    for (var i = 0; i < links.length; i++) {
      var a = links[i];
      if (a.getAttribute('data-nav-key') === key) a.classList.add('active');
      else a.classList.remove('active');
    }
  }

  function byId(id) { return document.getElementById(id); }
  function qs(sel, root) { return (root || document).querySelector(sel); }

  /* ---- Theme (light / dark) ---- */
  var THEME_KEY = 'ccs-theme';

  function currentTheme() {
    return document.documentElement.classList.contains('dark') ? 'dark' : 'light';
  }

  function applyTheme(mode, persist) {
    var root = document.documentElement;
    if (mode === 'dark') { root.classList.remove('light'); root.classList.add('dark'); }
    else { root.classList.remove('dark'); root.classList.add('light'); }
    if (persist) {
      try { localStorage.setItem(THEME_KEY, mode); } catch (e) {}
    }
  }

  function initTheme() {
    var saved = null;
    try { saved = localStorage.getItem(THEME_KEY); } catch (e) {}
    if (saved === 'dark' || saved === 'light') {
      applyTheme(saved, false);
    } else if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) {
      applyTheme('dark', false);
    } else {
      applyTheme('light', false);
    }
  }

  function injectThemeToggle() {
    var host = document.querySelector('.topbar-actions');
    if (!host || document.getElementById('theme-toggle')) return;
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'theme-toggle';
    btn.className = 'theme-toggle';
    btn.title = t('Toggle light / dark');
    btn.setAttribute('aria-label', t('Toggle light / dark mode'));
    btn.innerHTML = '<span class="tt-icon tt-sun"><i data-lucide="sun"></i></span>' +
      '<span class="tt-icon tt-moon"><i data-lucide="moon"></i></span>';
    btn.addEventListener('click', function () {
      applyTheme(currentTheme() === 'dark' ? 'light' : 'dark', true);
    });
    host.appendChild(btn);
    if (window.lucide) lucide.createIcons();
  }

  /* ---- 顶栏全局搜索 ----
   * 统一检索：页面快捷跳转 / 项目与报告 / 知识库 / 规则。
   * 键盘 ↑ ↓ 选择、Enter 打开、Esc 关闭；⌘/Ctrl + K（或 /）聚焦。
   * 远程数据在首次打开面板时并行拉取并缓存，之后只做本地过滤，输入零延迟。
   * 保留旧行为：页面内存在 #q（报告列表的筛选框）时，未选中结果按 Enter 仍驱动页内筛选。
   */
  var GSEARCH_LIMIT = 6;

  /* 静态页面清单；keys 为额外的同义词（中英混合），便于「新建 / new / 知识库 / kb」都能命中 */
  var GSEARCH_PAGES = [
    { href: 'dashboard.html', icon: 'layout-dashboard', label: 'Dashboard', keys: 'overview chart home 总览 图表 首页' },
    { href: 'search.html', icon: 'plus-circle', label: 'New Scan', keys: 'new launch exact search images unified 新建 发起 精确 搜索 图片 统一' },
    { href: 'projects.html', icon: 'activity', label: 'Projects', keys: 'tasks running progress 项目 任务 进行中 进度' },
    { href: 'reports.html', icon: 'file-text', label: 'Reports', keys: 'report list 报告 结果 列表' },
    { href: 'review.html', icon: 'clipboard-check', label: 'Review Queue', keys: 'human review 复核 人工审核 队列' },
    { href: 'kb.html', icon: 'book-open', label: 'KB', keys: 'knowledge base rag 知识库 法规 检索' },
    { href: 'rules.html', icon: 'sliders-horizontal', label: 'LLM Rules', keys: 'rules prompt 规则 策略 提示词' },
    { href: 'models.html', icon: 'cpu', label: 'Models', keys: 'llm vision ocr 大模型 视觉 语言' },
    { href: 'settings.html', icon: 'settings', label: 'Settings', keys: 'preferences tokens 设置 偏好 令牌' },
    { href: 'admin.html', icon: 'shield-check', label: 'Admin', navKey: 'admin', keys: 'users audit 管理后台 用户 审计' }
  ];

  var GSEARCH_STATUS = { running: 'Running', completed: 'Completed', stopped: 'Stopped', failed: 'Failed', pending: 'Pending' };
  var GSEARCH_TYPE_ICON = { exact: 'link-2', search: 'search', images: 'images', unified: 'layers' };

  function gsearchTerms(query) {
    return String(query == null ? '' : query).toLowerCase().split(/\s+/).filter(Boolean);
  }

  /* 多个关键词之间是「与」关系：必须全部命中 */
  function gsearchHit(haystack, terms) {
    if (!terms.length) return true;
    var hay = String(haystack == null ? '' : haystack).toLowerCase();
    for (var i = 0; i < terms.length; i++) {
      if (hay.indexOf(terms[i]) === -1) return false;
    }
    return true;
  }

  /* 把命中的关键词包进 <mark>：先合并重叠区间再切分，避免产生嵌套标签 */
  function gsearchMark(text, terms) {
    var raw = String(text == null ? '' : text);
    if (!terms.length) return esc(raw);
    var lower = raw.toLowerCase();
    var spans = [];
    for (var i = 0; i < terms.length; i++) {
      var from = 0, at;
      while ((at = lower.indexOf(terms[i], from)) !== -1) {
        spans.push([at, at + terms[i].length]);
        from = at + terms[i].length;
      }
    }
    if (!spans.length) return esc(raw);
    spans.sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; });
    var merged = [spans[0]];
    for (var j = 1; j < spans.length; j++) {
      var last = merged[merged.length - 1];
      if (spans[j][0] <= last[1]) last[1] = Math.max(last[1], spans[j][1]);
      else merged.push(spans[j]);
    }
    var html = '', cursor = 0;
    for (var k = 0; k < merged.length; k++) {
      html += esc(raw.slice(cursor, merged[k][0])) +
        '<mark>' + esc(raw.slice(merged[k][0], merged[k][1])) + '</mark>';
      cursor = merged[k][1];
    }
    return html + esc(raw.slice(cursor));
  }

  function gsearchPageRows() {
    var rows = [];
    for (var i = 0; i < GSEARCH_PAGES.length; i++) {
      var page = GSEARCH_PAGES[i];
      /* 管理后台入口仅管理员可见，未登录或非管理员时不参与搜索 */
      if (page.navKey) {
        var nav = document.querySelector('.nav-link[data-nav-key="' + page.navKey + '"]');
        if (!nav || nav.hidden) continue;
      }
      rows.push({
        group: 'jump', icon: page.icon, title: t(page.label),
        text: page.label + ' ' + t(page.label) + ' ' + page.keys,
        href: page.href
      });
    }
    return rows;
  }

  /* 项目与报告同源（后端 /api/reports 与 /api/scans 返回同一份记录），只取一次避免重复条目 */
  function gsearchRecordRows(list) {
    return (list || []).map(function (r) {
      var typeLabel = r.type === 'images' ? t('Product Images') : r.type === 'unified' ? t('Unified Scan')
        : r.type === 'exact' ? t('Exact') : t('Search');
      var sub = [typeLabel, r.platform, GSEARCH_STATUS[r.status] ? t(GSEARCH_STATUS[r.status]) : r.status,
        r.findingCount ? r.findingCount + ' ' + t('Findings') : '', r.id].filter(Boolean).join(' \u00b7 ');
      return {
        group: 'records', icon: GSEARCH_TYPE_ICON[r.type] || 'search',
        title: r.productName || r.keyword || r.target || r.id, sub: sub,
        text: [r.id, r.target, r.productName, r.keyword, r.platform, r.status, r.type, typeLabel].join(' '),
        href: 'report-detail.html?id=' + encodeURIComponent(r.id)
      };
    });
  }

  function gsearchKbRows(list) {
    return (list || []).map(function (kb) {
      return {
        group: 'kb', icon: 'book-open', title: kb.name,
        sub: (kb.scope === 'public' ? t('public') : t('personal')) + ' \u00b7 ' + kb.docCount + ' ' + t('documents'),
        text: [kb.id, kb.name, kb.description, kb.scope].join(' '),
        href: 'kb.html?kb=' + encodeURIComponent(kb.id)
      };
    });
  }

  function gsearchRuleRows(list) {
    return (list || []).map(function (rule) {
      return {
        group: 'rules', icon: 'sliders-horizontal', title: rule.name,
        sub: 'P' + rule.priority + (rule.description ? ' \u00b7 ' + rule.description : ''),
        text: [rule.id, rule.name, rule.description, rule.promptHint].join(' '),
        href: 'rules.html?rule=' + encodeURIComponent(rule.id)
      };
    });
  }

  function initGlobalSearch() {
    var input = document.getElementById('global-search');
    var host = input && input.parentNode;
    if (!host) return;

    /* 输入框右侧的快捷键提示（窄屏空间不足时由 CSS 交由 overflow 处理） */
    var hint = document.createElement('span');
    hint.className = 'search-hint';
    hint.setAttribute('aria-hidden', 'true');
    hint.innerHTML = '<kbd>/</kbd>';
    host.appendChild(hint);

    var panel = document.createElement('div');
    panel.className = 'gsearch';
    panel.id = 'global-search-panel';
    panel.setAttribute('role', 'listbox');
    panel.hidden = true;
    host.appendChild(panel);

    var remote = null;   /* 远程结果缓存，首次打开面板时加载 */
    var loading = false;
    var items = [];
    var active = -1;

    var q = '';
    try { q = new URLSearchParams(window.location.search).get('q') || ''; } catch (e) {}
    if (q) input.value = q;

    function loadRemote() {
      if (remote || loading) return;
      loading = true;
      var jobs = [];
      if (window.CP.reportService) {
        jobs.push(window.CP.reportService.getReports()
          .then(gsearchRecordRows).catch(function () { return []; }));
      }
      if (window.CP.api) {
        jobs.push(window.CP.api.get('/api/kb').then(gsearchKbRows).catch(function () { return []; }));
        jobs.push(window.CP.api.get('/api/rules').then(gsearchRuleRows).catch(function () { return []; }));
      }
      Promise.all(jobs).then(function (groups) {
        remote = [];
        for (var i = 0; i < groups.length; i++) remote = remote.concat(groups[i]);
        loading = false;
        if (!panel.hidden) render();
      }).catch(function () { loading = false; });
    }

    function highlightActive() {
      var nodes = panel.querySelectorAll('.gsearch-item');
      for (var i = 0; i < nodes.length; i++) {
        var on = Number(nodes[i].getAttribute('data-index')) === active;
        nodes[i].classList.toggle('active', on);
        nodes[i].setAttribute('aria-selected', on ? 'true' : 'false');
      }
      var node = nodes[active];
      if (node && node.scrollIntoView) {
        try { node.scrollIntoView({ block: 'nearest' }); } catch (e) { node.scrollIntoView(); }
      }
    }

    function render() {
      var terms = gsearchTerms(input.value);
      var pool = gsearchPageRows().concat(remote || []);
      var buckets = { jump: [], records: [], kb: [], rules: [] };
      for (var i = 0; i < pool.length; i++) {
        var row = pool[i];
        if (!gsearchHit(row.text, terms)) continue;
        if (buckets[row.group].length >= GSEARCH_LIMIT) continue;
        buckets[row.group].push(row);
      }
      var order = ['jump', 'records', 'kb', 'rules'];
      var titles = { jump: t('Jump to page'), records: t('Projects & Reports'), kb: t('Knowledge bases'), rules: t('Rules') };
      items = [];
      var html = '';
      for (var g = 0; g < order.length; g++) {
        var rows = buckets[order[g]];
        if (!rows.length) continue;
        html += '<div class="gsearch-group">' + esc(titles[order[g]]) + '</div>';
        for (var r = 0; r < rows.length; r++) {
          var index = items.length;
          items.push(rows[r]);
          html += '<button type="button" class="gsearch-item" role="option" aria-selected="false" data-index="' + index + '">' +
            '<i class="ic ic-sm" data-lucide="' + esc(rows[r].icon) + '"></i>' +
            '<span class="gsearch-main"><span class="gsearch-title">' + gsearchMark(rows[r].title, terms) + '</span>' +
            (rows[r].sub ? '<span class="gsearch-sub">' + gsearchMark(rows[r].sub, terms) + '</span>' : '') +
            '</span></button>';
        }
      }
      if (!items.length) {
        html += '<div class="gsearch-empty">' + esc(t('No matches — press Enter to search reports')) + '</div>';
      }
      html += '<div class="gsearch-foot"><kbd>\u2191</kbd><kbd>\u2193</kbd><span>' + esc(t('navigate')) +
        '</span><kbd>Enter</kbd><span>' + esc(t('open')) + '</span><kbd>Esc</kbd><span>' + esc(t('close')) +
        '</span><span class="grow"></span>' + items.length + ' ' + esc(t('results')) + '</div>';
      panel.innerHTML = html;
      refreshIcons();
      highlightActive();
    }

    function openPanel() {
      if (!panel.hidden) { render(); return; }
      panel.hidden = false;
      loadRemote();
      render();
    }

    function closePanel() {
      if (panel.hidden) return;
      panel.hidden = true;
      active = -1;
    }

    function openItem(row) {
      if (!row) return;
      closePanel();
      window.location.href = row.href;
    }

    /* 未选中结果时的 Enter：报告列表页驱动页内筛选，其它页跳到报告列表并带上关键词 */
    function runFallback() {
      var value = input.value.trim();
      var local = document.getElementById('q');
      if (local) {
        closePanel();
        local.value = value;
        local.dispatchEvent(new Event('input', { bubbles: true }));
        return;
      }
      window.location.href = 'reports.html' + (value ? '?q=' + encodeURIComponent(value) : '');
    }

    input.addEventListener('input', function () { active = -1; openPanel(); });
    input.addEventListener('focus', function () { openPanel(); });
    input.addEventListener('blur', function () { setTimeout(closePanel, 0); });

    input.addEventListener('keydown', function (event) {
      var key = event.key;
      if (key === 'ArrowDown' || key === 'ArrowUp') {
        if (panel.hidden) openPanel();
        if (!items.length) return;
        event.preventDefault();
        var step = key === 'ArrowDown' ? 1 : -1;
        active = active < 0 ? (step > 0 ? 0 : items.length - 1) : (active + step + items.length) % items.length;
        highlightActive();
        return;
      }
      if (key === 'Enter') {
        event.preventDefault();
        if (!panel.hidden && active >= 0 && items[active]) { openItem(items[active]); return; }
        runFallback();
        return;
      }
      if (key === 'Escape') { closePanel(); input.blur(); }
    });

    /* mousedown 而非 click：blur 会先于 click 触发并关闭面板，导致点击落空 */
    panel.addEventListener('mousedown', function (event) {
      var btn = event.target.closest && event.target.closest('[data-index]');
      if (!btn) return;
      event.preventDefault();
      openItem(items[Number(btn.getAttribute('data-index'))]);
    });
    panel.addEventListener('mousemove', function (event) {
      var btn = event.target.closest && event.target.closest('[data-index]');
      if (!btn) return;
      var index = Number(btn.getAttribute('data-index'));
      if (index !== active) { active = index; highlightActive(); }
    });

    document.addEventListener('click', function (event) {
      if (!host.contains(event.target)) closePanel();
    });

    document.addEventListener('keydown', function (event) {
      var key = String(event.key || '').toLowerCase();
      if ((event.metaKey || event.ctrlKey) && key === 'k') {
        event.preventDefault();
        input.focus();
        openPanel();
        return;
      }
      if (key === 'escape' && !panel.hidden) { closePanel(); return; }
      if (key !== '/' || event.metaKey || event.ctrlKey || event.altKey) return;
      var target = event.target || {};
      var tag = String(target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || target.isContentEditable) return;
      event.preventDefault();
      input.focus();
      openPanel();
    });
  }

  /* ---- 顶栏用户菜单（位于明暗主题按钮右侧） ---- */
  function injectUserMenu() {
    var host = document.querySelector('.topbar-actions');
    if (!host || document.getElementById('user-menu')) return;
    if (!window.CP.auth || !window.CP.auth.ensure) return;
    window.CP.auth.ensure().then(function (session) {
      var user = (session && session.user) || {};
      /* 管理后台入口仅 admin 可见（后端同样有 require_admin 硬校验，这里只是 UI 层） */
      if (user.role === 'admin') {
        var adminLink = document.getElementById('nav-admin');
        if (adminLink) adminLink.hidden = false;
      }
      var wrap = document.createElement('div');
      wrap.className = 'user-menu';
      wrap.id = 'user-menu';
      var initial = (user.username || '?').slice(0, 1).toUpperCase();
      wrap.innerHTML =
        '<button type="button" class="user-chip" id="user-chip" aria-haspopup="true" aria-expanded="false">' +
        '<span class="user-avatar">' + esc(initial) + '</span>' +
        '<span class="user-name">' + esc(user.username || '') + '</span>' +
        '<i class="ic" data-lucide="chevron-down"></i></button>' +
        '<div class="user-dropdown hidden" id="user-dropdown" role="menu">' +
        '<div class="user-meta"><strong>' + esc(user.username || '') + '</strong>' +
        '<span class="badge badge-sevinfo">' + esc(user.role === 'admin' ? t('Admin') : t('User')) + '</span></div>' +
        '<button type="button" class="user-action" id="user-change-password"><i class="ic" data-lucide="key-round"></i><span>' + esc(t('Change password')) + '</span></button>' +
        '<button type="button" class="user-action" id="user-logout"><i class="ic" data-lucide="log-out"></i><span>' + esc(t('Log out')) + '</span></button>' +
        '</div>';
      host.appendChild(wrap);
      refreshIcons();

      var chip = byId('user-chip');
      var dropdown = byId('user-dropdown');
      chip.addEventListener('click', function (e) {
        e.stopPropagation();
        var open = dropdown.classList.toggle('hidden');
        chip.setAttribute('aria-expanded', String(!open));
      });
      document.addEventListener('click', function (e) {
        if (!wrap.contains(e.target)) dropdown.classList.add('hidden');
      });
      byId('user-logout').addEventListener('click', function () { window.CP.auth.logout(); });
      byId('user-change-password').addEventListener('click', function () {
        dropdown.classList.add('hidden');
        openPasswordDialog();
      });
    }).catch(function () { /* 未登录会被 ensure 重定向 */ });
  }

  /* ---- 修改密码弹窗 ---- */
  function openPasswordDialog() {
    if (document.getElementById('pw-dialog')) return;
    var mask = document.createElement('div');
    mask.className = 'dialog-mask';
    mask.id = 'pw-dialog';
    mask.innerHTML =
      '<div class="dialog" role="dialog" aria-modal="true" aria-labelledby="pw-title">' +
      '<div class="card-head"><span class="section-title" id="pw-title">' + esc(t('Change password')) + '</span></div>' +
      '<div class="field"><label class="label" for="pw-old">' + esc(t('Current password')) + '</label>' +
      '<input class="input" id="pw-old" type="password" autocomplete="current-password"></div>' +
      '<div class="field"><label class="label" for="pw-new">' + esc(t('New password (min 8 chars)')) + '</label>' +
      '<input class="input" id="pw-new" type="password" autocomplete="new-password"></div>' +
      '<p class="image-error hidden" id="pw-error" role="alert"></p>' +
      '<div class="row-actions"><button type="button" class="btn btn-ghost" id="pw-cancel">' + esc(t('Cancel')) + '</button>' +
      '<button type="button" class="btn btn-primary" id="pw-ok">' + esc(t('Save')) + '</button></div>' +
      '</div>';
    document.body.appendChild(mask);
    function close() { mask.remove(); }
    byId('pw-cancel').addEventListener('click', close);
    mask.addEventListener('click', function (e) { if (e.target === mask) close(); });
    byId('pw-ok').addEventListener('click', function () {
      var err = byId('pw-error');
      err.classList.add('hidden');
      window.CP.api.put('/api/auth/password', {
        oldPassword: byId('pw-old').value, newPassword: byId('pw-new').value
      }).then(function () {
        close();
        toast(t('Password updated'));
      }).catch(function (e) {
        err.textContent = e.message || String(e);
        err.classList.remove('hidden');
      });
    });
    byId('pw-old').focus();
  }

  /* ---- Sidebar collapse ---- */
  var SIDEBAR_KEY = 'ccs-sidebar-collapsed';

  function applySidebar(collapsed) {
    var app = document.querySelector('.app');
    var btn = document.getElementById('sidebar-toggle');
    if (!app) return;
    app.classList.toggle('sidebar-collapsed', collapsed);
    if (btn) btn.setAttribute('aria-label', collapsed ? t('Expand sidebar') : t('Collapse sidebar'));
  }

  function initSidebar() {
    var btn = document.getElementById('sidebar-toggle');
    if (!btn) return;
    var collapsed = false;
    try { collapsed = localStorage.getItem(SIDEBAR_KEY) === '1'; } catch (e) {}
    applySidebar(collapsed);
    btn.addEventListener('click', function () {
      collapsed = !document.querySelector('.app').classList.contains('sidebar-collapsed');
      try { localStorage.setItem(SIDEBAR_KEY, collapsed ? '1' : '0'); } catch (e) {}
      applySidebar(collapsed);
    });
  }

  window.CP = window.CP || {};
  window.CP.ui = {
    esc: esc, fmtTime: fmtTime, fmtAgo: fmtAgo, fmtDuration: fmtDuration,
    statusBadge: statusBadge, sevBadge: sevBadge, riskBadge: riskBadge, riskBar: riskBar,
    toast: toast, refreshIcons: refreshIcons, setActiveNav: setActiveNav,
    byId: byId, qs: qs
  };

  initTheme();
  injectThemeToggle();
  injectUserMenu();
  initSidebar();
  initGlobalSearch();
})();
