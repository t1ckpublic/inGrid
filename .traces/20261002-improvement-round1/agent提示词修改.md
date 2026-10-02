# Agent 提示词修改

位置：`Agent/app/pipeline/llm.py`（LLM 提示词层，即运行时审查 Agent 的"提示词"）

## 新增 1：敏感词 AI 复核 prompt（`_ADJUDICATE_SYSTEM`）

**目的**：规则引擎只做初筛，最终是否违规由 LLM 结合上下文判决（Improvement.md 扫描#3/#4）。

四条判决原则写入 system prompt：

1. **来源判断** —— 命中词来自网页模板/导航/页脚/平台客服文案（如亚马逊产品支持说明、Amazon Export Sales 条款）而非商品本身内容 → `not_violation`
2. **商家合理性** —— 命中词与商品自有品牌/制造商一致（Samsung 官方店卖 Galaxy、Apple 官方店卖 AirPods）属正当品牌使用 → `not_violation`；仅借用他人品牌引流（兼容/同款/仿品暗示）才判 `violation`
3. **语境判断** —— 同一词不同语境（Apple 水果 vs 苹果公司、color cure 固色工艺 vs 医疗声称）
4. **不确定原则** —— 拿不准判 `uncertain`，不放行不误杀

**输入**：平台、商品品牌、商品标题、按来源字段分组的原文（截断）、候选命中清单（id/命中词/类别/来源字段/原文片段）+ RAG 法规知识片段（BM25 top-4）。
**输出契约**：`{"reviews":[{"id","verdict","severity","reason","description","recommendation"}]}`，容错提取 JSON。

**应用方式**（`review.py:_apply_verdicts`）：
- `not_violation` → 从 findings 移除（消除误报）
- `violation` → 按 LLM 调整 severity，description/recommendation 用上下文重写（不再是"命中敏感词库"式模板话术），记录 `aiReviewed/aiReason`
- `uncertain` → 保留并标记 `Needs review`

## 新增 2：AI 合规改写 prompt（`_REWRITE_SYSTEM`）

**目的**：为 Report Detail 底部的"AI 审核修改意见"生成可直接替换上架的合规文案（Improvement.md 报告#1）。

要求：保留卖点与参数，删除/替换全部违规表述（绝对化用语、医疗声称、他人品牌词、促销价格、联系方式、评论引导），多语种文案保持原语种。

**输入**：原始标题/五点/描述 + 审查发现的问题清单（问题/原文片段/建议）+ RAG 法规知识片段。
**输出契约**：`{"title","bullets":[],"description","notes":[]}`（notes 为每处关键修改说明）。

## 既有 prompt 保留

- `_SYSTEM`（LLM 补充审查）：四维度自由发现，输出 issues JSON。未改动，继续用于规则之外的上下文风险补充。

## 降级约定

所有 prompt 路径均在未配置 `llm.apiKey/baseUrl` 时静默跳过：
- 复核跳过 → 保留规则初筛结果（自有品牌确定性降级仍生效）
- 改写跳过 → `rewrite.py` 走确定性删除（只删不改写，notes 明示局限）
