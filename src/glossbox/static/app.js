// Changes made from a signed-in page carry the session's anti-forgery token.
(function () {
  const meta = document.querySelector("meta[name=csrf-token]");
  if (!meta) return;
  const token = meta.content;
  const plain = window.fetch.bind(window);
  window.fetch = function (input, init) {
    init = init || {};
    const method = (init.method || "GET").toUpperCase();
    if (method !== "GET" && method !== "HEAD") {
      const headers = new Headers(init.headers || {});
      headers.set("X-CSRF-Token", token);
      init.headers = headers;
    }
    return plain(input, init);
  };
})();

function canDo(what) {
  // body data-can-edit / data-can-download ("0" = no); missing means yes.
  return document.body.dataset[what] !== "0";
}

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

  function open(id, tab) {
    if (!pushed && current === null) {
      history.pushState({ item: String(id) }, "", urlWith(id));
      pushed = true;
    } else {
      history.replaceState({ item: String(id) }, "", urlWith(id));
    }
    show(id, tab);
  }
  window.glossboxOpen = open;
  window.glossboxClose = close;
  window.glossboxBackUrl = function (id) { return urlWith(id); };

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
    const a = ev.target.closest("a[data-item], a[data-open]");
    if (!a || ev.button !== 0 || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) return;
    ev.preventDefault();
    open(a.dataset.item || a.dataset.open);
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
    const closing = ev.submitter && ev.submitter.name === "close";
    const fields = {}, lists = {};
    form.querySelectorAll("input[name], textarea[name]").forEach(function (el) {
      if (el.type === "radio") return;
      if (el.name.indexOf("list:") === 0) {
        lists[el.name.slice(5)] = el.value.split(",").map(function (v) { return v.trim(); }).filter(Boolean);
      } else {
        fields[el.name] = el.value;
      }
    });
    const status = form.querySelector(".edit-status");
    status.textContent = "Saving…";
    const bulk = form.matches(".bulk-edit");
    const url = bulk ? "/api/v1/items/bulk-edit" : "/api/v1/items/" + form.dataset.item + "/edit";
    const body = bulk
      ? { ids: form.dataset.ids.split(",").map(Number), fields: fields, lists: lists,
          lists_mode: (form.querySelector("[name=lists_mode]:checked") || {}).value || "add" }
      : { fields: fields, lists: lists };
    try {
      const r = await fetch(url, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      if (!r.ok) throw new Error(await readError(r));
    } catch (err) {
      status.textContent = "";
      showError(form.querySelector(".actions"), err.message);
      return;
    }
    if (bulk || closing) {
      location.reload();           // closes the pop-up and redraws the tiles
    } else {
      afterChange("panel:edit");
    }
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


// ---- tiles: edit pencil, read button, ⋮ menu -----------------------------------------
(function () {
  let menu = null;
  function closeMenu() { if (menu) { menu.remove(); menu = null; } }

  function readHref(id) {
    const back = window.glossboxBackUrl ? window.glossboxBackUrl(null) : location.pathname + location.search;
    return "/read/" + id + "?back=" + encodeURIComponent(back);
  }

  document.addEventListener("click", function (ev) {
    const edit = ev.target.closest(".t-edit");
    if (edit) {
      ev.preventDefault();
      if (window.glossboxOpen) window.glossboxOpen(edit.dataset.id, "edit");
      return;
    }
    const read = ev.target.closest(".t-read");
    if (read && !document.body.classList.contains("selecting")) {
      read.href = readHref(read.closest(".tile").dataset.id);
      return; // the browser follows the link
    }
    const more = ev.target.closest(".t-more");
    if (!more) {
      if (menu && !ev.target.closest(".tile-pop")) closeMenu();
      return;
    }
    ev.preventDefault();
    ev.stopPropagation();
    const id = more.dataset.more;
    const wasOpen = menu && menu.dataset.id === id;
    closeMenu();
    if (wasOpen) return;
    menu = document.createElement("div");
    menu.className = "tile-pop";
    menu.dataset.id = id;
    menu.setAttribute("role", "menu");
    const finished = more.closest(".tile").dataset.read === "finished";
    const items = [
      ["details", "Details"],
      canDo("canEdit") ? ["edit", "Edit"] : null,
      canDo("canEdit") ? ["match", "Match"] : null,
      more.dataset.canRead === "1" ? ["read", "Read"] : null,
      finished ? ["unread", "Mark as unread"] : ["read-done", "Mark as read"],
      canDo("canDownload") ? ["download", "Download"] : null,
      ["select", "Select"],
    ].filter(Boolean);
    menu.innerHTML = items.map(function (x) {
      return '<button type="button" role="menuitem" data-do="' + x[0] + '">' + x[1] + "</button>";
    }).join("");
    document.body.appendChild(menu);
    const r = more.getBoundingClientRect();
    const left = Math.min(r.right + window.scrollX - menu.offsetWidth, window.scrollX + document.documentElement.clientWidth - menu.offsetWidth - 8);
    menu.style.left = Math.max(8, left) + "px";
    menu.style.top = (r.bottom + window.scrollY + 4) + "px";
    menu.addEventListener("click", function (m) {
      const b = m.target.closest("[data-do]");
      if (!b) return;
      const act = b.dataset.do;
      closeMenu();
      if (act === "details" || act === "edit" || act === "match") {
        window.glossboxOpen(id, act === "details" ? null : act);
      } else if (act === "read") {
        location.href = readHref(id);
      } else if (act === "download") {
        location.href = "/item/" + id + "/download";
      } else if (act === "select") {
        window.glossboxSelect(id, true);
      } else if (act === "read-done" || act === "unread") {
        markRead([id], act === "read-done");
      }
    });
    menu.querySelector("button").focus();
  });
  document.addEventListener("keydown", function (ev) { if (ev.key === "Escape") closeMenu(); });
  window.addEventListener("resize", closeMenu);
})();

// ---- selecting several issues (circle in a tile's top-left corner) -------------------
(function () {
  const chosen = new Set();
  let last = null;    // last circle clicked, for shift-click ranges
  let bar = null;
  let dialog = null;

  function tiles() { return Array.prototype.slice.call(document.querySelectorAll(".tile[data-id]")); }

  function draw() {
    tiles().forEach(function (t) {
      const on = chosen.has(t.dataset.id);
      t.classList.toggle("selected", on);
      const c = t.querySelector(".t-sel");
      if (c) c.setAttribute("aria-pressed", on ? "true" : "false");
    });
    document.body.classList.toggle("selecting", chosen.size > 0);
    if (!chosen.size) { if (bar) bar.hidden = true; return; }
    if (!bar) {
      bar = document.createElement("div");
      bar.className = "select-bar";
      bar.setAttribute("role", "toolbar");
      bar.setAttribute("aria-label", "Selected issues");
      bar.innerHTML =
        '<span class="select-count"></span><span class="grow"></span>' +
        '<button type="button" class="btn" data-sel="all">Select all on this page</button>' +
        '<button type="button" class="btn" data-sel="read">Mark read</button>' +
        '<button type="button" class="btn" data-sel="unread">Mark unread</button>' +
        (canDo("canEdit") ? '<button type="button" class="btn" data-sel="edit">Edit together</button>' +
          '<button type="button" class="btn" data-sel="match">Match</button>' : "") +
        (canDo("canDownload") ? '<button type="button" class="btn" data-sel="download">Download</button>' : "") +
        '<button type="button" class="icon-btn" data-sel="clear" title="Clear the selection (Esc)" aria-label="Clear the selection">&#10005;</button>';
      document.body.appendChild(bar);
      bar.addEventListener("click", action);
    }
    bar.hidden = false;
    bar.querySelector(".select-count").textContent =
      chosen.size + (chosen.size === 1 ? " issue selected" : " issues selected");
  }

  function toggle(id, on, range) {
    if (range && last !== null) {
      const ids = tiles().map(function (t) { return t.dataset.id; });
      const a = ids.indexOf(last), b = ids.indexOf(id);
      if (a >= 0 && b >= 0) {
        ids.slice(Math.min(a, b), Math.max(a, b) + 1).forEach(function (x) { chosen.add(x); });
        last = id;
        draw();
        return;
      }
    }
    if (on === undefined) on = !chosen.has(id);
    if (on) chosen.add(id); else chosen.delete(id);
    last = id;
    draw();
  }
  window.glossboxSelect = function (id, on) { toggle(String(id), on, false); };

  // Capture phase, so while selecting a click on a cover selects it instead
  // of opening the pop-up.
  document.addEventListener("click", function (ev) {
    const circle = ev.target.closest(".t-sel");
    const tile = ev.target.closest(".tile[data-id]");
    if (circle) {
      ev.preventDefault();
      ev.stopPropagation();
      toggle(circle.dataset.select, undefined, ev.shiftKey);
      return;
    }
    if (tile && chosen.size && !ev.target.closest(".t-more")) {
      ev.preventDefault();
      ev.stopPropagation();
      toggle(tile.dataset.id, undefined, ev.shiftKey);
    }
  }, true);

  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Escape" || !chosen.size) return;
    if (document.querySelector(".modal:not([hidden])")) return;
    chosen.clear();
    draw();
  });

  function ids() { return Array.from(chosen).join(","); }

  async function action(ev) {
    const b = ev.target.closest("[data-sel]");
    if (!b) return;
    const what = b.dataset.sel;
    if (what === "clear") { chosen.clear(); draw(); }
    else if (what === "all") { tiles().forEach(function (t) { chosen.add(t.dataset.id); }); draw(); }
    else if (what === "download") { location.href = "/items/download?ids=" + ids(); }
    else if (what === "read" || what === "unread") {
      markRead(Array.from(chosen), what === "read");
    }
    else if (what === "match") {
      b.disabled = true;
      try {
        const r = await fetch("/api/v1/items/match", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ids: Array.from(chosen).map(Number) }),
        });
        if (!r.ok) throw new Error(await readError(r));
        const n = (await r.json()).queued;
        b.textContent = "Queued " + n;
        setTimeout(function () { b.textContent = "Match"; b.disabled = false; }, 4000);
      } catch (err) {
        b.disabled = false;
        showError(bar, err.message);
      }
    } else if (what === "edit") {
      openDialog("/items/bulk-edit?ids=" + ids());
    }
  }

  async function openDialog(url) {
    if (!dialog) {
      dialog = document.createElement("div");
      dialog.className = "modal";
      dialog.innerHTML = '<div class="modal-box" role="dialog" aria-modal="true" aria-label="Edit together">' +
        '<div class="modal-bar"><span class="grow"></span>' +
        '<button class="icon-btn" data-dialog-close title="Close (Esc)" aria-label="Close">&#10005;</button></div>' +
        '<div class="modal-body"></div></div>';
      document.body.appendChild(dialog);
      dialog.addEventListener("click", function (ev) {
        if (ev.target === dialog || ev.target.closest("[data-dialog-close]")) hideDialog();
      });
      document.addEventListener("keydown", function (ev) {
        if (ev.key === "Escape" && dialog && !dialog.hidden) hideDialog();
      });
    }
    const body = dialog.querySelector(".modal-body");
    body.innerHTML = '<div class="muted modal-loading">Loading…</div>';
    dialog.hidden = false;
    document.documentElement.classList.add("modal-open");
    const r = await fetch(url);
    body.innerHTML = r.ok ? await r.text() : '<div class="alert bad">' + (await readError(r)) + "</div>";
    upgradeChips(body);
  }
  function hideDialog() {
    dialog.hidden = true;
    document.documentElement.classList.remove("modal-open");
  }
})();

// ---- chips: names and tags as removable chips (Edit tab) -----------------------------
// The real input stays (hidden) and holds "a, b, c", so saving works as before.
function upgradeChips(scope) {
  (scope || document).querySelectorAll("input[data-chips]:not([data-chipped])").forEach(function (input) {
    input.dataset.chipped = "1";
    const box = document.createElement("div");
    box.className = "chip-box";
    const typer = document.createElement("input");
    typer.className = "chip-input";
    typer.placeholder = input.placeholder;
    typer.setAttribute("aria-label", input.closest("label") ? input.closest("label").firstChild.textContent.trim() : "Add");
    input.type = "hidden";
    input.after(box);
    box.appendChild(typer);
    let values = input.value.split(",").map(function (v) { return v.trim(); }).filter(Boolean);

    function sync() {
      input.value = values.join(", ");
      box.querySelectorAll(".chip").forEach(function (c) { c.remove(); });
      values.forEach(function (v, i) {
        const chip = document.createElement("span");
        chip.className = "chip";
        chip.textContent = v;
        const x = document.createElement("button");
        x.type = "button";
        x.className = "chip-x";
        x.setAttribute("aria-label", "Remove " + v);
        x.textContent = "×";
        x.addEventListener("click", function () { values.splice(i, 1); sync(); typer.focus(); });
        chip.appendChild(x);
        box.insertBefore(chip, typer);
      });
    }
    function add() {
      typer.value.split(",").map(function (v) { return v.trim(); }).filter(Boolean).forEach(function (v) {
        if (values.map(function (x) { return x.toLowerCase(); }).indexOf(v.toLowerCase()) < 0) values.push(v);
      });
      typer.value = "";
      sync();
    }
    typer.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === ",") {
        if (typer.value.trim()) { ev.preventDefault(); add(); }
        else if (ev.key === ",") ev.preventDefault();
      } else if (ev.key === "Backspace" && !typer.value && values.length) {
        values.pop();
        sync();
      }
    });
    typer.addEventListener("blur", function () { if (typer.value.trim()) add(); });
    box.addEventListener("click", function (ev) { if (ev.target === box) typer.focus(); });
    // A name still being typed is kept when the form is saved.
    const form = input.closest("form");
    if (form) form.addEventListener("submit", function () { if (typer.value.trim()) add(); }, true);
    sync();
  });
}
new MutationObserver(function () { upgradeChips(document); })
  .observe(document.documentElement, { childList: true, subtree: true });
upgradeChips(document);


// ---- reading progress: Mark as read / unread -----------------------------------------
async function markRead(ids, finished) {
  try {
    const r = await fetch("/api/v1/items/progress", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids: ids.map(Number), finished: finished }),
    });
    if (!r.ok) throw new Error(await readError(r));
    location.reload();
  } catch (err) {
    alert(err.message);
  }
}
document.addEventListener("click", function (ev) {
  const b = ev.target.closest("[data-mark-read]");
  if (!b) return;
  ev.preventDefault();
  markRead([b.dataset.markRead], b.dataset.finished === "true");
});

// ---- account and user forms (send JSON, show the answer) ------------------------------
function formStatus(el, text, bad) {
  const box = el.closest("form, .actions") || el.parentNode;
  const status = box.querySelector(".form-status");
  if (status) {
    status.textContent = text;
    status.classList.toggle("bad-text", !!bad);
  } else if (bad) {
    alert(text);
  }
}
async function sendJson(url, method, body, then, el) {
  formStatus(el, "Saving…");
  try {
    const r = await fetch(url, {
      method: method, headers: { "Content-Type": "application/json" },
      body: body === null ? undefined : JSON.stringify(body),
    });
    if (!r.ok) throw new Error(await readError(r));
    const data = await r.json().catch(function () { return {}; });
    if (then === "reload") location.reload();
    else if (then && then.charAt(0) === "/") location.href = then;
    else formStatus(el, data.done || "Done.");
  } catch (err) {
    formStatus(el, err.message, true);
  }
}
document.addEventListener("submit", function (ev) {
  const form = ev.target;
  if (!form.matches || !form.matches(".api-form")) return;
  ev.preventDefault();
  const body = {};
  const libs = [], hidden = {};
  let hasLibs = false;
  form.querySelectorAll("input[name], select[name], textarea[name]").forEach(function (el) {
    if (el.name === "libraries") { hasLibs = true; if (el.checked) libs.push(Number(el.value)); }
    else if (el.name.indexOf("hidden:") === 0) hidden[el.name.slice(7)] = el.value;
    else if (el.type === "checkbox") body[el.name] = el.checked;
    else body[el.name] = el.value;
  });
  if (hasLibs) body.libraries = libs;
  if (Object.keys(hidden).length) body.hidden = hidden;
  sendJson(form.dataset.url, form.dataset.method || "POST", body, form.dataset.then, form.querySelector("[type=submit]"))
    .then(function () { form.querySelectorAll("input[type=password]").forEach(function (p) { p.value = ""; }); });
});
document.addEventListener("click", function (ev) {
  const b = ev.target.closest("button[data-api]");
  if (!b) return;
  ev.preventDefault();
  if (b.dataset.confirm && !confirm(b.dataset.confirm)) return;
  sendJson(b.dataset.api, b.dataset.method || "POST", null, b.dataset.then, b);
});


// ---- Home shelves: arrows scroll a row by most of its width -------------------------
(function () {
  function update(row) {
    const head = row.parentNode.querySelector(".shelf-head");
    if (!head) return;
    const [prev, next] = head.querySelectorAll(".shelf-arrow");
    const room = row.scrollWidth - row.clientWidth;
    prev.hidden = next.hidden = room < 4;
    prev.disabled = row.scrollLeft < 4;
    next.disabled = row.scrollLeft > room - 4;
  }
  function all() { document.querySelectorAll(".shelf-row").forEach(update); }
  document.addEventListener("click", function (ev) {
    const b = ev.target.closest(".shelf-arrow");
    if (!b) return;
    const row = b.closest(".shelf").querySelector(".shelf-row");
    row.scrollBy({ left: Number(b.dataset.dir) * row.clientWidth * 0.85, behavior: "smooth" });
  });
  document.querySelectorAll(".shelf-row").forEach(function (row) {
    row.addEventListener("scroll", function () { update(row); }, { passive: true });
  });
  window.addEventListener("resize", all);
  window.addEventListener("load", all);
  all();
})();
