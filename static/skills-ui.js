'use strict';
const sLibrary={scope:'available',project:'all',currentProject:'',status:'all',favorites:false,query:'',page:1,busy:false};
try{sLibrary.currentProject=sessionStorage.getItem('skill-project-context')||''}catch{}
const skillPageSize=20;
function projectSkillActions(id){
 return button('查看项目 Skill','skill-library-project','ghost',`data-id="${esc(id)}"`)+button('新建 Skill','new-skill','ghost');
}
function librarySkill(id){return [...S.skills,...(S.deleted_skills||[])].find(s=>s.id===id)}
function skillScopeLabel(s){return s.project_id?'项目 · '+(s.project_name||S.projects.find(p=>p.id===s.project_id)?.name||'原项目'):'通用 · 所有项目'}
function skillCurrentProject(){return S.projects.some(p=>p.id===sLibrary.currentProject)?sLibrary.currentProject:''}
function rememberSkillProject(id){sLibrary.currentProject=S.projects.some(p=>p.id===id)?id:'';try{sessionStorage.setItem('skill-project-context',sLibrary.currentProject)}catch{}}
function openSkillProject(id){rememberSkillProject(id);Object.assign(sLibrary,{scope:'available',project:'all',status:'all',query:'',favorites:false,page:1});closeModal(true);navigate('#skills')}
function skillCreationProject(){
 const r=route();if(r.page==='project')return r.id;if(r.page==='script'&&detail)return detail.project_id;
 if(sLibrary.scope==='general')return '';
 if(sLibrary.scope==='all'&&sLibrary.project!=='all')return sLibrary.project;
 return skillCurrentProject()||null;
}
function skillPurpose(s){return s.content.split('\n').map(x=>x.trim()).filter(x=>x&&!x.startsWith('#'))[0]?.replace(/^[-*>]+\s*/,'').slice(0,160)||'点击查看完整规则'}
function skillLibraryItems(){
 const query=sLibrary.query.trim().toLocaleLowerCase(),project=skillCurrentProject();
 return (sLibrary.scope==='deleted'?(S.deleted_skills||[]):S.skills).filter(s=>
  (sLibrary.scope!=='available'||(s.enabled&&(!s.project_id||s.project_id===project)))&&
  (sLibrary.scope!=='current'||(project&&s.project_id===project))&&
  (sLibrary.scope!=='general'||!s.project_id)&&
  (sLibrary.scope!=='all'||sLibrary.project==='all'||s.project_id===sLibrary.project)&&
  (['deleted','available'].includes(sLibrary.scope)||sLibrary.status==='all'||Boolean(s.enabled)===(sLibrary.status==='enabled'))&&
  (!sLibrary.favorites||s.is_favorite)&&
  (!query||`${s.name} ${s.content} ${skillScopeLabel(s)}`.toLocaleLowerCase().includes(query))).sort((a,b)=>Number(!!b.is_favorite)-Number(!!a.is_favorite));
}
function skillsLibraryResults(){
 const items=skillLibraryItems(),pages=Math.max(1,Math.ceil(items.length/skillPageSize));sLibrary.page=Math.max(1,Math.min(pages,sLibrary.page));
 const start=(sLibrary.page-1)*skillPageSize,shown=items.slice(start,start+skillPageSize),deleted=sLibrary.scope==='deleted';
 const cards=shown.map(s=>`<article class="skill-library-card ${!s.enabled?'is-inactive':''}" role="listitem">
  <div class="skill-card-heading"><span class="skill-card-icon" aria-hidden="true">${icon('skill')}</span><div class="skill-card-identity"><h2><button type="button" class="skills-open" data-action="skill-library-view" data-id="${s.id}"><span>${esc(s.name)}</span></button></h2>
  <p class="skill-card-scope" title="${esc(skillScopeLabel(s))}">${esc(s.project_id?skillScopeLabel(s):'所有项目通用')}</p></div></div>
  <p class="skill-card-purpose">${esc(skillPurpose(s))}</p>
  <div class="skill-card-footer"><span class="skills-status ${deleted?'deleted':s.enabled?'enabled':''}">${deleted?'已删除':s.enabled?'已启用':'已停用'}</span><span class="skills-version">V${s.number}</span>
  ${deleted?button('恢复','skill-library-restore','ghost',`data-id="${s.id}"`):`<button type="button" class="skill-favorite ${s.is_favorite?'selected':''}" data-action="skill-library-favorite" data-id="${s.id}" aria-label="${s.is_favorite?'取消收藏':'收藏'} ${esc(s.name)}" aria-pressed="${!!s.is_favorite}" title="${s.is_favorite?'取消收藏':'收藏 Skill'}">${s.is_favorite?'★':'☆'}</button>
  <details class="skill-card-menu"><summary aria-label="管理 ${esc(s.name)}" title="管理 Skill">···</summary><div class="skill-card-menu-items">${button('编辑','edit-skill','ghost',`data-id="${s.id}"`)}${button(s.enabled?'停用':'启用','skill-library-toggle','ghost',`data-id="${s.id}"`)}${button('删除','skill-library-delete','ghost skill-delete',`data-id="${s.id}"`)}</div></details>`}</div>
 </article>`).join('');
 return `<div class="skills-result-meta" aria-live="polite">${items.length} 个 Skill${pages>1?` · 显示 ${start+1}–${start+shown.length}`:''}</div>${shown.length?`<div class="skill-card-grid" role="list" aria-label="审稿 Skill">${cards}</div>`:empty(deleted?'没有已删除的 Skill':'没有匹配的 Skill',sLibrary.query||sLibrary.favorites?'试试其他搜索词或筛选条件':sLibrary.scope==='current'&&!skillCurrentProject()?'先在上方选择当前项目。':deleted?'删除的 Skill 会放在这里，需要时可以恢复。':'可以新建 Skill，或切换到其他范围查看。')}${pages>1?`<div class="skills-pagination">${button('上一页','skill-library-page','',`data-page="${sLibrary.page-1}" ${sLibrary.page===1?'disabled':''}`)}<span>${sLibrary.page} / ${pages}</span>${button('下一页','skill-library-page','',`data-page="${sLibrary.page+1}" ${sLibrary.page===pages?'disabled':''}`)}</div>`:''}`;
}
skillsView=()=>{
 const project=skillCurrentProject();
 const scopes=[['available','可用于审稿'],['current','项目专属'],['general','通用 Skill'],['all','全部 Skill'],['deleted','已删除']];
 return `<div class="studio-tools-page studio-library">${pageHeading('审稿 Skill','',button(icon('plus')+'新建 Skill','new-skill','primary'))}
 <section class="skills-library">
 <div class="skill-scope-bar" role="group" aria-label="Skill 适用范围">${scopes.map(([value,label])=>`<button type="button" data-action="skill-library-scope" data-scope="${value}" aria-pressed="${sLibrary.scope===value}">${label}</button>`).join('')}</div>
 <div class="library-filter-row"><label class="skills-search">${icon('search')}<input type="search" id="skills-search" aria-label="搜索 Skill 名称或规则内容" placeholder="搜索 Skill 名称或规则内容" value="${esc(sLibrary.query)}"></label>
 ${['available','current'].includes(sLibrary.scope)?`<label class="library-choice"><span>项目</span><select id="skills-current-project"><option value="">选择项目</option>${projectOptions(project)}</select></label>`:''}
 ${sLibrary.scope==='all'?`<label class="library-choice"><span>项目</span><select id="skills-project"><option value="all">所有项目</option>${projectOptions(sLibrary.project)}</select></label>`:''}
 ${!['available','deleted'].includes(sLibrary.scope)?`<label class="library-choice"><span>状态</span><select id="skills-status">${[['all','全部状态'],['enabled','已启用'],['disabled','已停用']].map(([value,label])=>`<option value="${value}" ${sLibrary.status===value?'selected':''}>${label}</option>`).join('')}</select></label>`:''}
 <label class="skills-favorites-filter"><input type="checkbox" id="skills-favorites" ${sLibrary.favorites?'checked':''}>只看收藏</label></div>
 ${sLibrary.scope==='available'&&!project?'<p class="library-filter-note">当前显示通用 Skill。选择项目可一并查看项目专属 Skill。</p>':''}
 <div id="skills-results">${skillsLibraryResults()}</div></section></div>`;
};

const LibraryOriginalSkillModal=skillModal;
skillModal=id=>{
 const s=S.skills.find(s=>s.id===id);if(id&&!s)throw new Error('这个 Skill 已不在当前列表，请刷新查看。');
 LibraryOriginalSkillModal(id);
 if(s)$('#modal-form .modal-body').insertAdjacentHTML('beforeend',`<input type="hidden" name="base_version_id" value="${s.current_version_id}"><input type="hidden" name="base_revision" value="${s.management_revision}">`);
 else{
  const project=skillCreationProject(),select=$('#skill-project');
  select.innerHTML='<option value="" disabled>请选择归属范围</option><option value="general">通用 · 所有项目</option>'+projectOptions(project);
  select.required=true;select.value=project===null?'':project||'general';
  select.insertAdjacentHTML('afterend','<small>仅明确选择“通用”才用于所有项目。导入文件沿用此处归属，切换模型不会改变范围。</small>');
 }
};
function skillLibraryPreview(id){
 const s=librarySkill(id);if(!s)throw new Error('未找到 Skill，请刷新。');
 showModal(s.name,`<div class="skills-preview-meta"><span>${esc(skillScopeLabel(s))}</span><span>V${s.number}</span><span>${s.deleted_at?'已删除':s.enabled?'已启用':'已停用'}</span></div><pre class="pre-wrap skills-full-content">${esc(s.content)}</pre>`,'',true);
}
function skillLibraryDeleteModal(id){
 const s=S.skills.find(s=>s.id===id);if(!s)throw new Error('未找到 Skill，请刷新。');
 showModal('删除 Skill',`<p class="skills-delete-description">将“${esc(s.name)}”移入已删除列表，后续审核不再使用。</p><p class="field-help">历史审稿和规则版本会保留，可在“已删除”中恢复。</p><input type="hidden" name="base_version_id" value="${s.current_version_id}"><input type="hidden" name="base_revision" value="${s.management_revision}">`,'删除 Skill',false,'skill-library-delete',id);
}
async function skillLibraryChange(id,action,version,revision){
 await api('/api/skills/state',{id,action,base_version_id:version,base_revision:revision});
 if(['delete','disable'].includes(action)&&ui.selectedSkills)ui.selectedSkills=ui.selectedSkills.filter(x=>x!==id);
 await refresh();
}
document.addEventListener('input',e=>{if(e.target.id==='skills-search'){sLibrary.query=e.target.value;sLibrary.page=1;$('#skills-results').innerHTML=skillsLibraryResults()}});
document.addEventListener('change',async e=>{
 if(e.target.id==='project-filter'){rememberSkillProject(e.target.value);return}
 if(!['skills-current-project','skills-project','skills-status','skills-favorites'].includes(e.target.id))return;
 if(e.target.id==='skills-current-project')rememberSkillProject(e.target.value);
 else if(e.target.id==='skills-favorites')sLibrary.favorites=e.target.checked;
 else sLibrary[e.target.id==='skills-project'?'project':'status']=e.target.value;
 sLibrary.page=1;
 try{await render();if(route().page==='skills')$('#'+e.target.id)?.focus()}catch(error){toast(error.message,true)}
});
document.addEventListener('click',async e=>{
 document.querySelectorAll('.skill-card-menu[open]').forEach(menu=>{if(!menu.contains(e.target)||e.target.closest('[data-action]'))menu.open=false});
 const el=e.target.closest('[data-action]');if(!el||el.disabled||!el.dataset.action.startsWith('skill-library-')||sLibrary.busy)return;
 const {action,id}=el.dataset;
 try{
  if(action==='skill-library-project'){openSkillProject(id);return}
  if(action==='skill-library-scope'){
   sLibrary.scope=el.dataset.scope;sLibrary.page=1;await render();
   if(route().page==='skills')$('.skill-scope-bar [aria-pressed="true"]')?.focus();
   return;
  }
  if(action==='skill-library-page'){sLibrary.page=Number(el.dataset.page);$('#skills-results').innerHTML=skillsLibraryResults();return}
  if(action==='skill-library-view'){skillLibraryPreview(id);return}
  if(action==='skill-library-delete'){skillLibraryDeleteModal(id);return}
  const s=librarySkill(id);if(!s)throw new Error('未找到 Skill，请刷新。');
  sLibrary.busy=true;el.disabled=true;
  if(action==='skill-library-favorite'){
   await api('/api/skills/favorite',{id,favorite:!s.is_favorite});await refresh();
   if(route().page==='skills'){
    await render();($(`[data-action="skill-library-favorite"][data-id="${CSS.escape(id)}"]`)||$('#skills-favorites'))?.focus();
   }
   return;
  }
  const change=action==='skill-library-restore'?'restore':s.enabled?'disable':'enable';
  await skillLibraryChange(id,change,s.current_version_id,s.management_revision);
  if(route().page==='skills')await render();
  toast(change==='restore'?'已恢复，当前为停用状态。核对规则后可手动启用。':change==='enable'?'Skill 已启用。':'Skill 已停用，后续审核不再使用。');
 }catch(error){toast(error.message,true)}finally{sLibrary.busy=false;if(el.isConnected)el.disabled=false}
});
document.addEventListener('submit',async e=>{
 const form=e.target;if(form.dataset.kind!=='skill-library-delete')return;
 e.preventDefault();e.stopImmediatePropagation();if(sLibrary.busy)return;
 const submit=$('[type="submit"]',form);sLibrary.busy=true;submit.disabled=true;
 try{
  const data=Object.fromEntries(new FormData(form));
  await skillLibraryChange(form.dataset.id,'delete',data.base_version_id,data.base_revision);
  if(form.isConnected)closeModal(true);if(route().page==='skills')await render();
  toast('已移入已删除列表，可以随时恢复。');
 }catch(error){if(form.isConnected)$('#modal-error').innerHTML=`<div class="form-error">${esc(error.message)}</div>`;else toast(error.message,true)}finally{sLibrary.busy=false;if(submit.isConnected)submit.disabled=false}
},true);
document.addEventListener('keydown',e=>{if(e.key==='Escape')document.querySelectorAll('.skill-card-menu[open]').forEach(menu=>{menu.open=false;menu.querySelector('summary').focus()})});

