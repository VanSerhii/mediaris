"""Рисует значки программы: python3 tools/make_icons.py"""
import math, os
top = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data/icons/hicolor")
out = os.path.join(top, "symbolic/apps"); os.makedirs(out, exist_ok=True); os.makedirs(top + "/scalable/apps", exist_ok=True)
R = lambda x, y, w, h, r=1: f"M{x+r} {y}h{w-2*r}a{r} {r} 0 0 1 {r} {r}v{h-2*r}a{r} {r} 0 0 1-{r} {r}h-{w-2*r}a{r} {r} 0 0 1-{r}-{r}v-{h-2*r}a{r} {r} 0 0 1 {r}-{r}z"
C = lambda x, y, r: f"M{x-r} {y}a{r} {r} 0 1 0 {2*r} 0a{r} {r} 0 1 0-{2*r} 0z"
HEART = "M8 14.5C3.5 11 1 8.6 1 5.6 1 3.4 2.7 1.8 4.7 1.8 6 1.8 7.3 2.500 8 3.700 8.700 2.500 10 1.8 11.300 1.8 13.300 1.8 15 3.400 15 5.600 15 8.600 12.500 11 8 14.500z"
HOLE = "M8 12.500C4.700 9.900 2.700 7.700 2.700 5.600 2.700 4.300 3.600 3.500 4.800 3.500 6.100 3.500 7.200 4.700 8 6.200 8.800 4.700 9.900 3.500 11.200 3.500 12.400 3.500 13.300 4.300 13.300 5.600 13.300 7.700 11.300 9.900 8 12.500z"
ICONS = {
 "home": "M8 1 1 7.200V14a1 1 0 0 0 1 1h4v-5h4v5h4a1 1 0 0 0 1-1V7.200z",
 "music": "M6 2.800v7.700A2.800 2.800 0 1 0 7.800 13V6l5.400-1.300v4A2.800 2.800 0 1 0 15 11.300V1z",
 "film": R(1, 2, 14, 12, 2) + "M6.500 5v6l5-3z",
 "tv": "M5 .800 4 1.800 6.200 4H3a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2H9.800L12 1.800l-1-1-3 3z" + R(3, 6, 10, 7, .6),
 "radio": "M13.500.800 4 4H3a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2H8.500L14 2.200z" + C(5.2, 9.5, 2.5) + R(9.5, 7, 4, 1.5, .5) + R(9.5, 10.3, 4, 1.5, .5),
 "mosaic": R(1, 2, 6.3, 5.5) + R(8.7, 2, 6.3, 5.5) + R(1, 8.8, 6.3, 5.5) + R(8.7, 8.8, 6.3, 5.5),
 "eq": R(2.2, 1, 1.6, 6, .8) + R(2.2, 12, 1.6, 3, .8) + C(3, 9.500, 2) + R(7.2, 1, 1.6, 1.8, .8) + R(7.2, 8, 1.6, 7, .8) + C(8, 5.400, 2) + R(12.2, 1, 1.6, 7, .8) + R(12.2, 13, 1.6, 2, .8) + C(13, 10.500, 2),
 "lyrics": R(1, 2, 9, 2) + R(1, 6, 14, 2) + R(1, 10, 11, 2) + R(1, 13.6, 6, 1.6, .8),
 "archive": C(8, 8, 7) + C(8, 8, 5.300) + "M7.200 4.500h1.700v3.200l2.500 1.700-.900 1.300-3.300-2.200z",
 "pip": R(1, 2, 14, 12, 2) + R(2.700, 3.700, 10.600, 8.600, .5) + R(7.500, 7.500, 5, 4, .6),
 "guide": R(1, 2, 5, 3) + R(7, 2, 8, 3) + R(1, 6.500, 8, 3) + R(10, 6.500, 5, 3) + R(1, 11, 3, 3) + R(5, 11, 10, 3),
 "heart": HEART + HOLE, "heart-filled": HEART,
 "moon": "M6 1.500A6.800 6.800 0 1 0 14.500 10 5.600 5.600 0 0 1 6 1.500z",
 "voice": "M3 2a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h1v3l4-3h5a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2z" + R(4, 5, 8, 1.4, .7) + R(4, 7.7, 5, 1.4, .7),
 "visual": R(1, 6, 2, 5) + R(4, 3, 2, 11) + R(7, 1, 2, 14) + R(10, 4, 2, 9) + R(13, 6.500, 2, 4),
 "saver": R(1, 2, 14, 10, 2) + R(2.600, 3.600, 10.800, 6.800, .6) + R(5, 13, 6, 1.700, .8) + R(4, 6.300, 1.300, 2.700, .6) + R(6.200, 4.800, 1.300, 4.200, .6) + R(8.400, 5.800, 1.300, 3.200, .6) + R(10.600, 4.500, 1.300, 4.500, .6),
 "queue": R(1, 2, 14, 2) + R(1, 6, 14, 2) + R(1, 10, 7, 2) + "M10 9.500v6l5-3z",
 "album": C(8, 8, 7) + C(8, 8, 2.200),
 "artist": C(8, 4.700, 3.400) + "M1.500 15c0-3.600 2.900-5.600 6.500-5.600s6.500 2 6.500 5.600z",
 "level": R(1, 7, 2, 2) + R(4, 5, 2, 6) + R(7, 5, 2, 6) + R(10, 5, 2, 6) + R(13, 7, 2, 2) + R(1, 1.500, 14, 1.4, .7) + R(1, 13.100, 14, 1.4, .7),
}
for name, path in ICONS.items():
    open(f"{out}/mx-{name}-symbolic.svg", "w").write(f'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><path d="{path}" fill="#2e3436" fill-rule="evenodd"/></svg>')

# знак: кольцо из четырёх частей - музыка, видео, телевидение, радио - и «играть» в середине
def arc(cx, cy, r, a, b):
    a, b = math.radians(a - 90), math.radians(b - 90)
    return f"M{cx+r*math.cos(a):.2f} {cy+r*math.sin(a):.2f}A{r} {r} 0 0 1 {cx+r*math.cos(b):.2f} {cy+r*math.sin(b):.2f}"
parts = [("#ff4f81", "#ff8f5a", 12, 78), ("#4d7dff", "#35c8ff", 102, 168), ("#12b886", "#7bdc65", 192, 258), ("#ff5e3a", "#ffb02e", 282, 348)]
defs = "".join(f'<linearGradient id="p{i}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{a}"/><stop offset="1" stop-color="{b}"/></linearGradient>' for i, (a, b, _x, _y) in enumerate(parts))
rays = ""
for i, (a, b, x, y) in enumerate(parts):  # короткие штрихи спектра внутри кольца
    for k, tall in enumerate((7, 13, 9)):
        t = math.radians(x + (y - x) * (k + 1) / 4 - 90)
        rays += f'<path d="M{128+62*math.cos(t):.2f} {126+62*math.sin(t):.2f}L{128+(62-tall)*math.cos(t):.2f} {126+(62-tall)*math.sin(t):.2f}" stroke="{b}" stroke-width="6" stroke-linecap="round" opacity=".9"/>'
svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#3a3658"/><stop offset="1" stop-color="#12111b"/></linearGradient>
<linearGradient id="w" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff"/><stop offset="1" stop-color="#d9d6ee"/></linearGradient>{defs}</defs>
<rect x="16" y="22" width="224" height="224" rx="52" fill="#000" opacity=".25"/>
<rect x="16" y="14" width="224" height="224" rx="52" fill="url(#bg)"/>
<rect x="17.500" y="15.500" width="221" height="221" rx="50.500" fill="none" stroke="#fff" stroke-opacity=".14" stroke-width="3"/>
''' + "".join(f'<path d="{arc(128, 126, 80, x, y)}" fill="none" stroke="url(#p{i})" stroke-width="17" stroke-linecap="round"/>' for i, (_a, _b, x, y) in enumerate(parts)) + rays + '''
<path d="M114 98v56l46-28z" fill="url(#w)" stroke="url(#w)" stroke-width="12" stroke-linejoin="round"/></svg>'''
open(top + "/scalable/apps/io.github.VanSerhii.Mediaris.svg", "w").write(svg)
open(out + "/io.github.VanSerhii.Mediaris-symbolic.svg", "w").write('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><path d="M3 1.300v13.400L15 8zM5.200 5.200 10.400 8l-5.200 2.900z" fill="#2e3436" fill-rule="evenodd"/></svg>')
