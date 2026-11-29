// 中国象棋规则模块：FEN 解析、走法生成、合法性过滤、中文记谱

export const START_FEN = 'rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1';

export const CN = {
  K: '帅', A: '仕', B: '相', N: '马', R: '车', C: '炮', P: '兵',
  k: '将', a: '士', b: '象', n: '马', r: '车', c: '炮', p: '卒',
};

const RED_DIGITS = '一二三四五六七八九';
const BLACK_DIGITS = '123456789';
const STRAIGHT = new Set(['K', 'R', 'C', 'P']);

export const isRed = (p) => !!p && p === p.toUpperCase();
const inBoard = (r, c) => r >= 0 && r < 10 && c >= 0 && c < 9;
const at = (r, c) => r * 9 + c;
const inPalace = (r, c, red) => c >= 3 && c <= 5 && (red ? r >= 7 : r <= 2);

export function parseFen(fen) {
  const parts = String(fen).trim().split(/\s+/);
  const rows = (parts[0] || '').split('/');
  if (rows.length !== 10) throw new Error('FEN 必须是 10 行');
  const board = new Array(90).fill('');
  rows.forEach((row, r) => {
    let c = 0;
    for (const ch of row) {
      if (ch >= '1' && ch <= '9') c += Number(ch);
      else { if (c < 9) board[at(r, c)] = ch; c += 1; }
    }
  });
  return { board, side: parts[1] === 'b' ? 'b' : 'w' };
}

export function toFen(board, side) {
  const rows = [];
  for (let r = 0; r < 10; r++) {
    let s = '', empty = 0;
    for (let c = 0; c < 9; c++) {
      const p = board[at(r, c)];
      if (!p) { empty += 1; continue; }
      if (empty) { s += empty; empty = 0; }
      s += p;
    }
    if (empty) s += empty;
    rows.push(s || '9');
  }
  return rows.join('/') + ' ' + side + ' - - 0 1';
}

export function genPseudo(board, from) {
  const p = board[from];
  if (!p) return [];
  const red = isRed(p);
  const r = (from / 9) | 0;
  const c = from % 9;
  const type = p.toUpperCase();
  const out = [];
  const add = (rr, cc) => {
    if (!inBoard(rr, cc)) return;
    const t = board[at(rr, cc)];
    if (t && isRed(t) === red) return;
    out.push(at(rr, cc));
  };

  if (type === 'R' || type === 'C') {
    const dirs = [[1, 0], [-1, 0], [0, 1], [0, -1]];
    for (const d of dirs) {
      let rr = r + d[0], cc = c + d[1], screen = 0;
      while (inBoard(rr, cc)) {
        const t = board[at(rr, cc)];
        if (type === 'R') {
          if (!t) out.push(at(rr, cc));
          else { if (isRed(t) !== red) out.push(at(rr, cc)); break; }
        } else {
          if (!t) { if (screen === 0) out.push(at(rr, cc)); }
          else if (screen === 0) screen = 1;
          else { if (isRed(t) !== red) out.push(at(rr, cc)); break; }
        }
        rr += d[0]; cc += d[1];
      }
    }
  } else if (type === 'N') {
    const jumps = [
      [-2, -1, -1, 0], [-2, 1, -1, 0], [2, -1, 1, 0], [2, 1, 1, 0],
      [-1, -2, 0, -1], [1, -2, 0, -1], [-1, 2, 0, 1], [1, 2, 0, 1],
    ];
    for (const j of jumps) {
      if (!inBoard(r + j[0], c + j[1])) continue;
      if (board[at(r + j[2], c + j[3])]) continue; // 蹩马腿
      add(r + j[0], c + j[1]);
    }
  } else if (type === 'B') {
    const diag = [[2, 2], [2, -2], [-2, 2], [-2, -2]];
    for (const d of diag) {
      const rr = r + d[0], cc = c + d[1];
      if (!inBoard(rr, cc)) continue;
      if (board[at(r + d[0] / 2, c + d[1] / 2)]) continue; // 塞象眼
      if (red ? rr < 5 : rr > 4) continue; // 象不过河
      add(rr, cc);
    }
  } else if (type === 'A') {
    const diag = [[1, 1], [1, -1], [-1, 1], [-1, -1]];
    for (const d of diag) {
      const rr = r + d[0], cc = c + d[1];
      if (!inBoard(rr, cc) || !inPalace(rr, cc, red)) continue;
      add(rr, cc);
    }
  } else if (type === 'K') {
    const orth = [[1, 0], [-1, 0], [0, 1], [0, -1]];
    for (const d of orth) {
      const rr = r + d[0], cc = c + d[1];
      if (!inBoard(rr, cc) || !inPalace(rr, cc, red)) continue;
      add(rr, cc);
    }
    const ek = board.indexOf(red ? 'k' : 'K');
    if (ek >= 0 && ek % 9 === c) {
      const step = ek > from ? 9 : -9;
      let blocked = false;
      for (let i = from + step; i !== ek; i += step) if (board[i]) { blocked = true; break; }
      if (!blocked) out.push(ek); // 飞将
    }
  } else if (type === 'P') {
    add(red ? r - 1 : r + 1, c);
    const crossed = red ? r <= 4 : r >= 5;
    if (crossed) { add(r, c - 1); add(r, c + 1); }
  }
  return out;
}

export function isCheck(board, red) {
  const kpos = board.indexOf(red ? 'K' : 'k');
  if (kpos < 0) return true;
  for (let i = 0; i < 90; i++) {
    const p = board[i];
    if (!p || isRed(p) === red) continue;
    if (genPseudo(board, i).indexOf(kpos) >= 0) return true;
  }
  return false;
}

export function legalMovesFrom(board, from, side) {
  const red = side === 'w';
  const out = [];
  for (const to of genPseudo(board, from)) {
    const nb = board.slice();
    nb[to] = nb[from];
    nb[from] = '';
    if (!isCheck(nb, red)) out.push(to);
  }
  return out;
}

export function allLegalMoves(board, side) {
  const red = side === 'w';
  const out = [];
  for (let i = 0; i < 90; i++) {
    const p = board[i];
    if (!p || isRed(p) !== red) continue;
    for (const to of legalMovesFrom(board, i, side)) out.push({ from: i, to, piece: p });
  }
  return out;
}

export function toChinese(board, from, to) {
  const fr = (from / 9) | 0, fc = from % 9;
  const tr = (to / 9) | 0, tc = to % 9;
  const p = board[from];
  if (!p) return '';
  const red = isRed(p);
  const name = CN[p];
  const digits = red ? RED_DIGITS : BLACK_DIGITS;
  const colFrom = red ? 9 - fc : fc + 1;
  const colTo = red ? 9 - tc : tc + 1;
  if (fr === tr) return name + digits[colFrom - 1] + '平' + digits[colTo - 1];
  const forward = red ? tr < fr : tr > fr;
  const action = forward ? '进' : '退';
  const val = STRAIGHT.has(p.toUpperCase()) ? Math.abs(tr - fr) : colTo;
  return name + digits[colFrom - 1] + action + digits[val - 1];
}

export function uciOf(from, to) {
  const f = (i) => String.fromCharCode(97 + (i % 9));
  const rk = (i) => 9 - ((i / 9) | 0);
  return f(from) + rk(from) + f(to) + rk(to);
}

export function parseUci(u) {
  const f = (ch) => ch.charCodeAt(0) - 97;
  return { from: (9 - Number(u[1])) * 9 + f(u[0]), to: (9 - Number(u[3])) * 9 + f(u[2]) };
}

export function chineseLine(board, pv) {
  const out = [];
  let b = board.slice();
  for (const u of pv) {
    if (!u || u.length < 4) break;
    const m = parseUci(u);
    if (!b[m.from]) break;
    out.push(toChinese(b, m.from, m.to));
    b = b.slice();
    b[m.to] = b[m.from];
    b[m.from] = '';
  }
  return out;
}
