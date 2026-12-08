'use strict';
// Recognized writing examples share the existing manuscript/form/creator contexts.
function styleReferenceGuard(){if(modalDirty)throw new Error('当前窗口有未保存的输入，请先保存或关闭后再管理样稿。')}
function styleReferenceList(projectId,context={}){
 return (S.style_references||[]).filter(r=>r.project_id===projectId&&(!context.creatorId||(r.scope==='creator'&&r.creator_id===context.creatorId))&&(!context.formId||(r.content_form_id===context.formId&&(!context.creatorId?r.scope==='content_form':true))));
}
function styleScopeLabel(r){return r.scope==='creator'?`${r.creator_name||'当前达人'} · ${r.content_form_name||'所有内容形式'}`:`内容形式 · ${r.content_form_name||'未指定'}`}
function styleReferenceCards(refs,editable=false){
 return refs.map(r=>`<article class="style-reference-card"><div class="style-reference-heading"><div><strong>${esc(r.title)}</strong><small>V${r.version_number||1} · ${esc(r.match_basis||styleScopeLabel(r))}${r.enabled===false?' · 已停用':''}</small></div>${editable?button('编辑','style-edit','ghost',`data-id="${esc(r.id)}"`):''}</div>${r.guidance?`<p class="style-reference-guidance">${esc(r.guidance)}</p>`:''}<details><summary>查看样稿${r.source_number?' · 来源稿 V'+r.source_number:''}</summary><p class="pre-wrap">${esc(r.body||'')}</p></details></article>`).join('');
}
function styleReferenceEntry(projectId,context={},prominent=false){
 const count=styleReferenceList(projectId,context).filter(r=>r.enabled).length;
 const label=prominent?`${icon('file')}<span>认可样稿</span><small>${count} 份启用</small>${icon('chevron')}`:'认可样稿'+(count?' · '+count:'');
 return button(label,'style-manage',prominent?'project-style-entry':'ghost',`data-project="${esc(projectId)}" data-creator="${esc(context.creatorId||'')}" data-form="${esc(context.formId||'')}"`);
}
function styleManuscriptInfo(){
 const refs=detail.style_references||[];
 return `<section><div class="style-reference-heading"><h3>风格参考</h3>${styleReferenceEntry(detail.project_id)}</div>${refs.length?styleReferenceCards(refs):'<p class="field-help">当前没有适用的认可样稿。遇到想沿用的写法时，可以把这版稿件存下来。</p>'}<p class="field-help">开启项目记忆后，每轮最多参考 3 份，优先匹配当前达人和内容形式。</p>${button('将当前稿设为样稿','style-current','ghost')}</section>`;
}
function styleRunEvidence(run){
 const step=(run.steps||[]).find(s=>s.stage==='风格参考');
 let body='';
 if(step){
   let refs;
   try{refs=JSON.parse(step.content)}catch{}
   if(!Array.isArray(refs)||refs.some(r=>!r||typeof r!=='object'||typeof r.title!=='string'))body='这轮保存的样稿记录暂时无法显示。';
   else if(refs.length)return `<h3 class="review-modal-section">本轮认可样稿 · ${refs.length} 份</h3>${styleReferenceCards(refs)}`;
   else body='这轮记录中已无可展示的样稿。';
 }else if((run.steps||[]).some(s=>s.stage==='认可样稿未匹配')){
   body='未匹配到适用于这篇稿件的认可样稿。';
 }else if(run.snapshot?.use_project_memory===false){
   body='本轮已关闭项目记忆，已跳过样稿匹配。';
 }else{
   body='本轮暂无样稿匹配记录。';
 }
 return `<h3 class="review-modal-section">本轮认可样稿</h3><p class="field-help">${body}</p>`;
}
function styleReferenceManager(projectId,context={}){
 styleReferenceGuard();const project=S.projects.find(p=>p.id===projectId);if(!project)throw new Error('请先进入项目。');
 const creator=S.creators.find(c=>c.id===context.creatorId&&c.project_id===projectId),form=projectContentForms(projectId).find(f=>f.id===context.formId);
 if(context.creatorId&&!creator||context.formId&&!form)throw new Error('样稿归属不在当前项目，请重新选择。');
 const refs=styleReferenceList(projectId,context),attrs=`data-project="${esc(projectId)}" data-creator="${esc(context.creatorId||'')}" data-form="${esc(context.formId||'')}"`;
 showModal('认可样稿',`<div class="style-reference-heading"><p class="field-help">${esc(project.name)}${creator?' / '+esc(creator.name):''}${form?' / '+esc(form.name):''}</p>${button(icon('plus')+'添加样稿','style-new','primary',attrs)}</div><p class="field-help">保存想沿用的原文。审稿时，AI 会按达人和内容形式参考样稿的语气、结构与节奏。</p><div class="style-reference-list">${styleReferenceCards(refs,true)||'<div class="style-reference-empty">还没有认可样稿<br><small>可以从一段你喜欢的开场或口播开始。</small></div>'}</div>`,'',false,'style-manager');
}
function styleReferenceModal(id,options={}){
 styleReferenceGuard();let ref=id?(S.style_references||[]).find(r=>r.id===id):null;
 if(id&&!ref)throw new Error('这份样稿不存在，请刷新后再试。');
 let source={};
 if(options.sourceCurrent){
  requireSaved();if(!detail)throw new Error('请先打开稿件。');const v=detail.versions.find(v=>v.id===detail.current_version_id);
  if(!v)throw new Error('当前版本尚未保存。');
  source={title:detail.title,body:v.package?.body??v.content,source_script_id:detail.id,source_version_id:v.id,source_number:v.number};
  options={...options,projectId:detail.project_id,creatorId:detail.creator_id,formId:detail.content_form_id};
 }
 const pid=ref?.project_id||options.projectId,creators=S.creators.filter(c=>c.project_id===pid),forms=projectContentForms(pid);
 if(!S.projects.some(p=>p.id===pid))throw new Error('请先进入项目。');
 const r=ref||{...source,scope:options.creatorId?'creator':'content_form',creator_id:options.creatorId||'',content_form_id:options.formId||'',enabled:true};
 const scope=r.scope,fromSource=!!r.source_version_id,body=r.body||'';
 const hidden=(name,value)=>`<input type="hidden" name="${name}" value="${esc(value||'')}">`;
 showModal(ref?'编辑认可样稿':'添加认可样稿',`${hidden('project_id',pid)}${hidden('source_script_id',r.source_script_id)}${hidden('source_version_id',r.source_version_id)}<div class="form-row"><label for="style-title">样稿名称</label><input id="style-title" name="title" value="${esc(r.title||'')}" maxlength="150" placeholder="例如：生活分享 · 从早晨动作切入" required></div><div class="style-reference-binding"><div class="form-row"><label for="style-scope">用于</label><select id="style-scope" name="scope"><option value="content_form" ${scope==='content_form'?'selected':''}>同一内容形式</option><option value="creator" ${scope==='creator'?'selected':''}>指定达人</option></select></div><div class="form-row" id="style-creator-row" ${scope==='creator'?'':'hidden'}><label for="style-creator">达人</label><select id="style-creator" name="creator_id" ${scope==='creator'?'required':'disabled'}><option value="">请选择达人</option>${creators.map(c=>`<option value="${esc(c.id)}" ${c.id===r.creator_id?'selected':''}>${esc(c.name)}</option>`).join('')}</select></div><div class="form-row"><label for="style-form">内容形式</label><select id="style-form" name="content_form_id" ${scope==='content_form'?'required':''}><option value="">${scope==='creator'?'此达人的所有内容形式':'请选择内容形式'}</option>${forms.map(f=>`<option value="${esc(f.id)}" ${f.id===r.content_form_id?'selected':''}>${esc(f.name)}</option>`).join('')}</select></div></div>${!forms.length?'<p class="field-help">本项目尚无内容形式，可先用于指定达人；形式分组可在项目页新建。</p>':''}<div class="form-row"><label for="style-body">样稿原文${fromSource?' · 固定引用稿件 V'+r.source_number:''}</label><textarea id="style-body" class="field style-reference-body" name="body" required maxlength="6000" ${fromSource?'readonly':''} placeholder="粘贴你认可的一段文字">${esc(body)}</textarea>${fromSource?button('改为粘贴片段','style-detach','ghost'):''}${body.length>6000?'<p class="form-error">原文超过 6000，请改为粘贴片段，选取最有代表性的一段。</p>':''}</div><details class="form-row" ${r.guidance?'open':''}><summary>参考重点（选填）</summary><textarea id="style-guidance" class="field" name="guidance" aria-label="参考重点" maxlength="2000" rows="2" placeholder="例如，喜欢这段开头的短句。">${esc(r.guidance||'')}</textarea></details><label class="check-line"><input type="checkbox" name="enabled" ${r.enabled?'checked':''}>用于后续审稿</label>`,'保存为认可样稿',false,'style-reference',ref?.id||'');
 $('#modal-form').dataset.base=ref?.version_id||'';
}
function styleReferenceScopeChange(){
 const creator=$('#style-scope').value==='creator';$('#style-creator-row').hidden=!creator;$('#style-creator').disabled=!creator;$('#style-creator').required=creator;$('#style-form').required=!creator;
 const empty=$('#style-form').options?.[0];if(empty)empty.textContent=creator?'此达人的所有内容形式':'请选择内容形式';
}
async function styleReferenceSave(form){
 const returnRoute=location.hash;
 const data=Object.fromEntries(new FormData(form));
 data.id=form.dataset.id||undefined;data.base_version_id=form.dataset.base||undefined;data.enabled=data.enabled==='on';
 data.creator_id=data.scope==='creator'?(data.creator_id||null):null;data.content_form_id=data.content_form_id||null;
 const saved=await api('/api/style-references',data);
 const stillOpen=$('#modal-form')===form;
 if(stillOpen)closeModal(true);await refresh();
 // Refresh only reference metadata: never replace a live editor or unsent chat.
 const scriptId=detail?.id;
 if(scriptId&&detail.project_id===data.project_id){
  const fresh=await api('/api/scripts/'+scriptId);if(detail?.id===scriptId)detail.style_references=fresh.style_references||[];
 }
 if(stillOpen&&location.hash===returnRoute&&!$('#modal-root').children.length)styleReferenceManager(data.project_id,data.scope==='creator'?{creatorId:data.creator_id}:{formId:data.content_form_id});
 toast(data.enabled?'认可样稿已保存，下轮审稿生效。':'样稿已停用，历史审稿依据保留。');return saved;
}
document.addEventListener('change',e=>{if(e.target.id==='style-scope')styleReferenceScopeChange()});
document.addEventListener('click',e=>{
 const el=e.target.closest('[data-action]');if(!el||el.disabled||!el.dataset.action.startsWith('style-'))return;
 const {action,id,project,creator,form}=el.dataset;
 try{
  if(action==='style-manage')styleReferenceManager(project,{creatorId:creator||undefined,formId:form||undefined});
  if(action==='style-new')styleReferenceModal(null,{projectId:project,creatorId:creator||undefined,formId:form||undefined});
  if(action==='style-edit')styleReferenceModal(id);
  if(action==='style-current')styleReferenceModal(null,{sourceCurrent:true});
  if(action==='style-detach'){
   const modal=$('#modal-form');for(const name of ['source_script_id','source_version_id'])$(`[name="${name}"]`,modal).value='';
   $('#style-body').readOnly=false;$('#style-body').focus();el.remove();modalDirty=true;
   $('label[for="style-body"]',modal).textContent='样稿原文 · 自选片段';
  }
 }catch(error){toast(error.message,true)}
});
document.addEventListener('submit',async e=>{
 const form=e.target;if(form.dataset.kind!=='style-reference')return;
 e.preventDefault();e.stopImmediatePropagation();const submit=$('[type="submit"]',form);if(submit.disabled)return;submit.disabled=true;
 try{await styleReferenceSave(form)}catch(error){if(form.isConnected)$('#modal-error').innerHTML=`<p class="form-error">${esc(error.message)}</p>`;else toast(error.message,true)}finally{if(submit.isConnected)submit.disabled=false}
},true);
