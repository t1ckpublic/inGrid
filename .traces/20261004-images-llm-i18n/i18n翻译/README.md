# i18n 界面中文化

## 问题
设置页与多个动态渲染内容存在大量英文未翻译。

## 修复范围

### 1. 字典扩充（`UI/js/i18n.js`）
`ZH` 字典从约 40 个 key 扩充到 190+ 个，覆盖：
- sidebar / topbar 导航
- 扫描页（精确 / 搜索 / 快速审查 / 实时进度）
- 报告列表页（表头 / 筛选 / 空态 / 删除）
- 报告详情页（商品信息 / OCR / 修订建议 / 严重度统计 / 商品详情子视图）
- 设置页（Preferences / LLM / OCR / Agent / Scanner 全部字段）
- 状态 / 严重程度 / 风险 / 相对时间 / 时长
- 扫描流水线 8 个阶段名（后端返回英文 → 前端映射中文）

### 2. 控制器 `t()` 化（`UI/js/*.js`）
各页面控制器新增局部 helper，动态文案全部走 `window.CP.i18n.t`：

```javascript
function t(k) {
  var i18n = window.CP.i18n;
  return (i18n && i18n.t) ? i18n.t(k) : k;
}
```

涉及文件：
- `UI/js/common.js` — statusBadge / sevBadge / riskBadge / fmtAgo / fmtDuration / 主题按钮
- `UI/js/search.js` — 阶段渲染 / 队列 / 精确 / 搜索 / 审查 / toast
- `UI/js/reports.js` — 表头 / 空态 / 删除 / 计数
- `UI/js/report-detail.js` — 商品信息 / OCR / 修订建议 / 商品详情子视图
- `UI/js/settings.js` — 状态 / 自动保存 / 测试连接

### 3. 静态 HTML 补 `data-i18n`（`UI/pages/*.html`）
- `settings.html` — 全部卡片标题 / 描述 / 字段标签 / 按钮（49 处 `data-i18n`）
- `reports.html` — 筛选下拉选项
- `search.html` — 快速审查区域
- `report-detail.html` — 商品详情子视图

### 4. 变量遮蔽冲突修复
新增 translator `t` 与多处局部变量同名，已逐一改名避免遮蔽：
- `search.js`：`renderExact` 中 `var t = status.target` → `var target = status.target`
- `reports.js`：`typeBadge(t)` 参数 → `typeBadge(type)`
- `report-detail.js`：`var t = detail.task` → `var task = detail.task`

`grep "var t =" UI/js/` 已确认无残留冲突。
