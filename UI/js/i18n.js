/* Compliance Scanner — 界面语言（i18n）。
 * 字典以英文原文为 key；zh 模式替换为中文，en 模式原样显示。
 * 语言来自服务端 settings.ui.language，并缓存到 localStorage 实现秒开应用。
 */
(function () {
  'use strict';

  var LANG_KEY = 'ccs-lang';
  var lang = 'en';

  var ZH = {
    /* sidebar */
    'Scan': '扫描',
    'Reports': '报告',
    'Settings': '设置',
    'Operations': '运营',
    'System': '系统',
    'Engine Status': '引擎状态',
    'Agent API': 'Agent 接口',
    'Storage': '存储',
    'Provider': '服务商',
    'Cross-border Ecommerce': '跨境电商',
    'Compliance Scanner': '合规扫描台',
    /* topbar */
    'Launch and monitor compliance scans': '发起并监控合规扫描',
    'Browse and manage scan reports': '浏览与管理扫描报告',
    'Scan results, OCR and compliance findings': '扫描结果、OCR 与合规发现',
    'Configure LLM, OCR, compliance agent and scanner': '配置 LLM、OCR、合规 Agent 与扫描参数',
    'Report Detail': '报告详情',
    'Back to report': '返回报告',
    'HTML Report': 'HTML 报告',
    /* search page */
    'New Scan': '新建扫描',
    'Launch a compliance scan': '发起合规扫描',
    'Exact scans analyze a single product URL. Search scans crawl a marketplace keyword across multiple pages.': '精确扫描分析单个商品 URL；搜索扫描按关键词跨页抓取平台商品。',
    'Live': '实时',
    'Exact Scan': '精确扫描',
    'Search Scan': '搜索扫描',
    'Product URL': '商品链接',
    'Start Exact Scan': '开始精确扫描',
    'Start Search Scan': '开始搜索扫描',
    'Keyword': '关键词',
    'Platform': '平台',
    'Discovers products across multiple search pages, then analyzes each listing for compliance findings.': '跨多个搜索页发现商品，再逐个分析 listing 的合规风险。',
    /* reports page */
    'Search by URL, keyword, platform or ID': '按 URL、关键词、平台或 ID 搜索',
    'Results': '结果',
    /* settings page */
    'Preferences': '偏好设置',
    'Interface preferences for this console.': '控制台界面偏好。',
    'Language': '语言',
    'Save Settings': '保存设置',
    'Test Connection': '测试连接',
    'Changes are saved automatically.': '更改会自动保存。'
  };

  function t(key) {
    if (lang === 'zh' && Object.prototype.hasOwnProperty.call(ZH, key)) return ZH[key];
    return key;
  }

  function apply(root) {
    var scope = root || document;
    var nodes = scope.querySelectorAll('[data-i18n]');
    for (var i = 0; i < nodes.length; i++) {
      var key = nodes[i].getAttribute('data-i18n');
      if (key) nodes[i].textContent = t(key);
    }
    var phs = scope.querySelectorAll('[data-i18n-ph]');
    for (var j = 0; j < phs.length; j++) {
      var pk = phs[j].getAttribute('data-i18n-ph');
      if (pk) phs[j].setAttribute('placeholder', t(pk));
    }
    document.documentElement.setAttribute('lang', lang === 'zh' ? 'zh-CN' : 'en');
  }

  function setLang(next, persist) {
    lang = next === 'zh' ? 'zh' : 'en';
    try { localStorage.setItem(LANG_KEY, lang); } catch (e) {}
    apply();
  }

  function getLang() { return lang; }

  function init() {
    var cached = 'en';
    try { cached = localStorage.getItem(LANG_KEY) || 'en'; } catch (e) {}
    lang = cached === 'zh' ? 'zh' : 'en';
    apply();
    /* 与服务端设置对齐（跨页面一致） */
    if (window.CP && window.CP.api) {
      window.CP.api.get('/api/settings').then(function (s) {
        var l = s && s.ui && s.ui.language;
        if (l && l !== lang) setLang(l, false);
      }).catch(function () {});
    }
  }

  window.CP = window.CP || {};
  window.CP.i18n = { t: t, apply: apply, setLang: setLang, lang: getLang };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
