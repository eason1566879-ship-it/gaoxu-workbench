'use strict';
let modelPicker=null,modelPickerAnchor=null,modelPickerEpoch=0;
const discoveredModels=new Map();
function modelProviders(){
 return Array.isArray(S.settings.providers)?S.settings.providers:[{...S.settings,id:'',name:'当前供应商'}];
}
function providerForOverride(override){
 if(!override?.model)return null;
 const providers=modelProviders();
 if(override.provider_id)return providers.find(p=>p.id===override.provider_id&&p.base_url===override.base_url);
 const matches=providers.filter(p=>p.base_url===override.base_url);
 return matches.length===1?matches[0]:null;
}
const composerPreferences=new Map();
function composerPrefKey(){return 'workbench.review.composer.'+JSON.stringify([S.data_path||'',detail.project_id,detail.id])}
function readComposerPrefs(){
 const key=composerPrefKey();
 if(!composerPreferences.has(key)){
  let value;
  try{value=JSON.parse(localStorage.getItem(key))}catch{}
  composerPreferences.set(key,value&&typeof value==='object'?value:{});
 }
 return composerPreferences.get(key);
}
function saveComposerPrefs(change){
 const key=composerPrefKey(),value={...readComposerPrefs(),...change};
 composerPreferences.set(key,value);
 try{localStorage.setItem(key,JSON.stringify(value))}catch{}
}
function reviewTurnOptions(){
 const prefs=readComposerPrefs(),override=prefs.model_override,options={};
 const provider=providerForOverride(override);
 if(provider&&provider.api_key_set!==false){
  options.model_override={...override,...(provider.id?{provider_id:provider.id}:{})};
  if(override.provider_id){
   const saved=provider.model===override.model?provider:provider.model_options?.find(m=>m.model===override.model);
   if(saved)Object.assign(options.model_override,{vision_enabled:!!saved.vision_enabled,context_window:saved.context_window??null});
  }
 }
 if(prefs.use_history===false)options.use_history=false;
 if(prefs.use_project_memory===false)options.use_project_memory=false;
 return options;
}
function currentReviewModel(){
 const override=reviewTurnOptions().model_override;
 return override?{...providerForOverride(override),...override}:S.settings;
}
const modelTokens=n=>Number.isFinite(n)?n.toLocaleString('zh-CN'):'未返回';
function reviewExecution(run,stage='AI 执行信息'){try{return JSON.parse(run.steps.findLast(s=>s.stage===stage)?.content||'null')}catch{return null}}
function reviewUsageControls(runs=detail.runs){
 const run=runs.find(r=>r.status==='completed'&&reviewExecution(r)),m=run&&reviewExecution(run);
 if(!m)return '<span class="review-usage-empty" title="完成下一次审稿后显示服务商返回的用量">上下文 · 待统计</span>';
 const scope=m.reference_scope||run.steps.find(s=>s.stage==='本轮资料范围')?.content;
 const rate=Number.isFinite(m.cache_hit_rate)?(m.cache_hit_rate*100).toFixed(1)+'%':'未返回';
 const context=modelTokens(m.context_input_tokens);
 const condensed=run.steps.some(s=>s.stage==='AI 精简执行信息')?(reviewExecution(run,'AI 精简执行信息')||{}):null;
 const judged=run.steps.some(s=>s.stage==='AI 分级执行信息')?(reviewExecution(run,'AI 分级执行信息')||{}):null;
 return `<details class="review-usage"><summary title="上轮审稿的上下文与缓存用量">上下文 ${context}${Number.isFinite(m.context_usage_rate)?' · '+(m.context_usage_rate*100).toFixed(1)+'%':''} · 缓存 ${rate}</summary><div><strong>上轮审稿 · ${esc(m.model||run.model)}</strong>${scope?`<p>本轮资料：${esc(scope)}</p>`:''}<p>最后一次请求的输入：${context} tokens</p><p>上下文容量：${m.context_window?modelTokens(m.context_window)+' tokens（手动配置）':'未配置，不估算占用百分比'}</p><p>审稿输入 / 输出：${modelTokens(m.input_tokens)} / ${modelTokens(m.output_tokens)} tokens</p>${judged?`<p>依据核验输入 / 输出：${modelTokens(judged.input_tokens)} / ${modelTokens(judged.output_tokens)} tokens</p>`:''}${condensed?`<p>精简输入 / 输出：${modelTokens(condensed.input_tokens)} / ${modelTokens(condensed.output_tokens)} tokens</p>`:''}<p>缓存命中：${modelTokens(m.cached_tokens)} tokens · ${rate}</p><p>${m.history_notice?esc(m.history_notice):`历史对话：${m.history_turns??0} 轮 · ${m.history_summarized?'已摘要压缩':'未摘要压缩'}`}</p><small>缓存率 = 审稿已缓存输入 / 审稿总输入。审稿用量包含生成和工具调用，上下文、缓存不含依据核验和精简；两者用量单列。均不含独立的记忆整理和历史摘要调用。数据由接口返回，未返回不代表 0%。</small></div></details>`;
}
function reviewModelControls(){
 if(typeof ready==='function'&&!ready()&&!modelProviders().some(p=>p.api_key_set&&p.model))return '';
 const choice=currentReviewModel(),model=choice.model||'选择模型';
 const provider=modelProviders().find(p=>p.id===(choice.provider_id||S.settings.provider_id||''));
 const label=provider?.name?model+' · '+provider.name:model;
 return `<div id="review-model-controls"><button type="button" class="review-model-select" data-action="review-model-menu" aria-haspopup="dialog" aria-expanded="false" aria-label="切换本稿模型，当前为${esc(label)}" title="${esc(label)}"><span>${esc(model)}</span>${icon('down')}</button></div>`;
}
function contextSummary(options){
 if(options.use_history===false&&options.use_project_memory===false)return '仅稿件资料';
 if(options.use_history===false)return '不带历史';
 if(options.use_project_memory===false)return '不带记忆';
 return '上下文';
}
function reviewContextControls(){
 const options=reviewTurnOptions();
 return `<details class="composer-context-menu" name="composer-tools"><summary title="选择带入哪些对话和记忆">${icon('history')}<span>${contextSummary(options)}</span></summary>
 <div class="composer-context-popover"><strong>对话上下文</strong>
 <label><input type="checkbox" name="use_history" ${options.use_history===false?'':'checked'}><span>沿用本稿对话<small>切换模型后也带入当前稿件的问答和摘要</small></span></label>
 <label><input type="checkbox" name="use_project_memory" ${options.use_project_memory===false?'':'checked'}><span>参考审稿经验<small>包括所有项目的通用偏好，以及适用于本稿的经验、案例和样稿</small></span></label>
 <p>当前稿件和项目要求始终带入。选择对本稿后续消息生效。</p></div></details>`;
}
function watchReviewOptionUsage(form){
 const run=detail.runs.find(r=>['queued','running'].includes(r.status));
 if(!form||!run)return;
 async function update(){
  if(!form.isConnected)return;
  try{
   const [progress]=await api('/api/run-progress?id='+encodeURIComponent(run.id));
   if(!form.isConnected||!progress)return;
   if(['queued','running'].includes(progress.status)){setTimeout(update,3000);return}
   if(progress.status!=='completed')return;
   const completed=await api('/api/runs/'+encodeURIComponent(run.id));
   const usage=form.querySelector('.review-usage,.review-usage-empty');
   if(form.isConnected&&usage&&reviewExecution(completed))usage.outerHTML=reviewUsageControls([completed]);
  }catch{ /* Reopening options reads the next saved run from the workspace. */ }
 }
 setTimeout(update,3000);
}
const ModelConversation=reviewConversation;
reviewConversation=()=>{
 const models=new Map(detail.runs.map(run=>[run.id,run.model]));
 return ModelConversation().replace(/<section class="review-turn" data-run="([^"]+)"><div class="review-turn-meta">/g,
   (heading,id)=>models.has(id)?heading+esc(models.get(id))+' · ':heading);
};
function closeModelPicker(focus=false){
 modelPickerEpoch++;modelPicker?.remove();modelPicker=null;
 if(modelPickerAnchor?.isConnected){modelPickerAnchor.setAttribute('aria-expanded','false');modelPickerAnchor.removeAttribute('aria-controls');if(focus)modelPickerAnchor.focus({preventScroll:true})}modelPickerAnchor=null;
}
function modelCacheKey(provider){return JSON.stringify([S.settings.model_revision||'',provider.id,provider.base_url])}
function modelGroups(query=''){
 const current=currentReviewModel(),defaultId=S.settings.provider_id||'';
 return modelProviders().filter(p=>p.api_key_set!==false).map(provider=>{
  const options=new Map((provider.model_options||[]).map(option=>[option.model,option]));
  if(provider.model)options.set(provider.model,provider);
  const selected=(current.provider_id||defaultId)===provider.id?current.model:null;
  if(selected&&!options.has(selected))options.set(selected,current);
  const found=discoveredModels.get(modelCacheKey(provider))?.models||[];
  for(const id of found)if(!options.has(id))options.set(id,{model:id});
  const all=[...options.values()].filter(m=>!query||[provider.name,provider.base_url,m.model].some(value=>String(value||'').toLowerCase().includes(query)));
  return {provider,selected,models:all};
 });
}
function modelRows(){
 if(!modelPicker)return;
 const query=modelPicker.querySelector('[name="model-search"]').value.trim().toLowerCase();
 const list=modelPicker.querySelector('.model-picker-list');
 const old=list.contains(document.activeElement)?document.activeElement.dataset:null,top=list.scrollTop;
 const groups=modelGroups(query);
 list.innerHTML=groups.filter(group=>group.models.length).map(({provider,selected,models})=>{
  const label=groups.some(g=>g.provider.id!==provider.id&&g.provider.name===provider.name)?provider.name+' · '+provider.base_url:provider.name;
  return `<section class="model-provider-group" aria-label="${esc(label)}"><h3>${esc(label)}</h3>${models.map(option=>{
   const id=option.model,picked=id===selected,isDefault=provider.id===(S.settings.provider_id||'')&&id===S.settings.model;
   const capacity=option.context_window?new Intl.NumberFormat('en',{notation:'compact',maximumFractionDigits:1}).format(option.context_window):'';
   const meta=[isDefault?'默认':'',option.vision_enabled?'看图':'',capacity?capacity+' 上下文':''].filter(Boolean).join(' · ');
   return `<button type="button" class="model-choice${picked?' selected':''}" data-action="review-model-pick" data-provider="${esc(provider.id)}" data-model="${esc(id)}" aria-pressed="${picked}" title="${esc(id)}"><span class="model-choice-name">${esc(id)}</span>${meta?`<small>${esc(meta)}</small>`:''}<i aria-hidden="true">${picked?'✓':''}</i></button>`;
  }).join('')}</section>`;
 }).join('')||'<p class="model-no-matches">没有找到模型。可以换个关键词，或添加自定义模型。</p>';
 if(old){const row=Array.from(list.querySelectorAll('button')).find(b=>b.dataset.provider===old.provider&&b.dataset.model===old.model);row?.focus({preventScroll:true})}
 list.scrollTop=top;
}
async function fetchModelChoices(force=false){
 if(!modelPicker)return;
 const menu=modelPicker,epoch=++modelPickerEpoch,providers=modelProviders().filter(p=>p.api_key_set!==false);
 const status=menu.querySelector('.model-picker-status'),button=menu.querySelector('[data-action="review-model-refresh"]');
 const currentKeys=new Set(providers.map(modelCacheKey));
 for(const key of discoveredModels.keys())if(!currentKeys.has(key))discoveredModels.delete(key);
 const pending=providers.filter(p=>force||!discoveredModels.has(modelCacheKey(p)));
 if(!pending.length)return;
 button.disabled=true;status.textContent='正在获取模型列表…';
 const warnings=[];
 const queue=pending.values();
 async function loadNext(){
  for(const provider of queue){
   if(epoch!==modelPickerEpoch||menu!==modelPicker)return;
   const key=modelCacheKey(provider);
   try{
    const result=await api('/api/models/list',provider.id?{provider_id:provider.id}:{});
    if(epoch!==modelPickerEpoch||menu!==modelPicker||result.base_url!==provider.base_url||key!==modelCacheKey(provider))return;
    if(result.warning&&!result.unsupported)warnings.push(provider.name);
    else discoveredModels.set(key,{models:result.models||[]});
    if(result.models?.length)modelRows();
   }catch{warnings.push(provider.name)}
  }
 }
 await Promise.all(Array.from({length:Math.min(3,pending.length)},loadNext));
 if(epoch!==modelPickerEpoch||menu!==modelPicker)return;
 modelRows();button.disabled=false;
 status.textContent=warnings.length&&force?'部分供应商暂未返回列表，仍可使用已保存的模型。':'';
}
async function openModelPicker(anchor){
 if(modelPickerAnchor===anchor){closeModelPicker(true);return}closeModelPicker();
 for(const panel of $$('.review-skill-menu[open],.composer-context-menu[open]'))panel.open=false;
 const menu=document.createElement('section');menu.className='model-picker';menu.id='model-picker-menu';menu.setAttribute('role','dialog');menu.setAttribute('aria-label','选择模型');
 menu.dataset.script=detail.id;menu.dataset.revision=S.settings.model_revision||'';
 menu.innerHTML=`<header><strong>切换模型</strong><button type="button" data-action="review-model-refresh" class="btn ghost">刷新列表</button></header><div class="model-search-input">${icon('search')}<input name="model-search" type="search" aria-label="搜索模型或供应商" placeholder="搜索模型或供应商"></div><div class="model-picker-list"></div><p class="model-picker-status" role="status"></p><footer><a href="#settings" data-action="model-setup-from-script">${icon('edit')} 管理供应商与模型</a></footer>`;
 (anchor.closest('.modal')||document.body).appendChild(menu);modelPicker=menu;modelPickerAnchor=anchor;
 anchor.setAttribute('aria-expanded','true');anchor.setAttribute('aria-controls',menu.id);
 modelRows();positionModelPicker();
 const chosen=menu.querySelector('.model-choice.selected');
 if(chosen)chosen.scrollIntoView({block:'nearest'});
 menu.querySelector('[name="model-search"]').focus({preventScroll:true});await fetchModelChoices();
}
function positionModelPicker(){
 const menu=modelPicker;
 if(!menu)return;
 if(!modelPickerAnchor?.isConnected){closeModelPicker();return}
 const rect=modelPickerAnchor.getBoundingClientRect(),width=Math.min(405,window.innerWidth-16);
 const above=rect.top-14,below=window.innerHeight-rect.bottom-14,opensBelow=below>=Math.min(370,above);
 menu.style.width=width+'px';
 menu.style.left=Math.max(8,Math.min(rect.right-width,window.innerWidth-width-8))+'px';
 menu.style.maxHeight=Math.min(480,Math.max(60,opensBelow?below:above))+'px';
 menu.style.top=opensBelow?(rect.bottom+6)+'px':'auto';
 menu.style.bottom=opensBelow?'auto':(window.innerHeight-rect.top+6)+'px';
}
function pickReviewModel(model,extras={},providerId=S.settings.provider_id||''){
 if(modelPicker&&(modelPicker.dataset.script!==detail?.id||modelPicker.dataset.revision!==(S.settings.model_revision||'')||!modelPickerAnchor?.isConnected)){
  closeModelPicker();return;
 }
 const provider=modelProviders().find(p=>p.id===providerId);if(!provider)return;
 const neededConnection=typeof ready==='function'&&!ready();
 const stored=provider.model===model?provider:provider.model_options?.find(m=>m.model===model);
 const sameDefault=providerId===(S.settings.provider_id||'')&&model===S.settings.model;
 const override=model&&!sameDefault?{...(provider.id?{provider_id:provider.id}:{}),base_url:provider.base_url,model,vision_enabled:!!stored?.vision_enabled,context_window:stored?.context_window??null,...extras}:null;
 saveComposerPrefs({model_override:override});
 closeModelPicker();
 const slot=$('#review-model-controls');if(slot)slot.outerHTML=reviewModelControls();
 if(neededConnection&&ready()){
  const submit=$('#review-chat-form [type="submit"]');
  if(submit)submit.disabled=detail.runs.some(run=>['queued','running'].includes(run.status));
  const welcome=$('.review-welcome');
  if(welcome&&typeof reviewWelcome==='function')welcome.outerHTML=reviewWelcome();
  $('.review-connection-note')?.remove();
 }
 for(const warning of $$('[data-review-vision-warning]'))warning.hidden=!!currentReviewModel().vision_enabled;
 $('#review-model-controls .review-model-select')?.focus?.({preventScroll:true});
 toast('本稿下轮使用 '+currentReviewModel().model);
}
document.addEventListener('change',e=>{
 const menu=e.target.closest?.('.composer-context-menu');
 if(!menu||!['use_history','use_project_memory'].includes(e.target.name))return;
 saveComposerPrefs({[e.target.name]:e.target.checked});
 menu.querySelector('summary span').textContent=contextSummary(reviewTurnOptions());
});
document.addEventListener('click',async e=>{
 const trigger=e.target.closest('[data-action="review-model-menu"]');if(trigger){e.preventDefault();e.stopImmediatePropagation();await openModelPicker(trigger);return}
 const action=e.target.closest('[data-action="review-model-pick"],[data-action="review-model-refresh"]');
 if(action){e.preventDefault();e.stopImmediatePropagation();if(action.dataset.action==='review-model-pick')pickReviewModel(action.dataset.model,{},action.dataset.provider);else await fetchModelChoices(true);return}
 if(modelPicker&&e.target.closest('[data-action="model-setup-from-script"]'))closeModelPicker();
 if(modelPicker&&!modelPicker.contains(e.target))closeModelPicker();
},true);
document.addEventListener('input',e=>{if(e.target.name==='model-search'&&modelPicker?.contains(e.target))modelRows()});
document.addEventListener('keydown',e=>{
 if(!modelPicker)return;
 if(e.key==='Escape'){e.preventDefault();e.stopImmediatePropagation();closeModelPicker(true);return}
 if(!modelPicker.contains(e.target)||!['ArrowDown','ArrowUp','Home','End'].includes(e.key))return;
 if(e.target.name==='model-search'&&['Home','End'].includes(e.key))return;
 const rows=Array.from(modelPicker.querySelectorAll('.model-choice'));if(!rows.length)return;
 const index=rows.indexOf(e.target),next=e.key==='Home'?0:e.key==='End'?rows.length-1:
  e.key==='ArrowUp'?(index<=0?rows.length-1:index-1):(index+1)%rows.length;
 e.preventDefault();rows[next].focus();
},true);
document.addEventListener('focusin',e=>{
 if(modelPicker&&!modelPicker.contains(e.target)&&e.target!==modelPickerAnchor)closeModelPicker();
});
window.addEventListener('hashchange',()=>closeModelPicker());window.addEventListener('resize',positionModelPicker);
