const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
function setup(memoryListeners={}){
 const nodes={'#app':{},'#modal-root':{children:[]},'#toast-root':{}};
 const document={documentElement:{dataset:{},style:{}},querySelector:s=>nodes[s]||null,querySelectorAll:()=>[],addEventListener(){}};
 const context=vm.createContext({document,window:{addEventListener(){}},location:{hash:'#script/s'},setTimeout(){},clearTimeout(){},setInterval(){},URL,Date,console});
 for(const file of ['app.js','manuscript-fields.js','note-ui.js','delivery-ui.js','review-ui.js','learning-ui.js']){
  if(file==='learning-ui.js')document.addEventListener=(event,handler)=>{memoryListeners[event]=handler};
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../static',file),'utf8'),context);
 }
 vm.runInContext(`S={skills:[],settings:{},projects:[]};detail={id:'s',title:'稿件',project_id:'p',current_version_id:'v',project:{name:'项目'},creator:{name:'达人'},matching_cases:[],runs:[],learning:{candidates:[],memories:[],jobs:[]}};`,context);
 return context;
}
test('unconfirmed extracted text is escaped and clearly offers a human decision',()=>{
 const c=setup();vm.runInContext(`detail.learning.candidates=[{id:'x',title:'偏好',content:'<img src=x onerror=bad()>',scope:'project',quote:'以后不要硬推销',evidence:{version_number:2}}]`,c);
 const html=vm.runInContext('learningCandidatePanel()',c);
 assert.ok(html.includes('&lt;img'));assert.ok(!html.includes('<img'));
 for(const text of ['记住','修改','忽略','当前项目','所有项目','aria-label="适用范围"','查看原话'])assert.ok(html.includes(text));
 const entry=vm.runInContext('learningMemoryPanel()',c);
 assert.match(entry,/1 条待确认/);assert.doesNotMatch(entry,/以后不要硬推销|learning-confirm/);
});
test('explicit memory receipts are per turn, escaped, and undo is limited to a new unchanged save',()=>{
 const c=setup();vm.runInContext(`detail.learning.receipts=[{id:'receipt-a',source_id:'run-a',status:'saved',scope:'project',content:'<img src=x>',can_undo:true},{id:'receipt-b',source_id:'run-b',status:'existing',scope:'content_form',content:'existing',can_undo:false}];`,c);
 const html=vm.runInContext("learningReceiptForRun('run-a')",c);
 assert.match(html,/已记住/);assert.match(html,/learning-undo/);assert.match(html,/&lt;img/);assert.doesNotMatch(html,/<img|existing/);
 assert.doesNotMatch(vm.runInContext("learningReceiptForRun('run-b')",c),/learning-undo/);
 vm.runInContext("detail.learning.receipts[0].status='undone';detail.learning.receipts[0].can_undo=false",c);
 assert.match(vm.runInContext("learningReceiptForRun('run-a')",c),/已撤销/);
});
test('inactive memory is excluded and old run recall is explicitly version labeled',()=>{
 const c=setup();vm.runInContext(`detail.learning.memories=[{id:'m',title:'active',content:'x',enabled:true},{id:'n',title:'disabled',content:'y',enabled:false}];detail.runs=[{snapshot:{version:{id:'old',number:1}},steps:[{stage:'审稿经验检索',content:JSON.stringify({method:'按含义选择',memories:[{id:'n',title:'历史偏好',scope:'project'}]})}]}]`,c);
 const html=vm.runInContext("learningLibrary('saved')",c);
 assert.match(html,/data-memory-row="m"/);assert.doesNotMatch(html,/data-memory-row="n"/);
 assert.match(vm.runInContext("learningLibrary('disabled')",c),/data-memory-row="n"/);
 assert.match(vm.runInContext('learningRecords()',c),/历史 V1/);
});
test('remember directly adds a candidate even when the same scope has existing memories',async()=>{
 const listeners={},c=setup(listeners);
 vm.runInContext(`detail.learning.candidates=[{id:'new',scope:'project'}];detail.learning.memories=[{id:'old',scope:'project',enabled:true}];calls=[];api=async(path,data)=>calls.push({path,data});learningReload=async()=>{};toast=()=>{};`,c);
 const el={dataset:{action:'learning-confirm',id:'new'},closest:()=>null,isConnected:true};
 await listeners.click({target:{closest:()=>el}});
 assert.deepEqual(JSON.parse(vm.runInContext('JSON.stringify(calls)',c)),[{path:'/api/memories/confirm',data:{candidate_id:'new'}}]);
 el.closest=selector=>selector==='[data-memory-row]'?{querySelector:()=>({value:'personal'})}:null;
 await listeners.click({target:{closest:()=>el}});
 assert.equal(vm.runInContext('calls[1].data.scope',c),'personal');
});
test('learning polling updates only its panels and never replaces text editors',async()=>{
 const c=setup();let renders=0;c.render=async()=>{renders++};
 vm.runInContext(`dirty=true;reviewState.drafts.s='保留输入';api=async()=>({candidates:[],memories:[{id:'m'}],jobs:[]});result=pollLearning();`,c);await c.result;
 assert.equal(renders,0);assert.equal(vm.runInContext('reviewState.drafts.s',c),'保留输入');
 assert.equal(vm.runInContext('detail.learning.memories[0].id',c),'m');
});
test('a delayed learning fetch cannot populate a different script',async()=>{
 const c=setup();let resolve;c.pending=new Promise(r=>resolve=r);
 vm.runInContext(`api=async()=>pending;result=pollLearning();detail={id:'other',learning:{candidates:[]}};`,c);
 resolve({candidates:[{id:'wrong'}],memories:[],jobs:[]});await c.result;
 assert.equal(vm.runInContext('detail.learning.candidates.length',c),0);
});

test('review settings exposes pending experience before the modal is opened',()=>{
 const c=setup();
 assert.match(vm.runInContext('reviewAgent()',c),/data-action="handoff-settings"[^>]*>对话选项<\/button>/);
 vm.runInContext(`detail.learning.candidates=[{id:'pending'}]`,c);
 const html=vm.runInContext('reviewAgent()',c);
 assert.match(html,/data-action="handoff-settings"[^>]*>对话选项 · 1 条经验建议<\/button>/);
 assert.doesNotMatch(html,/learning-candidate/);
});

test('learning updates the visible settings count without replacing drafts and clears it after confirmation',async()=>{
 const c=setup(),control={textContent:'对话选项'},editor={value:'未保存正文'},input={value:'未发送要求'};
 const originalQuery=c.document.querySelector;
 c.document.querySelector=s=>s==='[data-action="handoff-settings"]'?control:s==='#script-editor'?editor:s==='#review-message'?input:originalQuery(s);
 vm.runInContext(`render=()=>{throw Error('must not rerender')};dirty=true;reviewState.drafts.s='未发送要求';api=async()=>({candidates:[{id:'x'},{id:'y'}],memories:[],jobs:[]});result=pollLearning()`,c);
 await c.result;
 assert.equal(control.textContent,'对话选项 · 2 条经验建议');
 vm.runInContext(`api=async()=>({candidates:[],memories:[{id:'confirmed'}],jobs:[]});result=learningReload('s')`,c);
 await c.result;
 assert.equal(control.textContent,'对话选项');
 assert.equal(editor.value,'未保存正文');assert.equal(input.value,'未发送要求');
 assert.equal(vm.runInContext('reviewState.drafts.s',c),'未发送要求');
});
