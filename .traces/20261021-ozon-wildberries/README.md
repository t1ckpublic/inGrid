# 20261021 — Ozon / Wildberries 两平台适配

对应根目录 `Improvement.md`：
- 「关于新建 1. 完成对wildberries.ru、ozon.ru的适配」
- 「大体修改方向 2. 工作留痕（.traces/）」＋「3. 要格外注意图片的提取！！！」

样例源码：`example/ozon.ru`、`example/wildberries.ru`。

## 完成清单

| 平台 | 标题 | 价格 | 品牌/卖家 | 图片 | 状态 |
|------|------|------|-----------|------|------|
| Ozon（ozon.ru） | ✅ JSON-LD Product `name` | ✅ DOM 卡片价 `825 ₽`（`tsHeadline600Large`） | ✅ 品牌 JSON-LD `brand`；卖家 `/seller/` 链接文案 | ✅ 只取主图区幻灯（`pdp_x8`），`wc100` 去尺寸段取原图，推荐位/cms 徽章剔除 | 完成 |
| Wildberries（wildberries.ru） | ✅ `og:title`（h1 是评分） | ✅ `2 877 ₽`（`productLinePriceNow`） | ✅ 品牌 `product-breadcrumb-brand`；卖家 `supplierNameText` | ✅ 只取主图区（`miniatureSlide`）`data-src-pb` 真图，`c246x328` 升 `/images/big/` | 完成 |

## 问题清单（对照 Improvement.md）

1. **两平台此前落到通用解析**（`platformProfile = generic`）：标题/价格/品牌/卖家/图片命中不稳，
   且**图片尤其容易抓错**。
   - **Ozon**：商品名/品牌在 JSON-LD Product，但 JSON-LD 的 `image` **只有一张**、且 `offers.price`
     是原价 RUB（`912`），**与页面展示的卡片价不一致**；真实画廊在 DOM 幻灯 `<img class="pdp_x8 …">`，
     真图在 `srcset`（`ir.ozone.ru/s3/multimedia-*/wc100/<file>`），`src` 已被"网页另存"改写成本地 `_files/`；
     页面还塞满**推荐位商品图**（class 只有 `b95_4_3-a` / `rpProduct_*`，不同商品 id）与 **cms 徽章**（`s3/cms/`）。
   - **Wildberries**：SPA，**无 JSON-LD、无内嵌 JSON**；`<h1>` 是**评分**（`4,8`）而非商品名（商品名在 `og:title`）；
     价格/品牌/卖家在 `data-testid` 锚点（`productLinePriceNow--*` / `product-breadcrumb-brand` / `supplierNameText--*`）；
     主图缩略图 `<img>` **本身无 class**（容器 class 含 `miniatureSlide`），远程真图在 `data-src-pb`
     （`basket-*.wbbasket.ru/…/images/c246x328/<N>.webp`），`src` 也被改写成本地 `_files/`；
     推荐位商品图同样带 `data-src-pb`（不同 `vol`）。

2. **图片提取是共性难点**：两平台的 **DOM 主图与推荐位图混在一起**，必须**只取商品主图区域**；
   且两家图床各有尺寸段（Ozon `/wc100/`、WB `/c246x328/`），需要折叠为原图。

## 根因

- 关键字段不在通用 id/class 上，只在 **JSON-LD、`og:*` 元标签、`data-testid` 锚点、CSS Module 哈希类前缀**里；
- DOM 里的商品图被**推荐位商品图污染**（Ozon 61 张 `b95_4_3-a`、WB `data-src-pb` 含不同 `vol`），
  照旧从全页收图会把别的商品当成本商品图；
- 两家图床"原图"写法不一：路径段（Ozon `/s3/multimedia-<id>/<wc100|…>/` → 去尺寸段）、
  目录段（WB `/images/c246x328/` → `/images/big/`）；
- Ozon 价格含**窄空格 `\u2009`**（`825\u2009₽`），既有 `_clean_price` 未归一；
- 币种 `RUB ₽` 此前不在 `_CURRENCY_SYMBOL` / `_PRICE_CODES` / `_has_currency_marker`，价格会显示成 `RUB 912`。

## 修复思路

1. **一张新画像开关**（`_ProductParser`）：`image_only_primary` —— 只收**主图区域**内的图，
   页面其余位置的推荐位商品图/徽章一律不采（Ozon / Wildberries 共用）。
2. **主图区域判定**：沿用 `primary_image_class_prefixes`（Ozon `pdp_x8`、WB `miniatureSlide`），
   由 `_match_primary` / `_primary_now` 标记当前是否在主图区。
3. **图集优先链**：两平台在 `extract_product` 里走"JSON-LD image → itemprop image → og:image"的商品图优先分支
   （`_primary_now=True`），主图区 DOM 图随后并入。
4. **图床归一化**（`_image_key` 折叠 + `_upscale_image_url` 升原图）：
   - Ozon `ir.ozone.ru/s3/multimedia-<id>/<wc100|wc600|wc1000|c600>/<file>` → **去尺寸段**取原图；
   - WB `…/images/<c<宽>x<高>|big>/<N>.webp` → **`/images/big/`**（保留 `?picsUpdate=` query）。
5. **字段正则**：Ozon 价格 `tsHeadline600Large…₽`、卖家 `/seller/<slug>/` 链接文案；
   WB 价格 `productLinePriceNow`、品牌 `product-breadcrumb-brand`、卖家 `supplierNameText--*`。
   **正则命中的原始 HTML 片段先解实体、并把不换行/窄空格（`\xa0` / `\u2009`）归一为普通空格**（Ozon 价格）。
6. **币种/标题**：`_CURRENCY_SYMBOL` 补 `RUB: ₽`，`_PRICE_CODES` 补 `RUB`，`_has_currency_marker` 认 `₽`；
   `_TITLE_TRASH` 补 Ozon「… купить c доставкой …」、WB「… купить за … ₽ в интернет‑магазине Wildberries」后缀。

## 改动文件

- `Agent/app/pipeline/fetch.py` — 两画像 + `image_only_primary` 开关 + 图床归一化 + 币种/标题/价格码扩展（详见 `程序修改.md`）
- `Agent/app/config.py` — `PLATFORM_DOMAINS` 补 Ozon / Wildberries
- `Agent/app/pipeline/discover.py` — `_PLATFORM_SEARCH` 补两平台搜索页与链接特征；`_DDGS_PREFER` 补 `detail.aspx`
- `UI/services/db.js` — `PLATFORMS` 补 Ozon / Wildberries
- `extension/content.js` — 域名白名单此前已含 `ozon.` / `wildberries.`（本轮无改动）
- `Agent/tests/test_review_merge.py` — 新增 2 个回归用例（详见 `验证记录.md`）

## 验证

- `example/` 两平台保存页离线实跑 `extract_product`，标题/价格/品牌/卖家/图片逐项命中（见 `验证记录.md`）
- Agent 测试套件 **80 passed**（原 78 + 新增 2），无回归

## 未改动 / 说明

- 本轮无 agent 提示词修改（纯解析适配 + 平台字典同步）。
- 保存页里被浏览器改写成 `_files/` 本地路径的 `src` 占位图，离线只能证明解析通道已通；
  真实 CDN 出图率以线上（扩展直送 HTML）为准。
- Wildberries 样例 `og:image`（`geobasket.ru`）与主图 `data-src-pb`（`wbbasket.ru`）域不同，
  归一化后仍为不同主机；两者均为主图，保留不做跨域折叠。
- 一次性分析/验证脚本已删除，不留库。
