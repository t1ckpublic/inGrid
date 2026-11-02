# 20261102 — 审查结果语言匹配 UI 界面语言

## 需求

> 部分审查结果是英文的
> 应当匹配当前UI界面的语言 看看是应从提示词着手 还是增加一个系统的语言提示词

## 方案决策

选定**系统级语言指令**（而非逐个提示词硬编码中文）：

- UI 界面语言本就存于服务端 `settings.ui.language`（`zh` / `en`），
  前端 `UI/js/i18n.js` 从服务端读取并缓存——后端可直接读取同一字段，
  无需前端额外传参，也不会出现「界面一种语言、报告另一种语言」的分叉。
- 新增单点 helper `llm.output_language(settings)`，统一注入全部
  **产出用户可见文本**的提示词，共五处。
- 取值规则与前端严格对齐：`language === 'zh'` → 中文；其余（含未设置）→ English
  （前端 `i18n.js` 与 settings 页默认值均为 `en`）。

## 根因

五处产出用户可见文本的系统提示词中：

- `llm._SYSTEM`（页面文字审查）、`llm._ADJUDICATE_SYSTEM`（敏感词复核）、
  `llm._REWRITE_SYSTEM`（合规改写）、`synthesis._SYSTEM`（综合总结）
  在 JSON 字段说明里硬编码中文（如「问题说明」），模型随提示词氛围多输出中文；
- `image_review._system`（图片视觉/文字审查）整条是**英文提示词**，
  模型随之输出英文的 problem / recommendation——这是「部分结果是英文」的主因。

没有任何一处参考用户的界面语言设置。

## 变更清单

| 文件 | 变更 |
|------|------|
| `Agent/app/pipeline/llm.py` | 新增 `output_language(settings)`；`_SYSTEM` / `_ADJUDICATE_SYSTEM` / `_REWRITE_SYSTEM` 三个常量改为 `_system(lang)` / `_adjudicate_system(lang)` / `_rewrite_system(lang)` 函数，JSON 字段说明中的语言随参数注入；三个调用点（llm_review / adjudicate_findings / rewrite_listing）传 `output_language(settings)` |
| `Agent/app/pipeline/image_review.py` | `_system(...)` 新增 `lang` 参数，追加 `Write every free-text field ... in {lang}.` 指令；`model_review` 调用点传 `llm.output_language(settings)` |
| `Agent/app/pipeline/synthesis.py` | `_SYSTEM` 常量改 `_system(lang)` 函数；`summarize` 调用点传 `llm.output_language(settings)` |
| `Agent/tests/test_ai_security.py` | 常量改函数后同步更新既有断言；新增 `test_output_language_follows_ui_language_setting`：断言映射规则（zh→中文，en/缺省→English）及五处提示词随语言切换 |

## 生效方式

后端改动需重建容器：`docker compose up -d --build`。
仅对重建后**新跑**的扫描生效；历史报告是已落库文本，不会回填。

## 验证

见 `验证记录.md`。
