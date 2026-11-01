# 20261101 — 界面间距修复（报告详情 / 人工复核 / 规则页）

## 需求

> 报告详情卡片间应当有间隔，现在部分没有间隔
> 板块头尾衔接太近了，比如页面源码审查发现板块和截图画面风险
>
> 复核页点立即复核之后 输入框标题和输入框整个部分 与其它标题和框离的太近了
> 比如复核结论部分与标签 逗号分隔部分
> 结论说明和备注输入框是可拖动的 但默认只有一行 可以默认框大一点 三四行
> 这两个输入框默认光标位置太靠上了
> 取消和保存复核按钮距离上面备注输入框的位置太近了，贴一起了
>
> 规则页的"还没有规则。在规则命中前，扫描使用默认配置。"距离上面的横线太近了

## 根因

| 现象 | 根因 |
|------|------|
| 报告详情部分卡片无间隔 | `#report-view` 是裸 `<div>`（无 `gap`）。exact/search 报告靠 `<hr class="hr">` 自带 `margin` 撑开距离；统一扫描 / 图片报告直接输出相邻的 `<section class="card">` / `<section class="stack">`，**没有任何间隔** |
| 板块头尾衔接太近（页面源码审查发现 ↔ 截图画面风险） | 同上：两者是 `#report-view` 的直接子元素，父级无 `gap` |
| 复核页字段与字段贴在一起 | `.review-editor` 是裸块容器，内部多个 `.field` 之间无间隔（`.field` 只定义了 label↔input 的 `gap`） |
| 结论说明 / 备注默认只有一行 | `<textarea rows="2">`；且用的是 `.input` 类（`padding: 0 …`，**纵向内边距为 0**）→ 光标贴在框顶 |
| 取消 / 保存按钮贴着备注框 | `.row-actions` 自身无 `margin-top`，父级也无 `gap` |
| 规则页空状态贴着横线 | `#rule-empty` 紧跟在 `<hr class="hr">` / 表格之后，无自身外边距 |

## 修复方式（均为样式层，无逻辑改动）

1. **`#report-view` 改为纵向 grid 并统一由 `gap` 提供间隔**，同时把作为分隔线的 `<hr>` 自身 `margin` 归零
   —— exact/search 与统一扫描/图片两类报告得到一致的卡片间隔。

   ```css
   #report-view { display: grid; gap: var(--space-4); align-content: start; }
   #report-view > .hr { margin: 0; }
   ```

2. **复核编辑器改为纵向 grid**，字段组之间 `var(--space-4)`、label↔输入框 `var(--space-3)`；
   两个 `<textarea>` 提到 4 行并补上纵向内边距（顺带 `resize: vertical`，避免横向拖拽破坏布局）。

   ```css
   .review-editor { display: grid; gap: var(--space-4); }
   .review-editor[hidden] { display: none; }
   .review-editor > .hr { margin: 0; }
   .review-editor .field { gap: var(--space-3); }
   .review-editor textarea { min-height: 5.5rem; padding: var(--space-3); resize: vertical; line-height: 1.6; }
   ```

   > `.review-editor[hidden]` 是必需的：作者样式里的 `display: grid` 会盖过浏览器默认的
   > `[hidden] { display: none }`，不显式兜住会让「收起」失效。

3. **规则页空状态加外边距**：`#rule-empty { margin-top: var(--space-4); }`

## 变更清单

| 文件 | 变更 |
|------|------|
| `UI/css/app.css` | 新增 `#report-view` 纵向 grid 间隔 + `#report-view > .hr { margin: 0 }` |
| `UI/pages/review.html` | 新增 `.review-editor` 系列样式（间隔 / 隐藏态 / 文本域高度与内边距） |
| `UI/js/review.js` | 复核编辑器的结论说明、备注 `<textarea>` `rows="2"` → `rows="4"` |
| `UI/pages/rules.html` | 新增 `#rule-empty { margin-top: var(--space-4) }` |

## 未改动（有意保留）

- `.field` 的全局定义（label↔input 间距）不变，仅复核编辑器内覆盖，避免影响表单页既有版式。
- `.row-actions` 全局样式不变：复核编辑器的按钮间距由父级 grid `gap` 提供。
- 生成式 HTML 报告（`Agent/scripts/render_html_report.py`）未改：本次反馈指向 Web 控制台的报告详情页。

## 验证

见 `验证记录.md`。
