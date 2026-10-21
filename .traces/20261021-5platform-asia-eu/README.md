# 20261021 — Flipkart / Allegro / MercadoLibre / OTTO / Zalando 五平台适配

对应根目录 `Improvement.md`：
- 「关于新建 1. 完成对flipkart.com、allegro、mercadolibre.com、otto、zalando的适配」
- 「大体修改方向 2. 工作留痕（.traces/）」＋「3. 要格外注意图片的提取！！！」

样例源码：`example/flipkart.com`、`example/allegro`、`example/mercadolibre.com`、`example/otto`、`example/zalando`。

## 完成清单

| 平台 | 标题 | 价格 | 品牌/卖家 | 图片 | 状态 |
|------|------|------|-----------|------|------|
| Flipkart（flipkart.com） | ✅ JSON-LD Product | ✅ `₹`（JSON-LD offers.price 正则） | ✅ 品牌 JSON-LD `brand.name` | ✅ 只取 JSON-LD（5 张 rukmini1），DOM 推荐位图全跳过 | 完成 |
| Allegro（allegro.pl） | ✅ JSON-LD Product | ✅ `zł`（内嵌 JSON `priceString`） | ✅ 卖家内嵌 JSON `sellerName`；品牌 JSON-LD | ✅ JSON-LD ImageObject + 内嵌 JSON `images`（无扩展名 URL 按域名放行） | 完成 |
| MercadoLibre（mercadolibre.*） | ✅ `h1.ui-pdp-title` | ✅ `MX$`（`<meta itemprop="price">` + 画像币种） | ✅ 卖家内嵌 JSON `seller_name`；`Tienda oficial` 判官方 | ✅ 画廊 `data-zoom` + JSON-LD，2X/-F 变体归一为 `-O` 原图 | 完成 |
| OTTO（otto.de） | ✅ JSON-LD Product（首个 h1 是 Shadow DOM 噪声） | ✅ `€`（`retail-price__value_original`，`&nbsp;` 解实体） | ✅ 品牌 JSON-LD `brand.name` | ✅ 只取 JSON-LD（13 张 i.otto.de），DOM 推荐位图跳过 | 完成 |
| Zalando（zalando.*） | ✅ JSON-LD **ProductGroup** | ✅ `£`（`data-testid="pdp-price-container"`） | ✅ 品牌 JSON-LD `brand.name` | ✅ 只取 JSON-LD（7 张 ztat.net），`?imwidth=N` 升为 1800 | 完成 |

## 问题清单（对照 Improvement.md）

1. **五平台此前落到通用解析**（`platformProfile = generic`）：标题/价格/品牌/卖家/图片命中不稳，且**图片尤其容易抓错**。
   - **Flipkart**：h1 带「... more」尾巴；页面**夹带大量推荐位价格**，正文里**首个 `₹` 在 h1 之前**是推荐位划线价
     （`₹1,199/1,299/1,499`），真实主价 `₹1,099` 在其后；DOM `srcset` 468 条**几乎全是推荐位商品图**。
   - **Allegro**：商品名/品牌在 JSON-LD，价格/卖家在内嵌 JSON（`"priceString":"245,00 zł"` / `"sellerName"`）；
     商品图集在内嵌 JSON 的 `"images":[{"url":...}]`，且 **URL 不带文件扩展名**（`a.allegroimg.com/original/<hash>/<slug>`）；
     DOM 里 91 条 `<img>` 几乎全是 `a.allegroimg.com/s400/...` 推荐位图。
   - **MercadoLibre**：主价在 `<meta itemprop="price">`，卖家在内嵌 JSON 的 `"seller_name"`；
     商品图集在画廊 `data-zoom`（`D_NQ_NP_2X_<id>-F.webp`，去 2X 换 `-O` 即原图）。
   - **OTTO**：**首个 `<h1>` 是 Shadow DOM 样式噪声**（`pdp_short-info`），不能用它取标题；
     价格在 `js_pdp_price__retail-price__value_original`（`74,43&nbsp;€`，实体 + 不换行空格）；
     DOM `<img src>` 28 条几乎全是推荐位 `?$tile_portrait$`。
   - **Zalando**：Next.js，商品名/品牌/图集在 JSON-LD **ProductGroup**（非 Product）；
     价格在 `data-testid="pdp-price-container"`；图床 `ztat.net` 用 `?imwidth=N` 控尺寸。

2. **图片提取是共性难点**：这五平台的 **DOM 画廊要么是本地占位图、要么被推荐位商品图占据**，
   真正的商品图集只在 **JSON-LD / 页面内嵌 JSON** 里；且各家图床有各自的尺寸标记与"原图形态"。

## 根因

- 关键字段不在稳定 id/class 上，只在 **JSON-LD（含 ImageObject / ProductGroup）、`<meta itemprop>`、
  内嵌 JS JSON、`data-*` 锚点**里；
- DOM 里的商品图被**推荐位商品图污染**（Flipkart / Allegro / OTTO），**必须放弃 DOM 取图**；
- 各图床"原图"写法不一：路径段（Flipkart `/image/<宽>/<高>/`）、目录段（Allegro `/original/`）、
  文件名前缀/后缀（MercadoLibre `D_NQ_NP_2X_…` / `-F`）、query（Zalando `?imwidth=`、OTTO `?$formatz$`）；
- Allegro 图片 **URL 无扩展名**，被既有"无扩展名即拒收"的校验误杀。

## 修复思路

1. **两张新画像开关**（`_ProductParser`）：
   - `image_skip_dom`：DOM 图全跳过，图片只从 JSON-LD / 内嵌 JSON 图集取（Flipkart / Allegro / OTTO / Zalando）；
   - `image_attr_urls`：从指定 img 属性直链收集图（MercadoLibre 画廊 `data-zoom`）。
2. **JSON-LD 归一化**：`image` 既可能是 URL 字符串、也可能是 `ImageObject`（Allegro `{"url":...}`），统一取 URL；
   `_first_product_node` 把 **ProductGroup**（Zalando）同样视为商品节点。
3. **图集优先链**：五平台在 `extract_product` 里走"JSON-LD image → itemprop image → og:image"的**商品图优先**分支
   （`_primary_now=True`），不再让 DOM 推荐位图占位。
4. **图床归一化**（`_image_key` 折叠 + `_upscale_image_url` 升原图）：
   - Flipkart `rukmini*` 域名差异 + `/image/<宽>/<高>/` → `/image/1500/1500/`；
   - Allegro `a.allegroimg.com/<sNNN>/` → `/original/`；
   - MercadoLibre 前缀 `D_Q_NP` / `D_NQ_NP_2X` → `D_NQ_NP_`，后缀单字母变体（`-F/-V/-C/-R…`）→ `-O`；
   - Zalando `?imwidth=N` → `imwidth=1800`；OTTO 去掉 `?$formatz$` query。
5. **无扩展名图床放行**：新增 `_IMG_EXT_OPTIONAL`（`allegroimg.com`），`_push_image` 与 `_js_gallery` 的
   扩展名校验对命中域名放行。
6. **字段正则**：Flipkart 价格 `"offers":{…"price":…}`（容忍 `@type`）；Allegro 价格/卖家 `priceString`/`sellerName`；
   OTTO 价格 `retail-price__value_original`；Zalando 价格 `data-testid="pdp-price-container"`；
   MercadoLibre 卖家 `seller_name`。**正则命中的原始 HTML 片段先解实体、并把不换行空格归一为普通空格**（OTTO）。
7. **币种/标题**：`_CURRENCY_SYMBOL` 补 `PLN/MXN/BRL/TRY/SEK/DKK/NOK` 等与 `INR ₹`；
   `_TITLE_TRASH` 补 Allegro `• Cena • Opinie`、Flipkart `Price in India - Buy … online at Flipkart.com` 等站点后缀。

## 改动文件

- `Agent/app/pipeline/fetch.py` — 五画像 + 两张图片开关 + 图床归一化 + 币种/标题/价格码扩展（详见 `程序修改.md`）
- `Agent/app/config.py` — `PLATFORM_DOMAINS` 补 Flipkart / Allegro / MercadoLibre / OTTO / Zalando
- `Agent/app/pipeline/discover.py` — `_PLATFORM_SEARCH` / `_DDGS_PREFER` 补五平台搜索页与链接特征
- `UI/services/db.js` — `PLATFORMS` 补五平台
- `extension/content.js` — 域名白名单补 `otto.`（其余四个已在名单）
- `Agent/tests/test_review_merge.py` — 新增 5 个回归用例（详见 `验证记录.md`）

## 验证

- `example/` 五平台保存页离线实跑 `extract_product`，标题/价格/品牌/卖家/图片逐项命中（见 `验证记录.md`）
- Agent 测试套件 **78 passed**（原 73 + 新增 5），无回归

## 未改动 / 说明

- 本轮无 agent 提示词修改（纯解析适配 + 平台字典同步）。
- 保存页里被浏览器改写成 `_files/` 本地路径的占位图，离线只能证明解析通道已通；
  真实 CDN 出图率以线上（扩展直送 HTML）为准。
- Allegro 样例本身只带 1 张商品图（JSON-LD 与内嵌 JSON 一致，折叠为一张），非提取遗漏。
- 一次性分析/验证脚本已删除，不留库。
