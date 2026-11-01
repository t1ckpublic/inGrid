# 20261101 — 顶栏全局搜索（快捷跳转 + 跨模块检索）

## 需求

> 页面最上方的搜索审查记录，让它不止搜索这个，变成全局搜索，参考 `https://artex-demo.mhtsec.com/` 的搜索框
> 让它能快捷跳转之类的

原来顶栏的输入框（`#global-search`，占位文案「搜索审查记录」）在各个页面里都没有绑定任何行为——
它只是装饰。本次把它改造成一个真正的全局搜索：**输入即出结果，↑↓ 选择、Enter 打开、Esc 关闭**，
结果按分组呈现，选中即跳转目标页面（可携带深链参数定位到具体条目）。

## 设计

### 结果分组与数据来源

| 分组 | 数据来源 | 打开方式 |
|------|----------|----------|
| 快捷跳转（Jump to page） | 前端静态页面清单 `GSEARCH_PAGES`（10 项，含中英同义词） | 直接跳对应页面 |
| 项目与报告（Projects & Reports） | `window.CP.reportService.getReports()` | `report-detail.html?id=<id>` |
| 知识库（Knowledge bases） | `GET /api/kb` | `kb.html?kb=<id>` |
| 规则（Rules） | `GET /api/rules` | `rules.html?rule=<id>` |

> **去重依据**：后端 `GET /api/scans` 与 `GET /api/reports` 都返回 `[_summary(rec) ...]`，
> 是同一份记录。因此全局搜索只调用一次 `getReports()`，避免同一任务在结果里出现两次。

### 关键设计点

1. **静态清单即时可用，远程数据懒加载一次并缓存**
   —— 打开面板时并行拉取 reports / kb / rules，之后全部为本地字符串过滤，输入零延迟。
2. **多关键词「与」匹配**：按空格分词，要求每个词都在候选文本里出现（`gsearchHit`）。
3. **重叠区间合并高亮**：`gsearchMark` 先收集全部命中区间 → 排序 → 合并重叠 → 再切分输出 `<mark>`，
   避免出现 `<mark><mark>` 这种嵌套标签（例如搜 `report repo` 命中同一个 `Reports` 时）。
4. **键盘与快捷键**：↑↓ 选择、Enter 打开、Esc 关闭；`⌘/Ctrl + K` 或 `/` 聚焦输入框
   （在 `input` / `textarea` / `select` / `contenteditable` 内不劫持 `/`）。
5. **点击用 `mousedown` 而非 `click`**：`blur` 会先于 `click` 触发并关闭面板，导致点击落空。
6. **权限一致**：`Admin` 页面项与侧栏 `.nav-link[data-nav-key="admin"]` 的 `hidden` 状态联动，
   非管理员（或未登录）搜不到该入口；后端仍有 `require_admin` 硬校验。
7. **保留旧行为**：页面内存在 `#q`（报告列表的筛选框）时，未选中结果按 Enter 仍驱动页内筛选；
   其它页面则跳到 `reports.html?q=<关键词>`。
8. **深链定位**：`rules.html?rule=<id>` 定位并短暂高亮该行（`row-focus`，约 2.6s 后淡出）；
   `kb.html?kb=<id>` 优先选中该知识库。

## 变更清单

| 文件 | 变更 |
|------|------|
| `UI/js/common.js` | 新增全局搜索实现（常量 / 纯函数 / `initGlobalSearch`），替换原空实现 |
| `UI/css/app.css` | 新增 `.topbar-search` 无边框态、`.search-hint`、`.gsearch*` 面板样式、`tr.row-focus` |
| `UI/js/i18n.js` | 移除 `'Search review records'`，新增全局搜索词条（分组名 / 提示 / 键位说明） |
| `UI/js/rules.js` | 行加 `data-rule`；`?rule=` 深链定位 + `row-focus` 高亮 |
| `UI/js/kb.js` | 支持 `?kb=` 深链，优先选中目标知识库 |
| `UI/pages/*.html`（11 个） | 顶栏搜索框占位文案 → `Search or jump to…` |
| `UI/tests/global-search.test.js` | 新增 12 例前端测试（本次新建） |

## 验证

见 `验证记录.md`。
