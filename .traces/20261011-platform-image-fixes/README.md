# 20261011 — 五平台图片提取与商家识别修复 + eBay 政策知识库

对应 `Improvement.md` 第三步：逐项修复五个平台在真实保存页上暴露的图片/商家信息问题，
并把 eBay 二手平台政策调研沉淀进 `Agent/references/` 知识库。

## 完成清单（对照 Improvement.md）

### Shopee
1. ✅ 图片一张都拿不到 → 主图在 `<link imagesrcset>` 预加载标签与 `<picture><source srcset>`，
   解析器新增两条收集通道；保存页实跑取到 12 张真实 CDN 图（主图 resize_w1594 在前）
2. ✅ 商家信息缺失导致 Nike 误判违规词 → 店铺名是哈希类名（构建即变），
   改从店铺链接 slug（`shopee.sg/nikesingapore`）提取 seller；官方店看 `official-shop-new-badge` 徽章节点。
   修复后 seller=nikesingapore、officialStore=True，配合既有 `_downgrade_own_brand` 确定性降级消除误判

### eBay
3. ✅ 图片缺失 → 高清原图在 `data-zoom-src`（s-l1600），新增该属性收集；
   同图多分辨率折叠（s-l140/500/1600 同键，原位保留最大）；
   图集截取改为按尺寸降序（修复本地缩略图把原图挤出前 12 张的问题）；
   买家反馈图（fdbk/feedback-media）排除。保存页实跑前 12 张中 11 张为 ebayimg 原图
4. ✅ 二手商品关键词误伤 → 调研 eBay 官方政策（Refurbished 计划 / Counterfeit id=4276 / VeRO id=4349），
   新增 `Agent/references/ebay-policies.md`：成色词不违规、假货信号词、审查器五步判定指引。
   rag.py 自动索引 references/*.md，无需改代码

### 淘宝 / 天猫
5. ✅ 评论图误抓 → 评论区类名前缀（comments-- / Comment-- / imprItem--）加入排除清单
6. ✅ 图文详情纳入提取 → descV8 组件类名前缀进描述桶（文字入 description，图片照常收集）

### 京东
7. ✅ 图片缺失 → 画廊/详情图是元素 `style` 里的 `background-image`（CSS Module 类 `_gallery_1jsf9_1`），
   解析器新增全元素 style 背景图扫描；京东图床 `.jpg.avif` 双后缀统一剥离（可下载可 OCR）；
   买家评价区（comment-root / everyone-reviews）排除。保存页实跑图片 46 → 79 张

## 验证
- 五个 example 保存页离线实跑 `extract_product`，逐项断言通过（见 `验证记录.md`）
- 既有测试套件 50 passed，无回归

## 遗留 / 说明
- eBay/JD/淘宝/天猫的**保存页**被浏览器改写了大部分图片 URL 为本地 `_files/` 路径，
  离线只能证明解析通道已通；真实 CDN 出图率需线上（扩展直送 HTML）复核
- 淘宝/天猫直连有登录墙，真实抓取走浏览器扩展；本次适配同时利好扩展直供 HTML 的解析
- eBay 政策文件写入后，"二手成色词不误判"的端到端审查效果待线上观察
- 一次性验证脚本已按惯例移除，不留库
