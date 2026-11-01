/* 可复现的前端测试。运行：node UI/tests/global-search.test.js
 * 顶栏全局搜索：页面快捷跳转 + 项目/报告 + 知识库 + 规则。
 * 覆盖多关键词「与」匹配、重叠区间高亮合并、admin 项动态过滤、
 * 键盘导航/快捷键、深链 href 与报告列表页的页内回退。
 * 浏览器 API 与全部网络请求均已 mock，不调用任何外部 API。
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

function classListMock() {
  const set = new Set();
  return {
    add: (name) => set.add(name),
    remove: (name) => set.delete(name),
    contains: (name) => set.has(name),
    toggle(name, enabled) {
      if (enabled === undefined) enabled = !set.has(name);
      if (enabled) set.add(name); else set.delete(name);
    }
  };
}

function baseElement(tag) {
  return {
    tag: tag || 'div', value: '', innerHTML: '', textContent: '', className: '', id: '',
    hidden: false, disabled: false, checked: false, focused: false, attrs: {}, events: {},
    classList: classListMock(),
    getAttribute(name) { return this.attrs[name] == null ? null : this.attrs[name]; },
    setAttribute(name, value) { this.attrs[name] = String(value); },
    addEventListener(name, handler) { this.events[name] = handler; },
    appendChild(node) { this.children = this.children || []; this.children.push(node); node.parentNode = this; return node; },
    contains() { return false; },
    querySelector() { return baseElement(); },
    querySelectorAll() { return []; },
    focus() { this.focused = true; },
    blur() { this.focused = false; },
    dispatchEvent(event) { const handler = this.events[event.type]; if (handler) handler(event); },
    scrollIntoView() {},
    remove() {}
  };
}

/* 结果面板：写入 innerHTML 后按 data-index 解析出条目节点，供 querySelectorAll 返回 */
function panelElement() {
  const el = baseElement('div');
  let html = '';
  Object.defineProperty(el, 'innerHTML', {
    get() { return html; },
    set(value) {
      html = String(value);
      el.items = [];
      const re = /data-index="(\d+)"/g;
      let match;
      while ((match = re.exec(html))) {
        const node = baseElement('button');
        node.attrs['data-index'] = match[1];
        el.items.push(node);
      }
    }
  });
  el.querySelectorAll = (sel) => (sel === '.gsearch-item' ? (el.items || []) : []);
  return el;
}

function harness(options = {}) {
  const input = baseElement('input');
  const host = baseElement('div');
  input.parentNode = host;
  const created = [];
  const nodes = { 'global-search': input };
  if (options.localQ) nodes.q = baseElement('input');
  const navAdmin = options.navAdmin || null;
  const documentEvents = {};

  const document = {
    documentElement: { classList: classListMock() },
    body: baseElement('body'),
    getElementById: (id) => nodes[id] || null,
    createElement: (tag) => {
      const el = tag === 'div' ? panelElement() : baseElement(tag);
      created.push(el);
      return el;
    },
    addEventListener(name, handler) { documentEvents[name] = handler; },
    querySelector(sel) {
      if (navAdmin && sel.indexOf('data-nav-key') !== -1) return navAdmin;
      return null;
    },
    querySelectorAll: () => []
  };

  const window = {
    CP: {
      store: { seedIfEmpty() {} },
      i18n: { t: (key) => key },
      reportService: { getReports: async () => options.reports || [] },
      api: { get: async (url) => (options.api && options.api[url]) || [] }
    },
    location: { search: options.search || '', href: '' }
  };

  const context = vm.createContext({
    window, document, URLSearchParams, encodeURIComponent, Promise, Event, console,
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {}
  });
  return { input, host, window, context, document, documentEvents, created };
}

function load(options) {
  const h = harness(options);
  vm.runInContext(source('js/common.js'), h.context, { filename: 'common.js' });
  h.panel = h.created.find((el) => el.id === 'global-search-panel');
  assert(h.panel, 'global search panel should be created');
  return h;
}

/* 模拟输入：写入值并触发 input 事件（同步渲染一次，远程结果随后异步补齐） */
function type(h, value) {
  h.input.value = value;
  h.input.events.input({});
}

function press(h, name, extra) {
  h.input.events.keydown(Object.assign({ key: name, preventDefault() {} }, extra));
}

const shopReports = [{
  id: 'PRD-1', type: 'exact', target: 'https://shop/item', status: 'completed', productName: 'Phone Case'
}];

async function test(name, fn) {
  await fn();
  passed++;
  console.log('PASS ' + name);
}

async function main() {
  await test('common.js parses', () => {
    new vm.Script(source('js/common.js'), { filename: 'common.js' });
  });

  await test('focus opens the panel; page jumps match and merge overlapping highlights', () => {
    const h = load();
    h.input.events.focus({});
    assert.equal(h.panel.hidden, false);
    type(h, 'report repo');
    const html = h.panel.innerHTML;
    assert(html.includes('Jump to page'));
    assert(html.includes('<mark>Report</mark>s'));
    assert(!html.includes('<mark><mark>'));
    assert(!html.includes('Dashboard'));
  });

  await test('multiple keywords are ANDed; a miss shows the empty hint', () => {
    const h = load();
    type(h, 'reports zzz');
    assert(h.panel.innerHTML.includes('No matches'));
    type(h, 'reports 报告');
    assert(h.panel.innerHTML.includes('Jump to page'));
    assert(h.panel.innerHTML.includes('Reports'));
  });

  await test('admin jump follows the sidebar visibility', () => {
    const nonAdmin = load({ navAdmin: { hidden: true } });
    type(nonAdmin, 'admin');
    assert(!nonAdmin.panel.innerHTML.includes('Admin'));

    const admin = load({ navAdmin: { hidden: false } });
    type(admin, 'admin');
    assert(admin.panel.innerHTML.includes('<mark>Admin</mark>'));
  });

  await test('remote records, KB and rules load once and render into their groups', async () => {
    const h = load({
      reports: shopReports,
      api: {
        '/api/kb': [{ id: 'KB-1', name: '法规库', scope: 'public', docCount: 3 }],
        '/api/rules': [{ id: 'R-1', name: '商标规则', priority: 10, description: 'desc' }]
      }
    });
    type(h, 'phone');
    await flush();
    const html = h.panel.innerHTML;
    assert(html.includes('Projects &amp; Reports'));
    assert(html.includes('<mark>Phone</mark> Case'));
    type(h, '法规库');
    assert(h.panel.innerHTML.includes('Knowledge bases'));
    type(h, '商标');
    assert(h.panel.innerHTML.includes('>Rules<'));
    assert(h.panel.innerHTML.includes('<mark>商标</mark>规则'));
  });

  await test('ArrowDown + Enter opens the record deep link', async () => {
    const h = load({ reports: shopReports });
    type(h, 'phone');
    await flush();
    press(h, 'ArrowDown');
    press(h, 'Enter');
    assert.equal(h.window.location.href, 'report-detail.html?id=PRD-1');
  });

  await test('KB and rule deep links carry the item id', async () => {
    const kb = load({ api: { '/api/kb': [{ id: 'KB-1', name: '法规库', scope: 'public', docCount: 3 }] } });
    type(kb, 'kb-1');
    await flush();
    press(kb, 'ArrowDown');
    press(kb, 'Enter');
    assert.equal(kb.window.location.href, 'kb.html?kb=KB-1');

    const rule = load({ api: { '/api/rules': [{ id: 'R-1', name: '商标规则', priority: 10 }] } });
    type(rule, 'r-1');
    await flush();
    press(rule, 'ArrowDown');
    press(rule, 'Enter');
    assert.equal(rule.window.location.href, 'rules.html?rule=R-1');
  });

  await test('mousedown opens a result (click would already have closed the panel)', async () => {
    const h = load({ reports: [{ id: 'PRD-9', type: 'search', keyword: 'phone', status: 'completed' }] });
    type(h, 'phone');
    await flush();
    h.panel.events.mousedown({
      preventDefault() {},
      target: { closest: (sel) => (sel === '[data-index]' ? { getAttribute: () => '0' } : null) }
    });
    assert.equal(h.window.location.href, 'report-detail.html?id=PRD-9');
  });

  await test('Enter with no highlighted result falls back to the report list', () => {
    const h = load();
    type(h, 'keyword');
    press(h, 'Enter');
    assert.equal(h.window.location.href, 'reports.html?q=keyword');
  });

  await test('report list page drives its own filter instead of navigating', () => {
    const h = load({ localQ: true });
    type(h, 'keyword');
    press(h, 'Enter');
    assert.equal(h.window.location.href, '');
    assert.equal(h.document.getElementById('q').value, 'keyword');
  });

  await test('Cmd/Ctrl+K and / focus the box; / inside a field is ignored', () => {
    const h = load();
    h.documentEvents.keydown({ key: 'k', metaKey: true, preventDefault() {}, target: {} });
    assert.equal(h.input.focused, true);
    assert.equal(h.panel.hidden, false);

    const field = load();
    field.documentEvents.keydown({ key: '/', preventDefault() {}, target: { tagName: 'INPUT' } });
    assert.equal(field.input.focused, false);
    field.documentEvents.keydown({ key: '/', preventDefault() {}, target: { tagName: 'BODY' } });
    assert.equal(field.input.focused, true);
  });

  await test('Escape closes the panel', () => {
    const h = load();
    h.input.events.focus({});
    assert.equal(h.panel.hidden, false);
    press(h, 'Escape');
    assert.equal(h.panel.hidden, true);
  });

  console.log('\n' + passed + ' global search tests passed; all requests mocked, no external API calls.');
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
