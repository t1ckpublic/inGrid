# 20261102 — 修复报告逐图证据「OCR：状态未知」

## 需求

> 为什么报告的页面图片与逐图审查部分
> 图片OCR识别下面会有OCR：状态未知

## 根因

数据形状不一致导致的展示缺陷：

- **本地图片上传**流程把 `image_review.run_ocr(...)` 的结果存入 `product["ocr"]`，
  该结果带 `status: "completed" / "failed" / ...`。
- **页面类扫描**（精确 / 搜索 / 统一扫描扩展直送）把 `ocr.ocr_image(...)` 的**原始结果**
  直接存入 `product["ocr"]`，该结果只有 `{imageId, text, language, confidence, regions}`，
  **没有 `status` 字段**。

UI 渲染（`UI/js/report-detail.js` `renderImageEvidence`）：

```javascript
function statusText(item) { return item ? (statusLabels[item.status] || item.status || '状态未知') : '未执行 / 未记录'; }
```

OCR 记录存在（有文字）但 `status` 缺失 → 落到 `'状态未知'`。
后端 HTML 报告（`report.py` 的 `image_evidence`）同样透传原始记录，同源问题。

## 修复

在引擎三处 OCR 入库点统一补上 `"status": "completed"`
（`ocr_image` 能返回含文字的结果即代表 OCR 成功）：

- 精确扫描 `OCR processing`（engine.py L181）
- 搜索扫描（engine.py L311）
- 统一扫描 `OCR processing`（engine.py L818）

选择入库点修复而非改 `ocr_image`：`ocr_image` 是无状态的原始 OCR 原语，
`image_review.run_ocr` 才是带状态包装层（其返回会自行覆盖 status），保持分层不动。

## 变更清单

| 文件 | 变更 |
|------|------|
| `Agent/app/engine.py` | 三处 `product/page["ocr"] = [...]` 改为 `{**r, "status": "completed"}` |
| `Agent/tests/test_images_backend.py` | 统一扫描 llm/vision 用例补断言：`page["ocr"]` 全部 `status == "completed"` |

## 生效方式

后端改动需重建容器：`docker compose up -d --build`。
已存在的旧报告是历史数据（记录里仍无 status），重建后**新跑**的任务显示「OCR：已完成」。

## 验证

见 `验证记录.md`。
