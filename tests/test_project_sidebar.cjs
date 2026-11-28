const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

function setup(hash='#project/a',narrow=false,saved=new Map()){
 const listeners={},windowListeners={},groups=[];
 const nodes={'#app':{innerHTML:'unchanged editor'},'#modal-root':{children:[]},'#toast-root':{},'.project-nav':{scrollTop:47}};
 const location={hash},restored=[];
 const c=vm.createContext({
  document:{documentElement:{dataset:{},style:{}},querySelector:s=>nodes[s]||null,querySelectorAll:s=>s==='.project-nav-group'?groups:[],addEventListener(type,fn){(listeners[type]??=[]).push(fn)}},
  window:{matchMedia:()=>({matches:narrow,addEventListener(){}}),addEventListener(type,fn){(windowListeners[type]??=[]).push(fn)}},location,
  localStorage:{getItem:k=>saved.get(k),setItem:(k,v)=>saved.set(k,v)},
  history:{replaceState(_a,_b,hash){restored.push(hash);location.hash=hash}},confirm:()=>false,
  setTimeout(){},clearTimeout(){},setInterval(){},URL,Date,console
 });
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/app.js'),'utf8'),c);
 vm.runInContext(`S={projects:[{id:'a',name:'项目 A'},{id:'b',name:'项目 B'},{id:'empty',name:'空项目'}],settings:{},scripts:[
 ...Array.from({length:7},(_,i)=>({id:'a'+(i+1),project_id:'a',title:'A 稿件 '+(i+1),creator_name:'达人 A'})),
 ...Array.from({length:2},(_,i)=>({id:'b'+(i+1),project_id:'b',title:'B 稿件 '+(i+1),creator_name:'达人 B'}))]};detail={id:'a1',project_id:'a'};`,c);
 const run=code=>vm.runInContext(code,c);
 function group(id){const focused=[];const item={dataset:{project:id},innerHTML:'untouched '+id,querySelector(selector){return {focus(options){focused.push({selector,options})}}}};groups.push(item);return {item,focused}}
 async function click(action,id,options={}){const el={dataset:{action,id},disabled:false,isConnected:true};const target={closest(selector){return selector==='[data-action]'?el:null}};const event={target,defaultPrevented:false,preventDefault(){this.defaultPrevented=true},...options};for(const fn of listeners.click)await fn(event);return event}
 return {run,nodes,groups,group,click,c,windowListeners,location,restored};
}
function links(html){return Array.from(html.matchAll(/href="#script\/([^\"]+)"/g),m=>m[1])}
function entry(h,id){return h.run(`projectNavEntry(S.projects.find(p=>p.id==='${id}'))`)}

test('current project opens by default with exactly five shortcuts and an explicit remaining count',()=>{
 const h=setup();h.run('projectNavigation()');const html=entry(h,'a');
 assert.deepEqual(links(html),['a1','a2','a3','a4','a5']);
 assert.match(html,/aria-expanded="true" aria-controls="project-scripts-a"/);
 assert.match(html,/展开其余 2 份/);
 assert.match(html,/href="#project\/a"[^>]*aria-current="page"/);
 assert.match(entry(h,'b'),/class="project-script-list" hidden/);
});

test('each project has its own disclosure and script limit, including empty projects',()=>{
 const h=setup();h.run('projectNavigation()');h.run("toggleProjectNavigation('b');toggleProjectNavigation('a',true)");
 assert.deepEqual(links(entry(h,'a')),['a1','a2','a3','a4','a5','a6','a7']);
 assert.match(entry(h,'a'),/收起为 5 份/);
 assert.deepEqual(links(entry(h,'b')),['b1','b2']);
 assert.doesNotMatch(entry(h,'b'),/project-script-list" hidden|project-nav-more/);
 assert.match(entry(h,'empty'),/href="#project\/empty"/);
 assert.match(entry(h,'empty'),/暂无脚本/);
 assert.match(entry(h,'empty'),/aria-label="0 份脚本"/);
});

test('toggles update only the targeted sidebar group and preserve editor draft and sidebar scroll',async()=>{
 const h=setup();h.run('projectNavigation()');const a=h.group('a'),b=h.group('b');
 h.run("dirty=true;ui.instruction='尚未发送的审核要求';render=()=>{throw new Error('must not rerender editor')}");
 await h.click('project-nav-more','a');
 assert.deepEqual(links(a.item.innerHTML),['a1','a2','a3','a4','a5','a6','a7']);
 assert.equal(b.item.innerHTML,'untouched b');
 assert.equal(h.nodes['#app'].innerHTML,'unchanged editor');
 assert.equal(h.nodes['.project-nav'].scrollTop,47);
 assert.equal(h.run('dirty'),true);assert.equal(h.run('ui.instruction'),'尚未发送的审核要求');
 assert.equal(a.focused.at(-1).selector,'[data-action="project-nav-more"]');
 assert.equal(a.focused.at(-1).options.preventScroll,true);
 await h.click('project-nav-more','a');
 assert.deepEqual(links(a.item.innerHTML),['a1','a2','a3','a4','a5']);
 await h.click('project-nav-toggle','a');assert.match(a.item.innerHTML,/project-script-list" hidden/);
});

test('expanded and collapsed choices survive normal sidebar rerenders',()=>{
 const h=setup();h.run('projectNavigation()');h.run("toggleProjectNavigation('a');toggleProjectNavigation('b');toggleProjectNavigation('a',true)");
 for(let i=0;i<3;i++)h.run('sidebar()');
 assert.match(entry(h,'a'),/project-script-list" hidden/);
 assert.doesNotMatch(entry(h,'b'),/project-script-list" hidden/);
 assert.equal(links(entry(h,'a')).length,7);
});

test('clicking the current project name repeatedly collapses and reopens its scripts without navigation',async()=>{
 const h=setup();h.run('projectNavigation()');const a=h.group('a');
 assert.match(entry(h,'a'),/class="project-nav-link"[^>]*data-action="project-nav-open"/);
 assert.match(entry(h,'a'),/title="项目 A · 点击收起"/);
 h.run("dirty=true;ui.instruction='保留对话草稿';render=()=>{throw new Error('must not replace page')}");
 const first=await h.click('project-nav-open','a');
 assert.equal(first.defaultPrevented,true);
 assert.match(a.item.innerHTML,/project-script-list" hidden/);
 assert.match(a.item.innerHTML,/title="项目 A · 点击展开"/);
 const second=await h.click('project-nav-open','a');
 assert.equal(second.defaultPrevented,true);
 assert.doesNotMatch(a.item.innerHTML,/project-script-list" hidden/);
 assert.equal(h.location.hash,'#project/a');
 assert.equal(h.nodes['#app'].innerHTML,'unchanged editor');
 assert.equal(h.run('dirty'),true);assert.equal(h.run('ui.instruction'),'保留对话草稿');
 assert.equal(a.focused.at(-1).selector,'[data-action="project-nav-open"]');
});

test('project names keep native navigation from other routes and for modified clicks',async()=>{
 const h=setup('#script/a1');h.run('projectNavigation()');h.group('a');
 assert.equal((await h.click('project-nav-open','a')).defaultPrevented,false);
 h.location.hash='#project/a';h.run('projectNavigation()');
 assert.equal((await h.click('project-nav-open','b')).defaultPrevented,false);
 for(const options of [{ctrlKey:true},{metaKey:true},{shiftKey:true},{altKey:true},{button:1}]){
  assert.equal((await h.click('project-nav-open','a',options)).defaultPrevented,false);
  assert.doesNotMatch(entry(h,'a'),/project-script-list" hidden/);
 }
});

test('opening a script beyond the fifth automatically reveals and highlights it',()=>{
 const h=setup('#script/a7');const html=h.run('projectNavigation()');
 assert.match(html,/class="project-script-link active" href="#script\/a7"[^>]*aria-current="page"/);
 assert.equal(links(entry(h,'a')).length,7);
 assert.doesNotMatch(entry(h,'a'),/project-script-list" hidden/);
 h.run("toggleProjectNavigation('a');toggleProjectNavigation('a',true);location.hash='#script/a6';projectNavigation()");
 assert.equal(links(entry(h,'a')).length,7);
 assert.doesNotMatch(entry(h,'a'),/project-script-list" hidden/);
});

test('project names, manuscript titles and hover labels are escaped',()=>{
 const h=setup();h.run(`S.projects[0].name='<img onerror="x">';S.scripts[0].title='<script>bad()</script>';S.scripts[0].creator_name='" onmouseover="bad';projectNavigation()`);
 const html=entry(h,'a');
 assert.doesNotMatch(html,/<img|<script>| onmouseover="bad/);
 assert.match(html,/&lt;img onerror=&quot;x&quot;&gt;/);
 assert.match(html,/&lt;script&gt;bad\(\)&lt;\/script&gt;/);
 assert.match(html,/title="&lt;script&gt;bad\(\)&lt;\/script&gt; · &quot; onmouseover=&quot;bad"/);
});

test('script shortcuts retain the normal navigation guard for unsaved manuscript changes',async()=>{
 const h=setup('#script/a1');h.run("dirty=true;activeHash='#script/a1';projectNavigation()");
 const html=entry(h,'a');assert.match(html,/href="#script\/a2"/);
 // Normal hash links reach the same guard used by the rest of the application.
 h.location.hash='#script/a2';for(const fn of h.windowListeners.hashchange)await fn();
 assert.deepEqual(h.restored,['#script/a1']);
 assert.equal(h.run('dirty'),true);
 assert.equal(h.nodes['#app'].innerHTML,'unchanged editor');
});

function attachRail(h){
 const focus=[],states={};
 const trigger={focus(){focus.push('menu')},setAttribute(k,v){states[k]=v}};
 const close={focus(){focus.push('close')}};
 const shell={classList:{toggle(k,v){states[k]=v}}};
 const sidebar={contains:()=>false,querySelector:()=>close};
 h.nodes['.shell']=shell;h.nodes['#workspace-sidebar']=sidebar;h.nodes['[data-action="menu"]']=trigger;h.nodes['main.main']={};
 return {focus,states,sidebar};
}
test('desktop rail stays docked across scripts and restores the explicit preference after reload',()=>{
 const saved=new Map(),h=setup('#overview',false,saved),{states,sidebar}=attachRail(h);
 for(const hash of ['#overview','#script/a1','#script/b1']){
  h.location.hash=hash;h.run('syncSidebar()');
  assert.equal(states['aria-expanded'],'true');assert.equal(states['aria-label'],'收起侧栏');
  assert.equal(states['mobile-open'],false);assert.equal(sidebar.inert,false);
 }
 h.run('toggleSidebar()');h.location.hash='#script/a2';h.run('syncSidebar()');
 assert.equal(states['sidebar-collapsed'],true);assert.equal(sidebar.inert,true);
 assert.equal(h.nodes['main.main'].inert,false);
 const next=setup('#script/b1',false,saved),restored=attachRail(next);
 next.run('syncSidebar()');
 assert.equal(restored.states['aria-expanded'],'false');assert.equal(restored.states['aria-label'],'展开侧栏');
 next.run('toggleSidebar()');assert.equal(restored.sidebar.inert,false);
});
test('a narrow sidebar only enters the focus order while open and returns focus to the trigger',()=>{
 const h=setup('#project/a',true),{focus,states,sidebar}=attachRail(h);
 h.run('syncSidebar()');
 assert.equal(sidebar.inert,true);assert.equal(states['aria-expanded'],'false');
 h.run('syncSidebar(true,true)');
 assert.equal(sidebar.inert,false);assert.equal(states['aria-expanded'],'true');assert.equal(h.nodes['main.main'].inert,true);
 h.run('syncSidebar(false,true)');
 assert.equal(sidebar.inert,true);assert.equal(h.nodes['main.main'].inert,false);assert.deepEqual(focus,['close','menu']);
});
