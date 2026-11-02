# 20261103 — 反向 i18n：英文界面残留中文

## 需求

> 英文界面有些地方还是中文的，需要把 UI 中硬编码的中文文案改为「英文原文 + 字典翻译」模式。

上一轮（20261102-ui-i18n）解决「中文界面残留英文」，本轮解决反向问题：
所有用户可见的硬编码中文改为英文原文作 key，ZH 字典提供中文翻译，
en 模式直接显示 key（英文），zh 模式查表显示中文。

## 审计方法

1. JS：grep `'..."…中文…"...'`（排除 i18n.js 字典本身）定位动态渲染的硬编码中文；
2. HTML：grep 标签内容 / placeholder / aria-label / title 中的中文；
3. 另发现 8 个页面存在 `data-i18n="英文键">中文内容` 的不一致
   （运行时 apply() 会覆盖，zh/en 均正确，但静态内容与 key 不符，统一规范化）。

## 定位结果（英文界面显示中文的位置）

| 位置 | 现象 |
|------|------|
| projects.js / reports.js / common.js | 类型徽章「商品图片/统一扫描」、「审查不完整」、加载/操作失败提示 |
| search.js | 图片审查全部校验错误、状态提示、扩展状态徽章、快检等级标签等约 25 处 |
| report-detail.js | 逐图审查、覆盖声明卡、AI 综合总结、统一扫描分区等约 50 处 |
| settings.js / models.js | 保存/测试/加载/刷新失败 toast、视觉测试 confirm 等 |
| login.js | 登录失败提示；且 login.html 从未引入 i18n.js（data-i18n 不生效） |
| rules.js / kb.js | 示例占位文本含中文举例 |
| search.html | 扩展卡片、快检卡片、图片审查卡片正文全部中文未接线 |
| projects.html / reports.html | 任务类型筛选 label 与两个 option 未接线 |
| kb.html | 搜索框 placeholder 含中文 |
| 8 个页面 | data-i18n 元素内容为中文（admin/kb/models/rules/dashboard/review/settings） |

## 变更清单

| 文件 | 变更 |
|------|------|
| `UI/js/i18n.js` | ZH 字典新增约 130 条反向条目（`20261103 反向补全` 段），含冒号前缀整体作 key；另更新 3 条旧键去除中文示例 |
| `UI/js/*.js` ×10 | 动态中文文案全部改走 `t('English source')`（common/projects/reports/report-detail/search/settings/models/login/kb/rules） |
| `UI/pages/*.html` ×6 | search/login/projects/reports/kb 接线与英文规范化；login.html 补引 i18n.js |
| `UI/pages/*.html` ×6 | admin/models/rules/dashboard/review/settings 的 data-i18n 元素内容规范化为英文原文 |
| `UI/tests/image-review.test.js` | harness 加载真实 i18n 字典并固定 zh，断言中文输出即校验字典条目 |

## 关键约定

- 拼接式文案：带冒号前缀整体作 key（`'Save failed: ': '保存失败：'`），
  保持 zh 全角、en 半角的原有排版；含数量的句子拆前后两段 key。
- `data-i18n` 属性值内 `"` 用 `&quot;`、换行用 `&#10;`、`&` 用 `&amp;` 转义，
  浏览器解析时还原，与字典 key 精确匹配。
- common.js 导航 `keys` 字段的中文是全局搜索关键词，不动；注释中的中文不动。

## 生效方式

纯前端静态资源，刷新页面即生效（无需重建后端容器）。

## 已知边界（如实说明）

- settings.html `<option value="zh">中文</option>`：语言名，按惯例保留。
- search.html 快检占位提示含 `最好用第一名…`：示例文案本身即多语言违规样例，刻意保留。
- 后端返回的数据文案（如覆盖声明 path、错误 detail）不在前端 i18n 范围。
- i18n.js 字典存在既有重复 key `'reports'`（两处值相同，后者生效），本次未清理。

## 验证

见 `验证记录.md`。
