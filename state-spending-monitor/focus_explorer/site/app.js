/* RHTP State Focus Area Explorer: static, no framework.
 * All UI state lives in the URL hash, e.g.
 *   #v=list&q=mih&state=CO&fa=05&topic=05.01&fam=mobile-cp
 *   #v=sub&key=05.01.02          #v=state&state=CT
 *   #v=matrix&cols=topic&ev=1    #v=compare&cmp=CT,ME,VT
 * CMS text is rendered verbatim (escaped); search highlighting only wraps
 * matched words in <mark>. */
'use strict';

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const PAGE_GROUPS = 40;
const EV_ORDER = ['Awarded', 'Procured', 'Signaled', 'None found'];
const STOP = new Set(['a', 'an', 'and', 'the', 'of', 'for', 'to', 'in', 'on', 'or', 'with', 'by', 'as', 'at', 'is', 'are', 'that', 'this', 'from']);

let D;                 // explorer.json
let OV = null;         // overlay.json (optional)
let ALIASES = [];      // [[phrase, ...], ...]
let MS;                // MiniSearch index
const X = {};          // lookups
let S = {};            // current hash state
let lastRouteKey = '';

/* ------------------------------------------------------------ load */
async function init() {
  try {
    const [d, al] = await Promise.all([
      fetch('data/explorer.json').then((r) => r.json()),
      fetch('data/aliases.json').then((r) => r.json()),
    ]);
    D = d; ALIASES = al.groups || [];
  } catch (e) {
    $('#view').innerHTML = `<p class="empty">Could not load the data files (${esc(e.message)}).</p>`;
    return;
  }
  // Only builds that include an overlay set meta.overlay (see build_site.py),
  // so the public site never requests overlay.json.
  if (D.meta.overlay) {
    try {
      const r = await fetch('data/overlay.json', { cache: 'no-cache' });
      if (r.ok) OV = await r.json();
    } catch (_) { OV = null; }
  }
  if (OV && !OV.entries) OV = null;
  if (OV && OV._meta && OV._meta.fake) {
    const b = $('#devBanner');
    b.hidden = false;
    b.textContent = 'Development build: the overlay shown here is FAKE sample data (dev/overlay.sample.json). Do not use or deploy.';
  }
  buildLookups();
  buildIndex();
  buildChrome();
  window.addEventListener('hashchange', route);
  document.addEventListener('keydown', (ev) => {
    const t = ev.target;
    if (ev.key === '/' && !/INPUT|SELECT|TEXTAREA/.test(t.tagName)) { ev.preventDefault(); $('#q').focus(); }
  });
  if (matchMedia('(max-width: 860px)').matches) $('#sideBox').open = false;
  route();
}

function buildLookups() {
  X.fa = new Map(D.focus_areas.map((f) => [f.id, f]));
  X.topic = new Map(D.topics.map((t) => [t.id, t]));
  X.sub = new Map(D.subtopics.map((s) => [s.key, s]));
  X.state = new Map(D.states.map((s) => [s.code, s]));
  X.fam = new Map(D.families.map((f) => [f.id, f]));
  X.entry = new Map();
  X.subEntries = new Map();
  X.stateEntries = new Map();
  for (const e of D.entries) {
    e.sub = e.key.slice(0, 8);
    e.topic = e.key.slice(0, 5);
    e.fa = e.key.slice(0, 2);
    X.entry.set(e.key, e);
    push(X.subEntries, e.sub, e);
    push(X.stateEntries, e.st, e);
  }
  // Families that actually carry CMS entries (Program administration is overlay-only).
  X.cmsFams = D.families.filter((f) => D.entries.some((e) => e.fam === f.id));
}
function push(m, k, v) { (m.get(k) || m.set(k, []).get(k)).push(v); }

/* ------------------------------------------------------------ search */
function processTerm(t) {
  const w = t.toLowerCase().replace(/[’']/g, '');
  return w && !STOP.has(w) ? w : null;
}
function buildIndex() {
  MS = new MiniSearch({
    idField: 'key',
    fields: ['title', 'def', 'text', 'state', 'topic'],
    processTerm,
    searchOptions: { boost: { title: 3, topic: 2, state: 2, def: 1.2 } },
  });
  X.docText = new Map();
  MS.addAll(D.entries.map((e) => {
    const s = X.sub.get(e.sub);
    X.docText.set(e.key, `${s.title}\n${s.def}\n${e.text}\n${X.topic.get(e.topic).title}`);
    return { key: e.key, title: s.title, def: s.def, text: e.text,
      state: X.state.get(e.st).name, topic: X.topic.get(e.topic).title };
  }));
}

const reEsc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const altPattern = (p) => reEsc(p).replace(/[- ]+/g, '[-\\s]+');
const isAcronym = (p) => /^[A-Z]{2,6}s?$/.test(p);
/* One regex pair per alias group: acronyms (MIH, CP, AI, MAT) match
 * case-sensitively so "AI" doesn't hit "ai" inside words or "pace" in prose;
 * phrases match case-insensitively, as whole phrases. */
function groupMatchers(g) {
  const wrap = (alts, flags) => (alts.length
    ? new RegExp(`(?<![\\p{L}\\p{N}])(?:${alts.map(altPattern).join('|')})s?(?![\\p{L}\\p{N}])`, flags) : null);
  return [wrap(g.filter(isAcronym), 'gu'), wrap(g.filter((p) => !isAcronym(p)), 'giu')].filter(Boolean);
}
/* Alias expansion: each alias group found in the query becomes one concept
 * ("MIH" -> MIH | mobile integrated health | community paramedicine | CP).
 * MiniSearch finds and ranks candidates; a candidate is kept only if one of
 * the group's phrases occurs as a phrase. Remaining words are ANDed. */
function buildQuery(q) {
  let rest = ` ${q.replace(/[“”"]/g, ' ')} `;
  const concepts = [];
  const groups = [];
  const phrases = [];
  ALIASES.forEach((g, gi) => g.forEach((p) => phrases.push([p, gi])));
  phrases.sort((a, b) => b[0].length - a[0].length);
  for (const [p, gi] of phrases) {
    const re = new RegExp(`(?<![\\p{L}\\p{N}])${altPattern(p)}(?![\\p{L}\\p{N}])`, 'iu');
    if (re.test(rest)) {
      rest = rest.replace(re, ' ');
      if (!groups.includes(gi)) {
        groups.push(gi);
        concepts.push({ combineWith: 'OR', queries: ALIASES[gi].map((ph) => ({ combineWith: 'AND', queries: [ph] })) });
      }
    }
  }
  const words = [];
  for (const w of rest.split(/[^\p{L}\p{N}'’-]+/u)) {
    for (const part of w.split('-')) {
      if (processTerm(part)) { concepts.push(part); words.push(processTerm(part)); }
    }
  }
  return { concepts, words, groups };
}
function runSearch(q) {
  const { concepts, words, groups } = buildQuery(q);
  const expanded = groups.map((gi) => ALIASES[gi]);
  if (!concepts.length) return { hits: null, expanded };
  const matchers = groups.map((gi) => groupMatchers(ALIASES[gi]));
  const res = MS.search({ combineWith: 'AND', queries: concepts }, {
    prefix: (t) => t.length >= 4,
    fuzzy: (t) => (t.length >= 6 ? 0.15 : false),
  });
  // Words that came only from alias phrases are highlighted via the phrase
  // regexes, not word by word ("health" alone would light up everything).
  const aliasOnly = new Set();
  for (const gi of groups) for (const p of ALIASES[gi]) for (const t of p.split(/[^\p{L}\p{N}]+/u)) {
    const w = processTerm(t); if (w && !words.includes(w)) aliasOnly.add(w);
  }
  const res2 = matchers.flat();
  const hits = new Map();
  for (const r of res) {
    const doc = X.docText.get(r.id);
    if (!matchers.every((ms) => ms.some((re) => { re.lastIndex = 0; return re.test(doc); }))) continue;
    hits.set(r.id, { score: r.score, terms: new Set(r.terms.map((t) => t.toLowerCase()).filter((t) => !aliasOnly.has(t))), res: res2 });
  }
  return { hits, expanded };
}
function termsFor(hits, key) { return hits ? hits.get(key) || null : null; }
function unionHl(hits, es) {
  if (!hits) return null;
  const terms = new Set(); let res = [];
  for (const e of es) { const h = hits.get(e.key); if (h) { h.terms.forEach((t) => terms.add(t)); res = h.res; } }
  return { terms, res };
}

/* Wrap matched words/phrases in <mark>. Text is escaped; CMS wording is
 * never altered. */
function highlight(text, hl) {
  text = String(text ?? '');
  if (!hl) return esc(text);
  const ranges = [];
  for (const re of hl.res || []) {
    re.lastIndex = 0; let m;
    while ((m = re.exec(text))) { ranges.push([m.index, m.index + m[0].length]); if (!m[0].length) re.lastIndex++; }
  }
  if (hl.terms && hl.terms.size) {
    const tok = /[\p{L}\p{N}’']+/gu; let m;
    while ((m = tok.exec(text))) {
      if (hl.terms.has(m[0].toLowerCase().replace(/[’']/g, ''))) ranges.push([m.index, m.index + m[0].length]);
    }
  }
  if (!ranges.length) return esc(text);
  ranges.sort((a, b) => a[0] - b[0]);
  let out = ''; let pos = 0;
  for (const [a, b] of ranges) {
    if (b <= pos) continue;
    const s0 = Math.max(a, pos);
    out += esc(text.slice(pos, s0)) + `<mark>${esc(text.slice(s0, b))}</mark>`;
    pos = b;
  }
  return out + esc(text.slice(pos));
}

/* ------------------------------------------------------------ hash state */
const KEYS = ['v', 'q', 'state', 'fa', 'topic', 'fam', 'key', 'cols', 'ev', 'cmp'];
function readHash() {
  const p = new URLSearchParams(location.hash.replace(/^#/, ''));
  const s = {};
  for (const k of KEYS) if (p.get(k)) s[k] = p.get(k);
  s.v = s.v || 'list';
  // drop values that don't exist (stale links)
  if (s.state && !X.state.has(s.state)) delete s.state;
  if (s.fa && !X.fa.has(s.fa)) delete s.fa;
  if (s.topic && !X.topic.has(s.topic)) delete s.topic;
  if (s.fam && !X.fam.has(s.fam)) delete s.fam;
  return s;
}
function hashOf(s) {
  const p = new URLSearchParams();
  for (const k of KEYS) if (s[k]) p.set(k, s[k]);
  return '#' + p.toString();
}
function link(patch) { return hashOf({ ...S, ...patch }); }
function go(patch, { replace = false } = {}) {
  const h = hashOf({ ...S, ...patch });
  if (replace) { history.replaceState(null, '', h); route(); } else location.hash = h;
}

/* ------------------------------------------------------------ filtering */
function filtered({ ignore = [] } = {}) {
  const { hits, expanded } = S.q ? runSearch(S.q) : { hits: null, expanded: [] };
  const out = [];
  for (const e of D.entries) {
    if (hits && !hits.has(e.key)) continue;
    if (S.state && !ignore.includes('state') && e.st !== S.state) continue;
    if (S.fa && !ignore.includes('fa') && e.fa !== S.fa) continue;
    if (S.topic && !ignore.includes('topic') && e.topic !== S.topic) continue;
    if (S.fam && !ignore.includes('fam') && e.fam !== S.fam) continue;
    out.push(e);
  }
  return { list: out, hits, expanded };
}

/* ------------------------------------------------------------ chrome */
function buildChrome() {
  $$('[data-asof]').forEach((el) => { el.textContent = D.meta.cms_as_of; });
  const t0 = D.meta.totals;
  $('#stats').innerHTML = [[t0.entries.toLocaleString(), 'state entries'], [D.states.length, 'states'],
    [t0.subtopics, 'subtopics'], [t0.topics, 'CMS topics'], [t0.focus_areas, 'focus areas']]
    .map(([n, l]) => `<div class="stat"><div class="num">${n}</div><div class="lbl">${l}</div></div>`).join('');
  const n = D.meta.cms_note;
  $('#caveatBody').innerHTML = `
    <p>CMS's note at the front of each State Focus Area Document, quoted in full:</p>
    <blockquote>${n.paragraphs.map((p) => `<p>${linkify(esc(p))}</p>`).join('')}
      <p><small>Footnote: ${esc(n.footnote)}</small></p></blockquote>
    <p><strong>How to read this explorer.</strong> Each entry is CMS's listing of one state under one subtopic, quoted word for word. An entry is not a project, a contract or a dollar amount. The same state activity often appears under several subtopics (${D.entries.filter((e) => e.rep.length).length} entries repeat that state's text elsewhere), so never add entries up as if they were projects. Matrix and count figures are numbers of states.</p>
    <p>Unofficial. Not affiliated with CMS, HHS or Medicaid.gov. Source PDFs retrieved ${esc(D.meta.retrieved)} from <a href="${esc(D.meta.index_url)}" rel="noopener">medicaid.gov</a>.</p>`;

  const opt = (v, t) => `<option value="${esc(v)}">${esc(t)}</option>`;
  $('#fState').innerHTML = opt('', 'All states') + D.states.map((s) => opt(s.code, s.name)).join('');
  $('#fFa').innerHTML = opt('', 'All focus areas') + D.focus_areas.map((f) => opt(f.id, `${f.id} ${f.title}`)).join('');
  $('#fFam').innerHTML = opt('', 'All families') + X.cmsFams.map((f) => opt(f.id, f.name)).join('');
  $('#filters').addEventListener('change', (ev) => {
    const el = ev.target;
    const patch = { [el.name]: el.value || undefined };
    if (el.name === 'fa' && S.topic && X.topic.get(S.topic).fa !== el.value) patch.topic = undefined;
    if (el.name === 'topic' && el.value) patch.fa = X.topic.get(el.value).fa;
    if (S.v === 'sub' || S.v === 'about') patch.v = 'list';
    go(patch);
  });
  $('#clearAll').addEventListener('click', () => go({ state: undefined, fa: undefined, topic: undefined, fam: undefined, q: undefined }));

  const q = $('#q');
  let t;
  q.addEventListener('input', () => {
    clearTimeout(t);
    t = setTimeout(() => {
      const patch = { q: q.value.trim() || undefined };
      if (['sub', 'about'].includes(S.v)) patch.v = 'list';
      go(patch, { replace: true });
    }, 180);
  });
  $('#searchForm').addEventListener('submit', (ev) => {
    ev.preventDefault();
    clearTimeout(t);
    const patch = { q: q.value.trim() || undefined };
    if (['sub', 'about'].includes(S.v)) patch.v = 'list';
    go(patch);
  });

  // Browse tree
  $('#tree').innerHTML = D.focus_areas.map((f) => {
    const tps = D.topics.filter((t2) => t2.fa === f.id);
    return `<details class="fa" data-fa="${f.id}"><summary>${esc(f.id)} ${esc(f.title)}</summary>${tps.map((tp) => {
      const subs = D.subtopics.filter((s) => s.topic === tp.id);
      return `<details class="tp" data-topic="${tp.id}"><summary>${esc(tp.title)} <span class="n">(${subs.length})</span></summary><ul>${subs.map((s) =>
        `<li><a href="#v=sub&key=${s.key}" data-key="${s.key}">${esc(s.title)} <span class="n">${X.subEntries.get(s.key).length} states</span></a></li>`).join('')}</ul></details>`;
    }).join('')}</details>`;
  }).join('');
}
function linkify(html) {
  return html.replace(/(https:\/\/www\.medicaid\.gov\/[\w\-/.]+[\w/])/g, '<a href="$1" rel="noopener">$1</a>');
}

function syncChrome() {
  if (document.activeElement !== $('#q')) $('#q').value = S.q || '';
  $('#fState').value = S.state || '';
  $('#fFa').value = S.fa || '';
  const tps = D.topics.filter((t) => !S.fa || t.fa === S.fa);
  $('#fTopic').innerHTML = `<option value="">All topics</option>` + tps.map((t) =>
    `<option value="${t.id}">${esc(t.id)} ${esc(t.title)}</option>`).join('');
  $('#fTopic').value = S.topic || '';
  $('#fFam').value = S.fam || '';
  $$('.views a').forEach((a) => {
    if (a.dataset.view === S.v) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    // keep filters when switching view
    a.href = link({ v: a.dataset.view, key: undefined });
  });
  $$('#tree a').forEach((a) => {
    if (S.v === 'sub' && a.dataset.key === S.key) {
      a.setAttribute('aria-current', 'page');
      a.closest('.tp').open = true; a.closest('.fa').open = true;
    } else a.removeAttribute('aria-current');
  });
}

/* ------------------------------------------------------------ routing */
function route() {
  S = readHash();
  syncChrome();
  const view = $('#view');
  const fn = { list: viewList, sub: viewSub, state: viewState, matrix: viewMatrix, compare: viewCompare, about: viewAbout }[S.v] || viewList;
  view.innerHTML = fn();
  wire(view);
  const routeKey = `${S.v}|${S.key || ''}|${S.v === 'state' ? S.state || '' : ''}`;
  if (routeKey !== lastRouteKey && lastRouteKey && document.activeElement !== $('#q')) {
    const h = $('h2.vh', view);
    if (h) { h.focus({ preventScroll: true }); window.scrollTo(0, 0); }
  }
  lastRouteKey = routeKey;
  document.title = `${$('h2.vh', view)?.textContent || 'Explorer'} · RHTP State Focus Area Explorer (unofficial)`;
}

function wire(view) {
  $$('[data-more]', view).forEach((b) => b.addEventListener('click', () => {
    const n = +b.dataset.more;
    view.innerHTML = viewList(n);
    wire(view);
  }));
  $$('[data-csv]', view).forEach((b) => b.addEventListener('click', () => exportCsv(b.dataset.csv)));
  $$('[data-scroll]', view).forEach((b) => b.addEventListener('click', (ev) => {
    ev.preventDefault();
    const el = document.getElementById(b.dataset.scroll);
    if (el) { el.scrollIntoView({ block: 'start' }); el.focus({ preventScroll: true }); }
  }));
  $$('select[data-cmp]', view).forEach((sel) => sel.addEventListener('change', () => {
    const picks = $$('select[data-cmp]', view).map((s) => s.value).filter(Boolean);
    go({ cmp: [...new Set(picks)].join(',') || undefined });
  }));
  $$('select[data-statepick]', view).forEach((sel) => sel.addEventListener('change', () => go({ state: sel.value || undefined })));
}

/* ------------------------------------------------------------ shared bits */
function crumbsFor(subKey) {
  const s = X.sub.get(subKey); const t = X.topic.get(s.topic); const f = X.fa.get(t.fa);
  return `<a href="${link({ v: 'list', fa: f.id, topic: undefined, key: undefined })}">${esc(f.title)}</a> › <a href="${link({ v: 'list', fa: f.id, topic: t.id, key: undefined })}">${esc(t.title)}</a>`;
}
function pdfHref(e) { return `${X.fa.get(e.fa).url}#page=${e.page}`; }
const money = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', notation: 'compact', maximumFractionDigits: 1 });

function overlayHtml(e) {
  if (!OV) return '';
  const o = OV.entries[e.key];
  if (!o) return `<div class="ov"><span class="note">Overlay: no record for this entry</span></div>`;
  const ev = o.evidence || 'None found';
  const parts = [`<span class="ev ev-${esc(ev.split(' ')[0])}">${esc(ev)}</span>`];
  if (o.rfp_count != null) parts.push(`${o.rfp_count} RFP${o.rfp_count === 1 ? '' : 's'}`);
  if (o.open_dollars) parts.push(`${money.format(o.open_dollars)} open`);
  if (o.next_deadline) parts.push(`next deadline ${esc(o.next_deadline)}`);
  for (const l of o.links || []) parts.push(`<a href="${esc(l.url)}" rel="noopener" target="_blank">${esc(l.label || 'link')}</a>`);
  return `<div class="ov" aria-label="Tracker overlay">${parts.map((p) => `<span>${p}</span>`).join('')}</div>`;
}

function entryHtml(e, terms, { showSub = false, showState = true } = {}) {
  const s = X.sub.get(e.sub);
  const rep = e.rep.length
    ? `<span class="tag rep" title="This state's text substantially repeats its text under another subtopic, so the same work is listed more than once.">Repeats text: ${e.rep.map((k) =>
      `<a href="#v=sub&key=${k.slice(0, 8)}">${esc(k.slice(0, 8))}</a>`).join(', ')}</span>` : '';
  return `<article class="entry" id="e-${e.key}" tabindex="-1">
    <header>${showState ? `<a class="st" href="${link({ v: 'state', state: e.st, key: undefined })}">${esc(X.state.get(e.st).name)}</a>` : ''}
      ${showSub ? `<a href="#v=sub&key=${e.sub}">${highlight(s.title, terms)}</a>` : ''}
      <span class="key">${esc(e.key)}</span>${rep}</header>
    <p class="text">${highlight(e.text, terms)}</p>
    <footer><a href="${esc(pdfHref(e))}" target="_blank" rel="noopener">CMS PDF, page ${e.page}<span class="sr"> (opens in new tab)</span> ↗</a>
      <span>Family: ${esc(X.fam.get(e.fam).name)}</span></footer>
    ${overlayHtml(e)}
  </article>`;
}

function activeFilters() {
  const chips = [];
  if (S.q) chips.push(['q', `Search: “${S.q}”`]);
  if (S.state) chips.push(['state', X.state.get(S.state).name]);
  if (S.fa) chips.push(['fa', X.fa.get(S.fa).title]);
  if (S.topic) chips.push(['topic', X.topic.get(S.topic).title]);
  if (S.fam) chips.push(['fam', `Family: ${X.fam.get(S.fam).name}`]);
  if (!chips.length) return '';
  return `<div class="active-filters" aria-label="Active filters">${chips.map(([k, l]) =>
    `<a class="chip on" href="${link({ [k]: undefined })}" aria-label="Remove filter ${esc(l)}">${esc(l)} <span class="x" aria-hidden="true">×</span></a>`).join('')}</div>`;
}
function aliasNote(expanded) {
  if (!expanded.length) return '';
  return `<p class="note">Search also matched synonyms: ${expanded.map((g) => esc(g.join(' = '))).join('; ')}.</p>`;
}
function countStates(list) { return new Set(list.map((e) => e.st)).size; }

/* ------------------------------------------------------------ list view */
function viewList(limit = PAGE_GROUPS) {
  const { list, hits, expanded } = filtered();
  const groups = new Map();
  for (const e of list) push(groups, e.sub, e);
  let order = [...groups.keys()];
  if (hits) {
    const best = (k) => Math.max(...groups.get(k).map((e) => hits.get(e.key).score));
    order.sort((a, b) => best(b) - best(a));
  } else order.sort();
  const nStates = countStates(list);

  // facets (counts of matching entries; click to filter)
  const byFa = new Map(); const bySt = new Map();
  for (const e of list) { byFa.set(e.fa, (byFa.get(e.fa) || 0) + 1); bySt.set(e.st, (bySt.get(e.st) || 0) + 1); }
  const faChips = D.focus_areas.filter((f) => byFa.has(f.id)).map((f) =>
    `<a class="chip${S.fa === f.id ? ' on' : ''}" href="${link({ fa: S.fa === f.id ? undefined : f.id, topic: undefined })}">${esc(f.title)} <span class="n">${byFa.get(f.id)}</span></a>`).join('');
  const stChips = D.states.filter((s) => bySt.has(s.code)).map((s) =>
    `<a class="chip${S.state === s.code ? ' on' : ''}" href="${link({ state: S.state === s.code ? undefined : s.code })}" title="${esc(s.name)}">${esc(s.code)} <span class="n">${bySt.get(s.code)}</span></a>`).join('');

  const title = S.q ? `Results for “${esc(S.q)}”` : 'All CMS-listed state activities';
  let html = `<h2 class="vh" tabindex="-1">${title}</h2>
    <p class="lede">${list.length.toLocaleString()} entries · ${groups.size} subtopics · ${nStates} states.
      <span class="note">An entry is a CMS listing, not a project.</span></p>
    ${aliasNote(expanded)}
    <div class="toolbar">${activeFilters()}<button class="btn" data-csv="list">Export these ${list.length.toLocaleString()} rows as CSV</button></div>`;
  if (!list.length) return html + `<p class="empty">No CMS entries match. Try fewer words, or clear a filter.</p>`;
  html += `<div class="facets"><div><h3>By focus area (entries)</h3><div class="chips">${faChips}</div></div>
    <div><h3>By state (entries)</h3><div class="chips">${stChips}</div></div></div>`;
  for (const k of order.slice(0, limit)) {
    const s = X.sub.get(k); const es = groups.get(k);
    const tm = unionHl(hits, es);
    html += `<section class="group" aria-labelledby="g-${k}">
      <h3 id="g-${k}"><a href="${link({ v: 'sub', key: k })}">${highlight(s.title, tm)}</a> <span class="n">${es.length} of ${X.subEntries.get(k).length} states</span></h3>
      <p class="path">${crumbsFor(k)} · <span class="key">${k}</span> · ${esc(X.fam.get(s.fam).name)}</p>
      <p class="def">${highlight(s.def, tm)}</p>
      ${es.map((e) => entryHtml(e, termsFor(hits, e.key))).join('')}
    </section>`;
  }
  if (order.length > limit) {
    html += `<p class="more"><button class="btn" data-more="${limit + PAGE_GROUPS}">Show more subtopics (${order.length - limit} more)</button></p>`;
  }
  return html;
}

/* ------------------------------------------------------------ subtopic view */
function viewSub() {
  const s = X.sub.get(S.key);
  if (!s) return `<h2 class="vh" tabindex="-1">Subtopic not found</h2><p class="empty">No subtopic has key ${esc(S.key)}. Keys look like 05.01.02.</p>`;
  const es = X.subEntries.get(s.key);
  const { hits } = S.q ? runSearch(S.q) : { hits: null };
  const all = D.subtopics; const i = all.indexOf(s);
  const prev = all[i - 1]; const next = all[i + 1];
  const mismatch = es.length !== s.count
    ? `<p class="note"><strong>Note:</strong> CMS's heading says ${s.count} states, but CMS lists ${es.length}. All ${es.length} listings are shown.</p>` : '';
  return `<p class="crumbs">${crumbsFor(s.key)}</p>
    <h2 class="vh" tabindex="-1">${esc(s.title)}</h2>
    <p class="lede"><span class="key">${s.key}</span> · ${s.count} states (as printed by CMS) · family: <a href="${link({ v: 'list', fam: s.fam, key: undefined })}">${esc(X.fam.get(s.fam).name)}</a> ·
      <a href="${esc(X.fa.get(s.key.slice(0, 2)).url)}#page=${s.page}" target="_blank" rel="noopener">CMS PDF, page ${s.page} ↗</a></p>
    ${mismatch}
    <h3>CMS definition</h3><blockquote class="def">${esc(s.def)}</blockquote>
    <h3>States listed</h3>
    <div class="chips famgrid">${es.map((e) => `<a class="chip" href="#e-${e.key}" data-scroll="e-${e.key}">${esc(X.state.get(e.st).name)}</a>`).join('')}</div>
    <div class="toolbar"><button class="btn" data-csv="sub">Export these ${es.length} rows as CSV</button></div>
    ${es.map((e) => entryHtml(e, termsFor(hits, e.key))).join('')}
    <p class="more">${prev ? `<a href="#v=sub&key=${prev.key}">← ${esc(prev.key)} ${esc(prev.title)}</a>` : ''}
      ${prev && next ? ' · ' : ''}${next ? `<a href="#v=sub&key=${next.key}">${esc(next.key)} ${esc(next.title)} →</a>` : ''}</p>`;
}

/* ------------------------------------------------------------ state view */
function statePicker(sel) {
  return `<label class="cmp-pick">Choose a state <select data-statepick><option value="">—</option>${D.states.map((s) =>
    `<option value="${s.code}"${s.code === sel ? ' selected' : ''}>${esc(s.name)}</option>`).join('')}</select></label>`;
}
function viewState() {
  if (!S.state) {
    return `<h2 class="vh" tabindex="-1">State view</h2><p class="lede">Every CMS listing for one state, grouped by focus area.</p>${statePicker('')}
      <div class="famgrid">${D.states.map((s) => `<a class="chip" href="${link({ state: s.code })}">${esc(s.name)} <span class="n">${X.stateEntries.get(s.code).length}</span></a>`).join('')}</div>
      <p class="note">Numbers are CMS entries (state × subtopic listings), not projects.</p>`;
  }
  const st = X.state.get(S.state);
  const { list, hits, expanded } = filtered();
  const allMine = X.stateEntries.get(S.state);
  // family counts from the unfiltered state entries; click to filter
  const fc = new Map();
  for (const e of allMine) fc.set(e.fam, (fc.get(e.fam) || 0) + 1);
  const famChips = X.cmsFams.filter((f) => fc.has(f.id)).sort((a, b) => fc.get(b.id) - fc.get(a.id)).map((f) =>
    `<a class="chip${S.fam === f.id ? ' on' : ''}" href="${link({ fam: S.fam === f.id ? undefined : f.id })}">${esc(f.name)} <span class="n">${fc.get(f.id)}</span></a>`).join('');
  const missing = X.cmsFams.filter((f) => !fc.has(f.id)).map((f) => esc(f.name));
  let html = `${statePicker(S.state)}
    <h2 class="vh" tabindex="-1">${esc(st.name)}</h2>
    <p class="lede">${allMine.length} CMS entries across ${new Set(allMine.map((e) => e.sub)).size} subtopics, touching ${fc.size} of ${X.cmsFams.length} search families.
      <span class="note">${allMine.filter((e) => e.rep.length).length} of these repeat text that also appears under another subtopic.</span></p>
    <h3>Subtopics per search family</h3>
    <div class="famgrid">${famChips}</div>
    ${missing.length ? `<p class="note">No CMS listing in: ${missing.join(', ')}.</p>` : ''}
    ${aliasNote(expanded)}
    <div class="toolbar">${activeFilters()}<button class="btn" data-csv="list">Export ${list.length} rows as CSV</button>
      <a href="${link({ v: 'compare', cmp: S.state })}">Compare with other states</a></div>`;
  if (!list.length) return html + `<p class="empty">No entries for ${esc(st.name)} match the current filters.</p>`;
  for (const f of D.focus_areas) {
    const es = list.filter((e) => e.fa === f.id);
    if (!es.length) continue;
    html += `<h3 class="fa-h">${esc(f.title)} <span class="n">${es.length}</span></h3>`;
    for (const e of es) {
      const s = X.sub.get(e.sub);
      const tm = termsFor(hits, e.key);
      html += `<h4 class="sub-h"><a href="${link({ v: 'sub', key: e.sub })}">${highlight(s.title, tm)}</a> <span class="path">· ${esc(X.topic.get(e.topic).title)}</span></h4>
        ${entryHtml(e, tm, { showState: false })}`;
    }
  }
  return html;
}

/* ------------------------------------------------------------ matrix view */
function bestEvidence(es) {
  let best = null;
  for (const e of es) {
    const o = OV && OV.entries[e.key];
    const ev = o ? (o.evidence || 'None found') : null;
    if (ev && (best === null || EV_ORDER.indexOf(ev) < EV_ORDER.indexOf(best))) best = ev;
  }
  return best;
}
function viewMatrix() {
  const byTopic = S.cols === 'topic';
  const evMode = !!(OV && S.ev);
  const { list, expanded } = filtered({ ignore: ['state'] });
  let cols = byTopic
    ? D.topics.filter((t) => (!S.fa || t.fa === S.fa) && (!S.topic || t.id === S.topic) && (!S.fam || t.fam === S.fam || D.subtopics.some((s) => s.topic === t.id && s.fam === S.fam)))
      .map((t) => ({ id: t.id, label: t.title, title: `${t.id} ${t.title}`, f: { topic: t.id } }))
    : X.cmsFams.filter((f) => !S.fam || f.id === S.fam).map((f) => ({ id: f.id, label: f.name, title: f.name, f: { fam: f.id } }));
  const colOf = (e) => (byTopic ? e.topic : e.fam);
  const cell = new Map(); // `${st}|${col}` -> entries
  for (const e of list) push(cell, `${e.st}|${colOf(e)}`, e);
  cols = cols.filter((c) => list.some((e) => colOf(e) === c.id) || (!S.q && !S.fa));
  const rows = D.states.filter((s) => !S.state || s.code === S.state);
  const colStates = new Map(cols.map((c) => [c.id, new Set()]));
  for (const e of list) colStates.get(colOf(e))?.add(e.st);

  const legend = evMode
    ? `<div class="legend" aria-label="Legend">${EV_ORDER.map((ev) => `<span><span class="sw" style="background:var(--ev-${ev.split(' ')[0].toLowerCase()})"></span>${esc(ev)} (${ev[0]})</span>`).join('')}
        <span><span class="sw" style="background:var(--ev-cms)"></span>CMS entry, no overlay record (·)</span><span>blank: no CMS entry</span></div>`
    : `<div class="legend"><span><span class="sw" style="background:var(--accent)"></span>State has at least one CMS entry</span><span>blank: no CMS entry</span></div>`;
  let html = `<h2 class="vh" tabindex="-1">Matrix: states × ${byTopic ? 'CMS topics' : 'search families'}</h2>
    <p class="lede">Shaded cells mean CMS lists the state at least once in that ${byTopic ? 'topic' : 'family'}. Column totals count <strong>states</strong>, not entries. A state counts once per column however many subtopics it appears in. Click a cell to read the entries.</p>
    ${aliasNote(expanded)}
    <div class="toolbar">
      <span role="group" aria-label="Columns">
        <a class="btn" role="button" aria-pressed="${!byTopic}" href="${link({ cols: undefined })}">Families</a>
        <a class="btn" role="button" aria-pressed="${byTopic}" href="${link({ cols: 'topic' })}">CMS topics</a>
      </span>
      ${OV ? `<a class="btn" role="button" aria-pressed="${evMode}" href="${link({ ev: evMode ? undefined : '1' })}">Colour by evidence</a>` : ''}
      ${activeFilters()}
    </div>${legend}`;
  if (!cols.length) return html + `<p class="empty">No columns match the current filters.</p>`;
  html += `<div class="mwrap" tabindex="0" role="region" aria-label="Matrix, scrollable"><table class="matrix">
    <caption class="sr">States (rows) by ${byTopic ? 'CMS topic' : 'search family'} (columns). Shaded: state has a CMS entry.</caption>
    <thead><tr><th class="corner row" scope="col">State</th>${cols.map((c) => `<th class="col" scope="col" title="${esc(c.title)}"><span>${esc(c.label)}</span></th>`).join('')}<th class="col" scope="col"><span>${byTopic ? 'Topics' : 'Families'} with entries</span></th></tr></thead><tbody>`;
  for (const r of rows) {
    let n = 0;
    html += `<tr><th class="row" scope="row"><a href="${link({ v: 'state', state: r.code })}">${esc(r.name)}</a></th>`;
    for (const c of cols) {
      const es = cell.get(`${r.code}|${c.id}`);
      if (!es) { html += `<td></td>`; continue; }
      n++;
      const subs = new Set(es.map((e) => e.sub)).size;
      let cls = 'on'; let mark = '';
      if (evMode) { const b = bestEvidence(es); cls = b ? `e-${b.split(' ')[0]}` : 'e-cms'; mark = b ? b[0] : '·'; }
      const lbl = `${r.name}, ${c.title}: ${subs} CMS subtopic${subs === 1 ? '' : 's'}${evMode ? `, evidence ${mark === '·' ? 'no overlay record' : bestEvidence(es)}` : ''}`;
      html += `<td class="${cls}"><a href="${link({ v: 'list', state: r.code, ...(byTopic ? { topic: c.id, fa: c.id.slice(0, 2) } : { fam: c.id }) })}" aria-label="${esc(lbl)}" title="${esc(lbl)}">${mark}</a></td>`;
    }
    html += `<td class="tot">${n}</td></tr>`;
  }
  html += `</tbody><tfoot><tr><th class="row" scope="row">States</th>${cols.map((c) => `<td>${colStates.get(c.id).size}</td>`).join('')}<td></td></tr></tfoot></table></div>`;
  return html;
}

/* ------------------------------------------------------------ compare view */
function viewCompare() {
  const picks = (S.cmp || '').split(',').filter((c) => X.state.has(c)).slice(0, 3);
  const sel = (i) => `<label>State ${i + 1}<select data-cmp><option value="">—</option>${D.states.map((s) =>
    `<option value="${s.code}"${picks[i] === s.code ? ' selected' : ''}>${esc(s.name)}</option>`).join('')}</select></label>`;
  let html = `<h2 class="vh" tabindex="-1">Compare states</h2>
    <p class="lede">Pick two or three states. Rows are search families; each cell lists the CMS subtopics where that state appears.</p>
    <div class="cmp-pick">${sel(0)}${sel(1)}${sel(2)}</div>${activeFilters()}`;
  if (picks.length < 2) return html + `<p class="empty">Choose at least two states.</p>`;
  const { list } = filtered({ ignore: ['state'] });
  const mine = new Map(picks.map((c) => [c, list.filter((e) => e.st === c)]));
  const fams = X.cmsFams.filter((f) => picks.some((c) => mine.get(c).some((e) => e.fam === f.id)));
  html += `<div class="toolbar"><button class="btn" data-csv="compare">Export compared entries as CSV</button></div>
    <div class="cwrap" tabindex="0" role="region" aria-label="Comparison table, scrollable"><table class="cmp"><thead><tr><th scope="col">Family</th>${picks.map((c) =>
      `<th scope="col"><a href="${link({ v: 'state', state: c })}">${esc(X.state.get(c).name)}</a><br><span class="n">${new Set(mine.get(c).map((e) => e.fam)).size} families · ${mine.get(c).length} entries</span></th>`).join('')}</tr></thead><tbody>`;
  for (const f of fams) {
    html += `<tr><th scope="row">${esc(f.name)}</th>${picks.map((c) => {
      const es = mine.get(c).filter((e) => e.fam === f.id);
      return es.length
        ? `<td><ul>${es.map((e) => `<li><a href="${link({ v: 'sub', key: e.sub })}">${esc(X.sub.get(e.sub).title)}</a></li>`).join('')}</ul></td>`
        : `<td class="none">—</td>`;
    }).join('')}</tr>`;
  }
  html += `</tbody></table></div>`;
  return html;
}

/* ------------------------------------------------------------ about view */
function viewAbout() {
  const t = D.meta.totals;
  const mism = D.subtopics.filter((s) => X.subEntries.get(s.key).length !== s.count);
  return `<div class="about"><h2 class="vh" tabindex="-1">About the data</h2>
    <p>This explorer reorganizes CMS's eight <a href="${esc(D.meta.index_url)}" rel="noopener">State Focus Area Documents</a> for the Rural Health Transformation Program (RHTP), which describe what each state planned for Budget Period 1. CMS's wording is quoted verbatim; nothing is summarized or rewritten.</p>
    <h3>CMS's note</h3>
    <blockquote>${D.meta.cms_note.paragraphs.map((p) => `<p>${linkify(esc(p))}</p>`).join('')}<p><small>${esc(D.meta.cms_note.footnote)}</small></p></blockquote>
    <h3>What an entry is, and is not</h3>
    <p>An entry is one state listed under one CMS subtopic. It is not a project, a procurement or a dollar figure. CMS lists the same state activity under several subtopics when it fits more than one. ${D.entries.filter((e) => e.rep.length).length} entries are flagged “Repeats text” because the state's paragraph substantially matches its own paragraph elsewhere. Counts in the matrix are states, never sums of entries.</p>
    <h3>Coverage</h3>
    <table><tbody><tr><th>Focus areas</th><td>${t.focus_areas}</td></tr><tr><th>CMS topics</th><td>${t.topics}</td></tr>
      <tr><th>Subtopics</th><td>${t.subtopics}</td></tr><tr><th>State entries</th><td>${t.entries.toLocaleString()}</td></tr>
      <tr><th>States</th><td>${D.states.length}</td></tr></tbody></table>
    ${mism.length ? `<p class="note">CMS's printed state count differs from the states CMS lists in: ${mism.map((s) => `<a href="#v=sub&key=${s.key}">${esc(s.title)}</a> (prints ${s.count}, lists ${X.subEntries.get(s.key).length})`).join('; ')}. Every listing is kept.</p>` : ''}
    <h3>Keys</h3>
    <p>Subtopic keys are <span class="key">FF.TT.SS</span>: focus area, topic and subtopic number in CMS's table-of-contents order (for example <a href="#v=sub&key=05.01.02">05.01.02</a>, Accessible Care › Mobile Health › Mobile Clinics &amp; Vans). Entry keys add the state code (<span class="key">05.01.02-CT</span>). The same keys are used on the tracker's Monday.com board, so they are never renumbered.</p>
    <h3>Search families</h3>
    <p>Search families are this tracker's grouping of CMS topics into seller-facing categories. They are not CMS classifications. Search expands common synonyms (for example MIH = community paramedicine).</p>
    <h3>Sources</h3>
    <ul>${D.focus_areas.map((f) => `<li><a href="${esc(f.url)}" rel="noopener">${esc(f.id)} ${esc(f.title)} (PDF)</a></li>`).join('')}</ul>
    <p>PDFs retrieved ${esc(D.meta.retrieved)}; verified by states as of ${esc(D.meta.cms_as_of)}. <a href="data/cms_activities.csv" download>Download all ${t.entries.toLocaleString()} entries (CSV)</a>.</p>
  </div>`;
}

/* ------------------------------------------------------------ CSV */
function csvCell(v) {
  const s = String(v ?? '');
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}
function exportCsv(kind) {
  let rows;
  if (kind === 'sub') rows = X.subEntries.get(S.key) || [];
  else if (kind === 'compare') {
    const picks = new Set((S.cmp || '').split(','));
    rows = filtered({ ignore: ['state'] }).list.filter((e) => picks.has(e.st));
  } else rows = filtered().list;
  const head = ['CMS Key', 'State', 'State Code', 'Focus Area', 'CMS Topic', 'CMS Subtopic', 'Search Family',
    'Family Primary', 'Repeated Text', 'CMS Text', 'CMS Definition', 'CMS As-Of', 'Source PDF'];
  if (OV) head.push('Evidence', 'RFP Count', 'Open Dollars', 'Next Deadline');
  const lines = [head.map(csvCell).join(',')];
  for (const e of rows) {
    const s = X.sub.get(e.sub);
    const r = [e.key, X.state.get(e.st).name, e.st, X.fa.get(e.fa).title, X.topic.get(e.topic).title, s.title,
      X.fam.get(e.fam).name, e.prim ? 'Yes' : 'No', e.rep.length ? 'Yes' : 'No', e.text, s.def,
      D.meta.cms_as_of, pdfHref(e)];
    if (OV) { const o = OV.entries[e.key] || {}; r.push(o.evidence || '', o.rfp_count ?? '', o.open_dollars ?? '', o.next_deadline || ''); }
    lines.push(r.map(csvCell).join(','));
  }
  const blob = new Blob(['\ufeff' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  const tag = [S.v, S.state, S.key, S.fa, S.topic, S.fam, S.q && 'search'].filter(Boolean).join('-').replace(/[^\w.-]+/g, '_');
  a.download = `rhtp-focus-areas-${tag || 'all'}.csv`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

init();
