// Noughts and crosses for two, or against the computer. Cross = a starfish, nought = a life ring. First to 5 rounds takes the match.
const M = Modifier, P = ColorProvider, middle = Alignment.CenterVertically, GOAL = 5;
const K = { ground: P("#0B5E99", "#0D3554"), ink: P("#FFFFFF", "#FFFFFF"), box: P("#084A7A", "#1B4B70"), track: P("#4B8FBF", "#4A7697"), accent: P("#FFD15C", "#FFD15C"), onAccent: P("#0D3554", "#0D3554"), sand: P("#FFE3A0", "#F0C878"), star: P("#FF8F75", "#FF8F75"), ring: P("#FFFFFF", "#FFFFFF"), starWon: P("#B5240F", "#B5240F"), ringWon: P("#0B5E99", "#0B5E99"), band: P("#3FA9EE", "#3FA9EE"), eye: P("#0A1C38", "#0A1C38") };
const NAMES = ["Star", "Ring"], MODES = [["2 players", "users"], ["Easy", "smiley"], ["Tricky", "lightning"]];
const LINES = [[0, 1, 2], [3, 4, 5], [6, 7, 8], [0, 3, 6], [1, 4, 7], [2, 5, 8], [0, 4, 8], [2, 4, 6]];

// RULES. moves: the squares in the order played. Side 0 is the starfish, side 1 the ring; the computer is the ring.
const whoAt = (s, i) => (s.first + i) % 2;
const gridOf = s => { const g = Array(9).fill(null); s.moves.forEach((c, i) => { g[c] = whoAt(s, i); }); return g; };
const lineOf = g => LINES.find(l => g[l[0]] !== null && l.every(c => g[c] === g[l[0]])) ?? null;
const isOver = s => s.moves.length === 9 || lineOf(gridOf(s)) !== null;
const robotTurn = s => s.mode > 0 && whoAt(s, s.moves.length) === 1 && !isOver(s);
const canUndo = s => s.moves.some((_, i) => !s.mode || whoAt(s, i) === 0);
const robotPick = s => {
  const g = gridOf(s), free = g.flatMap((v, i) => (v === null ? [i] : [])), any = a => a[Math.floor(Math.random() * a.length)];
  const winFor = p => free.find(i => { const h = [...g]; h[i] = p; return lineOf(h); }), mine = winFor(1), yours = winFor(0);
  if (s.mode === 1) { const dull = free.filter(i => i !== mine); return any(dull.length && Math.random() < 0.7 ? dull : free); }   // Easy: never blocks, mostly misses its own win
  if (mine !== undefined && Math.random() < 0.9) return mine;
  if (yours !== undefined && Math.random() < 0.9) return yours;
  return g[4] === null ? 4 : any(free);
};
const put = (s, c) => { s.moves = [...s.moves, c]; const l = lineOf(gridOf(s)); if (l) { const w = gridOf(s)[l[0]]; s.won = s.won.map((n, i) => n + (i === w ? 1 : 0)); } };
const robot = s => { if (robotTurn(s)) put(s, robotPick(s)); };

// PARTS
const say = (text, size, weight, color, m = M, more) => Text(String(text), m, { fontSize: size, fontWeight: weight, color, letterSpacing: 0, maxLines: 1, overflow: TextOverflow.Ellipsis, ...more });
const piece = (side, s, won = false, m = M) => Canvas(m.size(s), d => {
  const u = s / 100, dot = (x, y, r, color) => d.drawCircle({ color, radius: r * u, center: Offset(x * u, y * u) });
  const path = steps => Path(steps.map(([k, ...v]) => k + (k === "A" ? [v[0] * u, v[0] * u, 0, 1, v[1], v[2] * u, v[3] * u] : v.map(n => n * u)).join(" ")).join(""));
  if (side === 0) for (const steps of [[["M", 4.4, 25.6], ["A", 15, 1, 25.6, 4.4], ["L", 95.6, 74.4], ["A", 15, 1, 74.4, 95.6], ["Z"]], [["M", 74.4, 4.4], ["A", 15, 1, 95.6, 25.6], ["L", 25.6, 95.6], ["A", 15, 1, 4.4, 74.4], ["Z"]]]) d.drawPath({ path: path(steps), color: won ? K.starWon : K.star });
  else {
    d.drawPath({ path: path([["M", 0, 50], ["A", 50, 1, 100, 50], ["A", 50, 1, 0, 50], ["Z"], ["M", 27, 50], ["A", 23, 0, 73, 50], ["A", 23, 0, 27, 50], ["Z"]]), color: won ? K.ringWon : K.ring });
    for (const a of [-120, -30, 60, 150]) d.drawArc({ color: K.band, startAngle: a, sweepAngle: 60, useCenter: false, topLeft: Offset(13.5 * u, 13.5 * u), size: Size(73 * u, 73 * u), style: Stroke({ width: 27 * u }) });
  }
  if (s < 24) return;
  const y = side ? 14 : 45;
  for (const x of [40, 60]) { dot(x, y, 8.5, Color.White); dot(x, y + 1, 4.8, K.eye); }
});
const key = (icon, says, onClick, fill, ink, size, enabled = true) => FilledIconButton(M.size(size), { onClick, enabled, colors: IconButtonDefaults.filledIconButtonColors({ containerColor: fill, contentColor: ink }) }, Icon(icon, M.size(20), { bold: true, contentDescription: says }));

const board = (s, B) => {
  const g = gridOf(s), won = lineOf(g), over = isOver(s), gap = B < 100 ? 1 : B < 116 ? 2 : B < 200 ? 5 : 8, c = (B - 2 * gap) / 3, last = s.moves[s.moves.length - 1];
  const cell = i => {
    const v = g[i], hit = won !== null && won.includes(i), open = v === null && !over, shape = RoundedCornerShape(Math.min(16, c * 0.24));
    const where = "Row " + (Math.floor(i / 3) + 1) + ", column " + (i % 3 + 1) + ", " + (v === null ? "open" : NAMES[v]);
    return Box(M.size(c).background(hit ? K.accent : open ? K.sand : K.box, shape).border(i === last && !over ? 2 : 0, i === last && !over ? K.accent : Color.Transparent, shape).clickable(action("play", { i }), { enabled: open }).semantics({ contentDescription: where }), { contentAlignment: Alignment.Center },
      v === null ? null : piece(v, Math.round(c * 0.68), hit));
  };
  return CompositionLocalProvider(LocalLayoutDirection.provides(LayoutDirection.Ltr), Column(M.size(B), { verticalArrangement: Arrangement.SpaceBetween },
    ...[0, 3, 6].map(r => Row(M.width(B), { horizontalArrangement: Arrangement.SpaceBetween }, cell(r), cell(r + 1), cell(r + 2)))));
};
// The rounds that a side has won: its piece and 5 discs, in a row or as a tower that fills from below
const discs = (s, side, d) => Array.from({ length: GOAL }, (_, i) => Box(M.size(d).background(i < s.won[side] ? (side ? K.ring : K.star) : K.track, CircleShape)));
const winsOf = (s, side) => M.semantics({ contentDescription: NAMES[side] + ", " + s.won[side] + " of " + GOAL + " wins" });
const scoreRow = (s, side, w, most) => { const p = Math.min(most, w * 0.22), d = Math.min(most * 0.7, (w - p - 8) / 6); return Row(winsOf(s, side).width(w).height(most), { verticalAlignment: middle, horizontalArrangement: Arrangement.SpaceBetween }, piece(side, p), ...discs(s, side, d)); };
const tower = (s, side, w, h) => { const p = Math.min(w, h * 0.2), d = Math.min(w * 0.8, (h - p) / 6.2); return Column(winsOf(s, side).size(w, h), { verticalArrangement: Arrangement.SpaceBetween, horizontalAlignment: Alignment.CenterHorizontally }, piece(side, p), ...discs(s, side, d).reverse()); };

widget = {
  initialState: { mode: 0, first: 0, moves: [], won: [0, 0] },
  actions: {
    play(ctx, a) { const s = ctx.state; if (isOver(s) || !(a.i >= 0 && a.i < 9) || s.moves.includes(a.i)) return; put(s, a.i); robot(s); },
    again(ctx) { const s = ctx.state; if (!isOver(s)) return; if (Math.max(...s.won) >= GOAL) s.won = [0, 0]; s.first = 1 - s.first; s.moves = []; robot(s); },
    undo(ctx) { const s = ctx.state; if (!canUndo(s)) return; const g = gridOf(s), l = lineOf(g); if (l) s.won = s.won.map((n, i) => n - (i === g[l[0]] ? 1 : 0)); do s.moves = s.moves.slice(0, -1); while (s.mode > 0 && whoAt(s, s.moves.length) === 1 && s.moves.length); },
    mode(ctx, a) { const s = ctx.state; s.mode = a.to; robot(s); },   // the round on the board goes on
  },
  render(ctx) {
    const W = ctx.width, H = ctx.height, f = ctx.size, s = ctx.state, E = W < 150 || H < 130 ? 16 : 20, w = W - 2 * E, h = H - 2 * E;
    const over = isOver(s), g = gridOf(s), l = lineOf(g), side = l ? g[l[0]] : whoAt(s, s.moves.length), match = Math.max(...s.won) >= GOAL && l !== null;
    const words = !over ? NAMES[side] + "’s turn" : l ? NAMES[side] + (match ? " is champion" : " wins") : "It’s a draw";
    const status = (room, most, text = words) => say(text, [28, 20, 17, 15].find(z => z <= most && text.length * 0.56 * z <= room * 0.94) ?? 13, FontWeight.Bold, K.ink);
    const back = size => key("arrowBendUpLeft", "Undo", action("undo"), K.box, K.ink, size, canUndo(s));
    const again = size => key("arrowCounterClockwise", "Play again", action("again"), K.accent, K.onAccent, size);
    const next = (s.mode + 1) % 3;
    const mode = (room, size) => room < 84 ? key(MODES[s.mode][1], MODES[s.mode][0] + ", change", action("mode", { to: next }), K.box, K.ink, size)
      : Row(M.width(room).height(size).background(K.box, CircleShape).clickable(action("mode", { to: next })), { verticalAlignment: middle, horizontalArrangement: Arrangement.spacedBy(6, Alignment.CenterHorizontally) }, room < 98 ? null : Icon(MODES[s.mode][1], M.size(20), { bold: true }), say(MODES[s.mode][0], 13, FontWeight.SemiBold, K.ink));
    // Play again in words, where a round has ended; else undo, and who plays
    const foot = (room, size) => Row(M.width(room), { verticalAlignment: middle, horizontalArrangement: Arrangement.SpaceBetween },
      over && room >= 150 ? Button(M.width(room - size - 8).height(size), { onClick: action("again"), shape: CircleShape, colors: ButtonDefaults.buttonColors({ containerColor: K.accent, contentColor: K.onAccent }), contentPadding: PaddingValues({ horizontal: 8 }) }, say("Play again", 15, FontWeight.SemiBold))
        : over ? again(size) : mode(room - size - 8, size), back(size));
    const root = (m, c) => Surface({ color: K.ground, contentColor: K.ink }, Box(m, { contentAlignment: Alignment.Center }, c));

    const beside = f === "wide" || (f === "small" && W >= H + 60);   // the words stand beside the board
    const turnPiece = z => piece(side ?? 0, z, false, l || !over ? M : M.alpha(0));   // who plays now, or who has won, for a child who can't read yet
    if (f === "small" && !beside) {
      const top = H >= 200 && w >= 124 ? 44 : 32, tight = Math.min(E, H < 200 ? 10 : E), B = Math.min(W - 24, H - 2 * tight - top - 6);
      return root(M.fillMaxSize(), Column(M.width(Math.max(w, B)).height(H - 2 * tight), { verticalArrangement: Arrangement.SpaceBetween, horizontalAlignment: Alignment.CenterHorizontally },
        over ? Row(M.fillMaxWidth().height(top), { verticalAlignment: middle }, Box(M.weight(1), status(w - 36, 17, l ? NAMES[side] + " wins" : "Draw")), again(32))
          : Row(M.fillMaxWidth().height(top), { verticalAlignment: middle, horizontalArrangement: Arrangement.SpaceBetween }, piece(side, top, false, M.semantics({ contentDescription: words })), mode(0, 32), back(32)),
        board(s, B)));
    }
    if (beside) {
      const flat = H < 160, B = flat ? H - 16 : Math.min(h, w * 0.58), x = flat ? W - B - 24 - E : w - B - (w < 260 ? 12 : 20), two = flat && x >= 230, cw = two ? 130 : x;
      const size = !flat && x >= 150 && h >= 150 ? 40 : 32, big = !flat && x >= 140 && h >= 150, row = Math.min(24, (h - size - (big ? 56 : 34)) / 2 - (big ? 12 : 8));
      return root(M.fillMaxSize(), Row(flat ? M.width(W - 8 - E).height(B) : M.width(w).height(h), { verticalAlignment: middle, horizontalArrangement: Arrangement.SpaceBetween }, board(s, B),
        Column(M.width(cw).fillMaxHeight(), { verticalArrangement: flat ? Arrangement.SpaceEvenly : Arrangement.SpaceBetween }, big ? Row(M.fillMaxWidth().height(56), { verticalAlignment: middle, horizontalArrangement: Arrangement.spacedBy(8) }, turnPiece(56), say(words, words.length * 0.56 * 20 <= (cw - 64) * 1.7 && cw >= 150 ? 20 : 17, FontWeight.Bold, K.ink, M.weight(1), { maxLines: 2, lineHeight: 23 })) : status(cw, 28),
          flat ? null : Column({ verticalArrangement: Arrangement.spacedBy(8) }, scoreRow(s, 0, cw, row), scoreRow(s, 1, cw, row)), foot(cw, size)),
        two ? Column({ verticalArrangement: Arrangement.spacedBy(8) }, scoreRow(s, 0, x - cw - 20, 22), scoreRow(s, 1, x - cw - 20, 22)) : null));
    }
    const line = Math.round((w < 130 ? 22 : 34) * Math.min(ctx.fontScale, 1.2));
    if (f === "tall") {
      const size = w < 130 ? 32 : 40, B = Math.min(w, h - 130), pz = H >= 380 && w >= 130 ? 48 : 0, room = h - Math.max(line, pz) - B - size - 36, high = room >= 110, t = Math.min(w * 0.4, 64);
      return root(M.fillMaxSize(), Column(M.width(Math.max(w, B)).height(h), { verticalArrangement: Arrangement.SpaceBetween, horizontalAlignment: Alignment.CenterHorizontally },
        Row(M.fillMaxWidth(), { verticalAlignment: middle, horizontalArrangement: Arrangement.spacedBy(8) }, pz ? turnPiece(pz) : null, status(w - (pz ? pz + 8 : 0), 28)), board(s, B),
        high ? Row(M.width(w), { horizontalArrangement: Arrangement.SpaceBetween }, tower(s, 0, t, room), tower(s, 1, t, room))
          : Column({ verticalArrangement: Arrangement.spacedBy(6) }, scoreRow(s, 0, w, Math.min(28, room / 2 - 3)), scoreRow(s, 1, w, Math.min(28, room / 2 - 3))),
        foot(w, size)));
    }
    // large: a tower of wins at each side of the board, or 2 rows under it where the cell is high
    const size = h < 300 ? 32 : 40, pz = h < 300 ? 32 : 48, free = h - size - pz - 24, B1 = Math.min(free, w * 0.76), B2 = Math.min(w, free - 76), rows = B2 > B1, B = Math.max(B1, B2), tw = Math.min((w - B) / 2 - 8, B * 0.17), rh = Math.min(48, (free - B - 24) / 2);
    const pick = (i, share) => Box(M.weight(share).fillMaxHeight().background(s.mode === i ? K.accent : Color.Transparent, CircleShape).selectable(s.mode === i, action("mode", { to: i })), { contentAlignment: Alignment.Center }, say(MODES[i][0], w < 260 ? 13 : 15, FontWeight.SemiBold, s.mode === i ? K.onAccent : K.ink));
    return root(M.fillMaxSize(), Column(M.width(w).height(h), { verticalArrangement: Arrangement.SpaceBetween, horizontalAlignment: Alignment.CenterHorizontally },
      Row(M.fillMaxWidth().height(pz), { verticalAlignment: middle, horizontalArrangement: Arrangement.spacedBy(8) }, turnPiece(pz), Box(M.weight(1), status(w - 2 * size - pz - 24, 28)), over ? again(size) : null, back(size)),
      rows ? board(s, B) : Row(M.width(B + 2 * tw + 2 * Math.min(28, (w - B) / 2 - tw)), { horizontalArrangement: Arrangement.SpaceBetween, verticalAlignment: middle }, tower(s, 0, tw, B), board(s, B), tower(s, 1, tw, B)),
      rows ? Column({ verticalArrangement: Arrangement.spacedBy(8) }, scoreRow(s, 0, w, rh), scoreRow(s, 1, w, rh)) : null,
      Row(M.fillMaxWidth().height(size).background(K.box, CircleShape), pick(0, 1.35), pick(1, 0.9), pick(2, 1))));
  },
};
