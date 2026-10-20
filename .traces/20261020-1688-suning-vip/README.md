# 20261020 — 1688 / 苏宁 / 唯品会 三平台适配

对应根目录 `Improvement.md`：
- 「关于新建 1. 完成对 1688、苏宁、唯品会的适配」
- 「大体修改方向 2. 工作留痕（.traces/）」＋「3. 要格外注意图片的提取！！！」

## 完成清单

| 平台 | 标题 | 价格 | 描述 | 卖家 | 图片 | 状态 |
|------|------|------|------|------|------|------|
| 1688（detail.1688.com） | ✅ | ✅ | ✅ | ✅ | ✅ | 完成 |
| 苏宁（product.suning.com） | ✅ | ✅ | ✅ | ✅ | ✅ | 完成 |
| 唯品会（detail.vip.com） | ✅ | ✅ | ✅ | ✅（含品牌） | ✅ | 完成 |

## 问题清单（对照 Improvement.md）

1. 三平台此前落到通用解析（`platformProfile = generic`），标题/价格/卖家命中不稳；
2. **图片提取存在硬伤**（本轮重点）：
   - 唯品会真图在 `data-original`（`src` 是本地/占位图）→ 旧逻辑不采集，且 `...jpg!85.webp`
     形态会被 `_push_image` 的扩展名校验拦掉；
   - 苏宁真图在 `src-large` / `src-medium`（`src` 是占位图）→ 旧逻辑不采集；
   - 1688 图库缩略图在元素 `style` 的背景图里（已有背景图通道），但阿里图床尺寸变体
     `.jpg_b.jpg` / `.jpg_.webp` 未被归一化，会以缩略图或错误扩展名进入图集；
   - 苏宁 `--` 主图价格里的 `¥` 是独立 `<i>¥</i>` 文本节点（长度 1）被当噪声丢弃；
   - 唯品会价格放在加购 `<button>` 内，被「chrome 元素文本丢弃」规则误伤 → 价格为空。

## 根因

- 三平台均为 JS 渲染，样例为浏览器保存页，图片落成本地 `_files/` 相对路径，**真图 URL 只保留在
  `data-original`（唯品会）、`src-large`/`src-medium`（苏宁）或 `style` 背景图（1688）中**；
- 采集属性白名单、图床尺寸归一化、区域优先/排除、价格文本收集三处都需要按平台补规则。

## 修复思路

1. **平台画像**：`PLATFORM_PROFILES` 新增 1688 / suning / vip 三条画像（标题、价格、描述、
   卖家/品牌、商品图区域 `primary_image_*`、非商品图区域 `image_exclude_class_prefixes`）。
2. **真图属性**：`_handle_img` 增加 `data-original` / `src-large` / `src-medium` 采集。
3. **尺寸归一化**：新增 `_ALI1688_SIZE` / `_SUNING_SIZE` / `_VIP_SIZE`，接入
   `_upscale_image_url`（取回原图）与 `_image_key`（同图多尺寸折叠成一张）。
4. **价格收集**：价格区域内的单字符币种符号放行；`_in_chrome_element()` 分支放行价格区域文本。
5. **标题清洗**：`_TITLE_TRASH` 增加「阿里巴巴 / 苏宁易购 / 唯品会」站点后缀。

## 改动文件

- `Agent/app/pipeline/fetch.py` — 三平台画像 + 图片/价格/标题规则（详见 `程序修改.md`）
- `Agent/tests/test_review_merge.py` — 新增 4 个回归用例（详见 `验证记录.md`）
- `extension/content.js` — 扩展页面匹配白名单补入苏宁 / 唯品会（1688 已有）

## 验证

- 三个 `example/` 保存页离线实跑 `extract_product`，标题/价格/卖家/图片逐项命中（见 `验证记录.md`）
- Agent 测试套件 **63 passed**（原 59 + 新增 4），无回归
- 扩展 `isMarketplacePage()` 白名单核对：1688 / suning / sunng / vip.com 均命中

## 未改动 / 说明

- 本轮无 agent 提示词修改（纯解析适配）。
- 保存页图片被浏览器改写为本地 `_files/` 路径，离线只能证明解析通道已通；
  真实 CDN 出图率以线上（扩展直送 HTML）为准。
- 三平台均依赖 JS 渲染与登录态，真实抓取走浏览器扩展直供 outerHTML；本次适配对该路径同样生效。
- 一次性分析/验证脚本已删除，不留库。
