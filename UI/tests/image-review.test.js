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
    events: {},
    classList: {
      add(name) { classes.add(name); },
      remove(name) { classes.delete(name); },
      contains(name) { return classes.has(name); },
      toggle(name, enabled) {
        if (enabled === undefined) enabled = !classes.has(name);
        if (enabled) classes.add(name); else classes.delete(name);
      }
    },
    addEventListener(name, handler) { this.events[name] = handler; },
    querySelectorAll() { return []; }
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
  const document = {
    readyState: 'complete',
    documentElement: { getAttribute: () => null },
    querySelector: () => get('content'), querySelectorAll: () => []
  };
  const window = {
    CP: { ui, store: { PLATFORMS: ['Amazon'] } },
    location: { search: '?id=T1' },
    addEventListener(name, handler) { windowEvents[name] = handler; },
    scrollTo() {}, confirm: () => true
  };
  const context = vm.createContext({
    window, document, URLSearchParams, encodeURIComponent, Promise, console,
    setInterval: () => 1, clearInterval() {}, setTimeout: () => 2, clearTimeout() {},
    fetch() { throw new Error('Unexpected network request'); }
  });
  return { get, window, context, windowEvents };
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
      'pages/search.html': ['form-review', 'form-images', 'image-dropzone', 'image-files', 'image-previews', 'image-consent', 'btn-images', 'image-result'],
      'pages/models.html': ['vision-settings', 'vision-provider', 'vision-key', 'vision-base', 'vision-model', 'test-vision', 'vision-test-result'],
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

  await test('preview, consent and removal revoke object URLs', async () => {
    const h = uploadHarness(); await h.select([jpeg()]);
    assert(h.get('image-previews').innerHTML.includes('IMG-1'));
    assert(h.get('btn-images').disabled);
    h.get('image-consent').checked = true; h.get('image-consent').events.change();
    assert(!h.get('btn-images').disabled);
    h.get('image-previews').events.click({ target: { closest: () => ({ getAttribute: () => '0' }) } });
    assert(h.revoked.includes('blob:a.jpg'));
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
    h.get('image-consent').checked = true; h.get('image-consent').events.change();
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

  await test('vision settings load/save independently and test kind vision', async () => {
    const h = harness(); let saved; const tests = [];
    h.window.CP.settingsService = {
      PROVIDERS: { llm: ['Text'], vision: ['OpenAI-compatible', 'Custom'], ocr: ['Built-in'] },
      getSettings: async () => ({
        llm: { provider: 'Text', apiKey: 'text-secret', baseUrl: 'text-url', model: 'text-model' },
        vision: { provider: 'Custom', apiKey: 'vision-secret', baseUrl: 'vision-url', model: 'vision-model' },
        ocr: { provider: 'Built-in' }, agent: {}, scanner: {}
      }),
      saveSettings: async (settings) => { saved = settings; },
      testConnection: async (kind, config) => { tests.push([kind, config]); return { ok: true, message: 'image understood', latencyMs: 5 }; }
    };
    runController(h, 'models'); await flush();
    assert.equal(h.get('vision-key').value, 'vision-secret');
    h.get('vision-model').value = 'other-vision'; h.get('save').events.click(); await flush();
    assert.equal(saved.vision.model, 'other-vision'); assert.equal(saved.llm.model, 'text-model');
    h.window.confirm = () => false; h.get('test-vision').events.click(); await flush(); assert.equal(tests.length, 0);
    h.window.confirm = () => true; h.get('test-vision').events.click(); await flush();
    assert.equal(tests[0][0], 'vision'); assert.equal(tests[0][1].apiKey, 'vision-secret');
    assert(h.get('vision-test-result').textContent.includes('成功'));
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
