# 20261031 — 浏览器扩展新增「截图直送」模式

## 需求

> 加一个功能
> 浏览器扩展有两种模式
> 一种是页面直送 加一种截图直送
> 页面直送就是之前的那种 截图直送是滚动截图 把截图送进后端 用图片审查

## 用户选定的三个决策

| 决策点 | 选择 |
|--------|------|
| 界面切换方式 | **页面上两个按钮**（上方＝页面直送，下方＝截图直送） |
| 截图合成方式 | **拼接整页长图再切片**（超限自动纵向切片） |
| 站点权限 | **直接声明全站权限**（落地为 `host_permissions: ["<all_urls>"]`） |

## 设计要点

- **复用后端**：截图直送直接投递 `POST /api/scans/images`（与手动上传图片同一条图片审查流水线），
  后端**零改动**；页面直送仍走 `POST /api/scans/page`。两者都带 `Authorization: Bearer`，
  按 Token 归属用户（Bearer 免 CSRF，见 [auth.py](../../Agent/app/auth.py) 的 `require_csrf`）。
- **权限依据**：`chrome.tabs.captureVisibleTab` 的权限检查要求**字面量 `<all_urls>`** 或 `activeTab`。
  本扩展由页面内按钮触发、无用户手势，`activeTab` 不会被授予，故 `host_permissions` 必须写 `<all_urls>`。
  （实测教训：写成 `http://*/*` + `https://*/*` 会报
  `Either the '<all_urls>' or 'activeTab' permission is required.`）
- **取景/切片预算抽成纯函数**：`extension/capture-plan.js` 不依赖 DOM / `chrome.*`，
  便于单测；由 `background.js` 通过 `importScripts` 载入（MV3 classic service worker）。
- **硬约束**：
  - `captureVisibleTab` 每秒最多调用 2 次 → 逐屏间隔 `≥500ms`（取 600ms）；
  - 后端图片限制：单图 ≤20MP / ≤8MiB、合计 ≤32MiB、最多 8 张 → 输出宽 ≤1600px、
    整页长图高 ≤10000px、切片高 4000px（最多 3 片，远小于 8）；
  - MV3 service worker 无 DOM → 用 `OffscreenCanvas` 拼接与切片。

## 数据流

```
页面按钮「截图直送」
  → content.js: 自动滚动整页触发懒加载 → 回顶 → 上报 {视口尺寸, 整页高度, dpr} + {url,title,platform}
  → background.js: planCapture() 规划 bands
      对每条 band: 让 content 滚动到 scrollY → sleep(600ms) → captureVisibleTab
      → createImageBitmap → 绘制到 OffscreenCanvas 长图 → 按 4000px 纵向切片为 JPEG
  → POST /api/scans/images (multipart: files + productName/brand/description/platform)
  → 返回任务号 + 报告链接
```

## 变更清单

| 文件 | 变更 |
|------|------|
| `extension/capture-plan.js` | **新增**：`CAPTURE_LIMITS` + 纯函数 `planCapture()` |
| `extension/background.js` | 新增截图直送编排（`importScripts` + `capture-shot` 分支） |
| `extension/content.js` | 单按钮 → 上下两个按钮；新增 `capture-scroll` / `capture-progress` 消息通道 |
| `extension/manifest.json` | 加全站 `<all_urls>` 到 `host_permissions`；名称/描述/版本更新 |
| `extension/popup.html` | 标题改为「页面/截图直送」 |
| `extension/README.md` | 补充两种模式、原理与权限说明 |
| `UI/pages/search.html` | 扩展卡片文案改为两种模式 |
| `UI/js/search.js` | 文件头注释同步 |
| `README.md` | 三端一体/目录树描述同步 |
| `extension/tests/capture-plan.test.js` | **新增**：`planCapture` 8 例单测 |

## 生效方式（重要）

manifest 变更需**重新加载扩展**：`chrome://extensions` → 该扩展「重新加载」→ 刷新商品页。
若安装的是控制台下载的 `extension.zip`，需先 `docker compose up -d --build ui` 再重新下载覆盖。

## 验证

见 `验证记录.md`。
