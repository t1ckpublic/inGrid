# inGrid · 页面直送（Chrome 扩展）

把浏览器当前页面的源码一键送回 inGrid 后端进行合规审查。
适用于需要登录或有反爬、后端无法直接抓取的平台（Amazon / Temu / Shopee 等）。

## 安装

1. 下载并解压 `extension.zip`（在控制台「新建」页有下载按钮）
2. Chrome 打开 `chrome://extensions`，右上角开启「开发者模式」
3. 点「加载已解压的扩展程序」，选择解压后的文件夹

## 使用

- 打开任意商品详情页，页面**左侧中间**会出现深色悬浮按钮「检 · 合规审查」
- 点击按钮 → 当前页源码被送回后端 → 提示扫描任务号，点链接可直达审查进度
- 在控制台「新建」页会显示扩展「已安装」状态

## 配置

点击浏览器工具栏的扩展图标，可修改后端地址（默认 `http://localhost:18271`，即 Docker 控制台入口）。
控制台换端口无需改扩展：`localhost` / `127.0.0.1` 的**任意端口**都会被识别（见 `manifest.json` 的匹配模式），
只需把这里的后端地址改成实际端口即可。

## 原理

- `content.js`：注入悬浮按钮（Shadow DOM 隔离样式），点击时序列化 `document.documentElement.outerHTML`
- `background.js`：把 `{url, html}` POST 到 `/api/scans/page`，后端走与 URL 精确扫描相同的 8 阶段流水线（跳过后端抓取环节）
- `marker.js`：仅在控制台页面注入安装标记，供「新建」页检测
