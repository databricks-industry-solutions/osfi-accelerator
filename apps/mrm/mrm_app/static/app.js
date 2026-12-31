/* MRM Registry single-page UI. Plain JS, hash routes. Reads as the signed-in user, plus
   append-only writes attributed to them (the server checks as the user and writes with the app's
   service principal): sign-off decisions (POST /api/signoff/decisions) and control attestations
   (POST /api/frameworks/attestations). */
(function () {
  'use strict';

  const app = document.getElementById('app');

  // ---------- helpers ----------
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const dash = '<span class="muted">&mdash;</span>';
  const val = (v) => (v === null || v === undefined || v === '' ? dash : esc(v));
  const list = (v) => (Array.isArray(v) && v.length ? v.map(esc).join(', ') : dash);
  const when = (v) => {
    if (!v) return dash;
    const d = new Date(v);
    return isNaN(d) ? esc(v) : esc(d.toISOString().replace('T', ' ').slice(0, 16) + ' UTC');
  };
  const pill = (v, cls) => (v ? `<span class="pill ${esc(cls || v)}">${esc(String(v).replace('_', ' '))}</span>` : dash);

  async function api(path, opts) {
    const res = await fetch(path, Object.assign({ headers: { 'Content-Type': 'application/json' } }, opts || {}));
    let body = null;
    try { body = await res.json(); } catch (_) { /* non-JSON */ }
    if (!res.ok) {
      const err = new Error((body && body.message) || `Request failed (${res.status})`);
      err.status = res.status;
      throw err;
    }
    return body;
  }

  function loading(text) {
    app.innerHTML = `<p class="muted"><span class="spinner"></span>${esc(text || 'Loading')}&hellip;</p>`;
  }
  function failed(e) {
    app.innerHTML = `<div class="note error"><strong>Could not load this page.</strong> ${esc(e.message)}</div>`;
  }
  function table(cols, rows, opts) {
    opts = opts || {};
    if (!rows || !rows.length) return `<div class="table-wrap"><div class="empty">${esc(opts.empty || 'Nothing to show.')}</div></div>`;
    const head = cols.map((c) => `<th>${esc(c.label)}</th>`).join('');
    const body = rows.map((r, i) => {
      const cls = [opts.onRow ? 'clickable' : '', opts.rowClass ? opts.rowClass(r) : ''].join(' ').trim();
      const attr = opts.onRow ? ` data-row="${i}" tabindex="0"` : '';
      return `<tr class="${cls}"${attr}>${cols.map((c) => `<td>${c.render ? c.render(r) : val(r[c.key])}</td>`).join('')}</tr>`;
    }).join('');
    return `<div class="table-wrap"><table class="data"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
  }
  function bindRows(container, rows, onRow) {
    container.querySelectorAll('tr[data-row]').forEach((tr) => {
      const go = () => onRow(rows[Number(tr.dataset.row)]);
      tr.addEventListener('click', go);
      tr.addEventListener('keydown', (e) => { if (e.key === 'Enter') go(); });
    });
  }
  const modelHref = (key) => `#/model/${encodeURIComponent(key)}`;

  // ---------- single-model walkthrough (available without registry queries) ----------
  function walkthrough() {
    app.innerHTML = `
      <div class="hero"><h1>One model, from development to monitoring.</h1>
        <p>Follow one version through training, evaluation, independent review, approval and serving.
        The registry carries the evidence and decisions across every stage.</p></div>
      <section class="block"><h2>Start with a candidate</h2>
        <p>Use the <strong>single model lifecycle</strong> job in your deployed bundle. Run
        <strong>train</strong> first to create the synthetic credit-risk model <code>pd_lifecycle</code>.
        Keep its version number. This step registers a candidate and does not start an endpoint.</p>
        <p>Run <strong>publish-evidence</strong> with that version to publish its demonstration evaluation pack,
        then run the registry refresh and choose the model in <a href="#/">Overview</a>.
        With Lakebase enabled, synchronize after refresh to publish its evidence to the app.</p>
        <form id="walkthroughModel" class="ask-box"><input id="walkthroughKey" aria-label="Model key"
          placeholder="catalog.schema.pd_lifecycle" required>
          <button class="btn" type="submit">Open model evidence</button></form>
      </section>
      <div class="lifecycle-grid">
        <section class="block"><h2>1. Train and register</h2><p>The developer records purpose, intended use,
          limitations and ownership, trains the model and registers a numbered Unity Catalog version.</p>
          <p><strong>Evidence:</strong> MLflow run, parameters, dataset lineage, model artifact,
          signature and version description.</p></section>
        <section class="block"><h2>2. Evaluate</h2><p>Inspect holdout performance, calibration, stability
          and fairness against documented acceptance standards. Review the scores alongside the model's limitations.</p>
          <p><strong>Evidence:</strong> Metrics and evaluation artifacts in the model evidence pack.
          Framework pre-validation checks documentation; it does not replace performance testing.</p></section>
        <section class="block"><h2>3. Review independently</h2><p>A reviewer who did not develop or own
          the model assesses conceptual soundness, test results and findings. The owner or developer first selects
          <strong>Request review</strong>. Then the reviewer opens <strong>Record a decision</strong>
          on the model page and select <strong>Reviewer</strong>.</p><p><strong>Evidence:</strong>
          Recommendation, rationale, conditions, actor identity and evidence snapshot.</p></section>
        <section class="block"><h2>4. Approve the version</h2><p>A separate approver records approved uses,
          risk rating, residual risk and the next review date. Tier policy can require security attestation.
          A new version or changed evidence pack needs fresh review and approval.</p><p><strong>Evidence:</strong>
          Sign-off history and current state in the model page and <a href="#/signoff">Sign-off queue</a>.</p></section>
        <section class="block"><h2>5. Serve after approval</h2><p>Synchronize Lakebase decisions back to
          Unity Catalog before deployment. Run the lifecycle job's <strong>serve</strong> step with the
          exact approved version. Its gate blocks missing, rejected or overdue approval before endpoint changes.</p>
          <p><strong>Evidence:</strong> Serving configuration, selected version and inference logging.
          Refresh and synchronize again to show deployment evidence.</p></section>
        <section class="block"><h2>6. Monitor and repeat</h2><p>Run <strong>monitor</strong> with that version
          to score a synthetic portfolio and create label-aware monitoring. Refresh evidence after monitor outputs
          arrive. Compare ongoing quality, drift and performance with the development baseline.</p>
          <p><strong>Evidence:</strong> Monitoring metrics and review triggers. Breaches and material changes
          lead back to independent review; retraining creates a new candidate.</p></section>
      </div>
      <section class="block"><h2>Keep the roles clear</h2><p>The example job trains, serves and scores.
        Registry refresh collects evidence and evaluates active controls. People record review and approval
        decisions. OSFI E-23 supplies an example framework; the lifecycle applies across frameworks.</p>
        <p>The optional four-model showcase auto-serves synthetic models to demonstrate evidence collection.
        Use the single-model lifecycle path to practice approval before serving.</p></section>`;
    document.getElementById('walkthroughModel').addEventListener('submit', (event) => {
      event.preventDefault();
      const key = document.getElementById('walkthroughKey').value.trim();
      if (key) location.hash = modelHref(key);
    });
  }

  // ---------- overview ----------
  async function overview() {
    loading('Loading the registry');
    const d = await api('/api/registry/overview');
    const k = d.kpis;
    const kpi = (label, value, alert) => `<div class="kpi${alert ? ' alert' : ''}"><div class="label">${esc(label)}</div><div class="value">${value === null || value === undefined ? '&mdash;' : esc(value)}</div></div>`;
    const cols = [
      { label: 'Model', render: (r) => `<a href="${modelHref(r.model_key)}">${esc(r.use_case || r.model_key)}</a><div class="muted mono">${esc(r.model_key)}</div>` },
      { label: 'Type', key: 'model_type' },
      { label: 'Risk tier', render: (r) => val(r.risk_tier) },
      { label: 'Owner', key: 'owner' },
      { label: 'Version', render: (r) => val(r.champion_version ? `${r.model_version} (champion ${r.champion_version})` : r.model_version) },
      { label: 'Served', render: (r) => (r.endpoint_name ? pill('served', 'ok') : dash) },
      { label: 'Gaps', render: (r) => `${esc(r.gap_count ?? 0)} ${r.max_severity ? pill(r.max_severity) : ''}` },
      { label: 'Status', render: (r) => (r.status && r.status !== 'active' ? pill(r.status, 'warn') : '<span class="muted">active</span>') },
      { label: 'Sign-off', render: (r) => pill(r.signoff_state) },
    ];
    app.innerHTML = `
      <div class="hero"><h1>Model risk, <span class="accent">evidenced</span>.</h1>
        <p>Every model in scope, the evidence harvested from Unity Catalog and MLflow, the rule-pack findings, and where each model stands in sign-off.</p>
        <p><a href="#/walkthrough">Start the single-model walkthrough &rarr;</a></p></div>
      <div class="kpis">${kpi('Models', k.models)}${kpi('Served', k.served)}${kpi('High-severity gaps', k.high_gaps, k.high_gaps > 0)}${kpi('Pending sign-off', k.pending_signoff, k.pending_signoff > 0)}${kpi('Not in inventory', k.not_inventoried, k.not_inventoried > 0)}</div>
      ${d.signoff_available ? '' : '<div class="note warn">Sign-off status is not available yet (the <code>signoff_status</code> view is missing). Re-run the setup job.</div>'}
      <section class="block"><h2>Model inventory</h2><p class="info">Sorted by worst gap severity. Select a model to open its evidence pack.</p>
      ${table(cols, d.models, { onRow: true, empty: 'No models yet. Run the refresh job.' })}</section>
      ${(d.coverage || []).length ? `<section class="block"><h2>Not in the inventory</h2><p class="info">Unity Catalog models you can see that the registry does not track (E-23 2.1 asks for every model to be identified). Triage each: add its schema to a discovery scope, or, if its inherent model risk is negligible, approve an exemption (recorded as you, append-only) and tag it <code>mrm_exclude=true</code>.</p>
      ${table([
        { label: 'Model', render: (r) => `<span class="mono">${esc(r.model_name)}</span>${r.comment ? `<div class="muted">${esc(r.comment)}</div>` : ''}` },
        { label: 'Owner', key: 'owner' },
        { label: 'Why', render: (r) => pill(r.reason === 'outside_scope' ? 'outside scope' : 'in scope, not inventoried', 'warn') },
        { label: 'Exemption (E-23 2.2)', render: (r) => (r.exempted_by ? `${pill('exempt', 'ok')}<div class="muted">${esc(r.exempted_by)} · ${when(r.exempted_at)}</div>` : `<button class="btn exempt" data-model="${esc(r.model_name)}">Approve exemption</button>`) },
      ], d.coverage)}</section>` : ''}
      ${(d.retired || []).length ? `<section class="block"><h2>Retired models</h2><p class="info">Models that left scope. Their last inventory record, versions and declared dependencies are kept (E-23 3.6).</p>
      ${table([
        { label: 'Model', render: (r) => `${esc(r.use_case || r.model_key)}<div class="muted mono">${esc(r.model_key)}</div>` },
        { label: 'Last version', key: 'model_version' },
        { label: 'Risk tier', render: (r) => val(r.risk_tier) },
        { label: 'Owner', key: 'owner' },
        { label: 'Versions kept', key: 'n_versions' },
        { label: 'Dependencies kept', key: 'n_dependencies' },
        { label: 'Retired', render: (r) => `${when(r.retired_at)}<div class="muted">${esc(String(r.reason || '').replace('_', ' '))}</div>` },
      ], d.retired)}</section>` : ''}`;
    bindRows(app, d.models, (r) => { location.hash = modelHref(r.model_key); });
    app.querySelectorAll('button.exempt').forEach((b) => b.addEventListener('click', async () => {
      const rationale = window.prompt(`Exempt ${b.dataset.model} from model lifecycle governance.\nWhy is its inherent model risk negligible?`);
      if (!rationale || !rationale.trim()) return;
      b.disabled = true;
      try {
        await api('/api/signoff/exemptions', { method: 'POST', body: JSON.stringify({ model_name: b.dataset.model, rationale }) });
        route();
      } catch (err) { b.disabled = false; window.alert(err.message); }
    }));
  }

  // ---------- model ----------
  function lineageSvg(key, edges) {
    if (!edges.length) return '<div class="table-wrap"><div class="empty">No lineage recorded.</div></div>';
    const left = edges.filter((e) => e.edge_type === 'data');
    const right = edges.filter((e) => e.edge_type !== 'data');
    const rowH = 46, W = 960, boxW = 300, boxH = 34;
    const n = Math.max(left.length, right.length, 1);
    const H = n * rowH + 20;
    const cy = H / 2;
    const short = (s, max) => (s.length > max ? '…' + s.slice(-(max - 1)) : s);
    const node = (x, y, label, kind, cls) => `<g class="node ${cls || ''}"><rect x="${x}" y="${y - boxH / 2}" width="${boxW}" height="${boxH}"></rect>
      <text x="${x + 10}" y="${y - 2}">${esc(short(label, 40))}</text><text class="kind" x="${x + 10}" y="${y + 11}">${esc(kind)}</text><title>${esc(label)}</title></g>`;
    const ys = (arr) => arr.map((_, i) => (H - arr.length * rowH) / 2 + i * rowH + rowH / 2);
    const ly = ys(left), ry = ys(right);
    const mx = (W - boxW) / 2;
    let paths = '', nodes = node(mx, cy, key, 'model', 'model');
    left.forEach((e, i) => {
      nodes += node(10, ly[i], e.target, `${e.context || 'data'} · ${e.provenance || ''}`);
      paths += `<path class="${esc(e.provenance)}" d="M${10 + boxW},${ly[i]} C${mx - 40},${ly[i]} ${mx - 60},${cy} ${mx},${cy}"></path>`;
    });
    right.forEach((e, i) => {
      const x = W - boxW - 10;
      nodes += node(x, ry[i], e.target, `${e.context || 'model'} · ${e.provenance || ''}`);
      paths += `<path class="${esc(e.provenance)}" d="M${mx + boxW},${cy} C${x - 60},${cy} ${x - 40},${ry[i]} ${x},${ry[i]}"></path>`;
    });
    return `<div class="table-wrap lineage"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Lineage">${paths}${nodes}</svg></div>
      <p class="info muted">Left: data inputs. Right: upstream models, endpoints and functions. Dashed = asserted by tag or resources.</p>`;
  }

  // ---------- markdown (notebook cells, descriptions, guidance) ----------
  // Source is HTML-escaped before marked runs, so authored text can never inject markup; links
  // are kept only for http(s) and in-page anchors.
  function md(src) {
    const safe = esc(src || '');
    let html = window.marked && typeof window.marked.parse === 'function'
      ? window.marked.parse(safe.replace(/&gt;/g, '>'), { mangle: false, headerIds: false })
      : `<p>${safe.replace(/\n\n+/g, '</p><p>').replace(/\n/g, '<br>')}</p>`;
    html = html.replace(/href="(?!https?:\/\/|#)[^"]*"/gi, 'href="#"');
    return html;
  }

  // ---------- citations: element_id -> highlighted source page drawer ----------
  function citeLinks(guideline, ids) {
    if (!ids || !ids.length) return pill('uncited', 'warn');
    return ids.map((id) => `<button type="button" class="cite" data-guideline="${esc(guideline)}" data-element="${esc(id)}" title="Open the cited passage">${esc(id)}</button>`).join(' ');
  }
  async function openCitation(guideline, elementId) {
    document.querySelectorAll('.cite-drawer-overlay').forEach((o) => o.remove());
    const q = `guideline=${encodeURIComponent(guideline)}&element_id=${encodeURIComponent(elementId)}`;
    const overlay = document.createElement('div');
    overlay.className = 'cite-drawer-overlay';
    overlay.innerHTML = `
      <aside class="cite-drawer" role="dialog" aria-modal="true" aria-label="Cited source">
        <header class="cite-drawer-head">
          <div><div class="cite-drawer-title">${esc(guideline)}</div>
            <div class="cite-drawer-sub muted">Cited passage &middot; element ${esc(elementId)}</div></div>
          <button class="cite-drawer-close" type="button" aria-label="Close" data-act="close">&times;</button>
        </header>
        <div class="cite-drawer-body">
          <div class="cite-text muted"><span class="spinner"></span>Loading the passage&hellip;</div>
          <img class="cite-img" alt="Guideline page with the cited passage highlighted" hidden>
        </div>
      </aside>`;
    const close = () => { overlay.remove(); document.removeEventListener('keydown', onKey); };
    const onKey = (e) => { if (e.key === 'Escape') close(); };
    overlay.addEventListener('click', (e) => { if (e.target === overlay || (e.target.dataset && e.target.dataset.act === 'close')) close(); });
    document.addEventListener('keydown', onKey);
    document.body.appendChild(overlay);
    requestAnimationFrame(() => overlay.classList.add('open'));
    const text = overlay.querySelector('.cite-text');
    const img = overlay.querySelector('.cite-img');
    try {
      const el = await api(`/api/guidelines/element?${q}`);
      text.classList.remove('muted');
      const locator = el.source_locator || (el.page_id == null ? 'Source text' : `Page ${el.page_id + 1}`);
      text.innerHTML = `<div class="muted">${esc(locator)} &middot; ${esc(el.element_type || 'text')}</div><blockquote>${esc(el.content)}</blockquote>${el.source_sha256 ? `<p class="muted mono">Source SHA256: ${esc(el.source_sha256)}</p>` : ''}`;
      if (el.has_image) {
        img.onload = () => { img.hidden = false; };
        img.onerror = () => { text.insertAdjacentHTML('beforeend', '<div class="note warn">The page image could not be loaded.</div>'); };
        img.src = `/api/guidelines/citation?${q}`;
      } else {
        text.insertAdjacentHTML('beforeend', '<div class="note">This source provides text citations. Excel references use worksheet and cell locations without a PDF page image.</div>');
      }
    } catch (e) {
      text.innerHTML = `<div class="note error">${esc(e.message)}</div>`;
    }
  }
  document.addEventListener('click', (e) => {
    const b = e.target.closest && e.target.closest('button.cite');
    if (b) { e.preventDefault(); openCitation(b.dataset.guideline, b.dataset.element); }
  });

  // ---------- pre-validation rendering (stored and on-demand) ----------
  const VERDICT_CLASS = { ready: 'ok', strengthen: 'warn', missing: 'high', over_indexed: 'info', deferred: 'muted', not_applicable: 'muted' };
  const VERDICT_ORDER = ['missing', 'strengthen', 'over_indexed', 'ready', 'deferred', 'not_applicable'];
  const parseJson = (v) => { try { return typeof v === 'string' ? JSON.parse(v) : (v || {}); } catch (_) { return {}; } };
  const verdictPill = (v) => pill(String(v || '').replace('_', ' '), VERDICT_CLASS[v]);
  const countsHtml = (c) => VERDICT_ORDER.filter((k) => c && c[k]).map((k) => `${verdictPill(k)} ${esc(c[k])}`).join(' &nbsp; ') || dash;

  function findingsTable(guideline, findings) {
    const rows = (findings || []).slice().sort((a, b) => VERDICT_ORDER.indexOf(a.verdict) - VERDICT_ORDER.indexOf(b.verdict) || (a.section_id || 0) - (b.section_id || 0));
    return table([
      { label: 'Verdict', render: (r) => verdictPill(r.verdict) },
      { label: 'Requirement', render: (r) => `<span class="req-id">${esc(r.anchor || '')}</span> ${esc(r.requirement)}<div class="muted">${esc(r.section_title || '')}</div>` },
      { label: 'Domain', key: 'domain' },
      { label: 'Stage', key: 'stage' },
      { label: 'Evidence', render: (r) => `${esc(r.evidence)}${r.next_step ? `<div><strong>Next step:</strong> ${esc(r.next_step)}</div>` : ''}` },
      { label: 'Cited', render: (r) => citeLinks(r.guideline || guideline, r.cited === false ? [] : r.element_ids) },
    ], rows, { empty: 'No requirements were assessed.' });
  }
  function summaryHtml(summary, counts, meta) {
    const s = parseJson(summary);
    return `<div class="facts">
        <div class="fact"><div class="k">Guideline</div><div class="v mono">${esc(meta.guideline)}</div></div>
        <div class="fact"><div class="k">Assessed</div><div class="v">${meta.when ? when(meta.when) : 'just now'}${meta.endpoint ? ` &middot; ${esc(meta.endpoint)}` : ''}</div></div>
        <div class="fact"><div class="k">Verdicts</div><div class="v">${countsHtml(parseJson(counts))}</div></div>
        <div class="fact"><div class="k">Domains</div><div class="v">${list(meta.domains)}</div></div>
      </div>
      ${s.pov ? `<div class="note">${esc(s.pov)}</div>` : ''}
      ${s.confidence ? `<p class="info muted">${esc(s.confidence)}</p>` : ''}`;
  }
  function storedPrevalidation(pv) {
    if (!pv.available) return '<div class="note warn">Pre-validation tables are not set up yet. Re-run the setup job.</div>';
    const runs = (pv.runs || []).filter((r) => r.status === 'succeeded');
    if (!runs.length) return '<div class="table-wrap"><div class="empty">No stored results. Run one below, or run the pre-validate job to store results.</div></div>';
    const seen = new Set();
    return runs.filter((r) => (seen.has(r.guideline) ? false : seen.add(r.guideline))).map((r) => `
      <h3>Stored result &middot; ${esc(r.guideline)}</h3>
      ${summaryHtml(r.summary, r.verdict_counts, { guideline: r.guideline, when: r.finished_at, endpoint: r.endpoint, domains: r.domains })}
      ${findingsTable(r.guideline, (pv.findings || []).filter((f) => f.guideline === r.guideline))}`).join('');
  }

  // ---------- on-demand pre-validation (guideline picker + live agents over SSE) ----------
  let guidelinesCache = null;
  async function loadGuidelines() {
    if (!guidelinesCache) guidelinesCache = await api('/api/guidelines');
    return guidelinesCache;
  }
  function pickerHtml(g) {
    const loaded = (g.guidelines || []).filter((x) => x.loaded || x.n_sections > 0);
    if (!g.available || !loaded.length) return '<div class="note warn">No guidelines are loaded. Run the <strong>load guidelines</strong> job, then reload this page.</div>';
    const groups = {};
    loaded.forEach((x) => { (groups[x.jurisdiction || 'Other'] = groups[x.jurisdiction || 'Other'] || []).push(x); });
    const opts = Object.keys(groups).sort().map((j) => `<optgroup label="${esc(j)}">${groups[j].map((x) => `<option value="${esc(x.guideline)}">${esc(x.title || x.guideline)}${x.status === 'superseded' ? ' (superseded)' : ''}</option>`).join('')}</optgroup>`).join('');
    return `<div class="toolbar no-print"><label class="muted" for="pvGuideline">Assess against</label>
      <select id="pvGuideline">${opts}</select>
      <button class="btn btn-primary" id="pvRun" type="button">Pre-validate</button></div>
      <p class="info muted no-print">Runs as you, now. On-demand results are shown here and printed with the evidence pack, but are not stored; the pre-validate job stores results.</p>`;
  }
  function agentsHtml(agents) {
    if (!agents.length) return '';
    return `<div class="agent-panel" role="status">${agents.map((a) => `<span class="agent-chip state-${a.state}" title="${esc(a.label)}: ${esc(a.state)}"><span class="agent-dot"></span>${esc(a.label)}${a.counts ? ` <span class="muted">${esc(Object.values(a.counts).reduce((x, y) => x + y, 0))}</span>` : ''}</span>`).join('')}</div>`;
  }
  async function runPrevalidation(key) {
    const guideline = document.getElementById('pvGuideline').value;
    const out = document.getElementById('pvLive');
    const btn = document.getElementById('pvRun');
    btn.disabled = true;
    const agents = [];
    let step = 'Assembling the submission and reading the guideline&hellip;';
    let result = null, error = null;
    const draw = () => {
      if (result) {
        out.innerHTML = result.status === 'succeeded'
          ? `<h3>On-demand result &middot; ${esc(guideline)}</h3>${summaryHtml(result.summary, result.counts, { guideline, domains: result.domains })}${findingsTable(guideline, result.findings)}`
          : `<div class="note error">The pre-validation did not complete: ${esc(result.error || 'unknown error')}</div>`;
      } else {
        out.innerHTML = `${agentsHtml(agents)}<p class="muted"><span class="spinner"></span>${step}</p>${error ? `<div class="note error">${esc(error)}</div>` : ''}`;
      }
    };
    const on = (type, ev) => {
      if (type === 'plan') { (ev.domains || []).forEach((d) => agents.push({ id: d.id, label: d.label, state: 'queued' })); step = 'Domain specialists are assessing the submission&hellip;'; }
      else if (type === 'domain_started') { const a = agents.find((x) => x.id === ev.domain); if (a) a.state = 'running'; }
      else if (type === 'domain_finished') { const a = agents.find((x) => x.id === ev.domain); if (a) { a.state = 'done'; a.counts = ev.counts; } }
      else if (type === 'summarizing') step = 'Consolidating the findings&hellip;';
      else if (type === 'result') result = ev;
      else if (type === 'error') error = ev.message;
      draw();
    };
    draw();
    try {
      const res = await fetch(`/api/prevalidate/stream?model_key=${encodeURIComponent(key)}&guideline=${encodeURIComponent(guideline)}`, { headers: { Accept: 'text/event-stream' } });
      if (!res.ok || !res.body) {
        let msg = `Request failed (${res.status})`;
        try { const j = await res.json(); if (j && j.message) msg = j.message; } catch (_) { /* not JSON */ }
        throw new Error(msg);
      }
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true }).replace(/\r\n/g, '\n');
        let i;
        while ((i = buf.indexOf('\n\n')) !== -1) {
          const frame = buf.slice(0, i); buf = buf.slice(i + 2);
          let type = 'message'; const data = [];
          frame.split('\n').forEach((l) => { if (l.startsWith('event:')) type = l.slice(6).trim(); else if (l.startsWith('data:')) data.push(l.slice(5).replace(/^ /, '')); });
          if (data.length) { try { on(type, JSON.parse(data.join('\n'))); } catch (_) { /* skip malformed frame */ } }
        }
      }
      if (!result && !error) { error = 'The stream ended before a result arrived.'; draw(); }
    } catch (e) { error = e.message; draw(); }
    finally { btn.disabled = false; }
  }

  // ---------- evidence-pack sections ----------
  function signatureSvg(sig) {
    const cols = (part) => (Array.isArray(sig && sig[part]) ? sig[part] : []);
    const ins = cols('inputs'), outs = cols('outputs');
    if (!ins.length && !outs.length) return '';
    const rowH = 30, boxW = 260, W = 960;
    const n = Math.max(ins.length, outs.length, 1);
    const H = n * rowH + 20, cy = H / 2, mx = (W - 180) / 2;
    const label = (c) => `${c.name || '(unnamed)'}${c.type ? ' : ' + c.type : ''}`;
    const ys = (arr) => arr.map((_, i) => (H - arr.length * rowH) / 2 + i * rowH + rowH / 2);
    const node = (x, y, text, w, cls) => `<g class="node ${cls || ''}"><rect x="${x}" y="${y - 12}" width="${w}" height="24"></rect><text x="${x + 10}" y="${y + 4}">${esc(text.length > 38 ? text.slice(0, 37) + '…' : text)}</text><title>${esc(text)}</title></g>`;
    let paths = '', nodes = node(mx, cy, 'model', 180, 'model');
    ys(ins).forEach((y, i) => { nodes += node(10, y, label(ins[i]), boxW); paths += `<path d="M${10 + boxW},${y} C${mx - 40},${y} ${mx - 60},${cy} ${mx},${cy}"></path>`; });
    ys(outs).forEach((y, i) => { const x = W - boxW - 10; nodes += node(x, y, label(outs[i]), boxW); paths += `<path d="M${mx + 180},${cy} C${x - 60},${cy} ${x - 40},${y} ${x},${y}"></path>`; });
    return `<div class="table-wrap lineage"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Model signature">${paths}${nodes}</svg></div>`;
  }
  function kvTable(obj, keyLabel, valLabel, fmt) {
    const rows = Object.keys(obj || {}).sort().map((k) => ({ k, v: obj[k] }));
    return rows.length ? table([{ label: keyLabel, render: (r) => `<span class="mono">${esc(r.k)}</span>` }, { label: valLabel, render: (r) => (fmt ? fmt(r.v) : val(r.v)) }], rows) : '';
  }
  const tagPills = (o) => { const ks = Object.keys(o || {}).sort(); return ks.length ? `<div class="tags">${ks.map((k) => `<span class="tag"><span class="tk">${esc(k)}</span>${esc(o[k])}</span>`).join('')}</div>` : ''; };
  const num = (v) => (typeof v === 'number' ? esc(Number(v.toFixed(6))) : val(v));
  function notebookHtml(cells) {
    const out = [];
    (cells || []).forEach((c, i) => {
      if (c.type === 'markdown') out.push(`<div class="nb-label">markdown cell #${i + 1}</div><div class="nb-box md">${md(c.source)}</div>`);
      else {
        out.push(`<details class="nb-code"><summary class="nb-label">code cell #${i + 1}</summary><pre class="code">${esc(c.source)}</pre></details>`);
        if (c.output) out.push(`<div class="nb-label">output #${i + 1}</div><pre class="nb-box output">${esc(c.output)}</pre>`);
      }
    });
    return out.join('');
  }

  // A section: header and info line from guidance.md; empty-state help is the full guidance.
  function section(id, body, guidance, extraHead) {
    const g = guidance[id] || { header: id, text: '' };
    const paras = (g.text || '').split(/\n\s*\n/);
    const filled = body && String(body).trim();
    return `<section class="block" id="sec-${esc(id)}"><h2>${esc(g.header)}${extraHead || ''}</h2>
      ${filled ? `<p class="info">${md(paras[0]).replace(/^<p>|<\/p>\s*$/g, '')}</p>${body}` : `<div class="empty-help"><div class="muted">Nothing recorded yet.</div>${md(g.text)}</div>`}</section>`;
  }

  async function model(key) {
    loading('Assembling the evidence pack');
    let d;
    try { d = await api(`/api/registry/models/${encodeURIComponent(key)}`); } catch (e) {
      if (e.status === 404) { app.innerHTML = `<div class="note warn">Model <code>${esc(key)}</code> is not in the registry.</div>`; return; }
      throw e;
    }
    const gd = d.guidance || {};
    const i = d.inventory;
    const doc = d.documentation || {};
    const st = (d.signoff_status || [])[0] || {};
    const fact = (k, v) => `<div class="fact"><div class="k">${esc(k)}</div><div class="v">${v}</div></div>`;
    const details = parseJson(i.details);
    const art = doc.artifacts || {};
    let docNote = '';
    if (!d.documentation_available) docNote = '<div class="note warn">Model documentation is not harvested yet (the <code>model_documentation</code> table is missing). Re-run the setup job, then the refresh job.</div>';
    else if (!d.documentation) docNote = '<div class="note warn">No documentation has been harvested for this model yet. Run the refresh job.</div>';
    const errs = Object.keys(doc.errors || {});
    if (errs.length) docNote += `<div class="note warn no-print">Some documentation could not be read: ${errs.map(esc).join(', ')}.</div>`;

    const versions = table([
      { label: 'Version', render: (r) => `${esc(r.version)} ${(r.aliases || []).map((a) => pill(a, 'ok')).join(' ')}${String(r.version) === String(i.model_version) ? ' ' + pill('harvested', 'info') : ''}` },
      { label: 'Registered', render: (r) => when(r.created_at) },
      { label: 'By', key: 'created_by' },
      { label: 'Status', key: 'status' },
      { label: 'Description', render: (r) => (r.description ? md(r.description) : dash) },
    ], doc.versions || []);
    const flavors = Object.keys(art.flavors || {}).sort().map((f) => ({ f, kv: art.flavors[f] || {} }));
    const artifacts = (flavors.length || (art.files || []).length) ? `${flavors.length ? table([
        { label: 'Flavor', render: (r) => `<span class="mono">${esc(r.f)}</span>` },
        { label: 'Details', render: (r) => Object.keys(r.kv).map((k) => `<span class="muted">${esc(k)}</span> ${esc(r.kv[k])}`).join('<br>') || dash },
      ], flavors) : ''}${(art.files || []).length ? `<h3>Run artifacts</h3>${table([
        { label: 'Path', render: (r) => `<span class="mono">${esc(r.path)}${r.is_dir ? '/' : ''}</span>` },
        { label: 'Size', render: (r) => (r.size ? esc(r.size) + ' B' : dash) },
      ], art.files)}` : ''}` : '';
    const sig = art.signature || {};
    const signature = signatureSvg(sig) + (Array.isArray(sig.params) && sig.params.length ? `<h3>Inference parameters</h3>${table([{ label: 'Name', key: 'name' }, { label: 'Type', key: 'type' }, { label: 'Default', render: (r) => val(r.default) }], sig.params)}` : '');
    const data = table([
      { label: 'Dataset', render: (r) => `${esc(r.name || '')}<div class="muted mono">${esc(r.delta_table_name || r.source || '')}</div>` },
      { label: 'Context', key: 'context' },
      { label: 'Source type', key: 'source_type' },
      { label: 'Digest', render: (r) => (r.digest ? `<span class="mono">${esc(r.digest)}</span>` : dash) },
    ], doc.data_dependencies || []);
    let guides = { available: false, guidelines: [] };
    try { guides = await loadGuidelines(); } catch (_) { /* picker shows a note */ }

    app.innerHTML = `
      <div class="crumbs no-print"><a href="#/">Overview</a> / ${esc(i.use_case || key)}</div>
      <div class="print-only"><strong>Model risk evidence pack</strong> &middot; generated ${esc(new Date().toISOString().slice(0, 16).replace('T', ' '))} UTC</div>
      <div class="hero"><h1>${esc(i.use_case || key)}</h1><p class="mono">${esc(key)}</p></div>
      <p class="info">Reviewing version <strong>${val(i.model_version)}</strong>.
        Champion version: ${val(i.champion_version)}. Review and approval apply to the version shown here.</p>
      <nav class="toolbar no-print" aria-label="Model lifecycle stages">
        <a class="btn" href="#/walkthrough">Walkthrough</a>
        <button class="btn" type="button" data-section="development">Development</button>
        <button class="btn" type="button" data-section="evaluations">Evaluation</button>
        <button class="btn" type="button" data-section="signoff">Review and approval</button>
        <button class="btn" type="button" data-section="inventory">Serving</button>
        <button class="btn" type="button" data-section="monitoring">Monitoring</button>
      </nav>
      <div class="toolbar no-print"><button class="btn btn-primary" id="printBtn" type="button">Evidence pack (print / PDF)</button>
        <button class="btn" type="button" data-section="prevalidation">Pre-validate</button></div>
      ${docNote}
      ${section('summary', (doc.model_description ? `<div class="nb-box md">${md(doc.model_description)}</div>` : '') + (doc.model_description ? tagPills(doc.model_tags) : ''), gd)}
      ${section('history', (doc.versions || []).length ? versions : '', gd)}
      ${section('submission', doc.version_description ? `<div class="nb-box md">${md(doc.version_description)}</div>${tagPills(doc.version_tags)}` : '', gd)}
      ${section('development', doc.run_description ? `<div class="nb-box md">${md(doc.run_description)}</div>${tagPills(doc.run_tags)}` : '', gd)}
      ${section('notebook', (doc.notebook || []).length ? `${doc.notebook_path ? `<p class="muted mono">${esc(doc.notebook_path)}</p>` : ''}${notebookHtml(doc.notebook)}` : '', gd)}
      ${section('artifacts', artifacts, gd)}
      ${section('parameters', kvTable(doc.params, 'Parameter', 'Value'), gd)}
      ${section('metrics', kvTable(doc.metrics, 'Metric', 'Value', num), gd)}
      ${section('evaluations', `<p class="info">Performance evaluations assess a specific model version or service revision. Passing tests support review; they do not grant approval. Showing up to 200 recent assessments across revisions.</p>${table([
          { label: 'Recorded', render: (r) => when(r.recorded_at) },
          { label: 'Class / revision', render: (r) => `${esc(r.model_class)}<div class="mono">${esc(r.model_version)}</div>` },
          { label: 'Outcome', render: (r) => pill(r.outcome, r.outcome === 'pass' ? 'ok' : 'warn') },
          { label: 'MLflow run', render: (r) => `<span class="mono">${esc(r.run_uri)}</span>` },
          { label: 'Dataset', render: (r) => `${esc(r.dataset_uri)}<div class="muted mono">${esc(r.dataset_digest || '')}</div>` },
          { label: 'Results', render: (r) => `${kvTable(parseJson(r.metrics), 'Metric', 'Value', num)}<details><summary>Thresholds and artifacts</summary><pre>${esc(JSON.stringify(parseJson(r.thresholds), null, 2))}</pre>${list(parseJson(r.artifacts))}</details>` },
          { label: 'Method / actor', render: (r) => `${esc(r.evaluator)}<div class="muted">${esc(r.recorded_by)}</div>${esc(r.notes || '')}` },
        ], (d.evaluations || {}).runs || [], { empty: (d.evaluations || {}).available === false ? 'Evaluation registry unavailable. Run registry setup and synchronize Lakebase.' : 'No documented performance evaluation runs yet.' })}`, gd)}
      ${section('signature', signature, gd)}
      ${section('data', (doc.data_dependencies || []).length ? data : '', gd)}
      ${section('lineage', d.lineage.length ? lineageSvg(key, d.lineage) : '', gd)}
      ${section('inventory', `<div class="facts">
          ${fact('Registered model', val(i.registered_model_name))}${fact('Registration', pill(i.registration_status, i.registration_status === 'registered' ? 'ok' : 'warn'))}
          ${fact('Version', val(i.model_version))}${fact('Champion version', val(i.champion_version))}
          ${fact('Model class', val(details.model_class || 'mlflow_ml'))}${fact('Serving target', val(details.serving_target || i.endpoint_name))}
          ${fact('Model type', val(i.model_type))}${fact('Risk tier', val(details.risk_tier))}
          ${fact('Materiality', val(details.materiality))}${fact('Complexity', val(details.complexity))}
          ${fact('Review status', val(details.review_status))}${fact('Owner', val(i.owner))}
          ${fact('Developer', val(details.developer))}${fact('Origin', val(details.origin))}
          ${fact('Deployed to production', val(details.deployed_at))}${fact('Lifecycle status', pill(details.status || 'active', details.status === 'decommissioned' ? 'warn' : 'ok'))}
          ${fact('Contingency (fallback)', val(details.fallback))}${fact('Deployment job', details.deployment_job_id ? `${esc(details.deployment_job_id)} ${details.deployment_state ? pill(details.deployment_state, details.deployment_state === 'failed' ? 'high' : 'ok') : ''}` : dash)}
          ${fact('Missing documentation (tier policy)', Array.isArray(details.missing_documentation) ? (details.missing_documentation.length ? list(details.missing_documentation) : pill('complete', 'ok')) : dash)}${fact('Breach alerts', (details.alerts || []).length ? details.alerts.map((a) => `${esc(a.name || a.id)} ${pill(String(a.state || '').toLowerCase(), a.state === 'TRIGGERED' ? 'high' : 'ok')}`).join('<br>') : dash)}
          ${details.status === 'decommissioned' ? fact('Retain until', val(details.retain_until)) + fact('Decommission reason', val(details.decommission_reason)) : ''}
          ${fact('Serving endpoint', val(i.endpoint_name))}${fact('Inference table', val(i.inference_table))}
          ${fact('Monitored tables', list(i.monitor_tables))}${fact('Experiment / run', val([i.experiment_id, i.run_id].filter(Boolean).join(' / ')))}
          ${fact('Harvested', when(i.harvested_at))}
        </div>${appendix1(i, details, doc, d)}
        <h3>Who uses this model <span class="muted">(last 90 days: endpoint callers, readers of its output tables, Delta Sharing recipients)</span></h3>
        ${details.status === 'decommissioned' && (d.consumers || []).length ? '<div class="note warn">This model is decommissioned and still has users. They are emailed by the decommission notice alert while the use continues (E-23 3.6).</div>' : ''}
        ${table([
          { label: 'Type', render: (r) => pill(String(r.consumer_type || '').replace('_', ' '), 'ok') },
          { label: 'Who', key: 'consumer' },
          { label: 'Via', key: 'via' },
          { label: 'Events', key: 'events' },
          { label: 'Last seen', render: (r) => when(r.last_seen) },
        ], d.consumers || [], { empty: 'No users recorded in the last 90 days.' })}`, gd)}
      ${section('findings', table([
          { label: 'Severity', render: (r) => pill(r.severity) },
          { label: 'Requirement', render: (r) => (r.requirement ? `<span class="req-id">${esc(r.requirement)}</span> <span class="muted">${esc(r.guideline || '')}</span>` : dash) },
          { label: 'Dimension', key: 'dimension' },
          { label: 'Rule', render: (r) => (r.rule_id ? `<span class="mono">${esc(r.rule_id)}</span>` : dash) },
          { label: 'Finding', render: (r) => `${esc(r.message)}<div class="muted">${esc(r.detail || '')}</div>` },
        ], d.findings, { empty: 'No open findings: every active rule is satisfied.' }), gd)}
      ${section('controls', '<div id="controlsBox"><p class="muted"><span class="spinner"></span>Loading controls&hellip;</p></div>', gd)}
      ${section('monitoring', d.monitoring.length ? table([
          { label: 'Source', key: 'source' },
          { label: 'Metric', render: (r) => `<span class="mono">${esc(r.metric_name)}</span>` },
          { label: 'Value', render: (r) => num(r.metric_value) },
          { label: 'Window', render: (r) => (r.window_start ? `${when(r.window_start)} &rarr; ${when(r.window_end)}` : dash) },
          { label: 'Harvested', render: (r) => when(r.harvested_at) },
        ], d.monitoring) : '', gd)}
      ${section('signoff', `<div class="facts">
          ${fact('State', pill(st.signoff_state || (d.signoff_available ? 'pending' : null)))}${fact('Approver decision', pill(st.decision))}
          ${fact('Reviewer recommendation', pill(st.reviewer_decision))}${fact('Decided', when(st.decided_at))}
          ${fact('Review trigger', st.review_trigger ? pill(String(st.review_trigger).replace('_', ' '), 'high') : dash)}${fact('Risk rating', st.rating_status ? `${val(details.risk_tier)} ${pill(st.rating_status, st.rating_status === 'confirmed' ? 'ok' : 'warn')}` : val(details.risk_tier))}
          ${fact('Next review', val(st.next_review_date))}${fact('Conditions', list(st.conditions))}
          ${fact('Overdue conditions', st.open_conditions_overdue ? pill(String(st.open_conditions_overdue), 'high') : dash)}${fact('Evidence hash', d.evidence_pack ? `<span class="mono" title="${esc(d.evidence_pack.evidence_hash)}">${esc(String(d.evidence_pack.evidence_hash).slice(0, 12))}…</span>${st.signoff_state === 'stale' ? ' ' + pill('changed since approval', 'high') : ''}` : dash)}
        </div>${(d.conditions || []).length ? `<h3>Conditions</h3>${table([
          { label: 'Condition', key: 'description' },
          { label: 'Owner', key: 'owner' },
          { label: 'Due', render: (r) => `${val(r.due_date)}${r.overdue ? ' ' + pill('overdue', 'high') : ''}` },
          { label: 'Met', render: (r) => (r.met_at ? `${when(r.met_at)}<div class="muted">${esc(r.met_by || '')}: ${esc(r.met_note || '')}</div>` : (recordsDecisions(d) ? `<button class="btn no-print" data-met="${esc(r.condition_id)}">Mark met</button>` : dash)) },
        ], d.conditions)}` : ''}<h3>Decision history</h3>${table([
          { label: 'Decided', render: (r) => when(r.decided_at) },
          { label: 'Version', key: 'model_version' },
          { label: 'Role', key: 'role' },
          { label: 'Decision', render: (r) => pill(r.decision) },
          { label: 'By', key: 'decided_by' },
          { label: 'Rationale', key: 'rationale' },
          { label: 'Conditions', render: (r) => list(r.conditions) },
          { label: 'Residual risk', render: (r) => val(r.residual_risk) },
          { label: 'Evidence', render: (r) => (r.evidence_pack_uri ? `<span class="mono">${esc(r.evidence_pack_uri)}</span>` : dash) },
        ], d.signoffs, { empty: d.signoff_available ? 'No decisions recorded for this model.' : 'Sign-off table not set up yet.' })}
        ${d.signoff_available && details.status !== 'decommissioned' ? (recordsDecisions(d) ? submissionBox(i, d.submission) + decisionForm(i, details, d.tier_policy, d.evidence_pack) : externalWriterNote(d)) : ''}`, gd)}
      ${section('prevalidation', `${pickerHtml(guides)}<div id="pvLive"></div>${storedPrevalidation(d.prevalidation || {})}`, gd)}`;
    document.getElementById('printBtn').addEventListener('click', () => window.print());
    app.querySelectorAll('button[data-section]').forEach((button) => {
      button.addEventListener('click', () => {
        document.getElementById(`sec-${button.dataset.section}`).scrollIntoView({ behavior: 'smooth' });
      });
    });
    bindSubmission(key);
    bindDecisionForm(key);
    bindConditionMet();
    loadControls(key);
    const run = document.getElementById('pvRun');
    if (run) run.addEventListener('click', () => runPrevalidation(key));
  }

  // ---------- guidelines (catalog) ----------
  async function guidelinesView() {
    loading('Loading the guideline catalog');
    guidelinesCache = null;
    const g = await loadGuidelines();
    const rows = g.guidelines || [];
    const groups = {};
    rows.forEach((x) => { (groups[x.jurisdiction || 'Other'] = groups[x.jurisdiction || 'Other'] || []).push(x); });
    const safeLink = (u) => (/^https?:\/\//i.test(u || '') ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">source &#8599;</a>` : val(u));
    app.innerHTML = `
      <div class="hero"><h1>Guideline <span class="accent">catalog</span></h1>
        <p>The framework documents behind your controls and advisory documentation assessments. Keep each source edition so reviewers can trace a control to the requirement it addresses.</p>
        <a class="btn" href="/static/framework-controls-manual.pdf" target="_blank" rel="noopener">Framework controls manual (PDF)</a></div>
      <section class="block"><h2>From document to control</h2>
        <p>Import a PDF or Excel workbook, check its cited passages, and draft evidence checks. A person reviews each draft against the source and expected results. A separate reviewed pack release activates the rules that can raise findings.</p>
        <p class="info">A requirement states an obligation. A control describes how your institution meets it. A rule checks a defined piece of evidence. Requirements that need judgment remain human controls, even when an agent helps draft them.</p></section>
      ${g.available ? '' : '<div class="note warn">The guideline catalog is not loaded yet. Run the <strong>load guidelines</strong> job.</div>'}
      ${Object.keys(groups).sort().map((j) => `<section class="block"><h2>${esc(j)}</h2>${table([
        { label: 'Guideline', render: (r) => `<strong>${esc(r.title || r.guideline)}</strong><div class="muted mono">${esc(r.guideline)}</div>` },
        { label: 'Regulator', key: 'regulator' },
        { label: 'Published', key: 'published' },
        { label: 'Effective', key: 'effective' },
        { label: 'Status', render: (r) => pill(r.status, r.status === 'current' ? 'ok' : (r.status === 'superseded' ? 'muted' : 'warn')) },
        { label: 'Supersedes', render: (r) => (r.supersedes ? `<span class="mono">${esc(r.supersedes)}</span>` : dash) },
        { label: 'Loaded', render: (r) => (r.loaded || r.n_sections ? `${pill('loaded', 'ok')} <span class="muted">${esc(r.n_sections || 0)} sections</span>` : pill('not loaded', 'muted')) },
        { label: 'Source', render: (r) => safeLink(r.source) },
      ], groups[j])}</section>`).join('')}`;
  }

  // ---------- coverage ----------
  async function coverage() {
    loading('Loading rule packs');
    const [cat, cand] = await Promise.all([api('/api/rules/catalog'), api('/api/rules/candidates')]);
    let html = `<div class="hero"><h1>Rule <span class="accent">coverage</span></h1>
      <p>Each framework's deterministic evidence checks, grouped by requirement, with affected-model counts. Findings come from active rules in a published pack. Accepting a candidate does not activate it.</p>
      <a class="btn" href="/static/framework-controls-manual.pdf" target="_blank" rel="noopener">Framework controls manual (PDF)</a></div>`;
    if (!cat.available) {
      html += '<div class="note warn">The <code>rule_catalog</code> table is missing. Run the setup and refresh jobs.</div>';
    }
    for (const g of cat.guidelines || []) {
      html += `<div class="guideline"><h3>${esc(g.guideline)} <span class="muted">${esc(g.pack || '')} ${esc(g.pack_version || '')}</span></h3>`;
      const rows = [];
      for (const q of g.requirements) for (const r of q.rules) rows.push(Object.assign({ _req: q }, r));
      html += table([
        { label: 'Requirement', render: (r) => `<span class="req-id">${esc(r._req.requirement || '–')}</span> <span class="req-title">${esc(r._req.title || '')}</span>` },
        { label: 'Rule', render: (r) => `${esc(r.title || '')}<div class="mono muted">${esc(r.rule_id)}</div>` },
        { label: 'Dimension', key: 'dimension' },
        { label: 'Status', render: (r) => pill(r.status) },
        { label: 'Source', key: 'source' },
        { label: 'Models failing', render: (r) => (r.status === 'proposed' ? dash : `${esc(r.models_failing)} ${r.worst_severity ? pill(r.worst_severity) : ''}`) },
      ], rows, { rowClass: (r) => (r.status === 'proposed' ? 'muted' : '') });
      html += '</div>';
    }
    html += `<section class="block"><h2>Rule candidates</h2><p class="info">Draft checks that cite framework passages, pass through validation and run against the current evidence. Reviewers accept or reject them using the review tool described in the manual. Accepted drafts still need a reviewed Git pack release and explicit active status before they raise findings.</p>`;
    html += cand.available ? table([
      { label: 'Proposed', render: (r) => when(r.proposed_at) },
      { label: 'Guideline / section', render: (r) => `${esc(r.guideline)}<div class="muted">${esc(r.section || '')}${r.element_ids && r.element_ids.length ? ' · element_id ' + esc(r.element_ids.join(', ')) : ''}</div>` },
      { label: 'Rule', render: (r) => `<span class="mono">${esc(r.rule_id)}</span>` },
      { label: 'Status', render: (r) => pill(r.status) },
      { label: 'Validation', render: (r) => (r.validation_errors && r.validation_errors.length ? `<span class="pill high">${esc(r.validation_errors.length)} error(s)</span><div class="muted">${r.validation_errors.map(esc).join('<br>')}</div>` : pill('valid', 'ok')) },
      { label: 'Dry-run hits', key: 'dry_run_hits' },
      { label: 'Reviewed', render: (r) => (r.reviewed_by ? `${esc(r.reviewed_by)}<div class="muted">${when(r.reviewed_at)}</div>` : dash) },
    ], cand.candidates, { empty: 'No candidates proposed yet.' }) : '<div class="note">The <code>rule_candidates</code> table is not set up yet.</div>';
    html += '</section>';
    app.innerHTML = html;
  }

  // ---------- E-23 Appendix 1 record ----------
  function appendix1(i, details, doc, d) {
    const mine = (d.signoffs || []).filter((r) => r.model_version === i.model_version);
    const latest = (role) => mine.find((r) => r.role === role) || null;
    const rev = latest('reviewer');
    const app_ = latest('approver');
    const edges = d.lineage || [];
    const has = (v) => !(v === null || v === undefined || v === '' || (Array.isArray(v) && !v.length));
    const rows = [
      ['All identified models', 'Model ID', i.model_key],
      ['All identified models', 'Name and description', has(i.use_case) && has(doc.model_description) ? `${i.use_case}` : null],
      ['All identified models', 'Model risk rating', details.risk_tier],
      ['All identified models', 'Model owner', i.owner],
      ['All identified models', 'Model developer', details.developer],
      ['All identified models', 'Model origin', details.origin],
      ['Inventoried models', 'Model version', i.model_version],
      ['Inventoried models', 'Date deployed into production', i.endpoint_name ? details.deployed_at : 'not served'],
      ['Inventoried models', 'Model reviewer', rev && rev.decided_by],
      ['Inventoried models', 'Model approver', app_ && app_.decided_by],
      ['Inventoried models', 'Model dependencies', edges.length ? `${edges.length} recorded` : null],
      ['Inventoried models', 'Data sources', edges.some((e) => e.edge_type === 'data') ? ((n) => `${n} table${n === 1 ? '' : 's'}`)(edges.filter((e) => e.edge_type === 'data').length) : null],
      ['Inventoried models', 'Approved uses', app_ && (app_.approved_uses || []).join('; ')],
      ['Inventoried models', 'Limitations', app_ && (app_.limitations || []).join('; ')],
      ['Inventoried models', 'Most recent review', rev && rev.decided_at],
      ['Inventoried models', 'Monitoring status', (d.monitoring || []).length ? `${d.monitoring.length} metrics` : null],
      ['Inventoried models', 'Next review date', app_ && app_.next_review_date],
    ];
    const missing = rows.filter((r) => !has(r[2])).length;
    return `<h3>E-23 Appendix 1 record <span class="muted">(${rows.length - missing} of ${rows.length} on record)</span></h3>${table([
      { label: 'Applies to', render: (r) => `<span class="muted">${esc(r[0])}</span>` },
      { label: 'Field', render: (r) => esc(r[1]) },
      { label: 'On record', render: (r) => (has(r[2]) ? esc(r[2]) : pill('missing', 'warn')) },
    ], rows)}`;
  }

  // ---------- frameworks ----------
  const STATUS_CLS = { evidenced: 'ok', pending: 'warn', gap: 'high', unmapped: 'muted' };
  const STATUS_ORDER = ['evidenced', 'pending', 'gap', 'unmapped'];
  function statusBar(counts) {
    const total = STATUS_ORDER.reduce((a, k) => a + (counts[k] || 0), 0);
    if (!total) return dash;
    const pct = (k) => Math.round(100 * (counts[k] || 0) / total);
    return `<div class="statusbar" title="${STATUS_ORDER.map((k) => `${k} ${counts[k] || 0}`).join(', ')}">${STATUS_ORDER.filter((k) => counts[k]).map((k) => `<span class="seg ${STATUS_CLS[k]}" style="width:${pct(k)}%"></span>`).join('')}</div>
      <div class="muted">${STATUS_ORDER.filter((k) => counts[k]).map((k) => `${esc(counts[k])} ${esc(k)}`).join(' · ')}</div>`;
  }
  async function modelPicker(selected) {
    const inv = await api('/api/registry/overview');
    const keys = (inv.models || []).map((r) => r.model_key);
    return `<label class="picker">Model <select id="fwModel"><option value="">All models</option>${keys.map((k) => `<option value="${esc(k)}"${k === selected ? ' selected' : ''}>${esc(k)}</option>`).join('')}</select></label>`;
  }
  async function frameworksView(modelKey) {
    loading('Loading frameworks');
    const q = modelKey ? `?model=${encodeURIComponent(modelKey)}` : '';
    const [d, picker] = await Promise.all([api(`/api/frameworks${q}`), modelPicker(modelKey)]);
    const rows = d.frameworks || [];
    app.innerHTML = `
      <div class="hero"><h1>Framework <span class="accent">readiness</span></h1>
        <p>Every loaded framework (a regulation or an internal policy) maps its requirements to the same universal controls, so the evidence below is collected once and read by all of them. A requirement is <strong>evidenced</strong> when every control it maps to is evidenced (by passing rules or an attestation), <strong>pending</strong> when a documentary control awaits attestation, and in <strong>gap</strong> when a rule fails or an attestation says not met. Draft maps were drafted by the parse agent and are not yet reviewed.</p></div>
      ${d.available ? '' : '<div class="note warn">No frameworks are loaded. Run the setup and refresh jobs.</div>'}
      <div class="toolbar">${picker}</div>
      ${table([
        { label: 'Framework', render: (r) => `<strong>${esc(r.title || r.framework_id)}</strong><div class="muted mono">${esc(r.framework_id)}</div>` },
        { label: 'Issuer', render: (r) => `${val(r.issuer)}<div class="muted">${esc(r.jurisdiction || '')}</div>` },
        { label: 'Map', render: (r) => (r.review === 'approved' ? `${pill('approved', 'ok')}<div class="muted">${esc(r.reviewed_by || '')} ${esc(r.reviewed_at || '')}</div>` : pill('draft', 'warn')) },
        { label: 'Requirements', key: 'requirements' },
        { label: modelKey ? 'Status for this model' : 'Status across models', render: (r) => statusBar(r.status || {}) },
      ], rows, { onRow: true, empty: 'No frameworks loaded.' })}`;
    bindRows(app, rows, (r) => { location.hash = `#/frameworks/${encodeURIComponent(r.framework_id)}${q}`; });
    document.getElementById('fwModel').addEventListener('change', (e) => {
      location.hash = `#/frameworks${e.target.value ? `?model=${encodeURIComponent(e.target.value)}` : ''}`;
    });
  }
  async function frameworkView(fid, modelKey) {
    loading('Loading the framework');
    const q = modelKey ? `?model=${encodeURIComponent(modelKey)}` : '';
    const [f, picker] = await Promise.all([api(`/api/frameworks/${encodeURIComponent(fid)}${q}`), modelPicker(modelKey)]);
    const chips = (r) => (r.controls || []).map((c) => {
      const cls = (r.failing_controls || []).includes(c) ? 'high' : ((r.pending_controls || []).includes(c) ? 'warn' : (modelKey ? 'ok' : 'muted'));
      return `<span class="pill ${cls} mono">${esc(c)}</span>`;
    }).join(' ') || '<span class="muted">no control maps: the registry holds no evidence for this requirement</span>';
    app.innerHTML = `
      <p><a href="#/frameworks${q}">&larr; All frameworks</a></p>
      <div class="hero"><h1>${esc(f.title || f.framework_id)}</h1>
        <p class="mono muted">${esc(f.framework_id)} · ${esc(f.issuer || '')} ${esc(f.jurisdiction || '')}</p>
        ${f.review === 'approved' ? `<p>Map approved by ${esc(f.reviewed_by)} on ${esc(f.reviewed_at)}.</p>` : '<div class="note warn">Draft map: drafted by the parse agent and not yet reviewed. Review the quotes and control mappings, then set <code>review: approved</code> with <code>reviewed_by</code> and <code>reviewed_at</code> in the map.</div>'}</div>
      <div class="toolbar">${picker}${modelKey ? ` <a href="${modelHref(modelKey)}#sec-controls">Attest this model's controls &rarr;</a>` : ''}</div>
      ${table([
        { label: 'Requirement', render: (r) => `<span class="req-id">${esc(r.requirement_id)}</span> <strong>${esc(r.title)}</strong><div class="muted">p. ${val(r.page)}</div>` },
        { label: 'Quote', render: (r) => `<blockquote class="quote">${esc(r.quote)}</blockquote>${r.rationale ? `<div class="muted">${esc(r.rationale)}</div>` : ''}` },
        { label: 'Controls', render: chips },
        ...(modelKey ? [{ label: 'Status', render: (r) => `${pill(r.status, STATUS_CLS[r.status])}${(r.failing_rules || []).length ? `<div class="muted mono">${list(r.failing_rules)}</div>` : ''}` }] : []),
      ], f.requirements || [])}`;
    document.getElementById('fwModel').addEventListener('change', (e) => {
      location.hash = `#/frameworks/${encodeURIComponent(fid)}${e.target.value ? `?model=${encodeURIComponent(e.target.value)}` : ''}`;
    });
  }
  async function loadControls(key) {
    const box = document.getElementById('controlsBox');
    if (!box) return;
    let d;
    try { d = await api(`/api/frameworks/controls/${encodeURIComponent(key)}`); } catch (e) {
      box.innerHTML = `<div class="note error">${esc(e.message)}</div>`; return;
    }
    if (!d.available) { box.innerHTML = '<div class="note warn">The framework views are not set up yet. Run the setup job.</div>'; return; }
    const rows = d.controls || [];
    box.innerHTML = table([
      { label: 'Control', render: (r) => `<strong>${esc(r.title)}</strong><div class="muted mono">${esc(r.control_id)}</div>` },
      { label: 'State', render: (r) => pill(r.state, STATUS_CLS[r.state]) },
      { label: 'Evidence', render: (r) => {
        const parts = [];
        if (r.automated) parts.push(`${(r.failing_rules || []).length ? `failing: <span class="mono">${list(r.failing_rules)}</span>` : 'rules pass'} <span class="muted">(${esc((r.rules || []).length)} rule${(r.rules || []).length === 1 ? '' : 's'})</span>`);
        if (r.attestation) parts.push(`${pill(r.attestation, r.attestation === 'not_met' ? 'high' : 'ok')}${r.attested_for_all ? ' <span class="muted">(all models)</span>' : ''} by ${esc(r.attested_by)} ${when(r.attested_at)}${r.evidence_uri ? `<div class="mono muted">${esc(r.evidence_uri)}</div>` : ''}${r.attestation_note ? `<div class="muted">${esc(r.attestation_note)}</div>` : ''}${r.valid_until ? `<div class="muted">valid until ${esc(r.valid_until)}</div>` : ''}`);
        return parts.join('<br>') || '<span class="muted">documentary: not yet attested</span>';
      } },
      { label: '', render: (r) => `<button class="btn no-print" data-attest="${esc(r.control_id)}">Attest</button>` },
    ], rows) + `<form id="attestForm" class="decision-form no-print" hidden>
        <input type="hidden" name="control_id">
        <div class="wide"><strong id="attestTitle"></strong></div>
        <label>Status<select name="status"><option value="met">Met</option><option value="not_met">Not met</option><option value="not_applicable">Not applicable</option></select></label>
        <label>Valid until <span class="muted">(blank = no expiry)</span><input name="valid_until" type="date"></label>
        <label class="wide">Evidence link <span class="muted">(/Volumes/ path or https:// URL; required for met)</span><input name="evidence_uri" maxlength="1000"></label>
        <label class="wide">What you reviewed, and your conclusion<textarea name="note" rows="3" maxlength="4000" required></textarea></label>
        <label><input type="checkbox" name="this_version_only"> This version only</label>
        <label><input type="checkbox" name="all_models"> All models <span class="muted">(an institution-wide control, such as the MRM policy or defined roles)</span></label>
        <div class="wide"><button type="submit" class="btn">Record attestation</button> <span id="attestMsg" role="status"></span></div>
      </form>`;
    const form = document.getElementById('attestForm');
    box.querySelectorAll('[data-attest]').forEach((b) => b.addEventListener('click', () => {
      const c = rows.find((r) => r.control_id === b.dataset.attest);
      form.hidden = false;
      form.control_id.value = c.control_id;
      document.getElementById('attestTitle').textContent = `Attest ${c.control_id}: ${c.title}`;
      form.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }));
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const f = new FormData(form);
      const msg = document.getElementById('attestMsg');
      const btn = form.querySelector('button[type=submit]');
      btn.disabled = true; msg.className = 'muted'; msg.textContent = 'Recording…';
      try {
        const r = await api('/api/frameworks/attestations', { method: 'POST', body: JSON.stringify({
          model_key: f.get('all_models') === 'on' ? '*' : key, control_id: f.get('control_id'), status: f.get('status'),
          note: f.get('note'), evidence_uri: f.get('evidence_uri'), valid_until: f.get('valid_until'),
          this_version_only: f.get('this_version_only') === 'on' }) });
        msg.className = 'ok'; msg.textContent = `Recorded (${r.status} by ${r.attested_by}).`;
        setTimeout(() => loadControls(key), 700);
      } catch (err) {
        msg.className = 'error'; msg.textContent = err.message; btn.disabled = false;
      }
    });
  }

  // ---------- which system records sign-off (MRM_DECISION_WRITER) ----------
  const WRITER_NAMES = { team9: 'the FINS review app', import: "the institution's system of record" };
  function recordsDecisions(d) { return !d.decision_writer || d.decision_writer === 'accelerator'; }
  function externalWriterNote(d) {
    return `<div class="note no-print">Review requests, decisions and conditions for this deployment are recorded in ${esc(WRITER_NAMES[d.decision_writer] || d.decision_writer)}. This page shows them as they are published.</div>`;
  }

  // ---------- requesting review (contract process step 1, Submit) ----------
  function submissionBox(i, sub) {
    const ver = i.model_version ? `version ${esc(i.model_version)}` : 'this model';
    const state = sub
      ? `Review of ${ver} requested by <strong>${esc(sub.submitted_by)}</strong> ${when(sub.submitted_at)}. Decisions on this version record them as the submitter; they cannot decide on it.`
      : `No review request for ${ver} yet. The model owner or developer requests review before anyone can record a decision.`;
    return `<div class="note no-print" id="submissionBox">${state}
      <form id="submissionForm" class="decision-form">
        <input type="hidden" name="model_version" value="${esc(i.model_version || '')}">
        <label class="wide">Note for the reviewer <span class="muted">(optional)</span><input name="note" maxlength="4000"></label>
        <div class="wide"><button type="submit" class="btn">Request review</button> <span id="submissionMsg" role="status"></span></div>
      </form></div>`;
  }
  function bindSubmission(key) {
    const form = document.getElementById('submissionForm');
    if (!form) return;
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const msg = document.getElementById('submissionMsg');
      const btn = form.querySelector('button[type=submit]');
      const f = new FormData(form);
      btn.disabled = true;
      msg.className = 'muted'; msg.textContent = 'Recording…';
      try {
        const r = await api('/api/signoff/submissions', { method: 'POST', body: JSON.stringify({
          model_key: key, model_version: String(f.get('model_version') || '').trim() || null,
          note: String(f.get('note') || '').trim() || null }) });
        msg.className = 'ok'; msg.textContent = `Review requested by ${r.submitted_by}.`;
        setTimeout(() => route(), 900);
      } catch (err) {
        msg.className = 'error'; msg.textContent = err.message; btn.disabled = false;
      }
    });
  }

  // ---------- recording a decision ----------
  function decisionForm(i, details, policy, pack) {
    const tier = (details && details.risk_tier) || '';
    const days = policy && policy.review_interval_days;
    const due = days ? new Date(Date.now() + days * 864e5).toISOString().slice(0, 10) : '';
    const rules = policy ? `<div class="note">Tier policy for <strong>${esc(policy.tier)}</strong> (E-23 2.3): review at least every ${esc(days)} days${policy.approver_group ? `; approver must be in <code>${esc(policy.approver_group)}</code>` : ''}${policy.reviewer_group ? `; reviewer must be in <code>${esc(policy.reviewer_group)}</code>` : ''}.</div>` : '';
    return `<details class="decision no-print" id="decisionBox"><summary><strong>Record a decision</strong>
        <span class="muted">for ${i.model_version ? `version ${esc(i.model_version)}` : 'this model (no versions: metadata only)'}, as you. Independence is enforced: the model owner and developer cannot review or approve, and the reviewer of a version cannot approve it.</span></summary>
      ${rules}<form id="decisionForm" class="decision-form">
        <input type="hidden" name="model_version" value="${esc(i.model_version || '')}">
        <input type="hidden" name="evidence_hash" value="${esc((pack && pack.evidence_hash) || '')}">
        <label>Role<select name="role"><option value="reviewer">Model reviewer</option><option value="approver">Model approver</option><option value="security">Security attestation</option></select></label>
        <label>Decision<select name="decision"><option value="approve">Approve</option><option value="condition">Approve with conditions</option><option value="reject">Reject</option></select></label>
        <label class="wide">Rationale<textarea name="rationale" rows="3" maxlength="4000" required></textarea></label>
        <label class="wide">Conditions or mitigants <span class="muted">(one per line; for conditional approval, give conditions or a justification)</span><textarea name="conditions" rows="2"></textarea></label>
        <label>Condition owner <span class="muted">(accountable; required with an approver's conditions)</span><input name="condition_owner" maxlength="256"></label>
        <label>Conditions due<input name="condition_due_date" type="date"></label>
        <label class="wide">Approved uses <span class="muted">(one per line; required for an approval)</span><textarea name="approved_uses" rows="2"></textarea></label>
        <label class="wide">Limitations <span class="muted">(one per line)</span><textarea name="limitations" rows="2"></textarea></label>
        <label>Affirmed risk rating<input name="risk_rating" maxlength="64" value="${esc(tier)}"></label>
        <label>Residual risk <span class="muted">(required for an approval)</span><select name="residual_risk"><option value="">—</option><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option></select></label>
        <label class="wide">Justification <span class="muted">(for using the model with known limitations; or give conditions above)</span><textarea name="justification" rows="2" maxlength="4000"></textarea></label>
        <label>Next review date<input name="next_review_date" type="date" value="${esc(due)}"${due ? ` max="${esc(due)}"` : ''}></label>
        <label class="wide">Evidence pack <span class="muted">(/Volumes/ path or https:// link to the printed pack)</span><input name="evidence_pack_uri" maxlength="1000"></label>
        <div class="wide"><button type="submit" class="btn">Record decision</button> <span id="decisionMsg" role="status"></span></div>
      </form></details>`;
  }
  function bindDecisionForm(key) {
    const form = document.getElementById('decisionForm');
    if (!form) return;
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const msg = document.getElementById('decisionMsg');
      const btn = form.querySelector('button[type=submit]');
      const f = new FormData(form);
      const lines = (n) => String(f.get(n) || '').split('\n').map((x) => x.trim()).filter(Boolean);
      const opt = (n) => (String(f.get(n) || '').trim() || null);
      const payload = {
        model_key: key, model_version: opt('model_version'), role: f.get('role'),
        decision: f.get('decision'), rationale: opt('rationale'), conditions: lines('conditions'),
        approved_uses: lines('approved_uses'), limitations: lines('limitations'),
        risk_rating: opt('risk_rating'), next_review_date: opt('next_review_date'),
        residual_risk: opt('residual_risk'), justification: opt('justification'),
        evidence_pack_uri: opt('evidence_pack_uri'),
        condition_owner: opt('condition_owner'), condition_due_date: opt('condition_due_date'),
        evidence_hash: opt('evidence_hash'),
      };
      btn.disabled = true;
      msg.className = 'muted'; msg.textContent = 'Recording…';
      try {
        const r = await api('/api/signoff/decisions', { method: 'POST', body: JSON.stringify(payload) });
        msg.className = 'ok'; msg.textContent = `Recorded (${r.role} ${r.decision} by ${r.decided_by}).`;
        setTimeout(() => route(), 900);
      } catch (err) {
        msg.className = 'error'; msg.textContent = err.message;
        btn.disabled = false;
      }
    });
  }

  function bindConditionMet() {
    app.querySelectorAll('[data-met]').forEach((b) => b.addEventListener('click', async () => {
      const note = window.prompt('Evidence that the condition is met (recorded with your name):');
      if (!note || !note.trim()) return;
      b.disabled = true;
      try {
        await api('/api/signoff/conditions/met', { method: 'POST', body: JSON.stringify({ condition_id: b.dataset.met, met_note: note.trim() }) });
        route();
      } catch (err) {
        alert(err.message);
        b.disabled = false;
      }
    }));
  }

  // ---------- risk appetite (E-23 1.2, 2.2) ----------
  const OPS = { lte: '≤', lt: '<', gte: '≥', gt: '>', eq: '=' };
  function fmtVal(r, v) {
    if (v === null || v === undefined) return dash;
    return r.measure === 'share' ? `${(Number(v) * 100).toFixed(1)}%` : esc(Number(v).toFixed(Number(v) % 1 ? 2 : 0));
  }
  function spark(trend) {
    const pts = (trend || []).filter((t) => t.actual !== null && t.actual !== undefined);
    if (pts.length < 2) return '';
    const vals = pts.map((t) => Number(t.actual));
    const max = Math.max(...vals, 1e-9), w = 90, h = 22;
    const xy = vals.map((v, i) => `${(i / (vals.length - 1)) * w},${h - (v / max) * (h - 2) - 1}`).join(' ');
    return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true"><polyline fill="none" stroke="var(--blue)" stroke-width="1.5" points="${xy}"/></svg>`;
  }
  async function appetiteView() {
    loading('Measuring the risk appetite');
    const d = await api('/api/appetite');
    const a = (d.limits || [])[0] || {};
    app.innerHTML = `
      <div class="hero"><h1>Risk <span class="accent">appetite</span></h1>
        <p>The published model risk appetite, measured against the approved inventory on every refresh (E-23 1.2). A limit set to <strong>block</strong> refuses approvals in its scope while it is exceeded, until a remediation plan is recorded; <strong>alert</strong> emails the recipients you configure.</p></div>
      ${d.available ? '' : '<div class="note warn">No appetite measured yet. Run the refresh job (risk_appetite task).</div>'}
      ${a.appetite ? `<div class="note">Statement: <strong>${esc(a.appetite)}</strong> version ${esc(a.appetite_version)} · measured ${when(a.evaluated_at)}. ${String(a.appetite).startsWith('sample') ? 'This is the <em>synthetic sample</em> shipped with the accelerator; replace it with your board-approved statement.' : ''}</div>` : ''}
      <div class="kpis">${['Limits', 'Exceeded', 'Blocking approvals'].map((l, i) => {
        const v = [(d.limits || []).length, d.breached, d.blocking][i];
        return `<div class="kpi${i && v > 0 ? ' alert' : ''}"><div class="label">${esc(l)}</div><div class="value">${esc(v ?? 0)}</div></div>`;
      }).join('')}</div>
      ${table([
        { label: 'Ref', key: 'statement_ref' },
        { label: 'Limit', render: (r) => `${esc(r.title)}<div class="muted">${esc(r.numerator)} of ${esc(r.denominator)} models in scope</div>` },
        { label: 'Actual', render: (r) => fmtVal(r, r.actual) },
        { label: 'Appetite', render: (r) => `${esc(OPS[r.operator] || r.operator)} ${fmtVal(r, r.threshold)}` },
        { label: 'Status', render: (r) => pill(r.status === 'breach' ? 'exceeded' : r.status, r.status === 'breach' ? 'high' : (r.status === 'within' ? 'ok' : 'warn')) },
        { label: 'Mode', render: (r) => pill(r.mode, r.mode === 'block' ? (r.blocking ? 'high' : 'warn') : 'ok') + (r.blocking ? '<div class="muted">blocking approvals</div>' : '') },
        { label: 'Trend', render: (r) => spark(r.trend) || dash },
        { label: 'Exceeded since', render: (r) => when(r.breached_since) },
        { label: 'Remediation', render: (r) => {
          const plan = r.remediated_at ? `${esc(r.remediation_plan)}<div class="muted">${esc(r.remediated_by || '')} · due ${esc(r.remediation_due || '')}</div>` : '';
          const button = r.status === 'breach' && (r.blocking || !r.remediated_at) ? `<button class="btn remediate" data-limit="${esc(r.limit_id)}">Record remediation</button>` : '';
          return plan + button || dash;
        } },
      ], d.limits, { empty: 'No limits measured yet.' })}
      <section class="block"><h2>Board reports</h2><p class="info">The board pack is drafted by the <code>mrm-board-pack</code> Genie One skill from these figures; the committee approves the final version here (E-23 1.1, 1.2).</p>
        <button class="btn" id="boardBtn">Record approved board pack</button>
        ${table([
          { label: 'Period', key: 'period' },
          { label: 'Approved by', render: (r) => `${esc(r.decided_by)}<div class="muted">${when(r.decided_at)}</div>` },
          { label: 'Summary', key: 'summary' },
          { label: 'Pack', render: (r) => (r.uri ? `<span class="mono">${esc(r.uri)}</span>` : dash) },
        ], d.board_reports || [], { empty: 'No board pack approved yet.' })}</section>`;
    document.getElementById('boardBtn').addEventListener('click', async () => {
      const period = window.prompt('Period (for example 2026-Q4):');
      if (!period) return;
      const uri = window.prompt('Link to the approved pack (https:// or /Volumes/ path):');
      if (!uri) return;
      const summary = window.prompt('One-paragraph summary of the approved pack:');
      if (!summary) return;
      try {
        await api('/api/appetite/board-reports', { method: 'POST', body: JSON.stringify({ period, uri, summary }) });
        route();
      } catch (err) { window.alert(err.message); }
    });
    app.querySelectorAll('button.remediate').forEach((b) => b.addEventListener('click', async () => {
      const plan = window.prompt('Remediation plan for this exceeded limit (what, who):');
      if (!plan || !plan.trim()) return;
      const due = window.prompt('Due date (YYYY-MM-DD):', new Date(Date.now() + 90 * 864e5).toISOString().slice(0, 10));
      if (!due) return;
      b.disabled = true;
      try {
        await api('/api/appetite/remediations', { method: 'POST', body: JSON.stringify({ limit_id: b.dataset.limit, plan, due_date: due }) });
        route();
      } catch (err) { b.disabled = false; window.alert(err.message); }
    }));
  }

  // ---------- sign-off ----------
  async function signoff(state) {
    loading('Loading the sign-off queue');
    const d = await api('/api/signoff/queue' + (state ? `?state=${encodeURIComponent(state)}` : ''));
    const states = ['review_due', 'stale', 'pending', 'rejected', 'conditional', 'approved', 'decommissioned'];
    const chips = [`<button class="chip${state ? '' : ' on'}" data-state="">All</button>`]
      .concat(states.map((s) => `<button class="chip${state === s ? ' on' : ''}" data-state="${s}">${esc(s.replace('_', ' '))} (${esc(d.counts[s] || 0)})</button>`)).join('');
    app.innerHTML = `
      <div class="hero"><h1>Sign-<span class="accent">off</span></h1>
        <p>Where each model version stands with its model reviewer and model approver.</p></div>
      <div class="note">Open a model to record a reviewer or approver decision. Decisions are append-only and recorded with you as the decider. The app checks independence and approval authority as you, then writes the row with its own service principal, the only identity that can change <code>signoff_decisions</code>.</div>
      ${d.available ? '' : '<div class="note warn">The <code>signoff_status</code> view is missing. Re-run the setup job.</div>'}
      <div class="toolbar">${chips}</div>
      ${table([
        { label: 'Model', render: (r) => `<a href="${modelHref(r.model_key)}">${esc(r.use_case || r.model_key)}</a><div class="muted mono">${esc(r.model_key)}</div>` },
        { label: 'Version', key: 'model_version' },
        { label: 'Risk tier', render: (r) => val(r.risk_tier) },
        { label: 'Owner', key: 'owner' },
        { label: 'State', render: (r) => pill(r.signoff_state) },
        { label: 'Reviewer', render: (r) => (r.reviewer_decision ? `${pill(r.reviewer_decision)}<div class="muted">${when(r.reviewer_decided_at)}</div>` : dash) },
        { label: 'Approver', render: (r) => (r.decision ? `${pill(r.decision)}<div class="muted">${esc(r.decided_by || '')} · ${when(r.decided_at)}</div>` : dash) },
        { label: 'Next review', key: 'next_review_date' },
        { label: 'Trigger', render: (r) => (r.review_trigger ? pill(String(r.review_trigger).replace('_', ' '), 'high') : dash) },
        { label: 'Rating', render: (r) => pill(r.rating_status, r.rating_status === 'confirmed' ? 'ok' : 'warn') },
        { label: 'Conditions', render: (r) => `${list(r.conditions)}${r.open_conditions_overdue ? ' ' + pill(`${r.open_conditions_overdue} overdue`, 'high') : ''}` },
      ], d.items, { onRow: true, empty: 'No models in this state.' })}`;
    bindRows(app, d.items, (r) => { location.hash = modelHref(r.model_key); });
    app.querySelectorAll('.chip').forEach((b) => b.addEventListener('click', () => {
      location.hash = b.dataset.state ? `#/signoff?state=${b.dataset.state}` : '#/signoff';
    }));
  }

  // ---------- ask ----------
  const conversation = { id: null, turns: [] };
  function renderAnswer(t) {
    if (t.pending) return `<div class="answer"><div class="q">${esc(t.question)}</div><span class="spinner"></span>Genie is thinking&hellip;</div>`;
    if (t.error) return `<div class="answer"><div class="q">${esc(t.question)}</div><div class="note error">${esc(t.error)}</div></div>`;
    const a = t.answer;
    let html = `<div class="answer"><div class="q">${esc(t.question)}</div>`;
    html += (a.text || []).map((x) => `<p>${esc(x)}</p>`).join('');
    if (a.description) html += `<p class="muted">${esc(a.description)}</p>`;
    if (a.columns && a.columns.length) {
      html += table(a.columns.map((c, i) => ({ label: c, render: (r) => val(r[i]) })), a.rows, { empty: 'No rows.' });
      if (a.truncated) html += '<p class="muted">Showing the first 200 rows.</p>';
    }
    if (a.sql) html += `<details><summary class="muted">SQL</summary><pre>${esc(a.sql)}</pre></details>`;
    if (a.suggested_questions && a.suggested_questions.length) {
      html += `<div class="suggest">${a.suggested_questions.map((q) => `<button class="chip" data-q="${esc(q)}">${esc(q)}</button>`).join('')}</div>`;
    }
    return html + '</div>';
  }
  function askView() {
    const starters = ['Which models have high severity gaps?', 'Which served models have no monitoring?', 'Which models are waiting for sign-off?'];
    app.innerHTML = `
      <div class="hero"><h1>Ask <span class="accent">MRM</span></h1>
        <p>Questions in plain language over the registry tables. Genie runs as you, so it only sees what you can see.</p></div>
      <form class="ask-box" id="askForm"><input id="askInput" maxlength="2000" placeholder="Ask about models, gaps, monitoring or sign-off" autocomplete="off">
        <button class="btn btn-primary" type="submit">Ask</button>
        <button class="btn" type="button" id="newConv">New conversation</button></form>
      <div class="suggest" id="starters">${starters.map((q) => `<button class="chip" data-q="${esc(q)}">${esc(q)}</button>`).join('')}</div>
      <div id="turns" style="margin-top:16px"></div>`;
    const turns = document.getElementById('turns');
    const draw = () => {
      turns.innerHTML = conversation.turns.slice().reverse().map(renderAnswer).join('');
      turns.querySelectorAll('[data-q]').forEach((b) => b.addEventListener('click', () => send(b.dataset.q)));
    };
    async function send(q) {
      q = (q || '').trim();
      if (!q) return;
      const turn = { question: q, pending: true };
      conversation.turns.push(turn);
      draw();
      try {
        const res = await api('/api/ask', { method: 'POST', body: JSON.stringify({ question: q, conversation_id: conversation.id }) });
        turn.pending = false;
        if (!res.available) { turn.error = res.message; } else { turn.answer = res; conversation.id = res.conversation_id; }
      } catch (e) { turn.pending = false; turn.error = e.message; }
      draw();
    }
    document.getElementById('askForm').addEventListener('submit', (e) => {
      e.preventDefault();
      const input = document.getElementById('askInput');
      send(input.value); input.value = '';
    });
    document.getElementById('newConv').addEventListener('click', () => { conversation.id = null; conversation.turns = []; draw(); });
    document.querySelectorAll('#starters [data-q]').forEach((b) => b.addEventListener('click', () => send(b.dataset.q)));
    draw();
  }

  // ---------- router ----------
  function setActive(route) {
    document.querySelectorAll('.nav a').forEach((a) => a.classList.toggle('active', a.dataset.route === route));
  }
  async function route() {
    const hash = location.hash.replace(/^#/, '') || '/';
    const [path, query] = hash.split('?');
    const params = new URLSearchParams(query || '');
    try {
      if (path === '/walkthrough') { setActive('walkthrough'); walkthrough(); }
      else if (path.startsWith('/model/')) { setActive('overview'); await model(decodeURIComponent(path.slice(7))); }
      else if (path === '/frameworks') { setActive('frameworks'); await frameworksView(params.get('model') || ''); }
      else if (path.startsWith('/frameworks/')) { setActive('frameworks'); await frameworkView(decodeURIComponent(path.slice(12)), params.get('model') || ''); }
      else if (path === '/coverage') { setActive('coverage'); await coverage(); }
      else if (path === '/signoff') { setActive('signoff'); await signoff(params.get('state')); }
      else if (path === '/ask') { setActive('ask'); askView(); }
      else if (path === '/appetite') { setActive('appetite'); await appetiteView(); }
      else if (path === '/guidelines') { setActive('guidelines'); await guidelinesView(); }
      else { setActive('overview'); await overview(); }
    } catch (e) { failed(e); }
    window.scrollTo(0, 0);
  }

  // ---------- user menu ----------
  const btn = document.getElementById('avatarBtn');
  const menu = document.getElementById('userMenu');
  btn.addEventListener('click', (e) => {
    e.stopPropagation();
    const open = menu.hidden;
    menu.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
  });
  document.addEventListener('click', () => { menu.hidden = true; btn.setAttribute('aria-expanded', 'false'); });
  api('/api/health/whoami').then((w) => {
    const who = w.caller || 'local session';
    document.getElementById('menuEmail').textContent = `${who} · ${w.catalog}.${w.schema}`;
    const initials = who.split('@')[0].split(/[._-]/).filter(Boolean).slice(0, 2).map((s) => s[0]).join('');
    document.getElementById('avatar').textContent = initials || '?';
    btn.title = who;
  }).catch(() => {});

  window.addEventListener('hashchange', route);
  route();
})();
