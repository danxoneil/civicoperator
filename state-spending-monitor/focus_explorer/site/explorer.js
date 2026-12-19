/* CMS Focus Areas explorer: every page is static HTML; this script only adds
 *   - the search page (/search/?q=...&state=XX),
 *   - the compare page (/compare/?s=CO,IA,NV),
 *   - "/" to focus the search box, and
 *   - redirects for the old single-page links (#v=...).
 * CMS text is rendered verbatim (escaped); search highlighting only wraps
 * matched words in <mark>. */
'use strict';

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const ROOT = document.body.dataset.root || './';
const PAGE = document.body.dataset.page || '';
const STOP = new Set(['a', 'an', 'and', 'the', 'of', 'for', 'to', 'in', 'on', 'or', 'with', 'by', 'as', 'at', 'is', 'are', 'that', 'this', 'from']);
const PAGE_GROUPS = 40;

let D; let ALIASES = []; let MS; const X = {};

document.addEventListener('keydown', (ev) => {
  const t = ev.target;
  if (ev.key === '/' && !/INPUT|SELECT|TEXTAREA/.test(t.tagName)) { ev.preventDefault(); $('#q')?.focus(); }
});

async function load() {
  const [d, al] = await Promise.all([
    fetch(`${ROOT}data/explorer.json`).then((r) => r.json()),
    fetch(`${ROOT}data/aliases.json`).then((r) => r.json()),
  ]);
  D = d; ALIASES = al.groups || [];
  X.state = new Map(D.states.map((s) => [s.code, s]));
  X.topic = new Map(D.topics.map((t) => [t.id, t]));
  X.fa = new Map(D.focus_areas.map((f) => [f.id, f]));
  X.sub = new Map(D.subtopics.map((s) => [s.key, s]));
  X.subEntries = new Map();
  for (const e of D.entries) {
    e.sub = e.key.slice(0, 8); e.topic = e.key.slice(0, 5); e.fa = e.key.slice(0, 2);
    (X.subEntries.get(e.sub) || X.subEntries.set(e.sub, []).get(e.sub)).push(e);
  }
}

/* ------------------------------------------------------------ old links */
async function legacyRedirect() {
  const p = new URLSearchParams(location.hash.replace(/^#/, ''));
  const v = p.get('v');
  if (!v) return;
  await load();
  let to = null;
  if (v === 'sub' && X.sub.has(p.get('key'))) to = X.sub.get(p.get('key')).path;
  else if (v === 'state' && X.state.has(p.get('state'))) to = X.state.get(p.get('state')).path;
  else if (v === 'matrix') to = 'matrix/';
  else if (v === 'compare') to = `compare/${p.get('cmp') ? `?s=${encodeURIComponent(p.get('cmp'))}` : ''}`;
  else if (v === 'about') to = 'about/';
  else if (v === 'list' && p.get('q')) to = `search/?q=${encodeURIComponent(p.get('q'))}`;
  else if (v === 'list' && p.get('state') && X.state.has(p.get('state'))) to = X.state.get(p.get('state')).path;
  else if (v === 'list') to = 'activities/';
  if (to) location.replace(ROOT + to); else history.replaceState(null, '', location.pathname);
}

/* ------------------------------------------------------------ search */
function processTerm(t) {
  const w = t.toLowerCase().replace(/[’']/g, '');
  return w && !STOP.has(w) ? w : null;
}
function buildIndex() {
  MS = new MiniSearch({
    idField: 'key', fields: ['title', 'def', 'text', 'state', 'topic'], processTerm,
    searchOptions: { boost: { title: 3, topic: 2, state: 2, def: 1.2 } },
  });
  X.docText = new Map();
  MS.addAll(D.entries.map((e) => {
    const s = X.sub.get(e.sub);
    X.docText.set(e.key, `${s.title}\n${s.def}\n${e.text}\n${X.topic.get(e.topic).title}`);
    return { key: e.key, title: s.title, def: s.def, text: e.text, state: X.state.get(e.st).name, topic: X.topic.get(e.topic).title };
  }));
}
const reEsc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const altPattern = (p) => reEsc(p).replace(/[- ]+/g, '[-\\s]+');
const isAcronym = (p) => /^[A-Z]{2,6}s?$/.test(p);
/* Acronyms (MIH, CP, AI) match case-sensitively; phrases case-insensitively, as whole phrases. */
function groupMatchers(g) {
  const wrap = (alts, flags) => (alts.length
    ? new RegExp(`(?<![\\p{L}\\p{N}])(?:${alts.map(altPattern).join('|')})s?(?![\\p{L}\\p{N}])`, flags) : null);
  return [wrap(g.filter(isAcronym), 'gu'), wrap(g.filter((p) => !isAcronym(p)), 'giu')].filter(Boolean);
}
/* Each synonym group found in the query becomes one concept (MIH -> MIH |
 * mobile integrated health | community paramedicine ...); MiniSearch ranks
 * candidates and a candidate is kept only if a phrase of each group occurs. */
function buildQuery(q) {
  let rest = ` ${q.replace(/[“”"]/g, ' ')} `;
  const concepts = []; const groups = []; const phrases = []; const words = [];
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
  for (const w of rest.split(/[^\p{L}\p{N}'’-]+/u)) {
    for (const part of w.split('-')) if (processTerm(part)) { concepts.push(part); words.push(processTerm(part)); }
  }
  return { concepts, words, groups };
}
function runSearch(q) {
  const { concepts, words, groups } = buildQuery(q);
  const expanded = groups.map((gi) => ALIASES[gi]);
  if (!concepts.length) return { hits: new Map(), expanded };
  const matchers = groups.map((gi) => groupMatchers(ALIASES[gi]));
  const res = MS.search({ combineWith: 'AND', queries: concepts },
    { prefix: (t) => t.length >= 4, fuzzy: (t) => (t.length >= 6 ? 0.15 : false) });
  const aliasOnly = new Set();
  for (const gi of groups) for (const p of ALIASES[gi]) for (const t of p.split(/[^\p{L}\p{N}]+/u)) {
    const w = processTerm(t); if (w && !words.includes(w)) aliasOnly.add(w);
  }
  const flat = matchers.flat();
  const hits = new Map();
  for (const r of res) {
    const doc = X.docText.get(r.id);
    if (!matchers.every((ms) => ms.some((re) => { re.lastIndex = 0; return re.test(doc); }))) continue;
    hits.set(r.id, { score: r.score, terms: new Set(r.terms.map((t) => t.toLowerCase()).filter((t) => !aliasOnly.has(t))), res: flat });
  }
  return { hits, expanded };
}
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
    while ((m = tok.exec(text))) if (hl.terms.has(m[0].toLowerCase().replace(/[’']/g, ''))) ranges.push([m.index, m.index + m[0].length]);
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
function unionHl(hits, es) {
  const terms = new Set(); let res = [];
  for (const e of es) { const h = hits.get(e.key); if (h) { h.terms.forEach((t) => terms.add(t)); res = h.res; } }
  return { terms, res };
}

function renderSearch(limit = PAGE_GROUPS) {
  const params = new URLSearchParams(location.search);
  const q = (params.get('q') || '').trim();
  const stFilter = X.state.has(params.get('state')) ? params.get('state') : '';
  $('#q').value = q;
  const tool = $('#tool');
  if (!q) { tool.innerHTML = '<p class="lede">Type a word or phrase above: a service (doulas), a technology (cybersecurity) or an acronym (MIH).</p>'; return; }
  document.title = `“${q}”: search · ${document.title.split(' · ').slice(-1)[0]}`;
  const { hits, expanded } = runSearch(q);
  const all = D.entries.filter((e) => hits.has(e.key));
  const list = all.filter((e) => !stFilter || e.st === stFilter);
  const groups = new Map();
  for (const e of list) (groups.get(e.sub) || groups.set(e.sub, []).get(e.sub)).push(e);
  const best = (k) => Math.max(...groups.get(k).map((e) => hits.get(e.key).score));
  const order = [...groups.keys()].sort((a, b) => best(b) - best(a));
  const byState = new Map();
  for (const e of all) byState.set(e.st, (byState.get(e.st) || 0) + 1);
  const href = (patch) => { const p = new URLSearchParams({ q, ...(stFilter ? { state: stFilter } : {}) }); for (const [k, v] of Object.entries(patch)) (v ? p.set(k, v) : p.delete(k)); return `?${p}`; };
  const chips = D.states.filter((s) => byState.has(s.code)).map((s) =>
    `<a class="chip${stFilter === s.code ? ' on' : ''}" href="${href({ state: stFilter === s.code ? '' : s.code })}" title="${esc(s.name)}">${esc(s.code)} <span class="n">${byState.get(s.code)}</span></a>`).join('');
  let html = `<h2 class="vh">Results for “${esc(q)}”${stFilter ? ` in ${esc(X.state.get(stFilter).name)}` : ''}</h2>
    <p class="lede">${list.length.toLocaleString()} state entries under ${groups.size} subtopics, in ${new Set(list.map((e) => e.st)).size} states. <span class="note">An entry is a CMS listing, not a project.</span></p>
    ${expanded.length ? `<p class="note">Also matched synonyms: ${expanded.map((g) => esc(g.join(' = '))).join('; ')}.</p>` : ''}`;
  if (!all.length) { tool.innerHTML = `${html}<p class="empty">No CMS text matches. Try fewer or different words.</p>`; return; }
  html += `<div class="facets"><h3>By state</h3><div class="chips">${chips}</div></div>`;
  for (const k of order.slice(0, limit)) {
    const s = X.sub.get(k); const es = groups.get(k); const t = X.topic.get(s.topic); const f = X.fa.get(t.fa);
    const hl = unionHl(hits, es);
    html += `<section class="group"><h3><a href="${ROOT}${s.path}">${highlight(s.title, hl)}</a> <span class="n">${es.length} of ${X.subEntries.get(k).length} states</span></h3>
      <p class="path"><a href="${ROOT}${f.path}">${esc(f.title)}</a> › <a href="${ROOT}${t.path}">${esc(t.title)}</a> · <span class="key">${k}</span></p>
      <p class="def">${highlight(s.def, hl)}</p>
      ${es.map((e) => `<article class="entry"><header><a class="st" href="${ROOT}${s.path}#${X.state.get(e.st).slug}">${esc(X.state.get(e.st).name)}</a><span class="key">${e.key}</span></header>
        <p class="text">${highlight(e.text, hits.get(e.key))}</p></article>`).join('')}</section>`;
  }
  if (order.length > limit) html += `<p class="more"><button class="btn" type="button" data-more="${limit + PAGE_GROUPS}">Show more subtopics (${order.length - limit} more)</button></p>`;
  tool.innerHTML = html;
  const more = $('[data-more]', tool);
  if (more) more.addEventListener('click', () => renderSearch(+more.dataset.more));
}

/* ------------------------------------------------------------ compare */
function renderCompare() {
  const picks = [...new Set((new URLSearchParams(location.search).get('s') || '').toUpperCase().split(','))].filter((c) => X.state.has(c)).slice(0, 3);
  const sel = (i) => `<label>State ${i + 1}<select data-cmp><option value="">—</option>${D.states.map((s) =>
    `<option value="${s.code}"${picks[i] === s.code ? ' selected' : ''}>${esc(s.name)}</option>`).join('')}</select></label>`;
  let html = `<p class="lede">Pick two or three states. Rows are CMS topics; each cell lists the CMS subtopics where that state appears.</p>
    <div class="cmp-pick">${sel(0)}${sel(1)}${sel(2)}</div>`;
  if (picks.length >= 2) {
    const mine = new Map(picks.map((c) => [c, D.entries.filter((e) => e.st === c)]));
    html += `<div class="cwrap" tabindex="0" role="region" aria-label="Comparison table (scrollable)"><table class="cmp"><thead><tr><th scope="col">CMS topic</th>${picks.map((c) =>
      `<th scope="col"><a href="${ROOT}${X.state.get(c).path}">${esc(X.state.get(c).name)}</a><br><span class="n">${mine.get(c).length} subtopics · ${new Set(mine.get(c).map((e) => e.topic)).size} topics</span></th>`).join('')}</tr></thead><tbody>`;
    for (const f of D.focus_areas) {
      const tps = D.topics.filter((t) => t.fa === f.id && picks.some((c) => mine.get(c).some((e) => e.topic === t.id)));
      if (!tps.length) continue;
      html += `<tr class="fa-row"><th colspan="${picks.length + 1}" scope="colgroup"><a href="${ROOT}${f.path}">${esc(f.title)}</a></th></tr>`;
      for (const t of tps) {
        html += `<tr><th scope="row"><a href="${ROOT}${t.path}">${esc(t.title)}</a></th>${picks.map((c) => {
          const es = mine.get(c).filter((e) => e.topic === t.id);
          return es.length ? `<td><ul>${es.map((e) => `<li><a href="${ROOT}${X.sub.get(e.sub).path}#${X.state.get(c).slug}">${esc(X.sub.get(e.sub).title)}</a></li>`).join('')}</ul></td>` : '<td class="none">—</td>';
        }).join('')}</tr>`;
      }
    }
    html += '</tbody></table></div>';
  } else html += '<p class="empty">Choose at least two states.</p>';
  const tool = $('#tool');
  tool.innerHTML = html;
  tool.querySelectorAll('select[data-cmp]').forEach((s) => s.addEventListener('change', () => {
    const v = [...tool.querySelectorAll('select[data-cmp]')].map((x) => x.value).filter(Boolean);
    history.replaceState(null, '', v.length ? `?s=${[...new Set(v)].join(',')}` : location.pathname);
    renderCompare();
  }));
}

(async () => {
  try {
    if (PAGE === 'home') await legacyRedirect();
    else if (PAGE === 'search') { await load(); buildIndex(); renderSearch(); }
    else if (PAGE === 'compare') { await load(); renderCompare(); }
  } catch (e) {
    const tool = $('#tool');
    if (tool) tool.innerHTML = `<p class="empty">Could not load the data (${esc(e.message)}).</p>`;
  }
})();
