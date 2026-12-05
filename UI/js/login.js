/* inGrid — 登录页（独立页面，不走 CP.api 的会话重定向）。 */
(function () {
  'use strict';

  // 主题沿用全局偏好
  try {
    var saved = localStorage.getItem('ccs-theme');
    if (saved === 'dark' || (!saved && window.matchMedia('(prefers-color-scheme: dark)').matches)) {
      document.documentElement.classList.remove('light');
      document.documentElement.classList.add('dark');
    }
  } catch (e) {}

  var form = document.getElementById('login-form');
  var error = document.getElementById('login-error');
  var submit = document.getElementById('login-submit');

  function t(k) {
    var i18n = window.CP && window.CP.i18n;
    return (i18n && i18n.t) ? i18n.t(k) : k;
  }

  function nextUrl() {
    try {
      var next = new URLSearchParams(window.location.search).get('next');
      // 只允许站内相对页面，防开放式重定向
      if (next && /^[\w\-]+\.html(\?[\w\-=&%]*)?$/.test(next)) return next;
    } catch (e) {}
    return 'dashboard.html';
  }

  // 已登录则直接进入
  fetch('/api/auth/me', { headers: { 'Accept': 'application/json' } }).then(function (res) {
    if (res.ok) window.location.replace(nextUrl());
  }).catch(function () {});

  var totpField = document.getElementById('totp-field');
  var totpInput = document.getElementById('totp');
  var needTotp = false;

  form.addEventListener('submit', function (event) {
    event.preventDefault();
    error.classList.add('hidden');
    submit.disabled = true;
    var body = {
      username: document.getElementById('username').value.trim(),
      password: document.getElementById('password').value
    };
    if (needTotp) body.totp = totpInput.value.trim();
    fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
      body: JSON.stringify(body)
    }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (!res.ok) {
          error.textContent = typeof data.detail === 'string' ? data.detail : t('Sign-in failed, please try again');
          error.classList.remove('hidden');
          submit.disabled = false;
          return;
        }
        if (data.requireTotp) {
          needTotp = true;
          totpField.classList.remove('hidden');
          error.textContent = t('Two-factor code required');
          error.classList.remove('hidden');
          submit.disabled = false;
          totpInput.focus();
          return;
        }
        window.location.replace(nextUrl());
      });
    }).catch(function () {
      error.textContent = t('Network error, please try again later');
      error.classList.remove('hidden');
      submit.disabled = false;
    });
  });
})();
