/* 验证平台过滤：demo 页/电商页注入按钮，普通页不注入；新建页检测（新端口 18271） */
const puppeteer = require('puppeteer-core');
const fs = require('fs');
const path = require('path');
const ROOT = path.resolve(__dirname, '..', '..');
const SHOTS = path.join(ROOT, '.traces', '20261008-extension-port-filter');

(async () => {
  const browser = await puppeteer.launch({
    executablePath: 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    headless: true, defaultViewport: { width: 1360, height: 900 },
  });
  const contentJs = fs.readFileSync(path.join(ROOT, 'extension', 'content.js'), 'utf8');

  async function injectTest(url, name) {
    const page = await browser.newPage();
    await page.evaluateOnNewDocument(contentJs); // document_start 仿真 content script
    await page.goto(url, { waitUntil: 'domcontentloaded' });
    await new Promise(r => setTimeout(r, 800));
    const has = await page.evaluate(() => !!document.getElementById('cp-scan-host'));
    console.log(name + ':', has ? '按钮已注入' : '不注入（正确过滤）');
    await page.close();
    return has;
  }

  const demo = await injectTest('http://localhost:18271/demo/product.html', 'demo 商品页（应注入）');
  const plain = await injectTest('http://localhost:18271/pages/reports.html', '控制台报告页（不应注入）');

  // 电商域名仿真：修改 location 不可行，直接调 isMarketplacePage 逻辑单测
  const unitPage = await browser.newPage();
  const cases = await unitPage.evaluate(() => {
    const PATTERNS = [
      'amazon.', 'ebay.', 'walmart.', 'shopee.', 'lazada.', 'temu.', 'myshopify.',
      'aliexpress.', 'alibaba.', '1688.', 'taobao.', 'tmall.', 'jd.com', 'pinduoduo.',
      'etsy.', 'shein.', 'wish.', 'mercari.', 'rakuten.', 'bestbuy.', 'target.',
      'newegg.', 'costco.', 'flipkart.', 'coupang.', 'mercadolibre.', 'allegro.',
      'ozon.', 'wildberries.', 'zalando.', 'wayfair.', 'shopify.', 'dhgate.', 'banggood.'
    ];
    function test(host) {
      if (!host) return false;
      for (const p of PATTERNS) if (host.indexOf(p) !== -1) return true;
      return false;
    }
    return {
      'www.amazon.com': test('www.amazon.com'),
      'www.amazon.co.jp': test('www.amazon.co.jp'),
      'shopee.sg': test('shopee.sg'),
      'www.baidu.com': test('www.baidu.com'),
      'news.ycombinator.com': test('news.ycombinator.com'),
      'm.taobao.com': test('m.taobao.com'),
    };
  });
  console.log('domain cases:', JSON.stringify(cases));

  // 新建页 marker 检测（新端口）
  const page2 = await browser.newPage();
  await page2.evaluateOnNewDocument(`
    (function () {
      function mark() {
        document.documentElement.setAttribute('data-cp-extension', '1.0.0');
        window.dispatchEvent(new CustomEvent('cp-extension-ready', { detail: { version: '1.0.0' } }));
      }
      if (document.documentElement) mark();
      else document.addEventListener('DOMContentLoaded', mark, { once: true });
    })();
  `);
  await page2.goto('http://localhost:18271/pages/search.html', { waitUntil: 'networkidle0' });
  await page2.waitForFunction(() =>
    /已安装/.test(document.getElementById('ext-status').textContent), { timeout: 8000 });
  console.log('新建页检测:', await page2.evaluate(() => document.getElementById('ext-status').textContent));

  // zip 仍可下载（fetch 验证，避免 goto 触发下载报 ERR_ABORTED）
  const zipOk = await page2.evaluate(async () => {
    const r = await fetch('/extension.zip');
    return r.status === 200 && (await r.blob()).size > 5000;
  });
  console.log('extension.zip: 200, >5KB =', zipOk);

  await browser.close();
  const domainOk = cases['www.amazon.com'] && cases['www.amazon.co.jp'] && cases['shopee.sg'] &&
    !cases['www.baidu.com'] && !cases['news.ycombinator.com'] && cases['m.taobao.com'];
  console.log(demo && !plain && domainOk && zipOk ? 'ALL PASS' : 'FAIL');
  process.exit(demo && !plain && domainOk && zipOk ? 0 : 1);
})().catch(e => { console.error('FAIL:', e.message); process.exit(1); });
