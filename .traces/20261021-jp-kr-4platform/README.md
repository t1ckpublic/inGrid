# 20261021 — Rakuten / Lazada / Mercari / Coupang 四平台适配 + 二手平台规则从宽 + 扩展平台识别修复

对应根目录 `Improvement.md`：
- 「关于新建 1. 完成对rakuten.co.jp、lazada.com、jp.mercari.com、coupang.com的适配」
- 「关于新建 2. 注意Mercari是二手平台，规则匹配没有那么严格」
- 「关于新建 3. 注意Rakuten页面是高度商家自定义，所以我下载了三张不同的页面以作分析」
- 「关于新建 4. 浏览器插件没有对Mercari匹配，修复」
- 「大体修改方向 2. 工作留痕（.traces/）」＋「3. 要格外注意图片的提取！！！」

## 完成清单

| 平台 | 标题 | 价格 | 品牌/卖家 | 图片 | 状态 |
|------|------|------|-----------|------|------|
| 乐天 Rakuten（item.rakuten.co.jp） | ✅ `<title>` 去【楽天市場】/店名 | ✅ `¥`（itemPrice / itemprop） | ✅ 卖家走内嵌 JS `shopName`；品牌 r3 走 `ブランド` 表 | ✅ itemprop image（tshop.r10s.jp） | 完成 |
| Lazada（lazada.*） | ✅ v2 类名 | ✅ `RM`（纯数字补币种） | ✅ 品牌/卖家 v2 类名，卖家不再串品牌 | ✅ seo-gallery + JSON-LD 去 `_NxMqNN` 变体 | 完成 |
| Mercari（jp.mercari.com） | ✅ JSON-LD Product | ✅ `¥`（data-testid 双 span 拼接） | ✅ 卖家 `data-testid="seller-link"` | ✅ item-detail-container，排除 related-item-grid | 完成 |
| 酷澎 Coupang（coupang.com） | ✅ `h1.product-title` | ✅ `₩`（twc-text-[22px] 大号价） | ✅ 卖家 `판매자` 表；品牌馆判官方 | ✅ 去 `/thumbnails/remote/<尺寸>/` | 完成 |
| Mercari 二手规则从宽 | — | — | — | — | 品牌商标 / 误导性价格类命中降为 Low |
| 浏览器扩展 Mercari 匹配 | — | — | — | — | 域名白名单已含，真因是后端无画像 + 精确扫描平台丢失 |

## 问题清单（对照 Improvement.md）

1. **四平台此前落到通用解析**（`platformProfile = generic`）：标题/价格/卖家/图片命中不稳。
   - **乐天**：页面是 **EUC-JP** 编码，且**高度商家自定义**（三张样例 DOM 各不相同），无统一类名；
     价格在 `span#itemPrice` / `<meta itemprop="price">`，商品图在 `<meta itemprop="image">`，
     店铺名只在页面内嵌 JS 的 `"shopName"`，品牌（r3）在 `item_desc` 的 `ブランド` 参数表里。
   - **Lazada**：旧的 `pdp-price` / `pdp-product-description` 类名已下线，换成 PDP v2 类名；
     价格只有纯数字（币种 `RM` 在相邻节点），卖家链接文本会被品牌文本污染。
   - **Mercari**：Next.js 流式渲染，无稳定类名；价格把 `¥` 与数值拆成**两个 span**；
     卖家名在 `data-testid="seller-link"` 内、与锚点相隔 400+ 字符。
   - **酷澎**：Tailwind 风格 `twc-*` 动态类名（含 `[22px]` 字面方括号），卖家在 `판매자` 表格，
     商品图床带 `/thumbnails/remote/<尺寸>/` 段。
2. **Mercari 是二手 C2C 平台**：个人卖家转售正品，品牌词用于指代商品本身、C2C 议价含"限时/降价"表述，
   用商家 listing 的严格标准会大量误报。
3. **浏览器扩展未匹配 Mercari**：`content.js` 的 `isMarketplacePage()` 白名单**已含** `mercari.`（核对无误），
   真因是 **exact 扫描链路未记录平台**：`engine.create_exact` 写死 `platform: None`，
   `_run_exact` 审查与改写恒用 `task.get("platform") or "Amazon"` → 扩展送来的 Mercari 页
   被当 Amazon 审查，报告平台栏为空。

## 根因

- 四平台关键数据不在可预测的 id/class 上：只在 `itemprop` / `data-testid` 属性锚点、页面内嵌 JSON、
  或**非标准类名**（CSS Module / Tailwind 任意值类名 `twc-text-[22px]`）里；且 Mercari/Lazada
  把"币种符号 + 数值"拆成多个文本节点，需拼接后再归并。
- 二手平台语境与商家 listing 语境不同，规则引擎需要按平台区分宽严。
- 扩展域名匹配没问题，问题在**平台信息未随页面上行**：exact 流水线不推断平台。

## 修复思路

1. **平台画像**：`PLATFORM_PROFILES` 重写 `lazada`，新增 `rakuten` / `mercari` / `coupang`
   （标题、价格、描述、品牌/卖家、商品图区域 `primary_image_*`、非商品图区域 `image_exclude_*`），
   并为四者补 `currency`（`¥` / `RM` / `₩`）。
2. **价格归并**：重写 `_PRICE_RE` / `_clean_price`，三种写法全认——① 符号前缀（`HK$8.72`）、
   ② 币种代码前缀（`RM 57.90`）、③ 数值 + 后置单位（`49,973円` / `134,410원`）；
   新增 `_join_groups` 拼接多捕获组（Mercari 双 span）、`_format_amount`（itemprop 数字 + 币种码补符号）、
   `_has_currency_marker`（判断是否已有币种标记）。
3. **属性锚点 / 内嵌 JS**：`field_regex` 支持多捕获组拼接；`js_data` 的 `shopName` 作为乐天卖家兜底
   （DOM 无稳定店名节点时启用）；`itemprop` 采集扩展支持 `price` / `image`。
4. **卖家抽取**：`_extract_seller` 卖家桶有内容时**只用卖家桶**，品牌桶仅作兜底，
   避免 Lazada「卖家名 + 品牌链接文本」串接重复。
5. **图片提取（本轮重点）**：
   - 新增 `_LAZADA_SIZE`（去 `_720x720q80.jpg_.webp` 变体）/ `_COUPANG_SIZE`（去 `/remote/<尺寸>/` 段），
     接入 `_upscale_image_url`（取原图）与 `_image_key`（同图折叠）；
   - `rakuten` / `mercari` 图床 `?timestamp` / `?_ex=WxH` 去 query 取原图；
   - 四平台商品图集优先从 **JSON-LD `image` + `<meta itemprop="image">`** 收集（保存页 DOM 画廊
     多为本地 `_files/` 占位图，已由 `_IMAGE_DENY` 过滤），`item-detail-container` / `seo-gallery`
     作区域优先，`related-item-grid` / `item-grid` / `also-bought` / `rl-item` 推荐位整块排除。
6. **二手平台从宽**：`review.py` 新增 `_relax_used_platform`，对 `mercari` 把 `IP / Trademark`、
   `Misleading pricing` 两类命中的严重度降到 `Low`，并标注二手语境、保留人工复核建议。
7. **扩展平台识别**：`fetch.platform_name_for(url)` 按 URL 推断平台展示名；
   `engine.create_exact` 用它填 `task["platform"]` / `product["platform"]`，
   使扩展直送页面与直接贴链接都能显示/审查真实平台（不再恒为 Amazon）。

## 改动文件

- `Agent/app/pipeline/fetch.py` — 四画像 + `currency` + 价格归并 + 属性锚点/内嵌 JS + 卖家抽取 + 图片归一化（详见 `程序修改.md`）
- `Agent/app/pipeline/review.py` — 新增 `_relax_used_platform`（二手平台从宽，详见 `功能新增.md`）
- `Agent/app/engine.py` — `create_exact` 按 URL 推断平台
- `Agent/app/config.py` — `PLATFORM_DOMAINS` 补 Rakuten / Mercari / Coupang
- `Agent/app/pipeline/discover.py` — `_PLATFORM_SEARCH` / `_DDGS_PREFER` 补三平台搜索页与链接特征
- `UI/services/db.js` — `PLATFORMS` 补 AliExpress / Etsy / Rakuten / Mercari / Coupang
- `Agent/tests/test_review_merge.py` — 新增 5 个回归用例（详见 `验证记录.md`）
- `extension/content.js` — 域名白名单已含 Mercari，核对无需改动

## 验证

- `example/` 四平台保存页离线实跑 `extract_product`，标题/价格/品牌/卖家/图片逐项命中（见 `验证记录.md`）
- 乐天三张样例（含高度商家自定义的 r3）全通过：编码按 `meta charset` 解码、价格/图片走 itemprop、店铺名走 shopName
- Agent 测试套件 **73 passed**（原 68 + 新增 5），无回归

## 未改动 / 说明

- 本轮无 agent 提示词修改（纯解析适配 + 审查宽严 + 平台识别）。
- 保存页图片被浏览器改写为本地 `_files/` 路径，离线只能证明解析通道已通；
  真实 CDN 出图率以线上（扩展直送 HTML）为准。
- Mercari 样例本身只有 1 张商品图（JSON-LD/og 与页面 DOM 一致），非提取遗漏。
- 一次性分析/验证脚本已删除，不留库。
