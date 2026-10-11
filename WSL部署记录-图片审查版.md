# WSL 部署记录 · 图片审查版（2026-10-10）

> 本文件由实际操作记录，以此为准。同目录的 `WSL部署说明.md` 是从旧项目拷来的，描述的是**旧版**（18271）。

## 一、当前运行状态

| 版本 | WSL 位置 | 地址 | 状态 |
|---|---|---|---|
| **图片审查版**（新） | `/www/wwwroot/compliance-scanner-images` | **http://localhost:18272** | ✅ 运行中 |
| 原版（文本/扩展） | `/www/wwwroot/compliance-scanner` | http://localhost:18271 | ⏸ **已停止**，数据卷完整保留 |

两版**互不干扰**：端口不同（18271 / 18272）、compose 项目名不同（`compliance-scanner` / `compliance-scanner-images-20261010`）、数据卷各自独立，因此不共享报告与设置。

**随时切回旧版**（不会影响新版）：

```bash
cd /www/wwwroot/compliance-scanner && docker compose start
```

彻底清理旧版（**会保留数据卷**）：

```bash
cd /www/wwwroot/compliance-scanner && docker compose down
# 若要连数据一起删（不可恢复）：docker compose down -v
```

## 二、本次做了什么

1. **停掉旧版**：`docker compose stop` —— 特意**没有用 `down`**，旧版的报告/设置/图片都在卷 `compliance-scanner_agent-data` 里，随时可恢复。
2. **拷贝新版到 WSL 本地盘**：`/mnt/c/...` → `/www/wwwroot/compliance-scanner-images`（1.5 MB）。
   不在 `/mnt/c`（9p 文件系统）上构建，速度与权限都更稳。
3. **只给副本的两个 Dockerfile 加国内镜像源**（原文件备份为 `*.orig`）：

| 文件 | 改动 |
|---|---|
| `Agent/Dockerfile` | apt `deb.debian.org` → `mirrors.ustc.edu.cn`；新增 `/etc/apt/apt.conf.d/99retry`（`Acquire::Retries 5`、关闭 pipelining）；pip 加 `-i https://mirrors.ustc.edu.cn/pypi/simple --retries 10 --timeout 60` |
| `UI/Dockerfile` | apk `dl-cdn.alpinelinux.org` → `mirrors.ustc.edu.cn` |

4. **构建并启动**：`docker compose up -d --build` → 镜像 `…-agent` 898 MB、`…-ui` 49.4 MB。
   构建复用了旧版的基础层缓存（apt 一步命中缓存），**无 403、无报错**。

## 三、验证结果（真实执行）

| 项目 | 结果 |
|---|---|
| 容器状态 | `…-agent-1` healthy、`…-ui-1` `0.0.0.0:18272->80` |
| 健康检查 | `ocr.ok=true`（RapidOCR PP-OCRv4 中英）、知识库 **102 chunks / 6 部法规** |
| 端口 | 只监听 18272；18271 已释放 |
| 前端入口 | 「新建」页存在**商品图片审查**区块；前端由 `UI/services/scanService.js:32` 调 `POST /api/scans/images` |
| **图片审查端到端** | 上传 demo 两张图 + 商品名/品牌/平台 → 任务 `type=images`、`source=upload`、**completed** |
| └ 图片落盘 | `/srv/data/images/PROD-864BB/{0.png,1.png}` |
| └ OCR | 2 段：`en 0.974`、`zh 0.968`（中文图识别出「最好用第一名 · 治疗失眠根治焦虑 · 微信下单…好评返现」） |
| └ findings | **19 条**（High 15 / Medium 4） |
| └ HTML 报告 | HTTP 200，**150 KB** |
| **超大上传保护** | 40 MiB 上传 → **413**（nginx `34m` 先拦，Agent 侧另有 34 MiB 中间件兜底，不产生半成品任务） |

### 未配置视觉模型时的降级行为（值得肯定）

新版把"没审"写在了数据里，而不是靠人猜：

```json
product.vision    = [{"imageId":"IMG-1","status":"not_configured","message":"vision model not configured"}, …]
product.textReview= [{"imageId":"IMG-1","status":"not_configured","message":"llm model not configured"}, …]
```

HTML 报告中出现 **「不完整」×2、「人工复核」×39** 字样 —— 即报告明确声明本次图片审查不完整。
**本地 OCR + 规则审查照常产出结果，但不会假装"审查通过"。**

## 四、常用命令（新版）

```bash
cd /www/wwwroot/compliance-scanner-images
docker compose ps                 # 状态
docker compose logs -f --tail=100 agent
docker compose restart
docker compose stop               # 停新版（别加 -v）
docker compose up -d --build      # 改了代码后重建
```

## 五、配置视觉模型

网页 **Settings / 设置 → 视觉模型（图片审查）**，与原文本 LLM 配置**互相独立**：

- **Base URL**：OpenAI 兼容根地址，写到 `.../v1` 为止（不要写完整的 `/chat/completions`）
- **API Key**：只在网页里填，别贴到聊天或提交进项目
- **Model**：必须是**确实支持图片输入**的模型 ID（纯文本/推理模型不行）

也可用环境变量（网页里显式保存的值优先）：

```bash
export VISION_BASE_URL='https://你的服务/v1'
export VISION_MODEL='你的视觉模型ID'
read -rsp 'Vision API key: ' VISION_API_KEY; printf '\n'; export VISION_API_KEY
cd /www/wwwroot/compliance-scanner-images && docker compose up -d
```

⚠️ **网络可达性提醒**：容器里的 `localhost` 是容器自己。

- 视觉服务在**公网** → 直接用（注意 WSL 能出网，但 `google.com`/Docker Hub 不通，只有国内可达的服务才稳）。
- 视觉服务在**你的 Windows 上**（如本地跑的模型）→ 容器要绕两层 NAT 才能回到 Windows 宿主，通常**不通**。这时把模型放到 WSL 里跑（然后容器用 `host.docker.internal` 或 WSL 的 IP），或改用可公网访问的地址。
- 测试按钮会把**程序生成的小测试图**发给该服务，可能产生费用；不会上传你的商品图。

## 六、环境注意（排查先看这里）

1. 宝塔面板端口是 **1000**；宝塔已有站点 `www.biuumika.fun` 占用 80/443，**不要动**。本应用刻意用 18272 这种非标端口。
2. WSL **连不上 Docker Hub / Google**，但 `/etc/docker/daemon.json` 已配镜像源（daocloud / 1ms / kubesre），拉基础镜像没问题。
3. Windows 上的代理 `127.0.0.1:7897`（Clash 类）**WSL 用不了**：NAT 模式下网关 `10.0.0.1:7897` 拒绝连接（Allow-LAN 关闭）。除非改 `networkingMode=mirrored` 并 `wsl --shutdown`——**那会中断你的青龙面板与 collabora**，别贸然做。
4. Windows 重启后，需先有一次 WSL 启动动作（打开任意 WSL 终端即可），Docker 才会把这些容器拉起来。

## 七、安全边界（作者的说明 + 我的补充）

作者的 `图片审查部署说明.md` 已说明：该 API **没有登录/权限体系**，面向受信任的本地环境，不要暴露公网。补充两点实测事实：

- 容器端口映射是 `0.0.0.0:18272`，同网段设备可访问；**只想本机用的话，把 `docker-compose.yml` 改成 `"127.0.0.1:18272:80"`** 即可。
- 图片审查会把标准化后的图片**外发到你自己配置的视觉服务**——这是设计使然，但请确认对方的数据保留政策；不要上传他人未授权资料或不必要的个人信息。
