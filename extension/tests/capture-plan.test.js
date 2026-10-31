/* capture-plan.js 的单元测试（纯函数，无浏览器依赖）。
 * 运行：node extension/tests/capture-plan.test.js
 * 覆盖 planCapture 的取景不变量、宽度/高度预算夹取与切片数上限。
 */
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const planPath = path.resolve(__dirname, '..', 'capture-plan.js');
const ctx = vm.createContext({});
vm.runInContext(fs.readFileSync(planPath, 'utf8'), ctx, { filename: 'capture-plan.js' });
const { planCapture, sliceSegments, CAPTURE_LIMITS } = ctx;
let passed = 0;

function test(name, fn) {
  fn();
  passed++;
  console.log('PASS ' + name);
}

/* plan 由独立 vm 上下文创建，其对象原型与测试上下文不同，
 * 故 deepStrictEqual 不可用，改为逐字段比较。 */
function sameBand(band, expected) {
  assert.equal(band.start, expected.start, 'start');
  assert.equal(band.scrollY, expected.scrollY, 'scrollY');
  assert.equal(band.cropTop, expected.cropTop, 'cropTop');
  assert.equal(band.height, expected.height, 'height');
}

/* 每条 band 的硬不变量：目标区间落在该次截图的可见范围内 */
function assertBandsValid(plan, input) {
  // 与 planCapture 同一口径：cutoff 收窄后 pageH 也要跟着收窄
  let pageH = Math.max(input.viewportHeight, input.totalHeight);
  const cutoff = Math.round(Number(input.cutoff) || 0);
  if (cutoff > 0) pageH = Math.max(input.viewportHeight, Math.min(pageH, cutoff));
  const covered = plan.bands.length
    ? plan.bands[plan.bands.length - 1].start + plan.bands[plan.bands.length - 1].height : 0;
  assert.equal(covered, Math.min(pageH, plan.bands.length * input.viewportHeight), 'bands 无缝覆盖');
  for (const b of plan.bands) {
    assert.equal(b.start, b.scrollY + b.cropTop, 'start == scrollY + cropTop');
    assert.ok(b.scrollY + b.height <= pageH, 'band 末点不越过页底');
    assert.ok(b.start >= b.scrollY, 'start >= scrollY');
    assert.ok(b.cropTop >= 0 && b.cropTop < input.viewportHeight, 'cropTop 落在视口内');
    assert.ok(b.height > 0 && b.height <= input.viewportHeight, 'height 落在视口内');
    assert.ok(b.start + b.height - b.scrollY <= input.viewportHeight, '目标区间在该次截图可见范围内');
  }
}

test('短页：单屏取景，不截断', () => {
  const input = { viewportWidth: 1200, viewportHeight: 800, totalHeight: 600, dpr: 1 };
  const plan = planCapture(input);
  assert.equal(plan.bands.length, 1);
  sameBand(plan.bands[0], { start: 0, scrollY: 0, cropTop: 0, height: 800 });
  assert.equal(plan.outWidth, 1200);
  assert.equal(plan.outHeight, 800);
  assert.equal(plan.slices, 1);
  assert.equal(plan.truncated, false);
  assertBandsValid(plan, input);
});

test('整页多屏：铺满整页且末屏裁掉滚到底的重复段', () => {
  const input = { viewportWidth: 1200, viewportHeight: 800, totalHeight: 2000, dpr: 1 };
  const plan = planCapture(input);
  assert.equal(plan.bands.length, 3);
  sameBand(plan.bands[2], { start: 1600, scrollY: 1200, cropTop: 400, height: 400 });
  assert.equal(plan.outHeight, 2000);
  assert.equal(plan.slices, 1);
  assert.equal(plan.truncated, false);
  assertBandsValid(plan, input);
});

test('超长页：按高度预算截断并标记 truncated', () => {
  const input = { viewportWidth: 1200, viewportHeight: 800, totalHeight: 200000, dpr: 1 };
  const plan = planCapture(input);
  assert.ok(plan.outHeight <= CAPTURE_LIMITS.maxOutHeight);
  assert.equal(plan.truncated, true);
  assert.ok(plan.bands.length * 800 >= plan.outHeight, 'bands 覆盖规划高度');
  assertBandsValid(plan, input);
});

/* —— 覆盖「截图不够长」：商品长页普遍 1~4 万 CSS 像素，旧上限（10000 输出像素）
 *    在约 1.2 万 CSS 像素处就截断，导致详情页后半段整个丢失。 —— */

test('高度上限与后端 MAX_FILES 一致：maxOutHeight == maxSlices × sliceHeight', () => {
  assert.equal(CAPTURE_LIMITS.maxOutHeight, CAPTURE_LIMITS.maxSlices * CAPTURE_LIMITS.sliceHeight);
});

test('两万像素的长页不再被截断（旧上限下会被砍掉近一半）', () => {
  const input = { viewportWidth: 1200, viewportHeight: 800, totalHeight: 20000, dpr: 1 };
  const plan = planCapture(input);
  assert.equal(plan.truncated, false);
  assert.equal(plan.outHeight, 20000);
  assert.equal(plan.outWidth, 1200, '未触到像素预算，宽度不缩');
  assert.equal(plan.slices, 5);
  assert.ok(plan.slices <= CAPTURE_LIMITS.maxSlices);
  assertBandsValid(plan, input);
});

test('超长页整体缩宽以守住总像素预算，且宽度不低于 minOutWidth', () => {
  const input = { viewportWidth: 1200, viewportHeight: 800, totalHeight: 200000, dpr: 1 };
  const plan = planCapture(input);
  assert.ok(plan.outWidth < 1200, '缩小了宽度：' + plan.outWidth);
  assert.ok(plan.outWidth >= CAPTURE_LIMITS.minOutWidth, '不低于 minOutWidth');
  assert.ok(plan.outWidth * plan.outHeight <= CAPTURE_LIMITS.maxOutPixels,
    '总像素 ' + plan.outWidth * plan.outHeight + ' 未越预算');
  assert.ok(plan.slices <= CAPTURE_LIMITS.maxSlices);
  assertBandsValid(plan, input);
});

test('任意页高下总像素都不越预算、切片数都不越后端上限', () => {
  for (const totalHeight of [800, 5000, 20000, 30000, 60000, 120000, 400000]) {
    const plan = planCapture({ viewportWidth: 1920, viewportHeight: 950, totalHeight, dpr: 2 });
    assert.ok(plan.outWidth * plan.outHeight <= CAPTURE_LIMITS.maxOutPixels,
      'pageH=' + totalHeight + ' 像素越界 ' + plan.outWidth * plan.outHeight);
    assert.ok(plan.slices <= CAPTURE_LIMITS.maxSlices, 'pageH=' + totalHeight + ' 切片数越界');
    assert.ok(plan.outHeight <= CAPTURE_LIMITS.maxOutHeight);
  }
});

test('视口本身很窄时不放大（只缩不放）', () => {
  const plan = planCapture({ viewportWidth: 400, viewportHeight: 800, totalHeight: 400000, dpr: 1 });
  assert.equal(plan.outWidth, 400);
});

/* —— cutoff：用户点「终止」时传入的截取边界（CSS 像素），用于排除底部无限滚动
 *    加载出来的推荐商品。—— */

test('cutoff 生效：只截到边界，并把超出部分如实标成截断', () => {
  const input = { viewportWidth: 1200, viewportHeight: 800, totalHeight: 60000, cutoff: 9000, dpr: 1 };
  const plan = planCapture(input);
  assert.equal(plan.pageHeight, 9000, '按 cutoff 收窄');
  assert.equal(plan.outHeight, 9000);
  assert.equal(plan.truncated, true, '没截全就要如实告知');
  assert.equal(plan.userCut, true, '标记为用户主动截断');
  assertBandsValid(plan, input);
});

test('cutoff 小于一屏时兜到一屏，不至于截不到当前可见内容', () => {
  const plan = planCapture({ viewportWidth: 1200, viewportHeight: 800, totalHeight: 60000, cutoff: 120, dpr: 1 });
  assert.equal(plan.pageHeight, 800);
  assert.equal(plan.outHeight, 800);
  assert.equal(plan.bands.length, 1);
});

test('cutoff 大于整页高度时不产生额外截断（等价于没终止）', () => {
  const plan = planCapture({ viewportWidth: 1200, viewportHeight: 800, totalHeight: 3000, cutoff: 999999, dpr: 1 });
  assert.equal(plan.pageHeight, 3000);
  assert.equal(plan.truncated, false);
  assert.equal(plan.userCut, true);
});

test('无 cutoff（或 0/非法）时行为与从前完全一致', () => {
  const base = planCapture({ viewportWidth: 1200, viewportHeight: 800, totalHeight: 20000, dpr: 1 });
  for (const cutoff of [undefined, 0, null, 'x', -5]) {
    const plan = planCapture({ viewportWidth: 1200, viewportHeight: 800, totalHeight: 20000, cutoff, dpr: 1 });
    assert.equal(plan.pageHeight, base.pageHeight, 'cutoff=' + cutoff);
    assert.equal(plan.outHeight, base.outHeight, 'cutoff=' + cutoff);
    assert.equal(plan.truncated, false, 'cutoff=' + cutoff);
    assert.equal(plan.userCut, false, 'cutoff=' + cutoff);
  }
});

test('cutoff 后仍守得住像素预算与切片数上限', () => {
  const plan = planCapture({ viewportWidth: 1920, viewportHeight: 950, totalHeight: 400000, cutoff: 50000, dpr: 2 });
  assert.equal(plan.pageHeight, 50000);
  assert.ok(plan.outWidth * plan.outHeight <= CAPTURE_LIMITS.maxOutPixels);
  assert.ok(plan.slices <= CAPTURE_LIMITS.maxSlices);
  assert.ok(plan.outWidth >= CAPTURE_LIMITS.minOutWidth);
});

test('sliceSegments：无缝铺满该 band、不越切片边界、片号递增', () => {
  const plan = planCapture({ viewportWidth: 1200, viewportHeight: 800, totalHeight: 40000, dpr: 1 });
  let lastIndex = -1;
  const seen = new Set();
  for (const band of plan.bands) {
    const segs = sliceSegments(plan, band);
    // 与 sliceSegments 同一套「累计边界」口径
    const dstH = Math.round((band.start + band.height) * plan.ratio) - Math.round(band.start * plan.ratio);
    const total = segs.reduce((sum, s) => sum + s.height, 0);
    assert.equal(total, dstH, 'segments 无缝铺满 band');
    for (const s of segs) {
      assert.ok(s.index >= lastIndex, '片号单调不减');
      assert.ok(s.localY >= 0 && s.localY + s.height <= CAPTURE_LIMITS.sliceHeight, '不越切片边界');
      assert.ok(s.offset >= 0 && s.offset + s.height <= dstH, 'offset 落在 band 内');
      seen.add(s.index);
    }
    lastIndex = segs[segs.length - 1].index;
  }
  // 每条 band 都被切到片里，且片号连续覆盖 0..slices-1
  assert.equal(seen.size, plan.slices, '每条切片都被覆盖到');
});

/* background.js 不再拼整页长图，而是逐段画进切片；这里用纯算术复算「所有段拼起来
 * 是否无缝铺满 [0, outHeight)」——有空洞就是白条，有重叠就是重复内容。 */
test('sliceSegments 拼起来无缝覆盖整页输出（无空洞、无重叠）', () => {
  // ratio 取非整数（1239/1440），专门踩边界取整
  const plan = planCapture({ viewportWidth: 1440, viewportHeight: 900, totalHeight: 30000, dpr: 1 });
  assert.ok(plan.ratio > 0 && plan.ratio !== 1);

  const spans = [];
  for (const band of plan.bands) {
    const bandOutY = Math.round(band.start * plan.ratio);
    for (const s of sliceSegments(plan, band)) {
      const globalY = s.index * CAPTURE_LIMITS.sliceHeight + s.localY;
      assert.equal(globalY, bandOutY + s.offset, '段的全局起点 == band 起点 + 段内偏移');
      spans.push([globalY, globalY + s.height]);
    }
  }
  spans.sort((a, b) => a[0] - b[0]);
  assert.equal(spans[0][0], 0, '从 0 开始');
  for (let i = 1; i < spans.length; i++) {
    assert.equal(spans[i][0], spans[i - 1][1], '第 ' + i + ' 段与上一段无缝相接（无空洞/无重叠）');
  }
  // 取整误差最多 1px，允许末端差 1
  assert.ok(Math.abs(spans[spans.length - 1][1] - plan.outHeight) <= 1,
    '末端落在 outHeight 上');
});

test('宽度夹取：超宽视口缩到 maxOutWidth，ratio 相应变小', () => {
  const input = { viewportWidth: 2000, viewportHeight: 800, totalHeight: 800, dpr: 2 };
  const plan = planCapture(input);
  assert.equal(plan.outWidth, CAPTURE_LIMITS.maxOutWidth);
  assert.equal(plan.ratio, CAPTURE_LIMITS.maxOutWidth / 2000);
  assertBandsValid(plan, input);
});

test('高 dpr 长页：切片数不超过后端单任务上限 8', () => {
  const input = { viewportWidth: 1000, viewportHeight: 800, totalHeight: 100000, dpr: 2 };
  const plan = planCapture(input);
  assert.ok(plan.outHeight <= CAPTURE_LIMITS.maxOutHeight);
  assert.ok(plan.slices <= 8, 'slices=' + plan.slices);
  assert.equal(plan.slices, Math.ceil(plan.outHeight / CAPTURE_LIMITS.sliceHeight));
  assertBandsValid(plan, input);
});

test('dpr 缺失/非法时按 1 处理', () => {
  const plan = planCapture({ viewportWidth: 1000, viewportHeight: 700, totalHeight: 700 });
  assert.equal(plan.outWidth, 1000);
  assert.equal(plan.ratio, 1);
  const plan2 = planCapture({ viewportWidth: 1000, viewportHeight: 700, totalHeight: 700, dpr: 'x' });
  assert.equal(plan2.ratio, 1);
});

test('零/负尺寸被夹到最小 1，不产生空 band', () => {
  const plan = planCapture({ viewportWidth: 0, viewportHeight: 0, totalHeight: 0, dpr: 0 });
  assert.ok(plan.outWidth >= 1);
  assert.ok(plan.outHeight >= 1);
  assert.ok(plan.bands.length >= 1);
  assert.equal(plan.slices, Math.ceil(plan.outHeight / CAPTURE_LIMITS.sliceHeight));
});

test('取景间隔不低于 captureVisibleTab 的 500ms 限流', () => {
  assert.ok(CAPTURE_LIMITS.shotIntervalMs >= 500);
});

console.log('\n' + passed + ' passed');
