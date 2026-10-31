# 20261031 — 截图直送：新增「手动终止截图」按钮

## 需求

> 再加一个手动终止截图的按钮 因为有可能网页底下是推荐商品 会一直加载无效内容

## 现象

商品页底部普遍是「猜你喜欢 / 相关推荐」这类**无限滚动**的推荐流：往上滚它就继续加载，
页面高度永远不稳定。截图直送要滚完整页才提交，于是：

- 一直在滚、一直在加载无关的推荐商品，迟迟不出结果；
- 真截下来也是一堆推荐位的噪音，对合规审查没有价值。

## 根因

`autoScrollThenCapture` 的收尾条件是「到底 **且** 高度连续两次不再增长」，或 40 轮兜底。
无限滚动页高度一直增长，只能靠 40 轮兜底 —— 既慢，又把大量推荐内容纳入了截图。

## 修复

新增**终止按钮**（送审进行中才出现，红色，与两个送审入口区分）：用户点一下即
**停在当前位置并提交**。分两个阶段各自就地收尾：

1. **滚动加载阶段**（`content.js`）：`cancelled` 置位后 `finish()` 立刻停止滚动，
   以「点击那一刻的可见底部」`scrollY + innerHeight` 作为截取边界 `cutoff`，
   回顶并把它随 `metrics` 一并发给 background。
2. **截屏阶段**（`background.js`）：`capture-abort` 消息登记本标签页到 `abortedTabs`，
   `captureSlices` **每截一屏前**检查一次；命中即跳出循环，**已截好的切片照常提交**，
   当前未画满的那片裁到已绘制高度，不留一条白尾。返回 `stopped` 并入 `truncated`。

`planCapture` 新增 `cutoff`：收窄截取高度（**不低于一屏**，否则连当前可见内容都截不到），
并据此如实标记 `truncated`（没截全就说没截全）与 `userCut`（是用户主动截的）。

**两种模式都支持**（用户确认「页面直送也用」）：页面直送与截图直送共用同一段
`autoScrollThenCapture`，终止在滚动阶段同样生效。

## 效果

以 1600×800 视口、2 万 CSS 像素页为例（`ratio=1`，每片 4000px）：

| 场景 | 提交切片 | 说明 |
|---|---|---|
| 正常滚完 | 5 片（各 4000） | 与终止无关，行为不变 |
| 滚到第 3 屏点终止 | **1 片（2400）** | 末片裁到已绘制高度，无白尾 |
| 滚到第 7 屏点终止 | **2 片（4000 + 1600）** | 满片照常 + 残片裁齐 |

越早点终止，提交得越快（也越少无关内容）；被终止时提示如实显示
「已按终止位置截取，未包含下方内容」。

## 变更清单

| 文件 | 变更 |
|------|------|
| `extension/capture-plan.js` | `planCapture` 支持 `cutoff`（`pageH` 收窄、不低于一屏）；返回值新增 `userCut`，`truncated` 纳入用户截断 |
| `extension/background.js` | 新增 `abortedTabs` 与 `capture-abort` 消息；`captureSlices` 每屏前检查终止、`flushTile(cropHeight)` 裁白尾、`drawnBottom` 跟踪、返回 `stopped` |
| `extension/content.js` | 终止按钮（DOM/样式/交互）、`cancelled` 状态、`autoScrollThenCapture` 的 `cutoff`、截屏阶段通知与文案 |
| `extension/tests/capture-plan.test.js` | 15 → 20 例：cutoff 生效/兜底/无副作用/仍守预算，`assertBandsValid` 同口径收窄 |
| `extension/README.md` | 「使用」与「原理」补终止说明 |
| `UI/pages/search.html` | 「扩展已安装」提示补一句终止用法 |
| `extension/manifest.json` | 1.2.2 → 1.2.3 |

## 验证

见 `验证记录.md`：扩展 `20 passed`、前端 `14 passed`、Agent `160 passed`；
另用桩件跑 `background.js` 的 `captureSlices`，核对正常/中途终止两条路径的切片数与裁白尾行为。
