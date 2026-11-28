const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

function setup(){
 const listeners={};
 const nodes={'#app':{innerHTML:''},'#modal-root':{children:[],innerHTML:''},'#toast-root':{innerHTML:''}};
 const c=vm.createContext({document:{documentElement:{dataset:{},style:{}},querySelector:s=>nodes[s]||null,querySelectorAll:s=>s==='.note-field'?Object.values(nodes).filter(n=>n.noteField):[],addEventListener(type,fn){(listeners[type]??=[]).push(fn)}},window:{addEventListener(){}},location:{hash:'#script/s'},setTimeout(){},clearTimeout(){},setInterval(){},URL,Date,console,structuredClone,confirm:()=>false});
 const staticDir=path.join(__dirname,'../static');
 const files=Array.from(fs.readFileSync(path.join(staticDir,'index.html'),'utf8').matchAll(/<script src="\/static\/([^"]+)"/g),m=>m[1]);
 for(const file of files)vm.runInContext(fs.readFileSync(path.join(staticDir,file),'utf8').replace(/\nboot\(\);\s*$/,''),c,{filename:file});
 const run=code=>vm.runInContext(code,c);
 run(`S={projects:[{id:'p',name:'项目',brief:'保留口吻'}],creators:[],scripts:[],skills:[],cases:[],runs:[],events:[],content_forms:[],settings:{}};
 detail={id:'s',title:'原始文件.docx',project_id:'p',current_version_id:'v',status:'reviewed',project:S.projects[0],creator:{name:'作者'},matching_cases:[],runs:[],versions:[{id:'v',number:1,content:'正文第一段。',package:{body:'正文第一段。',publish_title:'真正的发布标题',tags:['日常分享','产品体验'],content_type:'image',asset_ids:['image-1'],cover_text:'',transcript:'',subtitles:'',visual_notes:'',source:{kind:'file',name:'原始文件.docx'}}}],current_media:[],delivery:{rounds:[],confirmations:[]},review_workflow:{reads:[],opinions:[],stage:'script',stages:{script:'图文初稿'},context:{}},learning:{candidates:[],memories:[],jobs:[]}};
 reviewState.scriptId='s';reviewState.editing=true;reviewState.drafts.s='尚未发送的对话';`);
 function input(id,value,noteField=true){return nodes[id]={id:id.slice(1),value,noteField,disabled:false,isConnected:true,style:{},dataset:{},classList:{toggle(){},contains(name){return name==='note-field'&&noteField}},closest(){return null},focus(){}}}
 function fill(){
  input('#note-title','真正的发布标题');input('#script-editor','正文第一段。');input('#note-tags','#日常分享 #产品体验');
  input('#note-metadata','');input('#note-type','image');input('#note-cover','');input('#note-transcript','');input('#note-subtitles','');input('#note-visual','');
  input('#edit-note','',false);input('#review-message','尚未发送的对话',false);
  nodes['#save-state']={textContent:'',classList:{toggle(){}}};nodes['#word-count']={textContent:''};
 }
 return {c,nodes,listeners,run,input,fill};
}

test('editing uses one title, body and topic field with optional fields closed by default',()=>{
 const h=setup(),html=h.run('editorView()');
 for(const id of ['note-title','script-editor','note-tags'])assert.equal((html.match(new RegExp(`id="${id}"`,'g'))||[]).length,1,id);
 assert.match(html,/<textarea[^>]*id="note-title"/);
 assert.match(html,/<textarea[^>]*id="note-tags"/);
 assert.match(html,/<details[^>]*class="[^"]*note-extra-fields[^"]*"(?![^>]*\bopen)[^>]*>/);
 assert.match(html,/data-action="review-save"/);assert.match(html,/data-action="review-cancel-edit"/);
 assert.doesNotMatch(html,/class="document-top"|class="scope-banner"/);
 assert.match(html,/尚未发送的对话/);
});

test('reading a package outside the editor never silently restructures an imported manuscript',()=>{
 const h=setup();
 h.run(`currentPackage().body='标题：实际标题\\n文案：\\n原始正文\\n#原始话题';currentPackage().publish_title=detail.title;currentPackage().tags=[];`);
 assert.equal(h.run('JSON.stringify(readPackage())'),h.run('JSON.stringify(currentPackage())'));
});

test('editing title and topics changes the saved package while retaining media and untouched fields',()=>{
 const h=setup();h.fill();
 h.nodes['#note-title'].value='改后的发布标题';h.nodes['#script-editor'].value='正文改动，保留网感。';h.nodes['#note-tags'].value='#新话题#日常分享';
 const p=JSON.parse(h.run('JSON.stringify(readPackage())'));
 assert.equal(p.publish_title,'改后的发布标题');assert.equal(p.body,'正文改动，保留网感。');
 assert.deepEqual(p.tags,['新话题','日常分享']);assert.deepEqual(p.asset_ids,['image-1']);assert.equal(p.content_type,'image');assert.equal(p.source.name,'原始文件.docx');
});

test('a labeled imported manuscript opens correct title and topics without duplicating its prose',()=>{
 const h=setup();
 h.run(`currentPackage().body='合作产品：测试产品\\n达人昵称：作者\\n\\n标题：实际发布标题\\n\\n文案：\\n保留这段达人原话。\\n\\n#生活分享#产品体验\\n\\n图片（包括压字也给到）：\\n配图说明保留';currentPackage().publish_title=detail.title;currentPackage().tags=[];`);
 const view=JSON.parse(h.run('JSON.stringify(noteDocumentProjection(currentPackage(),detail.title))'));
 assert.equal(view.title,'实际发布标题');assert.deepEqual(view.tags,['生活分享','产品体验']);
 assert.match(view.body,/保留这段达人原话/);assert.doesNotMatch(view.body,/合作产品|达人昵称|标题：|#生活分享/);
 const html=h.run('noteEditor()');
 assert.match(html,/<textarea[^>]*id="note-title"[^>]*>实际发布标题<\/textarea>/);
 assert.match(html,/<textarea[^>]*id="note-tags"[^>]*>#生活分享 #产品体验<\/textarea>/);
 assert.equal((html.match(/保留这段达人原话/g)||[]).length,1);
 h.fill();h.nodes['#note-title'].value=view.title;h.nodes['#note-tags'].value=view.tags.map(t=>'#'+t).join(' ');h.nodes['#script-editor'].value=view.body;h.nodes['#note-metadata'].value=view.metadata;
 const result=JSON.parse(h.run('JSON.stringify(readPackage())'));
 assert.equal(result.body,h.run('currentPackage().body'));assert.deepEqual(result.asset_ids,['image-1']);
 assert.equal(result.publish_title,view.title);assert.deepEqual(result.tags,view.tags);
});

test('autosizing visible document fields preserves their nodes and skips closed optional fields',()=>{
 const h=setup();h.fill();const body=h.nodes['#script-editor'],title=h.nodes['#note-title'],hidden=h.nodes['#note-metadata'];
 body.scrollHeight=780;body.classList.contains=name=>name==='note-body';title.scrollHeight=60;hidden.scrollHeight=400;hidden.closest=()=>({});hidden.style.height='original';
 h.c.document.querySelectorAll=s=>s==='.note-auto'?[title,body,hidden]:[];
 h.run("render=()=>{throw Error('autosizing must not render')};autoSizeNoteFields()");
 assert.equal(h.nodes['#script-editor'],body);assert.equal(body.value,'正文第一段。');assert.ok(parseFloat(body.style.height)>=body.scrollHeight);assert.ok(parseFloat(title.style.height)>=title.scrollHeight);assert.equal(hidden.style.height,'original');
});

test('recognized import fields use a clean dirty baseline and reverting a topic edit clears it',async()=>{
 const h=setup();h.fill();
 h.run(`currentPackage().body='合作产品：测试产品\\n\\n标题：识别的标题\\n文案：\\n正文原话\\n\\n#生活分享#产品体验';currentPackage().publish_title=detail.title;currentPackage().tags=[];`);
 const view=JSON.parse(h.run('JSON.stringify(noteDocumentProjection(currentPackage(),detail.title))'));
 h.nodes['#note-title'].value=view.title;h.nodes['#script-editor'].value=view.body;h.nodes['#note-tags'].value=view.tags.map(t=>'#'+t).join(' ');h.nodes['#note-metadata'].value=view.metadata;
 const event={target:h.nodes['#note-tags']};
 for(const handler of h.listeners.input||[])await handler(event);
 assert.equal(h.run('dirty'),false);
 h.nodes['#note-tags'].value+='#新增话题';
 for(const handler of h.listeners.input||[])await handler(event);
 assert.equal(h.run('dirty'),true);
 h.nodes['#note-tags'].value=view.tags.map(t=>'#'+t).join(' ');
 for(const handler of h.listeners.input||[])await handler(event);
 assert.equal(h.run('dirty'),false);
});

test('changing publishing type and restoring its original value clears dirty after input and change',async()=>{
 const h=setup();h.fill();const event={target:h.nodes['#note-type']};
 for(const [value,expectedDirty] of [['video',true],['image',false]]){
  h.nodes['#note-type'].value=value;
  for(const handler of h.listeners.input||[])await handler(event);
  for(const handler of h.listeners.change||[])await handler(event);
  assert.equal(h.run('dirty'),expectedDirty,value);
 }
});

test('a save accepts an omitted change reason and returns to reading only after persistence',async()=>{
 const h=setup();h.fill();let resolve;
 h.c.pending=new Promise(r=>{resolve=r});
 h.run(`dirty=true;api=async(path,data)=>{sent={path,data};return pending};refresh=async()=>{};render=async()=>{renderedEditing=reviewState.editing};toast=()=>{};saving=saveVersion()`);
 assert.equal(h.run('reviewState.editing'),true);assert.equal(h.nodes['#script-editor'].disabled,true);
 assert.equal(h.c.sent.path,'/api/versions');assert.equal(h.c.sent.data.note,'编辑稿件');assert.equal(h.c.sent.data.base_version_id,'v');
 assert.equal(h.c.sent.data.extract_experience,false);
 resolve({});await h.c.saving;
 assert.equal(h.run('dirty'),false);assert.equal(h.run('reviewState.editing'),false);assert.equal(h.c.renderedEditing,false);
 assert.equal(h.nodes['#script-editor'].disabled,false);assert.equal(h.nodes['#review-message'].value,'尚未发送的对话');
});

test('an explicit change reason is preserved in the new version request',async()=>{
 const h=setup();h.fill();h.nodes['#edit-note'].value='按客户确认修改开场';
 h.run(`api=async(path,data)=>{sent={path,data};return {}};refresh=async()=>{};render=async()=>{};toast=()=>{};`);
 await h.run('saveVersion()');assert.equal(h.c.sent.data.note,'按客户确认修改开场');
});

test('edit experience extraction discloses its input and is requested per save',async()=>{
 const h=setup();h.fill();
 h.run("S.settings={model:'local',api_key_set:true}");
 const option=h.run('saveExperienceOption()');
 assert.match(option,/14,000/);assert.match(option,/可能产生费用/);
 assert.doesNotMatch(option,/\bchecked\b/);
 h.nodes['#extract-edit-experience']={checked:true};
 h.run('api=async(path,data)=>{sent={path,data};return {}};refresh=async()=>{};render=async()=>{};toast=()=>{};');
 await h.run('saveVersion()');assert.equal(h.c.sent.data.extract_experience,true);
});

test('a rejected save preserves the editor, unsaved values and unsent conversation',async()=>{
 const h=setup();h.fill();const editor=h.nodes['#script-editor'];editor.value='不要丢掉的修改';
 h.run(`dirty=true;api=async()=>{throw Error('版本冲突')};refresh=async()=>{throw Error('unexpected refresh')};render=async()=>{throw Error('unexpected render')};toast=()=>{}`);
 await assert.rejects(h.run('saveVersion()'),/版本冲突/);
 assert.equal(h.run('dirty'),true);assert.equal(h.run('reviewState.editing'),true);assert.equal(h.nodes['#script-editor'],editor);assert.equal(editor.value,'不要丢掉的修改');assert.equal(editor.disabled,false);assert.equal(h.nodes['#review-message'].value,'尚未发送的对话');
});

test('cancelling dirty edits respects a declined confirmation without replacing live inputs',async()=>{
 const h=setup();h.fill();const editor=h.nodes['#script-editor'];editor.value='保留未保存稿';
 h.run(`dirty=true;render=async()=>{throw Error('unexpected render')}`);
 let confirmations=0;h.c.confirm=()=>{confirmations++;return false};
 const el={dataset:{action:'review-cancel-edit'},disabled:false,isConnected:true,closest(){return null}};
 const event={target:{closest(selector){return selector==='[data-action]'?el:null}},preventDefault(){},stopImmediatePropagation(){}};
 for(const handler of h.listeners.click||[])await handler(event);
 assert.equal(confirmations,1);assert.equal(h.run('dirty'),true);assert.equal(h.run('reviewState.editing'),true);assert.equal(h.nodes['#script-editor'],editor);assert.equal(editor.value,'保留未保存稿');
});

test('confirmed cancellation leaves editing without saving a new version',async()=>{
 const h=setup();h.fill();h.run(`dirty=true;render=async()=>{renderedEditing=reviewState.editing};api=async()=>{throw Error('cancel must not save')}`);h.c.confirm=()=>true;
 const el={dataset:{action:'review-cancel-edit'},disabled:false,isConnected:true,closest(){return null}},event={target:{closest(selector){return selector==='[data-action]'?el:null}},preventDefault(){},stopImmediatePropagation(){}};
 for(const handler of h.listeners.click||[])await handler(event);
 assert.equal(h.run('dirty'),false);assert.equal(h.run('reviewState.editing'),false);assert.equal(h.c.renderedEditing,false);
});

test('cancellation cannot change editor state while a save is in flight',async()=>{
 const h=setup();h.fill();h.run(`dirty=true;editorBusy=true;render=async()=>{rendered=true};toast=()=>{}`);
 let confirmations=0;h.c.confirm=()=>{confirmations++;return true};
 const el={dataset:{action:'review-cancel-edit'},disabled:false,isConnected:true,closest(){return null}},event={target:{closest(selector){return selector==='[data-action]'?el:null}},preventDefault(){},stopImmediatePropagation(){}};
 for(const handler of h.listeners.click||[])await handler(event);
 assert.equal(confirmations,0);assert.equal(h.run('dirty'),true);assert.equal(h.run('reviewState.editing'),true);assert.notEqual(h.c.rendered,true);
});
