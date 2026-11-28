'use strict';
// One connection flow for settings and manuscript intake. Keep intake DOM intact
// while authorizing so its URL, creator selection and unsaved preview survive.
const FeishuConnectBase={settingsView};
let feishuConnectReturn=null,feishuConnectTimer=null,feishuConnectLastURL='',feishuConnectRendered='',feishuManualAuthURL='';
function feishuConnectStep(){const f=S.feishu||{};return !f.configured||!f.script_enabled?1:!f.user_connected?2:3}
function feishuConnectSteps(step){return `<ol class="feishu-connect-steps" aria-label="飞书连接进度">${['配置应用','登录授权','连接完成'].map((label,i)=>`<li ${step===i+1?'aria-current="step"':''} class="${step===i+1?'current':step>i+1?'done':''}"><span>${step>i+1?'✓':i+1}</span>${label}</li>`).join('')}</ol>`}
function feishuConnectCard(){
 const step=feishuConnectStep(),expired=S.feishu?.user_authorization==='expired';
 const action=step===3?'查看连接':expired?'重新授权':step===2?'继续授权':'连接飞书';
 const description=step===3?'账号已授权，可读取有访问权限的稿件':expired?'账号授权已过期，重新授权后即可读取稿件':step===2?'应用已保存，继续授权即可读取稿件':'连接账号后可直接粘贴飞书稿件链接';
 return `<section class="panel feishu-connect-card studio-connection"><span class="setting-glyph" aria-hidden="true"><svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><path d="m3 11 17-7-6 16-4-7-7-2Zm7 2 5-5"/></svg></span><div class="setting-caption"><h2>飞书稿件连接</h2><p>${description}</p></div>${button(action,expired?'connect-reauthorize':'connect-open',step===3?'':'primary')}</section>`;
}
settingsView=()=>{
 const settings=FeishuConnectBase.settingsView(),start='<div class="settings-layout">',endModel='<!-- model-connections-end -->';
 if(typeof ui!=='undefined'&&ui.modelReturn&&settings.includes(endModel))return settings.replace(endModel,endModel+feishuConnectCard());
 return settings.replace(start,start+feishuConnectCard());
};
async function feishuConnectOpen(reauthorize=false){
 if($('#modal-form')?.dataset.kind==='review-intake')feishuConnectReturn={node:modalRoot.firstElementChild,dirty:modalDirty,opener:document.activeElement};
 if(S.feishu?.mode==='manual'&&S.feishu.configured){
  if(reauthorize){const r=await api('/api/feishu/authorize',{});feishuManualAuthURL=r.url;feishuManualShow(false,'已有应用会保留，请在飞书确认读取权限。',r.url)}else feishuManualShow();
  return;
 }
 if((!reauthorize&&feishuConnectStep()===3)||S.feishu?.cli?.error_code==='credential_store_unavailable'){feishuConnectShow();return}
 await feishuAutoStart(reauthorize);
}
feishuModal=feishuConnectOpen;
function feishuManualShow(forceSetup=false,message='',authUrl=''){
 authUrl=authUrl||feishuManualAuthURL;
 const f=S.feishu?.manual||S.feishu||{},step=forceSetup||!f.configured||!f.script_enabled?1:authUrl||!f.user_connected?2:3;
 const header=feishuConnectSteps(step)+(message?`<div class="notice" role="status">${esc(message)}</div>`:'')+(f.message?`<div class="notice error">${esc(f.message)}</div>`:'');
 if(step===1){
  showModal('连接飞书 · 配置应用',header+`<p>仅首次需要配置。配置后登录一次，即可读取不同的稿件链接。</p><div class="feishu-setup-guide"><b>先在飞书完成准备</b><ol><li><a href="https://open.feishu.cn/app" target="_blank" rel="noreferrer">打开飞书开放平台 ↗</a>，创建或选择企业自建应用。</li><li>在「权限管理」添加以下用户身份权限，按平台提示发布生效：<code class="feedback-code">offline_access<br>docx:document:readonly<br>sheets:spreadsheet:readonly<br>docs:document.media:download<br>docs:document.comment:read</code></li><li>在「安全设置」的重定向 URL 中添加：<code class="feedback-code">${esc(f.redirect_uri||'')}</code>${button('复制回调地址','connect-copy-callback','ghost')}</li></ol></div><p>将「凭证与基础信息」中的两项凭证填到下面。这不是模型 API Key，也不是你的账号密码。</p>`+field('App ID','app_id',f.app_id||'','飞书应用的 App ID')+`<div class="form-row"><label for="connect-secret">App Secret ${f.configured?'（留空沿用）':''}</label><input id="connect-secret" name="app_secret" type="password" autocomplete="new-password" ${f.configured?'':'required'}></div><details><summary>知识库链接（选填）</summary><label class="check-line"><input type="checkbox" name="wiki_enabled" ${f.wiki_enabled?'checked':''}>读取 /wiki/ 链接，还需开通 wiki:wiki:readonly</label></details><p class="field-help">应用密钥仅由本地服务使用。保存配置后继续登录授权；保存不代表已经连接成功。</p>`,'保存并继续',true,'feishu-setup');
 }else if(step===2){
  showModal('连接飞书 · 登录授权',header+`<h3>应用已准备好，登录你的飞书账号</h3><p>请使用能打开稿件的账号。授权后回到这里检查连接。</p><div class="actions">${authUrl?`<a class="btn primary" href="${esc(authUrl)}" target="_blank" rel="noreferrer">打开飞书授权页 ↗</a>`:button('登录飞书并授权','connect-authorize','primary')}${button('我已授权，检查连接','connect-check')}</div><p class="field-help">配置权限后仍需完成账号授权。若飞书提示权限或回调地址有误，可返回检查应用配置。</p>${button('返回应用配置','connect-config','ghost')}`,'',true,'feishu-login');
 }else{
  showModal('飞书连接已完成',header+`<h3>账号已授权</h3><p>接下来粘贴稿件链接并读取预览。无需为每份稿件重复配置；每份文档的访问权限会在读取时验证。</p>${f.storage==='session'?'<div class="notice">当前连接仅临时保存，服务重启后需重新配置。</div>':''}<div class="actions">${button(feishuConnectReturn?.writeKind?'返回写回预览':feishuConnectReturn?'返回稿件，继续读取':'完成','connect-finish','primary')}${button('重新配置','connect-config','ghost')}${button('清除本机连接','connect-disconnect','ghost')}</div>`,'',true,'feishu-connected');
 }
}
async function feishuConnectSave(data){
 S.feishu=await api('/api/feishu/settings',{...data,wiki_enabled:!!data.wiki_enabled,script_enabled:true});
 feishuManualShow();
}
async function feishuConnectCheck(){
 await refresh();
 const f=S.feishu?.manual||S.feishu||{};
 const kind=feishuConnectReturn?.writeKind;
 const flag=kind==='sheet'?'sheet_write_authorized':kind==='doc'?'write_authorized':'media_authorized';
 const permission=kind==='sheet'?'表格编辑':kind==='doc'?'文档编辑':'图片读取';
 if(feishuManualAuthURL&&f.user_connected&&f[flag])feishuManualAuthURL='';
 feishuManualShow(false,feishuManualAuthURL?`尚未检测到${permission}授权。请在飞书页面确认后再检查。`:feishuConnectStep()===2?'尚未检测到授权完成。请先在飞书页面确认授权，再检查连接。':'');
}
async function feishuConnectFinish(){
 clearTimeout(feishuConnectTimer);
 feishuManualAuthURL='';
 const previous=feishuConnectReturn;feishuConnectReturn=null;
 if(previous){
  modalRoot.replaceChildren(previous.node);modalDirty=previous.dirty;
  if(previous.opener?.isConnected)previous.opener.focus({preventScroll:true});
  const notice=$('.feishu-connect-notice');if(notice)notice.hidden=feishuConnectStep()===3;
  if($('#modal-form')?.dataset.kind==='review-intake')reviewIntakeSubmitState();
 }else{closeModal(true);const card=$('.feishu-connect-card');if(card)card.outerHTML=feishuConnectCard()}
}
document.addEventListener('keydown',async e=>{
 if(e.key!=='Escape'||!$('#modal-form')?.dataset.kind?.startsWith('feishu-'))return;
 e.stopImmediatePropagation();e.preventDefault();
 if(modalDirty&&!confirm('关闭将放弃本次未保存的应用配置，是否继续？'))return;
 await feishuConnectFinish();
},true);
document.addEventListener('submit',async e=>{
 if(!e.target.dataset.kind?.startsWith('feishu-'))return;
 e.preventDefault();e.stopImmediatePropagation();
 if(e.target.dataset.kind!=='feishu-setup')return;
 const submit=$('[type="submit"]',e.target);if(submit.disabled)return;submit.disabled=true;
 try{await feishuConnectSave(Object.fromEntries(new FormData(e.target)))}catch(error){$('#modal-error').innerHTML=`<div class="form-error" role="alert">${esc(error.message)}</div>`}finally{if(submit.isConnected)submit.disabled=false}
},true);
document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-action]');if(!el||el.disabled)return;
 const action=el.dataset.action;
 if(action==='close-modal'&&$('#modal-form')?.dataset.kind?.startsWith('feishu-')){
  e.stopImmediatePropagation();if(modalDirty&&!confirm('关闭将放弃本次未保存的应用配置，是否继续？'))return;await feishuConnectFinish();return;
 }
 if(!action.startsWith('connect-'))return;e.stopImmediatePropagation();el.disabled=true;
 try{
  if(action==='connect-open')await feishuConnectOpen();
  else if(action==='connect-reauthorize'&&feishuConnectReturn?.writeKind)await feishuAutoStart(true,feishuConnectReturn.writeKind);
  else if(action==='connect-reauthorize')await feishuConnectOpen(true);
  else if(action==='connect-config'){clearTimeout(feishuConnectTimer);feishuManualShow(true)}
  else if(action==='connect-authorize'){const r=await api('/api/feishu/authorize',{});feishuManualShow(false,'',''+r.url)}
  else if(action==='connect-check')await feishuConnectCheck();
  else if(action==='connect-finish')await feishuConnectFinish();
  else if(action==='connect-copy-callback'){await navigator.clipboard.writeText(S.feishu.redirect_uri);toast('回调地址已复制。')}
  else if(action==='connect-disconnect'){S.feishu=await api('/api/feishu/disconnect',{});feishuConnectShow()}
  else if(action==='connect-auto-start')await feishuAutoStart(!!feishuConnectReturn?.writeKind,feishuConnectReturn?.writeKind||false);
  else if(action==='connect-auto-cancel'){S.feishu.cli=await api('/api/feishu/connect/cancel',{});clearTimeout(feishuConnectTimer);feishuConnectShow()}
  else if(action==='connect-auto-check')await feishuAutoPoll(true);
 }catch(error){const box=$('#modal-error');if(box)box.innerHTML=`<div class="form-error" role="alert">${esc(error.message)}</div>`;else toast(error.message,true)}finally{el.disabled=false}
},true);

function feishuSafeURL(url){try{const u=new URL(url);return u.protocol==='https:'&&['open.feishu.cn','accounts.feishu.cn'].includes(u.hostname)&&!u.username&&!u.password&&(!u.port||u.port==='443')?url:''}catch{return ''}}
function feishuConnectShow(){
 const f=S.feishu||{},c=f.cli||{},scope=feishuConnectReturn?.writeKind,writeFlag=scope==='sheet'?'sheet_write_authorized':'write_authorized';
 const ready=feishuConnectStep()===3&&!c.busy&&c.state!=='error'&&(!scope||f[writeFlag]!==false);
 const expired=f.user_authorization==='expired'||c.error_code==='authorization_expired';
 const storageBlocked=c.error_code==='credential_store_unavailable';
 feishuConnectRendered=JSON.stringify(f);
 if(ready&&f.mode!=='cli'&&f.mode!=='api'){feishuManualShow();return}
 const titles={preparing:'正在准备连接',installing:'首次使用，正在安装连接器',creating:'正在获取飞书创建页面',waiting_app:'第一步：创建飞书应用',authorizing:'正在准备账号授权',waiting_auth:scope?'请确认飞书编辑权限':'请确认飞书读取权限',checking:'正在检查连接',connected:'飞书连接已完成',reauthorization_required:'飞书授权已过期',error:'连接尚未完成',idle:f.configured?'继续飞书授权':'连接飞书'};
 const url=feishuSafeURL(c.url),phase=ready?3:f.configured||['authorizing','waiting_auth','checking'].includes(c.state)?2:1;
 const steps=feishuConnectSteps(phase).replace('配置应用','创建应用').replace('登录授权',scope?'授权编辑':'授权读取');
 const actions=ready?button(feishuConnectReturn?.writeKind?'返回写回预览':feishuConnectReturn?'返回稿件，继续读取':'完成','connect-finish','primary')+button('重新授权读取权限','connect-reauthorize','ghost')+button('清除本机连接','connect-disconnect','ghost'):storageBlocked?button('检查修复结果','connect-auto-check','primary'):c.busy?button('检查连接','connect-auto-check')+button('暂停连接','connect-auto-cancel','ghost'):button(expired?'重新授权':f.configured?'继续授权':c.state==='error'?'重新连接':'连接飞书',expired?'connect-reauthorize':'connect-auto-start','primary');
 const message=storageBlocked?'飞书凭证无法保存到 Windows。请在本机双击 Start-Current-Workbench.cmd，启动器会检查并恢复异常后台。完成后回来检查，不要重复创建应用。':c.state==='waiting_auth'?(scope?'请在飞书授权页确认'+(scope==='sheet'?'表格':'文档')+'编辑权限，再返回写回预览。':'已有应用会保留。请在飞书「权限授权」页面确认稿件、配图和评论的读取权限。'):c.message||(f.configured?'已有应用会保留，请继续完成账号授权。':'工作台会自动准备连接。请按步骤在飞书官方页面完成确认。');
 showModal(ready?'飞书连接已完成':titles[c.state]||'连接飞书',steps+`<div class="feishu-auto-status" role="status"><h3>${ready?'飞书账号已连接':titles[c.state]||'自动准备，登录即可连接'}</h3><p>${ready?(scope?'授权已完成，可以返回刚才的预览继续写回。':'粘贴不同稿件链接即可读取；每份文档的访问权限会在读取时验证。'):esc(message)}</p></div>${url?`<a class="btn primary" href="${esc(url)}" target="_blank" rel="noreferrer">${c.state==='waiting_app'?'打开飞书创建页面':'继续飞书授权'} ↗</a><p class="field-help">如果没有看到新的飞书页面，请点击上方按钮。确认后工作台会自动更新，无需反复检查。</p>${c.qr?.startsWith('data:image/png;base64,')?`<img class="feishu-auth-qr" src="${esc(c.qr)}" alt="用飞书扫描二维码完成连接">`:''}`:''}<div class="actions">${actions}</div><p class="field-help">工作台会在你确认写回后，将所选版本写入飞书。</p><details class="feishu-advanced"><summary>高级：手动配置应用</summary><p class="field-help">已有应用凭证，或自动连接无法使用时，可切换到手动配置。</p>${button('填写 App ID 和 Secret','connect-config','ghost')}</details>`,'',true,'feishu-auto');
 if(url&&url!==feishuConnectLastURL){
  feishuConnectLastURL=url;
  try{window.open(url,'_blank','noopener,noreferrer')}catch{}
 }
}
async function feishuAutoStart(reauthorize=false,write=false){
 clearTimeout(feishuConnectTimer);feishuConnectLastURL='';
 S.feishu={...(S.feishu||{}),mode:S.feishu?.mode==='cli'?'cli':'api',cli:{state:'preparing',busy:true,message:'正在准备飞书官方连接…'}};feishuConnectShow();
 const request=write==='sheet'?{reauthorize:true,sheet_write:true}:write?{reauthorize:true,write:true}:reauthorize?{reauthorize:true}:{};
 try{S.feishu.cli=await api('/api/feishu/connect/start',request);await feishuAutoPoll()}
 catch(error){S.feishu.cli={state:'error',busy:false,message:error.message};if($('#modal-form')?.dataset.kind==='feishu-auto')feishuConnectShow()}
}
async function feishuAutoPoll(verify=false){
 clearTimeout(feishuConnectTimer);
 try{S.feishu=await api(verify?'/api/feishu/connect/check':'/api/feishu/connect/status',{});
  if($('#modal-form')?.dataset.kind!=='feishu-auto')return;
  const errorBox=$('#modal-error');if(errorBox)errorBox.innerHTML='';
  if(JSON.stringify(S.feishu)!==feishuConnectRendered)feishuConnectShow();
  if(S.feishu.cli?.busy)feishuConnectTimer=setTimeout(feishuAutoPoll,2000);
 }catch(error){if($('#modal-form')?.dataset.kind==='feishu-auto'){
  const errorBox=$('#modal-error');if(errorBox)errorBox.innerHTML=`<div class="form-error">连接检查暂时中断，正在自动重试；已完成的飞书确认会保留。</div>`;
  feishuConnectTimer=setTimeout(feishuAutoPoll,3000);
 }}
}
