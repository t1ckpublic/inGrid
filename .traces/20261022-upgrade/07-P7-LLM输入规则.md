# P7 — LLM 输入规则（Improvement.md §5）

日期：2026-10-22

## 完成内容

### 后端
- `app/pipeline/llm_rules.py`（新建）：`rule_matches`（platforms 精确匹配；markets 等值平台或子串命中 target/keyword/productName；categories 子串命中商品文本；languages 等值且未知不匹配；全空=通用）、`resolve_rules`（启用规则按 priority 升序+创建时间升序，kbIds 合并去重，promptHint 最多拼 3 条各 500 字；status: matched / no_applicable_rule / no_rules + 中文 reason）、`attach_to_task`（任务创建时快照到 `task["llmRules"]`，命中时注入 `settings["_kbIds"]` / `settings["_promptHint"]`）。
- **命名冲突修复**：初版误覆盖了已有 `app/pipeline/rules.py`（内置关键词规则引擎，review.py 依赖其 `scan_text`/`dedupe_findings`），恢复原文件并把新模块改名 `llm_rules.py`，engine.py 三处调用点同步改。
- **键名修复**：任务字典是驼峰 `ownerId`（原 `task["owner_id"]` KeyError 导致图片扫描 500）；db `_rule_from_row` 返回 `kbIds`/`promptHint`，llm_rules 读取处与 `_RULE_LIST_FIELDS` 统一为驼峰。
- `app/db.py`：`llm_rules` 表（id/owner_id/name/description/priority/enabled/platforms/markets/categories/languages/kb_ids JSON/prompt_hint/version/created_at/updated_at）+ CRUD；`update_rule` 自动 version+1；`list_rules` 按 priority,created_at 排序；`list_rules_all`（测试清理用）。
- `app/engine.py`：create_exact / create_search / create_images 三处在任务创建时解析并快照规则。
- `app/pipeline/llm.py`、`image_review.py`：rag.retrieve 传 `kb_ids=settings.get("_kbIds")`；llm_review 的 prompt hint 以 `【审查侧重（用户规则）】` 拼进 user 消息开头（经 sanitize_untrusted，不进 system）。
- `app/main.py` 规则 API：`GET/POST /api/rules`、`GET/PUT/DELETE /api/rules/{id}`、`POST /api/rules/{id}/duplicate`、`POST /api/rules/test`（内联规则或 ruleId + context 干跑，返回命中规则/知识库/提示，不执行扫描）；kbIds 逐一经 `kb_visible_to` 校验（不可见 422）；非属主一律 404；写操作全部 audit 留痕。

### 前端
- `pages/rules.html` + `js/rules.js`：规则表格（启用开关、优先级、名称/描述/侧重、条件徽章、绑定知识库名、版本）、新建/编辑弹窗（条件逗号输入、知识库 checkbox 多选、promptHint 文本域）、复制、删除（确认弹窗，提示历史快照不受影响）、测试弹窗（platform/language/target → 命中规则与将注入的 KB/侧重）。
- 其余 9 个页面导航批量加入 rules 链接（login.html 无导航除外）；i18n 补 ~45 条词条。
- `js/report-detail.js`：三个报告渲染器（exact/search/images）的任务信息区新增「LLM 输入规则」行——命中显示规则名+版本快照，未命中显示 reason（§5.2 安全默认的可见性要求）。

## 测试
- 新增 `tests/test_rules.py` 10 条：CRUD+版本递增、kbIds 越权 422、属主隔离 404、rule_matches 各条件、resolve 优先级排序与 kb 合并去重、no_rules 状态、任务快照在规则修改后不变/新任务用新版本、test 端点（内联+按 ID）。
- 全量 `pytest tests/ -q`：**136 passed**。
- `node --check`：rules.js / report-detail.js / i18n.js 通过。

## 遗留
- 无。导航顺序重组与 models 独立页在 P8 统一处理。
