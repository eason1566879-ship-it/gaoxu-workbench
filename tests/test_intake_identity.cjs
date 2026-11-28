const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');

function setup(){
 const nodes={},listeners={},windowListeners={};
 const c=vm.createContext({document:{documentElement:{dataset:{},style:{}},querySelector:s=>nodes[s]||null,querySelectorAll:()=>[],addEventListener(k,f){(listeners[k]??=[]).push(f)}},window:{addEventListener(k,f){(windowListeners[k]??=[]).push(f)}},location:{hash:'#script/a'},setTimeout(){},clearTimeout(){},setInterval(){},URL,Date,console,FormData:class{constructor(form){return Object.entries(form.values)[Symbol.iterator]()}}});
 for(const file of ['app.js','manuscript-fields.js','note-ui.js','delivery-ui.js','review-ui.js','review-workflow.js','review-handoff.js'])vm.runInContext(fs.readFileSync('static/'+file,'utf8').replace(/\nboot\(\);\s*$/,''),c);
 vm.runInContext(`S={projects:[{id:'p',name:'项目'}],creators:[{id:'author',project_id:'p',name:'甲',platform:'小红书'}],skills:[],settings:{}};detail={id:'a',title:'甲的稿件',creator_id:'author',project_id:'p',current_version_id:'av1',creator:{name:'甲'},project:S.projects[0],versions:[{id:'av1',number:1,package:{body:'甲的正文',tags:[],asset_ids:[]}}],runs:[],review_workflow:{queue:{code:'draft',label:'待审稿'},reads:[],opinions:[],context:{}},delivery:{rounds:[]}};refresh=async()=>{};navigate=hash=>{destination=hash};toast=()=>{};closeModal=()=>{};`,c);
 c.showModal=(title,body,label)=>{c.dialog={title,body,label};nodes['#modal-form']={dataset:{kind:'review-intake'}}};
 return {c,nodes,listeners,windowListeners,run:code=>vm.runInContext(code,c)};
}

test('refusing a dirty sheet change restores the selected sheet; a clean change paints the matching grid immediately',async()=>{
 const h=setup(),select={id:'review-sheet',value:'1',focus(){},closest(){return null},classList:{contains(){return false}}};
 h.nodes['#review-sheet']=select;
 h.nodes['#editor-body']={innerHTML:'sheet:0'};
 h.run("dirty=true;editorBody=()=>'sheet:'+reviewState.sheet");
 for(const change of h.listeners.change)await change({target:select});
 assert.equal(select.value,'0');
 assert.equal(h.nodes['#editor-body'].innerHTML,'sheet:0');
 h.run('dirty=false');select.value='1';
 for(const change of h.listeners.change)await change({target:select});
 assert.equal(select.value,'1');
 assert.equal(h.nodes['#editor-body'].innerHTML,'sheet:1');
});

test('timeline opens the chosen feedback round even if another round was selected',async()=>{
 const h=setup();
 h.run("detail.delivery.rounds=[{id:'r2',number:2},{id:'r1',number:1}];ui.feedbackRound='r2';render=async()=>{}");
 assert.match(h.run('workflowHistory()'),/data-action="handoff-customer"[^>]*data-id="r1"/);
 const button={dataset:{action:'handoff-customer',id:'r1'}},target={closest:s=>s==='[data-action]'?button:null};
 for(const click of h.listeners.click)await click({target});
 assert.equal(h.run('selectedRound().number'),1);
 assert.equal(h.run('ui.editorTab'),'feedback');
});

test('a frozen round keeps its model and context preferences, progress and saved output together',async()=>{
 const h=setup(),requests=[];
 h.run(fs.readFileSync('static/model-controls-ui.js','utf8'));
 h.run(`S.settings={model:'default',base_url:'https://example.invalid/v1',api_key_set:true};
  saveComposerPrefs({use_history:false,use_project_memory:false,model_override:{model:'chosen',base_url:S.settings.base_url}});
  ui.selectedSkills=[];detail.delivery.rounds=[{id:'r1',status:'ready',source_version_id:'av1',items:[],evidence:[]}];
  render=refresh=async()=>{};`);
 h.c.api=async(path,payload)=>{requests.push({path,payload});return {id:'run'}};
 const el={dataset:{action:'feedback-rewrite'}};
 for(const click of h.listeners.click)await click({target:{closest:s=>s==='[data-action]'?el:null}});
 assert.equal(requests.length,1);
 const {payload}=requests[0];
 assert.equal(payload.model_override.model,'chosen');assert.equal(payload.use_history,false);assert.equal(payload.use_project_memory,false);
 assert.equal(payload.mode,'pipeline');assert.equal(payload.feedback_round_id,'r1');assert.deepEqual([...payload.skill_ids],[]);
 assert.equal(h.run('ui.editorTab'),'feedback');
 h.run("detail.runs=[{id:'run',mode:'pipeline',status:'running',stage:'生成改稿',snapshot:{feedback_round_id:'r1'}}]");
 assert.match(h.run("feedbackRunResult('r1')"),/生成改稿/);assert.equal(h.run("feedbackRunResult('other')"),'');
 h.run("detail.versions.push({id:'v2',number:2});Object.assign(detail.runs[0],{status:'completed',output_version_id:'v2'})");
 assert.match(h.run("feedbackRunResult('r1')"),/查看修改稿 V2/);
});

test('original document sync uses the chosen round, confirms ownership, and retries that same document',async()=>{
 const h=setup(),oldUrl='https://example.feishu.cn/docx/Old';
 h.run(`detail.delivery={sources:[],confirmations:[],rounds:[{id:'old',number:1,status:'collecting',source_version_id:'av1',items:[],evidence:[],
  origin:{url:'${oldUrl}',identity:'app'}}]};detail.versions.push({id:'v2',number:2});detail.current_version_id='v2';render=async()=>{};`);
 assert.match(h.run('feedbackView()'),/同步原稿评论/);assert.doesNotMatch(h.run('feedbackView()'),/尚未关联飞书文档/);
 const el={dataset:{action:'feedback-origin-sync',id:'old'}};
 for(const click of h.listeners.click)await click({target:{closest:s=>s==='[data-action]'?el:null}});
 assert.equal(h.c.dialog.label,'关联并同步评论');assert.match(h.c.dialog.body,/value="app" selected/);
 assert.match(h.c.dialog.body,/请选择文档归属/);assert.match(h.c.dialog.body,/第 1 轮 · V1/);
 const data={script_id:'a',round_id:'old',url:oldUrl,owner:'ours',identity:'app'};
 h.c.payload=data;h.c.form={isConnected:true,dataset:{},setAttribute(){},removeAttribute(){},querySelector:()=>({})};
 const writes=[];let failed=false;
 h.c.api=async(path,data)=>{
  writes.push([path,{...data}]);
  if(path.endsWith('/sources'))return {id:'src'};
  if(!failed){failed=true;throw new Error('联系飞书失败')}
  return {added:1,updated:0,unchanged:0};
 };
 await assert.rejects(h.run("handleDeliveryForm('delivery-source-sync',payload,form)"),/已关联原稿，评论同步失败/);
 await h.run("handleDeliveryForm('delivery-source-sync',payload,form)");
 assert.deepEqual(writes.slice(0,2),writes.slice(2));
 assert.deepEqual(writes[1],['/api/feedback/sync',{source_id:'src',round_id:'old'}]);
 h.run(`detail.delivery.sources=[{id:'src',url:'${oldUrl}/',owner:'ours',identity:'app'}]`);
 assert.match(h.run('feedbackView()'),/data-action="feedback-sync" data-id="src"[^>]*>同步原稿评论/);
 assert.doesNotMatch(h.run('feedbackView()'),/data-action="feedback-origin-sync"/);
});

test('retry preserves a declined draft and the tab warns before losing any unsent draft',async()=>{
 const h=setup(),box={value:'新要求',focus(){}};
 h.nodes['#review-message']=box;
 h.run("detail.runs=[{id:'failed',snapshot:{instruction:'旧要求'}}];reviewState.drafts.a='新要求'");
 const button={dataset:{action:'review-retry',id:'failed'}},target={closest:s=>s==='[data-action]'?button:null};
 let confirmed=false,prompts=0;h.c.confirm=()=>{prompts++;return confirmed};
 for(const click of h.listeners.click)await click({target});
 assert.equal(prompts,1);assert.equal(box.value,'新要求');assert.equal(h.run('reviewState.drafts.a'),'新要求');
 confirmed=true;
 for(const click of h.listeners.click)await click({target});
 assert.equal(box.value,'旧要求');assert.equal(h.run('reviewState.drafts.a'),'旧要求');
 const beforeUnload=()=>{let blocked=false;for(const listener of h.windowListeners.beforeunload)listener({preventDefault(){blocked=true}});return blocked};
 assert.equal(beforeUnload(),true);
 h.run("reviewState.drafts.a=''");
 assert.equal(beforeUnload(),false);
});

test('retrying a historical reading question sends the original sentence as a fresh chat on the current version',async()=>{
 const h=setup(),input={value:'',focus(){}},submit={disabled:false,isConnected:true},requests=[];
 const question='看下这篇文章的主要内容结构';
 h.c.crypto=require('node:crypto').webcrypto;h.c.TextEncoder=TextEncoder;
 h.nodes['#review-message']=input;
 h.run(`S.settings={api_key_set:true,model:'mock'};render=async()=>{};
   detail.runs=[{id:'failed',request_id:'old-request',status:'failed',snapshot:{version:{id:'old-version'},full_review:true,instruction:'看下这篇文章的主要内容结构'}}]`);
 h.c.api=async(path,payload)=>{requests.push({path,payload});return {id:'new-run'}};
 const retry={dataset:{action:'review-retry',id:'failed'}};
 for(const click of h.listeners.click)await click({target:{closest:s=>s==='[data-action]'?retry:null}});
 assert.equal(input.value,question);assert.equal(requests.length,0);
 const form={id:'review-chat-form',dataset:{},querySelector:()=>submit};
 for(const send of h.listeners.submit)await send({target:form,preventDefault(){}});
 assert.equal(requests.length,1);
 const {path,payload}=requests[0];
 assert.equal(path,'/api/review/chat');assert.equal(payload.message,question);
 assert.equal(payload.base_version_id,'av1');assert.equal(payload.full_review,undefined);
 assert.ok(payload.request_id);assert.notEqual(payload.request_id,'old-request');
});

test('a manuscript offers a manual revision with no new manuscript or redundant feedback actions',()=>{
 const h=setup();
 h.run("detail.review_workflow.queue={code:'confirm',run_id:'r',label:'待确认反馈'}");
 const html=h.run('workflowPanel()');
 assert.match(html,/data-action="review-intake"[^>]*data-target="revision"[^>]*data-value="file"/);
 assert.match(html,/手动导入新版/);
 assert.doesNotMatch(html,/data-target="new"|更新此稿|反馈明细|反馈进度|data-action="flow-confirm"/);
});

test('a question about the latest Feishu revision reads it before sending the same words',async()=>{
 const h=setup(),events=[];h.c.events=events;
 h.run("workflowSource=()=>({kind:'feishu'});ready=()=>true;workflowRefresh=async()=>{events.push('refresh');return detail.current_version_id};reviewSend=async msg=>events.push(msg)");
 await h.run("workflowChatSend('上次那两处改了吗')");
 assert.deepEqual(events,['refresh','上次那两处改了吗']);
 events.length=0;
 await h.run("workflowChatSend('这个开头怎么改更自然')");
 assert.deepEqual(events,['这个开头怎么改更自然']);
 h.run("workflowRefresh=async()=>null");
 await h.run("workflowChatSend('请复核最新稿')");
 assert.equal(events.length,1);
});

test('the direct Feishu update keeps the question and the next ordinary turn posts the adopted version',async()=>{
 const h=setup(),calls=[];let finish;
 const pending=new Promise(resolve=>finish=resolve);
 h.nodes['[data-action="flow-refresh"]']={textContent:'从飞书更新',disabled:false,isConnected:true,setAttribute(){},removeAttribute(){}};
 const submit=h.nodes['#review-chat-form [type="submit"]']={disabled:false,isConnected:true};
 const field=h.nodes['#review-message']={value:'再看一下开头'};
 h.c.crypto=require('node:crypto').webcrypto;h.c.TextEncoder=TextEncoder;
 h.run("ready=()=>true;reviewState.drafts.a='再看一下开头';detail.versions[0].package.source={kind:'feishu'};render=async()=>{detail.versions.push({id:'av2',number:2,package:{source:{kind:'feishu'}}});detail.current_version_id='av2'}");
 const html=h.run('workflowPanel()');
 assert.match(html.split('<details')[0],/data-action="flow-refresh"[^>]*>从飞书更新/);
 assert.equal(html.match(/data-action="flow-refresh"/g).length,1);
 h.c.api=async(path,payload)=>{calls.push({path,payload});return path==='/api/review/refresh'?pending:{id:'answer'}};
 const reading=h.run('workflowRefresh()');
 assert.equal(submit.disabled,true);
 assert.equal(h.nodes['[data-action="flow-refresh"]'].textContent,'正在读取…');
 finish({read:{},changed:true,version_id:'av2'});
 await reading;
 assert.equal(submit.disabled,false);assert.equal(h.run('reviewState.drafts.a'),field.value);
 h.run('render=async()=>{}');
 await h.run('workflowChatSend(document.querySelector("#review-message").value)');
 assert.deepEqual(calls.map(x=>x.path),['/api/review/refresh','/api/review/chat']);
 assert.equal(calls[0].payload.base_version_id,'av1');assert.equal(calls[1].payload.base_version_id,'av2');
 assert.equal(calls[1].payload.message,'再看一下开头');
});

test('failed updates release the composer, preserve the draft and do not start a review',async()=>{
 const h=setup(),paths=[];
 const submit=h.nodes['#review-chat-form [type="submit"]']={disabled:false,isConnected:true};
 h.run("reviewState.drafts.a='保留的问题'");
 h.c.api=async path=>{paths.push(path);throw Error('读取飞书失败')};
 await assert.rejects(h.run('workflowRefresh()'),/读取飞书失败/);
 assert.equal(submit.disabled,false);
 assert.deepEqual(paths,['/api/review/refresh']);
 assert.equal(h.run('detail.current_version_id'),'av1');assert.equal(h.run('reviewState.drafts.a'),'保留的问题');
});

test('a newer concurrent edit stops the automatic follow-up before the model can receive a different version',async()=>{
 const h=setup(),paths=[],messages=[];
 h.run("ready=()=>true;workflowSource=()=>({kind:'feishu'});render=async()=>{detail.current_version_id='v3';detail.versions.push({id:'v3',number:3})}");
 h.c.api=async path=>{paths.push(path);return {read:{},changed:true,version_id:'v2'}};
 h.c.toast=message=>messages.push(message);
 await h.run("workflowChatSend('请复核最新稿')");
 assert.deepEqual(paths,['/api/review/refresh']);
 assert.match(messages[0],/V3/);
});

test('Enter sends once while Chinese composition and Shift+Enter keep editing',()=>{
 const h=setup();let sends=0;
 h.nodes['#review-chat-form']={querySelector:()=>({disabled:false}),requestSubmit:()=>sends++};
 const press=flags=>{for(const f of h.listeners.keydown)f({key:'Enter',target:{id:'review-message',value:'看看封面',closest:()=>null,matches:()=>false},preventDefault(){},...flags})};
 press({isComposing:true});press({keyCode:229});press({shiftKey:true});press({repeat:true});
 assert.equal(sends,0);
 press({});assert.equal(sends,1);
});

test('opening a Feishu link waits for sheet choice or partial coverage before saving',async()=>{
 const h=setup(),form={isConnected:true};
 h.c.form=form;
 h.nodes['#review-intake-status']={};
 h.run("reviewState.intake={isNew:true,mode:'feishu'};let saves=0;reviewSaveIntake=async()=>saves++;reviewReadFeishu=async()=>{}");
 await h.run('reviewOpenIntake(form)');assert.equal(h.run('saves'),0);
 h.run("reviewReadFeishu=async()=>{reviewState.intake.result={content:'正文',coverage:{images:false}}}");
 await h.run('reviewOpenIntake(form)');assert.equal(h.run('saves'),0);
 await h.run('reviewOpenIntake(form)');assert.equal(h.run('saves'),1);
});

test('revision intake is bound to the current manuscript and creation shows only new manuscript fields',()=>{
 const h=setup();
 h.run("reviewIntake('file',false)");
 assert.equal(h.c.dialog.title,'手动导入新版');
 assert.match(h.c.dialog.body,/甲的稿件/);
 assert.doesNotMatch(h.c.dialog.body,/data-action="review-intake-destination"|id="script-creator"/);
 h.run("reviewIntake('file',true)");
 assert.match(h.c.dialog.body,/id="script-creator"/);
 assert.doesNotMatch(h.c.dialog.body,/data-action="review-intake-destination"/);
});

test('new manuscript entry creates a new id without adopting the previously open script read',async()=>{
 const h=setup(),requests=[];
 h.run(`reviewState.intake={isNew:true,mode:'feishu',scriptId:'a',base:'av1',reading:false,result:{content:'乙的正文',sheets:[],source:{kind:'feishu',name:'乙的新稿'},read_id:'old-script-read',comments:[]}}`);
 h.c.api=async(path,data)=>{requests.push({path,data});return {id:'b'}};
 h.c.form={values:{project_id:'p',creator_id:'author',title:'乙的新稿'}};
 await h.run('reviewSaveIntake(form)');
 assert.deepEqual(requests.map(r=>r.path),['/api/scripts']);
 assert.equal(requests[0].data.package.body,'乙的正文');assert.equal(requests[0].data.script_id,undefined);
 assert.equal(h.c.destination,'#script/b');assert.equal(h.run('detail.current_version_id'),'av1');
});

test('an explicit revision retains the manuscript id and optimistic version check',async()=>{
 const h=setup(),requests=[];
 h.run(`reviewState.intake={isNew:false,mode:'file',scriptId:'a',base:'av1',reading:false,result:{content:'甲的修订正文',sheets:[],source:{kind:'file',name:'下一版.docx'}}};render=async()=>{}`);
 h.c.api=async(path,data)=>{requests.push({path,data});return {id:'read'}};h.c.form={values:{}};
 await h.run('reviewSaveIntake(form)');
 assert.deepEqual(requests.map(r=>r.path),['/api/review/capture']);
 assert.equal(requests[0].data.adopt,true);
 for(const r of requests){assert.equal(r.data.script_id,'a');assert.equal(r.data.base_version_id,'av1')}
});

test('switching scripts displays only that script conversation and restores its own unsent draft',()=>{
 const h=setup();
 h.run(`const makeRun=(id,sid,text)=>({id,script_id:sid,status:'completed',snapshot:{version:{id:sid+'v1',number:1},instruction:text,script:{}},steps:[{stage:'审核对话',content:text+'答复'}]});`);
 h.run(`detail.runs=[makeRun('ra','a','甲的对话')];reviewState.drafts.a='甲未发送';reviewState.drafts.b='乙未发送';savedA=detail;`);
 assert.match(h.run('reviewAgent()'),/甲的对话/);
 h.run(`detail={...savedA,id:'b',current_version_id:'bv1',runs:[makeRun('rb','b','乙的对话')]}`);
 const second=h.run('reviewAgent()');assert.match(second,/乙的对话/);assert.match(second,/乙未发送/);assert.doesNotMatch(second,/甲的对话|甲未发送/);
 h.run('detail=savedA');const first=h.run('reviewAgent()');assert.match(first,/甲的对话/);assert.match(first,/甲未发送/);assert.doesNotMatch(first,/乙的对话|乙未发送/);
});

test('the primary review action sends the exact typed instruction, falling back only for empty text',async()=>{
 const h=setup(),sent=[];
 const box={value:'只核对价格与日期'};
 h.nodes['#review-message']=box;
 h.c.reviewSend=async message=>sent.push(message);
 const button={dataset:{action:'review-start'}};
 const target={closest:selector=>selector==='[data-action]'?button:null};
 for(const handler of h.listeners.click)await handler({target});
 assert.deepEqual(sent,['只核对价格与日期']);
 assert.equal(box.value,sent[0]);
 box.value=' ';
 for(const handler of h.listeners.click)await handler({target});
 assert.match(sent[1],/先检查卖点/);
});

test('switching import methods preserves paste text and the selected destination fields',()=>{
 const h=setup();
 h.run("reviewIntake('paste',true)");
 h.nodes['.review-intake-input']={};h.nodes['#review-intake-preview']={};h.nodes['#review-intake-status']={};
 h.nodes['#review-paste']={value:'正文草稿'};h.nodes['#field-title']={value:'我的稿件'};
 h.nodes['#script-project']={value:'selected-project'};h.nodes['#script-creator']={value:'existing'};
 h.run("reviewSwitchSource('file')");
 h.nodes['#review-paste']={value:''};
 h.run("reviewSwitchSource('paste')");
 assert.equal(h.nodes['#review-paste'].value,'正文草稿');
 assert.equal(h.nodes['#script-project'].value,'selected-project');
 assert.equal(h.nodes['#script-creator'].value,'existing');
 assert.equal(h.nodes['#field-title'].value,'我的稿件');
});

test('quick creator and manuscript are submitted in one retryable request',async()=>{
 const h=setup(),requests=[];
 h.run("reviewState.intake={isNew:true,mode:'paste',requestId:'stable-request'}");
 h.nodes['#review-paste']={value:'正文'};
 h.c.api=async(path,data)=>{requests.push({path,data});return {id:'b'}};
 h.c.form={values:{project_id:'p',creator_id:'old-id',new_creator_name:' 新达人 ',title:'稿件'}};
 await h.run('reviewSaveIntake(form)');
 assert.deepEqual(requests.map(r=>r.path),['/api/scripts']);
 assert.equal(requests[0].data.new_creator_name,'新达人');
 assert.equal(requests[0].data.creator_id,undefined);
 assert.equal(requests[0].data.request_id,'stable-request');
});

test('paste suggests the first nonblank line and keeps an edited title',()=>{
 const h=setup(),title={value:''},paste={value:'\n 春季冷萃 \n正文'};
 h.run("reviewIntake('paste',true)");
 h.nodes['#field-title']=title;h.nodes['#review-paste']=paste;
 h.run("updateIntakeTitle(reviewState.intake,pastedIntakeTitle($('#review-paste').value))");
 assert.equal(title.value,'春季冷萃');
 title.value='我改过的稿名';paste.value='新首行\n正文';
 h.run("updateIntakeTitle(reviewState.intake,pastedIntakeTitle($('#review-paste').value))");
 assert.equal(title.value,'我改过的稿名');
});

function stagedFileDialog(){
 const h=setup(),discarded=[];
 h.c.api=async(path,body)=>{assert.equal(path,'/api/intake/discard');discarded.push(body.token)};
 h.run("reviewIntake('file',true)");
 h.nodes['.review-intake-input']={};h.nodes['#review-paste']={value:''};
 h.nodes['#field-title']={value:''};h.nodes['#review-intake-status']={};
 h.nodes['#review-intake-preview']={innerHTML:'',insertAdjacentHTML(where,html){this.innerHTML+=html}};
 h.run(`Object.assign(reviewState.intake,{file:{name:'原件.txt'},fileExpiresAt:Date.now()+60000});
   reviewIntakeResult({content:'第一个文件',sheets:[],source:{name:'原件.txt',kind:'file',preview_token:'staged-file'}},reviewState.intake)`);
 return {h,discarded};
}

test('a staged file survives switching sources, can be restored without rereading and is discarded on close from paste',()=>{
 const {h,discarded}=stagedFileDialog();
 h.run("reviewSwitchSource('paste')");
 assert.equal(h.run('reviewState.intake.result'),null);
 h.nodes['#review-paste'].value='另一篇纯文字稿';
 h.run("reviewSwitchSource('file')");
 assert.equal(h.run('reviewState.intake.result.source.preview_token'),'staged-file');
 assert.match(h.nodes['#review-intake-preview'].innerHTML,/第一个文件/);
 assert.equal(h.nodes['#field-title'].value,'原件.txt');
 assert.deepEqual(discarded,[]);
 h.run("reviewSwitchSource('paste');discardIntakePreview(reviewState.intake)");
 assert.deepEqual(discarded,['staged-file']);
 assert.equal(h.run('reviewState.intake.file'),null);
});

test('an expired staged file offers rereading the retained file and range instead of submitting stale content',()=>{
 const {h,discarded}=stagedFileDialog();
 h.run("reviewSwitchSource('paste');reviewState.intake.fileExpiresAt=Date.now()-1000;reviewState.intake.retryHidden=['隐藏表'];reviewSwitchSource('file')");
 assert.equal(h.run('reviewState.intake.result'),null);
 assert.deepEqual(discarded,['staged-file']);
 assert.equal(h.run('reviewState.intake.file.name'),'原件.txt');
 assert.equal(h.run('reviewState.intake.retryHidden[0]'),'隐藏表');
 assert.match(h.nodes['#review-intake-status'].textContent,/已过期/);
 assert.match(h.nodes['#review-intake-preview'].innerHTML,/review-retry-scope/);
});

test('an import returning after the dialog closed releases its token and does not replace the new dialog',async()=>{
 const {h}=stagedFileDialog(),discarded=[];
 let stageResolve,reading;
 const started=new Promise(resolve=>{reading=resolve});
 h.c.btoa=s=>Buffer.from(s,'binary').toString('base64');
 h.c.api=async(path,body)=>{
  if(path==='/api/intake/discard'){discarded.push(body.token);return}
  reading();return new Promise(resolve=>{stageResolve=resolve});
 };
 const pending=h.run("reviewReadFile({name:'替换.txt',size:1,arrayBuffer:async()=>new Uint8Array([65]).buffer})");
 await started;
 h.run("discardIntakePreview(reviewState.intake);reviewState.intake={mode:'paste',reading:false}");
 stageResolve({source:{preview_token:'arrived-late'}});
 await pending;
 assert.deepEqual(discarded,['staged-file','arrived-late']);
 assert.equal(h.run('reviewState.intake.mode'),'paste');
 assert.equal(h.run('reviewState.intake.result'),undefined);
});

test('project without a creator requires the creator name and hides the empty selector',()=>{
 const h=setup(),row={},select={closest:()=>row};
 h.nodes['#script-creator']=select;h.nodes['#new-creator-name']={value:''};h.nodes['#new-creator-label']={};
 h.run("updateIntakeCreator('empty')");
 assert.equal(select.disabled,true);assert.equal(row.hidden,true);
 assert.equal(h.nodes['#new-creator-name'].required,true);
 h.run("updateIntakeCreator('p')");
 assert.equal(select.required,true);assert.equal(row.hidden,false);
 assert.equal(h.nodes['#new-creator-name'].required,false);
});

test('updating a Feishu manuscript opens its retained source and read options without reading or saving',async()=>{
 const h=setup();let requests=0;h.c.api=async()=>{requests++};
 h.run(`currentPackage().source={kind:'file',name:'old.docx'};detail.review_workflow.context.source_read_id='current-read';detail.review_workflow.reads=[{id:'current-read',identity:'app',source:{kind:'feishu',url:'https://example.feishu.cn/sheets/current?sheet=sheet2&x=1',name:'门店版',sheet_id:'sheet2',range:'sheet2!A3:D20'}}]`);
 const button={dataset:{action:'review-intake',target:'revision'}},target={closest:s=>s==='[data-action]'?button:null};
 for(const click of h.listeners.click)await click({target});
 assert.equal(h.run('reviewState.intake.mode'),'feishu');
 assert.match(h.c.dialog.body,/id="field-url"[^>]*value="https:\/\/example.feishu.cn\/sheets\/current\?sheet=sheet2&amp;x=1"/);
 assert.match(h.c.dialog.body,/<option value="app" selected>/);
 assert.match(h.c.dialog.body,/id="review-range"[^>]*value="A3:D20"/);
 assert.match(h.c.dialog.body,/id="review-remote-sheet"[\s\S]*?<option value="sheet2"[^>]*>门店版<\/option>/);
 assert.equal(h.run('reviewState.intake.result'),null);assert.equal(requests,0);
 assert.equal(h.run('detail.current_version_id'),'av1');
});

test('reopening an automatic Feishu sheet read leaves the range open for newly added rows',()=>{
 const h=setup();
 h.run("currentPackage().source={kind:'feishu',url:'https://example.feishu.cn/sheets/auto',sheet_id:'s1',range:'s1!A1:B3',requested_range:''};reviewIntake()");
 assert.equal(h.run('reviewState.intake.feishuRange'),'');
});

test('new manuscript and explicitly chosen source do not inherit the current manuscript Feishu source',()=>{
 const h=setup();
 h.run(`currentPackage().source={kind:'feishu',url:'https://example.feishu.cn/docx/private-old'};reviewIntake()`);
 h.run(`reviewIntake('feishu',true)`);
 assert.equal(h.run('reviewState.intake.isNew'),true);
 assert.doesNotMatch(h.c.dialog.body,/private-old/);
 assert.match(h.c.dialog.body,/id="field-url"[^>]*value=""/);
 h.run(`reviewIntake('file',false)`);assert.equal(h.run('reviewState.intake.mode'),'file');
 h.run(`reviewState.intake=null;currentPackage().source={kind:'file',name:'稿件.docx'};reviewIntake()`);
 assert.equal(h.run('reviewState.intake.mode'),'file');
 h.run(`reviewState.intake=null;currentPackage().source={kind:'paste'};reviewIntake()`);
 assert.equal(h.run('reviewState.intake.mode'),'paste');
});

test('switching away from Feishu and back preserves the edited identity sheet and range',()=>{
 const h=setup();h.run(`reviewIntake('feishu',false)`);
 h.nodes['.review-intake-input']={};h.nodes['#review-intake-preview']={};h.nodes['#review-intake-status']={};h.nodes['#review-paste']={value:''};
 h.nodes['#field-url']={value:'https://example.feishu.cn/sheets/edited'};
 h.nodes['#review-identity']={value:'app'};h.nodes['#review-range']={value:'B2:F20'};
 h.nodes['#review-remote-sheet']={value:'edited-sheet',selectedOptions:[{textContent:'修改后的表'}]};
 h.run(`reviewSwitchSource('paste');reviewSwitchSource('feishu')`);
 const html=h.nodes['.review-intake-input'].innerHTML;
 assert.match(html,/value="https:\/\/example.feishu.cn\/sheets\/edited"/);
 assert.match(html,/<option value="app" selected>/);
 assert.match(html,/id="review-range"[^>]*value="B2:F20"/);
 assert.match(html,/<option value="edited-sheet"[^>]*>修改后的表<\/option>/);
});
