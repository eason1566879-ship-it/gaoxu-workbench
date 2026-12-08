'use strict';
// Source reads, confirmed opinions and client approvals are deliberately separate records.
let workflowDraft=null;
const feishuCommentSelections=new Map();
const workflowPlainText=reviewRichText;
reviewRichText=(text,citationSlots)=>{
 if(citationSlots?.size)return workflowPlainText(text,citationSlots);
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
function workflowSelectedCommentWriteback(run,source){
 const snap=run.snapshot;
 if(!(snap.selected_feishu_comments||snap.review_workflow?.selected_feishu_comments)||source?.sheet_id)return false;
 const original=workflowData().reads?.find(read=>read.id===snap.review_workflow?.source_read_id)?.source;
 return original?.kind==='feishu'&&!original.sheet_id&&original.url===source?.url;
}
function workflowCanAnnotate(run){
 if(run.status!=='completed'||run.snapshot.legacy_private_reply||
    run.snapshot.context_erased||detail.archived_at||detail.status==='approved')return false;
 const workflow=workflowData();
 const source=workflow.reads?.find(r=>r.id===workflow.context?.source_read_id)?.source||run.snapshot.version.package?.source||detail.versions?.find(v=>v.id===detail.current_version_id)?.package?.source;
 if(isWritebackSource(source)&&workflowSelectedCommentWriteback(run,source))return true;
 if(!(workflowRunIsCurrent(run)||workflowOutputIsCurrent(run)||run.sheet_writeback_current===true))return false;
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
function workflowInlineRead(pkg=currentPackage()){
 const {reads,context}=workflowData();
 const read=reads.find(item=>item.id===context?.source_read_id);
 return read?.source?.kind==='feishu'&&!pkg.sheets?.length?read:null;
}
function workflowCommentStatus(){
 const workflow=workflowData(),context=workflow.context||{};
 const read=workflow.reads.find(item=>item.id===context.source_read_id);
 if(read&&workflowInlineRead()&&!reviewState.editing)return '<div class="review-comment-status"><span id="feishu-comment-scope" role="status">'+workflowCommentScope()+'</span></div>';
 if(!read||read.source?.kind!=='feishu')return feishuCommentSelections.has(detail.id)?
  `<div class="review-comment-status"><span id="feishu-comment-scope" role="status">${workflowCommentScope()}</span></div>`:'';
 return `<div class="review-comment-status">${button(workflowCommentLabel(read,context),'flow-comments','ghost',`data-id="${esc(read.id)}"`)}<span id="feishu-comment-scope" role="status">${workflowCommentScope()}</span></div>`;
}
function workflowCommentLabel(read,context){
 const count=read.comment_count??context.source_comments?.length??0;
 const stale=!!(context.source_comments_warning||read.comments_error);
 const chosen=feishuCommentSelections.get(detail.id)?.ids.size;
 const label=stale?(count?`评论未更新 · 上次 ${count} 条`:'评论未读取'):count?(chosen?`飞书评论 · ${count} 条`:`已带入 ${count} 条飞书评论`):'飞书暂无评论';
 return label+' ›';
}
function workflowCommentScope(){
 const selection=feishuCommentSelections.get(detail.id),context=workflowData().context;
 if(!selection?.ids.size)return '';
 const stale=selection.readId!==context?.source_read_id||context.source_comments_warning;
 return `<strong>${stale?'飞书评论已更新，请重新选择':`仅优化已选 ${selection.ids.size} 条评论`}</strong>${button('清除选择','flow-clear-comments','ghost')}${stale?'':workflowCommentRunButton(selection.readId)}`;
}
const workflowCommentLimit=30;
const workflowCanChooseComment=item=>!!item.external_id&&item.confirmed!==false&&item.readable!==false;
function workflowCommentBatchIds(readId){
 const context=workflowData().context;
 if(!readId||context?.source_read_id!==readId||context.source_comments_warning||detail.archived_at||detail.status==='approved')return [];
 return [...new Set((context.source_comments||[]).filter(item=>!item.resolved&&workflowCanChooseComment(item)).map(item=>item.external_id))];
}
function workflowCanRunSelectedComments(readId){
 const selection=feishuCommentSelections.get(detail.id),context=workflowData().context;
 return !!readId&&!!selection?.ids.size&&selection.readId===readId&&context?.source_read_id===readId&&!context.source_comments_warning&&
  !detail.archived_at&&detail.status!=='approved'&&!detail.runs.some(run=>['queued','running'].includes(run.status));
}
function workflowCommentRunButton(readId){
 return button('按已选评论改稿','flow-run-selected-comments','ghost workflow-comments-run',
  `data-id="${esc(readId)}" ${workflowCanRunSelectedComments(readId)?'':'disabled'}`);
}
function workflowCommentBatchToolbar(read,selectable){
 const count=selectable?workflowCommentBatchIds(read.id).length:0;
 if(!count)return '';
 const label=count>workflowCommentLimit?`选前 ${workflowCommentLimit} 条`:`全选 ${count} 条`;
 return `<div class="workflow-comment-batch">${button(label,'flow-select-all-comments','ghost',`data-id="${esc(read.id)}"`)}
  ${workflowCommentRunButton(read.id)}${count>workflowCommentLimit?`<small>每轮最多处理 ${workflowCommentLimit} 条，可分批勾选。</small>`:''}</div>`;
}
function workflowCommentOptions(){
 const selection=feishuCommentSelections.get(detail.id),context=workflowData().context;
 if(!selection?.ids.size)return {};
 if(selection.readId!==context?.source_read_id||context.source_comments_warning)throw new Error('请重新选择飞书评论，或清除选择后再发送。');
 return {feishu_comment_selection:{read_id:selection.readId,ids:[...selection.ids]}};
}
function workflowHasCommentSelection(){
 return !!feishuCommentSelections.get(detail.id)?.ids.size;
}
function syncFeishuCommentScope(){
 const scope=$('#feishu-comment-scope');if(scope)scope.innerHTML=workflowCommentScope();
 const opener=$('.review-comment-status [data-action="flow-comments"]');
 const read=workflowData().reads.find(item=>item.id===opener?.dataset.id);
 if(read)opener.textContent=workflowCommentLabel(read,workflowData().context);
 const selection=feishuCommentSelections.get(detail.id);
 for(const input of $$('input[data-feishu-comment]')){
  const readId=input.closest('[data-review-read]')?.dataset.reviewRead;
  input.checked=!!selection&&selection.readId===readId&&selection.ids.has(input.dataset.feishuComment);
 }
 for(const control of $$('[data-action="flow-run-selected-comments"]'))control.disabled=!workflowCanRunSelectedComments(control.dataset.id);
}
function restoreFeishuCommentSelection(snapshot){
 const workflow=snapshot.review_workflow;
 if(workflow?.selected_feishu_comments)feishuCommentSelections.set(detail.id,{readId:workflow.source_read_id,
  ids:new Set(workflow.source_comments.map(comment=>comment.external_id))});
 else feishuCommentSelections.delete(detail.id);
 syncFeishuCommentScope();
}
function restoreUnchangedFeishuSelection(previous){
 const context=workflowData().context;
 if(!context?.source_read_id||context.source_comments_warning)return;
 const fresh=new Map((context.source_comments||[]).map(item=>[item.external_id,item]));
 if(!previous.every(item=>{
  const current=fresh.get(item.external_id);
  return !!current&&workflowCanChooseComment(current)&&current.text===item.text&&current.resolved===item.resolved;
 }))return;
 feishuCommentSelections.set(detail.id,{readId:context.source_read_id,ids:new Set(previous.map(item=>item.external_id))});
 syncFeishuCommentScope();
}
function workflowCommentChoice(item,number,read,selectable){
 const selection=selectable&&feishuCommentSelections.get(detail.id);
 const checked=selection?.readId===read.id&&selection.ids.has(item.external_id);
 return selectable&&workflowCanChooseComment(item)?
  `<label class="check-line"><input type="checkbox" data-feishu-comment="${esc(item.external_id)}" aria-label="选入评论 ${number}" ${checked?'checked':''}>选入本轮</label>`:'';
}
function workflowInlineCommentButton(){
 const read=workflowInlineRead();
 if(!read)return '';
 const context=workflowData().context,count=context.source_comments?.length||0;
 return count?button(`飞书评论 · ${count} 条`,'inline-comment-toggle','ghost',`aria-controls="inline-feishu-index" aria-expanded="false"`):'';
}
function workflowInlineComments(pkg,body,revision=null){
 const read=workflowInlineRead(pkg);
 if(!read||(!revision&&reviewState.editing))return null;
 const context=workflowData().context,comments=context.source_comments||[];
 if(!comments.length&&!context.source_comments_warning&&!read.comments_error)return null;
 const stale=!!(context.source_comments_warning||read.comments_error);
 const selectable=!stale&&!detail.archived_at&&detail.status!=='approved';
 const raw=revision?body:String(pkg.body||'');
 const observed=read.version_id===detail.current_version_id?String(pkg.body||''):detail.versions.find(v=>v.id===read.version_id)?.package?.body;
 const offset=raw===body?0:noteDocumentMap(raw).bodySpan?.start;
 const codeUnits=[0];
 for(const char of raw)codeUnits.push(codeUnits.at(-1)+char.length);
 const uniqueIndex=(text,part)=>{
  const at=text?.indexOf(part)??-1;
  return at>=0&&at===text.lastIndexOf(part)?at:-1;
 };
 const lineAt=(text,at)=>text.slice(text.lastIndexOf('\n',at-1)+1,text.indexOf('\n',at)===-1?text.length:text.indexOf('\n',at));
 const entries=comments.map((item,index)=>{
  const id=index+1,whole=item.location==='全文评论';
  let ranges=[];
  if(!whole&&!stale&&Number.isInteger(offset)&&typeof observed==='string'){
   if(raw===observed){
    ranges=(Array.isArray(item.spans)?item.spans:[])
     .filter(span=>Array.isArray(span)&&span.length===2&&span.every(Number.isInteger)&&0<=span[0]&&span[0]<span[1]&&span[1]<codeUnits.length)
     .map(([start,end])=>[codeUnits[start],codeUnits[end]]);
   }
   if(!ranges.length&&item.quote?.trim()){
    const quote=revision?item.quote.trim():item.quote;
    const start=uniqueIndex(raw,quote),originalStart=uniqueIndex(observed,quote);
    const scopeMatches=revision&&(!revision.comment_scope||revision.comment_scope.includes(quote));
    if(start>=0&&originalStart>=0&&(scopeMatches||(!revision&&(raw===observed||lineAt(raw,start)===lineAt(observed,originalStart))))){
     ranges=[[start,start+quote.length]];
    }
   }
   ranges=ranges.filter(([start,end])=>offset<=start&&end<=offset+body.length)
    .map(([start,end])=>[start-offset,end-offset]).sort((a,b)=>a[0]-b[0]);
  }
  return {id,item,whole,ranges};
 });
 const placed=new Set();
 const commentText=item=>(item.text||'').replace(/^ou_[a-zA-Z0-9_-]+[：:]\s*/gm,'');
 function marker(id,text,numberOnly=false){
  const label=numberOnly?`查看原稿评论 ${id}`:`${text}，查看评论 ${id}`;
  return button(numberOnly?String(id):esc(text),'inline-comment-anchor',numberOnly?'inline-comment-marker':'inline-comment-mark',
   `data-id="${id}" aria-controls="inline-feishu-comment-${id}" aria-expanded="false" aria-label="${esc(label)}" title="展开对应的飞书评论"`);
 }
 function card({id,item,whole},located){
  const text=commentText(item);
  return `<article id="inline-feishu-comment-${id}" data-inline-comment="${id}" class="inline-feishu-comment" tabindex="-1" hidden>
  <header><strong>${id} · ${whole?'全文评论':located?'飞书评论':'位置待核对'}</strong>${item.resolved?'<small>已解决</small>':''}
  ${entries.length>1?`<div class="inline-comment-navigation">${button('上一处','inline-comment-locate','ghost',`data-id="${id-1||entries.length}" aria-label="上一条评论"`)}<small>${id} / ${entries.length}</small>${button('下一处','inline-comment-locate','ghost',`data-id="${id%entries.length+1}" aria-label="下一条评论"`)}</div>`:''}</header>
  ${!located&&item.quote?`<blockquote>${esc(item.quote)}</blockquote>`:''}
  <p>${esc(text||'暂无可显示的评论文字。')}</p>${workflowCommentChoice(item,id,read,selectable)}
  ${revision&&!located&&!whole?button('在原稿定位','inline-comment-source','ghost',`data-id="${id}"`):''}</article>`;
 }
 function renderLine(line,start,parts=[{kind:'equal',text:line}]){
  const end=start+line.length;
  const segments=entries.flatMap(entry=>entry.ranges.filter(([a,b])=>a<end&&start<b)
   .map(([a,b])=>({id:entry.id,start:Math.max(a,start)-start,end:Math.min(b,end)-start})));
  const covered=new Set(),visible=new Set();
  let cursor=0;
  let html=parts.map(part=>{
   if(part.kind==='delete')return `<del>${esc(part.text)}</del>`;
   const last=cursor+part.text.length;
   const boundaries=[...new Set([cursor,last,...segments.flatMap(range=>[range.start,range.end])
    .filter(point=>cursor<point&&point<last)])].sort((a,b)=>a-b);
   let value='';
   for(let i=1;i<boundaries.length;i++){
    const left=boundaries[i-1],right=boundaries[i],text=line.slice(left,right);
    const ids=segments.filter(segment=>segment.start<=left&&right<=segment.end).map(segment=>segment.id);
    ids.forEach(id=>covered.add(id));
    if(ids.length){visible.add(ids[0]);value+=marker(ids[0],text);}
    else value+=esc(text);
   }
   cursor=last;
   return part.kind==='insert'?`<ins>${value}</ins>`:value;
  }).join('');
  for(const id of covered)if(!visible.has(id))html+=marker(id,'',true);
  for(const entry of entries){
   if(!covered.has(entry.id)||placed.has(entry.id))continue;
   placed.add(entry.id);html+=card(entry,true);
  }
  return html;
 }
 function remaining(){
  const unplaced=entries.filter(entry=>!placed.has(entry.id));
  return `${stale?`<p class="field-help" role="status">${esc(context.source_comments_warning||read.comments_error)}</p>`:''}
  ${unplaced.length?`<section class="inline-feishu-unlocated" aria-label="全文与未定位评论"><span>全文与未定位评论</span>
  ${unplaced.map(entry=>marker(entry.id,'',true)+card(entry,false)).join('')}</section>`:''}`;
 }
 function index(){
  if(!entries.length)return '';
  return `<nav id="inline-feishu-index" aria-label="飞书评论列表" hidden>${workflowCommentBatchToolbar(read,selectable)}<ul>${entries.map(({id,item,whole})=>{
   const location=whole?'全文评论':placed.has(id)?'定位原句':revision?'查看原评论':'位置待核对';
   const title=commentText(item).trim()||item.quote||'暂无可显示的评论文字';
   return `<li>${button(`<span>${id} · ${esc(title)}</span><small>${location}</small>`,'inline-comment-locate','ghost',
    `data-id="${id}" aria-controls="inline-feishu-comment-${id}"`)}</li>`;
  }).join('')}</ul></nav>`;
 }
 return {read,renderLine,remaining,index};
}
function workflowCommentDocument(read,selectable){
 const body=read.package.body,characters=Array.from(body),sheet=read.package.sheets?.length;
 const events=new Map();
 function addEvent(at,edge,number){
  if(!events.has(at))events.set(at,{start:[],end:[]});
  events.get(at)[edge].push(number);
 }
 const entries=read.comments.map((item,index)=>{
  const number=index+1,whole=item.location==='全文评论';
  let spans=!sheet&&!whole&&!read.comments_error?item.spans:[];
  if(!spans&&item.quote?.trim()){
   const first=body.indexOf(item.quote);
   if(first>=0&&first===body.lastIndexOf(item.quote)){
    const start=Array.from(body.slice(0,first)).length;
    spans=[[start,start+Array.from(item.quote).length]];
   }
  }
  spans=(Array.isArray(spans)?spans:[]).filter(span=>Array.isArray(span)&&span.length===2&&span.every(Number.isInteger)&&0<=span[0]&&span[0]<span[1]&&span[1]<=characters.length);
  for(const [start,end] of spans){addEvent(start,'start',number);addEvent(end,'end',number)}
  const location=whole?'全文评论':spans.length?'局部评论':'待核对位置';
  const text=(item.text||'').replace(/^ou_[a-zA-Z0-9_-]+[：:]\s*/gm,'');
  const check=workflowCommentChoice(item,number,read,selectable);
  return {position:spans[0]?.[0]??Infinity,html:`<article id="feishu-comment-${number}" class="feishu-comment-card" data-comment-card="${number}" tabindex="-1"><header><strong>${number} · ${location}</strong>${item.resolved?'<small>已解决</small>':''}</header>${item.quote?`<blockquote>${esc(item.quote)}</blockquote>`:''}<p>${esc(text)}</p><footer>${check}${spans.length?button('定位正文','flow-comment-focus','ghost',`data-id="${number}" data-target="text"`):''}</footer></article>`};
 });
 let text='',cursor=0;const active=new Set();
 for(const [at,event] of [...events].sort(([a],[b])=>a-b)){
  const chunk=esc(characters.slice(cursor,at).join(''));
  text+=active.size?`<mark data-comment-ranges="${[...active].join(' ')}">${chunk}</mark>`:chunk;
  for(const number of event.end){
   active.delete(number);
   text+=`<button type="button" class="feishu-comment-pin" data-action="flow-comment-focus" data-id="${number}" data-target="card" aria-label="查看评论 ${number}">${number}</button>`;
  }
  for(const number of event.start)active.add(number);
  cursor=at;
 }
 text+=esc(characters.slice(cursor).join(''));
 const url=reviewOriginalUrl(read.source);
 return `<div class="feishu-review-bar"><div><strong>${esc(read.source.name||'飞书稿件')}</strong>${read.created_at?`<small>${fmt(read.created_at)} 读取</small>`:''}</div>${/^https:\/\//.test(url||'')?`<a class="btn" href="${esc(url)}" target="_blank" rel="noopener noreferrer">打开飞书原文 ↗</a>`:''}</div>
 ${!sheet?'<p class="field-help feishu-review-note">完整排版和原生修订建议可在飞书原文查看。</p>':''}
 ${read.comments_error?`<p class="form-error">${esc(read.comments_error)}${entries.length?' 下方显示上次读到的评论。':''}</p>`:''}
 <div class="feishu-review-grid" data-review-read="${esc(read.id)}"><section aria-label="飞书正文" class="feishu-review-pane"><h3>正文快照</h3><div class="feishu-review-scroll" tabindex="0">${sheet?read.package.sheets.map(s=>reviewTable(s)).join(''):`<div class="feishu-comment-body">${text}</div>`}</div></section>
 <section aria-label="评论侧栏" class="feishu-review-pane"><h3>评论 <small>${entries.length} 条</small></h3>${selectable&&entries.length?'<p class="field-help feishu-review-note">AI 只优化选中的评论及其对应位置。</p>':''}${workflowCommentBatchToolbar(read,selectable)}<div class="feishu-review-scroll feishu-comment-rail" tabindex="0">${entries.sort((a,b)=>a.position-b.position).map(entry=>entry.html).join('')||'<p class="field-help">暂无可显示的评论。</p>'}</div></section></div>`;
}
function workflowFeishuActions(source,busy){
 if(source?.kind!=='feishu')return '';
 const read=button('从飞书更新','flow-refresh','studio-refresh-button',`title="一起更新稿件和评论" ${busy?'disabled':''}`);
 const recorded=!source.sheet_id&&workflowData().writebacks?.length;
 const history=recorded?button('查看飞书写回记录','flow-history','studio-writeback-button'):'';
 if(!isWritebackSource(source)||detail.archived_at||detail.status==='approved')return read+history;
 const run=detail.runs.find(r=>(!r.dialogue_answer||r.sheet_writeback_current===true||workflowSelectedCommentWriteback(r,source))&&workflowCanAnnotate(r));
 if(!run)return read+history;
 const label=workflowWritebackLabel(run);
 if(recorded&&label==='查看飞书写回记录')return read+history;
 return read+button(label,'annotation-open','studio-writeback-button',`data-id="${esc(run.id)}" ${busy?'disabled title="本轮回复完成后可预览"':''}`)+history;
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
  if(run.snapshot.selected_feishu_comments||run.snapshot.review_workflow?.selected_feishu_comments){
   const count=run.snapshot.review_workflow?.source_comments?.length||run.snapshot.selected_feishu_comment_count;
   body=body.replace('<div class="review-user-message">',`<div class="review-user-message"><small class="feishu-turn-scope">仅优化${count?'已选 '+count+' 条':'选中的'}飞书评论</small>`);
  }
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
 const preview=$('#review-intake-preview');
 if(result.source.kind==='feishu')preview.innerHTML=reviewReadCoverage(result)+workflowCommentDocument({id:'preview',source:result.source,
  package:{body:result.content,sheets:result.sheets},comments:result.comments||[],comments_error:result.comments_error},false);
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
  const selectable=id===workflowData().context?.source_read_id&&!read.comments_error&&!detail.archived_at&&detail.status!=='approved';
  showModal('飞书评论',read.package?workflowCommentDocument(read,selectable):comments,'',true,'feishu-comment-review');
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
 if(!message.trim()&&!forceRecheck&&workflowHasCommentSelection())message='按选中的飞书评论优化对应文案。';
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
document.addEventListener('change',e=>{
 const input=e.target,key=input.dataset?.feishuComment;if(!key)return;
 const container=input.closest('[data-review-read]');if(!container)return;
 if(container.closest('#modal-root'))modalDirty=false;
 const readId=container.dataset.reviewRead;
 const context=workflowData().context;
 if(readId!==context?.source_read_id||context.source_comments_warning){input.checked=false;toast('飞书评论已更新，请核对原稿后重新选择。',true);return}
 const previous=feishuCommentSelections.get(detail.id);
 const ids=previous?.readId===readId?previous.ids:new Set();
 if(input.checked&&!ids.has(key)&&ids.size>=workflowCommentLimit){input.checked=false;toast(`每轮最多选择 ${workflowCommentLimit} 条飞书评论。`,true);return}
 if(input.checked)ids.add(key);else ids.delete(key);
 if(ids.size)feishuCommentSelections.set(detail.id,{readId,ids});else feishuCommentSelections.delete(detail.id);
 syncFeishuCommentScope();
});
document.addEventListener('click',async e=>{
 const trigger=e.target.closest('[data-action="inline-comment-anchor"],[data-action="inline-comment-toggle"],[data-action="inline-comment-locate"],[data-action="inline-comment-source"]');
 if(!trigger)return;
 if(trigger.dataset.action==='inline-comment-source'){
  try{
   requireSaved();
   const scriptId=detail.id,id=trigger.dataset.id;
   ui.editorTab='edit';
   await render();
   if(detail?.id===scriptId&&ui.editorTab==='edit')$(`#inline-feishu-index [data-action="inline-comment-locate"][data-id="${id}"]`)?.click();
  }catch(error){toast(error.message,true)}
  return;
 }
 const container=$('#inline-feishu-comments');
 if(!container)return;
 const pane=container.closest('#studio-manuscript'),top=$('.studio-manuscript-top',pane||container);
 const index=$('#inline-feishu-index',pane||container),header=$('[data-action="inline-comment-toggle"]');
 const {action,id}=trigger.dataset;
 if(action==='inline-comment-toggle'){
  if(!index)return;
  if(top&&index.parentElement!==top)top.append(index);
  index.hidden=!index.hidden;
  header?.setAttribute('aria-expanded',String(!index.hidden));
  if(!index.hidden)$('button',index)?.focus({preventScroll:true});
  return;
 }
 const open=$('[data-inline-comment]:not([hidden])',container),card=$(`[data-inline-comment="${id}"]`,container);
 const next=action==='inline-comment-anchor'&&card===open?null:card;
 if(index)index.hidden=true;
 header?.setAttribute('aria-expanded','false');
 if(open)open.hidden=true;
 if(next)next.hidden=false;
 const marks=container.querySelectorAll('[data-action="inline-comment-anchor"]');
 for(const mark of marks){
  mark.setAttribute('aria-expanded',String(!!next&&mark.dataset.id===id));
 }
 if(!next)return;
 next.focus({preventScroll:true});
 if(action==='inline-comment-locate'&&pane){
  const anchor=[...marks].find(mark=>mark.dataset.id===id);
  const bounds=pane.getBoundingClientRect();
  const target=(anchor||next).getBoundingClientRect();
  const visibleTop=top?.getBoundingClientRect().bottom||bounds.top;
  if(target.top<visibleTop||next.getBoundingClientRect().bottom>bounds.bottom){
   pane.scrollTop+=target.top-visibleTop-12;
  }
 }
});
document.addEventListener('keydown',e=>{
 if(e.key!=='Escape'||!e.target.closest?.('#inline-feishu-index'))return;
 const index=$('#inline-feishu-index'),header=$('[data-action="inline-comment-toggle"]');
 index.hidden=true;
 header?.setAttribute('aria-expanded','false');
 header?.focus({preventScroll:true});
});
document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-action]');if(!el||el.disabled||!el.dataset.action.startsWith('flow-'))return;
 const {action,id}=el.dataset;el.disabled=true;
 try{
  if(action==='flow-select-all-comments'){
   const ids=workflowCommentBatchIds(id).slice(0,workflowCommentLimit);
   if(!ids.length)throw new Error('当前没有可以批量选择的飞书评论。');
   feishuCommentSelections.set(detail.id,{readId:id,ids:new Set(ids)});
   syncFeishuCommentScope();
   toast(`已选 ${ids.length} 条飞书评论。`);
  }
  if(action==='flow-run-selected-comments'){
   if(!workflowCanRunSelectedComments(id))throw new Error('请确认评论仍有效，且本稿没有正在运行的审稿。');
   requireSaved();
   if(!ready())throw new Error('请先连接 AI 模型。');
   if(el.closest('[data-kind="feishu-comment-review"]'))closeModal(true);
   if(typeof setReviewLayout==='function'&&$('.studio-chat')?.clientWidth<=760)setReviewLayout('chat');
   const input=$('#review-message');
   await reviewSend(input?.value.trim()||'按选中的飞书评论优化对应文案。');
  }
  if(action==='flow-clear-comments'){
   feishuCommentSelections.delete(detail.id);syncFeishuCommentScope();($('#review-message')||$('[data-action="flow-comments"]'))?.focus();
  }
  if(action==='flow-comment-focus'){
   const grid=el.closest('[data-review-read]');
   const card=$(`[data-comment-card="${id}"]`,grid),pin=$(`[data-action="flow-comment-focus"][data-target="card"][data-id="${id}"]`,grid);
   grid.querySelectorAll('.is-current').forEach(item=>item.classList.remove('is-current'));
   card?.classList.add('is-current');grid.querySelectorAll(`[data-comment-ranges~="${id}"]`).forEach(item=>item.classList.add('is-current'));
   const target=el.dataset.target==='card'?card:pin;
   target?.focus({preventScroll:true});target?.scrollIntoView({block:'nearest',inline:'nearest'});
   if(matchMedia('(min-width: 701px)').matches)(el.dataset.target==='card'?pin:card)?.scrollIntoView({block:'nearest',inline:'nearest'});
  }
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
 }catch(error){toast(error.message,true)}finally{
  if(el.isConnected)el.disabled=action==='flow-run-selected-comments'&&!workflowCanRunSelectedComments(id);
 }
});
help=()=>showModal('审稿工作台怎么用',`<div class="pre-wrap">打开稿件后，在对话里直接说想看什么，例如“帮我看看封面和开头”。每轮回答都能展开查看执行步骤。\n\n需要反馈时，说“整理成一段可以发给达人的话”。你可以接着让它改短、调整语气。点“复制反馈”会复制原话，并把这版反馈存到对应稿件。需要逐条整理时，在审稿回答下方打开“更多”。要写回飞书，在完整改稿下面点“预览写回飞书”。文档会写入净稿，确认前在工作台对照增删，确认后可在飞书的“历史记录”核对改动。视频脚本的改动直接写回原工作表对应的单元格。\n\n收到返稿后，在同一稿件读取最新飞书文档或上传新版，继续问“上次那几处改了吗”。打开原稿旁的“修改记录”可以核对修改意见，查看已读评论及版本变化。\n\n图片是否进入本轮审核，可以在回答的“更多 → 本次依据”里核对。</div>`,'',true);
