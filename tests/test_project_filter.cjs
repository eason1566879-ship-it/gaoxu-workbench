const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');

function setup(){
 const listeners={};
 const nodes={'#app':{innerHTML:''},'#modal-root':{children:[]},'#toast-root':{},'#script-table':{innerHTML:''}};
 const context=vm.createContext({document:{documentElement:{dataset:{},style:{}},querySelector:s=>nodes[s]||null,querySelectorAll:()=>[],addEventListener(type,handler){(listeners[type]??=[]).push(handler)}},window:{addEventListener(){}},location:{hash:'#overview'},setTimeout(){},clearTimeout(){},setInterval(){},URL,Date,console});
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/app.js'),'utf8'),context);
 context.fixture={projects:[{id:'a',name:'Alpha'},{id:'b',name:'Beta'},{id:'empty',name:'Empty'}],creators:[],skills:[],runs:[],events:[],settings:{},scripts:[
  {id:'a1',project_id:'a',status:'draft'}, {id:'a2',project_id:'a',status:'draft'},
  {id:'a3',project_id:'a',status:'reviewed'}, {id:'a4',project_id:'a',status:'approved'},
  {id:'b1',project_id:'b',status:'draft'}, {id:'b2',project_id:'b',status:'approved'}
 ].map(s=>({...s,title:s.id,creator_name:'Creator',project_name:s.project_id,platform:'Test',version_number:1,updated_at:'2026-10-30T00:00:00Z'}))};
 vm.runInContext('S=fixture',context);
 return {context,html:()=>nodes['#app'].innerHTML,change:async value=>{for(const handler of listeners.change)await handler({target:{id:'project-filter',value}})}};
}

function counts(html){
 return {
  metrics:Array.from(html.matchAll(/class="metric-value">(\d+)</g),m=>Number(m[1])),
  tabs:Array.from(html.matchAll(/data-action="filter" data-value="[^"]+">[^<]*<span>(\d+)</g),m=>Number(m[1])),
  scripts:Array.from(html.matchAll(/data-action="open-script" data-id="([^"]+)"/g),m=>m[1])
 };
}

test('changing project updates cards, status totals and rows together, including empty and all projects',async()=>{
 const page=setup();await vm.runInContext('render()',page.context);
 assert.deepEqual(counts(page.html()),{metrics:[3,1,6,2],tabs:[6,3,1,2],scripts:['a1','a2','a3','a4','b1','b2']});
 for(const [project,expected] of [
  ['b',{metrics:[1,0,2,1],tabs:[2,1,0,1],scripts:['b1','b2']}],
  ['empty',{metrics:[0,0,0,0],tabs:[0,0,0,0],scripts:[]}],
  ['a',{metrics:[2,1,4,1],tabs:[4,2,1,1],scripts:['a1','a2','a3','a4']}],
  ['all',{metrics:[3,1,6,2],tabs:[6,3,1,2],scripts:['a1','a2','a3','a4','b1','b2']}]
 ]){
  await page.change(project);
  assert.deepEqual(counts(page.html()),expected,project);
  assert.match(page.html(),new RegExp('class="label">'+expected.tabs[0]+' 份内容'));
 }
});

test('status and search narrow rows without changing project totals or losing search on project switch',async()=>{
 const page=setup();
 vm.runInContext("ui.filter='draft';ui.search='1'",page.context);
 await vm.runInContext('render()',page.context);
 await page.change('a');
 assert.deepEqual(counts(page.html()),{metrics:[2,1,4,1],tabs:[4,2,1,1],scripts:['a1']});
 await page.change('b');
 assert.deepEqual(counts(page.html()),{metrics:[1,0,2,1],tabs:[2,1,0,1],scripts:['b1']});
 assert.match(page.html(),/id="search-scripts"[^>]*value="1"/);
});
