'use strict';

/* ------------------------------------------------------------------ state */
const state = {
  known: null,       // {filename, columns, rows, id_col, seq_col, validation}
  candidate: null,
  results: null,     // {rows, summary, run_params, warnings}
  sort: { key: null, dir: 1 },
  decision: 'ALL',
  query: '',
};

// nameCol columns are hidden unless the run actually produced names, so an
// ID-only run shows exactly the table it always did.
const COLUMNS = [
  { key: 'candidate_id',       label: 'candidate_id' },
  { key: 'candidate_name',     label: 'candidate_name', nameCol: true },
  { key: 'sequence',           label: 'sequence', cls: 'seq' },
  { key: 'decision',           label: 'decision' },
  { key: 'closest_known',      label: 'closest_known' },
  { key: 'closest_known_name', label: 'closest_known_name', nameCol: true },
  { key: 'identity_pct',       label: 'identity_pct', num: true },
  { key: 'coverage_pct',       label: 'coverage_pct', num: true, crossOnly: true },
  { key: 'source',             label: 'source' },
];

const $  = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

function banner(message) {
  const el = $('#error-banner');
  el.textContent = message;
  el.classList.remove('hidden');
  clearTimeout(banner._t);
  banner._t = setTimeout(() => el.classList.add('hidden'), 9000);
}

function renderNotes(container, notes) {
  container.innerHTML = '';
  (notes || []).forEach(note => {
    const div = document.createElement('div');
    div.className = 'note ' + (note.level === 'error' ? 'error' : 'warn');
    div.textContent = note.text;
    container.appendChild(div);
  });
}

/* ----------------------------------------------------------------- upload */
$$('.upload-card').forEach(card => {
  const role = card.dataset.role;
  $('.file-input', card).addEventListener('change', async event => {
    const file = event.target.files[0];
    if (!file) return;
    const status = $('.file-status', card);
    status.className = 'file-status muted';
    status.textContent = `Reading ${file.name}…`;

    const form = new FormData();
    form.append('role', role);
    form.append('file', file);

    let data;
    try {
      data = await (await fetch('/api/upload', { method: 'POST', body: form })).json();
    } catch (err) {
      status.textContent = 'Upload failed.';
      return banner(`Upload failed: ${err.message}`);
    }
    if (!data.ok) {
      status.className = 'file-status';
      status.textContent = 'Could not read this file.';
      renderNotes($('.warnings', card), [{ level: 'error', text: data.error }]);
      state[role] = null;
      refreshRunButton();
      return;
    }

    state[role] = {
      filename: data.filename, columns: data.columns, rows: data.rows,
      id_col: data.id_col, seq_col: data.seq_col, name_col: data.name_col,
      validation: null,
    };

    status.className = 'file-status ok';
    status.textContent = `${data.filename} — ${data.row_count} rows, ${data.columns.length} columns`;

    const picker = $('.col-picker', card);
    picker.classList.remove('hidden');
    fillSelect($('.id-col', card), data.columns, data.id_col, data.id_col_undetected);
    fillSelect($('.seq-col', card), data.columns, data.seq_col, data.seq_col_undetected);
    fillSelect($('.name-col', card), data.columns, data.name_col, false, '— none —');

    const pending = [];
    if (data.seq_col_undetected) {
      pending.push({ level: 'error', text:
        'Sequence column could not be detected — no column name contains "seq". ' +
        'Select it manually below; nothing will be guessed.' });
    }
    if (data.id_col_undetected) {
      pending.push({ level: 'error', text:
        'ID column could not be detected. Select it manually below.' });
    }
    renderNotes($('.warnings', card), pending);

    if (!data.seq_col_undetected && !data.id_col_undetected) await revalidate(role);
    refreshRunButton();
  });

  ['.id-col', '.seq-col', '.name-col'].forEach(sel => {
    $(sel, card).addEventListener('change', async () => {
      const entry = state[role];
      if (!entry) return;
      entry.id_col = parseInt($('.id-col', card).value, 10);
      entry.seq_col = parseInt($('.seq-col', card).value, 10);
      const rawName = $('.name-col', card).value;
      entry.name_col = rawName === '' ? null : parseInt(rawName, 10);
      $(sel, card).classList.remove('undetected');
      // The name column is display-only, so it cannot change validation.
      if (sel !== '.name-col') await revalidate(role);
      refreshRunButton();
    });
  });
});

function fillSelect(select, columns, selected, undetected, blankLabel) {
  select.innerHTML = '';
  if (undetected || blankLabel) {
    const opt = document.createElement('option');
    opt.value = '';
    opt.textContent = blankLabel || '— select a column —';
    if (selected === null || selected === undefined) opt.selected = true;
    select.appendChild(opt);
  }
  columns.forEach((name, index) => {
    const opt = document.createElement('option');
    opt.value = String(index);
    opt.textContent = `${index + 1}. ${name}`;
    if (index === selected) opt.selected = true;
    select.appendChild(opt);
  });
  select.classList.toggle('undetected', Boolean(undetected));
}

async function revalidate(role) {
  const entry = state[role];
  const card = $(`#card-${role}`);
  if (!entry || entry.id_col === null || entry.seq_col === null ||
      Number.isNaN(entry.id_col) || Number.isNaN(entry.seq_col)) return;

  const response = await fetch('/api/validate', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ rows: entry.rows, id_col: entry.id_col,
                           seq_col: entry.seq_col, role }),
  });
  const data = await response.json();
  if (!data.ok) return banner(data.error);
  entry.validation = data;
  renderNotes($('.warnings', card), data.warnings);
  const status = $('.file-status', card);
  status.textContent = `${entry.filename} — ${data.usable} usable sequences ` +
                       `of ${entry.rows.length} rows`;
}

function ready(entry) {
  return Boolean(entry) && entry.id_col !== null && entry.seq_col !== null &&
         !Number.isNaN(entry.id_col) && !Number.isNaN(entry.seq_col) &&
         entry.validation && entry.validation.usable > 0;
}

function refreshRunButton() {
  const ok = ready(state.known) && ready(state.candidate);
  $('#run-btn').disabled = !ok;
  $('#run-note').textContent = ok
    ? `${state.known.validation.usable} known vs ${state.candidate.validation.usable} candidates`
    : 'Upload both files and choose an ID and sequence column for each.';
}

/* -------------------------------------------------------------------- run */
$('#run-btn').addEventListener('click', async () => {
  const blocking = [state.known, state.candidate]
    .filter(e => e && e.validation && e.validation.blocking).length;
  if (blocking && !window.confirm(
      'One or both files have duplicate or whitespace-containing IDs.\n\n' +
      'cd-hit-2d truncates FASTA headers at the first space and keys sequences ' +
      'by ID, so results may be joined back to the wrong rows.\n\nRun anyway?')) {
    return;
  }

  const button = $('#run-btn');
  button.disabled = true;
  $('#spinner').classList.remove('hidden');
  $('#run-note').textContent = 'Running cd-hit-2d…';

  const payload = {
    identity: parseFloat($('#identity').value),
    coverage: parseFloat($('#coverage').value),
    cross_check: $('#use-crosscheck').checked,
    known: pick(state.known),
    candidates: pick(state.candidate),
  };

  try {
    const response = await fetch('/api/run', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await response.json();
    if (!data.ok) {
      $('#results').classList.add('hidden');
      return banner(data.error);
    }
    state.results = data;
    state.sort = { key: null, dir: 1 };
    renderResults();
  } catch (err) {
    banner(`Run failed: ${err.message}`);
  } finally {
    $('#spinner').classList.add('hidden');
    button.disabled = false;
    refreshRunButton();
  }
});

function pick(entry) {
  return { filename: entry.filename, rows: entry.rows,
           id_col: entry.id_col, seq_col: entry.seq_col,
           name_col: entry.name_col === undefined ? null : entry.name_col };
}

/* ---------------------------------------------------------------- results */
function activeColumns() {
  const cross = state.results.run_params.cross_check;
  const rows = state.results.rows;
  return COLUMNS.filter(col => {
    if (col.crossOnly && !cross) return false;
    if (col.nameCol) return rows.some(row => row[col.key]);
    return true;
  });
}

function renderResults() {
  const { summary, run_params, warnings } = state.results;
  $('#results').classList.remove('hidden');
  renderNotes($('#result-warnings'), warnings);

  const total = summary.kept_count + summary.removed_count;
  $('#summary-cards').innerHTML = [
    card(summary.known_count, 'known peptides', ''),
    card(summary.candidate_count, 'candidates', ''),
    card(summary.removed_count, 'matched (removed)', 'remove'),
    card(summary.kept_count, 'kept (novel)', 'keep'),
  ].join('');

  if (total !== summary.candidate_count) {
    renderNotes($('#result-warnings'), [{ level: 'error', text:
      `Totals do not reconcile: kept + removed = ${total} but there are ` +
      `${summary.candidate_count} candidates.` }]);
  }

  renderHead();
  renderBody();
}

function card(value, label, cls) {
  return `<div class="card ${cls}"><div class="value">${value}</div>` +
         `<div class="label">${label}</div></div>`;
}

function renderHead() {
  const head = $('#results-head');
  head.innerHTML = '';
  activeColumns().forEach(col => {
    const th = document.createElement('th');
    const arrow = state.sort.key === col.key ? (state.sort.dir === 1 ? ' ▲' : ' ▼') : '';
    th.innerHTML = `${col.label}<span class="arrow">${arrow}</span>`;
    th.addEventListener('click', () => {
      if (state.sort.key === col.key) state.sort.dir *= -1;
      else state.sort = { key: col.key, dir: 1 };
      renderHead();
      renderBody();
    });
    head.appendChild(th);
  });
}

function visibleRows() {
  const query = state.query.trim().toLowerCase();
  let rows = state.results.rows.filter(row => {
    if (state.decision !== 'ALL' && row.decision !== state.decision) return false;
    if (!query) return true;
    return [row.candidate_id, row.candidate_name, row.sequence,
            row.closest_known, row.closest_known_name]
      .some(v => v && String(v).toLowerCase().includes(query));
  });

  const { key, dir } = state.sort;
  if (key) {
    const col = COLUMNS.find(c => c.key === key);
    rows = rows.slice().sort((a, b) => {
      const x = a[key], y = b[key];
      if (x === null || x === undefined) return 1;   // blanks always last
      if (y === null || y === undefined) return -1;
      const cmp = col.num ? x - y : String(x).localeCompare(String(y));
      return cmp * dir;
    });
  }
  return rows;
}

function renderBody() {
  const rows = visibleRows();
  const columns = activeColumns();
  const cutoff = (state.results.run_params.coverage_cutoff_pct / 100).toFixed(2);
  const body = $('#results-body');
  body.innerHTML = '';

  const fragment = document.createDocumentFragment();
  rows.forEach(row => {
    const tr = document.createElement('tr');
    if (row.unresolved) tr.className = 'unresolved';
    columns.forEach(col => {
      const td = document.createElement('td');
      const value = row[col.key];

      if (col.key === 'decision') {
        td.innerHTML = `<span class="pill ${value}">${value}</span>`;
      } else if (col.key === 'source') {
        td.innerHTML = `<span class="tag">${value}</span>`;
      } else if (col.key === 'coverage_pct' && value === null) {
        // Blank must never read as "not checked".
        const span = document.createElement('span');
        span.className = 'na';
        span.textContent = `n/a (–aS ${cutoff} enforced)`;
        span.title =
          `cd-hit-2d enforced -aS ${cutoff} when it made this call, but it does not ` +
          `report the achieved coverage in its .clstr output, so there is no number ` +
          `to show. This is not an unchecked row.`;
        td.appendChild(span);
      } else if (value === null || value === undefined) {
        const span = document.createElement('span');
        span.className = 'na';
        if (row.unresolved && col.key === 'identity_pct') {
          span.textContent = 'unresolved';
          span.title = 'Removed by CD-HIT but absent from the cluster map; no ' +
                       'percentage is substituted.';
        } else {
          span.textContent = '—';
          span.title = 'Not computed — the Biopython cross-check was not run.';
        }
        td.appendChild(span);
      } else {
        td.textContent = value;
        if (col.cls) td.className = col.cls;
        // NOT 'num' -- that class belongs to the form fields and is display:flex.
        if (col.num) td.classList.add('cell-num');
      }
      tr.appendChild(td);
    });
    fragment.appendChild(tr);
  });
  body.appendChild(fragment);
  $('#row-count').textContent =
    `Showing ${rows.length} of ${state.results.rows.length} candidates. ` +
    `Download exports these ${rows.length}.`;

  const button = $('#download-btn');
  const scope = state.decision === 'ALL' ? 'all candidates' : `${state.decision} rows`;
  button.disabled = rows.length === 0;
  button.title = rows.length
    ? `Exports the ${rows.length} row(s) currently shown (${scope}` +
      `${state.query.trim() ? `, search "${state.query.trim()}"` : ''}).`
    : 'No rows match the current filter.';
}

/* ------------------------------------------------------- table controls */
$$('#decision-filter button').forEach(button => {
  button.addEventListener('click', () => {
    $$('#decision-filter button').forEach(b => b.classList.remove('active'));
    button.classList.add('active');
    state.decision = button.dataset.value;
    renderBody();
  });
});

$('#search').addEventListener('input', event => {
  state.query = event.target.value;
  renderBody();
});

/* ------------------------------------------------------------- download */
/* Exports whatever the table is showing right now: the active KEEP/REMOVE tab
   and the search box both narrow the export, exactly as they narrow the view. */
$('#download-btn').addEventListener('click', async () => {
  if (!state.results) return;
  const rows = visibleRows();
  if (!rows.length) return banner('Nothing to download — no rows match the current filter.');

  const button = $('#download-btn');
  button.disabled = true;
  try {
    const response = await fetch('/api/download', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        rows,
        run_params: state.results.run_params,
        view: {
          decision: state.decision,
          query: state.query.trim(),
          total: state.results.rows.length,
        },
      }),
    });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      return banner(data.error || `Download failed (HTTP ${response.status}).`);
    }
    const blob = await response.blob();
    const disposition = response.headers.get('Content-Disposition') || '';
    const match = disposition.match(/filename="?([^";]+)"?/);
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = match ? match[1] : 'amp-filter.xlsx';
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  } catch (err) {
    banner(`Download failed: ${err.message}`);
  } finally {
    button.disabled = false;
  }
});
