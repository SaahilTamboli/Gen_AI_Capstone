const start = document.querySelector('#start');
const result = document.querySelector('#result');
const status = document.querySelector('#status');
const forget = document.querySelector('#forget');
let run = null;
let busy = false;

function add(parent, tag, content) {
  const element = document.createElement(tag);
  element.textContent = content;
  parent.append(element);
  return element;
}

function button(parent, label, callback, secondary = false) {
  const control = add(parent, 'button', label);
  control.type = 'button';
  if (secondary) control.className = 'secondary';
  control.addEventListener('click', callback);
}

async function request(path, method, body) {
  const headers = {};
  if (run) headers.Authorization = `Bearer ${run.token}`;
  if (body) headers['Content-Type'] = 'application/json';
  const response = await fetch(path, { method, headers, body: body && JSON.stringify(body) });
  const data = await response.json();
  if (!response.ok) throw new Error(data.code || 'request_failed');
  return data;
}

async function perform(action) {
  if (busy) return;
  busy = true;
  status.textContent = 'Working…';
  document.querySelectorAll('button').forEach(control => control.disabled = true);
  try {
    await action();
    status.textContent = '';
  } catch (error) {
    const messages = {
      stale_interrupt: 'This step has already changed. Refresh the current step or start a new run.',
      review_expired: 'This review expired. Delete the run and start again.',
      review_key_changed: 'This review was signed by an earlier server instance. Start a new run.',
      invalid_profile_fields: 'Check that the requested fields are filled in correctly.',
    };
    status.textContent = messages[error.message] || 'The request failed. Please try again.';
  } finally {
    busy = false;
    document.querySelectorAll('button').forEach(control => control.disabled = false);
  }
}

function field(form, name, settings = {}) {
  const label = add(form, 'label', name.replaceAll('_', ' '));
  const control = document.createElement(settings.options ? 'select' : 'input');
  control.name = name;
  control.required = true;
  if (settings.options) {
    for (const value of settings.options) {
      const item = add(control, 'option', value || 'Select…');
      item.value = value;
    }
  } else {
    control.type = settings.type || 'text';
    if (control.type === 'number') {
      control.min = '0';
      control.step = 'any';
    }
  }
  if (settings.value !== undefined) control.value = settings.value;
  label.append(control);
  return control;
}

function resume(view, decision, fields = {}) {
  return perform(async () => {
    const data = await request(`/api/runs/${run.run_id}/resume`, 'POST',
      { interrupt_id: view.interrupt_id, decision, fields });
    render(data);
  });
}

function render(view) {
  result.replaceChildren();
  if (view.plan && Array.isArray(view.plan.steps)) {
    const summary = view.plan.steps.map(s => `${s.stage}:${s.status}`).join(' → ');
    add(result, 'p', `Plan v${view.plan.version} (replans: ${view.plan.replans}) · ${summary}`);
  }
  if (view.status === 'needs_input') {
    add(result, 'h2', 'Eligibility questions');
    if (view.question) add(result, 'p', view.question);
    const form = add(result, 'form', '');
    const controls = view.fields.map(name => field(form, name, {
      udyam_registered: {options: ['', 'Yes', 'No']},
      solar_upgrade_requested: {options: ['', 'Yes', 'No']},
      enterprise_scale: {options: ['', 'micro', 'small', 'medium']},
      project_type: {options: ['', 'greenfield', 'expansion']},
      taluka_zone: {options: ['', 'A', 'B', 'C', 'D', 'D+']},
      plant_machinery_investment_lakhs: {type: 'number'},
      annual_turnover_lakhs: {type: 'number'},
      commercial_production_date: {type: 'date'},
    }[name]));
    add(form, 'button', 'Continue');
    form.addEventListener('submit', event => {
      event.preventDefault();
      const boolFields = new Set(['udyam_registered', 'solar_upgrade_requested']);
      const numFields = new Set(['plant_machinery_investment_lakhs', 'annual_turnover_lakhs']);
      const values = Object.fromEntries(controls.map(input => [input.name,
        boolFields.has(input.name) ? input.value === 'Yes'
          : numFields.has(input.name) ? Number(input.value)
          : input.value]));
      resume(view, null, values);
    });
  } else if (view.status === 'needs_approval') {
    add(result, 'h2', 'Review mock application');
    add(result, 'p', `Revision ${view.draft.revision} · ${view.draft.policy_id}`);
    add(result, 'pre', JSON.stringify(view.draft.payload, null, 2));
    if (view.missing_documents.length) {
      add(result, 'p', `Demo checklist still missing: ${view.missing_documents.join(', ')}`);
    }
    if (view.mismatches && view.mismatches.length) {
      add(result, 'p', `Document mismatches flagged (${view.mismatches.length}) — DIC review recommended.`);
    }
    if (view.human_referral_reason) {
      add(result, 'p', `DIC Referral: ${view.human_referral_reason}`);
    }
    button(result, 'Approve mock submission', () => resume(view, 'approve'));
    button(result, 'Reject', () => resume(view, 'reject'), true);
    const form = add(result, 'form', '');
    const investment = field(form, 'plant_machinery_investment_lakhs', {
      type: 'number', value: view.draft.payload.plant_machinery_investment_lakhs ?? '',
    });
    add(form, 'button', 'Edit investment and recheck').className = 'secondary';
    form.addEventListener('submit', event => {
      event.preventDefault();
      resume(view, 'edit', {plant_machinery_investment_lakhs: investment.valueAsNumber});
    });
  } else if (view.status === 'completed') {
    add(result, 'h2', 'Demo results');
    if (view.guardrail_blocked) {
      add(result, 'p', view.final_response || view.guardrail_reason || 'Request blocked by security guardrails.');
      return;
    }
    const list = add(result, 'ul', '');
    for (const verdict of view.verdicts) {
      add(list, 'li', `${verdict.policy_id} · ${verdict.verdict} · demo clause ${verdict.demo_clause}`);
    }
    if (view.human_referral_reason) {
      add(result, 'p', `DIC Referral: ${view.human_referral_reason}`);
    }
    add(result, 'p', view.mock_tracking_id
      ? `Mock portal tracking ID: ${view.mock_tracking_id}`
      : 'No mock submission was recorded.');
    if (view.final_response) {
      add(result, 'pre', view.final_response);
    }
  } else {
    add(result, 'p', 'The run stopped before reaching the next review step. Delete it and start again.');
  }
}

start.addEventListener('submit', event => {
  event.preventDefault();
  perform(async () => {
    const locale = start.locale ? start.locale.value : 'en';
    const data = await request('/api/runs', 'POST', {message: start.message.value, locale});
    run = {run_id: data.run_id, token: data.token};
    sessionStorage.setItem('saathi-run', JSON.stringify(run));
    start.hidden = true;
    forget.hidden = false;
    render(data);
  });
});

forget.addEventListener('click', () => {
  if (!window.confirm('Delete this run and its saved mock application?')) return;
  perform(async () => {
    await request(`/api/runs/${run.run_id}`, 'DELETE');
    run = null;
    sessionStorage.removeItem('saathi-run');
    result.replaceChildren();
    forget.hidden = true;
    start.hidden = false;
  });
});

const saved = sessionStorage.getItem('saathi-run');
if (saved) {
  run = JSON.parse(saved);
  start.hidden = true;
  forget.hidden = false;
  perform(async () => {
    render(await request(`/api/runs/${run.run_id}`, 'GET'));
  });
}
