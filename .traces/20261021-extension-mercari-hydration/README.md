# 20261021 — 修复浏览器扩展在 jp.mercari.com 不显示悬浮按钮

对应 `Improvement.md`「关于新建 4. 浏览器插件没有对Mercari匹配，修复」。

## 现象

在 `https://jp.mercari.com/` 打开页面后，左侧悬浮「合规审查」按钮不出现；其余平台正常。

## 排查（已排除项）

1. **域名白名单**：`content.js` 的 `isMarketplacePage()` `PATTERNS` 已含 `'mercari.'`，
   `'jp.mercari.com'.indexOf('mercari.') = 3` → 命中。**不是域名问题**。
2. **manifest 注入范围**：`content_scripts.matches` 为 `http://*/*` + `https://*/*`，
   覆盖 jp.mercari.com。**不是注入范围问题**。
3. **CSP / Trusted Types**：抓取 `jp.mercari.com` 真实响应头（经 headers 检查服务）确认——
   Mercari 的 CSP 是 `content-security-policy-report-only`（**仅报告、不拦截**），
   且**不含 `require-trusted-types-for`**，`style-src` 含 `'unsafe-inline'`。
   → 既不拦 `innerHTML`，也不拦 Shadow DOM 内联样式。**不是 CSP/Trusted Types 问题**。

关键线索：响应头含 `Vary: rsc, next-router-state-tree, next-router-prefetch, ...` 与
`x-middleware-rewrite: /ja/`，**Mercari 是 Next.js App Router（React Server Components）站点**。

## 根因

Next.js App Router 在客户端用 `hydrateRoot(document, <App/>)` **接管整个 document**。
React 18 的 hydration 要求服务端 HTML 与客户端首帧完全一致；一旦 <body> 里出现它不认识的
额外节点（即扩展注入的 `#cp-scan-host`），会判定 hydration 不匹配、**丢弃并重建该段 DOM**，
注入的按钮随之被清除。

时序上，content script `run_at: document_idle` 早于重站点的 hydration 完成，
所以按钮先注入、后被 React 清掉 → 表现为「图标始终不出现」（其余非 App Router 站点正常）。

## 修复

`extension/content.js` 挂载后追加 DOM 监视，按钮被移除即重新挂载：

```js
if (typeof MutationObserver !== 'undefined') {
  new MutationObserver(function () {
    if (!host.isConnected) mount();
  }).observe(document.documentElement, { childList: true, subtree: true });
}
```

同时 `mount()` 改为幂等（`host.parentNode !== parent` 才 append），避免重复插入。
`extension/manifest.json` 版本 `1.0.0` → `1.0.1`，便于确认已加载修复版。

## 改动文件

- `extension/content.js` — `mount()` 幂等化 + `MutationObserver` 被移除后重挂载
- `extension/manifest.json` — 版本号 1.0.1

## 验证

- `node --check extension/content.js` 语法通过；`manifest.json` JSON 解析通过。
- 使用方式：`chrome://extensions` → 对该扩展点「重新加载」→ 打开 `https://jp.mercari.com/`，
  左侧应出现「合规审查」按钮；页内 hydration 完成后按钮仍保留（被清除会被自动重挂）。
- 说明：本机无浏览器自动化环境，未能实机截图；逻辑上 hydration 结束后 React 不再扫描
  `<body>` 未知兄弟节点，重挂后不会再被清除，无 ping-pong 风险。
