"""FX quality gate (docs/plans/2026-11-16-fx-qa.md). Owner 2026-11-16: "한번에 완성될수 있게끔 검수프로그램이 필요할수도 있겠네".

Checks a skill FX sheet against everything the owner has already turned down, before a human sees it. Read-only: it reads PNGs and
data, renders nothing. Thresholds, tags, size bands and exemptions: data/fx_qa.txt (one place; each check cites its ruling).

    python tools/fx_qa/check.py <sheet.png | folder> [...] [--tag swing,light] [--boss Turtle] [--json OUT] [--crops DIR] [-q]
    python tools/fx_qa/check.py --all [BASE] [--shrink | --write-baseline]   # verify step: EVERY gated sheet, each under its own
                                                   # stem, against data/fx_qa_baseline.txt (known FAILs; it only shrinks)
    python tools/fx_qa/check.py --changed [BASE]   # the fx sheets this branch changed since BASE (default origin/main); a new
                                                   # sheet must pass, a changed one may not add a FAIL (pregate, older lanes)
    python tools/fx_qa/check.py --selftest
    python tools/fx_qa/check.py compare SHEET [...] [--base REV] [--board DIR]   # the impact gate (tools/fx_qa/compare.py)
    overrides for a sheet with no rows anywhere: --frames N --size WxH [--density D] [--holds "33 33 ..."] [--impact I] [--loop]

Where a sheet's rows come from (first found): the folder's rows*.txt (manifest rows `name n w h [d]`, holds rows with or without
`#hold`, `motion`/`emit`/`tag` rows with or without `#`), NAME.json beside it (pixelfx export: frames, frameSize, holds, strip),
the parent folder's rows*.txt, then the repo (assets/sprites/manifest.txt, data/fx_holds.txt; data/fx_motion.txt only for sheets
in assets/sprites, since an out folder ships its own motion rows). Exit 1 when any sheet has a FAIL.
"""
import fnmatch
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
SPR = ROOT / 'assets' / 'sprites'
DATA = ROOT / 'data' / 'fx_qa.txt'
MAX_TEX = 4096
SCREEN = 4                                   # screen px per art px (CLAUDE.md pixel rule 1)
CHECKS = ['fps', 'jump', 'popoff', 'clip', 'sticker', 'size', 'bloom', 'rim', 'shards', 'pixel', 'residue', 'readability',
          'material', 'continuity', 'flame', 'diedown', 'landing', 'tele', 'thick', 'repeat', 'occlude', 'tail',
          'strike', 'bolthue', 'floorflash', 'tailshape']       # skill v4 / v4.2 (archetype lightning / mist / dust)
TWIN_CHECKS = {'clip', 'bloom'}              # what a _hi / _fine twin is judged on (the rest is judged on its base)


# ---------------------------------------------------------------- data

def load_cfg(path=DATA):
    cfg = dict(checks={}, tags=[], exempt=[], bands={}, classes=[], gate=[], duck=(16, 17), arch=[], life=[])
    for ln in path.read_text(encoding='utf-8').splitlines():
        body, _, cite = ln.partition('#')
        p = body.split()
        if not p:
            continue
        k = p[0]
        if k == 'check':
            kv = dict(x.split('=', 1) for x in p[3:])
            rules = re.findall(r'FX-\d\d', cite.split(':')[0])         # the rule the check enforces (docs/standards/fx.md 4, 5.3)
            cfg['checks'][p[1]] = dict(level=p[2], cite=cite.strip(), rule=','.join(rules), **kv)
        elif k == 'tag':
            cfg['tags'].append((p[1], p[2].split(',')))
        elif k == 'exempt':
            cfg['exempt'].append((p[1], p[2], cite.strip()))
        elif k == 'arch':                        # `arch GLOB ARCH`: what the sheet is, for the archetype checks (skill v4)
            cfg['arch'].append((p[1], p[2], cite.strip()))
        elif k == 'life':                        # `life GLOB sustained|oneshot`: its temporal character (skill v4.2, check.life_of)
            if p[2] not in ('sustained', 'oneshot'):
                raise SystemExit(f'{path.name}: life {p[1]} {p[2]}: sustained or oneshot')
            cfg['life'].append((p[1], p[2], cite.strip()))
        elif k == 'band':
            cfg['bands'][p[1]] = {a: float(b) for a, b in (x.split('=') for x in p[2:])}
        elif k == 'class':
            cfg['classes'] = p[1:]
        elif k == 'gate':
            cfg['gate'] = p[1:]
        elif k == 'duck':
            cfg['duck'] = (int(p[1]), int(p[2]))
        elif k == 'composite':                   # `composite floor=R,G,B min=N`: a light layer added onto the floor (lit_sheet)
            cfg['composite'] = dict(x.split('=', 1) for x in p[1:])
        elif k.startswith('impact'):             # the impact gate's rows (tools/fx_qa/compare.py load_icfg)
            continue
        else:
            raise SystemExit(f'{path.name}: unknown row {k!r}: {ln}')
    missing = [c for c in CHECKS if c not in cfg['checks']]
    if missing:
        raise SystemExit(f'{path.name}: no check row for {missing}')
    untagged = [c for c, v in cfg['checks'].items() if not v['rule']]
    if untagged:
        raise SystemExit(f'{path.name}: check rows without a rule id (# FX-NN: ..., docs/standards/fx.md 5.3): {untagged}')
    return cfg


def num(c, k, d=None):
    v = c.get(k, d)
    return float(v) if v is not None else None


_INT = re.compile(r'^\d+$')


def parse_rows(text):
    """rows*.txt / data files -> {name: dict(man=(n,w,h,d), holds=(n,impact,loop,[ms]), motion={k: v}, emit=[kind], tags=[..])}."""
    out = {}
    get = lambda n: out.setdefault(n, {})  # noqa: E731
    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            continue
        for pre in ('#hold ', '#motion ', '#emit ', '#tag ', '#vary ', '#boss '):
            if s.startswith(pre):
                s = s[1:]
                break
        if s.startswith('#'):
            continue
        s = re.split(r'\s#', s)[0]
        p = s.split()
        if len(p) < 2:
            continue
        if p[0] == 'hold':
            p = p[1:]
        if p[0] == 'motion' and len(p) > 1:
            kv = dict(x.split('=', 1) for x in p[2:] if '=' in x)
            get(p[1]).setdefault('motion', {}).update(kv)
        elif p[0] == 'emit' and len(p) > 2:
            get(p[1]).setdefault('emit', []).append(p[2])
        elif p[0] == 'tag' and len(p) > 2:
            get(p[1])['tags'] = p[2].split(',')
        elif p[0] == 'boss' and len(p) > 2:      # `#boss SHEET KIND`: a boss kit sheet (tools/fx_d/boss/build.py rows)
            get(p[1])['boss'] = p[2]
        elif p[0] in ('vary', 'part', 'fine', 'cover', 'accent', 'accentpeak'):
            continue
        elif len(p) in (4, 5) and all(_INT.match(x) for x in p[1:]):
            get(p[0])['man'] = (int(p[1]), int(p[2]), int(p[3]), int(p[4]) if len(p) == 5 else 1)
        elif len(p) >= 3 and _INT.match(p[1]):
            h = parse_holds(p)
            if h:
                get(p[0])['holds'] = h
    return out


def parse_holds(p):
    """A data/fx_holds.txt row (its three forms) -> (n, impact, loop, [ms]) or None."""
    n = int(p[1])
    rest = p[2:]
    impact, loop = 0, False
    if rest[0] == 'impact':
        impact = int(rest[1])
        rest = rest[2:]
        if rest and rest[0] == 'loop':
            loop, rest = True, rest[1:]
    elif rest[0] == 'loop':
        loop, rest = True, rest[1:]
    elif _INT.match(rest[0]) and len(rest) > 1 and rest[1] in ('once', 'loop'):
        impact, loop, rest = int(rest[0]), rest[1] == 'loop', rest[2:]
    ms = [int(v) for v in ' '.join(rest).replace(',', ' ').split() if _INT.match(v)]
    return (n, impact, loop, ms) if ms else None


def repo_rows():
    rows = {}
    for f in (SPR / 'manifest.txt', ROOT / 'data' / 'fx_holds.txt'):
        if f.exists():
            for k, v in parse_rows(f.read_text(encoding='utf-8')).items():
                rows.setdefault(k, {}).update(v)
    return rows


def repo_motion():
    f = ROOT / 'data' / 'fx_motion.txt'
    return parse_rows(f.read_text(encoding='utf-8')) if f.exists() else {}


_CODE_HOLDS = None


def code_holds():
    """{sheet: (impact frame, [ms])}: the holds of a boss sheet defined in the code tables (core/BossFx*.cs BossFxDefs and its partials), which the
    game plays when data/fx_holds.txt has no row for it (core/BossFx.cs BossFxOf, D3). Lane fx-core K0 (audit 2026-11-22 3.2): the
    fps check never saw these and reported `no holds row`; 재의 왕's legacy sheets (100-260 ms) and gk_hm12_tailsweep (60 ms) passed
    unjudged. Parsed from the table rows: `["name"] = C|B|L|R(..., holds)` or `new(new Vector2(..), glow, holds)`, holds one of
    Each(n, ms), At24(n), new[] { .. } or a named int[] of those files."""
    global _CODE_HOLDS
    if _CODE_HOLDS is None:
        _CODE_HOLDS = parse_code_holds(''.join(f.read_text(encoding='utf-8', errors='replace') for f in sorted((ROOT / 'core').glob('BossFx*.cs'))))
    return _CODE_HOLDS


def parse_code_holds(src):
    """the table rows of a BossFx*.cs source text -> {sheet: (impact frame, [ms])} (tools/fx_qa/test_code_holds.py keeps it honest)"""
    named = {m.group(1): [int(x) for x in m.group(2).replace(',', ' ').split()]
             for m in re.finditer(r'(\w+)\s*=\s*\{\s*([\d,\s]+)\}', src)}

    def holds(expr):
        m = re.search(r'Each\((\d+),\s*(\d+)\)', expr)
        if m:
            return [int(m.group(2))] * int(m.group(1))
        m = re.search(r'At24\((\d+)\)', expr)
        if m:
            return [41 if i % 3 == 2 else 42 for i in range(int(m.group(1)))]
        m = re.search(r'new\s*(?:int)?\[\]\s*\{([\d,\s]+)\}', expr)
        if m:
            return [int(x) for x in m.group(1).replace(',', ' ').split()]
        for k, v in named.items():
            if re.search(r'\b' + k + r'\b', expr):
                return v
        return None
    out = {}
    for m in re.finditer(r'\["(\w+)"\]\s*=\s*(?:(?:C|B|L|R)\(|new\s*\(\s*new\s+Vector2)(.*)', src):
        h = holds(m.group(2))
        if h:
            im = re.search(r'impact:\s*(\d+)', m.group(2))   # the row's impact frame, as a data row's `impact K`
            out[m.group(1)] = (int(im.group(1)) if im else 0, h)
    return out


def code_holds_of(name, n):
    """the code table's holds for a repo sheet of N frames (a sized copy _xNN with no def of its own takes its base's), or None"""
    ch = code_holds()
    h = ch.get(name)
    if h is None:
        m = re.match(r'^(.*)_x\d+$', name)
        h = ch.get(m.group(1)) if m else None
    return (n, h[0], False, list(h[1])) if h and len(h[1]) == n else None


def spec_tags():
    """DS's spec rows (tools/fx_d/specs/*.txt `NAME template ... tags=a,b`), once they ship."""
    out = {}
    for f in sorted((ROOT / 'tools' / 'fx_d' / 'specs').glob('*.txt')):
        for ln in f.read_text(encoding='utf-8').splitlines():
            m = re.match(r'^(\S+)\s+\S+.*\btags=(\S+)', ln)
            if m and not ln.startswith('#'):
                out[m.group(1)] = m.group(2).split(',')
    return out


_BOSS_SPECS = None


def boss_specs():
    """{sheet: dict(tags, boss)} of the boss kits' spec rows (tools/fx_d/boss/specs/*.txt, read by tools/fx_d/boss/build.py's own
    load_spec; tags as its rows.txt `#tag` lines: boss + tags= + turns + review), so verify judges an installed boss sheet with the
    tags and the boss (its ramps' own rims) it was built with: `exempt tag:kit` and the other tag rows resolve on assets/sprites too
    (FX integ W4: the gate judged only fx_*/kit_*, and a boss sheet had no tags outside its build folder)"""
    global _BOSS_SPECS
    if _BOSS_SPECS is None:
        import importlib.util
        _BOSS_SPECS = {}
        bp = ROOT / 'tools' / 'fx_d' / 'boss' / 'build.py'
        if bp.exists():
            spec = importlib.util.spec_from_file_location('fx_d_boss_build', bp)
            bb = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(bb)
            for f in sorted((ROOT / 'tools' / 'fx_d' / 'boss' / 'specs').glob('*.txt')):
                try:
                    boss, _, rows = bb.load_spec(f)
                except SystemExit:
                    continue
                for n, r in rows.items():
                    tags = ['boss'] + list(r['tags']) + (['turns'] if r['turns'] else []) + ([] if r['install'] else ['review'])
                    _BOSS_SPECS[n] = dict(tags=tags, boss=boss)
    return _BOSS_SPECS


def folder_rows(folder):
    rows = {}
    for f in sorted(folder.glob('rows*.txt')):
        for k, v in parse_rows(f.read_text(encoding='utf-8', errors='replace')).items():
            rows.setdefault(k, {}).update(v)
    return rows


# ---------------------------------------------------------------- sheets

def base_name(name):
    return re.sub(r'_(hi|fine)$', '', name)


def is_twin(name):
    return base_name(name) != name


# ---- the light layer (skill v4.3, 2026-11-18; owner "판정 기준을 바꿔야지 이번만 예외가 아니라"): a sheet's light may live in an additive
# companion `<sheet>_glow` (`<sheet>_glow_hi` for a _hi twin; src/BossFx.cs glow pass, One+One premultiplied, laid with its sheet by
# core/BossFx.cs and core/AzureBolt.cs: same frames, same canvas, same pivot). The measures that judge light, contrast, impact and the
# lit floor read the composite the player sees (LIT_CHECKS here, compare.py measure); the art measures read the opaque sheet.
LIT_CHECKS = {'strike', 'floorflash', 'tele', 'occlude', 'readability'}   # bolthue stays on the art: L3 "the hue lives in the glow"
LAYER_CHECKS = {'clip'}                      # what a light layer is judged on by itself (a cut light shows a straight edge)


def glow_name(name):
    """X -> X_glow, X_hi -> X_glow_hi: the light layer drawn over a sheet"""
    b = base_name(name)
    return b + '_glow' + name[len(b):]


def layer_base(name):
    """X_glow -> X, X_glow_hi -> X_hi: the sheet a light layer is drawn over; None for any other name"""
    b = base_name(name)
    return b[:-5] + name[len(b):] if b.endswith('_glow') and len(b) > 5 else None


_COMP = None


def composite_cfg():
    """data/fx_qa.txt `composite floor=R,G,B min=N`: the floor a light px is added onto, and the least channel a light px adds to
    count as drawn"""
    global _COMP
    if _COMP is None:
        _COMP = load_cfg().get('composite') or {}
    floor = tuple(int(v) for v in str(_COMP.get('floor', '58,66,52')).split(','))
    return np.array(floor, np.float32), float(_COMP.get('min', 8))


def attach_glow(sh, gsh):
    """lay the light layer GSH over SH when it is its twin (same frames, canvas and density); else note why not"""
    if gsh is None:
        return sh
    if (gsh.n, gsh.fw, gsh.fh, gsh.d) != (sh.n, sh.fw, sh.fh, sh.d):
        sh.glow_note = (f'{gsh.name}: {gsh.n}f {gsh.fw}x{gsh.fh} d{gsh.d} is not a twin of {sh.n}f {sh.fw}x{sh.fh} d{sh.d}: '
                        'judged without it')
        return sh
    sh.glow, sh._lit = gsh, None
    return sh


def lit_sheet(sh):
    """the composite the player sees: the opaque sheet with its light layer added (One+One, premultiplied, per frame). An opaque px
    takes its own colour plus the light; a px only the light reaches is the light added onto the `composite` floor, drawn when it
    adds >= min on a channel. The sheet itself when it has no light layer. The copy carries glow_add (the light, float RGB) and
    glow_only (the px only the light reaches) per frame for compare.py's contrast to the floors."""
    g = getattr(sh, 'glow', None)
    if g is None:
        return sh
    if getattr(sh, '_lit', None) is None:
        import copy
        floor, vis = composite_cfg()
        L = copy.copy(sh)
        L.glow, L.frames, L.glow_add, L.glow_only = None, [], [], []
        for f, q in zip(sh.frames, g.frames):
            add = q[..., :3].astype(np.float32) * (q[..., 3:4].astype(np.float32) / 255.0)
            op = f[..., 3] > 0
            only = ~op & (add.max(-1) >= vis)
            out = np.zeros_like(f)
            out[op, :3] = np.clip(f[..., :3].astype(np.float32) + add, 0, 255)[op].astype(np.uint8)
            out[op, 3] = f[..., 3][op]
            out[only, :3] = np.clip(floor + add, 0, 255)[only].astype(np.uint8)
            out[only, 3] = 255
            L.frames.append(out)
            L.glow_add.append(add)
            L.glow_only.append(only)
        sh._lit = L
    return sh._lit


def glow_beside(path, name):
    """the light layer's png beside a sheet's: the same folder, else its own per-sheet folder next to the sheet's (a kit out dir)"""
    g = glow_name(name)
    for p in (path.parent / f'{g}.png', path.parent.parent / g / f'{g}.png'):
        if p.exists():
            return p
    return None


def glow_at_rev(name, rev, rows, tmp):
    """the light layer of NAME as it was at REV (rows: that revision's manifest/fx_holds rows) -> Sheet or None"""
    g = glow_name(name)
    if 'man' not in rows.get(g, {}):
        return None
    png = git('show', f'{rev}:assets/sprites/{g}.png')
    if not png:
        return None
    q = Path(tmp) / f'{g}.png'
    q.write_bytes(png)
    try:
        return Sheet(q, dict(rows[g]), f'{rev} rows')
    except ValueError:
        return None


class Sheet:
    def __init__(self, path, row, src):
        self.path, self.name, self.src = Path(path), Path(path).stem, src
        self.n, self.fw, self.fh, self.d = row['man']
        self.holds = row.get('holds')
        self.motion = row.get('motion', {})
        self.emit = row.get('emit', [])
        bs = boss_specs().get(base_name(self.name)) if not (row.get('tags') and row.get('boss')) else None
        self.tags = row.get('tags') or (bs['tags'] if bs else None)
        self.boss = row.get('boss') or (bs['boss'] if bs else None)   # a boss kit sheet's boss (data/boss_fx_looks.txt kind): its ramps' outline steps are its own rims
        self.light = row.get('light', 0)
        a = np.asarray(Image.open(self.path).convert('RGBA'))
        cols = row.get('cols') or (a.shape[1] // self.fw if a.shape[1] // self.fw >= self.n else max(1, min(self.n, MAX_TEX // self.fw)))
        self.cols = cols
        need_rows = -(-self.n // cols)
        if a.shape[1] < cols * self.fw or a.shape[0] < need_rows * self.fh:
            raise ValueError(f'{self.name}: png {a.shape[1]}x{a.shape[0]} is smaller than {self.n} frames of {self.fw}x{self.fh} '
                             f'in {cols} columns')
        self.frames = [a[(i // cols) * self.fh:(i // cols + 1) * self.fh, (i % cols) * self.fw:(i % cols + 1) * self.fw]
                       for i in range(self.n)]
        if self.holds and self.holds[0] != self.n:
            self.holds_note = f'holds row has {self.holds[0]} frames, the sheet {self.n}: ignored (the game plays the even spread)'
            self.holds = None
        else:
            self.holds_note = ''
        self.glow, self._lit, self.glow_note = None, None, ''   # its light layer (attach_glow)
        self.layer_of = None                   # a light layer: the sheet it is drawn over (load_sheet)

    def key(self):
        return hashlib.sha1(self.path.read_bytes() + (self.glow.path.read_bytes() if self.glow is not None else b'') +
                            repr((self.n, self.fw, self.fh, self.d, self.holds, sorted(self.motion.items()), self.emit, self.tags,
                                  self.layer_of)).encode()).hexdigest()


def find_row(path, name, overrides=None):
    """-> (row, source) for a sheet png."""
    folder = path.parent
    row, src = {}, []
    fr = folder_rows(folder)
    if name in fr and 'man' in fr[name]:
        row.update(fr[name]); src.append(f'{folder.name}/rows*.txt')
    js = folder / f'{name}.json'
    if 'man' not in row and js.exists():
        j = json.loads(js.read_text(encoding='utf-8'))
        fw, fh = j['frameSize']
        row.update(man=(j['frames'], fw, fh, 1), cols=j.get('strip', {}).get('cols'), light=j.get('light', 0))
        if j.get('holds'):
            row['holds'] = (j['frames'], 0, bool(j.get('loop')), [int(v) for v in j['holds']])
        src.append(js.name)
    if 'man' not in row:
        pr = folder_rows(folder.parent)
        if name in pr and 'man' in pr[name]:
            row.update(pr[name]); src.append(f'{folder.parent.name}/rows*.txt')
    in_repo = folder.resolve() == SPR.resolve()
    if 'man' not in row or in_repo:
        rr = repo_rows()
        if name in rr and 'man' in rr[name]:
            for k, v in rr[name].items():
                row.setdefault(k, v)
            src.append('repo manifest/fx_holds')
    if overrides and overrides.get('motion'):
        rm = parse_rows(Path(overrides['motion']).read_text(encoding='utf-8')).get(base_name(name), {})
        row['motion'], row['emit'] = rm.get('motion', {}), rm.get('emit', [])
        src.append(f'--motion {Path(overrides["motion"]).name}')
    elif in_repo:
        rm = repo_motion().get(base_name(name), {})
        row.setdefault('motion', rm.get('motion', {}))
        row.setdefault('emit', rm.get('emit', []))
        src.append('data/fx_motion.txt')
    if overrides:
        o = overrides
        if o.get('frames'):
            w, h = (int(v) for v in o['size'].lower().split('x'))
            row['man'] = (int(o['frames']), w, h, int(o.get('density') or 1))
            src.append('--frames/--size')
        if o.get('holds'):
            ms = [int(v) for v in o['holds'].replace(',', ' ').split()]
            row['holds'] = (row['man'][0], int(o.get('impact') or 0), bool(o.get('loop')), ms)
    if 'man' not in row:
        return None, 'no manifest row found'
    if 'holds' in row and 'man' in row and 'holds' not in fr.get(name, {}) and row['holds'][0] != row['man'][0]:
        row.pop('holds')     # a repo holds row for another frame count
    if 'holds' not in row and in_repo:
        ch = code_holds_of(name, row['man'][0])
        if ch:               # no data row: the game plays the code table's holds (core/BossFx.cs BossFxOf), so they are judged
            row['holds'] = ch
            src.append('core/BossFx*.cs holds')
    return row, ', '.join(src)


def resolve_tags(sh, cfg, cli_tags, specs):
    if cli_tags:
        return cli_tags, '--tag'
    if sh.tags:
        return sh.tags, 'rows'
    b = base_name(sh.name)
    if b in specs:
        return specs[b], 'tools/fx_d/specs'
    for g, t in cfg['tags']:
        if fnmatch.fnmatchcase(b, g):
            return t, 'data/fx_qa.txt'
    return ['burst'], 'default'


# ---------------------------------------------------------------- measures

def lum(rgb):
    return (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]) / 255.0


def hsv(rgb):
    r, g, b = [rgb[..., i].astype(np.float32) / 255 for i in range(3)]
    mx, mn = np.maximum(np.maximum(r, g), b), np.minimum(np.minimum(r, g), b)
    c = mx - mn
    s = np.where(mx > 0, c / np.maximum(mx, 1e-6), 0)
    h = np.zeros_like(mx)
    m = c > 1e-6
    rc, gc, bc = (r == mx) & m, (g == mx) & m & (r != mx), (b == mx) & m & (r != mx) & (g != mx)
    h[rc] = ((g - b)[rc] / c[rc]) % 6
    h[gc] = (b - r)[gc] / c[gc] + 2
    h[bc] = (r - g)[bc] / c[bc] + 4
    return h * 60, s, mx


def edge_of(op):
    p = np.pad(op, 1)
    inner = p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
    return op & ~inner


def bbox(m):
    ys, xs = np.nonzero(m)
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1) if len(xs) else None


def timeline(sh, drawn):
    """Per drawn frame: (start ms, hold ms). No holds: 1000/30 each (only fps is judged without real holds)."""
    if sh.holds:
        ms = sh.holds[3][:drawn]
    else:
        ms = [1000 / 30] * drawn
    t, out = 0.0, []
    for m in ms:
        out.append((t, m))
        t += m
    return out, t


class Measures:
    def __init__(self, sh):
        from scipy import ndimage as nd
        self.nd = nd
        self.sh = sh
        d = sh.d
        tail = sh.motion.get('tail')
        self.drawn = min(sh.n, int(tail)) if tail and _INT.match(str(tail)) else sh.n
        self.fr = [f for f in sh.frames]
        self.op = [f[..., 3] > 0 for f in self.fr]
        self.area = np.array([o.sum() / (d * d) for o in self.op])          # art px
        self.lum = np.array([float(lum(f[..., :3][o]).mean()) if o.any() else 0 for f, o in zip(self.fr, self.op)])
        energy = self.area * self.lum
        win = energy[:self.drawn]
        self.peak = int(np.argmax(win)) if len(win) else 0
        self.peak_area = max(1e-6, float(self.area[self.peak]))
        self.tl, self.total = timeline(sh, self.drawn)


# ---------------------------------------------------------------- checks

def R(check, status, value, thr, note='', where=None):
    return dict(check=check, status=status, value=value, threshold=thr, note=note, where=where)


def ck_fps(sh, M, c, tags):
    if 'turns' in tags:
        return R('fps', 'PASS', None, 'turns', 'its frames are turns the game picks by angle, not time (tag turns)')
    if not sh.holds:
        # lane fx-core K0 (audit 2026-11-22 3.2): a sheet with no holds row (data/fx_holds.txt, or a boss code table) plays its
        # frames spread over its caller's life, so its fps is never seen (fx_dash_line: 6 frames over 0.34 s = 17.6 fps). Every
        # shipped FX has a holds row; a sheet whose frames code picks (directions, props, a tumble) gets an `exempt NAME fps` row
        # naming how the code picks them.
        return R('fps', 'FAIL', None, f'<= {c["max_hold"]} ms', 'no holds row: the game spreads the frames over the effect\'s '
                 'life, so its fps is unknown: add its data/fx_holds.txt row (or an exempt row: code picks the frames)'
                 + (f' ({sh.holds_note})' if sh.holds_note else ''))
    if 'turns' in tags:
        return R('fps', 'PASS', None, 'turns', 'its frames are turns the game picks by angle, not time (tag turns)')
    # an empty frame's hold is a pause between plays (a wisp's gap before it rises again), not a frame shown slowly
    ms = [m for m, o in zip(sh.holds[3][:M.drawn], M.op) if o.any()]
    fast = any(t in c.get('fast_tags', '').split(',') for t in tags)
    lim = num(c, 'fast_hold') if fast else num(c, 'max_hold')
    worst = max(ms)
    i = ms.index(worst)
    slow = sum(1 for m in ms if m > lim)
    return R('fps', 'FAIL' if worst > lim else 'PASS', worst, f'<= {lim:g} ms{" (fast tag)" if fast else ""}',
             f'{slow} of {len(ms)} holds over; {1000 / worst:.0f} fps at frame {i}', dict(frame=i))


def ck_jump(sh, M, c, tags):
    """A pop or jump between neighbouring drawn frames: the change of the drawn area and of the shape's extent (its box
    diagonal), each against the peak's, once the effect has reached `from` of its peak area (the snap into the peak is the
    blow itself, not a jump). Px-wise change (xor) is reported only: an expanding ring changes every px each frame however
    smooth it is."""
    frm = num(c, 'from')
    pairs = list(zip(range(M.drawn - 1), range(1, M.drawn)))
    if sh.holds and sh.holds[2]:
        pairs.append((M.drawn - 1, 0))
    boxes = [bbox(o) for o in M.op]
    diag = lambda b: 0.0 if b is None else float(np.hypot(b[2] - b[0], b[3] - b[1]))  # noqa: E731
    pd = max(1e-6, max(diag(boxes[i]) for i in range(M.drawn)))
    best = dict(area=0.0, ext=0.0, xor=0.0)
    at = dict(area=None, ext=None)
    reached = False
    for i, j in pairs:
        if M.area[i] >= frm * M.peak_area:
            reached = True
        if not reached or j == M.peak:
            continue
        da = abs(float(M.area[j] - M.area[i])) / M.peak_area
        # the extent only while the shape itself is on (both frames >= from): the last flecks of a dissolve move the box
        de = abs(diag(boxes[j]) - diag(boxes[i])) / pd if min(M.area[i], M.area[j]) >= frm * M.peak_area else 0.0
        x = float((M.op[i] ^ M.op[j]).sum() / (sh.d * sh.d)) / M.peak_area
        best['xor'] = max(best['xor'], x)
        if da > best['area']:
            best['area'], at['area'] = da, (i, j)
        if de > best['ext']:
            best['ext'], at['ext'] = de, (i, j)
    la, le = num(c, 'area'), num(c, 'ext')
    bad_a, bad_e = best['area'] > la, best['ext'] > le
    w = at['area'] if bad_a or not bad_e else at['ext']
    where = dict(frame=w[1], pair=w, bbox=bbox(M.op[w[0]] ^ M.op[w[1]])) if w else None
    return R('jump', 'FAIL' if bad_a or bad_e else 'PASS', {k: round(v, 3) for k, v in best.items()},
             f'area <= {la:g}, ext <= {le:g} of the peak a frame',
             f'area step {at["area"]}, extent step {at["ext"]}', where)


def ck_popoff(sh, M, c, tags):
    if sh.holds and sh.holds[2]:
        return R('popoff', 'SKIP', None, '', 'a loop')
    end = float(M.area[M.drawn - 1]) / M.peak_area
    drop, at = 0.0, None
    for i in range(M.peak, M.drawn - 1):
        x = float(M.area[i] - M.area[i + 1]) / M.peak_area
        if x > drop:
            drop, at = x, i
    e_lim, d_lim = num(c, 'end'), num(c, 'drop')
    bad = end > e_lim or drop > d_lim
    note = f'last drawn frame {M.drawn - 1}{" (motion tail=" + str(sh.motion.get("tail")) + ")" if M.drawn < sh.n else ""} keeps ' \
           f'{end:.0%} of the peak; biggest drop {drop:.0%}' + (f' at {at}->{at + 1}' if at is not None else '')
    where = dict(frame=M.drawn - 1, bbox=bbox(M.op[M.drawn - 1])) if end > e_lim else (
        dict(frame=at, bbox=bbox(M.op[at] & ~M.op[at + 1])) if at is not None and drop > d_lim else None)
    return R('popoff', 'FAIL' if bad else 'PASS', dict(end=round(end, 3), drop=round(drop, 3)), f'end <= {e_lim:g}, drop <= {d_lim:g}',
             note, where)


def _longest_run(v):
    best = cur = 0
    for x in v:
        cur = cur + 1 if x else 0
        best = max(best, cur)
    return best


def ck_clip(sh, M, c, tags):
    """A shape cut by its frame leaves a straight run of opaque px along the frame edge; a lone fleck that dies at the edge
    touches it with a px or two. Judged on the longest such run (art px), the px on the border counted for the note."""
    tot, worst, wf = 0, 0.0, None
    nfr = 0
    for i, o in enumerate(M.op):
        edges = (o[0], o[-1], o[:, 0], o[:, -1])
        k = int(sum(e.sum() for e in edges))
        tot += k
        nfr += k > 0
        run = max(_longest_run(e) for e in edges) / sh.d
        if run > worst:
            worst, wf = run, i
    lim = num(c, 'max_run')
    where = None
    if wf is not None:
        ring = M.op[wf].copy(); ring[1:-1, 1:-1] = False
        where = dict(frame=wf, bbox=bbox(ring))
    return R('clip', 'FAIL' if worst > lim else 'PASS', round(worst, 1), f'border run <= {lim:g} art px',
             f'longest run along the frame edge {worst:g} px (frame {wf}); {tot} border px in {nfr} frames' if tot else '', where)


def _solid(nd, m, d):
    """A region with its holes filled -> (area art px, inscribed radius art px, roundness = radius / the radius of a disc of
    that area: 1 a disc, about 0.5 or less a lens, a cross or a band)."""
    bb = bbox(m)
    sub = nd.binary_fill_holes(m[bb[1]:bb[3], bb[0]:bb[2]])
    a = float(sub.sum()) / (d * d)
    r = float(nd.distance_transform_edt(np.pad(sub, 1)).max()) / d
    return a, r, r / max(1e-6, np.sqrt(a / np.pi)), bb, sub


def ck_sticker(sh, M, c, tags):
    """Owner 11-16 on meteor v1 (the pink disc) and v2 (the cream impact plate, frames 28-30): a big, thick, round flat shape
    reads as a sticker. Measured three ways: (1) the hot core (the px at luminance >= core_lum, holes filled) is a plate when it
    is thick (radius) and round (round) or one flat colour (dom); (2) any one-colour region thick and round (flat disc);
    (3) a connected blob of ramp_px+ must hold ramp_min colours. The approved D cut flashes are lenses and crosses (roundness
    <= 0.48) of two colours, so they pass."""
    nd = M.nd
    d = sh.d
    R_, Q, D_, L_ = num(c, 'radius'), num(c, 'round'), num(c, 'dom'), num(c, 'core_lum')
    fr_r, fr_q = num(c, 'flat_radius'), num(c, 'flat_round')
    rp, rmin = num(c, 'ramp_px'), num(c, 'ramp_min')
    worst = None            # (score, frame, bbox, kind, radius, roundness, dom, area)
    flat_blob = None
    for i in range(M.drawn):
        f, o = M.fr[i], M.op[i]
        if not o.any():
            continue
        key = (f[..., 0].astype(np.int64) << 16) | (f[..., 1].astype(np.int64) << 8) | f[..., 2]
        # (1) the hot core
        L = lum(f[..., :3])
        lab, n = nd.label(o & (L >= L_))
        if n:
            sz = np.bincount(lab.ravel())[1:]
            m = lab == int(np.argmax(sz)) + 1
            a, r, q, bb, _ = _solid(nd, m, d)
            _, cn = np.unique(key[m], return_counts=True)
            dom = float(cn.max() / cn.sum())
            if r >= R_:
                sc = max(q / Q, dom / D_)
                if worst is None or sc > worst[0]:
                    worst = (sc, i, bb, 'hot core', r, q, dom, a)
        # (2) one-colour regions
        ks, cnt = np.unique(key[o], return_counts=True)
        for k in ks[cnt >= np.pi * fr_r * fr_r * d * d]:
            lab, n = nd.label((key == k) & o)
            sz = np.bincount(lab.ravel())[1:]
            for j in np.nonzero(sz >= np.pi * fr_r * fr_r * d * d)[0]:
                a, r, q, bb, _ = _solid(nd, lab == j + 1, d)
                if r >= fr_r:
                    sc = q / fr_q
                    if worst is None or sc > worst[0]:
                        worst = (sc, i, bb, 'flat colour', r, q, 1.0, a)
        # (3) big connected blobs must carry a ramp
        lab, n = nd.label(o)
        if n:
            sz = np.bincount(lab.ravel())[1:] / (d * d)
            for j in np.nonzero(sz >= rp)[0]:
                m = lab == j + 1
                ncol = len(np.unique(key[m & ~edge_of(m)]))
                if ncol < rmin and (flat_blob is None or sz[j] > flat_blob[0]):
                    flat_blob = (float(sz[j]), ncol, i, bbox(m))
    plate = worst is not None and worst[0] >= 1.0
    bad = plate or flat_blob is not None
    if worst:
        sc, fi, bb, kind, r, q, dom, a = worst
        note = f'{kind} frame {fi}: {a:.0f} art px, radius {r:.1f}, roundness {q:.2f}, one colour {dom:.0%}'
        val = dict(radius=round(r, 1), round=round(q, 2), dom=round(dom, 2), frame=fi)
        where = dict(frame=fi, bbox=bb)
    else:
        note, val, where = f'no thick flat shape (radius < {R_:g})', None, None
    if flat_blob:
        note += f'; a {flat_blob[0]:.0f} px blob with {flat_blob[1]} colours (frame {flat_blob[2]})'
        if not plate:
            where = dict(frame=flat_blob[2], bbox=flat_blob[3])
    return R('sticker', 'FAIL' if bad else 'PASS', val,
             f'hot core radius >= {R_:g}: roundness < {Q:g}, one colour < {D_:g}; flat colour radius >= {fr_r:g}: roundness < {fr_q:g}; blobs >= '
             f'{rp:g} px hold >= {rmin:g} colours', note, where)


def size_class(tags, cfg):
    for k in cfg['classes']:
        if k in tags:
            return k
    return None


def ck_size(sh, M, c, tags, cfg):
    k = size_class(tags, cfg)
    if not k or k not in cfg['bands']:
        return R('size', 'SKIP', None, '', f'no size class in tags {tags}')
    b = cfg['bands'][k]
    # the biggest extent over the attack frames (peak +- 2), in art px, against the duck's height
    lo, hi = max(0, M.peak - 2), min(M.drawn, M.peak + 3)
    ext, at = 0, M.peak
    for i in range(lo, hi):
        bb = bbox(M.op[i])
        if bb:
            e = max(bb[2] - bb[0], bb[3] - bb[1]) / sh.d
            if e > ext:
                ext, at = e, i
    duck = cfg['duck'][1]
    r = ext / duck
    bad = r < b['min'] or r > b['max']
    return R('size', 'FAIL' if bad else 'PASS', round(r, 2), f'{b["min"]:g}..{b["max"]:g} duck heights ({k})',
             f'peak extent {ext:.0f} art px (frame {at}); duck {duck} px', dict(frame=at, bbox=bbox(M.op[at])))


def ck_bloom(sh, M, c, tags):
    light = any(t in c.get('light_tags', 'light').split(',') for t in tags)
    semi_lim = num(c, 'semi_light' if light else 'semi')
    sm_lim = num(c, 'smooth_light' if light else 'smooth')
    semi = opq = smooth = pairs = 0
    worst, wf = -1, None
    for i, f in enumerate(M.fr[:M.drawn]):
        al = f[..., 3]
        o = al > 0
        if not o.any():
            continue
        s = int(((al > 0) & (al < 255)).sum())
        semi += s
        opq += int(o.sum())
        a = f[..., :3].astype(np.int16)
        for dy, dx in ((0, 1), (1, 0)):
            o2 = o[dy:, dx:] & o[:o.shape[0] - dy, :o.shape[1] - dx]
            df = np.abs(a[dy:, dx:] - a[:a.shape[0] - dy, :a.shape[1] - dx]).max(-1)
            smooth += int((o2 & (df > 0) & (df <= 10)).sum())
            pairs += int(o2.sum())
        if s > worst:
            worst, wf = s, i
    sr, gr = semi / max(1, opq), smooth / max(1, pairs)
    bad = sr > semi_lim or gr > sm_lim
    where = dict(frame=wf, bbox=bbox((M.fr[wf][..., 3] > 0) & (M.fr[wf][..., 3] < 255))) if wf is not None and worst > 0 else None
    return R('bloom', 'FAIL' if bad else 'PASS', dict(semi=round(sr, 4), smooth=round(gr, 4)),
             f'semi <= {semi_lim:g}, smooth <= {sm_lim:g}{" (light tag)" if light else ""}',
             f'translucent {sr:.1%} of opaque px, soft-gradient pairs {gr:.1%}', where)


def ck_rim(sh, M, c, tags):
    nd = M.nd
    blk, gs, lim = num(c, 'black'), num(c, 'grey_sat'), num(c, 'share')
    rim = sh.motion.get('rim')
    data_bad = ''
    if rim and rim.startswith('#') and len(rim) == 7:
        rgb = np.array([[[int(rim[1:3], 16), int(rim[3:5], 16), int(rim[5:7], 16)]]], np.uint8)
        _, s, v = hsv(rgb)
        if v.max() * 255 < blk or s.max() < gs:
            data_bad = f'motion rim={rim} is a neutral black/grey'
    foreign = edges = 0
    worst, wf, wm = 0, None, None
    own = boss_outlines().get(sh.boss, []) if sh.boss else []
    for i in range(M.drawn):
        f, o = M.fr[i], M.op[i]
        if not o.any():
            continue
        e = edge_of(o)
        h, s, v = hsv(f[..., :3])
        lab, n = nd.label(o, np.ones((3, 3), bool))
        idx = np.arange(1, n + 1)
        bs = np.zeros(n + 1, np.float32)
        bh = np.zeros(n + 1, np.float32)
        if n:
            w = s * v
            bs[1:] = nd.mean(s, lab, idx)
            sy = nd.sum(np.sin(np.deg2rad(h)) * w, lab, idx)
            sx = nd.sum(np.cos(np.deg2rad(h)) * w, lab, idx)
            bh[1:] = np.rad2deg(np.arctan2(sy, sx)) % 360
        coloured = bs[lab] > 0.30
        off_hue = np.abs((h - bh[lab] + 180) % 360 - 180) > num(c, 'hue_tol')
        # a dark edge px is the body's own darkest step when it keeps the body's hue (meteor's slate #16121f round violet-grey
        # rock); it is a foreign rim when it is neutral or of another hue round a coloured body (r3's #140c10 round blue)
        dark = ((v * 255 < blk) & coloured & (off_hue | (s < gs))) | ((v * 255 < num(c, 'black_abs')) & coloured)
        bad = e & (dark | ((s < gs) & (v < 0.80) & coloured))
        if own:   # a boss kit's own outline steps (each ledger ramp's first, dark -> light) are its rims, never foreign
            bad &= ~np.isin(f[..., 0].astype(np.int32) * 65536 + f[..., 1].astype(np.int32) * 256 + f[..., 2], own)
        k = int(bad.sum())
        foreign += k
        edges += int(e.sum())
        if k > worst:
            worst, wf, wm = k, i, bad
    share = foreign / max(1, edges)
    status = 'FAIL' if share > lim or data_bad else 'PASS'
    return R('rim', status, round(share, 4), f'<= {lim:g} of edge px; no neutral rim= row',
             (data_bad + '; ' if data_bad else '') + f'{foreign} of {edges} edge px black or grey round a coloured body',
             dict(frame=wf, bbox=bbox(wm)) if wf is not None else None)


def ck_shards(sh, M, c, tags):
    kinds = set(c.get('kinds', '').split(','))
    bad = [k for k in sh.emit if k in kinds]
    if not sh.emit and not any(k in sh.src for k in ('fx_motion', 'rows', '--motion')):
        return R('shards', 'SKIP', None, '', 'no motion rows ship with this sheet')
    return R('shards', 'FAIL' if bad else 'PASS', len(bad), '0 emit rows of ' + ','.join(sorted(kinds)),
             ('emit ' + ', '.join(bad)) if bad else '')


def ck_pixel(sh, M, c, tags):
    nd = M.nd
    notes, bad = [], False
    # density
    md = num(c, 'max_density')
    if sh.d > md and not sh.name.endswith('_hi'):
        bad = True
        notes.append(f'density {sh.d} > {md:g} (1 art px = 4 screen px)')
    # doubles (the pixel-perfect gate's own count)
    dbl = None
    try:
        sys.path.insert(0, str(ROOT / 'tools'))
        import pixel_perfect_all as ppa
        rule = ppa.rule_for(sh.name, ppa.load_rules())
        dbl = ppa.sheet_frames([f.copy() for f in sh.frames], sh.d, rule, fix=False)[1]
        # the pixel-perfect pass fixes doubles mechanically (make_sprites / pixel_perfect_all --apply) and verify's own gate holds
        # the shipped sheets to 0, so here they fail only with doubles_fail=1 (the approved D kit was judged before the pass)
        if dbl > num(c, 'doubles') and num(c, 'doubles_fail', 0):
            bad = True
        notes.append(f'doubles {dbl}' + ('' if dbl <= num(c, 'doubles') else ' (fix: python tools/pixel_perfect_all.py --apply)'))
    except Exception as ex:  # noqa: BLE001
        notes.append(f'doubles not counted ({ex.__class__.__name__})')
    # lone specks on the sheet's grid
    lone = opq = 0
    wf, worst = None, -1
    k8 = np.ones((3, 3), int)
    for i in range(M.drawn):
        o = M.op[i]
        if not o.any():
            continue
        nb = nd.convolve(o.astype(int), k8, mode='constant') - o
        l = int((o & (nb == 0)).sum())
        lone += l
        opq += int(o.sum())
        if l > worst:
            worst, wf = l, i
    sp = lone / max(1, opq)
    if sp > num(c, 'speck'):
        bad = True
    notes.append(f'lone specks {sp:.1%}')
    # chunkiness at the peak
    f, o = M.fr[M.peak], M.op[M.peak]
    key = (f[..., 0].astype(np.int64) << 24) | (f[..., 1].astype(np.int64) << 16) | (f[..., 2].astype(np.int64) << 8) | f[..., 3]
    comps = 0
    for k in np.unique(key[o]):
        comps += nd.label(key == k)[1]
    cl = float(o.sum()) / max(1, comps) * (SCREEN / sh.d) ** 2
    if cl < num(c, 'cluster_min'):
        bad = True
    notes.append(f'cluster {cl:.0f} screen px at the peak')
    return R('pixel', 'FAIL' if bad else 'PASS', dict(doubles=dbl, speck=round(sp, 4), cluster=round(cl, 1), density=sh.d),
             f'doubles <= {c["doubles"]}, speck <= {c["speck"]}, cluster >= {c["cluster_min"]}, density <= {c["max_density"]}',
             '; '.join(notes), dict(frame=wf) if sp > num(c, 'speck') and wf is not None else dict(frame=M.peak))


def _fire_out(sh, M, c, tags):
    """Owner 11-16 "메테오가 떨어지면 불이 좀 많다가 서서히 사그라들어야하지않아?": an ult's aftermath fire may burn on through the
    residue while it dies down. -> (per-frame flame area in art px, why) when the sheet carries a fire_tags tag, its diedown check
    passes and its own fire is out by the end (the last 20% of the time keeps <= fire_late of the fire's peak, the last frame
    <= fire_last); else (None, why not). A fire that never dies, or drops at once, keeps counting as residue."""
    ft = [t for t in str(c.get('fire_tags', '')).split(',') if t]
    if not ft or not set(ft) & set(tags) or getattr(M, 'cfg', None) is None:
        return None, ''
    dc = M.cfg['checks']['diedown']
    dd = ck_diedown(sh, M, dc, tags)
    if dd['status'] != 'PASS':
        return None, f'fire not exempt: diedown {dd["status"]}'
    fa = np.array([fire_mask(sh, M.fr[i], dc)[0].sum() / sh.d ** 2 for i in range(len(M.area))], float)
    imp = _impact(sh, M) + 1
    fa[:imp] = 0
    if fa.max() <= 0:
        return None, ''
    late = [i for i, (t, _) in enumerate(M.tl) if t >= M.total * 0.8]
    fl = float(fa[late].mean()) / fa.max() if late else 0
    last = float(fa[M.drawn - 1]) / fa.max()
    if fl > num(c, 'fire_late') or last > num(c, 'fire_last'):
        return None, f'fire not exempt: still burning at the end (last 20% keeps {fl:.0%} of its peak, last frame {last:.0%})'
    return fa, f'its dying fire ({fa.max():.0f} px at most) not counted'


def ck_residue(sh, M, c, tags):
    if sh.holds and sh.holds[2]:
        return R('residue', 'SKIP', None, '', 'a loop')
    tp = M.tl[M.peak][0]
    cut = tp + 0.5 * (M.total - tp)
    fa, fwhy = _fire_out(sh, M, c, tags)
    area = M.area if fa is None else np.maximum(0, M.area - fa)
    res = [i for i, (t, _) in enumerate(M.tl) if t >= cut and area[i] > 0]
    late_t = M.total * 0.8
    late = [i for i, (t, _) in enumerate(M.tl) if t >= late_t]
    if not res:
        return R('residue', 'PASS', None, '', 'no residue frames' + (f'; {fwhy}' if fwhy else ''))
    ra = float(area[res].max()) / M.peak_area
    w = area[res]
    rl = float((M.lum[res] * w).sum() / max(1e-6, w.sum()))
    dl = float(M.lum[M.peak]) - rl
    la = float(area[late].mean()) / M.peak_area if late else 0
    bad = ra > num(c, 'area') or dl < num(c, 'lum') or la > num(c, 'late')
    big = res[int(np.argmax(area[res]))]
    return R('residue', 'FAIL' if bad else 'PASS', dict(area=round(ra, 3), lum=round(dl, 3), late=round(la, 3)),
             f'area <= {c["area"]}, lum gap >= {c["lum"]}, late <= {c["late"]}',
             f'peak frame {M.peak} ({M.peak_area:.0f} px, lum {M.lum[M.peak]:.2f}); residue from {cut:.0f} ms: biggest {ra:.0%} '
             f'(frame {big}), lum {rl:.2f}; last 20% of time keeps {la:.0%}' + (f'; {fwhy}' if fwhy else ''),
             dict(frame=big, bbox=bbox(M.op[big])))


def boss_hues():
    f = ROOT / 'data' / 'hit_fx.txt'
    out = {}
    if f.exists():
        for ln in f.read_text(encoding='utf-8').splitlines():
            p = ln.split('#')[0].split()
            if len(p) >= 3 and p[0] == 'accent' and _INT.match(p[2]):
                out[p[1]] = int(p[2])
    return out


def boss_outlines():
    """data/boss_fx_looks.txt (the boss FX look ledger, D9) -> {boss: [the first (outline) step of each of its ramps, as 0xRRGGBB]}"""
    f = ROOT / 'data' / 'boss_fx_looks.txt'
    out = {}
    if f.exists():
        for ln in f.read_text(encoding='utf-8').splitlines():
            p = re.split(r'\s#(?:\s|$)', ln)[0].split()
            if len(p) >= 4 and p[1] == 'ramp' and p[3].startswith('#'):
                out.setdefault(p[0], []).append(int(p[3][1:7], 16))
    return out


def ck_tele(sh, M, c, tags):
    """A boss piece drawn over a danger decal (tag tele: a landing shadow, a crack line, a chain bite) must leave the decal
    readable (plan 2026-11-17-fx-d-rollout 9, src/TelegraphDraw.cs unchanged): no white light (near-white px, a share of the drawn
    px), no light flat fill (the biggest one-colour patch of a light colour, a share of the canvas: it reads as the decal's own hit
    flash and hides its stepped fill), and it never covers nearly the whole canvas (the decal's box: an ellipse in it is 0.785)."""
    if 'tele' not in tags:
        return R('tele', 'PASS', None, 'tag tele', 'not drawn over a danger decal')
    nd = M.nd
    wv, ws, fl, fill, cov = num(c, 'white_val'), num(c, 'white_sat'), num(c, 'fill_lum'), num(c, 'fill'), num(c, 'cover')
    canvas = sh.fw * sh.fh
    worst = dict(white=(0, None), fill=(0, None), cover=(0, None))
    for i in range(M.drawn):
        f, o = M.fr[i], M.op[i]
        if not o.any():
            continue
        h, s, v = hsv(f[..., :3])
        wh = float((o & (v >= wv) & (s <= ws)).sum() / o.sum())
        key = f[..., 0].astype(np.int32) * 65536 + f[..., 1].astype(np.int32) * 256 + f[..., 2]
        big = 0
        for col in np.unique(key[o & (lum(f[..., :3]) >= fl)]):
            lab, n = nd.label(o & (key == col))
            if n:
                big = max(big, int(np.bincount(lab.ravel())[1:].max()))
        for k, val in (('white', wh), ('fill', big / canvas), ('cover', float(o.sum() / canvas))):
            if val > worst[k][0]:
                worst[k] = (val, i)
    lim = dict(white=num(c, 'white'), fill=fill, cover=cov)
    bad = [k for k in worst if worst[k][0] > lim[k]]
    return R('tele', 'FAIL' if bad else 'PASS', round(max(worst[k][0] / lim[k] for k in worst), 3),
             f"white <= {lim['white']:g}, light fill <= {fill:g}, cover <= {cov:g}",
             '; '.join(f'{k} {worst[k][0]:.2f} (frame {worst[k][1]})' for k in worst) + (f'; over: {", ".join(bad)}' if bad else ''),
             dict(frame=worst[bad[0]][1]) if bad else None)


def ck_readability(sh, M, c, tags, boss=None):
    f, o = M.fr[M.peak], M.op[M.peak]
    h, s, v = hsv(f[..., :3])
    m = o & (s > 0.25) & (v > 0.25)
    if m.sum() < 0.1 * max(1, o.sum()):
        return R('readability', 'PASS', None, '', 'the peak is white/neutral: it reads by value against every boss hue')
    ang = np.deg2rad(h[m])
    w = s[m] * v[m]
    main = float(np.rad2deg(np.arctan2((np.sin(ang) * w).sum(), (np.cos(ang) * w).sum())) % 360)
    hl = num(c, 'hue')
    near = []
    for b, bh in boss_hues().items():
        dd = abs((main - bh + 180) % 360 - 180)
        if dd < hl:
            near.append(f'{b}({dd:.0f})')
    lvl_fail = boss is not None and any(x.startswith(boss + '(') for x in near)
    st = 'FAIL' if lvl_fail else ('WARN' if near else 'PASS')
    return R('readability', st, round(main), f'hue >= {hl:g} deg from the boss palettes', f'peak hue {main:.0f}; close to: '
             f'{", ".join(near) or "none"} (the game lifts the peak to the boss accent: data/hit_fx.txt accentpeak)',
             dict(frame=M.peak))


def ck_material(sh, M, c, tags):
    nd = M.nd
    crack_px, crack_share = num(c, 'crack_px'), num(c, 'crack_share')
    fr_px, fr_n = num(c, 'flat_rock_px'), num(c, 'flat_rock')
    worst_crack, wf = 0.0, None
    flat_rocks = 0
    fr_where = None
    k4 = np.array([[0, 1, 0], [1, 0, 1], [0, 1, 0]])
    for i in range(M.drawn):
        f, o = M.fr[i], M.op[i]
        if not o.any():
            continue
        L = lum(f[..., :3])
        dark = o & (L <= np.percentile(L[o], 30))
        # a px is "thin" when no 2x2 opaque block holds it
        b = o[:-1, :-1] & o[1:, :-1] & o[:-1, 1:] & o[1:, 1:]
        inb = np.zeros_like(o)
        inb[:-1, :-1] |= b; inb[1:, :-1] |= b; inb[:-1, 1:] |= b; inb[1:, 1:] |= b
        thin = dark & ~inb
        lab, n = nd.label(thin, np.ones((3, 3), bool))
        if n:
            sz = np.bincount(lab.ravel())[1:]
            long = sz[sz >= crack_px * sh.d].sum()
            sh_ = long / max(1, o.sum())
            if sh_ > worst_crack:
                worst_crack, wf = float(sh_), i
        # flat low-saturation chunks (rocks/dust drawn without facets)
        _, s, _v = hsv(f[..., :3])
        lab, n = nd.label(o)
        if n:
            sz = np.bincount(lab.ravel())[1:] / (sh.d * sh.d)
            key = (f[..., 0].astype(np.int64) << 16) | (f[..., 1].astype(np.int64) << 8) | f[..., 2]
            for j in np.nonzero(sz >= fr_px)[0]:
                mm = lab == j + 1
                if s[mm].mean() < 0.35 and len(np.unique(key[mm])) <= 2:
                    flat_rocks += 1
                    fr_where = fr_where or dict(frame=i, bbox=bbox(mm))
    bad = worst_crack > crack_share or flat_rocks >= fr_n
    where = dict(frame=wf, bbox=None) if worst_crack > crack_share else fr_where
    return R('material', 'FAIL' if bad else 'PASS', dict(crack=round(worst_crack, 3), flat_rocks=flat_rocks),
             f'crack <= {crack_share:g}, flat rocks < {fr_n:g}', f'1 px dark line runs {worst_crack:.0%} of a frame (frame {wf}); '
             f'{flat_rocks} flat grey chunks of >= {fr_px:g} px', where)


# ---------------------------------------------------------------- persistent marks, flames, landing

K8 = np.ones((3, 3), bool)


def _lines(nd, m, minlen, el):
    """The line-like components of a mask (cracks, rays): elongation >= el and length >= minlen."""
    lab, _ = nd.label(m, K8)
    out = np.zeros_like(m)
    for j, sl in enumerate(nd.find_objects(lab)):
        if sl is None:
            continue
        mm = lab[sl] == j + 1
        ys, xs = np.nonzero(mm)
        if len(xs) < minlen:
            continue
        ev = np.linalg.eigvalsh(np.cov(np.stack([xs, ys]).astype(np.float64)) + 1e-6 * np.eye(2))
        if np.sqrt(ev[1] / max(ev[0], 1e-6)) >= el and 4 * np.sqrt(ev[1]) >= minlen:
            out[sl] |= mm
    return out


def _impact(sh, M):
    return sh.holds[1] if sh.holds and not sh.holds[2] else M.peak


def ck_continuity(sh, M, c, tags):
    """Owner 11-16 on meteor v2: "빛이나는 금과 식고난 금이 일치하지않잖아". Marks that stay on the ground (cracks, a crater rim,
    landed rocks, scorch) keep their shape; only colour, temperature and fade change. The cooled crack network (line-like thin
    structures standing in most frames of the cooled window) must lie on the lit lines of the hot window (the impact frame and
    the next hot_frames-1). Judged only when both phases show a network (min_px each)."""
    nd = M.nd
    if sh.holds and sh.holds[2]:
        return R('continuity', 'SKIP', None, '', 'a loop')
    imp = _impact(sh, M)
    t0 = M.tl[imp][0]
    span = M.total - t0
    a, b = (float(x) for x in c['cool'].split('-'))
    hot = list(range(imp, min(M.drawn, imp + int(num(c, 'hot_frames')))))
    cool = [i for i, (t, _) in enumerate(M.tl) if t0 + a * span <= t <= t0 + b * span]
    if not cool:
        return R('continuity', 'SKIP', None, '', 'no cooled window')
    k = int(num(c, 'thin'))
    st = np.ones((k, k), bool)
    thin = lambda o: o & ~nd.binary_opening(o, st)  # noqa: E731
    ml, el = num(c, 'line_len') * sh.d, num(c, 'line_el')
    H = np.zeros_like(M.op[0])
    for i in hot:
        H |= _lines(nd, thin(M.op[i]) & (lum(M.fr[i][..., :3]) >= num(c, 'hot_lum')), ml, el)
    cnt = sum(thin(M.op[i]).astype(int) for i in cool)
    Cm = _lines(nd, cnt >= 0.5 * len(cool), ml, el)
    hp, cp = H.sum() / sh.d ** 2, Cm.sum() / sh.d ** 2
    mn = num(c, 'min_px')
    if hp < mn or cp < mn:
        return R('continuity', 'PASS', None, f'judged when both networks >= {mn:g} px',
                 f'no persistent crack network in both phases (hot lines {hp:.0f} px, cooled lines {cp:.0f} px)')
    ov = float((Cm & nd.binary_dilation(H, K8)).sum() / max(1, Cm.sum()))
    lim = num(c, 'overlap')
    off = Cm & ~nd.binary_dilation(H, K8)
    return R('continuity', 'FAIL' if ov < lim else 'PASS', round(ov, 3), f'>= {lim:g} of the cooled lines on the hot ones',
             f'hot frames {hot[0]}-{hot[-1]} ({hp:.0f} px of lit lines), cooled frames {cool[0]}-{cool[-1]} ({cp:.0f} px of '
             f'persistent lines): {ov:.0%} of the cooled lines lie where a lit line was', dict(frame=cool[len(cool) // 2], bbox=bbox(off)))


def ck_flame(sh, M, c, tags):
    """Owner 11-14 "일렁이는거까진 좋은데 너무 덩어리진 느낌", 11-16 "불꽃이나 바닥에 착륙하고난 모션이 아직 아쉽네": a flame (fire px in
    blobs of min_px+) must move: the share of its px that change over every ~100 ms while it burns (change), and it must not
    stand as a static lump (no window of static_ms where it changes less than `static`). Fire_check's FC7 asks 22-65 % per
    100 ms of the boss fires; this is the same measure on any sheet's flames. What is fire is diedown's one definition
    (fire_classes: membership in a fire ramp, the hue band only for colours on no named ramp; skill v3, 2026-11-18): the hue band
    alone read 현무's basalt/dust, 천마's crimson qi and frozen earth steps as flame (per-sheet exempt rows piled up)."""
    nd = M.nd
    cd = (getattr(M, 'cfg', None) or load_cfg())['checks']['diedown']
    F = []
    for i in range(M.drawn):
        m = fire_mask(sh, M.fr[i], cd)[0]
        lab, n = nd.label(m, K8)
        if n:
            sz = np.bincount(lab.ravel())[1:]
            m = np.isin(lab, np.nonzero(sz >= num(c, 'min_px') * sh.d ** 2)[0] + 1)
        F.append(m)
    area = np.array([f.sum() for f in F]) / sh.d ** 2
    on = [i for i in range(M.drawn) if area[i] >= num(c, 'min_area')]
    if len(on) < 4:
        return R('flame', 'PASS', None, '', f'no lasting flame (frames with {c["min_area"]}+ flame px: {len(on)})')
    starts = [t for t, _ in M.tl]
    ch, worst, wi = [], 1.0, None
    for i in on:
        j = next((k for k in range(i + 1, M.drawn) if starts[k] - starts[i] >= 100), None)
        if j is None or area[j] < num(c, 'min_area'):
            continue
        u = (F[i] | F[j]).sum()
        x = float((F[i] ^ F[j]).sum() / max(1, u))
        ch.append(x)
        if x < worst:
            worst, wi = x, i
    if not ch:
        return R('flame', 'PASS', None, '', 'flame shorter than 100 ms')
    mean = float(np.mean(ch))
    bad = mean < num(c, 'change') or worst < num(c, 'static')
    return R('flame', 'FAIL' if bad else 'PASS', dict(change=round(mean, 3), least=round(worst, 3), frames=len(on)),
             f'mean change per 100 ms >= {c["change"]}, none < {c["static"]}',
             f'flame on {len(on)} frames (peak {area.max():.0f} px); {mean:.0%} of its px change per 100 ms, least {worst:.0%} '
             f'(frame {wi})', dict(frame=wi, bbox=bbox(F[wi])) if wi is not None else None)


# ---- what is fire (skill v2, wave-1 review 2026-11-17): membership in a fire ramp, not a hue band. The hue band alone read
# 현무's lit earth step #c88368, 재의 왕's obsidian body steps and 천마's crimson qi as embers (per-sheet exempt rows piled up:
# gk_turtle_*, gk_hm1*, gk_tenma_palmhit*, gk_tm12_*, gk_tm14_*, gk_hm16_landskirt).
_RAMPS = None


_HEX = re.compile(r'^#[0-9a-fA-F]{6}$')


def _hexes(toks):
    """the leading #rrggbb toks (a row's steps; its comment starts at the first other tok)"""
    out = []
    for t in toks:
        if not _HEX.match(t):
            break
        out.append(tuple(int(t[i:i + 2], 16) for i in (1, 3, 5)))
    return out


def known_ramps(c):
    """Every named ramp the repo draws with -> (ramps [(name, [rgb], is_fire)], use [(prefix, ramp name)]).
    Fire: the `ramp` rows of tools/ai_gen/fx_audit/fire_ramps.txt (spirit* only where a `use` row names it), and the ramps of
    data/fx_style_d.txt and data/boss_fx_looks.txt whose name starts with one of the diedown row's `fire_ramps=` words. The rest
    (smoke rows, every other ramp) are named non-fire materials."""
    global _RAMPS
    if _RAMPS is None:
        words = tuple(str(c.get('fire_ramps', 'fire,flame,ember,lava,magma')).split(','))
        ramps, use = [], []
        fr = ROOT / 'tools' / 'ai_gen' / 'fx_audit' / 'fire_ramps.txt'
        for ln in (fr.read_text(encoding='utf-8').splitlines() if fr.exists() else []):
            p = ln.split()
            if len(p) > 2 and p[0] == 'ramp':
                ramps.append((p[1], _hexes(p[2:]), not p[1].startswith('spirit')))
            elif len(p) > 2 and p[0] == 'smoke':
                ramps.append((p[1], _hexes(p[2:]), False))
            elif len(p) > 2 and p[0] == 'use':
                use.append((p[1], p[2]))
        sd, bl = ROOT / 'data' / 'fx_style_d.txt', ROOT / 'data' / 'boss_fx_looks.txt'
        for ln in (sd.read_text(encoding='utf-8').splitlines() if sd.exists() else []):
            p = ln.split()
            if len(p) > 2 and p[0] == 'ramp':                       # ramp NAME #.. (style D)
                ramps.append((p[1], _hexes(p[2:]), p[1].startswith(words)))
        for ln in (bl.read_text(encoding='utf-8').splitlines() if bl.exists() else []):
            p = ln.split()
            if len(p) > 3 and p[1] == 'ramp':                       # Boss ramp NAME #.. (boss FX looks)
                ramps.append((f'{p[0]}:{p[2]}', _hexes(p[3:]), p[2].startswith(words)))
        _RAMPS = ([r for r in ramps if r[1]], use)
    return _RAMPS


def _lab(rgb):
    c = np.asarray(rgb, np.float32) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    x = (c[..., 0] * 0.4124 + c[..., 1] * 0.3576 + c[..., 2] * 0.1805) / 0.95047
    y = c[..., 0] * 0.2126 + c[..., 1] * 0.7152 + c[..., 2] * 0.0722
    z = (c[..., 0] * 0.0193 + c[..., 1] * 0.1192 + c[..., 2] * 0.9505) / 1.08883
    f = lambda t: np.where(t > 0.008856, np.cbrt(t), 7.787 * t + 16 / 116)  # noqa: E731
    fx, fy, fz = f(x), f(y), f(z)
    return np.stack([116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)], -1)


def fire_classes(sh, c):
    """{0xRRGGBB: (fire, pale)} for every colour of the sheet (cached on the sheet).
    The sheet's own ramps are the named ramps that hold >= `own` of its px (within dE 2), its boss's ramps (a `#boss` row or the
    boss spec) and a fire_ramps.txt `use` row's ramp. A colour within dE `tol` of one of its own ramps' steps is fire when the
    nearest such step is a flame step (a fire ramp's lit, saturated step: val >= `val`, sat >= `sat`); else fire when within
    `tol` of any fire ramp's flame step; a colour on no known ramp falls back to the hue band (hues, sat, val). Pale (val >=
    core_val, sat < `sat`): a white-hot core candidate (ck_diedown joins it to its flame when the flame rims it)."""
    got = getattr(sh, '_fire_cls', None)
    if got is not None:
        return got
    ramps, use = known_ramps(c)
    op = [f[..., 3] > 0 for f in sh.frames]
    px = np.concatenate([f[..., :3][o] for f, o in zip(sh.frames, op)]) if sh.frames else np.zeros((0, 3), np.uint8)
    key = (px[:, 0].astype(np.int64) << 16) | (px[:, 1].astype(np.int64) << 8) | px[:, 2]
    u, cnt = np.unique(key, return_counts=True)
    cols = np.stack([(u >> 16) & 255, (u >> 8) & 255, u & 255], 1).astype(np.uint8)
    if not len(u):
        sh._fire_cls = {}
        return sh._fire_cls
    L = _lab(cols)
    tot = max(1, int(cnt.sum()))
    name = base_name(sh.name)
    sat, val, tol = num(c, 'sat'), num(c, 'val'), num(c, 'tol', 6)
    own_f, own_n, any_f = [], [], []
    for rn, st, is_fire in ramps:
        arr = np.array(st, np.uint8)
        _, s_, v_ = hsv(arr[None])
        flame = (v_[0] >= val) & (s_[0] >= sat)
        pale = (v_[0] >= num(c, 'core_val', 0.85)) & (s_[0] < sat)
        sl = _lab(arr)
        d = np.sqrt(((L[:, None] - sl[None]) ** 2).sum(-1)).min(1)
        own = (cnt[d <= 2.0].sum() / tot >= num(c, 'own', 0.02) or (':' in rn and sh.boss == rn.split(':')[0])
               or any(name.startswith(p) and r == rn for p, r in use))
        if is_fire:
            any_f.append(sl[flame])
            if own:
                own_f.append(sl[flame])
                own_n.append(sl[~flame & ~pale])       # a fire ramp's dark steps are its rim, not flame; its pale top is a core
        elif own:
            own_n.append(sl)

    def nearest(arrs):
        a = np.concatenate(arrs) if arrs else np.zeros((0, 3), np.float32)
        return np.sqrt(((L[:, None] - a[None]) ** 2).sum(-1)).min(1) if len(a) else np.full(len(L), 1e9)

    d_of, d_on, d_af = nearest(own_f), nearest(own_n), nearest(any_f)
    h, s, v = hsv(cols[None])
    hue = np.zeros(len(cols), bool)
    for rg in c['hues'].split(','):
        lo, hi = (float(x) for x in rg.split('-'))
        hue |= (h[0] >= lo) & (h[0] <= hi)
    by_hue = hue & (s[0] >= sat) & (v[0] >= val)
    fire = np.where(np.minimum(d_of, d_on) <= tol, d_of <= d_on, np.where(d_af <= tol, True, by_hue))
    pale = (v[0] >= num(c, 'core_val', 0.85)) & (s[0] < sat)
    sh._fire_cls = {int(k): (bool(a), bool(b)) for k, a, b in zip(u, fire, pale)}
    return sh._fire_cls


def fire_mask(sh, f, c):
    """-> (flame px, pale px) of one frame by fire_classes"""
    cl = fire_classes(sh, c)
    op = f[..., 3] > 0
    F = np.zeros(op.shape, bool)
    P = np.zeros(op.shape, bool)
    if op.any():
        rgb = f[..., :3][op]
        key = (rgb[:, 0].astype(np.int64) << 16) | (rgb[:, 1].astype(np.int64) << 8) | rgb[:, 2]
        F[op] = [cl.get(int(k), (False, False))[0] for k in key]
        P[op] = [cl.get(int(k), (False, False))[1] for k in key]
    return F, P


def fire_cores(nd, F, P, op, rim=0.5):
    """the pale pieces that are a white-hot core: at least `rim` of the opaque px round the piece are flame (a core splits no
    flame into pieces; a white flash or ring with a fleck of fire on it stays apart)"""
    lab, n = nd.label(P, K8)
    if not n:
        return P
    ring = nd.binary_dilation(P, K8) & ~P & op
    gl = nd.grey_dilation(lab, footprint=K8)
    tot = np.bincount(gl[ring], minlength=n + 1)
    fir = np.bincount(gl[ring & F], minlength=n + 1)
    keep = np.zeros(n + 1, bool)
    keep[1:] = (tot[1:] > 0) & (fir[1:] >= rim * tot[1:])
    return keep[lab] & P


def fire_pieces(sh, M, c, i):
    """-> (flame pieces, flame area in art px) of frame i: pieces = 8-connected parts of flame + its rimmed white-hot cores that
    hold a flame px"""
    nd = M.nd
    F, P = fire_mask(sh, M.fr[i], c)
    P = fire_cores(nd, F, P, M.op[i], num(c, 'core_rim', 0.5))
    lab, n = nd.label(F | P, K8)
    if n:
        has = np.zeros(n + 1, bool)
        has[np.unique(lab[F])] = True
        has[0] = False
        n = int(has.sum())
    return n, F.sum() / sh.d ** 2


def ck_diedown(sh, M, c, tags):
    """Embers and flame tongues die down over several frames: the count of flame/ember pieces never falls by more than `drop` of
    its peak plus `slack` pieces in one frame (a whole number: on a small sheet one crumb is 10-17 % of the peak), nor the flame
    area by more than `drop` of its peak. Fire = fire_classes (ramp membership; a white-hot core rimmed by flame joins it)."""
    if sh.holds and sh.holds[2]:
        return R('diedown', 'SKIP', None, '', 'a loop')
    cnt, area = [], []
    for i in range(M.drawn):
        n, a = fire_pieces(sh, M, c, i)
        cnt.append(n)
        area.append(a)
    cnt, area = np.array(cnt, float), np.array(area, float)
    imp = _impact(sh, M) + 1                          # before and at the blow the pieces merge into the flash, not die down
    cnt[:imp] = 0
    area[:imp] = 0
    if cnt.max() < num(c, 'min_count') and area.max() < num(c, 'min_area'):
        return R('diedown', 'PASS', None, '', f'no embers or flames (most pieces {cnt.max():.0f}, flame {area.max():.0f} px)')
    p = int(np.argmax(cnt))
    fall = max([cnt[i] - cnt[i + 1] for i in range(p, M.drawn - 1)] or [0])
    dc = fall / max(1, cnt.max())
    pa = int(np.argmax(area))
    da = max([(area[i] - area[i + 1]) / max(1, area.max()) for i in range(pa, M.drawn - 1)] or [0])
    i_c = max(range(p, M.drawn - 1), key=lambda i: cnt[i] - cnt[i + 1]) if p < M.drawn - 1 else p
    lim = num(c, 'drop')
    allow = lim * cnt.max() + num(c, 'slack', 1)
    bad = (fall > allow and cnt.max() >= num(c, 'min_count')) or (da > lim and area.max() >= num(c, 'min_area'))
    return R('diedown', 'FAIL' if bad else 'PASS', dict(count=round(dc, 3), area=round(da, 3), most=int(cnt.max())),
             f'one-frame fall <= {lim:g} of the peak (pieces: + {num(c, "slack", 1):g})',
             f'pieces peak {cnt.max():.0f} at frame {p}, biggest fall {fall:.0f} ({dc:.0%}, frame {i_c}, allowed {allow:.1f}); '
             f'flame area peak {area.max():.0f} px, biggest fall {da:.0%}', dict(frame=i_c, bbox=bbox(M.op[i_c])))


def ck_landing(sh, M, c, tags):
    """Owner 11-16 "바닥에 착륙하고난 모션이 아직 아쉽네": debris that flies and lands decelerates (no constant glide, no dead stop
    without a bounce or an ease), and the spreading ring eases out. Debris = compact pieces of piece_px area tracked by nearest
    centroid frame to frame after the impact; a track that travels >= min_travel px and stops is judged on its last moving steps:
    the step before the stop must be <= stop_ease of the track's top speed, or the track bounced (its vertical motion turned)."""
    nd = M.nd
    if sh.holds and sh.holds[2]:
        return R('landing', 'SKIP', None, '', 'a loop')
    imp = _impact(sh, M)
    lo, hi = (float(x) * sh.d ** 2 for x in c['piece_px'].split('-'))
    cents = []
    for i in range(imp, M.drawn):
        f = M.fr[i]
        _, s_, _v = hsv(f[..., :3])
        lab, n = nd.label(M.op[i] & (s_ < num(c, 'piece_sat')) & (lum(f[..., :3]) < num(c, 'piece_lum')), K8)
        pcs = []
        if n:
            sz = np.bincount(lab.ravel())[1:]
            idx = [j + 1 for j in np.nonzero((sz >= lo) & (sz <= hi))[0]]
            if idx:
                cm = nd.center_of_mass(np.ones_like(lab), lab, idx)
                pcs = [(float(y) / sh.d, float(x) / sh.d, int(sz[j - 1])) for (y, x), j in zip(cm, idx)]
        cents.append(pcs)
    # greedy nearest-centroid tracks
    tracks, live = [], []
    reach = num(c, 'reach')
    for k, pcs in enumerate(cents):
        used, nl = set(), []
        for tr in live:
            y, x, a = tr[-1][1:]
            best, bj = reach, None
            for j, (py, px, pa) in enumerate(pcs):
                if j in used or not (0.5 <= pa / max(1, a) <= 2):
                    continue
                dd = np.hypot(py - y, px - x)
                if dd < best:
                    best, bj = dd, j
            if bj is not None:
                used.add(bj)
                tr.append((k, *pcs[bj]))
                nl.append(tr)
            else:
                tracks.append(tr)
        for j, p in enumerate(pcs):
            if j not in used:
                nl.append([(k, *p)])
        live = nl
    tracks += live
    judged, bad, glide, worst = 0, 0, 0, None
    for tr in tracks:
        if len(tr) < 5:
            continue
        ys, xs = np.array([p[1] for p in tr]), np.array([p[2] for p in tr])
        sp = np.hypot(np.diff(ys), np.diff(xs))
        if np.hypot(ys[-1] - ys[0], xs[-1] - xs[0]) < num(c, 'min_travel') or sp.max() < 1:
            continue
        mv = np.nonzero(sp >= 0.5)[0]
        if not len(mv) or mv[-1] >= len(sp) - 1:
            continue                                   # still moving when it leaves (a thrown piece that flies off)
        judged += 1
        last = mv[-1]
        bounced = np.any(np.diff(np.sign(np.diff(ys[:last + 2]))) != 0)
        eased = sp[last] <= num(c, 'stop_ease') * sp.max()
        cv = float(sp[mv].std() / max(1e-6, sp[mv].mean()))
        if not (bounced or eased):
            bad += 1
            worst = worst or dict(frame=imp + tr[last + 1][0], bbox=None)
        if cv < num(c, 'glide_cv') and len(mv) >= 4:
            glide += 1
    if judged < num(c, 'min_tracks'):
        return R('landing', 'PASS', None, '', f'{judged} landing pieces tracked (judged from {c["min_tracks"]})')
    share = (bad + glide) / judged
    lim = num(c, 'bad_share')
    return R('landing', 'FAIL' if share > lim else 'PASS', dict(dead_stop=bad, glide=glide, tracked=judged),
             f'(dead stops + constant glides) / tracked <= {lim:g}', f'{judged} landing pieces: {bad} stop dead with no bounce or '
             f'ease, {glide} glide at a constant speed', worst)


# ---------------------------------------------------------------- run

# ------------- the standard's proposed measures (docs/standards/fx.md FX-02 thickness, FX-06 repeats, FX-05 occlusion): warn rows in
# data/fx_qa.txt until the gate-health table (calibrate.py --health) shows 0 false fails on the must-pass cases; then fail

def tier(name, tags):
    """the standard's tier (fx.md 0): H hero (ult, ougi, big, meteor, hero tag), R small / repeat (hit, part, aura, accent, tele,
    fx_pp_*), else S"""
    b = base_name(name)
    if 'ult' in tags or 'hero' in tags or re.match(r'fx_(big_|ougi_|meteor)', b):
        return 'H'
    if set(tags) & {'hit', 'part', 'aura', 'accent', 'tele'} or b.startswith('fx_pp_'):
        return 'R'
    return 'S'


def _art_mask(sh, M, i):
    d = sh.d
    return M.op[i][::d, ::d] if d > 1 else M.op[i]


def ck_thick(sh, M, c, tags):
    """FX-02: the stroke width of the peak frame's main mass (art px: twice the distance to the edge on its ridge, minus 1; the 75th
    percentile of the ridge)"""
    t = tier(sh.name, tags)
    if t == 'R':
        return R('thick', 'SKIP', None, '', 'tier R')
    nd = M.nd
    m = _art_mask(sh, M, M.peak)
    lab, n = nd.label(m, np.ones((3, 3), bool))
    if not n:
        return R('thick', 'SKIP', None, '', 'empty peak')
    main = lab == (np.argmax(np.bincount(lab.ravel())[1:]) + 1)
    e = nd.distance_transform_edt(np.pad(main, 1))[1:-1, 1:-1]
    ridge = main & (e >= nd.maximum_filter(e, 3))
    med = float(np.percentile(2 * e[ridge] - 1, 75)) if ridge.any() else 0.0   # the stroke's body, not its thin tips and flecks
    # (the median: 9 false fails on the approved kit, 1.0 on crescents with long thin tails; gate health 11-17)
    thr = num(c, 'hero' if t == 'H' else 'std', 3 if t == 'H' else 2)
    return R('thick', 'FAIL' if med < thr else 'PASS', dict(width=round(med, 1), tier=t), f'>= {thr:g} art px (tier {t})',
             f'main mass {int(main.sum())} px', dict(frame=M.peak))


def _teeth(top, prom, w_min):
    """peaks of the silhouette's top profile (one y per column, -1 = empty) standing >= prom px over the lower valley beside them
    -> [(x, height)]"""
    xs = np.where(top >= 0)[0]
    if len(xs) < 8:
        return []
    h = -top.astype(float)
    h[top < 0] = np.nan
    pk = []
    for x in xs[1:-1]:
        if h[x] >= np.nanmax(h[max(0, x - w_min):x + w_min + 1]):
            lo = np.nanmin(h[max(0, x - 3 * w_min):x + 1])
            hi = np.nanmin(h[x:x + 3 * w_min + 1])
            if h[x] - max(lo, hi) >= prom and (not pk or x - pk[-1][0] > w_min):
                pk.append((x, h[x] - max(lo, hi)))
    return pk


def ck_repeat(sh, M, c, tags):
    """FX-06: 4+ near-identical shapes at the peak frame: separate pieces of one size (area and height within `cv`), or a row of
    teeth along the top profile (heights and spacing within `cv`). Archetype `design` shapes are the judges' call."""
    if tier(sh.name, tags) == 'R':
        return R('repeat', 'SKIP', None, '', 'tier R')
    nd = M.nd
    m = _art_mask(sh, M, M.peak)
    cv, k, mn = num(c, 'cv', 0.15), int(num(c, 'count', 4)), num(c, 'min_px', 8)
    lab, n = nd.label(m, np.ones((3, 3), bool))
    found = []
    if n >= k:
        sl = nd.find_objects(lab)
        ps = sorted((float((lab[s_] == i + 1).sum()), s_[0].stop - s_[0].start) for i, s_ in enumerate(sl))
        ps = [q for q in ps if q[0] >= mn]
        for i in range(len(ps) - k + 1):
            a = np.array([q[0] for q in ps[i:i + k]])
            hh = np.array([q[1] for q in ps[i:i + k]], float)
            if a.std() / a.mean() <= cv and hh.std() / max(1e-6, hh.mean()) <= cv:
                found.append(f'{k} pieces of {int(a.mean())} px')
                break
    top = np.where(m.any(0), m.argmax(0), -1)
    pk = _teeth(top, num(c, 'prom', 3), int(num(c, 'w', 2)))
    for i in range(len(pk) - k + 1):
        g = pk[i:i + k]
        hh = np.array([q[1] for q in g])
        dx = np.diff([q[0] for q in g]).astype(float)
        if hh.std() / hh.mean() <= cv and dx.std() / max(1e-6, dx.mean()) <= cv * 1.5:
            found.append(f'a row of {k} teeth {hh.mean():.0f} px high every {dx.mean():.0f} px')
            break
    return R('repeat', 'FAIL' if found else 'PASS', '; '.join(found) or 'none', f'{k}+ shapes within {cv:g}', '', dict(frame=M.peak))


def ck_occlude(sh, M, c, tags):
    """FX-05: the focal point (the peak frame's hot px, lightness >= hot) covered within +-2 frames by dull px (lightness < dull,
    saturation < sat: dust, smoke) over more than `cover` of its area"""
    hot, dull, sat, cov = num(c, 'hot', 0.75), num(c, 'dull', 0.45), num(c, 'sat', 0.30), num(c, 'cover', 0.30)
    f = M.fr[M.peak]
    focal = M.op[M.peak] & (lum(f[..., :3].astype(float)) >= hot)
    if focal.sum() < 4 * sh.d * sh.d:
        return R('occlude', 'SKIP', None, '', 'no hot focal point at the peak')
    worst, at = 0.0, M.peak
    for i in range(max(0, M.peak - 2), min(sh.n, M.peak + 3)):
        g = M.fr[i]
        _, s_, _ = hsv(g[..., :3])
        cover = M.op[i] & (lum(g[..., :3].astype(float)) < dull) & (s_ < sat) & focal
        v = float(cover.sum() / focal.sum())
        if v > worst:
            worst, at = v, i
    return R('occlude', 'FAIL' if worst > cov else 'PASS', round(worst, 2), f'<= {cov:g} of the focal area', '', dict(frame=at))


_SPEC_ARCH = None


def spec_arch(name):
    """the spec row's `arch=` (tools/fx_d/specs/*.txt and the boss kits' specs), or None"""
    global _SPEC_ARCH
    if _SPEC_ARCH is None:
        _SPEC_ARCH = {}
        for f in sorted((ROOT / 'tools' / 'fx_d').rglob('specs/*.txt')):
            for ln in f.read_text(encoding='utf-8').splitlines():
                m = re.match(r'^(\S+)\s+\S+.*\barch=(\S+)', ln)
                if m and not ln.startswith('#'):
                    _SPEC_ARCH[m.group(1)] = m.group(2)
    return _SPEC_ARCH.get(base_name(name))


def ck_tail(sh, M, c, tags):
    """FX-01, archetype `measure tail_ratio= fan=` (comet: a tail >= 4 head lengths, widening away from the head): on the peak frame's
    main mass, along its long axis. The head end = the axis end nearer the brightest px; head length D = the mass's widest slice in
    the first quarter of its length from that end; tail = the length past D, ratio = tail / D. fan = the mean width over 70-90 % of the
    tail over the mean width over its first 25 % (> 1 = widening away from the head; owner 11-17 escape: a cone narrowing to a point)."""
    import standard as S
    arch = arch_of(sh.name, getattr(M, 'cfg', None))
    if not arch:
        return R('tail', 'SKIP', None, '', 'no arch=')
    try:
        ms = S.arch_intent(arch)['measure']
    except SystemExit:
        return R('tail', 'SKIP', None, '', f'arch={arch} unknown')
    if not ms.get('tail_ratio'):
        return R('tail', 'SKIP', None, '', f'arch={arch}: no tail_ratio')
    need, fneed = float(ms['tail_ratio']), float(ms.get('fan', 0))
    nd, d = M.nd, sh.d
    m = _art_mask(sh, M, M.peak)
    lab, n = nd.label(m, np.ones((3, 3), bool))
    if not n:
        return R('tail', 'SKIP', None, '', 'empty peak')
    main = lab == (np.argmax(np.bincount(lab.ravel())[1:]) + 1)
    f = (M.fr[M.peak][::d, ::d] if d > 1 else M.fr[M.peak])[..., :3].astype(float)
    ys, xs = np.nonzero(main)
    P = np.stack([xs, ys], 1).astype(float)
    P0 = P - P.mean(0)
    ax = np.linalg.svd(P0, full_matrices=False)[2][0]
    t, perp = P0 @ ax, P0 @ np.array([-ax[1], ax[0]])
    tb = t[int(np.argmax(lum(f)[ys, xs]))]
    u = (t - t.min()) if abs(tb - t.min()) <= abs(t.max() - tb) else (t.max() - t)   # distance from the head end
    Lm = float(u.max() + 1)
    def width(lo, hi):
        ws = [float(perp[q].max() - perp[q].min() + 1) for k in np.arange(np.floor(lo), np.ceil(hi))
              for q in [(u >= k) & (u < k + 1)] if q.any()]
        return ws
    D = max(width(0, max(2.0, Lm / 4)) or [1.0])
    tail = max(0.0, Lm - D)
    ratio = tail / D
    near, end = width(D, D + max(2.0, tail * 0.25)), width(D + tail * 0.7, D + tail * 0.9)
    fan = round(float(np.mean(end)) / float(np.mean(near)), 2) if near and end else 0.0
    bad = [f'tail {ratio:.1f} < {need:g} head lengths'] * (ratio < need) + [f'fan {fan:g} < {fneed:g}'] * (fan < fneed)
    return R('tail', 'FAIL' if bad else 'PASS', dict(ratio=round(ratio, 2), head=round(D, 1), tail=round(tail, 1), fan=fan),
             f'tail >= {need:g} head lengths, fan >= {fneed:g} (arch {arch})', '; '.join(bad), dict(frame=M.peak))


# ---------------------------------------------------------------- skill v4 (2026-11-18): bolts and soft masses, by archetype
# The 청룡 v1|v2|v3 comparison (out/azure-fresh) showed four defects no gate measured: a bolt that stands at full length in every
# frame, a cool storm's floor lit cream or as one flat bright blob, a cyan or blue bolt body, and a cloud that dissolves into one
# round ball. These measures read only sheets whose archetype says what they are (`arch` rows in data/fx_qa.txt, else the spec
# row's arch=): judged by content on every sheet they false-failed kraken water, slashes and craters (see the plan's v4 row).

def arch_of(name, cfg=None):
    """the gate's archetype of a sheet: data/fx_qa.txt `arch GLOB ARCH` rows first (the gate's own, current), then the frozen
    spec rows' arch= (tools/fx_d), else None. ARCH may name a secondary after + (lightning+mist)."""
    for g, a, _ in (cfg or {}).get('arch', []):
        if fnmatch.fnmatchcase(base_name(name), g):
            return None if a == 'none' else a          # `arch NAME none`: a name the default rows would misread (fx-core K0)
    return spec_arch(name)


def arch_parts(sh, M):
    a = arch_of(sh.name, getattr(M, 'cfg', None))
    return set(a.split('+')) if a else set()


def _chroma(rgb):
    r = rgb.astype(np.int16)
    return (r.max(-1) - r.min(-1)) / 255.0


def _axis_length(ys, xs):
    """a component's extent along its own main axis (art px)"""
    P = np.stack([xs, ys], 1).astype(float)
    P0 = P - P.mean(0)
    if len(P) < 3:
        return float(len(P))
    t = P0 @ np.linalg.svd(P0, full_matrices=False)[2][0]
    return float(t.max() - t.min() + 1)


class _Bolt:
    """per drawn frame of a lightning sheet (at art density): the channel = the longest lit component (L >= lit), its length
    along its own axis, and the white core px (L >= core_l, chroma <= 0.25) of the frame"""
    def __init__(self, sh, M, c):
        nd, d = M.nd, sh.d
        self.fr = [f[::d, ::d] if d > 1 else f for f in M.fr[:M.drawn]]
        self.loop = bool(sh.holds and sh.holds[2])
        fh, fw = self.fr[0].shape[:2]
        self.min_len = max(num(c, 'min_len', 24), num(c, 'min_frac', 0.25) * max(fw, fh))
        lit_l, core_l = num(c, 'lit', 0.6), num(c, 'core', 0.85)
        self.len, self.mask, self.core, self.light = [], [], [], []
        for f in self.fr:
            op = f[..., 3] > 0
            L = lum(f[..., :3])
            self.light.append(float((L * (op & (L > lit_l))).sum()))     # the summed light a viewer reads as flash (L7)
            lab, n = nd.label(op & (L >= lit_l), np.ones((3, 3), bool))
            best, bm = 0.0, None
            for i, s in enumerate(nd.find_objects(lab), 1):
                if max(s[0].stop - s[0].start, s[1].stop - s[1].start) < min(12, self.min_len):
                    continue
                m = lab[s] == i
                ys, xs = np.nonzero(m)
                e = _axis_length(ys + s[0].start, xs + s[1].start)
                if e > best:
                    best, bm = e, (s, m)
            mm = np.zeros(op.shape, bool)
            if bm:
                mm[bm[0]] = bm[1]
            self.len.append(best)
            self.mask.append(mm)
            self.core.append(int((op & (L >= core_l) & (_chroma(f[..., :3]) <= 0.25)).sum()))
        self.len, self.core, self.light = np.array(self.len), np.array(self.core), np.array(self.light)
        self.bolt = [i for i, e in enumerate(self.len) if e >= self.min_len]
        self.ms = [h for _, h in M.tl] if sh.holds else [1000 / 30] * len(self.fr)
        self.life = life_of(sh, getattr(M, 'cfg', None))


def life_of(sh, cfg=None):
    """the FX's temporal character (skill v4.2, owner 11-18 "스킬의 성향과 특성에 따라"): `sustained` (it stays: a loop, a pillar,
    a beam, a storm that holds, a travelling hazard) or `oneshot` (one hit, then gone). A data/fx_qa.txt `life GLOB
    sustained|oneshot` row wins; else the holds row's loop flag (a looping sheet is sustained), else oneshot."""
    for g, v, _ in (cfg or {}).get('life', []):
        if fnmatch.fnmatchcase(base_name(sh.name), g):
            return v
    return 'sustained' if (sh.holds and sh.holds[2]) else 'oneshot'


def _bolt_of(sh, M, c):
    if 'lightning' not in arch_parts(sh, M):
        return None
    if getattr(M, '_bolt', None) is None:          # one channel pass a sheet, read with the strike row's lit/core/min_len
        M._bolt = _Bolt(sh, M, (M.cfg['checks'].get('strike') if getattr(M, 'cfg', None) else None) or c)
    return M._bolt


def _flashes(light, rise):
    """flashes in a light series: the first peak, then every rise of >= rise x the max over the trough after a fall of >= rise"""
    top = float(max(light.max(), 1e-6))
    n, peak, trough, falling = 0, None, None, False
    for v in light / top:
        if peak is None:
            if v >= rise:
                n, peak = 1, v
            continue
        if not falling:
            if v > peak:
                peak = v
            elif peak - v >= rise:
                falling, trough = True, v
        else:
            if v < trough:
                trough = v
            elif v - trough >= rise:
                n, peak, falling = n + 1, v, False
    return n


def ck_strike(sh, M, c, tags):
    """FX-07, skill v4.2 (owner 11-18, the 청룡 pillar r00-r59: "너무 반짝반짝 거려서 눈아프다", "번개는 계속해서 모양이 변해가면서
    지그재그 떨어져야하지만 완전히 없어지면서 깜빡깜빡 보다는 쉴새없이", and "지속성이 있는 번개스킬 ... 쉴틈없이 유지 ... 단발성 번개스킬은 한번 쾅
    떨어지고 사라지는게 맞지"). Each temporal character (life_of) by its own rule; v4's dim/peak beat is gone.
    sustained: a bolt channel (>= min_len) in every frame; the path changes (mean share of a frame's channel px outside the
    last frame's channel grown 1 px >= `change`); the summed light is steady (cv <= `cv`, steps over `jump` x the mean under
    `jumps` a second).
    oneshot: one hit then gone: in its strike window (the frames from the first to the last whose channel is at least half its
    longest) at most `flashes` flashes (a fall then a rise of `flash` x the max each: one stroke and one re-strike, never a
    strobe)."""
    B = _bolt_of(sh, M, c)
    if B is None:
        return R('strike', 'SKIP', None, '', 'not arch lightning')
    if len(B.bolt) < num(c, 'min_frames', 2):
        return R('strike', 'SKIP', None, '', f'{len(B.bolt)} frames with a channel >= {B.min_len:.0f} px')
    eight = np.ones((3, 3), bool)
    if B.life == 'sustained':
        n = len(B.fr)
        empty = [i for i, e in enumerate(B.len) if e < B.min_len]
        new = []
        for i in range(n - (0 if B.loop else 1)):
            a, b = B.mask[i], B.mask[(i + 1) % n]
            if a.any() and b.any():
                new.append(float((b & ~M.nd.binary_dilation(a, eight)).sum()) / float(b.sum()))
        change = float(np.mean(new)) if new else 0.0
        lt = B.light
        mean = float(lt.mean()) or 1e-6
        cv = float(lt.std()) / mean
        steps = np.abs(np.diff(np.r_[lt, lt[:1]] if B.loop else lt))
        big = int((steps > num(c, 'jump', 0.25) * mean).sum())
        per_s = big / (sum(B.ms) / 1000.0)
        why = []
        if empty:
            why.append(f'{len(empty)} frames without a bolt (frame {empty[0]}): a sustained bolt never goes dark')
        if change < num(c, 'change', 0.02):
            why.append(f'the path does not change ({change:.0%} new channel px a frame): a frozen bolt')
        if cv > num(c, 'cv', 0.3) or per_s >= num(c, 'jumps', 12):
            why.append(f'it blinks: light cv {cv:.2f}, {per_s:.1f} big jumps a second')
        return R('strike', 'FAIL' if why else 'PASS', dict(empty=len(empty), change=round(change, 2), cv=round(cv, 2), jumps=round(per_s, 1)),
                 f'sustained: a bolt every frame, change >= {num(c, "change", 0.02):g}, cv <= {num(c, "cv", 0.3):g}, '
                 f'jumps < {num(c, "jumps", 12):g}/s', '; '.join(why) or f'sustained, {n} frames' + (' (loop)' if B.loop else ''),
                 dict(frame=empty[0] if empty else None))
    top = float(B.len.max())
    on = [i for i, e in enumerate(B.len) if e >= 0.5 * top]
    win = list(range(on[0], on[-1] + 1))
    nf = _flashes(B.light[win], num(c, 'flash', 0.2))
    lim = int(num(c, 'flashes', 2))
    return R('strike', 'FAIL' if nf > lim else 'PASS', dict(flashes=nf), f'oneshot: flashes <= {lim}',
             (f'{nf} flashes in its strike window (frames {win[0]}-{win[-1]}): a strobe, not one hit' if nf > lim else
              f'oneshot, {nf} flash{"es" if nf != 1 else ""} in frames {win[0]}-{win[-1]}'), dict(frames=[win[0], win[-1]]))


def ck_bolthue(sh, M, c, tags):
    """FX-03, skill v4 (owner 11-18 "번개는 너무 청색느낌인데 진짜 벼락 처럼"): a bolt's body (the channel and 2 px round it, L >=
    0.15) is a white core in a pale glow; px of hue `hues` (cyan, blue) with chroma >= `chroma` may be at most `blue` of it.
    Violet glow (hue 245-290) is the 청룡 storm's own light and passes."""
    B = _bolt_of(sh, M, c)
    if B is None:
        return R('bolthue', 'SKIP', None, '', 'not arch lightning')
    if not B.bolt:
        return R('bolthue', 'SKIP', None, '', 'no channel frame')
    lo, hi = (float(v) for v in str(c.get('hues', '150-240')).split('-'))
    chmin = num(c, 'chroma', 0.25)
    tot = blue = white = 0
    worst, at = 0.0, None
    for i in B.bolt:
        f = B.fr[i]
        m = M.nd.binary_dilation(B.mask[i], np.ones((3, 3), bool), iterations=2) & (f[..., 3] > 0)
        rgb = f[..., :3]
        h, _, _ = hsv(rgb)
        ch, L = _chroma(rgb), lum(rgb)
        body = m & (L >= 0.15)
        b = int((body & (h >= lo) & (h < hi) & (ch >= chmin)).sum())
        tot += int(body.sum())
        blue += b
        white += int((body & (L >= 0.85) & (ch <= 0.25)).sum())
        if body.sum() and b / body.sum() > worst:
            worst, at = b / body.sum(), i
    share = blue / max(tot, 1)
    lim = num(c, 'blue', 0.25)
    return R('bolthue', 'FAIL' if share >= lim else 'PASS', dict(blue=round(share, 2), white=round(white / max(tot, 1), 2)),
             f'blue/cyan body < {lim:g}', f'{share:.0%} of the bolt body is cyan/blue (hue {lo:g}-{hi:g}, chroma >= {chmin:g}); '
             f'white core {white / max(tot, 1):.0%}' + (f'; worst frame {at}' if at is not None else ''), dict(frame=at))


def ck_floorflash(sh, M, c, tags):
    """FX-03 FX-05, skill v4 (owner 11-18 "a flat beige or tan shadow slab"; the comparison: v3's floor lit cream, v1's a flat
    lavender oval, v2's a white-violet ragged flash): where a lightning channel comes down to the floor (its foot in the lower
    part of the canvas), the lit floor round the foot (the 3x9-opened flat patch in the 14 rows over the foot, L >= 0.45, the
    white core left out) stays in the bolt's own light: under a cool bolt (hue 150-320) at most `warm` of its light px (L >=
    `light`, v4.2: sunlit floor-tone dust is matter, not light) are warm and pale (hue 15-75, chroma 0.03-0.35: cream, beige,
    tan); and it is no flat bright blob: the patch's outer edge px with L >= 0.6, median over the contact frames, stay under
    `edge` (a flash falls off into its own darker steps or a ragged spray)."""
    B = _bolt_of(sh, M, c)
    if B is None:
        return R('floorflash', 'SKIP', None, '', 'not arch lightning')
    nd = M.nd
    eight = np.ones((3, 3), bool)
    fh = B.fr[0].shape[0]
    warm_w, edges, hues, at = 0.0, [], [], None
    for i in B.bolt:
        m = B.mask[i]
        ys, xs = np.nonzero(m)
        yb = int(ys.max())
        if (ys.max() - ys.min() + 1) < 0.65 * (xs.max() - xs.min() + 1) or yb < num(c, 'foot', 0.55) * fh:
            continue
        f = B.fr[i]
        rgb, op = f[..., :3], f[..., 3] > 0
        L, ch = lum(rgb), _chroma(rgb)
        h, _, _ = hsv(rgb)
        hues += list(h[m & (np.arange(fh)[:, None] < yb - 12) & (ch >= 0.1)])
        band = np.zeros_like(op)
        band[max(0, yb - 10):min(fh, yb + 4), :] = True
        flat = nd.binary_opening(band & op, np.ones((3, 9), bool))
        if not flat.any():
            continue
        lab, _ = nd.label(flat, eight)
        shape = lab == (np.argmax(np.bincount(lab.ravel())[1:]) + 1)
        core = (L >= 0.85) & (ch <= 0.25)
        if int((shape & (L >= 0.45) & ~core).sum()) < num(c, 'min_px', 60):     # the patch, as v4 counted it
            continue
        pc = shape & (L >= num(c, 'light', 0.8)) & ~core        # the colour test reads light px only (v4.2): sunlit floor-tone dust
        n = int(pc.sum())                                       # (#d2c6ae L 0.78, r51-r53) is matter, a cream glare (L 0.84) is light
        w = float((pc & (h >= 15) & (h <= 75) & (ch >= 0.03) & (ch <= 0.35)).sum()) / n if n >= 20 else 0.0
        if w > warm_w:
            warm_w, at = w, i
        # skill v4.3: the patch's own edge, not the window's: a row where the 14-row window cuts a patch that goes on past it is
        # not where the light falls off (a light layer's pool and a bolt's halo run on above the window)
        r0, r1 = max(0, yb - 10), min(fh, yb + 4)
        cut = np.zeros_like(op)
        if r0 > 0:
            cut[r0] = op[r0 - 1]
        if r1 < fh:
            cut[r1 - 1] = op[r1]
        edge = shape & ~nd.binary_erosion(shape, eight, border_value=0) & ~cut
        edges.append(float((edge & (L >= 0.6)).sum()) / max(1, int(edge.sum())))
    if not edges:
        return R('floorflash', 'SKIP', None, '', 'no lit floor round a channel foot')
    hue = float(np.median(hues)) if hues else -1.0
    cool = 150 <= hue <= 320
    eb = float(np.median(edges))
    wl, el = num(c, 'warm', 0.2), num(c, 'edge', 0.65)
    # skill v4.3: a flat bright flare for 1-2 frames is right (L2); the blob is one that stays: more than `flare` lit-edge frames
    blob = sum(e >= el for e in edges)
    fl = int(num(c, 'flare', 2))
    why = ([f'{warm_w:.0%} of the lit floor is cream/beige/tan under a cool bolt (hue {hue:.0f})'] if cool and warm_w >= wl else []) \
        + ([f'a flat bright blob: {eb:.0%} of its outer edge is lit (no fall-off, no ragged spray) in {blob} of {len(edges)} contact '
            f'frames'] if eb >= el and blob > fl else [])
    return R('floorflash', 'FAIL' if why else 'PASS', dict(warm=round(warm_w, 2), edge=round(eb, 2)),
             f'warm < {wl:g} (cool bolt), edge < {el:g} or a flare of <= {fl} frames',
             '; '.join(why) or f'{len(edges)} contact frames ({blob} a lit-edge flare), bolt hue {hue:.0f}', dict(frame=at))


def ck_tailshape(sh, M, c, tags):
    """FX-07, skill v4 (the comparison: v3's heaven cloud ends as one round ball; the B4 lessons "lumps that slid or shrank
    whole"): a soft mass (arch mist or dust, main or after +) dissolves by tearing, not by shrinking into one or two round blobs.
    A last-fifth frame is a blob frame when its largest piece holds half its px, at most 2 pieces hold `piece` of them and that
    piece is round: solidity (px / convex hull) >= `solid` and minor/major axis >= `aspect`. FAIL when half the last-fifth
    frames are blob frames."""
    parts = arch_parts(sh, M)
    if not parts & {'mist', 'dust'}:
        return R('tailshape', 'SKIP', None, '', 'not arch mist/dust')
    if sh.holds and sh.holds[2]:
        return R('tailshape', 'SKIP', None, '', 'a loop')
    nd, d = M.nd, sh.d
    late = [i for i, (t, _) in enumerate(M.tl) if t >= M.total * 0.8 and M.area[i] > 0]
    if not late:
        return R('tailshape', 'SKIP', None, '', 'empty last fifth')
    from scipy.spatial import ConvexHull
    blob, first = 0, None
    for i in late:
        f = M.fr[i][::d, ::d] if d > 1 else M.fr[i]
        op = f[..., 3] > 0
        lab, _ = nd.label(op, np.ones((3, 3), bool))
        sizes = np.bincount(lab.ravel())[1:]
        tot = int(op.sum())
        big = [j + 1 for j in np.argsort(-sizes) if sizes[j] >= max(num(c, 'min_px', 40), num(c, 'piece', 0.08) * tot)]
        if not big or len(big) > 2 or sizes[big[0] - 1] < 0.5 * tot:
            continue
        ys, xs = np.nonzero(lab == big[0])
        P = np.stack([xs, ys], 1).astype(float)
        try:
            sol = len(P) / max(1.0, ConvexHull(P).volume + 0.5 * len(P) ** 0.5)
        except Exception:      # a degenerate (line) piece is not a ball
            continue
        sv = np.linalg.svd(P - P.mean(0), full_matrices=False)[1]
        if sol >= num(c, 'solid', 0.9) and sv[1] / max(sv[0], 1e-6) >= num(c, 'aspect', 0.55):
            blob += 1
            first = i if first is None else first
    share = blob / len(late)
    lim = num(c, 'share', 0.5)
    return R('tailshape', 'FAIL' if share >= lim else 'PASS', dict(round=f'{blob}/{len(late)}'), f'round-blob frames < {lim:.0%} of the last fifth',
             f'{blob} of {len(late)} last-fifth frames end as one or two round blobs' + (f' (from frame {first})' if first is not None else ''),
             dict(frame=first))


def exempt(name, check, cfg, tags=()):
    for g, ck, why in cfg['exempt']:
        if ck == check and (g[4:] in tags if g.startswith('tag:') else fnmatch.fnmatchcase(base_name(name), g)):
            return why or 'exempt'
    return None


def judge(sh, cfg, cli_tags=None, boss=None, specs=None):
    specs = spec_tags() if specs is None else specs
    tags, tsrc = resolve_tags(sh, cfg, cli_tags, specs)
    M = Measures(sh)
    M.cfg = cfg       # a check that reads another's settings (residue: the diedown flame mask)
    lit = lit_sheet(sh)                       # skill v4.3: the light checks read the sheet with its light layer added
    ML = M
    if lit is not sh:
        ML = Measures(lit)
        ML.cfg = cfg
    out = []
    twin = is_twin(sh.name)
    layer = getattr(sh, 'layer_of', None)
    for ck in CHECKS:
        c = cfg['checks'][ck]
        if c['level'] == 'off' or (twin and ck not in TWIN_CHECKS) or (layer and ck not in LAYER_CHECKS):
            continue
        why = exempt(sh.name, ck, cfg, tags)
        if why:
            out.append(R(ck, 'SKIP', None, '', f'exempt: {why}'))
            continue
        s_, M_ = (lit, ML) if ck in LIT_CHECKS else (sh, M)
        if ck == 'size':
            r = ck_size(sh, M, c, tags, cfg)
        elif ck == 'readability':
            r = ck_readability(s_, M_, c, tags, boss)
        else:
            r = globals()[f'ck_{ck}'](s_, M_, c, tags)
        if s_ is not sh:
            r['note'] = (r['note'] + '; ' if r['note'] else '') + 'with its light layer'
        if r['status'] == 'FAIL' and c['level'] == 'warn':
            r['status'] = 'WARN'
        r['cite'] = c['cite']
        r['rule'] = c['rule']
        out.append(r)
    st = 'FAIL' if any(r['status'] == 'FAIL' for r in out) else 'PASS'
    light = (f'the light layer of {layer}: its light, contrast and impact are judged in {layer}\'s composite; by itself only '
             f'{",".join(sorted(LAYER_CHECKS))}' if layer else
             f'its light layer {sh.glow.name} added for {",".join(sorted(LIT_CHECKS))} (and the impact gate)' if lit is not sh
             else sh.glow_note)
    return dict(sheet=sh.name, path=str(sh.path), status=st, tags=tags, tag_source=tsrc, rows=sh.src, frames=sh.n,
                size=[sh.fw, sh.fh], density=sh.d, peak=M.peak, drawn=M.drawn, checks=out, light=light)


def collect(paths):
    out = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            pngs = sorted(p.glob('*.png'))
            names = {q.stem for q in pngs}
            for q in pngs:
                out.append(q)
        elif p.exists():
            out.append(p)
        else:
            print(f'not found: {p}')
    return out


def load_sheet(path, overrides=None):
    row, src = find_row(path, path.stem, overrides)
    if row is None:
        return None, src
    try:
        sh = Sheet(path, row, src)
    except ValueError as ex:
        return None, str(ex)
    lb = layer_base(sh.name)
    if lb:                                     # a light layer drawn over its sheet (beside it, or in the repo manifest)
        b = next((q for q in (path.parent / f'{lb}.png', path.parent.parent / lb / f'{lb}.png') if q.exists()), None)
        man = (find_row(b, lb)[0] or {}).get('man') if b is not None else repo_rows().get(lb, {}).get('man')
        if man and tuple(man) == (sh.n, sh.fw, sh.fh, sh.d):
            sh.layer_of = lb
        return sh, ''
    g = glow_beside(path, sh.name)
    if g is not None:
        gsh, _ = load_sheet(g, overrides)
        attach_glow(sh, gsh)
    return sh, ''


def fmt_val(v):
    if isinstance(v, dict):
        return ' '.join(f'{k}={x}' for k, x in v.items())
    return '-' if v is None else str(v)


def print_report(rep, quiet=False):
    print(f'{rep["status"]}  {rep["sheet"]}  [{",".join(rep["tags"])}]  {rep["frames"]}f {rep["size"][0]}x{rep["size"][1]} '
          f'd{rep["density"]}  peak {rep["peak"]}  rows: {rep["rows"]}')
    if rep.get('light'):
        print(f'   light: {rep["light"]}')
    for r in rep['checks']:
        if quiet and r['status'] in ('PASS', 'SKIP'):
            continue
        print(f'   {r["status"]:<4} {r.get("rule", ""):<11} {r["check"]:<11} {fmt_val(r["value"]):<34} ({r["threshold"]})  {r["note"]}')
        if r['status'] == 'FAIL' and not quiet:
            print(f'        rule: {r.get("cite", "")}')


def crop(rep, sh, outdir, scale=3):
    """One annotated crop per FAIL: the frame at x scale on a checker, the box in red, the check and its number."""
    from PIL import ImageDraw
    outdir.mkdir(parents=True, exist_ok=True)
    made = []
    for r in rep['checks']:
        if r['status'] != 'FAIL' or not r.get('where') or r['where'].get('frame') is None:
            continue
        fi = r['where']['frame']
        f = sh.frames[fi]
        h, w = f.shape[:2]
        bg = np.full((h, w, 3), 70, np.uint8)
        bg[((np.indices((h, w)) // 4).sum(0) % 2) == 1] = 90
        a = f[..., 3:4] / 255.0
        im = (f[..., :3] * a + bg * (1 - a)).astype(np.uint8)
        img = Image.fromarray(im).resize((w * scale, h * scale), Image.NEAREST)
        pad = 28
        canvas = Image.new('RGB', (max(img.width, 360), img.height + pad), (24, 24, 28))
        canvas.paste(img, (0, pad))
        dr = ImageDraw.Draw(canvas)
        bb = r['where'].get('bbox')
        if bb:
            x0, y0, x1, y1 = bb
            dr.rectangle([x0 * scale - 2, y0 * scale - 2 + pad, x1 * scale + 1, y1 * scale + 1 + pad], outline=(255, 40, 40), width=2)
        dr.text((4, 2), f'{sh.name} f{fi}  {r["check"]} FAIL  {fmt_val(r["value"])}'[:90], fill=(255, 220, 220))
        dr.text((4, 14), f'({r["threshold"]})'[:90], fill=(200, 200, 200))
        p = outdir / f'{sh.name}__{r["check"]}.png'
        canvas.save(p)
        made.append(str(p))
    return made


def run_paths(paths, cfg, cli_tags=None, boss=None, overrides=None, quiet=False, crops=None, skip_twins_with_base=True):
    reps = []
    files = collect(paths)
    names = {f.stem for f in files}
    specs = spec_tags()
    for f in files:
        if skip_twins_with_base and is_twin(f.stem) and base_name(f.stem) in names and f.stem.endswith('_fine'):
            continue
        sh, err = load_sheet(f, overrides)
        if sh is None:
            print(f'SKIP  {f.stem}: {err}')
            continue
        rep = judge(sh, cfg, cli_tags, boss, specs)
        if crops:
            rep['crops'] = crop(rep, sh, Path(crops))
        print_report(rep, quiet)
        reps.append(rep)
    return reps


# ---------------------------------------------------------------- verify mode

def git(*a):
    return subprocess.run(['git', '-C', str(ROOT)] + list(a), capture_output=True).stdout


def cache_path():
    wt = git('config', 'sb.wtroot').decode().strip()
    base = Path(wt or '<wtroot>') / 'out'
    return (base if base.is_dir() else ROOT / 'tools' / 'hd' / '.cache') / 'fx_qa_gate.json'


def code_key():
    return hashlib.sha1(Path(__file__).read_bytes() + DATA.read_bytes()).hexdigest()


_SHARED_KEY = None


def sheet_key(name, cfg):
    """the cache key part of the code and data for one sheet (lane fx-core K0): check.py, the shared rows of data/fx_qa.txt
    (checks, bands, classes, composite, tag: exempts) and only the tag / exempt / arch / life rows that match this sheet, so a lane
    adding a row for one sheet does not send `--all` through all ~1400 sheets again (the impact rows are compare.py's)"""
    global _SHARED_KEY
    if _SHARED_KEY is None:
        shared = {k: cfg[k] for k in ('checks', 'bands', 'classes', 'gate', 'duck') if k in cfg}
        shared['composite'] = cfg.get('composite')
        shared['tagex'] = [e for e in cfg['exempt'] if e[0].startswith('tag:')]
        _SHARED_KEY = hashlib.sha1(Path(__file__).read_bytes() + json.dumps(shared, sort_keys=True, default=str).encode()).hexdigest()
    b = base_name(name)
    own = [e for e in cfg['exempt'] if not e[0].startswith('tag:') and fnmatch.fnmatchcase(b, e[0])]
    lb = layer_base(name)
    own += [('arch', arch_of(n, cfg)) for n in {name, lb} if n]
    own += [l for l in cfg['life'] if fnmatch.fnmatchcase(b, l[0])]
    own += [('tag', next((t for g, t in cfg['tags'] if fnmatch.fnmatchcase(b, g)), None))]     # the first tag row it matches
    return hashlib.sha1((_SHARED_KEY + json.dumps(own, default=str)).encode()).hexdigest()


def changed(base='origin/main'):
    """The verify step: fx sheets (data/fx_qa.txt gate globs) this branch changed since its merge base with BASE, by png or by
    their manifest / fx_holds / fx_motion rows. New sheets must pass; changed ones may not add a FAIL the base version did not
    have. A cache shared by the worktrees re-judges only what changed (key: png bytes + rows + this file + data/fx_qa.txt)."""
    import os
    import tempfile
    cfg = load_cfg()
    mb = git('merge-base', 'HEAD', base).decode().strip()
    if not mb:
        print(f'fx-qa gate: no merge base with {base}: skipped')
        return 0
    names = set()
    for ln in git('diff', '--name-only', mb, '--', 'assets/sprites').decode().splitlines():
        if ln.endswith('.png'):            # each changed stem judged under its own name (a twin by the twin rules), and its base
            names |= {Path(ln).stem, base_name(Path(ln).stem)}     # (lane fx-core K0: a changed _hi was folded into its base)
    for f in ('assets/sprites/manifest.txt', 'data/fx_holds.txt', 'data/fx_motion.txt'):
        old = parse_rows(git('show', f'{mb}:{f}').decode('utf-8', 'replace'))
        p = ROOT / f
        new = parse_rows(p.read_text(encoding='utf-8')) if p.exists() else {}
        for k in set(old) | set(new):
            if old.get(k) != new.get(k):
                names |= {k, base_name(k)}
    names |= {layer_base(n) for n in names if layer_base(n)}     # a changed light layer: its sheet's composite changed too
    names = sorted(n for n in names if any(fnmatch.fnmatchcase(n, g) for g in cfg['gate']) and (SPR / f'{n}.png').exists())
    if not names:
        print('fx-qa gate OK: no fx sheet changed')
        return 0
    try:
        cache = json.loads(cache_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        cache = {}
    ck = code_key()
    base_rows = {}
    for f in ('assets/sprites/manifest.txt', 'data/fx_holds.txt'):
        for k, v in parse_rows(git('show', f'{mb}:{f}').decode('utf-8', 'replace')).items():
            base_rows.setdefault(k, {}).update(v)
    base_motion = parse_rows(git('show', f'{mb}:data/fx_motion.txt').decode('utf-8', 'replace'))
    bad, lines = [], []
    tmp = Path(tempfile.mkdtemp(prefix='fxqa_'))
    for n in names:
        sh, err = load_sheet(SPR / f'{n}.png')
        if sh is None:
            lines.append(f'{n}: not judged ({err})')
            continue
        key = hashlib.sha1((sh.key() + ck).encode()).hexdigest()
        rep = cache.get(n, {}).get(key) if isinstance(cache.get(n), dict) else None
        if rep is None:
            rep = judge(sh, cfg)
            cache[n] = {key: rep}
        now = {r['check'] for r in rep['checks'] if r['status'] == 'FAIL'}
        old_png = git('show', f'{mb}:assets/sprites/{n}.png')
        was = None
        if old_png and n in base_rows and 'man' in base_rows[n]:
            q = tmp / f'{n}.png'
            q.write_bytes(old_png)
            row = dict(base_rows[n])
            row['motion'] = base_motion.get(n, {}).get('motion', {})
            row['emit'] = base_motion.get(n, {}).get('emit', [])
            try:
                osh = Sheet(q, row, 'base')
                if layer_base(n) and 'man' in base_rows.get(layer_base(n), {}) and tuple(base_rows[layer_base(n)]['man']) == \
                        (osh.n, osh.fw, osh.fh, osh.d):
                    osh.layer_of = layer_base(n)
                else:
                    attach_glow(osh, glow_at_rev(n, mb, base_rows, tmp))
                okey = 'base:' + hashlib.sha1((osh.key() + ck).encode()).hexdigest()
                orep = cache.get(n + '@base', {}).get(okey) if isinstance(cache.get(n + '@base'), dict) else None
                if orep is None:
                    orep = judge(osh, cfg)
                    cache[n + '@base'] = {okey: orep}
                was = {r['check'] for r in orep['checks'] if r['status'] == 'FAIL'}
            except ValueError:
                was = None
        new_fail = sorted(now - was) if was is not None else sorted(now)
        tag = 'new' if was is None else 'changed'
        if new_fail:
            bad.append(n)
            det = '; '.join(f'{r["check"]} {fmt_val(r["value"])} ({r["threshold"]})' for r in rep['checks'] if r['check'] in new_fail)
            lines.append(f'{n} ({tag}): FAIL {det}')
        else:
            lines.append(f'{n} ({tag}): ok' + (f' (old fails kept: {",".join(sorted(now))})' if now else ''))
    cp = cache_path()
    cp.parent.mkdir(parents=True, exist_ok=True)
    t = cp.with_suffix(f'.{os.getpid()}.tmp')
    t.write_text(json.dumps(cache), encoding='utf-8')
    os.replace(t, cp)
    for ln in lines:
        print(ln)
    if bad:
        print(f'fx-qa gate FAIL: {len(bad)} of {len(names)} changed fx sheets add a FAIL (python tools/fx_qa/check.py '
              f'assets/sprites/{bad[0]}.png): ' + ', '.join(bad[:12]))
        return 1
    print(f'fx-qa gate OK: {len(names)} changed fx sheets, no new FAIL')
    return 0


# ---------------------------------------------------------------- baseline mode (lane fx-core K0, audit 2026-11-22 3.1)
# `--changed` judged only the sheets a branch touched, so a sheet older than a check was never judged again: 31 live player sheets
# failed on main and nothing said so. `--all` judges EVERY gated sheet in assets/sprites under its own stem (twins `_hi`/`_fine`,
# size copies `_xNN` and light layers `_glow` by their own rules; `--changed` folded a twin into its base name), against the known
# fails in data/fx_qa_baseline.txt. Like tools/standards/baseline_*.txt it only shrinks: a FAIL that is not in it fails the gate,
# a line its merge-base version did not have fails the gate (nobody adds to it by hand), and a line whose sheet now passes is
# printed for removal (`--all --shrink` removes them). The selftest's one-blow check (src/OneBlowTests.cs) reads the same file.
BASELINE = ROOT / 'data' / 'fx_qa_baseline.txt'
# Ash King's known FAILs (data/fx_qa_ashking_known.txt: Ash King sheets only, each with the owner-exclusion reason, director approval for
# new rows): the baseline's merge-base rule (nobody adds to it) does not apply, and --shrink never rewrites this file
SURFACED = ROOT / 'data' / 'fx_qa_ashking_known.txt'
ASHKING_REASON = 'owner Ash King FX exclusion'


def ashking_known_problems(text):
    """rows of data/fx_qa_ashking_known.txt that break its rule: the file holds Ash King sheets (gk_ash*, gk_th*) only, each row with a
    reason comment citing the owner's Ash King FX exclusion; it must not absorb another boss's FAILs"""
    bad = []
    for ln in text.splitlines():
        body, _, why = ln.partition('#')
        p = body.split()
        if not p:
            continue
        if not re.match(r'^gk_(ash|th)', p[0]):
            bad.append(f'{p[0]}: not an Ash King sheet (gk_ash*/gk_th*)')
        elif ASHKING_REASON not in why:
            bad.append(f'{p[0]}: the row lacks its `# {ASHKING_REASON}` reason')
    return bad


def read_baseline(text):
    """{sheet: {check, ...}} from the baseline's `SHEET CHECK[,CHECK..]` lines"""
    out = {}
    for ln in text.splitlines():
        p = ln.split('#')[0].split()
        if len(p) >= 2:
            out.setdefault(p[0], set()).update(c for c in p[1].split(',') if c)
    return out


BASELINE_HEAD = """# FX gate baseline (tools/fx_qa/check.py --all; lane fx-core K0, docs/audit/2026-11-22/skills-fx.md 3.1). The known FAILs of the
# shipped fx sheets when every sheet was first judged (2026-11-22), not only the changed ones. It only shrinks:
#   - a FAIL not listed here fails verify (a new sheet, a new defect on an old one)
#   - a line its merge-base version did not have fails verify: nobody adds to it by hand
#   - a line whose sheet now passes that check is printed for removal: `python tools/fx_qa/check.py --all --shrink`
# Read by tools/fx_qa/check.py (--all, verify) and src/OneBlowTests.cs (a Q's layers may not draw a sheet listed here).
#   SHEET CHECK[,CHECK..]
"""


def write_baseline(fails):
    lines = [f'{n} {",".join(sorted(c))}' for n, c in sorted(fails.items()) if c]
    BASELINE.write_text(BASELINE_HEAD + '\n'.join(lines) + '\n', encoding='utf-8')


def gated_stems(cfg):
    return sorted(p.stem for p in SPR.glob('*.png') if any(fnmatch.fnmatchcase(p.stem, g) for g in cfg['gate']))


def judge_all(cfg, names=None, quiet=True):
    """{stem: (status, {FAIL checks}, report)} for every gated sheet, through the shared cache (only a changed png, row, check.py or
    data/fx_qa.txt is judged again)"""
    import os
    try:
        cache = json.loads(cache_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        cache = {}
    out, new = {}, 0
    for n in names or gated_stems(cfg):
        sh, err = load_sheet(SPR / f'{n}.png')
        if sh is None:
            out[n] = ('SKIP', set(), err)
            continue
        key = 'all:' + hashlib.sha1((sh.key() + sheet_key(n, cfg)).encode()).hexdigest()
        rep = cache.get(n, {}).get(key) if isinstance(cache.get(n), dict) else None
        if rep is None:
            rep = judge(sh, cfg)
            cache[n] = {key: rep}
            new += 1
        out[n] = (rep['status'], {r['check'] for r in rep['checks'] if r['status'] == 'FAIL'}, rep)
    if new:
        cp = cache_path()
        cp.parent.mkdir(parents=True, exist_ok=True)
        t = cp.with_suffix(f'.{os.getpid()}.tmp')
        t.write_text(json.dumps(cache), encoding='utf-8')
        os.replace(t, cp)
    if not quiet:
        print(f'judged {len(out)} sheets ({new} not in the cache)')
    return out


def all_sheets(base='origin/main', write=False, shrink=False):
    cfg = load_cfg()
    res = judge_all(cfg, quiet=False)
    fails = {n: f for n, (s, f, _) in res.items() if f}
    if write:                                  # the first baseline (or a rebuild the director ordered): every FAIL now
        write_baseline(fails)
        print(f'fx-qa baseline written: {len(fails)} sheets, {sum(len(f) for f in fails.values())} FAILs -> {BASELINE.relative_to(ROOT)}')
        return 0
    have = read_baseline(BASELINE.read_text(encoding='utf-8')) if BASELINE.exists() else {}
    main_have = {n: set(c) for n, c in have.items()}
    ak_text = SURFACED.read_text(encoding='utf-8') if SURFACED.exists() else ''
    for n, c in read_baseline(ak_text).items():
        have.setdefault(n, set()).update(c)
    ak_bad = ashking_known_problems(ak_text)
    for b in ak_bad:
        print(f'{SURFACED.name}: {b}')
    new = {n: f - have.get(n, set()) for n, f in fails.items() if f - have.get(n, set())}
    stale = {n: c - fails.get(n, set()) for n, c in have.items() if c - fails.get(n, set())}
    mb = git('merge-base', 'HEAD', base).decode().strip()
    grown = {}
    if mb:
        old = git('show', f'{mb}:{BASELINE.relative_to(ROOT).as_posix()}')
        if old:
            was = read_baseline(old.decode('utf-8', 'replace'))
            grown = {n: c - was.get(n, set()) for n, c in main_have.items() if c - was.get(n, set())}
    for n, f in sorted(new.items()):
        rep = res[n][2]
        det = '; '.join(f'{r["check"]} {fmt_val(r["value"])} ({r["threshold"]})' for r in rep['checks'] if r['check'] in f)
        print(f'{n}: FAIL {det}')
    for n, c in sorted(grown.items()):
        print(f'{n}: baseline line added ({",".join(sorted(c))}): the baseline only shrinks (fix the sheet instead)')
    if stale:
        print(f'{len(stale)} baseline lines now pass: ' + ', '.join(f'{n} {",".join(sorted(c))}' for n, c in sorted(stale.items())[:20])
              + (' ...' if len(stale) > 20 else '') + ('' if shrink else '  (remove: python tools/fx_qa/check.py --all --shrink)'))
        if shrink:
            write_baseline({n: c - stale.get(n, set()) for n, c in main_have.items()})
            print(f'fx-qa baseline shrunk by {sum(len(c) for c in stale.values())} lines')
    known = sum(len(f & have.get(n, set())) for n, f in fails.items())
    if new or grown or ak_bad:
        print(f'fx-qa all FAIL: {len(new)} sheets with a FAIL outside the baseline, {len(grown)} added baseline lines, {len(ak_bad)} bad '
              f'{SURFACED.name} rows' + (f' (python tools/fx_qa/check.py assets/sprites/{next(iter(sorted(new or grown)))}.png)' if new or grown else ''))
        return 1
    print(f'fx-qa all OK: {len(res)} sheets judged, {len(fails)} with known FAILs ({known} in the baseline), none new')
    return 0


# ---------------------------------------------------------------- self-test

def selftest():
    import tempfile
    cfg = load_cfg()
    tmp = Path(tempfile.mkdtemp(prefix='fxqa_st_'))

    def sheet(frames, holds, name='fx_test', tag='burst', motion=None):
        h, w = frames[0].shape[:2]
        im = np.concatenate(frames, 1)
        Image.fromarray(im).save(tmp / f'{name}.png')
        (tmp / 'rows.txt').write_text(f'{name} {len(frames)} {w} {h}\n#hold {name} {len(frames)} impact 0 ' + ' '.join(map(str, holds))
                                      + f'\n#tag {name} {tag}\n' + (f'motion {name} {motion}\n' if motion else ''), encoding='utf-8')
        sh, err = load_sheet(tmp / f'{name}.png')
        assert sh, err
        return {r['check']: r for r in judge(sh, cfg, specs={})['checks']}

    def disc(r, col, size=64, edge=None, cx=None):
        f = np.zeros((size, size, 4), np.uint8)
        yy, xx = np.indices((size, size))
        cx = size // 2 if cx is None else cx
        m = (yy - size // 2) ** 2 + (xx - cx) ** 2 <= r * r
        f[m] = (*col, 255)
        if edge is not None:
            e = edge_of(m)
            f[e] = (*edge, 255)
        return f

    # a smooth shrinking ramp disc: fps, pop-off, clip, rim pass
    ramp = [(250, 200, 120), (220, 140, 60), (160, 80, 30)]
    fr = []
    for i in range(16):
        r = max(1, 26 - i * 1.6)
        f = disc(r, ramp[0], edge=(110, 40, 20))
        inner = disc(max(1, r - 4), ramp[1])
        f[inner[..., 3] > 0] = inner[inner[..., 3] > 0]
        fr.append(f)
    fr[-1][:] = 0
    res = sheet(fr, [33] * 16)
    assert res['fps']['status'] == 'PASS' and res['clip']['status'] == 'PASS', res['fps']
    assert res['rim']['status'] == 'PASS', res['rim']
    assert res['popoff']['status'] == 'PASS', res['popoff']
    # tele (a boss piece over a danger decal): the same small ramp disc passes; a white flash, a light flat plate or a cover of
    # the whole canvas fails; an empty gap frame's long hold is no fps fault
    small = [disc(max(1, 14 - i), ramp[1], edge=(110, 40, 20)) for i in range(8)]
    assert sheet(small, [33] * 8, tag='boss,tele')['tele']['status'] == 'PASS'
    white = [disc(14, (250, 250, 248), edge=(110, 40, 20)) for _ in range(8)]
    assert sheet(white, [33] * 8, tag='boss,tele')['tele']['status'] == 'FAIL'
    plate = [disc(24, (230, 190, 120)) for _ in range(8)]
    assert sheet(plate, [33] * 8, tag='boss,tele')['tele']['status'] == 'FAIL'
    assert sheet(plate, [33] * 8, tag='boss')['tele']['status'] == 'PASS'
    full = [disc(46, ramp[2]) for _ in range(8)]
    assert sheet(full, [33] * 8, tag='boss,tele')['tele']['status'] == 'FAIL'
    gap = small[:7] + [np.zeros_like(small[0])]
    assert sheet(gap, [33] * 7 + [2200])['fps']['status'] == 'PASS'
    # choppy holds fail fps; a swing tag needs 60 fps
    assert sheet(fr, [80] * 16)['fps']['status'] == 'FAIL'
    assert sheet(fr, [33] * 16, tag='swing')['fps']['status'] == 'FAIL'
    # vanishing in one frame: pop-off; motion tail=4 cuts it at frame 3
    pop = [disc(26, ramp[0], edge=(110, 40, 20)) for _ in range(6)] + [np.zeros_like(fr[0])]
    assert sheet(pop, [33] * 7)['popoff']['status'] == 'FAIL'
    assert sheet(fr, [33] * 16, motion='tail=4')['popoff']['status'] == 'FAIL'
    # black rim
    blk = [disc(max(1, 26 - i * 1.6), (60, 120, 230), edge=(12, 10, 14)) for i in range(16)]
    blk[-1][:] = 0
    assert sheet(blk, [33] * 16)['rim']['status'] == 'FAIL'
    # clipping: a disc bigger than its canvas
    assert sheet([disc(40, ramp[0])] * 3, [33] * 3)['clip']['status'] == 'FAIL'
    # a flat sticker disc
    st = sheet([disc(20, (255, 150, 210))] * 3, [33] * 3)
    assert st['sticker']['status'] == 'FAIL', st['sticker']
    # translucent halo on an ordinary hit, allowed on light
    halo = [disc(26, (255, 240, 200)) for _ in range(3)]
    for f in halo:
        f[..., 3][f[..., 3] > 0] = 120
    assert sheet(halo, [33] * 3)['bloom']['status'] == 'FAIL'
    # engine shards ship with a kit sheet
    (tmp / 'rows.txt').write_text('fx_test 3 64 64\nemit fx_test shard2 n=4\n', encoding='utf-8')
    Image.fromarray(np.concatenate([fr[0], fr[1], fr[2]], 1)).save(tmp / 'fx_test.png')
    sh, _ = load_sheet(tmp / 'fx_test.png')
    assert {r['check']: r for r in judge(sh, cfg, specs={})['checks']}['shards']['status'] == 'FAIL'
    # diedown (skill v2): fire is a fire ramp's flame step, not a hue. Ten 2x2 pieces that go out at once fail in fire
    # (style D `fire`), pass in 현무's earth (data/boss_fx_looks.txt Turtle main: #c88368 sits in the old fire hue band);
    # one piece of slack on a small count; a pale core across a flame tongue does not split it
    def pieces(n, col, size=64, shade=None, w=3):
        f = np.zeros((size, size, 4), np.uint8)
        for k in range(n):
            y, x = 6 + (k // 5) * 12, 6 + (k % 5) * 12
            f[y:y + w, x:x + w] = (*col, 255)
            if shade:
                f[y + w - 1, x:x + w] = (*shade, 255)
        return f
    fire_hot, fire_dim, earth, basalt = (240, 138, 44), (196, 68, 28), (200, 131, 104), (89, 53, 53)
    big = disc(20, fire_dim)
    out = [big] + [pieces(10, fire_hot, shade=fire_dim)] * 3 + [pieces(2, fire_hot, shade=fire_dim)] + [np.zeros_like(big)] * 3
    assert sheet(out, [33] * 8)['diedown']['status'] == 'FAIL'
    out = [disc(20, basalt)] + [pieces(10, earth, shade=basalt)] * 3 + [pieces(2, earth, shade=basalt)] + [np.zeros_like(big)] * 3
    assert sheet(out, [33] * 8)['diedown']['status'] == 'PASS'
    slow = [big] + [pieces(n, fire_hot, w=2) for n in (6, 6, 3, 1, 0, 0, 0)]      # embers under min_area: the count rules
    assert sheet(slow, [33] * 8)['diedown']['status'] == 'PASS'          # 6 -> 3: 50 % of a small peak, within 0.4 x 6 + 1
    slow = [big] + [pieces(n, fire_hot, w=2) for n in (9, 9, 4, 1, 0, 0, 0)]
    assert sheet(slow, [33] * 8)['diedown']['status'] == 'FAIL'          # 9 -> 4: over 0.4 x 9 + 1
    tongue = np.zeros((64, 64, 4), np.uint8)
    tongue[10:40, 20:26] = (*fire_hot, 255)
    tongue[24:27, 20:26] = (255, 250, 236, 255)                           # a white-hot band across the tongue (on no ramp)
    sh_t = None
    Image.fromarray(np.concatenate([tongue, tongue], 1)).save(tmp / 'fx_tongue.png')
    (tmp / 'rows.txt').write_text('fx_tongue 2 64 64\n#hold fx_tongue 2 impact 0 33 33\n#tag fx_tongue burst\n', encoding='utf-8')
    sh_t, _ = load_sheet(tmp / 'fx_tongue.png')
    Mt = Measures(sh_t)
    assert fire_pieces(sh_t, Mt, cfg['checks']['diedown'], 0)[0] == 1, 'a white-hot core split one flame'
    # skill v4 archetype checks on synthetic sheets (cfg arch rows name them): strike (v4.2) below; a cyan body fails bolthue; a cream floor and a flat bright floor oval fail floorflash, a
    # ragged flash that falls off into its rim passes; a mist that ends as one round ball fails tailshape, a torn one passes
    cfg['arch'] = [('fx_v4bolt*', 'lightning', ''), ('fx_v4mist*', 'mist', '')] + cfg['arch']

    def v4sheet(frames, name, loop):
        h, w = frames[0].shape[:2]
        Image.fromarray(np.concatenate(frames, 1)).save(tmp / f'{name}.png')
        (tmp / 'rows.txt').write_text(f'{name} {len(frames)} {w} {h}\n#hold {name} {len(frames)} {"loop" if loop else "impact 0"} '
                                      + ' '.join(['33'] * len(frames)) + f'\n#tag {name} boss\n', encoding='utf-8')
        sh, err = load_sheet(tmp / f'{name}.png')
        assert sh, err
        return {r['check']: r for r in judge(sh, cfg, specs={})['checks']}

    def bolt(frac=1.0, core=(250, 248, 255), glow=(188, 179, 247), floor=None, size=(48, 96), seed=0):
        H, Wd = size[1], size[0]
        f = np.zeros((H, Wd, 4), np.uint8)
        rng = np.random.default_rng(seed)
        x, end = Wd // 2, int(4 + (H - 12) * frac)
        for y in range(4, end):
            if y % 7 == 0:
                x = int(np.clip(x + rng.choice([-3, 3]), 8, Wd - 9))
            f[y, x - 2:x + 3] = (*glow, 255)
            f[y, x - 3] = f[y, x + 3] = (100, 87, 196, 255)
            f[y, x - 1:x + 2] = (*core, 255)
        if floor is not None:
            yy, xx = np.indices((H, Wd))
            m = ((yy - (end - 2)) / 4.0) ** 2 + ((xx - x) / 16.0) ** 2 <= 1
            f[m] = (*floor, 255)
            f[end - 6:end, x - 1:x + 2] = (*core, 255)
        return f

    # strike (v4.2): a sustained bolt loop that stays lit and keeps changing passes; the same with a dark gap frame or a dim/bright
    # beat (the v4 rule's pass) blinks and fails; a frozen bolt fails; a one-shot with one flash passes, a strobe fails
    stand = [bolt(seed=k) for k in range(8)]
    r = v4sheet(stand, 'fx_v4bolt_stand', True)
    assert r['strike']['status'] == 'PASS' and r['bolthue']['status'] == 'PASS', (r['strike'], r['bolthue'])
    beat = [bolt(0.3, seed=1), bolt(0.6, seed=1), bolt(seed=1), bolt(seed=1, core=(188, 179, 247)), bolt(seed=1),
            bolt(0.0, seed=2), bolt(0.4, seed=2), bolt(seed=2)]
    beat[5][:] = 0
    assert v4sheet(beat, 'fx_v4bolt_beat', True)['strike']['status'] == 'FAIL'
    assert v4sheet([bolt(seed=3)] * 8, 'fx_v4bolt_frozen', True)['strike']['status'] == 'FAIL'
    dim = lambda f, k: np.where(f[..., 3:4] > 0, (f.astype(float) * [k, k, k, 1]).astype(np.uint8), f)  # noqa: E731
    one = [bolt(0.3, seed=4), bolt(seed=4), dim(bolt(seed=4), 0.85), dim(bolt(seed=4), 0.7), dim(bolt(0.5, seed=4), 0.6),
           np.zeros_like(stand[0])]
    assert v4sheet(one, 'fx_v4bolt_one', False)['strike']['status'] == 'PASS'
    strobe = [bolt(seed=5), dim(bolt(seed=5), 0.3), bolt(seed=5), dim(bolt(seed=5), 0.3), bolt(seed=5), np.zeros_like(stand[0])]
    assert v4sheet(strobe, 'fx_v4bolt_strobe', False)['strike']['status'] == 'FAIL'
    assert v4sheet([bolt(seed=k, floor=(221, 213, 202)) for k in range(4)], 'fx_v4bolt_cream', False)['floorflash']['status'] == 'FAIL'
    assert v4sheet([bolt(seed=k, floor=(198, 186, 220)) for k in range(4)], 'fx_v4bolt_oval', False)['floorflash']['status'] == 'FAIL'
    ragged = []
    for k in range(4):
        f = bolt(seed=k, floor=(100, 87, 196))                  # the flash falls off into its own violet rim ...
        yy, xx = np.indices(f.shape[:2])
        ys, xs = np.nonzero(f[..., 3] > 0)
        cy, cx = ys.max() - 2, int(np.median(xs[ys >= ys.max() - 6]))
        f[((yy - cy) / 3.0) ** 2 + ((xx - cx) / 13.0) ** 2 <= 1] = (188, 179, 247, 255)    # ... round a pale glow
        g = bolt(seed=k)
        f[g[..., 3] > 0] = g[g[..., 3] > 0]
        ragged.append(f)
    assert v4sheet(ragged, 'fx_v4bolt_ragged', False)['floorflash']['status'] == 'PASS'
    grey = (150, 150, 170)
    torn = [disc(22, grey, edge=(60, 60, 80))] * 4 + [pieces(n, grey, w=4) for n in (9, 7, 5, 3)]
    ball = [disc(22, grey, edge=(60, 60, 80))] * 4 + [disc(r, grey, edge=(60, 60, 80)) for r in (12, 10, 8, 6)]
    assert v4sheet(torn, 'fx_v4mist_torn', False)['tailshape']['status'] == 'PASS'
    assert v4sheet(ball, 'fx_v4mist_ball', False)['tailshape']['status'] == 'FAIL'
    assert v4sheet(ball, 'fx_v4other_ball', False)['tailshape']['status'] == 'SKIP'      # no arch: not judged
    # skill v4.3: a light layer `<sheet>_glow` (additive, same frames and canvas) is added for the light checks. A one-shot bolt
    # whose art stays steady passes strike alone; with a light layer that blinks on and off it strobes as the player sees it
    from scipy import ndimage as nd_

    def lsheet(frames, gframes, name):
        h, w = frames[0].shape[:2]
        g = glow_name(name)
        Image.fromarray(np.concatenate(frames, 1)).save(tmp / f'{name}.png')
        Image.fromarray(np.concatenate(gframes, 1)).save(tmp / f'{g}.png')
        hold = lambda k: 'impact 0 ' + ' '.join(['33'] * k)  # noqa: E731
        (tmp / 'rows.txt').write_text(f'{name} {len(frames)} {w} {h}\n#hold {name} {len(frames)} {hold(len(frames))}\n#tag {name} boss\n'
                                      f'{g} {len(gframes)} {w} {h}\n#hold {g} {len(gframes)} {hold(len(gframes))}\n#tag {g} boss\n',
                                      encoding='utf-8')
        sh, err = load_sheet(tmp / f'{name}.png')
        gs, err2 = load_sheet(tmp / f'{g}.png')
        assert sh and gs, (err, err2)
        return sh, gs
    art = bolt(seed=6)
    halo = np.zeros_like(art)
    halo[nd_.binary_dilation(art[..., 3] > 0, iterations=3) & (art[..., 3] == 0)] = (140, 140, 170, 255)
    halo[art[..., 3] > 0] = (60, 60, 80, 255)
    blank = np.zeros_like(art)
    sh, gs = lsheet([art] * 5 + [blank], [halo, blank, halo, blank, halo, blank], 'fx_v4bolt_lit')
    assert sh.glow is not None and sh.glow.name == 'fx_v4bolt_lit_glow' and gs.layer_of == 'fx_v4bolt_lit', (sh.glow, gs.layer_of)
    L = lit_sheet(sh)
    op, only = art[..., 3] > 0, L.glow_only[0]
    floor, _ = composite_cfg()
    assert (L.frames[0][op, :3] == np.clip(art[op, :3].astype(int) + (60, 60, 80), 0, 255)).all()      # art + its light
    assert only.any() and (L.frames[0][only, :3] == np.clip(floor + (140, 140, 170), 0, 255)).all()    # light on the floor
    assert not L.glow_only[1].any() and (L.frames[1] == art).all()                                     # no light: the art
    rep = judge(sh, cfg, specs={})
    lr = {r['check']: r for r in rep['checks']}
    assert lr['strike']['status'] == 'FAIL' and 'light layer' in rep['light'], (lr['strike'], rep['light'])
    assert lr['bolthue']['status'] == 'PASS'                                                           # the art's hue: no light
    sh.glow, sh._lit = None, None
    assert {r['check']: r for r in judge(sh, cfg, specs={})['checks']}['strike']['status'] == 'PASS'   # the art alone: one hit
    gl = judge(gs, cfg, specs={})
    assert {r['check'] for r in gl['checks']} <= LAYER_CHECKS and 'light layer of fx_v4bolt_lit' in gl['light'], gl['light']
    sh, gs = lsheet([art] * 6, [halo] * 4, 'fx_v4bolt_mis')                  # not a twin (4 frames for 6): judged without it
    assert sh.glow is None and 'not a twin' in sh.glow_note and gs.layer_of is None, sh.glow_note
    assert layer_base('gk_x_glow_hi') == 'gk_x_hi' and glow_name('gk_x_hi') == 'gk_x_glow_hi' and layer_base('gk_x') is None
    # rows parsing: the three holds forms
    p = parse_rows('a 3 impact 1 10 20 30\nb 2 loop 5 5\nc 2 0 once 7,8\n#hold d 2 impact 0 loop 1 2\nx 3 8 8\ny 2 8 8 2\n')
    assert p['a']['holds'] == (3, 1, False, [10, 20, 30]) and p['b']['holds'] == (2, 0, True, [5, 5])
    assert p['c']['holds'] == (2, 0, False, [7, 8]) and p['d']['holds'] == (2, 0, True, [1, 2])
    assert p['x']['man'] == (3, 8, 8, 1) and p['y']['man'] == (2, 8, 8, 2)
    print('fx_qa selftest OK')
    return 0


# ---------------------------------------------------------------- main

def main(argv):
    if argv and argv[0] == 'compare':          # the impact gate: tools/fx_qa/compare.py (old vs new, and the absolute bar)
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import compare
        return compare.main(argv[1:])
    if '--selftest' in argv:
        return selftest()
    if '--all' in argv:
        i = argv.index('--all')
        base = argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith('-') else 'origin/main'
        return all_sheets(base, write='--write-baseline' in argv, shrink='--shrink' in argv)
    if '--changed' in argv:
        i = argv.index('--changed')
        base = argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith('-') else 'origin/main'
        return changed(base)
    opt = lambda k: argv[argv.index(k) + 1] if k in argv else None  # noqa: E731
    vals = {k for k in ('--tag', '--boss', '--json', '--crops', '--frames', '--size', '--density', '--holds', '--impact', '--data', '--motion')}
    paths, skip = [], False
    for i, a in enumerate(argv):
        if skip:
            skip = False
            continue
        if a in vals:
            skip = True
            continue
        if a.startswith('-'):
            continue
        paths.append(a)
    if not paths:
        print(__doc__)
        return 2
    cfg = load_cfg(Path(opt('--data')) if opt('--data') else DATA)
    tags = opt('--tag').split(',') if opt('--tag') else None
    ov = dict(frames=opt('--frames'), size=opt('--size'), density=opt('--density'), holds=opt('--holds'), impact=opt('--impact'),
              loop='--loop' in argv, motion=opt('--motion'))
    reps = run_paths(paths, cfg, tags, opt('--boss'), ov if ov['frames'] or ov['holds'] or ov['motion'] else None, '-q' in argv, opt('--crops'))
    nf = sum(1 for r in reps if r['status'] == 'FAIL')
    out = opt('--json') or (str(Path(paths[0]) / 'fx_qa_report.json') if Path(paths[0]).is_dir() else None)
    if out:
        Path(out).write_text(json.dumps(dict(sheets=reps, failed=nf), indent=1), encoding='utf-8')
    print(f'fx-qa: {len(reps)} sheets, {nf} FAIL{"" if not out else "  (report " + out + ")"}')
    if not reps:
        return 2                                   # nothing judged: a wrong path or no rows (never a silent pass)
    return 1 if nf else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
