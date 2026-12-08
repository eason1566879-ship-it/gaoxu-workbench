'use strict';
// Extends the existing workbench. Older routes and version/delivery controls stay intact.
const ReviewBase={editorBody,editorView,readPackage,saveVersion,feishuModal,handleDeliveryForm,scriptModal};
const reviewState={scriptId:null,editing:false,sheet:0,drafts:{},intake:null};
const reviewImageDrafts=new Map();
const reviewImagesFor=id=>reviewImageDrafts.get(id)||[];
function persistReviewDraft(id,imagesChanged=false){
 if(typeof reviewDraftStorage!=='undefined')reviewDraftStorage.save(id,imagesChanged);
}
function setReviewDraftText(id,text){
 reviewState.drafts[id]=text;
 persistReviewDraft(id);
}
const reviewImageUrl=image=>'/api/assets/'+encodeURIComponent(image.id)+'?preview=1';
const reviewVisionHint='这条消息有图片，请切换到支持图片输入的模型。';
function reviewHasVision(){
 return !!(typeof currentReviewModel==='function'?currentReviewModel():S.settings).vision_enabled;
}
function reviewImageStrip(images,draft=false){
 if(!images?.length)return '';
 const thumbs=images.map(image=>{
  const src=esc(image.preview||reviewImageUrl(image)),name=esc(image.name||'对话图片');
  const thumb='<img loading="lazy" src="'+src+'" alt="'+name+'">';
  if(!draft)return '<a href="'+src+'" target="_blank" rel="noopener" title="查看'+name+'">'+thumb+'</a>';
  return '<span class="review-image-tile">'+thumb+'<button type="button" data-action="review-remove-image" data-id="'+esc(image.key)+'" aria-label="移除'+name+'" title="移除图片"'+(image.sending?' disabled':'')+'>×</button></span>';
 }).join('');
 return '<div class="review-image-strip">'+thumbs+'</div>'+(draft?'<small data-review-vision-warning'+(reviewHasVision()?' hidden':'')+'>'+reviewVisionHint+'</small>':'');
}
function renderReviewImages(id){
 const tray=$('#review-chat-images');
 if(tray&&detail?.id===id)tray.innerHTML=reviewImageStrip(reviewImagesFor(id),true);
}
function removeReviewImages(id,removed,discard=false){
 if(!removed.length)return;
 const remaining=reviewImagesFor(id).filter(image=>!removed.includes(image));
 if(remaining.length)reviewImageDrafts.set(id,remaining);else reviewImageDrafts.delete(id);
 persistReviewDraft(id,true);
 for(const image of removed)if(image.preview)URL.revokeObjectURL(image.preview);
 const staged=removed.filter(image=>image.file&&image.id).map(image=>image.id);
 if(discard&&staged.length)api('/api/media/discard',{script_id:id,asset_ids:staged}).catch(()=>{});
 renderReviewImages(id);
}
function pasteReviewImages(event){
 const input=event.target,clipboard=event.clipboardData;
 if(input.id!=='review-message'||!clipboard||!detail)return;
 let files=Array.from(clipboard.items||[]).filter(item=>item.kind==='file'&&item.type.startsWith('image/')).map(item=>item.getAsFile()).filter(Boolean);
 if(!files.length)files=Array.from(clipboard.files||[]).filter(file=>file.type.startsWith('image/'));
 if(!files.length)return;
 event.preventDefault();
 const text=clipboard.getData('text/plain');
 if(text){
  const room=Math.max(0,input.maxLength-input.value.length+input.selectionEnd-input.selectionStart);
  input.setRangeText(text.slice(0,room),input.selectionStart,input.selectionEnd,'end');
  setReviewDraftText(detail.id,input.value);
 }
 const images=reviewImagesFor(detail.id);
 if(images.length+files.length>24){toast('每条消息最多可附 24 张图片。',true);return}
 if(files.some(file=>!['image/png','image/jpeg','image/webp'].includes(file.type))){toast('请粘贴 PNG、JPEG 或 WebP 图片。',true);return}
 if(files.some(file=>file.size>8000000||!file.size)){toast('请使用 8 MB 以内的非空图片。',true);return}
 const added=files.map((file,i)=>({key:crypto.randomUUID(),file,name:file.name||'截图 '+(images.length+i+1),preview:URL.createObjectURL(file)}));
 reviewImageDrafts.set(detail.id,[...images,...added]);
 persistReviewDraft(detail.id,true);
 renderReviewImages(detail.id);
}
document.addEventListener('paste',pasteReviewImages);
ui.mode='review';

function reviewSkills(){return S.skills.filter(s=>s.enabled&&(!s.project_id||s.project_id===detail.project_id)).sort((a,b)=>Number(!!b.is_favorite)-Number(!!a.is_favorite))}
const skillChoiceCache=new Map();
const skillChoiceWrites=new Map();
function skillChoiceKey(script){return 'workbench.review.skills.'+JSON.stringify([S.data_path||'',script.project_id,script.id])}
function rememberReviewSkills(value){
 ui.selectedSkills=activeReviewSkillIds(value);
 if(!detail)return;
 const scriptId=detail.id,key=skillChoiceKey(detail),ids=ui.selectedSkills;
 const stored=JSON.stringify({ids,pending:true,change:crypto.randomUUID()});
 skillChoiceCache.set(key,stored);
 try{localStorage.setItem(key,stored)}catch{}
 const prior=skillChoiceWrites.get(key)||Promise.resolve();
 const write=prior.then(async()=>{
   if(skillChoiceCache.get(key)!==stored)return;
   try{
     await api('/api/skills/selection',{script_id:scriptId,skill_ids:ids});
     if(skillChoiceCache.get(key)===stored)skillChoiceCache.delete(key);
     try{if(localStorage.getItem(key)===stored)localStorage.removeItem(key)}catch{}
     if(detail?.id===scriptId)detail.manual_skill_ids=ids;
   }catch(error){if(skillChoiceCache.get(key)===stored)toast('Skill 选择未同步到工作台：'+error.message,true)}
 });
 skillChoiceWrites.set(key,write);
 write.finally(()=>{if(skillChoiceWrites.get(key)===write)skillChoiceWrites.delete(key)});
 return write;
}
function activeReviewSkillIds(value=ui.selectedSkills){
 if(!Array.isArray(value))return [];
 const allowed=new Set(reviewSkills().map(s=>s.id));
 return [...new Set(value)].filter(id=>allowed.has(id)).slice(0,12);
}
function restoreReviewChoices(script){
 const key=skillChoiceKey(script);
 let stored;
 try{stored=localStorage.getItem(key)}catch{}
 const local=skillChoiceCache.get(key)??stored;
 let value=script.manual_skill_ids??script.last_manual_skill_ids??[];
 const pending=pendingReviewReceipt(script.id);
 if(pending?.version===script.current_version_id){if(script.manual_skill_ids==null)value=pending.skills;ui.feedbackRound=pending.round}
 let persist=false;
 if(typeof local==='string'){
   try{
     const saved=JSON.parse(local);
     if(saved?.pending&&Array.isArray(saved.ids)){value=saved.ids;persist=!skillChoiceWrites.has(key)}
     else if(script.manual_skill_ids==null&&(Array.isArray(saved)||saved===null)){value=saved||[];persist=true}
   }catch{}
 }
 ui.selectedSkills=activeReviewSkillIds(value);
 if(persist)rememberReviewSkills(ui.selectedSkills);
}
function chosenReviewSkills(){return reviewSkills().filter(s=>ui.selectedSkills.includes(s.id))}
function reviewQuickSkillToggle(id){
 if(!reviewSkills().some(s=>s.id===id))throw new Error('这个 Skill 在当前项目不可用');
 const ids=chosenReviewSkills().map(s=>s.id);
 if(ids.includes(id))rememberReviewSkills(ids.filter(x=>x!==id));
 else{if(ids.length>=12)throw new Error('每份稿件最多选择 12 个 Skill');rememberReviewSkills([...ids,id])}
}
function reviewComposerSkillChips(){
 return chosenReviewSkills().map(s=>`<button type="button" class="review-composer-chip" data-action="review-quick-skill" data-id="${esc(s.id)}" aria-label="移除${esc(s.name)}" title="${esc(s.name)} · 点击移除"><span>${esc(s.name)}</span> ×</button>`).join('')||'<span class="review-skill-hint">本稿暂未选择 Skill</span>';
}
function reviewQuickSkillRows(query=''){
 query=query.trim().toLocaleLowerCase();
 return reviewSkills().filter(s=>!query||`${s.name} ${s.content} ${reviewSkillScope(s)}`.toLocaleLowerCase().includes(query)).map(s=>`<button type="button" class="review-quick-skill" data-action="review-quick-skill" data-id="${esc(s.id)}" aria-pressed="${!!ui.selectedSkills?.includes(s.id)}"><span><b>${esc(s.name)}</b><small>${esc(reviewSkillScope(s))}</small></span><span aria-hidden="true">${ui.selectedSkills?.includes(s.id)?'✓':'+'}</span></button>`).join('')||'<p class="field-help">没有可用的 Skill，可在「审稿 Skill」中添加。</p>';
}
function composerSkillLabel(){const count=chosenReviewSkills().length;return count?'Skill '+count:'Skill'}
function reviewSkillOptions(){
 return `<details class="review-skill-menu" name="composer-tools"><summary title="选择 Skill" aria-label="选择 Skill，${esc(composerSkillLabel())}">${icon('plus')}<span>${composerSkillLabel()}</span></summary>
 <div class="review-skill-popover" role="group" aria-label="选择审稿 Skill"><header><div id="review-composer-skills">${reviewComposerSkillChips()}</div><a href="#skills" data-action="skill-library-project" data-id="${esc(detail.project_id)}">管理 Skill ↗</a></header>
 <input type="search" id="review-quick-search" aria-label="搜索 Skill" placeholder="搜索 Skill…"><div id="review-quick-options">${reviewQuickSkillRows()}</div></div></details>`;
}
document.addEventListener('input',e=>{
 if(e.target.id!=='review-quick-search')return;
 // Filtering saved skills does not change the settings form.
 e.stopPropagation();
 $('#review-quick-options').innerHTML=reviewQuickSkillRows(e.target.value);
},true);
function reviewQuickSkillPaint(){
 const trigger=$('.review-skill-menu>summary');
 if(trigger){trigger.querySelector('span').textContent=composerSkillLabel();trigger.setAttribute('aria-label','选择 Skill，'+(composerSkillLabel()))}
 const chips=$('#review-composer-skills');if(chips)chips.innerHTML=reviewComposerSkillChips();
 // Update selection in place: keep the search, focus, manuscript and unsent draft intact.
 for(const row of $$('#review-quick-options [data-action="review-quick-skill"]')){
  const chosen=!!ui.selectedSkills?.includes(row.dataset.id);row.setAttribute('aria-pressed',String(chosen));row.lastElementChild.textContent=chosen?'✓':'+';
 }
}
function reviewSkillScope(s){return s.project_id?'项目 · '+(s.project_name||S.projects.find(p=>p.id===s.project_id)?.name||'原项目'):'通用 · 所有项目'}
function reviewSkillEvidence(run){
 const step=run.steps.find(s=>(s.stage==='已选 Skill'||s.stage==='Skill 匹配'));
 if(step){try{return JSON.parse(step.content)}catch{}}
 if(run.snapshot.skill_selection_mode==='manual'&&!run.snapshot.skills?.length)return {skills:[],method:'本稿手动选择',notice:''};
 if(run.snapshot.skill_selection_mode)return {skills:[],method:'尚未加载 Skill',notice:'本轮没有加载记录。'};
 return {skills:run.snapshot.skills||[],method:'历史审核规则',notice:''};
}
function reviewSkillEvidenceBody(used){return `<p class="field-help">${esc(used.method)}${used.notice?' · '+esc(used.notice):''}</p>${used.skills.map(s=>`<details class="review-brief"><summary>${esc(s.name)} · V${s.number}<small class="review-rule-scope">${esc(reviewSkillScope(s))}</small></summary>${s.selection_reason?`<p class="field-help">${esc(s.selection_reason)}</p>`:''}<p>${esc(s.content)}</p></details>`).join('')||'<p class="field-help">本轮未加载 Skill。</p>'}`}
const ReviewOriginalStep=renderStep;
renderStep=s=>{if((s.stage==='已选 Skill'||s.stage==='Skill 匹配')){try{return '<section class="report-block"><h3>本轮加载的 Skill</h3>'+reviewSkillEvidenceBody(JSON.parse(s.content))+'</section>'}catch{}}return ReviewOriginalStep(s)};
function reviewSkillsSummary(){
 const chosen=chosenReviewSkills();
 return `<div class="review-skill-chips">${chosen.map(s=>`<button type="button" data-action="review-skills" title="${esc(reviewSkillScope(s))} · V${s.number}">${esc(s.name)}<small>${esc(reviewSkillScope(s))}</small></button>`).join('')||'<span class="muted">本稿暂未选择 Skill</span>'}</div>`;
}
function reviewColumn(n){let out='';for(;n;n=Math.floor((n-1)/26))out=String.fromCharCode(65+(n-1)%26)+out;return out}
// Spreadsheet reading view: original coordinates are shared by the grid and shot view.
const shotFields={
 shot:['镜号','镜头','镜头号','镜头编号','序号'], framing:['景别','机位'],
 scene:['画面','画面内容','画面描述','画面说明','拍摄画面','画面设计','镜头内容'],
 speech:['口播','口播文案','口播内容','口播（同期声）','口播(同期声)','台词','口播台词','文案','字幕','字幕内容','旁白','对白'],
 time:['时长','预计时长','时间','时间段'],overlay:['花字','屏幕花字'],ref:['画面参考','参考画面','参考图','参考图片'],note:['备注']
};
function shotRole(value){
 const label=String(value??'').trim();
 return Object.keys(shotFields).find(role=>shotFields[role].includes(label))||'';
}
function shotHeader(rows){
 return rows.findIndex(row=>{
   const roles=row.map(shotRole);
   return new Set(roles.filter(Boolean)).size>=2&&roles.some(role=>role==='scene'||role==='speech');
 });
}
function sheetAddress(sheet,r,c){return reviewColumn((sheet.start_col||1)+c)+((sheet.start_row||1)+r)}
function sheetExtent(sheet,editing,focus){
 const {rows,layout={}}=sheet,capacity=Math.max(0,...rows.map(row=>row.length));
 if(editing)return [rows.length,capacity];
 let height=1,width=1;
 rows.forEach((row,r)=>row.forEach((value,c)=>{if(value.trim()){height=Math.max(r+1,height);width=Math.max(c+1,width)}}));
 for(const [r,c,h,w] of layout.merges||[]){
   if(rows[r]?.[c]?.trim()){height=Math.max(height,r+h);width=Math.max(width,c+w)}
 }
 if(focus){
   const m=/^([A-Z]+)([0-9]+)$/.exec(focus);
   if(m){width=Math.max(width,[...m[1]].reduce((n,ch)=>n*26+ch.charCodeAt(0)-64,0)-(sheet.start_col||1)+1);height=Math.max(height,Number(m[2])-(sheet.start_row||1)+1)}
 }
 return [Math.min(rows.length,height),Math.min(capacity,width)];
}
function sheetSpans(sheet,height,width,header,editing){
 const spans=new Map(),covered=new Set();
 let merges=sheet.layout?.merges||[];
 if(!editing&&!merges.length&&!sheet.layout?.widths&&!sheet.layout?.heights&&header>0&&width>1){
   merges=[];
   const first=sheet.rows.findIndex(row=>row.some(value=>value.trim()));
   sheet.rows.slice(0,header).forEach((row,r)=>{
     const cols=row.flatMap((v,c)=>v.trim()?[c]:[]);
     if(cols[0]!==0)return;
     if(cols.length===1&&(r===first||r===header-1))merges.push([r,0,1,width]);
     else if(cols.length<=2&&(!cols[1]||cols[1]===1)&&width>2)merges.push([r,1,1,width-1]);
   });
 }
 for(const [r,c,h,w] of merges){
   if(![r,c,h,w].every(Number.isInteger)||h<1||w<1||r<0||c<0||r>=height||c>=width)continue;
   const rh=Math.min(h,height-r),cw=Math.min(w,width-c);
   if(rh*cw===1)continue;
   // A corrupt merge should never conceal an occupied cell or an overlapping span.
   const keys=[];
   let valid=true;
   for(let y=r;y<r+rh&&valid;y++)for(let x=c;x<c+cw;x++){
     const k=y+','+x;
     if(covered.has(k)||spans.has(k)||(y!==r||x!==c)&&sheet.rows[y]?.[x]?.trim()){valid=false;break}
     if(y!==r||x!==c)keys.push(k);
   }
   if(valid){spans.set(r+','+c,[rh,cw]);keys.forEach(k=>covered.add(k))}
 }
 return {spans,covered};
}
function sheetWidth(sheet,c,header){
 const fromSource=Number(sheet.layout?.widths?.[c]);
 if(fromSource>0&&Number.isFinite(fromSource))return Math.round(Math.max(38,Math.min(1500,fromSource)));
 if(header>=0){
   const widths={shot:78,framing:80,scene:238,speech:340,time:82,overlay:172,ref:148,note:170};
   const role=shotRole(sheet.rows[header][c]);
   if(role)return widths[role];
 }
 const longest=Math.max(0,...sheet.rows.map(row=>Math.min(24,(row[c]||'').trim().length)));
 return Math.max(96,Math.min(270,36+longest*12));
}
function sheetStyleAttributes(style={}){
 const hex=v=>typeof v==='string'&&/^#[a-f\d]{6}$/i.test(v);
 return [hex(style.bg)?` data-bg="${style.bg}"`:'',hex(style.color)?` data-fg="${style.color}"`:'',
   style.bold===true?' data-bold':'',style.strike===true?' data-strike':'',
   ['left','center','right'].includes(style.align)?` data-align="${style.align}"`:'',
   ['top','middle','bottom'].includes(style.valign)?` data-valign="${style.valign}"`:''].join('');
}
function sheetCellText(value,style){
 if(!Array.isArray(style?.runs)||style.runs.map(run=>run.text).join('')!==value)return esc(value)||'&nbsp;';
 return style.runs.map(run=>`<span${sheetStyleAttributes(run)}>${esc(run.text)}</span>`).join('');
}
function reviewTable(sheet,index=0,editing=false,focus=''){
 const {rows,layout={}}=sheet,header=shotHeader(rows),[height,width]=sheetExtent(sheet,editing,focus);
 const widths=Array.from({length:width},(_,c)=>sheetWidth(sheet,c,header));
 const {spans,covered}=sheetSpans(sheet,height,width,header,editing);
 const startRow=sheet.start_row||1,startCol=sheet.start_col||1;
 const grid=rows.slice(0,height).map((row,r)=>{
   const rowHeight=Math.min(1000,Number(layout.heights?.[r]));
   const cells=Array.from({length:width},(_,c)=>{
     const k=r+','+c;if(covered.has(k))return '';
     const value=row[c]||'',at=sheetAddress(sheet,r,c),style=layout.cells?.[k];
     const [rh,cw]=spans.get(k)||[1,1];
     const banner=c===0&&cw===width&&cw>1;
     const cls=banner?'sheet-banner':header===r?'sheet-field-heading':header>r&&c===0?'sheet-meta-label':'';
     return `<td class="${cls}" data-cell="${at}" data-r="${r+startRow}" data-c="${c+startCol}" title="${at}"${rh>1?` rowspan="${rh}"`:''}${cw>1?` colspan="${cw}"`:''}${sheetStyleAttributes(style)}>${editing?`<textarea class="review-cell note-field" data-sheet="${index}" data-row="${r}" data-col="${c}" aria-label="${esc(sheet.name||'工作表')} ${at}" spellcheck="false">${esc(value)}</textarea>`:sheetCellText(value,style)}</td>`;
   }).join('');
   return `<tr${rowHeight>0?` height="${Math.round(rowHeight)}"`:''}><th scope="row">${startRow+r}</th>${cells}</tr>`;
 }).join('');
 const name=esc(sheet.name||'工作表');
 return `<workbench-sheet class="sheet-workbook"><header class="sheet-workbook-bar"><span>${name}</span><small>${sheetAddress(sheet,0,0)}:${sheetAddress(sheet,height-1,width-1)}</small>${editing?'':'<button type="button" class="sheet-expand" data-sheet-expand aria-label="展开原表，大窗口查看">展开原表 ↗</button>'}</header>
   <div class="sheet-viewport" tabindex="0" role="region" aria-label="${name}，可横向滚动"><table class="sheet-grid" width="${42+widths.reduce((a,b)=>a+b,0)}" aria-label="${name}"><colgroup><col width="42">${widths.map(w=>`<col width="${w}">`).join('')}</colgroup><thead><tr><th aria-label="行号"></th>${widths.map((_,c)=>`<th scope="col">${reviewColumn(startCol+c)}</th>`).join('')}</tr></thead><tbody>${grid}</tbody></table></div></workbench-sheet>`;
}
// Apply validated source colors as DOM style properties. The workspace CSP excludes inline style markup.
if(typeof customElements!=='undefined'&&!customElements.get('workbench-sheet'))customElements.define('workbench-sheet',class extends HTMLElement{
 connectedCallback(){
   for(const node of this.querySelectorAll('[data-bg],[data-fg]')){
     if(node.dataset.bg)node.style.backgroundColor=node.dataset.bg;
     if(node.dataset.fg)node.style.color=node.dataset.fg;
   }
 }
});
function reviewSheetView(sheet,index=0,editing=false){
 const rows=sheet.rows,header=shotHeader(rows);
 if(editing||header<0)return reviewTable(sheet,index,editing,reviewState.sheetFocus);
 const heads=rows[header],mode=reviewState.sheetView||'table';
 const filled=rows.map((row,i)=>({row,i})).filter(({row,i})=>i>header&&row.some(value=>value.trim()));
 const controls=`<div class="sheet-reading-toolbar"><span>${filled.length} 个镜头</span><div role="group" aria-label="表格显示方式">${[['table','原表'],['reading','分镜阅读']].map(([view,label])=>button(label,'sheet-display',mode===view?'selected':'',`data-view="${view}" aria-pressed="${mode===view}"`)).join('')}</div></div>`;
 if(mode==='table')return controls+reviewTable(sheet,index,false,reviewState.sheetFocus);
 const cell=(value,r,c)=>`<div class="sheet-reading-field"><dt>${esc(heads[c]?.trim()||reviewColumn((sheet.start_col||1)+c)+' 列')}</dt><dd data-cell="${sheetAddress(sheet,r,c)}">${esc(value)}</dd></div>`;
 const metadata=rows.slice(0,header).flatMap((row,r)=>{
   const nonempty=row.map((value,c)=>({value,c})).filter(x=>x.value.trim());
   if(!nonempty.length)return [];
   return `<div>${nonempty.map((v,i)=>`<${i?'span':'b'} data-cell="${sheetAddress(sheet,r,v.c)}">${esc(v.value)}</${i?'span':'b'}>`).join('')}</div>`;
 }).join('');
 const segments=filled.map(({row,i},n)=>{
   const facts=[],scene=[],speech=[],extra=[];
   let shotLabel=`<strong>镜头 ${String(n+1).padStart(2,'0')}</strong>`;
   row.forEach((value,c)=>{
     if(!value.trim())return;
     const role=shotRole(heads[c]),title=esc(heads[c]||'');
     if(role==='shot')shotLabel=`<strong data-cell="${sheetAddress(sheet,i,c)}">镜头 ${esc(value)}</strong>`;
     else if(role==='time'||role==='framing')facts.push(`<span title="${title}" data-cell="${sheetAddress(sheet,i,c)}">${esc(value)}</span>`);
     else if(role==='scene')scene.push(cell(value,i,c));
     else if(role==='speech')speech.push(cell(value,i,c));
     else extra.push(cell(value,i,c));
   });
   return `<section class="sheet-reading-segment"><header>${shotLabel}${facts.join('')}<small>第 ${(sheet.start_row||1)+i} 行</small></header><dl class="shot-main">${scene.join('')}${speech.join('')}</dl>${extra.length?`<dl class="shot-aside">${extra.join('')}</dl>`:''}</section>`;
 }).join('');
 return controls+`<div class="sheet-reading">${metadata?`<details class="sheet-reading-metadata"><summary>基本资料与原表附注</summary>${metadata}</details>`:''}${segments}</div>`;
}
document.addEventListener('click',e=>{
 const expand=e.target.closest('[data-sheet-expand]');
 if(expand){
   const origin=expand.closest('.sheet-workbook'),viewport=origin.querySelector('.sheet-viewport');
   const dialog=document.createElement('dialog'),sheet=origin.cloneNode(true);
   const close=sheet.querySelector('[data-sheet-expand]');close.removeAttribute('data-sheet-expand');close.textContent='收起';close.setAttribute('aria-label','收起原表');
   dialog.className='sheet-expanded';dialog.setAttribute('aria-label','展开原表');dialog.append(sheet);document.body.append(dialog);
   close.addEventListener('click',()=>dialog.close());
   dialog.addEventListener('keydown',event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();dialog.close()}});
   dialog.addEventListener('close',()=>{dialog.remove();expand.focus({preventScroll:true})},{once:true});
   dialog.showModal();
   sheet.querySelector('.sheet-viewport').scrollTo(viewport.scrollLeft,viewport.scrollTop);
   return;
 }
 const el=e.target.closest('[data-action="sheet-display"]');if(!el||reviewState.editing)return;
 reviewState.sheetView=el.dataset.view==='table'?'table':'reading';
 const body=document.querySelector('#editor-body');
 if(body){
   body.innerHTML=reviewDocument();
   body.querySelector('[data-action="sheet-display"][aria-pressed="true"]')?.focus({preventScroll:true});
 }
});
// End spreadsheet reading view.
function reviewRichText(text,citationSlots=null){
 const inline=value=>esc(value).split(/(`[^`\n]+`)/).map(part=>part.startsWith('`')&&part.endsWith('`')&&part.length>1
  ?'<code>'+part.slice(1,-1)+'</code>':part.replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>')).join('');
 const blocks=[],lines=String(text||'').split(/\r?\n/);
 let paragraph=[],list='',code=null;
 function endParagraph(){if(paragraph.length){blocks.push('<p>'+inline(paragraph.join('\n'))+'</p>');paragraph=[]}}
 function endList(){if(list){blocks.push('</'+list+'>');list=''}}
 for(let index=0;index<lines.length;index++){
  const line=lines[index];
  if(/^\s*```/.test(line)){
   endParagraph();endList();
   if(code===null)code=[];
   else{blocks.push('<pre><code>'+esc(code.join('\n'))+'</code></pre>');code=null}
   continue;
  }
  if(code!==null){code.push(line);continue}
  if(!line.trim()){endParagraph();endList();continue}
  const heading=line.match(/^#{1,4}\s+(.+)/);
  if(heading){endParagraph();endList();blocks.push('<h4>'+inline(heading[1])+'</h4>');continue}
  const item=line.match(/^\s*(?:[-*+] |(\d{1,4})[.)、](?:\s+|(?=【)))(.+)$/);
  if(item){
   endParagraph();
   const type=item[1]?'ol':'ul';
   if(list!==type){endList();list=type;blocks.push('<'+type+'>')}
   const slot=item[1]&&citationSlots?.get(index);
   const continuation=slot?lines.slice(index+1,index+slot.lines):[];
   const text=inline([item[2],...continuation].join('\n')).replace(/\n/g,'<br>');
   blocks.push('<li'+(item[1]?' value="'+Number(item[1])+'"':'')+'>'+text+
    (slot?`<!--review-citation-${index}-->`:'')+'</li>');
   index+=continuation.length;
   continue;
  }
  endList();paragraph.push(line);
 }
 if(code!==null)blocks.push('<pre><code>'+esc(code.join('\n'))+'</code></pre>');
 endParagraph();endList();return blocks.join('');
}
function reviewOriginalUrl(source){
 if(source?.kind==='feishu'&&source.sheet_id&&source.url)return source.url.split(/[?#]/,1)[0]+'?sheet='+encodeURIComponent(source.sheet_id);
 return source?.url||'';
}
function reviewSource(source){
 if(!source)return `<div class="review-source">${icon('file')}<div><b>本地稿件</b><small>当前已保存版本 · 原稿与历史记录均保留</small></div></div>`;
 return `<div class="review-source">${icon(source.kind==='feishu'?'link':'file')}<div><b>${source.kind==='feishu'?'飞书 · ':source.kind==='file'?'文件 · ':'粘贴稿件'}${esc(source.name||'')}</b><small>${source.imported_at?'读取于 '+fmt(source.imported_at)+' · ':''}${source.range?esc(source.range):'当前已保存版本'}</small></div>${source.url?`<a class="review-text-link" href="${esc(reviewOriginalUrl(source))}" target="_blank" rel="noreferrer">${source.sheet_id?'飞书原表':'查看原文'} ${icon('arrow')}</a>`:''}</div>`;
}
function reviewManuscriptSource(){return (typeof workflowSource==='function'?workflowSource():null)||currentPackage().source}
function reviewManuscriptTools(){
 const source=reviewManuscriptSource(),media=reviewMedia(),pictures=media.filter(item=>['cover','image'].includes(item.kind)).length;
 const kind=source?.kind==='feishu'?'飞书':currentPackage().sheets?.length?'表格':/\.docx?$/i.test(source?.name||'')?'Word':'文稿';
 const original=source?.file_id?`<a class="review-original-link" href="/api/review/file/${encodeURIComponent(source.file_id)}" download title="下载留存原件">原件 ${icon('download')}</a>`:source?.url?`<a class="review-original-link" href="${esc(reviewOriginalUrl(source))}" target="_blank" rel="noreferrer" title="在飞书查看原文">${source.sheet_id?'飞书原表':'原文'} ↗</a>`:'';
 return `<div class="review-manuscript-tools" aria-label="稿件工具"><span class="review-manuscript-kind">${kind}${pictures?` · ${pictures} 张配图`:''}${media.some(item=>item.kind==='video')?' · 视频':''}${media.some(item=>item.kind==='audio')?' · 音轨':''}</span><div class="review-document-actions">${original}${button('资料与要求','review-manuscript-info','ghost')}<details class="review-add-media"><summary>${icon('plus')}添加素材</summary><div class="review-media-popover">${mediaUploadControls()}</div></details></div></div>`;
}
function reviewManuscriptInfo(){
 const source=reviewManuscriptSource(),context=typeof handoffContext==='function'?handoffContext().replace('<details class="handoff-context">','<details class="handoff-context" open>'):`<h3>项目要求</h3><p class="pre-wrap">${esc(projectBriefSummary(detail.project)||'尚未填写项目要求')}</p>`;
 let warning=source?.warning||'';
 if(/\.xlsx$/i.test(source?.name||'')&&source.xlsx_scope!=='visible-cells')warning+=' 旧版导入的表格可能含隐藏工作表、隐藏行列或原始数值。可下载原件，用“手动导入新版”重新核对审稿范围和显示值。';
 if(source?.kind==='file'&&reviewMedia().some(item=>item.embedded)){
  // Retain formula, formatting and comment limitations from the original import.
  warning=warning.replace('未读取内嵌图片、','未读取').replace('图片及原始排版','原始排版').replace(/原件中有\s*\d+\s*张内嵌图片[^。]*。?/g,'').trim();
  warning+=' 当前可查看 '+reviewMedia().filter(item=>item.embedded).length+' 张内嵌配图，原始排版请下载原件查看。';
 }
 const model=typeof currentReviewModel==='function'?currentReviewModel():S.settings;
 showModal('资料与要求',`<div class="review-manuscript-info"><section><h3>稿件来源</h3>${reviewSource(source)}${warning?`<p class="field-help pre-wrap">${esc(warning)}</p>`:''}</section><section>${context}</section>${typeof styleManuscriptInfo==='function'?styleManuscriptInfo():''}<section><h3>图片审阅</h3><p>${model.vision_enabled?'识图已开启':'图片输入已关闭'} · 当前 ${reviewMedia().filter(item=>['cover','image'].includes(item.kind)).length} 张配图</p><p class="field-help">实际发送的图片及审核范围，请查看对应审稿回复下的「本次依据」。</p></section></div>`,'',false);
}
function reviewProseImages(text,renderLine=esc){
 const pictures=reviewPictures(),used=new Set();
 let offset=0;
 const html=String(text||'').split('\n').map(rawLine=>{
  const start=offset,line=rawLine.replace(/\r$/,'');offset+=rawLine.length+1;
  const index=pictures.findIndex(item=>!used.has(item.id)&&item.metadata?.placeholder&&item.metadata.placeholder===line.trim());
  if(index<0)return renderLine(line,start);
  const item=pictures[index];used.add(item.id);
  return `<section class="review-inline-images" aria-label="正文配图">${mediaPicture(item,index)}</section>`;
 }).join('\n');
 return {html,used};
}
function reviewPictureGap(){
 const source=currentPackage().source;
 if(source?.image_status!=='partial')return '';
 const missing=source.image_missing?`飞书原文第 ${esc(source.image_missing)} 张图未读取。`:'飞书原文的配图未完整读取。';
 return `<p class="review-picture-gap">${missing}对话里的配图编号以此稿显示的编号为准。</p>`;
}
function reviewAskPicture(number,version){
 if(version!==detail.current_version_id||!reviewPictures()[number-1])throw new Error('稿件已更新，请从当前版本选择图片。');
 const input=$('#review-message');
 if(!input)return;
 if(typeof setReviewLayout==='function')setReviewLayout('chat');
 const current=detail.versions.find(v=>v.id===version);
 const mention=`【V${current.number} 配图 ${number}】`;
 if(!input.value.includes(mention)){
  const position=input.selectionStart??input.value.length;
  if(input.value.length+mention.length>input.maxLength)throw new Error('当前输入已达到字数上限。');
  input.setRangeText(mention,position,position,'end');
  setReviewDraftText(detail.id,input.value);
 }
 input.focus();
 input.scrollIntoView({block:'nearest'});
}
function reviewCitationDetails(citations,run){
 if(!citations?.length)return '';
 const version=run?.snapshot?.version;
 const available=version?.id&&!run.snapshot.context_erased&&!run.snapshot.legacy_private_reply;
 const action=version?.id===detail?.current_version_id?'定位原稿':`查看当时版本 · V${version?.number??'?'}`;
 return `<details class="review-citations"><summary>查看依据</summary><div class="review-citation-list">${citations.map(ref=>{
  const quote=esc(ref.quote);
  const link=available&&ref.category==='稿件原句'&&ref.source_id?button(`<span>${quote}</span><small>${esc(action)} ↗</small>`,
   'review-locate-citation','review-citation-link',`data-id="${esc(run.id)}" data-source="${esc(ref.source_id)}" data-quote="${esc(encodeURIComponent(ref.quote))}"`):quote;
  return `<figure><figcaption><span>${esc(ref.category)}</span> ${esc(ref.label)}</figcaption><blockquote>${link}</blockquote></figure>`;
 }).join('')}</div></details>`;
}
function reviewItemCitationDetails(item,run){
 const citations=[];
 for(const [category,field] of [['引用依据','verified_basis'],['参考案例','verified_cases'],['稿件原句','verified_evidence']]){
  for(const ref of item[field]||[]){
   if(ref?.quote?.trim())citations.push({...ref,category:ref.source_id?.startsWith('image:')?'图片观察':category});
  }
 }
 return reviewCitationDetails(citations,run);
}
function reviewAnswerText(answer,run){
 const slots=new Map((run.review_citations||[]).map(slot=>[slot.line,slot]));
 const html=reviewRichText(answer,slots);
 const withCitations=output=>output.replace(/<!--review-citation-(\d+)-->/g,(_,index)=>reviewCitationDetails(slots.get(Number(index))?.citations,run));
 if(run.snapshot.version.id!==detail.current_version_id)return withCitations(html);
 const pictures=reviewPictures(),version=run.snapshot.version.number,mentioned=new Set();
 const numerals='零一二三四五六七八九';
 const linked=html.replace(/(?:V(\d+)\s*)?(?:配?图\s*(\d+)|第\s*(\d+|[一二三四五六七八九十])\s*张图)(?!\d)/gi,(label,mentionedVersion,picture,ordinal)=>{
  const number=Number(picture||ordinal)||(ordinal==='十'?10:numerals.indexOf(ordinal));
  if(number<1||number>pictures.length||(mentionedVersion&&Number(mentionedVersion)!==version))return label;
  mentioned.add(number);
  return button(label,'review-locate-picture','picture-reference',`data-value="${number}" data-version="${esc(run.snapshot.version.id)}" aria-label="查看配图 ${number}"`);
 });
 if(!mentioned.size)return withCitations(linked);
 const previews=[...mentioned].slice(0,4).map(number=>{
  const url=mediaImageUrl(pictures[number-1]);
  return button(`<img loading="lazy" src="${esc(url)}" alt=""><span>图 ${number}</span>`,'review-locate-picture','studio-photo',`data-value="${number}" data-version="${esc(run.snapshot.version.id)}" aria-label="在原稿中查看图 ${number}"`);
 });
 return withCitations(linked)+`<div class="studio-photos" aria-label="回答提及的配图">${previews.join('')}</div>`;
}
async function reviewLocatePicture(number,version){
 if(version!==detail.current_version_id)return;
 if(typeof chatWide!=='undefined'&&chatWide)setReviewLayout('split');
 if(ui.editorTab!=='edit'){requireSaved();ui.editorTab='edit';await render()}
 if(detail?.current_version_id!==version)return;
 const target=$(`.review-document [data-review-picture="${number}"]`);
 if(!target)return;
 target.querySelector('a')?.focus({preventScroll:true});
 target.scrollIntoView({block:'center'});
}
function reviewCitationTarget(source,pkg,version,quote){
 if(source?.source_type!=='manuscript'||source.kind!=='material'||source.version_id!==version||
    source.review_version_id!==version||!quote.trim()||!source.text?.includes(quote))return null;
 const cell=/^note_package\.sheets\[(\d+)\]\.rows\[(\d+)\]\[(\d+)\]$/.exec(source.source_path);
 if(cell){
  const [sheet,row,col]=cell.slice(1).map(Number),grid=pkg.sheets?.[sheet];
  if(!grid?.rows[row]?.[col]?.includes(quote))return null;
  return {sheet,row,col,cell:sheetAddress(grid,row,col)};
 }
 if(pkg.sheets?.length)return null;
 const field=/^note_package\.(body|publish_title|cover_text|transcript|subtitles|visual_notes|tags\[\d+\])$/.exec(source.source_path)?.[1];
 if(!field)return null;
 const tag=/^tags\[(\d+)\]$/.exec(field)?.[1];
 const text=reviewCitationField(pkg,field);
 const start=text.indexOf(quote);
 if(start<0||start!==text.lastIndexOf(quote))return null;
 return {field,fields:field==='body'?['body','publish_title','metadata','tags']:[tag===undefined?field:'tags']};
}
function reviewCitationField(pkg,field){
 const tag=/^tags\[(\d+)\]$/.exec(field)?.[1];
 return String((tag===undefined?pkg[field]:pkg.tags?.[Number(tag)])??'');
}
function reviewCitationSlices(root,quote){
 const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT,{
  acceptNode:node=>node.parentElement?.closest('.inline-feishu-comment,.inline-comment-marker,.review-inline-images,[hidden]')
   ?NodeFilter.FILTER_REJECT:NodeFilter.FILTER_ACCEPT
 });
 const nodes=[];
 while(walker.nextNode())nodes.push(walker.currentNode);
 const text=nodes.map(node=>node.data).join(''),start=text.indexOf(quote);
 if(start<0||start!==text.lastIndexOf(quote))return [];
 let offset=0;
 return nodes.flatMap(node=>{
  const from=Math.max(0,start-offset),to=Math.min(node.length,start+quote.length-offset);
  offset+=node.length;
  return from<to?[{node,from,to}]:[];
 });
}
let reviewCitationRequest=0;
async function reviewLocateCitation(el){
 const script=detail.id,activeVersion=detail.current_version_id,request=++reviewCitationRequest;
 const openedModal=$('#modal-form');
 const {id,source:sourceId,quote:encoded}=el.dataset,quote=decodeURIComponent(encoded);
 const current=()=>detail?.id===script&&detail.current_version_id===activeVersion&&route().id===script&&request===reviewCitationRequest;
 const run=detail.runs.find(item=>item.id===id);
 if(!run||run.snapshot.context_erased||run.snapshot.legacy_private_reply)return;
 const version=run.snapshot.version.id,historical=version!==activeVersion;
 if(!historical)requireSaved();
 if(!await loadReviewRun(id)||!current()||openedModal!==$('#modal-form'))return;
 const full=detail.runs.find(item=>item.id===id);
 if(full?.snapshot.version.id!==version||full.snapshot.context_erased||full.snapshot.legacy_private_reply)return;
 let sources;
 try{sources=JSON.parse(full?.steps.find(step=>step.stage==='审稿依据目录')?.content)}catch{}
 const source=Array.isArray(sources)?sources.find(entry=>entry?.id===sourceId):null;
 if(historical){
  showReviewCitationVersion(full,source,quote);
  return;
 }
 const location=reviewCitationTarget(source,currentPackage(),version,quote);
 const miss='这条引用的位置暂时无法唯一确认，可以在原稿中手动核对。';
 if(!location){toast(miss);return}
 requireSaved();
 const modal=el.closest('#modal-form');
 if(modal?.isConnected)closeModal(true);
 if(typeof chatWide!=='undefined'&&chatWide)setReviewLayout('split');
 if(ui.editorTab!=='edit'||reviewState.editing||
    location.cell&&(reviewState.sheet!==location.sheet||reviewState.sheetView!=='table')){
  ui.editorTab='edit';
  reviewState.editing=false;
  if(location.cell){
   reviewState.sheet=location.sheet;
   reviewState.sheetView='table';
   reviewState.sheetFocus=location.cell;
  }
  await render();
  if(location.cell)reviewState.sheetFocus='';
  if(!current())return;
  const reopened=$$('[data-action="review-locate-citation"]').find(button=>
   button.dataset.id===id&&button.dataset.source===sourceId&&button.dataset.quote===encoded);
  if(reopened)reopened.closest('details').open=true;
 }
 if(!highlightReviewCitation($('.review-document'),location,quote))toast(miss);
}

function highlightReviewCitation(documentPane,location,quote,focus=true){
 if(!documentPane||!location)return false;
 for(const mark of $$('mark.review-citation-highlight',documentPane))mark.replaceWith(...mark.childNodes);
 for(const cell of $$('.review-citation-cell',documentPane))cell.classList.remove('review-citation-cell');
 const excerpt=quote.replace(/\r\n?/g,'\n');
 let target=location.cell?$(`[data-cell="${location.cell}"]`,documentPane):null;
 let pieces=[];
 for(const field of location.fields||[]){
  const root=$(`[data-review-source-field="${field}"]`,documentPane);
  if(root&&(pieces=reviewCitationSlices(root,excerpt)).length)break;
 }
 if(target){
  target.classList.add('review-citation-cell');
  pieces=reviewCitationSlices(target,excerpt);
 }
 for(const {node,from,to} of pieces){
  if(to<node.length)node.splitText(to);
  const quoted=from?node.splitText(from):node;
  const mark=document.createElement('mark');
  mark.className='review-citation-highlight';
  quoted.replaceWith(mark);
  mark.append(quoted);
  target??=mark;
 }
 if(!target)return false;
 const section=target.closest('details');
 if(section)section.open=true;
 if(focus){target.tabIndex=-1;target.focus({preventScroll:true})}
 target.scrollIntoView({block:'center',inline:'nearest'});
 return true;
}

function reviewCitationPassage(before,after,quote){
 const normalized=text=>text.replace(/\r\n?/g,'\n');
 const oldText=normalized(before),excerpt=normalized(quote);
 const frozen=oldText.split('\n'),current=normalized(after).split('\n');
 const start=oldText.slice(0,oldText.indexOf(excerpt)).split('\n').length-1;
 const end=start+excerpt.split('\n').length;
 const oldLines=frozen.slice(start,end),original=oldLines.join('\n');
 const equivalent=(a,b)=>a?.trim()===b?.trim();
 const match=current.flatMap((_,index)=>oldLines.every((line,i)=>equivalent(line,current[index+i]))?[index]:[]);
 if(match.length===1)return {before:original,after:current.slice(match[0],match[0]+end-start).join('\n')};
 // Match a rewrite only when its adjacent unchanged lines delimit a unique passage.
 const left=frozen.slice(0,start).findLast(line=>line.trim()),right=frozen.slice(end).find(line=>line.trim());
 const unique=(list,value)=>list.findIndex(line=>equivalent(line,value))===list.findLastIndex(line=>equivalent(line,value));
 if(!left||!right||!unique(frozen,left)||!unique(frozen,right)||!unique(current,left)||!unique(current,right))return {before:original};
 const from=current.findIndex(line=>equivalent(line,left)),to=current.findIndex(line=>equivalent(line,right));
 if(from<0||to<=from||match.length>1)return {before:original};
 const interval=current.slice(from+1,to).filter(line=>line.trim());
 if(interval.length>Math.max(1,oldLines.filter(line=>line.trim()).length))return {before:original};
 return {before:original,after:interval.join('\n')};
}

function reviewCitationCells(frozen,current,location){
 const beforeSheet=frozen.sheets[location.sheet],original=beforeSheet.rows[location.row][location.col];
 const afterSheets=(current?.sheets||[]).filter(sheet=>sheet.name===beforeSheet.name);
 const base={before:original,beforeLocation:beforeSheet.name+' · '+location.cell};
 if(afterSheets.length!==1||(frozen.source?.sheet_id&&current.source?.sheet_id&&frozen.source.sheet_id!==current.source.sheet_id))return base;
 const [afterSheet]=afterSheets;
 const beforeHeader=beforeSheet.rows[shotHeader(beforeSheet.rows)],afterHeader=afterSheet.rows[shotHeader(afterSheet.rows)];
 const columnAfter=column=>{
  const label=beforeHeader?.[column]?.trim();
  if(label){
   const matches=afterHeader?.flatMap((value,index)=>value.trim()===label?[index]:[])||[];
   return matches.length===1&&beforeHeader.filter(value=>value.trim()===label).length===1?matches[0]:-1;
  }
  const index=(beforeSheet.start_col||1)+column-(afterSheet.start_col||1);
  return index>=0&&!afterHeader?.[index]?.trim()?index:-1;
 };
 const column=columnAfter(location.col);
 if(column<0||!afterSheet.rows.some(row=>column<row.length))return base;
 const rowMatches=new Set();
 for(const [index,value] of beforeSheet.rows[location.row].entries()){
  const length=value.trim().length;
  if(!length||(length<4&&shotRole(beforeHeader?.[index])!=='shot'))continue;
  const nextColumn=columnAfter(index);
  if(nextColumn<0||beforeSheet.rows.filter(row=>row[index]===value).length!==1)continue;
  const matches=afterSheet.rows.flatMap((row,position)=>row[nextColumn]===value?[position]:[]);
  if(matches.length===1)rowMatches.add(matches[0]);
 }
 if(rowMatches.size!==1)return base;
 const [row]=rowMatches;
 return {...base,after:afterSheet.rows[row][column]??'',afterLocation:afterSheet.name+' · '+sheetAddress(afterSheet,row,column)};
}

function reviewCitationComparison(frozen,current,location,quote){
 if(!location)return {before:quote};
 if(location.cell)return reviewCitationCells(frozen,current,location);
 const before=reviewCitationField(frozen,location.field);
 if(!current||current.sheets?.length)return {before};
 if(location.field==='body')return reviewCitationPassage(before,reviewCitationField(current,'body'),quote);
 if(location.field.startsWith('tags[')){
  const tag=(current.tags||[]).filter(value=>value===before);
  return tag.length===1?{before,after:tag[0]}:{before};
 }
 return {before,after:reviewCitationField(current,location.field)};
}

function reviewCitationComparisonView(pair,quote,older,current){
 const text=value=>{
  const content=value.replace(/\r\n?/g,'\n'),excerpt=quote.replace(/\r\n?/g,'\n'),at=content.indexOf(excerpt);
  return at>=0&&at===content.lastIndexOf(excerpt)
   ?esc(content.slice(0,at))+`<mark>${esc(excerpt)}</mark>`+esc(content.slice(at+excerpt.length))
   :esc(content);
 };
 const status=pair.after===undefined?'位置待核对':!pair.after.trim()?'对应处为空':pair.before===pair.after?'文字相同':'文字已有变化';
 const article=(label,version,position,value)=>`<article><header><h3>${label}</h3><span>V${esc(version??'?')}</span></header>
  ${position?`<small>${esc(position)}</small>`:''}
  ${value===undefined?'<p class="field-help">暂未能确认对应位置，可展开当时原稿核对。</p>':
    value.trim()?`<blockquote>${text(value)}</blockquote>`:'<p class="field-help">这里目前没有文字。</p>'}</article>`;
 return `<div class="review-citation-comparison"><p class="review-citation-comparison-status">${status}</p>
  <div class="review-citation-comparison-columns">${article('审稿时',older,pair.beforeLocation,pair.before)}
  ${article('当前已保存稿',current,pair.afterLocation,pair.after)}</div></div>`;
}

function showReviewCitationVersion(run,source,quote){
 const version=run.snapshot.version;
 const pkg=version.package||detail.versions.find(item=>item.id===version.id)?.package;
 const target=pkg?reviewCitationTarget(source,pkg,version.id,quote):null;
 const latest=detail.versions.find(item=>item.id===detail.current_version_id);
 const compare=reviewCitationComparison(pkg,latest?.package,target,quote);
 const title=run.snapshot.script?.title||detail.title;
 const selectedSheet=target?.cell?pkg.sheets[target.sheet]:null;
 const sheets=pkg?.sheets||[];
 let manuscript='';
 if(selectedSheet)manuscript=reviewTable(selectedSheet,target.sheet,false,target.cell);
 else if(sheets.length)manuscript=sheets.map((sheet,index)=>
  `<details class="review-citation-version-sheet"><summary>${esc(sheet.name)}</summary>${reviewTable(sheet,index)}</details>`).join('');
 else if(pkg){
  const view=noteDocumentProjection(pkg,title);
  manuscript=reviewManuscriptProse(pkg,view,`<div data-review-source-field="body">${esc(view.body)}</div>`);
 }
 showModal(`审稿时的原稿 · V${version.number}`,`<p class="field-help review-citation-version-meta">${esc(title)}</p>
  ${reviewCitationComparisonView(compare,quote,version.number,latest?.number)}
  ${manuscript?`<details class="review-citation-full"><summary>展开当时原稿</summary>
    <section class="review-citation-version" aria-label="当时版本">${manuscript}</section></details>`:''}`,'',true,'review-citation-version');
 const pane=$('#modal-form .review-citation-version');
 const full=pane?.closest('details');
 full?.addEventListener('toggle',()=>{if(full.open)highlightReviewCitation(pane,target,quote,false)},{once:true});
}

function reviewManuscriptProse(pkg,view,body,hideTitle=''){
 const field=(name,value)=>`<p data-review-source-field="${name}">${esc(value)}</p>`;
 const extra=(name,label,value)=>value?`<details><summary>${label}</summary>${field(name,value)}</details>`:'';
 return `<article class="review-prose">${view.title&&view.title.trim()!==hideTitle.trim()?'<h2 data-review-source-field="publish_title">'+esc(view.title)+'</h2>':''}
 ${body}${pkg.cover_text?'<h3>封面文字</h3>'+field('cover_text',pkg.cover_text):''}
 ${view.tags?.length?`<p class="review-tags" data-review-source-field="tags">${view.tags.map(tag=>'#'+esc(tag)).join(' ')}</p>`:''}
 ${extra('metadata','原稿附注',view.metadata)}${extra('transcript','口播原文',pkg.transcript)}
 ${extra('subtitles','字幕',pkg.subtitles)}${extra('visual_notes','画面说明',pkg.visual_notes)}</article>`;
}
function reviewDocument(){
 const p=currentPackage(),sheets=p.sheets||[],view=noteDocumentProjection(p,detail.title);
 if(reviewState.editing&&!sheets.length)return `<div class="review-document">${ReviewBase.editorBody()}${mediaGallery()}</div>`;
 const inline=typeof workflowInlineComments==='function'?workflowInlineComments(p,view.body):null;
 const sheet=Math.min(reviewState.sheet,Math.max(0,sheets.length-1)),prose=reviewProseImages(view.body,inline?.renderLine);
 const body=`<div data-review-source-field="body">${prose.html}</div>`;
 const text=inline?`<div id="inline-feishu-comments" data-review-read="${esc(inline.read.id)}">${inline.index()}${body}${inline.remaining()}</div>`:body;
 reviewState.sheet=sheet;
 return `<div class="review-document">${reviewState.editing?saveExperienceOption():''}${reviewManuscriptTools()}${sheets.length?`${sheets.length>1?`<div class="review-sheet-picker"><label for="review-sheet">工作表</label><select id="review-sheet">${sheets.map((s,i)=>`<option value="${i}" ${i===sheet?'selected':''}>${esc(s.name)}</option>`).join('')}</select><span>${sheets.length} 个工作表均纳入审核</span></div>`:''}${reviewSheetView(sheets[sheet],sheet,reviewState.editing)}`:reviewManuscriptProse(p,view,text,detail.title)}
 ${reviewPictureGap()}${mediaGallery(sheets.length?new Set():prose.used)}
 ${reviewState.editing?`<div class="review-save-row"><span id="save-state">正在编辑表格</span><input id="edit-note" placeholder="本次修改原因" aria-label="修改原因">${button('保存新版本','review-save','primary')}</div>`:''}

 </div>`;
}
editorBody=()=>ui.editorTab==='edit'?reviewDocument():ReviewBase.editorBody();

function reviewTurnText(run){
 if(run.status==='cancelled')return '';
 return (run.steps||[]).filter(s=>['审核报告','审核对话'].includes(s.stage)).map(s=>s.content).join('\n\n')||run.recovered_answer||'';
}
function reviewElapsed(start,end){
 const ms=new Date(end).getTime()-new Date(start).getTime();
 if(!start||!end||!Number.isFinite(ms)||ms<0)return '';
 const seconds=Math.floor(ms/1000);
 if(!seconds)return '不到 1 秒';
 if(seconds<60)return seconds+' 秒';
 return Math.floor(seconds/60)+' 分 '+seconds%60+' 秒';
}
function reviewActivityParts(run){
 const active=run.status==='queued'||run.status==='running';
 const elapsed=reviewElapsed(run.created_at,active?Date.now():run.finished_at);
 let heading=run.status==='failed'?'执行失败':'执行记录';
 if(active)heading=run.stage||'等待执行';
 else if(run.recovered_answer)heading='已恢复回答';
 else if(run.status==='completed'&&elapsed)heading='用时 '+elapsed;
 if(elapsed&&(active||run.status==='failed'||run.recovered_answer))heading+=' · '+elapsed;
 const entries=[...(run.activity||[])];
 if(run.created_at)entries.unshift({label:'收到本轮要求',at:run.created_at});
 if(!active&&run.finished_at){
   const label=run.recovered_answer?'原执行结束':run.status==='failed'?'任务失败':'执行完成';
   entries.push({label,at:run.finished_at});
 }
 const list=entries.map(({label,at})=>{
   const time=at?new Date(at):null;
   const timestamp=time&&Number.isFinite(time.getTime())?time.toLocaleTimeString('zh-CN',{hour12:false}):'';
   return '<li><span>'+esc(label)+'</span><time datetime="'+esc(at||'')+'">'+esc(timestamp)+'</time></li>';
 }).join('');
 return {active,heading,list};
}
function reviewActivity(run){
 const {active,heading,list}=reviewActivityParts(run);
 const notice=typeof reviewExecution==='function'&&reviewExecution(run)?.history_notice;
 return `<details class="review-activity"${active?' open':''}><summary title="展开或收起执行记录"><span>${esc(heading)}</span></summary><ol>${list}</ol></details>${notice?`<p class="field-help">${esc(notice)}</p>`:''}`;
}
function refreshReviewActivity(turn,run){
 const panel=turn.querySelector('.review-activity');
 if(!panel)return;
 const {heading,list}=reviewActivityParts(run);
 panel.querySelector('summary span').textContent=heading;
 const steps=panel.querySelector('ol');
 if(steps.innerHTML!==list)steps.innerHTML=list;
}
function reviewErrorMessage(error){
 if(error==='本轮工具查询超过限制，已有记录已保留，请缩小审核范围。')return '这轮查阅资料达到了当时的调用上限，未生成回复。可以沿用原要求重试。';
 return error;
}
function reviewGeneratedVersion(run){
 if(run?.mode!=='pipeline'||run.status!=='completed'||!run.output_version_id)return null;
 return detail.versions.find(v=>v.id===run.output_version_id&&v.source==='ai'&&v.run_id===run.id&&v.parent_id===run.snapshot.version.id);
}
function reviewTurnVersionLabel(run){
 const output=reviewGeneratedVersion(run),input=run.snapshot.version;
 const label=output?`V${input.number} → 改稿 V${output.number}`:`V${input.number}`;
 return (output?.id||input.id)===detail.current_version_id?label:label+' · 历史版本';
}
function reviewWelcome(){
 if(!ready())return `<div class="review-welcome"><span class="review-bot">${icon('bot')}</span><h3>连接模型，开始审稿</h3><a class="btn primary" data-action="model-setup-from-script" href="#settings">连接模型并返回此稿 ${icon('arrow')}</a></div>`;
  const comments=typeof workflowHasOpenComments==='function'&&workflowHasOpenComments();
  return `<div class="review-welcome"><span class="review-bot">${icon('bot')}</span><h3>${comments?'这篇稿件有飞书评论':'想先看这篇稿的哪一处？'}</h3><button type="button" class="review-prompt" data-action="${comments?'review-comment-draft':'review-start'}">${comments?'按评论改一版':'帮我看看整篇稿'} ${icon('arrow')}</button></div>`;
}
function reviewConversation(){
 const runs=detail.runs.filter(r=>!r.older_messages).reverse();
 if(!runs.length)return reviewWelcome();
 return runs.map(r=>{
  const answer=reviewTurnText(r),active=['queued','running'].includes(r.status);
  const cancelled=r.status==='cancelled';
  return `<section class="review-turn" data-run="${r.id}"><div class="review-turn-meta">${reviewTurnVersionLabel(r)} · ${fmt(r.created_at)}</div><div class="review-user-message">${esc(r.snapshot.instruction||(r.snapshot.chat_images?.length?'':r.mode==='pipeline'?'生成改稿新版':'请审核这篇稿件。'))}${reviewImageStrip(r.snapshot.chat_images)}</div>
  ${cancelled?`<div class="review-stopped" role="status">已停止本轮 ${button('编辑后重发','review-retry','ghost',`data-id="${r.id}"`)}</div>`:
   `<div class="review-assistant-message"><span class="review-bot">${icon('bot')}</span><div class="review-answer"><div class="review-answer-name">稿序 AI</div>${reviewActivity(r)}${answer?`${r.dialogue_draft?'<small class="field-help">对话改稿草案</small>':''}<div class="review-markdown">${reviewAnswerText(answer,r)}</div>`:''}${r.error&&!r.recovered_answer?`<div class="review-run-error" role="alert">${esc(reviewErrorMessage(r.error))}${button('带入原要求重试','review-retry','ghost',`data-id="${r.id}"`)}</div>`:''}<div data-learning-run="${r.id}">${typeof learningReceiptForRun==='function'?learningReceiptForRun(r.id):''}</div>${!active?`<div class="review-answer-actions">${button('本次依据','review-context','ghost',`data-id="${r.id}"`)}${answer?button('存为项目经验','review-remember','ghost',`data-id="${r.id}"`):''}</div>`:''}</div></div>`}</section>`;
 }).join('');
}
function reviewSettingsBody(){
 const memories=detail.matching_cases||[];
 return `<div class="review-settings-body">
 ${typeof reviewUsageControls==='function'?reviewUsageControls():''}
 ${typeof workflowSettings==='function'?workflowSettings():''}
 <div id="learning-memory">${typeof learningMemoryPanel==='function'?learningMemoryPanel():button('项目案例 · '+memories.length,'show-memory','review-context-control')}</div>
 ${detail.runs.length?button('导出完整对话','review-export','ghost'):''}</div>`;
}
function reviewSettingsLabel(){const pending=detail?.learning?.candidates?.length||0;return '对话选项'+(pending?` · ${pending} 条经验建议`:'')}
function reviewAgent(){
 const active=detail.runs.find(r=>['queued','running'].includes(r.status));
 return `<aside id="studio-review-dialogue" class="review-agent" aria-label="审稿对话"><div class="review-agent-heading"><h2>审稿对话</h2><div class="review-chat-tools">${button(reviewSettingsLabel(),'handoff-settings','ghost','title="查看用量、读取记录与审稿经验"')}</div></div>
 <div class="review-conversation" aria-live="polite">${detail.runs.some(r=>r.older_messages)?button('查看更早的 '+detail.runs.filter(r=>r.older_messages).length+' 轮对话','review-history-all','ghost'):''}${reviewConversation()}</div>
 <div id="review-pending-receipt">${reviewReceiptAction(detail.id)}</div>
 <div class="review-composer-area">${typeof workflowCommentStatus==='function'?workflowCommentStatus():''}${!ready()&&detail.runs.length?`<a class="review-connection-note" data-action="model-setup-from-script" href="#settings">${icon('link')}连接模型并返回此稿 ${icon('arrow')}</a>`:''}<form id="review-chat-form" class="review-composer"><div id="review-chat-images" aria-live="polite">${reviewImageStrip(reviewImagesFor(detail.id),true)}</div><textarea id="review-message" maxlength="10000" rows="2" placeholder="说说你想怎么改，或粘贴图片…" aria-label="审稿对话输入">${esc(reviewState.drafts[detail.id]||'')}</textarea><small id="review-draft-status" role="status">${typeof reviewDraftStorage!=='undefined'?esc(reviewDraftStorage.status(detail.id)):''}</small>
 <div class="review-composer-bottom"><div class="review-composer-tools" role="group" aria-label="对话工具">${reviewSkillOptions()}${typeof reviewModelControls==='function'?reviewContextControls()+reviewModelControls():''}</div>${active?.snapshot?.dialogue?button('停止生成','review-stop','review-stop',`data-id="${esc(active.id)}"`):''}<button type="submit" class="review-send" title="Enter 发送，Shift + Enter 换行" aria-label="发送消息" ${active||!ready()?'disabled':''} ${active?.snapshot?.dialogue?'hidden':''}>${icon('arrow')}</button></div></form></div></aside>`;
}
editorView=()=>{
 if(reviewState.scriptId!==detail.id){reviewState.scriptId=detail.id;reviewState.editing=false;reviewState.sheet=0;reviewState.sheetView='table';reviewState.sheetFocus=''}
 const extraTabs=[['memory','历史命中'],['diff','版本对比'],['feedback','反馈与轮次'],['report','审核记录'],['log','操作记录']];
 return `<section class="review-page"><header class="review-page-heading"><div><h1>${esc(detail.title)} <span class="review-version">V${detail.versions.at(-1).number}</span></h1><p>${esc(detail.creator.name)} · ${esc(detail.project.name)} <span>${statusNames[detail.status]||''}</span></p></div><div class="review-heading-actions">${typeof workflowPanel==='function'?workflowPanel():button(icon('upload')+'接入稿件','review-intake','','title="粘贴稿件、上传 Excel / 文件或读取飞书脚本"')+`<a href="#project/${detail.project_id}" class="review-back">返回项目 ${icon('arrow')}</a>`}</div></header>
 <div class="review-layout"><section class="review-manuscript"><div class="review-manuscript-heading"><div class="review-primary-tabs">${[['edit','当前稿件'],['diff','版本记录']].map(([v,n])=>`<button type="button" data-action="editor-tab" data-value="${v}" class="${ui.editorTab===v?'active':''}">${n}</button>`).join('')}</div>${ui.editorTab==='edit'?(reviewState.editing?`<div class="note-edit-actions">${button('\u53d6\u6d88','review-cancel-edit','ghost')}${button('\u4fdd\u5b58\u4fee\u6539','review-save','primary')}</div>`:button('\u7f16\u8f91','review-edit','ghost')):''}</div><div id="editor-body">${editorBody()}</div><div class="review-secondary-tabs">${extraTabs.map(([v,n])=>`<button type="button" data-action="editor-tab" data-value="${v}" class="${ui.editorTab===v?'active':''}">${n}</button>`).join('')}<details class="review-more"><summary>更多</summary>${button('记录客户确认','confirm-stage','ghost')}${button('原审核 / 改稿工具','review-advanced','ghost')}<a href="/api/export?script=${detail.id}" download>导出全部记录</a></details></div></section>${reviewAgent()}</div></section>`;
};

readPackage=()=>{
 const p=ReviewBase.readPackage();
 if(currentPackage().sheets?.length&&$$('.review-cell').length){
   p.sheets=JSON.parse(JSON.stringify(currentPackage().sheets));
   for(const cell of $$('.review-cell'))p.sheets[+cell.dataset.sheet].rows[+cell.dataset.row][+cell.dataset.col]=cell.value;
 }else if($('#script-editor')&&p.body!==currentPackage().body)p.sheets=[];
 return p;
};
saveVersion=async()=>{
 if(!$$('.review-cell').length)return ReviewBase.saveVersion();
 const note=$('#edit-note').value.trim();if(!note)throw new Error('请填写本次修改原因。');
 const p=readPackage();return lockEditor(async()=>{const saved=await api('/api/versions',{script_id:detail.id,package:p,note,extract_experience:!!$('#extract-edit-experience')?.checked,base_version_id:detail.current_version_id});dirty=false;reviewState.editing=false;await refresh();await render();toast(saved.learning_warning||'表格新版本已保存。',!!saved.learning_warning)});
};

const reviewSkillDraft={selected:[],query:''};
function reviewSkillChoice(){const ids=reviewSkills().filter(s=>reviewSkillDraft.selected.includes(s.id)).map(s=>s.id);if(ids.length>12)throw new Error('每份稿件最多选择 12 个 Skill');return ids}
function reviewSkillPickerRows(){
 const query=reviewSkillDraft.query.trim().toLocaleLowerCase(),skills=reviewSkills().filter(s=>!query||`${s.name} ${s.content} ${reviewSkillScope(s)}`.toLocaleLowerCase().includes(query));
 return skills.map(s=>`<label><input name="review-skill" type="checkbox" value="${s.id}" ${reviewSkillDraft.selected.includes(s.id)?'checked':''}><span><b>${s.is_favorite?'★ ':''}${esc(s.name)}</b><small>${esc(reviewSkillScope(s))} · V${s.number}</small><p>${esc(s.content.split('\n').filter(x=>x.trim()&&!x.startsWith('#'))[0]?.slice(0,100)||'在「审稿 Skill」中查看完整规则')}</p></span></label>`).join('')||'<p class="field-help">没有匹配的可用 Skill。</p>';
}
function reviewSkillPickerPaint(){
 $('#review-skill-results').innerHTML=reviewSkillPickerRows();
 $('#review-skill-selection').textContent=`已指定 ${reviewSkillDraft.selected.length} 条；每轮最多 12 条，搜索不会清空已选项。`;
}
function reviewSkillPicker(){
 reviewSkillDraft.selected=[...(ui.selectedSkills||[])];reviewSkillDraft.query='';
 showModal('选择本稿 Skill',`<p class="field-help">选择会保存在这份稿件中。</p><label class="skills-search review-skill-search">${icon('search')}<input type="search" id="review-skill-search" aria-label="搜索本稿 Skill" placeholder="搜索名称、用途…"></label><p class="field-help" id="review-skill-selection">已选择 ${reviewSkillDraft.selected.length} 个</p><div id="review-skill-results" class="review-skill-options">${reviewSkillPickerRows()}</div><div class="review-skill-library-links"><a href="#skills" data-action="skill-library-project" data-id="${detail.project_id}">管理当前项目 Skill ↗</a>${button('为当前项目新建','new-skill','ghost')}</div>`,'应用选择',true,'review-skills');
}
function reviewContextModal(id){
 const r=detail.runs.find(r=>r.id===id),snap=r.snapshot,step=r.steps.find(s=>s.stage==='项目案例检索');let cases=snap.retrieval?.cases||[];if(step){try{cases=JSON.parse(step.content).cases}catch{}}
 showModal('本轮实际使用的依据',`<p>稿件 V${snap.version.number} · ${fmt(r.created_at)} · ${esc(r.model)}</p><h3 class="review-modal-section">本轮加载的 Skill</h3>${reviewSkillEvidenceBody(reviewSkillEvidence(r))}<h3 class="review-modal-section">项目要求</h3><p class="pre-wrap">${esc(projectBriefSummary(snap.project))}</p><h3 class="review-modal-section">参考案例</h3>${cases.map(c=>caseCard(c,true)).join('')||'<p>本轮未命中案例。</p>'}${typeof styleRunEvidence==='function'?styleRunEvidence(r):''}${r.steps.filter(s=>s.stage==='审核覆盖范围').map(renderStep).join('')}`,'',true);
 const checked=r.steps.find(s=>s.stage==='项目规则核对');
 const result=r.steps.find(s=>s.stage==='审稿结构化结果');
 if(snap.review_workflow?.selected_feishu_comments){
   const comments=snap.review_workflow.source_comments;
   $('#modal-form .modal-body').insertAdjacentHTML('afterbegin',`<details open><summary>仅优化选中的 ${comments.length} 条飞书评论</summary><ol>${comments.map(comment=>`<li><p class="pre-wrap">${esc(comment.text)}</p>${comment.targets?.map(target=>`<blockquote>第 ${target.line} 行 · ${esc(target.text)}</blockquote>`).join('')||`<p class="field-help">${comment.target_status==='whole_document'?'全文评论':'当前稿件位置待确认'}</p>`}</li>`).join('')}</ol></details>`);
 }
 if(checked||result){
   const {literal,judgment}=checked?JSON.parse(checked.content):{literal:[],judgment:[]};
   const labels={pass:'符合',hit:'命中禁用词',missing:'缺少',unverified:'待核实',observed:'已核对引文',issue:'发现问题',conflict:'要求冲突'};
   const line=(status,title,detail)=>`<li><b>${esc(labels[status]||'待核实')}</b> · ${esc(title)}${detail?`<p>${esc(detail)}</p>`:''}</li>`;
   const rows=literal.map(c=>line(c.status,c.term,[c.basis?.[0]?.label,(c.locations||[]).join('、')].filter(Boolean).join(' · ')))
     .concat(judgment.map(c=>line(c.status,c.requirement,[c.label,c.reason,c.evidence?.[0]?.quote].filter(Boolean).join(' · '))));
   const items=result?(JSON.parse(result.content).items||[]):[];
   const grades={required:'必须修改',verify:'待核实',optional:'可选优化'};
   const findings=items.map(i=>`<li><b>${esc(grades[i.decision]||'待核实')}</b> · ${esc(i.observation)}
       <p>${esc(i.location||'')}${i.location?' · ':''}${esc(i.action)}</p>${reviewItemCitationDetails(i,r)}</li>`).join('');
   if(rows.length||findings)$('#modal-form .modal-body').insertAdjacentHTML('afterbegin',
     `${findings?`<details><summary>完整审稿意见 · ${items.length} 条</summary><ol>${findings}</ol></details>`:''}
      ${rows.length?`<details><summary>项目规则核对 · ${rows.length} 项</summary><ul>${rows.join('')}</ul></details>`:''}`);
 }
}
function reviewRemember(id){
 const run=detail.runs.find(r=>r.id===id);caseModal();
 $('#case-source').value='internal';$('#case-outcome').value='unknown';
 $('#case-original').value=run.snapshot.version.package?.body.slice(0,2000)||run.snapshot.version.content.slice(0,2000);
 $('#case-reason').value=run.snapshot.instruction||'';
 $('#case-evidence').value=`稿件 ${detail.title} · V${run.snapshot.version.number} · 审核记录 ${run.id}`;
 $('#case-revised').value=reviewTurnText(run).slice(0,3000);
 modalDirty=true;
}
function reviewDownload(record=detail){
 const text=`# ${record.title}\n\n`+record.runs.slice().reverse().map(r=>`## V${r.snapshot.version.number} · ${fmt(r.created_at,true)}\n\n${r.snapshot.instruction||'审核稿件'}\n\n`+(r.dialogue_draft?'对话改稿草案\n\n':'')+reviewTurnText(r)+(r.error&&!r.recovered_answer?'\n执行失败：'+r.error:'')).join('\n\n---\n\n');
 const link=document.createElement('a'),url=URL.createObjectURL(new Blob([text],{type:'text/markdown;charset=utf-8'}));link.href=url;link.download=detail.title+'-审核记录.md';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}

// Intake is a preview transaction: a source read does not change a saved manuscript.
function reviewLinkEntry(){
 return `<form id="review-link-entry" class="review-link-entry"><label class="desk-field-label" for="manuscript-link">飞书稿件链接</label><div class="desk-link-controls"><span class="desk-link-input">${icon('link')}<input type="url" id="manuscript-link" class="field" required maxlength="2000" placeholder="粘贴飞书稿件链接"></span><button class="btn primary" type="submit">打开对话</button></div><p role="status" hidden></p></form><div class="desk-file-entry">${button(icon('file')+'粘贴正文','review-intake','ghost','data-target="new" data-value="paste"')}${button(icon('upload')+'上传文件','review-intake','ghost','data-target="new" data-value="file"')}</div>`;
}
document.addEventListener('submit',async e=>{
 const entry=e.target;if(entry.id!=='review-link-entry')return;
 e.preventDefault();
 const submit=entry.querySelector('button'),input=entry.querySelector('input'),status=entry.querySelector('[role="status"]');
 if(submit.disabled)return;
 const url=input.value.trim(),project=activeProject()||(ui.projectFilter!=='all'?ui.projectFilter:null);
 input.readOnly=true;submit.disabled=true;status.hidden=false;status.textContent='正在查找稿件…';
 try{
  const result=await api('/api/review/find-link',{url,project_id:project});
  if(!entry.isConnected)return;
  if(result.matches.length===1){navigate('#script/'+result.matches[0].id);return}
  if(result.matches.length){
   const choices=result.matches.map(m=>{
    const s=S.scripts.find(s=>s.id===m.id)||{};
    return `<a class="review-link-match" href="#script/${encodeURIComponent(m.id)}"><strong>${esc(m.title)}</strong><small>${esc([s.project_name,s.creator_name,'V'+s.version_number].filter(Boolean).join(' · '))}</small></a>`;
   });
   showModal('这个链接有多份稿件',choices.join(''),'');
   return;
  }
  reviewIntake('feishu',true);
  const form=$('#modal-form[data-kind="review-intake"]');if(!form)return;
  $('#field-url').value=url;modalDirty=true;
  const start=$('[type="submit"]',form);
  if(!start.disabled&&form.checkValidity())form.requestSubmit();
  else if(!$('#script-project').value)$('#script-project').focus();
  else if(!$('#script-creator').value)($('#script-creator').disabled?$('#new-creator-name'):$('#script-creator')).focus();
 }catch(error){status.textContent=error.message;return}
 finally{input.readOnly=false;submit.disabled=false;if(status.textContent==='正在查找稿件…')status.hidden=true}
});

function discardIntakeResult(result){
 const token=result?.source?.preview_token;
 if(token)api('/api/intake/discard',{token}).catch(()=>{});
}
function discardIntakePreview(state){
 if(!state)return;
 discardIntakeResult(state.result);
 discardIntakeResult(state.savedFileResult);
 state.result=null;state.savedFileResult=null;state.file=null;state.fileInput=null;
}
const closeBeforeIntakeCleanup=closeModal;
closeModal=(force=false)=>{
 const intake=$('#modal-form')?.dataset.kind==='review-intake'?reviewState.intake:null;
 closeBeforeIntakeCleanup(force);
 if(intake&&!$('#modal-form')){
   discardIntakePreview(intake);
   reviewState.intake=null;
 }
};
function reviewFeishuInput(){
 const f=S.feishu||{},configured=f.configured&&f.script_enabled,state=reviewState.intake||{},identity=state.feishuIdentity||'user';
 const expired=f.user_authorization==='expired',notice=!f.configured?'尚未连接飞书。点击连接，按引导完成首次配置和授权。':!f.script_enabled?'飞书尚未开通稿件读取，请继续连接并完成授权。':!f.user_connected?expired?'飞书账号授权已过期。重新授权即可，已有应用和稿件记录会保留。':'已有应用已保存，请继续完成飞书账号授权。':'';
 return `${notice?`<div class="notice feishu-connect-notice">${notice} <button type="button" class="btn primary" data-action="${expired?'connect-reauthorize':'connect-open'}">${expired?'重新授权':f.configured?'继续授权':'连接飞书'}</button></div>`:''}${field('飞书文档或电子表格链接','url',state.feishuUrl||'','粘贴飞书稿件链接','url')}<details class="review-feishu-options"><summary>读取选项</summary><div class="form-grid"><div class="form-row"><label for="review-identity">读取身份</label><select id="review-identity" class="field"><option value="user" ${identity==='user'?'selected':''}>我的飞书身份</option><option value="app" ${identity==='app'?'selected':''}>应用身份</option></select></div><div class="form-row"><label for="review-range">表格范围（选填）</label><input id="review-range" value="${esc(state.feishuRange||'')}" placeholder="例如 A1:D50"></div></div></details><div id="review-sheet-choices">${state.feishuSheet?`<div class="form-row"><label for="review-remote-sheet">选择要审的工作表</label><select id="review-remote-sheet" class="field"><option value="${esc(state.feishuSheet)}">${esc(state.feishuSheetName||state.feishuSheet)}</option></select></div>`:''}</div>${button('读取并预览','review-read-feishu','primary',configured&&(identity==='app'||f.user_connected)?'':'disabled')}<p class="field-help">读取正文和可访问的评论，确认后保留本地记录。审稿后可确认修改意见并写回飞书文档。</p>`;
}
function reviewSourceInput(mode){
 return mode==='paste'?`<label for="review-paste">稿件正文</label><textarea id="review-paste" class="field large-text" placeholder="粘贴正文或脚本；从表格复制的内容可改用上传 Excel 保留行列。" required></textarea>`:mode==='file'?`<label class="btn file-label review-file-input">${icon('upload')}<span id="intake-file-label">选择文件</span><input id="review-file" type="file" accept=".txt,.md,.csv,.docx,.xlsx"></label><p class="field-help">支持 XLSX / CSV / Word / TXT / Markdown，最多 20 MB。表格保留单元格文字与位置。</p>`:reviewFeishuInput();
}
function updateIntakeTitle(state,suggestion){
 const title=$('#field-title');
 if(!title)return;
 if(title.value&&title.value!==state.suggestedTitle)state.manualTitle=true;
 state.suggestedTitle=(suggestion||'').slice(0,200);
 if(!state.manualTitle)title.value=state.suggestedTitle;
}
function pastedIntakeTitle(text){
 return (text||'').trimStart().split(/[\r\n]/,1)[0].trim();
}
function reviewSwitchSource(mode){
 const state=reviewState.intake;
 if(!state||state.mode===mode)return;
 if(state.reading||state.saving||state.opening)throw new Error('正在读取或保存，请稍候。');
 if(state.mode==='paste')state.paste=$('#review-paste').value;
 if(state.mode==='feishu'){
  state.feishuUrl=$('#field-url').value;state.feishuIdentity=$('#review-identity').value;state.feishuRange=$('#review-range').value;
  const sheet=$('#review-remote-sheet');state.feishuSheet=sheet?.value||'';state.feishuSheetName=sheet?.selectedOptions?.[0]?.textContent||'';
 }
 if(state.mode==='file'){
  state.savedFileResult=state.result;
  state.fileInput=$('#review-file');
 }else discardIntakeResult(state.result);
 state.result=null;
 state.mode=mode;
 $('.review-intake-input').innerHTML=reviewSourceInput(mode);
 if(mode==='paste')$('#review-paste').value=state.paste||'';
 if(mode==='feishu')$('#field-url').value=state.feishuUrl||'';
 $('#review-intake-status').textContent='';
 const errorBox=$('#modal-error');if(errorBox)errorBox.textContent='';
 $('#review-intake-preview').innerHTML='';
 if(mode==='file'){
  const fileLabel=$('#intake-file-label');
  if(state.file&&fileLabel)fileLabel.textContent='更换文件 · '+state.file.name;
  if(state.fileInput){
   $('#review-file').replaceWith(state.fileInput);
   state.fileInput=null;
  }
  const saved=state.savedFileResult;
  state.savedFileResult=null;
  if(saved){
   if(state.fileExpiresAt<=Date.now()){discardIntakeResult(saved);reviewFileRetry(state,'文件预览已过期，请重新读取后保存。')}
   else reviewIntakeResult(saved,state);
  }else if(state.file)reviewFileRetry(state,'请重新读取文件后保存。');
 }
 updateIntakeTitle(state,mode==='paste'?pastedIntakeTitle(state.paste):state.result?.source?.name);
 for(const btn of $$('.review-intake-options button')){
  const selected=btn.dataset.value===mode;
  btn.classList.toggle('selected',selected);
  btn.setAttribute('aria-pressed',String(selected));
 }
 reviewIntakeSubmitState();
}
function updateIntakeCreator(projectId){
 const select=$('#script-creator'),name=$('#new-creator-name');
 if(!select||!name)return;
 const creators=S.creators.filter(c=>c.project_id===projectId);
 const hasCreators=creators.length>0;
 if(creators.length===1&&!select.value&&!name.value.trim())select.value=creators[0].id;
 select.closest('.form-row').hidden=!hasCreators;
 select.disabled=!hasCreators;
 select.required=hasCreators&&!name.value.trim();
 name.required=!hasCreators;
 $('#new-creator-label').textContent=hasCreators?'或添加新达人':'达人名称（必填）';
}
function reviewIntake(mode,isNew=false){
 requireSaved();if(isNew&&!S.projects.length){projectModal();toast('先建立项目，再接入稿件。');return}
 const source=!isNew&&!mode&&detail?reviewManuscriptSource():null;
 mode||=isNew&&S.feishu?.script_enabled?'feishu':['feishu','file'].includes(source?.kind)?source.kind:'paste';
 discardIntakePreview(reviewState.intake);
 const state={requestId:globalThis.crypto?.randomUUID?.(),mode,isNew,base:detail?.current_version_id,scriptId:detail?.id,scriptTitle:detail?.title,result:null,reading:false};
 if(source?.kind==='feishu'){
  const read=detail.review_workflow?.reads?.find(read=>read.source===source);
  Object.assign(state,{feishuUrl:source.url||'',feishuIdentity:read?.identity||source.identity||'user',feishuSheet:source.sheet_id||'',feishuSheetName:source.name||'',feishuRange:source.requested_range??(source.range||'').split('!').at(-1)});
 }
 reviewState.intake=state;
 const selectedProject=['overview','manuscripts'].includes(route().page)&&S.projects.find(p=>p.id===ui.projectFilter);
 const clients=S.projects.filter(p=>!p.sample);
 const onlyProject=clients.length===1?clients[0]:S.projects.length===1?S.projects[0]:null;
 const pid=activeProject()||selectedProject?.id||onlyProject?.id||'';
 const info=isNew?`<fieldset id="review-new-fields"><div class="form-grid"><div class="form-row"><label for="script-project">所属项目</label><select id="script-project" name="project_id" class="field" required>${pid?'':'<option value="" selected>请选择所属项目</option>'}${projectOptions(pid)}</select></div><div class="form-row"><label for="script-creator">归属达人</label><select id="script-creator" name="creator_id" class="field" required><option value="">选择达人，或在下方添加</option>${creatorOptions(pid)}</select></div></div><div class="form-row"><label id="new-creator-label" for="new-creator-name">达人名称</label><input id="new-creator-name" name="new_creator_name" maxlength="100" type="text"></div><div class="form-row"><label for="field-title" id="intake-title-label">稿件名称（必填）</label><input type="text" id="field-title" name="title" maxlength="200" required></div><details id="intake-extra-fields"><summary>更多稿件设置</summary></details></fieldset>`:'';
 const input=reviewSourceInput(mode);
 showModal(isNew?'导入新稿件':'手动导入新版',`<div class="review-intake-options">${[['paste','粘贴稿件'],['file','上传文件'],['feishu','读取飞书']].map(([v,n])=>button(n,'review-intake-switch',v===mode?'selected':'',`data-value="${v}" aria-pressed="${v===mode}"`)).join('')}</div><div class="review-intake-input">${input}</div><p id="review-intake-destination-note" class="field-help">${esc(reviewIntakeDestinationNote(state))}</p>${info}<div id="review-intake-status" role="status"></div><div id="review-intake-preview"></div>`,isNew?'新建稿件':'保存为此稿新版',true,'review-intake');
 if(isNew)updateIntakeCreator(pid);
 reviewIntakeSubmitState();
}
scriptModal=()=>reviewIntake(undefined,true);
function reviewIntakeDestinationNote(state){return state.isNew?'独立保存正文、对话和反馈记录。':`更新「${state.scriptTitle||detail?.title||'当前稿件'}」，继续使用这份稿件的对话和反馈记录。`}
function reviewIntakeSubmitState(){
 const state=reviewState.intake;if(!state)return;
 const quickLink=state.isNew&&state.mode==='feishu';
 const title=$('#field-title');
 if(title){
  title.required=!quickLink;
  title.placeholder=quickLink?'读取后使用飞书稿名，也可自行填写':state.mode==='paste'?'默认使用正文首行，可修改':'读取后使用文件名称，可修改';
  const label=$('#intake-title-label');if(label)label.textContent=quickLink?'稿件名称（选填）':'稿件名称（必填）';
 }
 const f=S.feishu||{};
 const canRead=f.configured&&f.script_enabled&&($('#review-identity')?.value==='app'||f.user_connected);
 const submit=$('#modal-form[data-kind="review-intake"] [type="submit"]');
 if(submit){
  const missingText=state.mode==='paste'&&!$('#review-paste')?.value.trim();
  submit.disabled=!!state.opening||!!state.saving||state.reading||missingText||(title?.required&&!title.value.trim())||(quickLink&&!state.result?!canRead:state.mode!=='paste'&&!state.result?.content);
  submit.textContent=quickLink?(state.opening?'正在打开稿件…':state.result?'打开稿件对话':'读取并打开对话'):state.isNew?'新建稿件':'保存为此稿新版';
 }
 for(const input of $$('.review-intake-input input,.review-intake-input select,.review-intake-options button,[data-hidden-sheet],[data-hidden-axes]'))input.disabled=!!state.reading||!!state.saving||!!state.opening;
 const read=$('[data-action="review-read-feishu"]');if(read)read.disabled=!!state.reading||!!state.saving||!!state.opening||!canRead;
}
function reviewReadCoverage(result){
 if(result.source?.kind!=='feishu')return '';
 const c=result.coverage||{},comments=c.comments==='read'?`评论已读取 · ${c.comment_count||0} 条`:'评论未读到';
 const images=c.images?(c.image_total===0?'原文无配图':`图片已读取${c.image_count?' · '+c.image_count+' 张':''}`):c.image_count?`配图已读取 ${c.image_count} / ${c.image_total??'?'} 张`:'图片未读取';
 const errors=[...new Set((c.image_errors||[]).map(error=>error.replace(/^配图\s*\d+：/,'')))],authRequired=c.image_auth_required||result.image_auth_required;
 return `<div class="review-read-coverage"><strong>本次读取范围</strong><p>正文已读取 · ${images} · ${comments}</p>${result.comments_error?`<p>${esc(result.comments_error)}</p>`:''}${!c.images?`<p class="field-help">${esc(errors.join('；')||'含图稿件请上传 Word / Excel，或在稿件中补充图片后再审。')}</p>${authRequired?`${button('重新授权图片读取','connect-reauthorize','primary')}<p class="field-help">稿件链接、读取身份和当前预览会保留。授权后，可在「读取选项」选择「我的飞书身份」再读取；继续使用应用身份，需在飞书开放平台为已有应用开通图片下载权限。</p>`:''}`:''}</div>`;
}
function reviewIntakeResult(result,state){
 if(reviewState.intake!==state||!$('#review-intake-preview')){discardIntakePreview({result});return}
 state.result=result;const preview=$('#review-intake-preview');
 updateIntakeTitle(state,result.source?.name);
 preview.innerHTML=reviewReadCoverage(result)+`<h3 class="review-modal-section">读取预览 · ${esc(result.source.name||'稿件')}${result.source.sheet_id&&result.source.url?` <a class="review-original-link" href="${esc(reviewOriginalUrl(result.source))}" target="_blank" rel="noreferrer">飞书原表 ↗</a>`:''}</h3>${result.sheets.length?result.sheets.map((s,i)=>reviewTable(s,i)).join(''):`<textarea id="review-intake-text" class="field large-text" aria-label="导入正文">${esc(result.content)}</textarea>`}<p class="field-help">${esc(result.source.warning||'内容将在确认后保存。')}</p>`;
 if(result.hidden_axes){
   const choices=Object.entries(result.hidden_axes).map(([name,[rows,cols]])=>{
     const groups=[];
     for(const n of rows){if(groups.length&&n===groups.at(-1)[1]+1)groups.at(-1)[1]=n;else groups.push([n,n])}
     const numbers=groups.map(([a,b])=>a===b?a:a+'–'+b);
     const letters=cols.map(([a,b])=>a===b?reviewColumn(a):reviewColumn(a)+'–'+reviewColumn(b));
     const ranges=[numbers.length?'第 '+numbers.join('、')+' 行':'',letters.length?letters.join('、')+' 列':''].filter(Boolean).join('，');
     return `<label class="check-line"><input type="checkbox" data-hidden-axes value="${esc(name)}" ${result.included_axes.includes(name)?'checked':''}>${esc(name)} · ${esc(ranges)}</label>`;
   }).join('');
   preview.insertAdjacentHTML('afterbegin',`<fieldset><legend>隐藏行列</legend><p class="field-help">按工作表选择需要纳入的隐藏行列。勾选后可在下方预览内容，对应批注和配图也将纳入。</p>${choices}</fieldset>`);
 }
 if(result.hidden_sheets?.length){
   preview.insertAdjacentHTML('afterbegin',`<fieldset><legend>隐藏工作表</legend><p class="field-help">勾选要一并送审的隐藏表。未勾选的表仅在下载的原件中保留。</p>${result.hidden_sheets.map(name=>`<label class="check-line"><input type="checkbox" data-hidden-sheet value="${esc(name)}" ${result.included_hidden.includes(name)?'checked':''}>${esc(name)}</label>`).join('')}</fieldset>`);
 }
 state.reading=false;$('#review-intake-status').textContent=result.content?'已读取，请核对内容后保存。':'当前范围没有可读内容，可勾选需要的隐藏工作表、行列或更换文件。';modalDirty=true;reviewIntakeSubmitState();
}
function reviewFileRetry(state,message){
 $('#review-intake-status').textContent=message;
 $('#review-intake-preview').innerHTML=button('重新读取 '+esc(state.file.name),'review-retry-scope');
 reviewIntakeSubmitState();
}
function expireFilePreview(state){
 discardIntakeResult(state.result);
 state.result=null;
 reviewFileRetry(state,'文件预览已过期，请重新读取后保存。');
}
async function reviewReadFile(file,hidden=null,axes=[]){
 const state=reviewState.intake;if(!file||!state)return;
 const revision=(state.fileRead||0)+1;
 state.fileRead=revision;state.file=file;
 const errorBox=$('#modal-error');if(errorBox)errorBox.textContent='';
 const fileLabel=$('#intake-file-label');if(fileLabel)fileLabel.textContent='更换文件 · '+file.name;
 state.retryHidden=hidden;state.retryAxes=axes;
 if(hidden===null){discardIntakeResult(state.result);state.result=null;$('#review-intake-preview').innerHTML=''}
 state.reading=true;reviewIntakeSubmitState();$('#review-intake-status').textContent='正在读取 '+file.name+'…';
 try{
   if(file.size>20000000)throw new Error('文件最多支持 20 MB');
   const bytes=new Uint8Array(await file.arrayBuffer());let binary='';
   for(let i=0;i<bytes.length;i+=8192)binary+=String.fromCharCode(...bytes.subarray(i,i+8192));
   const result=await api('/api/import',{name:file.name,data:btoa(binary),include_hidden:hidden||[],include_axes:axes,...(state.isNew?{}:{script_id:state.scriptId,base_version_id:state.base})});
   if(state.fileRead!==revision||reviewState.intake!==state){discardIntakeResult(result);return}
   discardIntakeResult(state.result);
   state.fileExpiresAt=result.preview_expires_at_ms;
   reviewIntakeResult(result,state);
 }catch(error){
   if(state.fileRead!==revision||reviewState.intake!==state)return;
   if(hidden!==null){
     discardIntakeResult(state.result);state.result=null;
     $('#review-intake-preview').innerHTML=button('按刚才的选择重新读取','review-retry-scope');
     throw new Error('新选择的工作表范围尚未读取成功，暂时无法保存。请重新读取并核对。'+error.message)
   }
   reviewFileRetry(state,'读取失败，请重试或选择其他文件。');
   throw error
 }finally{if(state.fileRead===revision&&reviewState.intake===state){state.reading=false;reviewIntakeSubmitState()}}
}
async function reviewReadFeishu(){
 const state=reviewState.intake;discardIntakeResult(state.result);state.result=null;state.reading=true;$('#review-intake-preview').innerHTML='';reviewIntakeSubmitState();$('#review-intake-status').textContent='正在读取飞书脚本…';
 const identity=$('#review-identity').value;
 try{const result=await api('/api/intake/feishu',{url:$('#field-url').value,identity,sheet_id:$('#review-remote-sheet')?.value||'',range:$('#review-range').value.trim(),...(state.isNew?{}:{script_id:state.scriptId,base_version_id:state.base})});result.identity=identity;
 if(reviewState.intake!==state||!$('#review-intake-preview')){discardIntakePreview({result});return}
 if(result.choices){$('#review-sheet-choices').innerHTML=`<div class="form-row"><label for="review-remote-sheet">选择要审的工作表</label><select id="review-remote-sheet" class="field">${result.choices.map(c=>`<option value="${esc(c.id)}">${esc(c.name)}</option>`).join('')}</select></div>`;$('#review-intake-status').textContent='请选择工作表，再点击读取并预览。'}else reviewIntakeResult(result,state);
 }catch(error){
  if(reviewState.intake===state&&$('#review-intake-status'))$('#review-intake-status').textContent=error.message;
  throw error;
 }finally{state.reading=false;reviewIntakeSubmitState()}
}
async function reviewOpenIntake(form){
 const state=reviewState.intake;
 if(!state?.isNew||state.mode!=='feishu'||state.result)return reviewSaveIntake(form);
 if(state.opening)return;
 state.opening=true;
 try{
  await reviewReadFeishu();
  if(reviewState.intake!==state||!form.isConnected||!state.result?.content)return;
  if(state.result.comments_error||state.result.coverage?.images===false){
   $('#review-intake-status').textContent='部分内容未读到。可以重新读取，也可以用已读内容打开对话。';
   return;
  }
  return await reviewSaveIntake(form);
 }finally{state.opening=false;reviewIntakeSubmitState()}
}
async function reviewSaveIntake(form){
 const state=reviewState.intake;
 if(!state||(!state.isNew&&(route().id!==state.scriptId||detail?.id!==state.scriptId)))throw new Error('稿件页面已切换，请返回原稿后再保存这次修改。');
 if(state.reading)throw new Error('正在读取，请稍候。');
 if(state.mode==='file'&&state.result&&state.fileExpiresAt<=Date.now()){
  expireFilePreview(state);
  return;
 }
 let result=state.result;
 if(state.mode==='paste'){const content=$('#review-paste').value.trim();if(!content)throw new Error('请粘贴稿件正文。');result={content,sheets:[],source:{kind:'paste',name:'粘贴稿件',imported_at:new Date().toISOString()}}}
 else if(!result)throw new Error('请先读取并核对稿件。');
 if($('#review-intake-text'))result={...result,content:$('#review-intake-text').value};
 const data=Object.fromEntries(new FormData(form));
 if(state.mode==='feishu'&&state.isNew&&!data.title?.trim())data.title=result.source?.name?.slice(0,200)||'飞书稿件';
 await lockEditor(async()=>{
   if(state.isNew){if(!data.title?.trim())throw new Error('请填写稿件名称。');if(!data.creator_id&&!data.new_creator_name?.trim())throw new Error('请选择这份新稿的达人，或填写新达人名称。');
     let classification={content_form_id:data.content_form_id||null};
     if(data.new_content_form_name!==undefined){
       const name=data.new_content_form_name.trim();
       if(!name)throw new Error('请填写新内容形式的名称。');
       classification={new_content_form:{name,brief:(data.new_content_form_brief||'').trim()}};
     }
     const created=await api('/api/scripts',{project_id:data.project_id,...classification,...(data.new_creator_name?.trim()?{new_creator_name:data.new_creator_name.trim()}:{creator_id:data.creator_id}),request_id:state.requestId,title:data.title,content:result.content,package:{content_type:'script',body:result.content,publish_title:'',sheets:result.sheets,source:result.source},intake:{comments:result.comments,comments_error:result.comments_error,identity:result.identity||'user'}});closeModal(true);reviewState.intake=null;await refresh();navigate('#script/'+created.id);
   }else{
     const target={script_id:state.scriptId,base_version_id:state.base};
     const saved=result.read_id
       ?await api('/api/review/adopt',{...target,read_id:result.read_id})
       :await api('/api/review/capture',{...target,adopt:true,package:{...currentPackage(),body:result.content,sheets:result.sheets,source:result.source},comments:result.comments,comments_error:result.comments_error,identity:result.identity||'user'});
     state.unchanged=saved.changed===false;
     closeModal(true);reviewState.intake=null;reviewState.editing=false;reviewState.sheet=0;ui.editorTab='edit';await refresh();await render()
   }
 });toast(state.isNew?'新稿件已建立，可以开始独立审稿。':state.unchanged?'已保留读取记录，稿件内容与当前版本相同。':'此稿新版已保存，对话和反馈记录保留。');
}
const pendingReviewRequests=new Map();
async function reviewRequestKey(data){
 const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify(data)));
 return 'workbench.review.'+Array.from(new Uint8Array(hash),byte=>byte.toString(16).padStart(2,'0')).join('');
}
function readReviewRequest(key){
 try{return sessionStorage.getItem(key)||pendingReviewRequests.get(key)}catch{return pendingReviewRequests.get(key)}
}
function storeReviewRequest(key,value){
 if(value)pendingReviewRequests.set(key,value);else pendingReviewRequests.delete(key);
 try{if(value)sessionStorage.setItem(key,value);else sessionStorage.removeItem(key)}catch{}
}
const reviewReceiptKey=id=>'workbench.review.pending.'+id;
function pendingReviewReceipt(id){
 try{return JSON.parse(readReviewRequest(reviewReceiptKey(id))||'null')}catch{return null}
}
function reviewReceiptAction(id){
 return pendingReviewReceipt(id)?button('找回上次审稿回执','review-receipt','ghost','title="查询已提交的任务，不会启动新审稿"'):'';
}
function clearReviewReceipt(id,pending){
 storeReviewRequest(pending.key,null);
 if(pendingReviewReceipt(id)?.requestId===pending.requestId)storeReviewRequest(reviewReceiptKey(id),null);
}
async function recoverReviewReceipt(){
 const id=detail.id,pending=pendingReviewReceipt(id);
 if(!pending)return;
 await lockEditor(async()=>{
   const result=await api('/api/review/receipt',{script_id:id,request_id:pending.requestId});
   if(!result.run_id){toast('暂未查到这次审稿。请用原来的要求和设置重试。',true);return}
   ui.runId=result.run_id;
   await refresh();
   if(pending.draftHash&&await reviewRequestKey(reviewState.drafts[id]||'')===pending.draftHash)setReviewDraftText(id,'');
   if(pending.chatImageIds)removeReviewImages(id,reviewImagesFor(id).filter(image=>pending.chatImageIds.includes(image.id)));
   clearReviewReceipt(id,pending);
   await render();
   toast('已找回原来的审稿任务。');
 });
}
function restoreReviewMessage(id){
 requireSaved();
 const input=$('#review-message'),snapshot=detail.runs.find(r=>r.id===id).snapshot;
 const attachments=snapshot.chat_images||[],message=snapshot.instruction||(attachments.length?'':'请重新审核这篇稿件。');
 const current=reviewImagesFor(detail.id);
 if((input.value.trim()&&input.value!==message||current.some(image=>!attachments.some(item=>item.id===image.id)))&&!confirm('用这条消息的原文和图片替换当前草稿？')){input.focus();return}
 removeReviewImages(detail.id,current,true);
 if(attachments.length)reviewImageDrafts.set(detail.id,attachments.map(image=>({id:image.id,key:image.id,name:image.name})));
 if(typeof restoreFeishuCommentSelection==='function')restoreFeishuCommentSelection(snapshot);
 renderReviewImages(detail.id);
 reviewState.drafts[detail.id]=message;persistReviewDraft(detail.id,true);input.value=message;input.focus()
}
async function reviewSend(message,fullReview=false){
 requireSaved();if(!ready())throw new Error('请先在模型与连接设置中连接 AI。');
 const scope=typeof workflowCommentOptions==='function'?workflowCommentOptions():{};
 if(fullReview&&scope.feishu_comment_selection)throw new Error('请先清除飞书评论选择，再开始整稿审阅。');
 const id=detail.id,images=[...reviewImagesFor(id)];
 if(!message.trim()&&!images.length)throw new Error('请填写要求或粘贴图片。');
 if(images.length&&!reviewHasVision())throw new Error(reviewVisionHint);
 setReviewDraftText(id,message);
 for(const image of images)image.sending=true;
 renderReviewImages(id);
 try{await lockEditor(async()=>{
  const data={script_id:id,base_version_id:detail.current_version_id,message,skill_ids:activeReviewSkillIds(),feedback_round_id:null,
    ...(typeof reviewTurnOptions==='function'?reviewTurnOptions():{}),...scope};
  if(fullReview)data.full_review=true;
  if(images.length){
   for(const image of images){
    if(!image.id){
     const result=await uploadAsset(id,'chat_image',image.file,image.name);
     image.id=result.asset.id;
     persistReviewDraft(id,true);
    }
   }
   data.chat_image_ids=images.map(image=>image.id);
  }
  const key=await reviewRequestKey(data);
  const existingId=readReviewRequest(key);
  const pending={key,requestId:existingId||crypto.randomUUID(),version:data.base_version_id,skills:data.skill_ids,round:data.feedback_round_id,draftHash:await reviewRequestKey(message)};
  if(images.length)pending.chatImageIds=data.chat_image_ids;
  const receiptKey=reviewReceiptKey(id),previous=readReviewRequest(receiptKey);
  storeReviewRequest(key,pending.requestId);
  storeReviewRequest(receiptKey,JSON.stringify(pending));
  let run;
  try{run=await api('/api/review/chat',{...data,request_id:pending.requestId})}
  catch(error){
   if(error.unconfirmed){
     const box=$('#review-pending-receipt');if(box)box.innerHTML=reviewReceiptAction(id);
     throw new Error('未收到审稿回执。可点击“找回上次审稿回执”，或用原要求和设置重试。');
   }
   storeReviewRequest(receiptKey,previous);
   if(!existingId)storeReviewRequest(key,null);
   const staged=images.filter(image=>image.file&&image.id);
   if(staged.length){
    const assetIds=staged.map(image=>image.id);
    for(const image of staged)delete image.id;
    persistReviewDraft(id,true);
    api('/api/media/discard',{script_id:id,asset_ids:assetIds}).catch(()=>{});
   }
   throw error;
  }
  ui.runId=run.id;
  if(reviewState.drafts[id]===message)setReviewDraftText(id,'');
  removeReviewImages(id,images);
  try{await refresh();clearReviewReceipt(id,pending);await render()}
  catch{toast('审稿任务已受理，页面暂时未能更新。请刷新稿件查看进度。',true);return}
  if(run.replayed)toast('已找回原来的审稿任务。');
 })}finally{
  for(const image of images)image.sending=false;
  renderReviewImages(id);
 }
}
feishuModal=()=>{ReviewBase.feishuModal();const f=S.feishu||{},anchor=$('#field-app_id')?.closest('.form-row');if(anchor)anchor.insertAdjacentHTML('beforebegin',`<label class="check-line"><input type="checkbox" name="script_enabled" ${f.script_enabled?'checked':''}>读取脚本正文与电子表格</label><p class="field-help">需开通 docx:document:readonly、sheets:spreadsheet:readonly；修改后重新连接用户身份。</p>`)};
handleDeliveryForm=async(kind,data,form)=>{if(kind==='delivery-feishu')data.script_enabled=!!form.elements.script_enabled?.checked;return ReviewBase.handleDeliveryForm(kind,data,form)};

document.addEventListener('submit',async e=>{
 const form=e.target;if(form.id!=='review-chat-form'&&!['review-intake','review-skills'].includes(form.dataset.kind))return;
 e.preventDefault();const submit=$('[type="submit"]',form);if(submit.disabled)return;submit.disabled=true;
 const intake=form.dataset.kind==='review-intake'?reviewState.intake:null;
 if(intake){
  intake.saving=true;form.setAttribute('aria-busy','true');reviewIntakeSubmitState();
 }
 try{if(form.id==='review-chat-form'){
  const send=typeof workflowChatSend==='function'?workflowChatSend:reviewSend;
  await send($('#review-message').value);
 }
 else if(form.dataset.kind==='review-skills'){requireSaved();rememberReviewSkills(reviewSkillChoice());closeModal(true);await render()}
 else await reviewOpenIntake(form);
 }catch(error){
  if(intake===reviewState.intake&&intake?.mode==='file'&&intake.file&&error.message.includes('预览已关闭或过期')){
   expireFilePreview(intake);
  }else if($('#modal-error')&&form.id==='modal-form'&&(!intake||intake===reviewState.intake)){
   const saved=error.existingScript;
   $('#modal-error').innerHTML=`<div class="form-error">${esc(error.message)}</div>`+(saved?`<div class="actions"><a target="_blank" rel="noopener" href="#script/${encodeURIComponent(saved.id)}">查看「${esc(saved.title)}」</a>${button('将当前输入另建为新稿','review-intake-separate','ghost')}</div>`:'');
  }else toast(error.message,true)
 }finally{
  if(intake){intake.saving=false;form.removeAttribute('aria-busy')}
  if(submit.isConnected)submit.disabled=false;
  reviewIntakeSubmitState();
 }
},true);
// Own modal forms must not be submitted a second time by the legacy handler.
document.addEventListener('submit',e=>{if(['review-intake','review-skills'].includes(e.target.dataset.kind))e.stopImmediatePropagation()},true);
document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-action]');if(!el||el.disabled||!el.dataset.action.startsWith('review-'))return;
 const {action,id,value}=el.dataset;
 try{
 if(action==='review-intake')reviewIntake(value,el.dataset.target==='new');
 else if(action==='review-remove-image'){
  const image=reviewImagesFor(detail.id).find(item=>item.key===id);
  if(image&&!image.sending)removeReviewImages(detail.id,[image],true);
  $('#review-message')?.focus();
 }
 else if(action==='review-receipt'){el.disabled=true;await recoverReviewReceipt()}
 else if(action==='review-intake-separate'){
  const form=el.closest('form');
  if(form?.dataset.kind==='review-intake'&&reviewState.intake?.isNew){
   reviewState.intake.requestId=crypto.randomUUID();
   $('#modal-error').textContent='';
   form.requestSubmit();
  }
 }
 else if(action==='review-intake-switch')reviewSwitchSource(value);
 else if(action==='review-retry-scope'){
  const state=reviewState.intake;if(state?.file&&!state.reading){el.disabled=true;await reviewReadFile(state.file,state.retryHidden,state.retryAxes)}
 }
 else if(action==='review-read-feishu'){el.disabled=true;await reviewReadFeishu()}
 else if(action==='review-manuscript-info')reviewManuscriptInfo();
 else if(action==='review-copy-answer'){
  const run=detail.runs.find(item=>item.id===id),text=run&&reviewTurnText(run);
  if(text){
   try{await navigator.clipboard.writeText(text);toast('已复制回复')}
   catch{toast('浏览器未允许复制，可选中回复后复制。',true)}
  }
 }
 else if(action==='review-ask-picture')reviewAskPicture(Number(value),el.dataset.version);
 else if(action==='review-locate-picture')await reviewLocatePicture(Number(value),el.dataset.version);
 else if(action==='review-locate-citation')await reviewLocateCitation(el);
 else if(action==='review-cancel-edit'){if(editorBusy)throw new Error('正在保存，请稍候。');if(dirty&&!confirm('放弃这次未保存的修改，返回阅读？'))return;dirty=false;reviewState.editing=false;await render()}
 else if(action==='review-edit'){requireSaved();reviewState.editing=!reviewState.editing;await render()}
 else if(action==='review-save'){el.disabled=true;await saveVersion()}
 else if(action==='review-skills'){requireSaved();reviewSkillPicker()}
 else if(action==='review-quick-skill'){reviewQuickSkillToggle(id);reviewQuickSkillPaint();if(!el.isConnected)$('#review-quick-search')?.focus()}
 else if(action==='review-memory'){const c=detail.matching_cases.find(c=>c.id===id);showModal('相关项目经验',caseCard(c,true),'',true)}
 else if(action==='review-context'){if(await loadReviewRun(id))reviewContextModal(id)}
 else if(action==='review-remember'){if(await loadReviewRun(id))reviewRemember(id)}
 else if(action==='review-history-all'){
  const scriptId=detail.id,older=new Set(detail.runs.filter(r=>r.older_messages).map(r=>r.id));
  const panel=el.closest('.review-conversation'),startScroll=panel.scrollTop,hadFocus=document.activeElement===el;
  el.disabled=true;
  try{
   const history=await api('/api/scripts/'+scriptId+'?history=all');
   if(detail?.id!==scriptId||route().id!==scriptId||!el.isConnected)return;
   const height=panel.scrollHeight,keptPosition=Math.abs(panel.scrollTop-startScroll)<3;
   detail.runs=history.runs;ui.historyScript=scriptId;
   panel.innerHTML=reviewConversation();
   if(keptPosition){
    const first=[...panel.querySelectorAll('.review-turn')].find(turn=>older.has(turn.dataset.run));
    panel.scrollTop=0;
    if(first&&hadFocus&&(document.activeElement===document.body||document.activeElement===el)){
     first.tabIndex=-1;first.focus({preventScroll:true});
    }
   }else panel.scrollTop+=panel.scrollHeight-height;
  }finally{if(el.isConnected)el.disabled=false}
 }
 else if(action==='review-export'){
  if(detail.runs.some(r=>r.older_messages)){
   const scriptId=detail.id,history=await api('/api/scripts/'+scriptId+'?history=all');
   if(detail?.id!==scriptId||route().id!==scriptId)return;
   reviewDownload(history);
  }else reviewDownload();
 }
 else if(action==='review-stop'){
  const scriptId=detail.id;
  const result=await api('/api/review/stop',{script_id:scriptId,run_id:id});
  if(detail?.id!==scriptId||route().id!==scriptId)return;
  await refresh();await render();
  toast(result.status==='cancelled'?'已停止本轮，可以编辑后重新发送。':'本轮刚刚结束，已更新对话。');
 }
 else if(action==='review-retry'){if(await loadReviewRun(id))restoreReviewMessage(id)}
 else if(action==='review-comment-draft'){
  const input=$('#review-message');
  const message=input.value.trim()?input.value:'请参考飞书评论，给我一版完整修改稿。';
  input.value=message;
  await reviewSend(message);
 }
 else if(action==='review-start'){const input=$('#review-message');const msg=input.value.trim()?input.value:'先检查卖点和表达，保留达人的日常口吻。';reviewState.drafts[detail.id]=msg;$('#review-message').value=msg;await reviewSend(msg,true)}
 else if(action==='review-advanced'){requireSaved();showModal('审核 / 改稿工具',ReviewBase.editorView().match(/<aside class="editor-side">([\s\S]*)<\/aside>/)?.[1]||V1.agentPanel(),'',true)}
 }catch(error){toast(error.message,true);if($('#review-intake-status'))$('#review-intake-status').textContent=error.message}finally{if(el.isConnected)el.disabled=false}
});
document.addEventListener('input',e=>{

 if(e.target.id==='review-skill-search'){reviewSkillDraft.query=e.target.value;reviewSkillPickerPaint()}
 if(e.target.id==='review-message')setReviewDraftText(detail.id,e.target.value);
 if(e.target.id==='field-title'&&reviewState.intake){
  reviewState.intake.manualTitle=true;reviewIntakeSubmitState();
 }
 if(e.target.id==='review-paste'&&reviewState.intake){
  updateIntakeTitle(reviewState.intake,pastedIntakeTitle(e.target.value));reviewIntakeSubmitState();
 }
 if(e.target.id==='new-creator-name'&&e.target.value.trim()&&$('#script-creator'))$('#script-creator').value='';
 if(e.target.classList.contains('review-cell')){dirty=true;$('#save-state').textContent='有未保存的表格修改'}
 if(['field-url','review-range'].includes(e.target.id)&&reviewState.intake){discardIntakeResult(reviewState.intake.result);reviewState.intake.result=null;if($('#review-intake-preview'))$('#review-intake-preview').innerHTML='';if(e.target.id==='field-url'&&$('#review-sheet-choices'))$('#review-sheet-choices').innerHTML='';reviewIntakeSubmitState()}
});
document.addEventListener('change',async e=>{try{
 if(e.target.name==='review-skill'){reviewSkillDraft.selected=reviewSkillDraft.selected.filter(id=>id!==e.target.value);if(e.target.checked)reviewSkillDraft.selected.push(e.target.value);$('#review-skill-selection').textContent=`已指定 ${reviewSkillDraft.selected.length} 条；每轮最多 12 条，搜索不会清空已选项。`}
 if(e.target.id==='script-project'){$('#new-creator-name').value='';updateIntakeCreator(e.target.value)}
 if(e.target.id==='script-creator'&&e.target.value){$('#new-creator-name').value='';updateIntakeCreator($('#script-project').value)}
 if(e.target.id==='review-file')await reviewReadFile(e.target.files[0]);
 if(e.target.dataset?.hiddenSheet!==undefined||e.target.dataset?.hiddenAxes!==undefined){
  const hidden=$$('[data-hidden-sheet]:checked').map(input=>input.value);
  const known=reviewState.intake.result?.hidden_sheets||[];
  const axes=$$('[data-hidden-axes]:checked').map(input=>input.value).filter(name=>!known.includes(name)||hidden.includes(name));
  await reviewReadFile(reviewState.intake.file,hidden,axes);
 }
 if(e.target.id==='review-sheet'){
  const previous=reviewState.sheet;
  try{
   requireSaved();reviewState.sheet=Number(e.target.value);
   $('#editor-body').innerHTML=editorBody();
   $('#review-sheet')?.focus();
  }
  catch(error){reviewState.sheet=previous;e.target.value=String(previous);throw error}
 }
 if(['review-remote-sheet','review-identity'].includes(e.target.id)&&reviewState.intake){discardIntakeResult(reviewState.intake.result);reviewState.intake.result=null;$('#review-intake-preview').innerHTML='';reviewIntakeSubmitState()}
 }catch(error){toast(error.message,true);if($('#review-intake-status'))$('#review-intake-status').textContent=error.message}
});
document.addEventListener('keydown',e=>{
 if(e.target.id==='review-quick-search'&&e.key==='Enter')e.preventDefault();
 if(e.target.id==='review-message'&&e.key==='Enter'&&!e.shiftKey&&!e.altKey&&!e.isComposing&&e.keyCode!==229){
  e.preventDefault();
  const form=$('#review-chat-form');
  const selected=typeof workflowHasCommentSelection==='function'&&workflowHasCommentSelection();
  if((e.target.value.trim()||reviewImagesFor(detail.id).length||selected)&&!e.repeat&&!form.querySelector('[type="submit"]').disabled)form.requestSubmit();
 }
});


// Tool panels never rerender the manuscript or the unsent conversation.
document.addEventListener('click',e=>{
 for(const panel of $$('.review-add-media[open], .review-skill-menu[open], .composer-context-menu[open]'))if(!panel.contains(e.target))panel.open=false;
});
document.addEventListener('keydown',e=>{
 if(e.key!=='Escape')return;
 for(const panel of $$('.review-add-media[open], .review-skill-menu[open], .composer-context-menu[open]')){panel.open=false;if(panel.contains(document.activeElement))panel.querySelector('summary')?.focus()}
});
