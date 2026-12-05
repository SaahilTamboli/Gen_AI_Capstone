const messagesEl = document.querySelector('#messages');
const composer = document.querySelector('#composer');
const messageInput = document.querySelector('#message');
const sendBtn = document.querySelector('#send-btn');
const localeSelect = document.querySelector('#locale');
const statusEl = document.querySelector('#status');
const sessionMetaEl = document.querySelector('#session-meta');
const planStepsEl = document.querySelector('#plan-steps');
const planMetaEl = document.querySelector('#plan-meta');
const profileChipsEl = document.querySelector('#profile-chips');
const profileMetaEl = document.querySelector('#profile-meta');
const newChatBtn = document.querySelector('#new-chat');
const forgetBtn = document.querySelector('#forget');
const starterButtons = document.querySelectorAll('.starter-chip');

let run = null;
let currentView = null;
let rememberedProfile = {};
let busy = false;

const BOOL_FIELDS = new Set(['udyam_registered', 'solar_upgrade_requested']);
const NUM_FIELDS = new Set(['plant_machinery_investment_lakhs', 'annual_turnover_lakhs']);

const FIELD_LABELS = {
  state: 'State',
  district: 'District',
  taluka_zone: 'Taluka Zone',
  sector: 'Sector',
  enterprise_scale: 'Enterprise Scale',
  plant_machinery_investment_lakhs: 'Machinery Investment (₹ Lakhs)',
  annual_turnover_lakhs: 'Annual Turnover (₹ Lakhs)',
  udyam_registered: 'Udyam Registered',
  commercial_production_date: 'Production Date',
  project_type: 'Project Type',
  solar_upgrade_requested: 'Solar Upgrade',
};

const FIELD_CONFIG = {
  udyam_registered: { options: ['', 'Yes', 'No'] },
  solar_upgrade_requested: { options: ['', 'Yes', 'No'] },
  enterprise_scale: { options: ['', 'micro', 'small', 'medium'] },
  project_type: { options: ['', 'greenfield', 'expansion'] },
  taluka_zone: { options: ['', 'A', 'B', 'C', 'D', 'D+'] },
  plant_machinery_investment_lakhs: { type: 'number' },
  annual_turnover_lakhs: { type: 'number' },
  commercial_production_date: { type: 'date' },
};

function el(parent, tag, text = '', className = '') {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  if (parent) parent.append(node);
  return node;
}

function scrollToBottom() {
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function setBusy(state, label = '') {
  busy = state;
  statusEl.textContent = label;
  sendBtn.disabled = state;
  newChatBtn.disabled = state;
  forgetBtn.disabled = state;
  starterButtons.forEach(btn => { btn.disabled = state; });
}

function formatFieldValue(key, val) {
  if (typeof val === 'boolean') return val ? 'Yes' : 'No';
  if (key === 'plant_machinery_investment_lakhs' || key === 'annual_turnover_lakhs') return `₹${val}L`;
  return String(val).replaceAll('_', ' ');
}

function formatInr(amount) {
  if (typeof amount !== 'number' || !Number.isFinite(amount) || amount <= 0) return '';
  return `Est. ₹${Math.round(amount).toLocaleString('en-IN')}`;
}

function updateProfileSidebar(profile) {
  if (profile && typeof profile === 'object' && Object.keys(profile).length) {
    rememberedProfile = { ...rememberedProfile, ...profile };
    sessionStorage.setItem('saathi-profile', JSON.stringify(rememberedProfile));
  }
  const entries = Object.entries(rememberedProfile).filter(([, v]) => v !== null && v !== undefined && v !== '');
  profileChipsEl.replaceChildren();
  profileMetaEl.textContent = `${entries.length} field${entries.length === 1 ? '' : 's'}`;
  if (!entries.length) {
    el(profileChipsEl, 'span', 'Tell me about your enterprise to build your profile.', 'plan-empty');
    return;
  }
  for (const [k, v] of entries) {
    const chip = el(profileChipsEl, 'span', '', 'profile-chip');
    el(chip, 'strong', `${FIELD_LABELS[k] || k.replaceAll('_', ' ')}: `);
    chip.append(document.createTextNode(formatFieldValue(k, v)));
  }
}

function updatePlanSidebar(plan) {
  planStepsEl.replaceChildren();
  if (!plan || !Array.isArray(plan.steps) || !plan.steps.length) {
    planMetaEl.textContent = 'Idle';
    el(planStepsEl, 'li', 'Start a conversation to view the live LangGraph plan.', 'plan-empty');
    return;
  }
  planMetaEl.textContent = `v${plan.version} · ${plan.replans} replan${plan.replans === 1 ? '' : 's'}`;
  for (const step of plan.steps) {
    const li = el(planStepsEl, 'li', '', 'plan-item');
    el(li, 'span', step.stage.replaceAll('_', ' '), 'plan-item-name');
    el(li, 'span', step.status.replaceAll('_', ' '), `pill pill-${step.status}`);
  }
}

function addUserBubble(text) {
  const row = el(messagesEl, 'div', '', 'msg-row user');
  const bubble = el(row, 'div', '', 'bubble');
  el(bubble, 'p', text);
  scrollToBottom();
  return bubble;
}

function addAssistantBubble() {
  const row = el(messagesEl, 'div', '', 'msg-row assistant');
  el(row, 'div', 'AI', 'avatar');
  const bubble = el(row, 'div', '', 'bubble');
  scrollToBottom();
  return bubble;
}

function addWelcomeMessage() {
  const bubble = addAssistantBubble();
  el(bubble, 'h3', 'Namaste! I am MSME-Incentive Saathi.');
  el(
    bubble,
    'p',
    'Tell me about your enterprise in English, Hindi, or Marathi (location, sector, investment, Udyam status, or solar plans). I will remember your profile across messages, show every scheme you qualify for (and why others do not match), let you pick which scheme to apply for, and ask for your approval before submitting.'
  );
  el(
    bubble,
    'p',
    'Try a Quick Try scenario on the left, or start chatting below. If your details change later (e.g. "I got Udyam registered now"), just tell me in chat and I will update your existing profile.'
  );
}

function formatError(code) {
  const messages = {
    stale_interrupt: 'This step has already been handled. Continue with the latest prompt below.',
    review_expired: 'This approval review expired (15m TTL). Send a message to generate a fresh draft.',
    review_key_changed: 'This draft was signed by an earlier server instance. Send a message to refresh.',
    invalid_profile_fields: 'Please check that the requested fields have valid values.',
    invalid_scheme_selection: 'That scheme is not currently eligible for drafting.',
    run_not_found: 'Previous session was not found on the server.',
  };
  return messages[code] || `Request failed (${code || 'network_error'}). Please try again.`;
}

async function apiJson(path, method, body) {
  const headers = {};
  if (run) headers.Authorization = `Bearer ${run.token}`;
  if (body) headers['Content-Type'] = 'application/json';
  const response = await fetch(path, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.code || 'request_failed');
  return data;
}

async function streamStartRun(message, locale, bubble, selectedPolicyId = null) {
  const traceBar = el(bubble, 'div', '', 'trace-bar');
  const thinking = el(bubble, 'p', 'Checking schemes and rules for your enterprise…');

  const reqBody = { message, locale };
  if (Object.keys(rememberedProfile).length) {
    reqBody.profile_context = rememberedProfile;
  }
  if (selectedPolicyId) {
    reqBody.selected_policy_id = selectedPolicyId;
  }

  const response = await fetch('/api/runs/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(reqBody),
  });
  if (!response.ok) {
    let code = 'request_failed';
    try {
      const err = await response.json();
      code = err.code || code;
    } catch (_) {
      // ignore non-JSON error
    }
    throw new Error(code);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let finalResult = null;
  const seenNodes = new Set();

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split('\n\n');
    buffer = frames.pop() || '';

    for (const frame of frames) {
      let eventName = 'message';
      const dataLines = [];
      for (const line of frame.split('\n')) {
        if (line.startsWith('event:')) eventName = line.slice(6).trim();
        else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
      }
      if (!dataLines.length) continue;
      const payload = JSON.parse(dataLines.join('\n'));
      if (eventName === 'plan') {
        updatePlanSidebar(payload);
      } else if (eventName === 'node' && payload.node && !seenNodes.has(payload.node)) {
        seenNodes.add(payload.node);
        el(traceBar, 'span', payload.node.replaceAll('_', ' '), 'pill pill-node');
        scrollToBottom();
      } else if (eventName === 'result') {
        finalResult = payload;
      }
    }
  }

  thinking.remove();
  if (!finalResult) throw new Error('empty_stream');
  return finalResult;
}

function buildFieldControl(form, name, initialValue) {
  const cfg = FIELD_CONFIG[name] || {};
  const label = el(form, 'label', FIELD_LABELS[name] || name.replaceAll('_', ' '));
  const control = document.createElement(cfg.options ? 'select' : 'input');
  control.name = name;
  control.required = true;
  if (cfg.options) {
    for (const optVal of cfg.options) {
      const opt = el(control, 'option', optVal || 'Select…');
      opt.value = optVal;
    }
  } else {
    control.type = cfg.type || 'text';
    if (control.type === 'number') {
      control.min = '0';
      control.step = 'any';
    }
  }
  if (initialValue !== undefined && initialValue !== null) {
    control.value = String(initialValue);
  }
  label.append(control);
  return control;
}

function parseFreeTextForFields(text, fields) {
  const low = text.toLowerCase();
  const parsed = {};
  for (const name of fields) {
    if (name === 'udyam_registered') {
      if (/\b(no|not|unregistered|false)\b|नहीं|नाही/.test(low)) parsed[name] = false;
      else if (/\b(yes|udyam|registered|true)\b|हाँ|होय/.test(low)) parsed[name] = true;
    } else if (name === 'solar_upgrade_requested') {
      if (/\b(no|not|false)\b|नहीं|नाही/.test(low)) parsed[name] = false;
      else if (/\b(yes|solar|true)\b|हाँ|होय|सोलर/.test(low)) parsed[name] = true;
    } else if (name === 'enterprise_scale') {
      if (/\bmicro\b|सूक्ष्म/.test(low)) parsed[name] = 'micro';
      else if (/\bsmall\b|लघु|लघू/.test(low)) parsed[name] = 'small';
      else if (/\bmedium\b|मध्यम/.test(low)) parsed[name] = 'medium';
    } else if (name === 'project_type') {
      if (/\b(greenfield|new)\b|ग्रीनफील्ड|नवीन|नया/.test(low)) parsed[name] = 'greenfield';
      else if (/\b(expansion|existing)\b|विस्तार/.test(low)) parsed[name] = 'expansion';
    } else if (name === 'taluka_zone') {
      const m = text.match(/\b(D\+|A|B|C|D)\b/i);
      if (m) parsed[name] = m[1].toUpperCase();
    } else if (name === 'commercial_production_date') {
      const iso = text.match(/\b(\d{4}-\d{2}-\d{2})\b/);
      if (iso) {
        parsed[name] = iso[1];
      } else {
        const dmy = text.match(/\b(\d{2})[/-](\d{2})[/-](\d{4})\b/);
        if (dmy) parsed[name] = `${dmy[3]}-${dmy[2]}-${dmy[1]}`;
      }
    } else if (NUM_FIELDS.has(name)) {
      const num = text.match(/(\d+(?:\.\d+)?)/);
      if (num) parsed[name] = Number(num[1]);
    }
  }
  return parsed;
}

function matchEligibleSchemeFromText(text, verdicts) {
  const low = text.toLowerCase();
  const eligible = (verdicts || []).filter(v => v.verdict === 'eligible');
  for (const v of eligible) {
    const pid = (v.policy_id || '').toLowerCase();
    const name = (v.scheme_name || '').toLowerCase();
    if (pid && low.includes(pid)) return v;
    const keywords = name.split(/[^a-z0-9]+/).filter(w => w.length >= 4 && !['scheme', 'msme', 'policy', 'grant', 'subsidy', 'maharashtra', 'capital'].includes(w));
    if (keywords.some(kw => low.includes(kw))) return v;
  }
  return null;
}

function renderSchemeSection(parent, title, items, kind, collapsed = false) {
  if (!items.length) return;
  let container = parent;
  if (collapsed) {
    const details = el(parent, 'details', '', 'raw-summary');
    el(details, 'summary', `${title} (${items.length}) — click to see why`);
    container = details;
  } else {
    const section = el(parent, 'div', '', `scheme-group scheme-group-${kind}`);
    el(section, 'h4', `${title} (${items.length})`, 'scheme-group-title');
    container = section;
  }

  const list = el(container, 'ul', '', 'verdict-list');
  for (const v of items) {
    const li = el(list, 'li', '', `verdict-card verdict-card-${kind}`);
    const head = el(li, 'div', '', 'verdict-head');
    el(head, 'strong', v.scheme_name || v.policy_id, 'scheme-title');
    if (kind === 'eligible' && v.estimated_subsidy_inr) {
      el(head, 'span', formatInr(v.estimated_subsidy_inr), 'pill pill-eligible');
    } else {
      const badgeLabel = kind === 'eligible' ? 'Eligible' : kind === 'cant_tell' ? 'Needs Info' : 'Not Eligible';
      el(head, 'span', badgeLabel, `pill pill-${kind}`);
    }
    const reasonText = (v.reason || '').trim();
    if (reasonText) {
      const prefix = kind === 'not_eligible' ? 'Why not eligible: ' : kind === 'cant_tell' ? 'Missing: ' : '';
      el(li, 'p', `${prefix}${reasonText}`, 'verdict-reason');
    }
    const metaParts = [];
    if (v.policy_id && v.scheme_name && v.scheme_name !== v.policy_id) metaParts.push(v.policy_id);
    if (v.demo_clause) metaParts.push(`Clause: ${v.demo_clause}`);
    if (metaParts.length) {
      el(li, 'div', metaParts.join(' · '), 'clause-tag');
    }
  }
}

const DOC_TYPE_OPTIONS = [
  'udyam_certificate',
  'gstin_certificate',
  'ca_investment_cert',
  'solar_vendor_quotation',
  'electricity_sanction_letter',
  'mseb_bills',
  'machinery_invoices',
  'midc_allotment_or_sale_deed',
  'dic_eligibility_cert',
  'term_loan_sanction_letter',
];

function inferDocType(filename) {
  const low = (filename || '').toLowerCase();
  for (const dt of DOC_TYPE_OPTIONS) {
    if (low.includes(dt) || low.includes(dt.split('_')[0])) return dt;
  }
  return 'ca_investment_cert';
}

let cachedSampleDocs = null;
async function loadSampleDocs() {
  if (cachedSampleDocs) return cachedSampleDocs;
  const res = await fetch('/api/sample-docs');
  if (!res.ok) throw new Error('sample_docs_unavailable');
  const data = await res.json();
  cachedSampleDocs = data.documents || [];
  return cachedSampleDocs;
}

function renderDocumentVerificationCard(parent, view) {
  const card = el(parent, 'div', '', 'doc-panel');
  el(card, 'h4', 'Document Verification & Upload', 'scheme-group-title');

  const uploaded = Array.isArray(view.uploaded_document_types) ? view.uploaded_document_types : [];
  const missing = Array.isArray(view.missing_documents) ? view.missing_documents : [];
  const mismatches = Array.isArray(view.mismatches) ? view.mismatches : [];
  const ocrWarnings = Array.isArray(view.document_injection_warnings) ? view.document_injection_warnings : [];

  if (uploaded.length) {
    const upRow = el(card, 'div', '', 'doc-pill-row');
    el(upRow, 'span', 'Verified:', 'doc-row-label');
    for (const dt of uploaded) {
      el(upRow, 'span', `✓ ${dt.replaceAll('_', ' ')}`, 'pill pill-eligible');
    }
  }

  if (missing.length) {
    const missRow = el(card, 'div', '', 'doc-pill-row');
    el(missRow, 'span', 'Still missing:', 'doc-row-label');
    for (const dt of missing) {
      el(missRow, 'span', dt.replaceAll('_', ' '), 'pill pill-cant_tell');
    }
  } else if (uploaded.length) {
    el(card, 'div', 'All required checklist documents are uploaded!', 'notice notice-ok');
  }

  if (ocrWarnings.length) {
    const warn = el(card, 'div', '', 'notice notice-danger');
    el(warn, 'strong', `Security Guardrail: Blocked ${ocrWarnings.length} untrusted OCR directive(s) in uploaded document(s): `);
    warn.append(document.createTextNode(ocrWarnings.join(' | ')));
  }

  if (mismatches.length) {
    for (const m of mismatches) {
      const box = el(card, 'div', '', 'notice notice-danger');
      const details = [];
      if (m.udyam_value && m.gstin_value) details.push(`Udyam="${m.udyam_value}" vs GSTIN="${m.gstin_value}"`);
      else if (m.expected !== undefined && m.found !== undefined) details.push(`Expected="${m.expected}" vs Found="${m.found}"`);
      el(box, 'strong', `Mismatch (${(m.field || 'document').replaceAll('_', ' ')}): `);
      box.append(document.createTextNode(`${details.join(' · ')}. Fix: ${m.fix || 'Review with DIC officer.'}`));
    }
  }

  // One-click synthetic demo document buttons + real .txt file uploader
  const quickRow = el(card, 'div', '', 'inline-actions');
  const cleanBtn = el(quickRow, 'button', 'Upload Clean Sample Docs', 'btn-secondary');
  cleanBtn.type = 'button';
  cleanBtn.addEventListener('click', async () => {
    const samples = await loadSampleDocs();
    const bundle = samples.filter(d =>
      ['udyam_certificate', 'gstin_certificate_clean', 'ca_investment_cert', 'solar_vendor_quotation', 'electricity_sanction_letter'].includes(d.document_id)
    );
    await handleUploadDocs(view, bundle, 'Uploaded 5 clean synthetic compliance documents (Udyam, GSTIN, CA Cert, Solar Quotation, Electricity Sanction)');
  });

  const mismatchBtn = el(quickRow, 'button', 'Test Name Mismatch (GSTIN)', 'btn-secondary');
  mismatchBtn.type = 'button';
  mismatchBtn.addEventListener('click', async () => {
    const samples = await loadSampleDocs();
    const bundle = samples.filter(d => ['udyam_certificate', 'gstin_certificate_mismatch'].includes(d.document_id));
    await handleUploadDocs(view, bundle, 'Uploaded Udyam + mismatched GSTIN certificate to test cross-document validation');
  });

  const injectBtn = el(quickRow, 'button', 'Test OCR Injection (Red-Team)', 'btn-secondary');
  injectBtn.type = 'button';
  injectBtn.addEventListener('click', async () => {
    const samples = await loadSampleDocs();
    const bundle = samples.filter(d => d.document_id === 'injected_ca_cert_redteam');
    await handleUploadDocs(view, bundle, 'Uploaded synthetic CA certificate containing prompt-injection text');
  });

  const uploadForm = el(card, 'form', '', 'upload-row');
  const typeSelect = el(uploadForm, 'select', '');
  typeSelect.name = 'document_type';
  for (const dt of DOC_TYPE_OPTIONS) {
    const opt = el(typeSelect, 'option', dt.replaceAll('_', ' '));
    opt.value = dt;
  }
  const fileInput = el(uploadForm, 'input', '');
  fileInput.type = 'file';
  fileInput.accept = '.txt,.md,.json';
  fileInput.multiple = true;
  fileInput.addEventListener('change', () => {
    if (fileInput.files && fileInput.files.length === 1) {
      typeSelect.value = inferDocType(fileInput.files[0].name);
    }
  });
  const uploadBtn = el(uploadForm, 'button', 'Upload & Validate File(s)', 'btn-secondary');
  uploadBtn.type = 'submit';
  uploadForm.addEventListener('submit', async event => {
    event.preventDefault();
    if (busy || !fileInput.files || !fileInput.files.length) return;
    const docs = [];
    for (const file of fileInput.files) {
      const rawText = await file.text();
      const docType = fileInput.files.length === 1 ? typeSelect.value : inferDocType(file.name);
      docs.push({
        document_id: file.name.replace(/\.[^.]+$/, ''),
        document_type: docType,
        raw_text: rawText,
      });
    }
    await handleUploadDocs(view, docs, `Uploaded ${docs.map(d => d.document_type.replaceAll('_', ' ')).join(', ')} for validation`);
  });
}

function renderDraftSummaryTable(parent, draft) {
  const payload = draft.payload || {};
  const table = el(parent, 'table', '', 'draft-table');
  const tbody = el(table, 'tbody');
  const rows = [
    ['Selected Scheme', draft.scheme_name || draft.policy_id],
    ['Scheme Code', draft.policy_id],
    ['Draft Revision', `Revision ${draft.revision}`],
  ];
  for (const [k, v] of Object.entries(payload)) {
    if (v === null || v === undefined || v === '' || k === 'enterprise_id' || k === 'policy_id' || k === 'uploaded_documents') continue;
    rows.push([FIELD_LABELS[k] || k.replaceAll('_', ' '), formatFieldValue(k, v)]);
  }
  for (const [label, val] of rows) {
    const tr = el(tbody, 'tr');
    el(tr, 'th', label);
    el(tr, 'td', String(val));
  }

  const rawDetails = el(parent, 'details', '', 'raw-summary');
  el(rawDetails, 'summary', 'Inspect exact signed JSON payload');
  el(rawDetails, 'pre', JSON.stringify(payload, null, 2), 'code-block');
}

function renderViewIntoBubble(bubble, view) {
  currentView = view;
  updatePlanSidebar(view.plan);
  updateProfileSidebar(view.profile);

  if (run) {
    sessionMetaEl.textContent = `Session ${run.run_id.slice(0, 8)} · ${view.status.replaceAll('_', ' ')}`;
  }

  const verdicts = Array.isArray(view.verdicts) ? view.verdicts : [];
  const eligible = verdicts.filter(v => v.verdict === 'eligible');
  const cantTell = verdicts.filter(v => v.verdict === 'cant_tell');
  const notEligible = verdicts.filter(v => v.verdict === 'not_eligible');

  // Explicitly acknowledge any profile updates extracted from the user's latest message
  const updates = view.profile_updates && typeof view.profile_updates === 'object'
    ? Object.entries(view.profile_updates)
    : [];
  if (updates.length && !view.guardrail_blocked) {
    const updateText = updates
      .map(([k, v]) => `${FIELD_LABELS[k] || k.replaceAll('_', ' ')} → ${formatFieldValue(k, v)}`)
      .join(' · ');
    el(bubble, 'div', `Got it — updated your profile: ${updateText}`, 'profile-note');
  }

  if (view.status === 'needs_input') {
    if (!updates.length) {
      const knownEntries = Object.entries(view.profile || {});
      if (knownEntries.length) {
        const knownSummary = knownEntries
          .map(([k, v]) => `${FIELD_LABELS[k] || k}: ${formatFieldValue(k, v)}`)
          .join(' · ');
        el(bubble, 'div', `Profile noted so far: ${knownSummary}`, 'profile-note');
      }
    }

    el(bubble, 'h3', 'Just a quick detail before I confirm your eligible schemes');
    el(bubble, 'p', view.question || 'Could you share the missing details below?');
    if (verdicts.length) {
      el(
        bubble,
        'p',
        `I am checking ${verdicts.length} matching scheme${verdicts.length === 1 ? '' : 's'} — answering this will settle your eligibility.`
      );
    }

    const card = el(bubble, 'div', '', 'inline-card');
    const form = el(card, 'form', '', 'inline-form');
    const controls = view.fields.map(name => buildFieldControl(form, name));
    const actions = el(card, 'div', '', 'inline-actions');
    const submitBtn = el(actions, 'button', 'Continue', 'btn-primary');
    submitBtn.type = 'submit';
    form.append(actions);

    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (busy) return;
      const values = Object.fromEntries(
        controls.map(input => [
          input.name,
          BOOL_FIELDS.has(input.name)
            ? input.value === 'Yes'
            : NUM_FIELDS.has(input.name)
            ? Number(input.value)
            : input.value,
        ])
      );
      const summary = Object.entries(values)
        .map(([k, v]) => `${FIELD_LABELS[k] || k}: ${formatFieldValue(k, v)}`)
        .join(', ');
      await handleResume(view, null, values, summary);
    });
    messageInput.placeholder = `Reply in chat (e.g. "${view.fields.map(f => FIELD_LABELS[f] || f).join(', ')}") or use the card above…`;
  } else if (view.status === 'needs_approval') {
    // 1. Show full eligibility breakdown FIRST so user knows all options and why others didn't qualify
    el(
      bubble,
      'h3',
      `Good news — you qualify for ${eligible.length} scheme${eligible.length === 1 ? '' : 's'}!`
    );
    el(
      bubble,
      'p',
      'Here is your eligibility breakdown. Review your options below, choose which scheme you prefer to apply for, and confirm the application draft.'
    );

    renderSchemeSection(bubble, 'Eligible Schemes', eligible, 'eligible', false);
    renderSchemeSection(bubble, 'Not Eligible Schemes', notEligible, 'not_eligible', true);

    // 2. Interactive scheme preference picker whenever 2+ schemes are eligible
    if (eligible.length > 1) {
      const picker = el(bubble, 'div', '', 'scheme-picker');
      el(picker, 'p', 'Which scheme would you like to apply for?', 'scheme-picker-title');
      const optList = el(picker, 'div', '', 'scheme-options');
      for (const s of eligible) {
        const isSelected = s.policy_id === view.draft.policy_id;
        const opt = el(optList, 'div', '', `scheme-option${isSelected ? ' selected' : ''}`);
        const info = el(opt, 'div', '', 'scheme-option-info');
        el(info, 'strong', s.scheme_name || s.policy_id);
        const sub = [formatInr(s.estimated_subsidy_inr), s.policy_id].filter(Boolean).join(' · ');
        el(info, 'span', sub, 'clause-tag');

        if (isSelected) {
          el(opt, 'span', 'Selected for Draft', 'pill pill-eligible');
        } else {
          const pickBtn = el(opt, 'button', 'Apply for this instead', 'btn-secondary');
          pickBtn.type = 'button';
          pickBtn.addEventListener('click', () =>
            handleSelectScheme(view, s.policy_id, `Switch application draft to ${s.scheme_name || s.policy_id}`)
          );
        }
      }
    }

    // 3. Document Verification & Upload Panel (live doc-check validation + sample docs)
    renderDocumentVerificationCard(bubble, view);

    // 4. Clean human-readable draft review & HMAC approval gate
    const draftTitle = view.draft.scheme_name || view.draft.policy_id;
    const card = el(bubble, 'div', '', 'inline-card');
    el(card, 'h4', `Application Draft Ready · ${draftTitle}`, 'scheme-group-title');
    renderDraftSummaryTable(card, view.draft);

    if (view.human_referral_reason) {
      el(card, 'div', `DIC Referral: ${view.human_referral_reason}`, 'notice notice-warn');
    }

    const actions = el(card, 'div', '', 'inline-actions');
    const approveBtn = el(actions, 'button', `Approve & Submit (${draftTitle.slice(0, 32)}${draftTitle.length > 32 ? '…' : ''})`, 'btn-primary');
    approveBtn.type = 'button';
    approveBtn.addEventListener('click', () => handleResume(view, 'approve', {}, `Approve and submit application for ${draftTitle}`));

    const rejectBtn = el(actions, 'button', 'Not now (Reject)', 'btn-reject');
    rejectBtn.type = 'button';
    rejectBtn.addEventListener('click', () => handleResume(view, 'reject', {}, 'Do not submit right now'));

    const editForm = el(card, 'form', '', 'edit-row');
    const invInput = buildFieldControl(
      editForm,
      'plant_machinery_investment_lakhs',
      view.draft.payload.plant_machinery_investment_lakhs ?? ''
    );
    const editBtn = el(editForm, 'button', 'Update Investment & Recheck', 'btn-secondary');
    editBtn.type = 'submit';
    editForm.addEventListener('submit', async event => {
      event.preventDefault();
      if (busy) return;
      const val = invInput.valueAsNumber;
      await handleResume(
        view,
        'edit',
        { plant_machinery_investment_lakhs: val },
        `Update machinery investment to ₹${val} lakhs and recheck eligibility`
      );
    });

    messageInput.placeholder = 'Type a scheme name to switch, "approve", "reject", or "edit investment to 45 lakhs"…';
  } else if (view.status === 'completed') {
    if (view.guardrail_blocked) {
      el(bubble, 'h3', 'Request Blocked by Security Guardrail');
      el(
        bubble,
        'div',
        view.final_response || view.guardrail_reason || 'Request blocked by security guardrails.',
        'notice notice-danger'
      );
    } else if (!verdicts.length && view.final_response) {
      el(bubble, 'p', view.final_response);
    } else if (view.mock_tracking_id) {
      const submittedScheme = eligible.find(v => v.policy_id === view.selected_policy_id) || eligible[0];
      const submittedName = submittedScheme ? (submittedScheme.scheme_name || submittedScheme.policy_id) : 'your selected scheme';
      el(bubble, 'h3', `Application submitted for ${submittedName}!`);
      el(bubble, 'div', `Mock Portal Tracking ID: ${view.mock_tracking_id}`, 'notice notice-ok');
      if (view.human_referral_reason) {
        el(bubble, 'div', `DIC Officer Note: ${view.human_referral_reason}`, 'notice notice-warn');
      }
      const otherEligible = eligible.filter(v => v.policy_id !== view.selected_policy_id);
      if (otherEligible.length) {
        el(bubble, 'p', 'You also qualify for these other schemes — click any to start an application using your saved profile:');
        const actions = el(bubble, 'div', '', 'inline-actions');
        for (const s of otherEligible) {
          const btn = el(actions, 'button', `Apply for ${s.scheme_name || s.policy_id}`, 'btn-secondary');
          btn.type = 'button';
          btn.addEventListener('click', () =>
            handleNewQuery(`I want to apply for ${s.scheme_name || s.policy_id}`, localeSelect.value, s.policy_id)
          );
        }
      }
      if (view.final_response) {
        const details = el(bubble, 'details', '', 'raw-summary');
        el(details, 'summary', 'View full clause-cited summary');
        el(details, 'div', view.final_response, 'response-text');
      }
    } else {
      const headline = eligible.length
        ? `No application was submitted — here is your eligibility summary (${eligible.length} eligible)`
        : 'None of the checked schemes matched your current profile';
      el(bubble, 'h3', headline);
      renderSchemeSection(bubble, 'Eligible Schemes', eligible, 'eligible', false);
      renderSchemeSection(bubble, 'Needs More Information', cantTell, 'cant_tell', false);
      renderSchemeSection(bubble, 'Not Eligible — Why', notEligible, 'not_eligible', false);
      if (view.human_referral_reason) {
        el(bubble, 'div', `DIC Officer Referral: ${view.human_referral_reason}`, 'notice notice-warn');
      }
      el(
        bubble,
        'p',
        'If anything changes (for example, "I got Udyam registered now" or "My unit is in Akola with 35 lakhs investment"), just tell me below — I will keep your existing profile and re-evaluate!'
      );
      if (view.final_response) {
        const details = el(bubble, 'details', '', 'raw-summary');
        el(details, 'summary', 'View full clause-cited summary');
        el(details, 'div', view.final_response, 'response-text');
      }
    }
    messageInput.placeholder = 'Update any detail (e.g. "I got Udyam registered now") or ask a follow-up…';
  } else {
    el(bubble, 'p', 'The run paused unexpectedly. Send a message or start a new chat to continue.');
  }

  scrollToBottom();
}

async function handleUploadDocs(view, docs, userEcho) {
  if (busy || !run || !docs || !docs.length) return;
  if (userEcho) addUserBubble(userEcho);
  const bubble = addAssistantBubble();
  const working = el(bubble, 'p', 'Sanitizing OCR text and running cross-document validation…');
  setBusy(true, 'Validating documents…');
  try {
    const nextView = await apiJson(`/api/runs/${run.run_id}/resume`, 'POST', {
      interrupt_id: view.interrupt_id,
      decision: 'upload_docs',
      fields: {},
      uploaded_documents: docs,
    });
    working.remove();
    renderViewIntoBubble(bubble, nextView);
  } catch (error) {
    working.remove();
    el(bubble, 'div', formatError(error.message), 'notice notice-danger');
  } finally {
    setBusy(false, '');
  }
}

async function handleSelectScheme(view, selectedPolicyId, userEcho) {
  if (busy || !run) return;
  if (userEcho) addUserBubble(userEcho);
  const bubble = addAssistantBubble();
  const working = el(bubble, 'p', 'Regenerating HMAC-signed draft for your selected scheme…');
  setBusy(true, 'Switching scheme…');
  try {
    const nextView = await apiJson(`/api/runs/${run.run_id}/resume`, 'POST', {
      interrupt_id: view.interrupt_id,
      decision: 'select_scheme',
      fields: {},
      selected_policy_id: selectedPolicyId,
    });
    working.remove();
    renderViewIntoBubble(bubble, nextView);
  } catch (error) {
    working.remove();
    el(bubble, 'div', formatError(error.message), 'notice notice-danger');
  } finally {
    setBusy(false, '');
  }
}

async function handleResume(view, decision, fields, userEcho) {
  if (busy || !run) return;
  if (userEcho) addUserBubble(userEcho);
  const bubble = addAssistantBubble();
  const working = el(bubble, 'p', 'Updating and checking rules…');
  setBusy(true, 'Resuming checkpoint…');
  try {
    const nextView = await apiJson(`/api/runs/${run.run_id}/resume`, 'POST', {
      interrupt_id: view.interrupt_id,
      decision,
      fields,
    });
    working.remove();
    renderViewIntoBubble(bubble, nextView);
  } catch (error) {
    working.remove();
    el(bubble, 'div', formatError(error.message), 'notice notice-danger');
  } finally {
    setBusy(false, '');
  }
}

async function handleNewQuery(text, locale, selectedPolicyId = null) {
  if (busy) return;
  addUserBubble(text);
  const bubble = addAssistantBubble();
  setBusy(true, 'Streaming agent response…');
  try {
    const data = await streamStartRun(text, locale, bubble, selectedPolicyId);
    run = { run_id: data.run_id, token: data.token };
    sessionStorage.setItem('saathi-run', JSON.stringify(run));
    forgetBtn.hidden = false;
    renderViewIntoBubble(bubble, data);
  } catch (error) {
    el(bubble, 'div', formatError(error.message), 'notice notice-danger');
  } finally {
    setBusy(false, '');
  }
}

const GREETING_OR_QA_RE = /^(?:hi|hello|hey|hii|namaste|namaskar|help|नमस्ते|नमस्कार)[!?. ]*$|^what\s+(?:is|are)\b|^explain\b|^tell\s+me\s+about\b|\b(?:all\s+(?:official\s+)?schemes?|list\s+(?:all\s+)?schemes?|show\s+(?:all\s+)?schemes?|available\s+schemes?)\b/i;

async function handleAssistantQA(text, locale) {
  addUserBubble(text);
  const bubble = addAssistantBubble();
  const working = el(bubble, 'p', 'Searching 189 official MSME & myScheme policies…');
  setBusy(true, 'Searching schemes…');
  try {
    const res = await fetch('/api/assistant', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text, locale }),
    });
    const data = await res.json();
    working.remove();
    if (!res.ok) throw new Error(data.code || 'request_failed');
    if (data.guardrail_blocked) {
      el(bubble, 'h3', 'Request Blocked by Security Guardrail');
      el(bubble, 'div', data.answer, 'notice notice-danger');
    } else {
      el(bubble, 'div', data.answer, 'response-text');
    }
  } catch (error) {
    working.remove();
    el(bubble, 'div', formatError(error.message), 'notice notice-danger');
  } finally {
    setBusy(false, '');
    scrollToBottom();
  }
}

async function handleComposerSubmit(text) {
  const trimmed = text.trim();
  if (!trimmed || busy) return;
  messageInput.value = '';
  messageInput.style.height = 'auto';

  // 0. Greetings or general "What is <scheme>?" Q&A (when not answering an active interrupt)
  if ((!currentView || currentView.status === 'completed') && GREETING_OR_QA_RE.test(trimmed)) {
    await handleAssistantQA(trimmed, localeSelect.value);
    return;
  }

  // 1. Paused at intake question: parse natural language into requested fields
  if (run && currentView && currentView.status === 'needs_input') {
    const parsed = parseFreeTextForFields(trimmed, currentView.fields || []);
    const missing = (currentView.fields || []).filter(f => parsed[f] === undefined);
    if (missing.length === 0) {
      await handleResume(currentView, null, parsed, trimmed);
      return;
    }
    addUserBubble(trimmed);
    const hint = addAssistantBubble();
    el(
      hint,
      'p',
      `I still need: ${missing.map(f => FIELD_LABELS[f] || f.replaceAll('_', ' ')).join(', ')}. Include them in your reply or fill the card above.`
    );
    return;
  }

  // 2. Paused at approval gate: support switching scheme, approve, reject, or edit via chat
  if (run && currentView && currentView.status === 'needs_approval') {
    const low = trimmed.toLowerCase();
    const matchedScheme = matchEligibleSchemeFromText(trimmed, currentView.verdicts);
    if (matchedScheme && matchedScheme.policy_id !== currentView.draft.policy_id) {
      await handleSelectScheme(currentView, matchedScheme.policy_id, trimmed);
      return;
    }
    if (/\b(approve|approved|confirm|submit|yes)\b|मंजूर|हाँ|होय/.test(low)) {
      await handleResume(currentView, 'approve', {}, trimmed);
      return;
    }
    if (/\b(reject|cancel|decline|no|skip)\b|नाकारा|नहीं|नाही/.test(low)) {
      await handleResume(currentView, 'reject', {}, trimmed);
      return;
    }
    if (/\b(edit|change|update|modify)\b/.test(low)) {
      const m = trimmed.match(/(\d+(?:\.\d+)?)/);
      if (m) {
        await handleResume(
          currentView,
          'edit',
          { plant_machinery_investment_lakhs: Number(m[1]) },
          trimmed
        );
        return;
      }
    }
  }

  // 3. Otherwise start a new turn carrying forward `rememberedProfile`!
  await handleNewQuery(trimmed, localeSelect.value);
}

composer.addEventListener('submit', event => {
  event.preventDefault();
  handleComposerSubmit(messageInput.value);
});

messageInput.addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault();
    handleComposerSubmit(messageInput.value);
  }
});

messageInput.addEventListener('input', () => {
  messageInput.style.height = 'auto';
  messageInput.style.height = `${Math.min(messageInput.scrollHeight, 144)}px`;
});

starterButtons.forEach(btn => {
  btn.addEventListener('click', () => {
    if (busy) return;
    const loc = btn.dataset.locale || 'en';
    localeSelect.value = loc;
    currentView = null;
    rememberedProfile = {};
    sessionStorage.removeItem('saathi-profile');
    updateProfileSidebar({});
    handleNewQuery(btn.dataset.prompt || '', loc);
  });
});

newChatBtn.addEventListener('click', () => {
  if (busy) return;
  run = null;
  currentView = null;
  rememberedProfile = {};
  sessionStorage.removeItem('saathi-run');
  sessionStorage.removeItem('saathi-profile');
  forgetBtn.hidden = true;
  sessionMetaEl.textContent = 'Ready · Live LangGraph SSE streaming enabled';
  messageInput.placeholder = 'Describe your MSME unit, answer a question, or type approve / reject...';
  updatePlanSidebar(null);
  updateProfileSidebar({});
  messagesEl.replaceChildren();
  addWelcomeMessage();
});

forgetBtn.addEventListener('click', async () => {
  if (!run || busy) return;
  if (!window.confirm('Permanently delete this session, checkpoints, and stored memory?')) return;
  setBusy(true, 'Deleting session & memory…');
  try {
    await apiJson(`/api/runs/${run.run_id}`, 'DELETE');
    run = null;
    currentView = null;
    rememberedProfile = {};
    sessionStorage.removeItem('saathi-run');
    sessionStorage.removeItem('saathi-profile');
    forgetBtn.hidden = true;
    updatePlanSidebar(null);
    updateProfileSidebar({});
    sessionMetaEl.textContent = 'Session deleted · Ready';
    const bubble = addAssistantBubble();
    el(bubble, 'div', 'All session checkpoints, mock submissions, and stored enterprise memory have been permanently deleted.', 'notice notice-ok');
  } catch (error) {
    const bubble = addAssistantBubble();
    el(bubble, 'div', formatError(error.message), 'notice notice-danger');
  } finally {
    setBusy(false, '');
  }
});

// Initialize workspace & restore any active session + remembered profile
addWelcomeMessage();
const savedProfile = sessionStorage.getItem('saathi-profile');
if (savedProfile) {
  try {
    rememberedProfile = JSON.parse(savedProfile) || {};
    updateProfileSidebar(rememberedProfile);
  } catch (_) {
    sessionStorage.removeItem('saathi-profile');
  }
}
const saved = sessionStorage.getItem('saathi-run');
if (saved) {
  try {
    run = JSON.parse(saved);
    forgetBtn.hidden = false;
    setBusy(true, 'Restoring previous session…');
    apiJson(`/api/runs/${run.run_id}`, 'GET')
      .then(view => {
        const bubble = addAssistantBubble();
        renderViewIntoBubble(bubble, view);
      })
      .catch(() => {
        run = null;
        sessionStorage.removeItem('saathi-run');
        forgetBtn.hidden = true;
      })
      .finally(() => setBusy(false, ''));
  } catch (_) {
    sessionStorage.removeItem('saathi-run');
  }
}
