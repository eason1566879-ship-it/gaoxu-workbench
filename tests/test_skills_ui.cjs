const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
function setup(){
 const listeners={};const nodes={'#app':{innerHTML:'keep shell'},'#modal-root':{children:[]},'#toast-root':{},'#skills-results':{innerHTML:''}};
 const c=vm.createContext({document:{documentElement:{dataset:{},style:{}},querySelector:s=>nodes[s]||null,querySelectorAll:()=>[],addEventListener(type,handler){(listeners[type]??=[]).push(handler)}},window:{addEventListener(){}},location:{hash:'#skills'},setTimeout(){},clearTimeout(){},setInterval(){},URL,Date,console});
 for(const file of ['app.js','skills-ui.js']){const p=path.join(__dirname,'../static',file);if(fs.existsSync(p))vm.runInContext(fs.readFileSync(p,'utf8'),c)}
 vm.runInContext(`S={projects:[{id:'p',name:'项目甲'},{id:'q',name:'项目乙'}],skills:[
 {id:'g',name:'通用规则',content:'自然开场',project_id:null,enabled:1,number:1},
 {id:'p',name:'项目规则',content:'客户甲专属的自然开场',project_id:'p',enabled:1,number:2},
 {id:'q',name:'另一项目',content:'客户乙要求',project_id:'q',enabled:0,number:1}],
 deleted_skills:[{id:'d',name:'旧规则',content:'不再使用',project_id:null,enabled:0,deleted_at:'2026-10-30',number:1}]};`,c);
 return {c,nodes,listeners};
}
const ids=(html)=>Array.from(html.matchAll(/data-action="skill-library-view" data-id="([^"]+)"/g),m=>m[1]);
test('one-click scope buttons update the project filters and keep focus when the cards rerender',async()=>{
 const {c,nodes,listeners}=setup();
 let focused=false;
 nodes['.skill-scope-bar [aria-pressed="true"]']={focus(){focused=true}};
 vm.runInContext("render=async()=>{};rememberSkillProject('p')",c);
 const scope={dataset:{action:'skill-library-scope',scope:'current'},closest:selector=>selector==='[data-action]'?scope:null};
 await listeners.click.at(-1)({target:scope});
 const html=vm.runInContext('skillsView()',c);
 assert.match(html,/<h1>审稿 Skill<\/h1>/);
 assert.match(html,/data-action="new-skill"[^>]*>[\s\S]*?新建 Skill/);
 assert.match(html,/placeholder="搜索 Skill 名称或规则内容"/);
 assert.equal(focused,true);
 assert.match(html,/data-scope="current" aria-pressed="true"/);
 assert.match(html,/id="skills-current-project"/);
 assert.match(html,/id="skills-status"/);
 assert.deepEqual(ids(html),['p']);
 scope.dataset.scope='deleted';
 await listeners.click.at(-1)({target:scope});
 const deleted=vm.runInContext('skillsView()',c);
 assert.match(deleted,/data-scope="deleted" aria-pressed="true"/);
 assert.doesNotMatch(deleted,/id="skills-current-project"|id="skills-status"/);
 assert.match(deleted,/data-action="skill-library-restore"/);
});
test('scope, project, status and content search select only matching skills',()=>{
 const {c}=setup();
 vm.runInContext("sLibrary.scope='general'",c);assert.deepEqual(ids(vm.runInContext('skillsLibraryResults()',c)),['g']);
 vm.runInContext("sLibrary.scope='all';sLibrary.project='p';sLibrary.query='自然'",c);assert.deepEqual(ids(vm.runInContext('skillsLibraryResults()',c)),['p']);
 vm.runInContext("sLibrary.project='q'",c);assert.deepEqual(ids(vm.runInContext('skillsLibraryResults()',c)),[]);
 vm.runInContext("sLibrary.query='';sLibrary.status='disabled'",c);assert.deepEqual(ids(vm.runInContext('skillsLibraryResults()',c)),['q']);
 vm.runInContext("sLibrary.scope='all';sLibrary.project='all';sLibrary.status='all'",c);assert.deepEqual(ids(vm.runInContext('skillsLibraryResults()',c)),['g','p','q']);
 vm.runInContext("sLibrary.scope='deleted'",c);assert.deepEqual(ids(vm.runInContext('skillsLibraryResults()',c)),['d']);
});
test('deleted skills expose restoration and cannot be edited or enabled in the list',()=>{
 const {c}=setup();vm.runInContext("sLibrary.scope='deleted'",c);const html=vm.runInContext('skillsLibraryResults()',c);
 assert.match(html,/skill-library-restore/);assert.doesNotMatch(html,/data-action="edit-skill"|skill-library-toggle/);
 vm.runInContext("sLibrary.scope='all'",c);assert.ok(!ids(vm.runInContext('skillsLibraryResults()',c)).includes('d'));
});
test('search resets pagination and updates results without replacing the search field',async()=>{
 const {c,nodes,listeners}=setup();
 vm.runInContext("S.skills=Array.from({length:25},(_,i)=>({id:'x'+i,name:'规则'+i,content:'正文',enabled:1,project_id:null,number:1}));sLibrary.page=2",c);
 assert.equal(ids(vm.runInContext('skillsLibraryResults()',c)).length,5);
 const input={id:'skills-search',value:'规则24',closest:()=>null};
 for(const h of listeners.input)await h({target:input});
 assert.deepEqual(ids(nodes['#skills-results'].innerHTML),['x24']);assert.equal(nodes['#app'].innerHTML,'keep shell');
 assert.equal(vm.runInContext('sLibrary.page',c),1);
});
test('skill names and previews are escaped, including project labels',()=>{
 const {c}=setup();vm.runInContext(`S.skills[0].name='<img src=x onerror=bad()>';S.skills[0].content='<script>bad()</script>';S.projects[0].name='<svg onload=bad()>';`,c);
 const html=vm.runInContext('skillsLibraryResults()',c);assert.match(html,/&lt;img/);assert.doesNotMatch(html,/<img|<script|<svg onload/);
});

test('current availability, ownership and favorite sorting follow the selected project',()=>{
 const {c}=setup();vm.runInContext("rememberSkillProject('p');sLibrary.scope='available';S.skills[1].is_favorite=1",c);
 assert.deepEqual(ids(vm.runInContext('skillsLibraryResults()',c)),['p','g']);
 assert.match(vm.runInContext('skillsLibraryResults()',c),/项目 · 项目甲/);
 vm.runInContext("sLibrary.scope='current'",c);assert.deepEqual(ids(vm.runInContext('skillsLibraryResults()',c)),['p']);
 vm.runInContext("rememberSkillProject('q');sLibrary.scope='available'",c);assert.deepEqual(ids(vm.runInContext('skillsLibraryResults()',c)),['g']);
 vm.runInContext("sLibrary.scope='all';sLibrary.favorites=true",c);assert.deepEqual(ids(vm.runInContext('skillsLibraryResults()',c)),['p']);
});

test('new skill scope follows project context and never silently defaults to general',()=>{
 const {c}=setup();assert.equal(vm.runInContext('skillCreationProject()',c),null);
 vm.runInContext("rememberSkillProject('p')",c);assert.equal(vm.runInContext('skillCreationProject()',c),'p');
 vm.runInContext("sLibrary.scope='general'",c);assert.equal(vm.runInContext('skillCreationProject()',c),'');
 vm.runInContext("location.hash='#project/q'",c);assert.equal(vm.runInContext('skillCreationProject()',c),'q');
});

test('entering project management clears stale filters and uses that project for creation',()=>{
 const {c}=setup();vm.runInContext("sLibrary.scope='all';sLibrary.project='q';sLibrary.query='old';sLibrary.status='disabled';sLibrary.favorites=true;closeModal=()=>{};navigate=()=>{location.hash='#skills'};openSkillProject('p')",c);
 assert.deepEqual(ids(vm.runInContext('skillsLibraryResults()',c)),['g','p']);
 assert.equal(vm.runInContext('skillCreationProject()',c),'p');
});
