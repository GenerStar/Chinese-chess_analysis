import {
  START_FEN, isRed, parseFen, toFen, legalMovesFrom, toChinese, chineseLine, parseUci,
} from './xiangqi.js';

const CELL = 60;
const PAD = 34;
const W = 548;
const H = 608;
const PALETTE = ['K', 'A', 'B', 'N', 'R', 'C', 'P', 'k', 'a', 'b', 'n', 'r', 'c', 'p'];

const el = (id) => document.getElementById(id);
const boardEl = el('board');
const piecesEl = el('pieces');
const arrowsEl = el('arrows');

const state = {
  board: [], side: 'w', sel: null, targets: [], hist: [], last: '', busy: false,
  edit: false, brush: null, flipView: false,
};

const PREVIEW = { open: false, steps: [], idx: 0, board: [], side: 'w', line: null };

const AUTO = { red: false, black: false, paused: false, timer: null, busy: false, think: 900, fail: 0 };

const AUTO_SPEED = { slow: 2600, mid: 1600, fast: 800 };

const centerOf = (i) => ({ x: PAD + (i % 9) * CELL, y: PAD + ((i / 9) | 0) * CELL });
const pieceSrc = (p) => '/assets/pieces/' + (isRed(p) ? 'red-' : 'black-') + p.toUpperCase() + '.png';

const boardNow = () => (PREVIEW.open ? PREVIEW.board : state.board);
const sideNow = () => (PREVIEW.open ? PREVIEW.side : state.side);
// 180° 旋转在索引上就是 i -> 89-i；用它实现"按照片视角显示"
const viewIdx = (i) => (state.flipView ? 89 - i : i);

function drawGrid() {
  const d = [];
  for (let c = 0; c < 9; c++) {
    const x = PAD + c * CELL;
    if (c === 0 || c === 8) {
      d.push('M' + x + ' ' + PAD + 'L' + x + ' ' + (PAD + 9 * CELL));
    } else {
      d.push('M' + x + ' ' + PAD + 'L' + x + ' ' + (PAD + 4 * CELL));
      d.push('M' + x + ' ' + (PAD + 5 * CELL) + 'L' + x + ' ' + (PAD + 9 * CELL));
    }
  }
  for (let r = 0; r < 10; r++) {
    const y = PAD + r * CELL;
    d.push('M' + PAD + ' ' + y + 'L' + (PAD + 8 * CELL) + ' ' + y);
  }
  const x3 = PAD + 3 * CELL;
  const x5 = PAD + 5 * CELL;
  const y0 = PAD;
  const y2 = PAD + 2 * CELL;
  const y7 = PAD + 7 * CELL;
  const y9 = PAD + 9 * CELL;
  d.push('M' + x3 + ' ' + y0 + 'L' + x5 + ' ' + y2);
  d.push('M' + x5 + ' ' + y0 + 'L' + x3 + ' ' + y2);
  d.push('M' + x3 + ' ' + y7 + 'L' + x5 + ' ' + y9);
  d.push('M' + x5 + ' ' + y7 + 'L' + x3 + ' ' + y9);

  const riverY = PAD + 4.5 * CELL;
  const style = 'fill="#6b5233" font-size="26" font-family="KaiTi,STKaiti,serif" letter-spacing="8" opacity="0.75"';
  el('grid').innerHTML = '<path d="' + d.join(' ') + '"></path>' +
    '<text x="' + (PAD + 1.1 * CELL) + '" y="' + riverY + '" ' + style + '>楚 河</text>' +
    '<text x="' + (PAD + 5.35 * CELL) + '" y="' + riverY + '" ' + style + '>汉 界</text>';
}

function syncSide() {
  el('side-red').classList.toggle('on', state.side === 'w');
  el('side-red').classList.toggle('red', state.side === 'w');
  el('side-black').classList.toggle('on', state.side === 'b');
  el('side-black').classList.toggle('blk', state.side === 'b');
}

function render() {
  const b = boardNow();
  piecesEl.innerHTML = '';
  for (let i = 0; i < 90; i++) {
    const p = b[i];
    if (!p) continue;
    const c = centerOf(viewIdx(i));
    const img = document.createElement('img');
    img.className = 'piece' + (state.sel === i ? ' sel' : '');
    img.src = pieceSrc(p);
    img.alt = p;
    img.style.left = c.x + 'px';
    img.style.top = c.y + 'px';
    img.draggable = false;
    piecesEl.appendChild(img);
  }
  for (const t of state.targets) {
    const c = centerOf(viewIdx(t));
    const dot = document.createElement('div');
    dot.className = 'dot' + (b[t] ? ' cap' : '');
    dot.style.left = c.x + 'px';
    dot.style.top = c.y + 'px';
    piecesEl.appendChild(dot);
  }
  const turn = el('turn');
  if (PREVIEW.open) {
    turn.textContent = '预览中 · ' + (sideNow() === 'w' ? '轮红' : '轮黑');
    turn.classList.add('preview');
  } else {
    turn.textContent = sideNow() === 'w' ? '红方走棋' : '黑方走棋';
    turn.classList.remove('preview');
  }
  el('lastmove').textContent = state.last ? '上一步：' + state.last : '';
  el('fen').value = toFen(state.board, state.side);
  syncSide();
}

function clearArrows() {
  arrowsEl.querySelectorAll('line').forEach((n) => n.remove());
}

function drawArrow(from, to, color) {
  const a = centerOf(viewIdx(from));
  const b = centerOf(viewIdx(to));
  const ns = 'http://www.w3.org/2000/svg';
  const line = document.createElementNS(ns, 'line');
  line.setAttribute('x1', a.x); line.setAttribute('y1', a.y);
  line.setAttribute('x2', b.x); line.setAttribute('y2', b.y);
  line.setAttribute('stroke', color || '#ffb020');
  line.setAttribute('stroke-width', '6');
  line.setAttribute('stroke-linecap', 'round');
  line.setAttribute('opacity', '0.92');
  line.setAttribute('marker-end', 'url(#arrowhead)');
  arrowsEl.appendChild(line);
}

/* ---------------------------------------------------------------- 走子 */

function doMove(from, to, opts) {
  const o = opts || {};
  const note = toChinese(state.board, from, to);
  state.hist.push({ board: state.board.slice(), side: state.side, last: state.last });
  const nb = state.board.slice();
  nb[to] = nb[from];
  nb[from] = '';
  state.board = nb;
  state.side = state.side === 'w' ? 'b' : 'w';
  state.sel = null;
  state.targets = [];
  state.last = note;
  clearArrows();
  resetEval();
  render();
  if (!o.quiet && el('auto').checked) scheduleAnalyze(400);
  scheduleAuto();
}

function onCell(i) {
  if (PREVIEW.open) { exitPreview(); return; }
  if (state.edit) {
    if (!state.brush) return;
    const nb = state.board.slice();
    nb[i] = state.brush === '.' ? '' : state.brush;
    state.board = nb;
    state.hist = [];
    clearArrows();
    render();
    return;
  }
  if (state.sel !== null && state.targets.indexOf(i) >= 0) { doMove(state.sel, i); return; }
  const p = state.board[i];
  if (p && isRed(p) === (state.side === 'w')) {
    state.sel = i;
    state.targets = legalMovesFrom(state.board, i, state.side);
  } else {
    state.sel = null;
    state.targets = [];
  }
  render();
}

/* ---------------------------------------------------------------- 分析与评分 */

function toRed(l, stm) {
  const sign = stm === 'w' ? 1 : -1;
  if (l.type === 'mate') return { mate: l.value * sign };
  return { cp: l.value * sign };
}

function fmtRed(l, stm) {
  const r = toRed(l, stm);
  if (r.mate !== undefined) return (r.mate > 0 ? '+M' : '-M') + Math.abs(r.mate);
  return (r.cp > 0 ? '+' : '') + (r.cp / 100).toFixed(2);
}

function setEval(l, stm) {
  const tag = el('eval-tag');
  const num = el('eval-num');
  const fill = el('eval-fill');
  const r = toRed(l, stm);
  if (r.mate !== undefined) {
    tag.textContent = r.mate > 0 ? '红方绝杀' : '黑方绝杀';
    tag.className = 'tag ' + (r.mate > 0 ? 'red' : 'blk');
    num.textContent = (r.mate > 0 ? '+M' : '-M') + Math.abs(r.mate);
    fill.style.width = (r.mate > 0 ? 100 : 0) + '%';
  } else {
    const v = r.cp / 100;
    num.textContent = (v > 0 ? '+' : '') + v.toFixed(2);
    fill.style.width = (100 / (1 + Math.pow(10, -r.cp / 400))).toFixed(1) + '%';
    if (Math.abs(v) < 0.3) { tag.textContent = '均势'; tag.className = 'tag'; }
    else if (v > 0) { tag.textContent = '红方领先'; tag.className = 'tag red'; }
    else { tag.textContent = '黑方领先'; tag.className = 'tag blk'; }
  }
  if (l.wdl && l.wdl.length === 3) {
    let w = l.wdl[0];
    let d = l.wdl[1];
    let ls = l.wdl[2];
    if (stm === 'b') { const t = w; w = ls; ls = t; }
    const s = w + d + ls || 1000;
    el('wdl-r').textContent = (100 * w / s).toFixed(1) + '%';
    el('wdl-d').textContent = (100 * d / s).toFixed(1) + '%';
    el('wdl-b').textContent = (100 * ls / s).toFixed(1) + '%';
  }
}

function resetEval() {
  el('eval-tag').textContent = '均势';
  el('eval-tag').className = 'tag';
  el('eval-num').textContent = '0.00';
  el('eval-fill').style.width = '50%';
  el('wdl-r').textContent = '—';
  el('wdl-d').textContent = '—';
  el('wdl-b').textContent = '—';
}

let timer = null;
function scheduleAnalyze(ms) {
  if (timer) clearTimeout(timer);
  timer = setTimeout(() => { timer = null; analyze(); }, ms || 240);
}

async function analyze(ms, quiet) {
  if (state.busy) return null;
  const fen = toFen(state.board, state.side);
  const movetime = ms || (el('deep').checked ? 3000 : 900);
  state.busy = true;
  if (!quiet) el('result').innerHTML = '<div class="empty">Pikafish 思考中…</div>';
  try {
    const res = await fetch('/api/analyze', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ fen, movetime, multipv: 3 }),
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || '引擎返回错误');
    showResult(data, fen);
    return data;
  } catch (err) {
    el('result').innerHTML = '<div class="empty">分析失败：' + String(err && err.message ? err.message : err) + '</div>';
    return null;
  } finally {
    state.busy = false;
  }
}

function showResult(data, fen) {
  const at = parseFen(fen);
  const stm = at.side;
  const lines = data.lines || [];
  clearArrows();
  if (PREVIEW.open) exitPreview();
  if (!lines.length) {
    el('result').innerHTML = '<div class="empty">没有返回着法（可能已无棋可走）。</div>';
    return;
  }
  setEval(lines[0], stm);
  const box = document.createElement('div');
  lines.forEach((l, idx) => {
    const cn = chineseLine(at.board, l.pv);
    const r = toRed(l, stm);
    const raw = r.mate !== undefined ? r.mate : r.cp;
    const div = document.createElement('div');
    div.className = 'line' + (idx === 0 ? ' best' : '');
    div.innerHTML = '<span class="rank">' + (idx + 1) + '</span>' +
      '<span class="score ' + (raw >= 0 ? 'pos' : 'neg') + '">' + fmtRed(l, stm) + '</span>' +
      '<span class="pv">' + (cn.length ? cn.join(' ') : '(无)') + '</span>';
    div.title = '点击预览这条线路';
    div.addEventListener('click', () => startPreview(l, idx, div));
    box.appendChild(div);
  });
  const best = lines[0];
  if (best && best.pv && best.pv.length) {
    const m = parseUci(best.pv[0]);
    drawArrow(m.from, m.to);
  }
  const meta = document.createElement('div');
  meta.className = 'meta';
  meta.innerHTML = '<span>' + (data.engine || 'Pikafish') + ' · 深度 ' + (best ? best.depth : '-') + '</span>' +
    '<span>' + (data.elapsed || 0) + ' ms · 分数为红方视角</span>';
  el('result').innerHTML = '';
  el('result').appendChild(box);
  el('result').appendChild(meta);
}

/* ---------------------------------------------------------------- 线路预览 */

function startPreview(line, idx, node) {
  // 第一步是"起始局面"本身：棋子先不动，只提示下一步要走的招
  const steps = [{ board: state.board.slice(), side: state.side, from: -1, to: -1, note: '' }];
  let b = state.board.slice();
  let side = state.side;
  for (const u of line.pv) {
    if (!u || u.length < 4) break;
    const m = parseUci(u);
    if (!b[m.from]) break;
    const note = toChinese(b, m.from, m.to);
    const nb = b.slice();
    nb[m.to] = nb[m.from];
    nb[m.from] = '';
    side = side === 'w' ? 'b' : 'w';
    steps.push({ from: m.from, to: m.to, note, board: nb, side });
    b = nb;
  }
  if (steps.length < 2) return;

  stopAuto('preview');
  PREVIEW.open = true;
  PREVIEW.steps = steps;
  PREVIEW.idx = 0;
  PREVIEW.line = idx;
  applyPreviewStep(0);

  el('result').querySelectorAll('.line').forEach((n) => n.classList.remove('sel'));
  if (node) node.classList.add('sel');
}

function applyPreviewStep(i) {
  const total = PREVIEW.steps.length - 1;
  PREVIEW.idx = Math.max(0, Math.min(total, i));
  const s = PREVIEW.steps[PREVIEW.idx];
  PREVIEW.board = s.board;
  PREVIEW.side = s.side;
  state.sel = null;
  state.targets = [];
  clearArrows();
  el('pvbar').classList.remove('hidden');

  if (PREVIEW.idx === 0) {
    const nxt = PREVIEW.steps[1];
    drawArrow(nxt.from, nxt.to, '#9a7b3a');
    el('pv-label').textContent = '起始局面 · 待走 ' + nxt.note + '（共 ' + total + ' 步）';
  } else {
    drawArrow(s.from, s.to, '#ff7a45');
    el('pv-label').textContent = '第 ' + PREVIEW.idx + ' / ' + total + ' 步 · ' + s.note;
  }
  render();
  el('pv-prev').disabled = PREVIEW.idx === 0;
  el('pv-next').disabled = PREVIEW.idx >= total;
}

function exitPreview() {
  if (!PREVIEW.open) return;
  PREVIEW.open = false;
  PREVIEW.steps = [];
  PREVIEW.board = [];
  PREVIEW.line = null;
  el('pvbar').classList.add('hidden');
  el('result').querySelectorAll('.line').forEach((n) => n.classList.remove('sel'));
  clearArrows();
  render();
}

/* ---------------------------------------------------------------- AI 托管 */

function autoOn(side) { return side === 'w' ? AUTO.red : AUTO.black; }

function clearAutoTimer() {
  if (AUTO.timer) { clearTimeout(AUTO.timer); AUTO.timer = null; }
}

function autoStateText() {
  if (!AUTO.red && !AUTO.black) return '未开启';
  if (AUTO.paused) return '已暂停';
  const parts = [];
  if (AUTO.red) parts.push('红');
  if (AUTO.black) parts.push('黑');
  return parts.join('+') + '托管中';
}

function refreshAutoUi() {
  el('auto-red').classList.toggle('on', AUTO.red);
  el('auto-black').classList.toggle('on', AUTO.black);
  el('auto-hint').textContent = autoStateText();
  const anyOn = AUTO.red || AUTO.black;
  el('auto-pause').disabled = !anyOn;
  el('auto-pause').textContent = AUTO.paused ? '继续' : '暂停';
  el('auto-pause').classList.toggle('primary', AUTO.paused);
}

function scheduleAuto(delay) {
  clearAutoTimer();
  if (!AUTO.red && !AUTO.black) return;
  if (AUTO.paused) return;
  if (PREVIEW.open) return;
  if (state.edit) return;
  if (!autoOn(state.side)) return;
  if (AUTO.busy) return;
  AUTO.timer = setTimeout(autoPlayOne, delay === undefined ? AUTO.think : delay);
}

async function autoPlayOne() {
  AUTO.timer = null;
  if (AUTO.paused || PREVIEW.open || state.edit) return;
  if (!autoOn(state.side)) return;
  if (AUTO.busy) return;

  AUTO.busy = true;
  try {
    const data = await analyze(AUTO.think, true);
    if (!data || !data.bestmove || data.bestmove === '(none)' || data.bestmove.length < 4) {
      AUTO.fail += 1;
      if (AUTO.fail >= 3) {
        AUTO.paused = true;
        refreshAutoUi();
        el('auto-hint').textContent = '托管已停止（连续失败）';
        return;
      }
      scheduleAuto(1200);
      return;
    }
    AUTO.fail = 0;
    const m = parseUci(data.bestmove);
    if (!state.board[m.from]) { scheduleAuto(1200); return; }
    doMove(m.from, m.to, { quiet: true });
  } finally {
    AUTO.busy = false;
  }
  scheduleAuto();
}

function stopAuto(reason) {
  clearAutoTimer();
  if (reason === 'preview') return;
  scheduleAuto();
}

function toggleAuto(side) {
  if (side === 'w') AUTO.red = !AUTO.red; else AUTO.black = !AUTO.black;
  AUTO.paused = false;
  AUTO.fail = 0;
  if (PREVIEW.open) exitPreview();
  refreshAutoUi();
  clearAutoTimer();
  if (AUTO.red || AUTO.black) scheduleAuto(600);
}

/* ---------------------------------------------------------------- 局面装载 */

function loadFen(text) {
  try {
    const s = parseFen(text);
    state.board = s.board;
    state.side = s.side;
    state.sel = null;
    state.targets = [];
    state.hist = [];
    state.last = '';
    exitPreview();
    clearArrows();
    resetEval();
    render();
    scheduleAuto(800);
    return true;
  } catch (err) {
    el('result').innerHTML = '<div class="empty">FEN 解析失败：' + String(err.message || err) + '</div>';
    return false;
  }
}

function buildPalette() {
  const box = el('palette');
  box.innerHTML = '';
  const mk = (ch) => {
    const b = document.createElement('button');
    b.className = 'sw';
    b.dataset.ch = ch;
    if (ch === '.') {
      b.classList.add('clear');
      b.textContent = '空';
    } else {
      const img = document.createElement('img');
      img.src = pieceSrc(ch);
      img.alt = ch;
      b.appendChild(img);
    }
    return b;
  };
  PALETTE.forEach((ch) => box.appendChild(mk(ch)));
  box.appendChild(mk('.'));
  box.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-ch]');
    if (!btn) return;
    state.brush = btn.dataset.ch;
    box.querySelectorAll('.sw').forEach((n) => n.classList.toggle('on', n === btn));
  });
}

function setEdit(on) {
  state.edit = on;
  el('palette').classList.toggle('hidden', !on);
  el('edit-toggle').textContent = on ? '退出编辑' : '编辑摆子';
  el('edit-toggle').classList.toggle('primary', on);
  el('src-hint').textContent = on ? '点选棋子后点棋盘落子' : '点击棋盘走子';
  if (on) { clearAutoTimer(); exitPreview(); }
  if (on && !state.brush) {
    state.brush = 'K';
    const first = el('palette').querySelector('[data-ch="K"]');
    if (first) first.classList.add('on');
  }
}

function readDataUrl(file) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(String(fr.result));
    fr.onerror = reject;
    fr.readAsDataURL(file);
  });
}

async function importPhoto(file) {
  el('src-hint').textContent = '识别中…';
  el('result').innerHTML = '<div class="empty">正在识别棋盘…</div>';
  try {
    const dataUrl = await readDataUrl(file);
    const res = await fetch('/api/recognize', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ image: dataUrl }),
    });
    const d = await res.json();
    if (!d.ok) throw new Error(d.error || '识别失败');
    loadFen(d.fen + ' w - - 0 1');
    state.flipView = !!d.flip;   // 照片是黑方视角就把棋盘也翻过来
    render();
    el('src-hint').textContent = '识别 ' + d.pieces + ' 子 · 请核对';
    el('result').innerHTML = '<div class="empty">识别到 ' + d.pieces + ' 个棋子。'
      + (d.unknown ? '有 ' + d.unknown + ' 格不确定，' : '')
      + '建议点「编辑摆子」核对一下再分析。</div>';
  } catch (err) {
    el('src-hint').textContent = '识别失败';
    el('result').innerHTML = '<div class="empty">识别失败：' + String(err && err.message ? err.message : err) + '</div>';
  }
}

async function health() {
  const pill = el('engine-pill');
  try {
    const res = await fetch('/api/health');
    const d = await res.json();
    if (d.ok) {
      pill.className = 'pill ok';
      pill.textContent = (d.engine || 'Pikafish') + ' 已连接';
    } else {
      pill.className = 'pill bad';
      pill.textContent = '引擎未就绪';
      el('result').innerHTML = '<div class="empty">' + (d.error || '引擎未启动') + '</div>';
    }
  } catch (err) {
    pill.className = 'pill bad';
    pill.textContent = '后端未启动';
    el('result').innerHTML = '<div class="empty">连不上后端：请用 python web/server.py 启动，并访问 http://127.0.0.1:8765/</div>';
  }
}

/* ---------------------------------------------------------------- 事件 */

boardEl.addEventListener('click', (e) => {
  const rect = boardEl.getBoundingClientRect();
  const x = (e.clientX - rect.left) * (W / rect.width);
  const y = (e.clientY - rect.top) * (H / rect.height);
  const c = Math.round((x - PAD) / CELL);
  const r = Math.round((y - PAD) / CELL);
  if (r < 0 || r > 9 || c < 0 || c > 8) return;
  onCell(viewIdx(r * 9 + c));
});

el('analyze').addEventListener('click', () => analyze());
el('reset').addEventListener('click', () => loadFen(START_FEN));
el('load').addEventListener('click', () => loadFen(el('fen').value));
el('edit-toggle').addEventListener('click', () => setEdit(!state.edit));
el('pick-photo').addEventListener('click', () => el('photo').click());
el('photo').addEventListener('change', (e) => {
  const file = e.target.files && e.target.files[0];
  if (file) importPhoto(file);
  e.target.value = '';
});
el('undo').addEventListener('click', () => {
  const prev = state.hist.pop();
  if (!prev) return;
  exitPreview();
  state.board = prev.board;
  state.side = prev.side;
  state.last = prev.last;
  state.sel = null;
  state.targets = [];
  clearArrows();
  resetEval();
  render();
  scheduleAuto(800);
});
el('copy').addEventListener('click', async () => {
  try { await navigator.clipboard.writeText(el('fen').value); } catch (err) { /* ignore */ }
});
el('deep').addEventListener('change', () => { if (el('deep').checked) analyze(3000); });
el('quit').addEventListener('click', async () => {
  if (!window.confirm('退出象棋分析？')) return;
  try { await fetch('/api/shutdown', { method: 'POST' }); } catch (e) { /* ignore */ }
  document.body.innerHTML = '<div style="padding:60px;text-align:center;color:#8b9bb4;font:16px/2 sans-serif">' +
    '已退出。<br>服务已停止，可以关闭这个窗口了。</div>';
  setTimeout(() => window.close(), 400);
});

el('side-red').addEventListener('click', () => {
  state.side = 'w';
  state.sel = null;
  state.targets = [];
  render();
  scheduleAuto(600);
});
el('side-black').addEventListener('click', () => {
  state.side = 'b';
  state.sel = null;
  state.targets = [];
  render();
  scheduleAuto(600);
});
el('flip-view').addEventListener('click', () => {
  state.flipView = !state.flipView;
  clearArrows();
  render();
});

el('auto-red').addEventListener('click', () => toggleAuto('w'));
el('auto-black').addEventListener('click', () => toggleAuto('b'));

el('auto-pause').addEventListener('click', () => {
  AUTO.paused = !AUTO.paused;
  AUTO.fail = 0;
  refreshAutoUi();
  if (AUTO.paused) clearAutoTimer();
  else scheduleAuto(600);
});
el('auto-speed').addEventListener('change', (e) => {
  AUTO.think = Number(e.target.value) || 1600;
  if ((AUTO.red || AUTO.black) && !AUTO.paused) scheduleAuto(400);
});

el('pv-prev').addEventListener('click', () => applyPreviewStep(PREVIEW.idx - 1));
el('pv-next').addEventListener('click', () => applyPreviewStep(PREVIEW.idx + 1));
el('pv-exit').addEventListener('click', () => exitPreview());

window.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    if (PREVIEW.open) { exitPreview(); return; }
    state.sel = null;
    state.targets = [];
    render();
  }
  if (PREVIEW.open && e.key === 'ArrowLeft') applyPreviewStep(PREVIEW.idx - 1);
  if (PREVIEW.open && e.key === 'ArrowRight') applyPreviewStep(PREVIEW.idx + 1);
});

drawGrid();
buildPalette();
refreshAutoUi();
loadFen(START_FEN);
window.__appReady = true;
if (window.__bootTimer) clearTimeout(window.__bootTimer);
health().then(() => { if (el('auto').checked) scheduleAnalyze(400); });