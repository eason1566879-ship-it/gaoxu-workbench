const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
function setup(){
 const listeners={},nodes={};
 const c=vm.createContext({document:{documentElement:{dataset:{},style:{}},querySelector:s=>nodes[s]||null,querySelectorAll:()=>[],addEventListener:(t,f)=>(listeners[t]??=[]).push(f)},window:{addEventListener(){}},location:{hash:'#project/p'},setTimeout(){},clearTimeout(){},setInterval(){},URL,Date,console,structuredClone});
 const dir=path.join(__dirname,'../static');
 for(const [,file] of fs.readFileSync(path.join(dir,'index.html'),'utf8').matchAll(/<script src="\/static\/([^"]+)"/g))vm.runInContext(fs.readFileSync(path.join(dir,file),'utf8').replace(/\nboot\(\);\s*$/,''),c);
 const run=s=>vm.runInContext(s,c);
 run(`S={projects:[{id:'p',name:'Project',brief:''}],creators:[],content_forms:[],skills:[],runs:[],events:[],cases:[],settings:{},scripts:[{id:'a',title:'Active',status:'draft'},{id:'f',title:'Finished',status:'approved',archived_at:'today'}].map(s=>({...s,project_id:'p',creator_name:'Creator',project_name:'Project',current_version_id:'v1',version_number:1,lifecycle_revision:0}))};ui.filter='all';ui.projectFilter='all';ui.search='';`);
 return {c,run,nodes,listeners};
}
test('an archive-only workspace can open archived conversations, and a new workspace offers first intake',()=>{
 const {run}=setup();
 run("location.hash='#overview';S.scripts=S.scripts.filter(s=>s.archived_at)");
 assert.match(run('overview()'),/查看归档/);
 run('S.scripts=[]');
 assert.doesNotMatch(run('overview()'),/查看归档/);
 run('S.projects=[]');
 const html=run('overview()');
 assert.match(html,/接入第一份稿件/);
 assert.equal((html.match(/data-action="new-script"/g)||[]).length,1);
 assert.doesNotMatch(html,/queue-tabs|search-scripts|lifecycle-scope|project-filter/);
});
test('sidebar and recent conversations hide finished work, which stays available under archive',()=>{
 const h=setup();assert.equal(h.run("projectNavScripts('p').map(s=>s.id).join(',')"),'a');
 const html=h.run('taskPanel(S.scripts,true)');assert.match(html,/查看归档/);
 assert.match(html,/href="#script\/a"/);assert.doesNotMatch(html,/href="#script\/f"/);
 h.run("lifecycleScopes.set(lifecycleScopeKey(),'archived')");
 const archived=h.run('taskPanel(S.scripts,true)');
 assert.match(archived,/href="#script\/f"/);assert.doesNotMatch(archived,/href="#script\/a"/);
 assert.match(archived,/返回最近稿件/);
});
test('archive access and conversations respect the selected customer',()=>{
 const {run}=setup();
 run("location.hash='#overview';S.projects.push({id:'empty',name:'新客户'});ui.projectFilter='empty'");
 const emptyProject=run('overview()');
 assert.doesNotMatch(emptyProject,/查看归档|href="#script\/a"|href="#script\/f"/);
 run("ui.projectFilter='p'");
 const populated=run('overview()');
 assert.match(populated,/查看归档/);assert.match(populated,/href="#script\/a"/);
 assert.doesNotMatch(populated,/queue-tabs|已归档 · 1/);
});
test('row overflow starts closed and offers project moves only on active project manuscripts',()=>{
 const {run}=setup();
 const menu=run('lifecycleRowMenu(S.scripts[0])');
 assert.match(menu,/^<details class="lifecycle-row-menu"><summary aria-label="管理稿件 Active"/);
 assert.match(menu,/data-action="content-form-move"/);assert.match(menu,/data-operation="delete"/);
 assert.doesNotMatch(run('lifecycleRowMenu(S.scripts[1])'),/content-form-move/);
 run("location.hash='#overview'");
 assert.doesNotMatch(run('lifecycleRowMenu(S.scripts[0])'),/content-form-move/);
});
test('one combined finish action and delete without a second archive choice',()=>{
 const h=setup(),html=h.run('lifecycleActions(S.scripts[0])');
 assert.match(html,/内部归档/);assert.match(html,/删除/);assert.doesNotMatch(html,/定稿并归档|data-operation="archive"/);
 assert.match(h.run('lifecycleActions(S.scripts[1])'),/继续修改/);
 assert.doesNotMatch(html,/恢复稿件|回收站/);
});
test('reopening an archive binds the visible revision and does not modify content',async()=>{
 const h=setup();let payload,endpoint;
 h.c.api=async(p,d)=>{endpoint=p;payload=d;return {}};
 h.c.refresh=async()=>{};h.c.render=async()=>{};h.c.toast=()=>{};
 await h.run("lifecycleApply('f','reopen')");
 assert.equal(endpoint,'/api/scripts/lifecycle');assert.equal(payload.action,'reopen');assert.equal(payload.base_revision,0);assert.equal(payload.base_version_id,'v1');assert.equal(payload.body,undefined);
});
test('pending editor or chat text blocks lifecycle action without discarding it',async()=>{
 const h=setup();let called=false;h.c.api=async()=>{called=true};
 h.nodes['#review-message']={value:'Unsent text'};
 await assert.rejects(h.run("lifecycleApply('a','finish')"));assert.equal(called,false);assert.equal(h.nodes['#review-message'].value,'Unsent text');
});

test('delete confirms once then removes local UI caches and returns to project',async()=>{
 const h=setup();let title,body,payload,navigation,refreshed=false;
 const submit={disabled:false,isConnected:false},form={dataset:{kind:'lifecycle-delete',id:'a'},isConnected:true,querySelector:()=>submit};
 h.nodes['#modal-form']=form;h.nodes['[type="submit"]']=submit;
 h.c.showModal=(t,b)=>{title=t;body=b};h.c.closeModal=()=>{};
 h.c.api=async(p,d)=>{payload=d;return {space_reclaimed:true}};h.c.refresh=async()=>{refreshed=true};h.c.toast=()=>{};h.c.navigate=x=>navigation=x;
 h.run("location.hash='#script/a';detail={...S.scripts[0]};reviewState.scriptId='a';reviewState.drafts.a='draft';handoffCache.set('a:v1',{});handoffCache.set('f:v1',{});");
 const el={dataset:{id:'a',operation:'delete'},disabled:false,isConnected:false};
 await h.listeners.click.at(-1)({target:{closest:s=>s==='[data-action="lifecycle-change"]'?el:null},preventDefault(){},stopImmediatePropagation(){}});
 assert.equal(title,'彻底删除稿件');assert.match(body,/无法恢复/);assert.equal(payload,undefined);assert.equal(form.dataset.base,'v1');
 await h.listeners.submit.at(-1)({target:form,preventDefault(){},stopImmediatePropagation(){}});
 assert.equal(payload.action,'delete');assert.equal(payload.base_revision,0);assert.equal(navigation,'#project/p');assert.equal(refreshed,true);
 assert.equal(h.run('detail'),null);assert.equal(h.run("handoffCache.has('a:v1')"),false);assert.equal(h.run("handoffCache.has('f:v1')"),true);assert.equal(h.run('reviewState.drafts.a'),undefined);
});

test('archive gallery retains previews without mutation controls',()=>{
 const h=setup();h.run("detail={...S.scripts[1]};reviewMedia=()=>[{id:'img',kind:'image',metadata:{}}];mediaImageUrl=()=>'/picture';");
 const html=h.run('mediaGallery()');assert.match(html,/<img /);assert.doesNotMatch(html,/data-action="remove-media"/);
});

test('archived manuscript renders its content and history with no composer or editor',()=>{
 const h=setup();h.run(`detail={...S.scripts[1],creator:{name:'Creator'},project:{name:'Project'},versions:[{number:1,content:'Saved manuscript',package:{body:'Saved manuscript',asset_ids:[]}}],current_media:[],events:[],runs:[{snapshot:{version:{number:1},instruction:'Old request'},steps:[{stage:'审核对话',content:'Old answer'}]}]};`);
 const html=h.run('editorView()');assert.match(html,/Saved manuscript/);assert.match(html,/Old request/);assert.match(html,/Old answer/);
 assert.match(html,/尚无客户确认/);
 assert.match(html,/继续修改/);assert.doesNotMatch(html,/id="review-message"|data-action="review-edit"|data-action="review-save"/);
});

test('sidebar has an independent ellipsis button per manuscript and no inline actions',()=>{
 const h=setup();h.run("projectNavOpen.set('p',true)");const html=h.run('projectNavigation()');
 assert.match(html,/data-action="lifecycle-sidebar-menu" data-id="a"/);assert.match(html,/aria-haspopup="menu"/);
 assert.doesNotMatch(html,/data-id="f"|定稿并归档|data-operation="delete"/);
 assert.match(html,/<\/a><button[^>]*class="project-script-menu-trigger"/);
});

test('archive shows customer confirmation, version-bound feedback and downloadable evidence read only',()=>{
 const h=setup();
 h.run(`detail={...S.scripts[1],creator:{name:'Creator'},versions:[{id:'v1',number:1,package:{body:'Saved manuscript',asset_ids:[]}}],current_media:[],events:[],runs:[],delivery:{confirmations:[{phase:'final',version_id:'v1',note:'通过最终验收'}],rounds:[{number:1,phase:'script',status:'ready',source_version_id:'v1',items:[{status:'done',text:'客户要求<原文>'}],evidence:[{id:'file-1',name:'附件<原文>.txt'}]}]}};`);
 const html=h.run('editorView()');
 assert.match(html,/客户已确认成片 V1/);
 assert.match(html,/通过最终验收/);assert.match(html,/客户查看 V1/);assert.match(html,/客户要求&lt;原文&gt;/);
 assert.match(html,/href="\/api\/feedback\/evidence\/file-1" download>附件&lt;原文&gt;.txt/);
 assert.doesNotMatch(html,/data-feedback-status|feedback-edit|feedback-new-round|confirm-stage/);
});

test('archive opens the exact human-confirmed feedback with copy and export but no edit or send actions',()=>{
 const h=setup();
 h.run(`detail={...S.scripts[1],creator:{name:'Creator'},versions:[{id:'v1',number:1,package:{body:'Saved manuscript',asset_ids:[]}}],current_media:[],events:[],runs:[{id:'r',snapshot:{version:{id:'v1',number:1},requirements_current:true},steps:[]}],review_workflow:{reads:[],context:{},opinions:[{id:'latest',revision:2,version_id:'v1',run_id:'r',text:'人工改写后确认的最终反馈'},{id:'sent',revision:1,version_id:'v1',run_id:'r',text:'当时实际发出的人工反馈'}],sent:[{opinion_id:'sent',created_at:'2026-11-23'}]}};`);
 const html=h.run('editorView()');
 assert.match(html,/data-action="flow-opinion"[^>]*data-id="latest"/);
 assert.match(html,/data-action="flow-opinion"[^>]*data-id="sent"/);
 assert.match(html,/已手动发出/);
 assert.match(html,/本地已留档/);
 let body;h.c.showModal=(title,content)=>{body=content};
 h.run("workflowOpinion('latest')");
 assert.match(body,/人工改写后确认的最终反馈/);
 assert.match(body,/data-action="flow-copy"[^>]*data-id="latest"/);
 assert.match(body,/href="\/api\/review\/export\?opinion=latest&format=docx"/);
 assert.doesNotMatch(body,/data-action="handoff-sent"|data-action="flow-confirm"/);
 h.run("workflowOpinion('sent')");
 assert.match(body,/当时实际发出的人工反馈/);
 assert.match(body,/已手动发出/);
});
