#!/usr/bin/env python3
"""
Обои для локскрина: ночное небо с тяжёлыми облаками и северным сиянием.

Выход:
  wallpaper.png  — 3840x2160, сам рисунок
  background.png — 3840x2160, размытый затемнённый фон (его показывает локскрин)

Запуск: python3 make_wallpaper.py
"""
import math
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

W, H = 3840, 2160
rng = random.Random(15263)
CORE = (1835.0, 1250.0)


# --------------------------------------------------------------------------- utils
def vgrad(size, stops):
    w, h = size
    img = Image.new("RGB", (1, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / (h - 1)
        c = stops[-1][1]
        for i in range(len(stops) - 1):
            p0, c0 = stops[i]
            p1, c1 = stops[i + 1]
            if p0 <= t <= p1:
                f = 0 if p1 == p0 else (t - p0) / (p1 - p0)
                c = tuple(int(c0[j] + (c1[j] - c0[j]) * f) for j in range(3))
                break
        d.line([(0, y), (0, y)], fill=c)
    return img.resize((w, h), Image.BILINEAR)


def vertical_fade(w, h, top, bottom, blur):
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rectangle((0, int(h * top), w, int(h * bottom)), fill=255)
    return m.filter(ImageFilter.GaussianBlur(blur))


def radial_mask(w, h, cx, cy, radius, power=2.0, squash=1.0):
    m = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(m)
    steps = 80
    for i in range(steps, 0, -1):
        f = i / steps
        r = radius * f
        v = int(255 * ((1 - f) ** power))
        d.ellipse((cx - r, cy - r * squash, cx + r, cy + r * squash), fill=v)
    return m


def layer(mask, color, alpha=1.0):
    a = mask if alpha >= 1.0 else mask.point(lambda v: int(v * alpha))
    im = Image.new("RGBA", mask.size, color + (255,))
    im.putalpha(a)
    return im


def glow(w, h, cx, cy, radius, color, max_alpha, power=2.2, squash=1.0):
    return layer(radial_mask(w, h, cx, cy, radius, power, squash), color, max_alpha / 255.0)


def bezier(p0, p1, p2, p3, n=520):
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        x = u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0]
        y = u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


# ------------------------------------------------------------------- cloud noise
def _smooth(t):
    return t * t * (3 - 2 * t)


def _lattice(w, h, grid, seed):
    r = random.Random(seed)
    gw = int(w / grid) + 3
    gh = int(h / grid) + 3
    return [[r.random() for _ in range(gw)] for _ in range(gh)]


def _sample(lat, grid, x, y):
    gx = x / grid
    gy = y / grid
    ix = int(gx)
    iy = int(gy)
    sx = _smooth(gx - ix)
    sy = _smooth(gy - iy)
    a = lat[iy][ix]
    b = lat[iy][ix + 1]
    c = lat[iy + 1][ix]
    d = lat[iy + 1][ix + 1]
    v0 = a + (b - a) * sx
    v1 = c + (d - c) * sx
    return v0 + (v1 - v0) * sy


def _fbm(w, h, grid, octaves, seed, persist=0.5):
    layers = []
    g = float(grid)
    for o in range(octaves):
        layers.append((_lattice(w, h, g, seed + o * 97), g))
        g /= 2.0
    out = []
    for y in range(h):
        row = []
        for x in range(w):
            v = 0.0
            a = 1.0
            t = 0.0
            for lat, gg in layers:
                v += a * _sample(lat, gg, x, y)
                t += a
                a *= persist
            row.append(v / t)
        out.append(row)
    return out


def _noise01(lw, lh, seed, grid, warp_amp, octaves=5):
    base = _fbm(lw, lh, grid, octaves, seed)
    wx = _fbm(lw, lh, 120, 3, seed + 1000)
    wy = _fbm(lw, lh, 120, 3, seed + 2000)
    out = []
    for y in range(lh):
        row = []
        for x in range(lw):
            dx = (wx[y][x] - 0.5) * warp_amp
            dy = (wy[y][x] - 0.5) * warp_amp
            xx = min(max(x + dx, 0.0), lw - 1.001)
            yy = min(max(y + dy, 0.0), lh - 1.001)
            ix = int(xx)
            iy = int(yy)
            fx = xx - ix
            fy = yy - iy
            v00 = base[iy][ix]
            v10 = base[iy][ix + 1]
            v01 = base[iy + 1][ix]
            v11 = base[iy + 1][ix + 1]
            v0 = v00 + (v10 - v00) * fx
            v1 = v01 + (v11 - v01) * fx
            row.append(v0 + (v1 - v0) * fy)
        out.append(row)
    flat = [v for r in out for v in r]
    mn, mx = min(flat), max(flat)
    span = (mx - mn) or 1.0
    return [[int((v - mn) / span * 255) for v in row] for row in out]


def cloud_layer(
    w,
    h,
    seed,
    coverage=0.5,
    top_color=(70, 90, 140),
    bottom_color=(30, 40, 70),
    alpha=0.9,
    soft=0.22,
    detail=1.0,
    blur=10,
    vfade=None,
    texture=0.30,
):
    lw, lh = max(160, w // 8), max(90, h // 8)
    norm = _noise01(lw, lh, seed, grid=90.0 * detail, warp_amp=85.0)
    sn = sorted(v for row in norm for v in row)
    thr = sn[max(0, min(len(sn) - 1, int(len(sn) * (1.0 - coverage))))]
    rw = max(1, int(255 * soft))
    ramp = Image.frombytes("L", (lw, lh), bytes(v for row in norm for v in row)).point(
        lambda v: 0 if v <= thr - rw else (255 if v >= thr + rw else int(255 * (v - (thr - rw)) / (2 * rw)))
    )
    a = ramp.resize((w, h), Image.BICUBIC).filter(ImageFilter.GaussianBlur(blur))
    if vfade is not None:
        a = ImageChops.multiply(a, vertical_fade(w, h, *vfade, blur=h * 0.05))
    if alpha < 1.0:
        a = a.point(lambda v: int(v * alpha))

    grad = vgrad((w, h), [(0.0, top_color), (0.65, bottom_color), (1.0, top_color)])
    tex = Image.frombytes("L", (lw, lh), bytes(v for row in norm for v in row)).resize((w, h), Image.BICUBIC)
    tex = tex.filter(ImageFilter.GaussianBlur(12)).point(lambda v: int(255 * (1.0 - texture) + v * texture))
    grad = ImageChops.multiply(grad, Image.merge("RGB", (tex, tex, tex)))
    out = grad.convert("RGBA")
    out.putalpha(a)
    return out


# --------------------------------------------------------------------------- main
def main():
    base = vgrad(
        (W, H),
        [
            (0.00, (3, 4, 11)),
            (0.20, (6, 9, 21)),
            (0.40, (14, 20, 41)),
            (0.58, (25, 34, 62)),
            (0.74, (11, 15, 30)),
            (0.88, (6, 8, 17)),
            (1.00, (3, 4, 10)),
        ],
    ).convert("RGBA")

    # световая дымка вокруг центра
    base = Image.alpha_composite(base, glow(W, H, CORE[0], CORE[1] + 150, 2000, (50, 82, 130), 110))
    base = Image.alpha_composite(base, glow(W, H, CORE[0], CORE[1] + 40, 1200, (112, 172, 214), 95))

    # дальние облака (светлые, в дымке)
    base = Image.alpha_composite(
        base,
        cloud_layer(W, H, 3, 0.55, (54, 72, 120), (34, 46, 82), alpha=0.92, vfade=(0.02, 0.98)),
    )
    base = Image.alpha_composite(
        base,
        cloud_layer(W, H, 11, 0.48, (84, 110, 166), (48, 66, 112), alpha=0.72, detail=1.3, vfade=(0.06, 0.90)),
    )

    # вихри вокруг ядра
    swirl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(swirl)
    for i, (rad, col, wdt) in enumerate(
        [
            (980, (120, 170, 210, 26), 260),
            (800, (150, 205, 220, 34), 180),
            (620, (170, 232, 214, 40), 120),
        ]
    ):
        box = (CORE[0] - rad, CORE[1] - rad * 0.62, CORE[0] + rad, CORE[1] + rad * 0.62)
        sd.arc(box, start=200 + i * 10, end=340 - i * 8, fill=col, width=wdt)
    base = Image.alpha_composite(base, swirl.filter(ImageFilter.GaussianBlur(90)))

    # ------------------------------------------------------------- луч
    spine = bezier((1650, -320), (1460, 420), (2180, 800), CORE, n=520)

    beam = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(beam).line(spine, fill=(105, 246, 196, 56), width=360, joint="curve")
    base = Image.alpha_composite(base, beam.filter(ImageFilter.GaussianBlur(140)))

    beam = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(beam).line(spine, fill=(150, 252, 212, 112), width=120, joint="curve")
    base = Image.alpha_composite(base, beam.filter(ImageFilter.GaussianBlur(55)))

    fil = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fil)
    fd.line(spine, fill=(200, 255, 232, 150), width=20, joint="curve")
    fd.line(spine, fill=(248, 255, 252, 225), width=7, joint="curve")
    base = Image.alpha_composite(base, fil.filter(ImageFilter.GaussianBlur(7)))

    # спираль из точек
    helix = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    hd = ImageDraw.Draw(helix)
    n = len(spine)
    for i in range(n):
        t = i / n
        x, y = spine[i]
        amp = 28 + 40 * math.sin(t * math.pi * 0.9)
        ph = t * math.pi * 9.0
        for s, col in ((1.0, (180, 255, 230)), (-1.0, (145, 242, 255))):
            dx = s * amp * math.sin(ph)
            a = int(40 + 195 * (0.5 + 0.5 * math.sin(ph * 2 + s)))
            r = 2.2 + 3.0 * abs(math.cos(ph))
            hd.ellipse((x + dx - r, y - r, x + dx + r, y + r), fill=col + (a,))
    helix = helix.filter(ImageFilter.GaussianBlur(1.8))
    base = Image.alpha_composite(base, helix)
    base = Image.alpha_composite(base, helix.filter(ImageFilter.GaussianBlur(16)))

    # искры вдоль луча
    spark = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sp = ImageDraw.Draw(spark)
    for _ in range(260):
        i = rng.randrange(len(spine))
        x, y = spine[i]
        x += rng.gauss(0, 150)
        y += rng.gauss(0, 50)
        r = rng.uniform(0.8, 2.8)
        a = rng.randint(70, 235)
        sp.ellipse((x - r, y - r, x + r, y + r), fill=(215, 255, 242, a))
    spark = spark.filter(ImageFilter.GaussianBlur(1.3))
    base = Image.alpha_composite(base, spark)
    base = Image.alpha_composite(base, spark.filter(ImageFilter.GaussianBlur(12)))

    # подсвеченные облака перед лучом
    base = Image.alpha_composite(
        base,
        cloud_layer(
            W, H, 71, 0.45, (60, 78, 120), (24, 33, 60), alpha=0.55, soft=0.30, detail=0.8, vfade=(0.10, 0.95)
        ),
    )

    # ближние тёмные облака
    near = cloud_layer(W, H, 31, 0.50, (12, 15, 28), (6, 8, 17), alpha=0.90, soft=0.28, detail=0.95, blur=12, vfade=(0.30, 1.0))
    hole = radial_mask(W, H, CORE[0], CORE[1], 620, power=1.3).point(lambda v: int(v * 0.72))
    near.putalpha(ImageChops.multiply(near.getchannel("A"), ImageChops.invert(hole)))
    base = Image.alpha_composite(base, near)

    base = Image.alpha_composite(
        base,
        cloud_layer(W, H, 41, 0.58, (8, 10, 19), (4, 5, 12), alpha=0.94, soft=0.30, detail=1.15, blur=14, vfade=(0.55, 1.0)),
    )

    # облака по краям
    edge = cloud_layer(W, H, 55, 0.55, (18, 22, 38), (9, 11, 22), alpha=0.95, soft=0.3, detail=0.9)
    side = Image.new("L", (W, H), 0)
    sdw = ImageDraw.Draw(side)
    sdw.rectangle((0, 0, int(W * 0.15), H), fill=255)
    sdw.rectangle((int(W * 0.87), 0, W, H), fill=255)
    side = side.filter(ImageFilter.GaussianBlur(250))
    edge.putalpha(ImageChops.multiply(edge.getchannel("A"), side))
    base = Image.alpha_composite(base, edge)

    # ------------------------------------------------------------- ядро
    base = Image.alpha_composite(base, glow(W, H, CORE[0], CORE[1], 760, (198, 240, 255), 80, power=2.4))
    base = Image.alpha_composite(base, glow(W, H, CORE[0], CORE[1], 340, (225, 248, 255), 130, power=2.0))

    hot = Image.new("RGBA", (520, 520), (0, 0, 0, 0))
    hd = ImageDraw.Draw(hot)
    hd.ellipse((150, 150, 370, 370), fill=(240, 252, 255, 215))
    hot = hot.filter(ImageFilter.GaussianBlur(48))
    base.alpha_composite(hot, (int(CORE[0] - 260), int(CORE[1] - 260)))

    # --------------------------------------------------------- виньетка
    vig = Image.new("L", (W // 8, H // 8), 0)
    vd = ImageDraw.Draw(vig)
    vd.ellipse((-W // 8 * 0.20, -H // 8 * 0.26, W // 8 * 1.20, H // 8 * 1.26), fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(55)).resize((W, H), Image.BICUBIC)
    vig = vig.point(lambda v: int(30 + v * 0.88))
    base = Image.composite(base, Image.new("RGBA", (W, H), (0, 0, 0, 255)), vig)

    art = base.convert("RGB").filter(ImageFilter.GaussianBlur(3.2))

    # ---------------------------------------------- фон для локскрина
    bg = art.filter(ImageFilter.GaussianBlur(22))
    bg = Image.eval(bg, lambda v: int(v * 0.95))
    bg = Image.blend(bg, Image.new("RGB", (W, H), (8, 11, 24)), 0.06)

    art.save("wallpaper.png")
    bg.save("background.png")
    art.resize((1288, 724), Image.LANCZOS).save("wallpaper_preview.png")
    bg.resize((1288, 724), Image.LANCZOS).save("background_preview.png")
    print("saved", art.size, bg.size)


if __name__ == "__main__":
    main()
