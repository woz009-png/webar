"""
Маркер для веб-варіанта (аркуш A4).

Візерунок (верхня частина аркуша) ОДИН для всіх об'єктів: його один раз перетворюють у targets.mind.
QR-код (нижня частина) свій для кожного об'єкта: веде на сторінку з потрібною моделлю.

  pip install qrcode pillow

1) Один раз — візерунок для компілятора MindAR:
   python make_sheet.py pattern
   → marker_pattern.png  (завантажте його в онлайн-компілятор MindAR і збережіть targets.mind)

2) Для кожного об'єкта — аркуш для друку:
   python make_sheet.py sheet --page https://USER.github.io/webar/ --model sites/pikivets/house.glb ^
                              --name "Будинок Піківець" --point center
   → sheet_<назва>.pdf  (друк A4, масштаб 100%)
"""
import argparse, os, random, sys, urllib.parse
import qrcode
from PIL import Image, ImageDraw, ImageFont

DPI = 300
PATTERN_MM = 180          # ширина візерунка на аркуші → параметр w=0.18
POINTS = {
    "center": "ЦЕНТР будинку",
    "bl": "ЛІВИЙ НИЖНІЙ кут плану",
    "br": "ПРАВИЙ НИЖНІЙ кут плану",
    "tl": "ЛІВИЙ ВЕРХНІЙ кут плану",
    "tr": "ПРАВИЙ ВЕРХНІЙ кут плану",
    "origin": "Початок координат Revit",
}
FONTS = ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/System/Library/Fonts/Supplemental/Arial Bold.ttf"]


def font(px):
    for p in FONTS:
        if os.path.exists(p):
            return ImageFont.truetype(p, px)
    return ImageFont.load_default(size=px)


def mm(v): return round(v / 25.4 * DPI)


def draw_pattern(size):
    """Детермінований контрастний візерунок з багатьма кутами (добре для трекінгу),
    стрілкою «верх плану» і перехрестям у центрі (точка прив'язки)."""
    rnd = random.Random(20261212)
    img = Image.new("RGB", (size, size), "white")
    d = ImageDraw.Draw(img)
    s = size / 1000.0
    for _ in range(170):
        x, y = rnd.uniform(0, 1000), rnd.uniform(0, 1000)
        r = rnd.uniform(14, 70)
        g = rnd.choice([0, 0, 0, 40, 90, 150])
        col = (g, g, g)
        k = rnd.random()
        if k < 0.4:
            pts = [(x + rnd.uniform(-r, r), y + rnd.uniform(-r, r)) for _ in range(rnd.randint(3, 5))]
            d.polygon([(px * s, py * s) for px, py in pts], fill=col)
        elif k < 0.7:
            w, h = rnd.uniform(10, r), rnd.uniform(10, r)
            d.rectangle([x * s, y * s, (x + w) * s, (y + h) * s], fill=col)
        else:
            d.ellipse([(x - r / 2) * s, (y - r / 2) * s, (x + r / 2) * s, (y + r / 2) * s],
                      outline=col, width=max(2, int(rnd.uniform(4, 12) * s)))
    # біла зона під стрілку і перехрестя
    d.rectangle([420 * s, 60 * s, 580 * s, 400 * s], fill="white")
    d.ellipse([400 * s, 400 * s, 600 * s, 600 * s], fill="white")
    # стрілка «верх плану»
    d.polygon([(500 * s, 70 * s), (440 * s, 170 * s), (480 * s, 170 * s), (480 * s, 380 * s),
               (520 * s, 380 * s), (520 * s, 170 * s), (560 * s, 170 * s)], fill="black")
    # перехрестя — точка прив'язки
    d.ellipse([440 * s, 440 * s, 560 * s, 560 * s], outline="black", width=int(10 * s))
    d.line([(400 * s, 500 * s), (600 * s, 500 * s)], fill="black", width=int(8 * s))
    d.line([(500 * s, 400 * s), (500 * s, 600 * s)], fill="black", width=int(8 * s))
    # рамка
    b = int(28 * s)
    d.rectangle([0, 0, size - 1, size - 1], outline="black", width=b)
    return img


def cmd_pattern(a):
    draw_pattern(1024).save("marker_pattern.png")
    print("Збережено marker_pattern.png — завантажте в онлайн-компілятор MindAR і збережіть результат як targets.mind")


def cmd_sheet(a):
    params = {"m": a.model, "a": a.point, "n": a.name, "w": f"{PATTERN_MM / 1000:.3f}"}
    if a.base: params["b"] = a.base
    if a.dy: params["dy"] = str(a.dy)
    url = a.page.rstrip("/") + "/?" + urllib.parse.urlencode(params)

    W, H = mm(210), mm(297)
    page = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(page)
    pat = draw_pattern(mm(PATTERN_MM))
    px, py = (W - pat.width) // 2, mm(12)
    page.paste(pat, (px, py))
    d.text((px, py - mm(7)), "ВЕРХ АРКУША = ВЕРХ ПЛАНУ В REVIT", fill="black", font=font(mm(4)))

    top = py + pat.height + mm(8)
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=1, box_size=1)
    qr.add_data(url); qr.make(fit=True)
    qimg = qr.make_image(fill_color="black", back_color="white").convert("RGB").resize((mm(55), mm(55)), Image.NEAREST)
    page.paste(qimg, (mm(15), top))

    tx = mm(15) + qimg.width + mm(8)
    lines = [
        (a.name, mm(6)),
        ("Перехрестя на аркуші — " + POINTS[a.point], mm(4.2)),
        ("1. Покладіть аркуш рівно на землю в цій точці,", mm(3.8)),
        ("   стрілкою туди, куди «верх» плану будинку.", mm(3.8)),
        ("2. Відскануйте QR камерою телефона,", mm(3.8)),
        ("   відкрийте посилання, натисніть «Почати».", mm(3.8)),
        ("3. Наведіть телефон на візерунок.", mm(3.8)),
    ]
    y = top
    for t, sz in lines:
        d.text((tx, y), t, fill="black", font=font(sz)); y += sz + mm(2.2)

    y = top + qimg.height + mm(8)
    d.text((mm(15), y), "Друк: A4, масштаб 100%% (Actual size). Ширина рамки візерунка = %d мм — перевірте лінійкою." % PATTERN_MM,
           fill="black", font=font(mm(3.2)))
    y += mm(7)
    d.line([(mm(15), y), (mm(115), y)], fill="black", width=mm(0.5))
    for i in range(11):
        x = mm(15 + i * 10); d.line([(x, y - mm(1.5)), (x, y + mm(1.5))], fill="black", width=mm(0.3))
    d.text((mm(119), y - mm(2)), "контроль: 10 см", fill="black", font=font(mm(3.2)))

    safe = "".join(ch if ch.isalnum() or ch in " _-" else "_" for ch in a.name).strip().replace(" ", "_")
    out = f"sheet_{safe}.pdf"
    page.save(out, "PDF", resolution=DPI)
    print("Збережено", out)
    print("Посилання в QR:", url)


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("pattern")
    s = sp.add_parser("sheet")
    s.add_argument("--page", required=True, help="Адреса сторінки, напр. https://USER.github.io/webar/")
    s.add_argument("--model", required=True, help="Шлях або адреса .glb")
    s.add_argument("--name", required=True)
    s.add_argument("--point", choices=list(POINTS), default="center")
    s.add_argument("--base", choices=["bottom", "zero"], help="bottom — низ моделі на землі (за замовч.), zero — 0,000 на землі")
    s.add_argument("--dy", type=float, default=0.0, help="Підняти модель, м")
    a = ap.parse_args()
    cmd_pattern(a) if a.cmd == "pattern" else cmd_sheet(a)


if __name__ == "__main__":
    sys.exit(main())
