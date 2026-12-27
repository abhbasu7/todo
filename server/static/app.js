(function(){
  var gate=document.getElementById('disclaimerGate');
  try{ if(localStorage.getItem('todo_disclaimer_ok')==='1'){ gate.hidden=true; return; } }catch(e){}
  document.getElementById('disclaimerOk').addEventListener('click',function(){
    try{ localStorage.setItem('todo_disclaimer_ok','1'); }catch(e){}
    gate.hidden=true;
  });
})();

const KEY='todo-v2', OLD_KEY='todo-v1';
let state=load(), selectedId=state.tasks[0]?.id||null, filter='all', query='', sortMode='manual';

function load(){
  try{
    let raw=localStorage.getItem(KEY);
    if(!raw){ const old=localStorage.getItem(OLD_KEY); if(old){ raw=old; } } // migrate v1
    if(raw){ const p=JSON.parse(raw); if(p&&Array.isArray(p.tasks)){ p.tasks.forEach(normalize); p.projects=Array.isArray(p.projects)?p.projects:[]; return p; } }
  }catch(e){}
  return {tasks:[], dark:false, projects:[]};
}
function normalize(t){ t.subtasks=t.subtasks||[]; t.notes=t.notes||''; t.due=t.due||''; t.priority=t.priority||'med'; t.pinned=!!t.pinned; t.urgent=!!t.urgent; t.projectId=t.projectId||null; t.subtasks.forEach(s=>{ s.done=!!s.done; s.priority=s.priority||'med'; }); }
function save(){ localStorage.setItem(KEY, JSON.stringify(state)); }
function uid(){ return Date.now().toString(36)+Math.random().toString(36).slice(2,7); }
function esc(s){ const d=document.createElement('div'); d.textContent=s||''; return d.innerHTML; }
function selected(){ return state.tasks.find(t=>t.id===selectedId)||null; }
function projectName(id){ const p=(state.projects||[]).find(p=>p.id===id); return p?p.name:'Inbox'; }
function projectScope(){ return state.projectScope||'all'; }
function todayStr(){ const d=new Date(); return d.toISOString().slice(0,10); }
function dueClass(t){ if(!t.due||t.done) return 'due'; if(t.due<todayStr()) return 'due overdue'; if(t.due===todayStr()) return 'due today'; return 'due'; }
function dueLabel(t){ if(t.due<todayStr()&&!t.done) return '⚠ '+t.due; if(t.due===todayStr()) return 'Today'; return t.due; }

// ---- Inline editing (tasks + subtasks + detail title) ----
function startEdit(span, current, onSave){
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
  title=(title||'').trim(); if(!title) return;
  const sc=projectScope();
  const t={id:uid(),title,done:false,createdAt:Date.now(),subtasks:[],notes:'',due:'',priority:'med',projectId:(sc!=='all'&&sc!=='inbox')?sc:null};
  state.tasks.unshift(t); selectedId=t.id; save(); render();
}
function deleteTask(id){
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
  document.getElementById('renameProjectBtn').disabled=!curProj;
  document.getElementById('delProjectBtn').disabled=!curProj;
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
    el.draggable = sortMode==='manual';
    el.innerHTML=`<span class="drag" title="Drag to reorder">☰</span>
      <input type="checkbox" ${t.done?'checked':''}>
      <span class="prio ${t.priority}" title="${t.priority} priority"></span>
      <span class="title">${esc(t.title)}</span>
      ${t.due?`<span class="badge ${dueClass(t)}">${dueLabel(t)}</span>`:''}
      ${t.subtasks.length?`<span class="meta">${doneSubs}/${t.subtasks.length}</span>`:''}
      ${(scNow==='all'&&t.projectId)?`<span class="meta">📁 ${esc(projectName(t.projectId))}</span>`:''}
      <button class="icon-btn urgent-btn${t.urgent?' on':''}" title="${t.urgent?'Remove urgent highlight':'Mark urgent'}">!</button>
      <button class="icon-btn pin${t.pinned?' on':''}" title="${t.pinned?'Unpin':'Pin to top'}">📌</button>
      <button class="icon-btn edit" title="Edit">✎</button>
      <button class="icon-btn del" title="Delete">×</button>`;
    const titleSpan=el.querySelector('.title');
    const doEdit=()=>startEdit(titleSpan, t.title, v=>{ t.title=v; save(); });
    el.querySelector('.edit').addEventListener('click',e=>{ e.stopPropagation(); doEdit(); });
    titleSpan.addEventListener('dblclick',e=>{ e.stopPropagation(); doEdit(); });
    el.querySelector('input').addEventListener('click',e=>e.stopPropagation());
    el.querySelector('input').addEventListener('change',e=>{ t.done=e.target.checked; save(); animateFlip=true; render(); });
    el.querySelector('.del').addEventListener('click',e=>{ e.stopPropagation(); deleteTask(t.id); });
    el.querySelector('.pin').addEventListener('click',e=>{ e.stopPropagation(); t.pinned=!t.pinned; save(); render(); });
    el.querySelector('.urgent-btn').addEventListener('click',e=>{ e.stopPropagation(); t.urgent=!t.urgent; save(); render(); });
    el.addEventListener('click',()=>{ selectedId=t.id; document.body.classList.add('show-detail'); render(); });
    // drag reorder (manual sort only)
    el.addEventListener('dragstart',e=>{ e.dataTransfer.setData('text/plain',t.id); });
    el.addEventListener('dragover',e=>{ e.preventDefault(); el.classList.add('drag-over'); });
    el.addEventListener('dragleave',()=>el.classList.remove('drag-over'));
    el.addEventListener('drop',e=>{
      e.preventDefault(); el.classList.remove('drag-over');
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
      <label>Due date <input type="date" id="dueInput" value="${t.due||''}"></label>
      <label>Project <select id="projSel">
        <option value="" ${!t.projectId?'selected':''}>Inbox</option>
        ${(state.projects||[]).map(p=>`<option value="${p.id}" ${t.projectId===p.id?'selected':''}>${esc(p.name)}</option>`).join('')}
      </select></label>
      <label>Priority <select id="prioSel">
        <option value="high" ${t.priority==='high'?'selected':''}>🔴 High</option>
        <option value="med" ${t.priority==='med'?'selected':''}>🟡 Medium</option>
        <option value="low" ${t.priority==='low'?'selected':''}>⚪ Low</option>
      </select></label>
    </div>
    <textarea id="notesInput" placeholder="Notes for this task… (saves automatically)">${esc(t.notes||'')}</textarea>
    <div class="add-row"><input id="subInput" placeholder="Add a subtask and press Enter…" maxlength="300"><button id="addSubBtn">Add</button></div>
    <div id="subList"></div>
    <div class="hint">Drag ☰ to reorder subtasks. Order saves automatically.</div>
    <div class="action-bar"><button class="danger" id="delTaskBtn">Delete task</button><button class="ghost" id="dupBtn">Duplicate</button></div>`;
  detail.querySelector('.progress-fill').style.width=pct+'%';
  detail.querySelector('#detailToggle').addEventListener('click',()=>{ state.detailCollapsed=!state.detailCollapsed; save(); render(); });
  detail.querySelector('#detailTitle').addEventListener('dblclick',e=>{
    startEdit(e.target, t.title, v=>{ t.title=v; save(); });
  });
  detail.querySelector('#dueInput').addEventListener('change',e=>{ t.due=e.target.value; save(); render(); });
  detail.querySelector('#prioSel').addEventListener('change',e=>{ t.priority=e.target.value; save(); render(); });
  detail.querySelector('#projSel').addEventListener('change',e=>{ t.projectId=e.target.value||null; save(); render(); });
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
    el.draggable=true;
    el.innerHTML=`<span class="drag" title="Drag to reorder subtask">☰</span><input type="checkbox" ${s.done?'checked':''}><span class="prio ${s.priority}" title="${s.priority} priority — tap to change"></span><span class="title">${esc(s.title)}</span><button class="icon-btn edit" title="Edit">✎</button><button class="icon-btn del">×</button>`;
    const span=el.querySelector('.title');
    const doEdit=()=>startEdit(span, s.title, v=>{ s.title=v; save(); });
    el.querySelector('.edit').addEventListener('click',doEdit);
    span.addEventListener('dblclick',doEdit);
    el.querySelector('input').addEventListener('change',e=>{ s.done=e.target.checked; save(); animateFlip=true; render(); });
    el.querySelector('.prio').addEventListener('click',e=>{ e.stopPropagation(); s.priority = s.priority==='high' ? 'med' : s.priority==='med' ? 'low' : 'high'; save(); render(); });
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
  const addSub=()=>{ const v=input.value.trim(); if(!v) return; t.subtasks.push({id:uid(),title:v,done:false,priority:'med'}); save(); render(); const n=document.querySelector('#subInput'); if(n) n.focus(); };
  detail.querySelector('#addSubBtn').addEventListener('click',addSub);
  input.addEventListener('keydown',e=>{ if(e.key==='Enter') addSub(); });
  detail.querySelector('#dupBtn').addEventListener('click',()=>{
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
  const name=(prompt('Project name')||'').trim(); if(!name) return;
  const p={id:uid(),name}; state.projects=state.projects||[]; state.projects.push(p); state.projectScope=p.id; save(); render();
});
document.getElementById('renameProjectBtn').addEventListener('click',()=>{
  const p=(state.projects||[]).find(p=>p.id===projectScope()); if(!p) return;
  const name=(prompt('Rename project',p.name)||'').trim(); if(!name) return;
  p.name=name; save(); render();
});
document.getElementById('delProjectBtn').addEventListener('click',()=>{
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
document.getElementById('exportBtn').addEventListener('click',()=>{
  const blob=new Blob([JSON.stringify(state,null,2)],{type:'application/json'});
  const a=document.createElement('a'); a.href=URL.createObjectURL(blob);
  a.download='todo-backup-'+new Date().toISOString().slice(0,10)+'.json'; a.click(); URL.revokeObjectURL(a.href);
});
const importFile=document.getElementById('importFile');
document.getElementById('importBtn').addEventListener('click',()=>importFile.click());
importFile.addEventListener('change',()=>{
  const f=importFile.files[0]; if(!f) return;
  f.text().then(txt=>{
    try{ const p=JSON.parse(txt); if(!p||!Array.isArray(p.tasks)) throw new Error('bad');
      if(!confirm(`Import ${p.tasks.length} tasks? This replaces your current list.`)) return;
      p.tasks.forEach(normalize); state=p; selectedId=state.tasks[0]?.id||null; save(); render();
    }catch(e){ alert('That file does not look like a todo backup.'); }
    importFile.value='';
  });
});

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
render();
