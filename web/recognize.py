# -*- coding: utf-8 -*-
"""棋盘识别：截图 -> 90 点棋盘状态 -> FEN。

流程：
  1) HSV 找候选棋盘面
  2) 在候选面内用"暗线响应"做 9 竖线 / 10 横线的等距拟合，取总分最高的候选
  3) 用棋子圆心做相位锚定 + 最小二乘微调
  4) 90 个交叉点逐点：暖色圆盘裁切 -> 32x32 归一化 -> 与皮肤模板求相关
  5) 用"每种棋子的数量上限"做全局约束纠错
只用 numpy + scipy + Pillow。
"""
import io
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as ndi

PIECES = ["K", "A", "B", "N", "R", "C", "P", "k", "a", "b", "n", "r", "c", "p"]
LIMITS = {"K": 1, "A": 2, "B": 2, "N": 2, "R": 2, "C": 2, "P": 5,
          "k": 1, "a": 2, "b": 2, "n": 2, "r": 2, "c": 2, "p": 5}

_HERE = Path(__file__).resolve().parent
_FROZEN = bool(getattr(sys, "frozen", False))
_BASE = Path(getattr(sys, "_MEIPASS", _HERE)) if _FROZEN else _HERE
TPL_DIR = (_BASE / "web" / "public" / "assets" / "pieces") if _FROZEN else (_HERE / "public" / "assets" / "pieces")
SKIN_DIR = (_BASE / "web" / "skins") if _FROZEN else (_HERE / "skins")

MAXDIM = 1280
S = 56
_TPL = None


# ---------------------------------------------------------------- 基础工具
def load_image(src):
    if isinstance(src, (bytes, bytearray)):
        im = Image.open(io.BytesIO(src)).convert("RGB")
    else:
        im = Image.open(src).convert("RGB")
    if max(im.size) > MAXDIM:
        k = float(MAXDIM) / max(im.size)
        im = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
    return im


def warm_mask(arr):
    return np.clip(arr[..., 0] - arr[..., 2] - 16.0, 0, None)


def disc_crop(im, cx, cy, half, size=128):
    """按暖色圆盘外接框裁一个正方形；模板与待测格都用它，保证同尺度。"""
    box = (int(cx - half), int(cy - half), int(cx + half), int(cy + half))
    patch = im.crop(box)
    a = np.asarray(patch).astype(np.float32)
    m = warm_mask(a) > 30
    if m.sum() < 80 or float(m.mean()) < 0.30:
        return None
    ys, xs = np.where(m)
    px, py = (xs.min() + xs.max()) / 2.0, (ys.min() + ys.max()) / 2.0
    r = max(xs.max() - xs.min(), ys.max() - ys.min()) / 2.0 * 1.03
    if r < 6:
        return None
    return patch.crop((px - r, py - r, px + r, py + r)).resize((size, size), Image.LANCZOS)


def _vec(tile, size=32):
    """圆盘缩到 32x32 灰度、去均值归一化。模板与待测格走完全相同的路径。"""
    g = np.asarray(tile.convert("L").resize((size, size), Image.LANCZOS), dtype=np.float32)
    g = g - float(g.mean())
    n = float(np.linalg.norm(g))
    if n < 1e-6:
        return None
    return (g / n).ravel()


# ---------------------------------------------------------------- 模板 / 皮肤包
def template_dir():
    act = SKIN_DIR / "active.txt"
    if act.exists():
        try:
            name = act.read_text(encoding="utf-8").strip()
        except Exception:
            name = ""
        d = SKIN_DIR / name
        if name and d.is_dir() and len(list(d.glob("*.png"))) >= 14:
            return d
    return TPL_DIR


def load_pack(path):
    tpl = {}
    for ch in PIECES:
        p = path / (("red-" if ch.isupper() else "black-") + ch.upper() + ".png")
        if not p.exists():
            continue
        try:
            v = _vec(Image.open(p).convert("RGB"))
        except Exception:
            v = None
        if v is not None:
            tpl[ch] = v
    return tpl


def all_packs():
    """默认模板 + 每个皮肤包各一套；识别时自动挑最像的那套。"""
    global _TPL
    if _TPL is not None:
        return _TPL
    packs = {}
    if TPL_DIR.is_dir():
        p = load_pack(TPL_DIR)
        if len(p) >= 10:
            packs["default"] = p
    if SKIN_DIR.is_dir():
        for d in sorted(SKIN_DIR.iterdir()):
            if d.is_dir() and len(list(d.glob("*.png"))) >= 10:
                p = load_pack(d)
                if len(p) >= 10:
                    packs[d.name] = p
    _TPL = packs
    return packs


# ---------------------------------------------------------------- 棋盘定位
def board_candidates(im):
    a = np.asarray(im).astype(np.float32) / 255.0
    mx = a.max(2)
    mn = a.min(2)
    V = mx
    S_ = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0)
    mask = (S_ < 0.32) & (V > 0.40) & (V < 0.92)
    mask = ndi.binary_opening(mask, np.ones((3, 3)))
    mask = ndi.binary_closing(mask, np.ones((11, 11)))
    lab, n = ndi.label(mask)
    if n == 0:
        return []
    objs = ndi.find_objects(lab)
    sizes = ndi.sum(mask, lab, range(1, n + 1))
    out = []
    for idx in np.argsort(sizes)[::-1][:10]:
        sl = objs[idx]
        if sl is None:
            continue
        ys, xs = sl
        w, h = xs.stop - xs.start, ys.stop - ys.start
        if w < 220 or h < 240:
            continue
        if not (0.72 < w / max(h, 1) < 1.18):
            continue
        if sizes[idx] / float(w * h) < 0.55:
            continue
        out.append((int(xs.start), int(ys.start), int(xs.stop), int(ys.stop)))
    return out


def fit_lines(dark, axis, count, lo, hi):
    """在一维暗线响应上拟合 count 条等距线，返回 (score, origin, spacing)。"""
    prof = dark.mean(axis=axis)
    L = len(prof)
    prof = prof - prof.min()
    if prof.max() > 0:
        prof = prof / prof.max()
    idxs = np.arange(L)
    best = (0.0, 0.0, 0.0)
    for d in np.linspace(lo, hi, 110):
        for o in np.linspace(0.0, d, max(10, int(d * 0.9)), endpoint=False):
            pos = o + d * np.arange(count)
            pos = pos[(pos >= 0) & (pos <= L - 1)]
            if len(pos) < count - 2:
                continue
            wgt = 1.0 - np.abs(pos - np.round(pos))
            s = float(np.mean(np.interp(pos, idxs, prof) * wgt))
            if s > best[0]:
                best = (s, float(o), float(d))
    return best


def snap(o, d, target):
    return o + round((target - o) / d) * d


def piece_centroids(im, x0, y0, x1, y1, dx, dy):
    a = np.asarray(im).astype(np.float32)
    m = warm_mask(a) > 30
    lab, n = ndi.label(m, structure=np.ones((3, 3)))
    objs = ndi.find_objects(lab)
    pts = []
    for i, sl in enumerate(objs, start=1):
        if sl is None:
            continue
        ys, xs = sl
        h, w = ys.stop - ys.start, xs.stop - xs.start
        area = int((lab[sl] == i).sum())
        if area < 300 or not (0.7 < w / max(h, 1) < 1.4) or area / float(w * h) < 0.5:
            continue
        cy, cx = ndi.center_of_mass(lab[sl] == i)
        cx += xs.start
        cy += ys.start
        if not (x0 - dx * 0.35 < cx < x1 + dx * 0.35 and y0 - dy * 0.35 < cy < y1 + dy * 0.35):
            continue
        pts.append((cx, cy))
    return pts


# ---------------------------------------------------------------- 主流程
def analyze(src, debug_path=None):
    im = load_image(src)
    gray = np.asarray(im.convert("L")).astype(np.float32)
    cands = board_candidates(im)
    if not cands:
        return {"ok": False, "error": "没找到棋盘区域"}

    best = None
    for bb in cands:
        x0, y0, x1, y1 = bb
        sub = gray[y0:y1, x0:x1]
        dark = np.clip(ndi.uniform_filter(sub, 17) - sub, 0, None)
        W = sub.shape[1]
        H = sub.shape[0]
        sx, ox_, dx = fit_lines(dark, 0, 9, W / 9.6, W / 7.4)
        lo = max(dx * 0.80, H / 13.0)
        hi = min(dx * 1.25, H / 7.6)
        if hi <= lo:
            lo, hi = H / 11.0, H / 8.0
        sy, oy_, dy = fit_lines(dark, 1, 10, lo, hi)
        if best is None or (sx + sy) > best[0]:
            best = (sx + sy, bb, ox_, dx, oy_, dy, sx, sy)

    score, (x0, y0, x1, y1), ox_, dx, oy_, dy, sx, sy = best
    ox = x0 + ox_
    oy = y0 + oy_

    cents = piece_centroids(im, x0, y0, x1, y1, dx, dy)
    if len(cents) >= 6:
        ox = snap(ox, dx, min(c[0] for c in cents))
        oy = snap(oy, dy, min(c[1] for c in cents))

    if len(cents) >= 10:
        ix = np.array([round((c[0] - ox) / dx) for c in cents])
        iy = np.array([round((c[1] - oy) / dy) for c in cents])
        ok = (ix >= 0) & (ix <= 8) & (iy >= 0) & (iy <= 9)
        if ok.sum() >= 10:
            A = np.vstack([ix[ok], np.ones(int(ok.sum()))]).T
            dx_f, ox_f = np.linalg.lstsq(A, np.array([c[0] for c in cents])[ok], rcond=None)[0]
            A2 = np.vstack([iy[ok], np.ones(int(ok.sum()))]).T
            dy_f, oy_f = np.linalg.lstsq(A2, np.array([c[1] for c in cents])[ok], rcond=None)[0]
            if 0.9 < dx_f / dx < 1.1:
                dx, ox = float(dx_f), float(ox_f)
            if 0.9 < dy_f / dy < 1.1:
                dy, oy = float(dy_f), float(oy_f)

    half = min(dx, dy) * 0.52
    cells = []
    for j in range(10):
        for i in range(9):
            cx = ox + i * dx
            cy = oy + j * dy
            if not (half < cx < im.width - half and half < cy < im.height - half):
                continue
            tile = disc_crop(im, cx, cy, half, 128)
            if tile is None:
                continue
            ta = np.asarray(tile).astype(np.float32)
            g = ta.mean(axis=2)
            med, lo_v = float(np.median(g)), float(np.percentile(g, 4))
            ink = g < (med - 0.5 * (med - lo_v))
            rb = float((ta[..., 0] - ta[..., 2])[ink].mean()) if ink.sum() > 40 else 0.0
            v = _vec(tile)
            if v is None:
                continue
            cells.append({"i": i, "j": j, "vec": v, "rb": rb})

    if not cells:
        return {"ok": False, "error": "棋盘上没找到棋子"}

    rbs = sorted(c["rb"] for c in cells)
    if len(rbs) >= 4 and (rbs[-1] - rbs[0]) > 30:
        cut = 0.5 * (rbs[int(len(rbs) * 0.15)] + rbs[int(len(rbs) * 0.85)])
    else:
        cut = 40.0
    for c in cells:
        c["red"] = c["rb"] >= cut

    packs = all_packs()
    pack_name, pack_score = None, -1e9
    for name, pack in packs.items():
        tot = 0.0
        for c in cells:
            cand = [float(np.dot(c["vec"], t)) for ch, t in pack.items()
                    if ch.isupper() == c["red"]]
            tot += max(cand) if cand else -1.0
        sc = tot / max(1, len(cells))
        if sc > pack_score:
            pack_score, pack_name = sc, name
    tpl = packs.get(pack_name) or {}

    for c in cells:
        c["ranked"] = sorted(((float(np.dot(c["vec"], t)), ch) for ch, t in tpl.items()
                              if ch.isupper() == c["red"]), reverse=True)
        c["margin"] = (c["ranked"][0][0] - c["ranked"][1][0]) if len(c["ranked"]) > 1 else 1.0

    quota = dict(LIMITS)
    grid = ["."] * 90
    detail = []
    for c in sorted(cells, key=lambda c: -c["margin"]):
        pick = None
        for _sc, ch in c["ranked"]:
            if quota.get(ch, 0) > 0:
                pick = ch
                break
        if pick is None:
            pick = c["ranked"][0][1]
        quota[pick] = quota.get(pick, 1) - 1
        grid[c["j"] * 9 + c["i"]] = pick
        detail.append({"i": c["i"], "j": c["j"], "ch": pick,
                       "first": c["ranked"][0][1],
                       "ncc": round(c["ranked"][0][0], 3),
                       "margin": round(c["margin"], 3), "red": c["red"]})

    # 方向纠正：红方必须在下方（行 5-9）。有些截图是黑方视角，整盘是 180° 翻转的，
    # 直接写 FEN 会把红帅放到黑方底线，变成非法局面。
    try:
        rk = grid.index("K")
        bk = grid.index("k")
    except ValueError:
        rk, bk = -1, -1
    flipped = False
    if rk >= 0 and bk >= 0 and rk < 45 and bk >= 45:
        flipped = ["."] * 90
        for idx, ch in enumerate(grid):
            r, c = divmod(idx, 9)
            flipped[(9 - r) * 9 + (8 - c)] = ch
        grid = flipped
        flipped = True
        detail.append({"i": -1, "j": -1, "ch": "flip", "first": "flip",
                       "ncc": 1.0, "margin": 1.0, "red": True})

    rows = []
    for j in range(10):
        s, empty = "", 0
        for i in range(9):
            ch = grid[j * 9 + i]
            if ch == ".":
                empty += 1
            else:
                if empty:
                    s += str(empty)
                    empty = 0
                s += ch
        if empty:
            s += str(empty)
        rows.append(s or "9")
    fen = "/".join(rows)

    if debug_path:
        dbg = im.copy()
        d = ImageDraw.Draw(dbg)
        for j in range(10):
            d.line([(ox, oy + j * dy), (ox + 8 * dx, oy + j * dy)], fill=(0, 160, 255), width=2)
        for i in range(9):
            d.line([(ox + i * dx, oy), (ox + i * dx, oy + 9 * dy)], fill=(0, 160, 255), width=2)
        for j in range(10):
            for i in range(9):
                cx, cy = ox + i * dx, oy + j * dy
                ch = grid[j * 9 + i]
                col = (110, 110, 110) if ch == "." else (0, 210, 90)
                d.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=col)
                if ch != ".":
                    d.text((cx + 7, cy - 16), ch, fill=(0, 0, 0))
        dbg.save(debug_path)

    return {
        "ok": True, "fen": fen, "grid": grid,
        "dx": round(float(dx), 2), "dy": round(float(dy), 2),
        "origin": [round(float(ox), 2), round(float(oy), 2)],
        "board": [int(x0), int(y0), int(x1), int(y1)],
        "fit": [round(float(sx), 3), round(float(sy), 3)],
        "pack": pack_name, "pack_score": round(float(pack_score), 3),
        "flip": flipped,
        "pieces": sum(1 for g in grid if g != "."),
        "unknown": grid.count("?"),
        "detail": detail,
        "low_conf": sorted([d for d in detail if d["margin"] < 0.08], key=lambda d: d["margin"])[:6],
        "size": im.size,
    }


if __name__ == "__main__":
    out = sys.argv[2] if len(sys.argv) > 2 else "assets/preview/recognized.png"
    r = analyze(sys.argv[1], out)
    if not r.get("ok"):
        print("FAIL", r.get("error"))
    else:
        print("fen    :", r["fen"])
        print("dx,dy  :", r["dx"], r["dy"], "origin", r["origin"], "board", r["board"])
        print("pack   :", r.get("pack"), r.get("pack_score"))
        print("pieces :", r["pieces"], "unknown:", r["unknown"])
        print("lowconf:", [(d["i"], d["j"], d["first"], "->", d["ch"], d["margin"]) for d in r["low_conf"]])
        for j in range(10):
            print("  " + " ".join(r["grid"][j * 9:(j + 1) * 9]))