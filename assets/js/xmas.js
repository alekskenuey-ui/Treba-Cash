/* ====== НОВОРІЧНЕ ОФОРМЛЕННЯ ДЛЯ ВСЬОГО САЙТУ (10.12.2026) ======
   Працює автоматично з 1 грудня по 14 січня; ?xmas=0 у адресі вимикає.
   Що робить: клас html.xmas, сніг (canvas), гірлянда під шапкою, 🎅 біля акцентного слова в заголовку hero,
   смужка-«цукерка» на картках оферів. На /porivnyannya-mfo/ додаткові стилі (.xmas …) — у самій сторінці.
   Підключення: <script src="/assets/js/xmas.js" defer></script> перед </body> (додає і tools/build_site.py). */
(function () {
  var d = new Date(), m = d.getMonth(), day = d.getDate();
  if (!(m === 11 || (m === 0 && day <= 14)) || /[?&]xmas=0/.test(location.search)) return;
  if (window.__tcXmas) return;
  window.__tcXmas = true;

  var root = document.documentElement;
  root.classList.add('xmas');

  var css = ''
    + '.xmas-garland{position:fixed;left:0;right:0;height:22px;z-index:999;pointer-events:none;display:flex;justify-content:space-around;overflow:hidden;'
    + 'background:url("data:image/svg+xml,%3Csvg xmlns=\'http://www.w3.org/2000/svg\' viewBox=\'0 0 56 22\'%3E%3Cpath d=\'M0 2 Q28 12 56 2\' fill=\'none\' stroke=\'%232d4a3a\' stroke-width=\'1.4\'/%3E%3C/svg%3E") repeat-x 0 0/56px 22px;}'
    + '.xmas-garland i{display:block;width:9px;height:13px;margin-top:6px;border-radius:50%/40% 40% 60% 60%;flex:0 0 auto;background:var(--c);box-shadow:0 0 8px 2px var(--c);animation:xmasTwinkle 1.6s ease-in-out infinite;}'
    + '.xmas-garland i::before{content:"";display:block;width:5px;height:3px;margin:-3px auto 0;background:#2d4a3a;border-radius:1px;}'
    + '@keyframes xmasTwinkle{0%,100%{opacity:1;filter:brightness(1.15)}50%{opacity:.45;filter:brightness(.8);box-shadow:none}}'
    + '.xmas-hat{display:inline-block;margin-left:.15em;font-size:.8em;transform:rotate(12deg) translateY(-.1em);-webkit-text-fill-color:initial;}'
    + '.xmas .offer-card::before{content:"";position:absolute;left:0;right:0;top:0;height:6px;border-radius:16px 16px 0 0;pointer-events:none;'
    + 'background:repeating-linear-gradient(-45deg,#d63031 0 10px,#fff 10px 20px,#27ae60 20px 30px,#fff 30px 40px);}'
    + '#xmas-snow{position:fixed;inset:0;width:100%;height:100%;z-index:998;pointer-events:none;}'
    + '@media (prefers-reduced-motion:reduce){.xmas-garland i{animation:none;}#xmas-snow{display:none;}}';
  var st = document.createElement('style');
  st.id = 'xmas-style';
  st.textContent = css;
  document.head.appendChild(st);

  // Перемалювати вітрину /porivnyannya-mfo/ (значок 🎁 на «Вибір TREBA CASH»)
  if (typeof window.renderGrid === 'function') { try { window.renderGrid(); } catch (e) {} }

  // Святковий текст плашки, якщо сторінка його задала (data-xmas="…")
  var badge = document.querySelector('[data-xmas-badge]');
  if (badge) badge.innerHTML = '<span class="dot"></span> ' + badge.getAttribute('data-xmas-badge');

  // 🎅 біля акцентного слова в головному заголовку
  var acc = document.querySelector('.hero h1 .accent, .hero-title .accent');
  if (acc && !document.querySelector('.xmas-hat')) {
    acc.insertAdjacentHTML('afterend', '<span class="xmas-hat" aria-hidden="true">🎅</span>');
  }

  // Гірлянда під шапкою сайту (під фіксованою/липкою шапкою; інакше — угорі екрана)
  var g = document.createElement('div');
  g.className = 'xmas-garland';
  g.setAttribute('aria-hidden', 'true');
  var colors = ['#e74c3c', '#f5b942', '#2ecc71', '#3498db', '#ff7ab6'];
  var n = Math.max(10, Math.round(window.innerWidth / 56));
  for (var i = 0; i < n; i++) {
    var b = document.createElement('i');
    b.style.setProperty('--c', colors[i % colors.length]);
    b.style.animationDelay = ((i % 4) * 0.4) + 's';
    g.appendChild(b);
  }
  document.body.appendChild(g);
  function placeGarland() {
    var h = document.querySelector('#main-header, header.header, .qheader');
    var top = 0;
    if (h) {
      var pos = getComputedStyle(h).position;
      if (pos === 'fixed' || pos === 'sticky') top = Math.max(0, h.getBoundingClientRect().bottom);
    }
    g.style.top = top + 'px';
  }
  placeGarland();
  window.addEventListener('resize', placeGarland);
  window.addEventListener('scroll', placeGarland, { passive: true });

  // Сніг (легкий canvas; вимикається при prefers-reduced-motion і на прихованій вкладці)
  if (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  var c = document.createElement('canvas');
  c.id = 'xmas-snow';
  c.setAttribute('aria-hidden', 'true');
  document.body.appendChild(c);
  var ctx = c.getContext('2d'), W, H, dpr = Math.min(window.devicePixelRatio || 1, 2), flakes = [];
  function size() {
    W = window.innerWidth; H = window.innerHeight;
    c.width = W * dpr; c.height = H * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  size();
  window.addEventListener('resize', size);
  var count = W < 640 ? 35 : 70;
  function flake(top) {
    return { x: Math.random() * W, y: top ? -10 : Math.random() * H, r: 1 + Math.random() * 2.6,
             v: 0.35 + Math.random() * 0.9, a: Math.random() * Math.PI * 2, o: 0.45 + Math.random() * 0.45 };
  }
  for (var k = 0; k < count; k++) flakes.push(flake(false));
  function tick() {
    if (!document.hidden) {
      ctx.clearRect(0, 0, W, H);
      ctx.shadowColor = 'rgba(120,160,190,.55)';
      ctx.shadowBlur = 3;
      for (var j = 0; j < flakes.length; j++) {
        var f = flakes[j];
        f.y += f.v; f.a += 0.012; f.x += Math.sin(f.a) * 0.4;
        if (f.y > H + 6) flakes[j] = f = flake(true);
        ctx.beginPath();
        ctx.arc(f.x, f.y, f.r, 0, 6.2832);
        ctx.fillStyle = 'rgba(255,255,255,' + f.o + ')';
        ctx.fill();
      }
    }
    requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
})();
