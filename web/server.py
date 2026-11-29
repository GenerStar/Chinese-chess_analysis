#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""象棋分析 Web 后端：静态站点 + Pikafish UCI 桥接 + 照片识别（仅标准库）。"""
import base64
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent
FROZEN = bool(getattr(sys, "frozen", False))
BASE = Path(getattr(sys, "_MEIPASS", ROOT)) if FROZEN else ROOT
PUBLIC = (BASE / "web" / "public") if FROZEN else (ROOT / "public")
PROJECT = BASE if FROZEN else ROOT.parent
ENGINE_DIRS = ([BASE / "engine" / "dist", BASE / "engine"] if FROZEN
               else [ROOT.parent / "engine" / "dist", ROOT.parent / "engine", ROOT / "engine"])

PORT = int(os.environ.get("PORT", "8765"))
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

sys.path.insert(0, str(ROOT))
try:
    import recognize
except Exception:  # noqa: BLE001
    recognize = None


def find_engine():
    env = os.environ.get("PIKAFISH")
    if env and Path(env).is_file():
        return Path(env)
    for d in ENGINE_DIRS:
        if not d.is_dir():
            continue
        for pat in ("Pikafish*.exe", "pikafish*.exe", "Pikafish*", "pikafish*"):
            for f in sorted(d.glob(pat)):
                if f.is_file() and f.suffix.lower() in ("", ".exe"):
                    return f
    return None


class EngineDead(RuntimeError):
    pass


class Engine:
    def __init__(self, exe):
        self.exe = Path(exe)
        self.lock = threading.Lock()
        self.proc = None
        self.q = queue.Queue()
        self.name = "unknown"

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self):
        self.proc = subprocess.Popen(
            [str(self.exe)], cwd=str(self.exe.parent),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, creationflags=NO_WINDOW,
        )
        threading.Thread(target=self._reader, daemon=True).start()
        self.send("uci")
        for line in self._until(lambda s: s == "uciok", 20):
            if line.startswith("id name "):
                self.name = line[8:].strip()
        self.send("setoption name Threads value 8")
        self.send("setoption name Hash value 512")
        self.send("setoption name UCI_ShowWDL value true")
        self.send("isready")
        self._until(lambda s: s == "readyok", 20)

    def _reader(self):
        try:
            for line in self.proc.stdout:
                self.q.put(line.rstrip("\r\n"))
        except Exception:
            pass
        finally:
            self.q.put(None)

    def send(self, cmd):
        if not self.alive():
            raise EngineDead("引擎进程已退出")
        try:
            self.proc.stdin.write(cmd + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError) as exc:
            raise EngineDead("引擎写入失败：%s" % exc)

    def _next(self, timeout=30.0):
        try:
            line = self.q.get(timeout=timeout)
        except queue.Empty:
            raise EngineDead("引擎响应超时")
        if line is None:
            raise EngineDead("引擎进程已退出")
        return line

    def _until(self, pred, timeout=30.0):
        seen, deadline = [], time.time() + timeout
        while True:
            line = self._next(max(0.1, deadline - time.time()))
            seen.append(line)
            if pred(line):
                return seen

    def analyse(self, fen, movetime=800, multipv=3, searchmoves=None):
        with self.lock:
            if not self.alive():
                raise EngineDead("引擎进程已退出")
            st = time.time()
            self.send("setoption name MultiPV value %d" % multipv)
            self.send("isready")
            self._until(lambda s: s == "readyok")
            self.send("position fen " + fen)
            go = "go movetime %d" % int(movetime)
            if searchmoves:
                go += " searchmoves " + " ".join(searchmoves)
            self.send(go)

            table, best = {}, None
            deadline = time.time() + movetime / 1000.0 + 30
            while True:
                line = self._next(max(0.1, deadline - time.time()))
                if line.startswith("info") and " pv " in line:
                    parsed = parse_info(line)
                    if parsed:
                        table[parsed["multipv"]] = parsed
                elif line.startswith("bestmove"):
                    parts = line.split()
                    best = parts[1] if len(parts) > 1 else None
                    break
            return {
                "bestmove": best,
                "lines": [table[k] for k in sorted(table)],
                "elapsed": int((time.time() - st) * 1000),
                "engine": self.name,
            }

    def raw_uci(self):
        with self.lock:
            self.send("uci")
            return self._until(lambda s: s == "uciok", 10)


def _field(pattern, line, cast=str, default=None):
    m = re.search(pattern, line)
    return cast(m.group(1)) if m else default


def _wdl(line):
    m = re.search(r"\bwdl (\d+) (\d+) (\d+)", line)
    return [int(m.group(i)) for i in (1, 2, 3)] if m else None


def parse_info(line):
    if not line.startswith("info depth") or " pv " not in line:
        return None
    sc = re.search(r"\bscore (cp|mate) (-?\d+)", line)
    pv = re.search(r"\bpv (.+)$", line)
    if not sc or not pv:
        return None
    return {
        "depth": _field(r"\bdepth (\d+)", line, int, 0),
        "type": sc.group(1),
        "value": int(sc.group(2)),
        "multipv": _field(r"\bmultipv (\d+)", line, int, 1),
        "wdl": _wdl(line),
        "pv": pv.group(1).split()[:12],
    }


def _parse_board(fen):
    rows = fen.strip().split()[0].split("/")
    b = [""] * 90
    for r, row in enumerate(rows):
        c = 0
        for ch in row:
            if ch.isdigit():
                c += int(ch)
            else:
                if c < 9:
                    b[r * 9 + c] = ch
                c += 1
    return b


def _inside(r, c):
    return 0 <= r < 10 and 0 <= c < 9


def _attacked(board, sq, by_red):
    """sq（0..89）是否被 by_red 一方的棋子攻击。只判将/帅会不会被吃，够用。"""
    r, c = divmod(sq, 9)
    own = (lambda ch: bool(ch) and (ch.isupper() == by_red))

    # 车 / 炮 / 将（飞将）：四条直线
    for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        rr, cc = r + dr, c + dc
        screen = 0
        while _inside(rr, cc):
            ch = board[rr * 9 + cc]
            if ch:
                if screen == 0:
                    if own(ch) and ch.upper() in ("R", "K"):
                        return True
                    screen = 1
                else:
                    if own(ch) and ch.upper() == "C":
                        return True
                    break
            rr += dr
            cc += dc

    # 马
    for dr, dc in ((-2, -1), (-2, 1), (2, -1), (2, 1), (-1, -2), (1, -2), (-1, 2), (1, 2)):
        hr, hc = r + dr, c + dc
        if not _inside(hr, hc):
            continue
        ch = board[hr * 9 + hc]
        if own(ch) and ch.upper() == "N":
            leg = (hr + dr // 2, hc) if abs(dr) == 2 else (hr, hc + dc // 2)
            if _inside(*leg) and not board[leg[0] * 9 + leg[1]]:
                return True

    # 兵/卒
    for dr, dc, side_red in ((-1, 0, True), (0, -1, True), (0, 1, True),
                             (1, 0, False), (0, -1, False), (0, 1, False)):
        if side_red != by_red:
            continue
        pr, pc = r + dr, c + dc
        if not _inside(pr, pc):
            continue
        ch = board[pr * 9 + pc]
        if not own(ch) or ch.upper() != "P":
            continue
        # 兵只能向前；过河后才能横走
        pr0, pc0 = pr, pc
        crossed = (pr0 <= 4) if by_red else (pr0 >= 5)
        if dc != 0 and not crossed:
            continue
        if dc == 0 and dr != (-1 if by_red else 1):
            continue
        return True
    return False


def illegal_position(fen):
    """棋理层面的非法：对方正被将军（说明上一步不可能）、将帅照面等。"""
    parts = fen.strip().split()
    side = parts[1] if len(parts) > 1 else "w"
    b = _parse_board(fen)
    try:
        rk = b.index("K")
        bk = b.index("k")
    except ValueError:
        return None
    if side == "w" and _attacked(b, bk, True):
        return "局面不合法：黑方正被将军，却轮到红方走（多半是识别错子或漏子）"
    if side == "b" and _attacked(b, rk, False):
        return "局面不合法：红方正被将军，却轮到黑方走（多半是识别错子或漏子）"
    return None


def validate_fen(fen):
    """非法局面会让 Pikafish 直接退出，所以先做基本体检。"""
    if not fen or not fen.strip():
        return "缺少 fen"
    parts = fen.strip().split()
    rows = parts[0].split("/")
    if len(rows) != 10:
        return "FEN 必须是 10 行，当前 %d 行" % len(rows)
    total = []
    for idx, row in enumerate(rows):
        n = 0
        for ch in row:
            if ch.isdigit():
                n += int(ch)
            elif ch in "KABNRCPkabnrcp":
                n += 1
                total.append(ch)
            else:
                return "FEN 第 %d 行含非法字符 %r" % (idx + 1, ch)
        if n != 9:
            return "FEN 第 %d 行是 %d 列，应为 9 列" % (idx + 1, n)
    for ch, lim in (("A", 2), ("a", 2), ("B", 2), ("b", 2), ("N", 2), ("n", 2),
                    ("R", 2), ("r", 2), ("C", 2), ("c", 2), ("P", 5), ("p", 5)):
        if total.count(ch) > lim:
            return "局面不合法：%s 有 %d 个，最多 %d 个（多半是识别重复）" % (
                ch, total.count(ch), lim)
    if total.count("K") != 1 or total.count("k") != 1:
        return "局面不合法：红黑双方各必须有且仅有一个帅/将（当前红 %d 个、黑 %d 个）" % (
            total.count("K"), total.count("k"))
    if len(parts) > 1 and parts[1] not in ("w", "b"):
        return "FEN 的走子方必须是 w 或 b"
    return illegal_position(fen)


APP_ID = "xiangqi-lab"
APP_VER = 2

ENGINE = None
ENGINE_LOCK = threading.Lock()
ENGINE_PATH = find_engine()
ENGINE_ERROR = None


def reset_engine():
    global ENGINE
    with ENGINE_LOCK:
        ENGINE = None


def ensure_engine():
    global ENGINE, ENGINE_ERROR
    with ENGINE_LOCK:
        if ENGINE is not None and ENGINE.alive():
            return ENGINE
        ENGINE = None
        if ENGINE_PATH is None:
            ENGINE_ERROR = "未找到 Pikafish 可执行文件（放到 engine/dist/ 下，或设置 PIKAFISH 环境变量）"
            return None
        try:
            e = Engine(ENGINE_PATH)
            e.start()
            ENGINE = e
            ENGINE_ERROR = None
        except Exception as exc:  # noqa: BLE001
            ENGINE_ERROR = "%s: %s" % (type(exc).__name__, exc)
            return None
        return ENGINE


def shutdown_engine():
    global ENGINE
    e, ENGINE = ENGINE, None
    if not e or not e.alive():
        return
    try:
        e.send("quit")
        e.proc.wait(timeout=3)
    except Exception:
        try:
            e.proc.kill()
        except Exception:
            pass


class AppServer(ThreadingHTTPServer):
    # Windows 上 SO_REUSEADDR 会允许同一端口被多个进程绑定，必须关掉
    allow_reuse_address = False
    daemon_threads = True


class Handler(SimpleHTTPRequestHandler):
    # Windows 上 mimetypes 可能把 .js 注册成 text/plain，浏览器会拒绝执行 ES 模块
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".mjs": "text/javascript",
        ".css": "text/css",
        ".json": "application/json",
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".ico": "image/x-icon",
        ".wasm": "application/wasm",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PUBLIC), **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        try:
            sys.stderr.write("[web] " + (fmt % args) + "\n")
        except Exception:
            pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self.api_get()
        return super().do_GET()

    def do_POST(self):
        if self.path.startswith("/api/"):
            return self.api_post()
        self.send_error(404)

    def api_get(self):
        if self.path.startswith("/api/health"):
            eng = ensure_engine()
            return self._json({
                "ok": eng is not None,
                "app": APP_ID,
                "ver": APP_VER,
                "engine": eng.name if eng else None,
                "path": str(ENGINE_PATH) if ENGINE_PATH else None,
                "error": ENGINE_ERROR,
            })
        if self.path.startswith("/api/uci"):
            eng = ensure_engine()
            if not eng:
                return self._json({"ok": False, "error": ENGINE_ERROR}, 503)
            return self._json({"ok": True, "lines": eng.raw_uci()})
        self._json({"ok": False, "error": "unknown endpoint"}, 404)

    def api_post(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self._json({"ok": False, "error": "bad json"}, 400)

        if self.path.startswith("/api/analyze"):
            return self.api_analyze(body)
        if self.path.startswith("/api/recognize"):
            return self.api_recognize(body)
        if self.path.startswith("/api/shutdown"):
            return self.api_shutdown()
        self._json({"ok": False, "error": "unknown endpoint"}, 404)

    def api_shutdown(self):
        self._json({"ok": True, "bye": True})

        def _bye():
            time.sleep(0.35)
            shutdown_engine()
            os._exit(0)

        threading.Thread(target=_bye, daemon=True).start()

    def api_analyze(self, body):
        fen = (body.get("fen") or "").strip()
        bad = validate_fen(fen)
        if bad:
            return self._json({"ok": False, "error": bad}, 400)

        movetime = int(body.get("movetime") or 800)
        multipv = max(1, min(5, int(body.get("multipv") or 3)))
        searchmoves = body.get("searchmoves") or None

        last = None
        for _attempt in (1, 2):
            eng = ensure_engine()
            if not eng:
                return self._json({"ok": False, "error": ENGINE_ERROR}, 503)
            try:
                res = eng.analyse(fen, movetime=movetime, multipv=multipv,
                                  searchmoves=searchmoves)
                res["ok"] = True
                res["fen"] = fen
                return self._json(res)
            except EngineDead as exc:
                last = exc
                reset_engine()
                continue
            except Exception as exc:  # noqa: BLE001
                reset_engine()
                return self._json({"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}, 500)
        return self._json({"ok": False, "error": "引擎不可用：%s" % last}, 503)

    def api_recognize(self, body):
        if recognize is None:
            return self._json({"ok": False, "error": "识别模块加载失败"}, 500)
        data = body.get("image") or ""
        if not data:
            return self._json({"ok": False, "error": "缺少 image"}, 400)
        if "," in data[:80]:
            data = data.split(",", 1)[1]
        try:
            raw = base64.b64decode(data)
        except Exception:
            return self._json({"ok": False, "error": "图片解码失败"}, 400)
        try:
            res = recognize.analyze(raw)
        except Exception as exc:  # noqa: BLE001
            return self._json({"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}, 500)
        res.pop("detail", None)
        res.pop("points", None)
        return self._json(res)


def make_server(preferred=None):
    """绑定端口（占用就往后顺延），返回 (httpd, port)。"""
    start = PORT if preferred is None else preferred
    for port in [start] + [start + i for i in range(1, 21)]:
        try:
            return AppServer(("127.0.0.1", port), Handler), port
        except OSError as exc:
            if port == start:
                print("端口 %d 已被占用（%s），改用其它端口…" % (port, exc), flush=True)
    return None, None


def main():
    eng = ensure_engine()
    print("engine :", ENGINE_PATH, flush=True)
    print("status :", "ready" if eng else ("ERROR " + str(ENGINE_ERROR)), flush=True)

    httpd, used = make_server()
    if httpd is None:
        raise SystemExit("没有可用端口。先查占用：netstat -ano | findstr %d" % PORT)
    if used != PORT:
        print("提示   : %d 被占用，本次使用 %d，请访问下面这个地址" % (PORT, used), flush=True)
    url = "http://127.0.0.1:%d/" % used
    print("serving: %s" % url, flush=True)
    print("pid    : %d" % os.getpid(), flush=True)
    if os.environ.get("NO_BROWSER") != "1":
        try:
            threading.Timer(1.0, lambda: webbrowser.open(url)).start()
        except Exception:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        shutdown_engine()


if __name__ == "__main__":
    main()