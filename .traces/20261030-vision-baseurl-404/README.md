# 20261030 — 视觉模型测试连接 404（Base URL 被重复拼接路径）

## 用户反馈

> 大模型里面视觉模型配置有问题，配置好测试连通性显示 404。而我在其它 AI 工具同样的配置信息是可以通过的。
> `VISION:失败：Provide… credentials may be unavailable (251ms)`
> `https://api.siliconflow.cn/v1/chat/completions` / `Pro/moonshotai/Kimi-K2.6`

## 根因

**用户按「完整接口地址」的习惯填写 Base URL，而我们的代码又在后面拼了一次 `/chat/completions`。**

各家 AI 工具对「Base URL」这一栏的约定并不统一：

| 工具 | 该栏要求填写 | 谁负责拼 `/chat/completions` |
|------|--------------|------------------------------|
| Lobe Chat / Cherry Studio | `https://host/v1` | 工具自己拼 |
| Trae 等 | `https://host/v1/chat/completions`（整栏即最终地址） | 不拼 |

我们的实现站在前者一侧（`Agent/app/pipeline/llm.py`）：

```python
base = (settings.get("llm", {}).get("baseUrl") or "").rstrip("/")
return f"{base}{path}"          # path = "/chat/completions"
```

于是用户填 `https://api.siliconflow.cn/v1/chat/completions` 时，实际请求变成：

```
POST https://api.siliconflow.cn/v1/chat/completions/chat/completions   → 404
```

**与「模型 ID 写错」的区别（已查证）**：硅基流动对"模型不存在"返回的是
**HTTP 400 + code 20012**（`Model does not exist. Please check it carefully.`）；
其官方排错表把 **HTTP 404 明确归因于 "The base URL contains an incorrect path"**。
所以用户看到的 404 是路径问题，不是凭据问题 —— 这也解释了为什么
「同样的配置在其它工具里能通」。

**次生问题**：404 被 `safe_error()` 统一报成
`Provider returned HTTP 404; image support or credentials may be unavailable`，
把"路径写重了"误导成"凭据或图片能力不可用"，用户完全无从排查。

## 影响面

- 视觉模型、文本模型**共用** `_endpoint()`，所以填完整地址时两者都会 404
  （文本模型 `test_connection` 走 `GET {base}/models`，同样被拼重）。
- 正式审查（`chat`）也走同一构造函数，即**填完整地址会导致整个模型审查链路失败**，
  不只是"测试连接"按钮。

## 修复

1. **`Agent/app/pipeline/llm.py`** 新增 `normalize_base_url()`，剥离用户已写全的端点后缀
   （`/chat/completions`、`/completions`、`/models`），`_endpoint()` 改用它。
   两种写法现在都可用。
2. **`Agent/app/pipeline/image_review.py`** 新增 `test_error_message()`，仅用于
   「测试连接」这一用户主动触发的诊断场景，把 404 / 400 / 401 / 403 / 429 翻译成
   可操作的排查方向。正式审查路径仍用原 `safe_error()`（保持"绝不暴露服务商响应体"
  的安全约束），两者互不影响，提示中也不含请求 URL 与密钥。

## 关键决策

- **兼容而不是二选一**：只支持 `/v1` 会继续坑到按 Trae 习惯填写的用户；
  只支持完整地址则会坑到按 Lobe 习惯填写的用户。服务端兼容两种成本极低。
- **只剥离"我们本来就会拼上去"的那几个后缀**：不做通用 URL 归一化，
  避免把用户真实的自定义路径（如网关前缀 `/openai/v1`）误伤。
- **提示分级**：诊断类接口可以给具体指引；正式审查的对外错误信息维持模糊，
  不能因为调试方便就泄露服务商响应体。

## 完成清单

| 项 | 实现 | 状态 |
|----|------|------|
| 完整地址（Trae 习惯）不再 404 | `normalize_base_url` 剥离后缀 | 完成 |
| `/v1`（Lobe 习惯）继续可用 | 同上（无后缀时原样返回） | 完成 |
| 视觉 + 文本 + 正式审查统一受益 | 都经由 `_endpoint()` | 完成 |
| 404/400 给出可操作提示 | `test_error_message()` | 完成 |
| 不泄露服务商响应体/URL/密钥 | 仅状态码映射，测试已断言 | 完成 |

## 验证

- `python -m pytest -q`（`Agent/`）→ **142 passed**（新增 2 例）
- `bun UI/tests/image-review.test.js` → **14 passed**
- 真实本地 HTTP 服务端端到端对照（见 `验证记录.md`）：
  - 修复前逻辑 → 实际请求 `/v1/chat/completions/chat/completions` → 404；
  - 修复后逻辑 → 完整地址与 `/v1` 两种写法**都只请求一次** `/v1/chat/completions` → 200。

详见 `验证记录.md`。
