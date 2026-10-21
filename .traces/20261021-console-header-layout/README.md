# 20261021 — 控制台布局调整（顶栏折叠按钮 / 顶栏搜索 / 页面标题下移）

本轮为 **UI 布局重构**：折叠按钮移入顶栏最左，顶栏新增审查记录搜索栏（无边框），
页面标题从顶栏移到内容区顶部，并精简侧栏 logo 区文案。

## 背景

上一轮（`.traces/20261021-brand-assets/`）落地了 favicon 与侧栏 logo。此时页面结构是：

```
topbar:  [页面标题 h1 + 副标题] ............ [页面动作按钮]
sidebar: [logo + inGrid + 合规审查] [折叠按钮] [导航]
```

问题：折叠按钮在侧栏里、页面标题在顶栏里，导致
1. 折叠按钮位置随侧栏宽度变化（折叠后贴左边，交互点位不稳定）；
2. 顶栏被标题占满，没有位置放全局搜索；
3. 侧栏 logo 区的「合规审查」四字冗余（导航已表达含义）。

## 完成清单

| 需求 | 实现 | 状态 |
|------|------|------|
| 折叠侧边栏按钮放到最左边 | 顶栏最左 `.topbar-left` 首元素，在搜索栏之前 | 完成 |
| 搜索栏不要边框 | `.topbar-search .input` 边框/底色透明，聚焦时仅给一层浅底色 | 完成 |
| 「新建扫描 / 项目」等页面标题放到 header 下面 | 顶栏内的 `.topbar-title` → 内容区首个元素 `.page-head` | 完成 |
| header 做搜索栏，搜索审查记录 | 顶栏左侧 `.topbar-search`（`#global-search`），回车跳转报告页筛选 | 完成 |
| 侧栏 logo 区去掉「合规审查」四字 | `.brand-copy` 只保留 `inGrid` | 完成 |

## 调整后的结构

```
topbar:  [≡ 折叠] [搜索审查记录…]        [页面动作…] [主题开关]
content: [页面标题 h1 + 副标题]           ← .page-head
         [各页卡片…]
sidebar: [logo + inGrid] [导航]           ← 不再含折叠按钮
```

## 关键决策

1. **折叠按钮仍用 `id="sidebar-toggle"` / `.sidebar-toggle`**：
   `common.js` 的 `initSidebar()` 与 `applySidebar()` 依赖该 id/class，
   图标仍是 `panel-left`，语义（折叠/展开侧栏）未变，不改 JS 更稳。

2. **顶栏左侧包一层 `.topbar-left`**：
   `.topbar` 是 `justify-content: space-between`。若把按钮与搜索框直接平铺为三个子元素，
   会被均分到左/中/右三处，搜索框无法紧贴按钮。包一层 `flex:1` 的左组，
   既保证「折叠 → 搜索」紧邻，也让右侧动作组稳定靠右。

3. **主题开关回到「追加到 `.topbar-actions` 末尾」**：
   中间一版曾把折叠按钮放在 `.topbar-actions` 最右、主题开关插到它前面；
   本轮折叠按钮移到最左后，该 `insertBefore` 已无对象，故还原为 `appendChild`，
   主题开关成为右侧动作组最后一个按钮。

4. **搜索栏无边框的实现方式**：
   只覆盖边框与底色（`border-color: transparent` / `background: transparent`），
   不删 `.input` 类，保留其高度、圆角、字号与左侧图标内距；
   聚焦时补一层 `--muted` 浅底色作为可用性提示（否则聚焦态完全不可见）。

5. **`.page-head` 放在 `.content` 内部而非与 `.content` 平级**：
   `.content` 是 `display:grid; gap:var(--space-4)` 且带 `max-width:1280px; margin:auto`，
   放进去可自动继承宽度对齐与间距，无需重复写宽度/内距规则。

6. **顶栏搜索的两种行为（一个判别条件）**：
   - 页面存在 `#q`（只有 `reports.html` 有）→ 直接写入 `#q` 并派发 `input`，
     走报告页既有筛选逻辑，**不刷新、保留状态/类型筛选**；
   - 否则 → 跳转 `reports.html?q=<关键词>`，由 `reports.js` 读 `?q` 作为初始筛选。
   判别条件只依赖「本页是否有 `#q`」，无需额外的页面标识。

7. **`settings.html` 补上 `.topbar-actions`**：
   该页此前没有这个容器，导致主题开关一直没注入（`injectThemeToggle` 找不到宿主）。
   本轮为顶栏布局而新增该容器，主题开关顺带补齐（副作用但正确）。

## 未改动 / 说明

- **`UI/colors_and_type.css` 未同步**：该文件不被任何页面加载（页面只引 `../css/app.css`），
  且其哈希已记录在 `UI/validation-report.json`。沿用上一轮的处理方式（不动）。
- **`.content` 内的 `.page-head` 不含表单控件**：`settings.js` 在 `.content` 上做了
  输入防抖自动保存，顶栏搜索位于 `.topbar`（不在 `.content` 内），不会误触发自动保存。
- **折叠按钮配色**改用顶栏令牌（`--border` / `--color-text-muted`），
  替代原先在侧栏背景上才成立的 `--sidebar-*`。
- **扩展 / Agent / 后端**未涉及。

详见 `程序修改.md`、`验证记录.md`。
