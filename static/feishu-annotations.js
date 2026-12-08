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

function annotationSuggestion(suggestion,showCopy=true){
 const messages={
   create:'确认后将在这篇稿件末尾新增建议稿。',
   update:'确认后将更新飞书中已有的这份建议稿。',
   unchanged:'这份建议稿已写回飞书，内容相同。',
   blocked:suggestion.reason||'当前无法确定写入位置，请核对飞书文档。'
 };
 const table=suggestion.table;
 const manuscript=!showCopy?'':table?`<dl class="sheet-draft-fields">${(table.fields||[]).map(([label,value])=>`<dt>${esc(label)}</dt><dd>${esc(value)}</dd>`).join('')}</dl>
   <div class="sheet-draft-scroll" tabindex="0" role="region" aria-label="完整分镜表"><table class="sheet-draft"><thead><tr>${table.headers.map(name=>`<th scope="col">${esc(name)}</th>`).join('')}</tr></thead>
   <tbody>${table.rows.map(row=>`<tr>${row.map(value=>`<td>${esc(value)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`:`<div class="suggestion-text">${esc(suggestion.text)}</div>`;
 return `<section data-suggestion-view>
   <p class="suggestion-status" role="status">${esc(suggestion.mode==='blocked'?messages.blocked:suggestion.notice||messages[suggestion.mode]||messages.blocked)}</p>
   ${showCopy?`<article class="suggestion-manuscript${table?' sheet-manuscript':''}"><h3>${esc(suggestion.heading)}</h3>${manuscript}</article>`:''}
 </section>`;
}

function revisionManuscript(revision,sheet=false,partial=false,showCopy=true){
 const paragraphs=showCopy?(revision.paragraphs||[]).map(paragraph=>{
   const parts=paragraph.parts.map(({kind,text})=>{
     if(kind==='delete')return `<del>${esc(text)}</del>`;
     if(kind==='insert')return sheet?`<ins>（${esc(text)}）</ins>`:`<ins>${esc(text)}</ins>`;
     return esc(text);
   }).join('');
   const label=paragraph.label?`<small class="revision-paragraph-label">${esc(paragraph.label)}</small>`:'';
   return `<p>${label}${parts}</p>`;
 }).join(''):'';
 const status=revision.mode==='unchanged'?(sheet?'已写入这份修订版':partial?'局部修改已写回':'原文已是这份改稿'):
   `有 ${Number(revision.count)} ${sheet?'处修订':partial?'处改动':'段改动'}`;
 const hint=revision.writes_red?(partial?'替换后的文案会以红字写入原文。':'新增和替换后的文字会以红字写入原文。'):'确认后写回净稿。';
 return `<div class="revision-status"><strong>${status}</strong>
   ${!sheet&&revision.mode==='ready'&&!revision.format_only?`<span>${hint}可在飞书「历史记录 → 显示更改」核对增删。</span>`:''}</div>
   ${revision.notice?`<p class="revision-notice">${esc(revision.notice)}</p>`:''}
   ${showCopy?`<article class="revision-manuscript" aria-label="${sheet?'飞书表格修订效果':'写回前的正文改动'}">${paragraphs}</article>`:''}`;
}

function writebackCopy(data){
 if(data.source_type!=='docx')return null;
 const {editable_replacements:replacements,editable_text:text}=data.revision||{};
 if(replacements?.length)return {field:'edited_replacements',values:replacements.map(item=>item.after),replacements};
 const document=text??data.suggestion?.text;
 if(typeof document==='string')return {field:'edited_text',values:[document]};
 return null;
}

const writebackDraftCache=new Map();

function writebackDraftKey(scriptId,runId){
 return 'workbench.writeback.draft.'+JSON.stringify([S?.data_path||'',scriptId,runId]);
}

function writebackDrafts(key){
 if(!writebackDraftCache.has(key)){
  let drafts;
  try{drafts=JSON.parse(sessionStorage.getItem(key))}catch{}
  writebackDraftCache.set(key,drafts||{});
 }
 return writebackDraftCache.get(key);
}

function writebackDraftScope(copy){
 return JSON.stringify(copy.replacements?.map(item=>item.before)||[]);
}

function savedWritebackCopy(copy,drafts){
 const saved=drafts[copy.field];
 if(saved?.scope!==writebackDraftScope(copy)||!Array.isArray(saved.values)||
  saved.values.length!==copy.values.length||!saved.values.every(value=>typeof value==='string'))return null;
 const suffix='\n\n'+copy.appendix;
 if(copy.appendix&&saved.values[0].endsWith(suffix)){
  return {...saved,values:[saved.values[0].slice(0,-suffix.length).trimEnd()]};
 }
 return saved;
}

function saveWritebackCopy(key,copy,values){
 const drafts=writebackDrafts(key);
 delete drafts[copy.field];
 if(copy.field==='edited_text')delete drafts.edited_suggestion_text;
 if(values)drafts[copy.field]={scope:writebackDraftScope(copy),values};
 try{
  if(Object.keys(drafts).length)sessionStorage.setItem(key,JSON.stringify(drafts));
  else sessionStorage.removeItem(key);
 }catch{}
}

function readWritebackCopy(form){
 return [...form.querySelectorAll('[data-write-copy]')].map(node=>node.innerText.replace(/\r\n?/g,'\n'));
}

function matchesWritebackCopy(value,parts){
 return Array.isArray(parts)&&parts.filter(part=>part.kind!=='delete').map(part=>part.text).join('')===value;
}

function writebackInlineParts(copy,values,revision){
 const parts=copy.replacements?revision?.editable_replacements?.map(item=>item.parts):[revision?.editable_parts];
 if(!parts||!values.every((value,i)=>matchesWritebackCopy(value,parts[i])))return null;
 return parts.some(list=>list.some(part=>['insert','delete'].includes(part.kind)&&part.text.trim()))?parts:null;
}

function writebackInlineMarkup(value,parts){
 if(!matchesWritebackCopy(value,parts))return esc(value);
 return parts.map(({kind,text})=>{
  const safe=esc(text);
  // Deleted text is visual only, so selecting the draft cannot copy it back into the manuscript.
  if(kind==='delete')return `<del contenteditable="false" aria-hidden="true" data-deleted="${safe}"></del>`;
  return kind==='insert'?`<ins>${safe}</ins>`:safe;
 }).join('');
}

function writebackEditablePage(copy,aiValues,restored){
 const paragraph=(text,label)=>`<div data-write-copy contenteditable="plaintext-only" role="textbox"
  aria-label="${label}" aria-multiline="true" spellcheck="false">${esc(text)}</div>`;
 const restore=i=>`<button type="button" class="btn ghost writeback-restore" data-writeback-restore
  aria-label="${copy.replacements?`恢复第 ${i+1} 处 AI 文案`:'恢复 AI 文案'}"${copy.values[i]===aiValues[i]?' hidden':''}>恢复 AI 文案</button>`;
 const help=`<div class="field-help writeback-copy-help"><span>可直接在文中改字。
  <span role="status" data-writeback-draft-status>${restored?'已恢复暂存的修改。':''}</span></span>${copy.replacements?'':restore(0)}</div>`;
 if(copy.replacements)return `${help}<section class="writeback-copy" aria-label="可以直接编辑的评论改文">${copy.replacements.map((item,i)=>`<article class="writeback-copy-card">
  <div class="writeback-copy-meta"><strong>第 ${i+1} 处改文</strong>${item.comments?.length?`<span>${esc(item.comments.join(' · '))}</span>`:''}${restore(i)}
  <details><summary>查看对应原句</summary><p>${esc(item.before)}</p></details></div>
  ${paragraph(copy.values[i],`第 ${i+1} 处评论改文`)}</article>`).join('')}</section>`;
 return `${help}<article class="writeback-copy writeback-copy-document" aria-label="可以直接编辑的成稿">${paragraph(copy.values[0],'成稿正文')}</article>`;
}

function writebackManualEditor(data, edits){
 if(data.source_type!=='docx')return '';
 const manualRows=(edits.manual_pairs||[{before:'',after:''}]).map(pair=>`<div class="writeback-edit-row">
  <label>飞书当前原句<textarea class="field" data-write-before maxlength="4000" rows="2">${esc(pair.before)}</textarea></label>
  <label>替换为<textarea class="field" data-write-after maxlength="4000" rows="2">${esc(pair.after)}</textarea></label></div>`).join('');
 return `<details class="writeback-editor" ${data.manual_revision&&data.revision?.mode==='blocked'?'open':''}><summary>手动指定飞书原句</summary>
  <p class="field-help">复制飞书当前要改的原句，再填替换文案。预览会核对文字位置和飞书版本。</p>
  <div>${manualRows}</div><button class="btn" type="button" data-write-repreview="manual">预览这处替换</button>
  </details>`;
}

async function requestWritebackPreview(form,scriptId,runId,source,edits){
 const errorBox=form.querySelector('[data-write-error]');
 const controls=[...form.querySelectorAll('button:not(:disabled),textarea:not(:disabled)')];
 const editors=[...form.querySelectorAll('[data-write-copy]')];
 controls.forEach(control=>control.disabled=true);
 editors.forEach(editor=>editor.contentEditable='false');
 form.setAttribute('aria-busy','true');
 errorBox.textContent='';
 try{
  const result=await api('/api/review/annotation-preview',{script_id:scriptId,run_id:runId,...edits});
  if(form.isConnected&&detail?.id===scriptId)showRevisionPreview(result,scriptId,runId,source,false,edits);
 }catch(error){
  if(form.isConnected)errorBox.textContent=error.message;
 }finally{
  if(form.isConnected){
   controls.forEach(control=>control.disabled=false);
   editors.forEach(editor=>editor.contentEditable='plaintext-only');
   form.removeAttribute('aria-busy');
  }
 }
}

function writebackView(data,showSuggestion=false,edits={},showCopy=true){
 const {revision,suggestion}=data;
 const sheet=data.source_type==='sheet';
 const marked=revision&&['ready','unchanged'].includes(revision.mode)&&!showSuggestion;
 const clean=showSuggestion&&!!suggestion;
 const blocked=revision?.mode==='blocked'?revision.reason:'';
 const reason=blocked?`<p class="revision-notice" role="status">${esc(blocked)}</p>`:'';
 let content='',action='',payload=null;
 if(marked&&!sheet&&revision.writes_clean!==true){
   content='<p class="revision-notice" role="status">当前后台还未加载净稿写回更新。请重启工作台后重新预览。</p>';
 }else if(marked){
   content=revisionManuscript(revision,sheet,data.selected_comments,showCopy);
   if(revision.mode==='ready'&&revision.plan_id){
     if(revision.format_only)action='确认标红已写回的文字';
     else action=sheet?'在原表标出修订':data.selected_comments?`确认写回 ${Number(revision.count)} 处修改`:'确认将净稿写回原文';
     payload={write_mode:'revision',plan_id:revision.plan_id,...edits};
   }
 }else if(clean){
   content=annotationSuggestion(suggestion,showCopy);
   if(['create','update'].includes(suggestion.mode)){
     action=sheet?'将完整建议版写入原表':suggestion.mode==='create'?'确认添加建议稿':'确认更新建议稿';
     payload={write_mode:'suggestion',...(suggestion.plan_id?{plan_id:suggestion.plan_id}:{}),...edits};
   }
 }else if(blocked||suggestion){
   content=`<section class="revision-next"><strong>${sheet?'暂时无法在原文中标出改动':'暂时无法写回原文'}</strong>
     ${reason||'<p>这份改稿尚未能与飞书原文逐段对应。</p>'}${blocked&&!sheet&&!writebackCopy(data)?'<p>可以在下方指定飞书当前原句，预览新改法。</p>':''}</section>`;
 }else{
   content=`<section class="revision-next"><p>${esc(data.reason||'这条回复暂无可直接写回的正文。可从有完整改稿的回复打开预览，也可手动指定要替换的原句。')}</p></section>`;
 }
 const selected=clean?suggestion:revision;
 if(sheet&&selected?.mode==='unchanged'&&selected.url)content=`<p><a href="${esc(selected.url)}" target="_blank" rel="noreferrer">打开原工作表 ↗</a></p>`+content;
 return {content,action,payload};
}

function writebackPicker(data,clean){
 return data.suggestion?`<div class="writeback-picker" role="group" aria-label="写回方式">
   <button type="button" data-revision-preview aria-pressed="${!clean}">${data.source_type==='sheet'?'修订版':'净稿写回原文'}</button>
   <button type="button" data-clean-preview aria-pressed="${clean}">完整建议版</button>
 </div>`:'';
}

function writebackSource(data,source){
 return `<div class="annotation-mode-bar"><span>飞书${data.source_type==='sheet'?'表格':'文档'} · ${source}${data.generated_version?' · 改稿 V'+esc(data.generated_version):''}</span></div>`;
}

function writebackMore(data,runId){
 return data.source_type!=='sheet'&&(data.rows?.length||data.paragraphs?.length)?
  `<details class="revision-options"><summary>更多方式</summary><button type="button" class="btn ghost" data-action="annotation-manual" data-id="${esc(runId)}">手动标注与历史记录</button></details>`:'';
}

function writebackSuccess(data,payload,result){
 if(data.revision?.format_only)return '写回的文案已在飞书标红。';
 if(data.selected_comments)return result.written?'局部修改已写回飞书。':'本轮局部修改已写回飞书。';
 if(data.source_type==='sheet')return payload.write_mode==='suggestion'?'完整建议版已写入飞书工作表。':'修订版已写入飞书工作表。';
 if(payload.write_mode==='revision')return result.written?'净稿已写回飞书原文。':'飞书原文已是这份改稿。';
 return result.written?'建议稿已写回飞书。':'飞书中已是这份建议稿。';
}

function showRevisionPreview(data,scriptId,runId,source,clean=false,edits={}){
 const {content,action,payload}=writebackView(data,clean,edits);
 showModal('写回飞书',`${Object.keys(edits).length?'':writebackPicker(data,clean)}${writebackSource(data,source)}
   ${content}${!clean?writebackManualEditor(data,edits):''}${writebackMore(data,runId)}<div role="alert" data-write-error></div>`,action,true,'annotation-confirm');
 if(edits.manual_pairs)modalDirty=true;
 const form=$('#modal-form');
 const switchMode=cleanMode=>{
  if(typeof modalDirty!=='undefined'&&modalDirty&&!confirm('切换写回方式会丢弃这里尚未写回的文字，继续切换？'))return;
  showRevisionPreview(data,scriptId,runId,source,cleanMode);
 };
 form.querySelector('[data-clean-preview]')?.addEventListener('click',()=>switchMode(true));
 form.querySelector('[data-revision-preview]')?.addEventListener('click',()=>switchMode(false));
 for(const control of data.source_type==='docx'&&!clean?form.querySelectorAll('[data-write-repreview]'):[]){
  control.addEventListener('click',()=>{
   const fields=control.closest('.writeback-editor');
   const changes={manual_pairs:[...fields.querySelectorAll('.writeback-edit-row')].map(row=>({
     before:row.querySelector('[data-write-before]').value,after:row.querySelector('[data-write-after]').value
   }))};
   void requestWritebackPreview(form,scriptId,runId,source,changes);
  });
 }
 if(payload){
   const submit=form.querySelector('[type=submit]');
   if(data.source_type==='docx'&&!clean)form.addEventListener('input',event=>{
    if(!event.target.closest('.writeback-editor'))return;
    submit.disabled=true;
    form.querySelector('[data-write-error]').textContent='文字已编辑，请重新预览后确认写回。';
   });
   bindAnnotationWrite(form,data,scriptId,runId,()=>payload,result=>writebackSuccess(data,payload,result),undefined,
    Object.keys(edits).length?()=>requestWritebackPreview(form,scriptId,runId,source,edits):null);
 }
}

function showEditableWriteback(data,scriptId,runId,source,copy){
 const appendix=data.revision?.suggestion_appendix||'';
 copy={...copy,appendix};
 const key=writebackDraftKey(scriptId,runId);
 const drafts=writebackDrafts(key);
 const latest=Object.keys(drafts).reverse().find(field=>field===copy.field||
  (copy.field==='edited_text'&&field==='edited_suggestion_text'));
 const saved=latest?savedWritebackCopy({...copy,field:latest},drafts):null;
 if(saved)saveWritebackCopy(key,copy,saved.values);
 const same=(left,right)=>left.every((value,i)=>value===right[i]);
 let values=saved?.values||copy.values, clean=false;
 let verified={data,values:copy.values,edits:{}};
 let pending=false,error='',timer,sequence=0;
 const needsPreview=()=>!same(values,verified.values);
 const suggestionText=value=>{
  const original=data.suggestion?.text||'';
  const start=original.indexOf(copy.values[0]);
  const prefix=start>0?original.slice(0,start):'';
  return prefix+value+(appendix?'\n\n'+appendix:'');
 };
 showModal('写回飞书',`${writebackPicker(data,false)}${writebackSource(data,source)}
  <div class="writeback-view-tools"><span class="field-help" role="status" data-writeback-check></span>
   <button type="button" class="btn ghost" data-writeback-retry hidden>重新核对</button></div>
  <div data-writeback-display></div>
  ${writebackEditablePage({...copy,values},copy.values,!!saved)}
  ${appendix?`<aside class="writeback-copy" data-writeback-appendix hidden aria-label="编辑建议"><div class="suggestion-text">${esc(appendix)}</div></aside>`:''}
  ${writebackMore(data,runId)}<div role="alert" data-write-error></div>`,'确认写回飞书',true,'annotation-confirm');
 const form=$('#modal-form');
 const display=form.querySelector('[data-writeback-display]'),retry=form.querySelector('[data-writeback-retry]');
 const status=form.querySelector('[data-writeback-check]'),submit=form.querySelector('[type=submit]');
 const fields=[...form.querySelectorAll('[data-write-copy]')];
 const restores=[...form.querySelectorAll('[data-writeback-restore]')];
 const draftStatus=form.querySelector('[data-writeback-draft-status]');
 const originalButton=form.querySelector('[data-revision-preview]');
 const suggestionButton=form.querySelector('[data-clean-preview]');
 const appendixView=form.querySelector('[data-writeback-appendix]');
 const active=()=>form.isConnected&&detail?.id===scriptId;
 const marksCurrent=()=>!clean&&same(values,verified.values);

 const decorate=(parts=marksCurrent()?writebackInlineParts(copy,values,verified.data.revision):null)=>{
  fields.forEach((field,i)=>{
   if(field===document.activeElement)return;
   const markup=writebackInlineMarkup(values[i],parts?.[i]);
   if(markup!==field.innerHTML)field.innerHTML=markup;
  });
 };

 const paint=()=>{
  const current=verified.data;
  const parts=marksCurrent()?writebackInlineParts(copy,values,current.revision):null;
  const showPlan=marksCurrent()&&!parts&&current.revision?.mode==='ready'&&!!current.revision.paragraphs?.length;
  const {content,action,payload}=writebackView(current,clean,verified.edits,showPlan);
  const waiting=pending||needsPreview()||!!error;
  originalButton?.setAttribute('aria-pressed',String(!clean));
  suggestionButton?.setAttribute('aria-pressed',String(clean));
  if(appendixView)appendixView.hidden=!clean;
  status.textContent=pending?'正在核对最新改动…':error;
  retry.hidden=!error;
  display.innerHTML=content;
  decorate(parts);
  submit.textContent=action||'确认写回飞书';
  submit.disabled=waiting||!payload;
  submit.hidden=!waiting&&!payload;
  form.onsubmit=event=>{event.preventDefault();event.stopPropagation()};
  if(!waiting&&payload){
   const submitted=verified.values;
   bindAnnotationWrite(form,current,scriptId,runId,()=>payload,result=>writebackSuccess(current,payload,result),undefined,
    ()=>schedulePreview(true),()=>{
     const currentDraft=savedWritebackCopy(copy,writebackDrafts(key));
     if(currentDraft&&same(currentDraft.values,submitted))saveWritebackCopy(key,copy,null);
    });
  }
 };

 function schedulePreview(force=false){
  clearTimeout(timer);
  const stamp=++sequence;
  error='';
  form.querySelector('[data-write-error]').textContent='';
  pending=force||needsPreview();
  paint();
  if(!pending)return;
  const requested=values;
  const edits=copy.replacements?{edited_replacements:requested}:
   {edited_text:requested[0],...(data.suggestion?{edited_suggestion_text:suggestionText(requested[0])}:{})};
  timer=setTimeout(async()=>{
   if(!active()||stamp!==sequence)return;
   try{
    const result=await api('/api/review/annotation-preview',{script_id:scriptId,run_id:runId,...edits});
    if(!active()||stamp!==sequence)return;
    verified={data:result,values:requested,edits};
   }catch(failure){
    if(!active()||stamp!==sequence)return;
    error=failure.message;
   }
   pending=false;
   paint();
  },force?0:350);
 }

 const switchMode=suggestion=>{
  clean=suggestion;
  paint();
 };
 originalButton?.addEventListener('click',()=>switchMode(false));
 suggestionButton?.addEventListener('click',()=>switchMode(true));
 retry.addEventListener('click',()=>schedulePreview(true));
 const syncDraft=(restored=false)=>{
  values=readWritebackCopy(form);
  const changed=!same(values,copy.values);
  saveWritebackCopy(key,copy,changed?values:null);
  restores.forEach((button,i)=>button.hidden=values[i]===copy.values[i]);
  const message=restored?(changed?'已恢复 AI 文案，其余修改已暂存。':'已恢复 AI 文案。'):(changed?'修改已暂存。':'');
  if(draftStatus.textContent!==message)draftStatus.textContent=message;
  schedulePreview();
 };
 restores.forEach((button,i)=>button.addEventListener('click',()=>{
  fields[i].textContent=copy.values[i];
  fields[i].focus({preventScroll:true});
  syncDraft(true);
 }));
 form.addEventListener('input',event=>{
  if(!event.target.matches('[data-write-copy]'))return;
  syncDraft();
  event.stopPropagation();
 });
 form.addEventListener('focusout',event=>{
  if(event.target.matches('[data-write-copy]'))queueMicrotask(()=>{if(active())decorate()});
 });
 schedulePreview();
}

function bindAnnotationWrite(form,data,scriptId,runId,selection,success,update=()=>{},retry=null,onWritten=()=>{}){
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
   const content=selection(),baseVersion=detail.current_version_id;
   const controls=Array.from(form.querySelectorAll('input:not(:disabled),select:not(:disabled),textarea:not(:disabled),button:not(:disabled)'));
   const editors=form.querySelectorAll('[data-write-copy]');
   controls.forEach(el=>el.disabled=true);form.setAttribute('aria-busy','true');errorBox.textContent='';
   editors.forEach(editor=>editor.contentEditable='false');
   try{
     const result=await api('/api/review/annotation-write',{script_id:scriptId,run_id:runId,revision_id:data.revision_id,confirmed:true,...content});
     onWritten();
     if(!form.isConnected||detail?.id!==scriptId)return;
     let syncMessage='',oldComments=null;
     if(data.source_type==='docx'&&content.write_mode==='revision'&&result.written){
       const context=workflowData().context,selected=feishuCommentSelections.get(scriptId);
       if(selected?.readId&&selected.readId===context?.source_read_id){
         oldComments=(context.source_comments||[]).filter(comment=>selected.ids.has(comment.external_id));
         if(oldComments.length!==selected.ids.size)oldComments=null;
       }
       errorBox.textContent='已写回飞书，正在同步本地稿件…';
       try{
         const synced=await api('/api/review/refresh',{script_id:scriptId,base_version_id:baseVersion});
         syncMessage=synced.needs_adoption?' 本地有独立修改，可从「从飞书更新」进入对照。':
           synced.read?.comments_error?' 正文已同步，评论暂未更新。':' 本地已同步，可继续在这版上修改。';
         if(synced.needs_adoption)oldComments=null;
       }catch{
         oldComments=null;
         syncMessage=' 飞书已保存，本地暂未同步。可稍后点「从飞书更新」。';
       }
     }
     if(!form.isConnected||detail?.id!==scriptId)return;
     closeModal(true);toast(success(result)+syncMessage);
     if(sheet&&result.url)showModal('已写入飞书',`<p><a href="${esc(result.url)}" target="_blank" rel="noreferrer">打开${esc(result.title||'工作表')} ↗</a></p>`,'');
     await refresh();await render();
     if(oldComments?.length&&detail?.id===scriptId)restoreUnchangedFeishuSelection(oldComments);
   }catch(err){
     const authorize=data.identity==='user'&&S.feishu?.[scope]==null&&/权限|授权/.test(err.message)
       ?button('授权飞书'+type+'编辑','annotation-auth','ghost',sheet?'data-scope="sheet"':''):'';
     errorBox.innerHTML=`<p class="form-error">${esc(err.message)}</p>${authorize}${button('重新预览',retry?'annotation-retry-edited':'annotation-open','ghost',`data-id="${esc(runId)}"`)}`;
     if(retry)errorBox.querySelector('[data-action="annotation-retry-edited"]')?.addEventListener('click',retry);
   }finally{
     form.removeAttribute('aria-busy');controls.forEach(el=>el.disabled=false);
     editors.forEach(editor=>editor.contentEditable='plaintext-only');update();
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
     const copy=writebackCopy(data);
     if(copy)showEditableWriteback(data,scriptId,runId,source,copy);
     else showRevisionPreview(data,scriptId,runId,source);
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
