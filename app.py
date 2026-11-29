#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""象棋分析 · 桌面启动器 / 单文件入口

同一进程里起服务，再用"无地址栏应用窗口"打开界面：
- 不 spawn 自己（单文件 exe 里 spawn 会重新解包，既慢又容易出岔子）；
- 关窗口 = 结束整进程，引擎子进程一并回收。

参数：
  --check     只做自检（起服务、查引擎），结果写到 <数据目录>/check.txt
  --no-window 只起服务，不开窗口
"""
import ctypes
import json
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent
RES_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))

TITLE = "象棋分析"
PREF_PORT = int(os.environ.get("PORT", "8765"))
WIN_W, WIN_H = 1290, 940


def writable(d):
    try:
        d.mkdir(parents=True, exist_ok=True)
        p = d / ".probe"
        p.write_text("x", encoding="utf-8")
        p.unlink()
        return True
    except Exception:
        return False


def pick_dir(cands, fallback):
    for c in cands:
        if c and writable(c):
            return c
    return Path.cwd() / fallback


TMP = Path(os.environ.get("TEMP") or os.environ.get("TMP") or APP_DIR)
LOCAL = Path(os.environ.get("LOCALAPPDATA") or APP_DIR)
DATA = pick_dir([APP_DIR / ".runtime", LOCAL / "XiangqiLab", TMP / "XiangqiLab"], "xiangqi-runtime")
PROFILE = pick_dir([TMP / "XiangqiLab-profile", DATA / "profile"], "profile")
DATA.mkdir(parents=True, exist_ok=True)
APP_LOG = DATA / "app.log"
CHECK_OUT = DATA / "check.txt"

# 单文件 + 无控制台时，stdout/stderr 是空的；接到日志文件上，方便排错
if FROZEN:
    try:
        _fh = open(DATA / "console.log", "a", buffering=1, encoding="utf-8", errors="replace")
        sys.stdout = _fh
        sys.stderr = _fh
    except Exception:
        pass


def log(msg):
    try:
        with open(APP_LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(msg) + "\n")
    except Exception:
        pass


def box(text, icon=0x10):
    try:
        ctypes.windll.user32.MessageBoxW(0, text, TITLE, icon)
    except Exception:
        log("BOX: " + text)


def get_json(url, timeout=1.5):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read())


EXPECT = [None, None]


def healthy(port, timeout=1.5):
    try:
        d = get_json("http://127.0.0.1:%d/api/health" % port, timeout)
    except Exception:
        return False
    if not d.get("ok"):
        return False
    # 只认自己这个版本的服务，避免复用到残留的旧进程
    if EXPECT[0] and (d.get("app") != EXPECT[0] or d.get("ver") != EXPECT[1]):
        log("port %d has an incompatible server (app=%s ver=%s)" % (port, d.get("app"), d.get("ver")))
        return False
    return True


def port_in_use(port):
    with socket.socket() as s:
        s.settimeout(0.25)
        return s.connect_ex(("127.0.0.1", port)) == 0


def wait_healthy(port, seconds=40):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if healthy(port, 1.2):
            return True
        time.sleep(0.25)
    return False


def tail(path, n=1500):
    try:
        return path.read_text(encoding="utf-8", errors="replace")[-n:]
    except Exception:
        return "（无日志）"


def fit_window():
    """按屏幕工作区收缩窗口，避免在小屏上被裁掉底部。"""
    try:
        u = ctypes.windll.user32
        sw, sh = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
    except Exception:
        return WIN_W, WIN_H
    return min(WIN_W, sw - 120), min(WIN_H, sh - 160)


def find_browser():
    for p in (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ):
        if os.path.isfile(p):
            return p
    return None


def open_native(url):
    """用 pywebview 起一个真正的原生窗口（失败返回 None，由调用方回退）。"""
    try:
        from webview.platforms import winforms  # noqa: F401  预检 .NET 后端
        import webview
    except Exception as exc:  # noqa: BLE001
        log("pywebview unavailable: %s" % exc)
        return None
    try:
        w, h = fit_window()
        webview.create_window(
            "象棋分析", url,
            width=w, height=h,
            background_color="#10141a",
            text_select=False,
        )
        log("native window opened")
        webview.start()
        log("native window closed")
        return 0
    except Exception as exc:  # noqa: BLE001
        log("pywebview failed: %s" % exc)
        return None


def open_window(url):
    exe = find_browser()
    if not exe:
        log("no chromium browser, fallback")
        webbrowser.open(url)
        return 0
    w, h = fit_window()
    args = [
        exe, "--app=" + url,
        "--window-size=%d,%d" % (w, h),
        "--user-data-dir=" + str(PROFILE),
        "--no-first-run", "--no-default-browser-check",
        "--disable-features=Translate,TranslateUI",
        "--disable-background-networking", "--disable-sync", "--disable-extensions",
    ]
    log("launch window: " + exe)
    try:
        return subprocess.Popen(args).wait()
    except Exception as exc:
        log("window failed: %s" % exc)
        webbrowser.open(url)
        return 0


def run():
    log("---- start ---- frozen=%s data=%s" % (FROZEN, DATA))

    sys.path.insert(0, str(RES_DIR / "web"))
    try:
        import server  # noqa: E402
    except Exception as exc:  # noqa: BLE001
        log("import server failed\n" + traceback.format_exc())
        box("加载服务模块失败：%s\n\n%s" % (exc, tail(APP_LOG, 800)))
        return 1

    EXPECT[0], EXPECT[1] = getattr(server, "APP_ID", None), getattr(server, "APP_VER", None)

    check = "--check" in sys.argv
    no_window = "--no-window" in sys.argv

    httpd = None
    if healthy(PREF_PORT):
        port = PREF_PORT
        log("reuse running server on %d" % port)
    else:
        httpd, port = server.make_server(PREF_PORT)
        if httpd is None:
            box("端口 %d 起连续 20 个都被占用，请先关掉占用的程序。" % PREF_PORT)
            return 1
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        log("server started on %d" % port)
        if not wait_healthy(port, 45):
            box("服务启动失败。\n\n" + tail(DATA / "console.log", 1200))
            server.shutdown_engine()
            return 1

    url = "http://127.0.0.1:%d/" % port
    health = {}
    try:
        health = get_json(url + "api/health", 3)
    except Exception:
        pass
    log("url %s engine=%s" % (url, health.get("engine")))

    if check:
        page_ok, page_len = False, 0
        try:
            with urllib.request.urlopen(url, timeout=8) as r:
                page = r.read()
            page_len = len(page)
            page_ok = b"eval-num" in page and b"app.js" in page
        except Exception as exc:
            log("page check failed: %s" % exc)
        CHECK_OUT.write_text(
            "url=%s\nok=%s\nengine=%s\npath=%s\npage=%s(%d)\nfrozen=%s\ndata=%s\n" % (
                url, health.get("ok"), health.get("engine"), health.get("path"),
                page_ok, page_len, FROZEN, DATA),
            encoding="utf-8")
        print(CHECK_OUT.read_text(encoding="utf-8"))
        server.shutdown_engine()
        if httpd:
            httpd.shutdown()
        return 0 if health.get("ok") else 2

    if no_window:
        print(url, flush=True)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        server.shutdown_engine()
        return 0

    t0 = time.time()
    code = open_native(url)
    if code is None:
        log("falling back to browser app-mode window")
        code = open_window(url)
    elapsed = time.time() - t0
    log("window exit code=%s after %.1fs" % (code, elapsed))

    if elapsed < 3.0:
        # Edge 已经在运行时，--app 会把窗口交给已有进程、自己立刻退出（返回码 0）。
        # 这说明窗口其实已经开了，绝不能再去开一个浏览器标签页。
        log("window handed off to a running browser instance (code=%s); keep server up" % code)
        if code not in (0, None):
            # 非 0 才算真失败，这时才退回浏览器
            log("window really failed, fallback to default browser")
            webbrowser.open(url)
            box("应用窗口没能启动（%s）。已改用默认浏览器打开，功能一样。\n\n"
                "地址：%s\n\n详情见 %s" % (code, url, APP_LOG), 0x40)
        return 0

    server.shutdown_engine()
    if httpd:
        httpd.shutdown()
    log("closed")
    return 0


def main():
    try:
        rc = run()
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        log("FATAL\n" + traceback.format_exc())
        box("启动失败：%s\n\n%s" % (exc, tail(APP_LOG, 700)))
        rc = 1
    # 单文件模式下确保进程立刻退出，不留下 daemon 线程
    if FROZEN:
        os._exit(rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())