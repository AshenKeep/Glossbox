/* Glossbox web reader.
 *
 * Modes:   single page, two-page spread (cover on its own, then pairs),
 *          vertical scroll (every page in one column).
 * Fit:     fit screen, fit width, fit height.
 * Order:   left-to-right or right-to-left (manga); flips page order in spreads
 *          and which side of the screen / which arrow key goes forward.
 * Keys:    arrows / PageUp / PageDown / Space / Home / End to turn pages,
 *          1 2 3 modes, F fit, R direction, Enter full screen, Esc back.
 * Taps:    left third / right third turn pages, middle shows or hides controls.
 *
 * Mode, fit and direction are remembered in this browser. Reading position is
 * not saved yet; the URL (#p=12) holds the current page so reloads stay put.
 */
(function () {
  "use strict";
  const C = window.GLOSSBOX_READER;
  const N = C.pages;
  const reader = document.getElementById("reader");
  const stage = document.getElementById("stage");
  const counter = document.getElementById("counter");
  const slider = document.getElementById("slider");
  const fitSel = document.getElementById("fit");
  const dirBtn = document.getElementById("dir");

  const KEY = "glossbox-reader";
  let settings = { mode: "single", fit: "contain", rtl: false };
  try { Object.assign(settings, JSON.parse(localStorage.getItem(KEY) || "{}")); } catch (e) { /* private mode */ }
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(settings)); } catch (e) { /* ignore */ } };

  let index = 0; // first page of the current view (0-based)
  const hash = /p=(\d+)/.exec(location.hash);
  if (hash) index = Math.min(N - 1, Math.max(0, parseInt(hash[1], 10) - 1));

  // ---- page URLs --------------------------------------------------------
  function requestWidth(perView) {
    const dpr = window.devicePixelRatio || 1;
    const w = settings.fit === "height" ? stage.clientHeight * 0.7 : stage.clientWidth / perView;
    return Math.max(480, Math.round(w * dpr));
  }
  function pageUrl(i, perView) {
    return "/api/v1/items/" + C.id + "/pages/" + (i + 1) + "?w=" + requestWidth(perView);
  }
  function makeImg(i, perView, lazy) {
    const img = document.createElement("img");
    img.alt = "Page " + (i + 1);
    img.dataset.page = String(i);
    img.decoding = "async";
    if (lazy) img.dataset.src = pageUrl(i, perView);
    else img.src = pageUrl(i, perView);
    img.addEventListener("error", function () {
      const box = document.createElement("div");
      box.className = "missing";
      box.dataset.page = String(i);
      box.textContent = "Page " + (i + 1) + " couldn't be read (it may be damaged in the file).";
      img.replaceWith(box);
    });
    return img;
  }

  // ---- views ----------------------------------------------------------------
  function viewOf(i) {
    if (settings.mode !== "spread") return [i];
    if (i === 0) return [0];
    const start = i % 2 === 1 ? i : i - 1;
    return start + 1 < N ? [start, start + 1] : [start];
  }
  function nextStart() {
    const v = viewOf(index);
    return Math.min(N - 1, v[v.length - 1] + 1);
  }
  function prevStart() {
    if (settings.mode !== "spread") return Math.max(0, index - 1);
    const v = viewOf(index);
    if (v[0] <= 1) return 0;
    return viewOf(v[0] - 1)[0];
  }

  let observer = null;
  function render() {
    stage.className = "fit-" + settings.fit + (settings.mode === "scroll" ? " scroll" : "");
    stage.innerHTML = "";
    if (observer) { observer.disconnect(); observer = null; }

    if (settings.mode === "scroll") {
      const col = document.createElement("div");
      col.className = "column";
      for (let i = 0; i < N; i++) col.appendChild(makeImg(i, 1, true));
      stage.appendChild(col);
      observer = new IntersectionObserver(function (entries) {
        entries.forEach(function (en) {
          const el = en.target;
          if (en.isIntersecting && el.dataset.src) { el.src = el.dataset.src; delete el.dataset.src; }
        });
        let best = null;
        col.querySelectorAll("[data-page]").forEach(function (el) {
          const r = el.getBoundingClientRect();
          if (r.top <= stage.clientHeight * 0.45 && r.bottom > 0) best = el;
        });
        if (best) { index = parseInt(best.dataset.page, 10); updateCounter(); }
      }, { root: stage, rootMargin: "150% 0px", threshold: [0, 0.5] });
      col.querySelectorAll("img").forEach(function (img) { observer.observe(img); });
      const target = col.children[index];
      if (target) target.scrollIntoView();
      stage.addEventListener("scroll", onScroll, { passive: true });
    } else {
      stage.removeEventListener("scroll", onScroll);
      const pages = viewOf(index);
      index = pages[0];
      const view = document.createElement("div");
      view.className = "view" + (pages.length === 2 ? " two" : "");
      const order = settings.rtl ? pages.slice().reverse() : pages;
      order.forEach(function (i) { view.appendChild(makeImg(i, pages.length, false)); });
      stage.appendChild(view);
      stage.scrollTop = 0;
      stage.scrollLeft = settings.rtl ? stage.scrollWidth : 0;
      preload();
    }
    updateCounter();
    updateControls();
  }

  let scrollTimer = null;
  function onScroll() {
    clearTimeout(scrollTimer);
    scrollTimer = setTimeout(function () {
      if (observer) observer.takeRecords();
      const imgs = stage.querySelectorAll(".column [data-page]");
      for (const el of imgs) {
        const r = el.getBoundingClientRect();
        if (r.bottom > stage.clientHeight * 0.45) { index = parseInt(el.dataset.page, 10); break; }
      }
      updateCounter();
    }, 80);
  }

  function preload() {
    const v = viewOf(nextStart());
    if (v[0] === index) return;
    v.forEach(function (i) { new Image().src = pageUrl(i, v.length); });
  }

  function updateCounter() {
    const v = settings.mode === "scroll" ? [index] : viewOf(index);
    const label = v.length === 2 ? (v[0] + 1) + "–" + (v[1] + 1) : String(v[0] + 1);
    counter.textContent = label + " / " + N;
    slider.value = String(v[0] + 1);
    history.replaceState(null, "", "#p=" + (v[0] + 1));
  }

  function updateControls() {
    document.querySelectorAll("[data-mode]").forEach(function (b) {
      b.classList.toggle("on", b.dataset.mode === settings.mode);
    });
    fitSel.value = settings.fit;
    dirBtn.textContent = settings.rtl ? "RTL" : "LTR";
    dirBtn.classList.toggle("on", settings.rtl);
    slider.style.direction = settings.rtl ? "rtl" : "ltr";
  }

  // ---- navigation ---------------------------------------------------------
  function goTo(i) {
    index = Math.min(N - 1, Math.max(0, i));
    if (settings.mode === "scroll") {
      const el = stage.querySelector('.column [data-page="' + index + '"]');
      if (el) el.scrollIntoView();
      updateCounter();
    } else {
      render();
    }
  }
  function forward() {
    if (settings.mode === "scroll") { stage.scrollBy({ top: stage.clientHeight * 0.9, behavior: "smooth" }); return; }
    const n = nextStart();
    if (n !== index) goTo(n);
  }
  function backward() {
    if (settings.mode === "scroll") { stage.scrollBy({ top: -stage.clientHeight * 0.9, behavior: "smooth" }); return; }
    goTo(prevStart());
  }
  const left = () => (settings.rtl ? forward() : backward());
  const right = () => (settings.rtl ? backward() : forward());

  function setMode(m) { settings.mode = m; save(); render(); }
  function setFit(f) { settings.fit = f; save(); render(); }
  function toggleDir() { settings.rtl = !settings.rtl; save(); render(); }
  function toggleFull() {
    if (!document.fullscreenElement) { (reader.requestFullscreen || function () {}).call(reader); }
    else if (document.exitFullscreen) { document.exitFullscreen(); }
  }

  document.querySelectorAll("[data-mode]").forEach(function (b) {
    b.addEventListener("click", function () { setMode(b.dataset.mode); });
  });
  fitSel.addEventListener("change", function () { setFit(fitSel.value); });
  dirBtn.addEventListener("click", toggleDir);
  document.getElementById("full").addEventListener("click", toggleFull);
  slider.addEventListener("input", function () { goTo(parseInt(slider.value, 10) - 1); });

  document.addEventListener("keydown", function (ev) {
    if (ev.target === fitSel || ev.altKey || ev.ctrlKey || ev.metaKey) return;
    const k = ev.key;
    if (k === "ArrowRight") { right(); }
    else if (k === "ArrowLeft") { left(); }
    else if (k === "PageDown" || (k === " " && settings.mode !== "scroll")) { forward(); }
    else if (k === "PageUp") { backward(); }
    else if (k === "Home") { goTo(0); }
    else if (k === "End") { goTo(N - 1); }
    else if (k === "1") { setMode("single"); }
    else if (k === "2") { setMode("spread"); }
    else if (k === "3") { setMode("scroll"); }
    else if (k === "f" || k === "F") {
      const order = ["contain", "width", "height"];
      setFit(order[(order.indexOf(settings.fit) + 1) % order.length]);
    }
    else if (k === "r" || k === "R") { toggleDir(); }
    else if (k === "Enter") { toggleFull(); }
    else if (k === "Escape" && !document.fullscreenElement) { location.href = C.back; }
    else { return; }
    ev.preventDefault();
    poke();
  });

  stage.addEventListener("click", function (ev) {
    const x = ev.clientX / window.innerWidth;
    if (settings.mode === "scroll" || (x > 1 / 3 && x < 2 / 3)) {
      reader.classList.toggle("hide-ui");
      return;
    }
    if (x <= 1 / 3) left(); else right();
  });

  // Controls fade out while reading and come back on mouse movement.
  let idle = null;
  function poke() {
    reader.classList.remove("hide-ui");
    clearTimeout(idle);
    idle = setTimeout(function () { reader.classList.add("hide-ui"); }, 3000);
  }
  document.addEventListener("mousemove", poke, { passive: true });

  let resizeTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(render, 250);
  });

  render();
  poke();
  stage.focus();
})();
