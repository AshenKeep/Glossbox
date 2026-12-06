// Live metadata matcher panel: Admin → Metadata (#matcher) and the short
// version on Admin → Status (#matcher-mini). Polls /api/v1/metadata/status.
(() => {
  const full = document.getElementById('matcher');
  const mini = document.getElementById('matcher-mini');
  if (!full && !mini) return;

  const OUTCOMES = {
    matched: ['ok', 'Matched'],
    review: ['warn', 'To review'],
    none: ['', 'No match'],
    error: ['bad', 'Error'],
    waiting: ['', 'Waiting'],
  };
  let deadlines = [];

  function esc(t) {
    const d = document.createElement('div');
    d.textContent = t == null ? '' : String(t);
    return d.innerHTML;
  }
  function fmt(s) {
    s = Math.max(0, Math.round(s));
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    if (h) return h + 'h ' + String(m).padStart(2, '0') + 'm';
    if (m) return m + 'm ' + String(sec).padStart(2, '0') + 's';
    return sec + 's';
  }
  function until(epochMs) {
    return '<span class=countdown data-until="' + epochMs + '">' + fmt((epochMs - Date.now()) / 1000) + '</span>';
  }
  function clock(epochS) {
    return new Date(epochS * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'});
  }
  function isoMs(iso) { return iso ? Date.parse(iso) : null; }
  function n(x) { return (x || 0).toLocaleString(); }

  function headline(d) {
    const m = d.matcher || {};
    if (m.status === 'working') {
      return 'Working on <code>' + esc(m.current) + '</code>' + (m.source ? ' · asking ' + esc(m.source) : '');
    }
    if (m.status === 'waiting' && m.waiting_until) {
      return 'Every file left is waiting for a site that has paused requests. Next try in ' +
        until(m.waiting_until * 1000) + '.';
    }
    if (m.status === 'paused') return 'Paused while a backup is restored.';
    return d.pending ? 'Starting…' : 'Idle. Nothing waiting to be matched.';
  }

  function bar(d) {
    const r = d.run || {};
    const active = d.pending > 0 || (d.matcher || {}).status === 'working';
    const parts = [];
    if (r.done) {
      parts.push(n(r.done) + ' done (' + n(r.matched) + ' matched, ' + n(r.review) + ' to review, ' +
        n(r.none) + ' no match' + (r.error ? ', ' + n(r.error) + ' errors' : '') + ')');
    }
    parts.push(n(d.pending) + ' waiting' + (d.deferred ? ' (' + n(d.deferred) + ' for a paused site)' : ''));
    const working = (d.matcher || {}).status === 'working';
    const eta = r.eta_seconds != null ? 'about ' + fmt(r.eta_seconds) + ' left' : (working && r.done < 5 ? 'working out time left…' : '');
    return '<div class=matcher-line><span class=muted>' + parts.join(' · ') + '</span><span class=grow></span>' +
      '<span class=muted>' + eta + '</span></div>' +
      (active ? '<div class=progress><div style="width:' + (r.percent || 0) + '%"></div></div>' : '');
  }

  function sites(d) {
    const rows = (d.sources || []).filter(s => s.enabled).map(s => {
      let state;
      if (!s.ready) {
        state = '<span class="badge warn">needs ' + esc((s.missing || []).join(', ')) + ' in .env</span>';
      } else if (s.cooling_seconds > 0) {
        state = '<span class="badge warn">paused · back in ' + until(Date.now() + s.cooling_seconds * 1000) +
          '</span> <span class=muted>' + esc(s.reason) + '</span>';
      } else {
        state = '<span class="badge ok">ready</span>';
      }
      const usage = (s.usage || []).filter(u => u.used || u.limit).map(u =>
        (u.what && u.what !== s.label ? esc(u.what.replace(s.label, '').trim()) + ' ' : '') +
        n(u.used) + (u.limit ? ' / ' + n(u.limit) : '') + ' this ' + esc(u.window)).join(' · ');
      return '<tr><td><b>' + esc(s.label) + '</b></td><td>' + state + '</td><td class=muted>' +
        (usage || (s.ready ? 'no requests yet' : '')) + '</td></tr>';
    });
    return '<div class=table-wrap><table class="table matcher-sites"><tbody>' + rows.join('') + '</tbody></table></div>';
  }

  function activity(d) {
    // Files parked one after another for the same site show as one line.
    const groups = [];
    for (const a of d.activity || []) {
      const last = groups[groups.length - 1];
      if (last && a.outcome === 'waiting' && last.outcome === 'waiting' && last.source === a.source) {
        last.count += 1;
      } else {
        groups.push(Object.assign({count: 1}, a));
      }
    }
    const items = groups.slice(0, 15).map(a => {
      const [cls, label] = OUTCOMES[a.outcome] || ['', a.outcome];
      const what = a.count > 1
        ? n(a.count) + ' files parked until ' + esc(a.source) + ' is back'
        : '<a href="/item/' + a.item_id + '">' + esc(a.rel_path) + '</a>' +
          (a.source ? ' <span class=muted>· ' + esc(a.source) + (a.score != null ? ' (' + a.score + ')' : '') + '</span>' : '') +
          (a.note && a.outcome !== 'matched' ? ' <span class=muted>· ' + esc(a.note) + '</span>' : '');
      return '<li><span class=muted>' + clock(a.at) + '</span> <span class="badge ' + cls + '">' + label + '</span> ' + what + '</li>';
    });
    return items.length ? '<ul class=matcher-list>' + items.join('') + '</ul>' : '<p class=muted>Nothing yet since Glossbox started.</p>';
  }

  function upNext(d) {
    const items = (d.up_next || []).map(u =>
      '<li><a href="/item/' + u.item_id + '">' + esc(u.rel_path) + '</a> <span class=muted>· ' + esc(u.library) +
      (u.next_try ? ' · ' + esc(u.note || 'waiting') + ', tries again in ' + until(isoMs(u.next_try)) : '') + '</span></li>');
    return items.length ? '<ul class=matcher-list>' + items.join('') + '</ul>' : '<p class=muted>The queue is empty.</p>';
  }

  function draw(d) {
    if (full) {
      full.innerHTML =
        '<div class=card-header><h2 class=card-title>Matcher</h2></div><div class="card-body stack">' +
        '<div>' + headline(d) + '</div>' + bar(d) +
        '<div><div class=section-label>Sites</div>' + sites(d) + '</div>' +
        '<div class=matcher-cols><div><div class=section-label>Recent activity</div>' + activity(d) + '</div>' +
        '<div><div class=section-label>Up next</div>' + upNext(d) + '</div></div></div>';
    }
    if (mini) {
      const busy = d.pending > 0 || (d.matcher || {}).status === 'working';
      mini.hidden = !busy;
      if (busy) {
        mini.innerHTML = '<div class=card-body><div class=matcher-line><b>Metadata matching</b><span class=grow></span>' +
          '<a href="/admin/metadata">Details</a></div><div class=muted style="margin:.3rem 0 .5rem">' + headline(d) + '</div>' + bar(d) + '</div>';
      }
    }
  }

  function tick() {
    document.querySelectorAll('.countdown').forEach(el => {
      el.textContent = fmt((Number(el.dataset.until) - Date.now()) / 1000);
    });
  }

  async function poll() {
    try {
      const r = await fetch('/api/v1/metadata/status');
      if (r.ok) draw(await r.json());
    } catch (_) { /* try again next time */ }
    setTimeout(poll, document.hidden ? 15000 : 3000);
  }
  setInterval(tick, 1000);
  poll();
})();
