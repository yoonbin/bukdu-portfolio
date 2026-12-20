"""Director side-by-side board (shipped | new) at 3x and real time: python tools/fx_skillctl/side.py SHIPPED.png SHIPPED_HOLDS NEW.png
NEW_HOLDS W H OUT_PREFIX. Holds as comma lists (ms). Writes OUT_PREFIX.gif (real time, both on one clock) and OUT_PREFIX.png
(both at the same moments)."""
import sys

import numpy as np
from PIL import Image, ImageDraw

import skl


def cut(p, n, w, h):
    im = np.array(Image.open(p).convert('RGBA'))
    cols = im.shape[1] // w
    return [im[(i // cols) * h:(i // cols + 1) * h, (i % cols) * w:(i % cols + 1) * w] for i in range(n)]


def at(holds, t):
    c = 0
    for i, d in enumerate(holds):
        c += d
        if t < c:
            return i
    return len(holds) - 1


def main():
    sp, sh, np_, nh, w, h, out = sys.argv[1:8]
    w, h = int(w), int(h)
    sh = [int(x) for x in sh.split(',')]
    nh = [int(x) for x in nh.split(',')]
    A, B = cut(sp, len(sh), w, h), cut(np_, len(nh), w, h)
    cuts = sorted(set(np.cumsum([0] + sh)) | set(np.cumsum([0] + nh)))
    total = max(sum(sh), sum(nh))
    cuts = [c for c in cuts if c < total] + [total]
    S = 3
    frames, durs = [], []
    for t0, t1 in zip(cuts[:-1], cuts[1:]):
        a = skl.comp(A[at(sh, t0)], skl.bg(w, h))
        b = skl.comp(B[at(nh, t0)], skl.bg(w, h))
        row = np.concatenate([a, np.full((h, 2, 4), 255, np.uint8), b], 1)
        im = Image.fromarray(row).resize((row.shape[1] * S, h * S), Image.NEAREST)
        canvas = Image.new('RGBA', (im.width, im.height + 14), (20, 20, 20, 255))
        canvas.paste(im, (0, 14))
        d = ImageDraw.Draw(canvas)
        d.text((4, 1), 'shipped f81eca5  %d ms' % t0, fill=(230, 230, 230, 255))
        d.text((w * S + 10, 1), 'new (skill way)', fill=(230, 230, 230, 255))
        frames.append(canvas.convert('P', palette=Image.ADAPTIVE))
        durs.append(int(t1 - t0))
    frames[0].save(out + '.gif', save_all=True, append_images=frames[1:], duration=durs, loop=0, disposal=1)
    picks = [0, 60, 150, 260, 400, 560, 720]
    rows = []
    for t in picks:
        a = skl.comp(A[at(sh, t)], skl.bg(w, h))
        b = skl.comp(B[at(nh, t)], skl.bg(w, h))
        rows.append(np.concatenate([a, np.full((h, 2, 4), 255, np.uint8), b], 1))
        rows.append(np.full((2, rows[-1].shape[1], 4), 20, np.uint8))
    st = np.concatenate(rows, 0)
    Image.fromarray(st).resize((st.shape[1] * S, st.shape[0] * S), Image.NEAREST).save(out + '.png')


if __name__ == '__main__':
    main()
