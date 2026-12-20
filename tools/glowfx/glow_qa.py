"""Glow FX check (docs/process/glow-fx.md): scores a glow capture against the shipped one and a no-FX reference, frame by frame.

    python tools/glowfx/glow_qa.py OUT [--limits tools/glowfx/qa_limits.txt] [--pre 40] [--post 80]

OUT holds cap/ship.mkv, cap/none.mkv, cap/glow.mkv and their .log (compare.sh writes them: the same --ultdemo run three times,
SB_FX_GLOW unset / none / 1, with SB_GLOW_QA=1). The three runs are frame-identical in play (one sim step per recorded frame), so
frame n of each shows the same moment; the window is the anchor sheet's first frame (the `anchor` of the skill row) -pre..+post.

Per frame (glowAdd = luminance of glow minus none; shipFX = ship differs from none):
  core_width the bright core's stroke width in screen px (2 x the 95th percentile of its distance transform; p95 of frames):
             thin strokes read as lances and bolts, a wide one as a fat blob or pillar
  white_share the share of the screen burnt pure white by the light (worst frame): white cores stay thin and few
  lit_share  the share of the screen the light covers (worst frame): light as an accent, not a mass
  light_mean the light's mean added luminance over its own area (p95 of frames): how bright the light is
  area_ratio the light's area over the shipped FX area (mean): how big it is next to the pixel version
  whiteout   share of the glow's FX pixels (glowAdd > 25) that are near pure white (every channel >= 235)
  foe_seen   how much of the struck foe stays readable: of the strong edges (luminance gradient > 40) in its box on the no-FX
             frame, the share that keep at least half their gradient under the light or are drawn unchanged (a white wash erases them, a soft glow
             does not); duck_seen the same for the duck
  shape_keep share of the shipped FX silhouette covered by the glow's light (glowAdd > 25)
  spill      share of the glow's bright core (glowAdd > 110) lying outside the shipped silhouette grown by 6 px (a blob, not the shape)
  strobe     big flashes per second: mean-luminance rises of >= 12 within 3 frames (glow and ship)
  hitch      the light pass's draw time (glowqa drawms lines): the worst frame that drew the light without warming
  warm       the worst frame of the twins' prewarm (lines marked warm: uploads before the cast, maybe with the pass)
Summaries (p95 over the window's frames, or the stated statistic) are compared with the limits table; each failure prints one line.
Writes OUT/qa.txt and prints it. Exit 0 pass, 1 fail, 2 missing input.
"""
import re, subprocess, sys
from pathlib import Path
import numpy as np
from scipy.ndimage import binary_dilation, distance_transform_edt

HERE = Path(__file__).resolve().parent


def frames(path, start, n, w, h):
    p = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-i", str(path), "-vf", f"select=gte(n\\,{start})", "-fps_mode", "passthrough",
                          "-frames:v", str(n), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    size = w * h * 3
    for _ in range(n):
        b = p.stdout.read(size)
        if len(b) < size:
            break
        yield np.frombuffer(b, np.uint8).reshape(h, w, 3)
    p.stdout.close()
    p.wait()


def probe(path):
    o = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True).stdout.strip().split(",")
    return int(o[0]), int(o[1])


def limits(path):
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].split()
        if len(line) >= 3:
            out[line[0]] = (line[1], float(line[2]))
    return out


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__); return 2
    out = Path(a[0])
    lim = limits(a[a.index("--limits") + 1] if "--limits" in a else HERE / "qa_limits.txt")
    pre = int(a[a.index("--pre") + 1]) if "--pre" in a else 40
    post = int(a[a.index("--post") + 1]) if "--post" in a else 80
    anchor_sheet = a[a.index("--anchor") + 1] if "--anchor" in a else "fx_lightning_spear"
    cap = out / "cap"
    for t in ("ship", "none", "glow"):
        if not (cap / f"{t}.mkv").exists():
            print(f"glow_qa: no {cap / t}.mkv"); return 2
    glog = (cap / "glow.log").read_text(encoding="utf-8", errors="replace")
    m = re.search(rf"ultdemo: {anchor_sheet} drawn from record frame (\d+)", glog)
    if not m:
        print(f"glow_qa: no '{anchor_sheet}' line in glow.log"); return 2
    anchor = int(m.group(1))
    start, n = max(0, anchor - pre), pre + post
    boxes = {}
    for mm in re.finditer(r"glowqa: f(\d+) px=([\d.]+) cam=\(([-\d.]+),([-\d.]+)\) duck=\(([-\d.,]+)\) foe=\(([-\d.,]+)\)", glog):
        f, px, cx, cy = int(mm.group(1)), float(mm.group(2)), float(mm.group(3)), float(mm.group(4))
        conv = lambda s: [int(round((float(v) - (cx if i % 2 == 0 else cy)) * px)) for i, v in enumerate(s.split(","))]
        boxes[f] = (conv(mm.group(5)), conv(mm.group(6)))
    dl = re.findall(r"glowqa: f\d+ drawms=([\d.]+)( warm)?", glog)
    draw = [float(x) for x, wm in dl if not wm]
    warm = [float(x) for x, wm in dl if wm]
    w, h = probe(cap / "glow.mkv")

    rows = []
    lum_g, lum_s = [], []
    for i, (s, z, g) in enumerate(zip(frames(cap / "ship.mkv", start, n, w, h), frames(cap / "none.mkv", start, n, w, h), frames(cap / "glow.mkv", start, n, w, h))):
        f = start + i
        lz = z @ np.array([0.3, 0.59, 0.11]); lg = g @ np.array([0.3, 0.59, 0.11]); ls = s @ np.array([0.3, 0.59, 0.11])
        lum_g.append(lg.mean()); lum_s.append(ls.mean())
        add = lg - lz
        ship_fx = np.abs(s.astype(np.int16) - z.astype(np.int16)).max(axis=2) > 40
        glow_fx = add > 25
        core = add > 110
        white = g.min(axis=2) >= 235
        r = {"f": f}
        r["whiteout"] = (white & glow_fx).sum() / max(1, glow_fx.sum()) if glow_fx.sum() > 500 else 0.0
        r["area_ratio"] = glow_fx.sum() / ship_fx.sum() if ship_fx.sum() > 1500 else None
        r["light_mean"] = float(add[glow_fx].mean()) if glow_fx.sum() > 500 else 0.0
        r["lit_share"] = float(glow_fx.mean())
        r["white_share"] = float((white & glow_fx).mean())
        r["core_width"] = float(2 * np.percentile(distance_transform_edt(core)[core], 95)) if core.sum() > 200 else None
        sa = ship_fx.sum()
        r["shape_keep"] = (ship_fx & glow_fx).sum() / sa if sa > 1500 else None
        grown = binary_dilation(ship_fx, iterations=6) if sa > 1500 else None
        r["spill"] = (core & ~grown).sum() / max(1, core.sum()) if grown is not None and core.sum() > 500 else None
        for name, box in zip(("duck_seen", "foe_seen"), boxes.get(f, (None, None))):
            if box is None:
                r[name] = None; continue
            x0, y0, x1, y1 = max(1, box[0]), max(1, box[1]), min(w - 1, box[2]), min(h - 1, box[3])
            if x1 - x0 < 4 or y1 - y0 < 4:
                r[name] = None; continue
            def grad(l):
                c = l[y0 - 1:y1 + 1, x0 - 1:x1 + 1]
                return np.hypot(c[1:-1, 2:] - c[1:-1, :-2], c[2:, 1:-1] - c[:-2, 1:-1])
            gz, gg = grad(lz), grad(lg)
            strong = gz > 40
            same = np.abs(lg - lz)[y0:y1, x0:x1] <= 16 # drawn as it was (luminance within the h264 capture's noise) (the duck redrawn over the light): seen whatever the ground did
            r[name] = float(((gg >= 0.5 * gz) | same)[strong].mean()) if strong.sum() > 20 else None
        rows.append(r)

    def flashes(lum):
        lum = np.array(lum); ev = 0; i = 3
        while i < len(lum):
            if lum[i] - lum[i - 3:i].min() >= 12:
                ev += 1; i += 6
            else:
                i += 1
        return ev / max(1e-6, len(lum) / 60)

    def p95(key):
        v = [r[key] for r in rows if r[key] is not None]
        return float(np.percentile(v, 95)) if v else 0.0

    def p5(key):
        v = [r[key] for r in rows if r[key] is not None]
        return float(np.percentile(v, 5)) if v else 1.0

    def mean(key):
        v = [r[key] for r in rows if r[key] is not None]
        return float(np.mean(v)) if v else 0.0

    score = {
        "whiteout_p95": p95("whiteout"), "foe_seen_p5": p5("foe_seen"), "duck_seen_p5": p5("duck_seen"),
        "shape_keep_mean": mean("shape_keep"), "spill_mean": mean("spill"),
        "light_mean_p95": p95("light_mean"), "area_ratio_mean": mean("area_ratio"),
        "core_width_p95": p95("core_width"), "lit_share_max": max(r["lit_share"] for r in rows),
        "white_share_max": max(r["white_share"] for r in rows),
        "strobe_glow_per_s": flashes(lum_g), "strobe_ship_per_s": flashes(lum_s),
        "hitch_max_ms": max(draw) if draw else 0.0, "warm_max_ms": max(warm) if warm else 0.0,
    }
    lines = [f"glow_qa {out.name}: frames {start}..{start + len(rows) - 1} (anchor {anchor_sheet} f{anchor}), {len(draw)} drawms lines, {len(warm)} warm"]
    fails = []
    for k, v in score.items():
        rule = lim.get(k)
        ok = rule is None or (v <= rule[1] if rule[0] == "max" else v >= rule[1])
        lines.append(f"  {k:18s} {v:8.3f}  {'' if rule is None else rule[0] + ' ' + str(rule[1])}  {'ok' if ok else 'FAIL'}")
        if not ok:
            fails.append(k)
    if not rows:
        print("glow_qa: no frames decoded"); return 2
    worst = max(rows, key=lambda r: r["whiteout"])
    if "--frames" in a:
        for r in rows:
            lines.append("    f%d " % r["f"] + " ".join(f"{k}={v:.2f}" for k, v in r.items() if k != "f" and v is not None))
    lines.append(f"  worst whiteout frame f{worst['f']} ({worst['whiteout']:.2f})")
    why = {"whiteout_p95": "the light burns to pure white over too much of its area: lower that piece's gain/bright",
           "foe_seen_p5": "the struck foe disappears under the light: less light over it (@foe over, bright, halo)",
           "duck_seen_p5": "the duck is washed out by the light (@duck over)",
           "shape_keep_mean": "the light no longer covers the shipped shape: the core strays from the sheet's silhouette",
           "spill_mean": "the bright core spreads outside the shipped shape (a blob): narrower core, thinner halo",
           "strobe_glow_per_s": "too many big flashes per second (no-strobe rule)",
           "core_width_p95": "the bright core is too wide somewhere (a fat blob or pillar): thinner cores, smaller heads/stars",
           "white_share_max": "too much of the screen burns pure white on some frame: thinner/fewer white cores, shorter stars",
           "lit_share_max": "the light covers too much of the screen on some frame: fewer/smaller halos",
           "light_mean_p95": "the light is too bright overall: lower bright/gain of the biggest pieces",
           "area_ratio_mean": "the light covers much more of the screen than the shipped FX: smaller size/halo",
           "hitch_max_ms": "the light pass took too long on some frame (first-draw build): prebuild the glow twins (prewarm row)",
           "warm_max_ms": "a prewarm frame took too long: fewer/smaller uploads a frame (GlowUploadMs) or smaller twins"}
    for k in fails:
        lines.append(f"FAIL {k}: {why.get(k, k)}")
    lines.append("PASS" if not fails else f"FAIL ({len(fails)})")
    text = "\n".join(lines)
    (out / "qa.txt").write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
