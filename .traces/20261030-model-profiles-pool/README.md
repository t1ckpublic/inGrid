# 20261030 — 大模型配置：同类型多配置 + 轮询故障转移

## 用户反馈

> 关于大模型配置，用户可能同一种类型同时配置多个大模型。
> 大模型页可以搞成这种的：`https://artex-demo-ruoji6.vercel.app/system/llm`
> 它这个实现方式可以参考仓库 `https://github.com/TICK077/ARTEX`

## 目标

把「大模型」页从**每类型单一配置**升级为**同类型多配置**：同一类型可保存 N 条端点，
按优先级轮询并在失败时**自动故障转移**，失败到阈值的配置**熔断冷却**、可**手动恢复**。

参考 ARTEX 的 `PoolSheet` / `ProfileSheet` / `healthOf` 交互：
卡片列表 + 弹窗编辑 + 健康度徽标。

## 已确认的关键决策（AskUserQuestion）

| 决策项 | 结论 |
|--------|------|
| 多配置范围 | **多配置 + 轮询故障转移**（含熔断 / 冷却 / 手动恢复） |
| 运行参数 | **基础四项 + 运行参数**（`timeout`、`retries`） |
| 适用类型 | **LLM / 视觉 / OCR 都支持** |
| OCR 处理 | **真实接入远程 OCR**（新增「OpenAI 兼容远程 OCR」引擎，与内置 RapidOCR 并存） |

## 设计要点

### 1. 数据模型：扁平字段保留为「激活配置的展开视图」

新增三个设置字段，同时**保留** `settings.llm / vision / ocr` 扁平字段：

```jsonc
{
  "llmProfiles":  { "llm": [/*profile*/], "vision": [...], "ocr": [...] },
  "activeProfile": { "llm": "PRF-xxx", "vision": "", "ocr": "" },
  "modelPool":    { "enabled": false },
  // 以下恒等于 activeProfile 指向那条 profile 的展开，供既有消费方直接读取
  "llm":    { "profileId": "PRF-xxx", "provider": "", "apiKey": "", "baseUrl": "", "model": "", "timeout": 120, "retries": 2 },
  "vision": { ... }, "ocr": { ... }
}
```

单条 profile 字段：

```jsonc
{ "id", "name", "provider", "apiKey", "baseUrl", "model",
  "timeout", "retries", "priority", "enabled" }
```

**收益**：`llm.chat()`、`review.py`、`image_review.py` 的**调用签名完全不变**，
故障转移集中在 `llm.chat()` / `ocr.ocr_image()` 内部完成，改造面最小、回归风险最低。

### 2. 池关闭 = 改造前行为（默认安全）

`modelPool.enabled` 默认 `false`。关闭时 `model_pool.candidates()` **只返回当前激活配置**，
行为与改造前逐字节一致 —— 既保证既有 142 个后端用例全绿，也让升级后的默认体验不变，
用户主动开启才会启用轮询。

### 3. 熔断 / 冷却 / 半开 / 手动恢复

- **顺序**：`(是否熔断, priority 升序, 保存顺序)` —— 熔断者排到队尾但仍会兜底尝试；
- **熔断**：连续失败 `MAX_FAILS = 3` 次即进入冷却 `COOLDOWN_SECS = 60s`；
- **半开**：冷却到期，下次取候选时自动清零失败计数并重新参与（无需人工干预）；
- **手动恢复**：UI「重置」→ `POST /api/settings/pool/reset`；
- **状态不落库**：运行时状态只存进程内存，重启即清零，避免陈旧状态误导排查。

### 4. 远程 OCR 真实接入（不是占位配置）

`ocr` 段落支持两条路径：`provider` 为内置引擎时走进程内 RapidOCR，否则当
`baseUrl + model` 齐备时走 **OpenAI 兼容 chat-completions 的图片输入**，把整图交给
视觉模型逐字输出文字。两条路径同属 `ocr` 池，可互为故障转移。
满足 Improvement.md §6.3「不虚构尚未接入的 OCR 引擎」与 §8.2「新增配置必须真实影响业务流程」。

## 完成清单

| 项 | 实现 | 状态 |
|----|------|------|
| 同类型多配置数据模型 + 旧数据自动迁移 | `db.py` `_normalize_profiles` / `_apply_active_profile` | 完成 |
| 环境变量只补空字段、不覆盖用户选择 | `db._fill_env_profiles` | 完成 |
| 池轮询 / 熔断 / 冷却 / 半开 / 手动恢复 | `pipeline/model_pool.py` | 完成 |
| LLM 故障转移 | `llm.chat()` 逐条尝试 + `chat_once()` | 完成 |
| 视觉链路故障转移 | `image_review` 传完整 settings + `section` | 完成 |
| OCR 远程引擎 + 故障转移 | `ocr.ocr_image()` / `_remote_ocr` | 完成 |
| 按 profile 逐条脱敏 / 回填 | `main._masked_settings` / `_unmerge_secrets` / `_stored_profile` | 完成 |
| 测试连接支持 `profileId`、OCR 分本地/远程 | `POST /api/settings/test` | 完成 |
| 模型列表、池状态、手动恢复接口 | `/api/settings/models`、`/pool`、`/pool/reset` | 完成 |
| 前端卡片列表 + 弹窗编辑 + 池开关 + 健康度 | `UI/js/models.js`、`pages/models.html` | 完成 |
| 回归测试 | `Agent/tests/test_model_pool.py`（新增 18 例）、前端用例重写 | 完成 |

## 验证

- `cd Agent && python -m pytest -q` → **160 passed**（142 既有 + 18 新增）
- `node UI/tests/image-review.test.js` → **14 passed**

详见 `验证记录.md`。
