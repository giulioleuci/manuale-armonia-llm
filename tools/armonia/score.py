"""Incisione generica con durate: righi (violino/basso/gran rigo) con piu' voci, sigle, numerica,
testi, legature, tratteggi, frecce e riquadri. Stesse primitive (Bravura, DejaVu) di engrave.py.

Sintassi delle voci (stringa di token separati da spazio):
  nota/accordo  C4  |  C4,E4,G4  |  Bb3:2  |  F#4:4.  |  C4:2~ (legata alla successiva)
  pausa         r:2
  durata        1 2 4 8 16 (1=intera, 2=minima ...), punto finale '.'; se omessa resta l'ultima
  stanghetta    |  ||  |.   (dopo l'ultima nota della battuta)
  gambo         suffisso u/d dopo la durata (es. C4:2u)
Spartito:
  dict(staves='grand'|'treble'|'bass', key=nacc, time='4/4'|'C'|'cut'|None,
       T=['voce1', 'voce2'], B=[...],          # voci del rigo di violino / di basso
       lanes=[dict(kind='fig'|'rn'|'txt', pos='gap'|'below'|'above', ref='B1', items='3 4/3 - ...')],
       marks=[...])
Le etichette (items) seguono gli eventi (note e pause) della voce `ref`; '-' = nessuna;
virgolette per testi con spazi. rn: V, V^7, I^6/4 (cifre impilate a destra); fig: 6/4/3, #6, b3.
Marks: ('dash'|'line'|'arrow'|'slur', a, b), ('box', a, b), ('brk', a, b, 'above'|'below', testo),
       ('text', ref, 'above'|'below'|'gap'|'at', testo, dy, size, align), ('circle', ref), ('fermata', ref),
       ('hdash', a, b, 'below', dy), ('vdash', a, y)  con ref 'T1:3' = voce T1, evento 3 ('T1:3.1' = 2a nota dell'accordo)."""
import os, re, shlex, subprocess, tempfile, shutil
from reportlab.pdfgen import canvas
from reportlab.lib.colors import black, HexColor
from .engrave import *      # noqa: costanti, Staff, head, draw_acc, ...
from .engrave import S, H, HW, GSC, STEM_W, STEM_DX, STEMLEN, LEDGER_W, LEDGER_X, STAFF_W, THIN_W, THICK_W, BAR_SEP, BEAM_W
from .glyphs import draw_glyph

CLEF = {'T': 'treble', 'A': 'alto', 'N': 'tenor', 'B': 'bass'}


def draw_clef2(c, clef, x, st):
    if clef in ('alto', 'tenor'):
        c.setFillColor(black); draw_glyph(c, 0xE05C, x, st.yb + (2 if clef == 'alto' else 3) * S, GSC)
    else: draw_clef(c, clef, x, st)


BASE = {'1': 4, '2': 2, '4': 1, '8': .5, '16': .25, '32': .125}
REST = {4: 0xE4E3, 2: 0xE4E4, 1: 0xE4E5, .5: 0xE4E6, .25: 0xE4E7}
FLAG = {.5: (0xE240, 0xE241), .25: (0xE242, 0xE243)}
DOT = 0xE1E7
ACCV = {'#': '♯', 'b': '♭', 'n': '♮', '##': '𝄪', 'bb': '♭♭'}
RED = HexColor('#c0392b')


def parse_voice(s):
    ev, t, last = [], 0.0, '4'
    for tok in s.split():
        if tok in ('|', '||', '|.'):
            ev[-1]['bar'] = tok
            continue
        m = re.match(r'^([^:~]+?)(?::(\d+)(\.{0,2})([ud]?)(?:=([\d.]+))?)?(~?)$', tok)
        if not m: raise ValueError('token non valido: ' + tok)
        body, dur, dots, stem, over, tie = m.groups()
        if body == 's' and dur: last_s = float(dur)
        elif dur: last = dur
        d = BASE[last] * (1.5 if dots == '.' else 1.75 if dots == '..' else 1)
        par = '(' in body
        body = body.replace('(', '').replace(')', '')
        rest = body in ('r', 's')
        inv = body == 's'
        if inv and dur: d = float(dur)
        if over: d = float(over)
        ps = [] if rest else sorted(body.split(','), key=step)
        ev.append(dict(t=t, d=d, p=ps, rest=rest, tie=bool(tie), bar=None, base=BASE.get(last, 1), dots=len(dots or ''), stem=stem or None, par=par, inv=inv))
        t += d
    return ev


def _tok(s):
    return shlex.split(s) if s else []


def _lab_w(txt, kind):
    if kind == 'fig': return max([stringWidth(l.lstrip('#bn') or 'x', 'DVB', 8.6) + (6 if l[:1] in '#bn' else 0) for l in txt.split('/')] + [0])
    if kind == 'rn':
        num, _, sup = txt.partition('^')
        return stringWidth(num, 'DVB', 10.2) + (max(stringWidth(l, 'DVB', 6.8) for l in sup.split('/')) + 2 if sup else 0)
    return stringWidth(txt.lstrip('<>'), 'GAR', 9)


def stringWidth(t, f, s):
    from reportlab.pdfbase.pdfmetrics import stringWidth as sw
    return sw(t, f, s)


class Layout:
    """Calcola colonne (onset), posizioni x, alterazioni e righi; poi disegna."""
    def __init__(self, sp):
        self.sp = sp
        self.staves = {'grand': 'TB', 'treble': 'T', 'bass': 'B', 'satb': 'TANB'}[sp.get('staves', 'grand')]
        self.voices = {}      # 'T1' -> eventi
        for L in self.staves:
            for k, v in enumerate(sp.get(L, []), 1):
                self.voices[f'{L}{k}'] = parse_voice(v)
        self.nacc = sp.get('key', 0)
        self.kalt = ks_alt(self.nacc)

    def build(self):
        sp = self.sp
        ev_all = [e for v in self.voices.values() for e in v]
        times = sorted({round(e['t'], 4) for e in ev_all})
        end = max(round(e['t'] + e['d'], 4) for e in ev_all)
        self.times, self.end = times, end
        bars = {round(e['t'] + e['d'], 4): e['bar'] for e in ev_all if e['bar']}
        self.bars = bars
        # alterazioni per rigo e colonna
        self.acc = {}     # (voce, idx, pidx) -> (kind, colonna)
        self.pad = {t: 0 for t in times}
        for L in self.staves:
            st = Staff(CLEF[L], 0)
            mem = {}
            for t in times:
                if any(abs(b - t) < 1e-6 for b in bars if b > 0 and any(abs(e['t'] + e['d'] - b) < 1e-6 and e['bar'] for e in ev_all)):
                    pass
                if t in bars or any(abs(t - b) < 1e-6 for b in bars): mem.clear()
                notes = []
                for vn, evs in self.voices.items():
                    if vn[0] != L: continue
                    for i, e in enumerate(evs):
                        if abs(e['t'] - t) < 1e-6 and not e['rest']:
                            for pi, p in enumerate(e['p']): notes.append(((vn, i, pi), p, st.y(p)))
                notes.sort(key=lambda n: -n[2])
                kinds = layout_accs([(k, p, y) for k, p, y in notes], self.kalt, mem)
                for k, p, y in notes:
                    if parse(p)[3] and not kinds[k]: kinds[k] = 'n'
                cols = []
                for k, p, y in notes:
                    kind = kinds[k]
                    if not kind: continue
                    # le note legate dalla precedente non ripetono l'alterazione
                    col = 0
                    while True:
                        if col >= len(cols): cols.append([])
                        if all(abs(y - y2) >= 5.6 * H for y2 in cols[col]): break
                        col += 1
                    cols[col].append(y)
                    self.acc[k] = (kind, col)
                if cols: self.pad[t] = max(self.pad[t], 3.2 + 8.2 * (len(cols) - 1) + 0.9 * S + 1 + (7 if any(e['par'] for vn, evs in self.voices.items() if vn[0] == L for e in evs if abs(e['t'] - t) < 1e-6) else 0))
        # displaced heads / unisoni tra voci: calcolo al disegno
        # lane: larghezze richieste per evento
        self.need = {t: 0 for t in times}
        self.lanes = []
        for ln in sp.get('lanes', []):
            toks = _tok(ln['items'])
            evs = self.voices[ln.get('ref', 'B1' if 'B' in self.staves else 'T1')]
            if len(toks) > len(evs): raise ValueError(f"lane con {len(toks)} etichette per {len(evs)} eventi: {ln['items']}")
            lab = []
            for e, tk in zip(evs, toks):
                if tk != '-':
                    lab.append((round(e['t'], 4), tk))
                    self.need[round(e['t'], 4)] = max(self.need[round(e['t'], 4)], _lab_w(tk, ln['kind']) * (0.5 if ln['kind'] != 'rn' else 1) * 2 + 4 if ln['kind'] != 'txt' else 0)
            self.lanes.append((ln, lab))
        # x delle colonne
        x = 0
        self.xs = {}
        for k, t in enumerate(times):
            nxt = times[k + 1] if k + 1 < len(times) else end
            dd = nxt - t
            w = max(31 * (dd ** .55) if dd > 0 else 20, self.need[t], 18) * sp.get('wscale', 1)
            if k + 1 < len(times): w = max(w, self.pad[times[k + 1]] + HW + 4 + (6 if t + dd in bars else 0))
            elif True: w = max(w * .8, HW + 8)
            self.xs[t] = x
            x += w
        self.width = x

    def build_geometry(self, x0=15, ytop=0):
        """Posizioni dei righi e dell'inizio musica"""
        sp = self.sp
        top = ytop
        self.gap = sp.get('gap', GAP)
        self.stf = {}
        y = top
        for L in self.staves:
            self.stf[L] = Staff(CLEF[L], y - 4 * S)
            y = y - 4 * S - self.gap
        self.x0 = x0
        self.hasbrace = sp.get('staves', 'grand') == 'grand'
        k = x0 + 4 + 22
        self.xk0 = k


def draw_rest(c, st, dur, x, voice_idx=0, nv=1):
    cp = REST[dur]
    rel = {4: 6, 2: 4, 1: 4, .5: 4, .25: 4}[dur]
    if nv > 1: rel += 3 if voice_idx == 0 else -3
    if dur >= 4: rel = rel  # appesa alla quarta linea
    c.setFillColor(black)
    draw_glyph(c, cp, x - 3, st.ly(rel), GSC)


def draw_score(c, sp, x0, ytop):
    """Disegna uno spartito con l'angolo alto-sinistro del primo rigo in (x0, ytop). Ritorna (x1, ybottom, ytop_extent)."""
    lay = Layout(sp)
    lay.build()
    lay.build_geometry(x0, ytop)
    stf, staves = lay.stf, lay.staves
    first = stf[staves[0]]
    last = stf[staves[-1]]
    # armatura, chiave, tempo
    xk = x0 + 4
    for L in staves: draw_clef2(c, CLEF[L], xk, stf[L])
    xk += 22
    xe = xk
    for L in staves: xe = max(xe, draw_keysig(c, lay.nacc, xk, stf[L]))
    tm = sp.get('time')
    if tm:
        xt = xe + 5
        for L in staves:
            if tm in ('C', 'cut'):
                c.setFillColor(black); draw_glyph(c, 0xE08A if tm == 'C' else 0xE08B, xt, stf[L].ly(4), GSC)
            else:
                n, d = tm.split('/')
                for num, rel in ((n, 6), (d, 2)):
                    ww = 0
                    for ch_ in num:
                        draw_glyph(c, 0xE080 + int(ch_), xt + ww, stf[L].ly(rel), GSC); ww += 1.7 * S
        xe = xt + (10 if tm in ('C', 'cut') else 1.7 * S * max(len(tm.split('/')[0]), len(tm.split('/')[1])) + 2)
    gap0 = sp.get('lead', 14)
    xo = xe + gap0 + (lay.pad[lay.times[0]] if lay.pad[lay.times[0]] else 0)
    X = {t: xo + v for t, v in lay.xs.items()}
    x1 = xo + lay.width + sp.get('tail', 0)
    # linee, graffa
    for L in staves: draw_staff_lines(c, stf[L], x0, x1)
    c.setStrokeColor(black); c.setLineWidth(THIN_W)
    c.line(x0, first.yb + 4 * S, x0, last.yb)
    if lay.hasbrace:
        c.setFillColor(black); draw_brace(c, x0, first.yb + 4 * S, last.yb)
    # stanghette
    endtok = None
    for b, kind in sorted(lay.bars.items()):
        later = [t for t in lay.times if t >= b - 1e-6]
        if later and abs(later[0] - b) > 1e-6 or not later:
            later = [t for t in lay.times if t >= b - 1e-6]
        if b >= lay.end - 1e-6:
            xb = x1 if True else 0
            endtok = kind
        else:
            nx = min(t for t in lay.times if t >= b - 1e-6)
            xb = X[nx] - lay.pad[nx] - HW / 2 - 5
        _barline(c, xb, kind, first, last, final_x=x1 if b >= lay.end - 1e-6 else None, conn=sp.get('conn', True), stf=stf, staves=staves)
    pos = {}
    ties = []
    # note
    for vn, evs in lay.voices.items():
        L = vn[0]; st = stf[L]
        nv = len([k for k in lay.voices if k[0] == L])
        vi = int(vn[1]) - 1
        mid = st.ly(4)
        # direzione gambi
        for i, e in enumerate(evs):
            if e['rest']: continue
            ys = [st.y(p) for p in e['p']]
            if e['stem']: e['dir'] = 1 if e['stem'] == 'u' else -1
            elif nv > 1: e['dir'] = 1 if vi == 0 else -1
            else:
                far = max(ys + [mid], key=lambda y: abs(y - mid)) if False else (max(ys, key=lambda y: abs(y - mid)))
                e['dir'] = -1 if far >= mid else 1
    # beaming: gruppi di crome/semicrome nella stessa battuta di semiminima
    beam = {}
    bg = sp.get('beamgroup', 1)
    for vn, evs in lay.voices.items():
        g = []
        def flush():
            if len(g) >= 2:
                for e in g: beam[id(e)] = list(g)
            g.clear()
        for e in evs:
            if e['rest'] or e['base'] > .5 or e['dots'] and e['base'] >= 1:
                flush(); continue
            if g and int((e['t'] + 1e-6) / bg) != int((g[0]['t'] + 1e-6) / bg): flush()
            g.append(e)
        flush()
    # pass 1: coordinate teste, alterazioni, spostamenti
    for vn, evs in lay.voices.items():
        L = vn[0]; st = stf[L]
        nv = len([k for k in lay.voices if k[0] == L])
        for i, e in enumerate(evs):
            x = X[round(e['t'], 4)]
            e['x'] = x
            if e['rest']:
                e['hx'] = [x]; e['y'] = [st.ly(4)]
                continue
            e['hx'] = [x] * len(e['p']); e['y'] = [st.y(p) for p in e['p']]
            ps = e['p']; stps = [step(p) for p in ps]
            if len(ps) > 1:
                if e['dir'] > 0:
                    k = 0
                    disp = [False] * len(ps)
                    for j in range(1, len(ps)):
                        if stps[j] - stps[j - 1] <= 1 and not disp[j - 1]: disp[j] = True
                else:
                    disp = [False] * len(ps)
                    for j in range(len(ps) - 2, -1, -1):
                        if stps[j + 1] - stps[j] <= 1 and not disp[j + 1]: disp[j] = True
                for j, d_ in enumerate(disp):
                    if d_: e['hx'][j] = x + (HW - .6) * (1 if e['dir'] > 0 else -1)
    # unisoni/seconde tra voci dello stesso rigo
    for L in staves:
        vs = [(vn, evs) for vn, evs in lay.voices.items() if vn[0] == L]
        if len(vs) < 2: continue
        (_, A), (_, B) = vs[0], vs[1]
        for ea in A:
            for eb in B:
                if ea['rest'] or eb['rest'] or abs(ea['t'] - eb['t']) > 1e-6: continue
                if min(abs(step(p) - step(q)) for p in ea['p'] for q in eb['p']) <= 1 and \
                        not (ea['p'] == eb['p'] and ea['base'] == eb['base'] and False):
                    same = ea['p'] == eb['p']
                    if not same or ea['base'] != eb['base']:
                        eb['hx'] = [h - HW + .8 for h in eb['hx']]
    # pass 2: disegno
    ledger_done = set()
    for vn, evs in lay.voices.items():
        L = vn[0]; st = stf[L]
        nv = len([k for k in lay.voices if k[0] == L])
        vi = int(vn[1]) - 1
        for i, e in enumerate(evs):
            pos[(vn, i)] = e
            if e['rest'] and e['inv']: continue
            if e['rest']:
                draw_rest(c, st, e['base'] if e['base'] in REST else 1, e['x'], vi, nv)
                _dots(c, e, st, rest=True)
                continue
            t = round(e['t'], 4)
            # alterazioni
            for pi, p in enumerate(e['p']):
                a = lay.acc.get((vn, i, pi))
                if a:
                    kind, col = a
                    left = min(e['hx']) - HW / 2
                    xl = left - 3.2 - acc_width(kind) - col * 8.2
                    if e['par']:
                        c.setFillColor(black)
                        draw_glyph(c, 0xE26A, xl - 3.2, e['y'][pi], GSC); draw_acc(c, kind, xl, e['y'][pi]); draw_glyph(c, 0xE26B, xl + acc_width(kind) + .3, e['y'][pi], GSC)
                    else: draw_acc(c, kind, xl, e['y'][pi])
            # tagli addizionali
            for pi, p in enumerate(e['p']):
                for r in st.ledgers(p):
                    key = (L, round(e['hx'][pi]), r)
                    if key in ledger_done: continue
                    ledger_done.add(key)
                    c.setStrokeColor(black); c.setLineWidth(LEDGER_W)
                    c.line(e['hx'][pi] - LEDGER_X, st.ly(r), e['hx'][pi] + LEDGER_X, st.ly(r))
            filled = e['base'] <= 1
            for pi in range(len(e['p'])):
                if e['base'] >= 4:
                    c.setFillColor(black); draw_glyph(c, NOTEHEAD_WHOLE, e['hx'][pi] - 0.7 * S * 1.0 - .1, e['y'][pi], GSC)
                else:
                    head(c, e['hx'][pi], e['y'][pi], filled=filled)
            _dots(c, e, st)
            # gambo
            if e['base'] < 4:
                d = e['dir']; ys = e['y']
                xs_ = e['x'] + d * STEM_DX
                a, b = (min(ys), max(ys))
                if d > 0:
                    y0 = a + .8; ytip = b + STEMLEN
                    ytip = max(ytip, mid_of(st) )
                else:
                    y0 = b - .8; ytip = a - STEMLEN
                    ytip = min(ytip, mid_of(st))
                e['sx'], e['sy0'], e['sy1'] = xs_, y0, ytip
    # travi e gambi
    for vn, evs in lay.voices.items():
        L = vn[0]; st = stf[L]
        done = set()
        for e in evs:
            if e['rest'] or e['base'] >= 4: continue
            if id(e) in beam and id(beam[id(e)][0]) not in done:
                g = beam[id(e)]; done.add(id(g[0]))
                d = g[0]['dir']
                for ee in g: ee['dir'] = d
                # ricalcola gambi con direzione di gruppo
                for ee in g:
                    ys = ee['y']; a, b = min(ys), max(ys)
                    ee['sx'] = ee['x'] + d * STEM_DX
                    ee['sy0'] = (a + .8) if d > 0 else (b - .8)
                    ee['sy1'] = (b + STEMLEN) if d > 0 else (a - STEMLEN)
                tip0, tipn = g[0]['sy1'], g[-1]['sy1']
                slope = max(-1.2 * S, min(1.2 * S, tipn - tip0)) / max(1, g[-1]['sx'] - g[0]['sx'])
                # la trave deve stare ad almeno STEMLEN da ogni nota
                base = max((ee['sy1'] - slope * (ee['sx'] - g[0]['sx'])) for ee in g) if d > 0 else min((ee['sy1'] - slope * (ee['sx'] - g[0]['sx'])) for ee in g)
                for ee in g: ee['sy1'] = base + slope * (ee['sx'] - g[0]['sx'])
                c.setFillColor(black)
                for lev, thr in ((0, .5), (1, .25)):
                    run = []
                    for ee in g + [None]:
                        if ee is not None and ee['base'] <= thr: run.append(ee); continue
                        if len(run) >= 2 or (lev and len(run) == 1 and False):
                            _beam(c, run, d, lev)
                        elif lev and len(run) == 1:
                            r = run[0]; idx = g.index(r)
                            o = g[idx - 1] if idx > 0 else g[idx + 1]
                            sgn = 1 if g.index(o) > idx else -1
                            _beam_stub(c, r, d, lev, sgn)
                        run = [ee] if ee is not None and ee['base'] <= thr else []
            c.setStrokeColor(black); c.setLineWidth(STEM_W)
            c.line(e['sx'], e['sy0'], e['sx'], e['sy1'])
            if id(e) not in beam and e['base'] <= .5:
                fl = FLAG[e['base']][0 if e['dir'] > 0 else 1]
                c.setFillColor(black); draw_glyph(c, fl, e['sx'] - STEM_W / 2, e['sy1'], GSC)
    # legature di valore
    for vn, evs in lay.voices.items():
        for i, e in enumerate(evs[:-1]):
            if e['tie'] and not e['rest']:
                nx = evs[i + 1]
                for pi, p in enumerate(e['p']):
                    if p in nx['p']:
                        pj = nx['p'].index(p)
                        d = -e['dir']
                        draw_tie(c, e['hx'][pi], e['y'][pi], nx['hx'][pj], nx['y'][pj], direction=d)
    pos['L'] = dict(hx=[x0 + 4], y=[first.yb])
    # etichette
    _lanes(c, lay, X, stf, staves)
    # marks
    _marks(c, lay, sp, X, stf, staves, pos)
    ybot = last.yb
    return x1, ybot, lay


def mid_of(st): return st.ly(4)


def _dots(c, e, st, rest=False):
    if not e['dots']: return
    c.setFillColor(black)
    if rest:
        xs, ys = [e['x'] + 6], [st.ly(5 if e['base'] in (2, 1, .5) else 5)]
    else:
        xs = [h + HW / 2 + 3 for h in e['hx']]
        ys = [y + (H if round((y - st.yb) / H) % 2 == 0 else 0) for y in e['y']]
    for x, y in zip(xs, ys):
        for k in range(e['dots']):
            draw_glyph(c, DOT, x + k * 3.5, y, GSC)


def _beam(c, run, d, lev):
    p = c.beginPath()
    off = lev * (BEAM_W + .25 * S) * (-d)
    x0, x1 = run[0]['sx'] - STEM_W / 2, run[-1]['sx'] + STEM_W / 2
    y0 = run[0]['sy1'] + off; y1 = run[-1]['sy1'] + off
    # tutte le travi sono parallele alla prima: usa gli estremi dei gambi
    p.moveTo(x0, y0); p.lineTo(x1, y1)
    p.lineTo(x1, y1 - d * BEAM_W); p.lineTo(x0, y0 - d * BEAM_W); p.close()
    c.drawPath(p, stroke=0, fill=1)


def _beam_stub(c, e, d, lev, sgn):
    p = c.beginPath()
    off = lev * (BEAM_W + .25 * S) * (-d)
    x0 = e['sx'] - STEM_W / 2; x1 = x0 + sgn * 1.3 * S
    y = e['sy1'] + off
    p.moveTo(x0, y); p.lineTo(x1, y); p.lineTo(x1, y - d * BEAM_W); p.lineTo(x0, y - d * BEAM_W); p.close()
    c.drawPath(p, stroke=0, fill=1)


def _barline(c, xb, kind, first, last, final_x=None, conn=True, stf=None, staves=None):
    c.setStrokeColor(black); c.setFillColor(black)
    segs = [(stf[L].yb, stf[L].yb + 4 * S) for L in staves]
    if conn: segs = [(last.yb, first.yb + 4 * S)]
    for ya, yb in segs:
        if kind == '|.':
            x = final_x if final_x else xb
            c.setLineWidth(THIN_W); c.line(x - BAR_SEP - THICK_W, ya, x - BAR_SEP - THICK_W, yb)
            c.setLineWidth(THICK_W); c.line(x - THICK_W / 2, ya, x - THICK_W / 2, yb)
        elif kind == '||':
            x = final_x if final_x else xb
            c.setLineWidth(THIN_W)
            c.line(x, ya, x, yb); c.line(x - 3.2, ya, x - 3.2, yb)
        else:
            x = final_x if final_x else xb
            c.setLineWidth(THIN_W); c.line(x, ya, x, yb)


def _lanes(c, lay, X, stf, staves):
    below_used = 0
    above_used = 0
    first = stf[staves[0]]; last = stf[staves[-1]]
    ys = [y for vn, evs in lay.voices.items() if vn[0] == staves[-1] for e in evs if not e['rest'] for y in e['y']]
    lowest = min(ys + [last.yb])
    ys = [e['sy1'] if 'sy1' in e else max(e['y']) for vn, evs in lay.voices.items() if vn[0] == staves[0] for e in evs if not e['rest']]
    highest = max(ys + [first.yb + 4 * S])
    for ln, lab in lay.lanes:
        kind, pos = ln['kind'], ln.get('pos', 'below')
        dy = ln.get('dy', 0)
        maxlines = max([tk.count('/') + 1 for _, tk in lab] + [1]) if kind == 'fig' else 1
        if pos == 'gap':
            ybase = first.yb - 12 - dy
        elif pos == 'above':
            ybase = highest + 6 + dy + above_used
            above_used += 12
        else:
            ybase = min(last.yb - 15, lowest - 13) - below_used - dy
            below_used += 13 + (maxlines - 1) * 8.6 if kind == 'fig' else 13
        for t, tk in lab:
            x = X[t]
            if kind == 'fig':
                for k, l in enumerate(tk.split('/')):
                    y = ybase - k * 8.6
                    pre = l[0] if l[:1] in '#bn' and len(l) > 1 else ''
                    s = l[len(pre):]
                    w = stringWidth(s, 'DVB', 8.6)
                    c.setFillColor(black); c.setFont('DVB', 8.6)
                    c.drawCentredString(x + (3 if pre else 0), y, s)
                    if pre:
                        c.setFont('DV', 7.5); c.drawRightString(x - w / 2 + 3 - .5, y + .5, ACCV[pre])
            elif kind == 'rn':
                num, _, sup = tk.partition('^')
                c.setFillColor(black); c.setFont('DVB', 10.2)
                nw = stringWidth(num, 'DVB', 10.2)
                c.drawString(x - nw / 2, ybase, num)
                lines = sup.split('/') if sup else []
                offs = {1: [4.5], 2: [6, -1.2], 3: [8.2, 1.8, -4.6]}.get(len(lines), [])
                c.setFont('DVB', 6.8)
                for l, o in zip(lines, offs): c.drawString(x + nw / 2 + 1, ybase + o, l)
            else:
                c.setFillColor(black); c.setFont('GAR', ln.get('size', 9))
                if tk.startswith('<'): c.drawString(x, ybase, tk[1:])
                elif tk.startswith('>'): c.drawRightString(x, ybase, tk[1:])
                else: c.drawCentredString(x, ybase, tk)


def _ref(pos, r):
    if '|' in r: r = r.split('|')[0]
    if r == 'L': return pos['L'], 0
    m = re.match(r'^([TANB]\d):(\d+)(?:\.(\d+))?$', r)
    e = pos[(m.group(1), int(m.group(2)))]
    pi = int(m.group(3) or 0)
    return e, pi


def _pt(pos, r, side=0):
    if '|' in r:
        a, b = r.split('|'); (xa, ya), (xb, yb) = _pt(pos, a), _pt(pos, b); return (xa + xb) / 2, (ya + yb) / 2
    if r == 'L': return pos['L']['hx'][0], pos['L']['y'][0]
    e, pi = _ref(pos, r)
    return e['hx'][pi] + side * (HW / 2 + 2), e['y'][pi]


def _marks(c, lay, sp, X, stf, staves, pos):
    first = stf[staves[0]]; last = stf[staves[-1]]
    for m in sp.get('marks', []):
        k = m[0]
        if k in ('dash', 'line', 'arrow'):
            (xa, ya), (xb, yb) = _pt(pos, m[1]), _pt(pos, m[2])
            col = m[3] if len(m) > 3 else black
            ang = math.atan2(yb - ya, xb - xa)
            xa2, ya2 = xa + (HW / 2 + 2) * math.cos(ang), ya + (HW / 2 + 2) * math.sin(ang)
            xb2, yb2 = xb - (HW / 2 + 2) * math.cos(ang), yb - (HW / 2 + 2) * math.sin(ang)
            if k == 'arrow': arrow(c, xa2, ya2, xb2, yb2, col)
            else:
                c.setStrokeColor(col); c.setLineWidth(.8)
                if k == 'dash': c.setDash(2.2, 1.8)
                c.line(xa2, ya2, xb2, yb2); c.setDash()
        elif k == 'bline':
            (xa, _), (xb, _) = _pt(pos, m[1]), _pt(pos, m[2])
            ya, yb, tk = first.yb + m[3], first.yb + m[4], m[5]
            c.setStrokeColor(black); c.setLineWidth(.7)
            c.line(xa, ya, xb, yb); c.line(xa, ya, xa, ya - tk); c.line(xb, yb, xb, yb - tk)
        elif k == 'hl':   # ('hl', ref, x0, x1, 'gap'|'at'|'above'|'below', dy[, dashed])
            x, y = _pt(pos, m[1])
            yy = {'gap': first.yb - 12, 'at': y, 'above': first.yb + 4 * S + 8, 'below': last.yb - 15}[m[4]] + (m[5] if len(m) > 5 else 0)
            c.setStrokeColor(black); c.setLineWidth(.7)
            if len(m) < 7 or m[6]: c.setDash(2.2, 1.8)
            c.line(x + m[2], yy, x + m[3], yy); c.setDash()
        elif k == 'dl':   # ('dl', ref, x0, x1, dy0, dy1)
            x, y = _pt(pos, m[1])
            c.setStrokeColor(black); c.setLineWidth(.7); c.setDash(2.2, 1.8)
            c.line(x + m[2], y + m[4], x + m[3], y + m[5]); c.setDash()
        elif k == 'dto':   # ('dto', refNota, refTesto, dyNota, dyTesto): tratteggio dalla nota al testo sopra
            xa, ya = _pt(pos, m[1]); xb, _ = _pt(pos, m[2]); xb += m[5] if len(m) > 5 else 0
            c.setStrokeColor(black); c.setLineWidth(.7); c.setDash(2.2, 1.8)
            c.line(xa, ya + m[3], xb, first.yb + 4 * S + 8 + m[4]); c.setDash()
        elif k == 'vdash':
            (xa, ya), (xb, yb) = _pt(pos, m[1]), _pt(pos, m[2])
            e, _ = _ref(pos, m[1]); ya = min(e['y']) - 7
            c.setStrokeColor(black); c.setLineWidth(.8); c.setDash(2.2, 1.8); c.line(xa, ya, xa, yb + 7); c.setDash()
        elif k == 'vbr':   # ('vbr', refAlto, refBasso[, opts]): parentesi verticale (opts: color, side='l'|'r', dash)
            o = m[-1] if isinstance(m[-1], dict) else {}
            ea, pa = _ref(pos, m[1]); eb, pb = _ref(pos, m[2])
            r = o.get('side') == 'r'
            x = (max(ea['hx'][pa], eb['hx'][pb]) + HW + 9) if r else (min(ea['hx'][pa], eb['hx'][pb]) - HW - 9)
            ya, yb = ea['y'][pa] + 3, eb['y'][pb] - 3; t = -5 if r else 5
            c.setStrokeColor(o.get('color', HexColor('#a0522d'))); c.setLineWidth(1)
            if o.get('dash'): c.setDash(2.2, 1.8)
            c.line(x, ya, x, yb); c.line(x, ya, x + t, ya); c.line(x, yb, x + t, yb); c.setDash()
        elif k == 'slur':
            (xa, ya), (xb, yb) = _pt(pos, m[1]), _pt(pos, m[2])
            d = m[3] if len(m) > 3 else 1
            draw_tie(c, xa, ya, xb, yb, direction=d)
        elif k == 'box':
            o = m[-1] if isinstance(m[-1], dict) else {}
            ea, _ = _ref(pos, m[1]); eb, _ = _ref(pos, m[2])
            x0 = min(ea['hx']) - HW / 2 - o.get('px', 6); x1 = max(eb['hx']) + HW / 2 + o.get('px', 6)
            y0 = first.yb + 4 * S + o.get('top', 12); y1 = last.yb - o.get('bot', 10)
            c.setStrokeColor(black); c.setLineWidth(.7)
            if not o.get('solid'): c.setDash(2.2, 1.8)
            c.rect(x0, y1, x1 - x0, y0 - y1, stroke=1, fill=0); c.setDash()
        elif k == 'brk':
            o = m[-1] if isinstance(m[-1], dict) else {}
            (xa, _), (xb, _) = _pt(pos, m[1]), _pt(pos, m[2])
            above = m[3] == 'above'
            y = ((stf[o.get('staff', staves[0])].yb + 4 * S + 12) if above else last.yb - 22) + o.get('dy', 0)
            ya = y + o.get('sl', 0); s = 1 if above else -1
            c.setStrokeColor(black); c.setLineWidth(.7)
            if not o.get('solid'): c.setDash(2.2, 1.8)
            c.line(xa - 4, y, xb + 4, ya)
            if not o.get('nt'): c.line(xa - 4, y, xa - 4, y - s * 4); c.line(xb + 4, ya, xb + 4, ya - s * 4)
            c.setDash()
            if o.get('mid'):
                xm = _pt(pos, o['mid'])[0]; c.line(xm, y + (ya - y) * (xm - xa) / max(1, xb - xa), xm, y + (ya - y) * (xm - xa) / max(1, xb - xa) - s * 4)
            if len(m) > 4 and isinstance(m[4], str) and m[4]:
                c.setFillColor(black); c.setFont('GAR', o.get('size', 9)); c.drawCentredString((xa + xb) / 2, y + (2.5 if above else -11), m[4])
        elif k == 'text':
            ref, where, txt = m[1], m[2], m[3]
            dy = m[4] if len(m) > 4 else 0; size = m[5] if len(m) > 5 else 9; al = m[6] if len(m) > 6 else 'c'
            x, y = _pt(pos, ref); x += m[8] if len(m) > 8 else 0
            if where == 'above': y = first.yb + 4 * S + 8 + dy
            elif where == 'below': y = last.yb - 15 - dy
            elif where == 'gap': y = first.yb - 12 - dy
            else: y = y + dy
            c.setFillColor(black); c.setFont(m[7] if len(m) > 7 else 'GAR', size)
            (c.drawCentredString if al == 'c' else c.drawString if al == 'l' else c.drawRightString)(x, y, txt)
        elif k == 'circle':
            e, pi = _ref(pos, m[1])
            c.setStrokeColor(m[4] if len(m) > 4 else black); c.setLineWidth(2.2 if len(m) > 4 else .7)
            rx, ry = (m[2], m[3]) if len(m) > 3 else (HW, H * 1.2 + 2)
            c.ellipse(e['hx'][pi] - rx, e['y'][pi] - ry, e['hx'][pi] + rx, e['y'][pi] + ry, stroke=1, fill=0)
        elif k == 'fermata':
            e, pi = _ref(pos, m[1])
            c.setFillColor(black); draw_glyph(c, FERMATA_ABOVE, e['x'], max(e['y']) + STEMLEN + 4 if len(m) < 3 else m[2], GSC)
        elif k == 'hdash':
            (xa, _), (xb, _) = _pt(pos, m[1]), _pt(pos, m[2])
            y = last.yb - 22 - (m[4] if len(m) > 4 and not isinstance(m[4], dict) else 0)
            c.setStrokeColor(black); c.setLineWidth(.7)
            if not (isinstance(m[-1], dict) and m[-1].get('solid')): c.setDash(2.2, 1.8)
            c.line(xa, y, xb, y); c.setDash()
        else:
            raise ValueError('mark ignoto: ' + k)


LIM = 560    # pt: larghezza max a scala 1 (box 455 pt / scala 0.8)


def render_score(spec, out_path, margin=5):
    """spec = spartito o lista di spartiti sovrapposti. Scrive il PDF ritagliato."""
    rows = spec if isinstance(spec, list) else [spec]
    tmp = tempfile.mkdtemp()
    raw = os.path.join(tmp, 'r.pdf')
    W, Hh = 1400, 160 + 230 * len(rows)
    c = canvas.Canvas(raw, pagesize=(W, Hh))
    y = Hh - 70
    for sp in rows:
        # larghezza utile del box: ridurre la spaziatura orizzontale finche' lo spartito entra (min 0.5)
        sp = dict(sp)
        for _ in range(4):
            dummy = canvas.Canvas(os.path.join(tmp, 'd.pdf'), pagesize=(W, Hh))
            xw = draw_score(dummy, sp, 15, y)[0]
            if xw <= LIM or sp.get('wscale', 1) <= .5: break
            sp['wscale'] = max(.5, sp.get('wscale', 1) * max(.5, (LIM - 120) / (xw - 120)))
        x1, yb, lay = draw_score(c, sp, 15, y)
        y = yb - 110 - sp.get('after', 0)
    c.showPage(); c.save()
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    subprocess.run(['pdfcrop', '--margins', f'{margin}', raw, out_path], check=True, capture_output=True)
    shutil.rmtree(tmp)
    return out_path
