#!/usr/bin/env python3
"""TREBA CASH — щоденна збірка SEO-частини сайту з фіду PDL-Profit.

Запускається GitHub Action після fetch_offers.py (див. .github/workflows/update-offers.yml).
Скрипт ідемпотентний: повторний запуск без змін у фіді нічого не змінює.

Що робить:
  1. Вшиває картки оферів у HTML сторінок із #offers-grid (серверний рендер),
     щоб Google бачив офери без JavaScript (JSON закрито в robots.txt).
  2. Замінює важкий блок «Реквізити партнерів» на компактний — лише МФО,
     показані на сторінці; повні реквізити — на /rekvizyty-partneriv/.
  3. Генерує сторінки МФО-брендів /mfo/<slug>/, каталог /mfo/ і /rekvizyty-partneriv/.
  4. Футер НЕ змінює (вимога власника: футер однаковий на всіх сторінках).
  5. Після 1 січня замінює минулий рік на поточний у title/H1/og-title.
  6. Перебудовує sitemap.xml: лише індексовані сторінки, lastmod змінюється,
     тільки коли змінився вміст сторінки.

Вітрину /porivnyannya-mfo/ (лендинг Google Ads) і FB/KZ/MX-лендинги скрипт НЕ чіпає.

Запуск локально:  python3 tools/build_site.py
"""
import datetime
import hashlib
import html
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SITE = 'https://trebacash.site'
TODAY = datetime.date.today()
STATE_FILE = os.path.join(ROOT, 'tools', 'build-state.json')

# Сторінки, які скрипт не змінює (рекламні лендинги, тест, інші країни)
PROTECTED = ('porivnyannya-mfo/', 'porivnyannya-mfo-fb/', 'porivnyannya-mfo-kz/', 'porivnyannya-mfo-mx/',
             'test/', 'go/', 'quiz/', 'pidbir-pozyky/', 'quiz-form-fb/', 'quiz-fb/', 'quiz-tg-fb/', 'quiz-to-fb/')
CARDS_DEFAULT = 12
# Фільтр карток для сторінок «за сумою»: мінімальний ліміт МФО
SUM_FILTER = {'propozytsiyi/kredyt-na-5000-grn/': 5000, 'propozytsiyi/kredyt-na-10000-grn/': 10000,
              'propozytsiyi/kredyt-na-20000-grn/': 20000}
SHELL = 'propozytsiyi/kredyt-cherez-diyu/index.html'   # сторінка-оболонка для генерованих сторінок
# Брендовий трафік: поки менеджер PDL-Profit не підтвердив, що органіка по бренду дозволена,
# сторінки /mfo/<бренд>/ закриті від індексу. Щоб відкрити — постав True.
BRAND_PAGES_INDEX = True
LEGAL_DAILY_MAX = 1.0   # % на день, Закон №3498-IX (з 20.08.2024)

esc = lambda s: html.escape(str(s if s is not None else ''), quote=True)


def rd(p):
    with open(os.path.join(ROOT, p), encoding='utf-8') as f:
        return f.read()


def wr(p, s):
    full = os.path.join(ROOT, p)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    old = None
    if os.path.exists(full):
        with open(full, encoding='utf-8') as f:
            old = f.read()
    if old != s:
        with open(full, 'w', encoding='utf-8') as f:
            f.write(s)
        return True
    return False


def fmt(n):
    return f'{int(round(n)):,}'.replace(',', ' ')


def money(x):
    if abs(x - round(x)) < 0.005:
        return fmt(x)
    return f'{x:,.2f}'.replace(',', ' ').replace('.', ',')


def pct(x):
    s = f'{x:.2f}'.rstrip('0').rstrip('.')
    return s.replace('.', ',')


# ------------------------------------------------------------------ дані
TRANSLIT = dict(zip('абвгґдеєжзиіїйклмнопрстуфхцчшщьюя',
                    ['a', 'b', 'v', 'h', 'g', 'd', 'e', 'ye', 'zh', 'z', 'y', 'i', 'yi', 'y', 'k', 'l', 'm', 'n', 'o', 'p',
                     'r', 's', 't', 'u', 'f', 'kh', 'ts', 'ch', 'sh', 'shch', '', 'yu', 'ya']))


def slugify(name):
    s = ''.join(TRANSLIT.get(c, c) for c in name.lower())
    s = re.sub(r'[^a-z0-9]+', '-', s).strip('-')
    return s or 'mfo'


def load_offers():
    data = json.loads(rd('mfo-live-data.json'))
    try:
        req = json.loads(rd('requisites.json'))
    except FileNotFoundError:
        req = {}
    offers = []
    for i, o in enumerate(data.get('offers', [])):
        r = req.get(o['name'], {})
        o = dict(o)
        for k in ('legal', 'edrpou', 'address', 'phone', 'email'):
            if not o.get(k) and r.get(k):
                o[k] = r[k]
        o['slug'] = slugify(o['name'])
        o['pos'] = i + 1
        o['dmin'] = (o.get('rateMin') or 0) / 365
        o['dmax'] = (o.get('rateMax') or 0) / 365
        if o['dmin'] > o['dmax'] and o['dmax']:
            o['dmin'], o['dmax'] = o['dmax'], o['dmin']
        # Закон №3498-IX: з 20.08.2024 денна ставка не може перевищувати 1%.
        # Якщо фід показує більше (застарілі дані), не публікуємо цю цифру.
        o['dmin'] = round(min(o['dmin'], LEGAL_DAILY_MAX), 2)
        o['dmax'] = round(min(o['dmax'], LEGAL_DAILY_MAX), 2)
        offers.append(o)
    return data.get('generatedAt', ''), offers


def badge(o):
    if str(o.get('hasZeroBadge')).lower() == 'true':
        return o.get('goldBadgeText') or 'Акція для нових клієнтів'
    return o.get('badge') or 'Вигідні умови'


# ------------------------------------------------------------------ картки
def card_html(o, pos):
    return (f'<div class="offer-card">'
            f'<div class="offer-logo-wrap"><img src="{esc(o["logo"])}" alt="{esc(o["name"])}" loading="lazy" width="120" height="48" onerror="this.style.display=\'none\'"></div>'
            f'<div class="offer-badge">{esc(badge(o))}</div>'
            f'<div class="offer-stats"><div class="row">Макс. сума <b>до {fmt(o["sum"])} ₴</b></div>'
            f'<div class="row">На строк <b>до {o["term"]} дн.</b></div></div>'
            f'<a class="offer-btn" href="{esc(o["ref"])}" data-offer="{esc(o["name"])}" data-pos="{pos}" target="_blank" rel="sponsored nofollow noopener noreferrer">Отримати гроші</a>'
            f'<a class="offer-info" href="/mfo/{o["slug"]}/">Умови {esc(o["name"])}</a>'
            f'</div>')


def pick_offers(path, offers, n=CARDS_DEFAULT):
    lim = SUM_FILTER.get(path)
    lst = [o for o in offers if not lim or o['sum'] >= lim]
    return lst[:n]


def grid_html(cards):
    return '\n        ' + '\n        '.join(card_html(o, i + 1) for i, o in enumerate(cards)) + '\n      '


def requisites_compact(cards):
    rows = []
    for o in cards:
        legal = esc(o.get('legal') or 'дані уточнюються')
        ed = f', ЄДРПОУ {esc(o["edrpou"])}' if o.get('edrpou') else ''
        rows.append(f'<li><a href="/mfo/{o["slug"]}/">{esc(o["name"])}</a> — {legal}{ed}</li>')
    return ('<section class="requisites-section requisites-compact">\n'
            '      <h2 class="section-title">Реквізити МФО з цієї сторінки</h2>\n'
            '      <details><summary>Показати юридичні особи та ЄДРПОУ</summary><ul class="req-list">'
            + ''.join(rows) +
            '</ul></details>\n      <p class="section-sub">Адреси, телефони та свідоцтва всіх партнерів — на сторінці '
            '<a href="/rekvizyty-partneriv/">реквізити партнерів</a>. Статус компанії перевіряй у '
            '<a href="https://kis.bank.gov.ua/" target="_blank" rel="noopener">реєстрі НБУ</a>.</p>\n    </section>')


def limits_tables(s, offers):
    """<!--LIMITS:від[-до]--> … <!--/LIMITS-->: таблиця лімітів і строків з фіду (оновлюється щодня)."""
    def rep(m):
        lo, hi = int(m.group(1)), int(m.group(2) or 0)
        lst = [o for o in offers if o['sum'] >= lo and (not hi or o['sum'] <= hi)]
        rows = ''.join(f'<tr><td><a href="/mfo/{o["slug"]}/">{esc(o["name"])}</a></td><td>до {fmt(o["sum"])} ₴</td>'
                       f'<td>до {o["term"]} дн.</td></tr>' for o in lst)
        body = ('<div class="table-wrap"><table class="calc-table"><thead><tr><th>МФО</th><th>Максимальна сума</th><th>Строк</th></tr></thead>'
                f'<tbody>{rows}</tbody></table></div><p class="table-note">Максимальні ліміти за даними партнерської мережі, оновлюються щодня. '
                'Суму для тебе визначає МФО після заявки.</p>') if lst else ''
        tag = m.group(1) + (f'-{m.group(2)}' if m.group(2) else '')
        return f'<!--LIMITS:{tag}-->{body}<!--/LIMITS-->'
    return re.sub(r'<!--LIMITS:(\d+)(?:-(\d+))?-->.*?<!--/LIMITS-->', rep, s, flags=re.S)


LOADER_HELPER = ('<script>function tcOffersFetch(u,o){var g=document.getElementById(\'offers-grid\');'
                 'return (g&&g.dataset.ssr)?new Promise(function(){}):fetch(u,o);}</script>')
CARD_CSS = ('<style>.offer-info{display:block;text-align:center;font-size:12.5px;margin-top:8px;color:inherit;opacity:.75}'
            '.requisites-compact details{margin-top:12px}.requisites-compact summary{cursor:pointer;font-weight:600}'
            '.req-list{columns:2;font-size:14px;margin-top:10px}@media(max-width:640px){.req-list{columns:1}}</style>')


def ssr_page(path, s, offers):
    """Серверний рендер оферів + компактні реквізити на одній сторінці."""
    m = re.search(r'(<div class="offers-grid" id="offers-grid")([^>]*)>(.*?)(</div>\s*<div class="offers-more">)', s, re.S)
    if not m:
        return s
    cards = pick_offers(path, offers)
    s = s[:m.start()] + m.group(1) + ' data-ssr="1">' + grid_html(cards) + m.group(4) + s[m.end():]
    s = re.sub(r'<div class="offers-more"><a class="hl" href="/porivnyannya-mfo/">[^<]*</a></div>',
               f'<div class="offers-more"><a class="hl" href="/porivnyannya-mfo/">усі {len(offers)} пропозицій з фільтрами →</a></div>', s, count=1)
    # inline-завантажувачі: не перемальовувати SSR-сітку
    s = s.replace("fetch('/mfo-live-data.json'", "tcOffersFetch('/mfo-live-data.json'")
    if 'function tcOffersFetch' not in s:
        s = s.replace('</head>', LOADER_HELPER + '\n' + CARD_CSS + '\n</head>', 1)
    # реквізити
    s = re.sub(r'<section class="requisites-section[^"]*">.*?</section>', lambda _: requisites_compact(cards), s, count=1, flags=re.S)
    return s


# ------------------------------------------------------------------ преміум-оформлення
PREMIUM_TAGS = ('<link rel="stylesheet" href="/assets/css/premium.css">\n'
                '<script src="/assets/js/premium.js" defer></script>\n')


def premium(s):
    """Підключає преміум-шар оформлення (не на рекламних лендингах — їх main() пропускає)."""
    if '/assets/css/premium.css' in s or '</head>' not in s:
        return s
    return s.replace('</head>', PREMIUM_TAGS + '</head>', 1)


# ------------------------------------------------------------------ рік у заголовках
def bump_year(s):
    y, prev = TODAY.year, TODAY.year - 1
    if y <= 2026:
        return s
    def rep(m):
        return m.group(0).replace(str(prev), str(y))
    s = re.sub(r'<title>.*?</title>', rep, s, flags=re.S)
    s = re.sub(r'<h1[^>]*>.*?</h1>', rep, s, flags=re.S)
    s = re.sub(r'<meta (?:property|name)="(?:og|twitter):title" content="[^"]*"', rep, s)
    s = re.sub(r'"(?:headline|name)": "[^"]*"', rep, s)
    return s


# ------------------------------------------------------------------ генеровані сторінки
def shell_parts():
    s = rd(SHELL)
    head_top = s[:s.index('<meta name="robots"')]
    style = re.search(r'<style>.*?</style>', s, re.S).group(0)
    assets = s[s.index('</style>') + len('</style>'):s.index('</head>')]
    assets = re.sub(r'<script>function tcOffersFetch.*?</script>\s*', '', assets, flags=re.S)
    assets = re.sub(r'<style>\.offer-info.*?</style>\s*', '', assets, flags=re.S)
    body_top = s[s.index('<body>'):s.index('<main id="main">')]
    footer = s[s.index('<footer'):s.index('</footer>') + len('</footer>')]
    return head_top, style, assets, body_top, footer


def ld_json(path, title, h1, desc, crumbs, faqs, kind='WebPage', date=None):
    url = SITE + path
    graph = [
        {"@type": "Organization", "@id": f"{SITE}/#organization", "name": "TREBA CASH", "url": f"{SITE}/",
         "logo": {"@type": "ImageObject", "url": f"{SITE}/assets/logo-icon.png"}},
        {"@type": kind, "@id": url + "#webpage", "url": url, "name": h1, "description": desc, "inLanguage": "uk-UA",
         "isPartOf": {"@id": f"{SITE}/#website"}, "dateModified": date or TODAY.isoformat(),
         "publisher": {"@id": f"{SITE}/#organization"}},
        {"@type": "BreadcrumbList", "@id": url + "#breadcrumbs", "itemListElement": [
            dict({"@type": "ListItem", "position": i + 1, "name": n}, **({"item": SITE + u} if u else {}))
            for i, (n, u) in enumerate(crumbs)]},
    ]
    if faqs:
        graph.append({"@type": "FAQPage", "@id": url + "#faq", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": re.sub('<[^>]+>', '', a)}}
            for q, a in faqs]})
    return '<script type="application/ld+json">\n' + json.dumps({"@context": "https://schema.org", "@graph": graph},
                                                               ensure_ascii=False, indent=2) + '\n</script>'


def page(path, title, desc, h1, sub, crumbs, main_html, faqs=(), robots='index, follow, max-image-preview:large', label='', og_image=None):
    head_top, style, assets, body_top, footer = shell_parts()
    og = SITE + (og_image or '/assets/og-image.jpg')
    url = SITE + path
    meta = f'''<meta name="robots" content="{robots}">
<meta name="theme-color" content="#27ae60">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{url}">
<link rel="alternate" hreflang="uk" href="{url}">
<meta property="og:type" content="website">
<meta property="og:url" content="{url}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:image" content="{og}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:image" content="{og}">
<meta property="og:locale" content="uk_UA">
<meta property="og:site_name" content="TREBA CASH">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="/favicon.ico" sizes="any">
<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png">
<link rel="manifest" href="/site.webmanifest">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700;800;900&family=Unbounded:wght@700;900&display=swap" rel="stylesheet">
{ld_json(path, title, h1, desc, crumbs, list(faqs))}
'''
    bc = ' › '.join(f'<a href="{u}">{esc(n)}</a>' if u else esc(n) for n, u in crumbs)
    faq_block = ''
    if faqs:
        faq_block = ('<section class="faq-item-wrap" aria-labelledby="faq-title"><h2 id="faq-title">Поширені запитання</h2>'
                     + ''.join(f"<details class='faq-item'><summary>{esc(q)}</summary><p>{a}</p></details>" for q, a in faqs)
                     + '</section>')
    main = f'''<main id="main">
  <header class="hero">
    <div class="container">
      <nav class="breadcrumbs" aria-label="Хлібні крихти">{bc}</nav>
      {f'<span class="label">{esc(label)}</span>' if label else ''}
      <h1>{esc(h1)}</h1>
      <p class="sub">{sub}</p>
    </div>
  </header>
{main_html}
  <div class="article-wrap"><article class="article">
    {faq_block}
    <p class="disclaimer-small">Матеріал має інформаційний та рекламний характер і не є фінансовою консультацією. Рішення про видачу кредиту ухвалює МФО. TREBA CASH не є кредитором і отримує винагороду від партнерів за звернення через наші посилання.</p>
  </article></div>
</main>
'''
    script = '<script>window.addEventListener("scroll",function(){var h=document.getElementById("main-header");if(h)h.classList.toggle("scrolled",window.scrollY>10);});</script>'
    extra_css = ('<style>.kv{width:100%;border-collapse:collapse;margin:12px 0 20px}.kv th,.kv td{padding:10px 12px;border-bottom:1px solid rgba(0,0,0,.08);text-align:left;vertical-align:top}'
                 '.kv th{width:42%;font-weight:600}.notice{background:#fff7e6;border-left:4px solid #f5a623;padding:14px 18px;border-radius:10px;margin:0 0 22px}'
                 '.mfo-table{width:100%;border-collapse:collapse;font-size:14.5px}.mfo-table th,.mfo-table td{padding:9px 10px;border-bottom:1px solid rgba(0,0,0,.08);text-align:left}'
                 '.mfo-table th{background:rgba(39,174,96,.08)}.table-wrap{overflow-x:auto}'
                 '.law-facts{background:linear-gradient(135deg,rgba(39,174,96,.07),rgba(39,174,96,.02));border:1px solid rgba(39,174,96,.18);border-radius:20px;padding:22px 26px;margin:30px 0}'
                 '.law-facts li{margin:0 0 12px}.law-src{font-size:13.5px;opacity:.85}</style>')
    assets = assets if '/assets/css/premium.css' in assets else assets + PREMIUM_TAGS
    out = (head_top + meta + style + '\n' + extra_css + assets + LOADER_HELPER + '\n' + CARD_CSS + '\n</head>\n'
           + body_top + main + '\n' + footer + '\n' + script + '\n<script src="/assets/js/xmas.js" defer></script>\n</body>\n</html>\n')
    return out


def offers_section(cards, title='Схожі пропозиції', note=''):
    return f'''  <div class="container">
    <section class="offers-section">
      <h2 class="offers-title">{esc(title)}</h2>
      <p class="offers-sub">{note or 'Дані оновлюються щодня автоматично'}</p>
      <div class="offers-grid" id="offers-grid" data-ssr="1">{grid_html(cards)}</div>
      <div class="offers-more"><a class="hl" href="/porivnyannya-mfo/">порівняти всі пропозиції з фільтрами →</a></div>
    </section>
  </div>'''


def _similar_base(o, offers, n=6):
    others = [x for x in offers if x['name'] != o['name']]
    others.sort(key=lambda x: (abs(x['sum'] - o['sum']) / max(o['sum'], 1) + abs(x['term'] - o['term']) / 365, x['pos']))
    return others[:n]


_SIM_CACHE = {}


def similar(o, offers, n=6, extra=2):
    """6 найближчих за сумою/строком + `extra` офери з найменшою кількістю вхідних посилань
    (вирівнює внутрішню перелінковку: рідко «схожі» бренди теж отримують вхідні)."""
    key = tuple(x['name'] for x in offers)
    if key not in _SIM_CACHE:
        base = {x['name']: _similar_base(x, offers, n) for x in offers}
        inbound = {x['name']: 0 for x in offers}
        for lst in base.values():
            for t in lst:
                inbound[t['name']] += 1
        res = {}
        for x in sorted(offers, key=lambda z: z['pos']):
            have = {t['name'] for t in base[x['name']]} | {x['name']}
            pool = sorted((t for t in offers if t['name'] not in have), key=lambda t: (inbound[t['name']], t['pos']))
            add = pool[:extra]
            for t in add:
                inbound[t['name']] += 1
            res[x['name']] = base[x['name']] + add
        _SIM_CACHE[key] = res
    return _SIM_CACHE[key][o['name']]


def promo_block(o):
    """Акція кредитора з promos.json (лише в період start..end)."""
    try:
        items = json.loads(rd('promos.json')).get('promos', [])
    except (FileNotFoundError, ValueError):
        return ''
    out = []
    for p in items:
        if p.get('offer') != o['name']:
            continue
        try:
            a = datetime.date.fromisoformat(p['start']); b = datetime.date.fromisoformat(p['end'])
        except (KeyError, ValueError):
            continue
        if not (a <= TODAY <= b):
            continue
        fa = f'{a.day:02d}.{a.month:02d}.{a.year}'; fb = f'{b.day:02d}.{b.month:02d}.{b.year}'
        left = (b - TODAY).days
        left_txt = 'Останній день акції' if left == 0 else (f'Залишилось {left} дн.' if left > 0 else '')
        steps = ''.join(f'<li><b>{i}</b><span>{esc(t)}</span></li>' for i, t in enumerate(p.get('steps', []), 1))
        chips = ''.join(f'<span class="pr-chip">{esc(x)}</span>' for x in p.get('prizes', []))
        fund = f'<span class="pr-meta">💰 Призовий фонд {esc(p["fund"])}</span>' if p.get('fund') else ''
        out.append(f'''<section class="pr-banner" aria-label="Акція {esc(o["name"])}">
  <div class="pr-main">
    <span class="pr-tag">🎁 АКЦІЯ ВІД КРЕДИТОРА</span>
    <h2 class="pr-title">«{esc(p["title"])}»</h2>
    <p class="pr-pitch">{esc(p.get("pitch") or p["text"])}</p>
    <ol class="pr-steps">{steps}</ol>
    <div class="pr-metas"><span class="pr-meta">📅 до {fb}</span>{('<span class="pr-meta pr-hot">⏳ ' + left_txt + '</span>') if left_txt else ''}{fund}</div>
    <div class="pr-chips">{chips}</div>
    <a class="pr-btn" href="{esc(o["ref"])}" data-offer="{esc(o["name"])}" data-pos="promo" target="_blank" rel="sponsored nofollow noopener noreferrer">Оформити кредит і взяти участь →</a>
  </div>
  <div class="pr-art" aria-hidden="true"><span>🎁</span></div>
</section>''')
    if not out:
        return ''
    css = '''<style>
  .pr-banner{position:relative;overflow:hidden;display:grid;grid-template-columns:1fr 200px;gap:10px 24px;background:linear-gradient(120deg,#0f5c34 0%,#1e8449 55%,#c0392b 130%);color:#fff;border-radius:26px;padding:30px 36px 30px;margin:22px 0;box-shadow:0 18px 44px rgba(15,92,52,.28)}
  .pr-banner:before{content:"";position:absolute;right:-60px;top:-80px;width:300px;height:300px;border-radius:50%;background:rgba(255,255,255,.08)}
  .pr-banner:after{content:"";position:absolute;right:120px;bottom:-110px;width:240px;height:240px;border-radius:50%;background:rgba(255,255,255,.06)}
  .pr-main{position:relative;z-index:1}
  .pr-tag{display:inline-block;background:#ffd54f;color:#5a3b00;font-weight:900;font-size:12.5px;letter-spacing:.06em;padding:5px 12px;border-radius:999px}
  .pr-title{margin:12px 0 10px;font-size:34px;line-height:1.15;color:#fff}
  .pr-metas{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px}
  .pr-meta{background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.28);border-radius:999px;padding:5px 12px;font-weight:700;font-size:14px}
  .pr-hot{background:#fff;color:#c0392b;border-color:#fff}
  .pr-chips{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:18px}
  .pr-chip{background:#fff;color:#1b2a23;border-radius:12px;padding:6px 12px;font-weight:700;font-size:14px;box-shadow:0 4px 10px rgba(0,0,0,.12)}
  .pr-btn{display:inline-block;background:linear-gradient(135deg,#f7941d,#ffab40);color:#fff;font-weight:900;font-size:18px;padding:15px 30px;border-radius:16px;text-decoration:none;box-shadow:0 10px 24px rgba(0,0,0,.28)}
  .pr-btn:hover{filter:brightness(1.06)}
  .pr-art{position:relative;z-index:1;display:flex;align-items:center;justify-content:center}.pr-art span{font-size:120px;filter:drop-shadow(0 10px 18px rgba(0,0,0,.3));transform:rotate(-8deg)}
  .pr-pitch{margin:0 0 14px;font-size:18px;line-height:1.5;font-weight:600;max-width:760px}
  .pr-steps{list-style:none;margin:0 0 16px;padding:0;display:flex;flex-wrap:wrap;gap:10px}
  .pr-steps li{display:flex;align-items:center;gap:10px;background:rgba(255,255,255,.14);border:1px solid rgba(255,255,255,.26);border-radius:14px;padding:9px 14px;max-width:340px;font-size:14.5px;line-height:1.35}
  .pr-steps b{flex:none;width:28px;height:28px;border-radius:50%;background:#ffd54f;color:#5a3b00;display:flex;align-items:center;justify-content:center;font-weight:900}
  @media(max-width:760px){.pr-banner{grid-template-columns:1fr;padding:22px 18px}.pr-art{display:none}.pr-title{font-size:26px}.pr-btn{display:block;text-align:center}}
</style>'''
    return css + ''.join(out)


def mfo_page(o, offers, generated):
    name = o['name']
    same_legal = [x for x in offers if x['name'] != name and o.get('edrpou') and x.get('edrpou') == o['edrpou']]
    promo = str(o.get('hasZeroBadge')).lower() == 'true'
    ex_sum = min(5000, o['sum'])
    ex_days = min(30, o['term'])
    rows = [('Максимальна сума', f'до {fmt(o["sum"])} ₴'),
            ('Максимальний строк', f'до {o["term"]} днів'),
            ('Денна ставка', (f'від {pct(o["dmin"])}% до {pct(o["dmax"])}%' + (' (законний максимум — 1%)' if o['dmax'] >= LEGAL_DAILY_MAX else '')) if o['dmax'] else 'уточнюється'),
            ('Акція для нових клієнтів', esc(o.get('goldBadgeText')) if promo else 'немає в поточних умовах'),
            ('Юридична особа (кредитор)', esc(o.get('legal') or 'дані уточнюються')),
            ('ЄДРПОУ', esc(o.get('edrpou') or '—')),
            ('Адреса', esc(o.get('address') or '—'))]
    if o.get('phone'):
        rows.append(('Телефон', esc(o['phone'])))
    if o.get('email'):
        rows.append(('Email', esc(o['email'])))
    kv = '<table class="kv">' + ''.join(f'<tr><th>{k}</th><td>{v}</td></tr>' for k, v in rows) + '</table>'

    cost = []
    if o['dmin'] and o['dmin'] < o['dmax']:
        kind = 'акційною (мінімальною)' if promo else 'мінімальною'
        cost.append(f'<li>За {kind} ставкою {pct(o["dmin"])}% на день: {fmt(ex_sum)} ₴ на {ex_days} днів — відсотки {money(ex_sum * o["dmin"] / 100 * ex_days)} ₴, до повернення {money(ex_sum + ex_sum * o["dmin"] / 100 * ex_days)} ₴.</li>')
    if o['dmax']:
        cost.append(f'<li>За {"максимальною" if o["dmin"] < o["dmax"] else "стандартною"} ставкою {pct(o["dmax"])}% на день: {fmt(ex_sum)} ₴ на {ex_days} днів — відсотки {money(ex_sum * o["dmax"] / 100 * ex_days)} ₴, до повернення {money(ex_sum + ex_sum * o["dmax"] / 100 * ex_days)} ₴.</li>')
    cost_html = ('<ul>' + ''.join(cost) + '</ul>') if cost else '<p>Ставки в поточному фіді не вказані — дивись умови на сайті кредитора.</p>'

    group = ''
    if same_legal:
        links = ', '.join(f'<a href="/mfo/{x["slug"]}/">{esc(x["name"])}</a>' for x in same_legal)
        group = (f'<h2>Інші бренди цього кредитора</h2><p>{esc(o["legal"])} працює також під брендами: {links}. '
                 f'Це одна юридична особа, тому кредитна історія та рішення в цих сервісах можуть бути повʼязані: '
                 f'відмова в одному бренді часто означає відмову і в іншому. Детальніше — у матеріалі '
                 f'<a href="/reytynhy/skilky-mfo-v-ukrayini-brendy-i-yurydychni-osoby/">хто насправді стоїть за брендами МФО</a>.</p>')

    notice = ('<div class="notice"><strong>Важливо:</strong> TREBA CASH — незалежний сервіс порівняння МФО і не є компанією '
              f'{esc(name)} чи її кредитором. Ми не маємо доступу до твого особистого кабінету, договору чи боргу. З питань погашення, '
              'продовження, прострочення чи особистого кабінету звертайся безпосередньо до кредитора за реквізитами на цій сторінці.</div>')

    verify = (f'<p>Перед заявкою перевір, що {esc(o.get("legal") or "кредитор")} є в '
              f'<a href="https://kis.bank.gov.ua/" target="_blank" rel="noopener">Державному реєстрі фінансових установ НБУ</a>'
              + (f' — пошук за кодом ЄДРПОУ <strong>{esc(o["edrpou"])}</strong>.' if o.get('edrpou') else '.')
              + ' Як це зробити покроково — у матеріалі <a href="/propozytsiyi/yak-pereviryty-litsenziyu-mfo/">як перевірити ліцензію МФО</a>.</p>')

    ref = esc(o["ref"])
    def cta(label, cls='m-btn', pos=0):
        return (f'<a class="{cls}" href="{ref}" data-offer="{esc(name)}" data-pos="{pos}" target="_blank" '
                f'rel="sponsored nofollow noopener noreferrer">{label}</a>')
    dr = (f'від {pct(o["dmin"])}% на день' if o['dmax'] and o['dmin'] < o['dmax'] else (f'{pct(o["dmax"])}% на день' if o['dmax'] else 'уточнюється'))
    facts = [('💰', 'Сума', f'до {fmt(o["sum"])} ₴'), ('⏱', 'Строк', f'до {o["term"]} днів'), ('📈', 'Ставка', dr),
             ('🎁', 'Для нових клієнтів', esc(o.get('goldBadgeText') or 'акція') if promo else 'умови в договорі')]
    facts_html = ''.join(f'<div class="m-fact"><span class="m-ico">{i_}</span><b>{v}</b><small>{k}</small></div>' for i_, k, v in facts)
    legal_line = (f'Кредитор: {esc(o["legal"])}' + (f', ЄДРПОУ {esc(o["edrpou"])}' if o.get('edrpou') else '')) if o.get('legal') else 'Реквізити кредитора — нижче на сторінці'
    benefits = [
        ('💰', f'Сума до {fmt(o["sum"])} ₴', f'Максимальний ліміт {name}. Скільки саме схвалять, вирішує скоринг кредитора, а новим клієнтам зазвичай дають меншу суму.'),
        ('⏱', f'Строк до {o["term"]} днів', 'Обирай строк, який зможеш витримати: відсотки нараховуються лише за фактичні дні користування.'),
        ('🎁', 'Акція для нових клієнтів' if promo else 'Прозора вартість',
         (f'{esc(o.get("goldBadgeText") or "Акційна ставка")}. Зазвичай діє на першу позику, умови уточнюй у договорі.' if promo
          else 'Денна ставка за законом не може перевищувати 1%. Повну вартість показує паспорт споживчого кредиту до підписання.')),
        ('🛡', 'Відкриті реквізити', 'Юридична особа та код ЄДРПОУ вказані на цій сторінці — компанію можна перевірити в реєстрі НБУ за 2 хвилини.'),
    ]
    ben_html = ''.join(f'<div class="m-card"><span class="m-ico">{i_}</span><h3>{t}</h3><p>{d_}</p></div>' for i_, t, d_ in benefits)
    fit = [f'Потрібна сума до {fmt(o["sum"])} ₴ на невеликий строк без візиту у відділення.',
           'Береш першу позику і хочеш скористатися акційними умовами для нових клієнтів.' if promo else 'Порівнюєш кілька МФО і хочеш бачити умови та реквізити в одному місці.',
           'Хочеш спершу порахувати переплату, а вже потім подавати заявку — <a href="/kalkulyator-perepaty-mikrokredytu/">калькулятор переплати</a> допоможе.']
    fit_html = ''.join(f'<li>{x}</li>' for x in fit)
    steps = [('Перейди на сайт', f'Натисни кнопку — відкриється офіційний сайт {esc(name)}.'),
             ('Заповни заявку', 'Вкажи дані та картку, на яку потрібні кошти. Умови договору перевір до підписання.'),
             ('Отримай рішення', 'Кредитор повідомить про рішення, а у разі схвалення — перерахує кошти на картку.')]
    steps_html = ''.join(f'<div class="m-step"><span class="m-num">{n_}</span><h3>{t}</h3><p>{d_}</p></div>' for n_, (t, d_) in enumerate(steps, 1))
    css = '''<style>
  .m-wrap{max-width:1200px;margin:0 auto;padding:0 24px}
  .m-hero{display:grid;grid-template-columns:1.35fr 1fr;gap:28px;background:#fff;border-radius:26px;box-shadow:0 16px 46px rgba(30,39,46,.08);border:1px solid rgba(39,174,96,.12);padding:34px 38px;margin:26px 0}
  .m-hero h2{margin:0 0 10px;font-size:26px;line-height:1.2}
  .m-lead{font-size:17px;line-height:1.55;color:#2c3a34;margin:0 0 18px}
  .m-facts{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:0 0 22px}
  .m-fact{background:rgba(39,174,96,.08);border-radius:16px;padding:14px 12px;text-align:center;display:flex;flex-direction:column;gap:4px}
  .m-fact b{font-size:16px;line-height:1.25}.m-fact small{color:#5a6b64;font-size:12px}
  .m-ico{font-size:24px;line-height:1}
  .m-btn{display:inline-block;text-align:center;background:linear-gradient(90deg,#f7941d,#ffab40);color:#fff!important;font-weight:900;font-size:17px;padding:16px 34px;border-radius:14px;text-decoration:none;box-shadow:0 10px 24px rgba(247,148,29,.38);transition:transform .15s}
  .m-btn:hover{transform:translateY(-2px)}
  .m-note{font-size:12px;color:#6b7b74;margin:12px 0 0;line-height:1.45}
  .m-side{background:linear-gradient(160deg,#f4f9f6,#e3f5ea);border-radius:22px;padding:26px;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;gap:14px}
  .m-side img{max-width:220px;max-height:90px;object-fit:contain;background:#fff;border-radius:14px;padding:12px 18px;box-shadow:0 6px 18px rgba(0,0,0,.06)}
  .m-side .m-big{font-family:'Unbounded',sans-serif;font-size:28px;font-weight:900;color:#1e8449}
  .m-side small{color:#4a5b54}
  .m-badge{display:inline-block;background:#fff7e6;border:1px solid #f5a623;color:#9a5b00;font-weight:800;font-size:12px;padding:5px 12px;border-radius:20px}
  .m-sec{margin:34px 0}.m-sec>h2{font-size:26px;margin:0 0 16px}
  .m-grid4{display:grid;grid-template-columns:repeat(4,1fr);gap:16px}
  .m-card{background:#fff;border:1px solid rgba(39,174,96,.14);border-radius:20px;padding:22px;box-shadow:0 8px 24px rgba(30,39,46,.05)}
  .m-card h3{margin:10px 0 8px;font-size:17px}.m-card p{margin:0;color:#4a5b54;line-height:1.5;font-size:15px}
  .m-two{display:grid;grid-template-columns:1fr 1fr;gap:22px}
  .m-box{background:#fff;border:1px solid rgba(39,174,96,.14);border-radius:22px;padding:28px 30px;box-shadow:0 8px 24px rgba(30,39,46,.05)}
  .m-box h2{margin-top:0;font-size:22px}
  .m-fit{margin:0;padding-left:20px}.m-fit li{margin:8px 0;line-height:1.5}
  .m-steps{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}
  .m-step{background:#fff;border-radius:20px;padding:24px;border:1px solid rgba(39,174,96,.14);box-shadow:0 8px 24px rgba(30,39,46,.05)}
  .m-num{display:inline-flex;width:38px;height:38px;border-radius:50%;background:#27ae60;color:#fff;font-weight:900;align-items:center;justify-content:center;margin-bottom:8px}
  .m-step h3{margin:6px 0}.m-step p{margin:0;color:#4a5b54;line-height:1.5}
  .m-band{background:linear-gradient(135deg,#1e8449,#27ae60);color:#fff;border-radius:26px;padding:34px 38px;display:flex;align-items:center;justify-content:space-between;gap:24px;margin:34px 0}
  .m-band h2{margin:0 0 6px;color:#fff;font-size:26px}.m-band p{margin:0;opacity:.92}
  .m-foot-notice{margin-top:30px}
  .m-sticky{display:none}
  @media(max-width:900px){.m-hero{grid-template-columns:1fr;padding:24px 18px}.m-grid4{grid-template-columns:1fr 1fr}.m-two,.m-steps{grid-template-columns:1fr}.m-band{flex-direction:column;align-items:flex-start;padding:26px 20px}.m-facts{grid-template-columns:1fr 1fr}}
  @media(max-width:560px){.m-wrap{padding:0 14px}.m-grid4{grid-template-columns:1fr}.m-btn{display:block;width:100%}
    .m-sticky{display:block;position:fixed;left:0;right:0;bottom:0;z-index:60;padding:10px 14px;background:rgba(255,255,255,.96);box-shadow:0 -6px 20px rgba(0,0,0,.12)}.m-sticky .m-btn{padding:13px;font-size:16px}body{padding-bottom:70px}}
</style>'''
    body = f'''{css}
  <div class="m-wrap">
    {promo_block(o)}
    <section class="m-hero" aria-label="Коротко про {esc(name)}">
      <div>
        <h2>Кредит у {esc(name)}: умови, ставка та як отримати</h2>
        <p class="m-lead">{esc(name)} видає онлайн-кредити на картку до {fmt(o["sum"])} ₴ на строк до {o["term"]} днів. {esc(badge(o))}. Умови з фіду партнерської мережі, оновлено {esc(generated[:10])}.</p>
        <div class="m-facts">{facts_html}</div>
        {cta(f'Отримати гроші в {esc(name)}')}
      </div>
      <div class="m-side">
        <img src="{esc(o["logo"])}" alt="{esc(name)}" width="220" height="90" onerror="this.style.display='none'">
        {('<span class="m-badge">🎁 ' + esc(o.get("goldBadgeText") or "Акція для нових клієнтів") + '</span>') if promo else ''}
        <div class="m-big">до {fmt(o["sum"])} ₴</div>
        <small>максимальна сума · строк до {o["term"]} днів</small>
        {cta('Подати заявку', 'm-btn', 1)}
      </div>
    </section>
    <section class="m-sec"><h2>Переваги {esc(name)}</h2><div class="m-grid4">{ben_html}</div></section>
    <section class="m-sec m-two">
      <div class="m-box"><h2>Кому підходить {esc(name)}</h2><ul class="m-fit">{fit_html}</ul></div>
      <div class="m-box"><h2>Скільки коштує кредит</h2><p>Відсотки нараховуються за фактичні дні: сума × денна ставка × кількість днів. Приклади для {fmt(ex_sum)} ₴ на {ex_days} днів:</p>{cost_html}<p style="font-size:14px;color:#5a6b64">Це орієнтир. Точну ставку, РРПС і суму до повернення показує паспорт споживчого кредиту до підписання договору. Порахуй свій варіант у <a href="/kalkulyator-perepaty-mikrokredytu/">калькуляторі переплати</a>.</p></div>
    </section>
    <section class="m-sec"><h2>Як отримати кредит у {esc(name)}: 3 кроки</h2><div class="m-steps">{steps_html}</div></section>
    <section class="m-band"><div><h2>Готові подати заявку?</h2><p>Перейди на офіційний сайт {esc(name)} і дізнайся рішення онлайн. Перед підписанням уважно прочитай договір.</p></div>{cta(f'Перейти на сайт {esc(name)}', 'm-btn', 2)}</section>
    <section class="m-sec m-two">
      <div class="m-box"><h2>Умови кредиту {esc(name)}</h2>{kv}</div>
      <div class="m-box"><h2>Як перевірити {esc(name)}</h2>{verify}{group}<h2 style="margin-top:22px">Якщо {esc(name)} відмовила</h2><p>Кожна МФО має власний скоринг, тому відмова в одній компанії не означає відмову в іншій. Подай заявку в 2–3 МФО зі схожими умовами — вони підібрані нижче. Не бери кілька позик одночасно, якщо не впевнений, що повернеш усі. Чому відмовляють і що змінити — у матеріалі <a href="/propozytsiyi/chomu-mfo-vidmovlyayut-v-kredyti/">чому МФО відмовляють у кредиті</a>.</p></div>
    </section>
    <div class="m-foot-notice">{notice}</div>
    <p class="m-note m-foot">🏷️ Партнерське посилання: TREBA CASH може отримати винагороду від кредитора, на ваші умови це не впливає. {legal_line}.</p>
  </div>
{offers_section(similar(o, offers), f'Схожі на {name} пропозиції')}
  <div class="m-sticky">{cta(f'Отримати гроші в {esc(name)}', 'm-btn', 3)}</div>'''
    faqs = [(f'Хто кредитор {name}?', f'{esc(o.get("legal") or "Дані про юридичну особу уточнюються")}' + (f', код ЄДРПОУ {esc(o["edrpou"])}.' if o.get('edrpou') else '.')),
            (f'Яку максимальну суму дає {name}?', f'До {fmt(o["sum"])} ₴. Новим клієнтам МФО часто схвалює меншу суму, а ліміт збільшує після вчасного повернення.'),
            (f'На який строк можна взяти кредит у {name}?', f'До {o["term"]} днів за поточними умовами.')]
    if promo:
        faqs.append((f'Чи є в {name} акція для нових клієнтів?', f'Так: {esc(o.get("goldBadgeText") or "акційна ставка")}. Акція зазвичай діє лише на першу позику та обмежена за строком — уточнюй у договорі.'))
    if o['slug'] == 'treba':
        faqs.append(('Чи TREBA CASH — це Treba?', 'Ні. TREBA CASH — незалежний сервіс порівняння МФО. З питань кабінету, погашення чи боргу звертайся безпосередньо до кредитора.'))
    # 11.12.2026: менеджер PDL підтвердив — бренд у SEO title/description дозволений (реклама на ці сторінки не йде)
    tail_t = 'акція для нових' if promo else 'умови та ставки'
    title = f'{name}: кредит онлайн до {fmt(o["sum"])} ₴ на карту. {tail_t[0].upper() + tail_t[1:]} | TREBA CASH'
    if len(title) > 70:
        title = f'{name}: кредит онлайн до {fmt(o["sum"])} ₴ на карту | TREBA CASH'
    if len(title) > 70:
        title = f'{name}: кредит онлайн на карту | TREBA CASH'
    desc = (f'Кредит онлайн у {name} до {fmt(o["sum"])} ₴ на {o["term"]} днів на картку. '
            + ('Акція для нових клієнтів. ' if promo else '')
            + 'Умови, приклад розрахунку та реквізити кредитора.')
    return page(f'/mfo/{o["slug"]}/', title, desc, f'{name}: кредит онлайн до {fmt(o["sum"])} ₴ на карту',
                f'Умови, ставка{" та акція для нових клієнтів" if promo else ""}, реквізити кредитора. Оновлено {esc(generated[:10])}', [('Головна', '/'), ('Усі МФО', '/mfo/'), (name, None)],
                body, faqs, label='Кредит онлайн',
                og_image=(f'/og/{o["slug"]}.png' if os.path.exists(os.path.join(ROOT, 'og', o['slug'] + '.png')) else None),
                robots='index, follow, max-image-preview:large' if BRAND_PAGES_INDEX else 'noindex, follow')


def mfo_index(offers, generated):
    promo_n = sum(1 for o in offers if str(o.get('hasZeroBadge')).lower() == 'true')
    max_sum = max(o['sum'] for o in offers)

    def row(o):
        promo = str(o.get('hasZeroBadge')).lower() == 'true'
        dr = f'від {pct(o["dmin"])}%' if o['dmax'] else '—'
        return (f'<div class="c-row"><div class="c-rlogo"><img src="{esc(o["logo"])}" alt="{esc(o["name"])}" width="120" height="48" loading="lazy" onerror="this.style.display=\'none\'"></div>'
                f'<div class="c-rname"><a href="/mfo/{o["slug"]}/">{esc(o["name"])}</a>'
                + (f'<span class="c-rpromo">🎁 {esc(badge(o))}</span>' if promo else '') +
                f'<small>{esc(o.get("legal") or "Кредитор уточнюється")}</small></div>'
                f'<div class="c-rcell"><small>Сума</small><b>до {fmt(o["sum"])} ₴</b></div>'
                f'<div class="c-rcell"><small>Строк</small><b>до {o["term"]} дн.</b></div>'
                f'<div class="c-rcell"><small>Ставка на день</small><b>{dr}</b></div>'
                f'<a class="c-rbtn" href="/mfo/{o["slug"]}/">Детальніше →</a></div>')
    rows = ''.join(row(o) for o in offers)
    css = '''<style>
  .c-wrap{max-width:1200px;margin:0 auto;padding:0 24px}
  .c-hero{background:linear-gradient(135deg,#fff,#eefaf2);border:1px solid rgba(39,174,96,.18);border-radius:28px;padding:34px 40px;margin:28px 0;box-shadow:0 14px 40px rgba(30,39,46,.08);display:grid;grid-template-columns:.9fr 1.3fr;gap:28px;align-items:center}
  .c-hero h2{margin:0 0 10px;font-size:26px}.c-hero p{margin:0;color:#4a5b54;line-height:1.6;font-size:17px}
  .c-stats{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}
  .c-stat{background:linear-gradient(160deg,#fff,#f0faf4);border-radius:20px;padding:20px 14px;text-align:center;border:1px solid rgba(39,174,96,.22);box-shadow:0 8px 22px rgba(39,174,96,.10)}
  .c-stat i{display:block;font-style:normal;font-size:26px;margin-bottom:6px}
  .c-stat b{display:block;font-size:24px;line-height:1.15;color:#1e8449;white-space:nowrap}.c-stat small{display:block;margin-top:6px;color:#5b6b64;font-size:14px}
  .c-h{font-size:26px;margin:36px 0 14px}
  .c-list{display:flex;flex-direction:column;gap:12px}
  .c-row{display:grid;grid-template-columns:140px minmax(190px,1.5fr) repeat(3,minmax(100px,.8fr)) 150px;gap:16px;align-items:center;background:#fff;border:1px solid rgba(39,174,96,.16);border-radius:20px;padding:14px 20px;box-shadow:0 6px 18px rgba(30,39,46,.05);transition:box-shadow .2s,transform .2s}
  .c-row:hover{box-shadow:0 12px 28px rgba(39,174,96,.16);transform:translateY(-1px)}
  .c-rlogo{height:52px;display:flex;align-items:center;justify-content:center}.c-rlogo img{max-height:48px;max-width:130px;object-fit:contain}
  .c-rname a{font-weight:800;font-size:17px;color:#1b2a23;text-decoration:none}.c-rname a:hover{color:#1e8449}
  .c-rname small{display:block;color:#6b7a73;font-size:12.5px;margin-top:3px;line-height:1.3}
  .c-rpromo{display:inline-block;margin-left:8px;background:#fff7e6;color:#8a5a00;border:1px solid #f5a623;border-radius:999px;padding:2px 9px;font-size:12px;font-weight:700}
  .c-rcell small{display:block;color:#6b7a73;font-size:12px}.c-rcell b{font-size:16px;white-space:nowrap}
  .c-rbtn{display:block;text-align:center;background:linear-gradient(135deg,#f7941d,#ffab40);color:#fff;font-weight:800;padding:12px 10px;border-radius:14px;text-decoration:none;box-shadow:0 6px 16px rgba(247,148,29,.28)}
  .c-note{font-size:13px;color:#6b7a73;margin:24px 0 0;line-height:1.55}
  @media(max-width:1000px){.c-hero{grid-template-columns:1fr;padding:24px 18px}.c-row{grid-template-columns:100px 1fr;gap:10px 14px}.c-rcell{grid-column:span 1}.c-rbtn{grid-column:1/-1}.c-wrap{padding:0 14px}}
  @media(max-width:560px){.c-stats{grid-template-columns:1fr}.c-stat b{font-size:22px}}
</style>'''
    body = f'''{css}
  <div class="c-wrap">
    <section class="c-hero">
      <div><h2>Знайди МФО під свою суму</h2>
        <p>Каталог {len(offers)} МФО, з якими працює TREBA CASH: перша позика в багатьох під акційну ставку. Обери компанію, порівняй умови й подай заявку в 2–3 МФО, щоб збільшити шанс отримати гроші.</p></div>
      <div class="c-stats"><div class="c-stat"><i>🏦</i><b>{len(offers)} МФО</b><small>у каталозі</small></div><div class="c-stat"><i>🎁</i><b>{promo_n} з акцією</b><small>для нових клієнтів</small></div><div class="c-stat"><i>💰</i><b>до {fmt(max_sum)} ₴</b><small>максимальна сума</small></div></div>
    </section>
    <h2 class="c-h">Усі МФО: умови та кредитори</h2>
    <div class="c-list">{rows}</div>
    <p class="c-note">Дані з фіду партнерської мережі станом на {esc(generated[:10])}. Кілька брендів можуть належати одній юридичній особі — про це в матеріалі <a href="/reytynhy/skilky-mfo-v-ukrayini-brendy-i-yurydychni-osoby/">хто стоїть за брендами МФО</a>. Перед заявкою перевір кредитора на сторінці <a href="/perevirka-mfo-reyestr-nbu/">перевірки за реєстром НБУ</a>.</p>
  </div>'''
    return page('/mfo/', 'Каталог МФО: кредит онлайн на картку, умови та ставки | TREBA CASH',
                f'Каталог {len(offers)} МФО: максимальна сума, строк, денна ставка та юридична особа кредитора. Повні умови й реквізити кожної компанії.',
                'Кредит онлайн на картку: каталог МФО України', 'Умови та кредитори. Оновлюється щодня.',
                [('Головна', '/'), ('Усі МФО', None)], body, label='Каталог', robots='index, follow, max-image-preview:large')


def requisites_page(offers, generated):
    cards = []
    for o in sorted(offers, key=lambda x: x['name'].lower()):
        rows = [('Юридична особа', o.get('legal')), ('ЄДРПОУ', o.get('edrpou')), ('Адреса', o.get('address')),
                ('Телефон', o.get('phone')), ('Email', o.get('email'))]
        cards.append(f'<h3 id="{o["slug"]}"><a href="/mfo/{o["slug"]}/">{esc(o["name"])}</a></h3><table class="kv">'
                     + ''.join(f'<tr><th>{k}</th><td>{esc(v)}</td></tr>' for k, v in rows if v) + '</table>')
    body = f'''  <div class="article-wrap"><article class="article">
    <p>Юридичні дані всіх МФО, представлених на TREBA CASH, — для самостійної перевірки перед оформленням кредиту. Статус фінансової установи перевіряй у <a href="https://kis.bank.gov.ua/" target="_blank" rel="noopener">Державному реєстрі фінансових установ НБУ</a> за кодом ЄДРПОУ. Дані станом на {esc(generated[:10])}.</p>
    {''.join(cards)}
  </article></div>'''
    return page('/rekvizyty-partneriv/', 'Реквізити МФО-партнерів: юрособи, ЄДРПОУ, адреси | TREBA CASH',
                'Юридичні особи, коди ЄДРПОУ, адреси та контакти всіх МФО-партнерів TREBA CASH для перевірки в реєстрі НБУ.',
                'Реквізити МФО-партнерів TREBA CASH', 'Юридичні особи, ЄДРПОУ та контакти кредиторів.',
                [('Головна', '/'), ('Реквізити партнерів', None)], body, label='Прозорість')



# ------------------------------------------------------------------ «Ринок МФО» і перевірка МФО (оновлюються щодня зі фіду)
MARKET_PATH = '/rynok-mfo-ukrayiny/'
CHECK_PATH = '/perevirka-mfo-reyestr-nbu/'
MONTHS_UA = ['січня', 'лютого', 'березня', 'квітня', 'травня', 'червня', 'липня', 'серпня', 'вересня', 'жовтня', 'листопада', 'грудня']
MONTHS_UA_NOM = ['січні', 'лютому', 'березні', 'квітні', 'травні', 'червні', 'липні', 'серпні', 'вересні', 'жовтні', 'листопаді', 'грудні']


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def market_page(offers, generated):
    y, m, d = (int(x) for x in generated[:10].split('-'))
    n = len(offers)
    sums = [o['sum'] for o in offers if o.get('sum')]
    terms = [o['term'] for o in offers if o.get('term')]
    promo = sum(1 for o in offers if str(o.get('hasZeroBadge')).lower() == 'true')
    cap = sum(1 for o in offers if o['dmax'] >= LEGAL_DAILY_MAX)

    def tiers(vals, bounds, labels):
        out = []
        lo = 0
        for b, lab in zip(bounds + [10 ** 9], labels):
            out.append((lab, sum(1 for v in vals if lo < v <= b)))
            lo = b
        return out
    st = tiers(sums, [5000, 10000, 30000, 50000], ['до 5 000 ₴', '5 001–10 000 ₴', '10 001–30 000 ₴', '30 001–50 000 ₴', 'понад 50 000 ₴'])
    tt = tiers(terms, [15, 30, 90, 180], ['до 15 днів', '16–30 днів', '31–90 днів', '91–180 днів', 'понад 180 днів'])

    def table(rows, head):
        return ('<div class="table-wrap"><table class="mfo-table"><thead><tr><th>' + head + '</th><th>Кількість МФО</th><th>Частка</th></tr></thead><tbody>'
                + ''.join(f'<tr><td>{esc(a)}</td><td>{c}</td><td>{round(c * 100 / n)}%</td></tr>' for a, c in rows) + '</tbody></table></div>')
    month_g = MONTHS_UA[m - 1]
    month_n = MONTHS_UA_NOM[m - 1]
    body = f'''  <div class="container"><div class="intro-wide">
    <p class="lead">Станом на {d} {month_g} {y} року в нашій базі {n} компаній, що видають кредити онлайн на картку. Нижче — зведені цифри за ними: суми, строки, акції для нових клієнтів. Дані оновлюються щодня автоматично.</p>
  </div></div>
  <div class="article-wrap"><article class="article">
    <h2>Головні цифри станом на {d} {month_g} {y}</h2>
    <ul>
      <li><strong>{n} МФО</strong> у базі партнерської мережі, з якою працює TREBA CASH.</li>
      <li><strong>Медіанна максимальна сума — {fmt(round(_median(sums)))} ₴</strong>, найбільша — {fmt(max(sums))} ₴. Це верхня межа, новим клієнтам зазвичай схвалюють менше.</li>
      <li><strong>Медіанний максимальний строк — {round(_median(terms))} днів</strong>, найдовший — {max(terms)} днів.</li>
      <li><strong>{promo} з {n} МФО ({round(promo * 100 / n)}%)</strong> мають акцію для нових клієнтів, найчастіше — перша позика зі зниженою ставкою.</li>
      <li><strong>{cap} МФО</strong> показують верхню межу ставки на рівні законного максимуму — 1% на день (Закон №3498-IX).</li>
    </ul>
    <h2>Скільки можна взяти: розподіл за максимальною сумою</h2>
    {table(st, 'Максимальна сума')}
    <h2>На який строк: розподіл за максимальним строком</h2>
    {table(tt, 'Максимальний строк')}
    <h2>Як читати ці цифри</h2>
    <p>Максимальна сума й строк — це верхня межа з умов компанії. Першу позику майже завжди дають на меншу суму й коротший строк, а ліміт збільшують після вчасного погашення. Акційна ставка зазвичай діє лише на першу позику й лише для нових клієнтів, тому перед підписанням перевір, що буде після акції. Орієнтовну переплату за твоїми умовами порахує <a href="/kalkulyator-perepaty-mikrokredytu/">калькулятор переплати мікрокредиту</a>.</p>
    <p>Перед заявкою варто перевірити компанію: <a href="{CHECK_PATH}">перевірка МФО за реєстром НБУ</a>. Усі актуальні пропозиції з фільтрами — на сторінці <a href="/kredyt-onlayn/">кредит онлайн: топ-10 МФО</a>.</p>
    <h2>Звідки дані</h2>
    <p>Цифри рахуються з фіду партнерської мережі PDL Profit, який оновлюється щодня; сторінка перебудовується автоматично. Ми не перевіряємо умови вручну, тому остаточні параметри завжди дивись у паспорті споживчого кредиту на сайті компанії. Дані мають інформаційний характер і не є фінансовою консультацією.</p>
  </article></div>'''
    faqs = [(f'Скільки МФО працює в Україні?', f'У нашій базі станом на {d} {month_g} {y} року — {n} компаній, що видають кредити онлайн. Це не весь ринок, а ті, з ким працює партнерська мережа.'),
            ('Яка типова максимальна сума мікрокредиту?', f'Медіана максимальної суми за базою — {fmt(round(_median(sums)))} ₴. Новим клієнтам зазвичай дають значно менше.'),
            ('Яка максимальна ставка за мікрокредит?', 'Закон №3498-IX обмежує денну процентну ставку за споживчим кредитом на рівні 1% на день.')]
    title = f'Ринок МФО України: суми, строки та акції у {month_n} {y}'
    desc = f'Скільки МФО видають кредити онлайн, типові суми й строки, частка компаній з акцією для нових клієнтів. Свіжі цифри станом на {d} {month_g} {y}.'
    return page(MARKET_PATH, title, desc, f'Ринок МФО України: що змінилось у {month_n} {y}',
                f'Оновлено {esc(generated[:10])} зі фіду партнерської мережі', [('Головна', '/'), ('Ринок МФО', None)], body, faqs, label='Аналітика')


def check_page(offers, generated):
    import json as _j
    data = [{'n': o['name'], 'l': o.get('legal') or '', 'e': o.get('edrpou') or ''} for o in sorted(offers, key=lambda x: x['name'].lower())]
    js_data = _j.dumps(data, ensure_ascii=False).replace('</', '<\\/')
    body = f'''  <div class="container" style="margin-top:24px">
    <section class="tc-check" aria-labelledby="chk-title">
      <h2 id="chk-title" style="margin-top:0">Знайди компанію за назвою, юридичною особою або ЄДРПОУ</h2>
      <input id="chk-q" type="text" placeholder="Назва, юрособа або код ЄДРПОУ" autocomplete="off" style="width:100%;padding:14px 16px;border:1.5px solid rgba(39,174,96,.3);border-radius:12px;font:inherit;font-size:16px">
      <div id="chk-out" aria-live="polite" style="margin-top:14px"></div>
      <p style="font-size:13px;color:#5a6b64;margin:14px 0 0">Пошук працює по компаніях-партнерах TREBA CASH ({len(offers)} МФО). Якщо компанії тут немає, це ще не означає, що вона нелегальна: перевір її в <a href="https://kis.bank.gov.ua/" target="_blank" rel="noopener">державному реєстрі фінансових установ НБУ</a>.</p>
    </section>
  </div>
  <div class="article-wrap"><article class="article">
    <h2>Як перевірити МФО в реєстрі НБУ за 2 хвилини</h2>
    <ol>
      <li><strong>Знайди код ЄДРПОУ кредитора.</strong> Він має бути на сайті компанії, у договорі та в паспорті споживчого кредиту. Для партнерів TREBA CASH коди зібрані на сторінці <a href="/rekvizyty-partneriv/">реквізити партнерів</a>.</li>
      <li><strong>Відкрий реєстр.</strong> Державний реєстр фінансових установ веде Національний банк: <a href="https://kis.bank.gov.ua/" target="_blank" rel="noopener">kis.bank.gov.ua</a>.</li>
      <li><strong>Введи ЄДРПОУ або назву юридичної особи.</strong> Звір, що юрособа в реєстрі збігається з тією, що вказана в договорі.</li>
      <li><strong>Перевір вид діяльності.</strong> У картці має бути право надавати фінансові кредити, зокрема за рахунок залучених коштів і за власні кошти.</li>
      <li><strong>Зберігай підтвердження.</strong> Зроби знімок екрана з реєстру разом з датою: він знадобиться, якщо виникнуть суперечки.</li>
    </ol>
    <h2>Тривожні ознаки</h2>
    <ul>
      <li>Просять передоплату чи «страховий внесок» до видачі кредиту: законна МФО цього не робить.</li>
      <li>На сайті немає юридичної особи, ЄДРПОУ й адреси.</li>
      <li>Ставка в договорі вища за 1% на день або є платежі, про які не казали (<a href="/kalkulyator-perepaty-mikrokredytu/">перевір на калькуляторі</a>).</li>
      <li>Тиснуть підписати договір негайно й не дають паспорт споживчого кредиту.</li>
    </ul>
    <p>Докладніше — у матеріалах <a href="/propozytsiyi/yak-pereviryty-litsenziyu-mfo/">як перевірити ліцензію МФО</a> та <a href="/blog/oznaky-shahrajskoyi-mfo/">ознаки шахрайської МФО</a>. Матеріал має інформаційний характер. Закон №3498-IX та Закон «Про споживче кредитування» №1734-VIII: <a href="https://zakon.rada.gov.ua/laws/show/3498-20" target="_blank" rel="noopener">zakon.rada.gov.ua</a>.</p>
  </article></div>
  <style>.tc-check{{background:linear-gradient(160deg,#fff,#f1faf5);border:1px solid rgba(39,174,96,.18);border-radius:26px;padding:28px;box-shadow:0 16px 46px rgba(30,39,46,.07)}}.chk-card{{background:#fff;border:1px solid rgba(39,174,96,.2);border-radius:14px;padding:14px 18px;margin-top:10px}}.chk-card b{{display:block}}.chk-none{{background:rgba(243,156,18,.12);border-radius:14px;padding:14px 18px}}@media(max-width:640px){{.tc-check{{padding:20px 16px}}}}</style>
  <script>
  (function(){{
    var D={js_data};
    function esc(s){{return String(s).replace(/[&<>"]/g,function(c){{return {{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[c]}})}}
    function norm(s){{return s.toLowerCase().replace(/[«»"'\\s.]/g,'')}}
    var q=document.getElementById('chk-q'),out=document.getElementById('chk-out');
    function run(){{
      var v=norm(q.value);
      if(v.length<2){{out.innerHTML='';return}}
      var r=D.filter(function(o){{return norm(o.n).indexOf(v)>-1||norm(o.l).indexOf(v)>-1||(o.e&&o.e.indexOf(q.value.replace(/\\s/g,''))>-1)}}).slice(0,6);
      if(!r.length){{out.innerHTML='<div class="chk-none">У базі партнерів TREBA CASH такої компанії немає. Перевір її за кодом ЄДРПОУ в <a href="https://kis.bank.gov.ua/" target="_blank" rel="noopener">реєстрі НБУ</a>.</div>';return}}
      out.innerHTML=r.map(function(o){{return '<div class="chk-card"><b>'+esc(o.n)+'</b>'+(o.l?esc(o.l):'Юридична особа уточнюється')+(o.e?' · ЄДРПОУ '+esc(o.e):'')+'<br><a href="https://kis.bank.gov.ua/" target="_blank" rel="noopener">Звірити в реєстрі НБУ →</a></div>'}}).join('');
    }}
    q.addEventListener('input',run);
  }})();
  </script>'''
    faqs = [('Де перевірити, чи легальна МФО?', 'У державному реєстрі фінансових установ Національного банку України (kis.bank.gov.ua). Шукай за кодом ЄДРПОУ або назвою юридичної особи.'),
            ('Чи достатньо перевірити лише назву бренду?', 'Ні. Бренд може належати одній юридичній особі разом з іншими брендами. Звіряй код ЄДРПОУ юрособи з договором і реєстром.'),
            ('Що робити, якщо компанії немає в реєстрі?', 'Не передавай паспортні дані й не оформлюй кредит. Про підозрілий сайт можна повідомити Національний банк.'),
            ('Чи може легальна МФО просити передоплату за схвалення?', 'Ні. Платежі, яких немає в договорі, вимагати заборонено, а передоплата за «гарантоване схвалення» — ознака шахрайства.')]
    title = 'Перевірка МФО за реєстром НБУ: пошук за ЄДРПОУ і назвою'
    desc = 'Перевір кредитора перед заявкою: пошук за назвою, юрособою чи ЄДРПОУ, покрокова інструкція перевірки в реєстрі НБУ і тривожні ознаки шахраїв.'
    return page(CHECK_PATH, title, desc, 'Перевірка МФО за реєстром НБУ: як не потрапити на шахраїв',
                'Пошук за партнерами TREBA CASH і покрокова перевірка в державному реєстрі.', [('Головна', '/'), ('Перевірка МФО', None)], body, faqs, label='Інструмент')


# ------------------------------------------------------------------ SEO-вітрина (окремо від рекламної /porivnyannya-mfo/)
VITRINE_PATH = '/kredyt-onlayn/'


VITRINE_TOP_N = 10
VITRINE_HIDDEN = {2230, 3967, 2236, 3055}  # Mybiz, Minibank, Bizpozyka, Loanplus (21.12.2026) — приховані (як TC_AD_HIDDEN на /porivnyannya-mfo/)
# Добірки /kredyt-onlayn/ без повторів (рішення власника 10.12.2026):
# у кожній вкладці спершу 2 офери з ТОП-20 менеджера PDL, далі 3 з підвищеною ставкою; кожен офер — лише в одній вкладці.
# Офери з підвищеною ставкою PDL (ставка, ₴)
VITRINE_RAISED = ['Loanplus', 'SlonCredit', 'Firstcredit', 'Prostocredit', 'CreditKasa', 'ТвояПозика',
                  'ШвидкоГроші', 'Creditplus', 'Moneyveo']
# ТОП-20 менеджера PDL за грудень 2026: назва → (EPC, USD; CR, %). Тих, кого немає у фіді, пропускаємо.
VITRINE_TOP20 = {
    'ТвояПозика': (1.60, 2.06), 'Lightcredo': (1.60, 1.99), 'FINX 2': (1.36, 2.78), 'SelfieCredit': (1.36, 2.27),
    'Moneyveo': (1.12, 2.17), 'Crypsee': (1.10, 3.01), 'CreditKasa': (1.03, 1.85), 'ШвидкоГроші': (0.96, 2.43),
    'MyCredit': (0.92, 2.71), 'Credit7': (0.92, 1.72), 'Ariba': (0.89, 2.01), 'E-groshi': (0.74, 1.21),
    'Creditplus': (0.74, 2.75), 'Funnymoney': (0.72, 1.80), 'Finbert': (0.69, 2.30), 'Rocketmoney': (0.67, 2.01),
    'Beecredit': (0.67, 2.47), 'Ewacash': (0.66, 3.09), 'AlexCredit': (0.64, 1.70), 'Нові кредити': (0.64, 2.99),
}
# Новизна на ринку: копія MFO_SENIORITY з /porivnyannya-mfo/ (більше = новіше)
VITRINE_SENIORITY = {'Minibank': 48, 'Finstep.Space': 47, 'FreshCash': 46, 'Ranok': 44, 'Pango': 43, 'Ariba': 42, 'Freestyle Credit': 41, 'Rocketmoney': 40, 'Amigo': 39, 'Lehko': 38, 'Aerocash': 36, 'FinClick': 35, 'Funnymoney': 34, 'Turbogroshi': 33, 'Loanplus': 33.5, 'Firstcredit': 32, 'Treba': 31, 'SelfieCredit': 30, 'Mybiz': 29, 'Ewacash': 28, 'Starfin': 27, 'Suncredit': 26, 'Finmarket': 25, 'TOP1': 24, 'Prostocredit': 23, 'LimonCredit': 22, 'Credit7': 21, 'Aviracredit': 20, 'Finbert': 19, 'LoviLave': 18, 'E-groshi': 17, 'SlonCredit': 16, 'Microcash': 15, 'Нові кредити': 14, 'Cly': 13, 'Creditplus': 12, 'AlexCredit': 11, 'CreditKasa': 10, 'Bizpozyka': 9, 'ТвояПозика': 8, 'MILOAN': 7, 'Tengo': 6, 'MyCredit': 5, 'Clickcredit': 4, 'Moneyveo': 3, 'Credos': 2, 'Cashpoint': 1, 'ШвидкоГроші': 0}
# Підвищені поза ТОП-20: зафіксовані показники мережі PDL з фіду на 09.12.2026 (EPC, ₴; CR, %) — щоб добірки не зсувалися щодня.
# У порядку підвищених вони йдуть після тих, що є в ТОП-20 (ті — за таблицею менеджера). Рішення власника 10.12.2026.
VITRINE_RAISED_EXTRA = {'Loanplus': (22.44, 4.69), 'SlonCredit': (44.28, 2.08), 'Firstcredit': (23.09, 3.88),
                        'Prostocredit': (8.78, 0.76)}
# Офери, що реально апрувлять наш рекламний трафік (PDL 22.11–20.12; рішення власника 21.12.2026) —
# угорі вкладок «Рекомендовані» і «Популярні». У «Нові на ринку» не ставимо: Credos і ШвидкоГроші не нові.
# 29.12.2026 (рішення власника): FinClick (1 500 ₴) першим, Credos із 1-го на 3-тє місце — з ним група «Рейтинг» давала
# у середньому 448 ₴ за апрув проти 884 ₴ у «Нові МФО». Переглянути ~12.01.2027. За кордоном Credos лишається першим (VITRINE_JS).
VITRINE_AD_CONVERTERS = ['FinClick', 'ШвидкоГроші', 'Credos', 'Rocketmoney', 'Finbert']
# «Нові на ринку»: спершу новіші МФО, що апрувлять наш рекламний трафік (рішення власника 24.12.2026), далі — за новизною.
VITRINE_AD_CONVERTERS_NEW = ['FinClick', 'Rocketmoney']


def pin_converters(lst, names=VITRINE_AD_CONVERTERS):
    rank = {n: i for i, n in enumerate(names)}
    pinned = sorted([o for o in lst if o['name'] in rank], key=lambda o: rank[o['name']])
    return pinned + [o for o in lst if o['name'] not in rank]


def vitrine_tops(offers):
    """Три вкладки (рішення власника 10.12.2026), по 10 оферів серед усіх оферів партнерки (без прихованих):
    Рекомендовані — за EPC мережі PDL, Популярні — за CR мережі, Нові на ринку — за новизною (MFO_SENIORITY).
    Офери з ТОП-20 менеджера та з підвищеною ставкою позначаються на картці (vitrine_mark)."""
    pool = [o for o in offers if int(o.get('id') or 0) not in VITRINE_HIDDEN]
    n = VITRINE_TOP_N
    rec = pin_converters(sorted(pool, key=lambda o: (-float(o.get('epcNet') or 0), -float(o.get('crNet') or 0))))[:n]
    pop = pin_converters(sorted(pool, key=lambda o: (-float(o.get('crNet') or 0), -float(o.get('epcNet') or 0))))[:n]
    new = pin_converters(sorted(pool, key=lambda o: -VITRINE_SENIORITY.get(o['name'], -1)), VITRINE_AD_CONVERTERS_NEW)[:n]
    return [('rekomendovani', 'Рекомендовані', rec), ('populyarni', 'Популярні', pop), ('novi', 'Нові на ринку', new)]


def vitrine_mark(o):
    if o['name'] in VITRINE_RAISED:
        return '<div class="v-mark v-mark-gold">⭐ Вибір TREBA CASH</div>'
    if o['name'] in VITRINE_TOP20:
        return '<div class="v-mark v-mark-top">🏆 ТОП партнерки</div>'
    return ''


def vitrine_card(o, pos):
    promo = str(o.get('hasZeroBadge')).lower() == 'true'
    return (f'<div class="offer-card v-card" data-sum="{o["sum"]}" data-term="{o["term"]}" data-promo="{1 if promo else 0}" '
            f'data-rate="{o["dmin"]}" data-pos="{pos}" data-name="{esc(o["name"])}">'
            f'<div class="offer-logo-wrap"><img src="{esc(o["logo"])}" alt="{esc(o["name"])}" loading="lazy" width="120" height="48" onerror="this.style.display=\'none\'"></div>'
            f'{vitrine_mark(o)}'
            f'<div class="offer-badge">{esc(badge(o))}</div>'
            f'<div class="offer-stats"><div class="row">Макс. сума <b>до {fmt(o["sum"])} ₴</b></div>'
            f'<div class="row">На строк <b>до {o["term"]} дн.</b></div>'
            f'<div class="row">Ставка від <b>{pct(o["dmin"])}% / день</b></div></div>'
            f'<a class="offer-btn" href="{esc(o["ref"])}" data-offer="{esc(o["name"])}" data-pos="{pos}" target="_blank" rel="sponsored nofollow noopener noreferrer">Отримати гроші</a>'
            f'<a class="offer-info" href="/mfo/{o["slug"]}/">Умови {esc(o["name"])}</a></div>')


VITRINE_JS = r'''<script>
(function(){
  var tabs=[].slice.call(document.querySelectorAll('[data-tab]'));
  var grids=[].slice.call(document.querySelectorAll('.v-grid'));
  function fmt(n){return new Intl.NumberFormat('uk-UA').format(Math.round(n));}
  function pct(r){var v=((r.value-r.min)/(r.max-r.min))*100; r.style.setProperty('--pct',v+'%');}
  function show(k){
    var btn=null; tabs.forEach(function(b){if(b.dataset.tab===k) btn=b;}); if(!btn) return false;
    tabs.forEach(function(b){var on=b===btn; b.classList.toggle('active',on); b.setAttribute('aria-selected',on?'true':'false');});
    grids.forEach(function(g){g.hidden=g.id!=='grid-'+k;}); return true;
  }
  tabs.forEach(function(btn){
    btn.addEventListener('click',function(){
      show(btn.dataset.tab);
      try{history.replaceState(null,'',location.pathname+location.search+'#'+btn.dataset.tab);}catch(e){}
    });
  });
  var ALIAS={top:'rekomendovani',recommendations:'populyarni',new:'novi',top1:'rekomendovani',top2:'populyarni',raised:'novi'};
  var qp=(location.search.match(/[?&]tab=([a-z0-9]+)/)||[])[1];
  var h=(location.hash||'').slice(1);
  if(!h&&qp) h=qp;
  // Якщо рекламна система дописала мітки після якоря (#novi?utm_…), переносимо їх у query до запуску utm.js
  var q=h.search(/[?&]/);
  if(q>-1){
    var extra=h.slice(q+1); h=h.slice(0,q);
    try{history.replaceState(null,'',location.pathname+(location.search?location.search+'&':'?')+extra+'#'+h);}catch(e){}
  }
  h=ALIAS[h]||h;
  if(h && show(h)){
    var go=function(){var el=document.getElementById('pidbir'); if(el) el.scrollIntoView({block:'start'});};
    go(); window.addEventListener('load',go);
  }
  // За кордоном (часовий пояс не український; Кишинів рахуємо як Україну) першим лишається Credos: там він апрувить найкраще
  try{
    var tz=Intl.DateTimeFormat().resolvedOptions().timeZone||'';
    if(/^[A-Z][A-Za-z]+\//.test(tz) && !/^Etc\//.test(tz) && !/^Europe\/(Kyiv|Kiev|Uzhgorod|Zaporozhye|Simferopol|Chisinau)$/.test(tz)){
      ['rekomendovani','populyarni'].forEach(function(k){
        var g=document.getElementById('grid-'+k), c=g&&g.querySelector('.v-card[data-name="Credos"]');
        if(c) g.insertBefore(c,g.firstElementChild);
      });
    }
  }catch(e){}
  var seen={}, cards=[].slice.call(document.querySelectorAll('.v-card')).filter(function(c){var k=c.dataset.name; if(seen[k]) return false; seen[k]=1; return true;});
  var ca=document.getElementById('c-sum'), cd=document.getElementById('c-days');
  function calc(){
    var a=+ca.value||0, d=+cd.value||0; pct(ca); pct(cd);
    document.getElementById('c-sum-out').textContent=fmt(a)+' ₴';
    document.getElementById('c-days-out').textContent=d+' дн.';
    document.getElementById('c-promo').textContent=fmt(a+a*0.0001*d)+' ₴';
    document.getElementById('c-max').textContent=fmt(a+a*0.01*d)+' ₴';
    document.getElementById('c-max-int').textContent=fmt(a*0.01*d)+' ₴';
    var m=0; cards.forEach(function(c){ if(+c.dataset.sum>=a && +c.dataset.term>=d) m++; });
    document.getElementById('c-match').textContent=m;
  }
  ca.addEventListener('input',calc); cd.addEventListener('input',calc); calc();
})();
</script>'''

# Стиль — як на рекламній вітрині /porivnyannya-mfo/: Unbounded для заголовків і чисел,
# скляна картка калькулятора, слайдери з білою кнопкою, фільтри-«пігулки» замість випадаючих списків.
VITRINE_CSS = '''<style>
.v-grid[hidden]{display:none!important}
.v-mark{display:inline-block;margin:0 0 6px;padding:4px 10px;border-radius:999px;font:800 11px 'Manrope',sans-serif}
.v-mark-gold{background:linear-gradient(120deg,#f5b942,#ffcf6e);color:#5c3d00}
.v-mark-top{background:rgba(39,174,96,.12);color:#1e8449}
.v-tabs{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 10px}
@media(max-width:640px){.v-tabs{display:grid;grid-template-columns:1fr 1fr 1fr}.v-tabs .sort-btn{justify-content:center;padding:9px 6px;font-size:12px}}
.hero h1{font-family:'Unbounded',sans-serif;font-weight:900;letter-spacing:-0.03em;line-height:1.08}
.offers-title,.article h2,.v-section-title{font-family:'Unbounded',sans-serif;font-weight:900;letter-spacing:-.02em}
.calc-card{position:relative;background:rgba(255,255,255,.88);backdrop-filter:blur(24px);-webkit-backdrop-filter:blur(24px);border:1px solid rgba(255,255,255,.7);border-radius:32px;padding:36px 40px 40px;box-shadow:0 30px 80px rgba(13,21,18,.12),0 10px 30px rgba(39,174,96,.1);margin:0 0 26px}
.calc-card::before{content:'';position:absolute;inset:0;border-radius:32px;padding:1px;background:linear-gradient(135deg,rgba(46,204,113,.5),rgba(245,185,66,.3),transparent);-webkit-mask:linear-gradient(#fff 0 0) content-box,linear-gradient(#fff 0 0);-webkit-mask-composite:xor;mask-composite:exclude;pointer-events:none}
.calc-title{display:flex;align-items:center;gap:10px;font-family:'Unbounded',sans-serif;font-size:20px;font-weight:900;color:#1a2421;margin:0 0 6px}
.calc-sub{font-size:14px;color:#5a6b64;margin:0 0 26px}
.calc-grid{display:grid;grid-template-columns:1fr 1fr;gap:28px;align-items:end}
.calc-field label{display:flex;justify-content:space-between;align-items:baseline;font-size:13px;font-weight:800;color:#1a2421;margin-bottom:12px}
.calc-field label .val{color:#1e8449;font-family:'Unbounded',sans-serif;font-size:15px}
.calc-card input[type=range]{-webkit-appearance:none;appearance:none;width:100%;height:8px;border-radius:99px;background:linear-gradient(90deg,#27ae60 0%,#27ae60 var(--pct,50%),#e3ece6 var(--pct,50%),#e3ece6 100%);outline:none;cursor:pointer;margin:6px 0}
.calc-card input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:26px;height:26px;border-radius:50%;background:#fff;border:4px solid #27ae60;box-shadow:0 4px 14px rgba(39,174,96,.4);cursor:grab;transition:transform .15s}
.calc-card input[type=range]::-webkit-slider-thumb:hover{transform:scale(1.15)}
.calc-card input[type=range]::-moz-range-thumb{width:26px;height:26px;border-radius:50%;background:#fff;border:4px solid #27ae60;box-shadow:0 4px 14px rgba(39,174,96,.4);cursor:grab}
.calc-results{margin-top:28px;padding-top:26px;border-top:1px dashed rgba(39,174,96,.25);display:grid;grid-template-columns:repeat(4,1fr);gap:16px}
.calc-result{text-align:center;padding:14px 10px;border-radius:16px;background:rgba(39,174,96,.06)}
.calc-result b{display:block;font-family:'Unbounded',sans-serif;font-size:clamp(16px,2vw,22px);font-weight:900;color:#1e8449}
.calc-result span{display:block;margin-top:6px;font-size:11.5px;line-height:1.35;color:#5a6b64;font-weight:700}
.calc-result.gold b{color:#f5b942}
.calc-hint{font-size:12px;color:#5a6b64;margin-top:14px;text-align:center}
.filter-row{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:0 0 12px}
.filter-label{font-size:13px;font-weight:800;color:#5a6b64;margin-right:6px}
.sort-btn{display:inline-flex;align-items:center;gap:6px;padding:9px 18px;border-radius:999px;border:2px solid rgba(39,174,96,.2);background:#fff;color:#5a6b64;font:700 13px 'Manrope',sans-serif;cursor:pointer;transition:.2s}
.sort-btn:hover{border-color:#27ae60;color:#27ae60}
.sort-btn.active{background:linear-gradient(90deg,#27ae60,#2ecc71);color:#fff;border-color:transparent;box-shadow:0 4px 14px rgba(39,174,96,.3)}
.promo-filter-label{display:inline-flex;align-items:center;gap:10px;padding:9px 18px 9px 14px;border-radius:999px;border:2px solid rgba(245,185,66,.4);background:linear-gradient(120deg,rgba(245,185,66,.1),rgba(255,207,110,.06));cursor:pointer;font-size:13px;font-weight:800;color:#8a6100}
.promo-filter-label:hover{border-color:#f5b942;background:rgba(245,185,66,.15)}
.promo-filter-label input[type=checkbox]{appearance:none;-webkit-appearance:none;width:20px;height:20px;border-radius:6px;border:2px solid rgba(245,185,66,.6);background:#fff;cursor:pointer;position:relative;flex-shrink:0;margin:0}
.promo-filter-label input[type=checkbox]:checked{background:linear-gradient(120deg,#f5b942,#ffcf6e);border-color:#f5b942}
.promo-filter-label input[type=checkbox]:checked::after{content:'✓';position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#5c3d00;font-size:13px;font-weight:900}
.v-count{font-size:14px;margin:4px 0 16px;color:#5a6b64}.v-count b{font-family:'Unbounded',sans-serif;color:#1e8449}
.v-filters{margin:0 0 8px}
@media(max-width:860px){.calc-card{padding:26px 20px 28px;border-radius:24px}.calc-grid{grid-template-columns:1fr;gap:18px}.calc-results{grid-template-columns:repeat(2,1fr)}
.filter-row{display:grid;grid-template-columns:1fr 1fr;gap:8px}.filter-row .filter-label,.filter-row .promo-filter-label{grid-column:1/-1}.filter-row .sort-btn{justify-content:center;padding:9px 8px;font-size:12px}}
</style>'''


def vitrine_page(offers, generated):
    tops = vitrine_tops(offers)
    shown = []
    for _, _, lst in tops:
        for o in lst:
            if o not in shown:
                shown.append(o)
    tab_btns = ''.join(f'<button type="button" class="sort-btn{" active" if i == 0 else ""}" role="tab" data-tab="{k}" '
                       f'aria-selected="{"true" if i == 0 else "false"}" aria-controls="grid-{k}">{t}</button>' for i, (k, t, _) in enumerate(tops))
    grids = ''.join(f'<div class="offers-grid v-grid" id="grid-{k}" role="tabpanel"{"" if i == 0 else " hidden"}>'
                    + ''.join(vitrine_card(o, f'{k}{j + 1}') for j, o in enumerate(lst)) + '</div>' for i, (k, _, lst) in enumerate(tops))
    offers = shown
    max_sum = max(o['sum'] for o in offers)
    max_term = max(o['term'] for o in offers)
    rows = ''.join(f'<tr><td>{esc(o["name"])}</td><td>до {fmt(o["sum"])} ₴</td><td>до {o["term"]} дн.</td>'
                   f'<td>від {pct(o["dmin"])}%</td><td>{"так" if str(o.get("hasZeroBadge")).lower() == "true" else "—"}</td>'
                   f'<td>{esc(o.get("legal") or "—")}</td></tr>' for o in offers)
    facts = ('<section class="law-facts"><h2>Що каже закон</h2><ul>'
             '<li><strong>Денна ставка — не більше 1%.</strong> Таке обмеження діє з 20.08.2024 за Законом №3498-IX. Якщо бачиш вищу ставку — це застарілі дані або порушення.</li>'
             '<li><strong>Жодних платежів поза договором.</strong> Кредитор не може вимагати платежі, яких немає в договорі чи в розрахунку денної ставки.</li>'
             '<li><strong>14 днів, щоб відмовитися.</strong> Стаття 15 закону про споживче кредитування дозволяє відмовитися від договору протягом 14 календарних днів без пояснення причин.</li>'
             '<li><strong>Ліцензія — у реєстрі НБУ.</strong> Перевіряй кредитора за кодом ЄДРПОУ в Державному реєстрі фінансових установ.</li></ul>'
             '<p class="law-src"><strong>Джерела:</strong> <a href="https://zakon.rada.gov.ua/laws/show/3498-20" target="_blank" rel="noopener">Закон №3498-IX</a>; '
             '<a href="https://zakon.rada.gov.ua/laws/show/1734-19" target="_blank" rel="noopener">Закон «Про споживче кредитування»</a>; '
             '<a href="https://kis.bank.gov.ua/" target="_blank" rel="noopener">Реєстр НБУ</a>.</p></section>')
    body = f'''  <div class="container">
    <div class="intro-wide">
      <p class="lead">Три добірки по 10 МФО: рекомендовані (за EPC), найпопулярніші (за CR) і нові на ринку. Суми до {fmt(max_sum)} ₴ на строк до {max_term} днів, перша позика в багатьох компаніях — під акційну ставку. Порівняй вартість у калькуляторі та подай заявку в 2–3 МФО.</p>
    </div>
    <p class="trust-line" style="margin:0 0 14px;font-weight:600;color:#1e8449">✓ Тільки МФО з чинною ліцензією Національного банку України · ✓ Актуальні умови кредитування · ✓ Безкоштовний підбір</p>
    <section id="stroky-vartist" class="terms-box" aria-labelledby="terms-title" style="border:2px solid #27ae60;border-radius:16px;padding:18px 22px;margin:0 0 24px;background:#f4fbf6;font-weight:700">
      <h2 id="terms-title" style="margin:0 0 10px;font-size:20px">Строки та вартість кредиту</h2>
      <p style="margin:0 0 8px">Мінімальний строк повернення за представленими пропозиціями — 61 день, максимальний — 300 днів. Вартість кредиту складається з відсотків за фактичний період користування коштами; додаткові комісії за видачу та погашення не стягуються.</p>
      <p style="margin:0 0 8px">Реальна річна ставка (APR) розраховується з урахуванням усіх обов'язкових платежів. Максимальне значення APR серед пропозицій на сайті вказане у блоці «Умови кредитування» — звіряйте його з умовами договору перед підписанням.</p>
      <p style="margin:0">Приклад: кредит 10 000 ₴ на 90 днів за ставкою 0,01% на добу — відсотки 90 ₴, до повернення 10 090 ₴, комісії 0 ₴.</p>
    </section>
    <section class="calc-card" aria-labelledby="calc-title">
      <h2 class="calc-title" id="calc-title"><span aria-hidden="true">🧮</span> Калькулятор вартості кредиту</h2>
      <p class="calc-sub">Обери суму та строк — побачиш, скільки повернути, і скільки МФО дають такі умови.</p>
      <div class="calc-grid">
        <div class="calc-field"><label for="c-sum">Сума кредиту <span class="val" id="c-sum-out"></span></label><input id="c-sum" type="range" min="500" max="{max_sum}" step="500" value="5000"></div>
        <div class="calc-field"><label for="c-days">Строк <span class="val" id="c-days-out"></span></label><input id="c-days" type="range" min="5" max="395" step="5" value="30"></div>
      </div>
      <div class="calc-results" aria-live="polite">
        <div class="calc-result"><b id="c-promo"></b><span>до повернення за акцією 0,01%/день</span></div>
        <div class="calc-result"><b id="c-max"></b><span>до повернення за 1%/день (максимум за законом)</span></div>
        <div class="calc-result"><b id="c-max-int"></b><span>відсотки за 1%/день</span></div>
        <div class="calc-result gold"><b id="c-match"></b><span>МФО з топу з такою сумою і строком</span></div>
      </div>
      <p class="calc-hint">Розрахунок орієнтовний: сума × денна ставка × дні. Точні умови — у паспорті споживчого кредиту. <a href="#stroky-vartist">Строки та вартість кредиту →</a></p>
    </section>
    <section id="pidbir" class="offers-section" style="scroll-margin-top:90px">
      <h2 class="offers-title">Підбір кредиту онлайн</h2>
      <p class="offers-sub">Дані оновлюються щодня автоматично · оновлено {esc(generated[:10])}</p>
      <div class="filter-row v-tabs" role="tablist" aria-label="Добірки МФО">{tab_btns}</div>
      <p class="v-count" style="font-size:13px;color:#5a6b64">Рекомендовані — за оцінкою TREBA CASH з урахуванням умов і партнерської співпраці; популярні — за статистикою мережі партнерів; нові — компанії, що нещодавно з'явилися на ринку.</p>
      {grids}
    </section>
  </div>
  <div class="article-wrap"><article class="article">
    <h2>Як обрати кредит онлайн: 4 кроки</h2>
    <ol>
      <li><strong>Визнач суму і дату повернення.</strong> Бери рівно стільки, скільки потрібно, і строк — до дня, коли точно матимеш гроші.</li>
      <li><strong>Порівняй вартість у гривнях,</strong> а не відсоток на банері: калькулятор вище показує найкращий і найгірший законний сценарій.</li>
      <li><strong>Перевір кредитора в реєстрі НБУ</strong> за кодом ЄДРПОУ — реквізити всіх МФО є на сторінці <a href="/rekvizyty-partneriv/">реквізити партнерів</a>.</li>
      <li><strong>Подай 2–3 заявки, а не 10.</strong> У кожної МФО свій скоринг, але десятки запитів за день знижують шанси.</li>
    </ol>
    <h2>Умови МФО з топ-добірок</h2>
    <div class="table-wrap"><table class="mfo-table"><thead><tr><th>МФО</th><th>Сума</th><th>Строк</th><th>Ставка на день</th><th>Акція</th><th>Кредитор</th></tr></thead><tbody>{rows}</tbody></table></div>
    <p>Денна ставка показана за даними партнерської мережі й не вище граничних 1% на день. Точні умови, реальну річну процентну ставку і графік дивись у паспорті споживчого кредиту до підписання. Як ми відбираємо пропозиції — у <a href="/reytynhy/metodolohiya-reytyngiv-treba-cash/">методології</a>.</p>
    {facts}
    <h2>Корисне перед заявкою</h2>
    <ul>
      <li><a href="/propozytsiyi/kredyt-onlayn-bez-vidmovy/">Кредит без відмови: що насправді означає «гарантоване схвалення»</a></li>
      <li><a href="/propozytsiyi/kredyt-z-poganoyu-ki/">Кредит з поганою кредитною історією</a></li>
      <li><a href="/propozytsiyi/skilky-koshtuye-kredyt-onlayn-vidsotky-mfo/">Скільки насправді коштує кредит онлайн</a></li>
      <li><a href="/blog/how-to-get-out-of-mfo-debt-trap/">Як вийти з боргів за мікрокредитами</a></li>
      <li><a href="/kalkulyator-perepaty-mikrokredytu/">Калькулятор переплати мікрокредиту</a></li>
      <li><a href="/perevirka-mfo-reyestr-nbu/">Перевірка МФО за реєстром НБУ</a></li>
      <li><a href="/rynok-mfo-ukrayiny/">Ринок МФО України: свіжі цифри</a></li>
    </ul>
    <h2>Важлива інформація</h2>
    <p>Наведені на сайті суми, строки, процентні ставки та інші параметри мають виключно інформаційний характер. Кредитори можуть змінювати умови без попереднього повідомлення — актуальні дані завжди на офіційному сайті відповідної фінансової компанії. Порядок відображення пропозицій може формуватися з урахуванням різних факторів: актуальності інформації, умов кредитування, популярності сервісів, статистичних показників та партнерської співпраці.</p>
    <p>Перед укладенням кредитного договору уважно ознайомтеся з усіма умовами: розміром процентної ставки, РРПС, можливими комісіями, графіком погашення та наслідками прострочення платежів. Невиконання зобов'язань за договором може призвести до штрафів, пені та негативно вплинути на кредитну історію.</p>
    <p>Оцінюйте власні фінансові можливості та користуйтеся кредитними коштами відповідально.</p>
    <p>Матеріали на сайті TREBA CASH мають виключно інформаційний характер і не є індивідуальною фінансовою, юридичною чи податковою консультацією. Рекомендуємо користуватися послугами лише тих фінансових компаній, які здійснюють діяльність відповідно до законодавства України. Перед передачею персональних даних ознайомтеся з політикою конфіденційності та кредитним договором на офіційному сайті обраної компанії.</p>
  </article></div>'''
    faqs = [('Що таке TREBA CASH?', 'TREBA CASH — це інформаційний сервіс для порівняння пропозицій фінансових компаній в Україні. Ми не видаємо кредити та не приймаємо рішення щодо їх схвалення.'),
            ('Чи безкоштовне користування сервісом?', 'Так. Порівняння кредитних пропозицій і перегляд інформації на сайті є повністю безкоштовними для користувачів.'),
            ('Хто приймає рішення про видачу кредиту?', 'Рішення про схвалення або відмову приймає виключно фінансова компанія після розгляду заявки відповідно до власних критеріїв.'),
            ('Як обираються компанії для порівняння?', 'Ми публікуємо інформацію про фінансові компанії, які працюють на українському ринку. Перед оформленням кредиту рекомендуємо уважно ознайомитися з умовами конкретного кредитора.'),
            ('Чи гарантує TREBA CASH отримання кредиту?', 'Ні. Остаточне рішення завжди приймає фінансова установа.'),
            ('Як обрати найбільш відповідну пропозицію?', 'Зверніть увагу на максимальну суму кредиту, строк кредитування, реальну річну процентну ставку (РРПС), комісії, умови погашення та можливі штрафи у разі прострочення. Все це детально прописано в «Основних характеристиках послуг» під кожною з пропозицій партнерів.'),
            ('Чи безпечно подавати заявку через партнерів?', 'Заявка оформлюється безпосередньо на сайті обраної фінансової компанії. Перед передачею персональних даних рекомендуємо ознайомитися з політикою конфіденційності та умовами користування кредитора.'),
            ('Чому умови можуть відрізнятися?', 'Фінансові компанії можуть змінювати процентні ставки, акційні пропозиції, доступні суми та строки кредитування. Актуальні умови завжди доступні на офіційному сайті кредитора.'),
            ('Чи отримує TREBA CASH винагороду від партнерів?', 'Так. У разі переходу на сайт партнера та виконання певних дій TREBA CASH може отримувати партнерську винагороду. Це не впливає на вартість кредиту для користувача та не змінює умов, запропонованих фінансовою компанією.'),
            ('Що таке РРПС?', 'РРПС (реальна річна процентна ставка) — це орієнтовний показник повної вартості кредиту за рік у відсотках, який враховує не лише денну ставку, а й усі супутні платежі. Вона завжди вказується у діапазоні «від – до», бо залежить від конкретної суми, строку та результатів оцінки вашої кредитоспроможності конкретною МФО. Точне значення РРПС для вашої заявки завжди зазначається в паспорті споживчого кредиту до підписання договору.'),
            ('Чи всі МФО на сторінці мають ліцензію НБУ?', 'Так, усі представлені компанії є зареєстрованими фінансовими установами з чинною ліцензією Національного банку України на надання коштів у кредит.')]
    out = page(VITRINE_PATH, f'Кредит онлайн на картку: топ-10 МФО України {TODAY.year} | TREBA CASH',
               f'Топ-10 МФО: рекомендовані, популярні та нові на ринку. Кредит онлайн на картку до {fmt(max_sum)} ₴, калькулятор вартості та ставки в межах закону. Оновлюється щодня.',
               'Кредит онлайн на картку: топ-10 МФО', 'Три добірки, калькулятор і таблиця умов — дані оновлюються щодня.',
               [('Головна', '/'), ('Кредит онлайн', None)], body, faqs, label='Порівняння')
    box = ('<div class="disclaimer-box" role="note" style="border:2px solid #27ae60;border-radius:16px;padding:16px 20px;margin:0 0 24px;background:#f4fbf6">'
           '<strong>Важливо:</strong> TREBA CASH є інформаційним агрегатором і не є кредитором. Ми не гарантуємо схвалення заявки — рішення про видачу кредиту, суму, строк і ставку ухвалює виключно обрана МФО за результатами власної перевірки. Матеріал не є фінансовою консультацією.</div>\n    ')
    out = out.replace('    <section id="pidbir"', box + '<section id="pidbir"', 1)
    jump = ('<script>(function(){if(location.hash)return;try{history.scrollRestoration="manual"}catch(e){}'
            'var go=function(){var el=document.getElementById("pidbir");if(el&&window.scrollY<10)el.scrollIntoView({block:"start"})};'
            'if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",go);else go();})();</script>')
    # Реклама на /kredyt-onlayn/ іде з KZ-кабінету Google Ads → теги як на /porivnyannya-mfo-kz/ (GTM-WVVDCSG7 + PDL GA4.js з G-F44NSFNG50, ресурс «TrebaCash Сравнение МФО КЗ» в акаунті TrebaCash UA2)
    out = out.replace('GTM-KMBC47TS', 'GTM-WVVDCSG7')
    out = out.replace('<!-- End Google Tag Manager -->\n', '<!-- End Google Tag Manager -->\n<script src="https://pdl-profit.com/static/js/tools/GA4.js" data-ga-measure-id="G-F44NSFNG50"></script>\n', 1)
    return out.replace('</head>', VITRINE_CSS + '\n</head>', 1).replace('</body>', VITRINE_JS + '\n' + jump + '\n</body>', 1)


# ------------------------------------------------------------------ sitemap
def is_indexable(path, s):
    if 'http-equiv="refresh"' in s:
        return False
    m = re.search(r'<meta name="robots" content="([^"]*)"', s)
    if m and 'noindex' in m.group(1):
        return False
    c = re.search(r'<link rel="canonical" href="([^"]+)"', s)
    return not c or c.group(1) == SITE + path


def build_sitemap(state):
    try:
        old = dict(re.findall(r'<loc>(.*?)</loc>\s*<lastmod>(.*?)</lastmod>', rd('sitemap.xml')))
    except FileNotFoundError:
        old = {}
    urls = []
    for dp, dn, fn in os.walk(ROOT):
        if '.git' in dp or 'node_modules' in dp:
            continue
        if 'index.html' not in fn:
            continue
        rel = os.path.relpath(os.path.join(dp, 'index.html'), ROOT).replace(os.sep, '/')
        path = '/' + rel[:-len('index.html')]
        if path == '/./':
            path = '/'
        s = rd(rel)
        # KZ/MX — окремі гео-лендинги, власник просив їх не чіпати; у sitemap їх не було й немає
        if path.startswith(('/porivnyannya-mfo-kz/', '/porivnyannya-mfo-mx/')) or not is_indexable(path, s):
            continue
        body = re.sub(r'<div class="offers-grid".*?</div>\s*<div class="offers-more">', '', s, flags=re.S)  # ротація оферів ≠ оновлення
        h = hashlib.sha1(body.encode()).hexdigest()
        loc = SITE + path
        mod = re.search(r'article:modified_time" content="([\d-]+)"', s)
        if path not in state:            # перший запуск для сторінки: не вигадуємо дату
            lm = mod.group(1) if mod else old.get(loc, TODAY.isoformat())
        elif state[path] != h:           # вміст змінився
            lm = TODAY.isoformat()
        else:
            lm = old.get(loc, mod.group(1) if mod else TODAY.isoformat())
        state[path] = h
        prio = '1.0' if (path == '/' or (path.startswith('/mfo/') and path.count('/') == 3)) else '0.9' if path.count('/') == 2 else '0.7'
        urls.append((path, lm, prio))
    urls.sort(key=lambda x: (x[0] != '/', x[0].count('/'), x[0]))
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for p, lm, pr in urls:
        out.append(f'  <url>\n    <loc>{SITE}{p}</loc>\n    <lastmod>{lm}</lastmod>\n    <priority>{pr}</priority>\n  </url>')
    out.append('</urlset>\n')
    wr('sitemap.xml', '\n'.join(out))
    return len(urls)



# ------------------------------------------------------------------ запасні мітки на посиланнях PDL
# Сторінки, на які йде реклама або які захищені: їх не чіпаємо
NO_TAG = PROTECTED + ('kredyt-onlayn/',)
PDL_A = re.compile(r'(<a\b[^>]*?href=")(https://tds\.pdl-profit\.com[^"]*)("[^>]*>)')


def _static_slug(path):
    # той самий формат, що pageSlug() в assets/js/utm.js
    return (path.strip('/').replace('/', '_') or 'home')[:60]


def _static_campaign(path):
    if path == '':
        return 'home'
    top = path.split('/')[0]
    if path == 'mfo/':
        return 'mfo_catalog'
    return {'mfo': 'brand_page', 'blog': 'blog', 'propozytsiyi': 'proposal'}.get(top, 'page')


def tag_pdl_links(path, s):
    """Дописує запасні мітки в href на tds.pdl-profit.com: utm_source=raw, utm_medium=static,
    utm_campaign=<тип сторінки>, subid2=<сторінка>. Живий клік перезаписує їх у assets/js/utm.js,
    тому мітка raw/static лишається тільки на кліках, де скрипт не спрацював (боти, краулери)."""
    if path.startswith(NO_TAG):
        return s
    extra = (('utm_source', 'raw'), ('utm_medium', 'static'),
             ('utm_campaign', _static_campaign(path)), ('subid2', _static_slug(path)))

    def fix(m):
        url = html.unescape(m.group(2))
        base, _, q = url.partition('?')
        if 'utm_source=' in q:
            return m.group(0)
        add = '&'.join(f'{k}={v}' for k, v in extra if f'{k}=' not in q)
        return m.group(1) + html.escape(f'{base}?{q}&{add}' if q else f'{base}?{add}', quote=True) + m.group(3)
    return PDL_A.sub(fix, s)

# ------------------------------------------------------------------ main
def main():
    generated, offers = load_offers()
    if not offers:
        print('Фід порожній — збірку пропущено'); return 1
    changed = 0
    # 1. генеровані сторінки
    live = set()
    for o in offers:
        live.add(o['slug'])
        changed += wr(f'mfo/{o["slug"]}/index.html', mfo_page(o, offers, generated))
    changed += wr('mfo/index.html', mfo_index(offers, generated))
    changed += wr('kredyt-onlayn/index.html', vitrine_page(offers, generated))
    changed += wr('rekvizyty-partneriv/index.html', requisites_page(offers, generated))
    changed += wr('rynok-mfo-ukrayiny/index.html', market_page(offers, generated))
    changed += wr('perevirka-mfo-reyestr-nbu/index.html', check_page(offers, generated))
    # МФО, що зникли з фіду → редирект на каталог
    if os.path.isdir(os.path.join(ROOT, 'mfo')):
        for d in os.listdir(os.path.join(ROOT, 'mfo')):
            if os.path.isdir(os.path.join(ROOT, 'mfo', d)) and d not in live:
                changed += wr(f'mfo/{d}/index.html', f'<!DOCTYPE html><html lang="uk"><head><meta charset="UTF-8"><title>МФО більше немає в каталозі | TREBA CASH</title>'
                              f'<link rel="canonical" href="{SITE}/mfo/"><meta http-equiv="refresh" content="0; url=/mfo/">'
                              f'<script>location.replace("/mfo/"+location.search)</script></head><body><a href="/mfo/">Усі МФО</a></body></html>\n')
    # 2. існуючі сторінки
    for dp, dn, fn in os.walk(ROOT):
        if '.git' in dp or 'index.html' not in fn:
            continue
        rel = os.path.relpath(os.path.join(dp, 'index.html'), ROOT).replace(os.sep, '/')
        path = '' if rel == 'index.html' else rel[:-len('index.html')]
        if path.startswith(PROTECTED) or path.startswith(('mfo/', 'rekvizyty-partneriv/', 'kredyt-onlayn/', 'rynok-mfo-ukrayiny/', 'perevirka-mfo-reyestr-nbu/')):
            continue
        s = rd(rel)
        if 'http-equiv="refresh"' in s:
            continue
        n = ssr_page(path, s, offers)
        n = limits_tables(n, offers)
        n = bump_year(n)
        n = premium(n)
        changed += wr(rel, n)
    # 2б. запасні мітки на посиланнях PDL (усі сторінки, крім NO_TAG)
    for dp, dn, fn in os.walk(ROOT):
        if '.git' in dp or 'index.html' not in fn:
            continue
        rel = os.path.relpath(os.path.join(dp, 'index.html'), ROOT).replace(os.sep, '/')
        path = '' if rel == 'index.html' else rel[:-len('index.html')]
        if path.startswith(NO_TAG):
            continue
        s0 = rd(rel)
        s1 = tag_pdl_links(path, s0)
        if s1 != s0:
            changed += wr(rel, s1)
    # 3. sitemap
    state = {}
    if os.path.exists(STATE_FILE):
        state = json.loads(rd(os.path.relpath(STATE_FILE, ROOT)))
    count = build_sitemap(state)
    wr(os.path.relpath(STATE_FILE, ROOT), json.dumps(state, ensure_ascii=False, indent=0, sort_keys=True) + '\n')
    print(f'Оферів: {len(offers)}; змінено файлів: {changed}; URL у sitemap: {count}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
