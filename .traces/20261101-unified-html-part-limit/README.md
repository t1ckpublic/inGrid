# 20261101 — 修复统一扫描「HTTP 400: Part exceeded maximum size of 1024KB」

## 需求

> 浏览器扩展显示
> 发送失败：HTTP 400 · {"detail":"Part exceeded maximum size of 1024KB."}
> 尝试修复

## 根因

`POST /api/scans/unified` 的 `html` 参数声明为 `str = Form("")`，即 multipart **普通文本字段**。
Starlette/python-multipart 对非文件表单字段有默认 **1MB**（1024KB）的 `max_part_size` 上限；
商品页源码很容易超过 1MB，解析阶段直接被拒（HTTP 400，端点代码都进不去）。
上一轮把截图从请求里移除后，html 成了唯一的大字段，这个问题随之暴露。

文件部件（`UploadFile`）走磁盘缓冲，**不受** `max_part_size` 约束——`/api/scans/images`
一直用文件部件，从未遇到此限制。

## 修复

- **后端**：`html` 改以文件部件接收（`UploadFile = File(...)`），读入后照常做
  非空与 ≤8MB 校验（请求整体仍受 `uploads` 中间件 34MB 上限约束）。
- **扩展**：`form.append("html", new Blob([...]), "page.html")`——以 Blob 文件部件发送。
- **扩展版本**：`1.4.0 → 1.4.1`。

## 顺带发现并修复的既有缺陷（被新回归测试暴露）

**统一扫描的「停止」永不落库**：`engine.stop()` 对 `unified` 只 set 停止事件；
runner 的 `abort()` 走 `checkpoint()` → `db.save_unified_progress` 的守卫
（停止信号下拒绝写回）把「stopped」状态挡掉，DB 记录永远停在 `running`，
连带的 `resume`（要求 DB 状态为 stopped）也不可用。

修复：`engine.stop()` 让 `unified` 走与 `images` 相同的 `stop_image_task` 落库路径
（二者本就共用 `_image_lifecycle_lock`）；同时 `db.stop_image_task` 对
`coverage is None`（统一扫描首次 checkpoint 前）做 None 安全处理。

## 变更清单

| 文件 | 变更 |
|------|------|
| `Agent/app/main.py` | unified 端点 `html`：`str = Form("")` → `UploadFile = File(...)`，读入后校验非空 / ≤8MB |
| `extension/background.js` | html 以 Blob 文件部件发送 |
| `extension/manifest.json` | 版本 `1.4.0 → 1.4.1` |
| `Agent/app/engine.py` | `stop()`：`unified` 路由到 `stop_images`（停止状态落库） |
| `Agent/app/db.py` | `stop_image_task`：coverage 为 None 时安全置 `complete=False` |
| `Agent/tests/test_images_backend.py` | 新增 `test_unified_endpoint_accepts_html_file_part_over_1mb` |

## 生效方式

- 后端改动需重建容器：`docker compose up -d --build`。
- 扩展需在 `chrome://extensions` 重新加载（版本徽标应显示 **v1.4.1**）。

## 验证

见 `验证记录.md`。
