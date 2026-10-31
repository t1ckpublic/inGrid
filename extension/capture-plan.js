/* inGrid 扩展 — 滚动截图的取景与切片预算。
 * 纯函数：不依赖 DOM、chrome.* 或任何全局状态，便于单独验证。
 * 被 background.js 通过 importScripts 载入（MV3 classic service worker）。
 *
 * 预算来源（不可随意放大）：
 *   - 后端 POST /api/scans/images：单图 ≤20MP、单图 ≤8MiB、合计 ≤32MiB、最多 8 张；
 *   - chrome.tabs.captureVisibleTab 每秒最多调用 2 次（Chrome 硬限制），故 shotIntervalMs ≥ 500。
 * 输出宽度上限 1600px：小字号截图缩到这个宽度仍能被 OCR 读出。
 *
 * 高度为什么能到 32000：后端把每张切片解码后**重新编码为 PNG** 落盘，
 * 32MiB 的合计上限卡的是归一化后的体积，而 PNG 体积 ≈ 常量 × 像素数
 * （实测真实网页截图约 0.3~0.55 B/像素）。所以真正该守的是**总像素**：
 * maxOutPixels 32MP 对应 PNG 约 10~18MB，留有余量。除像素外还有一个上限是
 * **文件数**（后端 MAX_FILES = 8），故 maxOutHeight = maxSlices × sliceHeight，
 * 两者必须同步调整。
 */
var CAPTURE_LIMITS = {
  maxOutWidth: 1600,      // 输出图片宽度上限（像素）
  minOutWidth: 960,       // 输出宽度下限：再窄小字就读不出，宁可截断也不再缩
  maxOutPixels: 32000000, // 整页长图总像素上限（后端归一化体积的真正约束）
  maxSlices: 8,           // 后端 POST /api/scans/images 的 MAX_FILES
  sliceHeight: 4000,      // 单张切片高度：1600×4000 = 6.4MP，远低于后端 20MP 上限
  maxOutHeight: 32000,    // = maxSlices × sliceHeight，整页长图高度上限，超出即截断
  shotIntervalMs: 600     // 逐屏间隔：≥ captureVisibleTab 的 500ms 限流
};

/* 规划滚动取景：把整页纵向切成若干「一屏」band，并给出输出尺度与切片数。
 *
 * input: { viewportWidth, viewportHeight, totalHeight, cutoff, dpr } —— 均为 CSS 像素
 *   cutoff  >0 时表示用户中途点了「终止」：页面只按到该高度截取，用于排除
 *           底部无限滚动加载出来的推荐商品（见 content.js 的 autoScrollThenCapture）
 * 返回:  { outWidth, outHeight, ratio, bands, slices, truncated, pageHeight }
 *   band = { start, scrollY, cropTop, height }（CSS 像素）
 *     start    该 band 在整页中的目标起点
 *     scrollY  实际要滚动到的位置（页面到底时无法再滚，故 ≤ start）
 *     cropTop  截图需要从顶部裁掉的像素（页面到底时才有值，恒等于 start - scrollY）
 *     height   该 band 有效高度
 * 不变量：start = scrollY + cropTop，且 [start, start+height] ⊆ [scrollY, scrollY+viewportHeight]，
 *        即每条 band 的目标区间一定落在它那次截图的可见范围内。
 *
 * 宽度随页高自适应：整页越高，输出宽度越小，使 宽度×高度 ≤ maxOutPixels。
 * 宽度只缩不放，且不低于 minOutWidth（低于就宁可截断，也不再牺牲 OCR 可读性）。
 */
function planCapture(input) {
  var vw = Math.max(1, Math.round(Number(input.viewportWidth) || 0));
  var vh = Math.max(1, Math.round(Number(input.viewportHeight) || 0));
  var pageH = Math.max(vh, Math.round(Number(input.totalHeight) || 0));
  var dpr = Number(input.dpr) > 0 ? Number(input.dpr) : 1;

  // 用户终止：截取边界不得小于一屏（否则连当前可见内容都截不到）
  var fullHeight = pageH;
  var cutoff = Math.round(Number(input.cutoff) || 0);
  if (cutoff > 0) pageH = Math.max(vh, Math.min(pageH, cutoff));

  var idealWidth = Math.min(CAPTURE_LIMITS.maxOutWidth, Math.round(vw * dpr));
  var budgetWidth = Math.floor(Math.sqrt(CAPTURE_LIMITS.maxOutPixels * vw / pageH));
  // 外层再夹一次 idealWidth：视口本身很窄时不放大（缩图无益，只会糊）
  var outWidth = Math.max(1, Math.min(idealWidth, Math.max(budgetWidth, CAPTURE_LIMITS.minOutWidth)));
  var ratio = outWidth / vw; // 输出像素 / CSS 像素

  // 先按高度预算定 band 数量上限（向下取整，避免输出高度越界）
  var maxBands = Math.max(1, Math.floor(CAPTURE_LIMITS.maxOutHeight / (vh * ratio)));
  var bands = [];
  for (var i = 0; i < maxBands; i++) {
    var start = i * vh;
    if (start >= pageH) break;
    var scrollY = Math.min(start, pageH - vh);
    var cropTop = start - scrollY;
    var height = Math.min(vh - cropTop, pageH - start);
    if (height <= 0) break;
    bands.push({ start: start, scrollY: scrollY, cropTop: cropTop, height: height });
  }
  var last = bands[bands.length - 1];
  var covered = last ? last.start + last.height : 0;
  var rawHeight = Math.round(covered * ratio);
  var outHeight = Math.max(1, Math.min(rawHeight, CAPTURE_LIMITS.maxOutHeight));

  return {
    outWidth: outWidth,
    outHeight: outHeight,
    ratio: ratio,
    bands: bands,
    slices: Math.max(1, Math.ceil(outHeight / CAPTURE_LIMITS.sliceHeight)),
    // pageH < fullHeight 即用户终止提前收尾，与「页面本身超长」一样属于没截全，都要如实告知
    truncated: rawHeight > outHeight || covered < pageH || pageH < fullHeight,
    userCut: cutoff > 0,
    pageHeight: pageH
  };
}

/* 把一条 band 在输出图里的纵向范围，按切片边界切成若干段（单位：输出像素）。
 * 一条 band 约一屏高，通常只落在一片内，最多横跨两片（切片 4000px ≫ band 高）。
 *
 * 返回 [{ index, offset, localY, height }]
 *   index   第几片切片
 *   offset  band 内的起始偏移（输出像素），用于换算源图裁剪位置
 *   localY  该片内的绘制起点
 *   height  该段高度
 * 不变量：Σheight == 该 band 的输出高度（round((start+height)·ratio) − round(start·ratio)）；
 *        每段 localY + height ≤ sliceHeight；相邻 band 的首尾严格相接（无缝无重叠）。
 */
function sliceSegments(plan, band) {
  var slice = CAPTURE_LIMITS.sliceHeight;
  // 用「累计边界」而非各自 round(高度)：相邻 band 的边界严格相等（下一 band 的 start
  // 就是上一 band 的 start+height），拼起来天然无缝；各自取整会差 ±1px，
  // 在切片里表现为一条白缝或 1px 重复。
  var top = Math.round(band.start * plan.ratio);
  var bottom = Math.round((band.start + band.height) * plan.ratio);
  var dstH = bottom - top;
  if (dstH <= 0) return [];
  var segs = [];
  for (var k = Math.floor(top / slice); k <= Math.floor((bottom - 1) / slice); k++) {
    var from = Math.max(top, k * slice);
    var to = Math.min(bottom, (k + 1) * slice);
    segs.push({ index: k, offset: from - top, localY: from - k * slice, height: to - from });
  }
  return segs;
}
