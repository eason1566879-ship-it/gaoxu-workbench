const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
function setup(){
 const nodes={'#app':{innerHTML:''},'#modal-root':{children:[],innerHTML:''},'#toast-root':{innerHTML:''}},listeners={};
 const c=vm.createContext({document:{documentElement:{dataset:{},style:{}},querySelector:s=>nodes[s]||null,querySelectorAll:()=>[],addEventListener(t,f){(listeners[t]??=[]).push(f)}},window:{addEventListener(){}},location:{hash:'#script/s'},setTimeout(){},clearTimeout(){},setInterval(){},URL,Date,console,structuredClone});
 const dir=path.join(__dirname,'../static');
 for(const [,file] of fs.readFileSync(path.join(dir,'index.html'),'utf8').matchAll(/<script src="\/static\/([^"]+)"/g))vm.runInContext(fs.readFileSync(path.join(dir,file),'utf8').replace(/\nboot\(\);\s*$/,''),c,{filename:file});
 const run=code=>vm.runInContext(code,c);
 run(`S={projects:[{id:'p',name:'当前项目'},{id:'other',name:'其他项目'}],content_forms:[{id:'f',project_id:'p',name:'生活分享'},{id:'foreign',project_id:'other',name:'外部形式'}],creators:[{id:'c',project_id:'p',name:'小林'},{id:'foreign',project_id:'other',name:'外部达人'}],style_references:[],settings:{},scripts:[]};detail={id:'s',project_id:'p',creator_id:'c',content_form_id:'f',title:'当前稿',current_version_id:'v1',versions:[{id:'v1',number:1,package:{body:'原始正文'}}],style_references:[],runs:[]};`);
 let shown;
 c.showModal=(...args)=>{shown=args;nodes['#modal-form']={dataset:{kind:args[4],id:args[5]},isConnected:true};};
 return {c,run,nodes,listeners,get shown(){return shown}};
}
test('managers filter project and exact context, escape sample data, and retain disabled entries',()=>{
 const h=setup();h.run(`S.style_references=[{id:'r',project_id:'p',scope:'content_form',content_form_id:'f',title:'<img onerror=x>',body:'<script>x</script>',guidance:'原文动作',enabled:false,version_number:2},{id:'foreign',project_id:'other',scope:'content_form',content_form_id:'f',title:'不该出现',enabled:true},{id:'creator',project_id:'p',scope:'creator',creator_id:'c',title:'达人专用',enabled:true}];styleReferenceManager('p',{formId:'f'})`);
 assert.match(h.shown[1],/&lt;img/);assert.match(h.shown[1],/已停用/);assert.match(h.shown[1],/style-edit/);
 assert.doesNotMatch(h.shown[1],/<img|不该出现|达人专用/);
});
test('new sample fields stay within project and let the original stand on its own',()=>{
 const h=setup();h.run("styleReferenceModal(null,{projectId:'p',creatorId:'c',formId:'f'})");
 assert.match(h.shown[1],/参考重点（选填）/);assert.doesNotMatch(h.shown[1],/name="guidance"[^>]*required/);
 assert.match(h.shown[1],/name="body"[^>]*required/);
 assert.match(h.shown[1],/小林/);assert.match(h.shown[1],/生活分享/);assert.doesNotMatch(h.shown[1],/外部达人|外部形式/);
 assert.equal(h.shown[2],'保存为认可样稿');
});
test('current manuscript is pinned to a saved version and refuses dirty edits, without touching chat',()=>{
 const h=setup(),draft={value:'还未发送'};h.nodes['#review-message']=draft;
 h.run('dirty=true');assert.throws(()=>h.run("styleReferenceModal(null,{sourceCurrent:true})"),/先保存/);
 h.run("dirty=false;styleReferenceModal(null,{sourceCurrent:true})");
 assert.match(h.shown[1],/name="source_script_id" value="s"/);assert.match(h.shown[1],/name="source_version_id" value="v1"/);
 assert.match(h.shown[1],/readonly/);assert.match(h.shown[1],/原始正文/);assert.equal(draft.value,'还未发送');
});
test('saving scope changes drops stale creator binding and uses captured form identifiers',async()=>{
 const h=setup(),requests=[];
 h.c.FormData=class{constructor(){return new Map(Object.entries({project_id:'p',scope:'content_form',creator_id:'c',content_form_id:'f',title:'样稿',body:'正文',guidance:'认可开场',enabled:'on',source_script_id:'s',source_version_id:'v1'}))}};
 h.c.api=async(url,data)=>{requests.push({url,data});return {id:'r'}};
 h.c.refresh=async()=>{};h.c.closeModal=()=>{};h.c.styleReferenceManager=()=>{};
 h.run("detail={id:'different'};render=()=>{throw Error('must preserve editor')}");
 const form={dataset:{kind:'style-reference',id:'r',base:'ref-v1'},querySelector:()=>null};h.c.form=form;
 await h.run('styleReferenceSave(form)');
 const payload=requests[0].data;assert.equal(payload.creator_id,null);assert.equal(payload.source_script_id,'s');assert.equal(payload.base_version_id,'ref-v1');assert.equal(payload.enabled,true);
});
test('run evidence reads the actual frozen step, never newly edited samples or unexecuted candidates',()=>{
 const h=setup();h.run("S.style_references=[{id:'r',title:'后来改名'}]");
 const html=h.run(`styleRunEvidence({snapshot:{style_references:[{title:'候选'}]},steps:[{stage:'风格参考',content:JSON.stringify([{title:'原始样稿',body:'具体原句',guidance:'从动作切入',version_number:1,match_basis:'当前内容形式'}])}]})`);
 assert.match(html,/原始样稿|具体原句/);assert.doesNotMatch(html,/后来改名|候选/);
 const unrecorded=h.run("styleRunEvidence({snapshot:{style_references:[{title:'候选'}]},steps:[]})");
 assert.match(unrecorded,/暂无样稿匹配记录/);assert.doesNotMatch(unrecorded,/候选|未匹配到/);
 assert.match(h.run("styleRunEvidence({snapshot:{use_project_memory:false},steps:[]})"),/已关闭项目记忆/);
 assert.match(h.run("styleRunEvidence({steps:[{stage:'认可样稿未匹配',content:''}]})"),/未匹配到/);
 const purged=h.run("styleRunEvidence({steps:[{stage:'风格参考',content:'[]'}]})");
 assert.match(purged,/已无可展示的样稿/);assert.doesNotMatch(purged,/未匹配到/);
 assert.match(h.run("styleRunEvidence({steps:[{stage:'风格参考',content:'{}'}]})"),/记录暂时无法显示/);
});
test('failed save retains unsaved sample input and manuscript editor',async()=>{
 const h=setup(),editor={value:'未保存正文'};h.nodes['#script-editor']=editor;
 h.c.FormData=class{constructor(){return new Map([['project_id','p'],['scope','creator'],['creator_id','c']])}};
 h.c.api=async()=>{throw Error('样稿已更新')};h.c.closeModal=()=>{throw Error('must not close')};h.c.refresh=()=>{throw Error('must not refresh')};
 h.c.form={dataset:{id:'r',base:'old'}};
 await assert.rejects(h.run('styleReferenceSave(form)'),/样稿已更新/);assert.equal(editor.value,'未保存正文');
});
test('scope changes remove browser required validation from hidden creator controls',()=>{
 const h=setup();h.nodes['#style-scope']={value:'content_form'};h.nodes['#style-creator-row']={hidden:false};h.nodes['#style-creator']={required:true,disabled:false};h.nodes['#style-form']={required:false};
 h.run('styleReferenceScopeChange()');assert.equal(h.nodes['#style-creator'].disabled,true);assert.equal(h.nodes['#style-creator'].required,false);assert.equal(h.nodes['#style-form'].required,true);
 h.nodes['#style-scope'].value='creator';h.run('styleReferenceScopeChange()');assert.equal(h.nodes['#style-creator'].required,true);assert.equal(h.nodes['#style-form'].required,false);
});
test('managing samples cannot discard another modal draft and oversized current text is never truncated',()=>{
 const h=setup();h.run('modalDirty=true');assert.throws(()=>h.run("styleReferenceManager('p')"),/保存|未保存/);
 h.run("modalDirty=false;detail.versions[0].package.body='字'.repeat(6001)");h.run("styleReferenceModal(null,{sourceCurrent:true})");
 assert.equal(h.shown[1].match(/<textarea id="style-body"[^>]*>([^<]*)<\/textarea>/)[1].length,6001);assert.match(h.shown[1],/超过 6000/);assert.match(h.shown[1],/改为粘贴片段/);
});
test('a save completing after the user closes the window cannot replace a new modal or its draft',async()=>{
 const h=setup();let finish;const response=new Promise(resolve=>finish=resolve),original={dataset:{kind:'style-reference',id:''}};
 h.c.FormData=class{constructor(){return new Map(Object.entries({project_id:'p',scope:'creator',creator_id:'c',title:'样稿',body:'正文',guidance:'动作开场',enabled:'on'}))}};
 h.c.api=async(url)=>url==='/api/style-references'?response:{style_references:[]};h.c.refresh=async()=>{};
 h.c.closeModal=()=>{throw Error('must not close another modal')};h.c.styleReferenceManager=()=>{throw Error('must not replace another modal')};
 h.nodes['#modal-form']=original;h.c.form=original;const pending=h.run('styleReferenceSave(form)');
 h.nodes['#modal-form']={dataset:{kind:'creator'},value:'未保存的达人简介'};h.run('modalDirty=true');finish({id:'r'});await pending;
 assert.equal(h.nodes['#modal-form'].value,'未保存的达人简介');assert.equal(h.run('modalDirty'),true);
});
