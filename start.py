#!/usr/bin/env python3
"""inGrid 本地启动器：不依赖 Docker、不依赖 nginx，一条命令启动 UI + Agent。

用法：
    python start.py
    python start.py --host 0.0.0.0 --port 18271
    python start.py --no-install --no-prompt

首次运行会创建 .venv 并安装 Agent/requirements.txt；之后直接复用。
"""

from __future__ import annotations

import argparse
import getpass
import http.client
import http.server
import io
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import webbrowser
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
AGENT_DIR = ROOT / "Agent"
UI_DIR = ROOT / "UI"
EXTENSION_DIR = ROOT / "extension"
VENV_DIR = ROOT / ".venv"
REQUIREMENTS = AGENT_DIR / "requirements.txt"
DEFAULT_UI_PORT = 18271
DEFAULT_API_PORT = 8000


def eprint(*args: object) -> None:
    print(*args, file=sys.stderr)


def venv_python() -> Path | None:
    candidates = (
        VENV_DIR / "Scripts" / "python.exe",
        VENV_DIR / "bin" / "python",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


CORE_MODULES = ("fastapi", "uvicorn", "httpx", "PIL", "multipart", "pypdf", "docx", "ddgs", "cryptography", "qrcode")


def has_agent_deps(python: Path | str) -> bool:
    """只检查启动 App 需要的顶层包；OCR 包是可降级依赖。"""
    code = (
        "import importlib.util as u; "
        f"mods={CORE_MODULES!r}; "
        "raise SystemExit(0 if all(u.find_spec(m) for m in mods) else 1)"
    )
    try:
        return subprocess.run(
            [str(python), "-c", code],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        ).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def has_ocr_dep(python: Path | str) -> bool:
    code = "import importlib.util as u; raise SystemExit(0 if u.find_spec('rapidocr_onnxruntime') else 1)"
    try:
        return subprocess.run(
            [str(python), "-c", code],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        ).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def python_version(python: Path | str) -> tuple[int, int] | None:
    try:
        result = subprocess.run(
            [str(python), "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode == 0:
            major, minor = result.stdout.strip().split(".")
            return int(major), int(minor)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        pass
    return None


def find_compatible_python() -> Path:
    """优先使用 RapidOCR 支持的 Python 3.10–3.12。"""
    if sys.version_info[:2] <= (3, 12):
        return Path(sys.executable)
    for name in ("python3.12", "python3.11", "python3.10"):
        found = shutil.which(name)
        if found:
            return Path(found)
    return Path(sys.executable)


def ensure_python(no_install: bool) -> Path:
    if sys.version_info < (3, 10):
        raise SystemExit("需要 Python 3.10+；当前是 %s" % sys.version.split()[0])

    python = venv_python()
    if python is None:
        if no_install:
            python = Path(sys.executable)
            if not has_agent_deps(python):
                raise SystemExit(
                    "当前 Python 缺少依赖，且指定了 --no-install。\n"
                    "请先运行：python -m pip install -r Agent/requirements.txt"
                )
            return python

        base = find_compatible_python()
        print(f"[setup] 使用 {base} 创建 .venv ...")
        subprocess.check_call([str(base), "-m", "venv", str(VENV_DIR)])
        python = venv_python()
        if python is None:
            raise SystemExit("创建 .venv 失败：找不到虚拟环境 Python")

    version = python_version(python)
    if version and version >= (3, 13):
        eprint(
            "[warn] 当前虚拟环境是 Python %d.%d；RapidOCR 仅支持 Python <3.13，"
            "OCR 将降级为不可用。安装 Python 3.12 后删除 .venv 再运行可获得完整 OCR。"
            % version
        )

    if has_agent_deps(python):
        if not has_ocr_dep(python):
            eprint("[warn] 未安装 RapidOCR；OCR 不可用，其余规则 / LLM / 报告链路仍可运行。")
        return python

    if no_install:
        raise SystemExit(
            ".venv 已存在但缺少依赖，且指定了 --no-install。\n"
            "请先运行：%s -m pip install -r Agent/requirements.txt" % python
        )

    print("[setup] 安装 Agent 依赖（首次运行可能需要几分钟）...")
    subprocess.check_call([str(python), "-m", "pip", "install", "--upgrade", "pip"])
    subprocess.check_call([str(python), "-m", "pip", "install", "-r", str(REQUIREMENTS)])
    if not has_agent_deps(python):
        raise SystemExit("依赖安装后仍无法导入；请检查 requirements.txt 与网络代理")
    if not has_ocr_dep(python):
        eprint("[warn] 未安装 RapidOCR；OCR 不可用，其余规则 / LLM / 报告链路仍可运行。")
    return python


def data_dir() -> Path:
    configured = os.environ.get("AGENT_DATA_DIR", "").strip()
    return Path(configured) if configured else AGENT_DIR / "data"


def admin_exists() -> bool:
    db_path = data_dir() / "compliance.db"
    if not db_path.is_file():
        return False
    try:
        with sqlite3.connect(str(db_path)) as conn:
            row = conn.execute("SELECT 1 FROM users LIMIT 1").fetchone()
            return row is not None
    except sqlite3.DatabaseError:
        return False


def ensure_admin(no_prompt: bool) -> None:
    if os.environ.get("ADMIN_PASSWORD", "").strip():
        return
    if admin_exists():
        return
    if no_prompt:
        eprint(
            "[warn] 未设置 ADMIN_PASSWORD，且库中还没有用户；服务会启动，但无法登录。\n"
            "       设置 ADMIN_PASSWORD 后重启，或去掉 --no-prompt 交互输入。"
        )
        return
    if not sys.stdin.isatty():
        raise SystemExit(
            "首次启动需要管理员密码。请设置 ADMIN_PASSWORD 后重试，例如：\n"
            "  Windows PowerShell: $env:ADMIN_PASSWORD=\"your-strong-password\"; python start.py\n"
            "  macOS / Linux:     ADMIN_PASSWORD=\"your-strong-password\" python3 start.py"
        )
    password = getpass.getpass("首次启动，请设置 admin 密码（至少 8 位；直接回车跳过）：")
    if password:
        os.environ["ADMIN_PASSWORD"] = password
    else:
        eprint("[warn] 未设置管理员密码；服务会启动，但无法登录。")


def port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError:
            return True
    return False


def build_extension_zip() -> bytes | None:
    if not EXTENSION_DIR.is_dir():
        return None
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(EXTENSION_DIR.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(EXTENSION_DIR).as_posix())
    return buffer.getvalue()


class LocalServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class Handler(http.server.SimpleHTTPRequestHandler):
    api_host = "127.0.0.1"
    api_port = DEFAULT_API_PORT
    extension_zip: bytes | None = None

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, directory=str(UI_DIR), **kwargs)

    def log_message(self, fmt: str, *args: object) -> None:
        sys.stderr.write("[ui] " + (fmt % args) + "\n")

    def do_GET(self) -> None:  # noqa: N802
        path = urllib.parse.urlsplit(self.path).path
        if path in ("/", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "/pages/dashboard.html")
            self.end_headers()
            return
        if path == "/extension.zip":
            self._serve_extension()
            return
        if path.startswith("/api/"):
            self._proxy()
            return
        super().do_GET()

    def do_HEAD(self) -> None:  # noqa: N802
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith("/api/"):
            self._proxy()
            return
        super().do_HEAD()

    def do_POST(self) -> None:  # noqa: N802
        self._proxy()

    def do_PUT(self) -> None:  # noqa: N802
        self._proxy()

    def do_PATCH(self) -> None:  # noqa: N802
        self._proxy()

    def do_DELETE(self) -> None:  # noqa: N802
        self._proxy()

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Allow", "GET, HEAD, POST, PUT, PATCH, DELETE, OPTIONS")
        self.end_headers()

    def _serve_extension(self) -> None:
        if not self.extension_zip:
            self.send_error(404, "extension.zip not found")
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Length", str(len(self.extension_zip)))
        self.send_header("Content-Disposition", 'attachment; filename="extension.zip"')
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(self.extension_zip)

    def _proxy(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        target = parsed.path
        if parsed.query:
            target += "?" + parsed.query

        length_header = self.headers.get("Content-Length", "0")
        try:
            body_length = int(length_header or "0")
        except ValueError:
            body_length = 0
        body = self.rfile.read(body_length) if body_length else None

        skip = {
            "host",
            "connection",
            "proxy-connection",
            "content-length",
            "transfer-encoding",
        }
        headers = {
            key: value
            for key, value in self.headers.items()
            if key.lower() not in skip
        }
        headers["Host"] = f"{self.api_host}:{self.api_port}"
        headers["X-Forwarded-For"] = self.client_address[0]
        if body is not None:
            headers["Content-Length"] = str(len(body))

        conn = http.client.HTTPConnection(self.api_host, self.api_port, timeout=300)
        try:
            conn.request(self.command, target, body=body, headers=headers)
            response = conn.getresponse()
            payload = response.read()
        except (OSError, http.client.HTTPException) as exc:
            self.send_error(502, f"Agent unavailable: {exc}")
            return
        finally:
            conn.close()

        self.send_response(response.status, response.reason)
        for key, value in response.getheaders():
            if key.lower() in {"content-length", "transfer-encoding", "connection", "keep-alive"}:
                continue
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)


def start_backend(python: Path, api_host: str, api_port: int) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    cmd = [
        str(python),
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        api_host,
        "--port",
        str(api_port),
    ]
    print(f"[agent] 启动 FastAPI: http://{api_host}:{api_port}")
    return subprocess.Popen(cmd, cwd=str(AGENT_DIR), env=env)


def wait_for_health(api_host: str, api_port: int, backend: subprocess.Popen[bytes]) -> None:
    url = f"http://{api_host}:{api_port}/api/health"
    deadline = time.time() + 60
    while time.time() < deadline:
        if backend.poll() is not None:
            raise SystemExit(f"Agent 启动失败（exit {backend.returncode}），请查看上面的日志。")
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    print(f"[agent] 健康检查通过: {url}")
                    return
        except OSError:
            pass
        time.sleep(0.5)
    raise SystemExit("Agent 健康检查超时（60 秒）。请检查依赖、端口与上面的日志。")


def stop_backend(backend: subprocess.Popen[bytes] | None) -> None:
    if backend is None or backend.poll() is not None:
        return
    print("[agent] 停止后端 ...")
    backend.terminate()
    try:
        backend.wait(timeout=5)
    except subprocess.TimeoutExpired:
        backend.kill()
        backend.wait(timeout=5)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="inGrid 本地启动器（无 Docker）")
    parser.add_argument("--host", default="127.0.0.1", help="UI 监听地址，默认 127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_UI_PORT, help="UI 端口，默认 18271")
    parser.add_argument("--api-port", type=int, default=DEFAULT_API_PORT, help="Agent 端口，默认 8000")
    parser.add_argument("--no-install", action="store_true", help="不创建/安装 .venv，使用当前 Python")
    parser.add_argument("--no-prompt", action="store_true", help="不交互询问管理员密码（CI/自动化）")
    parser.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not (AGENT_DIR / "app" / "main.py").is_file():
        raise SystemExit(f"找不到 Agent 应用：{AGENT_DIR}")
    if not UI_DIR.is_dir():
        raise SystemExit(f"找不到 UI 目录：{UI_DIR}")

    python = ensure_python(args.no_install)
    ensure_admin(args.no_prompt)

    if port_in_use(args.host, args.port):
        raise SystemExit(f"UI 端口已被占用：{args.host}:{args.port}")
    if port_in_use("127.0.0.1", args.api_port):
        raise SystemExit(f"Agent 端口已被占用：127.0.0.1:{args.api_port}")

    extension_zip = build_extension_zip()
    Handler.api_host = "127.0.0.1"
    Handler.api_port = args.api_port
    Handler.extension_zip = extension_zip

    backend: subprocess.Popen[bytes] | None = None
    server: LocalServer | None = None
    try:
        backend = start_backend(python, "127.0.0.1", args.api_port)
        wait_for_health("127.0.0.1", args.api_port, backend)

        server = LocalServer((args.host, args.port), Handler)
        url = f"http://127.0.0.1:{args.port}"
        print()
        print("=" * 58)
        print("  inGrid 已启动（无 Docker）")
        print(f"  控制台: {url}")
        print(f"  健康检查: {url}/api/health")
        print("  按 Ctrl+C 停止")
        print("=" * 58)
        print()
        if args.open:
            webbrowser.open(url)
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[app] 收到 Ctrl+C，正在退出 ...")
    except OSError as exc:
        eprint(f"[app] 启动失败：{exc}")
        return 1
    finally:
        if server is not None:
            server.server_close()
        stop_backend(backend)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
