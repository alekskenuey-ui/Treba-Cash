#!/usr/bin/env python3
"""Соцкартинки 1200x630 для сторінок /mfo/<бренд>/: логотип МФО + заголовок + акція.
Запускається в GitHub Action перед build_site.py (потрібен pillow і доступ до CDN PDL).
Результат: og/<slug>.png. Якщо логотип недоступний — береться mfo-logos/<slug>.png, інакше назва текстом."""
import io, os, sys, urllib.request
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


def render(o):
    img = Image.new('RGB', (W, H), '#0f5c34')
    px = img.load()
    for y in range(H):  # діагональний градієнт
        for x in range(0, W, 1):
            t = (x / W * 0.6 + y / H * 0.4)
            px[x, y] = (int(15 + (39 - 15) * t), int(92 + (174 - 92) * t), int(52 + (96 - 52) * t))
    d = ImageDraw.Draw(img, 'RGBA')
    d.ellipse((860, -160, 1360, 340), fill=(255, 255, 255, 22))
    d.ellipse((760, 380, 1160, 780), fill=(255, 255, 255, 16))
    d.text((64, 52), 'TREBA CASH', font=font(FB, 30), fill=(255, 255, 255, 235))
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
