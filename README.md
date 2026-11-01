<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/icon/icon-white.png">
  <img src="images/icon/icon-black.png" alt="inGrid" width="300">
</picture>




![BRICS2026-ST-143](https://img.shields.io/badge/BRICS2026--ST--143-AI%20%2B%20Application%20Innovation%20and%20Security%20Design-c8102e)
![Zero Credentials](https://img.shields.io/badge/runs%20with-zero%20credentials-2ea44f)
![Docker](https://img.shields.io/badge/docker%20compose-up-2496ED?logo=docker&logoColor=white)

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)
![RapidOCR](https://img.shields.io/badge/OCR-RapidOCR%20ONNX-5C3EE8)
![LLM](https://img.shields.io/badge/LLM-OpenAI%20Compatible-412991?logo=openai&logoColor=white)
![RAG](https://img.shields.io/badge/RAG-BM25-6f42c1)
![JavaScript](https://img.shields.io/badge/JavaScript-Vanilla-f7df1e?logo=javascript&logoColor=black)
![Chrome MV3](https://img.shields.io/badge/Chrome-Manifest%20V3-4285F4?logo=googlechrome&logoColor=white)
![Nginx](https://img.shields.io/badge/Nginx-1.27-009639?logo=nginx&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-persistent-003B57?logo=sqlite&logoColor=white)

</div>

> **参赛项目** · 2026「一带一路」暨金砖国家技能发展与技术创新大赛
> （2026 BRICS Competition of Skills Development and Technology Innovation / BRICS Future Skills & Tech Challenge）
> 赛项 **BRICS2026-ST-143 ·「AI+应用创新与安全设计」**（AI + Application Innovation and Security Design）

**OCR（识别商品图 / 单据文字）+ LLM/RAG（多语种合规审查、敏感词识别、自动生成审查报告）** 的全栈 Docker 应用。

三端一体：**Web 控制台**（UI，纯静态）+ **审查服务**（Agent，FastAPI）+ **浏览器扩展**（商品页直送，Chrome MV3）。

一条命令启动，**无任何凭据也能完整运行**（内置规则引擎 + 本地 OCR）；配置 LLM 凭据后自动升级为 **LLM + RAG 法规知识库增强审查**。

---

## 赛项契合点（BRICS2026-ST-143 · AI+应用创新与安全设计）

| 赛项维度 | inGrid 的对应实现 |
|----------|------------------|
| **AI 应用创新** | 多智能体审查流水线（抓取 → 商品抽取 → 图片提取 → OCR → 规则引擎 → LLM/RAG → 报告）；**25 个平台**真实页面适配；**图文双模态**审查（文案 + 商品图，多语种）；RAG 法规知识库（7 部法规、358 条词条）为 LLM 判决提供依据；一键生成 HTML 可视化报告（原图热点框高亮违规区域） |
| **安全设计** | **零凭据可降级运行**——无任何密钥也能完整产出，不因缺失配置而失效；凭据只探测存在性，**绝不打印、不入库、不写入报告**；每份报告强制 **检测覆盖声明**，如实声明"查了什么、没查什么"，**不谎报安全**；上传类型 / 数量 / 体积限制（1–8 张，单张 ≤ 8 MiB、合计 ≤ 32 MiB）；未配置视觉模型时如实标记「审查不完整」，**不得判定通过** |
| **工程完整度** | 三端一体可交付：控制台 / 服务 / 浏览器扩展；Docker 一键启动，无外部依赖；后端纯 stdlib 解析（25 平台画像），前端原生零框架，扩展 MV3 |

---

## 快速开始

```bash
# 首次启动前指定管理员密码（不生成随机密码，必须由你指定）
# Windows PowerShell
$env:ADMIN_PASSWORD="your-strong-password"

docker compose up --build
```

打开 **http://localhost:18271**，用 `admin` + 上面指定的密码登录。

| 入口 | 说明 |
|------|------|
| `http://localhost:18271` | Web 控制台（New / Projects / Reports / Settings） |
| `http://localhost:18271/api/health` | Agent 健康检查（OCR / LLM / 视觉模型 / 知识库状态） |
| `http://localhost:18271/extension.zip` | 浏览器扩展下载（「New」页也有按钮） |
| `http://localhost:18271/demo/product.html` | 内置演示商品页（Exact Scan 直接粘贴这个 URL） |

### 可选：启用 LLM / 视觉模型增强

```bash
# Windows PowerShell
$env:LLM_API_KEY="sk-..."
$env:LLM_BASE_URL="https://api.openai.com/v1"   # 任何 OpenAI 兼容端点（DeepSeek / 通义 / Moonshot / Ollama 均可）
$env:LLM_MODEL="gpt-4o-mini"

# 视觉模型独立配置，仅用于上传图片的画面审查，与文本 LLM 互不借用
$env:VISION_API_KEY="sk-..."
$env:VISION_BASE_URL="https://api.openai.com/v1"
$env:VISION_MODEL="gpt-4o-mini"

docker compose up --build
```

也可以在控制台 **大模型（Models）** 页直接填写并保存（存于服务端 SQLite，按用户隔离，不写入镜像）。

未配置时系统自动走 **零接入路径**：358 条敏感词规则（七类风险词条） + 四维度正则引擎，报告会如实声明检测覆盖范围。

### 多用户与安全相关环境变量

| 变量 | 说明 |
|------|------|
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | 首次启动引导创建的超级管理员，密码必须由部署者显式指定（**不生成随机密码**）；未设置时不会创建任何账号，日志会提示，设好后重启即可 |
| `ALLOWED_ORIGINS` | 默认同源部署不开放跨域；确需跨域时逗号分隔显式配置 |
| `SESSION_COOKIE_SECURE` | 置 `1` 时会话 Cookie 仅走 HTTPS |
| `SSRF_ALLOW_PRIVATE` | 默认封禁内网/回环地址抓取（SSRF 防护）；本地演示需访问内网时置 `1` |

首次启动后请用管理员账号登录控制台，在「设置」页修改密码并创建普通用户。

### 忘记管理员密码（Docker 重置）

库中已有用户时引导不会重复执行，改环境变量不会重置已有账号的密码。直接在运行中的容器里重置：

```bash
docker exec ingrid-agent python -c "
from app.auth import hash_password, reset_login_rate
from app import db

NEW = 'your-new-password'   # 改成新密码（至少 8 位）
u = db.get_user_by_name('admin')
assert u, 'admin not found'
salt, digest = hash_password(NEW)
db.update_user(u['id'], password_hash=digest, salt=salt, status='active')
db.delete_user_sessions(u['id'])   # 踢掉旧会话
reset_login_rate('admin', '*')     # 清掉登录限流锁定
print('password reset for user:', u['username'])
"
```

重置立即生效，无需重启容器；登录后请再自行修改为正式密码。

---

## 架构

```
┌──────────────────────────────────┐        ┌──────────────────────────────────────┐
│  UI  (nginx, :18271)             │  /api  │  Agent  (FastAPI, :8000)              │
│  ├─ pages/  扫描/项目/报告/设置  │ ─────► │  ├─ engine      扫描引擎(线程/并发/停止恢复)
│  ├─ services/ REST 客户端        │        │  ├─ pipeline.ocr    RapidOCR 中英
│  └─ demo/   内置演示商品页       │        │  ├─ pipeline.rules  敏感词 + 四维度规则
└──────────────────────────────────┘        │  ├─ pipeline.rag    BM25 法规检索
         ▲                                  │  ├─ pipeline.llm    OpenAI 兼容
         │  下载 extension.zip              │  ├─ pipeline.fetch  页面抓取 / 商品抽取
┌────────┴─────────────────────────┐        │  ├─ pipeline.image_review  商品图审查
│  extension/ (Chrome MV3)         │  POST  │  ├─ pipeline.review 审查编排(规则→LLM)
│  ├─ content.js  悬浮按钮+页面源码 │ ─────► │  ├─ pipeline.report HTML 可视化报告
│  ├─ background.js 送 /api/scans/unified   │  ├─ references/   法规知识库(RAG)
│  └─ marker.js   控制台安装标记    │        │  └─ SQLite（卷 agent-data 持久化）
└──────────────────────────────────┘        └──────────────────────────────────────┘
```

- **UI/**：纯静态前端（原生 HTML/JS，Nerv 设计系统），nginx 伺服并把 `/api` 反向代理到 Agent，无 CORS；构建时把 `extension/` 打包成 `extension.zip` 供下载。
- **Agent/**：审查服务。`references/` 的 7 部法规知识库（广告法 / 跨境法规 / 平台政策 / 商标知产 / eBay 政策 / 敏感词 / 升级分诊）同时服务于：① 内置规则引擎（358 条词条）；② BM25 检索增强，为 LLM 提供上下文。
- **extension/**：Chrome MV3 扩展，把浏览器当前页源码直送后端，**绕过登录墙与反爬**（Amazon / Shopee / Temu 等后端抓不到的平台）。

---

## 功能

| 能力 | 说明 |
|------|------|
| **Exact Scan** | 粘贴商品 URL → 8 阶段流水线：URL 校验 → 页面发现 → 商品识别 → 信息抽取 → **图片提取** → OCR → 合规分析 → 报告生成。真实抓取页面、解析 JSON-LD/OG、下载图片、OCR 识别图中文字、规则 + LLM 审查 |
| **Search Scan** | 平台 + 关键词 → 平台搜索页 / DuckDuckGo 站内搜索真实发现商品页 → 并发分析（并发数可在 Settings 调）。搜索不可达时自动降级到内置 demo 目录（任务标注 `demoFallback`），流水线其余环节照常真实执行 |
| **统一扫描（扩展）** | 商品页点击左侧「直送」悬浮按钮 → 滚动加载整页后当前页源码直送 `/api/scans/unified`，采用哪种方式由后端按**已配置的模型**自动决定：配了视觉模型 → 页面源码审查 + 页面图片审查（每张图片送视觉模型独立审查画面 + OCR 图片文字送语言模型，双重检测）、跨来源去重 + AI 综合总结；只配语言模型 → 页面源码审查 + OCR 图片文字送语言模型；未配置模型 → 仅内置规则库文字匹配。适用于登录后 / 反爬页面 |
| **商品图片审查** | 「New」页文本直审下方上传同一商品 1–8 张图片（JPEG/PNG/WebP，单张 ≤ 8 MiB、合计 ≤ 32 MiB）→ 5 阶段：图片加载 → OCR → 文字合规分析 → 视觉画面分析 → 报告生成。视觉模型独立配置，未配置时本地 OCR + 规则照常产出，但报告如实标记「审查不完整」，**不得判定通过** |
| **文本直审（Quick Review）** | 粘贴任意语种文案，立即返回敏感词 / 合规扫描结果与整体评级 |
| **报告** | 任务级报告含严重度统计、逐条 findings（定位原文 + 法规依据 + 整改建议 + 合规重写）；一键下载 **HTML 可视化报告**（原图热点框高亮违规文字区域 + 检测覆盖声明） |
| **停止 / 恢复** | 运行中的扫描可 Stop、随时 Resume；服务重启后遗留任务自动标记为 stopped |
| **多用户认证** | 会话 Cookie + CSRF 防护 + 登录限流；每用户数据（任务/设置/知识库/规则）按属主隔离，越权一律 404；浏览器扩展用 API Token（Bearer）送审 |
| **组件化仪表盘** | 12 个可编排组件（扫描趋势 / 流水线阶段 / LLM 质量 / 知识库状态 / 风险分布 / 待办等），布局按用户保存 |
| **人工复核** | finding 六态复核（待复核/已确认/已驳回/需补证据/不确定/已修复），结论独立存储并留痕历史，AI 原文永不被修改 |
| **法规知识库** | 上传 PDF/TXT/MD/DOCX 法规文档，自动提取分块入 BM25 索引；个人库/公共库（仅 admin 维护）；时效标记与检索测试 |
| **LLM 输入规则** | 按平台/市场/品类/语言匹配规则，命中时向扫描注入指定知识库与审查侧重提示；任务创建时记录规则版本快照；支持干跑测试 |
| **管理后台** | admin 专属：用户管理（建/停/删/重置密码）、审计日志、平台总览；最后一个可用管理员受保护不可停用/删除 |
| **大模型配置** | LLM / 视觉模型 / OCR 三标签页独立配置，Test Connection 为真实探测（视觉模型测试发送程序生成的图片验证理解能力） |
| **设置** | 合规代理端点、扫描并发/重试/超时参数、界面语言、API Token 管理 |

---

## 支持的平台

商品页抓取与抽取内置 **25 个平台画像**（`PLATFORM_PROFILES`），控制台下拉提供 **22 个平台**：

| 区域 | 平台 |
|------|------|
| 国际 | Amazon、eBay、Walmart、AliExpress、Etsy、Shopify、Temu |
| 亚太 | Shopee、Lazada、Rakuten、Mercari、Coupang、Flipkart |
| 欧洲 | Allegro、OTTO、Zalando、Ozon、Wildberries |
| 拉美 | MercadoLibre |
| 中国 | 淘宝、天猫、京东（另含 1688 / 苏宁 / 唯品会画像） |

各平台按真实页面结构适配标题 / 价格 / 五点 / 描述 / 品牌 / 卖家 / 图集选择器，哈希类名（CSS Module）用前缀匹配。

---

## 商品信息抽取与图片提取

图片提取是本项目的重点与难点，专门做了多层处理：

1. **多通道采图**：`<img>`、`<link imagesrcset>`、`<source srcset>`、style 背景图、`data-*` 直链（如 MercadoLibre `data-zoom`、Wildberries `data-src-pb`）。
2. **主图区域圈定**：`primary_image_class_prefixes` + `_match_primary` 标记当前是否在主图区，主图优先生成；Ozon / Wildberries 用 `image_only_primary` **只收主图区**，避免混入推荐位商品图（会 OCR 出无关商品）。
3. **图床尺寸归一化**：各平台缩略图统一升为原图并折叠同图不同分辨率 —— eBay `s-l140→s-l1600`、淘宝 `_60x60→原图`、Flipkart `/image/<宽>/<高>/→1500/1500/`、Allegro `/sNNN/→/original/`、Zalando `imwidth=1800`、Ozon 去 `wc*` 尺寸段、Wildberries `/c246x328/→/images/big/` 等。
4. **噪声拒收**：图标 / 精灵图 / 占位图 / 评论买家秀 / 店铺 logo / 尺寸小于 300px 的图不进图集，单商品图集上限 24 张。
5. **懒加载**：`src` 为占位 gif 时从 `data-src` 等属性取真图；保存页里被改写成 `_files/` 的本地路径不影响其解析通道。

---

## 风险覆盖（四维度）

| 维度 | 内容 |
|------|------|
| A · 知识产权 | 商标/品牌词（Apple、Nike、Disney…）、侵权暗示（style/inspired/同款/平替） |
| B · 广告违规 | 绝对化用语（中英）、虚假保证、无依据背书（FDA/临床/医生推荐）、医疗功效声称 |
| C · 平台政策 | 联系方式/外链、促销价格信息、评论操控（好评返现/5-star） |
| D · 跨境法规 | 认证声称（CE/FCC/RoHS 需举证）、危险品/出口管制暗示、政治敏感词 |

> **查不到不等于安全**：在审未公开的专利、刚受理的商标、未入库的版权登记，任何路径都看不见。每份报告均含检测覆盖声明，隐去覆盖范围的报告比没有报告更危险。

---

## API 摘要

```
POST /api/scans/exact        { target }                                 创建精确扫描
POST /api/scans/search       { platform, keyword }                      创建搜索扫描
POST /api/scans/images       multipart(files, productName, brand, …)     上传商品图片并创建任务
POST /api/scans/unified      multipart(url, html, …)                     统一扫描（扩展直送页面源码，按已配模型自动选路）
GET  /api/scans/mode                                                    当前账号的扫描方式（扩展据此提示审查方式）
GET  /api/scans | /api/scans/{id} | /api/scans/{id}/status              任务列表 / 详情 / 轮询
POST /api/scans/{id}/stop | /resume                                     停止 / 恢复
DELETE /api/scans/{id} | /api/reports/{id}                              删除任务 / 报告
GET  /api/reports | /api/reports/{id}                                   报告列表 / 详情
GET  /api/reports/{id}/html                                             下载 HTML 可视化报告
GET  /api/products/{id} | /ocr | /findings | /images/{filename}         商品详情 / OCR / findings / 图片
GET  /api/findings/{id}                                                 单条 finding
POST /api/review             { text, platform }                         文本直审
GET/PUT /api/reviews/{finding_id}                                       人工复核结论（六态 + 历史留痕）
GET/PUT /api/dashboard/layout                                           仪表盘布局（按用户）
GET  /api/metrics/{scan-trends|pipeline-stages|llm-quality|kb-status|risk-distribution|todos}
GET/POST/PUT/DELETE /api/kb[/…]      GET /api/kb-search                 法规知识库与检索测试
GET/POST/PUT/DELETE /api/rules[/…]   POST /api/rules/test               LLM 输入规则与干跑测试
POST /api/auth/login|logout        GET /api/auth/me                     认证（CSRF 保护）
GET/POST/DELETE /api/auth/tokens                                        API Token（浏览器扩展）
GET/POST/PUT/DELETE /api/admin/users GET /api/admin/audit|overview      管理后台（admin）
GET/PUT /api/settings        POST /api/settings/test                    设置与真实连通性测试
GET  /api/health                                                        健康检查
```

---

## 开发

```bash
# 后端
cd Agent
pip install -r requirements.txt
uvicorn app.main:app --port 8000

# 前端（任意静态服务器，需把 /api 代理到 :8000；后端已放开 CORS 亦可直连）
cd UI
python -m http.server 18271

# 测试
cd Agent && python -m pytest -q          # 后端：136 passed
bun UI/tests/image-review.test.js        # 前端控制器
```

---

## 目录结构

```
├── Agent/           审查服务（FastAPI）：pipeline 流水线 / references 法规知识库 / tests
├── UI/              静态控制台（原生 HTML/JS + nginx）：pages / services / js / css / demo / img
├── extension/       Chrome MV3 扩展：商品页直送（统一扫描）
├── images/          品牌图标（icon-black / icon-white，README 与 UI 共用）
├── .traces/          工作留痕（每轮改动的程序修改 / 功能新增 / 验证记录）
├── docker-compose.yml
└── README.md
```

---

## 工作留痕

每轮改动的记录存于 `.traces/`，按 `.traces/YYYYMMDD-主题/` 分目录，内含 `README.md`（总览）、`程序修改.md`、`功能新增.md`、`验证记录.md`。
