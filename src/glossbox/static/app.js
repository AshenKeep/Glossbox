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

  async function show(id) {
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

  document.addEventListener("keydown", function (ev) {
    if (current === null) return;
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
    const then = btn.dataset.then || 'reload';
    if (then === 'reload') window.location.reload();
    else window.location.href = then;
  } catch (err) {
    btn.disabled = false;
    btn.textContent = label;
    const note = document.createElement('div');
    note.className = 'alert bad';
    note.textContent = 'Didn’t work: ' + err.message;
    btn.closest('.cand, .card, tr, .toolbar, .actions')?.after(note);
  }
});
