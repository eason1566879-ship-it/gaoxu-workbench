'use strict';
function projectMemoryDisclosure(projectId){
 return `<details open class="desk-project-memory" data-project="${esc(projectId)}"><summary>${icon('history')}已记住的审稿经验${icon('down')}</summary><div class="desk-memory-list" aria-live="polite"></div></details>`;
}
const projectMemoryLists=new WeakMap();
function paintProjectMemory(section){
 const state=projectMemoryLists.get(section);
 const {scope,removed,records}=state;
 const matches=records.filter(m=>Boolean(m.enabled)!==removed&&(scope==='all'||m.scope===scope));
 const page=recordPage(matches,state.page,5,'memory');
 state.page=page.page;
 const options=Object.entries({all:'全部范围',...learningScopes}).map(([key,label])=>`<option value="${key}" ${scope===key?'selected':''}>${label}</option>`).join('');
 const rows=page.items.map(m=>{
  const source=m.source?.script_id;
  const link=source&&S.scripts.some(s=>s.id===source&&s.project_id===section.dataset.project)?`<a href="#script/${encodeURIComponent(source)}">查看来源稿件</a>`:'';
  const creator=m.creator_id&&S.creators.find(c=>c.id===m.creator_id)?.name;
  const label=learningScope(m.scope,m)+(creator?' · '+creator:'');
  return `<details class="record-row"><summary><span class="record-label" title="${esc(label)}">${esc(label)}</span><strong>${esc(m.title)}</strong><span class="record-excerpt">${esc(m.content||'')}</span>${icon('down')}</summary>
  <div class="record-detail"><small>${esc(label)}</small><p>${esc(m.content||'')}</p><div class="actions">${link}${button(removed?'恢复经验':'移除经验','project-memory-active','ghost',`data-id="${esc(m.id)}"`)}</div></div></details>`;
 }).join('');
 section.querySelector('.desk-memory-list').innerHTML=`<div class="record-toolbar"><select data-memory-filter="scope" aria-label="经验适用范围">${options}</select>
 <select data-memory-filter="status" aria-label="经验状态"><option value="active">使用中</option><option value="removed" ${removed?'selected':''}>已移除</option></select><small>${matches.length} 条经验</small></div>
 ${rows||'<p class="record-empty">这个范围暂无经验。</p>'}${page.footer}`;
}
async function loadProjectMemory(section){
 if(section.dataset.loading)return;
 section.dataset.loading='true';
 const list=section.querySelector('.desk-memory-list');
 const state=projectMemoryLists.get(section)||{scope:'all',removed:false,page:1};
 if(!state.records)list.textContent='正在读取审稿经验…';
 try{
  const data=await api('/api/project/memories?project='+encodeURIComponent(section.dataset.project)+'&include_disabled=1');
  state.records=data.memories.filter(m=>m.scope==='personal'||m.project_id===section.dataset.project);
  projectMemoryLists.set(section,state);
  paintProjectMemory(section);
 }catch(error){list.textContent=error.message+' 收起后可重新打开。'}
 finally{delete section.dataset.loading}
}
document.addEventListener('toggle',event=>{
 const section=event.target;
 if(section.matches?.('details.desk-project-memory')&&section.open)return loadProjectMemory(section);
},true);
document.addEventListener('change',e=>{
 const field=e.target.dataset?.memoryFilter;
 if(!field&&e.target.dataset?.pageKind!=='memory')return;
 const section=e.target.closest('.desk-project-memory'),state=projectMemoryLists.get(section);
 if(!state)return;
 if(field==='scope')state.scope=e.target.value;
 if(field==='status')state.removed=e.target.value==='removed';
 state.page=field?1:Number(e.target.value);
 paintProjectMemory(section);
});
document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-action]');
 if(!el||el.disabled||!['memory-page','project-memory-active'].includes(el.dataset.action))return;
 const section=el.closest('.desk-project-memory'),state=projectMemoryLists.get(section);
 if(!state)return;
 if(el.dataset.action==='memory-page'){state.page=Number(el.dataset.page);paintProjectMemory(section);return}
 const m=state.records.find(row=>row.id===el.dataset.id);
 if(!m)return;
 const scope=m.scope==='personal'?'所有项目':learningScope(m.scope,m);
 if(m.enabled&&!confirm(`移除「${m.title}」？适用范围为「${scope}」的稿件将同步停止参考。可在“已移除”中恢复。`))return;
 el.disabled=true;
 try{
  await api('/api/memories/update',{id:m.id,project_id:section.dataset.project,base_version_id:m.version_id,enabled:!m.enabled});
  await loadProjectMemory(section);
 }catch(error){toast(error.message,true)}finally{el.disabled=false}
});
const learningScopes={content_form:'当前内容形式',project:'当前项目',creator:'当前达人',personal:'所有项目'};
const learningUI={busy:false,polling:false};
function learningData(){return detail?.learning||{candidates:[],memories:[],jobs:[]}}
function learningReceiptForRun(runId){
 return (learningData().receipts||[]).filter(r=>r.source_id===runId).map(r=>`<div class="learning-saved-row"><details><summary>${r.status==='undone'?'本次记忆已撤销':r.status==='existing'?'已有相同经验':'已记住'} · ${esc(learningScope(r.scope,r))}</summary><p>${esc(r.content)}</p>${r.status==='saved'&&!r.can_undo?'<small>这条经验后来已有修改，可到管理经验中查看。</small>':''}</details>${r.can_undo?button('撤销','learning-undo','ghost',`data-id="${esc(r.id)}"`):''}</div>`).join('');
}
function learningScope(scope,record={}){const label=learningScopes[scope]||'当前项目',name=record.content_form_name||record.evidence?.content_form_name;return name&&['content_form','creator'].includes(scope)?label+' · '+name:label}
function learningScopeOptions(candidate,compact=false){
 const evidence=candidate.evidence||{},form=candidate.content_form_name||evidence.content_form_name;
 const creator=evidence.creator_id&&detail.creator_id&&evidence.creator_id!==detail.creator_id?'来源达人':detail.creator?.name;
 const names={project:detail.project?.name,creator:creator,content_form:form};
 return Object.entries(learningScopes).filter(([v])=>v!=='content_form'||candidate.content_form_id||evidence.content_form_id).map(([v,label])=>
  `<option value="${v}" ${v===candidate.scope?'selected':''}>${esc(label)}${!compact&&names[v]?' · '+esc(names[v]):''}</option>`).join('');
}
function learningLastRecall(){
 for(const run of detail.runs||[]){const step=run.steps.find(s=>s.stage==='审稿经验检索');if(step){try{return {...JSON.parse(step.content),version:run.snapshot.version}}catch{}}}
 return null;
}
function learningMemoryPanel(){
 const data=learningData(),enabled=data.memories.filter(m=>m.enabled).length;
 const pending=data.candidates.length;
 return `<button type="button" class="memory-entry-link" data-action="learning-manage">
   <span class="memory-entry-icon">${icon('history')}</span><span class="memory-entry-copy"><strong>审稿经验</strong>
   <small>${pending?`${pending} 条待确认 · `:''}${enabled} 条已记住</small></span>${icon('chevron')}</button>`;
}
function learningCandidateCard(c){
 const id=esc(c.id);
 return `<article class="memory-item" data-memory-row="${id}"><div class="memory-item-heading"><h3>${esc(c.title)}</h3><select class="memory-scope-select" data-memory-scope aria-label="适用范围">${learningScopeOptions(c,true)}</select></div>
 <p class="memory-item-text">${esc(c.content)}</p><div class="memory-item-bottom">
 <details class="memory-source"><summary>查看原话 · V${esc(c.evidence.version_number)}</summary><blockquote>${esc(c.quote)}</blockquote></details>
 <div class="memory-actions">${button('记住','learning-confirm','memory-accept',`data-id="${id}"`)}${button('修改','learning-edit','ghost',`data-id="${id}"`)}${button('忽略','learning-dismiss','ghost',`data-id="${id}"`)}</div></div></article>`;
}
function learningCandidatePanel(){
 return learningData().candidates.map(learningCandidateCard).join('')||'<p class="memory-empty">这篇稿件没有待确认的经验。</p>';
}
function learningSavedEntry(m){
 const id=esc(m.id);
 return `<details class="memory-saved" data-memory-row="${id}"><summary><strong>${esc(m.title)}</strong><span class="memory-scope">${esc(learningScope(m.scope,m))}</span>${icon('down')}</summary>
 <p class="memory-item-text">${esc(m.content)}</p><div class="memory-actions">${button('来源与历史','learning-view','ghost',`data-id="${id}"`)}${button('修改','learning-update','ghost',`data-id="${id}"`)}${button(m.enabled?'停用':'重新启用','learning-toggle','ghost',`data-id="${id}"`)}</div></details>`;
}
function learningLibrary(filter){
 const data=learningData(),enabled=data.memories.filter(m=>m.enabled),disabled=data.memories.filter(m=>!m.enabled);
 const groups=[['pending','待确认',data.candidates.length],['saved','已记住',enabled.length]];
 if(disabled.length||filter==='disabled')groups.push(['disabled','已停用',disabled.length]);
 const tabs=groups.map(([id,label,count])=>`<button type="button" data-action="learning-filter" data-filter="${id}" aria-pressed="${filter===id}">${label}<span>${count}</span></button>`).join('');
 const saved=filter==='disabled'?disabled:enabled;
 const list=filter==='pending'?learningCandidatePanel():saved.map(learningSavedEntry).join('')||`<p class="memory-empty">${filter==='disabled'?'没有已停用的经验。':'还没有适用于这篇稿件的经验。在对话里说“记住……”就能保存。'}</p>`;
 const note=filter==='pending'&&data.candidates.length?'选择适用范围后点「记住」。':filter==='saved'&&enabled.length?'这些经验会在相关稿件中按需参考。':'';
 return `<div role="group" aria-label="经验状态" class="memory-filters">${tabs}</div>${note?`<p class="memory-list-note">${note}</p>`:''}<div class="memory-items">${list}</div>`;
}
function learningRecords(){
 const data=learningData(),cases=detail.matching_cases||[],recall=learningLastRecall();
 const latest=recall?`<p>${recall.version.id===detail.current_version_id?'上次审核':'历史 V'+recall.version.number+' 审核'}参考了 ${recall.count??recall.memories?.length??0} 条经验 · ${esc(recall.method||'')}。</p>`:'';
 const jobs=data.jobs.map(j=>`<p>V${esc(j.evidence.version_number)} · ${esc(j.evidence.source_label)} · ${{queued:'等待整理',running:'正在整理',completed:'已整理',failed:'未完成'}[j.status]} ${j.status==='failed'?button('重试','learning-retry','ghost',`data-id="${esc(j.id)}"`):''}${j.error?`<small>${esc(j.error)}</small>`:''}</p>`).join('');
 return `${latest||jobs?`<details class="memory-records"><summary>经验整理记录</summary>${latest}${jobs}</details>`:''}${cases.length?button('查看相关项目案例 · '+cases.length,'show-memory','ghost'):''}`;
}
function learningPaint(){
 const settings=$('[data-action="handoff-settings"]');if(settings)settings.textContent=reviewSettingsLabel();
 const panel=$('#learning-memory');if(panel)panel.innerHTML=learningMemoryPanel();
 for(const receipt of $$('[data-learning-run]'))receipt.innerHTML=learningReceiptForRun(receipt.dataset.learningRun);
}
async function pollLearning(){
 if(learningUI.polling||learningUI.busy||!detail||route().page!=='script'||modalRoot.children.length)return;
 const scriptId=detail.id;learningUI.polling=true;
 try{const state=await api('/api/learning?script='+scriptId);if(detail?.id!==scriptId||route().page!=='script')return;
 if(JSON.stringify(state)!==JSON.stringify(detail.learning)){detail.learning=state;learningPaint()}}
 catch{}finally{learningUI.polling=false}
}
async function learningReload(scriptId){
 const data=await api('/api/learning?script='+scriptId);
 if(detail?.id===scriptId){detail.learning=data;learningPaint()}
}
function learningManager(selected){
 const data=learningData();
 const filter=selected||(data.candidates.length?'pending':data.memories.some(m=>m.enabled)?'saved':data.memories.length?'disabled':'saved');
 showModal('审稿经验',`<div id="memory-library" data-filter="${filter}">${learningLibrary(filter)}</div>${learningRecords()}`,'',false,'learning-manager',detail.id);
}
function paintMemoryFilter(library,filter){
 library.dataset.filter=filter;
 library.innerHTML=learningLibrary(filter);
 library.querySelector('[aria-pressed="true"]')?.focus({preventScroll:true});
}
function learningCandidateModal(id,chosenScope){
 const c=learningData().candidates.find(c=>c.id===id);if(!c)throw new Error('候选已处理，请刷新。');
 showModal('确认这条经验',`${field('经验名称','title',c.title)}<div class="form-row"><label for="memory-content">以后怎样判断</label><textarea id="memory-content" name="content" class="field" maxlength="1500" required>${esc(c.content)}</textarea></div><div class="form-row"><label for="memory-scope">适用范围</label><select id="memory-scope" name="scope" class="field">${learningScopeOptions({...c,scope:chosenScope||c.scope})}</select></div><div class="form-row"><label for="memory-replace">与已有经验的关系</label><select id="memory-replace" name="replace_id" class="field"></select><small>与旧经验冲突时，选择替换。系统会保留旧版本，不会擅自覆盖。</small></div><div class="learning-source"><b>来源 · V${c.evidence.version_number} · ${esc(c.evidence.source_label)}</b><blockquote>${esc(c.quote)}</blockquote></div>`,'确认记住',false,'learning-candidate',id);
 learningReplaceOptions(chosenScope||c.scope);
}
function learningReplaceOptions(scope){const el=$('#memory-replace');if(!el)return;const candidate=learningData().candidates.find(c=>c.id===$('#modal-form')?.dataset.id),formId=candidate?.evidence?.content_form_id||candidate?.content_form_id||null;el.innerHTML='<option value="">新增一条经验</option>'+learningData().memories.filter(m=>m.scope===scope&&(!['creator','content_form'].includes(scope)||(m.content_form_id||null)===formId)).map(m=>`<option value="${m.id}" data-version="${m.version_id}">替换：${esc(m.title)} · V${m.number}${m.enabled?'':'（已停用）'}</option>`).join('')}
function learningUpdateModal(id){
 const m=learningData().memories.find(m=>m.id===id);if(!m)throw new Error('未找到经验，请刷新。');
 const scope=m.source?.project_id===detail.project_id
  ? `<div class="form-row"><label for="saved-memory-scope">适用范围</label><select id="saved-memory-scope" name="scope" class="field">${learningScopeOptions({...m,evidence:m.source})}</select></div>`
  : `<p class="field-help">${esc(learningScope(m.scope,m))}</p>`;
 showModal('修改审稿经验',`${field('经验名称','title',m.title)}<div class="form-row"><label for="memory-content">经验内容</label><textarea id="memory-content" name="content" class="field" required maxlength="1500">${esc(m.content)}</textarea></div>${scope}<label class="check-line"><input type="checkbox" name="enabled" ${m.enabled?'checked':''}>用于后续审核</label><input type="hidden" name="base_version_id" value="${m.version_id}">`,'保存修改',false,'learning-update',id);
}
function learningEvidence(source,withLink=false){
 if(!source?.script_id)return '<small>跨项目通用经验，仅展示已确认规则。</small>';
 return `<small>${esc(source.script_title)} · 稿件 V${esc(source.version_number)}</small><blockquote>${esc(source.quote)}</blockquote>${withLink?`<a href="#script/${esc(source.script_id)}" data-action="close-modal">打开来源稿件 ↗</a>`:''}`;
}
async function learningView(id){
 const scriptId=detail.id,origin=$('#modal-form'),filter=$('#memory-library')?.dataset.filter;
 const m=await api('/api/memories/'+id+'?script='+encodeURIComponent(detail.id));
 if(detail?.id!==scriptId||origin!==$('#modal-form'))return;
 showModal('经验来源与修改历史',`<p class="field-help">${esc(learningScope(m.scope,m))} · 当前版本优先，历史内容保留供核对</p>${m.versions.slice().reverse().map(v=>`<article class="learning-record"><h3>V${v.number} · ${esc(v.payload.title)} ${v.payload.enabled?'':'（停用）'}</h3><p>${esc(v.payload.content)}</p><small>${fmt(v.created_at)}</small>${learningEvidence(v.payload.source,true)}</article>`).join('')}`,'',true);
 if(filter)$('#modal-form .modal-body').insertAdjacentHTML('afterbegin',button('返回经验','learning-manage','ghost',`data-filter="${filter}"`));
}
const LearningOldContext=reviewContextModal;
function learningRecallBody(content){
 const used=JSON.parse(content);
 const explanation=[used.method,used.notice].filter(Boolean).map(esc).join(' · ');
 const memories=(used.memories||[]).map(m=>`<article class="learning-record"><b>${esc(m.title)} · V${esc(m.number)}</b><p>${esc(m.content)}</p><small>${esc(learningScope(m.scope,m))}</small>${learningEvidence(m.source)}</article>`).join('');
 return (explanation?`<p class="field-help">${explanation}</p>`:'')+
  (memories||(used.count?`<p>本轮引用了 ${esc(used.count)} 条已确认经验。</p>`:'<p>本轮未引用已确认经验。</p>'));
}
const LearningOldStep=renderStep;
renderStep=step=>{
 if(step.stage==='审稿经验检索'){
  try{return '<section class="report-block"><h3>本轮使用的审稿经验</h3>'+learningRecallBody(step.content)+'</section>'}catch{}
 }
 return LearningOldStep(step);
};
reviewContextModal=id=>{
 LearningOldContext(id);const run=detail.runs.find(r=>r.id===id),step=run.steps.find(s=>s.stage==='审稿经验检索');
 if(step){try{$('#modal-form .modal-body').insertAdjacentHTML('beforeend','<h3 class="review-modal-section">本轮使用的审稿经验</h3>'+learningRecallBody(step.content))}catch{}}
};
document.addEventListener('submit',async e=>{
 const form=e.target;if(!['learning-candidate','learning-update'].includes(form.dataset.kind))return;
 e.preventDefault();e.stopImmediatePropagation();if(learningUI.busy)return;
 const scriptId=detail.id,submit=$('[type="submit"]',form);learningUI.busy=true;submit.disabled=true;
 try{
  const data=Object.fromEntries(new FormData(form));
  if(form.dataset.kind==='learning-candidate'){
   if(data.replace_id)data.base_version_id=$('#memory-replace').selectedOptions[0].dataset.version;
   await api('/api/memories/confirm',{...data,candidate_id:form.dataset.id});
  }else await api('/api/memories/update',{...data,script_id:scriptId,id:form.dataset.id,enabled:form.elements.enabled.checked});
  await learningReload(scriptId);
  if(form.isConnected&&detail?.id===scriptId){
   const disabled=form.dataset.kind==='learning-update'&&!form.elements.enabled.checked;
   learningManager(disabled?'disabled':'saved');
  }
  toast('经验已保存。');
 }catch(error){if(form.isConnected)$('#modal-error',form).innerHTML=`<div class="form-error">${esc(error.message)}</div>`}finally{learningUI.busy=false;if(submit.isConnected)submit.disabled=false}
},true);
document.addEventListener('change',e=>{if(e.target.id==='memory-scope')learningReplaceOptions(e.target.value)});
document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-action]');if(!el||el.disabled||!el.dataset.action.startsWith('learning-'))return;
 const {action,id}=el.dataset;if(learningUI.busy)return;
 try{
  if(action==='learning-manage'){learningManager(el.dataset.filter);return}
  if(action==='learning-filter'){paintMemoryFilter(el.closest('#memory-library'),el.dataset.filter);return}
  if(action==='learning-view'){await learningView(id);return}
  const chosenScope=el.closest('[data-memory-row]')?.querySelector('[data-memory-scope]')?.value;
  if(action==='learning-edit'){learningCandidateModal(id,chosenScope);return}
  if(action==='learning-update'){learningUpdateModal(id);return}
  learningUI.busy=true;el.disabled=true;const scriptId=detail.id,form=el.closest('#modal-form');
  if(action==='learning-confirm'){
   await api('/api/memories/confirm',{candidate_id:id,scope:chosenScope});toast(chosenScope==='personal'?'已记住，所有项目都会参考。':'已记住，后续相关稿件会参考。');
  }else if(action==='learning-undo'){await api('/api/memories/undo',{receipt_id:id});toast('已撤销本次记忆，历史对话仍保留。')}
  else if(action==='learning-dismiss'){await api('/api/memories/dismiss',{candidate_id:id});toast('已忽略，不会用于后续审核。')}
  else if(action==='learning-toggle'){
   const m=learningData().memories.find(m=>m.id===id);await api('/api/memories/update',{id,script_id:detail.id,base_version_id:m.version_id,enabled:!m.enabled});
  }else if(action==='learning-retry'){await api('/api/learning/retry',{id});toast('已重新开始整理。')}
  await learningReload(scriptId);
  if(form?.isConnected&&form.dataset.kind==='learning-manager'&&detail?.id===scriptId){
   if(action==='learning-retry'){learningManager();return}
   const library=$('#memory-library',form);paintMemoryFilter(library,library.dataset.filter);
  }
 }catch(error){toast(error.message,true)}finally{learningUI.busy=false;if(el.isConnected)el.disabled=false}
});
setInterval(pollLearning,3000);
