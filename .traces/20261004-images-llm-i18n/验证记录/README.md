# 验证记录（Docker 端到端）

## 重建
```
docker compose up -d --build
```
- `compliance-scanner-agent` 镜像重建成功
- `compliance-scanner-ui` 镜像重建成功
- 两个容器 recreate + start 成功

## 容器状态
```
NAME               STATUS
compliance-agent   Up (healthy)
compliance-ui      Up, 0.0.0.0:8080->80/tcp
```

## 健康检查（agent）
`GET /api/health`：
```json
{
  "status": "ok",
  "ocr": { "ok": true, "engine": "RapidOCR (PP-OCRv4, zh+en)" },
  "llm": { "configured": true },
  "knowledgeBase": { "chunks": 102, "sources": [ "advertising-law.md", "cross-border-regulations.md", "escalation.md", "ip-trademark.md", "platform-policies.md", "sensitive-words.md" ] }
}
```

## 图片去重验证（容器内）
```
>>> _image_key('https://x.com/img._AC_UL320_.jpg')
'https://x.com/img.jpg'
```
Amazon 尺寸标记正确折叠，同图多分辨率合并。

## UI 资源验证（容器内）
- `pages/settings.html` 含 49 处 `data-i18n`
- `js/i18n.js` 含 `Product inspection` / `Quick Review` 等新增 key

## 反向代理验证（宿主机）
```
GET http://localhost:8080/api/health → 200，返回与 agent 一致
```
`UI(nginx) → /api/ → agent:8000` 链路正常。
