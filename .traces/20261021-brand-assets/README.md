# 20261021 — 品牌视觉落地（favicon / 侧栏 logo / README 徽章）

本轮为**纯视觉资源落地**：把 `images/icon/` 里做好的品牌图标接到三处对外可见的位置。

## 背景

- 上一轮把品牌名全链路改为 **inGrid**（见 `.traces/20261021-ingrid-brand/`），但当时只有文字，没有图形标识。
- 本轮图标已就绪：`images/icon/icon-black.png`（深色标，配亮背景）、`images/icon/icon-white.png`（浅色标，配暗背景）。

## 完成清单

| 位置 | 内容 | 状态 |
|------|------|------|
| 浏览器标签页 | 5 个页面加 favicon，**按系统亮/暗自动切换黑标/白标** | 完成 |
| 网页左上角 | 侧栏顶部加 inGrid logo + 品牌名（折叠态只留 logo） | 完成 |
| README | 居中的 logo（GitHub 亮/暗自动切换）+ 技术栈徽章行 | 完成 |
| 静态伺服 | 图标复制到 `UI/img/`，随 nginx 一起发布（构建上下文已含） | 完成 |

## 关键决策

1. **favicon 用 `media="(prefers-color-scheme: light|dark)"` 两条 link**：
   浏览器标签栏背景由**操作系统/浏览器主题**决定，与该页面的手动主题开关无关，
   因此用 `prefers-color-scheme` 而非页面的 `html.light` / `html.dark` 类。

2. **侧栏 logo 反过来用 `html.light` / `html.dark`**：
   侧栏背景由**应用内主题开关**决定（`html.light` / `html.dark`），
   所以亮色主题显黑标、暗色主题显白标，用 CSS 类切换而非媒体查询。

3. **图标复制而非移动**：`images/icon/` 保留为**源资产**（README 直接引用它），
   `UI/img/` 是**发布副本**（nginx 只伺服 `UI/`）。
   README 在仓库根，引用 `images/icon/`；UI 在 `UI/`，引用 `../img/`。

4. **折叠侧栏只留 logo**：`.app.sidebar-collapsed`（64px）下隐藏品牌名，logo 居中，
   避免文字 nowrap 溢出。

## 未改动 / 说明

- **扩展图标**（`extension/icons/icon16|48|128.png`）本轮未替换：
  需求是「网页图标」（favicon），扩展图标属于独立的 Chrome 工具栏标识；
  如要同步，需要按 16/48/128 三档缩放新 logo，属独立一轮。
- **未新增 `.ico`**：现代浏览器直接支持 PNG favicon，无需 ico 兜底。
- 未改动任何运行逻辑、接口、依赖。详见 `程序修改.md`、`验证记录.md`。
