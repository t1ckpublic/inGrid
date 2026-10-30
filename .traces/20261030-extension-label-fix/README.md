# 20261030 — 浏览器扩展悬浮按钮点击失效（`label is not defined`）

## 用户反馈

> 浏览器扩展也有问题
> `Uncaught ReferenceError: label is not defined`
> `content.js:147 … label.innerHTML = '<span class="spin"></span>滚动加载…';`

## 根因

提交 `5c1369c`（"大模型从设置中独立"）把扩展悬浮按钮从「图标 + 文字」改成纯图标，
删掉了 `var label = shadow.querySelector('.label');` 与 `.label` / `.dot` 节点，
**但漏删了点击处理器里对 `label` 的那一行赋值**：

```
   var btn = shadow.querySelector('.btn');
-  var label = shadow.querySelector('.label');      ← 已删
+  var logo = shadow.querySelector('.logo');
   ...
   btn.addEventListener('click', function () {
     if (busy) return;
     setBusy(true);
-    label.innerHTML = '<span class="spin"></span>滚动加载…';   ← 遗留（引用已不存在的 label）
     autoScrollThenCapture(captureAndSend);
   });
```

## 影响面（比"控制台报错"严重得多）

`ReferenceError` 抛在第 147 行，**第 148 行的 `autoScrollThenCapture(captureAndSend)` 永远不会执行**：

| | 修复前 | 修复后 |
|---|---|---|
| 点击悬浮按钮 | 抛 `ReferenceError` | 正常 |
| `chrome.runtime.sendMessage` 调用次数 | **0** | 1 |
| 按钮状态 | 卡在 `disabled=true`（spinner 转不停） | 恢复可用 |
| 结果 | **扫描功能整体不可用，且界面无任何报错提示** | toast 显示任务号 |

即：这个扩展的**唯一功能入口完全失效**，且因为是异步事件回调里的异常，用户看不到任何反馈，
只会觉得"点了没反应"。

## 修复

`extension/content.js` 三处：

1. **点击处理器**：按钮已无 `.label` 文本节点，把滚动提示改由 toast 承载，
   并新增 `sticky` 参数让它保持到结果出现（自动滚动最长约 15 秒，而 toast 默认 6 秒淡出）。
2. **`showToast(html, isErr, sticky)`**：`sticky` 时不注册 6 秒淡出计时器。
   安全前提：`captureAndSend` 的每个结束分支（成功 / `lastError` / 失败）都会再调一次
   `showToast` 覆盖它，因此不会残留。
3. **`.spin` 补 `display: inline-block; vertical-align: -2px;`**：
   原 `.spin` 只设 `width/height` 没有 `display`，在按钮里之所以能显示，
   是因为它是 `display:grid` 按钮的网格项（会被块化）；放进 toast 的**行内流**后
   `width/height` 会被忽略、变成零尺寸。加 `inline-block` 后两处都正常
   （网格项仍会被块化，无副作用）。

## 关键决策

- **不恢复 `.label` 节点**：按钮形态已按设计改为 40px 纯图标（hover 拉宽到 46px），
  回退会让广色域样式全部作废。正确做法是让遗留代码适配新形态。
- **滚动提示放 toast 而非按钮内**：按钮只有 40px，塞不下文字；
  而"整页正在自动滚动"这件事本身需要一行说明，toast 是唯一文本承载点。
- **sticky 而不是改 6 秒为 15 秒**：滚动耗时不定（3 步 ~1 秒到 40 轮 ~15 秒），
  写死时长两头不讨好；由结束分支负责替换更准确。

## 完成清单

| 项 | 实现 | 状态 |
|----|------|------|
| 点击不再抛 `ReferenceError` | 移除对 `label` 的引用 | 完成 |
| 恢复扫描提交链路 | 第 148 行得以执行（已验证 `sendMessage` 被调用） | 完成 |
| 按钮不再卡死 | `setBusy(false)` 正常执行 | 完成 |
| 保留"滚动加载…"提示 | 改由 sticky toast 呈现 | 完成 |
| spinner 在 toast 内可见 | `.spin` 加 `display: inline-block` | 完成 |

## 验证

- 4 个扩展 JS 文件 `node --check` 全部通过。
- 自建 mock DOM 仿真（Node VM，自带对比组）：
  - **修复前（HEAD 版本）**：`ReferenceError: label is not defined`、`sendMessage 0 次`、按钮 `disabled=true`；
  - **修复后**：无异常、`sendMessage 1 次`、按钮恢复可用、toast 显示 `SCAN-1`；
  - sticky 校验：点击后只注册了 320ms 滚动计时器，**没有** 6000ms 淡出计时器；
    排空队列后 toast 被替换为提交结果。

详见 `验证记录.md`。
