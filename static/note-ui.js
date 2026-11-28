'use strict';
const V1={editorBody,sidebar,projectView,settingsView,scriptModal,versionModal,help,render,agentPanel};
const caseSources={platform:'平台退回',brand:'品牌反馈',internal:'内部审核',unknown:'退回方未注明'};
const caseLocations={publish_title:'发布标题',body:'正文',cover_text:'封面文字',image:'配图',tags:'话题标签',transcript:'口播',subtitles:'字幕',video_frame:'视频画面',other:'其他'};
const caseOutcomes={rejected:'退回',needs_changes:'要求修改',passed:'修改后已通过',unknown:'结果未知'};
ui.caseProject='';ui.caseQuery='';
function recordPage(records,requested,size,kind){
 const pages=Math.max(1,Math.ceil(records.length/size));
 const page=Math.max(1,Math.min(requested||1,pages));
 const from=(page-1)*size;
 const move=(label,n,disabled)=>button(label,kind+'-page','ghost',`data-page="${n}" ${disabled?'disabled':''}`);
 const footer=pages<=1?'':`<nav class="record-pager" aria-label="${kind==='memory'?'经验':'案例'}分页">
 <small>${from+1}–${Math.min(from+size,records.length)} / ${records.length}</small>
 ${move('上一页',page-1,page===1)}<label>第 <select data-page-kind="${kind}" aria-label="跳至页码">${Array.from({length:pages},(_,i)=>`<option value="${i+1}" ${page===i+1?'selected':''}>${i+1}</option>`).join('')}</select> / ${pages} 页</label>${move('下一页',page+1,page===pages)}</nav>`;
 return {items:records.slice(from,from+size),footer,page};
}
let caseBrowser={project:null,page:1,removed:false};
function caseRows(projectId){
 if(caseBrowser.project!==projectId)caseBrowser={project:projectId,page:1,removed:false};
 const records=caseList(projectId).filter(c=>(c.enabled===false)===caseBrowser.removed);
 const page=recordPage(records,caseBrowser.page,8,'case');
 caseBrowser.page=page.page;
 const rows=page.items.map(c=>`<details class="record-row"><summary><span class="record-label">${esc(caseScopeLabel(c))}</span>
 <strong>${esc(c.title)}</strong><span class="record-excerpt">${esc(c.original||'')}</span>${icon('down')}</summary>
 <div class="record-detail"><dl>${[['问题原文',c.original],['退回原因',c.reason],['修改反馈',c.revised],['记录信息',c.evidence]].filter(([,v])=>v).map(([k,v])=>`<dt>${k}</dt><dd>${esc(v)}</dd>`).join('')}</dl>
 <small>${esc([caseSources[c.source],caseLocations[c.location],caseOutcomes[c.outcome],c.enabled===false?'已移除':c.confirmed?'已核实':'待核实',c.pinned?'固定参考':'','V'+(c.version_number||1)].filter(Boolean).join(' · '))}</small>
 <div class="actions">${caseSheetLink(c.source_url)}${button('历史','case-history','ghost',`data-id="${esc(c.id)}"`)}${button('编辑','edit-case','ghost',`data-id="${esc(c.id)}"`)}${button(c.enabled===false?'恢复案例':'移除案例','case-active','ghost',`data-id="${esc(c.id)}"`)}</div></div></details>`).join('');
 return {total:records.length,html:(rows||'<p class="record-empty">没有符合条件的案例。</p>')+page.footer};
}
function projectCasesPanel(projectId){
 const list=caseRows(projectId),project=S.projects.find(p=>p.id===projectId);
 return `<section class="project-case-library"><header class="record-head"><h2>项目卡审案例</h2><div class="actions">${button('导入记录','import-cases','ghost')}${button('新增案例','new-case')}</div></header>
 ${caseSheetControls(project)}<div class="record-toolbar"><label class="search">${icon('search')}<input id="case-search" placeholder="搜索原文、原因或改法" aria-label="检索卡审案例" value="${esc(ui.caseQuery)}"></label>
 <select id="case-status" aria-label="案例状态"><option value="active">使用中</option><option value="removed" ${caseBrowser.removed?'selected':''}>已移除 / 停用</option></select>
 <small id="case-count">${list.total} 条案例</small></div><div id="case-list">${list.html}</div></section>`;
}
function paintProjectCases(){
 const list=caseRows(route().id);
 $('#case-count').textContent=list.total+' 条案例';
 $('#case-list').innerHTML=list.html;
}
document.addEventListener('change',e=>{
 if(e.target.dataset?.pageKind==='library-case'){ui.libraryCasePage=Number(e.target.value);paintLibraryCases()}
 if(e.target.id==='case-status'){caseBrowser.removed=e.target.value==='removed';caseBrowser.page=1;paintProjectCases()}
 if(e.target.dataset?.pageKind==='case'){caseBrowser.page=Number(e.target.value);paintProjectCases()}
});
document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-action]');
 if(!el||el.disabled)return;
 if(el.dataset.action==='library-case-page'){ui.libraryCasePage=Number(el.dataset.page);paintLibraryCases();return}
 if(el.dataset.action==='case-page'){caseBrowser.page=Number(el.dataset.page);paintProjectCases();return}
 if(el.dataset.action==='case-active'){
  const c=S.cases.find(c=>c.id===el.dataset.id&&c.project_id===route().id);
  if(!c||c.enabled&&!confirm('移除这条案例？后续审稿和改稿将停止引用，可在“已移除 / 停用”中恢复。'))return;
  el.disabled=true;
  try{await api('/api/cases',{...c,enabled:!c.enabled,base_version_id:c.version_id});await refresh();if(el.isConnected)paintProjectCases()}
  catch(error){toast(error.message,true)}finally{el.disabled=false}
 }
});
function caseSheetBinding(project){
 return project?.case_sheet_url?[project.case_sheet_url,project.case_sheet_id]:[];
}
function caseSheetLink(url){
 if(!url)return '';
 try{
  const link=new URL(url);
  if(link.protocol==='https:'&&link.hostname.endsWith('.feishu.cn')&&!link.username&&!link.password)
   return `<a href="${esc(link.href)}" target="_blank" rel="noreferrer">查看飞书原表</a>`;
 }catch{}
 return '';
}
function caseSheetControls(project){
 if(!project)return '';
 const bound=caseSheetBinding(project).length>0;
 const pid=`data-id="${esc(project.id)}"`;
 return `<div class="table-tools"><div class="actions">${bound?button('更新飞书表','case-sheet-update','primary',pid):''}
 ${bound?button('同步移除','case-sheet-prune','ghost',pid):''}${button(bound?'更换绑定':'绑定飞书卡审表','case-sheet-bind','',pid)}</div>
 ${bound?`<small>${esc(project.case_sheet_name)} · 上次更新 ${esc(fmt(project.case_sheet_updated_at,true))}</small>`:''}</div>`;
}
document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-action="case-sheet-prune"]');
 if(!el||el.dataset.action!=='case-sheet-prune'||el.disabled)return;
 const project=S.projects.find(p=>p.id===el.dataset.id);
 if(!project)return;
 const request={project_id:project.id,expected_binding:caseSheetBinding(project)};
 el.disabled=true;
 try{
  const {removed}=await api('/api/feishu/case-sheet',{...request,removal:'preview'});
  if(!el.isConnected)return;
  if(!removed.length){toast('飞书原表与本地一致，没有需要移除的案例。');return}
  const examples=removed.slice(0,5).map(r=>r.key+' · '+r.title).join('\n');
  if(!confirm(`飞书原表中已找不到以下 ${removed.length} 条案例：\n${examples}${removed.length>5?'\n…':''}\n从本项目移除并停止 AI 引用？可在“已移除 / 停用”中恢复。`))return;
  const result=await api('/api/feishu/case-sheet',{...request,removal:'apply',expected_removed:removed});
  await refresh();if(el.isConnected)await render();toast(`已移除 ${result.count} 条案例。`);
 }catch(error){toast(error.message,true)}finally{el.disabled=false}
});
function showCaseSheetBinding(project){
 showModal('绑定项目卡审表',`<p>${esc(project.name)} · 使用当前飞书用户读取表格。绑定后，表内有效记录会作为已核实的项目案例供 AI 参考。截图可在飞书原表查看。</p>
 <div class="form-row"><label for="case-sheet-url">飞书电子表格链接</label><input class="field" type="url" id="case-sheet-url" name="url" required></div>
 <div id="case-sheet-choices"></div><p class="field-help">每条记录请保留固定序号。没有序号时按笔记 ID 区分。更换表格会保留此前收录的案例。</p>`,'绑定并收录',false,'case-sheet',project.id);
 $('#modal-form').dataset.binding=JSON.stringify(caseSheetBinding(project));
}
function caseSheetMessage(result){
 const skipped=result.skipped||[];
 return `卡审表已更新，新增 ${result.added} 条，更新 ${result.updated} 条，未变 ${result.unchanged} 条。`+
  (skipped.length?`有 ${skipped.length} 行缺少编号或原因（第 ${skipped.slice(0,10).join('、')} 行${skipped.length>10?'等':''}）。`:'');
}
document.addEventListener('click',async event=>{
 const control=event.target.closest('[data-action="case-sheet-bind"],[data-action="case-sheet-update"]');
 if(!control||!['case-sheet-bind','case-sheet-update'].includes(control.dataset.action)||control.disabled)return;
 const project=S.projects.find(p=>p.id===control.dataset.id);
 if(!project)return;
 if(control.dataset.action==='case-sheet-bind'){showCaseSheetBinding(project);return}
 control.disabled=true;control.textContent='正在更新…';
 try{
  const result=await api('/api/feishu/case-sheet',{project_id:project.id,expected_binding:caseSheetBinding(project)});
  await refresh();
  if(control.isConnected&&!modalRoot.children.length)await render();
  toast(caseSheetMessage(result));
 }catch(error){toast(error.message,true)}
 finally{control.disabled=false;control.textContent='更新飞书表'}
});
async function bindCaseSheet(data,form){
 const url=data.url.trim();
 const request={project_id:form.dataset.id,url,expected_binding:JSON.parse(form.dataset.binding)};
 if(form.dataset.choiceUrl===url)request.sheet_id=data.sheet_id;
 const input=form.elements.url;
 input.readOnly=true;form.setAttribute('aria-busy','true');
 try{
  const result=await api('/api/feishu/case-sheet',request);
  if(!form.isConnected)return;
  if(result.choices){
   form.dataset.choiceUrl=url;
   $('#case-sheet-choices').innerHTML=`<div class="form-row"><label for="case-sheet-choice">选择卡审工作表</label><select id="case-sheet-choice" name="sheet_id" required><option value="">请选择</option>${result.choices.map(s=>`<option value="${esc(s.id)}">${esc(s.name)}</option>`).join('')}</select></div>`;
   return;
  }
  closeModal(true);await refresh();
  if(route().page==='project'&&route().id===request.project_id&&!modalRoot.children.length)await render();
  toast(caseSheetMessage(result));
 }finally{input.readOnly=false;form.removeAttribute('aria-busy')}
}
const currentPackage=()=>detail.versions.at(-1).package;
const activeMedia=()=>{const ids=currentPackage().asset_ids;return ids.map(id=>detail.media.find(a=>a.id===id)).filter(Boolean)};
const noteField=(label,id,value,textarea=false,help='')=>`<div class="form-row"><label for="${id}">${label}</label>${textarea?`<textarea id="${id}" class="field note-field" rows="3">${esc(value)}</textarea>`:`<input type="text" id="${id}" class="note-field" value="${esc(value)}">`}${help?`<small>${help}</small>`:''}</div>`;
function readPackage(){
 const p=currentPackage(),edited=$('#script-editor')?noteComposeDocument(p,detail.title,{title:$('#note-title')?.value,tags:$('#note-tags')?noteParseTags($('#note-tags').value):undefined,body:$('#script-editor').value,metadata:$('#note-metadata')?.value}):p;
 return {...edited,content_type:$('#note-type')?.value||p.content_type,cover_text:$('#note-cover')?.value??p.cover_text,transcript:$('#note-transcript')?.value??p.transcript,subtitles:$('#note-subtitles')?.value??p.subtitles,visual_notes:$('#note-visual')?.value??p.visual_notes};
}
function packageFromForm(d){return {content_type:d.content_type||'script',publish_title:d.publish_title||'',body:d.content,cover_text:d.cover_text||'',tags:d.tags||'',transcript:d.transcript||'',subtitles:d.subtitles||'',visual_notes:'',asset_ids:[]}}
render=async()=>{if(route().page==='cases'){if(!S)return;detail=null;shell(casesView());activeHash=location.hash;return}const result=await V1.render();autoSizeNoteFields();return result};

function caseCard(c,matched=false){return `<article class="case-card"><div class="case-card-top"><div><span class="scope-tag">${caseSources[c.source]}</span> <span class="scope-tag">${caseLocations[c.location]}</span></div><span class="version-badge">V${c.version_number}</span></div><h3>${esc(c.title)}</h3><div class="case-flags">${c.confirmed?'<span>已核实</span>':'<span class="pending">待核实 · 不自动引用</span>'}${!c.enabled?'<span>已停用</span>':''}${c.pinned?'<span>每次审核固定参考</span>':''}<span>${caseOutcomes[c.outcome]}</span></div><div class="case-quote">${esc(c.original)}</div><p><b>退回原因</b> ${esc(c.reason)}</p>${c.revised?`<p><b>参考改法</b> ${esc(c.revised)}</p>`:''}${caseSheetLink(c.source_url)}${matched?`<div class="case-match">${icon('search')}${esc(c.match_basis)}：${esc(c.matched_terms?.join('、')||'固定要求')}<br><small>案例 ${c.id.slice(0,8)} · 相关性 ${c.relevance}，不代表卡审概率</small></div>`:''}<div class="case-card-bottom"><span>${esc(S.projects.find(p=>p.id===c.project_id)?.name||'当前项目')}</span><div>${button('历史','case-history','ghost',`data-id="${c.id}"`)}${button('编辑','edit-case','ghost',`data-id="${c.id}"`)}</div></div></article>`}
function caseScopeLabel(c){
 if(!c.content_form_id)return '项目通用';
 const form=(S.content_forms||[]).find(f=>f.id===c.content_form_id);
 return '内容形式 · '+(form?.name||c.content_form_name||'来源形式');
}
function caseLibraryCard(c){
 const fields=[['原文',c.original,'original'],['参考改法',c.revised,'revised'],['退回原因',c.reason,'reason']]
  .filter(([,value])=>value).map(([label,value,kind])=>{
   const chars=Array.from(value.trim().replace(/\s+/g,' '));
   const shortened=chars.length>60||value.split('\n').length>3;
   return {label,value,kind,shortened,excerpt:shortened?chars.slice(0,60).join('')+(chars.length>60?'…':''):value};
  });
 const passages=full=>`<dl class="case-passages">${fields.map(f=>`<div class="case-passage ${f.kind}"><dt>${f.label}</dt><dd>${esc(full?f.value:f.excerpt)}</dd></div>`).join('')}</dl>`;
 const expanded=fields.some(f=>f.shortened);
 const meta=[caseSources[c.source],caseLocations[c.location],caseOutcomes[c.outcome]].filter(Boolean);
 const verification=c.confirmed?'已核实':'待核实 · 不自动引用';
 const flags=[!c.enabled&&'已停用',c.pinned&&'固定参考'].filter(Boolean);
 const actions=button('历史','case-history','ghost',`data-id="${esc(c.id)}" aria-label="查看${esc(c.title)}的修改历史"`)+button('编辑','edit-case','ghost',`data-id="${esc(c.id)}" aria-label="编辑${esc(c.title)}"`);
 return `<article class="case-library-note">
  <header><div class="case-note-meta">${meta.map(label=>`<span>${esc(label)}</span>`).join('')}</div><h2>${esc(c.title)}</h2>
   <div class="case-note-flags"><span class="case-verification${c.confirmed?'':' pending'}">${verification}</span>${flags.map(label=>`<span>${label}</span>`).join('')}</div></header>
  <div class="case-reading">${passages(false)}${expanded?`<details><summary><span class="case-expand">展开全文</span><span class="case-collapse">收起全文</span></summary>${passages(true)}</details>`:''}</div>
  <footer><small>${esc(caseScopeLabel(c))} · V${esc(c.version_number)}</small><div>${caseSheetLink(c.source_url)}${actions}</div></footer>
 </article>`;
}
function caseList(projectId){const pid=projectId||(route().page==='project'?route().id:ui.caseProject)||S.projects[0]?.id||'';const q=ui.caseQuery.toLowerCase();return (S.cases||[]).filter(c=>(!pid||c.project_id===pid)&&`${c.title} ${c.original} ${c.reason} ${c.revised} ${c.trigger_terms.join(' ')}`.toLowerCase().includes(q))}
function libraryCaseResults(){
 const records=caseList();
 const page=recordPage(records,ui.libraryCasePage,8,'library-case');
 ui.libraryCasePage=page.page;
 const rows=page.items.map(caseLibraryCard).join('')||empty(ui.caseQuery?'没有匹配记录':'这个项目还没有案例',ui.caseQuery?'试试其他关键词。':'可从达人稿件的退回意见中积累案例。');
 return {total:records.length,html:rows+page.footer};
}
function paintLibraryCases(){
 const list=libraryCaseResults();
 $('#case-list').innerHTML=list.html;
 $('#case-count').textContent=list.total+' 条案例';
}
function casesView(){
 if(!ui.caseProject&&S.projects.length)ui.caseProject=S.projects[0].id;
 const list=libraryCaseResults();
 const tools=button(icon('upload')+'导入记录','import-cases')+button(icon('plus')+'新增案例','new-case','primary');
 return `<div class="studio-tools-page studio-cases">${pageHeading('项目卡审案例库','',S.projects.length?tools:'')}
 ${S.projects.length?`<div class="library-filter-row"><label class="skills-search">${icon('search')}<input id="case-search" placeholder="搜索原文、退回原因或改法" aria-label="检索卡审案例" value="${esc(ui.caseQuery)}"></label><label class="library-choice"><span>项目</span><select id="case-project" aria-label="案例所属项目">${projectOptions(ui.caseProject)}</select></label></div>
 <div class="skills-result-meta" id="case-count" role="status">${list.total} 条案例</div><div id="case-list" class="case-grid">${list.html}</div>`:empty('还没有项目','新建项目后，可以在这里查看它的审稿案例。','<a class="btn" href="#projects">打开项目空间</a>')}</div>`;
}
function caseModal(id){if(!S.projects.length){projectModal();toast('先建立项目，再录入卡审案例。');return}const c=S.cases.find(c=>c.id===id),p=ui.caseProject||activeProject()||S.projects[0].id;const selection=$('#script-editor');const excerpt=selection?selection.value.slice(selection.selectionStart,selection.selectionEnd):'';showModal(c?'编辑卡审案例':'记录一次卡审',`<div class="form-grid"><div class="form-row"><label for="case-project-field">所属项目</label><select id="case-project-field" class="field" name="project_id" ${c?'disabled':''}>${projectOptions(c?.project_id||activeProject()||p)}</select></div><div class="form-row"><label for="case-source">反馈来源</label><select id="case-source" class="field" name="source">${Object.entries(caseSources).map(([v,n])=>`<option value="${v}" ${v===(c?.source||'brand')?'selected':''}>${n}</option>`).join('')}</select></div></div>`+field('案例标题','title',c?.title||'','例如：封面出现未经支持的功效承诺')+`<div class="form-grid"><div class="form-row"><label for="case-location">发生位置</label><select id="case-location" class="field" name="location">${Object.entries(caseLocations).map(([v,n])=>`<option value="${v}" ${v===(c?.location||'body')?'selected':''}>${n}</option>`).join('')}</select></div><div class="form-row"><label for="case-outcome">处理结果</label><select id="case-outcome" class="field" name="outcome">${Object.entries(caseOutcomes).map(([v,n])=>`<option value="${v}" ${v===(c?.outcome||'needs_changes')?'selected':''}>${n}</option>`).join('')}</select></div></div><div class="form-row"><label for="case-original">被退回的原句 / 画面描述</label><textarea id="case-original" class="field" name="original" required>${esc(c?.original||excerpt)}</textarea></div><div class="form-row"><label for="case-reason">实际退回原因</label><textarea id="case-reason" class="field" name="reason" required placeholder="尽量保留平台通知或品牌反馈原话；没有依据时标为待核实。">${esc(c?.reason||'')}</textarea></div><div class="form-row"><label for="case-revised">参考改法 / 修改后通过的版本</label><textarea id="case-revised" class="field" name="revised">${esc(c?.revised||'')}</textarea></div><div class="form-row"><label for="case-triggers">触发短语（逗号或换行分隔）</label><textarea id="case-triggers" class="field" name="trigger_terms" rows="2" placeholder="例如：三天见效、唯一有效">${esc(c?.trigger_terms.join('，')||'')}</textarea><small>精确短语命中与中文片段检索结合使用。固定要求不依赖命中短语。</small></div><div class="form-row"><label for="case-evidence">证据说明 / 通知原文 / 审核日期</label><textarea id="case-evidence" class="field" name="evidence">${esc(c?.evidence||'')}</textarea></div><label class="check-line"><input name="confirmed" type="checkbox" ${c?.confirmed?'checked':''}>我已核实这条反馈的来源与原因，可供后续审核参考</label><label class="check-line"><input name="enabled" type="checkbox" ${c?.enabled!==false?'checked':''}>启用该案例</label><label class="check-line"><input name="pinned" type="checkbox" ${c?.pinned?'checked':''}>作为本项目固定要求，每次审核都参考</label>`,'保存案例',true,'case',id||'')}
function importCasesModal(){showModal('导入项目卡审记录',`<div class="form-row"><label for="import-project">所属项目</label><select id="import-project" class="field" name="project_id">${projectOptions(activeProject()||ui.caseProject)}</select></div><div class="form-row"><div class="section-heading"><label for="cases-import-text">CSV / JSON 记录</label><label class="btn file-label">${icon('upload')}读取文件<input id="cases-upload" type="file" accept=".csv,.json"></label></div><textarea id="cases-import-text" name="text" class="field code-text" required placeholder="标题,问题原文,退回原因,通过改法,来源,位置,触发短语"></textarea><small>CSV 支持以上中文表头或 title,original,reason,revised,source,location,trigger_terms；每次最多 100 条。</small></div><div class="form-row"><label for="import-format">格式</label><select id="import-format" class="field" name="format"><option value="csv">CSV</option><option value="json">JSON 数组</option></select></div><label class="check-line"><input name="confirmed" type="checkbox">这些记录的反馈来源与原因均已核实，可自动引用</label><div class="notice">默认导入为待核实。相同标题、原文与原因的记录会跳过，逐行显示导入结果。</div><div id="import-results"></div>`,'导入案例',true,'case-import')}
async function handleCaseForm(kind,data,form){if(kind==='case-sheet'){await bindCaseSheet(data,form);return true}if(!['case','case-import'].includes(kind))return false;if(kind==='case'){const id=form.dataset.id,c=S.cases.find(c=>c.id===id);await api('/api/cases',{...data,id:id||null,project_id:c?.project_id||data.project_id,base_version_id:c?.version_id,confirmed:form.elements.confirmed.checked,enabled:form.elements.enabled.checked,pinned:form.elements.pinned.checked});closeModal(true);await refresh();await render();toast('案例新版本已保存，后续同项目审核会检索已核实的启用记录。')}else{const r=await api('/api/cases/import',{...data,confirmed:form.elements.confirmed.checked});modalDirty=false;await refresh();await render();$('#import-results').innerHTML=`<div class="notice">已导入 ${r.imported} 条，重复跳过 ${r.skipped} 条。${r.errors.map(e=>`<p>第 ${e.row} 行：${esc(e.error)}</p>`).join('')}</div>`;toast(`已导入 ${r.imported} 条案例${r.errors.length?'，部分记录需修正':''}`,!!r.errors.length)}return true}

function saveExperienceOption(){
 if(!ready())return '<p class="field-help">本次修改只保存到本机。</p>';
 return `<label class="check-line"><input id="extract-edit-experience" type="checkbox" aria-describedby="extract-edit-help">本次保存后，用 AI 提炼经验</label><p class="field-help" id="extract-edit-help">默认只保存到本机。勾选后会将稿名、版本、项目和达人标识、内容形式、修改备注及最多 14,000 字符的差异发送给当前模型，可能产生费用。</p>`;
}
function noteEditor(){
 const p=currentPackage(),view=noteDocumentProjection(p,detail.title);
 return `<div class="note-editor note-editor-light">
 <span id="save-state" class="save-state note-edit-status" role="status">编辑后保存为新版本</span>
 ${saveExperienceOption()}
 <div class="note-primary-fields">
 <div class="form-row"><label for="note-title">发布标题</label><textarea id="note-title" class="note-field note-auto note-title-field" rows="2" placeholder="填写发布标题">${esc(view.title)}</textarea></div>
 <div class="form-row"><label for="note-tags">话题</label><textarea id="note-tags" class="note-field note-auto note-tags-field" rows="1" placeholder="#话题1 #话题2">${esc(view.tags.map(t=>'#'+t).join(' '))}</textarea></div>
 <div class="form-row note-body-row"><label for="script-editor">正文 / 视频脚本 <small id="word-count">${view.body.length} 字符</small></label><textarea class="note-field note-body note-auto" id="script-editor" aria-label="脚本正文" spellcheck="false">${esc(view.body)}</textarea></div>
 </div>
 <details class="note-extra-fields"><summary>更多字段${view.metadata?' · 原稿附注':''}</summary><div class="note-extra-body">
 ${view.metadata?`<div class="form-row"><label for="note-metadata">原稿附注</label><textarea id="note-metadata" class="note-field note-auto" rows="3">${esc(view.metadata)}</textarea></div>`:''}
 <div class="form-row"><label for="note-type">发布类型</label><select id="note-type" class="field note-field"><option value="script" ${p.content_type==='script'?'selected':''}>脚本 / 文案</option><option value="image" ${p.content_type==='image'?'selected':''}>图文</option><option value="video" ${p.content_type==='video'?'selected':''}>视频</option></select></div>
 ${noteField('封面文字','note-cover',p.cover_text,true)}
 ${noteField('口播原文','note-transcript',p.transcript,true)}
 ${noteField('字幕','note-subtitles',p.subtitles,true)}
 ${noteField('画面说明','note-visual',p.visual_notes,true)}
 <div class="form-row"><label for="edit-note">修改备注（选填）</label><input id="edit-note" class="note-field" maxlength="2000" placeholder="例如：调整标题和话题"></div>
 </div></details></div>`;
}
function autoSizeNoteFields(){
 for(const field of $$('.note-auto')){
  if(field.closest('details:not([open])'))continue;
  const min=field.classList.contains('note-body')?220:44;
  field.style.height='auto';field.style.height=Math.max(min,field.scrollHeight+2)+'px';
 }
}
document.addEventListener('input',e=>{if(e.target.classList.contains('note-auto'))autoSizeNoteFields()});
document.addEventListener('toggle',e=>{if(e.target.classList?.contains('note-extra-fields')&&e.target.open)autoSizeNoteFields()},true);
window.addEventListener('resize',autoSizeNoteFields);
function memoryView(){const cases=detail.matching_cases||[];return `<div class="editor-content"><div class="section-heading"><h2>本项目历史命中</h2>${button(icon('plus')+'记录一次卡审','new-case')}</div><p class="field-help section-space">根据当前已保存的标题、正文、封面文字、话题、口播和字幕检索；实际音轨转写完成后，会用冻结的案例库再次检索。</p>${cases.length?cases.map(c=>caseCard(c,true)).join(''):empty('暂未命中相关案例','这不代表内容一定通过。可以在项目案例库录入真实记录，或设置固定要求。',button('打开项目案例库','project-cases','',`data-id="${detail.project_id}"`))}</div>`}
function reviewMedia(){return detail.current_media||activeMedia()}
function mediaImageUrl(item){return item.preview_url||'/api/assets/'+item.id+'?preview=1'}
function mediaUploadControls(){
 const uploads=[['cover','上传封面','image/png,image/jpeg,image/webp'],['image','添加配图','image/png,image/jpeg,image/webp'],['video','上传视频','.mp4,.mov,.webm'],['audio','上传音轨','.wav,.mp3,.m4a,.mp4,.webm']];
 return `<div class="media-upload-actions">${uploads.map(([kind,label,accept])=>`<label class="btn file-label">${icon('upload')}${label}<input type="file" data-media-kind="${kind}" accept="${accept}" ${kind==='image'?'multiple':''}></label>`).join('')}</div><p class="field-help">图片单张 8 MB，视频 50 MB / 5 分钟。上传后保存为新版本。替换音视频会清空对应的口播和字幕。</p><div id="media-progress" role="status" class="busy-text"></div>`;
}
function reviewPictures(){return reviewMedia().filter(item=>['cover','image'].includes(item.kind))}
function mediaPicture(item,index){
 const number=index+1,closed=detail.archived_at||detail.status==='approved';
 const ask=closed?'':button('问这张图','review-ask-picture','ghost picture-action',`data-value="${number}" data-version="${esc(detail.current_version_id)}" aria-label="询问配图 ${number}"`);
 const model=typeof currentReviewModel==='function'?currentReviewModel():S.settings;
 const scope=closed?'':`<span data-review-vision-warning ${model.vision_enabled?'hidden':''}> · 当前模型未开启识图</span>`;
 return `<figure data-review-picture="${number}"><a href="${esc(mediaImageUrl(item))}" target="_blank" rel="noreferrer" aria-label="放大查看配图 ${number}"><img loading="lazy" src="${esc(mediaImageUrl(item))}" alt="稿件配图 ${number}"></a><figcaption>配图 ${number}${item.kind==='cover'?' · 封面':''}${scope} ${ask}${item.embedded||closed?'':button('移除','remove-media','ghost',`data-id="${esc(item.id)}"`)}</figcaption></figure>`;
}
function mediaGallery(excluded=new Set()){
 const media=reviewMedia(),pictures=reviewPictures();
 const video=media.find(item=>item.kind==='video'),audio=media.find(item=>item.kind==='audio');
 const frames=media.filter(item=>item.kind==='video_frame');
 const pictureHtml=pictures.map((item,index)=>excluded.has(item.id)?'':mediaPicture(item,index)).join('');
 const videoHtml=video?`<section class="video-section"><h3>${esc(video.name)}</h3><video controls preload="metadata" src="/api/assets/${video.id}"></video><div class="actions">${button('提取视频音轨','extract-audio','',`data-id="${video.id}"`)}${button('移除视频','remove-media','ghost',`data-id="${video.id}"`)}</div><p class="field-help">已采样 ${frames.length} 个时间点用于画面审阅。</p><div class="frame-grid">${frames.map(item=>`<figure><img loading="lazy" src="${mediaImageUrl(item)}" alt="视频 ${item.metadata.timestamp} 秒"><figcaption>${item.metadata.timestamp.toFixed(2)} s</figcaption></figure>`).join('')}</div></section>`:'';
 const audioHtml=audio?`<section class="audio-section"><h3>${esc(audio.name)}</h3><audio controls preload="none" src="/api/assets/${audio.id}"></audio>${button('移除音轨','remove-media','ghost',`data-id="${audio.id}"`)}<p class="field-help">${S.settings.transcription_model?'审稿时可自动转写口播。':'音轨转写需要在模型设置中配置转写模型。'}</p></section>`:'';
 return `<section class="review-inline-images" aria-label="稿件配图与音视频">${pictureHtml}</section>${videoHtml}${audioHtml}`;
}
function mediaView(){return `<div class="editor-content"><div class="section-heading"><h2>补充素材</h2><span class="scope-tag">${reviewMedia().length} 份素材</span></div>${mediaUploadControls()}${mediaGallery()}</div>`}
function renderStep(s){if(s.stage==='项目案例检索'){try{const r=JSON.parse(s.content);return `<section class="report-block"><h3>参考了哪些历史记录</h3>${r.cases.length?r.cases.map(c=>caseCard(c,true)).join(''):'<p class="field-help">本次未命中相关案例；这不代表内容没有风险。</p>'}</section>`}catch{}}
 if(s.stage==='审核覆盖范围'){try{const c=JSON.parse(s.content);return `<section class="report-block coverage-card"><h3>本次实际检查范围</h3><p>文字资料已纳入 · 实际图片发送 ${c.visuals_sent} / ${c.visuals_available} 张 · ${c.transcript_present?'包含口播文本':'未提供口播文本'}</p>${c.sampled_timestamps.length?`<p>视频采样：${c.sampled_timestamps.map(t=>t+'s').join('、')}</p>`:''}${c.gaps.length?`<ul>${c.gaps.map(g=>`<li>${esc(g)}</li>`).join('')}</ul>`:'<p>仍需由你确认事实依据及最终发布内容。</p>'}</section>`}catch{}}
 return `<section class="report-block"><h3>${esc(s.stage)}</h3><pre class="pre-wrap">${esc(s.content)}</pre></section>`}
editorBody=()=>{if(ui.editorTab==='edit')return noteEditor();if(ui.editorTab==='media')return mediaView();if(ui.editorTab==='memory')return memoryView();if(ui.editorTab==='report'){const r=selectedRun();return `<div class="editor-content">${r?`<div class="report-meta">${badge(r.status)}<span>${fmt(r.created_at)} · ${esc(r.model)}</span><select id="report-run" class="filter-select" aria-label="查看哪次审核">${detail.runs.map(x=>`<option value="${x.id}" ${x.id===r.id?'selected':''}>V${x.snapshot.version.number} · ${fmt(x.created_at)}</option>`).join('')}</select></div>${r.error?`<div class="notice error">${esc(r.error)}</div>`:''}${r.steps.map(renderStep).join('')||empty('Agent 正在准备','执行步骤会自动留存。')}`:empty('还没有审核结果','选择 Skills 后启动 Agent，或先查看历史命中。')}</div>`}return V1.editorBody()};
agentPanel=()=>V1.agentPanel()+`<section class="panel activity"><h2>项目经验</h2><p class="field-help">当前命中 ${detail.matching_cases?.length||0} 条历史记录。每次运行会冻结案例版本，补充到审核上下文。</p><div class="actions">${button('查看命中','show-memory','ghost')}${button('记录卡审','new-case','ghost')}</div></section>`;
saveVersion=async()=>{if(!$('#script-editor'))return;const note=$('#edit-note')?.value.trim()||'\u7f16\u8f91\u7a3f\u4ef6';const p=readPackage();return lockEditor(async()=>{const saved=await api('/api/versions',{script_id:detail.id,package:p,note,extract_experience:!!$('#extract-edit-experience')?.checked,base_version_id:detail.current_version_id});dirty=false;if(typeof reviewState!=='undefined')reviewState.editing=false;await refresh();await render();toast(saved.learning_warning||'整篇新版本已保存：标题、正文、封面文字、标签和素材关联一起留存。',!!saved.learning_warning)})};
scriptModal=()=>{V1.scriptModal();if($('#modal-form')?.dataset.kind!=='script')return;$('#field-title').previousElementSibling.textContent='内部任务名称';$('#script-content').closest('.form-row').insertAdjacentHTML('beforebegin',`<div class="form-row"><label for="new-note-type">内容形式</label><select id="new-note-type" class="field" name="content_type"><option value="image">小红书图文笔记</option><option value="video">视频笔记</option><option value="script">脚本 / 文案阶段</option></select></div><div class="form-row"><label for="new-publish-title">发布标题（留空时同任务名称）</label><input id="new-publish-title" type="text" name="publish_title"></div><div class="form-grid"><div class="form-row"><label for="new-cover-text">封面文字</label><textarea id="new-cover-text" class="field" name="cover_text"></textarea></div><div class="form-row"><label for="new-tags">话题标签（逗号分隔）</label><textarea id="new-tags" class="field" name="tags"></textarea></div></div>`)};
versionModal=id=>{const v=detail.versions.find(x=>x.id===id),p=v.package;showModal(`V${v.number} · ${v.note}`,`<div class="report-meta">${fmt(v.created_at,true)} · ${esc(v.source)}</div><h3>${esc(p.publish_title)}</h3><pre class="pre-wrap">${esc(p.body)}</pre><section class="report-block"><h3>封面文字</h3><p class="pre-wrap">${esc(p.cover_text||'未填写')}</p><p class="field-help">标签：${esc(p.tags.join('、')||'无')} · 素材 ${p.asset_ids.length} 份</p></section>${p.asset_ids.map(a=>detail.media.find(m=>m.id===a)).filter(a=>a&&['cover','image','video_frame'].includes(a.kind)).map(a=>`<img class="history-image" src="/api/assets/${a.id}?preview=1" alt="${esc(a.name)}">`).join('')}${v.id!==detail.current_version_id&&!detail.archived_at&&detail.status!=='approved'?button('恢复整篇为新版本','restore-version','',`data-id="${v.id}" data-script="${detail.id}" data-base="${detail.current_version_id}"`):(v.id===detail.current_version_id?'<div class="notice">这是当前最新版本</div>':'')}`,'',true)};
runModal=async id=>{
 const r=await api('/api/runs/'+id);
 const steps=r.steps.map(step=>`<details class="history-step"><summary>${esc(step.stage)}</summary>${renderStep(step)}</details>`).join('');
 showModal('运行详情',`<div class="report-meta">${badge(r.status)}<span>${esc(r.model)} · ${fmt(r.created_at,true)}</span></div>
 <p class="field-help">${esc(r.snapshot.project.name)} / ${esc(r.snapshot.creator.name)} / V${r.snapshot.version.number}</p>
 ${r.error?`<div class="notice error">${esc(r.error)}</div>`:''}
 <h3 class="review-modal-section">执行步骤</h3>${steps||'<p class="field-help">尚未生成步骤。</p>'}
 <details class="history-step"><summary>查看本次输入与规则</summary><pre class="pre-wrap">${esc(JSON.stringify(r.snapshot,null,2))}</pre></details>`,'',true);
};
function modelMediaOptions(model,modelOnly=false){
 return `<details class="model-options"><summary>模型能力</summary><label class="check-line"><input name="vision_enabled" type="checkbox" ${model.vision_enabled?'checked':''}>支持图片输入</label>
 <div class="form-row"><label for="model-context-window">上下文窗口（tokens）</label><input id="model-context-window" name="context_window" type="number" min="1" max="100000000" step="1" value="${esc(model.context_window||'')}" placeholder="未知可留空"></div>
 ${modelOnly?'':`<div class="form-row"><label for="transcription-model">音频转写模型（选填）</label><input id="transcription-model" name="transcription_model" type="text" value="${esc(model.transcription_model||'')}" placeholder="服务商支持的转写模型 ID"><small>留空表示关闭自动转写。</small></div>`}</details>`;
}
help=()=>showModal('完整笔记与项目经验',`<div class="pre-wrap">现在可以按整篇笔记管理发布标题、正文、封面文字、话题标签、封面图与配图。视频支持保存原文件、按时间抽帧、提供音轨或口播字幕。\n\n每次保存和恢复都会留存整篇版本及对应素材。\n\n项目案例库记录平台/品牌/内部退回原因与改法。仅当前项目的已核实、启用记录进入自动检索；固定要求每次参考。命中记录可追溯至具体案例版本，不是对模型进行训练。\n\n实际图片检查需要启用支持图片的模型；音轨自动转写需要配置转写模型。抽帧检查不能代替逐帧检查，图片修改建议需要人工执行后再上传复核。\n\n平台规则会变化，模型和历史案例都不能保证发布通过。当前官方参考来源及抓取日期见使用说明。</div>`,'',false);

async function uploadAsset(scriptId,kind,blob,name,metadata={}){
 const response=await fetch('/api/media?script='+encodeURIComponent(scriptId),{method:'POST',headers:{'X-Workbench-Token':S.token,'X-Asset-Kind':kind,'X-File-Name':encodeURIComponent(name),'X-Asset-Metadata':encodeURIComponent(JSON.stringify(metadata))},body:blob});
 const data=await response.json();
 if(!response.ok)throw new Error(data.error||'素材上传失败');
 return data;
}
function mediaProgress(text){if($('#media-progress'))$('#media-progress').textContent=text}
function mediaTarget(){
 return {id:detail.id,base:detail.current_version_id,package:currentPackage(),media:activeMedia()};
}
async function persistMedia(added,kind,note,target=mediaTarget()){
 const p=target.package;
 let old=target.media;
 if(kind==='cover'||kind==='audio')old=old.filter(a=>a.kind!==kind);
 if(kind==='video')old=old.filter(a=>!['video','video_frame','audio'].includes(a.kind));
 const asset_ids=[...old,...added].map(a=>a.id);
 const content_type=kind==='video'?'video':p.content_type==='script'&&kind!=='audio'?'image':p.content_type;
 const changed={...p,content_type,asset_ids};
 if(kind==='video'||kind==='audio')Object.assign(changed,{transcript:'',subtitles:''});
 await api('/api/versions',{script_id:target.id,package:changed,note,base_version_id:target.base});
 dirty=false;
 await refresh();
 await render();
}
async function saveMediaBatch(kind,note,readFiles){
 requireSaved();
 const target=mediaTarget();
 return lockEditor(async()=>{
  const added=[];
  async function upload(type,blob,name,metadata){
   const result=await uploadAsset(target.id,type,blob,name,metadata);
   added.push(result.asset,...result.frames);
   return result;
  }
  try{
   await readFiles(upload);
   mediaProgress('正在保存整篇素材版本…');
   await persistMedia(added,kind,note,target);
  }catch(error){
   if(added.length)await api('/api/media/discard',{script_id:target.id,asset_ids:added.map(a=>a.id)}).catch(()=>{});
   throw error;
  }
 });
}
async function addMedia(input){
 const files=[...input.files],kind=input.dataset.mediaKind;
 if(!files.length)return;
 input.value='';
 await saveMediaBatch(kind,'上传'+{cover:'封面',image:'配图',video:'视频及时间采样帧',audio:'音轨'}[kind],async upload=>{
  for(const file of files){
   mediaProgress('正在读取 '+file.name+'…');
   if(kind!=='video'){await upload(kind,file,file.name);continue}
   const opened=await MediaClient.openVideo(file);
   try{
    const video=await upload(kind,file,file.name,{duration:opened.duration});
    if(!video.frames.length)await MediaClient.sample(opened,async(blob,time,n,total)=>{
     mediaProgress(`视频抽帧 ${n} / ${total} · ${time.toFixed(2)}s`);
     await upload('video_frame',blob,file.name+`-${time.toFixed(2)}s.jpg`,{parent_id:video.asset.id,timestamp:time});
    });
   }finally{opened.release()}
  }
 });
 toast('素材与整篇版本已保存；可查看实际审核覆盖范围。');
}
async function removeMedia(id){requireSaved();return lockEditor(async()=>{const removing=detail.media.find(a=>a.id===id),ids=activeMedia().filter(a=>a.id!==id&&a.metadata.parent_id!==id&&!(removing.kind==='video'&&a.kind==='audio')).map(a=>a.id);await api('/api/versions',{script_id:detail.id,package:{...currentPackage(),asset_ids:ids,...(['video','audio'].includes(removing.kind)?{transcript:'',subtitles:''}:{})},note:'移除当前素材，原文件保留在历史版本',base_version_id:detail.current_version_id});await refresh();await render();toast('已生成新版本，旧素材仍可从历史版本查看。')})}
async function extractAudio(id){
 await saveMediaBatch('audio','从视频提取实际音轨',async upload=>{
  mediaProgress('正在从视频中提取单声道音轨…');
  const response=await fetch('/api/assets/'+encodeURIComponent(id));
  if(!response.ok)throw new Error('读取视频失败，请重试');
  const wav=await MediaClient.audioWav(await response.blob());
  await upload('audio',wav,'video-audio.wav');
 });
 toast('音轨已保存；配置转写模型后，Agent 可自动识别实际口播。');
}
document.addEventListener('click',async e=>{const el=e.target.closest('[data-action]');if(!el||el.disabled)return;try{const {action,id}=el.dataset;if(action==='new-case')caseModal();if(action==='edit-case')caseModal(id);if(action==='import-cases')importCasesModal();if(action==='project-cases'){ui.caseProject=id;ui.projectTab='cases';navigate('#project/'+id)}if(action==='show-memory'){requireSaved();ui.editorTab='memory';await render()}if(action==='remove-media')await removeMedia(id);if(action==='extract-audio')await extractAudio(id);if(action==='case-history'){const r=await api('/api/cases/'+id);showModal('案例修改历史',r.versions.map(v=>`<section class="report-block"><h3>V${v.number} · ${fmt(v.created_at)}</h3><p class="pre-wrap">${esc(v.payload.original)}</p><p class="pre-wrap">原因：${esc(v.payload.reason)}</p><p class="pre-wrap">改法：${esc(v.payload.revised)}</p></section>`).join(''),'',true)}}catch(err){toast(err.message,true);mediaProgress(err.message)}});
document.addEventListener('input',e=>{if(e.target.classList.contains('note-field')&&$('#script-editor')){dirty=JSON.stringify(readPackage())!==JSON.stringify(noteComposeDocument(currentPackage(),detail.title,noteDocumentProjection(currentPackage(),detail.title)));$('#save-state').textContent=dirty?'整篇有未保存修改':'已保存到本地';$('#save-state').classList.toggle('dirty',dirty)}if(e.target.id==='case-search'){
 ui.caseQuery=e.target.value;
 if(route().page==='project'){caseBrowser.page=1;paintProjectCases();return}
 if(route().page==='cases'){ui.libraryCasePage=1;paintLibraryCases()}
}});
document.addEventListener('change',async e=>{try{if(e.target.dataset.mediaKind)await addMedia(e.target);if(e.target.id==='case-project'){ui.caseProject=e.target.value;ui.libraryCasePage=1;shell(casesView())}if(e.target.id==='cases-upload'){const file=e.target.files[0];if(file){if(file.size>1000000)throw new Error('案例文件最多 1 MB');$('#cases-import-text').value=await file.text();$('#import-format').value=file.name.endsWith('.json')?'json':'csv';modalDirty=true}}if(e.target.id==='note-type'&&$('#script-editor')){dirty=JSON.stringify(readPackage())!==JSON.stringify(noteComposeDocument(currentPackage(),detail.title,noteDocumentProjection(currentPackage(),detail.title)));$('#save-state').textContent=dirty?'\u6574\u7bc7\u6709\u672a\u4fdd\u5b58\u4fee\u6539':'\u5df2\u4fdd\u5b58\u5230\u672c\u5730';$('#save-state').classList.toggle('dirty',dirty)}}catch(err){toast(err.message,true);mediaProgress(err.message)}});

