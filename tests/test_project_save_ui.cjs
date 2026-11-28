const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');

function setup(){
 const listeners={},nodes={};let current=null,resolve,reject;
 const root={children:[],querySelector:s=>s==='form[aria-busy="true"]'&&current?.attributes['aria-busy']==='true'?current:null,
   set innerHTML(value){if(!value){current=null;this.children=[]}},get innerHTML(){return current?'form':''}};
 nodes['#modal-root']=root;nodes['#modal-error']={innerHTML:''};
 const c=vm.createContext({document:{documentElement:{dataset:{},style:{}},querySelector:s=>s==='#modal-form'?current:nodes[s]||null,querySelectorAll:()=>[],addEventListener(k,f){(listeners[k]??=[]).push(f)}},window:{addEventListener(){}},location:{hash:'#projects'},setTimeout(){},clearTimeout(){},setInterval(){},URL,Date,console,crypto:{randomUUID:()=>'request-1'},FormData:class{constructor(form){return Object.entries(form.values)[Symbol.iterator]()}}});
 const run=code=>vm.runInContext(code,c);
 run(fs.readFileSync('static/app.js','utf8').replace(/\nboot\(\);\s*$/,''));
 const request=c.api,calls=[];c.api=async(path,data,file)=>{calls.push({path,data,file});return new Promise((yes,no)=>{resolve=yes;reject=no})};
 run("refresh=async()=>{};render=async()=>{renders++};navigate=hash=>{location.hash=hash};toast=()=>{};renders=0");
 function open(name='甲项目'){
   const fields=[{name:'name',value:name,disabled:false},{name:'brief',value:'可按原计划交付',disabled:false}],submit={disabled:false},attributes={};
   const form={id:'modal-form',dataset:{kind:'project',id:''},values:{name,brief:'可按原计划交付'},elements:{name:fields[0],brief:fields[1]},attributes,
     get isConnected(){return current===form},querySelector:s=>s==='[type=submit]'?submit:null,querySelectorAll:s=>s==='input,textarea,select,button[type=button]'?fields:[],
     setAttribute(k,v){attributes[k]=v},removeAttribute(k){delete attributes[k]}};
   Object.defineProperty(submit,'isConnected',{get:()=>current===form});current=form;root.children=[form];
   return {form,fields,submit};
 }
 async function submit(form){for(const handler of listeners.submit)await handler({target:form,preventDefault(){}})}
 return {c,run,root,calls,open,submit,request,resolve:value=>resolve(value),reject:error=>reject(error),current:()=>current};
}

test('project save locks submitted fields until success and blocks accidental close',async()=>{
 const h=setup(),{form,fields,submit}=h.open();
 const pending=h.submit(form);
 assert.equal(submit.disabled,true);
 assert.ok(fields.every(field=>field.disabled),'submitted project fields must not accept edits while saving');
 assert.equal(form.attributes['aria-busy'],'true');
 h.run('closeModal()');assert.equal(h.current(),form);
 assert.equal(h.calls[0].data.brief,'可按原计划交付');
 h.resolve({id:'p1'});await pending;
 assert.equal(h.current(),null);assert.equal(h.c.location.hash,'#project/p1');
});

test('project save restores editable fields and keeps the draft after an error',async()=>{
 const h=setup(),{form,fields,submit}=h.open();
 const pending=h.submit(form);
 h.reject(new Error('保存失败'));await pending;
 assert.equal(h.current(),form);assert.ok(fields.every(field=>!field.disabled));
 assert.equal(form.attributes['aria-busy'],undefined);assert.equal(submit.disabled,false);
 assert.equal(fields[1].value,'可按原计划交付');
});

test('a project save response does not close or navigate away from a later form',async()=>{
 const h=setup(),first=h.open(),pending=h.submit(first.form);
 const second=h.open('乙项目');second.fields[1].value='乙项目未保存要求';
 h.resolve({id:'p1'});await pending;
 assert.equal(h.current(),second.form);
 assert.equal(second.fields[1].value,'乙项目未保存要求');
 assert.equal(h.c.location.hash,'#projects');assert.equal(h.c.renders,0);
});

test('Brief upload preserves Unicode metadata lengths and exact original file bytes',async()=>{
 const h=setup(),file=new Blob([new Uint8Array([80,75,0,255])]);
 file.name='甲品牌的介绍.docx';
 const data={name:'品牌',brief:'最后一句',request_id:'req-1'};
 Object.assign(h.c,{TextEncoder,Blob});
 h.run("S={token:'workbench'}");
 let options;
 h.c.fetch=async(path,init)=>{options=init;return {ok:true,json:async()=>({id:'p'})}};
 await h.request('/api/projects',data,file);
 assert.equal(options.headers['Content-Type'],'application/octet-stream');
 assert.equal(options.headers['X-Workbench-Token'],'workbench');
 const split=Number(options.headers['X-Workbench-Metadata-Length']);
 assert.deepEqual(JSON.parse(await options.body.slice(0,split).text()),{...data,brief_file_name:file.name});
 assert.deepEqual(new Uint8Array(await options.body.slice(split).arrayBuffer()),new Uint8Array([80,75,0,255]));
});

test('large Word and PDF files can be chosen, replaced or detached before saving',async()=>{
 const h=setup(),{form}=h.open(),choose={focus(){}},input={},action={},status={querySelector:()=>action};
 const existing={id:'old',name:'甲项目',brief:'可按原计划交付',brief_file_id:'f1',brief_file_name:'原版.pdf'};
 const find=form.querySelector;
 form.querySelector=s=>({'#choose-brief-file':choose,'#brief-file':input,'#brief-file-status':status})[s]||find(s);
 h.c.project=existing;
 h.run("S={projects:[project]};showModal=(title,body)=>{modalBody=body};projectModal('old')");
 assert.match(h.c.modalBody,/accept="\.pdf,\.doc,\.docx"/);
 assert.doesNotMatch(h.c.modalBody,/50 MB|自动审稿/);
 for(const suffix of ['docx','doc','pdf']){
   const file={name:'新版.'+suffix,size:51000000};input.files=[file];input.onchange();
   assert.equal(form.briefFile,file);assert.match(status.innerHTML,/新版/);
   action.onclick();assert.equal(form.briefFile,null);assert.match(status.innerHTML,/原版\.pdf/);
 }
 action.onclick();assert.equal(form.removeBriefFile,true);assert.match(status.innerHTML,/撤销/);
 action.onclick();assert.equal(form.removeBriefFile,false);assert.match(status.innerHTML,/原版\.pdf/);
 action.onclick();form.dataset.id='old';
 const pending=h.submit(form);
 assert.equal(h.calls[0].path,'/api/project/update');assert.equal(h.calls[0].data.remove_brief_file,true);
 assert.equal(h.calls[0].data.base.brief_file_id,'f1');h.resolve({id:'old'});await pending;
});
