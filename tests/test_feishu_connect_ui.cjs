const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
function setup(feishu={}){
 const listeners={};
 const c=vm.createContext({listeners,S:{feishu},document:{addEventListener:(name,fn)=>{listeners[name]=fn}},window:{addEventListener(){}},esc:x=>String(x??''),button:(label,action,cls='',attrs='')=>`<button data-action="${action}" class="${cls}" ${attrs}>${label}</button>`,field:()=>'',showModal:(...args)=>c.dialog=args,$:()=>null,modalRoot:{firstElementChild:null},modalDirty:false,feishuModal:()=>{},settingsView:()=>'<div class="settings-layout">model</div>',reviewState:{},render:async()=>{}});
 Object.assign(c,{URL,clearTimeout:()=>{},setTimeout:()=>1,api:async()=>({cli:{state:'idle',busy:false}}),toast:()=>{}});
 vm.runInContext(fs.readFileSync('static/feishu-connect.js','utf8'),c);return c;
}
test('first connection has an enabled primary entry before model settings',()=>{
 const c=setup();const html=vm.runInContext('settingsView()',c);
 assert.ok(html.indexOf('连接飞书')<html.indexOf('model'));
 assert.match(html,/data-action="connect-open"/);assert.doesNotMatch(html,/disabled/);
});

test('expired saved connection clearly offers reauthorization without application setup',()=>{
 const c=setup({mode:'api',configured:true,script_enabled:true,user_connected:false,user_authorization:'expired',cli:{state:'reauthorization_required'}});
 assert.match(vm.runInContext('feishuConnectCard()',c),/重新授权/);
 vm.runInContext('feishuConnectShow()',c);
 assert.match(c.dialog[1],/data-action="connect-reauthorize"/);
 assert.doesNotMatch(c.dialog[1],/创建成功/);
});

test('reauthorization from a connected intake requests fresh consent and restores all draft state',async()=>{
 const c=setup({mode:'api',configured:true,script_enabled:true,user_connected:true,cli:{state:'connected'}}),requests=[];
 const original={url:'https://example.feishu.cn/docx/a',identity:'app',preview:{content:'正文',image_total:5}};
 c.modalRoot.firstElementChild=original;c.modalDirty=true;
 c.$=selector=>selector==='#modal-form'?{dataset:{kind:'review-intake'}}:null;
 c.api=async(url,data)=>{requests.push({url,data});return {configured:true,cli:{state:'waiting_auth',busy:true}}};
 const el={dataset:{action:'connect-reauthorize'}};
 await c.listeners.click({target:{closest:()=>el},stopImmediatePropagation(){}});
 assert.equal(requests[0].url,'/api/feishu/connect/start');
 assert.equal(requests[0].data.reauthorize,true);
 c.modalRoot.replaceChildren=node=>{c.restored=node};c.reviewIntakeSubmitState=()=>{};
 await vm.runInContext('feishuConnectFinish()',c);
 assert.equal(c.restored,original);assert.equal(c.modalDirty,true);assert.equal(original.identity,'app');
});

test('a still valid old token cannot make pending additional authorization appear complete',()=>{
 const c=setup({mode:'api',configured:true,script_enabled:true,user_connected:true,cli:{state:'waiting_auth',busy:true,url:'https://accounts.feishu.cn/authorize'}});
 vm.runInContext('feishuConnectShow()',c);
 assert.doesNotMatch(c.dialog[1],/data-action="connect-finish"/);
 assert.doesNotMatch(c.dialog[1],/账号和审稿读取权限已验证/);
 assert.match(c.dialog[1],/href="https:\/\/accounts.feishu.cn\/authorize"/);
});

test('manual reauthorization opens consent even while the previous token is valid',async()=>{
 const c=setup({mode:'manual',configured:true,script_enabled:true,user_connected:true,manual:{configured:true,script_enabled:true,user_connected:true}}),requests=[];
 c.api=async url=>{requests.push(url);return {url:'https://accounts.feishu.cn/authorize'}};
 await vm.runInContext('feishuConnectOpen(true)',c);
 assert.deepEqual(requests,['/api/feishu/authorize']);
 assert.equal(c.dialog[4],'feishu-login');
 assert.match(c.dialog[1],/href="https:\/\/accounts.feishu.cn\/authorize"/);
 c.refresh=async()=>{};
 await vm.runInContext('feishuConnectCheck()',c);
 assert.equal(c.dialog[4],'feishu-login');
 c.S.feishu.manual.media_authorized=true;
 await vm.runInContext('feishuConnectCheck()',c);
 assert.equal(c.dialog[4],'feishu-connected');
});
test('connection advances according to actual permissions and authorization',()=>{
 const c=setup();assert.equal(vm.runInContext('feishuConnectStep()',c),1);
 c.S.feishu={configured:true,script_enabled:false,user_connected:true};assert.equal(vm.runInContext('feishuConnectStep()',c),1);
 c.S.feishu.script_enabled=true;assert.equal(vm.runInContext('feishuConnectStep()',c),3);
 c.S.feishu.user_connected=false;assert.equal(vm.runInContext('feishuConnectStep()',c),2);
});
test('manual setup remains available in advanced configuration',()=>{
 const c=setup();vm.runInContext('feishuManualShow()',c);
 assert.match(c.dialog[1],/open.feishu.cn\/app/);assert.match(c.dialog[1],/docx:document:readonly/);
 assert.match(c.dialog[1],/App Secret/);assert.equal(c.dialog[2],'保存并继续');
});
test('saving config continues to login without declaring a connection',async()=>{
 const c=setup();c.api=async(url,data)=>{c.request={url,data};return {configured:true,script_enabled:true,user_connected:false}};
 await vm.runInContext("feishuConnectSave({app_id:'app',app_secret:'secret'})",c);
 assert.equal(c.request.data.script_enabled,true);assert.equal(c.dialog[4],'feishu-login');assert.match(c.dialog[1],/登录飞书并授权/);
});
test('checking authorization must use server state, not user assertion',async()=>{
 const c=setup({configured:true,script_enabled:true});c.refresh=async()=>{};
 await vm.runInContext('feishuConnectCheck()',c);assert.equal(c.dialog[4],'feishu-login');assert.match(c.dialog[1],/尚未检测到/);
 c.S.feishu.user_connected=true;await vm.runInContext('feishuConnectCheck()',c);assert.equal(c.dialog[4],'feishu-connected');assert.match(c.dialog[1],/每份文档/);
});
test('intake entry remains clickable after its DOM is detached for the wizard',async()=>{
 const c=setup();const el={disabled:false,isConnected:false,dataset:{action:'connect-open'}};
 await c.listeners.click({target:{closest:()=>el},stopImmediatePropagation(){}});
 assert.equal(el.disabled,false);
});
test('return restores the exact intake DOM and dirty state without losing values',async()=>{
 const c=setup();const original={draftUrl:'https://example.feishu.cn/docx/draft'};
 c.modalRoot.firstElementChild=original;c.modalDirty=true;
 c.$=selector=>selector==='#modal-form'?{dataset:{kind:'review-intake'}}:null;
 await vm.runInContext('feishuConnectOpen()',c);
 c.modalRoot.replaceChildren=node=>{c.restored=node};c.reviewIntakeSubmitState=()=>{};
 await vm.runInContext('feishuConnectFinish()',c);
 assert.equal(c.restored,original);assert.equal(c.modalDirty,true);
});

test('default entry starts CLI and keeps credentials in collapsed advanced section',async()=>{
 const c=setup(),requests=[];c.api=async url=>{requests.push(url);return {mode:'cli',cli:{state:'waiting_app',busy:true}}};
 c.$=selector=>selector==='#modal-form'?{dataset:{kind:'feishu-auto'}}:null;
 await vm.runInContext('feishuConnectOpen()',c);
 assert.deepEqual(requests,['/api/feishu/connect/start','/api/feishu/connect/status']);
 assert.equal(c.dialog[4],'feishu-auto');assert.match(c.dialog[1],/<details class="feishu-advanced">/);assert.doesNotMatch(c.dialog[1],/name="app_secret"/);
});
test('only official links can be opened from CLI status',()=>{
 const c=setup();
 for(const url of ['https://evil.test/','https://open.feishu.cn.evil.test/','http://open.feishu.cn/','https://user@open.feishu.cn/']){
  c.url=url;assert.equal(vm.runInContext('feishuSafeURL(url)',c),'');
 }
 c.url='https://open.feishu.cn/page/cli?ticket=abc';assert.equal(vm.runInContext('feishuSafeURL(url)',c),c.url);
});
test('polling cannot reopen a closed intake or advanced form',async()=>{
 const c=setup();c.dialog=null;c.api=async()=>({mode:'cli',cli:{state:'waiting_auth',busy:true}});
 await vm.runInContext('feishuAutoPoll()',c);assert.equal(c.dialog,null);
});
test('unchanged polling preserves the open advanced section and focused controls',async()=>{
 const c=setup({mode:'cli',cli:{state:'waiting_app',busy:true}});
 c.$=selector=>selector==='#modal-form'?{dataset:{kind:'feishu-auto'}}:null;
 vm.runInContext('feishuConnectShow()',c);const original=c.dialog;
 c.api=async()=>c.S.feishu;
 await vm.runInContext('feishuAutoPoll()',c);assert.equal(c.dialog,original);
});
test('connection failure stays in the workbench without opening a blank tab',async()=>{
 const c=setup(),opened=[];c.window.open=(...args)=>{opened.push(args);return null};
 c.$=selector=>selector==='#modal-form'?{dataset:{kind:'feishu-auto'}}:null;
 c.api=async url=>url.endsWith('/start')?{state:'preparing',busy:true}:{mode:'cli',cli:{state:'error',busy:false,message:'Windows credential store unavailable'}};
 await vm.runInContext('feishuAutoStart()',c);
 assert.deepEqual(opened,[]);assert.match(c.dialog[1],/Windows credential store unavailable/);
});
test('automatic navigation opens only a returned official URL and only once',()=>{
 const url='https://open.feishu.cn/page/cli?user_code=test';
 const c=setup({mode:'cli',cli:{state:'waiting_app',busy:true,url}}),opened=[];
 c.window.open=(...args)=>{opened.push(args);return null};
 vm.runInContext('feishuConnectShow();feishuConnectShow()',c);
 assert.equal(opened.length,1);assert.equal(opened[0][0],url);
 assert.match(opened[0][2],/noopener/);assert.match(c.dialog[1],/href="https:\/\/open.feishu.cn/);
});

test('credential storage failure offers a repair check instead of creating another app',async()=>{
 const c=setup({mode:'cli',cli:{state:'error',error_code:'credential_store_unavailable',message:'Storage blocked',busy:false}}),requests=[];
 c.$=selector=>selector==='#modal-form'?{dataset:{kind:'feishu-auto'}}:null;
 c.api=async url=>{requests.push(url);return c.S.feishu};
 vm.runInContext('feishuConnectShow()',c);
 assert.match(c.dialog[1],/Start-Current-Workbench\.cmd/);
 assert.match(c.dialog[1],/data-action="connect-auto-check"/);
 assert.doesNotMatch(c.dialog[1],/data-action="connect-auto-start"/);
 const el={disabled:false,dataset:{action:'connect-auto-check'}};
 await c.listeners.click({target:{closest:()=>el},stopImmediatePropagation(){}});
 assert.deepEqual(requests,['/api/feishu/connect/check']);
});

test('reopening a known storage failure does not restart app registration',async()=>{
 const c=setup({mode:'cli',cli:{state:'error',error_code:'credential_store_unavailable',busy:false}}),requests=[];
 c.api=async url=>{requests.push(url);return c.S.feishu};
 await vm.runInContext('feishuConnectOpen()',c);
 assert.deepEqual(requests,[]);
 assert.match(c.dialog[1],/data-action="connect-auto-check"/);
});

test('application registration and account authorization show different active steps',()=>{
 const c=setup({mode:'api',cli:{state:'waiting_app',busy:true}});
 vm.runInContext('feishuConnectShow()',c);
 assert.match(c.dialog[1],/<li aria-current="step"[^>]*><span>1<\/span>/);
 c.S.feishu={mode:'api',configured:true,script_enabled:true,user_connected:false,cli:{state:'waiting_auth',busy:true,url:'https://accounts.feishu.cn/authorize'}};
 vm.runInContext('feishuConnectShow()',c);
 assert.match(c.dialog[1],/<li aria-current="step"[^>]*><span>2<\/span>/);
 assert.doesNotMatch(c.dialog[1],/data-action="connect-finish"/);
});

test('a transient polling error retries and renders eventual verified success',async()=>{
 const c=setup({mode:'api',configured:true,script_enabled:true,cli:{state:'waiting_auth',busy:true}});
 const errorBox={innerHTML:''};let retry;
 c.$=selector=>selector==='#modal-form'?{dataset:{kind:'feishu-auto'}}:selector==='#modal-error'?errorBox:null;
 c.setTimeout=fn=>{retry=fn;return 1};
 let first=true;c.api=async()=>{if(first){first=false;throw Error('connection interrupted')}return {mode:'api',configured:true,script_enabled:true,user_connected:true,cli:{state:'connected',busy:false,connected:true}}};
 await vm.runInContext('feishuAutoPoll()',c);
 assert.equal(typeof retry,'function');
 assert.notEqual(c.S.feishu.user_connected,true);
 await retry();
 assert.match(c.dialog[1],/data-action="connect-finish"/);
});
