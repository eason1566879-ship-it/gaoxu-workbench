const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

function setup(){
 const listeners={};
 const nodes={'#app':{innerHTML:''},'#modal-root':{children:[],innerHTML:''},'#toast-root':{innerHTML:''},'#script-table':{innerHTML:''}};
 const c=vm.createContext({document:{documentElement:{dataset:{},style:{}},querySelector:s=>nodes[s]||null,querySelectorAll:()=>[],addEventListener(type,fn){(listeners[type]??=[]).push(fn)}},window:{addEventListener(){}},location:{hash:'#project/a'},setTimeout(){},clearTimeout(){},setInterval(){},URL,Date,console,structuredClone});
 const staticDir=path.join(__dirname,'../static');
 const files=Array.from(fs.readFileSync(path.join(staticDir,'index.html'),'utf8').matchAll(/<script src="\/static\/([^"]+)"/g),m=>m[1]);
 for(const file of files){vm.runInContext(fs.readFileSync(path.join(staticDir,file),'utf8').replace(/\nboot\(\);\s*$/,''),c,{filename:file});if(file==='content-forms-ui.js'){listeners.formSubmit=listeners.submit.at(-1);listeners.formClick=listeners.click.at(-1)}}
 vm.runInContext(`
 S={projects:[{id:'a',name:'品牌 A',brief:'通用要求'},{id:'b',name:'品牌 B',brief:''}],creators:[{id:'creator-a',project_id:'a',name:'小林',platform:'小红书'},{id:'creator-b',project_id:'b',name:'小周',platform:'小红书'}],content_forms:[{id:'plot',project_id:'a',name:'剧情',brief:'先有冲突，再自然植入'},{id:'review',project_id:'a',name:'测评',brief:'先说明测试条件'},{id:'tutorial',project_id:'b',name:'教程',brief:'逐步演示'}],skills:[],deleted_skills:[],cases:[],runs:[],events:[],settings:{},scripts:[
 {id:'a1',project_id:'a',title:'剧情稿一',content_form_id:'plot',content_form_name:'剧情',status:'draft',review_queue:{code:'draft',label:'待审稿'}},
 {id:'a2',project_id:'a',title:'剧情稿二',content_form_id:'plot',content_form_name:'剧情',status:'reviewed',review_queue:{code:'confirm',label:'待确认反馈'}},
 {id:'a3',project_id:'a',title:'测评稿',content_form_id:'review',content_form_name:'测评',status:'draft',review_queue:{code:'draft',label:'待审稿'}},
 {id:'a4',project_id:'a',title:'未分类稿',content_form_id:null,content_form_name:null,status:'reviewed',review_queue:{code:'waiting',label:'等待返稿'}},
 {id:'b1',project_id:'b',title:'教程稿',content_form_id:'tutorial',content_form_name:'教程',status:'draft',review_queue:{code:'draft',label:'待审稿'}}
 ].map(s=>({...s,creator_name:s.project_id==='a'?'小林':'小周',project_name:s.project_id==='a'?'品牌 A':'品牌 B',version_number:1,updated_at:'2026-11-06T00:00:00Z'}))};
 detail={id:'a1',project_id:'a',creator_id:'creator-a',title:'剧情稿一',current_version_id:'v1',content_form_id:'plot',content_form:S.content_forms[0],project:S.projects[0],creator:S.creators[0],runs:[],versions:[{id:'v1',number:1,package:{body:'稿件正文',asset_ids:[],tags:[]}}],matching_cases:[],learning:{candidates:[],memories:[],jobs:[]},delivery:{rounds:[],confirmations:[]},review_workflow:{queue:{code:'draft',label:'待审稿'},reads:[],opinions:[],stages:{script:'图文初稿 / 视频脚本'},stage:'script',context:{}}};
 `,c);
 return {c,nodes,listeners,run:code=>vm.runInContext(code,c)};
}
function scriptIds(html){return Array.from(html.matchAll(/data-action="open-script" data-id="([^"]+)"/g),m=>m[1])}
test('project memory overview includes each applicable scope without using a sample manuscript',async()=>{
 const h=setup(), list={};
 const section={open:false,dataset:{project:'a',script:'a1'},matches:s=>s==='details.desk-project-memory',querySelector:()=>list};
 const paths=[];
 h.c.api=async path=>{
  paths.push(path);
  return {memories:[
   {scope:'project',project_id:'a',enabled:true,title:'<可共享>',content:'标题要短',source:{script_id:'a1'}},
   {scope:'creator',project_id:'a',enabled:true,title:'达人专属'},
   {scope:'content_form',project_id:'a',enabled:true,title:'剧情要求',content_form_name:'剧情'},
   {scope:'personal',enabled:true,title:'个人通用'},
   {scope:'project',project_id:'b',enabled:true,title:'其他客户'},
   {scope:'project',project_id:'a',enabled:false,title:'已停用'}
  ]};
 };
 const toggle=()=>Promise.all(h.listeners.toggle.map(fn=>fn({target:section})));
 await toggle();assert.deepEqual(paths,[]);
 section.open=true;await toggle();
 assert.deepEqual(paths,['/api/project/memories?project=a&include_disabled=1']);
 assert.match(list.innerHTML,/&lt;可共享&gt;/);
 assert.match(list.innerHTML,/href="#script\/a1"/);
 assert.match(list.innerHTML,/达人专属/);
 assert.match(list.innerHTML,/个人通用/);
 assert.match(list.innerHTML,/当前内容形式 · 剧情/);
 assert.doesNotMatch(list.innerHTML,/其他客户|已停用/);
});
test('project case sheet controls use the current project and show one-click refresh after binding',()=>{
 const h=setup();
 assert.match(h.run("projectCasesPanel('a')"),/绑定飞书卡审表/);
 h.run("Object.assign(S.projects[0],{case_sheet_url:'https://example.feishu.cn/sheets/abc',case_sheet_id:'s',case_sheet_name:'渠道表',case_sheet_updated_at:'2026-11-29T00:00:00Z'})");
 assert.match(h.run("projectCasesPanel('a')"),/更新飞书表/);
 assert.doesNotMatch(h.run("projectCasesPanel('b')"),/更新飞书表|渠道表/);
});
function formChoices(html){return Object.fromEntries(Array.from(html.matchAll(/<button[^>]*data-action="content-form-select"[^>]*data-id="([^"]+)"[^>]*aria-pressed="([^"]+)"[^>]*>[\s\S]*?<small>(\d+)<\/small><\/button>/g),m=>[m[1],{selected:m[2]==='true',count:Number(m[3])}]))}

test('large case lists render a bounded page, including the last partial page',()=>{
 const h=setup();
 h.run("S.cases=Array.from({length:103},(_,i)=>({id:'id-'+i,project_id:'a',title:'案例 '+i,original:'问题描述',trigger_terms:[],enabled:true}))");
 const cases=()=>h.run("caseRows('a').html");
 assert.equal((cases().match(/class="record-row"/g)||[]).length,8);
 h.run('caseBrowser.page=13');
 assert.match(cases(),/97–103 \/ 103/);
 assert.equal((cases().match(/class="record-row"/g)||[]).length,7);
 assert.match(cases(),/案例 102/);
 assert.equal((h.run('casesView()').match(/class="case-library-note"/g)||[]).length,8);
});
function optionValues(html){return Array.from(html.matchAll(/<option value="([^"]*)"/g),m=>m[1])}

test('the full page module stack preserves source-aware update defaults and blank new intake',()=>{
 const h=setup();
 h.c.showModal=(title,body)=>{h.c.dialog={title,body};h.nodes['#modal-form']={dataset:{kind:'review-intake'}}};
 h.run(`location.hash='#script/a1';currentPackage().source={kind:'feishu',url:'https://example.feishu.cn/docx/original'};reviewIntake(undefined,false)`);
 assert.equal(h.run('reviewState.intake.mode'),'feishu');
 assert.match(h.c.dialog.body,/id="field-url"[^>]*value="https:\/\/example.feishu.cn\/docx\/original"/);
 h.run('reviewIntake(undefined,true)');
 assert.equal(h.run('reviewState.intake.mode'),'paste');
 assert.doesNotMatch(h.c.dialog.body,/docx\/original/);
 h.run(`reviewIntake('file',false)`);assert.equal(h.run('reviewState.intake.mode'),'file');
});

test('manuscript information opens current project and form requirements without replacing live drafts',()=>{
 const h=setup();
 const html=h.run('editorView()');
 assert.match(html,/data-action="review-manuscript-info"/);
 assert.doesNotMatch(html,/class="handoff-context"/);
 const editor={value:'未保存的稿件'},chat={value:'未发送的审稿要求'};
 h.nodes['#script-editor']=editor;h.nodes['#review-message']=chat;
 let shown;h.c.showModal=(title,body)=>{shown={title,body}};
 h.run("dirty=true;render=()=>{throw Error('opening information must not rerender')};detail.project.brief='最新项目要求';detail.content_form.brief='最新剧情要求';reviewManuscriptInfo()");
 assert.match(shown.body,/最新项目要求/);assert.match(shown.body,/最新剧情要求/);
 assert.match(shown.body,/data-action="edit-project"/);assert.match(shown.body,/data-action="content-form-edit"/);
 assert.equal(h.nodes['#script-editor'],editor);assert.equal(editor.value,'未保存的稿件');
 assert.equal(h.nodes['#review-message'],chat);assert.equal(chat.value,'未发送的审稿要求');
});

test('a project form shows every matching manuscript even with a legacy status filter',()=>{
 const h=setup();h.run("contentFormSelection.a='plot';ui.filter='draft'");
 const html=h.run("projectView('a')");
 assert.deepEqual(formChoices(html),{all:{selected:false,count:4},unclassified:{selected:false,count:1},plot:{selected:true,count:2},review:{selected:false,count:1}});
 assert.deepEqual(scriptIds(html),['a1','a2']);
 assert.match(html,/剧情 · 专属要求/);assert.match(html,/先有冲突，再自然植入/);
 assert.doesNotMatch(html,/逐步演示|data-id="tutorial"/);
});

test('unclassified folder retains legacy manuscripts and never guesses their form',()=>{
 const h=setup();h.run("contentFormSelection.a='unclassified'");
 const html=h.run("projectView('a')");
 assert.deepEqual(scriptIds(html),['a4']);assert.equal(formChoices(html).unclassified.selected,true);
 assert.equal(h.run("S.scripts.find(s=>s.id==='a4').content_form_id"),null);
});

test('unclassified manuscript can open the move dialog directly from its list row',async()=>{
 const h=setup();h.run("detail=null;contentFormSelection.a='unclassified';S.scripts.find(s=>s.id==='a4').current_version_id='unclassified-v2'");
 const html=h.run("projectView('a')");
 assert.match(html,/data-action="content-form-move"[^>]*data-id="a4"/);
 assert.doesNotMatch(html,/data-action="content-form-move"[^>]*data-id="a1"/);
 let shown;h.c.showModal=(...args)=>{shown=args;h.nodes['#modal-form']={dataset:{kind:args[4],id:args[5]}}};
 const el={disabled:false,dataset:{action:'content-form-move',id:'a4'}},target={closest:s=>s==='[data-action]'?el:null};
 // Exercise all registered click listeners: moving must not trigger row navigation.
 for(const fn of h.listeners.click)await fn({target});
 assert.equal(h.run('location.hash'),'#project/a');
 assert.equal(h.run('detail'),null);
 assert.equal(shown[4],'content-form-assign');assert.equal(shown[5],'a4');
 assert.equal(h.nodes['#modal-form'].dataset.base,'unclassified-v2');
 assert.deepEqual(optionValues(shown[1]),['','plot','review']);
 assert.match(shown[1],/未分类稿/);assert.doesNotMatch(shown[1],/教程/);
});

test('moving from a filtered list uses its captured version and shows the destination after saving',async()=>{
 const h=setup();h.run("detail=null;contentFormSelection.a='unclassified'");
 const requests=[],submit={disabled:false,isConnected:true};
 const form={dataset:{kind:'content-form-assign',id:'a4',base:'shown-v2',project:'a',fromList:'true'},isConnected:true,querySelector:s=>s==='[type="submit"]'?submit:null};
 h.c.FormData=class{constructor(){return new Map([['content_form_id','plot']])}};
 h.c.api=async(path,data)=>{requests.push({path,data});h.run("Object.assign(S.scripts.find(s=>s.id==='a4'),{content_form_id:'plot',content_form_name:'剧情'})");return {}};
 h.c.closeModal=()=>{};h.c.refresh=async()=>{};
 await h.listeners.formSubmit({target:form,preventDefault(){},stopImmediatePropagation(){}});
 assert.equal(requests.length,1);assert.equal(requests[0].path,'/api/script/content-form');
 assert.deepEqual(JSON.parse(JSON.stringify(requests[0].data)),{script_id:'a4',base_version_id:'shown-v2',base:{content_form_id:null},content_form_id:'plot'});
 assert.equal(h.run("selectedContentForm('a')"),'plot');
 assert.deepEqual(scriptIds(h.nodes['#app'].innerHTML),['a1','a2','a4']);
 assert.equal(submit.disabled,false);
});

test('search updates and rerenders keep the selected form while narrowing its manuscripts',async()=>{
 const h=setup();h.run("contentFormSelection.a='plot';ui.filter='confirm'");
 assert.deepEqual(scriptIds(h.run("projectView('a')")),['a1','a2']);
 const target={id:'search-scripts',value:'稿二',classList:{contains(){return false}},closest(){return null}};
 for(const fn of h.listeners.input)await fn({target});
 assert.deepEqual(scriptIds(h.nodes['#script-table'].innerHTML),['a2']);
 target.value='测评';for(const fn of h.listeners.input)await fn({target});
 assert.deepEqual(scriptIds(h.nodes['#script-table'].innerHTML),[]);
 h.run("ui.search='';ui.filter='all'");await h.run('render()');
 assert.deepEqual(scriptIds(h.nodes['#app'].innerHTML),['a1','a2']);
 assert.equal(formChoices(h.nodes['#app'].innerHTML).plot.selected,true);
});

test('form selection is scoped by project and does not restrict the global queue',()=>{
 const h=setup();h.run("contentFormSelection.a='plot';contentFormSelection.b='tutorial';location.hash='#project/b'");
 assert.deepEqual(scriptIds(h.run("projectView('b')")),['b1']);
 assert.equal(formChoices(h.run("projectView('b')")).tutorial.selected,true);
 h.run("location.hash='#project/a'");assert.deepEqual(scriptIds(h.run("projectView('a')")),['a1','a2']);
 h.run("location.hash='#overview'");assert.deepEqual(scriptIds(h.run('overview()')),['a1','a2','a3','a4','b1']);
});

test('custom form names and requirements are escaped in folders and intake options',()=>{
 const h=setup();h.run(`S.content_forms[0].name='<img src=x onerror=bad()>';S.content_forms[0].brief='<script>bad()</script>';contentFormSelection.a='plot'`);
 const html=h.run("projectView('a')"),options=h.run("contentFormOptions('a','plot')");
 assert.match(html,/&lt;img/);assert.match(html,/&lt;script&gt;/);assert.doesNotMatch(html,/<img|<script>/);
 assert.match(options,/&lt;img/);assert.doesNotMatch(options,/<img/);
});

test('every custom form has a direct rename action, including an unselected form',async()=>{
 const h=setup();h.run("contentFormSelection.a='unclassified'");
 const html=h.run("contentFormsPanel('a',S.scripts.filter(s=>s.project_id==='a'))");
 const editIds=Array.from(html.matchAll(/data-action="content-form-edit"[^>]*data-id="([^"]+)"/g),m=>m[1]);
 assert.deepEqual(editIds,['plot','review']);
 assert.match(html,/aria-label="重命名或编辑内容形式：剧情"/);
 let shown;h.c.showModal=(...args)=>{shown=args};
 await h.listeners.formClick({target:{closest:()=>({disabled:false,dataset:{action:'content-form-edit',id:'plot'}})}});
 assert.equal(shown[0],'编辑内容形式');
 assert.match(shown[1],/name="name"[^>]*value="剧情"/);
 assert.match(shown[1],/先有冲突，再自然植入/);
 assert.equal(shown[4],'content-form');assert.equal(shown[5],'plot');
 assert.equal(h.run("selectedContentForm('a')"),'unclassified');
});

test('custom form rename labels escape user-provided names',()=>{
 const h=setup();h.run(`S.content_forms[0].name='剧情" onclick="bad()'`);
 const html=h.run("contentFormsPanel('a',[])");
 assert.match(html,/aria-label="重命名或编辑内容形式：剧情&quot; onclick=&quot;bad\(\)"/);
 assert.doesNotMatch(html,/ onclick="bad\(\)"/);
});

test('new manuscript intake selects the active form and project change clears the old form',async()=>{
 const h=setup(),inserted=[];
 h.nodes['#script-project']={value:'a'};
 h.nodes['#intake-extra-fields']={insertAdjacentHTML(position,html){inserted.push(html)}};
 h.c.showModal=(title,body,submit,wide,kind)=>{h.nodes['#modal-form']={dataset:{kind},style:{}}};
 h.run("contentFormSelection.a='review';reviewIntake('paste',true)");
 assert.equal(inserted.length,1);
 assert.deepEqual(optionValues(inserted[0]),['','plot','review']);
 assert.match(inserted[0],/<option value="review" selected>/);
 const select={innerHTML:inserted[0]};h.nodes['#script-content-form']=select;
 const target={id:'script-project',value:'b'};
 // The forms extension owns refreshing this select; other change handlers do not alter it.
 for(const handler of h.listeners.change)await handler({target});
 assert.deepEqual(optionValues(select.innerHTML),['','tutorial']);
 assert.match(select.innerHTML,/<option value="" selected>/);
 assert.doesNotMatch(select.innerHTML,/plot|review/);
});

test('adding a form in intake preserves the read and edited fields and resets the classification on project switch',async()=>{
 const h=setup(),name={id:'intake-form-name',focus(){this.focused=true}},brief={},details={};
 const editor={hidden:true,querySelector:selector=>selector==='textarea'?brief:details};
 const toggle={dataset:{action:'content-form-inline'},setAttribute(key,value){this[key]=value}};
 const select={id:'script-content-form',value:'review'},title={value:'我改过的标题'},creator={value:'新达人'};
 Object.assign(h.nodes,{'#intake-form-editor':editor,'#intake-form-toggle':toggle,'#intake-form-name':name,
  '#script-content-form':select,'#intake-form-label':{},'#field-title':title,'#new-creator-name':creator});
 const click=()=>h.listeners.formClick({target:{closest:()=>toggle}});
 h.run("reviewState.intake={mode:'feishu',result:{source:{preview_token:'已读取'}}}");
 await click();
 assert.equal(editor.hidden,false);assert.equal(select.disabled,true);assert.equal(name.required,true);assert.equal(name.focused,true);
 name.value='分镜测评';brief.value='保留镜头顺序';
 await click();
 assert.equal(select.disabled,false);assert.equal(select.value,'review');assert.equal(name.disabled,true);assert.equal(brief.disabled,true);
 await click();
 assert.equal(name.value,'分镜测评');assert.equal(brief.value,'保留镜头顺序');
 assert.equal(title.value,'我改过的标题');assert.equal(creator.value,'新达人');
 for(const handler of h.listeners.change)await handler({target:{id:'script-project',value:'b'}});
 assert.equal(editor.hidden,true);assert.equal(name.value,'');assert.equal(brief.value,'');
 assert.deepEqual(optionValues(select.innerHTML),['','tutorial']);
 assert.equal(title.value,'我改过的标题');
 assert.equal(h.run('reviewState.intake.result.source.preview_token'),'已读取');
});

test('memory scope choices use the source form after a manuscript moves to another form',()=>{
 const h=setup();h.run("detail.content_form_id='review';detail.content_form=S.content_forms[1]");
 const candidate={id:'candidate',scope:'content_form',content_form_id:'plot',content_form_name:'剧情',evidence:{content_form_id:'plot',content_form_name:'剧情'}};
 h.c.candidate=candidate;
 const html=h.run('learningScopeOptions(candidate)');
 assert.match(html,/<option value="content_form" selected>当前内容形式 · 剧情<\/option>/);
 assert.doesNotMatch(html,/测评/);
 h.c.candidate={id:'legacy',scope:'project',evidence:{}};
 assert.doesNotMatch(h.run('learningScopeOptions(candidate)'),/value="content_form"/);
});

for(const scope of ['content_form','creator'])test(`${scope} replacement choices cannot select another form or a shared creator memory`,()=>{
 const h=setup(),replace={innerHTML:''};
 h.nodes['#memory-replace']=replace;h.nodes['#modal-form']={dataset:{id:'candidate'}};
 h.c.scope=scope;
 h.run(`detail.content_form_id='review';detail.content_form=S.content_forms[1];detail.learning.candidates=[{id:'candidate',scope,content_form_id:'plot',evidence:{content_form_id:'plot'}}];detail.learning.memories=[{id:'same',scope,content_form_id:'plot',title:'剧情规则',number:1,version_id:'mv1',enabled:true},{id:'other',scope,content_form_id:'review',title:'测评规则',number:1,version_id:'mv2',enabled:true},{id:'shared',scope,content_form_id:null,title:'通用达人规则',number:1,version_id:'mv3',enabled:true}];learningReplaceOptions(scope)`);
 assert.deepEqual(optionValues(replace.innerHTML),['','same']);
 assert.doesNotMatch(replace.innerHTML,/测评规则|通用达人规则/);
});

test('only an assigned content form appears in the heading',()=>{
 const h=setup();
 const assigned=h.run('editorView()');
 assert.match(assigned,/content-form-tag[^>]*>剧情</);
 h.run('detail.content_form_id=null;detail.content_form=null');
 const html=h.run('editorView()');
 assert.doesNotMatch(html,/未分类|content-form-tag/);
 assert.match(html,/workflow-page-menu[^]*data-action="content-form-assign"[^>]*>设置内容形式/);
});
