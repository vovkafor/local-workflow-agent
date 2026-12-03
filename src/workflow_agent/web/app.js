const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let current = null, tab = 'plan', busy = false;
const labels = {awaiting_plan:'Plan needs review',preparing:'Preparing changes',awaiting_changes:'Changes need review',executing:'Applying changes',completed:'Verified complete',blocked:'Needs attention',failed:'Could not plan',rejected:'Rejected',planning:'Planning'};
const examples = {
  requests:'Review all service requests. Check the service type and postcode, then prepare status updates and response drafts for my approval.',
  catalog:'Review all catalog products. Normalize whitespace in titles and prepare description drafts. Flag missing descriptions for clarification.'
};
async function api(path, body) {
  const options = body === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json','X-Workflow-Client':'operator-console'},body:JSON.stringify(body)};
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || JSON.stringify(data.detail) || 'Request failed');
  return data;
}
function notice(text, error=false) {$('notice').textContent=text;$('notice').className=error?'error':'';$('notice').hidden=!text;}
async function operate(fn, message) {
  if (busy) return;
  busy=true;$('create').disabled=true;notice(message);$('stage').classList.add('loading');
  const started=Date.now()/1000;
  const polling=setInterval(async()=>{try{if(current)await loadRun(current.id);else{const runs=await api('/api/runs');const newest=runs.find(r=>r.created_at>=started);if(newest)await loadRun(newest.id);}}catch(_){}},1200);
  try {current=await fn();await loadRun(current.id);await history();notice(current.error || (current.stage==='completed'?'Completed. The website state and durable receipts match the approved changes.':'Ready for your review.'),!!current.error);}
  catch(error) {notice(error.message,true);}
  finally {clearInterval(polling);busy=false;$('create').disabled=false;$('stage').classList.remove('loading');renderInspector();}
}
async function history() {
  const runs=await api('/api/runs');
  $('history').innerHTML=runs.length?runs.map(r=>`<button class="history-item ${current?.id===r.id?'selected':''}" data-run="${esc(r.id)}"><strong>${esc(r.task.length>55?r.task.slice(0,55)+'…':r.task)}</strong><small>${esc(labels[r.stage]||r.stage)} · ${r.mode==='local'?'local models':'fixture'}</small></button>`).join(''):'<p class="sidebar-empty">Your runs will appear here.</p>';
  document.querySelectorAll('[data-run]').forEach(el=>el.onclick=()=>{if(!busy)loadRun(el.dataset.run).catch(e=>notice(e.message,true));});
}
async function loadRun(id) {current=await api('/api/runs/'+id);render();}
function render() {
  $('run-title').textContent=current?`${current.plan?.workflow==='catalog'?'Catalog review':'Service request review'}`:'Your execution workspace';
  $('run-subtitle').textContent=current?`${current.id} · ${current.mode==='local'?'Live local inference':'Deterministic fixture · no LLM'} · ${current.transport}`:'The plan and proposed changes will appear here.';
  $('stage').textContent=current?(labels[current.stage]||current.stage):'Ready for a task';
  $('stage').className='tag'+(current&&['blocked','failed'].includes(current.stage)?' error':current&&current.stage.startsWith('awaiting')?' warn':'');
  const events=current?.events||[];
  $('metric-steps').textContent=current?`${Object.keys(current.nodes).length} / ${current.plan?.nodes.length||0}`:'—';
  $('metric-records').textContent=current?current.verification.length:'—';
  $('metric-calls').textContent=current?events.filter(e=>e.kind==='model_call').length:'—';
  $('metric-recovery').textContent=current?new Set(events.filter(e=>e.kind==='reconciled').map(e=>e.data.operation_id)).size:'—';
  $('change-count').textContent=current?.proposals.length||0;$('export').disabled=!current;
  renderCanvas();renderInspector();
}
function renderCanvas() {
  if(!current?.plan) {$('canvas').innerHTML=`<div class="empty-state"><div class="empty-icon">◇ ─ ◇ ─ ◇</div><h3>A clear path from task to result.</h3><p>Create a plan to see each record’s steps, dependencies and review points.</p></div>`;return;}
  const kind=current.plan.workflow;
  if(tab==='plan') {
    const ids=[...new Set(current.plan.nodes.map(n=>n.record_id))];
    $('canvas').innerHTML=ids.map(id=>`<div class="branch"><div class="branch-label"><a href="/site/${kind}/${esc(id)}" target="_blank" rel="noopener">${esc(id)}</a><span>Independent record branch</span></div><div class="node-chain">${current.plan.nodes.filter(n=>n.record_id===id).map((n,i)=>`${i?'<div class="connector"></div>':''}<div class="node ${current.nodes[n.id]?'done':''}"><b>${({observe:'Read site',extract:kind==='catalog'?'Normalize':'Extract',propose:'Propose',write:'Apply',verify:'Verify'})[n.tool]}</b><small>${current.nodes[n.id]?'Completed':n.tool==='write'?'Approval gate':n.tool==='extract'&&kind==='requests'?'Model task':'Pending'}</small></div>`).join('')}</div></div>`).join('')+'<div class="dag-legend"><span>Dependencies validated before execution</span><span>Writes require exact-change approval</span></div>';
  } else if(tab==='changes') {
    $('canvas').innerHTML=current.proposals.length?current.proposals.map(p=>`<article class="diff-card"><div class="diff-head"><a href="/site/${kind}/${esc(p.record_id)}" target="_blank" rel="noopener">${esc(p.record_id)}</a><span class="tag outline">Expected version ${p.expected_version}</span></div>${Object.entries(p.changes).map(([key,value])=>`<div class="diff-field"><strong>${esc(key)}</strong><div class="diff-before">${esc(p.before[key])||'(empty)'}</div><div class="diff-after">${esc(value)}</div></div>`).join('')}<details class="evidence"><summary>Source evidence & extracted fields</summary><p>${esc(p.evidence.source_text)||'No description supplied.'}</p><pre>${esc(JSON.stringify(p.evidence.extracted,null,2))}</pre><span>Policy: ${esc(p.evidence.policy)}</span></details></article>`).join(''):'<div class="empty-state"><h3>Review the plan first.</h3><p>After approval, the agent will read the site and prepare exact changes.</p></div>';
  } else if(tab==='trace') {
    $('canvas').innerHTML=(current.events||[]).map(e=>`<article class="event-card"><div class="event-head"><strong class="${e.kind==='model_call'?'event-role':''}">${esc(e.kind.replaceAll('_',' '))}${e.data.role?' · '+esc(e.data.role):''}</strong><time>${new Date(e.time*1000).toLocaleTimeString()}</time></div><pre>${esc(JSON.stringify(e.data,null,2))}</pre></article>`).join('')||'<p class="muted">No events recorded.</p>';
  } else {
    $('canvas').innerHTML=current.verification.length?current.verification.map(v=>`<article class="result-card"><div class="result-badge">✓ INDEPENDENT STATE CHECK PASSED</div><h3>${esc(v.record_id)}</h3><p>Record version ${v.version}. Approved fields match the website.</p><p>Saved once with a durable operation receipt.</p><a class="text-link" href="/site/${kind}/${esc(v.record_id)}" target="_blank" rel="noopener">Inspect record on website</a><details class="evidence"><summary>Verification evidence</summary><pre>${esc(JSON.stringify(v,null,2))}</pre></details></article>`).join(''):'<div class="empty-state"><h3>Completion needs proof.</h3><p>Verified results appear after the approved changes are applied and independently checked.</p></div>';
  }
}
function renderInspector() {
  let content;
  if(!current) content='<span class="eyebrow">YOU STAY IN CONTROL</span><h3>Two review points.</h3><p>First, approve the execution plan. Then, review the exact changes before anything is saved.</p><hr><h3>Built to recover.</h3><p>Each write has a durable identity. After an interruption, the agent checks what happened before continuing.</p>';
  else if(current.stage==='awaiting_plan') content=`<span class="eyebrow">PLAN REVIEW</span><h3>Does this scope look right?</h3><p>${esc(current.intent?.reason)}</p><p>${new Set(current.plan.nodes.map(n=>n.record_id)).size} records · ${current.plan.nodes.length} steps. Approval allows reading and preparing proposals. It does not authorize writes.</p><button class="primary" id="approve">Approve plan</button><button class="secondary" id="reject">Reject plan</button><hr><span class="muted">Plan fingerprint</span><code>${esc(current.plan_hash)}</code>`;
  else if(current.stage==='awaiting_changes') content=`<span class="eyebrow">CHANGE REVIEW</span><h3>Review before saving.</h3><p>${current.proposals.length} records have proposed updates. Review every before/after value in Proposed changes.</p><p>Your approval applies to this exact diff and these record versions.</p><button class="primary" id="approve">Approve ${current.proposals.length} changes</button><button class="secondary" id="reject">Reject changes</button><hr><span class="muted">Change fingerprint</span><code>${esc(current.proposal_hash)}</code>`;
  else if(current.stage==='completed') content=`<span class="eyebrow">WORK VERIFIED</span><h3>Done, with evidence.</h3><p>${current.verification.length} records match the approved changes. Open Verified results to inspect the records and receipts.</p><p>${(current.events||[]).some(e=>e.kind==='reconciled')?'This run recovered a previously committed write. No second mutation was needed.':'No recovery was needed for this run.'}</p><hr><span class="muted">Inference mode</span><p>${current.mode==='local'?'Real local models were used.':'Deterministic fixture. These results test the runtime, not model quality.'}</p>`;
  else if(current.stage==='rejected') content='<span class="eyebrow">RUN REJECTED</span><h3>Stopped by your decision.</h3><p>No further work will run. Create a new plan to change the scope.</p>';
  else content=`<span class="eyebrow">RUN STATUS</span><h3>${esc(labels[current.stage]||current.stage)}</h3><p>${esc(current.error||'Work is in progress. Refresh to inspect the latest saved state.')}</p>${current.stage==='blocked'?'<button class="secondary" id="resume">Resume saved work</button>':''}<hr><p>An uncertain write is checked against the site’s receipt before any retry.</p>`;
  $('inspector').innerHTML=content;
  if($('approve'))$('approve').onclick=()=>decide(true);
  if($('reject'))$('reject').onclick=()=>decide(false);
  if($('resume'))$('resume').onclick=()=>operate(()=>api(`/api/runs/${current.id}/advance`,null),'Resuming from saved state…');
  $('inspector').querySelectorAll('button').forEach(b=>b.disabled=busy);
}
function decide(approved) {
  const digest=current.stage==='awaiting_plan'?current.plan_hash:current.proposal_hash;
  operate(()=>api(`/api/runs/${current.id}/advance`,{approved,digest}),approved?'Running approved work. This can take a moment with local models…':'Rejecting this proposal…');
}
$('create').onclick=()=>{current=null;tab='plan';setTab();operate(()=>api('/api/runs',{task:$('task').value,mode:$('mode').value,transport:'playwright'}),'Reading the website and creating a plan…');};
$('mode').onchange=()=>{$('mode-note').textContent=$('mode').value==='local'?'Live inference: local planner and extractor. Model weights must be installed; errors will stop the run.':'Fixture mode tests orchestration with deterministic responses. It does not run an LLM.';};
function setTab(){document.querySelectorAll('[data-tab]').forEach(b=>b.setAttribute('aria-selected',b.dataset.tab===tab?'true':'false'));renderCanvas();}
document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{tab=b.dataset.tab;setTab();});
for(const kind of ['requests','catalog'])$(`example-${kind}`).onclick=()=>{$('task').value=examples[kind];document.querySelectorAll('.chip').forEach(b=>b.classList.remove('selected'));$(`example-${kind}`).classList.add('selected');};
$('refresh').onclick=()=>{history().catch(e=>notice(e.message,true));if(current)loadRun(current.id).catch(e=>notice(e.message,true));};
$('export').onclick=()=>{if(!current)return;const url=URL.createObjectURL(new Blob([JSON.stringify(current,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download=`run-${current.id}.json`;a.click();URL.revokeObjectURL(url);};
render();history().catch(e=>notice(e.message,true));
api('/api/health').then(h=>{$('mode').value=h.default_mode;$('mode').onchange();}).catch(e=>notice(e.message,true));
