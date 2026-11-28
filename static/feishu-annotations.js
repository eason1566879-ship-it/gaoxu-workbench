'use strict';

function annotationOccurrences(paragraphs,quote){
 if(!quote.trim())return [];
 const matches=[];
 paragraphs.forEach((p,index)=>{
   let offset=p.quote.indexOf(quote),previousOffset=0,start=0;
   while(offset!==-1){
     // Feishu offsets in the preview are Python code points; an emoji can occupy two JS code units.
     start+=Array.from(p.quote.slice(previousOffset,offset)).length;
     const context=p.quote.slice(Math.max(0,offset-18),offset)+'【'+quote+'】'+p.quote.slice(offset+quote.length,offset+quote.length+18);
     matches.push({anchor:p.anchor,start,quote,context:`第 ${index+1} 段 · ${context}`});
     previousOffset=offset;
     offset=p.quote.indexOf(quote,offset+1);
   }
 });
 return matches;
}

function annotationCard(row,index,hasParagraphs,{adding=false,preselectVerified=true}={}){
 const locations=row.locations||[];
 const receipt=row.written||row.uncertain;
 const manual=!receipt&&!row.draft_candidate&&!locations.length&&hasParagraphs;
 const unique=locations.length===1?locations[0]:null;
 const available=!receipt&&(row.draft_candidate?unique&&row.match_kind==='verified':locations.length>0||manual);
 const automatic=preselectVerified&&available&&unique&&row.match_kind==='verified';
 const title=row.observation||'原文标注';
 const header=available?`<label class="annotation-select"><input type="checkbox" data-include ${unique?'':'disabled'} ${automatic?'checked':''}><span>${esc(title)}</span></label>`:`<strong>${esc(title)}</strong>`;
 const quote=unique?.quote||row.quote||'';
 const preview=(text,note)=>`<div class="annotation-comparison" data-annotation-preview ${text&&note?'':'hidden'}>
   <dl><dt>原文</dt><dd data-original>${esc(text||'')}</dd><dt>括号改文</dt><dd data-replacement>${esc(note||'')}</dd></dl>
   <details class="annotation-preview"><summary>查看标红效果</summary><p><mark>${text&&note?esc(text)+'（'+esc(note)+'）':''}</mark></p></details>
 </div>`;
 if(!available){
   const status=row.written?'已写回飞书':row.uncertain?'上次写回结果待核对，请查看飞书原文。':'未能在飞书原文中定位这条修改。';
   const unmatched=`<div class="annotation-comparison"><dl>${row.quote?`<dt>回复引用的原文</dt><dd data-original>${esc(row.quote)}</dd>`:''}<dt>建议改为</dt><dd>${esc(row.note||'')}</dd></dl></div>`;
   return `<section class="handoff-card annotation-card" data-annotation="${index}">${header}<p class="field-help">${status}</p>${receipt?preview(row.quote,row.note):unmatched}</section>`;
 }
 const options=locations.map((l,i)=>`<option value="${esc(l.anchor)}">${i+1}. ${esc(l.context)}</option>`).join('');
 const retarget=hasParagraphs&&!row.draft_candidate;
 const compare=locations.length>1?'请选定要标红的原文位置。':unique&&row.match_kind==='suggested'?'请核对原句后勾选。':manual&&!adding?'尚未定位原句，需手动核对。':'';
 return `<section class="handoff-card annotation-card" data-annotation="${index}" data-manual="${manual}">
   <div class="annotation-card-head">${header}${compare?`<small data-location-hint>${compare}</small>`:''}</div>
   ${row.location&&row.location!==title?`<small class="field-help">${esc(row.location)}</small>`:''}
   <div data-matches ${manual?'hidden':''}>
     ${locations.length>1?`<label>原文位置<select class="field" data-anchor><option value="">选择原文位置</option>${options}</select></label>`:''}
   </div>
   <p class="annotation-proposal" data-proposal ${unique||!row.note?'hidden':''}><span>建议改为</span> <span data-proposal-note>${esc(row.note||'')}</span></p>
   ${preview(unique&&quote,row.note)}
   <details class="annotation-editor" ${adding?'open':''}><summary>${manual?'手动定位原句':'调整标注'}</summary>
     ${retarget&&locations.length?'<button type="button" class="btn ghost" data-toggle-location>调整标红范围</button>':''}
     ${retarget?`<div data-manual-fields ${manual?'':'hidden'}>
       <label>要标红的原文<input type="text" class="field" data-filter placeholder="粘贴原稿中的词或句子"></label>
       <label data-occurrences hidden>选择出现位置<select class="field" data-paragraph></select></label>
       <small role="status" data-match-status></small>
     </div>`:''}
     <label>括号内的修改内容<textarea class="field" data-note maxlength="4000" rows="2" placeholder="替换文字或修改意见">${esc(row.note||'')}</textarea></label>
   </details>
 </section>`;
}

function annotationInsertions(insertions,paragraphs){
 if(!insertions.length)return '';
 const byAnchor=new Map(paragraphs.map(paragraph=>[paragraph.anchor,paragraph]));
 const cards=insertions.map((item,index)=>{
   const receipt=item.written||item.uncertain;
   const targets=(item.anchors||[]).map(anchor=>byAnchor.get(anchor)).filter(Boolean);
   const options=targets.map((p,i)=>{
     const snippet=Array.from(p.quote.replace(/\s+/g,' ').trim());
     const label=snippet.slice(0,64).join('')+(snippet.length>64?'…':'');
     return `<option value="${esc(p.anchor)}">${i+1}. ${esc(label)}</option>`;
   }).join('');
   const canPlace=!receipt&&targets.length>0;
   const picker=canPlace?`<label class="annotation-target">加在哪段原文之后<select class="field" data-insert-anchor><option value="">选择原文段落</option>${options}</select></label>`:'';
   const state=item.written?'已写回飞书':item.uncertain?'上次写回结果待核对，请查看飞书原文。':!targets.length?'当前飞书稿中没有可确认的插入位置。':'';
   return `<section class="handoff-card annotation-card annotation-insertion" data-insertion="${index}">
     <div class="annotation-card-head">${canPlace?`<label class="annotation-select"><input type="checkbox" data-insert-include disabled><span>新增段落 ${index+1}</span></label>`:`<strong>新增段落 ${index+1}</strong>`}${state?`<small>${state}</small>`:''}</div>
     ${picker}
     <div class="annotation-comparison"><dl>
       <dt data-insert-original-label ${receipt&&item.quote?'':'hidden'}>前一段原文</dt><dd data-insert-original ${receipt&&item.quote?'':'hidden'}>${receipt?esc(item.quote||''):''}</dd>
       <dt>新增文字</dt><dd class="annotation-insert-text">${esc(item.note)}</dd>
     </dl></div>
   </section>`;
 }).join('');
 const help=insertions.some(item=>!item.written&&!item.uncertain&&item.anchors?.length)?
   `<p class="field-help">选择位置后，新增文字将另起一段并标红。${insertions.length>1?'多段放在同一处时，按回复中的顺序写入。':''}</p>`:'';
 return `<details class="annotation-insertions" open><summary>段后新增（${insertions.length} 段）</summary>${help}${cards}</details>`;
}

function annotationSummary(rows,paragraphs,coverage){
 const hasPending=rows.some(row=>!row.written&&!row.uncertain);
 const note=coverage?.complete&&!rows.length?'未发现需要标红的原句改动。':coverage?.reason||(!paragraphs.length?'飞书原稿中没有可标注的文字段落。':
   !rows.length?'这条回复里暂时没有找到可标红的修改。':
   !hasPending?'此回复的标注记录如下。':'');
 // Legacy previews only contain unmatched_notes. Count repeated paragraphs individually.
 const represented=new Map();
 for(const item of coverage?.insertions||[])represented.set(item.note,(represented.get(item.note)||0)+1);
 const unmatched=(coverage?.unmatched_notes||[]).filter(note=>{
   const count=represented.get(note)||0;
   if(!count)return true;
   represented.set(note,count-1);
   return false;
 });
 const omissions=unmatched.length?`<details class="annotation-omissions"><summary>查看未纳入的改稿文字（${unmatched.length}）</summary><ul>${unmatched.map(text=>`<li>${esc(text)}</li>`).join('')}</ul></details>`:'';
 return `${note?`<p class="annotation-summary" role="status">${esc(note)}</p>`:''}${omissions}`;
}

function syncAnnotationBulk(toolbar,inputs){
 const selected=inputs.filter(input=>input.checked).length;
 toolbar.hidden=inputs.length<2;
 const toggle=toolbar.querySelector('[data-select-all]');
 toggle.checked=inputs.length>0&&selected===inputs.length;
 toggle.indeterminate=selected>0&&selected<inputs.length;
 toolbar.querySelector('[data-selection-count]').textContent=`已选 ${selected} / 可选 ${inputs.length}`;
}

function annotationSuggestion(suggestion){
 const messages={
   create:'确认后将在这篇稿件末尾新增建议稿。',
   update:'确认后将更新飞书中已有的这份建议稿。',
   unchanged:'这份建议稿已写回飞书，内容相同。',
   blocked:suggestion.reason||'当前无法确定写入位置，请核对飞书文档。'
 };
 const table=suggestion.table;
 const manuscript=table?`<dl class="sheet-draft-fields">${(table.fields||[]).map(([label,value])=>`<dt>${esc(label)}</dt><dd>${esc(value)}</dd>`).join('')}</dl>
   <div class="sheet-draft-scroll" tabindex="0" role="region" aria-label="完整分镜表"><table class="sheet-draft"><thead><tr>${table.headers.map(name=>`<th scope="col">${esc(name)}</th>`).join('')}</tr></thead>
   <tbody>${table.rows.map(row=>`<tr>${row.map(value=>`<td>${esc(value)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`:`<div class="suggestion-text">${esc(suggestion.text)}</div>`;
 return `<section data-suggestion-view>
   <p class="suggestion-status" role="status">${esc(suggestion.mode==='blocked'?messages.blocked:suggestion.notice||messages[suggestion.mode]||messages.blocked)}</p>
   <article class="suggestion-manuscript${table?' sheet-manuscript':''}"><h3>${esc(suggestion.heading)}</h3>${manuscript}</article>
 </section>`;
}

function revisionManuscript(revision,sheet=false){
 const paragraphs=(revision.paragraphs||[]).map(paragraph=>{
   const parts=paragraph.parts.map(({kind,text})=>{
     if(kind==='delete')return `<del>${esc(text)}</del>`;
     if(kind==='insert')return `<ins>（${esc(text)}）</ins>`;
     return esc(text);
   }).join('');
   const label=paragraph.label?`<small class="revision-paragraph-label">${esc(paragraph.label)}</small>`:'';
   return `<p>${label}${parts}</p>`;
 }).join('');
 return `<div class="revision-status"><strong>${revision.mode==='unchanged'?(sheet?'已写入这份修订版':'原文已是这份最终稿'):`有 ${Number(revision.count)} ${sheet?'处':'段'}修订`}</strong>
   ${revision.mode==='ready'&&!sheet?'<span>新增用红字括起，删去的文字加删除线。</span>':''}</div>
   ${revision.notice?`<p class="revision-notice">${esc(revision.notice)}</p>`:''}
   <article class="revision-manuscript" aria-label="飞书修订效果">${paragraphs}</article>`;
}

function sourceArticle(run){
 const previous=run?.snapshot?.suggestion_followup?.article;
 const instruction=run?.snapshot?.instruction||'';
 const targets=instruction.match(/第\s*[0-9一二三四五六七八九十两]+\s*篇/g)||[];
 if(targets.length===1&&!/[一二三四五六七八九十两\d](?:篇)?[和、至到~～-](?:第)?[一二三四五六七八九十两\d]/.test(instruction))return targets[0];
 return !targets.length&&Number.isInteger(previous)?`第${previous}篇`:'';
}

function showRevisionPreview(data,scriptId,runId,source,showSuggestion=false){
 const {revision,suggestion}=data;
 const sheet=data.source_type==='sheet';
 const marked=revision&&['ready','unchanged'].includes(revision.mode)&&!showSuggestion;
 const clean=showSuggestion&&!!suggestion;
 const run=detail.runs.find(r=>r.id===runId);
 const blocked=revision?.mode==='blocked'?revision.reason:'';
 const reason=blocked?`<p class="revision-notice" role="status">${esc(blocked)}</p>`:'';
 const article=sourceArticle(run);
 const finalize=`<button type="button" class="btn primary" data-action="review-finalize" data-id="${esc(runId)}" data-article="${esc(article)}">整理最终稿</button>`;
 let content='',action='',payload=null;
 if(marked){
   content=revisionManuscript(revision,sheet);
   if(revision.mode==='ready'&&revision.plan_id){
     action=sheet?'在原表标出修订':'确认修订飞书原文';
     payload={write_mode:'revision',plan_id:revision.plan_id};
   }
 }else if(clean){
   content=annotationSuggestion(suggestion);
   if(['create','update'].includes(suggestion.mode)){
     action=sheet?'将完整建议版写入原表':suggestion.mode==='create'?'确认添加建议稿':'确认更新建议稿';
     payload=suggestion.plan_id?{write_mode:'suggestion',plan_id:suggestion.plan_id}:{write_mode:'suggestion'};
   }
 }else if(blocked||suggestion){
   content=`<section class="revision-next"><strong>暂时无法在原文中标出改动</strong>
     ${reason||'<p>这份改稿尚未能与飞书原文逐段对应。</p>'}</section>`;
 }else{
   content=reason+`<section class="revision-next"><p>${esc(data.reason||'先把对话里的修改整理成最终稿，再预览飞书原文的修订。')}</p>${finalize}</section>`;
 }
 const selected=clean?suggestion:revision;
 if(sheet&&selected?.mode==='unchanged'&&selected.url)content=`<p><a href="${esc(selected.url)}" target="_blank" rel="noreferrer">打开原工作表 ↗</a></p>`+content;
 const more=[];
 const picker=suggestion?`<div class="writeback-picker" role="group" aria-label="写回方式">
   <button type="button" data-revision-preview aria-pressed="${!clean}">修订版</button>
   <button type="button" data-clean-preview aria-pressed="${clean}">完整建议版</button>
 </div>`:'';
 if(!sheet&&(data.rows?.length||data.paragraphs?.length))more.push(`<button type="button" class="btn ghost" data-action="annotation-manual" data-id="${esc(runId)}">手动标注与历史记录</button>`);
 const moreMenu=more.length?`<details class="revision-options"><summary>更多方式</summary>${more.join('')}</details>`:'';
 showModal('写回飞书',`${picker}<div class="annotation-mode-bar"><span>飞书${sheet?'表格':'文档'} · ${source}${data.generated_version?' · 改稿 V'+esc(data.generated_version):''}</span></div>
   ${content}${moreMenu}<div role="alert" data-write-error></div>`,action,true,'annotation-confirm');
 const form=$('#modal-form');
 form.querySelector('[data-clean-preview]')?.addEventListener('click',()=>showRevisionPreview(data,scriptId,runId,source,true));
 form.querySelector('[data-revision-preview]')?.addEventListener('click',()=>showRevisionPreview(data,scriptId,runId,source));
 if(payload){
   const message=result=>sheet?(clean?'完整建议版已写入飞书工作表。':'修订版已写入飞书工作表。'):payload.write_mode==='revision'?(result.written?'修订已写回飞书原文。':'飞书原文已是这版修订。'):
     (result.written?'建议稿已写回飞书。':'飞书中已是这份建议稿。');
   bindAnnotationWrite(form,data,scriptId,runId,()=>payload,message);
 }
}

function bindAnnotationWrite(form,data,scriptId,runId,selection,success,update=()=>{}){
 const submit=form.querySelector('[type=submit]');
 form.onsubmit=async e=>{
   e.preventDefault();e.stopPropagation();
   if(!submit||submit.disabled||!form.isConnected||detail?.id!==scriptId)return;
   const errorBox=form.querySelector('[data-write-error]');
   const sheet=data.source_type==='sheet';
   const scope=sheet?'sheet_write_authorized':'write_authorized',type=sheet?'表格':'文档';
   if(data.identity==='user'&&S.feishu?.[scope]===false){
     errorBox.innerHTML=`<p>首次写回需要飞书${type}编辑权限，授权后可继续确认。</p>`+button('授权飞书'+type+'编辑','annotation-auth','primary',sheet?'data-scope="sheet"':'');
     return;
   }
   const content=selection();
   const controls=Array.from(form.querySelectorAll('input:not(:disabled),select:not(:disabled),textarea:not(:disabled),button:not(:disabled)'));
   controls.forEach(el=>el.disabled=true);form.setAttribute('aria-busy','true');errorBox.textContent='';
   try{
     const result=await api('/api/review/annotation-write',{script_id:scriptId,run_id:runId,revision_id:data.revision_id,confirmed:true,...content});
     if(!form.isConnected||detail?.id!==scriptId)return;
     closeModal(true);toast(success(result));
     if(sheet&&result.url)showModal('已写入飞书',`<p><a href="${esc(result.url)}" target="_blank" rel="noreferrer">打开${esc(result.title||'工作表')} ↗</a></p>`,'');
     await refresh();await render();
   }catch(err){
     const authorize=data.identity==='user'&&S.feishu?.[scope]==null&&/权限|授权/.test(err.message)
       ?button('授权飞书'+type+'编辑','annotation-auth','ghost',sheet?'data-scope="sheet"':''):'';
     errorBox.innerHTML=`<p class="form-error">${esc(err.message)}</p>${authorize}${button('重新预览','annotation-open','ghost',`data-id="${esc(runId)}"`)}`;
   }finally{
     form.removeAttribute('aria-busy');controls.forEach(el=>el.disabled=false);update();
   }
 };
}

async function openAnnotations(runId,manual=false){
 requireSaved();
 const scriptId=detail.id;
 showModal('预览写回飞书','<p role="status">正在读取飞书原稿…</p>','',true,'annotation-loading');
 const loading=$('#modal-form');
 try{
   const data=await api('/api/review/annotation-preview',{script_id:scriptId,run_id:runId});
   if(!loading.isConnected||detail?.id!==scriptId)return;
   const source=`<a href="${esc(data.url)}" target="_blank" rel="noreferrer">${esc(data.title||'查看飞书原文')} ↗</a>`;
   if(!manual){
     showRevisionPreview(data,scriptId,runId,source);
     return;
   }
   const paragraphs=data.paragraphs||[];
   function newRow(){
     return {id:'manual:'+crypto.randomUUID(),observation:'自选标注',note:'',locations:[]};
   }
   const rows=data.rows||[];
   const insertions=[...(data.draft_coverage?.insertions||[])].sort((a,b)=>a.order-b.order);
   const paragraphByAnchor=new Map(paragraphs.map(p=>[p.anchor,p.quote]));
   const hasPlaceableInsertions=insertions.some(item=>!item.written&&!item.uncertain&&item.anchors?.some(anchor=>paragraphByAnchor.has(anchor)));
   const cards=rows.map((row,index)=>annotationCard(row,index,paragraphs.length>0,{preselectVerified:!hasPlaceableInsertions})).join('');
   const canSelect=!!paragraphs.length;
   const run=detail.runs.find(r=>r.id===runId);
   const reply=run?reviewTurnText(run):'';
   const question=Array.from((run?.snapshot?.instruction||'').trim().replace(/\s+/g,' '));
   const replyLabel=question.length?'对应回复 · '+question.slice(0,36).join('')+(question.length>36?'…':''):'查看本轮回复';
   const annotationBody=`${reply?`<details class="handoff-context"><summary>${esc(replyLabel)}</summary><p>${esc(reply)}</p></details>`:''}
     ${annotationSummary(rows,paragraphs,data.draft_coverage)}
     ${annotationInsertions(insertions,paragraphs)}
     ${insertions.length&&rows.length?'<h3 class="annotation-section-title">原句标注</h3>':''}
     ${rows.some(row=>row.locations?.length&&!row.written&&!row.uncertain)?'<p class="field-help">勾选要写回的修改。原句保留，括号里是改文，两者一起标红。</p>':''}
     <div class="annotation-bulk" data-annotation-bulk hidden><label><input type="checkbox" data-select-all> 全选已定位的修改</label><small data-selection-count aria-live="polite"></small></div>
     <div data-annotation-list>${cards}</div>
     ${canSelect?'<button type="button" class="btn ghost" data-add-annotation>＋ 手动添加标注</button>':''}`;
   showModal('手动标注与历史记录',`<div class="annotation-mode-bar"><span>飞书文档 · ${source}</span>
     <button type="button" class="btn ghost" data-action="annotation-open" data-id="${esc(runId)}">返回写回预览</button></div>
     ${annotationBody}<div role="alert" data-write-error></div>`,canSelect?'确认并写回飞书':'',true,'annotation-confirm');
   const form=$('#modal-form'),submit=form.querySelector('[type=submit]');
   if(!submit)return;
   if(insertions.length)form.querySelector('.modal-foot')?.insertAdjacentHTML('afterbegin','<small class="annotation-write-count" data-write-count aria-live="polite"></small>');
   function cardSelection(card){
     const row=rows[Number(card.dataset.annotation)], note=card.querySelector('[data-note]').value.trim();
     if(card.dataset.manual==='true'){
       const selected=card.querySelector('[data-paragraph]').selectedOptions[0];
       return {id:row.id,note,anchor:selected?.value,quote:card.querySelector('[data-filter]').value,start:Number(selected?.dataset.start)};
     }
     const anchor=card.querySelector('[data-anchor]')?.value??row.locations[0]?.anchor;
     return {id:row.id,note,anchor};
   }
   function selection(){
     const marked=Array.from(form.querySelectorAll('[data-include]:checked')).map(input=>cardSelection(input.closest('[data-annotation]')));
     const additions=Array.from(form.querySelectorAll('[data-insert-include]:checked')).map(input=>{
       const card=input.closest('[data-insertion]'),item=insertions[Number(card.dataset.insertion)];
       return {id:item.id,note:item.note,anchor:card.querySelector('[data-insert-anchor]').value};
     });
     return [...marked,...additions];
   }
   function update(){
     const count=form.querySelector('[data-write-count]');
     for(const input of form.querySelectorAll('[data-include]')){
       const card=input.closest('[data-annotation]'),item=cardSelection(card);
       const row=rows[Number(card.dataset.annotation)];
       const quote=item.quote??row.locations.find(p=>p.anchor===item.anchor)?.quote;
       input.disabled=!item.anchor;
       if(input.disabled)input.checked=false;
       const verified=row.match_kind==='verified'||card.dataset.manual==='true'||card.dataset.locationReviewed==='true';
       input.toggleAttribute('data-bulk-ready',!!item.anchor&&!!item.note&&verified);
       const hint=card.querySelector('[data-location-hint]');
       if(hint)hint.hidden=!!item.anchor&&(row.match_kind!=='suggested'||input.checked);
       const preview=card.querySelector('[data-annotation-preview]');
       preview.hidden=!quote||!item.note||!item.anchor;
       preview.querySelector('[data-original]').textContent=quote||'';
       preview.querySelector('[data-replacement]').textContent=item.note;
       preview.querySelector('mark').textContent=preview.hidden?'':quote+'（'+item.note+'）';
       const proposal=card.querySelector('[data-proposal]');
       proposal.hidden=!preview.hidden||!item.note;
       proposal.querySelector('[data-proposal-note]').textContent=item.note;
     }
     for(const select of form.querySelectorAll('[data-insert-anchor]')){
       const card=select.closest('[data-insertion]'),input=card.querySelector('[data-insert-include]');
       const quote=paragraphByAnchor.get(select.value)||'';
       input.disabled=!quote;
       if(input.disabled)input.checked=false;
       card.querySelector('[data-insert-original-label]').hidden=!quote;
       const original=card.querySelector('[data-insert-original]');
       original.hidden=!quote;
       original.textContent=quote;
     }
     syncAnnotationBulk(form.querySelector('[data-annotation-bulk]'),Array.from(form.querySelectorAll('[data-bulk-ready]')));
     const items=selection();
     if(count){
       const additions=form.querySelectorAll('[data-insert-include]:checked').length;
       count.textContent=`原句标注 ${items.length-additions} 条 · 段后新增 ${additions} 段`;
     }
     submit.textContent=items.length?`确认并写回飞书（${items.length} 条）`:'确认并写回飞书';
     submit.disabled=!items.length||items.some(i=>!i.note||!i.anchor);
   }
   function filterParagraphs(card){
     const quote=card.querySelector('[data-filter]').value;
     const select=card.querySelector('[data-paragraph]');
     const opts=annotationOccurrences(paragraphs,quote).map(match=>{
       const option=new Option(match.context,match.anchor);
       option.dataset.start=String(match.start);
       return option;
     });
     select.replaceChildren(new Option('选择原文位置',''),...opts);
     if(opts.length===1)select.selectedIndex=1;
     card.querySelector('[data-occurrences]').hidden=opts.length<2;
     card.querySelector('[data-match-status]').textContent=!quote?'':opts.length===1?opts[0].text:
       opts.length?`找到 ${opts.length} 处，请选定一处。`:'飞书正文中没有找到这段原文。';
     card.querySelector('[data-include]').checked=opts.length===1;
   }
   form.querySelectorAll('[data-manual="true"]').forEach(filterParagraphs);
   form.addEventListener('click',e=>{
     if(e.target.closest('[data-add-annotation]')){
       const index=rows.push(newRow())-1;
       form.querySelector('[data-annotation-list]').insertAdjacentHTML('beforeend',annotationCard(rows[index],index,true,{adding:true}));
       const card=form.querySelector(`[data-annotation="${index}"]`);
       filterParagraphs(card);card.querySelector('[data-filter]').focus();update();return;
     }
     const toggle=e.target.closest('[data-toggle-location]');if(!toggle)return;
     const card=toggle.closest('[data-annotation]'),manual=card.dataset.manual!=='true';
     card.dataset.manual=String(manual);
     card.dataset.locationReviewed='false';
     card.querySelector('[data-matches]').hidden=manual;
     card.querySelector('[data-manual-fields]').hidden=!manual;
     toggle.textContent=manual?'使用建议的原句':'调整标红范围';
     if(manual){filterParagraphs(card);card.querySelector('[data-filter]').focus()}
     else card.querySelector('[data-include]').checked=false;
     update();
   });
   form.addEventListener('input',e=>{
     if(e.target.matches('[data-select-all]'))return;
     if(e.target.matches('[data-filter]'))filterParagraphs(e.target.closest('[data-annotation]'));
     update();
   });
   form.addEventListener('change',e=>{
     if(e.target.matches('[data-insert-anchor]')){
       e.target.closest('[data-insertion]').querySelector('[data-insert-include]').checked=!!e.target.value;
     }
     if(e.target.matches('[data-select-all]')){
       for(const input of form.querySelectorAll('[data-bulk-ready]'))input.checked=e.target.checked;
     }
     if(e.target.matches('[data-include]')&&e.target.checked)e.target.closest('[data-annotation]').dataset.locationReviewed='true';
     if(e.target.matches('[data-anchor],[data-paragraph]')){
       const card=e.target.closest('[data-annotation]');
       card.dataset.locationReviewed=String(!!e.target.value);
       card.querySelector('[data-include]').checked=!!e.target.value;
     }
     update();
   });
   update();
   bindAnnotationWrite(form,data,scriptId,runId,()=>({items:selection()}),result=>
     result.written?`已写回飞书原稿，共 ${result.written} 项。`:'所选内容已写回飞书。',update);
 }catch(err){if(loading.isConnected){closeModal(true);toast(err.message,true)}}
}

document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-action]');if(!el||el.disabled)return;
 if(['annotation-open','annotation-manual'].includes(el.dataset.action)){
   try{await openAnnotations(el.dataset.id,el.dataset.action==='annotation-manual')}catch(err){toast(err.message,true)}
 }
 if(el.dataset.action==='annotation-auth'){
   el.disabled=true;
   try{
     const sheet=el.dataset.scope==='sheet',type=sheet?'表格':'文档';
     S.feishu=await api('/api/feishu/connect/status',{});
     if(!el.isConnected)return;
     if(S.feishu[sheet?'sheet_write_authorized':'write_authorized']&&S.feishu.user_connected){
       el.closest('[data-write-error]').textContent=`已取得${type}编辑权限，可以确认写回。`;
       return;
     }
     feishuConnectReturn={node:modalRoot.firstElementChild,dirty:modalDirty,opener:el,writeKind:sheet?'sheet':'doc'};
     if(S.feishu?.mode==='manual'){
       const r=await api('/api/feishu/authorize',sheet?{sheet_write:true}:{write:true});
       feishuManualAuthURL=r.url;feishuManualShow(false,`请授权编辑飞书${type}，完成后回到稿件确认写回。`,r.url);
     }else await feishuAutoStart(true,sheet?'sheet':true);
   }catch(err){toast(err.message,true)}finally{el.disabled=false}
 }
});
