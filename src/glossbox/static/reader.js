/* Glossbox web reader.
 *
 * Modes:   single page, two-page spread, vertical scroll (every page in one column).
 *          In spreads the cover and any wide page (a double-page scan) show on
 *          their own; the reader learns which pages are wide as they load.
 * Fit:     fit screen, fit width, fit height. A spread of two pages never
 *          runs off the screen: on Fit height it shrinks to fit if needed.
 * Zoom:    − / + buttons, the + - 0 keys, Ctrl + mouse wheel (or trackpad
 *          pinch), double-click or double-tap a spot, pinch on touch screens.
 *          Zoomed pages are fetched at a higher resolution so text stays
 *          sharp. Drag with the mouse to move around. The zoom level stays as
 *          you turn pages; each new page starts at its top corner.
 * Rotate:  the ⟳ menu (or T) turns the page(s) on screen 90° clockwise, or
 *          every page at once. The server turns the image, so a rotated page
 *          fits the screen properly. Remembered per issue in this browser.
 * Order:   left-to-right or right-to-left (manga).
 * Keys:    arrows turn pages; Page Up/Down and Space scroll a zoomed page first,
 *          then turn; Home / End; 1 2 3 modes; F fit; R direction; T rotate
 *          (Shift+T rotates every page);
 *          Enter full screen; Esc back.
 * Taps:    left third / right third turn pages, middle shows or hides the
 *          controls. While zoomed in, a tap only shows or hides the controls.
 *
 * Mode, fit and direction are remembered in this browser. Reading position is
 * saved per user (see saveProgress), and the URL (#p=12) holds the current
 * page so reloads stay put.
 */
(function () {
  "use strict";
  const C = window.GLOSSBOX_READER;
  const N = C.pages;
  const WIDTHS = [480, 720, 960, 1280, 1600, 2000, 2560, 3200, 4000]; // as pages.py
  const ZMIN = 1, ZMAX = 5;
  const reader = document.getElementById("reader");
  const stage = document.getElementById("stage");
  const counter = document.getElementById("counter");
  const slider = document.getElementById("slider");
  const fitSel = document.getElementById("fit");
  const dirBtn = document.getElementById("dir");
  const zoomLabel = document.getElementById("zoomLabel");

  const KEY = "glossbox-reader";
  const settings = { mode: "single", fit: "contain", rtl: false };
  try { Object.assign(settings, JSON.parse(localStorage.getItem(KEY) || "{}")); } catch (e) { /* private mode */ }
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(settings)); } catch (e) { /* ignore */ } };

  let index = 0;   // first page of the current view (0-based)
  let zoom = 1;
  const wide = new Set();   // pages known to be wider than tall
  const aspect = {};        // page -> width / height, once loaded

  // Rotation: per page, plus one for every page; remembered per issue.
  const ROT_KEY = "glossbox-rot-" + C.id;
  let rot = { all: 0, pages: {} };
  try { Object.assign(rot, JSON.parse(localStorage.getItem(ROT_KEY) || "{}")); } catch (e) { /* ignore */ }
  const rotOf = (i) => ((rot.all || 0) + (rot.pages[i] || 0)) % 360;
  const hash = /p=(\d+)/.exec(location.hash);
  if (hash) index = Math.min(N - 1, Math.max(0, parseInt(hash[1], 10) - 1));
  else if (C.start) index = Math.min(N - 1, Math.max(0, C.start - 1));  // where you stopped

  // Reading progress: the furthest page on screen, sent a moment after it
  // settles (so flicking through doesn't send every page).
  let progressTimer = null, lastSent = 0;
  function saveProgress(page) {
    if (!C.csrf || page === lastSent) return;
    clearTimeout(progressTimer);
    progressTimer = setTimeout(function () {
      lastSent = page;
      fetch("/api/v1/progress/" + C.id, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": C.csrf },
        body: JSON.stringify({ page: page, pages: N }),
        keepalive: true,
      }).catch(function () { /* offline: the next page turn tries again */ });
    }, 1200);
  }

  // ---- page URLs --------------------------------------------------------------
  function bucket(w) {
    for (const b of WIDTHS) if (b >= w) return b;
    return WIDTHS[WIDTHS.length - 1];
  }
  // How wide (in screen pixels) page i will be drawn, so the server sends no
  // more than needed. Until a page has loaded, assume a portrait page; if it
  // turns out wider, sharpen() fetches it again at the right size.
  function wantWidth(perView, i) {
    const dpr = window.devicePixelRatio || 1;
    const ratio = aspect[i] || 0.68;
    const box = stage.clientWidth / perView;
    let base = box;
    const fit = perView === 2 && settings.fit === "height" ? "contain" : settings.fit;
    if (fit === "contain") base = Math.min(box, stage.clientHeight * ratio);
    else if (fit === "height") base = stage.clientHeight * ratio;
    return bucket(Math.round(base * zoom * dpr));
  }
  function pageUrl(i, perView) {
    const r = rotOf(i);
    return "/api/v1/items/" + C.id + "/pages/" + (i + 1) + "?w=" + wantWidth(perView, i) +
      (r ? "&rot=" + r : "");
  }
  function learn(i, img) {
    if (img.naturalWidth && img.naturalHeight) {
      const known = aspect[i];
      aspect[i] = img.naturalWidth / img.naturalHeight;
      if (!known && aspect[i] > 0.75 && img.isConnected) {
        clearTimeout(setZoom.t);
        setZoom.t = setTimeout(sharpen, 50);  // wider than assumed: fetch it sharper
      }
    }
    const isWide = img.naturalWidth > img.naturalHeight * 1.05;
    if (isWide !== wide.has(i)) {
      if (isWide) wide.add(i); else wide.delete(i);
      if (settings.mode === "spread") {
        const shown = currentPages();
        const now = viewOf(index);
        if (shown.join() !== now.join()) render();
      }
    }
  }
  function makeImg(i, perView, lazy) {
    const img = document.createElement("img");
    img.alt = "Page " + (i + 1);
    img.dataset.page = String(i);
    img.decoding = "async";
    img.draggable = false;
    const url = pageUrl(i, perView);
    if (lazy) img.dataset.src = url; else img.src = url;
    img.addEventListener("load", function () {
      learn(i, img);
      if (settings.mode !== "scroll") size();
    });
    img.addEventListener("error", function () {
      if (img.dataset.upgrading) return;
      const box = document.createElement("div");
      box.className = "missing";
      box.dataset.page = String(i);
      box.textContent = "Page " + (i + 1) + " couldn't be read (it may be damaged in the file).";
      img.replaceWith(box);
    });
    return img;
  }

  // ---- which pages make up a view ------------------------------------------------
  function viewOf(i) {
    if (settings.mode !== "spread") return [i];
    let p = 0;
    for (;;) {
      const pair = p !== 0 && !wide.has(p) && p + 1 < N && !wide.has(p + 1);
      const v = pair ? [p, p + 1] : [p];
      if (i <= v[v.length - 1]) return v;
      p = v[v.length - 1] + 1;
    }
  }
  function currentPages() {
    return Array.prototype.map.call(stage.querySelectorAll(".view [data-page]"), function (el) {
      return parseInt(el.dataset.page, 10);
    }).sort(function (a, b) { return a - b; });
  }
  const nextStart = () => Math.min(N - 1, viewOf(index).slice(-1)[0] + 1);
  const prevStart = () => (viewOf(index)[0] === 0 ? 0 : viewOf(viewOf(index)[0] - 1)[0]);

  // ---- layout ---------------------------------------------------------------------
  function effectiveFit(pairs) {
    // A pair on Fit height behaves like Fit screen so it never runs off the side.
    return pairs && settings.fit === "height" ? "contain" : settings.fit;
  }
  function size(again) {
    const cw = stage.clientWidth, ch = stage.clientHeight;
    if (settings.mode === "scroll") {
      stage.style.setProperty("--z", String(zoom));
      return;
    }
    const view = stage.querySelector(".view");
    if (!view) return;
    const imgs = view.querySelectorAll("img, .missing");
    const pair = imgs.length === 2;
    const fit = effectiveFit(pair);
    view.style.width = view.style.height = "";
    if (fit === "contain") {
      view.style.width = cw * zoom + "px";
      view.style.height = ch * zoom + "px";
    } else if (fit === "width") {
      view.style.width = cw * zoom + "px";
    } else {
      view.style.height = ch * zoom + "px";
    }
    view.className = "view fit-" + fit + (pair ? " two" : "");
    // A scroll bar appearing shrinks the window; size once more to match.
    if (!again && (stage.clientWidth !== cw || stage.clientHeight !== ch)) size(true);
  }

  let observer = null;
  function render() {
    stage.className = settings.mode === "scroll" ? "scroll fit-" + settings.fit : "pages";
    stage.innerHTML = "";
    if (observer) { observer.disconnect(); observer = null; }

    if (settings.mode === "scroll") {
      const col = document.createElement("div");
      col.className = "column";
      for (let i = 0; i < N; i++) col.appendChild(makeImg(i, 1, true));
      stage.appendChild(col);
      size();
      observer = new IntersectionObserver(function (entries) {
        entries.forEach(function (en) {
          const el = en.target;
          if (en.isIntersecting && el.dataset.src) { el.src = el.dataset.src; delete el.dataset.src; }
        });
      }, { root: stage, rootMargin: "150% 0px" });
      col.querySelectorAll("img").forEach(function (img) { observer.observe(img); });
      const target = col.children[index];
      if (target) target.scrollIntoView();
    } else {
      const pages = viewOf(index);
      index = pages[0];
      const view = document.createElement("div");
      view.className = "view";
      const order = settings.rtl ? pages.slice().reverse() : pages;
      order.forEach(function (i) { view.appendChild(makeImg(i, pages.length, false)); });
      stage.appendChild(view);
      size();
      toStart();
      preload();
    }
    updateCounter();
    updateControls();
  }

  function toStart() {
    stage.scrollTop = 0;
    stage.scrollLeft = settings.rtl ? stage.scrollWidth : 0;
  }

  function onScroll() {
    if (settings.mode !== "scroll") return;
    clearTimeout(onScroll.t);
    onScroll.t = setTimeout(function () {
      const line = stage.getBoundingClientRect().top + stage.clientHeight * 0.45;
      for (const el of stage.querySelectorAll(".column [data-page]")) {
        if (el.getBoundingClientRect().bottom > line) { index = parseInt(el.dataset.page, 10); break; }
      }
      updateCounter();
    }, 80);
  }
  stage.addEventListener("scroll", onScroll, { passive: true });

  function preload() {
    const v = viewOf(nextStart());
    if (v[0] === index) return;
    v.forEach(function (i) {
      const im = new Image();
      im.onload = function () { learn(i, im); };
      im.src = pageUrl(i, v.length);
    });
  }

  function updateCounter() {
    const v = settings.mode === "scroll" ? [index] : viewOf(index);
    const label = v.length === 2 ? (v[0] + 1) + "–" + (v[1] + 1) : String(v[0] + 1);
    counter.textContent = label + " / " + N;
    slider.value = String(v[0] + 1);
    history.replaceState(null, "", "#p=" + (v[0] + 1));
    saveProgress(v[v.length - 1] + 1);
  }

  function updateControls() {
    document.querySelectorAll("[data-mode]").forEach(function (b) {
      b.classList.toggle("on", b.dataset.mode === settings.mode);
    });
    fitSel.value = settings.fit;
    dirBtn.textContent = settings.rtl ? "RTL" : "LTR";
    dirBtn.classList.toggle("on", settings.rtl);
    slider.style.direction = settings.rtl ? "rtl" : "ltr";
    zoomLabel.textContent = Math.round(zoom * 100) + "%";
    reader.classList.toggle("zoomed", zoom > 1.001);
  }

  // ---- zoom -------------------------------------------------------------------------
  function setZoom(z, ax, ay) {
    z = Math.min(ZMAX, Math.max(ZMIN, Math.round(z * 100) / 100));
    if (Math.abs(z - zoom) < 0.001) return;
    if (ax === undefined) { ax = stage.clientWidth / 2; ay = stage.clientHeight / 2; }
    const fx = (stage.scrollLeft + ax) / Math.max(1, stage.scrollWidth);
    const fy = (stage.scrollTop + ay) / Math.max(1, stage.scrollHeight);
    zoom = z;
    size();
    stage.scrollLeft = fx * stage.scrollWidth - ax;
    stage.scrollTop = fy * stage.scrollHeight - ay;
    updateControls();
    clearTimeout(setZoom.t);
    setZoom.t = setTimeout(sharpen, 300);
  }
  function sharpen() {
    // Swap in higher-resolution pages for the new zoom, without flicker.
    stage.querySelectorAll("img[data-page]").forEach(function (img) {
      if (!img.getAttribute("src")) {
        if (img.dataset.src) img.dataset.src = pageUrl(parseInt(img.dataset.page, 10), 1);
        return;
      }
      const perView = stage.querySelectorAll(".view img").length || 1;
      const url = pageUrl(parseInt(img.dataset.page, 10), perView);
      const have = parseInt((/w=(\d+)/.exec(img.src) || [0, 0])[1], 10);
      const want = parseInt(/w=(\d+)/.exec(url)[1], 10);
      if (want <= have) return;
      const im = new Image();
      im.onload = function () { img.dataset.upgrading = "1"; img.src = url; delete img.dataset.upgrading; };
      im.src = url;
    });
  }
  const zoomIn = (ax, ay) => setZoom(zoom * 1.25, ax, ay);
  const zoomOut = (ax, ay) => setZoom(zoom / 1.25, ax, ay);
  function point(ev) {
    const r = stage.getBoundingClientRect();
    return [ev.clientX - r.left, ev.clientY - r.top];
  }

  document.getElementById("zoomIn").addEventListener("click", function () { zoomIn(); });
  document.getElementById("zoomOut").addEventListener("click", function () { zoomOut(); });
  zoomLabel.addEventListener("click", function () { setZoom(1); });

  stage.addEventListener("wheel", function (ev) {
    if (!ev.ctrlKey) return;  // Ctrl + wheel, and trackpad pinch, zoom
    ev.preventDefault();
    const p = point(ev);
    setZoom(zoom * Math.exp(-ev.deltaY * 0.0025), p[0], p[1]);
  }, { passive: false });

  // Pinch on touch screens.
  let pinch = null;
  function dist(t) { return Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY); }
  stage.addEventListener("touchstart", function (ev) {
    if (ev.touches.length === 2) {
      const r = stage.getBoundingClientRect();
      pinch = {
        d: dist(ev.touches), z: zoom,
        x: (ev.touches[0].clientX + ev.touches[1].clientX) / 2 - r.left,
        y: (ev.touches[0].clientY + ev.touches[1].clientY) / 2 - r.top,
      };
    }
  }, { passive: true });
  stage.addEventListener("touchmove", function (ev) {
    if (!pinch || ev.touches.length !== 2) return;
    ev.preventDefault();
    setZoom(pinch.z * dist(ev.touches) / pinch.d, pinch.x, pinch.y);
  }, { passive: false });
  stage.addEventListener("touchend", function (ev) { if (ev.touches.length < 2) pinch = null; });

  // Drag to move around a page that is bigger than the window.
  let drag = null, dragged = false;
  stage.addEventListener("mousedown", function (ev) {
    if (ev.button !== 0) return;
    const overflow = stage.scrollWidth > stage.clientWidth + 1 || stage.scrollHeight > stage.clientHeight + 1;
    if (!overflow || settings.mode === "scroll" && zoom <= 1) return;
    drag = { x: ev.clientX, y: ev.clientY, l: stage.scrollLeft, t: stage.scrollTop };
    dragged = false;
    ev.preventDefault();
  });
  window.addEventListener("mousemove", function (ev) {
    if (!drag) return;
    const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 4) { dragged = true; reader.classList.add("dragging"); }
    stage.scrollLeft = drag.l - dx;
    stage.scrollTop = drag.t - dy;
  });
  window.addEventListener("mouseup", function () { drag = null; reader.classList.remove("dragging"); });

  // ---- navigation ------------------------------------------------------------------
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
  // Page Down / Space: scroll the rest of a big page first, then turn.
  function pageDown() {
    if (settings.mode !== "scroll" && stage.scrollTop + stage.clientHeight < stage.scrollHeight - 2) {
      stage.scrollBy({ top: stage.clientHeight * 0.9, behavior: "smooth" });
    } else forward();
  }
  function pageUp() {
    if (settings.mode !== "scroll" && stage.scrollTop > 2) {
      stage.scrollBy({ top: -stage.clientHeight * 0.9, behavior: "smooth" });
    } else backward();
  }
  const left = () => (settings.rtl ? forward() : backward());
  const right = () => (settings.rtl ? backward() : forward());

  function saveRot() {
    try { localStorage.setItem(ROT_KEY, JSON.stringify(rot)); } catch (e) { /* ignore */ }
  }
  function rotated(pages) {
    // A turned page has a new shape: forget what we knew about it.
    pages.forEach(function (i) { delete aspect[i]; wide.delete(i); });
    saveRot();
    render();
  }
  function rotatePage() {
    const pages = settings.mode === "scroll" ? [index] : viewOf(index);
    pages.forEach(function (i) { rot.pages[i] = ((rot.pages[i] || 0) + 90) % 360; });
    rotated(pages);
  }
  function rotateAll() {
    rot.all = ((rot.all || 0) + 90) % 360;
    rotated(Array.from({ length: N }, (_v, i) => i));
  }
  function resetRot() {
    rot = { all: 0, pages: {} };
    rotated(Array.from({ length: N }, (_v, i) => i));
  }
  const rotMenu = document.getElementById("rotate");
  rotMenu.addEventListener("click", function (ev) {
    const b = ev.target.closest("[data-rot]");
    if (!b) return;
    if (b.dataset.rot === "page") rotatePage();
    else if (b.dataset.rot === "all") rotateAll();
    else resetRot();
    rotMenu.open = false;
  });
  document.addEventListener("click", function (ev) {
    if (rotMenu.open && !rotMenu.contains(ev.target)) rotMenu.open = false;
  });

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
    if (ev.target === fitSel || ev.altKey || ev.metaKey) return;
    const k = ev.key;
    if (ev.ctrlKey) {
      if (k === "+" || k === "=") zoomIn();
      else if (k === "-") zoomOut();
      else if (k === "0") setZoom(1);
      else return;
    }
    else if (k === "ArrowRight") { right(); }
    else if (k === "ArrowLeft") { left(); }
    else if (k === "PageDown" || k === " ") { pageDown(); }
    else if (k === "PageUp") { pageUp(); }
    else if (k === "Home") { goTo(0); }
    else if (k === "End") { goTo(N - 1); }
    else if (k === "+" || k === "=") { zoomIn(); }
    else if (k === "-" || k === "_") { zoomOut(); }
    else if (k === "0") { setZoom(1); }
    else if (k === "1") { setMode("single"); }
    else if (k === "2") { setMode("spread"); }
    else if (k === "3") { setMode("scroll"); }
    else if (k === "f" || k === "F") {
      const order = ["contain", "width", "height"];
      setFit(order[(order.indexOf(settings.fit) + 1) % order.length]);
    }
    else if (k === "r" || k === "R") { toggleDir(); }
    else if (k === "t" || k === "T") { if (ev.shiftKey) rotateAll(); else rotatePage(); }
    else if (k === "Enter") { toggleFull(); }
    else if (k === "Escape" && !document.fullscreenElement) { location.href = C.back; }
    else { return; }
    ev.preventDefault();
    poke();
  });

  // A click waits briefly in case it is the first half of a double-click.
  let clickTimer = null;
  stage.addEventListener("click", function (ev) {
    if (dragged) { dragged = false; return; }
    if (rotMenu.open) { rotMenu.open = false; return; }
    const x = ev.clientX / window.innerWidth;
    clearTimeout(clickTimer);
    clickTimer = setTimeout(function () {
      if (settings.mode === "scroll" || zoom > 1.001 || (x > 1 / 3 && x < 2 / 3)) {
        reader.classList.toggle("hide-ui");
        return;
      }
      if (x <= 1 / 3) left(); else right();
    }, 230);
  });
  stage.addEventListener("dblclick", function (ev) {
    clearTimeout(clickTimer);
    const p = point(ev);
    if (zoom > 1.001) setZoom(1, p[0], p[1]); else setZoom(2, p[0], p[1]);
  });

  // Controls fade out while reading and come back on mouse movement.
  let idle = null;
  function poke() {
    reader.classList.remove("hide-ui");
    clearTimeout(idle);
    idle = setTimeout(function () { reader.classList.add("hide-ui"); }, 3000);
  }
  document.addEventListener("mousemove", function () { if (!drag) poke(); }, { passive: true });

  let resizeTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () { size(); sharpen(); }, 200);
  });

  render();
  poke();
  stage.focus();
})();
