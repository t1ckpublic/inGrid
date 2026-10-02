# 修改留痕 · 2026-10-02 · Improvement.md 落地

对应需求文档：`Improvement.md`（扫描 4 项 / 报告 1 项 / 设置 2 项）。

## 目录

| 文件 | 内容 |
|------|------|
| [agent提示词修改.md](./agent提示词修改.md) | LLM 判决 prompt、LLM 改写 prompt 的新增与原则 |
| [程序修改.md](./程序修改.md) | 平台结构提取、OCR 预过滤、敏感词复核管线、搜索发现链 |
| [功能新增.md](./功能新增.md) | AI 审核修改意见、设置自动保存、中英文语言设置 |
| [验证记录.md](./验证记录.md) | 冒烟测试与 Docker 端到端验证结果 |

## 需求 → 实现对照

| Improvement.md 条目 | 实现 |
|---|---|
| 扫描#1 平台实际网页结构 | `fetch.py` PLATFORM_PROFILES（Amazon/eBay/Walmart/Shopee/Lazada/Temu/Shopify 专属 id/class 选择器）+ 内容区域限定 + `discover.py` 平台搜索页结构解析 |
| 扫描#2 OCR 前图片过滤 | URL 噪声过滤（图标/精灵图/占位）+ ≥2KB 文件过滤 + `passes_ocr_prefilter` 尺寸过滤（≥250×150）+ 无文字 OCR 块服务端剔除 |
| 扫描#3 敏感词 AI 审核 | 三级管线：① 规则初筛（含 `match` 命中词）→ ② 自有品牌确定性降级（品牌一致 / 标题相邻产品线）→ ③ LLM 逐条判决（来源/语境/商家合理性） |
| 扫描#4 LLM 判决而非关键词匹配 | `llm.adjudicate_findings`：候选命中 + 原文 + 品牌上下文 → violation/not_violation/uncertain；阶段改名 "AI compliance analysis" |
| 报告#1 Report Detail 底部 AI 修改意见 | `rewrite.py`（LLM 优先 / 规则删除兜底）→ `product.rewrite` 落库 → Report Detail 底部 "AI 审核修改意见" 卡片 + HTML 报告 rewrite 段 |
| 设置#1 自动保存 | settings.js：编辑后 700ms 防抖自动保存 + `pagehide/beforeunload` keepalive 兜底 + "Auto-saved HH:MM" 提示 |
| 设置#2 语言设置（中/英） | `js/i18n.js`（英文 key → 中文字典）+ 4 页 `data-i18n`/`data-i18n-ph` 属性 + 服务端 `settings.ui.language` 持久化 + 切换即时生效 |
| 大体#2 工作留痕 | 本目录 |

## 误报案例对照（Improvement.md 举例）

| 案例 | 修复机制 |
|---|---|
| Galaxy @ Samsung 旗舰店 | 自有品牌降级：品牌名与命中词标题相邻（词距 ≤3）→ Info + "品牌方/产品线正当使用"；LLM 复核兜底 |
| 电话 @ 亚马逊页面模板文案 | `fetch.py` chrome 短语整句过滤（"免费的产品支持/实时电话聊天/制造商联系信息"）+ page_text 限定商品内容区域；LLM 来源判断兜底 |
| Amazon @ Amazon Export Sales 条款 | chrome 短语过滤（"Amazon Export Sales"）+ LLM 来源判断兜底 |
