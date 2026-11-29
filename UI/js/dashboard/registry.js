/* inGrid — 仪表盘组件注册表（Improvement.md 2.1）。
 * 统一注册/配置机制：每个组件自注册 {id, title, sub, icon, size, min, max, configSchema?, mount, unmount?}，
 * 新增组件只需新文件里调用 CP.dash.register，无需改动页面与布局引擎。
 */
(function () {
  'use strict';

  var widgets = {};

  function register(def) {
    if (!def || !def.id || widgets[def.id]) return;
    def.size = def.size || { w: 6, h: 4 };
    def.min = def.min || { w: 3, h: 2 };
    def.max = def.max || { w: 12, h: 8 };
    widgets[def.id] = def;
  }

  function get(id) { return widgets[id] || null; }
  function all() { return Object.keys(widgets).map(function (k) { return widgets[k]; }); }

  /* ---- 组件共享小工具 ---- */
  function chartColor(i) {
    var v = getComputedStyle(document.documentElement).getPropertyValue('--chart-' + ((i % 5) + 1));
    return (v || '').trim() || ['#533afd', '#ea343a', '#2578ce', '#b02ed2', '#108482'][i % 5];
  }

  function fmtK(n) {
    n = Number(n) || 0;
    if (n >= 1000000) return (n / 1000000).toFixed(2) + 'M';
    if (n >= 1000) return (n / 1000).toFixed(1) + 'K';
    return String(n);
  }

  function fmtMs(ms) {
    var t = (window.CP && window.CP.i18n && window.CP.i18n.t) || function (k) { return k; };
    if (ms == null) return '—';
    if (ms < 1000) return Math.round(ms) + t('ms');
    var s = ms / 1000;
    if (s < 60) return s.toFixed(1) + t('s');
    var m = Math.floor(s / 60);
    return m + t('m') + ' ' + Math.round(s % 60) + t('s');
  }

  /* Catmull-Rom → cubic bezier 平滑折线 */
  function smoothPath(pts) {
    if (pts.length < 2) return '';
    var d = 'M' + pts[0][0].toFixed(1) + ',' + pts[0][1].toFixed(1);
    for (var i = 0; i < pts.length - 1; i++) {
      var p0 = pts[Math.max(0, i - 1)], p1 = pts[i], p2 = pts[i + 1], p3 = pts[Math.min(pts.length - 1, i + 2)];
      var c1x = p1[0] + (p2[0] - p0[0]) / 6, c1y = p1[1] + (p2[1] - p0[1]) / 6;
      var c2x = p2[0] - (p3[0] - p1[0]) / 6, c2y = p2[1] - (p3[1] - p1[1]) / 6;
      d += 'C' + c1x.toFixed(1) + ',' + c1y.toFixed(1) + ' ' + c2x.toFixed(1) + ',' + c2y.toFixed(1) + ' ' + p2[0].toFixed(1) + ',' + p2[1].toFixed(1);
    }
    return d;
  }

  function emptyState(icon, text) {
    var ui = window.CP.ui;
    return '<div class="empty"><i class="ic ic-lg" data-lucide="' + icon + '"></i><span>' + ui.esc(text) + '</span></div>';
  }

  window.CP = window.CP || {};
  window.CP.dash = {
    register: register, get: get, all: all,
    util: { chartColor: chartColor, fmtK: fmtK, fmtMs: fmtMs, smoothPath: smoothPath, emptyState: emptyState }
  };
})();
