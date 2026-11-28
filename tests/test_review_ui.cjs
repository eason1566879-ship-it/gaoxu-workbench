const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
function setup(){
 const listeners={};
 const nodes={'#app':{},'#modal-root':{children:[]},'#toast-root':{}};
 const context=vm.createContext({listeners,crypto:require('node:crypto').webcrypto,TextEncoder,document:{documentElement:{dataset:{},style:{}},querySelector:s=>nodes[s]||null,querySelectorAll:()=>[],addEventListener(type,fn){(listeners[type]??=[]).push(fn)}},window:{addEventListener(){}},location:{hash:'#script/s'},setTimeout(){},clearTimeout(){},setInterval(){},URL,Date,console});
 for(const file of ['app.js','manuscript-fields.js','note-ui.js','delivery-ui.js','review-ui.js'])vm.runInContext(fs.readFileSync(path.join(__dirname,'../static',file),'utf8').replace(/\nboot\(\);\s*$/,''),context);
 vm.runInContext(`S={skills:[],settings:{},projects:[{id:'p',name:'项目'}]};detail={id:'s',title:'稿件',project_id:'p',current_version_id:'v',project:{name:'项目',brief:'brief'},creator:{name:'作者'},matching_cases:[],runs:[],versions:[{id:'v',number:1,package:{body:'测试',publish_title:'标题',asset_ids:[],tags:[],content_type:'script'}}],delivery:{rounds:[]}}`,context);
 return context;
}

test('chat replies render real lists, headings and literal examples',()=>{
 const c=setup();c.answer='## 修改要点\n- **时间**保留\n- 使用 `**原话**`\n\n3. 复核\n\n```\n<example>\n```';
 const html=vm.runInContext('reviewRichText(answer)',c);
 assert.match(html,/<h4>修改要点<\/h4><ul><li><strong>时间<\/strong>保留<\/li><li>使用 <code>\*\*原话\*\*<\/code><\/li><\/ul>/);
 assert.match(html,/<ol><li value="3">复核<\/li><\/ol>/);
 assert.match(html,/<pre><code>&lt;example&gt;<\/code><\/pre>/);
});

test('a reply discloses omitted conversation outside its collapsed execution record',()=>{
 const c=setup();
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/model-controls-ui.js'),'utf8'),c);
 c.run={status:'completed',steps:[{stage:'AI 执行信息',content:JSON.stringify({history_notice:'有 100 轮历史未带入。原始对话已保留。'})}]};
 assert.match(vm.runInContext('reviewActivity(run)',c),/<\/details><p[^>]*>有 100 轮历史未带入。原始对话已保留。<\/p>/);
});
test('review activity expands while running, then shows the actual duration and saved steps',()=>{
 const c=setup();
 const run={created_at:'2026-11-27T02:00:00Z',finished_at:'2026-11-27T02:03:09Z',
   activity:[{at:'2026-11-27T02:00:06Z',label:'检索了项目案例'}],status:'completed'};
 c.run=run;
 const done=vm.runInContext('reviewActivity(run)',c);
 assert.match(done,/用时 3 分 9 秒/);assert.match(done,/检索了项目案例/);assert.doesNotMatch(done,/ open/);
 run.status='running';run.stage='审核脚本';
 const active=vm.runInContext('reviewActivity(run)',c);
 assert.match(active,/class="review-activity" open/);assert.match(active,/审核脚本/);
 const summary={textContent:''},steps={innerHTML:''};
 const panel={open:false,querySelector:selector=>selector==='ol'?steps:summary};
 c.turn={querySelector:()=>panel};
 run.activity.push({at:'2026-11-27T02:00:09Z',label:'调用工具查阅了稿件资料'});
 run.activity.push({at:'2026-11-27T02:00:10Z',label:'已匹配 2 份认可样稿'});
 vm.runInContext('refreshReviewActivity(turn,run)',c);
 assert.match(steps.innerHTML,/调用工具查阅了稿件资料/);
 assert.match(steps.innerHTML,/已匹配 2 份认可样稿/);
 assert.match(summary.textContent,/审核脚本/);
 assert.equal(panel.open,false);
 run.activity=[{at:'2026-11-27T02:00:10Z',label:'未匹配到适用的认可样稿'}];
 assert.match(vm.runInContext('reviewActivity(run)',c),/未匹配到适用的认可样稿/);
 run.status='failed';run.activity=[];run.snapshot={style_references:[{title:'当前候选'}]};
 assert.match(vm.runInContext('reviewActivity(run)',c),/执行失败 · 3 分 9 秒/);
 assert.doesNotMatch(vm.runInContext('reviewActivity(run)',c),/检索了项目案例|认可样稿|当前候选/);
});

test('unsent skill choices survive navigation, browser restart and an explicit empty selection',async()=>{
 const saved=new Map(),values=new Map();
 const local={getItem:k=>values.get(k)??null,setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k)};
 function open(id,storage=local){
   const c=setup();c.localStorage=storage;c.scriptId=id;c.saved=saved;
   vm.runInContext(`api=async(path,{script_id,skill_ids})=>{if(path!=='/api/skills/selection')throw Error(path);saved.set(script_id,Array.from(skill_ids))};
     detail.id=scriptId;S.skills=[{id:'g',enabled:1},{id:'p1',project_id:'p',enabled:1}];
     detail.manual_skill_ids=saved.get(scriptId)??null;detail.last_manual_skill_ids=['p1'];restoreReviewChoices(detail)`,c);
   return c;
 }
 const choice=c=>Array.from(vm.runInContext('ui.selectedSkills',c));
 const a=open('a');assert.deepEqual(choice(a),['p1']);
 await vm.runInContext("reviewQuickSkillToggle('g');skillChoiceWrites.get(skillChoiceKey(detail))",a);
 assert.deepEqual(choice(open('a',{})),['p1','g']);
 const b=open('b');assert.deepEqual(choice(b),['p1']);
 await vm.runInContext("reviewQuickSkillToggle('p1');skillChoiceWrites.get(skillChoiceKey(detail))",b);
 assert.deepEqual(choice(open('b',{})),[]);
 assert.deepEqual(choice(open('a')),['p1','g']);
});

test('image scope failure has one actionable authorization entry while preserving selected identity',()=>{
 const c=setup();
 vm.runInContext("reviewState.intake={feishuIdentity:'app'}",c);
 c.result={source:{kind:'feishu'},image_auth_required:true,coverage:{images:false,image_total:5,image_count:0,comments:'read',comment_count:0,image_errors:['配图 1：图片读取权限不足','配图 2：图片读取权限不足']}};
 const html=vm.runInContext('reviewReadCoverage(result)',c);
 assert.match(html,/data-action="connect-reauthorize"/);
 assert.equal((html.match(/图片读取权限不足/g)||[]).length,1);
 assert.equal(vm.runInContext('reviewState.intake.feishuIdentity',c),'app');
});

test('composer keeps its draft and opens scoped skills directly from the plus control',()=>{
 const c=setup();
 vm.runInContext(`S.skills=[{id:'a',name:'通用规则',enabled:true,content:'表达检查'},{id:'b',name:'项目规则',project_id:'p',enabled:true,content:'本项目'},{id:'c',name:'别的项目',project_id:'other',enabled:true,content:''},{id:'d',name:'已停用',enabled:false,content:''}];reviewState.drafts.s='未发送内容';`,c);
 const html=vm.runInContext('reviewAgent()',c);
 const settings=vm.runInContext('reviewSettingsBody()',c);
 assert.match(html,/未发送内容/);assert.match(html,/对话选项/);
 assert.match(html,/review-composer-skills/);assert.doesNotMatch(html,/自动匹配/);
 assert.match(html,/aria-label="选择审稿 Skill"/);
 assert.match(html,/通用规则/);assert.match(html,/项目规则/);
 assert.doesNotMatch(html,/别的项目|已停用/);
 assert.doesNotMatch(settings,/review-composer-skills|review-quick-options/);
});

test('quick selection applies immediately, supports removal, and caps at twelve',()=>{
 const c=setup();
 vm.runInContext(`S.skills=Array.from({length:13},(_,i)=>({id:'s'+i,name:'技能'+i,enabled:true,content:''}));reviewState.drafts.s='保留草稿';reviewQuickSkillToggle('s0');`,c);
 assert.equal(vm.runInContext('ui.selectedSkills.join()',c),'s0');
 assert.match(vm.runInContext('reviewComposerSkillChips()',c),/移除技能0/);
 vm.runInContext(`reviewQuickSkillToggle('s0')`,c);
 assert.equal(vm.runInContext('ui.selectedSkills.length',c),0);
 assert.match(vm.runInContext('reviewComposerSkillChips()',c),/暂未选择 Skill/);
 vm.runInContext(`ui.selectedSkills=Array.from({length:12},(_,i)=>'s'+i)`,c);
 assert.throws(()=>vm.runInContext(`reviewQuickSkillToggle('s12')`,c),/12/);
 assert.equal(vm.runInContext('ui.selectedSkills.length',c),12);
 assert.throws(()=>vm.runInContext(`reviewQuickSkillToggle('unknown')`,c),/不可用/);
 assert.doesNotMatch(vm.runInContext('reviewSkillOptions()',c),/自动匹配/);
 assert.equal(vm.runInContext('reviewState.drafts.s',c),'保留草稿');
});
test('sheet content is escaped and sparse cells stay in place',()=>{
 const c=setup();const html=vm.runInContext(`reviewTable({name:'稿件',start_row:1,start_col:1,rows:[['镜头','','口播'],['1','','<img src=x onerror=alert(1)>']]},0,false)`,c);
 assert.ok(html.includes('&lt;img'));assert.ok(!html.includes('<img'));
 assert.ok(html.includes('C2'));assert.ok(html.includes('B2'));
});

test('manuscript omits a repeated task title but keeps a distinct publishing title',()=>{
 const c=setup();
 vm.runInContext("currentPackage().publish_title=detail.title",c);
 assert.doesNotMatch(vm.runInContext('reviewDocument()',c),/<h2>稿件<\/h2>/);
 vm.runInContext("currentPackage().publish_title='真正的发布标题 <script>'",c);
 const html=vm.runInContext('reviewDocument()',c);
 assert.match(html,/<h2>真正的发布标题 &lt;script&gt;<\/h2>/);
 assert.doesNotMatch(html,/<script>/);
});

test('Feishu image placeholders render inline once and retain text on both sides',()=>{
 const c=setup();
 vm.runInContext(`currentPackage().body='开头\\npicture.png\\n结尾';detail.current_media=[{id:'embedded:f:0',kind:'image',embedded:true,name:'picture.png',preview_url:'/api/review/file/f?image=0',metadata:{placeholder:'picture.png'}}]`,c);
 const html=vm.runInContext('reviewDocument()',c);
 assert.equal((html.match(/<img /g)||[]).length,1);
 assert.ok(html.indexOf('开头')<html.indexOf('<img '));
 assert.ok(html.indexOf('<img ')<html.indexOf('结尾'));
 assert.match(html,/src="\/api\/review\/file\/f\?image=0"/);
 vm.runInContext(`currentPackage().body='正文中提到 picture.png，并非独立图片位置'`,c);
 const fallback=vm.runInContext('reviewDocument()',c);
 assert.match(fallback,/正文中提到 picture.png/);
 assert.equal((fallback.match(/<img /g)||[]).length,1);
});

test('compact manuscript tools preserve sheet selection and editable cell coordinates',()=>{
 const c=setup();
 vm.runInContext(`currentPackage().sheets=[{name:'第一页',rows:[['原稿']]},{name:'第二页',start_row:3,start_col:2,rows:[['镜头','口播'],['1','产品介绍']]}];reviewState.sheet=1`,c);
 const html=vm.runInContext('reviewDocument()',c);
 assert.match(html,/<select id="review-sheet">/);
 assert.match(html,/<option value="1" selected>第二页<\/option>/);
 assert.match(html,/产品介绍/);assert.doesNotMatch(html,/<td[^>]*>原稿<\/td>/);
 vm.runInContext('reviewState.editing=true',c);
 const editing=vm.runInContext('reviewDocument()',c);
 assert.match(editing,/class="review-cell note-field"/);
 assert.match(editing,/data-action="review-save"/);
 assert.match(editing,/id="edit-note"/);
});

test('photo references use the model’s numbering across inline and gallery images',()=>{
 const c=setup();
 vm.runInContext(`currentPackage().body='正文\\nshared.png\\nshared.png';currentPackage().source={kind:'feishu',image_status:'partial',image_missing:'4–5'};
 detail.current_media=['first','second','third'].map((id,i)=>({id,kind:'image',embedded:true,metadata:{placeholder:i<2?'shared.png':''}}))`,c);
 const html=vm.runInContext('reviewDocument()',c);
 assert.deepEqual([...html.matchAll(/data-review-picture="(\d+)"/g)].map(m=>m[1]),['1','2','3']);
 assert.match(html,/当前模型未开启识图/);
 assert.match(html,/飞书原文第 4–5 张图未读取/);
 const answer=vm.runInContext(`reviewAnswerText('第2张图、配图 3、V2 配图 1、配图 9',{snapshot:{version:{id:'v',number:1}}})`,c);
 assert.equal((answer.match(/class="btn picture-reference"/g)||[]).length,2);
 assert.equal((answer.match(/class="btn studio-photo"/g)||[]).length,2);
 assert.match(vm.runInContext(`reviewAnswerText('第二张图与图 2',{snapshot:{version:{id:'v',number:1}}})`,c),/回答提及的配图/);
 assert.doesNotMatch(vm.runInContext(`reviewAnswerText('配图 2',{snapshot:{version:{id:'old',number:1}}})`,c),/review-locate-picture/);
});

test('asking about a photo retains the existing draft, binds its version and ignores duplicate clicks',()=>{
 const c=setup();
 const input={value:'字太小了',selectionStart:0,maxLength:10000,focus(){},scrollIntoView(){},
  setRangeText(text,start,end){this.value=this.value.slice(0,start)+text+this.value.slice(end)}};
 c.document.querySelector=s=>s==='#review-message'?input:null;
 vm.runInContext(`detail.current_media=[{id:'image',kind:'image'}];reviewAskPicture(1,'v');reviewAskPicture(1,'v')`,c);
 assert.equal(input.value,'【V1 配图 1】字太小了');
 assert.equal(vm.runInContext('reviewState.drafts.s',c),input.value);
 assert.throws(()=>vm.runInContext(`reviewAskPicture(1,'previous')`,c),/稿件已更新/);
});
test('render keeps existing navigation entry points and chat draft',()=>{
 const c=setup();vm.runInContext(`reviewState.scriptId='s';reviewState.drafts.s='还没发出去';`,c);
 const html=vm.runInContext('editorView()',c);
 for(const text of ['粘贴稿件','上传 Excel / 文件','读取飞书脚本','data-action="handoff-settings"','还没发出去','版本对比','反馈与轮次'])assert.ok(html.includes(text),text);
 assert.match(vm.runInContext('reviewSettingsBody()',c),/data-action="show-memory"/);
 assert.ok(!html.includes('全天保温'),'No synthetic sample review in production');
});
test('only actual model output is displayed, with access to its frozen context',()=>{
 const c=setup();vm.runInContext(`detail.runs=[{id:'r',status:'completed',snapshot:{version:{number:1},instruction:'审稿',skills:[],retrieval:{cases:[]}},steps:[{stage:'审核报告',content:'<script>bad()</script> **容量缺失**'}]}]`,c);
 const html=vm.runInContext('reviewConversation()',c);
 assert.ok(!html.includes('<script>'));assert.ok(html.includes('&lt;script&gt;'));
 assert.ok(html.includes('review-context'));assert.ok(html.includes('<strong>容量缺失</strong>'));
});
test('quick creator input is optional when an existing creator is selected',()=>{
 const c=setup();vm.runInContext(`S.creators=[{id:'c',project_id:'p',name:'作者'}];showModal=(title,body)=>{dialogBody=body};reviewIntake('paste',true);`,c);
 const input=c.dialogBody.match(/<input[^>]*name="new_creator_name"[^>]*>/)[0];
 assert.ok(!input.includes(' required'));
});
test('the recovered draft is labeled and displayed in its original turn',()=>{
 const c=setup();
 vm.runInContext(`detail.runs=[{id:'r',status:'failed',error:'原错误',recovered_answer:'改写后的**标题**',dialogue_draft:true,snapshot:{version:{number:1},instruction:'第一篇文章，优化一下'},steps:[]}]`,c);
 const html=vm.runInContext('reviewConversation()',c);
 assert.match(html,/对话改稿草案/);
 assert.match(html,/改写后的<strong>标题<\/strong>/);
 assert.doesNotMatch(html,/原错误|review-retry|annotation-open|flow-confirm/);
});
test('only recovered answers get the recovered activity label, while genuine failures retain retry',async()=>{
 const c=setup();
 vm.runInContext(`detail.runs=[{id:'r',status:'failed',dialogue_answer:true,recovered_answer:'先写场景，再介绍产品。',error:'审稿返回结构不正确，不能直接采用分级。',
   created_at:'2026-11-27T02:00:00Z',finished_at:'2026-11-27T02:00:30Z',snapshot:{version:{id:'v',number:1},instruction:'看下这篇文章的主要内容结构'},steps:[]}]`,c);
 const recovered=vm.runInContext('reviewConversation()',c);
 assert.match(recovered,/已恢复回答 · 30 秒/);assert.match(recovered,/先写场景，再介绍产品/);
 assert.doesNotMatch(recovered,/任务失败|执行完成|执行失败|审稿返回结构不正确|review-retry|对话改稿草案/);
 let download;
 c.Blob=Blob;c.URL={createObjectURL:blob=>{download=blob;return 'blob:export'}};
 c.document.createElement=()=>({click(){}});
 vm.runInContext('reviewDownload()',c);
 const markdown=await download.text();
 assert.match(markdown,/看下这篇文章的主要内容结构[\s\S]*先写场景，再介绍产品/);
 assert.doesNotMatch(markdown,/审稿返回结构不正确|执行失败|对话改稿草案/);
 vm.runInContext(`Object.assign(detail.runs[0],{status:'failed',recovered_answer:null,error:'连接中断'})`,c);
 const failed=vm.runInContext('reviewConversation()',c);
 assert.match(failed,/执行失败 · 30 秒/);assert.match(failed,/连接中断/);assert.match(failed,/review-retry/);
 vm.runInContext("detail.runs[0].error='本轮工具查询超过限制，已有记录已保留，请缩小审核范围。'",c);
 const limited=vm.runInContext('reviewConversation()',c);
 assert.match(limited,/调用上限，未生成回复/);assert.match(limited,/review-retry/);assert.doesNotMatch(limited,/请缩小审核范围/);
});
test('saving a sheet locks cell inputs until persistence finishes',async()=>{
 const c=setup();const cell={disabled:false};
 assert.match(vm.runInContext(`reviewTable({name:'x',rows:[['a']]},0,true)`,c),/review-cell note-field/);
 c.document.querySelectorAll=s=>s.includes('.note-field')?[cell]:[];
 let resolve;c.pending=new Promise(r=>resolve=r);
 vm.runInContext('result=lockEditor(async()=>pending)',c);
 assert.equal(cell.disabled,true);resolve();await c.result;assert.equal(cell.disabled,false);
});
test('a new chat draft typed during submission survives success',async()=>{
 const c=setup();let resolve;c.pending=new Promise(r=>resolve=r);
 vm.runInContext(`S.settings={api_key_set:true,model:'mock'};api=async()=>pending;refresh=async()=>{};render=async()=>{};result=reviewSend('first');reviewState.drafts.s='second';`,c);
 resolve({id:'run'});await c.result;
 assert.equal(vm.runInContext('reviewState.drafts.s',c),'second');
});
test('finalize uses this conversation once, preserving the unsent draft, images and composer preferences',async()=>{
 const c=setup(),calls=[];
 c.api=async(path,data)=>{calls.push([path,JSON.parse(JSON.stringify(data))]);return {id:'run'}};
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/model-controls-ui.js'),'utf8'),c);
 await vm.runInContext(`S.settings={api_key_set:true,model:'mock'};refresh=async()=>{};render=async()=>{};
   reviewState.drafts.s='等下再发';reviewImageDrafts.set('s',[{id:'image',name:'配图',key:'k'}]);
   saveComposerPrefs({use_history:false,use_project_memory:false});
   reviewSend('结合本次对话，整理第3篇的最终稿。',false,{finalize:true})`,c);
 assert.equal(calls.length,1);assert.equal(calls[0][0],'/api/review/chat');
 const payload=calls[0][1];assert.equal(payload.use_history,true);assert.equal(payload.use_project_memory,false);
 assert.equal(payload.chat_image_ids,undefined);
 assert.equal(vm.runInContext('reviewState.drafts.s',c),'等下再发');
 assert.equal(vm.runInContext('reviewImagesFor("s")[0].id',c),'image');
 assert.equal(vm.runInContext('reviewTurnOptions().use_history',c),false);
});
test('clipboard images stay with their manuscript and Enter can submit an image by itself',()=>{
 const c=setup(),tray={innerHTML:''},file=new Blob(['pixels'],{type:'image/png'});
 const input={id:'review-message',value:'ab',maxLength:10000,selectionStart:1,selectionEnd:2,matches:()=>false,
  setRangeText(text,start,end){this.value=this.value.slice(0,start)+text+this.value.slice(end)}};
 let submits=0,intercepted=0;
 const form={querySelector:()=>({disabled:false}),requestSubmit:()=>submits++};
 const lookup=c.document.querySelector;
 c.document.querySelector=selector=>selector==='#review-chat-images'?tray:selector==='#review-chat-form'?form:lookup(selector);
 const paste=(files,text)=>c.listeners.paste.forEach(fn=>fn({target:input,preventDefault(){intercepted++},clipboardData:{files,getData:()=>text}}));
 paste([],'plain');assert.equal(intercepted,0);
 paste([file],'图');assert.equal(intercepted,1);assert.equal(input.value,'a图');
 assert.match(tray.innerHTML,/blob:/);assert.match(tray.innerHTML,/移除/);assert.match(tray.innerHTML,/切换到支持图片输入/);
 vm.runInContext("detail.id='other';renderReviewImages('other')",c);assert.equal(tray.innerHTML,'');
 vm.runInContext("detail.id='s';renderReviewImages('s')",c);assert.match(tray.innerHTML,/<img/);
 input.value='';
 const press=extra=>c.listeners.keydown.forEach(fn=>fn({key:'Enter',target:input,preventDefault(){},...extra}));
 press({shiftKey:true});press({isComposing:true});press({keyCode:229});press({repeat:true});assert.equal(submits,0);
 press({});assert.equal(submits,1);
 vm.runInContext("removeReviewImages('s',reviewImagesFor('s'),true)",c);press({});assert.equal(submits,1);assert.equal(tray.innerHTML,'');
});
test('image-only sends check vision and reuse uploaded pixels and request ID after a lost receipt',async()=>{
 const c=setup(),uploads=[],requests=[];
 const file=new Blob(['pixels'],{type:'image/png'});c.file=file;
 vm.runInContext("reviewImageDrafts.set('s',[{file,key:'clip',preview:URL.createObjectURL(file),name:'截图.png'}]);S.settings={api_key_set:true,model:'mock'}",c);
 c.uploadAsset=async(...args)=>{uploads.push(args);return {asset:{id:'asset-1'}}};
 c.api=async(path,data)=>{
  assert.equal(path,'/api/review/chat');requests.push(data);
  if(requests.length===1)throw Object.assign(new Error('lost receipt'),{unconfirmed:true});
  return {id:'run'};
 };
 await assert.rejects(vm.runInContext("reviewSend('')",c),/图片输入/);assert.equal(uploads.length,0);
 vm.runInContext('S.settings.vision_enabled=true;refresh=async()=>{};render=async()=>{};',c);
 await assert.rejects(vm.runInContext("reviewSend('')",c),/回执/);
 assert.equal(vm.runInContext("reviewImagesFor('s').length",c),1);
 await vm.runInContext("reviewSend('')",c);
 assert.equal(uploads.length,1);assert.deepEqual(uploads[0],['s','chat_image',file,'截图.png']);
 assert.equal(requests[0].message,'');assert.deepEqual(Array.from(requests[0].chat_image_ids),['asset-1']);
 assert.equal(requests[0].request_id,requests[1].request_id);assert.equal(vm.runInContext("reviewImagesFor('s').length",c),0);
});
test('a failed image turn displays its attachment and restores the same asset on retry',async()=>{
 const c=setup(),input={value:'草稿',focus(){}},tray={innerHTML:''};
 c.document.querySelector=selector=>selector==='#review-message'?input:selector==='#review-chat-images'?tray:null;
 vm.runInContext("S.settings={api_key_set:true,model:'mock',vision_enabled:true};detail.runs=[{id:'failed',status:'failed',error:'暂时中断',steps:[],snapshot:{version:{id:'v',number:1},instruction:'看图',chat_images:[{id:'a1',name:'<纸条>.png'}]}}]",c);
 const html=vm.runInContext('reviewConversation()',c);
 assert.match(html,/\/api\/assets\/a1\?preview=1/);assert.match(html,/&lt;纸条&gt;\.png/);
 c.confirm=()=>false;vm.runInContext("restoreReviewMessage('failed')",c);assert.equal(input.value,'草稿');assert.equal(tray.innerHTML,'');
 c.confirm=()=>true;vm.runInContext("restoreReviewMessage('failed')",c);assert.equal(input.value,'看图');assert.match(tray.innerHTML,/移除/);
 let accepted;const pending=new Promise(resolve=>accepted=resolve);
 c.api=async(path,data)=>{assert.equal(path,'/api/review/chat');assert.deepEqual(Array.from(data.chat_image_ids),['a1']);return pending};
 vm.runInContext("refresh=async()=>{};render=async()=>{};result=reviewSend('看图');reviewImageDrafts.set('s',[...reviewImagesFor('s'),{id:'a2',key:'new',name:'下一张'}])",c);
 accepted({id:'accepted'});await c.result;
 assert.deepEqual(Array.from(vm.runInContext("reviewImagesFor('s').map(image=>image.id)",c)),['a2']);
});
test('composer sends its displayed context, skills and model and retries only an identical turn',async()=>{
 const c=setup(),requests=[];
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/model-controls-ui.js'),'utf8'),c);
 c.api=async(path,data)=>{if(path==='/api/review/chat')requests.push(JSON.parse(JSON.stringify(data)));throw Object.assign(new Error('lost receipt'),{unconfirmed:true})};
 vm.runInContext(`S.settings={api_key_set:true,base_url:'https://example.test/v1',model:'default'};
   S.skills=[{id:'g',name:'复核',enabled:true}];ui.selectedSkills=['g'];
   saveComposerPrefs({use_history:false,use_project_memory:true,model_override:{base_url:S.settings.base_url,model:'chosen',vision_enabled:false,context_window:null}})`,c);
 const html=vm.runInContext('reviewAgent()',c);
 assert.match(html,/切换本稿模型，当前为chosen/);assert.match(html,/Skill 1/);assert.match(html,/不带历史/);
 for(let i=0;i<2;i++)await assert.rejects(vm.runInContext("reviewSend('相同要求')",c),/回执/);
 assert.deepEqual(requests[0],requests[1]);assert.deepEqual(requests[0].skill_ids,['g']);
 assert.equal(requests[0].model_override.model,'chosen');assert.equal(requests[0].use_history,false);
 assert.equal(requests[0].use_project_memory,undefined);
 vm.runInContext('saveComposerPrefs({use_history:true,use_project_memory:false})',c);
 await assert.rejects(vm.runInContext("reviewSend('相同要求')",c),/回执/);
 assert.notEqual(requests[2].request_id,requests[0].request_id);assert.equal(requests[2].use_project_memory,false);
});
test('an unanswered receipt restores the original skill choices only for its manuscript version',async()=>{
 const c=setup(),storage=new Map();
 c.sessionStorage={getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)};
 await assert.rejects(vm.runInContext(`S.settings={api_key_set:true,model:'mock'};S.skills=[{id:'manual-rule',project_id:'p',enabled:1}];ui.selectedSkills=['manual-rule'];detail.delivery.rounds=[{id:'frozen-round',status:'ready'}];
   api=async()=>{throw Object.assign(new Error('offline'),{unconfirmed:true})};reviewSend('private draft')`,c),/未收到审稿回执/);
 const fresh=setup();fresh.sessionStorage=c.sessionStorage;
 vm.runInContext('S.skills=[{id:"manual-rule",project_id:"p",enabled:1}];restoreReviewChoices({...detail,current_version_id:"other"})',fresh);
 assert.deepEqual(Array.from(vm.runInContext('ui.selectedSkills',fresh)),[]);
 vm.runInContext('restoreReviewChoices(detail)',fresh);
 assert.equal(vm.runInContext('JSON.stringify(ui.selectedSkills)',fresh),'["manual-rule"]');
 assert.equal(vm.runInContext('ui.feedbackRound',fresh),null);
 assert.ok(![...storage.values()].join(' ').includes('private draft'));
});
test('a rejected replacement file invalidates a previous accepted preview',async()=>{
 const c=setup();vm.runInContext(`reviewState.intake={result:{content:'old'},reading:false};result=reviewReadFile({name:'big.xlsx',size:6000000});`,c);
 await assert.rejects(c.result);
 assert.equal(vm.runInContext('reviewState.intake.result',c),null);
});

test('review defaults to no skill without converting the allowed catalog into manual selection',()=>{
 const c=setup();vm.runInContext(`S.skills=[{id:'g',name:'同名',content:'通用',enabled:1,project_id:null},{id:'p1',name:'同名',content:'项目规则',enabled:1,project_id:'p',is_favorite:1},{id:'q1',name:'另一项目',content:'不读取',enabled:1,project_id:'q'}]`,c);
 vm.runInContext('chosenReviewSkills()',c);assert.deepEqual(Array.from(vm.runInContext('ui.selectedSkills',c)),[]);
 vm.runInContext(`showModal=(title,body)=>{dialogBody=body};reviewSkillPicker();reviewSkillDraft.mode='manual';reviewSkillDraft.selected=['g','p1'];reviewSkillDraft.query='项目规则'`,c);
 const html=vm.runInContext('reviewSkillPickerRows()',c);
 assert.match(html,/项目 · 项目/);assert.doesNotMatch(html,/另一项目|value="g"/);
 assert.deepEqual(Array.from(vm.runInContext('reviewSkillChoice()',c)).sort(),['g','p1'],'hidden checked items survive search');
 vm.runInContext("reviewSkillDraft.query=''",c);
 const all=vm.runInContext('reviewSkillPickerRows()',c);assert.ok(all.indexOf('value="p1"')<all.indexOf('value="g"'));
});

test('run evidence shows loaded skills instead of the candidate catalog and preserves old runs',()=>{
 const c=setup();vm.runInContext(`candidate={id:'g',name:'候选',content:'候选规则',project_id:null};used={id:'k',name:'实际使用',content:'实际规则',project_id:'p',project_name:'旧项目名称'};r={snapshot:{skills:[candidate],skill_selection_mode:'auto'},steps:[{stage:'Skill 匹配',content:JSON.stringify({skills:[used],method:'AI 自动匹配'})}]}`,c);
 assert.equal(vm.runInContext('reviewSkillEvidence(r).skills[0].name',c),'实际使用');
 assert.equal(vm.runInContext('reviewSkillScope(reviewSkillEvidence(r).skills[0])',c),'项目 · 旧项目名称');
 vm.runInContext('r.steps=[]',c);assert.equal(vm.runInContext('reviewSkillEvidence(r).skills.length',c),0);
 vm.runInContext('delete r.snapshot.skill_selection_mode',c);assert.equal(vm.runInContext('reviewSkillEvidence(r).skills[0].name',c),'候选');
});

test('legacy review tool also shows the empty manual selection',()=>{
 const c=setup();vm.runInContext("S.skills=[{id:'g',name:'规则',content:'规则内容',project_id:null,enabled:1,number:1}]",c);
 const html=vm.runInContext('V1.agentPanel()',c);
 assert.doesNotMatch(html,/自动匹配/);assert.doesNotMatch(html,/name="agent-skill"/);
 vm.runInContext('showModal=(title,body)=>{dialogBody=body};reviewSkillPicker()',c);
 assert.match(c.dialogBody,/data-action="skill-library-project" data-id="p"/);
});

test('oversize manual selection is retained and cannot be silently applied',()=>{
 const c=setup();vm.runInContext("S.skills=Array.from({length:13},(_,i)=>({id:String(i),enabled:1,project_id:null}));reviewSkillDraft.mode='manual';reviewSkillDraft.selected=S.skills.map(s=>s.id)",c);
 assert.throws(()=>vm.runInContext('reviewSkillChoice()',c),/12/);
 assert.equal(vm.runInContext('reviewSkillDraft.selected.length',c),13);
});
