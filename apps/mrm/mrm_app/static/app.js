/* MRM Registry single-page UI. Plain JS, hash routes, read-only API. */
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

  // ---------- overview ----------
  async function overview() {
    loading('Loading the registry');
    const d = await api('/api/registry/overview');
    const k = d.kpis;
    const kpi = (label, value, alert) => `<div class="kpi${alert ? ' alert' : ''}"><div class="label">${esc(label)}</div><div class="value">${value === null || value === undefined ? '&mdash;' : esc(value)}</div></div>`;
    const cols = [
      { label: 'Model', render: (r) => `<a href="${modelHref(r.model_key)}">${esc(r.use_case || r.model_key)}</a><div class="muted mono">${esc(r.model_key)}</div>` },
      { label: 'Type', key: 'model_type' },
      { label: 'Owner', key: 'owner' },
      { label: 'Version', render: (r) => val(r.champion_version ? `${r.model_version} (champion ${r.champion_version})` : r.model_version) },
      { label: 'Served', render: (r) => (r.endpoint_name ? pill('served', 'ok') : dash) },
      { label: 'Gaps', render: (r) => `${esc(r.gap_count ?? 0)} ${r.max_severity ? pill(r.max_severity) : ''}` },
      { label: 'Sign-off', render: (r) => pill(r.signoff_state) },
    ];
    app.innerHTML = `
      <div class="hero"><h1>Model risk, <span class="accent">evidenced</span>.</h1>
        <p>Every model in scope, the evidence harvested from Unity Catalog and MLflow, the rule-pack findings, and where each model stands in sign-off.</p></div>
      <div class="kpis">${kpi('Models', k.models)}${kpi('Served', k.served)}${kpi('High-severity gaps', k.high_gaps, k.high_gaps > 0)}${kpi('Pending sign-off', k.pending_signoff, k.pending_signoff > 0)}</div>
      ${d.signoff_available ? '' : '<div class="note warn">Sign-off status is not available yet (the <code>signoff_status</code> view is missing). Re-run the setup job.</div>'}
      <section class="block"><h2>Model inventory</h2><p class="info">Sorted by worst gap severity. Select a model to open its evidence pack.</p>
      ${table(cols, d.models, { onRow: true, empty: 'No models yet. Run the refresh job.' })}</section>`;
    bindRows(app, d.models, (r) => { location.hash = modelHref(r.model_key); });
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

  const VERDICT_CLASS = { ready: 'ok', strengthen: 'warn', missing: 'high', over_indexed: 'info', deferred: 'muted', not_applicable: 'muted' };
  const parseJson = (v) => { try { return typeof v === 'string' ? JSON.parse(v) : (v || {}); } catch (_) { return {}; } };

  function prevalidationSection(pv) {
    const head = `<section class="block"><h2>Agentic pre-validation</h2><p class="info">An agent reads the guideline section by section and judges this model's documentation and evidence requirement by requirement. Advisory only: it is not a validation, and it raises no findings. Every verdict is checked against the guideline passage it cites.</p>`;
    if (!pv.available) return `${head}<div class="note warn">Pre-validation tables are not set up yet. Re-run the setup job, then the pre-validate job.</div></section>`;
    const runs = pv.runs || [];
    if (!runs.length) return `${head}<div class="table-wrap"><div class="empty">Not pre-validated yet. Run the <strong>OSFI MRM - pre-validate</strong> job.</div></div></section>`;
    const latestOk = runs.find((r) => r.status === 'succeeded');
    let summary = '';
    if (latestOk) {
      const s = parseJson(latestOk.summary), c = parseJson(latestOk.verdict_counts);
      const counts = Object.keys(VERDICT_CLASS).filter((k) => c[k]).map((k) => `${pill(k.replace('_', ' '), VERDICT_CLASS[k])} ${esc(c[k])}`).join(' &nbsp; ');
      summary = `<div class="facts">
          <div class="fact"><div class="k">Guideline</div><div class="v mono">${esc(latestOk.guideline)}</div></div>
          <div class="fact"><div class="k">Assessed</div><div class="v">${when(latestOk.finished_at)} &middot; ${esc(latestOk.endpoint || '')}</div></div>
          <div class="fact"><div class="k">Verdicts</div><div class="v">${counts || dash}</div></div>
          <div class="fact"><div class="k">Domains</div><div class="v">${list(latestOk.domains)}</div></div>
        </div>
        ${s.pov ? `<div class="note">${esc(s.pov)}</div>` : ''}
        ${s.confidence ? `<p class="info muted">${esc(s.confidence)}</p>` : ''}`;
    } else {
      summary = `<div class="note warn">The latest run did not succeed: ${esc(runs[0].error || runs[0].status)}</div>`;
    }
    const rows = table([
      { label: 'Verdict', render: (r) => pill(String(r.verdict).replace('_', ' '), VERDICT_CLASS[r.verdict]) },
      { label: 'Requirement', render: (r) => `<span class="req-id">${esc(r.anchor || '')}</span> ${esc(r.requirement)}<div class="muted">${esc(r.section_title || '')}</div>` },
      { label: 'Domain', key: 'domain' },
      { label: 'Stage', key: 'stage' },
      { label: 'Evidence', render: (r) => `${esc(r.evidence)}${r.next_step ? `<div><strong>Next step:</strong> ${esc(r.next_step)}</div>` : ''}` },
      { label: 'Cited', render: (r) => (r.cited ? `<span class="mono">${esc((r.element_ids || []).join(', '))}</span>` : pill('uncited', 'warn')) },
    ], pv.findings, { empty: 'The latest run returned no requirements.' });
    return `${head}${summary}${rows}</section>`;
  }

  async function model(key) {
    loading('Assembling the evidence pack');
    let d;
    try { d = await api(`/api/registry/models/${encodeURIComponent(key)}`); } catch (e) {
      if (e.status === 404) { app.innerHTML = `<div class="note warn">Model <code>${esc(key)}</code> is not in the registry.</div>`; return; }
      throw e;
    }
    const i = d.inventory;
    const st = (d.signoff_status || [])[0] || {};
    const fact = (k, v) => `<div class="fact"><div class="k">${esc(k)}</div><div class="v">${v}</div></div>`;
    let details = {};
    try { details = typeof i.details === 'string' ? JSON.parse(i.details) : (i.details || {}); } catch (_) { details = {}; }

    app.innerHTML = `
      <div class="crumbs no-print"><a href="#/">Overview</a> / ${esc(i.use_case || key)}</div>
      <div class="print-only"><strong>Model risk evidence pack</strong> &middot; generated ${esc(new Date().toISOString().slice(0, 16).replace('T', ' '))} UTC</div>
      <div class="hero"><h1>${esc(i.use_case || key)}</h1><p class="mono">${esc(key)}</p></div>
      <div class="toolbar"><button class="btn btn-primary" id="printBtn" type="button">Evidence pack (print / PDF)</button></div>

      <section class="block"><h2>Inventory</h2><p class="info">Read from the Unity Catalog registry, the MLflow run and the model's serving endpoint. These fields back E-23 principle 2.1 (identify and track all models) and Appendix 1.</p>
        <div class="facts">
          ${fact('Registered model', val(i.registered_model_name))}${fact('Registration', pill(i.registration_status, i.registration_status === 'registered' ? 'ok' : 'warn'))}
          ${fact('Version', val(i.model_version))}${fact('Champion version', val(i.champion_version))}
          ${fact('Model type', val(i.model_type))}${fact('Risk tier', val(details.risk_tier))}
          ${fact('Owner', val(i.owner))}${fact('Serving endpoint', val(i.endpoint_name))}
          ${fact('Inference table', val(i.inference_table))}${fact('Monitored tables', list(i.monitor_tables))}
          ${fact('Experiment / run', val([i.experiment_id, i.run_id].filter(Boolean).join(' / ')))}${fact('Harvested', when(i.harvested_at))}
        </div></section>

      <section class="block"><h2>Sign-off</h2><p class="info">E-23 principle 3.4: the model reviewer reports findings and a recommendation; the model approver decides approve, approve with conditions, or reject.</p>
        <div class="facts">
          ${fact('State', pill(st.signoff_state || (d.signoff_available ? 'pending' : null)))}${fact('Approver decision', pill(st.decision))}
          ${fact('Reviewer recommendation', pill(st.reviewer_decision))}${fact('Decided', when(st.decided_at))}
          ${fact('Next review', val(st.next_review_date))}${fact('Conditions', list(st.conditions))}
        </div>
        <h3>Decision history</h3>
        ${table([
          { label: 'Decided', render: (r) => when(r.decided_at) },
          { label: 'Version', key: 'model_version' },
          { label: 'Role', key: 'role' },
          { label: 'Decision', render: (r) => pill(r.decision) },
          { label: 'By', key: 'decided_by' },
          { label: 'Rationale', key: 'rationale' },
          { label: 'Conditions', render: (r) => list(r.conditions) },
          { label: 'Evidence', render: (r) => (r.evidence_pack_uri ? `<span class="mono">${esc(r.evidence_pack_uri)}</span>` : dash) },
        ], d.signoffs, { empty: d.signoff_available ? 'No decisions recorded for this model.' : 'Sign-off table not set up yet.' })}
      </section>

      <section class="block"><h2>Findings</h2><p class="info">Deterministic rule-pack results for this model. Each finding names the rule and the requirement it evidences.</p>
        ${table([
          { label: 'Severity', render: (r) => pill(r.severity) },
          { label: 'Requirement', render: (r) => (r.requirement ? `<span class="req-id">${esc(r.requirement)}</span>` : dash) },
          { label: 'Dimension', key: 'dimension' },
          { label: 'Rule', render: (r) => (r.rule_id ? `<span class="mono">${esc(r.rule_id)}</span>` : dash) },
          { label: 'Finding', render: (r) => `${esc(r.message)}<div class="muted">${esc(r.detail || '')}</div>` },
        ], d.findings, { empty: 'No open findings.' })}
      </section>

      ${prevalidationSection(d.prevalidation || {})}

      <section class="block"><h2>Lineage</h2>${lineageSvg(key, d.lineage)}</section>

      <section class="block"><h2>Monitoring</h2><p class="info">Data-quality monitor liveness and GenAI evaluation scores (E-23 principle 3.6).</p>
        ${table([
          { label: 'Source', key: 'source' },
          { label: 'Metric', render: (r) => `<span class="mono">${esc(r.metric_name)}</span>` },
          { label: 'Value', render: (r) => val(typeof r.metric_value === 'number' ? Number(r.metric_value.toFixed(4)) : r.metric_value) },
          { label: 'Window', render: (r) => (r.window_start ? `${when(r.window_start)} &rarr; ${when(r.window_end)}` : dash) },
          { label: 'Harvested', render: (r) => when(r.harvested_at) },
        ], d.monitoring, { empty: 'No monitoring evidence.' })}
      </section>`;
    document.getElementById('printBtn').addEventListener('click', () => window.print());
  }

  // ---------- coverage ----------
  async function coverage() {
    loading('Loading rule packs');
    const [cat, cand] = await Promise.all([api('/api/rules/catalog'), api('/api/rules/candidates')]);
    let html = `<div class="hero"><h1>Rule <span class="accent">coverage</span></h1>
      <p>Each guideline's deterministic rules, grouped by requirement, with how many models fail each one today. Proposed rules are not evaluated until a person accepts them.</p></div>`;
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
    html += `<section class="block"><h2>Rule candidates</h2><p class="info">Rules an agent proposed from guideline text, validated against the evidence vocabulary and dry-run on the registry. A person accepts or rejects each one; accepted rules are promoted into a rule pack.</p>`;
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

  // ---------- sign-off ----------
  async function signoff(state) {
    loading('Loading the sign-off queue');
    const d = await api('/api/signoff/queue' + (state ? `?state=${encodeURIComponent(state)}` : ''));
    const states = ['review_due', 'pending', 'rejected', 'conditional', 'approved'];
    const chips = [`<button class="chip${state ? '' : ' on'}" data-state="">All</button>`]
      .concat(states.map((s) => `<button class="chip${state === s ? ' on' : ''}" data-state="${s}">${esc(s.replace('_', ' '))} (${esc(d.counts[s] || 0)})</button>`)).join('');
    app.innerHTML = `
      <div class="hero"><h1>Sign-<span class="accent">off</span></h1>
        <p>Where each model version stands with its model reviewer and model approver.</p></div>
      <div class="note">Decisions are recorded by the sign-off workflow (write path not in this app yet). This page is read-only.</div>
      ${d.available ? '' : '<div class="note warn">The <code>signoff_status</code> view is missing. Re-run the setup job.</div>'}
      <div class="toolbar">${chips}</div>
      ${table([
        { label: 'Model', render: (r) => `<a href="${modelHref(r.model_key)}">${esc(r.use_case || r.model_key)}</a><div class="muted mono">${esc(r.model_key)}</div>` },
        { label: 'Version', key: 'model_version' },
        { label: 'Owner', key: 'owner' },
        { label: 'State', render: (r) => pill(r.signoff_state) },
        { label: 'Reviewer', render: (r) => (r.reviewer_decision ? `${pill(r.reviewer_decision)}<div class="muted">${when(r.reviewer_decided_at)}</div>` : dash) },
        { label: 'Approver', render: (r) => (r.decision ? `${pill(r.decision)}<div class="muted">${esc(r.decided_by || '')} · ${when(r.decided_at)}</div>` : dash) },
        { label: 'Next review', key: 'next_review_date' },
        { label: 'Conditions', render: (r) => list(r.conditions) },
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
      if (path.startsWith('/model/')) { setActive('overview'); await model(decodeURIComponent(path.slice(7))); }
      else if (path === '/coverage') { setActive('coverage'); await coverage(); }
      else if (path === '/signoff') { setActive('signoff'); await signoff(params.get('state')); }
      else if (path === '/ask') { setActive('ask'); askView(); }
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
