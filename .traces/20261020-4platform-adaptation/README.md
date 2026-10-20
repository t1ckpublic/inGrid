# 20261020 — 苏宁平台广告误判修复 + AliExpress / Temu / Etsy / Walmart 四平台适配

对应根目录 `Improvement.md`：
- 「关于新建 1. 苏宁检测到"扫一扫 下载苏宁易购APP 关注苏宁推客公众号 自购省钱·分享赚钱 扫一扫 下载苏宁金融APP …"
  实际上是苏宁平台自己的广告，修复这点，避免出现识别到平台内容进规则」
- 「关于新建 2. 完成对 AliExpress、Temu、Etsy、Walmart 的适配」
- 「大体修改方向 2. 工作留痕（.traces/）」＋「3. 要格外注意图片的提取！！！」

## 完成清单

| 平台 | 标题 | 价格 | 描述 | 品牌/卖家 | 图片 | 状态 |
|------|------|------|------|-----------|------|------|
| AliExpress（aliexpress.com） | ✅ | ✅（HK$） | ✅ | ✅ 卖家 | ✅ JS 图集 | 完成 |
| Temu（temu.com） | ✅ | ✅（R$） | ✅ | ✅ 卖家 | ✅ JS 图集 + 排除推荐位 | 完成 |
| Etsy（etsy.com） | ✅ JSON-LD | ✅（HKD） | ✅ | ✅ 品牌/店铺 | ✅ 尺寸折叠 + 排除推荐卡 | 完成 |
| Walmart（walmart.com） | ✅ | ✅（$） | ✅ | ✅ 品牌/卖家 | ✅ srcset 原图 + 排除推荐位 | 完成 |
| 苏宁（product.suning.com） | — | — | — | — | — | 修复平台广告误判 |

## 问题清单（对照 Improvement.md）

1. **苏宁平台广告进入送审文本**：页面页头/页脚的
   "扫一扫 下载苏宁易购APP 关注苏宁推客公众号 自购省钱·分享赚钱 扫一扫 下载苏宁金融APP"，
   是苏宁平台自身的推广/导流文案，不是商品内容；其中"扫一扫 / 公众号 / 二维码"命中
   `rules.py` 的「联系方式 / 外链」规则（`Contact info / external link in listing`），
   把平台的锅算到了商品头上。
2. **四平台此前落到通用解析**（`platformProfile = generic`），标题/价格/卖家/图片命中不稳：
   - AliExpress / Temu 是 CSS Module 哈希类名 + JS 前端渲染，DOM 里取不全；
   - Walmart 用 Atomic 设计系统（`data-testid` / `data-seo-id` / `itemprop`），无稳定类名；
   - Etsy 商品字段在 JSON-LD，主图 `il_*` 多尺寸变体重复，推荐卡图混入。
3. **图片提取硬伤（本轮重点）**：
   - Walmart 商品图全在 `srcset`（`?odnHeight/odnWidth` 尺寸参数），且推荐位瓦片（`ul.hidesb`）会混入；
   - Temu 商品图在 `style` 背景图 / 懒加载 `data-src`，`?imageView2` 缩放参数未归一化，
     推荐位（`#goodsRecommend` / `.js-goods-list`）与图标图床 `upload_aimg` 会混入；
   - Etsy 主图 `il_794xN` / `il_1588xN` / `il_340x270` 多尺寸重复（且高度位是字面 `N`），推荐卡
     `v2-listing-card` / 买家实拍 `customer-photos-carousel` 会混入；
   - AliExpress 主图集在页面 JS 的 `"imagePathList"`（DOM 主图 src 是本地占位图，不可用），
     详情图 `_NxM` 尺寸后缀未归一化。

## 根因

- 四平台均为 JS 渲染 + 现代设计系统，**关键数据不在可预测的 id/class 上**：或用哈希类名（需前缀匹配），
  或只在 `data-*` / `itemprop` 属性锚点文本里（需正则取名），或只在页面内嵌 JSON 里（需解析 JS 数据）；
- 采集属性白名单、图床尺寸归一化、区域优先/排除、价格币种前缀四处都需要按平台补规则；
- 苏宁广告问题属于「页面 chrome 文本未彻底剥离」，需在 `page_text` 层按片段剥离，而非改审查规则。

## 修复思路

1. **平台广告剥离**：新增 `_PLATFORM_AD_RE`（苏宁导流文案 + 通用"扫一扫/下载APP/关注公众号"），
   `_filter_chrome` 逐句剥离命中片段（剥离后仅剩零碎词则整句丢弃），从源头阻止平台广告进入送审文本。
2. **平台画像**：`PLATFORM_PROFILES` 重写 walmart，新增 aliexpress / etsy，重写 temu 画像
   （标题、价格、描述、品牌/卖家、商品图区域 `primary_image_*`、非商品图区域 `image_exclude_*`）。
3. **属性锚点取名**：画像新增 `field_regex`（新机制），Walmart 的价格/品牌/卖家从
   `itemprop` / `data-seo-id` / `data-testid` 锚点文本正则提取。
4. **页面内嵌 JS 数据**：画像新增 `js_data`（新机制），`extract_product` 新增 `_js_string` /
   `_js_array_text` / `_js_gallery`，从 `window.rawData`（Temu 标题/价格/店铺/图集）与
   `"imagePathList"`（AliExpress 图集）补全。
5. **图片提取**：新增 `_WALMART_SIZE` / `_TEMU_SIZE` / `_ETSY_SIZE` / `_ALIEXPRESS_SIZE`，
   接入 `_upscale_image_url`（取回原图）与 `_image_key`（同图多尺寸折叠）；`_IMAGE_DENY` 补入
   `upload_aimg`（Temu 图标/广告图床）与 `_files/`（本地另存目录）。
6. **价格币种**：新增 `_PRICE_RE` / `_clean_price`，支持紧邻币种字母前缀（`R$` / `HK$`），
   同时避免把 "Now $169.99" 的 "Now" 误当币种前缀；国内平台补 ¥ 白名单保持不变。

## 改动文件

- `Agent/app/pipeline/fetch.py` — 画像 + JS 数据/属性正则 + 图片/价格/广告剥离（详见 `程序修改.md`）
- `Agent/app/config.py` — `PLATFORM_DOMAINS` 补入 AliExpress / Etsy
- `Agent/app/pipeline/discover.py` — `_PLATFORM_SEARCH` 补入 AliExpress / Etsy 搜索页与链接特征
- `Agent/tests/test_review_merge.py` — 新增 5 个回归用例（详见 `验证记录.md`）
- `extension/content.js` — 四平台域名白名单已存在，核对无需改动

## 验证

- 四个 `example/` 保存页离线实跑 `extract_product`，标题/价格/品牌/卖家/图片逐项命中（见 `验证记录.md`）
- Agent 测试套件 **68 passed**（原 63 + 新增 5），无回归
- 扩展 `isMarketplacePage()` 白名单核对：aliexpress / etsy / temu / walmart 均命中

## 未改动 / 说明

- 本轮无 agent 提示词修改（纯解析适配 + 文本剥离）。
- 保存页图片被浏览器改写为本地 `_files/` 路径，离线只能证明解析通道已通；
  真实 CDN 出图率以线上（扩展直送 HTML）为准。
- 四平台均依赖 JS 渲染，真实抓取走浏览器扩展直供 outerHTML；本次适配对该路径同样生效。
- 一次性分析/验证脚本已删除，不留库。
