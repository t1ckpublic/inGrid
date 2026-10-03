# 修改留痕 · 2026-10-03 · 判决逻辑专项（Improvement.md 扫描#4 三案例 + 报告#1）

对应需求：`Improvement.md` 扫描#4 的三个判决案例（Xbox 官方店误报 / page_text 混入代码 / 按钮文本送审），外加报告#1 分隔线。
本轮范围按用户要求限定在**判决逻辑**；并行多任务扫描、图片去重与 A+ 图、i18n 完善留待后续。

## 需求 → 实现对照

| 案例 | 根因 | 修复 |
|---|---|---|
| **Xbox 官方店命中 Xbox** | 品牌提取到 Microsoft，与命中词 Xbox 不直接相等，自有品牌降级失效 | ① 提取卖家与官方店标识（`data.seller` / `data.officialStore`）② 品牌家族映射（microsoft↔xbox、apple↔airpods 等 14 组）③ OCR 授权证据（图片文字中品牌词与"授权/官方/authorized"共现 → 授权线索）④ LLM 复核 prompt 加入卖家上下文与授权证据原则 |
| **page_text 混入 CSS/JS/csrfToken** | 解析器没跳过 `<script>/<style>` 内容；void 元素（img/meta 无闭合标签）入栈导致栈错位、内容区域追踪失效 | ① `_SKIP_TAGS` 跳过 script/style/template 等标签内容 ② `_VOID_TAGS` 不入栈 + `handle_startendtag` 栈平衡 ③ `_looks_like_code` 代码句过滤（CSS 规则/JS 片段/裸 URL/令牌/符号密度） |
| **"查看更多商品信息"按钮送审** | 抽取不区分元素类型，`<a>/<button>` chrome 文本混进 bullets 桶 | `_CHROME_TAGS`：链接/按钮/select/label 内的文本不进商品桶（title/bullets/desc/brand/seller/page 全部豁免） |
| **AI 审核修改意见前缺分隔线**（报告#1） | — | report-detail.js 两处 rewrite 卡片前补 `<hr class="hr">` |

## 关键文件

- `Agent/app/pipeline/fetch.py` — void/skip/chrome 三类标签处理、代码句过滤、卖家提取（`_parse_seller` / `_extract_seller`）、Amazon seller 选择器（#sellerProfileTriggerId / #merchant-info / byline）
- `Agent/app/pipeline/review.py` — `_BRAND_FAMILY` 品牌家族、`_ocr_shows_authorization` 授权证据、`_downgrade_own_brand` 四路降级（品牌/卖家一致·家族·标题相邻·官方店·OCR 授权）
- `Agent/app/pipeline/llm.py` — adjudicate prompt 第 3 条授权证据原则 + 卖家上下文；**推理型模型适配**（见下）
- `UI/js/report-detail.js` — rewrite 前 hr

## 判决管线（本轮后）

```
规则初筛（含 match）
  → 自有品牌确定性降级（品牌/卖家·品牌家族·标题相邻·官方店·OCR 授权）
  → LLM 逐条复核（同词同来源去重送代表 ≤20 条，判决映射回全组；卖家上下文入 prompt）
  → LLM 补充发现
```

ownBrand 已确定性解决，不再送 LLM 重复判决（省 token、避免被重新拔高）。

## 排障记录（推理型模型适配，3 次实测定位）

| 现象 | 根因 | 修复 |
|---|---|---|
| aiReviewed=0，日志 "output unparseable (0 chars)" | deepseek-v4-pro 属推理型模型，reasoning 与 content 共享 max_tokens，复杂判决任务 4096 被推理耗尽 → content 为空 | adjudicate/rewrite 调用 max_tokens=8192；候选去重 ≤20 代表；prompt 要求精简输出 |
| aiReviewed=0，日志 "ConnectError: No address associated with hostname" | 容器 DNS 抖动 | chat() 网络类异常自动重试 2 次（1s/2s 退避），失败路径记 WARNING 日志 |
| rewrite output unparseable | 输出偏长被截断 | rewrite prompt 精简（bullets ≤5、notes ≤4、每条 ≤40 字）+ max_tokens 8192 |

## 验证（Docker + 用户 DeepSeek 配置实测）

- 本地冒烟 4 用例全过：Xbox 官方店降级（家族映射 "命中词与品牌/卖家「Microsoft」一致或同属品牌家族"）、CSS/JS/csrfToken 剔除、按钮文本不进 bullets、void 栈不错位、demo 回归无损
- Docker exact 扫描（真实 LLM）：**aiReviewed=24**（20 代表 + 同组映射）+ **rewrite=llm**，findings 97→78（19 条误报被 not_violation 移除）
- 判决质量样例："卖家 VoltEdge 非 Apple 官方，Apple Style 属借势引流"（商家合理性生效）、"五点描述出现微信，诱导站外交易"（来源判断准确）
- 报告#1：rewrite 卡片前 hr 已生效（http://localhost:8080/js/report-detail.js 验证）
