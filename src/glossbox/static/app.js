/* Glossbox pages: issue details pop-up over the cover grid.
 *
 * Clicking an issue cover opens its details over the grid instead of leaving
 * the page. The address gets ?item=<id>, so refreshing or sharing the link
 * opens the same pop-up, and the browser's Back button closes it.
 * Close with the X, Esc, or a click outside. ← and → step through the issues
 * on the page. The Read button brings you back here with the pop-up open.
 * Also keeps unused filters out of the address when the filter form is sent.
 */
(function () {
  "use strict";
  let modal = null;
  let current = null;   // id of the issue shown
  let pushed = false;   // did we add a history entry when opening?

  function build() {
    modal = document.createElement("div");
    modal.className = "modal";
    modal.hidden = true;
    modal.innerHTML =
      '<div class="modal-box" role="dialog" aria-modal="true" aria-label="Issue details">' +
      '<div class="modal-bar">' +
      '<button class="icon-btn" data-act="prev" title="Previous issue (←)" aria-label="Previous issue">&#8249;</button>' +
      '<button class="icon-btn" data-act="next" title="Next issue (→)" aria-label="Next issue">&#8250;</button>' +
      '<span class="grow"></span>' +
      '<button class="icon-btn" data-act="close" title="Close (Esc)" aria-label="Close">&#10005;</button>' +
      "</div><div class=\"modal-body\"></div></div>";
    document.body.appendChild(modal);
    modal.addEventListener("click", function (ev) {
      if (ev.target === modal) { close(); return; }
      const act = ev.target.closest("[data-act]");
      if (!act) return;
      if (act.dataset.act === "close") close();
      if (act.dataset.act === "prev") step(-1);
      if (act.dataset.act === "next") step(1);
    });
  }

  function ids() {
    return Array.prototype.map.call(document.querySelectorAll(".grid [data-item]"), function (a) {
      return a.dataset.item;
    });
  }

  function urlWith(id) {
    const url = new URL(location.href);
    if (id) url.searchParams.set("item", id); else url.searchParams.delete("item");
    return url.pathname + url.search + url.hash;
  }

  async function show(id, tab) {
    if (!modal) build();
    current = String(id);
    const body = modal.querySelector(".modal-body");
    body.innerHTML = '<div class="muted modal-loading">Loading…</div>';
    modal.hidden = false;
    document.documentElement.classList.add("modal-open");
    const list = ids();
    const at = list.indexOf(current);
    modal.querySelector('[data-act="prev"]').disabled = at <= 0;
    modal.querySelector('[data-act="next"]').disabled = at < 0 || at >= list.length - 1;
    try {
      const r = await fetch("/item/" + encodeURIComponent(current) + "/panel");
      if (!r.ok) throw new Error(r.status === 404 ? "This issue is no longer in the library." : "HTTP " + r.status);
      if (String(id) !== current) return; // another issue was opened meanwhile
      body.innerHTML = await r.text();
      // Read, then the reader's back arrow, returns here with this pop-up open.
      const read = body.querySelector(".read-btn");
      if (read) {
        const href = new URL(read.href, location.href);
        href.searchParams.set("back", urlWith(current));
        read.href = href.pathname + href.search;
      }
      if (tab) activateTab(body, tab);
      modal.querySelector('[data-act="close"]').focus();
    } catch (err) {
      body.innerHTML = '<div class="alert bad">' + String(err.message || err) + "</div>";
    }
  }

  function hide() {
    if (!modal) return;
    modal.hidden = true;
    current = null;
    document.documentElement.classList.remove("modal-open");
  }

  function open(id) {
    if (!pushed && current === null) {
      history.pushState({ item: String(id) }, "", urlWith(id));
      pushed = true;
    } else {
      history.replaceState({ item: String(id) }, "", urlWith(id));
    }
    show(id);
  }

  function close() {
    if (current === null) return;
    if (pushed) {
      pushed = false;
      history.back(); // popstate hides it
    } else {
      history.replaceState(null, "", urlWith(null));
      hide();
    }
  }

  function step(delta) {
    const list = ids();
    const at = list.indexOf(current);
    const next = list[at + delta];
    if (at >= 0 && next) {
      history.replaceState({ item: next }, "", urlWith(next));
      show(next);
    }
  }

  document.addEventListener("click", function (ev) {
    const a = ev.target.closest("a[data-item]");
    if (!a || ev.button !== 0 || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) return;
    ev.preventDefault();
    open(a.dataset.item);
  });

  // Reload the open issue on a given tab (after saving, matching, a new cover).
  window.glossboxPanel = function (tab) {
    if (current !== null && modal && !modal.hidden) { show(current, tab); return; }
    const url = new URL(location.href);
    url.hash = tab ? "tab=" + tab : "";
    location.replace(url.toString());
    location.reload();
  };

  document.addEventListener("keydown", function (ev) {
    if (current === null) return;
    const typing = ev.target.closest && ev.target.closest("input, textarea, select");
    if (typing && ev.key !== "Escape") return;
    if (ev.key === "Escape") { ev.preventDefault(); close(); }
    else if (ev.key === "ArrowLeft") { ev.preventDefault(); step(-1); }
    else if (ev.key === "ArrowRight") { ev.preventDefault(); step(1); }
  });

  window.addEventListener("popstate", function () {
    const id = new URL(location.href).searchParams.get("item");
    pushed = false;
    if (id) show(id); else hide();
  });

  // Filters: leave unused ones out of the address instead of sending f_x=.
  document.addEventListener("submit", function (ev) {
    const form = ev.target.closest(".filter-form");
    if (!form) return;
    form.querySelectorAll("select, input").forEach(function (el) {
      if (el.name && !el.value) el.disabled = true;
    });
  });
  window.addEventListener("pageshow", function () {
    document.querySelectorAll(".filter-form [disabled]").forEach(function (el) { el.disabled = false; });
  });

  const start = new URL(location.href).searchParams.get("item");
  if (start && document.querySelector(".grid")) show(start);
})();

// Buttons that send a small JSON POST: data-post (URL), data-body (JSON),
// data-then ("reload" or a URL to go to), data-confirm (question to ask first).
document.addEventListener('click', async (ev) => {
  const btn = ev.target.closest('button[data-post]');
  if (!btn) return;
  ev.preventDefault();
  if (btn.dataset.confirm && !window.confirm(btn.dataset.confirm)) return;
  const label = btn.textContent;
  btn.disabled = true;
  btn.textContent = 'Working…';
  try {
    const r = await fetch(btn.dataset.post, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: btn.dataset.body || '{}',
    });
    if (!r.ok) {
      let msg = await r.text();
      try { msg = JSON.parse(msg).detail || msg; } catch (_) { /* plain text */ }
      throw new Error(msg);
    }
    afterChange(btn.dataset.then || 'reload');
  } catch (err) {
    btn.disabled = false;
    btn.textContent = label;
    const note = document.createElement('div');
    note.className = 'alert bad';
    note.textContent = 'Didn’t work: ' + err.message;
    (btn.closest('.cand, .card, tr, .toolbar, .actions, .pic-grid, .presets') || btn).after(note);
  }
});

// ---- tabs (issue pop-up, issue page, folder picker) ---------------------------------
function activateTab(scope, name) {
  const box = scope.querySelector(".tabs-box, .art-picker") || scope;
  box.querySelectorAll(":scope > .tabbar [data-tab]").forEach(function (b) {
    const on = b.dataset.tab === name;
    b.classList.toggle("on", on);
    b.setAttribute("aria-selected", on ? "true" : "false");
  });
  box.querySelectorAll(":scope > .tab-panel").forEach(function (p) {
    p.hidden = p.dataset.panel !== name;
  });
}

document.addEventListener("click", function (ev) {
  const tabBtn = ev.target.closest(".tabbar [data-tab]");
  if (tabBtn) {
    activateTab(tabBtn.closest(".tabs-box, .art-picker").parentNode, tabBtn.dataset.tab);
    return;
  }
  const go = ev.target.closest("[data-goto-tab]");
  if (go) {
    const box = go.closest(".tabs-box");
    if (box) activateTab(box.parentNode, go.dataset.gotoTab);
  }
});

window.addEventListener("load", function () {
  const m = location.hash.match(/tab=(\w+)/);
  if (m && document.querySelector(".tabs-box")) activateTab(document, m[1]);
});

function showError(el, message) {
  const note = document.createElement("div");
  note.className = "alert bad";
  note.textContent = "Didn’t work: " + message;
  el.after(note);
  setTimeout(function () { note.remove(); }, 12000);
}

async function readError(r) {
  let msg = await r.text();
  try { msg = JSON.parse(msg).detail || msg; } catch (_) { /* plain text */ }
  return msg;
}

function afterChange(then) {
  if (then && then.indexOf("panel") === 0) {
    window.glossboxPanel(then.split(":")[1] || "details");
  } else if (then === "art") {
    location.reload();
  } else if (!then || then === "reload") {
    location.reload();
  } else {
    location.href = then;
  }
}

async function send(url, options, then, el) {
  try {
    const r = await fetch(url, options);
    if (!r.ok) throw new Error(await readError(r));
    afterChange(then);
  } catch (err) {
    showError(el, err.message);
  }
}

// Forms inside the tabs and the picker.
document.addEventListener("submit", async function (ev) {
  const form = ev.target;
  if (form.matches(".match-form")) {
    ev.preventDefault();
    const out = form.parentNode.querySelector(".match-results");
    const params = new URLSearchParams(new FormData(form));
    out.innerHTML = '<p class="muted">Searching… (each site is asked in turn)</p>';
    const r = await fetch(form.dataset.resultsUrl + "?" + params.toString());
    out.innerHTML = r.ok ? await r.text() : '<div class="alert bad">' + (await readError(r)) + "</div>";
  } else if (form.matches(".pic-search")) {
    ev.preventDefault();
    const out = form.parentNode.querySelector(".pic-results");
    const params = new URLSearchParams(new FormData(form));
    if (form.dataset.path !== undefined) params.set("path", form.dataset.path);
    out.innerHTML = '<p class="muted">Searching…</p>';
    const r = await fetch(form.dataset.searchUrl + "?" + params.toString());
    out.innerHTML = r.ok ? await r.text() : '<div class="alert bad">' + (await readError(r)) + "</div>";
  } else if (form.matches(".url-form")) {
    ev.preventDefault();
    const body = Object.assign(JSON.parse(form.dataset.extra || "{}"), { url: form.url.value });
    const btn = form.querySelector("button");
    btn.disabled = true;
    btn.textContent = "Downloading…";
    await send(form.dataset.postUrl, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    }, form.dataset.then, form);
    btn.disabled = false;
    btn.textContent = "Use link";
  } else if (form.matches(".edit-form")) {
    ev.preventDefault();
    const fields = {}, lists = {};
    form.querySelectorAll("input[name], textarea[name]").forEach(function (el) {
      if (el.name.indexOf("list:") === 0) {
        lists[el.name.slice(5)] = el.value.split(",").map(function (v) { return v.trim(); }).filter(Boolean);
      } else {
        fields[el.name] = el.value;
      }
    });
    form.querySelector(".edit-status").textContent = "Saving…";
    await send("/api/v1/items/" + form.dataset.item + "/edit", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fields: fields, lists: lists }),
    }, "panel:details", form.querySelector(".actions"));
  }
});

// Keep the Google Images link in step with the search box.
document.addEventListener("input", function (ev) {
  const form = ev.target.closest(".pic-search");
  if (!form || ev.target.name !== "q") return;
  const g = form.querySelector("[data-google]");
  if (g) g.href = "https://www.google.com/search?tbm=isch&q=" + encodeURIComponent(ev.target.value);
});

// Picture uploads (issue cover, folder preview).
document.addEventListener("change", async function (ev) {
  const input = ev.target;
  if (!input.matches("input[type=file][data-upload]") || !input.files.length) return;
  const file = input.files[0];
  const label = input.closest("label");
  if (label) label.classList.add("busy");
  await send(input.dataset.upload, {
    method: "POST", headers: { "Content-Type": file.type || "application/octet-stream" }, body: file,
  }, input.dataset.then, label || input);
  if (label) label.classList.remove("busy");
});

// ---- folder preview picker (⋮ on a folder tile) ---------------------------------------
(function () {
  let box = null;
  function close() { if (box) { box.hidden = true; document.documentElement.classList.remove("modal-open"); } }
  document.addEventListener("click", async function (ev) {
    const btn = ev.target.closest("[data-art-picker]");
    if (!btn) {
      if (box && !box.hidden && (ev.target === box || ev.target.closest("[data-art-close]"))) close();
      return;
    }
    ev.preventDefault();
    ev.stopPropagation();
    if (!box) {
      box = document.createElement("div");
      box.className = "modal";
      box.innerHTML = '<div class="modal-box art-box" role="dialog" aria-modal="true" aria-label="Folder preview">' +
        '<div class="modal-bar"><span class="grow"></span>' +
        '<button class="icon-btn" data-art-close title="Close (Esc)" aria-label="Close">&#10005;</button></div>' +
        '<div class="modal-body"></div></div>';
      document.body.appendChild(box);
      document.addEventListener("keydown", function (k) { if (k.key === "Escape" && box && !box.hidden) close(); });
    }
    const body = box.querySelector(".modal-body");
    body.innerHTML = '<div class="muted modal-loading">Loading…</div>';
    box.hidden = false;
    document.documentElement.classList.add("modal-open");
    const r = await fetch(btn.dataset.artPicker);
    body.innerHTML = r.ok ? await r.text() : '<div class="alert bad">' + (await readError(r)) + "</div>";
  }, true);
})();
