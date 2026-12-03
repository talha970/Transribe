// Amazon Transcribe POC - front end (no build step).
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

const state = {
  mode: 'batch',
  cfg: null,
  file: null,
  fileUrl: null,
  result: null,        // {original, redacted?, language...} (batch) or {original:{segments}} (stream)
  view: 'original',
  running: false,
  ws: null,
  mic: null,
  timer: null,
  candidates: [],
  piiTypes: new Set(),
};

const SPK_COLORS = [['#dbeafe', '#1e40af'], ['#dcfce7', '#166534'], ['#fce7f3', '#9d174d'], ['#ede9fe', '#5b21b6'],
  ['#ffedd5', '#9a3412'], ['#cffafe', '#155e75'], ['#f1f5f9', '#334155']];

// ---------- helpers ----------
const fmtTs = (s) => {
  if (s == null) return '';
  const m = Math.floor(s / 60), sec = s - m * 60;
  return `${String(m).padStart(2, '0')}:${sec.toFixed(1).padStart(4, '0')}`;
};
const fmtS = (s) => (s == null ? '–' : s < 60 ? `${(+s).toFixed(s < 10 ? 2 : 1)} s` : `${Math.floor(s / 60)} m ${Math.round(s % 60)} s`);
const esc = (t) => String(t ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const langName = (code) => (state.cfg?.languages.find((l) => l.code === code)?.name || code || '');
const speakerStyle = (spk) => {
  const n = parseInt(String(spk).replace(/\D/g, ''), 10) || 0;
  const [bg, fg] = SPK_COLORS[n % SPK_COLORS.length];
  return `background:${bg};color:${fg}`;
};
const speakerName = (spk) => (spk ? `Speaker ${(parseInt(String(spk).replace(/\D/g, ''), 10) || 0) + 1}` : '');

function showError(msg) {
  const el = $('#error');
  el.textContent = msg || '';
  el.classList.toggle('hidden', !msg);
}

// ---------- settings ----------
function options() {
  const piiTypes = $('#piiAll').checked ? [] : [...state.piiTypes];
  return {
    language_mode: document.querySelector('input[name=langMode]:checked').value,
    language: $('#language').value,
    language_options: state.candidates,
    speaker_labels: $('#speakers').checked,
    max_speakers: $('#maxSpeakers').value === 'auto' ? 'auto' : +$('#maxSpeakers').value,
    pii: $('#pii').value,
    pii_types: piiTypes,
  };
}

function refreshSettingsUi() {
  const stream = state.mode === 'stream';
  const langMode = document.querySelector('input[name=langMode]:checked').value;
  const source = document.querySelector('input[name=source]:checked').value;
  $('#streamSource').classList.toggle('hidden', !stream);
  $('#paceRow').classList.toggle('hidden', !(stream && source === 'file'));
  $('#dropZone').classList.toggle('hidden', stream && source === 'mic');
  $('#manualLang').classList.toggle('hidden', langMode !== 'manual');
  $('#candidates').classList.toggle('hidden', langMode === 'manual');
  $('#candHint').textContent = stream ? '(pick at least 2 – required for streaming)' : '(optional – narrows the guess)';
  $('#maxSpkRow').classList.toggle('hidden', stream || !$('#speakers').checked);
  $('#piiTypesWrap').classList.toggle('hidden', $('#pii').value === 'off');
  $('#piiTypes').classList.toggle('hidden', $('#piiAll').checked);
  const idOpt = $('#pii option[value=identify]');
  idOpt.disabled = !stream;
  if (!stream && $('#pii').value === 'identify') $('#pii').value = 'redact';
  $('#pii option[value=redact]').textContent = stream ? 'Redact' : 'Redact (keeps original too, to compare)';
  $('#modeHint').textContent = stream
    ? 'Streaming: audio is sent live (from a file at the chosen speed, or your mic) and text comes back as it is spoken. Measures latency.'
    : 'Batch: the whole file is uploaded and processed as a job. Measures how long the full transcript takes.';
  $('#runBtn').textContent = stream ? (source === 'mic' ? 'Start recording' : 'Start streaming') : 'Transcribe';
  $('#transcript').classList.toggle('no-ts', !$('#showTs').checked);
  $('#transcript').classList.toggle('no-low', !$('#showLowConf').checked);
}

function renderCandidates() {
  $('#candChips').innerHTML = state.candidates.map((c) =>
    `<span class="chip">${esc(langName(c))} <button data-rm="${c}" title="Remove">×</button></span>`).join('')
    || '<span class="muted">Any language</span>';
  const pool = state.cfg.languages.filter((l) => !state.candidates.includes(l.code) && (state.mode === 'batch' || l.streaming));
  $('#candAdd').innerHTML = '<option value="">+ Add a language…</option>' +
    pool.map((l) => `<option value="${l.code}">${esc(l.name)} (${l.code})</option>`).join('');
}

function renderLanguageSelect() {
  const product = state.cfg.product_languages;
  const cur = $('#language').value || product[0];
  const langs = state.cfg.languages.filter((l) => state.mode === 'batch' || l.streaming);
  const opt = (l) => `<option value="${l.code}">${esc(l.name)} (${l.code})</option>`;
  $('#language').innerHTML =
    `<optgroup label="Product languages">${product.map((c) => langs.find((l) => l.code === c)).filter(Boolean).map(opt).join('')}</optgroup>` +
    `<optgroup label="Other languages">${langs.filter((l) => !product.includes(l.code)).map(opt).join('')}</optgroup>`;
  $('#language').value = langs.some((l) => l.code === cur) ? cur : product[0];
}

// AWS allows only one variant per language (e.g. fr-FR or fr-CA) in one auto-detect request.
function dialectConflict(codes) {
  const seen = {};
  for (const c of codes) {
    const base = c.split('-')[0];
    if (seen[base]) return `AWS auto-detect accepts only one variant of a language per run: remove ${langName(seen[base])} or ${langName(c)}.`;
    seen[base] = c;
  }
  return null;
}
function defaultCandidates() {
  return state.cfg.product_languages.filter((c, i, all) => all.findIndex((x) => x.split('-')[0] === c.split('-')[0]) === i);
}

function setMode(mode) {
  if (state.running) return;
  state.mode = mode;
  $$('.tab').forEach((t) => t.classList.toggle('active', t.dataset.mode === mode));
  renderLanguageSelect();
  renderCandidates();
  refreshSettingsUi();
}

// ---------- file ----------
function setFile(file) {
  state.file = file;
  if (state.fileUrl) URL.revokeObjectURL(state.fileUrl);
  state.fileUrl = file ? URL.createObjectURL(file) : null;
  $('#dropZone').classList.toggle('has-file', !!file);
  $('#dropText').innerHTML = file
    ? `<b>${esc(file.name)}</b><br><small>${(file.size / 1048576).toFixed(1)} MB – click to change</small>`
    : '<b>Choose an audio file</b> or drop it here<br><small>MP3, MP4/M4A, WAV, FLAC, OGG, WebM, AMR</small>';
  const p = $('#player');
  if (file) { p.src = state.fileUrl; p.classList.remove('hidden'); } else p.classList.add('hidden');
}

// ---------- status / metrics ----------
function setStages(stages) {
  $('#stages').innerHTML = stages.map((s) => `<li class="${s.cls || ''}">${esc(s.label)}${s.t != null ? ` · ${fmtS(s.t)}` : ''}</li>`).join('');
}

function setMetrics(items) {
  $('#metrics').innerHTML = items.filter(Boolean).map((m) =>
    `<div class="metric ${m.key ? 'key' : ''}" title="${esc(m.help || '')}"><div class="v">${m.v}</div><div class="k">${esc(m.k)}</div></div>`).join('');
}

function startClock(t0) {
  stopClock();
  const tick = () => { $('#clock').textContent = fmtS((performance.now() - t0) / 1000); };
  tick();
  state.timer = setInterval(tick, 100);
}
function stopClock() { if (state.timer) clearInterval(state.timer); state.timer = null; }

function setRunning(on) {
  state.running = on;
  $('#runBtn').disabled = on;
  $('#stopBtn').classList.toggle('hidden', !(on && state.mode === 'stream'));
  $$('.tab').forEach((t) => (t.disabled = on));
}

// ---------- transcript rendering ----------
function wordsHtml(words) {
  const thr = +$('#confThreshold').value || 0;
  let out = '';
  words.forEach((w, i) => {
    const cls = ['w'];
    if (w.pii) cls.push('pii');
    if (w.confidence != null && w.confidence < thr && !w.punct) cls.push('low');
    const title = [w.pii ? `PII: ${w.pii}` : '', w.confidence != null ? `confidence ${(+w.confidence).toFixed(2)}` : '',
      w.start != null ? `@ ${fmtTs(w.start)}` : ''].filter(Boolean).join(' · ');
    const sp = i === 0 || w.punct ? '' : ' ';
    out += `${sp}<span class="${cls.join(' ')}" title="${esc(title)}">${esc(w.content)}</span>`;
  });
  return out;
}

function segmentHtml(seg, extra = '') {
  const lang = seg.language && state.result?.multiLang ? `<span class="lang-tag">${esc(seg.language)}</span>` : '';
  const lat = seg.latency_s != null && state.mode === 'stream' && !seg.partial ? `<span class="lat">+${seg.latency_s.toFixed(2)} s</span>` : '';
  return `<span class="ts" data-t="${seg.start ?? ''}">${fmtTs(seg.start)}</span>` +
    `<span class="spk" style="${seg.speaker ? speakerStyle(seg.speaker) : ''}">${esc(speakerName(seg.speaker))}</span>` +
    `<div class="text">${wordsHtml(seg.words || [])}${lang}${lat}${extra}</div>`;
}

// Product-style cleanup of AWS speaker labels: a "speaker" with very little talk time is
// almost always one real person split in two, so its lines go to the neighbouring speaker.
const MERGE_MAX_SECONDS = 15;   // merge only speakers with less than this much talk time…
const MERGE_MAX_SHARE = 0.10;   // …and less than this share of all speech
function talkTime(segments) {
  const talk = {};
  segments.forEach((s) => {
    if (!s.speaker || s.partial) return;
    talk[s.speaker] = (talk[s.speaker] || 0) + Math.max(0, (s.end ?? 0) - (s.start ?? 0));
  });
  return talk;
}
function cleanSpeakers(tr) {
  const talk = talkTime(tr.segments);
  const total = Object.values(talk).reduce((a, b) => a + b, 0);
  const minor = new Set(Object.keys(talk).filter((k) => talk[k] < MERGE_MAX_SECONDS && talk[k] / (total || 1) < MERGE_MAX_SHARE));
  if (!minor.size || minor.size === Object.keys(talk).length) return { ...tr, merged: [] };
  const segs = tr.segments.map((x) => ({ ...x }));
  segs.forEach((x, i) => {
    if (!minor.has(x.speaker)) return;
    let j = i - 1; while (j >= 0 && (minor.has(segs[j].speaker) || !segs[j].speaker)) j--;
    let k = i + 1; while (k < segs.length && (minor.has(segs[k].speaker) || !segs[k].speaker)) k++;
    const prev = j >= 0 ? segs[j].speaker : null, next = k < segs.length ? segs[k].speaker : null;
    x.speaker = prev || next || x.speaker;
  });
  // join consecutive lines from the same speaker
  const out = [];
  segs.forEach((x) => {
    const last = out[out.length - 1];
    if (last && last.speaker === x.speaker && x.speaker && !x.partial && !last.partial && last.language === x.language) {
      last.words = [...last.words, ...x.words];
      last.end = x.end ?? last.end;
    } else out.push({ ...x, words: [...x.words] });
  });
  return { ...tr, segments: out, merged: [...minor].map((k) => ({ speaker: k, seconds: talk[k] })) };
}

function currentTranscript() {
  if (!state.result) return null;
  const tr = state.view === 'redacted' && state.result.redacted ? state.result.redacted : state.result.original;
  return $('#mergeSpk').checked && !(state.mode === 'stream' && state.running) ? cleanSpeakers(tr) : tr;
}
function speakerSummary(r) {
  const raw = Object.keys(talkTime(r.original?.segments || [])).length;
  const merged = $('#mergeSpk').checked && r.original ? cleanSpeakers(r.original).merged.length : 0;
  return raw ? (merged ? `${raw} → ${raw - merged}` : String(raw)) : '–';
}

function renderTranscript() {
  const tr = currentTranscript();
  const el = $('#transcript');
  if (!tr || !tr.segments.length) {
    el.innerHTML = `<p class="muted">${state.running ? 'Waiting for speech…' : 'No speech found.'}</p>`;
    return;
  }
  el.innerHTML = tr.segments.map((s) => `<div class="seg-row ${s.partial ? 'partial' : ''}">${segmentHtml(s)}</div>`).join('');
}

function avgConfidence(tr) {
  let sum = 0, n = 0;
  (tr?.segments || []).forEach((s) => s.words.forEach((w) => { if (!w.punct && w.confidence != null) { sum += +w.confidence; n++; } }));
  return n ? { avg: sum / n, words: n } : { avg: null, words: (tr?.segments || []).reduce((a, s) => a + s.words.filter((w) => !w.punct).length, 0) };
}

function renderLangInfo() {
  const r = state.result;
  if (!r) { $('#langInfo').textContent = ''; return; }
  const parts = [];
  if (r.languages?.length > 1) parts.push('Languages: ' + r.languages.map((l) => `${langName(l.code)} (${fmtS(l.seconds)})`).join(', '));
  else if (r.language) parts.push(`Language: <b>${esc(langName(r.language))}</b> (${esc(r.language)})` +
    (r.language_confidence != null ? ` · detection confidence ${(r.language_confidence * 100).toFixed(0)}%` : '') +
    (r.languageSource ? ` · ${r.languageSource}` : ''));
  // talk time per speaker, so a wrongly split speaker (only a few seconds) is easy to spot
  const shown = currentTranscript() || r.original;
  const talk = talkTime(shown?.segments || []);
  const spk = Object.keys(talk).sort();
  if (spk.length) {
    const total = Object.values(talk).reduce((a, b) => a + b, 0) || 1;
    parts.push(`${spk.length} speaker${spk.length > 1 ? 's' : ''} detected` + (spk.length > 1
      ? ' (' + spk.map((k) => `${speakerName(k)}: ${fmtS(talk[k])}, ${Math.round((talk[k] / total) * 100)}%`).join(' · ') + ')' : ''));
  }
  if (shown?.merged?.length) {
    parts.push(`AWS found ${spk.length + shown.merged.length}; merged ` +
      shown.merged.map((m) => `${speakerName(m.speaker)} (${fmtS(m.seconds)})`).join(', ') + ' as a likely mis-split');
  }
  const pii = (r.redacted || r.original)?.segments.flatMap((s) => s.words).filter((w) => w.pii && !w.punct).length;
  if (pii) parts.push(`${pii} PII word${pii > 1 ? 's' : ''} found`);
  $('#langInfo').innerHTML = parts.join(' · ');
  $('#viewToggle').classList.toggle('hidden', !r.redacted);
  ['#dlTxt', '#dlSrt', '#dlJson'].forEach((b) => ($(b).disabled = !r.original?.segments.length));
}

// ---------- downloads ----------
function segText(s) {
  return s.words.reduce((a, w, i) => a + (i === 0 || w.punct ? '' : ' ') + w.content, '');
}
function download(name, text, type = 'text/plain') {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
const baseName = () => {
  const mic = state.mode === 'stream' && document.querySelector('input[name=source]:checked').value === 'mic';
  return (mic || !state.file ? 'microphone' : state.file.name.replace(/\.[^.]+$/, '')) + (state.view === 'redacted' ? '.redacted' : '');
};
function srtTs(s) {
  const ms = Math.round((s || 0) * 1000), h = Math.floor(ms / 3600000), m = Math.floor(ms / 60000) % 60, sec = Math.floor(ms / 1000) % 60;
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')},${String(ms % 1000).padStart(3, '0')}`;
}

// ---------- history ----------
const HKEY = 'transcribe-poc-history';
const loadHist = () => { try { return JSON.parse(localStorage.getItem(HKEY)) || []; } catch { return []; } };
function addHistory(row) {
  const h = loadHist();
  h.unshift(row);
  localStorage.setItem(HKEY, JSON.stringify(h.slice(0, 200)));
  renderHistory();
}
const HCOLS = [
  ['when', 'When'], ['mode', 'Mode'], ['file', 'Audio'], ['language', 'Language'], ['options', 'Options'], ['speakers', 'Speakers'],
  ['audio_s', 'Audio length'], ['total_s', 'Total time'], ['aws_s', 'AWS processing'], ['speed', 'Speed'],
  ['latency', 'Final latency avg / p90'], ['first_text_s', 'First text'], ['confidence', 'Avg confidence'], ['status', 'Status'],
];
function renderHistory() {
  const h = loadHist();
  $('#history').innerHTML = `<thead><tr>${HCOLS.map(([, l]) => `<th>${l}</th>`).join('')}</tr></thead><tbody>` +
    (h.length ? h.map((r) => `<tr>${HCOLS.map(([k]) => `<td class="num">${esc(r[k] ?? '–')}</td>`).join('')}</tr>`).join('')
      : `<tr><td colspan="${HCOLS.length}" class="muted">Runs you make will be listed here so you can compare them.</td></tr>`) + '</tbody>';
}
function optionsSummary(o) {
  return [o.speaker_labels ? `speakers (${o.max_speakers === 'auto' ? 'auto' : 'max ' + o.max_speakers})` : '', o.pii !== 'off' ? `PII ${o.pii}` : ''].filter(Boolean).join(', ') || '–';
}
function langSummary(o, detected) {
  if (o.language_mode === 'manual') return o.language;
  return `auto → ${detected || '?'}`;
}

// ---------- batch ----------
const BATCH_STAGES = [['uploading', 'Upload to S3'], ['submitted', 'Queued at AWS'], ['transcribing', 'Transcribing'], ['fetching', 'Fetching result'], ['done', 'Done']];

async function runBatch() {
  if (!state.file) return showError('Choose an audio file first.');
  if (options().language_mode !== 'manual' && dialectConflict(state.candidates)) return showError(dialectConflict(state.candidates));
  const opts = options();
  const t0 = performance.now();
  state.result = null; state.view = 'original';
  document.querySelector('input[name=view][value=original]').checked = true;
  renderTranscript(); renderLangInfo(); setMetrics([]);
  $('#statusTitle').textContent = `Batch · ${state.file.name}`;
  setStages([{ label: 'Upload to app server', cls: 'active' }, ...BATCH_STAGES.map(([, l]) => ({ label: l }))]);
  startClock(t0);
  setRunning(true);
  try {
    const fd = new FormData();
    fd.append('file', state.file);
    fd.append('options', JSON.stringify(opts));
    const res = await fetch('/api/batch', { method: 'POST', body: fd });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
    const { job_id } = await res.json();
    const appUpload = (performance.now() - t0) / 1000;
    let job;
    for (;;) {
      await new Promise((r) => setTimeout(r, 700));
      job = await (await fetch(`/api/batch/${job_id}`)).json();
      const reached = Object.fromEntries(job.timeline.map((e) => [e.stage, e.t]));
      const idx = BATCH_STAGES.findIndex(([k]) => k === job.stage);
      setStages([{ label: 'Upload to app server', cls: 'done', t: appUpload },
        ...BATCH_STAGES.map(([k, l], i) => ({
          label: l,
          cls: job.status === 'FAILED' && i === Math.max(idx, 0) ? 'failed' : i < idx || job.stage === 'done' ? 'done' : i === idx ? 'active' : '',
          t: reached[k],
        }))]);
      if (job.status !== 'RUNNING') break;
    }
    stopClock();
    const total = (performance.now() - t0) / 1000;
    $('#clock').textContent = fmtS(total);
    if (job.status === 'FAILED') throw new Error(job.error);

    state.result = { ...job.result, multiLang: opts.language_mode === 'auto_multi',
      languageSource: opts.language_mode === 'manual' ? 'chosen' : 'auto-detected' };
    renderTranscript(); renderLangInfo();
    const t = job.timings, dur = job.audio_duration, conf = avgConfidence(state.result.original);
    const speed = dur && t.service_total_s ? dur / t.service_total_s : null;
    setMetrics([
      { k: 'Total (click → transcript)', v: fmtS(total), key: true, help: 'Everything, including uploading from your browser.' },
      { k: 'Audio length', v: fmtS(dur) },
      { k: 'AWS time (queue + processing)', v: fmtS(t.service_total_s), key: true, help: 'From job creation to job completion, reported by AWS.' },
      { k: 'Processing speed', v: speed ? `${speed.toFixed(1)}× real time` : '–', help: 'Audio length ÷ AWS time. 10× means 10 minutes of audio in 1 minute.' },
      { k: 'Upload to app server', v: fmtS(appUpload) },
      { k: 'Upload to S3', v: fmtS(t.upload_s) },
      { k: 'Queued at AWS', v: fmtS(t.queued_s) },
      { k: 'AWS processing', v: fmtS(t.processing_s) },
      { k: 'Avg word confidence', v: conf.avg != null ? (conf.avg * 100).toFixed(1) + '%' : '–', help: 'Average of AWS confidence per word – a rough quality signal.' },
      { k: 'Words', v: conf.words },
    ]);
    addHistory({
      when: new Date().toLocaleString(), mode: 'Batch', file: state.file.name,
      language: langSummary(opts, state.result.language), options: optionsSummary(opts), audio_s: fmtS(dur),
      total_s: fmtS(total), aws_s: fmtS(t.service_total_s), speed: speed ? `${speed.toFixed(1)}×` : '–',
      confidence: conf.avg != null ? (conf.avg * 100).toFixed(1) + '%' : '–', status: 'OK', speakers: speakerSummary(state.result),
    });
  } catch (e) {
    stopClock();
    showError(String(e.message || e));
    addHistory({ when: new Date().toLocaleString(), mode: 'Batch', file: state.file?.name, language: langSummary(opts),
      options: optionsSummary(opts), status: 'Failed' });
  } finally {
    setRunning(false);
  }
}

// ---------- streaming ----------
let streamSegs = [];
let streamIndex = new Map();
let lastMetrics = null;

function streamMetricsView(m, live) {
  if (!m) return;
  const conf = avgConfidence(state.result?.original);
  setMetrics([
    { k: 'Time to first text', v: fmtS(m.time_to_first_partial_s), key: true, help: 'From the first audio sent to the first (partial) words on screen.' },
    { k: 'Final latency (avg)', v: fmtS(m.final_latency_avg_s), key: true, help: 'How long after a phrase is spoken its final text arrives.' },
    { k: 'Final latency (p90)', v: fmtS(m.final_latency_p90_s) },
    { k: 'Time to first final', v: fmtS(m.time_to_first_final_s) },
    { k: 'Connect to AWS', v: fmtS(m.connect_s) },
    { k: 'Audio sent', v: fmtS(m.audio_s) },
    live ? null : { k: 'Wrap-up after audio ends', v: fmtS(m.finalize_after_audio_end_s), help: 'Time from the last audio sent to the last final text.' },
    live ? null : { k: 'Total session', v: fmtS(m.end_to_end_s) },
    { k: 'Avg word confidence', v: conf.avg != null ? (conf.avg * 100).toFixed(1) + '%' : '–' },
    { k: 'Partial / final results', v: `${m.partial_results} / ${m.final_results}` },
  ]);
}

function upsertSegment(seg) {
  // AWS re-sends the same result id as a phrase grows; the last one has partial=false.
  if (streamIndex.has(seg.id)) streamSegs[streamIndex.get(seg.id)] = seg;
  else { streamIndex.set(seg.id, streamSegs.length); streamSegs.push(seg); }
  const el = $('#transcript');
  const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
  let row = el.querySelector(`[data-id="${CSS.escape(seg.id)}"]`);
  if (!row) {
    if (!el.querySelector('.seg-row')) el.innerHTML = '';
    row = document.createElement('div');
    row.dataset.id = seg.id;
    el.appendChild(row);
  }
  row.className = `seg-row ${seg.partial ? 'partial' : ''}`;
  row.innerHTML = segmentHtml(seg);
  if (nearBottom) el.scrollTop = el.scrollHeight;
}

async function runStream() {
  const source = document.querySelector('input[name=source]:checked').value;
  if (source === 'file' && !state.file) return showError('Choose an audio file first.');
  const opts = options();
  if (opts.language_mode !== 'manual' && dialectConflict(opts.language_options)) return showError(dialectConflict(opts.language_options));
  if (opts.language_mode !== 'manual' && opts.language_options.length < 2) {
    return showError('Streaming auto-detect needs at least 2 candidate languages (an AWS requirement). Add them under Language.');
  }
  const speed = +$('#pace').value || 1;
  streamSegs = []; streamIndex = new Map(); lastMetrics = null;
  state.result = { original: { segments: streamSegs }, multiLang: opts.language_mode === 'auto_multi',
    languageSource: opts.language_mode === 'manual' ? 'chosen' : 'auto-detected' };
  state.view = 'original';
  $('#transcript').innerHTML = '<p class="muted">Connecting…</p>';
  renderLangInfo(); setMetrics([]);
  $('#statusTitle').textContent = `Streaming · ${source === 'mic' ? 'microphone' : state.file.name}${source === 'file' ? ` · ${speed}×` : ''}`;
  const t0 = performance.now();
  startClock(t0);
  setRunning(true);
  const stages = { prep: 'active', connect: '', stream: '', finish: '' };
  const drawStages = () => setStages([
    source === 'file' ? { label: 'Upload & decode', cls: stages.prep } : { label: 'Microphone', cls: stages.prep },
    { label: 'Connect to AWS', cls: stages.connect }, { label: source === 'mic' ? 'Listening' : 'Streaming audio', cls: stages.stream },
    { label: 'Final results', cls: stages.finish }]);
  drawStages();

  let fileId = null;
  try {
    if (source === 'file') {
      const fd = new FormData();
      fd.append('file', state.file);
      const res = await fetch('/api/stream-upload', { method: 'POST', body: fd });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
      fileId = (await res.json()).file_id;
    } else {
      state.mic = await startMic();
    }
  } catch (e) {
    stopClock(); setRunning(false);
    return showError(source === 'mic' ? `Microphone unavailable: ${e.message}` : String(e.message || e));
  }
  stages.prep = 'done'; stages.connect = 'active'; drawStages();

  const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws/stream`);
  ws.binaryType = 'arraybuffer';
  state.ws = ws;
  let failed = null, done = false;
  ws.onopen = () => ws.send(JSON.stringify({ type: 'start', source, file_id: fileId, speed, options: opts }));
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === 'ready') {
      stages.connect = 'done'; stages.stream = 'active'; drawStages();
      $('#transcript').innerHTML = '<p class="muted">Waiting for speech…</p>';
      if (source === 'mic') state.mic.start(ws);
      else { const p = $('#player'); p.currentTime = 0; p.playbackRate = speed; p.play().catch(() => {}); }
    } else if (msg.type === 'result') {
      upsertSegment(msg.segment);
      if (msg.segment.language && !state.result.language) { state.result.language = msg.segment.language; renderLangInfo(); }
    } else if (msg.type === 'metrics') {
      lastMetrics = msg.metrics; streamMetricsView(lastMetrics, true);
    } else if (msg.type === 'audio_end') {
      stages.stream = 'done'; stages.finish = 'active'; drawStages();
    } else if (msg.type === 'done') {
      done = true; lastMetrics = msg.metrics;
    } else if (msg.type === 'error') {
      failed = msg.error;
    }
  };
  ws.onclose = () => {
    stopClock();
    if (state.mic) { state.mic.stop(); state.mic = null; }
    $('#player').pause();
    state.ws = null;
    stages.finish = failed ? 'failed' : done ? 'done' : 'failed';
    if (stages.stream === 'active') stages.stream = failed ? 'failed' : 'done';
    if (stages.connect === 'active') stages.connect = 'failed';
    drawStages();
    // finalize: drop leftover partials' flag so the transcript is complete
    renderLangInfo();
    streamMetricsView(lastMetrics, false);
    if (failed) showError(failed);
    else if (!done) showError('Connection closed before the stream finished.');
    const m = lastMetrics || {};
    const conf = avgConfidence(state.result.original);
    addHistory({
      when: new Date().toLocaleString(), mode: `Streaming ${source === 'mic' ? '(mic)' : speed + '×'}`,
      file: source === 'mic' ? 'microphone' : state.file.name, language: langSummary(opts, state.result.language),
      options: optionsSummary(opts), audio_s: fmtS(m.audio_s), total_s: fmtS(m.end_to_end_s),
      latency: m.final_latency_avg_s != null ? `${fmtS(m.final_latency_avg_s)} / ${fmtS(m.final_latency_p90_s)}` : '–',
      first_text_s: fmtS(m.time_to_first_partial_s),
      confidence: conf.avg != null ? (conf.avg * 100).toFixed(1) + '%' : '–', status: failed ? 'Failed' : done ? 'OK' : 'Interrupted',
      speakers: speakerSummary(state.result),
    });
    setRunning(false);
    if (streamSegs.length) { renderTranscript(); renderLangInfo(); }
  };
}

function stopStream() {
  if (state.mic) { state.mic.stop(); state.mic = null; }
  if (state.ws && state.ws.readyState === WebSocket.OPEN) state.ws.send(JSON.stringify({ type: 'stop' }));
}

// Microphone -> 16 kHz mono PCM16, sent in ~100 ms chunks.
async function startMic() {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
  const ctx = new AudioContext();
  await ctx.audioWorklet.addModule('/static/pcm-worklet.js');
  const src = ctx.createMediaStreamSource(stream);
  const node = new AudioWorkletNode(ctx, 'pcm-capture');
  const ratio = ctx.sampleRate / 16000;
  let ws = null, buf = [], pos = 0;
  node.port.onmessage = (e) => {
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    const input = e.data;
    // simple decimation with averaging
    for (; pos < input.length; pos += ratio) {
      const a = Math.floor(pos), b = Math.min(input.length, Math.floor(pos + ratio));
      let s = 0; for (let i = a; i < b; i++) s += input[i];
      const v = Math.max(-1, Math.min(1, b > a ? s / (b - a) : input[a] || 0));
      buf.push(v < 0 ? v * 0x8000 : v * 0x7fff);
    }
    pos -= input.length;
    if (buf.length >= 1600) { ws.send(new Int16Array(buf).buffer); buf = []; }
  };
  src.connect(node);
  return {
    start(socket) { ws = socket; },
    stop() { ws = null; stream.getTracks().forEach((t) => t.stop()); ctx.close(); },
  };
}

// ---------- language support check ----------
async function runLanguageCheck() {
  if (state.running) return;
  if (!state.cfg.mock && !confirm('This asks AWS to try each product language in batch and streaming. It takes about a minute and costs roughly $0.10 (AWS bills a 15-second minimum per batch test). Run it?')) return;
  showError('');
  const t0 = performance.now();
  setRunning(true);
  $('#statusTitle').textContent = 'Language support check';
  setStages([{ label: 'Asking AWS…', cls: 'active' }]);
  setMetrics([]);
  startClock(t0);
  try {
    const res = await fetch('/api/check-languages', { method: 'POST' });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
    const r = await res.json();
    const cell = ([ok, msg]) => ok ? `<span class="ok">✓ Works</span>` : `<span class="bad" title="${esc(msg)}">✗ ${esc(msg.split(':')[0] || 'Failed')}</span>`;
    const rows = Object.entries(r.languages).map(([code, v]) =>
      `<tr><td>${esc(langName(code))}</td><td>${esc(code)}</td><td>${cell(v.batch)}</td><td>${cell(v.streaming)}</td></tr>`).join('');
    const autoLangs = r.options_used_for_auto_detect.join(', ');
    $('#transcript').innerHTML =
      `<table class="langcheck"><thead><tr><th>Language</th><th>Code</th><th>Batch</th><th>Streaming</th></tr></thead><tbody>${rows}` +
      `<tr><td colspan="2"><b>Auto-detect across all of them</b></td><td>${cell(r.batch_auto_detect)}</td><td>${cell(r.streaming_auto_detect)}</td></tr></tbody></table>` +
      `<p class="muted">Auto-detect used: ${esc(autoLangs)}. Hover a ✗ for AWS's full message.${r.mock ? ' <b>Demo mode – AWS was not called.</b>' : ''}</p>`;
    $('#langInfo').textContent = '';
    setStages([{ label: 'Done', cls: 'done', t: (performance.now() - t0) / 1000 }]);
  } catch (e) {
    setStages([{ label: 'Failed', cls: 'failed' }]);
    showError(String(e.message || e));
  } finally {
    stopClock();
    setRunning(false);
  }
}

// ---------- wiring ----------
async function init() {
  state.cfg = await (await fetch('/api/config')).json();
  state.candidates = defaultCandidates();
  $('#candReset').addEventListener('click', () => { state.candidates = defaultCandidates(); renderCandidates(); });
  $('#langCheckBtn').addEventListener('click', runLanguageCheck);
  const b = $('#envBadge');
  b.textContent = state.cfg.mock ? 'DEMO MODE – fake transcripts, AWS not called' : `AWS region: ${state.cfg.region}`;
  b.classList.toggle('mock', state.cfg.mock);
  $('#piiTypes').innerHTML = state.cfg.pii_types.map((t) => `<span class="chip toggle" data-pii="${t}">${t.replace(/_/g, ' ').toLowerCase()}</span>`).join('');

  $$('.tab').forEach((t) => t.addEventListener('click', () => setMode(t.dataset.mode)));
  $$('input[name=langMode], input[name=source], #speakers, #pii, #piiAll, #showTs, #showLowConf').forEach((el) => el.addEventListener('change', refreshSettingsUi));
  $('#mergeSpk').addEventListener('change', () => { if (state.result && !state.running) { renderTranscript(); renderLangInfo(); } });
  $('#confThreshold').addEventListener('input', () => state.result && (state.mode === 'batch' ? renderTranscript() : streamSegs.forEach(upsertSegment)));
  $('#candAdd').addEventListener('change', (e) => { if (e.target.value) { state.candidates.push(e.target.value); renderCandidates(); } });
  $('#candChips').addEventListener('click', (e) => {
    const rm = e.target.dataset.rm;
    if (rm) { state.candidates = state.candidates.filter((c) => c !== rm); renderCandidates(); }
  });
  $('#piiTypes').addEventListener('click', (e) => {
    const t = e.target.dataset.pii; if (!t) return;
    state.piiTypes.has(t) ? state.piiTypes.delete(t) : state.piiTypes.add(t);
    e.target.classList.toggle('on', state.piiTypes.has(t));
  });

  $('#fileInput').addEventListener('change', (e) => setFile(e.target.files[0] || null));
  const dz = $('#dropZone');
  dz.addEventListener('dragover', (e) => { e.preventDefault(); dz.classList.add('drag'); });
  dz.addEventListener('dragleave', () => dz.classList.remove('drag'));
  dz.addEventListener('drop', (e) => { e.preventDefault(); dz.classList.remove('drag'); if (e.dataTransfer.files[0]) setFile(e.dataTransfer.files[0]); });

  $('#runBtn').addEventListener('click', () => { showError(''); state.mode === 'batch' ? runBatch() : runStream(); });
  $('#stopBtn').addEventListener('click', stopStream);
  $$('input[name=view]').forEach((r) => r.addEventListener('change', (e) => { state.view = e.target.value; renderTranscript(); }));

  $('#transcript').addEventListener('click', (e) => {
    const t = e.target.closest('.ts')?.dataset.t;
    if (t && state.fileUrl) { const p = $('#player'); p.currentTime = +t; p.play().catch(() => {}); }
  });

  $('#dlTxt').addEventListener('click', () => {
    const tr = currentTranscript();
    download(`${baseName()}.txt`, tr.segments.map((s) =>
      `[${fmtTs(s.start)}]${s.speaker ? ' ' + speakerName(s.speaker) + ':' : ''} ${segText(s)}`).join('\n'));
  });
  $('#dlSrt').addEventListener('click', () => {
    const tr = currentTranscript();
    download(`${baseName()}.srt`, tr.segments.map((s, i) =>
      `${i + 1}\n${srtTs(s.start)} --> ${srtTs(s.end)}\n${s.speaker ? speakerName(s.speaker) + ': ' : ''}${segText(s)}\n`).join('\n'));
  });
  $('#dlJson').addEventListener('click', () => {
    const { multiLang, languageSource, ...rest } = state.result;
    download(`${baseName()}.json`, JSON.stringify(rest, null, 2), 'application/json');
  });

  $('#clearHist').addEventListener('click', () => { if (confirm('Clear run history?')) { localStorage.removeItem(HKEY); renderHistory(); } });
  $('#dlCsv').addEventListener('click', () => {
    const rows = [HCOLS.map(([, l]) => l), ...loadHist().map((r) => HCOLS.map(([k]) => r[k] ?? ''))];
    download('transcribe-runs.csv', rows.map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(',')).join('\n'), 'text/csv');
  });

  setMode('batch');
  renderHistory();
}

init();
