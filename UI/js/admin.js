/* inGrid — 管理后台：用户管理 / 审计日志 / 安全事件（仅 admin 可访问）。 */
(function () {
  'use strict';

  var ui = window.CP.ui, api = window.CP.api, t = window.CP.i18n.t;
  var esc = ui.esc, byId = ui.byId;
  var me = null;
  var users = [];

  /* 非 admin 直接回仪表盘（后端 403 也会挡住，这里避免闪现） */
  window.CP.auth.ensure().then(function (session) {
    me = session.user;
    if (me.role !== 'admin') {
      window.location.href = 'dashboard.html';
      return;
    }
    ui.setActiveNav('admin');
    loadAll();
  });

  function loadAll() {
    loadOverview();
    loadUsers();
    loadAudit('');
    loadSecurity();
  }

  /* ---------------- 总览卡片 ---------------- */
  function loadOverview() {
    api.get('/api/admin/overview').then(function (o) {
      var cards = [
        { icon: 'users', label: t('Total users'), value: o.users.total, sub: t('active') + ' ' + o.users.active + ' · admin ' + o.users.admins },
        { icon: 'scroll-text', label: t('Audit records'), value: o.auditTotal, sub: t('all actions recorded') },
        { icon: 'shield-alert', label: t('Security events'), value: o.security.recentEvents, sub: t('recent auth.* entries') },
        { icon: 'key-round', label: t('Failed logins'), value: o.security.failedLogins, sub: o.security.lastFailedLogin ? t('last') + ' ' + ui.fmtAgo(o.security.lastFailedLogin) : t('none recorded') }
      ];
      byId('overview-cards').innerHTML = cards.map(function (c) {
        return '<div class="card stat-card"><div class="flex items-center gap-2">' +
          '<i class="ic" data-lucide="' + c.icon + '"></i>' +
          '<span class="meta">' + esc(c.label) + '</span></div>' +
          '<div class="stat-value num">' + esc(c.value) + '</div>' +
          '<span class="hint">' + esc(c.sub) + '</span></div>';
      }).join('');
      ui.refreshIcons();
    }).catch(function (e) { ui.toast(e.message); });
  }

  /* ---------------- 用户管理 ---------------- */
  function loadUsers() {
    api.get('/api/admin/users').then(function (list) {
      users = list;
      byId('users-body').innerHTML = list.map(function (u) {
        var isSelf = u.id === me.id;
        return '<tr>' +
          '<td><div class="cell-main"><span class="cell-title">' + esc(u.username) + (isSelf ? ' <span class="tag">' + esc(t('you')) + '</span>' : '') + '</span><span class="cell-sub mono">' + esc(u.id) + '</span></div></td>' +
          '<td><span class="badge ' + (u.role === 'admin' ? 'badge-warning' : 'badge-sevinfo') + '">' + esc(u.role) + '</span></td>' +
          '<td><span class="badge ' + (u.status === 'active' ? 'badge-success' : 'badge-error') + '">' + esc(t(u.status === 'active' ? 'active' : 'disabled')) + '</span></td>' +
          '<td class="num">' + esc(u.taskCount) + '</td>' +
          '<td class="mono">' + esc(ui.fmtTime(u.createdAt)) + '</td>' +
          '<td class="mono">' + esc(u.lastLoginAt ? ui.fmtAgo(u.lastLoginAt) : '—') + '</td>' +
          '<td><div class="user-actions">' +
            '<button type="button" class="btn btn-ghost" data-act="role" data-id="' + esc(u.id) + '">' + esc(u.role === 'admin' ? t('Set as user') : t('Set as admin')) + '</button>' +
            '<button type="button" class="btn btn-ghost" data-act="toggle" data-id="' + esc(u.id) + '"' + (isSelf ? ' disabled' : '') + '>' + esc(u.status === 'active' ? t('Disable') : t('Enable')) + '</button>' +
            '<button type="button" class="btn btn-ghost" data-act="reset" data-id="' + esc(u.id) + '">' + esc(t('Reset password')) + '</button>' +
            '<button type="button" class="btn btn-danger" data-act="delete" data-id="' + esc(u.id) + '"' + (isSelf ? ' disabled' : '') + '>' + esc(t('Delete')) + '</button>' +
          '</div></td></tr>';
      }).join('');
    }).catch(function (e) { ui.toast(e.message); });
  }

  function findUser(id) {
    for (var i = 0; i < users.length; i++) if (users[i].id === id) return users[i];
    return null;
  }

  byId('users-body').addEventListener('click', function (e) {
    var btn = e.target.closest('button[data-act]');
    if (!btn || btn.disabled) return;
    var u = findUser(btn.getAttribute('data-id'));
    if (!u) return;
    var act = btn.getAttribute('data-act');
    if (act === 'role') {
      var role = u.role === 'admin' ? 'user' : 'admin';
      api.put('/api/admin/users/' + encodeURIComponent(u.id), { role: role })
        .then(function () { ui.toast(t('Role updated')); loadUsers(); })
        .catch(function (err) { ui.toast(err.message); });
    } else if (act === 'toggle') {
      var status = u.status === 'active' ? 'disabled' : 'active';
      api.put('/api/admin/users/' + encodeURIComponent(u.id), { status: status })
        .then(function () { ui.toast(t('Status updated')); loadUsers(); loadOverview(); })
        .catch(function (err) { ui.toast(err.message); });
    } else if (act === 'reset') {
      api.post('/api/admin/users/' + encodeURIComponent(u.id) + '/reset-password', {})
        .then(function (res) { showResetResult(u.username, res.password); })
        .catch(function (err) { ui.toast(err.message); });
    } else if (act === 'delete') {
      confirmDialog(t('Delete user') + ' “' + u.username + '”？' + t('Their sessions and tokens will be revoked.'), function () {
        api.del('/api/admin/users/' + encodeURIComponent(u.id))
          .then(function () { ui.toast(t('User deleted')); loadUsers(); loadOverview(); })
          .catch(function (err) { ui.toast(err.message); });
      });
    }
  });

  /* ---------------- 创建用户弹窗 ---------------- */
  byId('btn-create-user').addEventListener('click', function () {
    var mask = document.createElement('div');
    mask.className = 'dialog-mask';
    mask.innerHTML =
      '<div class="dialog" role="dialog" aria-modal="true">' +
      '<div class="card-head"><span class="section-title">' + esc(t('Create user')) + '</span></div>' +
      '<div class="field"><label class="label">' + esc(t('Username')) + '</label><input class="input" id="nu-name" autocomplete="off"></div>' +
      '<div class="field"><label class="label">' + esc(t('Password (min 8 chars)')) + '</label><input class="input" id="nu-pass" type="password" autocomplete="new-password"></div>' +
      '<div class="field"><label class="label">' + esc(t('Role')) + '</label><select class="input" id="nu-role"><option value="user">user</option><option value="admin">admin</option></select></div>' +
      '<p class="image-error hidden" id="nu-error" role="alert"></p>' +
      '<div class="row-actions"><button type="button" class="btn btn-ghost" id="nu-cancel">' + esc(t('Cancel')) + '</button>' +
      '<button type="button" class="btn btn-primary" id="nu-ok">' + esc(t('Create')) + '</button></div></div>';
    document.body.appendChild(mask);
    function close() { mask.remove(); }
    mask.querySelector('#nu-cancel').addEventListener('click', close);
    mask.addEventListener('click', function (e) { if (e.target === mask) close(); });
    mask.querySelector('#nu-ok').addEventListener('click', function () {
      var err = mask.querySelector('#nu-error');
      var btn = mask.querySelector('#nu-ok');
      var name = mask.querySelector('#nu-name').value.trim();
      var password = mask.querySelector('#nu-pass').value;
      err.classList.add('hidden');
      /* 先在前端拦住最常见的两类失败，避免"点了没反应/没建成功" */
      if (!/^[\w.\-]{2,32}$/.test(name)) {
        err.textContent = t('Username must be 2-32 chars of letters, digits, _ . -');
        err.classList.remove('hidden');
        return;
      }
      if (password.length < 8 || !/[A-Za-z]/.test(password) || !/\d/.test(password)) {
        err.textContent = t('Password must be at least 8 characters with letters and digits');
        err.classList.remove('hidden');
        return;
      }
      btn.disabled = true;
      api.post('/api/admin/users', {
        username: name, password: password, role: mask.querySelector('#nu-role').value
      }).then(function () {
        close(); ui.toast(t('User created')); loadUsers(); loadOverview();
      }).catch(function (e) {
        btn.disabled = false;
        err.textContent = e.message; err.classList.remove('hidden');
      });
    });
    mask.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); mask.querySelector('#nu-ok').click(); }
    });
    mask.querySelector('#nu-name').focus();
  });

  /* ---------------- 重置密码结果 / 确认弹窗 ---------------- */
  function showResetResult(username, password) {
    var mask = document.createElement('div');
    mask.className = 'dialog-mask';
    mask.innerHTML =
      '<div class="dialog" role="dialog" aria-modal="true">' +
      '<div class="card-head"><span class="section-title">' + esc(t('Password reset')) + '</span></div>' +
      '<p class="hint">' + esc(t('New password for') + ' “' + username + '” — ' + t('shown once, copy it now')) + ':</p>' +
      '<div class="pw-result">' + esc(password) + '</div>' +
      '<div class="row-actions"><button type="button" class="btn btn-primary" id="rp-ok">' + esc(t('Done')) + '</button></div></div>';
    document.body.appendChild(mask);
    mask.querySelector('#rp-ok').addEventListener('click', function () { mask.remove(); });
  }

  function confirmDialog(message, onOk) {
    var mask = document.createElement('div');
    mask.className = 'dialog-mask';
    mask.innerHTML =
      '<div class="dialog" role="dialog" aria-modal="true">' +
      '<div class="card-head"><span class="section-title">' + esc(t('Please confirm')) + '</span></div>' +
      '<p class="hint">' + esc(message) + '</p>' +
      '<div class="row-actions"><button type="button" class="btn btn-ghost" id="cf-cancel">' + esc(t('Cancel')) + '</button>' +
      '<button type="button" class="btn btn-danger" id="cf-ok">' + esc(t('Confirm')) + '</button></div></div>';
    document.body.appendChild(mask);
    function close() { mask.remove(); }
    mask.querySelector('#cf-cancel').addEventListener('click', close);
    mask.addEventListener('click', function (e) { if (e.target === mask) close(); });
    mask.querySelector('#cf-ok').addEventListener('click', function () { close(); onOk(); });
  }

  /* ---------------- 审计日志 / 安全事件 ---------------- */
  function renderAuditRows(tbody, rows, withDetail) {
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="' + (withDetail ? 6 : 5) + '"><div class="empty"><span>' + esc(t('No records')) + '</span></div></td></tr>';
      return;
    }
    tbody.innerHTML = rows.map(function (r) {
      return '<tr>' +
        '<td class="mono" style="white-space:nowrap">' + esc(ui.fmtTime(r.ts)) + '</td>' +
        '<td>' + esc(r.actor || 'system') + '</td>' +
        '<td class="mono">' + esc(r.action) + '</td>' +
        '<td class="mono">' + esc(r.target || '') + '</td>' +
        (withDetail ? '<td><span class="audit-detail" title="' + esc(r.detail || '') + '">' + esc(r.detail || '') + '</span></td>' : '') +
        '<td class="mono">' + esc(r.ip || '') + '</td></tr>';
    }).join('');
  }

  function loadAudit(prefix) {
    api.get('/api/admin/audit?limit=300' + (prefix ? '&prefix=' + encodeURIComponent(prefix) : ''))
      .then(function (rows) { renderAuditRows(byId('audit-body'), rows, true); })
      .catch(function (e) { ui.toast(e.message); });
  }

  function loadSecurity() {
    api.get('/api/admin/audit?limit=300&prefix=auth.')
      .then(function (rows) { renderAuditRows(byId('security-body'), rows, false); })
      .catch(function (e) { ui.toast(e.message); });
  }

  byId('audit-refresh').addEventListener('click', function () {
    loadAudit(byId('audit-filter').value.trim());
  });
  byId('audit-filter').addEventListener('keydown', function (e) {
    if (e.key === 'Enter') loadAudit(byId('audit-filter').value.trim());
  });

  /* ---------------- 页签切换 ---------------- */
  byId('admin-tabs').addEventListener('click', function (e) {
    var btn = e.target.closest('button[data-tab]');
    if (!btn) return;
    var tab = btn.getAttribute('data-tab');
    var tabs = byId('admin-tabs').querySelectorAll('button');
    for (var i = 0; i < tabs.length; i++) tabs[i].classList.toggle('active', tabs[i] === btn);
    byId('pane-users').hidden = tab !== 'users';
    byId('pane-audit').hidden = tab !== 'audit';
    byId('pane-security').hidden = tab !== 'security';
    byId('btn-create-user').style.visibility = tab === 'users' ? 'visible' : 'hidden';
  });
})();
