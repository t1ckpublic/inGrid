/* 可复现的前端测试。运行：bun UI/tests/image-review.test.js
 * 浏览器 API 与全部网络请求均已 mock，不调用任何外部 API。
 * 控制器在隔离的 VM 上下文中原样运行，不捕获私有函数。
 */
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const root = path.resolve(__dirname, '..');
const source = (file) => fs.readFileSync(path.join(root, file), 'utf8');
const flush = () => new Promise((resolve) => setImmediate(resolve));
let passed = 0;

function element() {
  const classes = new Set();
  return {
    value: '', innerHTML: '', textContent: '', disabled: false, checked: false,
    events: {}, attrs: {},
    classList: {
      add(name) { classes.add(name); },
      remove(name) { classes.delete(name); },
      contains(name) { return classes.has(name); },
      toggle(name, enabled) {
        if (enabled === undefined) enabled = !classes.has(name);
        if (enabled) classes.add(name); else classes.delete(name);
      }
    },
    getAttribute(name) { return this.attrs[name] == null ? null : this.attrs[name]; },
    setAttribute(name, value) { this.attrs[name] = String(value); },
    addEventListener(name, handler) { this.events[name] = handler; },
    querySelectorAll() { return []; },
    /* 弹窗用：按选择器惰性生成子元素，测试可 mask.querySelector('#pf-name') */
    querySelector(sel) { this._q = this._q || {}; return this._q[sel] || (this._q[sel] = element()); },
    appendChild(node) { this.children = this.children || []; this.children.push(node); node.parentNode = this; return node; },
    remove() {}
  };
}

function harness() {
  const elements = {};
  const get = (id) => elements[id] || (elements[id] = element());
  const windowEvents = {};
  const ui = {
    byId: get,
    esc(value) {
      return String(value == null ? '' : value).replace(/[<>&"']/g, (c) => ({
        '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;', "'": '&#39;'
      }[c]));
    },
    statusBadge: (s) => '[' + s + ']', riskBadge: (s) => '[' + s + ']',
    sevBadge: (s) => '[' + s + ']', setActiveNav() {}, refreshIcons() {}, toast() {},
    fmtTime: () => '-', fmtDuration: () => '-'
  };
  const created = [];
  const document = {
    readyState: 'complete',
    documentElement: { getAttribute: () => null, setAttribute() {} },
    body: element(),
    createElement: (tag) => { const el = element(); el.tag = tag; created.push(el); return el; },
    querySelector: () => get('content'), querySelectorAll: () => []
  };
  const window = {
    CP: { ui, store: { PLATFORMS: ['Amazon'], uid: (p) => p + '-TEST' } },
    location: { search: '?id=T1' },
    addEventListener(name, handler) { windowEvents[name] = handler; },
    scrollTo() {}, confirm: () => true
  };
  const context = vm.createContext({
    window, document, URLSearchParams, encodeURIComponent, Promise, console,
    setInterval: () => 1, clearInterval() {}, setTimeout: () => 2, clearTimeout() {},
    fetch() { throw new Error('Unexpected network request'); }
  });
  /* 控制器可见文案统一走 i18n.t()：测试加载真实字典并固定中文，断言即校验字典条目 */
  vm.runInContext(source('js/i18n.js'), context, { filename: 'i18n.js' });
  window.CP.i18n.setLang('zh', false);
  return { get, window, context, windowEvents, doc: { created } };
}

function runController(h, name) {
  vm.runInContext(source('js/' + name + '.js'), h.context, { filename: name + '.js' });
}

async function test(name, fn) {
  await fn();
  passed++;
  console.log('PASS ' + name);
}

async function renderReport(detail) {
  const h = harness();
  h.window.CP.reportService = {
    getReportDetail: async () => detail, htmlReportUrl: () => '/mock/report'
  };
  runController(h, 'report-detail');
  await flush();
  return h.get('report-view').innerHTML;
}

function imageDetail() {
  return {
    task: {
      type: 'images', status: 'completed', target: 'Product',
      coverage: { path: 'images', complete: false, checked: ['OCR'], not_checked: ['Trademark DB'], warnings: ['API unavailable'] }
    },
    products: [{
      id: 'P', data: { imageFiles: ['a.jpg'], name: 'Product' },
      vision: [{ imageId: 'IMG-1', status: 'failed', message: 'timeout' }],
      ocr: [{ imageId: 'IMG-1', status: 'completed', text: '' }]
    }],
    findings: []
  };
}

/* 统一扫描：页面源码直送（始终）+ 页面图片审查（视觉模型 → 画面+OCR文字双重；语言模型 → OCR文字；无模型 → 仅规则） */
function unifiedDetail(mode) {
  const vision = mode === 'vision';
  const llm = mode === 'llm' || vision;
  const page = {
    id: 'PAGE1', channel: 'page', label: '页面源码审查', name: 'Apple Watch SE 3 保护壳',
    url: 'https://www.amazon.com/dp/B0X', platform: 'Amazon', status: 'completed', riskLevel: 'medium',
    data: { name: 'Apple Watch SE 3 保护壳', imageFiles: llm ? ['0.png'] : [] },
    ocr: llm ? [{ imageId: 'IMG-1', status: 'completed', text: 'Apple Watch' }] : [],
    vision: vision ? [{ imageId: 'IMG-1', status: 'completed', message: 'Model review completed' }] : [],
    textReview: llm ? [{ imageId: 'IMG-1', status: 'completed', message: 'Model review completed' }] : [],
    coverage: { path: '页面源码审查', checked: ['内置规则库'], not_checked: ['商标数据库'] }
  };
  return {
    task: {
      type: 'unified', status: 'completed', target: 'https://www.amazon.com/dp/B0X',
      platform: 'Amazon', mode: mode,
      coverage: vision
        ? { path: '统一扫描：页面源码审查 + 页面图片审查（OCR 文字 + 独立视觉）', complete: true, checked: [], not_checked: [], warnings: [] }
        : llm
          ? { path: '统一扫描：页面源码审查 + 页面图片文字审查', complete: true, checked: [], not_checked: [], warnings: [] }
          : { path: '统一扫描：页面源码审查', complete: true, checked: [], not_checked: [], warnings: [] },
      synthesis: vision
        ? { status: 'completed', summary: '总体风险可控', keyIssues: ['标题含未授权品牌词'], actions: ['删除品牌词后重新上架'], model: 'llm' }
        : { status: 'not_configured', summary: '', keyIssues: [], actions: [], model: '', message: '未配置模型' },
      duplicatesRemoved: vision ? 2 : 0
    },
    products: [page],
    findings: vision ? [
      { id: 'F1', productId: 'PAGE1', source: 'product_title', category: 'Sensitive words', match: 'Apple', severity: 'Medium', title: '敏感词命中：Apple', recommendation: '核实授权' },
      { id: 'F2', productId: 'PAGE1', source: 'vision', imageId: 'IMG-1', category: 'IP', severity: 'High', title: '画面可见品牌标识', recommendation: '人工核实', evidence: 'Logo' }
    ] : []
  };
}

function uploadHarness() {
  const h = harness();
  const revoked = [];
  let submissions = 0;
  h.window.CP.scanService = {
    getTasks: async () => [],
    createImageScan: async () => { submissions++; return { id: 'T1', type: 'images' }; },
    getStatus: async () => ({ status: 'running', progress: 30 })
  };
  h.context.URL = {
    createObjectURL: (file) => 'blob:' + file.name,
    revokeObjectURL: (url) => revoked.push(url)
  };
  h.context.Image = class {
    constructor() { this.naturalWidth = 100; this.naturalHeight = 100; }
    set src(value) { if (value) queueMicrotask(() => this.onload()); }
  };
  runController(h, 'search');
  h.select = async (files) => {
    const input = h.get('image-files'); input.files = files;
    input.events.change.call(input); await flush();
  };
  h.revoked = revoked;
  h.submissions = () => submissions;
  return h;
}

const jpeg = (name = 'a.jpg', size = 1024) => ({ name, type: 'image/jpeg', size });

async function main() {
  await test('all production JavaScript parses', () => {
    for (const dir of ['js', 'services']) {
      for (const file of fs.readdirSync(path.join(root, dir)).filter((f) => f.endsWith('.js'))) {
        new vm.Script(source(dir + '/' + file), { filename: file });
      }
    }
  });

  await test('DOM contracts and upload card below Quick Review', () => {
    const required = {
      'pages/search.html': ['form-review', 'form-images', 'image-dropzone', 'image-files', 'image-previews', 'btn-images', 'image-result'],
      'pages/models.html': ['llm-profiles', 'vision-profiles', 'ocr-profiles', 'pool-enabled', 'pool-state', 'pool-refresh', 'models-note'],
      'pages/projects.html': ['f-type', 'table'], 'pages/reports.html': ['f-type', 'table'],
      'pages/report-detail.html': ['report-view', 'product-view']
    };
    for (const [file, ids] of Object.entries(required)) {
      const text = source(file);
      for (const id of ids) assert(text.includes('id="' + id + '"') || text.includes("id='" + id + "'"), file + ' missing #' + id);
    }
    const html = source('pages/search.html');
    assert(html.indexOf('id="image-review"') > html.indexOf('id="quick-review"'));
    for (const page of ['projects', 'reports']) assert(source('pages/' + page + '.html').includes('value="images"'));
  });

  await test('multipart files/fields, browser boundary and API errors', async () => {
    const requests = [];
    class MockFormData {
      constructor() { this.entries = []; }
      append(...args) { this.entries.push(args); }
    }
    const c = vm.createContext({
      window: { location: { origin: 'http://mock' }, CP: {} }, FormData: MockFormData,
      fetch: async (url, options) => {
        requests.push({ url, options });
        return { status: 200, ok: true, json: async () => ({ id: 'I', type: 'images' }) };
      }
    });
    vm.runInContext(source('services/db.js'), c);
    vm.runInContext(source('services/scanService.js'), c);
    await c.window.CP.scanService.createImageScan([jpeg()], { productName: 'Product', brand: 'Brand', description: 'Desc', platform: 'Amazon' });
    // 首个请求是会话探测（/api/auth/me），业务请求随后发出
    const upload = requests.find((entry) => entry.url === '/api/scans/images');
    assert(upload, 'expected an upload request to /api/scans/images');
    assert.equal(upload.options.headers['Content-Type'], undefined);
    assert.deepEqual(upload.options.body.entries.map((entry) => entry[0]), ['files', 'productName', 'brand', 'description', 'platform']);
    c.fetch = async () => ({ status: 404, ok: false, json: async () => ({ detail: 'missing' }) });
    assert.equal(await c.window.CP.api.get('/missing'), null);
    await assert.rejects(c.window.CP.api.post('/missing'), /missing/);
  });

  await test('failed or missing image coverage cannot appear as PASS', async () => {
    const detail = imageDetail();
    let html = await renderReport(detail);
    for (const text of ['审查不完整', 'API unavailable', 'timeout', 'IMG-1', '不能据此判定通过', 'Trademark DB']) assert(html.includes(text), text);
    assert(!html.includes('PASS'));
    detail.task.coverage.complete = true;
    detail.products[0].vision = [];
    html = await renderReport(detail);
    assert(html.includes('审查不完整'));
    assert(!html.includes('PASS'));
  });

  await test('vision risks render without OCR text and reference source image', async () => {
    const detail = imageDetail();
    detail.task.coverage.complete = true;
    detail.products[0].vision[0].status = 'completed';
    detail.findings = [{ source: 'vision', imageId: 'IMG-1', severity: 'High', title: 'Logo concern', recommendation: 'Verify license', evidence: 'Logo', category: 'IP' }];
    const html = await renderReport(detail);
    for (const text of ['配置的审查流程已完成', 'Logo concern', 'Verify license', '来源图片', 'IMG-1', '未识别到可读文字']) assert(html.includes(text), text);
    assert(!html.includes('PASS'));
  });

  await test('unified vision report puts AI synthesis on top with page image evidence', async () => {
    const html = await renderReport(unifiedDetail('vision'));
    for (const text of ['AI 综合总结', '总体风险结论', '总体风险可控', '标题含未授权品牌词', '删除品牌词后重新上架', '总结模型：llm', '跨来源去重', '移除重复条目 2 条',
      '统一扫描覆盖声明', '统一扫描：页面源码审查 + 页面图片审查（OCR 文字 + 独立视觉）', '页面源码审查', '页面图片与逐图审查',
      'IMG-1', '画面审查：已完成', 'OCR：已完成', 'Apple Watch', '敏感词命中：Apple', '画面可见品牌标识']) {
      assert(html.includes(text), text);
    }
    assert(!html.includes('截图'));
    // 综合总结必须排在最前，页面源码审查随后
    assert(html.indexOf('AI 综合总结') < html.indexOf('页面源码审查'));
  });

  await test('unified without models is text matching only: no image review, no AI summary', async () => {
    const html = await renderReport(unifiedDetail('rules'));
    assert(html.includes('统一扫描：页面源码审查'));
    assert(html.includes('未配置语言模型或视觉模型'));
    assert(html.includes('页面源码审查'));
    assert(html.includes('未从页面提取到商品图片'));
    assert(!html.includes('截图'));
    assert(!html.includes('跨来源去重'));
  });

  await test('unified incomplete coverage cannot appear as PASS', async () => {
    const detail = unifiedDetail('vision');
    detail.task.coverage.complete = false;
    const html = await renderReport(detail);
    assert(html.includes('审查不完整'));
    assert(!html.includes('PASS'));
  });

  for (const [controller, key, method] of [['reports', 'reportService', 'getReports'], ['projects', 'scanService', 'getTasks']]) {
    await test(controller + ' unified rows show 统一扫描 badge and incomplete warning', async () => {
      const h = harness();
      h.window.CP[key] = { [method]: async () => [
        { id: 'U', type: 'unified', target: 'https://shop/item', productName: '合作款手机壳', status: 'completed', coverage: { complete: false } }
      ] };
      runController(h, controller); await flush();
      assert(h.get('table').innerHTML.includes('统一扫描'));
      assert(h.get('table').innerHTML.includes('审查不完整'));
    });
  }

  await test('preview enables submit and removal revokes object URLs', async () => {
    const h = uploadHarness(); await h.select([jpeg()]);
    assert(h.get('image-previews').innerHTML.includes('IMG-1'));
    // 有图即可提交（按钮由图片数量驱动）
    assert(!h.get('btn-images').disabled);
    h.get('image-previews').events.click({ target: { closest: () => ({ getAttribute: () => '0' }) } });
    assert(h.revoked.includes('blob:a.jpg'));
    // 移除后无图，按钮重新禁用
    assert(h.get('btn-images').disabled);
  });

  await test('file type, count, per-file and total size validation', async () => {
    for (const [files, message] of [
      [[{ name: 'bad.svg', type: 'image/svg+xml', size: 20 }], '仅支持'],
      [Array.from({ length: 9 }, (_, i) => jpeg(i + '.jpg')), '最多上传 8'],
      [[jpeg('huge.jpg', 8 * 1048576 + 1)], '每张最多 8 MiB'],
      [Array.from({ length: 5 }, (_, i) => jpeg(i + '.jpg', 8 * 1048576)), '合计不能超过 32 MiB']
    ]) {
      const h = uploadHarness(); await h.select(files);
      assert(h.get('image-error').textContent.includes(message), message);
      assert.equal(h.get('image-previews').innerHTML, '');
      assert.equal(h.submissions(), 0);
    }
  });

  await test('image pixel limit and failed decode cleanup', async () => {
    const h = uploadHarness();
    h.context.Image = class {
      constructor() { this.naturalWidth = 5000; this.naturalHeight = 5000; }
      set src(value) { if (value) queueMicrotask(() => this.onload()); }
    };
    await h.select([jpeg('large.jpg')]);
    assert(h.get('image-error').textContent.includes('20MP'));
    assert(h.revoked.includes('blob:large.jpg'));
    h.context.Image = class { set src(value) { if (value) queueMicrotask(() => this.onerror()); } };
    await h.select([jpeg('broken.jpg')]);
    assert(h.get('image-error').textContent.includes('无法解码'));
    assert(h.revoked.includes('blob:broken.jpg'));
  });

  await test('duplicate submit lock, status report link and success URL cleanup', async () => {
    const h = uploadHarness(); await h.select([jpeg()]);
    h.get('form-images').events.submit({ preventDefault() {} });
    h.get('form-images').events.submit({ preventDefault() {} });
    await flush();
    assert.equal(h.submissions(), 1);
    assert(h.get('image-fields').disabled);
    assert(h.get('image-result').innerHTML.includes('report-detail.html?id=T1'));
    assert(h.revoked.includes('blob:a.jpg'));
  });

  await test('page leave releases remaining preview URLs', async () => {
    const h = uploadHarness(); await h.select([jpeg()]);
    h.windowEvents.pagehide();
    assert(h.revoked.includes('blob:a.jpg'));
  });

  await test('model profiles: card list, add via dialog, activate, pool toggle and test', async () => {
    const h = harness(); const saves = []; const tests = [];
    const profile = { id: 'P1', name: 'Primary', provider: 'OpenAI', apiKey: '****cret', baseUrl: 'u1', model: 'm1', timeout: 120, retries: 2, priority: 0, enabled: true };
    h.window.CP.settingsService = {
      PROVIDERS: { llm: ['OpenAI', 'Custom'], vision: ['OpenAI-compatible', 'Custom'], ocr: ['Built-in RapidOCR', 'OpenAI-compatible'] },
      getSettings: async () => ({
        llm: { profileId: 'P1', provider: 'OpenAI', apiKey: '****cret', baseUrl: 'u1', model: 'm1' },
        vision: { provider: 'OpenAI-compatible', apiKey: '', baseUrl: '', model: '' },
        ocr: { provider: 'Built-in RapidOCR', apiKey: '', baseUrl: '', model: 'ch_PP-OCRv4' },
        llmProfiles: { llm: [Object.assign({}, profile)], vision: [], ocr: [] },
        activeProfile: { llm: 'P1', vision: '', ocr: '' },
        modelPool: { enabled: false }, agent: {}, scanner: {}
      }),
      saveSettings: async (settings) => { saves.push(settings); return settings; },
      poolStatus: async () => ({ enabled: false, llm: [], vision: [], ocr: [] }),
      poolReset: async () => ({ ok: true }),
      listModels: async () => ({ ok: true, models: ['m1', 'm2'] }),
      testConnection: async (kind, config) => { tests.push([kind, config]); return { ok: true, message: 'image understood', latencyMs: 5 }; }
    };
    runController(h, 'models'); await flush();
    assert(h.get('llm-profiles').innerHTML.includes('Primary'));
    assert(h.get('llm-profiles').innerHTML.includes('激活'));

    // 添加配置：委托点击 [data-add] → 弹窗 → 保存
    h.get('content').events.click({ target: { closest: (sel) => (sel === '[data-add]' ? { getAttribute: () => 'llm' } : null) } });
    const mask = h.doc.created[h.doc.created.length - 1];

    // 模型下拉：获取列表后自动展开，点选写回输入框（此前用原生 datalist，弹窗里点不开）
    const menu = mask.querySelector('#pf-model-menu');
    mask.querySelector('#pf-fetch').events.click();
    await flush();
    assert(!menu.classList.contains('hidden'));
    assert(menu.innerHTML.includes('m1') && menu.innerHTML.includes('m2'));
    menu.events.click({ target: { closest: (sel) => (sel === '[data-model]' ? { getAttribute: () => 'm2' } : null) } });
    assert.equal(mask.querySelector('#pf-model').value, 'm2');
    assert(menu.classList.contains('hidden'));

    mask.querySelector('#pf-name').value = 'Backup';
    mask.querySelector('#pf-model').value = 'm2';
    mask.querySelector('#pf-base').value = 'u2';
    mask.querySelector('#pf-key').value = 'sk-new';
    mask.querySelector('#pf-save').events.click();
    await flush();
    let saved = saves[saves.length - 1];
    assert.equal(saved.llmProfiles.llm.length, 2);
    assert.equal(saved.llmProfiles.llm[1].model, 'm2');
    assert.equal(saved.llmProfiles.llm[1].apiKey, 'sk-new');
    // 未修改的配置回传脱敏串，服务端据此保留原密钥
    assert.equal(saved.llmProfiles.llm[0].apiKey, '****cret');
    assert.equal(saved.activeProfile.llm, 'P1');

    // 设为激活
    h.get('content').events.click({ target: { closest: (sel) => (sel === '.profile-card' ? { getAttribute: () => 'llm' } : (sel === '[data-activate]' ? { getAttribute: () => 'PRF-TEST' } : null)) } });
    await flush();
    assert.equal(saves[saves.length - 1].activeProfile.llm, 'PRF-TEST');

    // 模型池开关
    h.get('pool-enabled').checked = true;
    h.get('content').events.change({ target: { id: 'pool-enabled', checked: true, closest: () => null } });
    await flush();
    assert.equal(saves[saves.length - 1].modelPool.enabled, true);

    // 从卡片测试连接：带上 profileId，密钥保持脱敏串由后端回退
    h.get('content').events.click({ target: { closest: (sel) => (sel === '.profile-card' ? { getAttribute: () => 'llm' } : (sel === '[data-test]' ? { getAttribute: () => 'P1' } : null)) } });
    await flush();
    assert.equal(tests[0][0], 'llm');
    assert.equal(tests[0][1].profileId, 'P1');
    assert.equal(tests[0][1].apiKey, '****cret');
  });

  await test('old settings without vision load with independent blank defaults', async () => {
    const c = vm.createContext({
      window: { location: { origin: 'http://mock' }, CP: {} },
      fetch: async () => ({ status: 200, ok: true, json: async () => ({ llm: { apiKey: 'text-only' } }) })
    });
    vm.runInContext(source('services/db.js'), c);
    vm.runInContext(source('services/settingsService.js'), c);
    const settings = await c.window.CP.settingsService.getSettings();
    assert.equal(settings.vision.apiKey, ''); assert.equal(settings.vision.model, '');
    assert.equal(settings.llm.apiKey, 'text-only');
  });

  for (const [controller, key, method] of [['reports', 'reportService', 'getReports'], ['projects', 'scanService', 'getTasks']]) {
    await test(controller + ' image names, warnings and type filter preserve existing types', async () => {
      const h = harness();
      h.window.CP[key] = { [method]: async () => [
        { id: 'I', type: 'images', productName: 'Image Product', status: 'completed', coverage: { complete: false } },
        { id: 'E', type: 'exact', target: 'https://exact', status: 'completed' },
        { id: 'S', type: 'search', keyword: 'keyword', status: 'completed' }
      ] };
      runController(h, controller); await flush();
      assert(h.get('table').innerHTML.includes('商品图片')); assert(h.get('table').innerHTML.includes('https://exact'));
      const filter = h.get('f-type'); filter.value = 'images'; filter.events.change.call(filter);
      assert(h.get('table').innerHTML.includes('Image Product')); assert(h.get('table').innerHTML.includes('审查不完整'));
      assert(!h.get('table').innerHTML.includes('https://exact')); assert(!h.get('table').innerHTML.includes('keyword'));
    });
  }
  console.log('\n' + passed + ' frontend tests passed; all requests mocked, no external API calls.');
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
