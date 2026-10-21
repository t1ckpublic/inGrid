# 20261021 — 品牌更名为 inGrid（BRICS2026-ST-143 参赛项目）

本轮无功能改动，**只做品牌落点同步**：仓库对外可见名称由 `Compliance Scanner` 统一改为 `inGrid`。

## 背景

- 项目参加 **2026「一带一路」暨金砖国家技能发展与技术创新大赛**（BRICS Future Skills & Tech Challenge），
  赛项 **BRICS2026-ST-143 ·「AI+应用创新与安全设计」**（AI + Application Innovation and Security Design）。
- 项目正式命名 **inGrid**。
- README 已在上一轮改写完毕并加入比赛身份；本轮按「全链路同步」把品牌落实到
  **UI 页面标题 / 前端脚本注释 / 浏览器扩展 / 后端服务名与报告署名 / Docker 编排**。

## 同步范围（品牌落点 → 新名称）

| 链路 | 落点 | 旧 | 新 |
|------|------|----|----|
| UI | 5 个页面 `<title>` | `X · Compliance Scanner` | `X · inGrid` |
| UI | i18n 品牌词条 | `'Compliance Scanner': '合规扫描台'` | 删除（旧品牌词条已无引用） |
| UI | JS/CSS 文件头注释 | `Compliance Scanner — …` | `inGrid — …` |
| 扩展 | `manifest.json` name/description/默认标题 | `Compliance Scanner · 页面直送` | `inGrid · 页面直送` |
| 扩展 | `popup.html` 标题 | `Compliance Scanner · 页面直送` | `inGrid · 页面直送` |
| 扩展 | `README.md`、`background.js`/`content.js`/`marker.js` 注释与悬浮按钮 title | `Compliance Scanner` | `inGrid` |
| Agent | `main.py` 模块 docstring 与 FastAPI `title` | `Compliance Scanner Agent` | `inGrid Agent` |
| Agent | `config.py` 抓取 UA 尾标 | `…ComplianceScanner/2.0` | `…inGrid/2.0` |
| Agent | `report.py` 报告页脚署名 | `本报告由 Compliance Scanner 自动生成` | `本报告由 inGrid 自动生成` |
| Agent | `Dockerfile` 头注释 | `Compliance Scanner Agent — …` | `inGrid Agent — …` |
| Docker | `docker-compose.yml` 项目名 | `compliance-scanner` | `ingrid` |
| Docker | `docker-compose.yml` 容器名 ×2 | `compliance-agent` / `compliance-ui` | `ingrid-agent` / `ingrid-ui` |

## 有意保留（不改）

- **`.traces/**`**：历史工作留痕，是历史日志，保持原样。
- **`UI/validation-report.json`** 的键 `"compliance-scanner.design"`：设计校验产物，**键名参与内容哈希**，
  更名会失效。
- **`UI/runtime-orchestration-summary.json`** 的 `"outputIntent": "…-compliance-scanner"`：
  编排流程用的内部 slug，非对外品牌面。
- **`docker-compose.yml` 项目名用 `ingrid`（全小写）**：Docker Compose 项目名只允许
  小写字母/数字/`-`/`_`，不能用驼峰 `inGrid`。
- 报告正文文案 `跨境电商合规审查报告`、`Agent/agents/openai.yaml` 的 `display_name: 跨境电商合规审查`：
  是业务描述而非品牌名，不改。

## 验证

- 后端 `python -m pytest -q` → **80 passed**（无回归）
- 前端 `bun UI/tests/image-review.test.js` → **14 frontend tests passed**
- 全仓 grep 复核：除上述两处生成产物外，已无 `Compliance Scanner|ComplianceScanner|compliance-*` 品牌残留

详见 `程序修改.md`、`验证记录.md`。
