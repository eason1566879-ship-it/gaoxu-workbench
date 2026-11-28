const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname,'../static/app.js'),'utf8').replace(/\nboot\(\);\s*$/, '');
const fields=fs.readFileSync(path.join(__dirname,'../static/manuscript-fields.js'),'utf8');
const extension=fs.readFileSync(path.join(__dirname,'../static/note-ui.js'),'utf8').replace(/\nboot\(\);\s*$/, '');
const delivery=fs.readFileSync(path.join(__dirname,'../static/delivery-ui.js'),'utf8').replace(/\nboot\(\);\s*$/, '');

function setup(){
  const editor={value:'已经修改',disabled:false}, note={value:'修改原因',disabled:false};
  const nodes={'#script-editor':editor,'#edit-note':note,'#save-state':{textContent:'',classList:{toggle(){}}},'#app':{innerHTML:''},'#modal-root':{children:[]},'#toast-root':{innerHTML:''}};
  const context=vm.createContext({document:{documentElement:{dataset:{},style:{}},querySelector:s=>nodes[s]||null,querySelectorAll:()=>[],addEventListener(){}},window:{addEventListener(){}},location:{hash:'#script/s1'},history:{},setTimeout(){},clearTimeout(){},setInterval(){},URL,Date,console});
  vm.runInContext(source,context);
  vm.runInContext(fields,context);
  vm.runInContext("S={token:'test'};detail={id:'s1',current_version_id:'v1',media:[],versions:[{content:'原稿',package:{content_type:'script',publish_title:'标题',body:'原稿',cover_text:'',tags:[],transcript:'',subtitles:'',visual_notes:'',asset_ids:[]}}]};dirty=true;",context);
  vm.runInContext(extension,context);
  vm.runInContext(delivery,context);
  return {context,editor,note};
}

test('project cases stay inside project tabs and ignore stale library project filters',()=>{
 const {context}=setup();
 vm.runInContext(`location.hash='#project/p';S={projects:[{id:'p',name:'Project A'},{id:'q',name:'Project B'}],scripts:[],creators:[],cases:[{id:'a',project_id:'p',title:'Case A',trigger_terms:[]},{id:'b',project_id:'q',title:'Case B',trigger_terms:[]}]};ui.projectTab='cases';ui.caseProject='q';caseCard=c=>'<article>'+c.title+'</article>';`,context);
 const html=vm.runInContext("projectView('p')",context);
 assert.match(html,/Project A/);
 assert.match(html,/class="tab active" data-action="project-tab" data-value="cases"/);
 assert.match(html,/Case A/);assert.doesNotMatch(html,/Case B|id="case-project"/);
 assert.equal(vm.runInContext('caseList()[0].id',context),'a');
 vm.runInContext("location.hash='#project/q'",context);
 assert.equal(vm.runInContext('caseList()[0].id',context),'b');
 vm.runInContext("location.hash='#cases'",context);
 assert.match(vm.runInContext('casesView()',context),/id="case-project"/);
});

test('case library shows scoped comparison and only discloses full text for long records',()=>{
 const {context}=setup();
 const record={id:'case-a', title:'核对用词', source:'brand', location:'body', outcome:'needs_changes', confirmed:false, enabled:true,
  original:'未经确认的表述', reason:'缺少佐证', revised:'更换措辞', version_number:2,content_form_id:'form'};
 context.record=record;
 vm.runInContext("S.content_forms=[{id:'form',name:'视频脚本'}]",context);
 let html=vm.runInContext('caseLibraryCard(record)',context);
 assert.match(html,/内容形式 · 视频脚本 · V2/);
 assert.match(html,/待核实 · 不自动引用/);
 assert.match(html,/原文<\/dt><dd>未经确认的表述/);
 assert.match(html,/参考改法<\/dt><dd>更换措辞/);
 assert.match(html,/退回原因<\/dt><dd>缺少佐证/);
 assert.doesNotMatch(html,/<details>/);
 record.original='短句'.repeat(40)+'<测试结尾>';
 record.content_form_id=null;
 html=vm.runInContext('caseLibraryCard(record)',context);
 assert.match(html,/项目通用 · V2/);
 assert.match(html,/…<\/dd>/);
 assert.match(html,/<details>[\s\S]*&lt;测试结尾&gt;[\s\S]*<\/details>/);
 assert.match(html,/data-action="case-history"/);
 assert.match(html,/data-action="edit-case"/);
});

test('saving locks input until persistence completes, avoiding untracked edits', async()=>{
  const {context,editor,note}=setup();
  let resolve;
  context.pending=new Promise(r=>resolve=r);
  vm.runInContext('api=async()=>pending;refresh=async()=>{};render=async()=>{};result=saveVersion();',context);
  assert.equal(editor.disabled,true);
  assert.equal(note.disabled,true);
  resolve({id:'v2'});await context.result;
  assert.equal(vm.runInContext('dirty',context),false);
  assert.equal(editor.disabled,false);
});

test('new round submits the version displayed before a concurrent edit',()=>{
  const {context}=setup();
  vm.runInContext('dirty=false;showModal=(title,body)=>{dialogBody=body};roundModal();detail.current_version_id="v2";',context);
  assert.match(context.dialogBody,/name="base_version_id" value="v1"/);
  assert.doesNotMatch(context.dialogBody,/value="v2"/);
});

test('Feishu setup exposes the optional permission field used on save',()=>{
  const {context}=setup();
  vm.runInContext('S.feishu={configured:true,app_id:"test",redirect_uri:"http://127.0.0.1:8847/api/feishu/callback"};showModal=(title,body)=>{dialogBody=body};feishuModal();',context);
  assert.match(context.dialogBody,/name="wiki_enabled"/);
  assert.doesNotMatch(context.dialogBody,/name="wiki_enabled" checked/);
});

test('a render awaiting data never replaces newly typed script text or its base version', async()=>{
  const {context}=setup();let resolve;
  context.pending=new Promise(r=>resolve=r);
  vm.runInContext('dirty=false;api=async()=>pending;editorView=()=>"";shell=()=>{throw new Error("should not render over new edits")};result=render();dirty=true;',context);
  resolve({id:'s1',current_version_id:'v2',versions:[{content:'other version'}]});
  await context.result;
  assert.equal(vm.runInContext('detail.current_version_id',context),'v1');
});

test('background polling does not replace a model settings form',async()=>{
  const {context}=setup();
  context.document.activeElement={tagName:'DIV'};
  context.location.hash='#settings';
  vm.runInContext('S={runs:[{id:"r1",status:"running"}]};app.innerHTML="unsaved form";refresh=async()=>{};render=async()=>{app.innerHTML="lost form"};result=poll();',context);
  await context.result;
  assert.equal(vm.runInContext('app.innerHTML',context),'unsaved form');
});

test('running review polls lightweight progress and preserves the draft',async()=>{
 const {context}=setup();
 vm.runInContext(`S={runs:[{id:'r1',status:'running'}]};detail.runs=[{id:'r1',steps:['keep']}];calls=[];
   api=async path=>{calls.push(path);return [{id:'r1',script_id:'s1',status:'running',stage:'review'}]};
   result=poll();`,context);
 await context.result;
 assert.deepEqual(Array.from(context.calls),['/api/run-progress?id=r1']);
 assert.equal(vm.runInContext('detail.runs[0].steps[0]',context),'keep');
 assert.equal(vm.runInContext('detail.runs[0].stage',context),'review');
 assert.equal(vm.runInContext('dirty',context),true);
});

test('a transient final detail error retries and a dirty editor delays that retry',async()=>{
 const {context}=setup();
 vm.runInContext(`S={runs:[{id:'r1',script_id:'s1',status:'running'}]};detail.runs=[{id:'r1',status:'running'}];
 dirty=false;calls=[];editorView=()=>'';shell=()=>{};toast=()=>{};
 api=async path=>{
   calls.push(path);
   if(path.startsWith('/api/run-progress'))return [{id:'r1',script_id:'s1',status:'completed'}];
   if(path==='/api/state')return {runs:[{id:'r1',script_id:'s1',status:'completed'}]};
   if(calls.filter(p=>p==='/api/scripts/s1').length===1)throw Error('temporary detail error');
   return {...detail,runs:[{id:'r1',status:'completed',steps:['result']}]};
 };`,context);
 await vm.runInContext('poll()',context);
 assert.equal(vm.runInContext('pendingDetailRefresh',context),'s1');
 await vm.runInContext('dirty=true;poll()',context);
 assert.equal(context.calls.filter(p=>p==='/api/scripts/s1').length,1);
 await vm.runInContext('dirty=false;poll()',context);
 assert.equal(vm.runInContext('detail.runs[0].steps[0]',context),'result');
 assert.equal(vm.runInContext('pendingDetailRefresh',context),null);
 await vm.runInContext('poll()',context);
 assert.equal(context.calls.filter(p=>p==='/api/scripts/s1').length,2);
});

test('an upload invalidates a render which was already waiting for data',async()=>{
  const {context}=setup();let resolveRender,resolveUpload;
  context.renderPending=new Promise(r=>resolveRender=r);context.uploadPending=new Promise(r=>resolveUpload=r);
  vm.runInContext('dirty=false;api=async()=>renderPending;editorView=()=>"";shell=()=>{throw new Error("replaced editor during upload")};pendingRender=render();pendingUpload=lockEditor(async()=>uploadPending);',context);
  resolveRender({id:'s1',current_version_id:'v1'});await context.pendingRender;
  resolveUpload();await context.pendingUpload;
});

test('replacing video removes stale transcript, subtitles and audio references',async()=>{
  const {context}=setup();
  vm.runInContext(`dirty=false;detail.media=[{id:'old-video',kind:'video',metadata:{}},{id:'old-audio',kind:'audio',metadata:{}}];Object.assign(detail.versions[0].package,{asset_ids:['old-video','old-audio'],transcript:'旧视频口播',subtitles:'旧字幕'});api=async(path,data)=>{savedPackage=data.package;return {}};refresh=async()=>{};render=async()=>{};result=persistMedia([{id:'new-video'}],'video','更换视频');`,context);
  await context.result;
  assert.equal(context.savedPackage.transcript,'');assert.equal(context.savedPackage.subtitles,'');
  assert.deepEqual(Array.from(context.savedPackage.asset_ids),['new-video']);
});
