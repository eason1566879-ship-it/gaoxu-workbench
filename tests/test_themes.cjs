const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../static/app.js'),'utf8').replace(/\nboot\(\);\s*$/,'');
function setup(stored,blocked=false){
 const root={dataset:{},style:{}},saved=new Map([['workbench-theme',stored]]),nodes={'#app':{innerHTML:'unsaved editor'},'#modal-root':{children:[]},'#toast-root':{}};
 const buttons=['green','light','dark'].map(id=>({dataset:{workbenchTheme:id},setAttribute(k,v){this[k]=v}}));
 const context=vm.createContext({document:{documentElement:root,querySelector:s=>nodes[s],querySelectorAll:()=>buttons,addEventListener(){}},window:{addEventListener(){}},location:{hash:'#overview'},localStorage:{getItem(k){if(blocked)throw Error('blocked');return saved.get(k)},setItem(k,v){if(blocked)throw Error('blocked');saved.set(k,v)}},setTimeout(){},clearTimeout(){},setInterval(){},URL,Date,console});
 vm.runInContext(source,context);
 return {context,root,saved,nodes,buttons};
}
test('stored themes restore, while invalid values and blocked storage retain original theme',()=>{
 assert.equal(setup('dark').root.dataset.theme,'dark');
 assert.equal(setup('light').root.style.colorScheme,'light');
 assert.equal(setup('invalid').root.dataset.theme,'green');
 const blocked=setup('dark',true);
 assert.equal(blocked.root.dataset.theme,'green');
 vm.runInContext("applyWorkbenchTheme('dark',true)",blocked.context);
 assert.equal(blocked.root.dataset.theme,'dark');
});
test('theme changes persist without rerendering editors or changing drafts',()=>{
 const {context,root,saved,nodes,buttons}=setup('green');
 vm.runInContext("ui.instruction='unsent text';applyWorkbenchTheme('dark',true)",context);
 assert.equal(saved.get('workbench-theme'),'dark');assert.equal(root.style.colorScheme,'dark');
 assert.equal(nodes['#app'].innerHTML,'unsaved editor');assert.equal(vm.runInContext('ui.instruction',context),'unsent text');
 assert.deepEqual(buttons.map(b=>b['aria-pressed']),['false','false','true']);
 vm.runInContext("applyWorkbenchTheme('green',true)",context);
 assert.equal(root.dataset.theme,'green');assert.equal(saved.get('workbench-theme'),'green');
});
