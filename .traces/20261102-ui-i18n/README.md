# 20261102 — 优化 i18n：中文界面残留英文

## 需求

> 对于UI方面 中文界面有些地方还是英文的
> 优化i18n

## 审计方法

机制：`UI/js/i18n.js` 以英文原文为 key 的 ZH 字典（536 条），
HTML 用 `data-i18n` / `data-i18n-ph` 接线，JS 动态字符串走 `CP.i18n.t()`。
写脚本机械扫描三类缺陷：

1. `data-i18n` 属性值不在字典（t() 找不到 key 时原样显示英文）；
2. HTML 可见英文文本未接线；
3. JS 中 `t()` 调用的 key 不在字典。

## 定位结果（中文界面显示英文的位置）

| 位置 | 现象 | 根因 |
|------|------|------|
| settings.html API Tokens 卡片 | 眉标与标题均显示英文 | 眉标未接线；标题 `data-i18n="API Tokens"` 但字典缺该 key |
| search.html 扩展卡片 / 图片审查卡片 | 眉标 "Browser Extension" / "Image Review" | 未接线 |
| search.html 快检文本框 | 占位提示为英文 | 未接 `data-i18n-ph` |
| rules.html 规则列表按钮 | Test / Duplicate / Close 显示英文 | rules.js 已走 t()，但字典缺这三个 key |
| 全部 12 个页面 | 浏览器标签页标题 "X · inGrid" 英文 | `<title>` 未接线（apply() 的 querySelectorAll 覆盖 head，可直接接线） |

## 变更清单

| 文件 | 变更 |
|------|------|
| `UI/js/i18n.js` | ZH 字典新增 19 条：API Tokens / Browser Extension / Image Review / Test / Duplicate / Close / 快检占位提示 / 12 个页标题（保留 `· inGrid` 品牌后缀） |
| `UI/pages/settings.html` | API Tokens 眉标接 `data-i18n`；标题文案统一为 "API Tokens"（原 "API Token" 与 key 不一致） |
| `UI/pages/search.html` | 两个眉标接 `data-i18n`；快检 textarea 接 `data-i18n-ph` |
| 12 个页面 HTML | `<title>` 接 `data-i18n`（整串 "X · inGrid" 为 key） |

## 生效方式

纯前端静态资源，刷新页面即生效（无需重建后端容器）。

## 已知边界（如实说明）

反向问题（英文界面显示中文）不在本次范围：search.html 扩展卡片/图片卡片正文、
report-detail.js / projects.js / models.js 等动态渲染存在大量硬编码中文，
需要一轮独立的「中文文案英文化」改造（量大，建议单独立项）。
品牌名 `inGrid`、语言选项名 "English" 按惯例保留英文。

## 验证

见 `验证记录.md`。
