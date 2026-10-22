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

  /* ---- 顶栏搜索（审查记录） ---- */
  function initGlobalSearch() {
    var input = document.getElementById('global-search');
    if (!input) return;
    var q = '';
    try { q = new URLSearchParams(window.location.search).get('q') || ''; } catch (e) {}
    if (q) input.value = q;
    input.addEventListener('keydown', function (event) {
      if (event.key !== 'Enter') return;
      event.preventDefault();
      var value = input.value.trim();
      var local = document.getElementById('q');
      /* 报告页：直接驱动页内筛选，不刷新 */
      if (local) {
        local.value = value;
        local.dispatchEvent(new Event('input', { bubbles: true }));
        return;
      }
      window.location.href = 'reports.html' + (value ? '?q=' + encodeURIComponent(value) : '');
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
