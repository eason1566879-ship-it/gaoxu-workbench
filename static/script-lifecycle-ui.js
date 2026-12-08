'use strict';
// Archiving closes editing. Customer approval comes from version-bound delivery records.
const lifecycleScopes=new Map();
const lifecycleClosed=s=>!!(s.archived_at||s.status==='approved');
const lifecycleScopeKey=()=>route().page==='project'?'project/'+route().id:'overview';
const lifecycleScope=()=>route().page==='manuscripts'
 ?(route().id==='archived'?'archived':'active')
 :(lifecycleScopes.get(lifecycleScopeKey())||'active');
let archiveReturn='#manuscripts';
function lifecycleSource(scripts){
 const scope=lifecycleScope();
 return scripts.filter(s=>scope==='archived'?lifecycleClosed(s):!lifecycleClosed(s));
}
function lifecycleScopeControl(){
 const archived=lifecycleScope()==='archived';
 const projectId=route().page==='project'?route().id:ui.projectFilter;
 if(!archived&&!S.scripts.some(s=>lifecycleClosed(s)&&(!projectId||projectId==='all'||s.project_id===projectId)))return '';
 return button(archived?(route().page==='manuscripts'?'返回稿件列表':'返回最近稿件'):'查看归档','lifecycle-list-scope','ghost lifecycle-list-scope',`data-value="${archived?'active':'archived'}"`);
}
function lifecycleActions(script){
 const busy=(S.runs||[]).some(r=>r.script_id===script.id&&['queued','running'].includes(r.status));
 const action=(operation,label)=>button(label,'lifecycle-change','ghost',`data-id="${esc(script.id)}" data-operation="${operation}" ${busy?'disabled':''}`);
 return (lifecycleClosed(script)?action('reopen','继续修改'):action('finish','内部归档'))+action('delete','删除');
}
function lifecycleRowMenu(script){
 const move=route().page==='project'&&!lifecycleClosed(script)?contentFormMoveAction(script):'';
 return `<details class="lifecycle-row-menu"><summary aria-label="管理稿件 ${esc(script.title)}" title="更多操作"><span aria-hidden="true">⋯</span></summary><div class="lifecycle-row-options">${move}${lifecycleActions(script)}</div></details>`;
}
function lifecycleSidebarTrigger(script){return `<button type="button" class="project-script-menu-trigger" data-action="lifecycle-sidebar-menu" data-id="${esc(script.id)}" aria-label="管理稿件 ${esc(script.title)}" aria-haspopup="menu" aria-expanded="false" title="更多操作"><span aria-hidden="true">⋯</span></button>`}
let lifecycleSidebarMenu=null,lifecycleSidebarAnchor=null;
function lifecycleCloseSidebarMenu(restoreFocus=false){
 lifecycleSidebarMenu?.remove();lifecycleSidebarMenu=null;
 if(lifecycleSidebarAnchor?.isConnected){lifecycleSidebarAnchor.setAttribute('aria-expanded','false');if(restoreFocus)lifecycleSidebarAnchor.focus({preventScroll:true})}
 lifecycleSidebarAnchor=null;
}
function lifecycleOpenSidebarMenu(anchor){
 if(lifecycleSidebarAnchor===anchor){lifecycleCloseSidebarMenu();return}
 lifecycleCloseSidebarMenu();const project=anchor.dataset.action==='project-manage';
 const script=project?S.projects.find(p=>p.id===anchor.dataset.id):lifecycleFind(anchor.dataset.id);if(!script)return;
 const menu=document.createElement('div');menu.className='sidebar-manuscript-menu';menu.setAttribute('role','menu');menu.setAttribute('aria-label','稿件操作');
 if(project)menu.setAttribute('aria-label','项目操作');
 menu.innerHTML=project?['archived','deleted'].map((status,i)=>button(['归档项目','删除项目'][i],'project-visibility','ghost',`data-id="${esc(script.id)}" data-status="${status}"`)).join(''):lifecycleActions(script);menu.querySelectorAll('button').forEach(b=>b.setAttribute('role','menuitem'));
 document.body.appendChild(menu);lifecycleSidebarMenu=menu;lifecycleSidebarAnchor=anchor;anchor.setAttribute('aria-expanded','true');
 lifecyclePositionMenu(menu,anchor);
 menu.querySelector('button:not(:disabled)')?.focus({preventScroll:true});
}
function lifecyclePositionMenu(menu,anchor){
 const rect=anchor.getBoundingClientRect(),bounds=menu.getBoundingClientRect();
 menu.style.left=Math.max(8,Math.min(rect.right-bounds.width,window.innerWidth-bounds.width-8))+'px';
 menu.style.top=Math.max(8,rect.bottom+bounds.height+8<=window.innerHeight?rect.bottom+5:rect.top-bounds.height-5)+'px';
}
function lifecycleCloseRowMenu(restoreFocus=false){
 const menu=$('.lifecycle-row-menu[open]');if(!menu)return;
 menu.open=false;
 if(restoreFocus)menu.querySelector('summary').focus({preventScroll:true});
}
projectNavScripts=projectId=>S.scripts.filter(s=>s.project_id===projectId&&!lifecycleClosed(s));
const LifecycleTable=scriptTable;
scriptTable=scripts=>LifecycleTable(lifecycleSource(scripts));
const LifecycleTaskPanel=taskPanel;
taskPanel=(scripts,project=false)=>LifecycleTaskPanel(lifecycleSource(scripts),project);
const LifecycleTools=reviewManuscriptTools;
reviewManuscriptTools=()=>lifecycleClosed(detail)?`<div class="review-manuscript-tools"><span>已归档 · 只读</span><a href="/api/export?script=${encodeURIComponent(detail.id)}" download>导出记录</a></div>`:LifecycleTools();
const LifecycleGallery=mediaGallery;
mediaGallery=(...args)=>{const html=LifecycleGallery(...args);return lifecycleClosed(detail)?html.replace(/<button\b[^>]*data-action="(?:remove-media|extract-audio)"[^>]*>[\s\S]*?<\/button>/g,''):html};
const LifecycleEditor=editorView;
function archivedDelivery(){
 const {rounds,confirmations}=deliveryData();
 const workflow=workflowData(),sent=new Map((workflow.sent||[]).map(s=>[s.opinion_id,s]));
 const opinions=(workflow.opinions||[]).map(o=>`<article><h4>反馈第 ${o.revision} 版 · 稿件 V${workflowVersion(o.version_id)}</h4><small>${sent.has(o.id)?(sent.get(o.id).via_feishu?'已写回飞书 · ':'已手动发出 · ')+fmt(sent.get(o.id).created_at,true):'本地已留档 · '+fmt(o.created_at,true)}</small><p class="pre-wrap">${esc(o.text.slice(0,220))}${o.text.length>220?'…':''}</p>${button('查看 / 复制 / 导出','flow-opinion','ghost',`data-id="${esc(o.id)}"`)}</article>`).join('');
 const confirmed=confirmations.map(c=>`<article><h4>${esc(phaseNames[c.phase])} · V${versionNumber(c.version_id)}</h4><small>${fmt(c.created_at,true)}</small><p class="pre-wrap">${esc(c.note)}</p></article>`).join('');
 const history=rounds.map(r=>{
  const items=r.items.map(i=>`<article class="feedback-item"><h4>${esc(i.location||'客户意见')} · ${esc(feedbackStatuses[i.status])}</h4>${i.quote?`<blockquote>${esc(i.quote)}</blockquote>`:''}<p class="pre-wrap">${esc(i.text)}</p>${i.evidence_id?`<a href="/api/feedback/evidence/${encodeURIComponent(i.evidence_id)}" download>下载关联原件</a>`:''}</article>`).join('');
  const files=r.evidence.map(e=>`<p><a href="/api/feedback/evidence/${encodeURIComponent(e.id)}" download>${esc(e.name)}</a></p>`).join('');
  return `<details><summary>第 ${r.number} 轮 · ${esc(phaseNames[r.phase])} · 客户查看 V${versionNumber(r.source_version_id)} · ${r.status==='ready'?'已冻结':'收集中'}</summary>${items||'<p class="field-help">本轮未录入客户意见。</p>'}${files?`<h4>原始附件</h4>${files}`:''}</details>`;
 }).join('');
 return `<details class="lifecycle-history"><summary>交付记录 · ${(workflow.opinions||[]).length} 份已确认反馈 · ${confirmations.length} 次客户确认 · ${rounds.length} 轮反馈</summary><h3>已确认反馈</h3>${opinions||'<p class="field-help">尚无已确认反馈。</p>'}<h3>客户确认</h3>${confirmed||'<p class="field-help">尚无客户确认记录。</p>'}<h3>意见轮次与附件</h3>${history||'<p class="field-help">尚无客户反馈轮次。</p>'}</details>`;
}
editorView=()=>{
 if(!lifecycleClosed(detail))return LifecycleEditor();
 reviewState.editing=false;
 const approved={};
 for(const record of deliveryData().confirmations){
  if(!approved[record.phase])approved[record.phase]=versionNumber(record.version_id);
 }
 const label=customerApprovalLabel(approved);
 const conversation=detail.runs.slice().reverse().map(r=>`<section class="review-turn"><div class="review-turn-meta">V${r.snapshot.version.number} · ${fmt(r.created_at)}</div><div class="review-user-message">${esc(r.snapshot.instruction||'审核这篇稿件')}</div>${reviewActivity(r)}<div class="review-markdown">${reviewRichText(r.steps.filter(s=>['审核报告','审核对话','AI 改稿','改稿复核'].includes(s.stage)).map(s=>s.content).join('\n\n'))}</div></section>`).join('');
 return `<section class="review-page"><header class="review-page-heading"><div><h1>${esc(detail.title)} <span class="review-version">V${detail.versions.at(-1).number}</span></h1><p>${esc(detail.creator.name)} · 已归档　<span class="archive-approval">${esc(label)}</span></p></div><div class="review-heading-actions">${lifecycleActions(detail)}<a class="btn ghost" href="#project/${detail.project_id}">返回项目</a></div></header><div class="review-layout"><section class="review-manuscript">${reviewDocument()}${archivedDelivery()}<details class="lifecycle-history"><summary>版本与操作记录 · ${detail.versions.length} 版</summary>${detail.versions.slice().reverse().map(v=>`<details><summary>V${v.number} · ${esc(v.note||'')} · ${fmt(v.created_at)}</summary><div class="pre-wrap">${esc(v.content)}</div></details>`).join('')}${(detail.events||[]).map(e=>`<p>${fmt(e.created_at)} · ${esc(e.action)} · ${esc(e.detail)}</p>`).join('')}</details></section><aside class="review-agent"><div class="review-agent-heading"><h2>历史审稿对话</h2></div><div class="review-conversation">${conversation||'<p class="field-help">这份稿件没有审稿对话。</p>'}</div></aside></div></section>`;
};
function lifecycleRequireSaved(){requireSaved();if($('#review-message')?.value.trim())throw new Error('对话框还有未发送的内容，请先发送或自行保留后再操作。')}
function lifecycleFind(id){return detail?.id===id?detail:S.scripts.find(s=>s.id===id)}
async function lifecycleApply(id,operation,snapshot=null){
 lifecycleRequireSaved();const s=snapshot||lifecycleFind(id);if(!s)throw new Error('找不到稿件，请刷新后重试。');
 const payload={script_id:id,action:operation,base_version_id:s.current_version_id,base_revision:s.lifecycle_revision||0};
 if(operation==='finish')payload.base_feedback=snapshot?feedbackRevisions(s.delivery.rounds):[];
 try{await api('/api/scripts/lifecycle',payload)}
 catch(error){
  if(operation!=='finish'||error.status!==409)throw error;
  const latest=await api('/api/scripts/'+id);
  if(lifecycleClosed(latest)||latest.current_version_id!==s.current_version_id||latest.lifecycle_revision!==s.lifecycle_revision||
    JSON.stringify(feedbackRevisions(latest.delivery.rounds))===JSON.stringify(payload.base_feedback))throw error;
  const summary=archiveFeedbackSummary(latest.delivery.rounds);
  const changes=archiveFeedbackChanges(snapshot?.delivery.rounds||[],latest.delivery.rounds);
  showModal('核对客户意见后归档',`<p>${esc(latest.title)} · V${latest.versions.at(-1).number}</p><div role="status" class="notice pre-wrap">${esc(summary||'当前没有待处理的客户意见。')}</div><details ${snapshot?'open':''}><summary>${snapshot?'核对期间的反馈更新':'查看轮次与附件'}</summary><p class="pre-wrap">${esc(changes)}</p></details><p>确认后稿件会进入已归档，可在归档列表查看完整记录。</p>`,'已核对意见，内部归档',false,'lifecycle-finish',id);
  $('#modal-form').archiveScript=latest;
  return;
 }
 if(operation==='finish'&&snapshot)closeModal(true);
 await refresh();await render();
 toast({finish:'已内部归档，可在“查看归档”中找回。',reopen:'已恢复为进行中，可以继续修改。'}[operation]);
}
function inactiveProjectList(){
 const groups=[['archived','已归档'],['deleted','回收站']];
 const html=groups.map(([status,title])=>{
   const list=(S.inactive_projects||[]).filter(p=>p.status===status);
   return list.length?`<section><h3>${title}</h3>${list.map(p=>`<div class="inactive-project"><span>${esc(p.name)}</span>${button('恢复项目','project-visibility','ghost',`data-id="${esc(p.id)}" data-status="active"`)}</div>`).join('')}</section>`:'';
 }).join('');
 showModal('归档与回收站',html||'<p>这里暂时没有项目。</p>','');
}
document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-action="project-inactive"],[data-action="project-visibility"]');if(!el)return;
 e.preventDefault();e.stopImmediatePropagation();lifecycleCloseSidebarMenu();
 if(el.dataset.action==='project-inactive'){inactiveProjectList();return}
 const {id,status}=el.dataset;
 const p=[...S.projects,...(S.inactive_projects||[])].find(p=>p.id===id);if(!p)return;
 try{
   lifecycleRequireSaved();
   if(status==='deleted'&&!confirm('将「'+p.name+'」及其稿件移至项目回收站？可以在项目空间恢复。'))return;
   el.disabled=true;
   const leave=route().page==='project'&&route().id===id||route().page==='script'&&detail?.project_id===id;
   await api('/api/project/visibility',{id,previous:p.status||'active',status});
   await refresh();closeModal(true);
   if(ui.projectFilter===id)ui.projectFilter='all';
   if(leave)navigate('#projects');else await render();
   toast(status==='active'?'项目已恢复':status==='deleted'?'项目已移至回收站':'项目已归档');
 }catch(err){toast(err.message,true)}finally{el.disabled=false}
},true);
document.addEventListener('click',async e=>{
 const summary=e.target.closest('.lifecycle-row-menu summary'),opened=$('.lifecycle-row-menu[open]');
 if(opened&&(!opened.contains(e.target)||e.target.closest('button')))lifecycleCloseRowMenu(opened.contains(e.target));
 if(summary){
  e.preventDefault();e.stopImmediatePropagation();lifecycleCloseSidebarMenu();
  const menu=summary.parentElement;menu.open=!menu.open;
  if(menu.open)lifecyclePositionMenu(menu.querySelector('.lifecycle-row-options'),summary);
  return;
 }
 const scope=e.target.closest('[data-action="lifecycle-list-scope"]');
 if(scope){
  e.preventDefault();e.stopImmediatePropagation();
  if(route().page==='manuscripts'){
   if(scope.dataset.value==='archived'){
    archiveReturn=location.hash;
    listViews.set('#manuscripts/archived',{projectFilter:ui.projectFilter,search:ui.search});
    navigate('#manuscripts/archived');
   }else navigate(archiveReturn);
   return;
  }
  lifecycleScopes.set(lifecycleScopeKey(),scope.dataset.value);await render();
  $('[data-action="lifecycle-list-scope"]')?.focus({preventScroll:true});return;
 }
 const trigger=e.target.closest('[data-action="lifecycle-sidebar-menu"],[data-action="project-manage"]');
 if(trigger){e.preventDefault();e.stopImmediatePropagation();lifecycleOpenSidebarMenu(trigger);return}
 if(lifecycleSidebarMenu&&!lifecycleSidebarMenu.contains(e.target))lifecycleCloseSidebarMenu();
 const el=e.target.closest('[data-action="lifecycle-change"]');if(!el||el.disabled)return;
 e.preventDefault();e.stopImmediatePropagation();
 lifecycleCloseSidebarMenu();
 try{
  lifecycleRequireSaved();const {id,operation}=el.dataset,s=lifecycleFind(id);if(!s)throw new Error('找不到稿件，请刷新后重试。');
  if(operation==='delete'){
   showModal('彻底删除稿件',`<p>彻底删除「${esc(s.title)}」？</p><p>将清除本地原稿、素材、全部版本、审稿对话及由本稿产生的记忆和关联样稿。删除后无法恢复。</p><p>通过客户意见手动另存的独立项目案例及复制到案例中的客户原话，仍保存在项目案例库。</p><p class="field-help">飞书原文、其他稿件、项目要求、通用 Skill，以及独立导出和备份文件会保留。</p>`,'彻底删除',false,'lifecycle-delete',id);
   Object.assign($('#modal-form').dataset,{base:s.current_version_id,revision:String(s.lifecycle_revision||0),project:s.project_id});return;
  }
  el.disabled=true;await lifecycleApply(id,operation);
 }catch(error){toast(error.message,true)}finally{if(el.isConnected)el.disabled=false}
},true);

document.addEventListener('keydown',e=>{
 const rowMenu=e.key==='Escape'&&e.target.closest?.('.lifecycle-row-menu[open]');
 if(rowMenu){
  e.preventDefault();e.stopImmediatePropagation();rowMenu.open=false;rowMenu.querySelector('summary').focus();return;
 }
 if(!lifecycleSidebarMenu)return;
 if(e.key==='Escape'){e.preventDefault();e.stopImmediatePropagation();lifecycleCloseSidebarMenu(true);return}
 if(e.key==='Tab'){lifecycleCloseSidebarMenu(true);return}
 if(['ArrowDown','ArrowUp','Home','End'].includes(e.key)){
  e.preventDefault();e.stopImmediatePropagation();const items=[...lifecycleSidebarMenu.querySelectorAll('button:not(:disabled)')];if(!items.length)return;
  const index=items.indexOf(document.activeElement),next=e.key==='Home'?0:e.key==='End'?items.length-1:(index+(e.key==='ArrowUp'?-1:1)+items.length)%items.length;items[next].focus();
 }
},true);
document.addEventListener('focusin',e=>{
 const menu=$('.lifecycle-row-menu[open]');if(menu&&!menu.contains(e.target))lifecycleCloseRowMenu();
});
window.addEventListener('resize',()=>{lifecycleCloseSidebarMenu();lifecycleCloseRowMenu()});
window.addEventListener('hashchange',()=>lifecycleCloseSidebarMenu());
document.addEventListener('scroll',e=>{
 if(lifecycleSidebarMenu&&!lifecycleSidebarMenu.contains(e.target))lifecycleCloseSidebarMenu();
 const menu=$('.lifecycle-row-menu[open]');
 if(menu&&!menu.contains(e.target))lifecycleCloseRowMenu(menu.contains(document.activeElement));
},true);
document.addEventListener('submit',async e=>{
 const form=e.target;if(!['lifecycle-delete','lifecycle-finish'].includes(form.dataset.kind))return;
 e.preventDefault();e.stopImmediatePropagation();const submit=$('[type="submit"]',form);if(submit.disabled)return;submit.disabled=true;
 try{
  if(form.dataset.kind==='lifecycle-finish'){await lifecycleApply(form.dataset.id,'finish',form.archiveScript);return}
  lifecycleRequireSaved();const result=await api('/api/scripts/lifecycle',{script_id:form.dataset.id,action:'delete',base_version_id:form.dataset.base,base_revision:Number(form.dataset.revision)});
  const id=form.dataset.id,pid=form.dataset.project;closeModal(true);
  if(typeof handoffCache!=='undefined'){for(const key of handoffCache.keys())if(key.startsWith(id+':'))handoffCache.delete(key);if(handoffDraft?.script_id===id)handoffDraft=null}
  if(typeof reviewDraftStorage!=='undefined'){try{await reviewDraftStorage.purge(id)}catch{toast('稿件已删除，浏览器中的截图缓存未能清理。',true)}}
  else delete reviewState.drafts[id];
  if(workflowDraft?.script_id===id)workflowDraft=null;
  if(detail?.id===id){detail=null;reviewState.scriptId=null}
  await refresh();if(route().page==='script'&&route().id===id)navigate('#project/'+pid);else await render();
  toast(result.space_reclaimed?'已彻底删除，关联记忆已清除，数据库空间已回收。':'已彻底删除；数据库正被占用，空闲页已可复用，文件压缩未完成。',!result.space_reclaimed);
 }catch(error){const box=$('#modal-error');if(box)box.innerHTML=`<p class="form-error">${esc(error.message)}</p>`;else toast(error.message,true)}finally{if(submit.isConnected)submit.disabled=false}
},true);

