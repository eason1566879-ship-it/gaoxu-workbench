'use strict';
// One human review loop. The older source/customer records remain readable.
const itemNames={open:'待修改',partial:'部分落实',done:'已落实',unclear:'待核实',ignored:'不再采用'};
const feedbackKinds={change:'修改意见',verify:'需确认',preserve:'保留项',optional:'可选建议'};
let handoffDraft=null, handoffLoading=null, manuscriptWide=false, chatWide=true;
const handoffCache=new Map();
let reviewLayoutScrollKey='',reviewLayoutScrolls={};
let syncInitialStudioLayout=false;
const defaultStudioChatWidth=46, minStudioChatWidth=36, maxStudioChatWidth=64;
const studioChatWidthKey='workbench-review-chat-width';
const clampStudioChatWidth=value=>Math.min(maxStudioChatWidth,Math.max(minStudioChatWidth,Math.round(value)));
let studioChatWidth=defaultStudioChatWidth;
try{
 const stored=Number.parseFloat(localStorage.getItem(studioChatWidthKey));
 if(Number.isFinite(stored))studioChatWidth=clampStudioChatWidth(stored);
}catch{}

overview=()=>{
 if(!S.projects.length&&!S.scripts.length){
  return `<div class="manuscript-desk"><section class="desk-intro first-intake"><h1>接入第一份稿件</h1><p>先建一个项目，用来保存稿件和共同的审稿要求。</p>${newScriptButton('建立第一个项目')}</section></div>`;
 }
 const scripts=ui.projectFilter==='all'?S.scripts:S.scripts.filter(s=>s.project_id===ui.projectFilter);
 return `<div class="manuscript-desk">${pageHeading('全部稿件','',newScriptButton('接入稿件'))}
 <details class="desk-link-lookup" ${route().id==='link'?'open':''}><summary>通过飞书链接打开</summary>${reviewLinkEntry()}</details>
 ${taskPanel(scripts)}</div>`;
};
const manuscriptFilters=[
 ['draft','待审稿','green'],['comments','客户意见待处理','amber'],['recheck','更新后待核对','blue'],
 ['confirm','待确认反馈','violet'],['writeback','待预览写回','blue'],['handoff','待发回','green']
];
function manuscriptRouteFilter(id){
 return id==='mine'||manuscriptFilters.some(([code])=>code===id)?id:'all';
}
function manuscriptRecency(){
 const lastRun=new Map();
 for(const run of S.runs||[]){
  const at=Date.parse(run.finished_at||run.created_at);
  if(at>(lastRun.get(run.script_id)||0))lastRun.set(run.script_id,at);
 }
 return script=>Math.max(Date.parse(script.updated_at||script.created_at)||0,lastRun.get(script.id)||0);
}
function manuscriptHref(script,status=manuscriptListStatus(script)){
 return '#script/'+encodeURIComponent(script.id)+(status.path||'');
}
function dashboardRow(script,status,meta,tone=''){
 return `<a class="dashboard-row" href="${manuscriptHref(script)}"><span class="desk-document-mark" aria-hidden="true">${icon('file')}</span>
 <span class="dashboard-row-copy"><strong>${esc(script.title)}</strong><small>${esc([script.project_name,script.creator_name].filter(Boolean).join(' · '))}</small></span>
 <span class="dashboard-row-label ${tone?'dashboard-status tone-'+tone:''}">${esc(status||meta||'')}</span>${icon('chevron')}</a>`;
}
workbenchDashboard=()=>{
 if(!S.projects.length&&!S.scripts.length)return overview();
 const updatedAt=manuscriptRecency();
 const current=S.scripts.filter(s=>!s.archived_at&&s.status!=='approved')
  .map(script=>({script,status:manuscriptListStatus(script)}))
  .sort((a,b)=>updatedAt(b.script)-updatedAt(a.script));
 const ranks=['comments','recheck','confirm','writeback','handoff','draft'];
 const pending=current.filter(item=>item.status.mine)
  .sort((a,b)=>ranks.indexOf(a.status.code)-ranks.indexOf(b.status.code));
 const [featured,...next]=pending;
 const metrics=manuscriptFilters.map(([code,label,tone])=>({code,label,tone,count:pending.filter(item=>item.status.code===code).length}))
  .filter(item=>!['handoff','writeback'].includes(item.code)||item.count);
 const toneFor=code=>manuscriptFilters.find(([key])=>key===code)?.[2]||'green';
 const projectRows=S.projects.slice(0,3).map(project=>{
  const scripts=S.scripts.filter(script=>script.project_id===project.id);
  const confirmed=scripts.filter(script=>script.customer_approval_versions?.script||script.customer_approval_versions?.final).length;
  return `<a class="dashboard-project" href="#project/${encodeURIComponent(project.id)}"><span><strong>${esc(project.name)}</strong><small>${confirmed} / ${scripts.length}</small></span><progress class="dashboard-progress" aria-hidden="true" max="${scripts.length||1}" value="${confirmed}"></progress></a>`;
 }).join('');
 const showing=new Set(pending.slice(0,3).map(item=>item.script.id));
 const otherRecent=current.filter(item=>!showing.has(item.script.id));
 const recent=(otherRecent.length?otherRecent:current).slice(0,2);
 const feature=featured?`<article class="dashboard-feature"><span class="dashboard-status tone-${toneFor(featured.status.code)}">${esc(featured.status.label)}</span>
  <h3>${esc(featured.script.title)}</h3><p>${esc([featured.script.project_name,featured.script.creator_name].filter(Boolean).join(' · '))}</p>
  <a class="btn primary" href="${manuscriptHref(featured.script,featured.status)}">打开稿件 ${icon('arrow')}</a></article>`:
  '<p class="dashboard-empty">现在没有需要你处理的稿件。</p>';
 return `<div class="manuscript-desk studio-dashboard">
 ${pageHeading('工作台总览',pending.length+' 份稿件需要你处理','<a class="btn ghost" href="#manuscripts/link">通过飞书链接打开</a>'+newScriptButton('接入稿件'))}
 <nav class="dashboard-metrics" aria-label="待办汇总">${metrics.map(({code,label,tone,count})=>`<a class="tone-${tone}" href="#manuscripts/${code}" data-action="dashboard-filter"><span>${label}</span><strong>${count}</strong></a>`).join('')}</nav>
 <div class="dashboard-columns"><section><header class="dashboard-section-head"><h2>需要我处理</h2><a href="#manuscripts/mine" data-action="dashboard-filter">全部待办 ${icon('arrow')}</a></header>
 ${feature}${next.length?`<h3 class="dashboard-next">接下来</h3>${next.slice(0,2).map(({script,status})=>dashboardRow(script,status.label,'',toneFor(status.code))).join('')}`:''}
 </section><section class="dashboard-projects"><header class="dashboard-section-head"><h2>项目进度</h2><a href="#projects">全部项目 ${icon('arrow')}</a></header>
 <p class="dashboard-project-caption">客户已确认 / 项目稿件</p>${projectRows||'<p class="dashboard-empty">暂无项目。</p>'}</section></div>
 <section class="dashboard-recent"><header class="dashboard-section-head"><h2>最近更新</h2><a href="#manuscripts">查看全部稿件 ${icon('arrow')}</a></header>
 ${recent.length?`<div>${recent.map(({script})=>dashboardRow(script,'',updatedAt(script)?rel(updatedAt(script)):'')).join('')}</div>`:'<p class="dashboard-empty">暂无其他更新。</p>'}</section></div>`;
};
function manuscriptUpdateHint(code){
 if(code==='reviewing')return 'AI 正在审稿';
 if(code==='recheck')return '更新后待核对';
 return '';
}

function customerApprovalLabel(versions={}){
 const labels=[];
 if(versions.script)labels.push('脚本 V'+versions.script);
 if(versions.final)labels.push('成片 V'+versions.final);
 return labels.length?'客户已确认'+labels.join('、'):'尚无客户确认';
}

function manuscriptListStatus(script){
 const queue=script.review_queue||{},rounds=script.pending_rounds||[];
 if(script.archived_at||script.status==='approved'){
  return {label:customerApprovalLabel(script.customer_approval_versions),mine:false};
 }
 if(rounds.length){
  const total=rounds.reduce((sum,r)=>sum+r.pending,0);
  return {label:total+' 条客户意见待处理',mine:true,code:'comments'};
 }
 const code=queue.code||'draft';
 if(code==='draft'&&queue.feishu_progress==='preview')return {label:'待预览写回',mine:true,code:'writeback'};
 if(code==='draft'&&queue.feishu_progress==='written')return {label:'已写回飞书',mine:false,code:'written'};
 return {label:manuscriptUpdateHint(code)||queue.label||'待审稿',mine:['draft','confirm','handoff','recheck'].includes(code),code,
  path:code==='handoff'&&queue.opinion_id?'/opinion/'+encodeURIComponent(queue.opinion_id):''};
}

scriptTable=scripts=>{
 const search=ui.search.trim().toLocaleLowerCase();
 const page=route().page,projectId=page==='project'?route().id:ui.projectFilter;
 const archived=typeof lifecycleScope==='function'&&lifecycleScope()==='archived';
 const mine=!archived&&ui.filter==='mine';
 const category=!archived&&page==='manuscripts'&&manuscriptFilters.some(([code])=>code===ui.filter)?ui.filter:null;
 const visible=scripts.filter(s=>(!projectId||projectId==='all'||s.project_id===projectId)
  &&[s.title,s.creator_name,s.project_name].some(text=>String(text||'').toLocaleLowerCase().includes(search))
  &&(!mine||manuscriptListStatus(s).mine)&&(!category||manuscriptListStatus(s).code===category));
 if(!visible.length){
  if(search)return empty('没有找到匹配的稿件','可以换一个稿名、达人或项目名称。');
  if(mine)return empty('当前没有需要你处理的稿件','可返回全部稿件查看审稿进度。',button('查看全部稿件','filter','', 'data-value="all"'));
  if(category)return empty('当前没有此状态的稿件','可以切换状态查看其他稿件。',button('查看全部稿件','filter','', 'data-value="all"'));
  return archived?empty('这里还没有已归档稿件','归档后可以在这里找回稿件和交付记录。'):empty('这里还没有稿件','粘贴飞书稿件链接，或导入本地稿件。');
 }
 const updatedAt=manuscriptRecency();
 visible.sort((a,b)=>updatedAt(b)-updatedAt(a));
 const samples=new Set((S.projects||[]).filter(p=>p.sample).map(p=>p.id));
 return `<ul class="recent-manuscripts">${visible.map(s=>{
  const at=updatedAt(s),status=manuscriptListStatus(s),href='#script/'+encodeURIComponent(s.id);
  const metadata=[s.creator_name,route().page==='project'?'':s.project_name].filter(Boolean);
  if(samples.has(s.project_id))metadata.push('示例');
  return `<li class="recent-manuscript">
   <div class="recent-manuscript-link"><a class="recent-manuscript-title" href="${href}" data-action="open-script" data-id="${esc(s.id)}">
    <span class="desk-document-mark" aria-hidden="true">${icon('file')}</span>
    <span class="recent-manuscript-copy"><strong>${esc(s.title)}</strong><small>${esc(metadata.join(' · '))}</small></span></a>
    <span class="recent-manuscript-meta">${status.path?`<a class="recent-task-link" href="${href+status.path}" aria-label="${esc(s.title+'，'+status.label)}">${esc(status.label)} <span aria-hidden="true">›</span></a>`:`<span class="${status.mine?'recent-manuscript-update':''}">${esc(status.label)}</span>`}${at?`<time datetime="${new Date(at).toISOString()}" title="最近更新 · ${esc(fmt(at,true))}">${esc(rel(at))}</time>`:''}</span>
   </div>${typeof lifecycleRowMenu==='function'?lifecycleRowMenu(s):''}
  </li>`;
 }).join('')}</ul>`;
};
taskPanel=(scripts,project=false)=>{
 const archived=typeof lifecycleScope==='function'&&lifecycleScope()==='archived';
 const projectSelect=!project&&(S.projects.length>1||ui.projectFilter!=='all');
 return `<section class="panel recent-manuscripts-panel"><header class="recent-manuscripts-head">
  <h2>${archived?'已归档稿件':route().page==='manuscripts'?'稿件列表':'最近稿件'}</h2>
  <div class="recent-manuscripts-tools">
   ${!archived?button('需要我处理','filter','desk-mine-filter',`data-value="${ui.filter==='mine'?'all':'mine'}" aria-pressed="${ui.filter==='mine'}"`):''}
   ${typeof lifecycleScopeControl==='function'?lifecycleScopeControl():''}
   ${!archived&&route().page==='manuscripts'?`<select id="manuscript-status-filter" class="filter-select" aria-label="按状态筛选"><option value="all">所有状态</option><option value="mine" ${ui.filter==='mine'?'selected':''}>需要我处理</option>${manuscriptFilters.map(([code,label])=>`<option value="${code}" ${ui.filter===code?'selected':''}>${label}</option>`).join('')}</select>`:''}
   <label class="search desk-search">${icon('search')}<input type="search" id="search-scripts" aria-label="搜索稿件、达人或项目" placeholder="搜索稿件" value="${esc(ui.search)}"></label>
   ${projectSelect?`<select id="project-filter" class="filter-select" aria-label="按项目筛选"><option value="all">所有项目</option>${S.projects.map(p=>`<option value="${esc(p.id)}" ${ui.projectFilter===p.id?'selected':''}>${esc(p.name)}</option>`).join('')}</select>`:''}
  </div>
 </header><div id="script-table">${scriptTable(scripts)}</div></section>`;
};
document.addEventListener('keydown',event=>{
 if(event.key!=='Escape')return;
 const disclosure=event.target.closest?.('.desk-project-options[open]');
 if(!disclosure)return;
 event.preventDefault();
 disclosure.open=false;
 disclosure.querySelector('summary').focus();
});
document.addEventListener('click',event=>{
 const options=$('.desk-project-options[open]');
 if(options&&!options.contains(event.target))options.open=false;
});

const originalWorkflowPanel=workflowPanel;
workflowPanel=()=>{
 const w=workflowData(),q=w.queue;
 const sourceToggle=button(chatWide?'查看原稿':'收起原稿','handoff-chat-wide','studio-source-button',`aria-controls="studio-manuscript" aria-expanded="${!chatWide}"`);
 const alternate=!['edit','revision','workflow'].includes(ui.editorTab);
 const returnToChat=alternate?button('返回审稿对话','editor-tab','studio-return-button','data-value="edit" data-studio-conversation'):'';
 const sections=[['report','审稿依据'],['media','素材与成片']]
  .map(([view,label])=>button(label,'editor-tab','ghost',`data-value="${view}" aria-pressed="${ui.editorTab===view}"`)).join('');
 const more=items=>`<details class="workflow-page-more"><summary aria-label="更多稿件操作" title="更多稿件操作"><svg class="icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.7"/><circle cx="12" cy="12" r="1.7"/><circle cx="19" cy="12" r="1.7"/></svg></summary><div class="workflow-page-menu">${sections}<button type="button" class="btn ghost studio-reset-width" data-action="studio-reset-width">恢复默认栏宽</button>${items}</div></details>`;
 if(!q)return `<div class="workflow-page-actions" role="group" aria-label="稿件操作">${returnToChat||sourceToggle}${more(originalWorkflowPanel())}</div>`;
 const source=workflowSource(),busy=q.code==='reviewing';
 const feishu=workflowFeishuActions(source,busy);
 let main='';
 if(q.code==='draft')main=ready()?button('开始审稿','review-start','primary'):button('连接模型','model-setup-from-script','primary');
 if(q.code==='recheck')main=ready()?button('复核修改','flow-recheck','primary'):button('连接模型','model-setup-from-script','primary');
 if(['handoff','waiting'].includes(q.code))main=button('复制 / 导出反馈','flow-opinion',q.code==='handoff'?'primary':'',`data-id="${q.opinion_id}"`);
 if(busy)main=button('审稿中…','review-start','primary','disabled');

 const revision=button(icon('upload')+'手动导入新版','review-intake','',`data-target="revision" data-value="file" title="从文件、正文或其他飞书链接导入此稿的新版本" ${busy?'disabled':''}`);
 return `<div class="workflow-page-actions" role="group" aria-label="稿件操作 · ${esc(q.label)}">${feishu}${returnToChat||sourceToggle}${more(revision+main+(typeof lifecycleActions==='function'?lifecycleActions(detail):''))}</div>`;
};

function handoffReplyActions(run,tools){
 const workflow=workflowData(),current=workflowRunIsCurrent(run);
 let primary='',extras=tools;
 if(current&&workflowCanConfirmReview(run)){
  const saved=workflow.opinions.find(o=>o.run_id===run.id);
  const latest=workflow.queue?.run_id===run.id;
  if(run.creator_feedback&&(!saved||saved.text===reviewTurnText(run))){
   primary=saved?button('复制反馈','flow-copy','ghost',`data-id="${saved.id}"`):
    button('复制反馈','handoff-copy-reply','ghost',`data-id="${run.id}" title="复制并在本地保存这版反馈"`);
  }else if(latest&&!saved){
   primary=button('整理给达人','handoff-wording','ghost',`data-id="${run.id}"`);
  }
  extras=workflowConfirmAction(run).replace('确认反馈并留档','逐条整理反馈')+tools;
 }else if(workflowCanConfirmReview(run)){
  extras=workflowConfirmAction(run)+tools;
 }
 const copy=reviewTurnText(run)&&!run.creator_feedback?button(icon('copy'),'review-copy-answer','ghost review-copy-answer',`data-id="${esc(run.id)}" aria-label="复制回复" title="复制回复"`):'';
 const writeback=workflowAnnotationAction(run);
 const plainAnswer=run.dialogue_answer&&!run.sheet_writeback_current&&!workflowSelectedCommentWriteback(run,workflowSource());
 if(plainAnswer)extras=writeback+extras;
 const usage=typeof replyUsage==='function'?replyUsage(run):'';
 return copy+(plainAnswer?'':writeback)+primary+usage+`<details class="handoff-reply-more"><summary>更多</summary><div>${extras}</div></details>`;
}

async function copyCreatorReply(id){
 requireSaved();
 const scriptId=detail.id,workflow=workflowData(),run=detail.runs.find(r=>r.id===id);
 if(!run?.creator_feedback||!workflowRunIsCurrent(run))throw new Error('稿件已变化，请按当前版本重新整理反馈。');
 await lockEditor(async()=>{
  const saved=await api('/api/review/confirm',{script_id:scriptId,version_id:run.snapshot.version.id,run_id:id,
   supersedes:workflow.opinions[0]?.id||null,base_decision_id:workflow.decisions?.[0]?.id||null,creator_reply:true});
  if(detail?.id!==scriptId||route().page!=='script'||route().id!==scriptId)return;
  let copied=false;
  try{await navigator.clipboard.writeText(saved.text);copied=true}catch{}
  if(copied)toast('反馈已复制并留档。');
  else showModal('反馈已留档，手动复制',`<textarea class="field large-text" readonly>${esc(saved.text)}</textarea>`,'',true);
  await refresh();
  if(detail?.id===scriptId&&route().page==='script'&&route().id===scriptId)await render();
 });
}

function feedbackDraftBody(items){
 const current=[],closed=[];
 items.forEach((item,index)=>{
  const row=`<section class="handoff-card" data-feedback-index="${index}">
   <div class="handoff-card-top"><span>${item.id?'上轮保留 · '+(itemNames[item.status]||'待修改'):'本轮新增'}</span>
    ${item.id?'':`<label><input type="checkbox" data-feedback-include="${index}" ${item.include===false?'':'checked'}>纳入反馈</label>`}</div>
   <textarea class="field" rows="2" aria-label="第 ${index+1} 条反馈内容" data-feedback-field="text" maxlength="${item.legacy?30000:20000}">${esc(item.text||'')}</textarea>
   <details class="handoff-item-details"><summary>位置与类型</summary><div class="handoff-card-meta">
    <label>位置<input type="text" class="field" data-feedback-field="location" value="${esc(item.location||'')}" placeholder="原句、配图编号或单元格"></label>
    <label>类型<select class="field" data-feedback-field="kind">${Object.entries(feedbackKinds).map(([v,t])=>`<option value="${v}" ${item.kind===v?'selected':''}>${t}</option>`).join('')}</select></label>
   </div></details></section>`;
  (item.id&&['done','ignored'].includes(item.status)?closed:current).push(row);
 });
 return `<div class="handoff-draft-list">${current.join('')}</div>${button('补充一条','handoff-add','ghost')}
  ${closed.length?`<details class="handoff-closed-items"><summary>已处理 · ${closed.length} 条</summary>${closed.join('')}</details>`:''}`;
}
function showHandoffDraft(message=''){
 const d=handoffDraft;
 showModal('整理给达人的修改意见',`<p class="field-help">稿件 V${workflowVersion(d.version_id)} · 确认后保存到本机，并复制选中的反馈。</p>${message?`<p class="form-error" role="alert">${esc(message)}</p>`:''}${feedbackDraftBody(d.items)}<details><summary>重新整理</summary><p class="field-help">使用当前模型重新整理会替换这份草稿。</p>${button('重新整理反馈','handoff-prepare','',`data-id="${d.run_id}"`)}</details>`,'确认并复制',true,'handoff-confirm');
}
workflowConfirm=async id=>{
 try{
  requireSaved();const scriptId=detail.id,current=await api('/api/scripts/'+scriptId);
  if(detail?.id!==scriptId)return;
  requireSaved();detail=current;
  if(detail.runs.find(r=>r.id===id)?.summary_only&&!await loadReviewRun(id))return;
  const run=detail.runs.find(r=>r.id===id),w=workflowData();
  if(!run||run.status!=='completed'||!workflowRunIsCurrent(run))throw new Error('请先按当前稿件和审稿依据完成审阅，再确认反馈。');
  const previous=w.opinions[0],key=[detail.id,detail.current_version_id,id,previous?.id,(w.decisions||[])[0]?.id].join(':');
  const carryPrevious=previous&&(previous.run_id===id||run.snapshot.review_workflow?.confirmed_opinion?.id===previous.id);
  handoffDraft=handoffCache.get(key)||{script_id:detail.id,version_id:detail.current_version_id,run_id:id,supersedes:previous?.id||null,base_decision_id:(w.decisions||[])[0]?.id||null,items:carryPrevious?structuredClone(w.feedback_items||[]):[],key};
  if(handoffCache.has(key)||previous?.run_id===id){showHandoffDraft();return}
  await prepareHandoff();
 }catch(error){toast(error.message,true)}
};
async function prepareHandoff(){
 const d=handoffDraft,request={};handoffLoading=request;
 showModal('正在整理修改意见',`<p role="status">正在把讨论整理成可以发出的意见，上轮未完成要求会保留。</p><p class="field-help">使用你配置的模型。关闭窗口不会确认或发送反馈。</p>`,'',true,'handoff-loading');
 let error='';
 try{const data=await api('/api/review/prepare',{script_id:d.script_id,run_id:d.run_id,base_version_id:d.version_id});d.items=data.items;d.supersedes=data.supersedes;d.base_decision_id=data.base_decision_id}
 catch(e){error=e.message;if(!d.items.length)d.items=[{text:'',kind:'change',location:'',status:'open'}]}
 if(handoffLoading!==request)return;
 handoffCache.set(d.key,d);
 if(detail?.id!==d.script_id||!$('#modal-root [data-kind="handoff-loading"]'))return;
 handoffDraft=d;showHandoffDraft(error?error+'。可以手动填写，或重新整理。':'');
}

workflowOpinion=id=>{
 const w=workflowData(),o=w.opinions.find(x=>x.id===id);if(!o)throw new Error('找不到这份确认意见');
 const sent=(w.sent||[]).find(x=>x.opinion_id===id),current=!detail.archived_at&&detail.status!=='approved'&&o.id===w.opinions[0]?.id&&workflowRunIsCurrent(detail.runs.find(r=>r.id===o.run_id));
 showModal('已确认反馈',`<p>稿件 V${workflowVersion(o.version_id)} · 反馈第 ${o.revision} 版${sent?.via_feishu?' · 已写回飞书':sent?' · 已手动发出':' · 本地已留档'}</p>${current?'':'<p class="notice">历史反馈。发回前请按当前稿件和拍摄基准重新核对。</p>'}<div class="review-markdown">${reviewRichText(o.text)}</div><div class="workflow-toolbar">${button('复制反馈','flow-copy','primary',`data-id="${id}"`)}<a class="btn" href="/api/review/export?opinion=${id}&format=docx" download>导出 Word</a>${current&&!sent?button('我已发出','handoff-sent','',`data-id="${id}"`):''}</div><p class="field-help">复制、下载仅导出这份反馈。</p>${current?button('调整这份反馈','flow-confirm','ghost',`data-id="${o.run_id}"`):''}`,'',true);
};

function feishuWritebackHistory(writebacks){
 if(!writebacks.length)return '<p class="field-help">成功将正文写回飞书后，可以在这里查看当次改动。</p>';
 return writebacks.map(receipt=>{
  const kind=receipt.scope.startsWith('comments:')?'评论对应改文':receipt.scope.startsWith('manual:')?'手动改文':'净稿写回';
  const scope=receipt.scope.startsWith('article:')?` · 第 ${esc(receipt.scope.slice(8))} 篇`:'';
  const count=receipt.change_count?`${receipt.change_count} 段正文改动`:'格式更新';
  const date=receipt.created_at?fmt(receipt.created_at):receipt.id?'已核实写回':'旧版写回';
  return `<section class="handoff-card"><div class="handoff-card-top"><b>${kind}${scope}</b><span>${date}</span></div>
   <p>${receipt.version_number?`基于 V${esc(receipt.version_number)} · `:''}${receipt.id?count:'已保存写回回执，逐次增删从新版开始记录。'}</p>
   ${receipt.id&&receipt.change_count?button('查看本次增删','feishu-writeback-record','ghost',`data-id="${esc(receipt.id)}"`):''}</section>`;
 }).join('');
}
async function showFeishuWritebackRecord(id){
 const script=detail.id;
 showModal('飞书正文写回记录','<p role="status">正在读取本次写回…</p>','',true,'feishu-writeback-record');
 const modal=$('#modal-form');
 try{
  const record=await api('/api/review/writeback-record?'+new URLSearchParams({script,receipt:id}));
  if(!modal?.isConnected||detail?.id!==script)return;
  const changes=record.paragraphs.map((row,index)=>`<section class="handoff-card"><small>第 ${index+1} 处</small><p class="pre-wrap">${row.parts.map(part=>
   part.kind==='insert'?`<ins>${esc(part.text)}</ins>`:part.kind==='delete'?`<del>${esc(part.text)}</del>`:esc(part.text)).join('')}</p></section>`).join('');
  showModal('飞书正文写回记录',`<div class="handoff-writeback-detail">${changes||'<p>本次只更新了格式。</p>'}</div>`,'',true,'feishu-writeback-record');
 }catch(error){if(modal?.isConnected)showModal('飞书正文写回记录',`<p class="form-error" role="alert">${esc(error.message)}</p>`,'',true)}
}
workflowHistory=()=>{
 const w=workflowData(),items=w.feedback_items||[],sent=w.sent||[];
 const source=workflowSource();
 // Feishu returns comments for the linked file, even for a sheet or a range.
 const commentRead=source?.kind==='feishu' && w.reads.find(r=>r.snapshot_id&&r.source?.kind==='feishu'&&r.source.url===source.url);
 const comments=commentRead?`<div class="handoff-comments"><div><strong>飞书评论</strong><small>${fmt(commentRead.created_at)} 读取${commentRead.comments_error?' · 评论未完整读到':''}</small></div>${button('查看评论','flow-comments','ghost',`data-id="${esc(commentRead.id)}"`)}</div>`:'';
 const records=detail.versions.map(v=>({date:v.created_at,title:`稿件 V${v.number}`,body:esc(v.note||'稿件已留存'),action:button(detail.versions.length===1?'查看原稿':'查看对比','handoff-diff','ghost',`data-id="${v.id}"`)+(v.id!==detail.current_version_id?button("查看 / 恢复此版","view-version","ghost",`data-id="${v.id}"`):"")}));
 for(const o of w.opinions)records.push({date:o.created_at,title:`已确认意见 · 第 ${o.revision} 版`,body:`对应稿件 V${workflowVersion(o.version_id)}`,action:button('查看 / 复制 / 导出','flow-opinion','ghost',`data-id="${o.id}"`)});
 for(const s of sent){const o=w.opinions.find(o=>o.id===s.opinion_id);records.push({date:s.created_at,title:s.via_feishu?'已写回飞书 · 等待返稿':'已手动发出 · 等待返稿',body:`反馈第 ${o?.revision||'?'} 版`,action:''})}
 const reads=[];
 for(const r of w.reads)reads.push({date:r.created_at,title:`读取记录 · ${r.error?'读取失败':r.unchanged?'内容未变':r.version_id?'已接入':'待接入'}`,body:esc(r.source?.name||'稿件')+(r.comments_error?' · 评论未完整读取':''),action:r.error?`<p>${esc(r.error)}</p>`:button('查看本次读取','flow-read','ghost',`data-id="${esc(r.id)}"`)});
 for(const r of detail.delivery?.rounds||[])records.push({date:r.created_at,title:`收到的客户意见 · 第 ${r.number} 轮`,body:r.status==='ready'?'已收齐':'收集中',action:button('查看客户意见','handoff-customer','ghost',`data-id="${esc(r.id)}"`)});
 records.sort((a,b)=>(b.date||'').localeCompare(a.date||''));
 const timeline=entries=>`<div class="handoff-timeline">${entries.map(r=>`<section><small>${fmt(r.date)}</small><h4>${r.title}</h4><p>${r.body}</p>${r.action}</section>`).join('')}</div>`;
 return `<div class="handoff-progress">${source?.kind==='feishu'||w.writebacks?.length?`<div class="panel-head"><h2>飞书正文写回</h2></div>${feishuWritebackHistory(w.writebacks||[])}`:''}
  <details class="handoff-log-group"${source?.kind==='feishu'?'':' open'}><summary>版本与反馈记录</summary>
  ${button('客户反馈与轮次','handoff-customer','ghost')}${timeline(records)}</details>
  ${comments||reads.length?`<details class="handoff-log-group"><summary>飞书评论与读取记录</summary>${comments}${timeline(reads)}</details>`:''}
  <details class="handoff-log-group"><summary>给达人的修改意见</summary>${items.length?items.map(i=>`<section class="handoff-card"><div class="handoff-card-top"><b>${feedbackKinds[i.kind]||'反馈'}</b><span>${itemNames[i.status]||'待修改'}</span></div>${i.location?button(esc(i.location)+' ↗','handoff-locate','ghost',`data-id="${i.id}"`):''}<p class="pre-wrap">${esc(i.text)}</p>${i.resolved_version_id?`<small>核对于 V${workflowVersion(i.resolved_version_id)} · ${esc(i.resolution_note||'人工核对')}</small>`:''}<div>${button('更新落实状态','handoff-resolve','',`data-id="${i.id}"`)}</div></section>`).join(''):'<p class="field-help">确认留档的修改意见会出现在这里。</p>'}</details></div>`;
};
function handoffContext(){const p=detail.project,source=workflowSource();return `<details class="handoff-context"><summary>本次依据 · ${projectBriefSummary(p)?'项目要求已填写':'项目要求待补充'} · ${source?.kind==='feishu'?'飞书读取稿':'本地稿件'}</summary><p>${esc(projectBriefSummary(p)||'添加品牌要求、产品资料与已核准口径，让审稿有明确依据。')}</p>${button('编辑项目要求','edit-project','ghost',`data-id="${detail.project_id}"`)}<p class="field-help">可在每条回复的「本次依据」查看实际参考的图片和资料。</p></details>`}

let studioRevisionState={scriptId:null,versionId:null,selected:'',mode:'highlight',views:[]};
function studioRevisionComments(inline,body){
 if(!inline)return body;
 return `<div id="inline-feishu-comments" data-review-read="${esc(inline.read.id)}">${inline.index()}${body}${inline.remaining()}</div>`;
}
function studioRevisionContent(){
 const state=studioRevisionState;
 const view=state.views.find(item=>item.id===state.selected)||state.views[0];
 const original=reviewOriginalUrl(workflowSource());
 const feishuLink=/^https:\/\//.test(original)?`<a class="btn ghost" href="${esc(original)}" target="_blank" rel="noopener noreferrer">飞书原生修订 ↗</a>`:'';
 if(!view)return {tools:'',body:studioRevisionComments(workflowInlineComments(currentPackage(),'',{}),
  `<p class="field-help">暂无可对照的修订稿。生成 AI 改稿或保存新版后即可查看。</p>${feishuLink}`)};
 state.selected=view.id;
 const visibleText=row=>row.parts.filter(part=>part.kind!=='delete').map(part=>part.text).join('');
 const changed=row=>row.parts.some(part=>part.kind!=='equal'&&part.text.trim());
 const changeCount=view.rows.filter(changed).length;
 const plain=view.rows.filter(row=>!row.deleted).map(visibleText).join('\n');
 const inline=workflowInlineComments(currentPackage(),plain,view);
 const picker=state.views.length>1?`<label class="studio-revision-picker"><span>修订来源</span><select id="studio-revision-source" class="field">${state.views.map(item=>`<option value="${esc(item.id)}" ${item.id===view.id?'selected':''}>${esc(item.label)}</option>`).join('')}</select></label>`:`<strong>${esc(view.label)}</strong>`;
 let offset=0;
 const rows=view.rows.map(row=>{
  const line=visibleText(row);
  const text=inline&&!row.deleted?inline.renderLine(line,offset,row.parts):row.parts.map(({kind,text})=>
   kind==='delete'?`<del>${esc(text)}</del>`:kind==='insert'?`<ins>${esc(text)}</ins>`:esc(text)).join('');
  if(!row.deleted)offset+=line.length+1;
  const removed=row.parts.filter(part=>part.kind==='delete').map(part=>part.text).join('').trim();
  const badge=removed&&!row.parts.some(part=>part.kind==='insert'&&part.text.trim())?
   `<span class="studio-revision-removal">删去 ${Array.from(removed).length} 字</span>`:'';
  return `<div class="studio-revision-row" ${changed(row)?'data-revision-change tabindex="-1"':''} ${row.deleted?'data-revision-deleted':''}>${text||'&nbsp;'}${badge}</div>`;
 }).join('');
 const tools=`<div class="studio-revision-tools">${picker}<div class="studio-revision-actions">
 ${button(`查看 V${esc(view.before_number)} 原稿`,'view-version','ghost',`data-id="${esc(view.before_id)}"`)}
 ${changeCount?`<label class="studio-revision-picker"><span>显示</span><select class="field" id="studio-revision-mode">
 ${[['highlight','改动高亮'],['compare','增删对照'],['clean','净稿']].map(([mode,label])=>`<option value="${mode}" ${mode===state.mode?'selected':''}>${label}</option>`).join('')}
 </select></label>`:''}${feishuLink}
 ${changeCount?`<div class="studio-revision-navigation" ${state.mode==='clean'?'hidden':''}>
  ${button('上一处','studio-revision-previous','ghost','aria-label="上一处改动"')}
  <span class="studio-revision-position" role="status">共 ${changeCount} 处</span>
  ${button('下一处改动','studio-revision-next','ghost')}
 </div>`:''}
 </div></div>`;
 const help=view.id==='draft'?`对照生成这份改稿时的 V${esc(view.before_number)} 原稿。`:`仅显示 V${esc(view.before_number)} 到 V${esc(view.after_number??workflowVersion(detail.current_version_id))} 的正文增删。`;
 const body=`<p class="field-help studio-revision-help">${help}${changeCount?'':' 这两份正文内容一致。'}</p><article class="review-prose studio-revision-copy" aria-label="修订稿正文" data-mode="${state.mode}">${studioRevisionComments(inline,rows)}</article>`;
 return {tools,body};
}
function renderStudioRevision(panel,toolbar){
 const {tools,body}=studioRevisionContent();
 const top=toolbar.closest('.studio-manuscript-top');
 if(top){
  $('#inline-feishu-index',top)?.remove();
  $('[data-action="inline-comment-toggle"]',top)?.setAttribute('aria-expanded','false');
 }
 toolbar.innerHTML=tools;
 toolbar.hidden=!tools;
 panel.innerHTML=body;
}
async function drawStudioRevision(){
 const panel=$('#studio-revision-panel'),toolbar=$('#studio-revision-tools');
 if(!panel||!toolbar||!detail)return;
 const id=detail.id;
 panel.setAttribute('aria-busy','true');
 const versionId=detail.current_version_id;
 if(studioRevisionState.scriptId!==id||studioRevisionState.versionId!==versionId)
  studioRevisionState={scriptId:id,versionId,selected:'version',mode:'highlight',views:[]};
 try{
  const data=await api('/api/review/manuscript-revision?script='+encodeURIComponent(id));
  if(panel!==$('#studio-revision-panel')||detail?.id!==id)return;
  studioRevisionState.views=data.views;
  renderStudioRevision(panel,toolbar);
 }catch(error){
  if(panel===$('#studio-revision-panel')){
   toolbar.replaceChildren();toolbar.hidden=true;
   panel.innerHTML=`<p class="form-error" role="alert">${esc(error.message)}</p>${button('重试','studio-revision-retry','ghost')}`;
  }
 }finally{panel.removeAttribute('aria-busy')}
}

function studioReviewProgress(workflow){
 const queue=workflow.queue||{};
 const hints={
  draft:['待审稿','可在对话中说明要改的地方。'],reviewing:['AI 正在处理','可在输入框旁停止审稿对话。'],
  confirm:['待确认反馈','查看这轮意见并确认可交付内容。'],handoff:['待发回','反馈已留档，可复制或导出。'],
  waiting:['等待返稿','收到新版后可从飞书更新。'],recheck:['更新后待核对','可对照上一版或在对话中复核。'],
 };
 let state=hints[queue.code];
 if(queue.code!=='reviewing'&&queue.feishu_progress==='preview')state=['有改稿待预览','预览后可微调文字，再确认写回。'];
 if(queue.code==='draft'&&queue.feishu_progress==='written')state=['已写回飞书','可以继续对话修改。'];
 if(!state)return '';
 return `<div class="studio-review-state" aria-label="当前进度"><strong class="studio-review-progress">${state[0]}</strong><span class="studio-review-next">${state[1]}</span></div>`;
}

function studioReviewReport(){
 const run=selectedRun();
 if(!run)return '<div class="studio-audit">'+empty('还没有审稿记录','第一次审稿或改稿对话完成后，这里会显示本轮依据。')+'</div>';
 const steps=run.steps||[];
 const find=stage=>steps.find(step=>step.stage===stage);
 const read=stage=>{try{return JSON.parse(find(stage)?.content)}catch{return null}};
 const group=(label,caption,html)=>`<details class="studio-audit-group"><summary><strong>${label}</strong><span>${esc(caption)}</span></summary><div class="studio-audit-detail">${html}</div></details>`;
 const rows=[];
 const sources=read('审稿依据目录');
 const brief=Array.isArray(sources)?sources.filter(item=>['project_brief','project_brief_pdf','project_brief_file','content_form_brief'].includes(item?.source_type)):[];
 const legacyBrief=find('读取项目 Brief');
 const legacyForm=read('内容形式依据');
 if(brief.length||legacyBrief||legacyForm){
  const briefItems=brief.map(item=>`<details class="history-step"><summary>${esc(item.label)}</summary><p class="pre-wrap">${esc(item.text)}</p></details>`).join('');
  rows.push(group('项目 Brief 与内容形式要求',brief.length?`${brief.length} 项`:'',briefItems||
   [legacyBrief&&projectBriefSummary(run.snapshot.project),legacyForm?.brief].filter(Boolean).map(value=>`<p class="pre-wrap">${esc(value)}</p>`).join('')||
   '<p class="field-help">这轮记录了资料读取，未保存可展开的条目。</p>'));
 }
 const cases=find('项目案例检索'),experience=find('审稿经验检索'),coverage=find('审核覆盖范围');
 if(cases){
  const count=read(cases.stage)?.cases?.length;
  rows.push(group('历史卡审案例',count==null?'':`命中 ${count} 条`,renderStep(cases)));
 }
 if(experience){
  const record=read(experience.stage);
  const count=record?.count??record?.memories?.length;
  rows.push(group('审稿经验',count==null?'':`纳入 ${count} 条`,renderStep(experience)));
 }
 const skillStep=find('已选 Skill')||find('Skill 匹配');
 const skills=reviewSkillEvidence({...run,steps});
 if(skillStep||skills.skills?.length)rows.push(group('审稿 Skill',`${skills.skills?.length||0} 条`,reviewSkillEvidenceBody(skills)));
 const samples=read('风格参考');
 if(typeof styleRunEvidence==='function'&&(samples||find('认可样稿未匹配'))){
  rows.push(group('认可样稿',`匹配 ${Array.isArray(samples)?samples.length:0} 份`,styleRunEvidence(run)));
 }
 if(coverage){
  const inspected=read(coverage.stage);
  const caption=inspected?`图片 ${inspected.visuals_sent??0} / ${inspected.visuals_available??0} 张`:'';
  rows.push(group('检查范围',caption,renderStep(coverage)));
 }
 const scope=find('本轮资料范围')?.content;
 const response=find('审核对话')||find('审核报告');
 const selector=`<label for="report-run">选择审稿记录</label><select id="report-run" class="filter-select" aria-label="查看哪次审核">${detail.runs.map(item=>
  `<option value="${esc(item.id)}"${item.id===run.id?' selected':''}>V${esc(item.snapshot.version.number)} · ${fmt(item.created_at)}</option>`).join('')}</select>`;
 return `<section class="studio-audit" aria-label="审稿依据"><div class="studio-audit-head"><h2>审稿依据</h2><div class="studio-audit-picker">${selector}</div></div>
  <div class="report-meta">${badge(run.status)}<span>${esc(run.model||'')}${scope?' · '+esc(scope):''}</span></div>
  ${run.error?`<p class="notice error">${esc(run.error)}</p>`:''}
  <div class="studio-audit-groups">${rows.join('')||'<p class="field-help">这轮暂未记录可展示的参考资料。</p>'}
  ${response?group('本轮回复','',`<div class="review-markdown">${reviewAnswerText(response.content,run)}</div>`):''}</div>
  ${steps.length?group('运行明细','',steps.map(step=>`<details class="history-step"><summary>${esc(step.stage)}</summary>${renderStep(step)}</details>`).join('')):''}</section>`;
}

function studioManuscript(){
 const tab=(id,label)=>button(label,'editor-tab',ui.editorTab===id?'active':'',`data-value="${id}" aria-pressed="${ui.editorTab===id}"`);
 const editing=ui.editorTab==='edit'&&(reviewState.editing
  ?'<div class="note-edit-actions">'+button('取消','review-cancel-edit','ghost')+button('保存修改','review-save','primary')+'</div>'
  :button('编辑','review-edit','ghost'));
 const comments=(ui.editorTab==='revision'||ui.editorTab==='edit'&&!reviewState.editing)?workflowInlineCommentButton():'';
 return `<section id="studio-manuscript" class="review-manuscript" aria-label="原稿、修订稿与记录">
 <div class="studio-manuscript-top"><div class="review-manuscript-heading"><div class="review-primary-tabs">${tab('edit','原稿')}${tab('revision','修订稿')}${tab('workflow','修改记录')}</div><div class="studio-manuscript-actions">${comments}${editing||''}</div></div>${ui.editorTab==='revision'?'<div id="studio-revision-tools" hidden></div>':''}</div>
 <div id="editor-body">${ui.editorTab==='revision'?'<div id="studio-revision-panel" aria-busy="true"><p class="field-help" role="status">正在读取修订稿…</p></div>':ui.editorTab==='report'?studioReviewReport():editorBody()}</div>
 <div class="review-secondary-tabs">${button(manuscriptWide?'并排查看':'专注读稿','handoff-wide','ghost',`aria-pressed="${manuscriptWide}"`)}
 <details class="review-more"><summary>更多记录</summary>${button('手动录入意见','feedback-quick','ghost')}${button('审稿依据','editor-tab','ghost','data-value="report"')}${button('操作记录','editor-tab','ghost','data-value="log"')}${button('记录客户确认','confirm-stage','ghost')}<a href="/api/export?script=${esc(detail.id)}" download>导出全部记录</a></details></div></section>`;
}

editorView=()=>{
 if(reviewState.scriptId!==detail.id){
  reviewState.scriptId=detail.id;reviewState.editing=false;reviewState.sheet=0;reviewState.sheetView='table';reviewState.sheetFocus='';
  const panelWidth=$('.studio-shell .main')?.clientWidth;
  const narrow=panelWidth?panelWidth<=760:(window.matchMedia?.('(max-width: 990px)')?.matches??true);
  chatWide=['edit','revision','workflow'].includes(ui.editorTab)&&narrow;
  syncInitialStudioLayout=true;
  manuscriptWide=false;reviewLayoutScrollKey='';reviewLayoutScrolls={};
 }
 const version=workflowVersion(detail.current_version_id);
 const progress=studioReviewProgress(workflowData());
 const title=esc(detail.title);
 return `<section class="review-page studio-chat ${chatWide?'chat-wide':manuscriptWide?'manuscript-wide':''}" data-studio-script="${esc(detail.id)}">
 <header class="review-page-heading"><div class="studio-review-title"><h1 title="${title}">${title}</h1><span class="review-version">V${version}</span></div>
 <div class="studio-review-meta"><dl class="studio-review-identity">
  <div><dt>项目</dt><dd><a href="#project/${esc(detail.project_id)}">${esc(detail.project.name)}</a></dd></div>
  <div><dt>内容形式</dt><dd>${button(esc(detail.content_form?.name||'未设置'),'content-form-assign','ghost content-form-tag','title="设置这份稿件的内容形式"')}</dd></div>
  <div><dt>达人</dt><dd>${esc(detail.creator.name)}</dd></div>
 </dl>${progress}</div><div class="review-heading-actions">${workflowPanel()}</div></header>
 <div class="review-layout">${reviewAgent()}<div class="studio-review-splitter" tabindex="0" role="separator" aria-orientation="vertical" aria-label="调整审稿对话栏宽度" aria-description="用方向键调整，按回车恢复默认" aria-controls="studio-review-dialogue studio-manuscript" aria-valuemin="${minStudioChatWidth}" aria-valuemax="${maxStudioChatWidth}" aria-valuenow="${studioChatWidth}" aria-valuetext="对话区 ${studioChatWidth}%" title="拖动调整左右栏宽度，双击恢复默认"></div>${studioManuscript()}</div></section>`;
};

function captureStudioChatPosition(scriptId){
 const page=$('[data-studio-script]');
 if(!page||page.dataset.studioScript!==scriptId)return null;
 const chat=$('.review-conversation',page),source=$('.review-manuscript',page);
 return {nearEnd:chat.scrollHeight-chat.scrollTop-chat.clientHeight<40,chat:chat.scrollTop,source:source.scrollTop};
}
function restoreStudioChatPosition(previous){
 const page=$('[data-studio-script]');
 if(!page)return;
 const layout=$('.studio-review-splitter',page)?.parentElement;
 if(layout)applyStudioChatWidth(layout,studioChatWidth);
 if(syncInitialStudioLayout&&page.clientWidth){
  syncInitialStudioLayout=false;
  const narrow=page.clientWidth<=760;
  if(ui.editorTab==='edit'&&narrow!==chatWide)setReviewLayout(narrow?'chat':'split');
 }
 const chat=$('.review-conversation',page),source=$('.review-manuscript',page);
 chat.scrollTop=previous&&!previous.nearEnd?previous.chat:chat.scrollHeight;
 if(previous)source.scrollTop=previous.source;
}

function applyStudioChatWidth(layout,value,persist=false){
 studioChatWidth=clampStudioChatWidth(value);
 layout.style.setProperty('--studio-chat-share',`${studioChatWidth}%`);
 const separator=$('.studio-review-splitter',layout);
 separator?.setAttribute('aria-valuenow',String(studioChatWidth));
 separator?.setAttribute('aria-valuetext',`对话区 ${studioChatWidth}%`);
 if(persist){try{localStorage.setItem(studioChatWidthKey,String(studioChatWidth))}catch{}}
}
let studioSplitDrag=null;
document.addEventListener('pointerdown',e=>{
 const separator=e.target.closest('.studio-review-splitter');
 if(!separator||e.button!==0||!e.isPrimary)return;
 const layout=separator.parentElement;
 const space=layout.clientWidth-separator.offsetWidth;
 if(space<=0)return;
 studioSplitDrag={separator,layout,pointer:e.pointerId,x:e.clientX,start:studioChatWidth,space};
 separator.focus({preventScroll:true});
 separator.setPointerCapture(e.pointerId);
 layout.classList.add('is-resizing');
 e.preventDefault();
});
document.addEventListener('pointermove',e=>{
 const drag=studioSplitDrag;
 if(!drag||e.pointerId!==drag.pointer||!drag.layout.isConnected)return;
 const width=clampStudioChatWidth(drag.start+100*(e.clientX-drag.x)/drag.space);
 if(width!==studioChatWidth)applyStudioChatWidth(drag.layout,width);
});
function finishStudioSplitDrag(e){
 const drag=studioSplitDrag;
 if(!drag||drag.pointer!==e.pointerId)return;
 studioSplitDrag=null;
 drag.layout.classList.remove('is-resizing');
 if(e.type==='pointercancel')applyStudioChatWidth(drag.layout,drag.start);
 else if(studioChatWidth!==drag.start)applyStudioChatWidth(drag.layout,studioChatWidth,true);
}
for(const event of ['pointerup','pointercancel','lostpointercapture'])document.addEventListener(event,finishStudioSplitDrag);
document.addEventListener('keydown',e=>{
 const openMenu=e.key==='Escape'&&e.target.closest?.('.workflow-page-more[open]');
 if(openMenu){e.preventDefault();openMenu.open=false;$('summary',openMenu)?.focus();return}
 const separator=e.target.closest?.('.studio-review-splitter');
 if(!separator)return;
 const step=e.shiftKey?5:2;
 const width={ArrowLeft:studioChatWidth-step,ArrowRight:studioChatWidth+step,
  Home:minStudioChatWidth,End:maxStudioChatWidth,Enter:defaultStudioChatWidth}[e.key];
 if(!Number.isFinite(width))return;
 e.preventDefault();
 applyStudioChatWidth(separator.parentElement,width,true);
});
document.addEventListener('dblclick',e=>{
 const separator=e.target.closest('.studio-review-splitter');
 if(separator)applyStudioChatWidth(separator.parentElement,defaultStudioChatWidth,true);
});

// Width changes preserve the live editor, unsent message and both scroll positions.
function setReviewLayout(mode){
 const key=[detail?.id,detail?.current_version_id,ui.editorTab].join(':');
 if(reviewLayoutScrollKey!==key){reviewLayoutScrollKey=key;reviewLayoutScrolls={}}
 const from=chatWide?'chat':manuscriptWide?'manuscript':'split',conversation=$('.review-conversation'),manuscript=$('.review-manuscript');
 reviewLayoutScrolls[from]={chat:conversation?.scrollTop||0,manuscript:manuscript?.scrollTop||0};
 manuscriptWide=mode==='manuscript';chatWide=mode==='chat';
 const page=$('.review-page');if(!page)return;
 page.classList.toggle('manuscript-wide',manuscriptWide);page.classList.toggle('chat-wide',chatWide);
 autoSizeNoteFields();
 const sourceControl=$('[data-action="handoff-chat-wide"]',page),wideControl=$('[data-action="handoff-wide"]',page);
 if(sourceControl){sourceControl.textContent=chatWide?'查看原稿':'收起原稿';sourceControl.setAttribute('aria-expanded',String(!chatWide))}
 if(wideControl){wideControl.textContent=manuscriptWide?'并排查看':'专注读稿';wideControl.setAttribute('aria-pressed',String(manuscriptWide))}
 const saved=reviewLayoutScrolls[mode];if(saved){if(conversation)conversation.scrollTop=saved.chat;if(manuscript)manuscript.scrollTop=saved.manuscript}
}
document.addEventListener('click',e=>{
 const el=e.target.closest('[data-action]'),action=el?.dataset.action;
 const menu=$('.workflow-page-more');if(menu&&!e.target.closest('.workflow-page-more > summary'))menu.open=false;
 if(!el||el.disabled)return;
 if(action==='studio-reset-width'){
  const layout=$('.studio-chat .review-layout');
  if(layout)applyStudioChatWidth(layout,defaultStudioChatWidth,true);
  if(menu)$('summary',menu)?.focus({preventScroll:true});
  return;
 }
 if(action==='studio-revision-retry')void drawStudioRevision();
 if(action==='feishu-writeback-record')void showFeishuWritebackRecord(el.dataset.id);
 if(action==='studio-revision-next'||action==='studio-revision-previous'){
  const pane=el.closest('#studio-manuscript'),top=el.closest('.studio-manuscript-top');
  const changes=$$('#studio-revision-panel [data-revision-change]');
  if(!pane||!top||!changes.length)return;
  const current=changes.findIndex(row=>row.classList.contains('is-current')),advance=action==='studio-revision-next'?1:-1;
  const index=current<0?(advance>0?0:changes.length-1):(current+advance+changes.length)%changes.length;
  changes[current]?.classList.remove('is-current');
  const next=changes[index];
  next.classList.add('is-current');next.focus({preventScroll:true});
  pane.scrollTop+=next.getBoundingClientRect().top-top.getBoundingClientRect().bottom-8;
  const position=$('.studio-revision-position',top);
  if(position)position.textContent=`第 ${index+1} 处 / 共 ${changes.length} 处`;
 }
 if(['flow-history','feedback-open','show-memory','handoff-customer','handoff-diff','handoff-locate','editor-tab'].includes(action)){
  if(dirty||editorBusy||action==='editor-tab'&&el.matches('[data-studio-conversation]'))return;
  if(['review-settings','learning-manager'].includes($('#modal-form')?.dataset.kind))closeModal(true);
  if(chatWide)setReviewLayout('split');
 }
},true);
document.addEventListener('change',e=>{
 const panel=$('#studio-revision-panel'),toolbar=$('#studio-revision-tools');
 if(!panel||!toolbar)return;
 if(e.target.id==='studio-revision-source'){
  studioRevisionState.selected=e.target.value;renderStudioRevision(panel,toolbar);
  $('#studio-revision-source',toolbar)?.focus({preventScroll:true});
 }
 if(e.target.id==='studio-revision-mode'){
  studioRevisionState.mode=e.target.value;
  $('.studio-revision-copy',panel)?.setAttribute('data-mode',e.target.value);
  $('.studio-revision-navigation',toolbar)?.toggleAttribute('hidden',e.target.value==='clean');
 }
});

document.addEventListener('input',e=>{const card=e.target.closest('[data-feedback-index]');if(!card||!handoffDraft)return;const i=handoffDraft.items[Number(card.dataset.feedbackIndex)],field=e.target.dataset.feedbackField;if(field)i[field]=e.target.value; if(e.target.dataset.feedbackInclude!==undefined)i.include=e.target.checked;handoffCache.set(handoffDraft.key,handoffDraft)});
function handoffCellLocation(location,sheets){
 const refs=[...location.matchAll(/(?<![A-Z0-9_])\$?([A-Z]{1,3})\$?([1-9]\d*)(?![A-Z0-9_])/gi)];
 const qualifiers=[],names=sheets.map((s,sheet)=>({sheet,name:s.name})).sort((a,b)=>b.name.length-a.name.length);
 for(const ref of refs){
  const before=location.slice(0,ref.index).replace(/[\s!！·:：/]+$/u,'');
  for(const {sheet,name} of names){
   const variants=[name,"'"+name.replaceAll("'","''")+"'",'【'+name+'】','['+name+']','“'+name+'”','《'+name+'》'];
   const match=variants.find(v=>before.toLowerCase().endsWith(v.toLowerCase())&&
     (before.length===v.length||/[\s，,。；;：（(、]/u.test(before[before.length-v.length-1])));
   if(match){
    qualifiers.push({sheet,start:before.length-match.length,end:before.length});
    break;
   }
  }
 }
 const cells=[...new Set(refs.filter(ref=>!qualifiers.some(q=>ref.index>=q.start&&ref.index<q.end))
   .map(ref=>ref[1].toUpperCase()+ref[2]))];
 const indexes=new Set(qualifiers.map(q=>q.sheet));
 const plain=cells.length===1&&location.trim().replaceAll('$','').toUpperCase()===cells[0];
 const sheet=indexes.size===1?[...indexes][0]:sheets.length===1&&plain?0:-1;
 return {sheet,cells};
}

async function handoffLocate(item,choice=null){
 requireSaved();
 const scriptId=detail.id,versionId=detail.current_version_id,sheets=currentPackage().sheets||[],location=item.location||'';
 const {sheet,cells}=handoffCellLocation(location,sheets);
 if(cells.length&&sheets.length&&!choice&&(sheet<0||cells.length>1)){
  const sheetOptions=sheets.map((s,i)=>`<option value="${i}" ${i===sheet?'selected':''}>${esc(s.name)}</option>`).join('');
  const addresses=cells.map(addr=>`<option>${esc(addr)}</option>`).join('');
  showModal('选择反馈位置',`<p class="pre-wrap">${esc(location)}</p><label>工作表<select class="field" name="sheet" required><option value="">请选择工作表</option>${sheetOptions}</select></label><label>单元格<select class="field" name="cell" required>${cells.length>1?'<option value="">请选择单元格</option>':''}${addresses}</select></label>`,'定位到单元格',false,'handoff-location',item.id);
  Object.assign($('#modal-form').dataset,{script:scriptId,base:versionId});
  return;
 }
 const cell=choice?.cell||cells[0];
 if(cell&&sheets.length){
  reviewState.sheet=choice?.sheet??sheet;
  reviewState.sheetView='table';
  reviewState.sheetFocus=cell;
  reviewState.editing=false;
 }
 ui.editorTab='edit';
 await render();
 if(detail?.id!==scriptId||detail.current_version_id!==versionId||route().id!==scriptId){toast('稿件已变化，请重新核对反馈位置。',true);return}
 const picture=location.match(/(?:配图|图)\s*(\d+)/);
 let target=cell&&sheets.length?$(`.review-document [data-cell="${cell}"]`):picture?$(`[aria-label="放大查看配图 ${Number(picture[1])}"]`)?.closest('figure'):null;
 if(cell&&sheets.length){
  reviewState.sheetFocus='';
  if(!target){
   const [,letters,digits]=/^([A-Z]+)(\d+)$/.exec(cell)||[];
   const col=Array.from(letters||'').reduce((n,ch)=>26*n+ch.charCodeAt(0)-64,0),row=Number(digits);
   target=$$('.review-document .sheet-grid td[colspan],.review-document .sheet-grid td[rowspan]').find(td=>{
    const r=Number(td.dataset.r),c=Number(td.dataset.c);
    return r<=row&&row<r+td.rowSpan&&c<=col&&col<c+td.colSpan;
   });
  }
 }
 if(!target){toast('未找到对应位置，请对照原文：'+location);return}
 target.scrollIntoView({block:'center'});target.classList.add('handoff-highlight');
 setTimeout(()=>target.classList.remove('handoff-highlight'),2500);
}
document.addEventListener('submit',async e=>{
 const form=e.target;if(form.dataset.kind!=='handoff-location')return;
 e.preventDefault();e.stopImmediatePropagation();
 try{
  if(detail?.id!==form.dataset.script||detail.current_version_id!==form.dataset.base)throw new Error('稿件已变化，请重新核对位置。');
  requireSaved();
  const item=workflowData().feedback_items.find(x=>x.id===form.dataset.id);
  const choice={sheet:Number(form.elements.sheet.value),cell:form.elements.cell.value};
  closeModal(true);await handoffLocate(item,choice);
 }catch(error){toast(error.message,true)}
},true);
function handoffResolutionForm(item,note,conflict=''){
 const notice=conflict?`<p class="form-error" role="alert">${esc(conflict)}</p>`:'';
 const choices=Object.entries(itemNames).map(([v,n])=>`<option value="${v}" ${item.status===v?'selected':''}>${n}</option>`).join('');
 showModal('核对落实情况',`${notice}<p class="pre-wrap">${esc(item.text)}</p><label>落实情况<select class="field" name="status">${choices}</select></label><label>核对依据<textarea class="field" name="note" rows="3" placeholder="例如：V2 的 B14 已按要求修改">${esc(note)}</textarea></label>`,'保存核对结果',true,'handoff-resolve');
 Object.assign($('#modal-root form').dataset,{script:detail.id,item:item.id,version:detail.current_version_id,revision:item.revision_id,decision:item.decision_id||''});
 if(conflict)modalDirty=true;
}
document.addEventListener('submit',async e=>{
 const kind=e.target.dataset.kind;if(!['handoff-confirm','handoff-resolve','handoff-sent'].includes(kind))return;
 e.preventDefault();e.stopImmediatePropagation();const submit=$('[type="submit"]',e.target);if(submit.disabled)return;submit.disabled=true;
 try{
  if(kind==='handoff-confirm'){
   const d=handoffDraft;const saved=await api('/api/review/confirm',{script_id:d.script_id,version_id:d.version_id,run_id:d.run_id,supersedes:d.supersedes,base_decision_id:d.base_decision_id,items:d.items.filter(i=>i.id||i.include!==false)});
   handoffCache.delete(d.key);
   if(!e.target.isConnected||handoffDraft!==d||detail?.id!==d.script_id)return;
   let copied=false;
   try{await navigator.clipboard.writeText(saved.text);copied=true}catch{}
   if(!e.target.isConnected)return;
   closeModal(true);await refresh();await render();
   if(copied)toast('反馈已复制并留档。');
   else if(detail?.id===d.script_id){workflowOpinion(saved.id);toast('反馈已留档，请在窗口中复制。')}
  }else if(kind==='handoff-sent'){
   await api('/api/review/sent',{script_id:e.target.dataset.script,opinion_id:e.target.dataset.opinion,base_version_id:e.target.dataset.version});closeModal(true);await refresh();await render();toast('已记录手动发出，等待返稿。');
  }else{
   await api('/api/review/resolve',{script_id:e.target.dataset.script,item_id:e.target.dataset.item,base_version_id:e.target.dataset.version,base_item_revision_id:e.target.dataset.revision,base_decision_id:e.target.dataset.decision||null,status:e.target.elements.status.value,note:e.target.elements.note.value});closeModal(true);await refresh();await render();toast('落实状态已记录。');
  }
 }catch(error){
  if(!e.target.isConnected)return;
  if(kind==='handoff-resolve'&&error.currentReviewItem)handoffResolutionForm(error.currentReviewItem,e.target.elements.note.value,error.message);
  else $('#modal-error').innerHTML=`<p class="form-error">${esc(error.message)}</p>`;
 }finally{if(submit.isConnected)submit.disabled=false}
},true);
document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-action]');if(!el||el.disabled||!el.dataset.action.startsWith('handoff-'))return;
 const {action,id}=el.dataset;el.disabled=true;
 try{
  if(action==='handoff-copy-reply')await copyCreatorReply(id);
  if(action==='handoff-wording'){
   if(workflowData().queue?.run_id!==id)throw new Error('请从最新审稿回复整理反馈。');
   if($('#review-message')?.value.trim()||reviewImagesFor(detail.id).length){toast('请先发送或清空输入框里的消息。');return}
   await reviewSend('把我们刚才确认要改的地方整理成可以直接发给达人的话。');
  }
  if(action==='handoff-add'){handoffDraft.items.push({text:'',location:'',kind:'change',status:'open'});showHandoffDraft()}
  if(action==='handoff-prepare')await prepareHandoff();
  if(action==='handoff-sent'){
   showModal('记录已手动发出',`<p>确认你已经把这份反馈手动发给达人或提交到飞书。</p><p class="field-help">这里只更新本地进度，不会发送消息，也不代表客户定稿。</p>`,'我已发出，等待返稿',true,'handoff-sent');
   const f=$('#modal-root form');Object.assign(f.dataset,{script:detail.id,opinion:id,version:detail.current_version_id});
  }
  if(action==='handoff-resolve'){
   const i=workflowData().feedback_items.find(x=>x.id===id);
   handoffResolutionForm(i,i.resolution_note||'');
  }
  if(action==='handoff-customer'){
   requireSaved();
   if(id)ui.feedbackRound=id;
   ui.editorTab='feedback';
   await render();
   const panel=$('#studio-manuscript');
   if(panel)panel.scrollTop=0;
  }
  if(action==='handoff-diff'){
   requireSaved();
   const versions=detail.versions,index=versions.findIndex(v=>v.id===id);
   if(index<0)return;
   if(versions.length===1){ui.editorTab='edit'}
   else{ui.left=versions[Math.max(0,index-1)].id;ui.right=versions[Math.max(1,index)].id;ui.editorTab='diff'}
   await render();
  }
  if(action==='handoff-wide')setReviewLayout(manuscriptWide?'split':'manuscript');
  if(action==='handoff-chat-wide')setReviewLayout(chatWide?'split':'chat');
  if(action==='handoff-settings'){
   showModal('对话选项',reviewSettingsBody(),'',false,'review-settings');
   if(typeof watchReviewOptionUsage==='function')watchReviewOptionUsage($('#modal-form'));
  }
  if(action==='handoff-locate'){
   const item=workflowData().feedback_items.find(x=>x.id===id);
   if(item)await handoffLocate(item);
  }
 }catch(error){toast(error.message,true)}finally{if(el.isConnected)el.disabled=false}
});
