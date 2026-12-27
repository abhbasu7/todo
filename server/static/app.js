var disclaimerAcceptedAt=null;
(function(){
  var gate=document.getElementById('disclaimerGate');
  function accepted(){
    try{ if(document.cookie.split('; ').indexOf('todo_disclaimer_ok=1')>=0) return true; }catch(e){}
    try{ return localStorage.getItem('todo_disclaimer_ok')==='1'; }catch(e){ return false; }
  }
  try{ disclaimerAcceptedAt=localStorage.getItem('todo_disclaimer_at'); }catch(e){}
  if(accepted()){ gate.hidden=true; return; }
  document.getElementById('disclaimerOk').addEventListener('click',function(){
    disclaimerAcceptedAt=new Date().toISOString();
    try{ localStorage.setItem('todo_disclaimer_ok','1'); localStorage.setItem('todo_disclaimer_at',disclaimerAcceptedAt); }catch(e){}
    try{ document.cookie='todo_disclaimer_ok=1; path=/; max-age=31536000; SameSite=Lax'; }catch(e){}
    gate.hidden=true;
    document.dispatchEvent(new CustomEvent('todowiz:disclaimer'));
  });
})();

// ---- TodoWiz V4 data layer (E2): the API is the source of truth.
// localStorage now holds only a mirror of the user_settings subset
// (dark, viewMode, projectScope, listW, collapses) for first paint.
const SETTINGS_KEY='todowiz-settings';
const SETTING_KEYS=['dark','viewMode','projectScope','listW','detailCollapsed','controlsCollapsed'];
let state={tasks:[], projects:[], dark:false};
Object.assign(state, loadLocalSettings());
let selectedId=null, filter='all', query='', sortMode='manual';
let meUser=null, csrfToken=null;
let offlineMode=false, snapshotServed=false;

function loadLocalSettings(){
  try{
    const raw=localStorage.getItem(SETTINGS_KEY);
    if(raw){ const p=JSON.parse(raw); if(p&&typeof p==='object') return pickSettings(p); }
    const legacy=localStorage.getItem('todo-v2'); // settings-only carry-over from the E1 fork
    if(legacy){ const p=JSON.parse(legacy); if(p&&typeof p==='object') return pickSettings(p); }
  }catch(e){}
  return {};
}
function pickSettings(p){ const o={}; SETTING_KEYS.forEach(k=>{ if(p[k]!==undefined) o[k]=p[k]; }); return o; }
function settingsSubset(){
  const o=pickSettings(state);
  if(disclaimerAcceptedAt) o.disclaimerAcceptedAt=disclaimerAcceptedAt;
  return o;
}
function saveLocalSettings(){ try{ localStorage.setItem(SETTINGS_KEY, JSON.stringify(settingsSubset())); }catch(e){} }
function save(){ saveLocalSettings(); scheduleSync(); putSettings(); }
function uid(){ return Date.now().toString(36)+Math.random().toString(36).slice(2,7); }
function esc(s){ const d=document.createElement('div'); d.textContent=s||''; return d.innerHTML; }
function selected(){ return state.tasks.find(t=>t.id===selectedId)||null; }
function projectName(id){ const p=(state.projects||[]).find(p=>p.id===id); return p?p.name:'Inbox'; }
function projectScope(){ return state.projectScope||'all'; }
function todayStr(){ const d=new Date(); return d.toISOString().slice(0,10); }
function dueClass(t){ if(!t.due||t.done) return 'due'; if(t.due<todayStr()) return 'due overdue'; if(t.due===todayStr()) return 'due today'; return 'due'; }
function dueLabel(t){ if(t.due<todayStr()&&!t.done) return '⚠ '+t.due; if(t.due===todayStr()) return 'Today'; return t.due; }
function normalize(t){ t.subtasks=t.subtasks||[]; t.notes=t.notes||''; t.due=t.due||''; t.priority=t.priority||'med'; t.pinned=!!t.pinned; t.urgent=!!t.urgent; t.projectId=t.projectId||null; t.subtasks.forEach(s=>{ s.done=!!s.done; s.priority=s.priority||'med'; }); }

// ---- API client ----
function apiError(status, body){ const e=new Error((body&&body.error)||('http_'+status)); e.status=status; e.code=(body&&body.error)||null; e.body=body||null; return e; }
async function api(path, method, body){
  const init={method:method||'GET', headers:{}, credentials:'same-origin'};
  if(init.method!=='GET' && csrfToken) init.headers['X-CSRF-Token']=csrfToken;
  if(body!==undefined){ init.headers['Content-Type']='application/json'; init.body=JSON.stringify(body); }
  let res;
  try{ res=await fetch(path, init); }
  catch(netErr){ throw apiError(0, {error:'network'}); }
  let data=null; const txt=await res.text(); if(txt){ try{ data=JSON.parse(txt); }catch(e){} }
  if(!res.ok) throw apiError(res.status, data);
  if(res.headers.get('x-todowiz-snapshot')) snapshotServed=true;
  return data;
}

// ---- Row mapping (API shape <-> V3 in-memory shape) ----
function projectFromApi(r){ return {id:r.id, name:r.name, position:r.position||0}; }
function subtaskFromApi(r){ return {id:r.id, title:r.title, done:!!r.done, priority:r.priority||'med', position:r.position||0}; }
function taskFromApi(r){
  const t={ id:r.id, title:r.title, done:!!r.done,
    createdAt:r.created_at?Date.parse(r.created_at):Date.now(),
    subtasks:Array.isArray(r.subtasks)?r.subtasks.map(subtaskFromApi):[],
    subtasksLoaded:Array.isArray(r.subtasks),
    notes:r.notes||'', due:r.due||'', priority:r.priority||'med',
    pinned:!!r.pinned, pinSeq:r.pin_seq||0, urgent:!!r.urgent,
    projectId:r.project_id||null, position:r.position||0, version:r.version||1,
    doneAt:r.done_at||null };
  t.subtasks.sort((a,b)=>(a.position||0)-(b.position||0));
  normalize(t);
  return t;
}
function taskBody(t){ return {title:t.title, notes:t.notes||'', due:t.due||null, priority:t.priority, pinned:!!t.pinned, urgent:!!t.urgent, done:!!t.done, project_id:t.projectId||null}; }
function taskProjFromApi(r){ return {title:r.title, notes:r.notes||'', due:r.due||null, priority:r.priority||'med', pinned:!!r.pinned, urgent:!!r.urgent, done:!!r.done, project_id:r.project_id||null, version:r.version||1, position:r.position||0}; }
function taskProjFromLocal(t){ return {title:t.title, notes:t.notes||'', due:t.due||null, priority:t.priority, pinned:!!t.pinned, urgent:!!t.urgent, done:!!t.done, project_id:t.projectId||null, version:t.version||1, position:t.position||0}; }
function subtaskProjFromApi(r){ return {task_id:r.task_id, title:r.title, done:!!r.done, priority:r.priority||'med', position:r.position||0}; }
function projectProjFromApi(r){ return {name:r.name, position:r.position||0}; }

// ---- Shadows: last known server state, diffed against local state
// on every save(). Failed calls leave the shadow stale, so the next
// save() retries the same change.
const shadow={ projects:new Map(), tasks:new Map(), subtasks:new Map(), taskOrder:[], subOrder:new Map() };

// ---- Settings sync (GET/PUT /api/settings; lands next wave —
// failures are guarded and a 404 disables it for the session) ----
let settingsMissing=false, settingsTimer=null;
async function pullSettings(){
  if(settingsMissing) return;
  try{
    const data=await api('/api/settings');
    const s=(data&&data.settings)?data.settings:data;
    if(s&&typeof s==='object'){
      SETTING_KEYS.forEach(k=>{ if(s[k]!==undefined) state[k]=s[k]; });
      if(s.disclaimerAcceptedAt) disclaimerAcceptedAt=s.disclaimerAcceptedAt;
      if(state.projectScope && state.projectScope!=='all' && state.projectScope!=='inbox' && !state.projects.find(p=>p.id===state.projectScope)) state.projectScope='all';
      saveLocalSettings();
    }
  }catch(e){ if(e.status===404) settingsMissing=true; }
}
function putSettings(){
  if(!meUser || offlineMode || settingsMissing) return;
  clearTimeout(settingsTimer);
  settingsTimer=setTimeout(async()=>{
    try{ await api('/api/settings','PUT', settingsSubset()); }
    catch(e){ if(e.status===404) settingsMissing=true; }
  },400);
}
document.addEventListener('todowiz:disclaimer', ()=>putSettings());

// ---- Sync engine: creates -> updates -> reorders -> deletes ----
let syncRunning=false, syncDirty=false;
function scheduleSync(){
  if(!meUser || offlineMode) return;
  if(syncRunning){ syncDirty=true; return; }
  syncRunning=true;
  (async()=>{
    try{ do{ syncDirty=false; await flushSync(); }while(syncDirty); }
    catch(e){ console.error('sync', e); }
    finally{ syncRunning=false; }
  })();
}
function remapProjectId(oldId, newId){
  const p=state.projects.find(x=>x.id===oldId); if(p) p.id=newId;
  state.tasks.forEach(t=>{ if(t.projectId===oldId) t.projectId=newId; });
  if(state.projectScope===oldId){ state.projectScope=newId; saveLocalSettings(); }
}
function remapTaskId(oldId, newId){
  const t=state.tasks.find(x=>x.id===oldId); if(t) t.id=newId;
  if(selectedId===oldId) selectedId=newId;
}
async function flushSync(){
  if(!meUser) return;
  // Projects: create + rename
  for(const p of [...state.projects]){
    const sh=shadow.projects.get(p.id);
    if(!sh){
      try{
        const row=await api('/api/projects','POST',{name:p.name});
        shadow.projects.set(row.id, projectProjFromApi(row));
        remapProjectId(p.id, row.id);
        const np=state.projects.find(x=>x.id===row.id); if(np) np.position=row.position||0;
      }catch(e){ console.error('project create failed', e); }
    } else if(sh.name!==p.name){
      try{ const row=await api('/api/projects/'+p.id,'PATCH',{name:p.name}); shadow.projects.set(p.id, projectProjFromApi(row)); }
      catch(e){ console.error('project update failed', e); }
    }
  }
  // Tasks: create
  for(const t of [...state.tasks]){
    if(shadow.tasks.has(t.id)) continue;
    try{
      const row=await api('/api/tasks','POST', taskBody(t));
      remapTaskId(t.id, row.id);
      const nt=state.tasks.find(x=>x.id===row.id);
      if(nt){ nt.version=row.version||1; nt.position=row.position||0; }
      shadow.tasks.set(row.id, taskProjFromApi(row));
    }catch(e){ console.error('task create failed', e); }
  }
  // Tasks: update (field diff against the shadow, base version sent)
  for(const t of state.tasks){
    const sh=shadow.tasks.get(t.id); if(!sh) continue;
    const cur=taskProjFromLocal(t), changed={};
    ['title','notes','due','priority','pinned','urgent','done','project_id'].forEach(k=>{ if(cur[k]!==sh[k]) changed[k]=cur[k]; });
    if(!Object.keys(changed).length) continue;
    try{
      const row=await api('/api/tasks/'+t.id,'PATCH', Object.assign({}, changed, {version:sh.version}));
      shadow.tasks.set(t.id, taskProjFromApi(row)); t.version=row.version||t.version; t.position=row.position||0;
    }catch(e){
      if(e.status===409 && e.code==='version_conflict') await resolveTaskConflict(t, e);
      else console.error('task update failed', e);
    }
  }
  // Tasks: reorder (one ordered id list per drag, per DES-22)
  const orderNow=state.tasks.filter(t=>shadow.tasks.has(t.id)).map(t=>t.id);
  if(orderNow.join()!==shadow.taskOrder.join()){
    try{
      await api('/api/tasks/reorder','POST',{ids:orderNow, task_ids:orderNow});
      shadow.taskOrder=orderNow;
      state.tasks.forEach((t,i)=>{ const sh=shadow.tasks.get(t.id); if(sh) sh.position=i*1024; if(shadow.tasks.has(t.id)) t.position=i*1024; });
    }catch(e){ console.error('task reorder failed', e); }
  }
  // Subtasks: create, update, reorder, delete (per parent task)
  for(const t of state.tasks){
    if(!shadow.tasks.has(t.id)) continue;
    for(const s of [...t.subtasks]){
      if(shadow.subtasks.has(s.id)) continue;
      try{
        const row=await api('/api/tasks/'+t.id+'/subtasks','POST',{title:s.title, done:!!s.done, priority:s.priority||'med'});
        const ns=t.subtasks.find(x=>x.id===s.id); if(ns) ns.id=row.id;
        shadow.subtasks.set(row.id, subtaskProjFromApi(row));
      }catch(e){ console.error('subtask create failed', e); }
    }
    for(const s of t.subtasks){
      const sh=shadow.subtasks.get(s.id); if(!sh || sh.task_id!==t.id) continue;
      const changed={};
      if(s.title!==sh.title) changed.title=s.title;
      if(!!s.done!==sh.done) changed.done=!!s.done;
      if((s.priority||'med')!==sh.priority) changed.priority=s.priority||'med';
      if(!Object.keys(changed).length) continue;
      try{ const row=await api('/api/subtasks/'+s.id,'PATCH',changed); shadow.subtasks.set(s.id, subtaskProjFromApi(row)); }
      catch(e){ console.error('subtask update failed', e); }
    }
    const subOrderNow=t.subtasks.filter(s=>shadow.subtasks.has(s.id)).map(s=>s.id);
    const subOrderShadow=shadow.subOrder.get(t.id)||[];
    if(subOrderNow.join()!==subOrderShadow.join()){
      try{ await api('/api/tasks/reorder','POST',{task_id:t.id, ids:subOrderNow, subtask_ids:subOrderNow}); shadow.subOrder.set(t.id, subOrderNow); }
      catch(e){ console.error('subtask reorder failed', e); }
    }
    for(const [sid, sh] of [...shadow.subtasks]){
      if(sh.task_id!==t.id) continue;
      if(t.subtasks.find(s=>s.id===sid)) continue;
      try{ await api('/api/subtasks/'+sid,'DELETE'); }catch(e){ console.error('subtask delete failed', e); }
      shadow.subtasks.delete(sid);
    }
  }
  // Tasks: delete (soft — server moves them to Trash)
  for(const [tid] of [...shadow.tasks]){
    if(state.tasks.find(t=>t.id===tid)) continue;
    try{ await api('/api/tasks/'+tid,'DELETE'); }catch(e){ console.error('task delete failed', e); }
    shadow.tasks.delete(tid); shadow.subOrder.delete(tid);
    for(const [sid, sh] of [...shadow.subtasks]) if(sh.task_id===tid) shadow.subtasks.delete(sid);
  }
  // Projects: delete (soft; the server rehomes live tasks to Inbox)
  for(const [pid] of [...shadow.projects]){
    if(state.projects.find(p=>p.id===pid)) continue;
    try{ await api('/api/projects/'+pid,'DELETE'); }catch(e){ console.error('project delete failed', e); }
    shadow.projects.delete(pid);
  }
}
// DES-22 sync rule: on a version conflict the server row becomes
// the base and the local edit is re-applied on top (last write wins).
async function resolveTaskConflict(t, err){
  let row=null; const b=err.body;
  if(b) row=b.task||b.current||b.row||((b.id&&b.version!==undefined)?b:null);
  if(!row){ try{ row=await api('/api/tasks/'+t.id); }catch(e){ console.error('conflict refetch failed', e); return; } }
  if(!row) return;
  const fresh=taskFromApi(row);
  const localName={project_id:'projectId'};
  ['title','notes','due','priority','pinned','urgent','done','projectId'].forEach(k=>{
    const apiKey=Object.keys(localName).find(a=>localName[a]===k)||k;
    const sh=shadow.tasks.get(t.id);
    if(sh && taskProjFromLocal(t)[apiKey]===sh[apiKey]) t[k]=fresh[k]; // untouched locally -> take server value
  });
  shadow.tasks.set(t.id, taskProjFromApi(row)); t.version=row.version||1; t.position=row.position||0;
  const cur=taskProjFromLocal(t), sh2=shadow.tasks.get(t.id), retry={};
  ['title','notes','due','priority','pinned','urgent','done','project_id'].forEach(k=>{ if(cur[k]!==sh2[k]) retry[k]=cur[k]; });
  if(Object.keys(retry).length){
    try{
      const r2=await api('/api/tasks/'+t.id,'PATCH', Object.assign({}, retry, {version:sh2.version}));
      shadow.tasks.set(t.id, taskProjFromApi(r2)); t.version=r2.version||t.version; t.position=r2.position||0;
    }catch(e){ console.error('conflict re-apply failed', e); }
  }
  render();
}

// ---- Offline mode (E4): the service worker served its last
// good /api/projects + /api/tasks responses because the network
// is unreachable. The snapshot is read-only — the sync engine
// stays silent and every mutation control is inert — until a
// live load succeeds again. A 401 is never offline mode: it
// shows the signed-out screen and the snapshot stays hidden.
function enterOfflineMode(){
  offlineMode=true;
  document.body.classList.add('offline');
  const b=document.getElementById('offlineBanner'); if(b) b.hidden=false;
  applyOfflineUi();
}
function exitOfflineMode(){
  if(!offlineMode) return;
  offlineMode=false;
  document.body.classList.remove('offline');
  const b=document.getElementById('offlineBanner'); if(b) b.hidden=true;
  applyOfflineUi();
}
function applyOfflineUi(){
  const ti=document.getElementById('taskInput'); if(ti) ti.disabled=offlineMode;
  const ab=document.getElementById('addTaskBtn'); if(ab) ab.disabled=offlineMode;
  const ap=document.getElementById('addProjectBtn'); if(ap) ap.disabled=offlineMode;
}
// Boot variant for when /api/me itself is unreachable: load
// anyway — if the data that comes back is the snapshot, run
// read-only on it. Returns false when there is no usable
// snapshot (nothing cached, or the load came back live, which
// cannot happen while /api/me is failing).
async function tryOfflineBoot(){
  try{ await loadFromApi(); }catch(e){ return false; }
  if(!snapshotServed) return false;
  const panel=document.getElementById('signedOut'); if(panel) panel.hidden=true;
  document.body.classList.remove('signed-out');
  enterOfflineMode();
  if(!selectedId || !state.tasks.find(t=>t.id===selectedId)) selectedId=state.tasks[0]?.id||null;
  render();
  return true;
}
window.addEventListener('online', ()=>{ if(offlineMode) boot(); });

// ---- Boot: authenticate, then load projects + tasks ----
async function loadAllTasks(){
  let rows=[], offset=0; const limit=500;
  for(;;){
    const page=await api('/api/tasks?limit='+limit+'&offset='+offset);
    if(!Array.isArray(page)||!page.length) break;
    rows=rows.concat(page);
    if(page.length<limit) break;
    offset+=limit;
  }
  const mapped=rows.map(taskFromApi);
  // If the list payload does not embed subtasks, fetch the full
  // rows for the tasks that are missing them.
  const missing=mapped.filter(t=>!t.subtasksLoaded);
  await Promise.all(missing.map(async t=>{
    try{
      const row=await api('/api/tasks/'+t.id);
      t.subtasks=taskFromApi(row).subtasks;
      const i=rows.findIndex(r=>r.id===t.id); if(i>=0) rows[i]=row; // keep the raw row so loadFromApi seeds the subtask shadows from it
    }
    catch(e){ console.error('task detail fetch failed', e); }
    t.subtasksLoaded=true;
  }));
  mapped.sort((a,b)=>(a.position||0)-(b.position||0));
  return {rows, mapped};
}
async function loadFromApi(){
  snapshotServed=false;
  const [projectRows, taskData]=await Promise.all([ api('/api/projects?limit=500'), loadAllTasks() ]);
  state.projects=(projectRows||[]).map(projectFromApi);
  state.tasks=taskData.mapped;
  shadow.projects.clear(); shadow.tasks.clear(); shadow.subtasks.clear(); shadow.subOrder.clear();
  (projectRows||[]).forEach(r=>shadow.projects.set(r.id, projectProjFromApi(r)));
  taskData.rows.forEach(r=>{
    shadow.tasks.set(r.id, taskProjFromApi(r));
    const t=state.tasks.find(x=>x.id===r.id);
    if(t) t.subtasks.forEach(s=>{
      const sr=(Array.isArray(r.subtasks)?r.subtasks:[]).find(x=>x.id===s.id);
      if(sr) shadow.subtasks.set(s.id, subtaskProjFromApi(sr));
    });
    shadow.subOrder.set(r.id, t?t.subtasks.map(s=>s.id):[]);
  });
  shadow.taskOrder=state.tasks.map(t=>t.id);
  if(state.projectScope && state.projectScope!=='all' && state.projectScope!=='inbox' && !state.projects.find(p=>p.id===state.projectScope)) state.projectScope='all';
}
function showSignedOut(msg){
  document.body.classList.add('signed-out');
  const panel=document.getElementById('signedOut');
  if(panel) panel.hidden=false;
  const msgEl=document.getElementById('signedOutMsg');
  if(msgEl){
    const param=new URLSearchParams(location.search).get('error');
    if(param==='not_invited') msgEl.textContent='That account is not on the invite list for TodoWiz. If you were expecting access, ask the operator to add your email, then sign in again.';
    else if(msg) msgEl.textContent=msg;
  }
}
async function boot(){
  let me;
  try{ me=await api('/api/me'); }
  catch(e){
    if(e.status===401){ exitOfflineMode(); showSignedOut(); }
    else if(!await tryOfflineBoot()) showSignedOut('Could not reach the server. Check your connection, then reload this page.');
    return;
  }
  meUser=me.user||null; csrfToken=me.csrf_token||null;
  const emailEl=document.getElementById('userEmail');
  if(emailEl) emailEl.textContent=(meUser&&meUser.email)||'';
  const outBtn=document.getElementById('signOutBtn');
  if(outBtn) outBtn.hidden=false;
  const panel=document.getElementById('signedOut');
  if(panel) panel.hidden=true;
  document.body.classList.remove('signed-out');
  try{ await loadFromApi(); }
  catch(e){
    if(e.status===401){ showSignedOut(); return; }
    if(e.status===0 && await tryOfflineBoot()) return;
    showSignedOut('You are signed in, but your tasks could not be loaded. Reload to try again.');
    return;
  }
  if(snapshotServed) enterOfflineMode(); else exitOfflineMode();
  if(!selectedId || !state.tasks.find(t=>t.id===selectedId)) selectedId=state.tasks[0]?.id||null;
  await pullSettings();
  applyListW(state.listW); applyControls(); render();
}

// ---- Inline editing (tasks + subtasks + detail title) ----
function startEdit(span, current, onSave){
  if(offlineMode) return;
  if(span.parentElement.querySelector('.edit-input')) return;
  const input=document.createElement('input');
  input.className='edit-input'; input.value=current; input.maxLength=300;
  span.replaceWith(input); input.focus(); input.select();
  let done=false;
  const commit=(saveIt)=>{
    if(done) return; done=true;
    const v=input.value.trim();
    if(saveIt && v && v!==current) onSave(v);
    render();
  };
  input.addEventListener('keydown',e=>{
    if(e.key==='Enter') commit(true);
    else if(e.key==='Escape') commit(false);
    e.stopPropagation();
  });
  input.addEventListener('blur',()=>commit(true));
  input.addEventListener('click',e=>e.stopPropagation());
  input.addEventListener('dblclick',e=>e.stopPropagation());
}

function addTask(title){
  if(offlineMode) return;
  title=(title||'').trim(); if(!title) return;
  const sc=projectScope();
  const t={id:uid(),title,done:false,createdAt:Date.now(),subtasks:[],notes:'',due:'',priority:'med',projectId:(sc!=='all'&&sc!=='inbox')?sc:null};
  state.tasks.unshift(t); selectedId=t.id; save(); render();
}
function deleteTask(id){
  if(offlineMode) return;
  const t=state.tasks.find(x=>x.id===id);
  if(!confirm(`Delete "${t?.title}" and its ${t?.subtasks.length||0} subtasks?`)) return;
  state.tasks=state.tasks.filter(x=>x.id!==id);
  if(selectedId===id) selectedId=state.tasks[0]?.id||null;
  document.body.classList.remove('show-detail'); save(); render();
}

let animateFlip=false;
function captureRects(container){
  const map=new Map(), order=[];
  if(container) container.querySelectorAll('[data-id]').forEach(el=>{ map.set(el.dataset.id,{el, rect:el.getBoundingClientRect()}); order.push(el.dataset.id); });
  return {map, order};
}
function flipSettle(container, prev){
  if(!prev || !prev.map.size) return;
  if(matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const present=new Set();
  container.querySelectorAll('[data-id]').forEach(el=>{
    const p=prev.map.get(el.dataset.id); if(!p) return;
    present.add(el.dataset.id);
    const dy=p.rect.top-el.getBoundingClientRect().top;
    if(Math.abs(dy)<2) return;
    el.style.transition='none'; el.style.transform=`translateY(${dy}px)`;
    requestAnimationFrame(()=>{ el.style.transition='transform .38s cubic-bezier(.22,.8,.3,1)'; el.style.transform=''; });
  });
  prev.order.forEach((id,idx)=>{
    if(present.has(id)) return;
    const p=prev.map.get(id); if(!p) return;
    const ghost=p.el.cloneNode(true);
    ghost.classList.add('leaving'); ghost.removeAttribute('draggable');
    ghost.style.height=p.rect.height+'px';
    const ref=container.children[Math.min(idx, Math.max(container.children.length-1,0))];
    if(ref && idx<container.children.length) container.insertBefore(ghost, ref); else container.appendChild(ghost);
    requestAnimationFrame(()=>{ ghost.style.transition='height .38s ease, opacity .38s ease, padding .38s ease'; ghost.style.height='0px'; ghost.style.opacity='0'; ghost.style.paddingTop='0'; ghost.style.paddingBottom='0'; });
    setTimeout(()=>ghost.remove(), 430);
  });
}
function render(){
  document.body.classList.toggle('dark', !!state.dark);
  document.getElementById('darkBtn').textContent = state.dark ? '☀️ Light' : '🌙 Dark';
  document.querySelector('meta[name="theme-color"]').content = state.dark ? '#121f45' : '#fffdf5';
  // Project switcher options (rebuilt only when projects/counts change)
  const pSel=document.getElementById('projectSel');
  const openCount=pid=>state.tasks.filter(t=>!t.done && (pid==='inbox'?!t.projectId:t.projectId===pid)).length;
  const sig='all:'+state.tasks.filter(t=>!t.done).length+'|inbox:'+openCount('inbox')+'|'+(state.projects||[]).map(p=>p.id+':'+p.name+':'+openCount(p.id)).join('|');
  if(pSel.dataset.sig!==sig){
    pSel.dataset.sig=sig;
    pSel.innerHTML=`<option value="all">All projects (${state.tasks.filter(t=>!t.done).length})</option><option value="inbox">Inbox (${openCount('inbox')})</option>`+(state.projects||[]).map(p=>`<option value="${p.id}">${esc(p.name)} (${openCount(p.id)})</option>`).join('');
  }
  pSel.value=projectScope();
  const curProj=(state.projects||[]).find(p=>p.id===projectScope());
  document.getElementById('renameProjectBtn').disabled=offlineMode||!curProj;
  document.getElementById('delProjectBtn').disabled=offlineMode||!curProj;
  // Left
  const list=document.getElementById('taskList');
  const prevTaskRects=animateFlip?captureRects(list):null;
  const scNow=projectScope();
  const vm=state.viewMode||'list';
  document.querySelector('.left').dataset.vm=vm;
  document.getElementById('viewSel').value=vm;
  const inWindow=t=>{
    if(vm==='today') return !t.done && !!t.due && t.due<=todayStr();
    if(vm==='upcoming'){ const end=new Date(); end.setDate(end.getDate()+7); return !t.done && !!t.due && t.due>todayStr() && t.due<=end.toISOString().slice(0,10); }
    return filter==='all'?true:filter==='active'?!t.done:t.done;
  };
  let visible=state.tasks.filter(t=>
    (scNow==='all'?true:scNow==='inbox'?!t.projectId:t.projectId===scNow) &&
    inWindow(t) &&
    (!query || t.title.toLowerCase().includes(query) || t.notes.toLowerCase().includes(query) || t.subtasks.some(s=>s.title.toLowerCase().includes(query)))
  );
  const pinRank=t=>t.pinned?(t.done?1:0):(t.done?3:2);
  const w={high:0,med:1,low:2};
  const sortKey=(a,b)=> sortMode==='due' ? (a.due||'9999').localeCompare(b.due||'9999')
    : sortMode==='prio' ? w[a.priority]-w[b.priority]
    : sortMode==='new' ? b.createdAt-a.createdAt : w[a.priority]-w[b.priority];
  visible=[...visible].sort((a,b)=>pinRank(a)-pinRank(b) || (vm==='list' ? sortKey(a,b) : (a.due||'9999').localeCompare(b.due||'9999') || w[a.priority]-w[b.priority]));
  list.innerHTML=visible.length?'':`<div class="empty">${vm==='today'?'Nothing due today.':vm==='upcoming'?'Nothing due in the next 7 days.':state.tasks.length?'Nothing matches.':'No tasks yet.<br>Add your first one above.'}</div>`;
  let lastDue=null;
  visible.forEach(t=>{
    if(vm==='upcoming' && t.due!==lastDue){
      lastDue=t.due;
      const gh=document.createElement('div');
      gh.className='group-head';
      gh.textContent=new Date(t.due+'T12:00:00').toLocaleDateString(undefined,{weekday:'short',month:'short',day:'numeric'});
      list.appendChild(gh);
    }
  const doneSubs=t.subtasks.filter(s=>s.done).length;
    const el=document.createElement('div');
    el.className='task'+(t.done?' done':'')+(t.urgent?' urgent':'')+(t.id===selectedId?' selected':'');
    el.dataset.id=t.id;
    el.draggable = sortMode==='manual' && !offlineMode;
    el.innerHTML=`<span class="drag" title="Drag to reorder">☰</span>
      <input type="checkbox" ${t.done?'checked':''}${offlineMode?' disabled':''}>
      <span class="prio ${t.priority}" title="${t.priority} priority"></span>
      <span class="title">${esc(t.title)}</span>
      ${t.due?`<span class="badge ${dueClass(t)}">${dueLabel(t)}</span>`:''}
      ${t.subtasks.length?`<span class="meta">${doneSubs}/${t.subtasks.length}</span>`:''}
      ${(scNow==='all'&&t.projectId)?`<span class="meta">📁 ${esc(projectName(t.projectId))}</span>`:''}
      <button class="icon-btn urgent-btn${t.urgent?' on':''}" title="${t.urgent?'Remove urgent highlight':'Mark urgent'}"${offlineMode?' disabled':''}>!</button>
      <button class="icon-btn pin${t.pinned?' on':''}" title="${t.pinned?'Unpin':'Pin to top'}"${offlineMode?' disabled':''}>📌</button>
      <button class="icon-btn edit" title="Edit"${offlineMode?' disabled':''}>✎</button>
      <button class="icon-btn del" title="Delete"${offlineMode?' disabled':''}>×</button>`;
    const titleSpan=el.querySelector('.title');
    const doEdit=()=>startEdit(titleSpan, t.title, v=>{ t.title=v; save(); });
    el.querySelector('.edit').addEventListener('click',e=>{ e.stopPropagation(); doEdit(); });
    titleSpan.addEventListener('dblclick',e=>{ e.stopPropagation(); doEdit(); });
    el.querySelector('input').addEventListener('click',e=>e.stopPropagation());
    el.querySelector('input').addEventListener('change',e=>{ if(offlineMode){ render(); return; } t.done=e.target.checked; save(); animateFlip=true; render(); });
    el.querySelector('.del').addEventListener('click',e=>{ e.stopPropagation(); deleteTask(t.id); });
    el.querySelector('.pin').addEventListener('click',e=>{ e.stopPropagation(); if(offlineMode) return; t.pinned=!t.pinned; save(); render(); });
    el.querySelector('.urgent-btn').addEventListener('click',e=>{ e.stopPropagation(); if(offlineMode) return; t.urgent=!t.urgent; save(); render(); });
    el.addEventListener('click',()=>{ selectedId=t.id; document.body.classList.add('show-detail'); render(); });
    // drag reorder (manual sort only)
    el.addEventListener('dragstart',e=>{ e.dataTransfer.setData('text/plain',t.id); });
    el.addEventListener('dragover',e=>{ e.preventDefault(); el.classList.add('drag-over'); });
    el.addEventListener('dragleave',()=>el.classList.remove('drag-over'));
    el.addEventListener('drop',e=>{
      e.preventDefault(); el.classList.remove('drag-over');
      if(offlineMode) return;
      const fromId=e.dataTransfer.getData('text/plain');
      const from=state.tasks.findIndex(x=>x.id===fromId), to=state.tasks.findIndex(x=>x.id===t.id);
      if(from<0||to<0||from===to) return;
      const [moved]=state.tasks.splice(from,1); state.tasks.splice(to,0,moved); save(); render();
    });
    list.appendChild(el);
  });
  flipSettle(list, prevTaskRects);

  // Right
  const detail=document.getElementById('detailContent');
  const prevSubRects=animateFlip?captureRects(detail.querySelector('#subList')):null;
  const t=selected();
  if(!t){ detail.innerHTML=`<div class="empty">Select a task on the left<br>to see its subtasks here.</div>`; return; }
  detail.classList.toggle('meta-collapsed', !!state.detailCollapsed);
  const doneSubs=t.subtasks.filter(s=>s.done).length;
  const pct=t.subtasks.length?Math.round(doneSubs/t.subtasks.length*100):0;
  detail.innerHTML=`
    <div class="title-row"><h2 id="detailTitle" title="Double-click to edit">${esc(t.title)}</h2><button type="button" id="detailToggle" class="icon-btn" title="Show or hide date, priority and notes">${state.detailCollapsed?'⌄':'⌃'}</button></div>
    <div class="hint">Double-click title to edit • ${t.subtasks.length?`${doneSubs} of ${t.subtasks.length} subtasks done (${pct}%)`:'No subtasks yet'}</div>
    <div class="progress"><div class="progress-fill"></div></div>
    <div class="fields">
      <label>Due date <input type="date" id="dueInput" value="${t.due||''}"${offlineMode?' disabled':''}></label>
      <label>Project <select id="projSel"${offlineMode?' disabled':''}>
        <option value="" ${!t.projectId?'selected':''}>Inbox</option>
        ${(state.projects||[]).map(p=>`<option value="${p.id}" ${t.projectId===p.id?'selected':''}>${esc(p.name)}</option>`).join('')}
      </select></label>
      <label>Priority <select id="prioSel"${offlineMode?' disabled':''}>
        <option value="high" ${t.priority==='high'?'selected':''}>🔴 High</option>
        <option value="med" ${t.priority==='med'?'selected':''}>🟡 Medium</option>
        <option value="low" ${t.priority==='low'?'selected':''}>⚪ Low</option>
      </select></label>
    </div>
    <textarea id="notesInput" placeholder="Notes for this task… (saves automatically)"${offlineMode?' readonly':''}>${esc(t.notes||'')}</textarea>
    <div class="add-row"><input id="subInput" placeholder="Add a subtask and press Enter…" maxlength="300"${offlineMode?' disabled':''}><button id="addSubBtn"${offlineMode?' disabled':''}>Add</button></div>
    <div id="subList"></div>
    <div class="hint">Drag ☰ to reorder subtasks. Order saves automatically.</div>
    <div class="action-bar"><button class="danger" id="delTaskBtn"${offlineMode?' disabled':''}>Delete task</button><button class="ghost" id="dupBtn"${offlineMode?' disabled':''}>Duplicate</button></div>`;
  detail.querySelector('.progress-fill').style.width=pct+'%';
  detail.querySelector('#detailToggle').addEventListener('click',()=>{ state.detailCollapsed=!state.detailCollapsed; save(); render(); });
  detail.querySelector('#detailTitle').addEventListener('dblclick',e=>{
    startEdit(e.target, t.title, v=>{ t.title=v; save(); });
  });
  detail.querySelector('#dueInput').addEventListener('change',e=>{ if(offlineMode){ render(); return; } t.due=e.target.value; save(); render(); });
  detail.querySelector('#prioSel').addEventListener('change',e=>{ if(offlineMode){ render(); return; } t.priority=e.target.value; save(); render(); });
  detail.querySelector('#projSel').addEventListener('change',e=>{ if(offlineMode){ render(); return; } t.projectId=e.target.value||null; save(); render(); });
  let noteTimer;
  detail.querySelector('#notesInput').addEventListener('input',e=>{ t.notes=e.target.value; clearTimeout(noteTimer); noteTimer=setTimeout(save,300); });
  const subList=detail.querySelector('#subList');
  let draggedSubId=null;
  const clearSubDrag=()=>{
    draggedSubId=null;
    subList.querySelectorAll('.drag-over').forEach(el=>el.classList.remove('drag-over'));
  };
  if(!t.subtasks.length) subList.innerHTML=`<div class="empty">Break it down — add the first step above.</div>`;
  [...t.subtasks].sort((a,b)=>(a.done?1:0)-(b.done?1:0) || ({high:0,med:1,low:2}[a.priority]-{high:0,med:1,low:2}[b.priority])).forEach(s=>{
    const el=document.createElement('div');
    el.className='sub'+(s.done?' done':'');
    el.dataset.id=s.id;
    el.draggable=!offlineMode;
    el.innerHTML=`<span class="drag" title="Drag to reorder subtask">☰</span><input type="checkbox" ${s.done?'checked':''}${offlineMode?' disabled':''}><span class="prio ${s.priority}" title="${s.priority} priority — tap to change"></span><span class="title">${esc(s.title)}</span><button class="icon-btn edit" title="Edit"${offlineMode?' disabled':''}>✎</button><button class="icon-btn del"${offlineMode?' disabled':''}>×</button>`;
    const span=el.querySelector('.title');
    const doEdit=()=>startEdit(span, s.title, v=>{ s.title=v; save(); });
    el.querySelector('.edit').addEventListener('click',doEdit);
    span.addEventListener('dblclick',doEdit);
    el.querySelector('input').addEventListener('change',e=>{ if(offlineMode){ render(); return; } s.done=e.target.checked; save(); animateFlip=true; render(); });
    el.querySelector('.prio').addEventListener('click',e=>{ e.stopPropagation(); if(offlineMode) return; s.priority = s.priority==='high' ? 'med' : s.priority==='med' ? 'low' : 'high'; save(); render(); });
    el.querySelector('.del').addEventListener('click',()=>{ t.subtasks=t.subtasks.filter(x=>x.id!==s.id); save(); render(); });
    // Keep subtask drags separate from task drags and text editing.
    el.addEventListener('dragstart',e=>{
      if(el.querySelector('.edit-input') || e.target.closest('input, button')){ e.preventDefault(); return; }
      draggedSubId=s.id;
      e.dataTransfer.effectAllowed='move';
      e.dataTransfer.setData('application/x-todo-subtask',s.id);
    });
    el.addEventListener('dragover',e=>{
      if(!draggedSubId || draggedSubId===s.id) return;
      e.preventDefault(); e.dataTransfer.dropEffect='move'; el.classList.add('drag-over');
    });
    el.addEventListener('dragleave',e=>{
      if(!el.contains(e.relatedTarget)) el.classList.remove('drag-over');
    });
    el.addEventListener('dragend',clearSubDrag);
    el.addEventListener('drop',e=>{
      e.preventDefault();
      if(offlineMode) return;
      const fromId=e.dataTransfer.getData('application/x-todo-subtask');
      const valid=draggedSubId && fromId===draggedSubId;
      clearSubDrag();
      if(!valid) return;
      const from=t.subtasks.findIndex(x=>x.id===fromId), to=t.subtasks.findIndex(x=>x.id===s.id);
      if(from<0 || to<0 || from===to) return;
      const [moved]=t.subtasks.splice(from,1); t.subtasks.splice(to,0,moved); save(); render();
    });
    subList.appendChild(el);
  });
  flipSettle(subList, prevSubRects); animateFlip=false;
  const input=detail.querySelector('#subInput');
  const addSub=()=>{ if(offlineMode) return; const v=input.value.trim(); if(!v) return; t.subtasks.push({id:uid(),title:v,done:false,priority:'med'}); save(); render(); const n=document.querySelector('#subInput'); if(n) n.focus(); };
  detail.querySelector('#addSubBtn').addEventListener('click',addSub);
  input.addEventListener('keydown',e=>{ if(e.key==='Enter') addSub(); });
  detail.querySelector('#dupBtn').addEventListener('click',()=>{
    if(offlineMode) return;
    const copy=JSON.parse(JSON.stringify(t)); copy.id=uid(); copy.title=t.title+' (copy)'; copy.done=false;
    copy.subtasks.forEach(s=>{ s.id=uid(); s.done=false; });
    state.tasks.splice(state.tasks.findIndex(x=>x.id===t.id)+1,0,copy); selectedId=copy.id; save(); render();
  });
  detail.querySelector('#delTaskBtn').addEventListener('click',()=>deleteTask(t.id));
}

// Wiring
const taskInput=document.getElementById('taskInput');
const submitTask=()=>{ addTask(taskInput.value); taskInput.value=''; taskInput.focus(); };
document.getElementById('addTaskBtn').addEventListener('click',submitTask);
taskInput.addEventListener('keydown',e=>{ if(e.key==='Enter') submitTask(); });
document.getElementById('searchInput').addEventListener('input',e=>{ query=e.target.value.trim().toLowerCase(); render(); });
document.getElementById('sortSel').addEventListener('change',e=>{ sortMode=e.target.value; render(); });
document.getElementById('viewSel').addEventListener('change',e=>{ state.viewMode=e.target.value; save(); render(); });
document.getElementById('projectSel').addEventListener('change',e=>{ state.projectScope=e.target.value; save(); render(); });
document.getElementById('addProjectBtn').addEventListener('click',()=>{
  if(offlineMode) return;
  const name=(prompt('Project name')||'').trim(); if(!name) return;
  const p={id:uid(),name}; state.projects=state.projects||[]; state.projects.push(p); state.projectScope=p.id; save(); render();
});
document.getElementById('renameProjectBtn').addEventListener('click',()=>{
  if(offlineMode) return;
  const p=(state.projects||[]).find(p=>p.id===projectScope()); if(!p) return;
  const name=(prompt('Rename project',p.name)||'').trim(); if(!name) return;
  p.name=name; save(); render();
});
document.getElementById('delProjectBtn').addEventListener('click',()=>{
  if(offlineMode) return;
  const p=(state.projects||[]).find(p=>p.id===projectScope()); if(!p) return;
  if(!confirm(`Delete project "${p.name}"? Its tasks move to Inbox.`)) return;
  state.tasks.forEach(t=>{ if(t.projectId===p.id) t.projectId=null; });
  state.projects=state.projects.filter(x=>x.id!==p.id); state.projectScope='all'; save(); render();
});
document.querySelectorAll('.filters button').forEach(b=>b.addEventListener('click',()=>{
  filter=b.dataset.filter;
  document.querySelectorAll('.filters button').forEach(x=>x.classList.toggle('active',x===b)); render();
}));
document.getElementById('backBtn').addEventListener('click',()=>document.body.classList.remove('show-detail'));
const signOutBtn=document.getElementById('signOutBtn');
if(signOutBtn) signOutBtn.addEventListener('click', async()=>{
  try{ await api('/auth/logout','POST'); }catch(e){}
  location.reload();
});

// Mobile: swipe right on the detail view to go back to the list (REQ-14)
const detailPanel=document.getElementById('detailPanel');
let swipeX=null, swipeY=null, swiping=false;
detailPanel.addEventListener('touchstart',e=>{
  if(!document.body.classList.contains('show-detail') || e.target.closest('input, textarea, select')){ swipeX=null; return; }
  const t=e.touches[0]; swipeX=t.clientX; swipeY=t.clientY; swiping=false;
},{passive:true});
detailPanel.addEventListener('touchmove',e=>{
  if(swipeX===null) return;
  const t=e.touches[0], dx=t.clientX-swipeX, dy=t.clientY-swipeY;
  if(!swiping){
    if(dx>12 && Math.abs(dx)>Math.abs(dy)*1.5) swiping=true;
    else if(Math.abs(dy)>12){ swipeX=null; return; }
  }
  if(swiping){ e.preventDefault(); detailPanel.style.transition='none'; detailPanel.style.transform=`translateX(${Math.max(dx,0)}px)`; }
},{passive:false});
const endSwipe=e=>{
  if(swipeX===null) return;
  const dx=e.changedTouches[0].clientX-swipeX;
  detailPanel.style.transition='transform .25s ease';
  if(swiping && dx>70){
    detailPanel.style.transform='translateX(100%)';
    setTimeout(()=>{ document.body.classList.remove('show-detail'); detailPanel.style.transition=''; detailPanel.style.transform=''; },240);
  } else {
    detailPanel.style.transform='';
    setTimeout(()=>{ detailPanel.style.transition=''; },260);
  }
  swipeX=null; swiping=false;
};
detailPanel.addEventListener('touchend',endSwipe);
detailPanel.addEventListener('touchcancel',endSwipe);
document.getElementById('darkBtn').addEventListener('click',()=>{ state.dark=!state.dark; save(); render(); });

// Export/import are hidden in the V4 markup this wave: GET
// /api/export and the import UI both land in Phase B (DES-22).

// iOS install tip: show only in a Safari tab, not when already installed
const isIOS=/iphone|ipad|ipod/i.test(navigator.userAgent);
const isStandalone=window.navigator.standalone===true || window.matchMedia('(display-mode: standalone)').matches;
if(isIOS && !isStandalone) document.getElementById('installTip').style.display='block';

if('serviceWorker' in navigator){ navigator.serviceWorker.register('sw.js').catch(()=>{}); }

// ---- Resizable split (desktop): drag the divider, bounded, remembered ----
const layoutEl=document.querySelector('.layout'), leftEl=document.querySelector('.left'), splitEl=document.getElementById('splitter');
const LIST_MIN=288, LIST_MAX=640;
function applyListW(px){
  if(!px){ leftEl.style.width=''; leftEl.style.maxWidth=''; return; }
  const max=Math.min(LIST_MAX, Math.round(layoutEl.clientWidth*0.6));
  leftEl.style.width=Math.max(LIST_MIN, Math.min(max, Math.round(px)))+'px';
  leftEl.style.maxWidth='none';
}
applyListW(state.listW);
const leftPanel=document.querySelector('.left'), controlsToggle=document.getElementById('controlsToggle');
function applyControls(){ leftPanel.classList.toggle('collapsed', !!state.controlsCollapsed); controlsToggle.textContent=state.controlsCollapsed?'⌄':'⌃'; }
controlsToggle.addEventListener('click',()=>{ state.controlsCollapsed=!state.controlsCollapsed; save(); applyControls(); });
applyControls();
splitEl.addEventListener('pointerdown',e=>{
  e.preventDefault(); splitEl.setPointerCapture(e.pointerId);
  document.body.classList.add('resizing');
  const move=ev=>{ const r=layoutEl.getBoundingClientRect(); applyListW(ev.clientX-r.left); };
  const up=()=>{ document.body.classList.remove('resizing'); splitEl.removeEventListener('pointermove',move); splitEl.removeEventListener('pointerup',up); const w=parseInt(leftEl.style.width); if(w){ state.listW=w; save(); } };
  splitEl.addEventListener('pointermove',move); splitEl.addEventListener('pointerup',up);
});
splitEl.addEventListener('dblclick',()=>{ state.listW=null; applyListW(null); save(); });
splitEl.addEventListener('keydown',e=>{
  if(e.key!=='ArrowLeft'&&e.key!=='ArrowRight') return;
  e.preventDefault();
  applyListW(leftEl.getBoundingClientRect().width+(e.key==='ArrowRight'?16:-16));
  const w=parseInt(leftEl.style.width); if(w){ state.listW=w; save(); }
});
boot();
