'use strict';
// Business content forms are independent of file format and image/video media type.
const contentFormSelection={};
function projectContentForms(projectId){return (S.content_forms||[]).filter(f=>f.project_id===projectId)}
function selectedContentForm(projectId){const id=contentFormSelection[projectId]||'all';return ['all','unclassified'].includes(id)||projectContentForms(projectId).some(f=>f.id===id)?id:'all'}
function formFilteredScripts(scripts,projectId){const id=selectedContentForm(projectId);return scripts.filter(s=>id==='all'||(id==='unclassified'?!s.content_form_id:s.content_form_id===id))}
function contentFormOptions(projectId,selected='',emptyLabel='未分类 · 暂用项目通用要求'){
 return `<option value="" ${!selected?'selected':''}>${esc(emptyLabel)}</option>`+projectContentForms(projectId).map(f=>`<option value="${esc(f.id)}" ${f.id===selected?'selected':''}>${esc(f.name)}</option>`).join('');
}
function contentFormField(projectId,selected='',id='script-content-form',emptyLabel){return `<div class="form-row"><label for="${id}">内容形式</label><select class="field" name="content_form_id" id="${id}">${contentFormOptions(projectId,selected,emptyLabel)}</select><small>按内容形式加载结构、口吻和审稿经验；不按 Word、Excel 等文件格式分类。</small></div>`}
function intakeContentFormField(projectId,selected){
 return `<div class="form-row">
  <div class="intake-form-heading"><label id="intake-form-label" for="script-content-form">内容形式</label>
   <button type="button" id="intake-form-toggle" class="btn ghost" data-action="content-form-inline" aria-expanded="false" aria-controls="intake-form-editor" ${projectId?'':'disabled'}>＋ 新建形式</button></div>
  <select class="field" id="script-content-form" name="content_form_id">${contentFormOptions(projectId,selected)}</select>
  <div id="intake-form-editor" hidden>
   <input class="field" id="intake-form-name" name="new_content_form_name" maxlength="100" placeholder="例如：产品测评" disabled>
   <details><summary>形式要求（选填）</summary><textarea class="field" aria-label="形式要求" name="new_content_form_brief" maxlength="100000" rows="2" placeholder="同类稿件需要遵守的要求" disabled></textarea></details>
   <small>保存稿件时创建，同项目下次可直接选用。</small>
  </div>
 </div>`;
}
function setIntakeFormEditor(open){
 const editor=$('#intake-form-editor'),toggle=$('#intake-form-toggle');
 if(!editor||!toggle)return;
 const select=$('#script-content-form'),name=$('#intake-form-name'),label=$('#intake-form-label');
 select.hidden=select.disabled=open;
 editor.hidden=!open;
 name.disabled=editor.querySelector('textarea').disabled=!open;
 name.required=open;
 label.htmlFor=open?name.id:select.id;
 label.textContent=open?'新形式名称':'内容形式';
 toggle.textContent=open?'选择已有形式':'＋ 新建形式';
 toggle.setAttribute('aria-expanded',String(open));
 if(open)name.focus();
}
function contentFormsPanel(projectId,scripts){
 const forms=projectContentForms(projectId),selected=selectedContentForm(projectId),current=forms.find(f=>f.id===selected);
 const choices=[{id:'all',name:'全部稿件',count:scripts.length},{id:'unclassified',name:'未分类',count:scripts.filter(s=>!s.content_form_id).length},...forms.map(f=>({...f,count:scripts.filter(s=>s.content_form_id===f.id).length}))];
 const folders=choices.map(f=>{
  const custom=!['all','unclassified'].includes(f.id),active=selected===f.id;
  const choose=button((custom?icon('folder'):'')+`<span>${esc(f.name)}</span><small>${f.count}</small>`,'content-form-select',active?'selected':'',`data-project="${projectId}" data-id="${esc(f.id)}" aria-pressed="${active}"`);
  return custom?`<div class="content-form-folder ${active?'selected':''}">${choose}${button(icon('edit'),'content-form-edit','content-form-edit-button',`data-id="${esc(f.id)}" aria-label="重命名或编辑内容形式：${esc(f.name)}" title="重命名 / 编辑要求"`)}</div>`:choose;
 }).join('');
 const description=current?`<div class="content-form-brief"><strong>${esc(current.name)} · 专属要求</strong><p>${esc(current.brief||'可选填这组稿件的具体约定，例如开场场景、时长或必须保留的表达。')}</p><small>本组具体要求自动用于同组稿件；通用审稿方法在 Skills 中维护，无需重复填写。</small></div>`:!forms.length?'<p class="content-forms-empty">先新建「剧情」「测评」等内容形式，再从稿件行末的「⋯ → 移动到…」归类。</p>':selected==='unclassified'?'<p class="content-forms-empty">从稿件行末的「⋯ → 移动到…」选择内容形式。</p>':'';
 return `<section class="panel content-forms-panel"><div class="panel-head"><div><h2>内容形式</h2><p class="field-help">同一项目内，按不同内容方向归档与审稿。</p></div><div class="content-forms-actions">${typeof styleReferenceEntry==='function'?styleReferenceEntry(projectId,current?{formId:current.id}:{}):''}${button(icon('plus')+'新建内容形式','content-form-new','',`data-project="${projectId}"`)}</div></div><nav class="content-form-folders" aria-label="内容形式分组">${folders}</nav>${description}</section>`;
}
const FormsTaskPanel=taskPanel;
taskPanel=(scripts,project=false)=>{
 if(!project)return FormsTaskPanel(scripts,false);
 const id=route().id,forms=contentFormsPanel(id,scripts);
 if(!(S.scripts||[]).some(s=>s.project_id===id))return '<details class="empty-project-options"><summary>管理内容形式与样稿</summary>'+forms+'</details>';
 const selected=selectedContentForm(id);
 const formName=projectContentForms(id).find(f=>f.id===selected)?.name||'未分类';
 const summary=selected==='all'?'内容形式与样稿':'内容形式 · '+formName;
 const groups=`<details class="empty-project-options" ${selected==='all'?'':'open'}><summary>${esc(summary)}</summary>${forms}</details>`;
 return FormsTaskPanel(formFilteredScripts(scripts,id),true)+groups;
};
const FormsScriptTable=scriptTable;
scriptTable=scripts=>{
 const r=route(),list=r.page==='project'?formFilteredScripts(scripts,r.id):scripts;
 return FormsScriptTable(list);
};

function contentFormModal(id,projectId){
 const f=(S.content_forms||[]).find(f=>f.id===id),pid=f?.project_id||projectId||activeProject();
 if(!S.projects.some(p=>p.id===pid))throw new Error('请先进入一个项目。');
 showModal(f?'编辑内容形式':'新建内容形式',`<input type="hidden" name="project_id" value="${pid}">${field('形式名称','name',f?.name||'','例如：剧情、测评、生活分享')}<div class="form-row"><label for="content-form-brief">本组具体要求（选填）</label><textarea id="content-form-brief" class="field large-text" name="brief" maxlength="100000" placeholder="例如：这组统一从通勤场景切入；时长控制在 60 秒；保留达人原有的口头禅。">${esc(f?.brief||'')}</textarea><small>只填这组稿件的具体约定。通用审稿方法在 Skills 中维护，不必重复填写；项目通用要求仍然生效。</small></div>`,'保存内容形式',true,'content-form',f?.id||'');
 if(f)$('#modal-form').dataset.editBase=JSON.stringify({name:f.name,brief:f.brief});
}
function contentFormMoveAction(script){
 return button(icon('folder')+'移动到…','content-form-move','content-form-move',`data-id="${esc(script.id)}" aria-label="移动稿件：${esc(script.title)}" title="移动到内容形式"`);
}
function assignContentForm(scriptId){
 requireSaved();const script=scriptId?S.scripts.find(s=>s.id===scriptId):detail;
 if(!script)throw new Error('这份稿件已不存在，请刷新后重试。');
 const forms=projectContentForms(script.project_id);
 showModal('移动到内容形式',`<p class="field-help">稿件：${esc(script.title)}</p>`+contentFormField(script.project_id,script.content_form_id||'','assign-content-form')+(forms.length?'':'<p class="field-help">本项目还没有自建内容形式，请先在项目页新建。</p>')+'<p class="field-help">只调整归属，原稿与历史记录保留；下一次审稿使用目标形式的要求。</p>','确认移动',false,'content-form-assign',script.id);
 Object.assign($('#modal-form').dataset,{base:script.current_version_id,originalForm:script.content_form_id||'',project:script.project_id,fromList:String(!!scriptId)});
}
const FormsIntake=reviewIntake;
reviewIntake=(mode,isNew=false)=>{
 FormsIntake(mode,isNew);if($('#modal-form')?.dataset.kind!=='review-intake'||!$('#script-project'))return;
 const pid=$('#script-project').value,selected=selectedContentForm(pid);
 $('#intake-extra-fields')?.insertAdjacentHTML('beforeend',intakeContentFormField(pid,['all','unclassified'].includes(selected)?'':selected));
};
const FormsEditor=editorView;
const FormsPageActions=workflowPanel;
workflowPanel=()=>{
 const actions=FormsPageActions();
 if(detail.content_form)return actions;
 return actions.replace('<div class="workflow-page-menu">','<div class="workflow-page-menu">'+button('设置内容形式','content-form-assign','ghost'));
};
editorView=()=>{
 const html=FormsEditor(),form=detail.content_form;
 if(!form)return html;
 return html.replace('</p></div><div class="review-heading-actions">',`${button(esc(form.name),'content-form-assign','ghost content-form-tag','title="设置这份稿件的内容形式"')}</p></div><div class="review-heading-actions">`);
};
const FormsHandoffContext=handoffContext;
handoffContext=()=>FormsHandoffContext().replace('</details>',`${detail.content_form?`<h3>内容形式 · ${esc(detail.content_form.name)}</h3><p>${esc(detail.content_form.brief||'尚未填写专属要求')}</p>${button('编辑形式要求','content-form-edit','ghost',`data-id="${detail.content_form.id}"`)}`:'<p class="field-help">尚未分类，仅加载项目通用要求。可在稿件标题下选择内容形式。</p>'}</details>`);
const FormsContextModal=reviewContextModal;
reviewContextModal=id=>{FormsContextModal(id);const f=detail.runs.find(r=>r.id===id)?.snapshot.content_form;$('#modal-form .modal-body').insertAdjacentHTML('beforeend',`<h3 class="review-modal-section">本轮内容形式</h3>${f?`<p>${esc(f.name)}</p><p class="pre-wrap">${esc(f.brief||'未填写专属要求')}</p>`:'<p class="field-help">本轮未指定内容形式。</p>'}`)};
const FormsCaseModal=caseModal;
caseModal=id=>{FormsCaseModal(id);if($('#modal-form')?.dataset.kind!=='case')return;const c=S.cases.find(c=>c.id===id),pid=$('#case-project-field').value;$('#case-project-field').closest('.form-grid').insertAdjacentHTML('afterend',contentFormField(pid,c?c.content_form_id||'':detail?.project_id===pid?detail.content_form_id||'':'','case-content-form','项目通用 · 各内容形式均可参考'))};
const FormsRemember=reviewRemember;
reviewRemember=id=>{FormsRemember(id);const select=$('#case-content-form');if(select)select.value=detail.runs.find(r=>r.id===id)?.snapshot.content_form?.id||''};
const FormsCaseCard=caseCard;
caseCard=(c,...args)=>`<div class="content-form-case"><div class="content-form-case-scope">${esc(caseScopeLabel(c))}</div>${FormsCaseCard(c,...args)}</div>`;

document.addEventListener('change',e=>{
 if(e.target.id==='script-project'&&$('#script-content-form')){
  $('#script-content-form').innerHTML=contentFormOptions(e.target.value);
  const editor=$('#intake-form-editor');
  if(editor){
   setIntakeFormEditor(false);
   $('#intake-form-name').value='';
   editor.querySelector('textarea').value='';
   editor.querySelector('details').open=false;
   $('#intake-form-toggle').disabled=!e.target.value;
  }
 }
 if(e.target.id==='case-project-field'&&$('#case-content-form'))$('#case-content-form').innerHTML=contentFormOptions(e.target.value,'','项目通用 · 各内容形式均可参考');
});
document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-action]');if(!el||el.disabled||!el.dataset.action.startsWith('content-form-'))return;
 const {action,id,project}=el.dataset;
 try{
  if(action==='content-form-inline')setIntakeFormEditor($('#intake-form-editor').hidden);
  if(action==='content-form-new')contentFormModal(null,project);
  if(action==='content-form-edit')contentFormModal(id);
  if(action==='content-form-assign')assignContentForm();
  if(action==='content-form-move')assignContentForm(id);
  if(action==='content-form-select'){contentFormSelection[project]=id;ui.filter='all';ui.projectFilter='all';ui.search='';await render()}
 }catch(error){toast(error.message,true)}
});
document.addEventListener('submit',async e=>{
 const form=e.target,kind=form.dataset.kind;if(!['content-form','content-form-assign'].includes(kind))return;
 e.preventDefault();e.stopImmediatePropagation();const submit=$('[type="submit"]',form);if(submit.disabled)return;submit.disabled=true;
 try{
  const data=Object.fromEntries(new FormData(form));
  if(kind==='content-form'){
   const result=await api(form.dataset.id?'/api/content-form/update':'/api/content-forms',{...data,...(form.dataset.id?{id:form.dataset.id,base:JSON.parse(form.dataset.editBase)}:{})});
   if(!form.dataset.id&&route().page==='project')contentFormSelection[data.project_id]=result.id;
  }else{
   requireSaved();await api('/api/script/content-form',{script_id:form.dataset.id,base_version_id:form.dataset.base,base:{content_form_id:form.dataset.originalForm||null},content_form_id:data.content_form_id||null});
   if(form.dataset.fromList==='true'&&route().page==='project'&&route().id===form.dataset.project){contentFormSelection[form.dataset.project]=data.content_form_id||'unclassified';ui.filter='all';ui.projectFilter='all';ui.search=''}
  }
  closeModal(true);await refresh();await render();toast(kind==='content-form'?'内容形式已保存。':'稿件归属已保存，后续审稿使用对应要求。');
 }catch(error){
  if(!form.isConnected)toast(error.message,true);
  else if(kind==='content-form-assign'&&error.currentFields){
   const current=error.currentFields,choice=form.elements.content_form_id.selectedOptions[0].textContent;
   $('#modal-error').textContent='另一窗口已将稿件归入「'+current.name+'」。你选择的是「'+choice+'」，请核对后再移动。';
   form.dataset.originalForm=current.content_form_id||'';
   submit.textContent='核对后确认移动';
  }else showEditError(form,$('#modal-error'),submit,error);
 }finally{if(submit.isConnected)submit.disabled=false}
},true);
