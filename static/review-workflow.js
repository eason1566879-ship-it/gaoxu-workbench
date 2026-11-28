'use strict';
// Source reads, confirmed opinions and client approvals are deliberately separate records.
let workflowDraft=null;
const workflowPlainText=reviewRichText;
reviewRichText=text=>{
 const lines=text.split(/\r?\n/),parts=[];let prose=[];
 const cells=line=>line.trim().replace(/^\|/,'').replace(/\|$/,'').split('|').map(x=>x.trim());
 const inline=value=>esc(value).replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>').replace(/`([^`\n]+)`/g,'<code>$1</code>');
 for(let i=0;i<lines.length;i++){
  if(lines[i].trim().startsWith('|')&&i+1<lines.length&&cells(lines[i+1]).every(x=>/^:?-{3,}:?$/.test(x))){
   if(prose.length){parts.push(workflowPlainText(prose.join('\n')));prose=[]}
   const head=cells(lines[i]);i+=2;const body=[];
   while(i<lines.length&&lines[i].trim().startsWith('|')){body.push(cells(lines[i]));i++}i--;
   parts.push(`<div class="workflow-result-table"><table><thead><tr>${head.map(x=>'<th>'+inline(x)+'</th>').join('')}</tr></thead><tbody>${body.map(row=>'<tr>'+head.map((_,j)=>'<td>'+inline(row[j]||'')+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`);
  }else prose.push(lines[i]);
 }
 if(prose.length)parts.push(workflowPlainText(prose.join('\n')));
 return parts.join('');
};
const WorkflowBase={editorBody,reviewAgent,reviewConversation,reviewSource,reviewIntakeResult};
function workflowData(){return detail.review_workflow||{reads:[],opinions:[],context:{}}}
function workflowVersion(id){return detail.versions.find(v=>v.id===id)?.number||'?'}
function workflowSource(){
 const workflow=workflowData();
 if(workflow.context && 'source_read_id' in workflow.context){
  return workflow.reads.find(read=>read.id===workflow.context.source_read_id)?.source || currentPackage().source;
 }
 let version=detail.versions.find(v=>v.id===detail.current_version_id);
 const seen=new Set();
 while(version&&!seen.has(version.id)){
  seen.add(version.id);
  const read=workflowData().reads.find(r=>r.version_id===version.id);if(read)return read.source;
  if(!['manual','ai'].includes(version.source)||!version.parent_id)return version.package?.source;
  version=detail.versions.find(v=>v.id===version.parent_id);
 }
 return currentPackage().source;
}
function workflowInputsAreCurrent(run){
 const workflow=workflowData(), current=workflow.context?.source_read_id, observed=run?.snapshot.review_workflow?.source_read_id;
 const sameEvidence=!current&&!observed || current===observed || (()=>{
  const latest=workflow.reads.find(r=>r.id===current), prior=workflow.reads.find(r=>r.id===observed);
  return !!latest?.comment_key && latest.comment_key===prior?.comment_key && latest.comments_error===prior.comments_error;
 })();
 const snapshot=run?.snapshot;
 const signed=detail.delivery?.confirmations?.find(item=>item.phase==='script');
 const inputsMatch=snapshot && (snapshot.requirements_current!==undefined?!!snapshot.requirements_current:
   (snapshot.feedback_round||snapshot.approved_script?.id===signed?.id) &&
   [['project','brief'],['project','brief_file_id'],['creator','notes'],['creator','platform'],['content_form','brief']].every(([k,f])=>(snapshot[k]?.[f]||'')===(detail[k]?.[f]||'')));
 return !!run && inputsMatch && !run.snapshot.context_erased
  && (run.snapshot.script?.content_form_id||run.snapshot.content_form?.id||null)===(detail.content_form_id||null)
  && (run.snapshot.review_workflow?.stage||'script')===(workflow.stage||'script') && sameEvidence;
}
function workflowRunIsCurrent(run){
 return run?.snapshot.version.id===detail.current_version_id && workflowInputsAreCurrent(run);
}
function workflowOutputIsCurrent(run){
 return !!run?.output_version_id && run.output_version_id===detail.current_version_id &&
  !!reviewGeneratedVersion(run) && workflowInputsAreCurrent(run);
}
function workflowCanConfirmReview(run){
 return run.status==='completed'&&!run.dialogue_draft&&!run.dialogue_answer;
}
function isWritebackSource(source){
 return source?.kind==='feishu'&&(!!source.sheet_id||/\/(docx|wiki)\//.test(source.url||''));
}
function workflowCanAnnotate(run){
 if(run.status!=='completed'||run.snapshot.legacy_private_reply||
    detail.archived_at||detail.status==='approved'||!(workflowRunIsCurrent(run)||workflowOutputIsCurrent(run)||run.sheet_writeback_current===true))return false;
 const workflow=workflowData();
 const source=workflow.reads?.find(r=>r.id===workflow.context?.source_read_id)?.source||run.snapshot.version.package?.source||detail.versions?.find(v=>v.id===detail.current_version_id)?.package?.source;
 return isWritebackSource(source)&&(!source.sheet_id||run.sheet_writeback_current===true||run.dialogue_draft||workflowOutputIsCurrent(run));
}
function workflowWritebackLabel(run){
 const workflow=workflowData(),marks=workflow.annotation_counts?.[run?.id]||0;
 if(workflow.writeback_modes?.[run?.id]?.length)return '查看飞书写回记录';
 return marks?`查看飞书写回记录 · ${marks} 条标注`:'预览写回飞书';
}
function workflowAnnotationAction(run){
 if(!workflowCanAnnotate(run))return '';
 return button(workflowWritebackLabel(run),'annotation-open','ghost',`data-id="${esc(run.id)}" ${workflowData().queue?.code==='reviewing'?'disabled':''}`);
}
function workflowHasOpenComments(){
 const context=workflowData().context||{};
 return !!context.source_read_id&&!context.source_comments_warning&&
  !!context.source_comments?.some(comment=>!comment.resolved&&comment.readable!==false);
}
function workflowCommentStatus(){
 const workflow=workflowData(),context=workflow.context||{};
 const read=workflow.reads.find(item=>item.id===context.source_read_id);
 if(!read||read.source?.kind!=='feishu')return '';
 const count=read.comment_count??context.source_comments?.length??0;
 const stale=!!(context.source_comments_warning||read.comments_error);
 const label=stale?(count?`评论未更新 · 上次 ${count} 条`:'评论未读取'):count?`已带入 ${count} 条飞书评论`:'飞书暂无评论';
 const link=count||stale?button(label+' ›','flow-comments','ghost',`data-id="${esc(read.id)}" title="${stale?'查看评论读取情况':'查看对话参考的飞书评论'}"`):esc(label);
 return `<div class="review-comment-status">${link}</div>`;
}
function workflowFeishuActions(source,busy){
 if(source?.kind!=='feishu')return '';
 const read=button('从飞书更新','flow-refresh','studio-refresh-button',`title="一起更新稿件和评论" ${busy?'disabled':''}`);
 if(!isWritebackSource(source)||detail.archived_at||detail.status==='approved')return read;
 const run=detail.runs.find(r=>(!r.dialogue_answer||r.sheet_writeback_current===true)&&workflowCanAnnotate(r));
 if(!run)return read;
 const label=workflowWritebackLabel(run);
 return read+button(label,'annotation-open','studio-writeback-button',`data-id="${esc(run.id)}" ${busy?'disabled title="本轮回复完成后可预览"':''}`);
}
function workflowConfirmAction(run){
 if(!workflowCanConfirmReview(run))return '';
 if(run.snapshot.context_erased)return '<span class="field-help">历史审稿 · 原审稿依据已清理，请重新审阅后确认。</span>';
 if(!workflowRunIsCurrent(run))return '<span class="field-help">历史审稿 · 稿件或审稿依据已更新，请重新审阅后确认反馈。</span>';
 return button('确认反馈并留档','flow-confirm','ghost',`data-id="${run.id}"`);
}
reviewConversation=()=>{
 const html=WorkflowBase.reviewConversation();
 const byId=new Map(detail.runs.map(run=>[run.id,run]));
 const turns=html.replace(/(<section class="review-turn" data-run="([^"]+)">)([\s\S]*?)(?=<section class="review-turn"|$)/g,(_,start,id,body)=>{
  const run=byId.get(id);
  return start+body.replace(/<div class="review-answer-actions">([\s\S]*?)<\/div>/,(_,tools)=>
   '<div class="review-answer-actions">'+(typeof handoffReplyActions==='function'?handoffReplyActions(run,tools):workflowAnnotationAction(run)+workflowConfirmAction(run)+tools)+'</div>');
 });
 const last=detail.runs.find(run=>!run.older_messages);
 if(!last||last.snapshot.version.id===detail.current_version_id||workflowOutputIsCurrent(last))return turns;
 return turns+`<p class="review-version-change">稿件已更新至 V${esc(workflowVersion(detail.current_version_id))}，可以接着改。</p>`;
};
function workflowPanel(){
 const w=workflowData(),latest=w.opinions[0],read=w.reads[0],source=workflowSource(),active=detail.runs.some(r=>['queued','running'].includes(r.status));
 const answer=detail.runs.find(r=>workflowCanConfirmReview(r)&&workflowRunIsCurrent(r));
 let status='稿件已就位',action=button('开始审稿','review-start','primary',!ready()?'disabled':'');
 if(latest&&latest.version_id!==detail.current_version_id){status='新稿已接入 · 待复核';action=button('复核修改','flow-recheck','primary',!ready()?'disabled':'')}
 if(answer){status='审稿完成 · 待确认反馈';action=button('确认反馈','flow-confirm','primary',`data-id="${answer.id}"`)}
 if(latest&&latest.version_id===detail.current_version_id&&latest.run_id===answer?.id){status='反馈已留档 · 可手动提交飞书';action=button('复制 / 导出反馈','flow-opinion','primary',`data-id="${latest.id}"`)}
 if(active){status='正在审稿，结果会出现在下方';action=button('审稿中…','review-start','primary','disabled')}
return `<div class="workflow-panel"><div class="workflow-next"><span>${status}</span>${action}</div><div class="workflow-toolbar">${source?.kind==='feishu'?workflowFeishuActions(source,active):button('接入飞书','review-intake','ghost','data-value="feishu"')}${button('手动导入新版','review-intake','ghost','data-value="file" data-target="revision"')}${latest&&latest.version_id!==detail.current_version_id?button('上轮反馈','flow-opinion','ghost',`data-id="${latest.id}"`):''}</div>${read?.error||read?.comments_error?'<small class="workflow-read-warning">上次读取未完整成功，请在设置与记录中查看。</small>':''}</div>`;
}
function workflowSettings(){
 const read=workflowData().reads[0];
 return `<div class="workflow-toolbar">${button('查看修改记录','flow-history','ghost')}</div>${read?`<p class="field-help">最近读取 ${fmt(read.created_at)} · ${read.error?'读取失败':read.unchanged?'内容未变':read.version_id?'已接入':'快照待接入'}${read.comments_error?' · 评论未完整读到':''}</p>`:''}`;
}
reviewSource=source=>{
 source=workflowSource()||source;
 const base=WorkflowBase.reviewSource(source);
 if(!source?.file_id)return base;
 return base+`<div class="workflow-original"><a href="/api/review/file/${encodeURIComponent(source.file_id)}" download>下载留存原件</a></div>`;
};
reviewIntakeResult=(result,state)=>{
 WorkflowBase.reviewIntakeResult(result,state);
 if(reviewState.intake!==state||!$('#review-intake-preview'))return;
 // A read is evidence, not an editable draft. Edit after adoption to preserve the source snapshot.
 const text=$('#review-intake-text');if(text)text.readOnly=true;
 const preview=$('#review-intake-preview');if(preview)preview.insertAdjacentHTML('beforeend',`<p class="field-help">${result.comments_error?'评论未完整读到：'+esc(result.comments_error):'已读取 '+(result.comments?.length||0)+' 条来源评论 / 批注'}。预览保留 30 分钟。确认后保存原件和读取记录，关闭此窗口会放弃预览。</p>`);
};
editorBody=()=>ui.editorTab==='workflow'?workflowHistory():WorkflowBase.editorBody();
function workflowHistory(){
 const w=workflowData();
 return `<div class="workflow-history"><h3>已确认意见</h3><p class="field-help">确认的是反馈意见。正文修改与客户确认分别记录；修订意见会新增留档版本。</p>${w.opinions.map(o=>`<section class="workflow-history-card"><b>意见第 ${o.revision} 版 · 稿件 V${workflowVersion(o.version_id)}</b><small>${fmt(o.created_at)}</small><p>${esc(o.text.slice(0,220))}${o.text.length>220?'…':''}</p>${button('查看 / 复制','flow-opinion','ghost',`data-id="${o.id}"`)} <a href="/api/review/export?opinion=${o.id}" download>导出确认意见</a></section>`).join('')||'<p class="field-help">还没有确认意见。完成对话后，在回答下方点击“确认反馈并留档”。</p>'}
 <h3>读取记录</h3><p class="field-help">仅比较实际读取到的快照，不能还原两次读取之间的每次编辑。内容未变也保留读取时间。</p>${w.reads.map(r=>`<section class="workflow-history-card"><b>${esc(r.source.name||r.source.url||'稿件')} · ${r.error?'读取失败':r.unchanged?'内容未变':r.previous_snapshot_id?r.change_count+' 处正文 / 结构变化':'首次读取'}</b><small>${fmt(r.created_at)} · ${r.version_id?'接入稿件 V'+workflowVersion(r.version_id):'未接入当前稿件'}</small>${r.error?`<p>${esc(r.error)}</p>`:`<p>${r.comment_count} 条来源意见${r.comments_changed?' · 评论有变化':''}${r.comments_error?' · '+esc(r.comments_error):''}</p>${button('快照 / 改动 / 评论','flow-read','ghost',`data-id="${r.id}"`)}`}</section>`).join('')||'<p class="field-help">接入或重新读取一份稿件后，记录出现在这里。</p>'}</div>`;
}
function workflowDiff(changes){
 return changes.map(x=>`<div class="workflow-change"><b>${esc(x.location)}</b><div><del>${esc(typeof x.before==='string'?x.before:JSON.stringify(x.before))||'（空）'}</del><ins>${esc(typeof x.after==='string'?x.after:JSON.stringify(x.after))||'（空）'}</ins></div></div>`).join('')||'<p class="field-help">没有检测到正文或结构变化。</p>';
}
function workflowConfirm(id){
 requireSaved();const run=detail.runs.find(r=>r.id===id);
 if(!run||run.status!=='completed'||!workflowRunIsCurrent(run))throw new Error('请先按当前稿件和审稿依据完成审阅，再确认反馈。');
 const latest=workflowData().opinions[0];
 workflowDraft={script_id:detail.id,version_id:detail.current_version_id,run_id:id,supersedes:latest?.id||null};
 const text=latest?.run_id===id&&latest.version_id===detail.current_version_id?latest.text:run.steps.filter(s=>['审核对话','审核报告'].includes(s.stage)).map(s=>s.content).join('\n\n');
 showModal('整理并确认审稿意见',`<p class="field-help">对应稿件 V${run.snapshot.version.number}。确认的是审稿意见，不代表正文已修改或客户已批准。保留准备手动提交飞书的最终意见即可。</p>${latest?`<details><summary>上一份确认意见（第 ${latest.revision} 版）</summary><p class="pre-wrap">${esc(latest.text)}</p></details>`:''}<label for="workflow-opinion-text">最终反馈内容</label><textarea id="workflow-opinion-text" name="text" class="field large-text" maxlength="30000" required>${esc(text)}</textarea><p class="field-help">确认后存入本地档案，可复制或导出。之前的意见记录仍保留。</p>`,'确认并本地留档',true,'flow-confirm');
}
function workflowOpinion(id){
 const o=workflowData().opinions.find(o=>o.id===id);if(!o)throw new Error('意见记录不存在，请刷新。');
 showModal('已确认意见 · 第 '+o.revision+' 版',`<p class="field-help">稿件 V${workflowVersion(o.version_id)} · ${fmt(o.created_at)} · 本地留档</p><div class="review-markdown">${reviewRichText(o.text)}</div><div class="workflow-toolbar">${button('复制确认意见','flow-copy','primary',`data-id="${o.id}"`)}<a class="btn" href="/api/review/export?opinion=${o.id}" download>导出 Markdown</a>${o.version_id===detail.current_version_id?button('修订这份意见','flow-confirm','ghost',`data-id="${o.run_id}"`):''}</div><p class="field-help">复制后手动提交飞书。系统不会把导出或复制当作客户确认。</p>`,'',true);
}
async function workflowRead(id,localChanges=null,commentsOnly=false){
 const sid=detail.id,base=detail.current_version_id;
 const read=await api('/api/review/read?script='+sid+'&read='+id);
 if(detail?.id!==sid||route().page!=='script'||route().id!==sid)return;
 const comments=`${read.comments_error?`<p class="form-error">这次未能更新评论。${esc(read.comments_error)}${read.comments.length?' 下方保留上次读取的内容。':''}</p>`:''}${read.comments.map(c=>{
  const text=(c.text||'').replace(/^ou_[a-zA-Z0-9_-]+[：:]\s*/gm,'');
  return `<section class="workflow-history-card"><b>${esc(c.location||'飞书评论')}</b>${c.resolved?'<small>已解决</small>':''}${c.quote?`<blockquote>${esc(c.quote)}</blockquote>`:''}<p class="pre-wrap">${esc(text)}</p></section>`;
 }).join('')||(!read.comments_error?'<p class="field-help">这份飞书稿件暂无评论。</p>':'')}`;
 if(commentsOnly){
  showModal('飞书评论',`<p class="field-help">${esc(read.source.name||'飞书稿件')} · ${fmt(read.created_at)} 更新</p>${comments}`,'',true);
  return;
 }
 showModal('读取快照与变化',`<p>${esc(read.source.name||'稿件')} · ${fmt(read.created_at)}</p>${localChanges?`<h3>与当前本地稿件的差异</h3>${workflowDiff(localChanges)}`:''}<h3>与上次读取的差异</h3>${read.previous_snapshot_id?workflowDiff(read.changes):'<p class="field-help">首次读取，没有更早的来源快照可比较。</p>'}<h3>来源评论 / 批注</h3>${comments}<details><summary>查看本次正文快照</summary>${read.package.sheets?.length?read.package.sheets.map(s=>reviewTable(s)).join(''):`<p class="pre-wrap">${esc(read.package.body)}</p>`}</details>${!read.version_id&&read.base_version_id===base?`<p class="field-help">接入后保存为当前稿件；原有本地版本保留。</p>${button('将此快照接入当前稿件','flow-adopt','primary',`data-id="${read.id}" data-base="${base}" data-script="${sid}"`)}`:''}`,'',true);
}
async function workflowRefresh(forChat=false){
 requireSaved();const sid=detail.id,base=detail.current_version_id;
 const result=await lockEditor(async()=>{
  const update=$('[data-action="flow-refresh"]'),submit=$('#review-chat-form [type="submit"]');
  const label=update?.textContent,wasDisabled=update?.disabled,sendDisabled=submit?.disabled;
  if(update){update.textContent='正在读取…';update.disabled=true;update.setAttribute('aria-busy','true')}
  if(submit)submit.disabled=true;
  try{
   const updated=await api('/api/review/refresh',{script_id:sid,base_version_id:base});
   await refresh();await render();return updated;
  }finally{
   if(update?.isConnected){update.textContent=label;update.disabled=wasDisabled;update.removeAttribute('aria-busy')}
   if(submit?.isConnected)submit.disabled=sendDisabled;
  }
 });
 if(detail?.id!==sid||route().id!==sid)return;
 if(result.needs_adoption){await workflowRead(result.read.id,result.local_changes);toast('读取记录已保留。当前稿件有本地修改，请比较后决定是否接入。');return}
 if(detail.current_version_id!==result.version_id){
  toast(`稿件又有更新，当前对话使用 V${workflowVersion(detail.current_version_id)}。请核对后继续。`);
  return;
 }
 const commentsWarning=result.read.comments_error?'评论未能更新。':'';
 if(!forChat){
  const version='V'+workflowVersion(result.version_id);
  const summary=result.layout_only?`已更新飞书排版（${version}）。`:result.changed?`已更新到 ${version}。`:'飞书正文未变化。';
  const count=result.read.comment_count??result.read.comments?.length??0;
  toast(summary+(commentsWarning||(count?`已读取 ${count} 条飞书评论。`:'飞书暂无评论。')),!!commentsWarning);
 }else if(commentsWarning)toast(commentsWarning,true);
 return result.version_id;
}
function asksForLatestComments(message){
 return /(?:最新|刚加|新增)(?:的)?(?:飞书)?(?:评论|批注)|(?:更新|刷新|同步|重新读[取]?)(?:一下)?(?:飞书(?:里的?)?)?(?:评论|批注)/u.test(message);
}
function asksForLatestManuscript(message){
 return asksForLatestComments(message)||/(?:读|看|查|复核|检查|对照|核对)(?:一[下遍]|看)?(?:这份|这篇|下|一下)?(?:最新(?:的)?(?:飞书|稿|版本)|返稿)|(?:上次|上轮|之前|达人|返稿).{0,32}(?:改了[没吗么]|改好[了没吗]|改完[了没吗]|改到位|落实了[没吗]|有没有改|改了吗)|(?:刷新|重新读取)(?:一下)?(?:飞书|链接|稿件)/u.test(message);
}
async function workflowChatSend(message,forceRecheck=false){
 if(workflowSource()?.kind!=='feishu'||(!forceRecheck&&!asksForLatestManuscript(message)))return reviewSend(message);
 requireSaved();if(!ready())throw new Error('请先连接 AI 模型。');
 const id=detail.id,draft=$('#review-message')?.value||'';
 const imageKeys=()=>typeof reviewImagesFor==='function'?reviewImagesFor(id).map(image=>image.key).join(','):'';
 const originalImages=imageKeys();
 const status=$('#review-pending-receipt');if(status)status.textContent='正在读取飞书最新稿件…';
 try{
  const version=await workflowRefresh(true);
  if(!version||detail?.id!==id||route().id!==id)return;
  if(asksForLatestComments(message)&&workflowData().context?.source_comments_warning){
   toast('暂未读到最新飞书评论。请稍后更新，输入内容已保留。',true);return;
  }
  if(detail.current_version_id!==version)throw new Error('稿件刚刚更新，请核对当前版本后再发送。');
  if(($('#review-message')?.value||'')!==draft||imageKeys()!==originalImages){toast('已读取最新稿，输入内容有变动，请确认后发送。');return}
  return await reviewSend(message);
 }finally{if(status?.isConnected)status.innerHTML=reviewReceiptAction(id)}
}
async function workflowRecheck(){
 const draft=$('#review-message')?.value||'';
 return workflowChatSend(draft.trim()?draft:'请按本稿件最新已确认的审稿意见，结合实际版本差异逐项复核：已落实、部分落实、未落实、无法判断；引用当前原文或单元格。保留已确认的达人口吻，最后单列新增问题和需要人工确认的事项。',true);
}
document.addEventListener('submit',async e=>{
 if(e.target.dataset.kind!=='flow-confirm')return;
 e.preventDefault();e.stopImmediatePropagation();const submit=$('[type="submit"]',e.target);if(submit.disabled)return;submit.disabled=true;
 try{const saved=await api('/api/review/confirm',{...workflowDraft,text:$('#workflow-opinion-text').value});closeModal(true);await refresh();await render();workflowOpinion(saved.id);toast('确认意见已在本地留档。')}
 catch(error){$('#modal-error').innerHTML=`<div class="form-error">${esc(error.message)}</div>`}finally{if(submit.isConnected)submit.disabled=false}
},true);
document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-action]');if(!el||el.disabled||!el.dataset.action.startsWith('flow-'))return;
 const {action,id}=el.dataset;el.disabled=true;
 try{
  if(action==='flow-confirm')workflowConfirm(id);
  if(action==='flow-history'){requireSaved();ui.editorTab='workflow';await render()}
  if(action==='flow-opinion')workflowOpinion(id);
  if(action==='flow-copy'){const text=workflowData().opinions.find(o=>o.id===id).text;try{await navigator.clipboard.writeText(text);toast('已复制确认意见。')}catch{showModal('复制确认意见',`<textarea class="field large-text" readonly>${esc(text)}</textarea><p>请选择文字后复制。</p>`,'',true)}}
  if(action==='flow-read'||action==='flow-comments')await workflowRead(id,null,action==='flow-comments');
  if(action==='flow-refresh')await workflowRefresh();
  if(action==='flow-recheck')await workflowRecheck();
  if(action==='flow-adopt'){
   requireSaved();const sid=el.dataset.script;
   await lockEditor(async()=>{
    const saved=await api('/api/review/adopt',{script_id:sid,read_id:id,base_version_id:el.dataset.base});
    if(el.isConnected)closeModal(true);
    await refresh();await render();
    if(detail?.id===sid&&route().id===sid){
     const current=workflowVersion(detail.current_version_id);
     toast(detail.current_version_id===saved.version_id?`已接入 V${current}，接下来的对话会使用这版稿件。`:`稿件又有更新，当前对话使用 V${current}。`);
    }
   });
  }
 }catch(error){toast(error.message,true)}finally{if(el.isConnected)el.disabled=false}
});
help=()=>showModal('审稿工作台怎么用',`<div class="pre-wrap">打开稿件后，在对话里直接说想看什么，例如“帮我看看封面和开头”。每轮回答都能展开查看执行步骤。\n\n需要反馈时，说“整理成一段可以发给达人的话”。你可以接着让它改短、调整语气。点“复制反馈”会复制原话，并把这版反馈存到对应稿件。需要逐条整理时，在审稿回答下方打开“更多”。要写回飞书，在完整改稿下面点“预览写回飞书”。选“修订版”看具体改动，或选“完整建议版”看整份改稿。核对后确认写入。视频脚本的改动直接写回原工作表对应的单元格。\n\n收到返稿后，在同一稿件读取最新飞书文档或上传新版，继续问“上次那几处改了吗”。打开原稿旁的“修改记录”可以核对修改意见，查看已读评论及版本变化。\n\n图片是否进入本轮审核，可以在回答的“更多 → 本次依据”里核对。</div>`,'',true);
