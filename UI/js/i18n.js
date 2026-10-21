/* inGrid — 界面语言（i18n）。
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
    'New': '新建',
    'Projects': '项目',
    'Reports': '报告',
    'Settings': '设置',
    /* ---- 仪表盘 ---- */
    'Dashboard': '仪表盘',
    'Operations at a glance — tasks, token usage, findings and system health': '运营总览 — 任务、Token 用量、合规发现与系统健康',
    'Token Usage': 'Token 用量',
    'Token consumption by model': '按模型拆分的 Token 消耗',
    'Demo data — token metering is not yet wired to the backend': '示例数据 — 后端尚未接入计量',
    'Real metering from LLM / vision model calls': '真实计量 · 统计 LLM 与视觉模型调用',
    'No token usage recorded yet — run a scan with an LLM configured': '暂无 Token 消耗记录 — 配置 LLM 后运行扫描即可产生数据',
    'sources': '部法规',
    'Active Tasks': '活跃任务',
    'Active tasks': '活跃任务',
    'Running pipelines': '进行中的流水线',
    'Task Overview': '任务概览',
    'Status distribution and recent scans': '状态分布与最近扫描',
    'Issues Found': '问题发现',
    'Compliance findings by severity and rule': '按严重程度与规则统计合规发现',
    'System Status': '系统状态',
    'Engine, model and knowledge base health': '引擎、模型与知识库健康度',
    "Today's tasks": '今日任务',
    'Findings (24h)': '24 小时发现',
    'Tokens (24h)': 'Token 消耗（24 小时）',
    'Demo metering': '示例计量',
    'Total': '合计',
    'Total consumption': '总计消耗',
    'running': '个进行中',
    'No active tasks — launch one from the New page': '暂无活跃任务 — 去「新建」页发起一个',
    'Absolute claims': '绝对化用语',
    'False advertising': '虚假宣传',
    'Image violation': '图片违规',
    'Missing label': '标签缺失',
    'Other': '其他',
    'Not configured': '未配置',
    'Partial': '部分可用',
    'OCR Engine': 'OCR 引擎',
    'built-in': '内置',
    'Vision Model': '视觉模型',
    'RAG Knowledge Base': 'RAG 知识库',
    'entries': '词条',
    'Agent time': 'Agent 时间',
    'Connecting to Agent…': '正在连接 Agent…',
    'Loading…': '加载中…',
    'Scan orchestration endpoint': '扫描编排端点',
    'Collapse sidebar': '折叠侧栏',
    'Expand sidebar': '展开侧栏',
    'Operations': '运营',
    'System': '系统',
    'Engine Status': '引擎状态',
    'Agent API': 'Agent 接口',
    'Storage': '存储',
    'Provider': '服务商',
    'Cross-border Ecommerce': '跨境电商',
    'Search review records': '搜索审查记录',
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
    'Changes are saved automatically.': '更改会自动保存。',
    /* ---- 状态 / 严重程度 / 风险 ---- */
    'Running': '运行中',
    'Completed': '已完成',
    'Stopped': '已停止',
    'Failed': '失败',
    'Pending': '待处理',
    'Scanning': '扫描中',
    'Critical': '严重',
    'High': '高',
    'Medium': '中',
    'Low': '低',
    'Info': '提示',
    'None': '无',
    'Exact': '精确',
    'Search': '搜索',
    /* ---- 相对时间 / 时长 ---- */
    's ago': '秒前',
    'm ago': '分钟前',
    'h ago': '小时前',
    'd ago': '天前',
    'h': '时',
    'm': '分',
    's': '秒',
    /* ---- 主题切换 ---- */
    'Toggle light / dark': '切换浅色 / 深色',
    'Toggle light / dark mode': '切换浅色 / 深色模式',
    /* ---- 报告列表 ---- */
    'Type': '类型',
    'Target / Keyword': '目标 / 关键词',
    'Status': '状态',
    'Created': '创建时间',
    'Products': '商品数',
    'Done': '完成',
    'Findings': '合规发现',
    'reports': '份报告',
    'Report deleted': '报告已删除',
    'Delete report': '删除报告',
    'No reports match your filters': '没有符合筛选条件的报告',
    /* ---- 报告详情 ---- */
    'Regulation': '法规',
    'Source': '来源',
    'Recommendation': '建议',
    'No compliance findings': '无合规风险发现',
    'Product Information': '商品信息',
    'Price': '价格',
    'URL': '链接',
    'Description': '描述',
    'Revision Suggestions': '修订建议',
    'Scan Information': '扫描信息',
    'Scan Type': '扫描类型',
    'Start Time': '开始时间',
    'End Time': '结束时间',
    'Duration': '耗时',
    'OCR Results': 'OCR 识别结果',
    'Search pages': '搜索页数',
    'Discovered': '已发现',
    'Duplicates / Invalid': '重复 / 无效',
    'Pending / Failed': '待处理 / 失败',
    'Findings by Severity': '按严重程度统计',
    'Discovered Products': '发现的商品',
    'Product': '商品',
    'Risk': '风险',
    'Select a report from the Reports page': '请从报告页选择一个报告',
    'Report not found': '未找到报告',
    /* ---- 扫描实时 ---- */
    'No products discovered yet': '尚未发现商品',
    'Progress': '进度',
    'Stop Scan': '停止扫描',
    'Resume Scan': '继续扫描',
    'View Report': '查看报告',
    'Live Scan · Exact': '实时扫描 · 精确',
    'Live Scan · Search': '实时扫描 · 搜索',
    'Stage': '阶段',
    'Started': '开始时间',
    'Exact scans analyze one URL through an 8-stage pipeline: validation → discovery → extraction → OCR → compliance → report.': '精确扫描对单个 URL 执行 8 阶段流水线：校验 → 发现 → 抽取 → OCR → 合规 → 报告。',
    'Complete': '完成',
    'Discovering…': '发现中…',
    'Products discovered': '已发现商品',
    'duplicates': '重复',
    'Analyzed': '已分析',
    'scanning': '扫描中',
    'findings': '合规发现',
    'Overall': '总体进度',
    'Scan stopped — partial results preserved': '扫描已停止 — 已保留部分结果',
    'Scan resumed': '扫描已继续',
    'No findings — content passed the rule scan': '无风险 — 内容通过规则扫描',
    'Path': '检测路径',
    'Reviewing…': '审查中…',
    'Review failed': '审查失败',
    'Enter a target URL': '请输入目标 URL',
    'Enter a search keyword': '请输入搜索关键词',
    'Paste content to review': '请粘贴待审查内容',
    /* ---- 设置 ---- */
    'Connected': '已连接',
    'Not tested': '未测试',
    'Settings saved': '设置已保存',
    'Saving…': '保存中…',
    'Testing…': '测试中…',
    'Auto-saved': '已自动保存',
    'Language Model': '语言模型',
    'LLM Provider': 'LLM 服务商',
    'Model used for compliance analysis of product listings.': '用于商品 listing 合规分析的模型。',
    'Model': '模型',
    'Base URL': '接口地址',
    'API Key': 'API 密钥',
    'Optical Character Recognition': '光学字符识别',
    'OCR Provider': 'OCR 服务商',
    'Engine used to extract text from product images.': '用于从商品图片中提取文字的引擎。',
    'Orchestration': '编排',
    'Compliance Agent': '合规 Agent',
    'Endpoint that coordinates scan pipelines.': '协调扫描流水线的端点。',
    'Endpoint': '端点',
    'Runtime': '运行时',
    'Scanner': '扫描器',
    'Concurrency, retry and request timing controls.': '并发、重试与请求时序控制。',
    'Timeout (ms)': '超时（毫秒）',
    'Retry count': '重试次数',
    'Concurrent tasks': '并发任务数',
    'Request delay (ms)': '请求延迟（毫秒）',
    'All statuses': '全部状态',
    'All types': '全部类型',
    'Quick Review': '快速审查',
    'Paste a title / bullets / description / ad copy (any language) and run the rule engine + optional LLM/RAG review instantly.': '粘贴标题 / 五点 / 描述 / 广告文案（任意语言），立即运行规则引擎 + 可选 LLM/RAG 审查。',
    'Run Review': '运行审查',
    'Product Detail': '商品详情',
    'Product inspection': '商品核查',
    /* ---- 项目页 / 新建页 ---- */
    'Scan Tasks': '扫描任务',
    'Running status': '运行状况',
    'Live status of every scan task': '每个扫描任务的实时状态',
    'Every scan you launch lands here. Open its report from the right side when it finishes.': '发起的每个扫描都会出现在这里，完成后可从右侧打开报告。',
    'Create a scan here — progress is tracked on the Projects page': '在此发起扫描 — 进度请在项目页查看',
    'Exact scans analyze a single product URL. Search scans crawl a marketplace keyword across multiple pages. Scans run in parallel — this form stays available.': '精确扫描分析单个商品 URL；搜索扫描按关键词跨页抓取平台商品。扫描并行运行，表单保持可用。',
    'View Projects': '查看项目',
    'scan(s) running — track progress on the Projects page': '个扫描进行中 — 前往项目页查看进度',
    'Scan started': '扫描已启动',
    'Failed to start scan': '启动扫描失败',
    'No scans yet — launch one from the New page': '还没有扫描任务 — 去「新建」页发起一个',
    'tasks': '个任务',
    /* ---- 扫描阶段（后端返回英文名） ---- */
    'URL validation': 'URL 校验',
    'Page discovery': '页面发现',
    'Product identification': '商品识别',
    'Product information extraction': '商品信息抽取',
    'Image extraction': '图片抽取',
    'OCR processing': 'OCR 识别',
    'AI compliance analysis': 'AI 合规分析',
    'Report generation': '报告生成',
    'Page fetch': '页面抓取',
    'Product extraction': '商品抽取',
    'Text extraction': '文本抽取',
    'OCR': 'OCR',
    'Content analysis': '内容分析',
    'Finding generation': '发现生成'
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
