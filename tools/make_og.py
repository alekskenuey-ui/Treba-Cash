#!/usr/bin/env python3
"""Соцкартинки 1200x630 для сторінок /mfo/<бренд>/: логотип МФО + заголовок + акція.
Запускається в GitHub Action перед build_site.py (потрібен pillow і доступ до CDN PDL).
Результат: og/<slug>.png. Якщо логотип недоступний — береться mfo-logos/<slug>.png, інакше назва текстом."""
import datetime, io, math, os, random, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image, ImageDraw, ImageFont
import build_site as bs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FB = os.path.join(ROOT, 'tools/fonts/DejaVuSans-Bold.ttf')
FR = os.path.join(ROOT, 'tools/fonts/DejaVuSans.ttf')
W, H = 1200, 630


def font(p, s):
    return ImageFont.truetype(p, s)


def get_logo(o):
    try:
        req = urllib.request.Request(o['logo'], headers={'User-Agent': 'Mozilla/5.0'})
        return Image.open(io.BytesIO(urllib.request.urlopen(req, timeout=15).read())).convert('RGBA')
    except Exception:
        pass
    for n in (o['slug'], o['name'].lower()):
        p = os.path.join(ROOT, 'mfo-logos', n + '.png')
        if os.path.exists(p):
            return Image.open(p).convert('RGBA')
    return None


def fit(text, p, size, maxw, d):
    while size > 28 and d.textlength(text, font=font(p, size)) > maxw:
        size -= 2
    return font(p, size)


XMAS_END = datetime.date(2027, 1, 15)  # новорічне оформлення діє до 15.01 включно


def is_xmas():
    t = datetime.date.today()
    return datetime.date(t.year if t.month == 12 else t.year - 1, 12, 1) <= t <= XMAS_END if t.month in (12, 1) else False


def xmas_layer(img, d, slug):
    rnd = random.Random(slug)  # однакова сніжинка для одного МФО — щоб картинки не мінялися щодня
    for _ in range(70):
        x, y, r = rnd.randint(0, W), rnd.randint(0, H), rnd.choice((2, 3, 3, 4, 5))
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, rnd.randint(90, 200)))
    cols = ['#e74c3c', '#f1c40f', '#3498db', '#2ecc71', '#e67e22', '#e84393']
    pts = []
    for i in range(0, W + 1, 12):  # дуга гірлянди
        pts.append((i, 14 + 16 * math.sin(i / W * math.pi * 7) + 6))
    d.line(pts, fill=(20, 40, 30, 255), width=3)
    for k, i in enumerate(range(24, W, 60)):
        y = 14 + 16 * math.sin(i / W * math.pi * 7) + 6
        c = cols[k % len(cols)]
        d.line((i, y, i, y + 12), fill=(20, 40, 30, 255), width=3)
        d.ellipse((i - 9, y + 10, i + 9, y + 32), fill=c)
        d.ellipse((i - 5, y + 14, i - 1, y + 20), fill=(255, 255, 255, 170))
    d.rounded_rectangle((W - 330, 84, W - 64, 136), radius=26, fill='#c0392b')
    d.text((W - 197, 110), '🎄 З Новим роком!'.replace('🎄 ', ''), font=font(FB, 26), fill='white', anchor='mm')


def render(o):
    img = Image.new('RGB', (W, H), '#0f5c34')
    px = img.load()
    xm0 = is_xmas()
    for y in range(H):  # діагональний градієнт
        for x in range(0, W, 1):
            t = (x / W * 0.6 + y / H * 0.4)
            px[x, y] = ((int(15 + (39 - 15) * t), int(92 + (174 - 92) * t), int(52 + (96 - 52) * t)) if not xm0 else (int(10 + (28 - 10) * t), int(70 + (130 - 70) * t), int(44 + (76 - 44) * t)))
    d = ImageDraw.Draw(img, 'RGBA')
    d.ellipse((860, -160, 1360, 340), fill=(255, 255, 255, 22))
    d.ellipse((760, 380, 1160, 780), fill=(255, 255, 255, 16))
    xm = is_xmas()
    if xm:
        xmas_layer(img, d, o['slug'])
    d.text((64, 62 if xm else 52), 'TREBA CASH', font=font(FB, 30), fill=(255, 255, 255, 235))
    # біла картка з логотипом
    d.rounded_rectangle((64, 120, 504, 300), radius=32, fill='white')
    logo = get_logo(o)
    if logo:
        logo.thumbnail((380, 120), Image.LANCZOS)
        img.paste(logo, (64 + (440 - logo.width) // 2, 120 + (180 - logo.height) // 2), logo)
    else:
        f = fit(o['name'], FB, 64, 400, d)
        d.text((64 + 220, 210), o['name'], font=f, fill='#1b2a23', anchor='mm')
    # заголовок
    d.text((64, 340), o['name'], font=fit(o['name'], FB, 84, 1070, d), fill='white')
    d.text((64, 448), f'Кредит онлайн до {bs.fmt(o["sum"])} ₴ на карту', font=fit('Кредит онлайн до 000 000 ₴ на карту', FB, 46, 1070, d), fill='white')
    sub = bs.badge(o) if str(o.get('hasZeroBadge')).lower() == 'true' else f'Строк до {o["term"]} днів'
    f2 = fit(sub, FB, 30, 760, d)
    tw = d.textlength(sub, font=f2)
    d.rounded_rectangle((64, 520, 64 + tw + 56, 520 + 56), radius=28, fill='#ffd54f')
    d.text((64 + 28, 548), sub, font=f2, fill='#5a3b00', anchor='lm')
    d.text((1136, 578), 'trebacash.site', font=font(FR, 26), fill=(255, 255, 255, 220), anchor='rm')
    return img


def main():
    _, offers = bs.load_offers()
    os.makedirs(os.path.join(ROOT, 'og'), exist_ok=True)
    for o in offers:
        render(o).save(os.path.join(ROOT, 'og', o['slug'] + '.png'), optimize=False)
    print('OG:', len(offers))


if __name__ == '__main__':
    main()
