# 20261031 — 图片直送扫描「检测覆盖不完整」

## 需求

> 现在图片直送扫描会有检测警告
> IMG-1/2/3：文字上下文 — Invalid model JSON or evidence; review incomplete
> IMG-1/2：独立视觉 — Invalid model JSON or evidence; review incomplete
> （同时「商品描述：文字上下文」「IMG-3：独立视觉」显示已完成）

## 现象与机制

扫描任务本身**成功了**（`status=completed`），但报告的「检测覆盖声明」写
**不完整，不能判定通过**。原因在 [image_review.coverage](../../Agent/app/pipeline/image_review.py)：

```
complete = 全部 OCR/视觉步骤 completed 且 文字上下文步骤 ∈ {completed, not_needed}
```

图片审查是**失败即封闭**的：每一步模型调用若不能产出**严格符合 JSON 契约**的结果，
该步就被记为 `failed`，`complete` 因此为 False，缺的那几步以
`Invalid model JSON or evidence; review incomplete` 列进「检查警告」。

也就是说：这**不是**扫描失败，而是**若干次模型作答没被解析函数接受**。

## 根因分析

`parse_issues` 是最严格的解析器：顶层必须恰好 `{"issues":[...]}`、每条 issue 七个字段
一字不差、`severity/category` 必须是枚举值、文本超长即整体拒绝。任何一处不符 →
**整条响应作废**（绝不静默当成“无问题”）。观测到的规律是：

- 返回 `{"issues":[]}`（模型没发现问题）→ **completed**（商品描述、IMG-3 独立视觉）；
- 模型**真的写出了问题**（输出更长）→ **全部被拒**。

长输出被拒最可能的两个原因：

1. **额度被截断**：`_model_chat` 一直用 `max_tokens=4096`。推理型模型的
   `reasoning` 与 `content` **共享**这一额度（[llm.py](../../Agent/app/pipeline/llm.py)
   的 `adjudicate`/`rewrite` 早就因此改用 8192 并写了注释），推理一多，JSON 就在
   中途被切断 → 解析必然失败。输出越长（即发现问题越多）越容易踩到，正好对应上面的规律。
2. **模型给 JSON 套了包装**：` ```json … ``` ` 代码块或前后说明文字，严格解析直接判为
   “Invalid JSON”。

## 修复

1. **额度提到 8192**：新增 `MODEL_MAX_TOKENS = 8192`，`_model_chat` 使用它 ——
   与 `llm.adjudicate/rewrite` 对齐，避免推理模型把 JSON 截断。
2. **只放宽「呈现」**：新增 `_unwrap_json()`，剥掉 ``` 代码块与 JSON 前后的说明文字，
   抽出的子串**仍走 `_strict_json`**（重复键、NaN/Infinity 照旧拒绝），字段校验一条不减。
3. **补服务端留痕**：模型输出被拒时把原文（截断 300 字）记进 Agent 日志，
   下次若仍出现可精确区分“截断 / 代码块包装 / 字段越界”。

**未改变**的语义（有意保留）：无法解析、类型错误、缺字段、imageId 不匹配、
severity/category 非法、顶层多余键、重复键、NaN/Infinity —— 依旧整体拒绝并记为 failed。

## 变更清单

| 文件 | 变更 |
|------|------|
| `Agent/app/pipeline/image_review.py` | `MODEL_MAX_TOKENS=8192`；`_unwrap_json()`；`model_review` 失败时记日志 |
| `Agent/tests/test_images_security.py` | 新增「包装剥除但语义仍严格」用例；`max_tokens` 回归断言；把「代码块」从必须失败列表移出 |

## 验证

见 `验证记录.md`：Agent `160 passed`。
