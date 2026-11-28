const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
function setup(metadata,storage){
 const slot={},draft={value:'尚未发送的要求'};
 const c=vm.createContext({document:{addEventListener(){}},window:{addEventListener(){}},console,
  localStorage:storage,S:{settings:{model:'next-model',base_url:'https://example.com/v1'}},detail:{id:'s',project_id:'p',runs:metadata?[{id:'r',status:'completed',model:'previous-model',steps:[{stage:'AI 执行信息',content:JSON.stringify(metadata)}]}]:[]},
  esc:s=>String(s).replaceAll('<','&lt;'),icon:()=>'',reviewComposerTools:()=>'',reviewConversation:()=>'',
  $:s=>s==='#review-model-controls'?slot:draft,$$:()=>[],toast(){},api:async(_url,data)=>({model:data.model,base_url:data.base_url})});
 vm.runInContext(fs.readFileSync('static/model-controls-ui.js','utf8'),c);return {c,slot,draft};
}
test('usage distinguishes unknown cache from a reported zero and labels the previous model',()=>{
 let {c}=setup({model:'previous-model',input_tokens:100,context_input_tokens:100,cache_hit_rate:null,reference_scope:'沿用上轮回复'});
 let html=vm.runInContext('reviewModelControls()+reviewUsageControls()',c);
 assert.match(html,/next-model/);assert.match(html,/previous-model/);assert.match(html,/缓存 未返回/);
 assert.doesNotMatch(html,/缓存 0.0%/);
 assert.match(html,/本轮资料：沿用上轮回复/);
 ({c}=setup({context_input_tokens:100,cache_hit_rate:0,context_usage_rate:.1,context_window:1000}));
 html=vm.runInContext('reviewUsageControls()',c);assert.match(html,/缓存 0.0%/);assert.match(html,/10.0%/);
});

test('review and shortening usage stay separate, with unknown tokens and no absent shortening row',()=>{
 const {c}=setup({input_tokens:1200,output_tokens:300,context_input_tokens:900});
 let html=vm.runInContext('reviewUsageControls()',c);
 assert.match(html,/审稿输入 \/ 输出：1,200 \/ 300 tokens/);
 assert.doesNotMatch(html,/精简输入 \/ 输出/);
 c.detail.runs[0].steps.push({stage:'AI 精简执行信息',content:JSON.stringify({input_tokens:200,output_tokens:80})});
 html=vm.runInContext('reviewUsageControls()',c);
 assert.match(html,/精简输入 \/ 输出：200 \/ 80 tokens/);
 assert.match(html,/最后一次请求的输入：900 tokens/);
 assert.match(html,/审稿输入 \/ 输出：1,200 \/ 300 tokens/);
 c.detail.runs[0].steps.at(-1).content=JSON.stringify({input_tokens:null});
 html=vm.runInContext('reviewUsageControls()',c);
 assert.match(html,/精简输入 \/ 输出：未返回 \/ 未返回 tokens/);
});
test('switch keeps the unsent draft and local model/context settings follow only this manuscript',()=>{
 const saved=new Map(),storage={getItem:k=>saved.get(k),setItem:(k,v)=>saved.set(k,v)};
 const {c,slot,draft}=setup(null,storage);
 c.api=()=>{throw new Error('Local preferences must not change provider settings')};
 vm.runInContext("pickReviewModel('new-model',{vision_enabled:true,context_window:32000});saveComposerPrefs({use_history:false})",c);
 assert.equal(draft.value,'尚未发送的要求');assert.match(slot.outerHTML,/new-model/);
 assert.equal(c.S.settings.model,'next-model');
 const reload=setup(null,storage).c;
 const opts=c=>JSON.parse(vm.runInContext('JSON.stringify(reviewTurnOptions())',c));
 assert.deepEqual(opts(reload),{model_override:{base_url:c.S.settings.base_url,model:'new-model',vision_enabled:true,context_window:32000},use_history:false});
 reload.detail.id='another';assert.deepEqual(opts(reload),{});
 reload.detail.id='s';vm.runInContext("saveComposerPrefs({use_history:true,use_project_memory:false})",reload);
 assert.equal(opts(reload).use_history,undefined);assert.equal(opts(reload).use_project_memory,false);
 reload.S.settings.base_url='https://different.example/v1';assert.deepEqual(opts(reload),{use_project_memory:false});
 reload.S.settings.base_url=c.S.settings.base_url;vm.runInContext("pickReviewModel('')",reload);assert.deepEqual(opts(reload),{use_project_memory:false});
});
test('an open options dialog updates usage when its active turn finishes',async()=>{
 const {c}=setup(),usage={};
 c.form={isConnected:true,querySelector:()=>usage};
 c.detail.runs=[{id:'active',status:'running'}];
 let next,requests=[];
 c.setTimeout=fn=>{next=fn};
 c.api=async path=>{
  requests.push(path);
  return path.includes('run-progress')?[{id:'active',status:'completed'}]:
   {id:'active',status:'completed',steps:[{stage:'AI 执行信息',content:'{"context_input_tokens":520}'}]};
 };
 vm.runInContext('watchReviewOptionUsage(form)',c);await next();
 assert.equal(requests.length,2);assert.match(usage.outerHTML,/上下文 520/);
 c.form.isConnected=false;requests=[];await next();assert.equal(requests.length,0);
});
test('identical model names stay distinct by provider and keep the conversation settings',()=>{
 const {c,draft}=setup();
 const first={id:'a',name:'中转站',base_url:'https://one.example/v1',model:'shared',api_key_set:true};
 const second={id:'b',name:'另一个账号',base_url:first.base_url,model:'shared',api_key_set:true,vision_enabled:true,context_window:64000};
 c.S.settings={...first,provider_id:'a',providers:[first,second]};
 vm.runInContext("saveComposerPrefs({use_project_memory:false});pickReviewModel('shared',{},'b')",c);
 const read=()=>JSON.parse(vm.runInContext('JSON.stringify(reviewTurnOptions())',c));
 assert.deepEqual(read(),{model_override:{provider_id:'b',base_url:second.base_url,model:'shared',vision_enabled:true,context_window:64000},use_project_memory:false});
 assert.equal(draft.value,'尚未发送的要求');assert.equal(c.S.settings.provider_id,'a');
 assert.equal(vm.runInContext("modelGroups('shared').filter(g=>g.selected).map(g=>g.provider.id).join()",c),'b');
 second.context_window=100000;assert.equal(read().model_override.context_window,100000);
 vm.runInContext("saveComposerPrefs({model_override:{base_url:S.settings.base_url,model:'shared'}})",c);
 assert.equal(read().model_override,undefined); // An old account-less choice cannot identify either provider.
});
test('adding a model to a saved connection never sends credentials or changes the default',async()=>{
 const src=fs.readFileSync('static/app.js','utf8'),calls=[];
 const c=vm.createContext({modelTestRequest:0,settingsDirty:true,ui:{},S:{settings:{providers:[]}},api:async(p,d)=>calls.push([p,d]),refresh:async()=>{},render:async()=>{},toast(){}});
 vm.runInContext(src.slice(src.indexOf('async function saveProviderForm'),src.indexOf('async function providerSettingsAction')),c);
 c.form={dataset:{provider:'existing-provider',mode:'add-model'},elements:{length:0,vision_enabled:{checked:true}}};
 await vm.runInContext("saveProviderForm(form,{model:'extra-model',context_window:'12000'})",c);
 assert.deepEqual(JSON.parse(JSON.stringify(calls)),[['/api/models/select',{provider_id:'existing-provider',model:'extra-model',save_only:true,vision_enabled:true,context_window:12000}]]);
});
test('a connected alternate can be selected and sent to even when the default key is missing',()=>{
 const {c}=setup();
 const first={id:'a',name:'当前',base_url:'https://a.example/v1',model:'m1',api_key_set:false};
 const second={id:'b',name:'可用',base_url:'https://b.example/v1',model:'m2',api_key_set:true};
 c.S.settings={...first,provider_id:'a',providers:[first,second]};
 const src=fs.readFileSync('static/app.js','utf8');c.route=()=>({page:'script'});const submit={disabled:true};
 c.$=s=>s==='#review-chat-form [type="submit"]'?submit:null;
 vm.runInContext(src.slice(src.indexOf('function ready()'),src.indexOf('\n}',src.indexOf('function ready()'))+2),c);
 assert.match(vm.runInContext('reviewModelControls()',c),/review-model-menu/);
 assert.equal(vm.runInContext('ready()',c),false);
 vm.runInContext("pickReviewModel('m2',{},'b')",c);
 assert.equal(vm.runInContext('ready()',c),true);assert.equal(submit.disabled,false);
});
test('only additional saved models offer individual removal in settings',()=>{
 const src=fs.readFileSync('static/app.js','utf8');
 const cfg={provider_id:'p',model:'main',providers:[{id:'p',name:'服务商',model:'main',base_url:'https://a.example/v1',api_key_set:true,model_options:[{model:'main'},{model:'extra'}]}]};
 const c=vm.createContext({ui:{},cfg,esc:v=>String(v??''),button:(label,action,cls,attrs)=>`<button data-action="${action}" ${attrs}>${label}</button>`});
 vm.runInContext(src.slice(src.indexOf('function providerSettingsContent'),src.indexOf('async function listProviderModels')),c);
 const html=vm.runInContext('providerSettingsContent(cfg)',c);
 assert.equal(html.match(/data-action="provider-remove-option"/g).length,1);
 assert.match(html,/data-action="provider-remove-option" data-id="p" data-value="extra"/);
});
test('verdict checking usage is separate from the original review context',()=>{
 const {c}=setup({input_tokens:1200,output_tokens:300,context_input_tokens:900});
 assert.doesNotMatch(vm.runInContext('reviewUsageControls()',c),/依据核验输入 \/ 输出/);
 c.detail.runs[0].steps.push({stage:'AI 分级执行信息',content:JSON.stringify({input_tokens:230,output_tokens:60})});
 const html=vm.runInContext('reviewUsageControls()',c);
 assert.match(html,/依据核验输入 \/ 输出：230 \/ 60 tokens/);
 assert.match(html,/最后一次请求的输入：900 tokens/);
 assert.match(html,/审稿输入 \/ 输出：1,200 \/ 300 tokens/);
});
test('accepting a send target never authorizes an older settings form to overwrite it',async()=>{
 const source=fs.readFileSync('static/app.js','utf8');
 const form={isConnected:true,dataset:{modelRevision:'old'},value:'未保存的输入'};
 const requests=[],choices=[true,false,true];
 const c=vm.createContext({S:{token:'fixture',settings:{model_revision:'old'}},modalRoot:{},settingsDirty:true,
   $:selector=>selector==='#settings-form'?form:null,confirm:()=>choices.shift(),
   fetch:async(path,opts)=>{requests.push(JSON.parse(opts.body));return {ok:false,status:409,
     json:async()=>({error:'连接已变化',model_settings:{model_revision:'new'}})}},
   render:async()=>{form.dataset.modelRevision='new';form.value='新连接'}});
 vm.runInContext(source.slice(source.indexOf('let presentedModelRevision'),source.indexOf('function toast(')),c);
 vm.runInContext("presentedModelRevision='old'",c);
 await assert.rejects(vm.runInContext("api('/api/review/chat',{})",c));
 await assert.rejects(vm.runInContext("api('/api/settings',{})",c));
 assert.equal(form.value,'未保存的输入');
 await assert.rejects(vm.runInContext("api('/api/settings',{})",c));
 assert.deepEqual(requests.map(r=>r.expected_model_revision),['old','old','old']);
 assert.equal(form.value,'新连接');
});
