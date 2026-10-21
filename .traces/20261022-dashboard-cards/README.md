# 20261022 — 仪表盘卡片显示优化

本轮为 **Dashboard（`UI/pages/dashboard.html`）卡片显示修复**：以「Token 用量卡片的虚线空状态没占满卡片」
为主诉，一并排查同一页面其它卡片的网格 / 溢出 / 配色问题。

> **追加需求（同日）**：活跃任务卡不用进度条，改用 `○—○—○…` 阶段圆点、圆点下方不带文字，
> 且卡片内不要出现横向滚动条。见下方「追加：活跃任务卡改为阶段圆点」一节。

> **追加需求 2（同日）**：Token 卡图表压住下方「总计消耗 / 模型名」；空状态图标与文字离太远；
> 卡片上的废话文案（「全部扫描类型」「后端真实计量」等）删除。见下方「追加 2：图表重叠 / 空状态间距 / 删废话」一节。

> **追加需求 3（同日）**：活跃任务卡内容横向溢出到卡片外；且阶段圆点全程灰色、看不到进度。
> 见下方「追加 3：圆点全灰 / 横向溢出」一节。

## 背景

用户反馈：仪表盘卡片显示有问题，主要是 Token 用量卡片的**虚线框没占满卡片**（只占上半段，下方留大片空白），
并请我顺带看看其它卡片有没有类似问题。

排查结论：问题出在**空状态（`.empty`，即虚线框）的尺寸参与方式**，而不是数据或图表逻辑：

```
.dash-grid-2 > .card { height: 28rem; display: flex; flex-direction: column; }   /* ≥1100px 固定高 */
#token-chart { flex: 1; min-height: 0; }                                        /* 图表区弹性填满 */

renderTokenCard() 无数据时 → #token-chart 内注入 <div class="empty" style="min-height:14rem">
                                 ↑ 只有 14rem 下限、没有 height，在 ~20rem 的可分配空间里只占上半段
```

即：**弹性容器给了空间，但虚线框自己没去要**。

## 完成清单

| 需求 | 实现 | 状态 |
|------|------|------|
| Token 用量卡片虚线框占满卡片 | 空状态 `height: 100%` 撑满弹性容器；汇总区为空时 `display:none` 不再留 12px 空档 | 完成 |
| 其它卡片同类问题 | 多列网格内的空状态跨整行；任务概览卡空状态同样撑满 | 完成 |
| 顺带发现的问题 | 模型汇总卡固定 5 列 / 模型名省略号失效 / 折线配色重复且含非法色值 | 完成 |
| 活跃任务卡去掉进度条，改 `○—○—○` 阶段圆点 | 圆点 + 可压缩连接线，圆点下无文字，进度百分比右对齐 | 完成 |
| 活跃任务卡不出现横向滚动条 | 圆点固定 0.5rem、连接线 `min-width: 0` 可压到 0；`#active-tasks` 显式 `overflow-x: hidden` | 完成 |
| 活跃任务卡内容横向压缩、不顶出卡片 | `.task-item` / `.cell-title` 补 `min-width: 0`；`.tag` 设 `flex: none` | 完成 |
| 阶段圆点显示真实进度（不再全程灰） | 状态判定由 `'done'` 改为后端的 `'completed'`；补 `failed` → 红 | 完成 |

## 一眼看懂改了什么

```
Token 用量卡片（无数据）
  改前： [标题 + 24h/7d/30d] ─────  [虚线框 14rem]  ← 下方大片空白
  改后： [标题 + 24h/7d/30d] ─────  [虚线框 height:100% 填满剩余空间]

顶部统计卡（加载中 / 无数据）
  改前： [虚线框] [ ] [ ] [ ]      ← 只占 4 列中的第 1 列
  改后： [虚线框 横跨整行]

模型汇总卡（模型数 ≠ 5）
  改前： 固定 5 列 → 末尾留空列或孤行；模型名过长把卡片撑破
  改后： auto-fit 自适应列数；模型名省略号截断

Token 折线（≥2 个模型）
  改前： chart-1/2 几乎同色（紫 vs 紫），无法分辨；fallback 第 5 位是 7 位非法 hex
  改后： chart-2 换红；fallback 全量修正

活跃任务（单条）
  改前： [标题 ………………………… 平台]
         [scan-id · 3 min ago]
         [▓▓▓▓▓▓░░░░░░░░░░░░]  45%          ← 进度条
         [███][███][░░░][░░░][░░░][░░░]      ← 8 段横条 + 每段下方一行阶段名
         [URL验证][页面发现][商品识别]…

  改后： [标题 ………………………… 平台]
         [scan-id · 3 min ago]
         ●——●——○——○——○——○——○——○   45%   ← 8 个圆点 + 连接线；无文字；可随卡片宽度压缩
```

## 关键决策

1. **空状态用 `height: 100%`，绝不加 `min-height`**：
   卡片在 ≥1100px 是固定 `28rem`，空状态一旦设 `min-height` 就可能在
   `#recent-tasks`（`overflow-y: auto`）里溢出、反而出现滚动条。
   与其"给下限"，不如"让容器说了算"。

2. **`#token-totals:empty { display: none; }`**：
   无模型数据时 `renderTokenTotals()` 把 `#token-totals` 置空，但 `.model-totals`
   自带 `margin-top: 0.75rem`，会在图表下方留一条 12px 空隙，虚线框贴不到卡片底部。
   用 `:empty` 让整块汇总区在无数据时彻底不占位（有数据时不受影响）。

3. **多列网格空状态用 `grid-column: 1 / -1` 而不是改列数**：
   数据回来后会恢复 2/3/4 列的真实布局，跨列只在空状态生效，不动常规栅格。

4. **模型汇总卡改 `repeat(auto-fit, minmax(7.5rem, 1fr))`**：
   模型数量由后端实际调用决定（1~N 个），固定列数必然在某个数量下出现空列或孤行。

5. **名称截断必须给"链路上每一层"加 `min-width: 0`**：
   省略号失效的典型原因是 flex/grid 子项默认 `min-width: auto`。
   本轮在 `.model-total`（网格项）、`.mt-name`（flex 容器）上补 `min-width: 0`，
   并新增 `.mt-text` 承载 `overflow: hidden; text-overflow: ellipsis`。

6. **`--chart-2` 由紫改红**：
   `rgb(89,56,255)` 与 `--chart-1` 的 `rgb(83,58,253)` 肉眼无法区分，双模型折线叠在一起看不出差别；
   改用设计源（`UI/colors_and_type.css`）里的红 `rgb(234,52,58)`。
   该 token 仅被 `dashboard.js` 消费（已 grep 全量 `UI/js/*.js` 确认），不影响其它页面。

7. **活跃任务：圆点尺寸固定、连接线可压缩**（追加需求）：
   轨道 = N 个 `flex: none` 的 0.5rem 圆点 + N−1 条 `flex: 1 1 auto; min-width: 0` 的连接线。
   卡片变窄时只有连接线收缩，圆点与 2px 间隙恒在，**在数学上不可能横向溢出**；
   8 个阶段在 ~257px 的右列里圆点共占 64px，剩下约 160px 均分给 7 条线（约 23px/条）。
   若沿用按比例 `flex: 1` 的横条，则必须靠 `min-width: 0` + 文字裁剪才能不出横向滚动 —— 现在的写法不需要。

8. **阶段名不删、改为 `title` 提示**：
   圆点下不再有文字（用户明确说可以不要），但阶段名本身是有用信息，挂到 `title` 属性上，
   鼠标悬停仍可看到；`ui.esc()` 会转义引号，可安全放进属性（`common.js:15`）。

9. **百分比保留在圆点行右端**：
   去掉的是"进度条"这个控件，进度数值仍有价值，且只占约 30px，不引入任何溢出风险。

10. **`#active-tasks` 显式 `overflow: hidden auto`**：
   CSS 规定一轴为 `auto` 时另一轴的 `visible` 会被计算成 `auto`，于是 `overflow-y: auto`
   实际等于两轴都可滚。显式写 `overflow-x: hidden` 才不会因为亚像素舍入冒出一条横向滚动条。

11. **图表用 `height: 100%` 而不是按 viewBox 反推高度**（追加 2）：
    `height: auto` + `width: 100%` 意味着渲染高度 = **当前**容器宽 × 存下来的 H/W。
    容器一变宽（折叠侧栏），高度就跟着长，而卡片高度是固定的 → 溢出压到汇总卡上。
    `height: 100%` 让 SVG 永远不超过自己的盒子（宽高比不符时按默认
    `preserveAspectRatio="xMidYMid meet"` 等比缩放居中，不留变形、不留溢出）。

12. **先渲染汇总卡、再量图表高度**（追加 2，重叠的直接原因）：
    原来 `renderTokenCard()` 最后才调 `renderTokenTotals()` —— 量高度时汇总区还是空的，
    量出来偏高；汇总卡一落位，图表就比容器高出约 60px，正好压住模型名与「总计消耗」。
    把 `renderTokenTotals()` 提到测量之前，量到的就是汇总卡占位后的真实可用高度。

13. **用 `ResizeObserver` 而不是 `window.resize` 兜住侧栏折叠**（追加 2）：
    折叠侧栏只切 `.app` 的 class（`common.js:187` → `app.css:993`），**不触发 `window.resize`**，
    但 `#token-chart` 确实变宽了。没有观察器时图表会一直用旧宽高比画。
    观察器里加了 rAF 合并 + 8px 阈值：尺寸没变不重绘，不会自激（窄屏下容器高度由内容决定，
    但 H_new = W × H_old / W = H_old，是稳定不动点）。

14. **空状态图标与文字贴在一起靠 `align-content: center`**（追加 2）：
    `.empty` 是 `display: grid` 两行（图标 + 文字）。上一轮给它加了 `height: 100%` 去撑满卡片后，
    剩余空间被 `align-content: normal`（= stretch）摊到两行上，图标被顶到上方、文字沉到下方，
    视觉上就是"离得特别远"。居中后既保留撑满，又让两者间距恒为 `--space-3`。
    这条写在 `app.css` 的公共组件里，全站空状态一起受益。

15. **删掉的文案只在"重复信息、不含信息"时删**：
    删的是 4 个统计卡副标题（全部扫描类型 / 流水线运行中 / 全部扫描合计 / 后端真实计量）
    与 Token 卡副标题（真实计量 · 统计 LLM 与视觉模型调用）—— 都只是把卡片标题换个说法重复一遍。
    保留的：
    - `Token consumption by model`（说明这张图在画什么）；
    - `Active Tasks / Running pipelines`、`Task Overview` 等的 `section-title`（描述维度，不是重复标题）；
    - 任务概览卡的 `badge`（Completed/Running…）—— 与上方 `meta` 文字重复，但它是**状态色的载体**，
      删掉会丢掉颜色语义，故保留，等用户明确要求再动。

16. **阶段状态必须对齐后端词汇表**（追加 3，「全程灰色」的根因）：
    后端 `Agent/app/engine.py:75 _set_stage()` 写入的取值是
    **`pending` / `running` / `completed` / `failed`**，没有 `'done'`。
    我上一轮按直觉写了 `st === 'done' ? 'done' : …`，于是 `completed` 落进 else 分支
    变成空串（= 待处理灰点）——**圆点永远不会变绿/变蓝**，表现就是"全程灰色、看不到进度"。
    全仓 grep `"done"` 于 `Agent/`：**零命中**，可从后端侧反证该字符串不存在。
    另外补上 `failed` → `.err`（`--state-error` 红）：原先失败阶段与"尚未开始"同样渲染成灰，
    属于误导性显示。

17. **`min-width: 0` 要沿着"grid 项 → flex 项 → 文本"逐层给**（追加 3，横向溢出的根因）：
    `#active-tasks` 是 `.stack`（`display: grid`），其网格项自动最小尺寸 = min-content；
    `.cell-title` 带 Tailwind `truncate`（`white-space: nowrap`），min-content 就等于**整串文字宽度**。
    于是标题按全宽撑开网格列 → 内容顶到卡片外，而 `#active-tasks` 的 `overflow-x: hidden`
    又把它裁掉，观感就是"右边超出去了、还被切了"。
    `truncate` 只给 `overflow/ellipsis/nowrap`，**不含 `min-width: 0`**，
    所以必须给 `.task-item`（grid 项）与 `.cell-title`（flex 项）各补一条。
    触发条件很常见：`taskLabel()` 会回退到 `r.target`，那是**一长串不可断行的 URL**。

18. **平台标签用 `flex: none` 而不是一起压缩**：
    压缩应当由标题吸收（超长时省略号），标签保持自身宽度；否则窄卡里标签会被压成
    "Ama…" 这种失去辨识度的样子。极端窄时给 `overflow: hidden` 裁掉，也不会顶破卡片。

## 未改动 / 说明

- **未加 `preserveAspectRatio="none"`**：让 SVG 撑满盒子即可，不需要靠非等比拉伸去凑。
  非等比缩放会把 y 轴数字和 x 轴时间字一起横向拉宽，比留一点居中留白难看。
  正常情况下 `ResizeObserver` 会重绘成与容器一致的宽高比，连留白都不会有。
- **`.dash-grid-half > .card` 仍为 `28rem`**：Issues 卡内容确实偏满（`#recent-issues` 只分到 ~4rem、
  需要内部滚动），但卡片内滚动是既定设计（`程序修改` 见此前评论「列表内部滚动 —— 不留空白」），
  且用户未反馈该处，本轮不动高度。
- **`UI/colors_and_type.css` 未同步**：该文件不被任何页面加载（页面只引 `../css/app.css`），
  其哈希记录在 `UI/validation-report.json`，沿用既往处理方式（不动）。
- **Agent 后端、扩展、构建配置未涉及**。

详见 `程序修改.md`、`验证记录.md`。
