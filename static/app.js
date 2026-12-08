'use strict';
// Apply before first paint; theme changes never rerender editors or model settings.
const workbenchThemes=[['green','原色'],['light','浅色'],['dark','深色']];
function applyWorkbenchTheme(value,persist=false){
 const theme=workbenchThemes.some(([id])=>id===value)?value:'green';
 document.documentElement.dataset.theme=theme;
 document.documentElement.style.colorScheme=theme==='dark'?'dark':'light';
 if(persist){try{localStorage.setItem('workbench-theme',theme)}catch{}}
 document.querySelectorAll('[data-workbench-theme]').forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.workbenchTheme===theme)));
}
let savedWorkbenchTheme='green';
try{savedWorkbenchTheme=localStorage.getItem('workbench-theme')||'green'}catch{}
applyWorkbenchTheme(savedWorkbenchTheme);
function themePicker(){return `<details class="theme-menu"><summary class="theme-trigger" aria-label="切换主题" title="切换主题"><span class="theme-trigger-glyph" aria-hidden="true"></span></summary><div class="theme-picker" role="group" aria-label="配色主题">${workbenchThemes.map(([id,label])=>`<button type="button" data-workbench-theme="${id}" aria-label="${label}主题" aria-pressed="${document.documentElement.dataset.theme===id}" title="${label}主题"><span class="theme-swatch theme-swatch-${id}" aria-hidden="true"></span>${label}</button>`).join('')}</div></details>`}
document.addEventListener('click',event=>{const button=event.target.closest('[data-workbench-theme]');if(button)applyWorkbenchTheme(button.dataset.workbenchTheme,true);document.querySelectorAll('.theme-menu[open]').forEach(menu=>{if(button||!menu.contains(event.target)){menu.open=false;if(button)menu.querySelector('summary').focus()}})});
document.addEventListener('keydown',event=>{if(event.key==='Escape')document.querySelectorAll('.theme-menu[open]').forEach(menu=>{menu.open=false;menu.querySelector('summary').focus()})});
window.addEventListener('storage',event=>{if(event.key==='workbench-theme')applyWorkbenchTheme(event.newValue)});

'use strict';
const $ = (s, root=document) => root.querySelector(s);
const $$ = (s, root=document) => [...root.querySelectorAll(s)];
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const paths = {
 help:'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20 M9 9a3 3 0 1 1 5 2.3c-1.5.9-2 1.3-2 2.7 M12 17h.01',
 grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
 folder:'M3 7V5a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z',
 file:'M14 2H5a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V9Z M14 2v7h7 M7 13h10 M7 17h7',
 skill:'m8 3-5 9 5 9 M16 3l5 9-5 9 M14 7l-4 10',
 clock:'M12 8v5l3 2 M22 12A10 10 0 1 1 2 12a10 10 0 0 1 20 0',
 settings:'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M12 2v3 M12 19v3 M2 12h3 M19 12h3 M5 5l2 2 M17 17l2 2 M5 19l2-2 M17 7l2-2',
 plus:'M12 5v14 M5 12h14', search:'M10 3a7 7 0 1 0 0 14 7 7 0 0 0 0-14 M15 15l6 6',
 arrow:'M5 12h14 M13 6l6 6-6 6', chevron:'m9 5 7 7-7 7', down:'m6 9 6 6 6-6',
 check:'m5 12 4 4L19 6', bot:'M8 5h8a4 4 0 0 1 4 4v9H4V9a4 4 0 0 1 4-4Z M12 2v3 M8 10v3 M16 10v3 M9 17h6 M1 10v5 M23 10v5',
 sparkle:'m12 2 2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5Z',
 download:'M12 3v12 m-5-5 5 5 5-5 M4 16v5h16v-5', upload:'M12 16V4 m-5 5 5-5 5 5 M4 17v4h16v-4',
 user:'M16 6a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M4 22v-3a8 8 0 0 1 16 0v3',
 close:'m6 6 12 12 M6 18 18 6', edit:'m15 4 5 5 M3 21l5-1L21 7l-5-5L3 15Z',
 shield:'m12 2 9 4v6c0 6-9 10-9 10S3 18 3 12V6Z m-4 10 3 3 5-6',
 history:'M3 11a9 9 0 1 1 3 8 M3 4v7h7 M12 7v6l4 2', menu:'M4 6h16 M4 12h16 M4 18h16',
 sidebar:'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z M9 4v16',
 logo:'M4 5h16 M4 12h11 M4 19h7 M20 17v4 M18 19h4', copy:'M9 9h12v12H9z M15 9V3H3v12h6', play:'m8 4 13 8-13 8Z', link:'m9 15 6-6 M8 17l-2 2a4 4 0 0 1-6-6l5-5a4 4 0 0 1 6 0 M16 7l2-2a4 4 0 0 1 6 6l-5 5a4 4 0 0 1-6 0'
};
const icon = name => `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name]||paths.file}"/></svg>`;
const button=(text,action,cls='',extra='')=>`<button type="button" class="btn ${cls}" data-action="${action}" ${extra}>${text}</button>`;
const statusNames={draft:'待 AI 审稿',reviewed:'待你处理',approved:'已归档',queued:'排队中',running:'运行中',completed:'已完成',failed:'执行失败',cancelled:'已停止'};
const badge=s=>`<span class="status ${s}">${statusNames[s]||esc(s)}</span>`;
const fmt = (value, full=false) => value ? new Date(value).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',...(full?{year:'numeric'}:{})}) : '—';
const rel=value=>{const n=Math.max(0,Date.now()-new Date(value));return n<60000?'刚刚':n<3600000?Math.floor(n/60000)+' 分钟前':n<86400000?Math.floor(n/3600000)+' 小时前':fmt(value)};
const empty=(title,desc,action='')=>`<div class="empty">${icon('file')}<h3>${title}</h3><p>${desc}</p>${action}</div>`;
let S=null, detail=null, dirty=false, activeHash='', modalDirty=false, toastTimer, loading=false, pollBusy=false, editorBusy=false, settingsDirty=false,editorEpoch=0;
let pendingDetailRefresh=null;
const listViews=new Map();
let workbenchDashboard=()=>overview();
let modelTestRequest=0;
const ui={filter:'all',search:'',projectFilter:'all',projectTab:'scripts',editorTab:'edit',mode:'pipeline',instruction:'',selectedSkills:[],runId:null,left:null,right:null};
const app=$('#app'), modalRoot=$('#modal-root');

let presentedModelRevision=null;
const modelRequestPaths=new Set(['/api/runs','/api/review/chat','/api/review/prepare','/api/learning/retry','/api/learning/extract','/api/settings','/api/settings/test','/api/models/select','/api/models/list','/api/models/remove-provider','/api/models/remove-option','/api/feedback/organise']);
async function api(path,data,briefFile){
  const settingsForm=(path==='/api/settings'||path==='/api/settings/test'||path.startsWith('/api/models/'))?$('#settings-form'):null;
  if(data&&(modelRequestPaths.has(path)||(path==='/api/versions'&&data.extract_experience))){
    const revision=settingsForm?.dataset.modelRevision||modalRoot.firstElementChild?.dataset.modelRevision||presentedModelRevision;
    data={...data,expected_model_revision:revision};
  }
  let options={};
  if(data!==undefined){
    const headers={'X-Workbench-Token':S?.token||''};
    if(briefFile){
      const meta=new TextEncoder().encode(JSON.stringify({...data,brief_file_name:briefFile.name}));
      headers['Content-Type']='application/octet-stream';
      headers['X-Workbench-Metadata-Length']=String(meta.byteLength);
      options={method:'POST',headers,body:new Blob([meta,briefFile])};
    }else{
      headers['Content-Type']='application/json';
      options={method:'POST',headers,body:JSON.stringify(data)};
    }
  }
  let response,value;
  try{
    response=await fetch(path,options);
    value=await response.json();
  }catch{
    const error=new Error('未收到本机工作台的完整响应，请确认服务仍在运行后重试。');
    error.unconfirmed=true;
    throw error;
  }
  if(!response.ok){
    const error=new Error(value.error||'操作未完成');
    error.status=response.status;
    if(response.status===409&&value.model_settings&&settingsForm){
      if(settingsForm.isConnected&&confirm(error.message+'\n是否载入最新设置？确定会清空本表单尚未保存的输入，取消会保留输入供你核对。')){
        S.settings=value.model_settings;
        presentedModelRevision=S.settings.model_revision;
        settingsDirty=false;
        await render();
        error.message='已载入最新连接设置。请核对后再测试或修改。';
      }
    }else if(response.status===409&&value.model_settings&&path!=='/api/models/list'&&confirm(error.message+'\n是否在本窗口使用以上连接？确认后请重新执行刚才的操作。')){
      S.settings=value.model_settings;
      presentedModelRevision=S.settings.model_revision;
      if(modalRoot.firstElementChild)modalRoot.firstElementChild.dataset.modelRevision=presentedModelRevision;
      const slot=$('#review-model-controls');
      if(slot&&typeof reviewModelControls==='function')slot.outerHTML=reviewModelControls();
    }
    if(response.status===409&&value.existing_script)error.existingScript=value.existing_script;
    if(response.status===409&&value.current_review_item)error.currentReviewItem=value.current_review_item;
    if(response.status===409&&(value.current_project||value.current_fields)){error.currentFields=value.current_project||value.current_fields;error.conflictingFields=value.conflicting_fields}
    throw error;
  }
  if((path==='/api/settings'||path.startsWith('/api/models/'))&&value.model_revision)presentedModelRevision=value.model_revision;
  return value;
}
function toast(message,error=false){clearTimeout(toastTimer);$('#toast-root').innerHTML=`<div class="toast ${error?'error':''}">${esc(message)}</div>`;toastTimer=setTimeout(()=>$('#toast-root').innerHTML='',error?7500:3800)}
async function testSavedModel(button){
 const form=button.closest('form'),output=form.querySelector('#connection-result');
 if(settingsDirty){output.textContent='请先保存更改，再测试当前连接。';return}
 const request=++modelTestRequest,revision=form.dataset.modelRevision;
 const provider=S.settings.providers?.find(p=>p.id===form.dataset.provider)||S.settings;
 const label=provider.model+' · '+provider.base_url;
 const stillCurrent=()=>request===modelTestRequest&&form.isConnected&&revision===S.settings.model_revision;
 button.disabled=true;
 output.textContent='正在测试 '+label+'…';
 try{
   const result=await api('/api/settings/test',provider.id?{provider_id:provider.id}:{});
   if(stillCurrent())output.textContent='连接成功 · '+label+'。'+result.message;
 }catch(error){
   if(stillCurrent())output.textContent='测试未完成 · '+label+'。'+error.message;
 }
}
async function refresh(){S=await api('/api/state')}
function route(){const [page='overview',id]=location.hash.slice(1).split('/');return {page,id}}
function navigate(hash){if(location.hash===hash){render()}else location.hash=hash}
function focusManuscriptSearch(){
 const search=$('#search-scripts');
 search?.scrollIntoView({block:'center'});
 search?.focus({preventScroll:true});
}
function isListPage(hash){return hash==='#overview'||hash==='#manuscripts'||hash.startsWith('#manuscripts/')||hash.startsWith('#project/')}
function rememberListPosition(){
 if(!activeHash||activeHash!==location.hash||!isListPage(activeHash))return;
 const view=listViews.get(activeHash)||{};
 view.top=window.scrollY||0;
 listViews.set(activeHash,view);
}
window.addEventListener('scroll',rememberListPosition,{passive:true});
function activeProject(){const r=route();return r.page==='project'?r.id:r.page==='script'?detail?.project_id:null}
function initials(name){return [...String(name)].slice(0,1).join('')}
function ready(){
 const model=detail&&route().page==='script'&&typeof currentReviewModel==='function'?currentReviewModel():S.settings;
 return !!(model.api_key_set&&model.model);
}

// Project navigation expands locally, without replacing the manuscript editor.
const projectNavOpen=new Map(),projectNavAll=new Map();
let projectNavRoute='';
function projectNavScripts(projectId){return S.scripts.filter(s=>s.project_id===projectId)}
function syncProjectNavRoute(){
 const r=route(),key=r.page+'/'+(r.id||'');if(projectNavRoute===key)return;
 projectNavRoute=key;
 const script=r.page==='script'?S.scripts.find(s=>s.id===r.id):null,pid=r.page==='project'?r.id:script?.project_id||activeProject();
 if(pid)projectNavOpen.set(pid,true);
 if(script&&projectNavScripts(pid).findIndex(s=>s.id===script.id)>=5)projectNavAll.set(pid,true);
}
function projectNavScriptEntry(s,r=route()){
 const active=r.page==='script'&&r.id===s.id;
 return `<div class="project-script-row ${active?'active':''}"><a class="project-script-link ${active?'active':''}" href="#script/${esc(s.id)}" title="${esc(s.title)}${s.creator_name?' · '+esc(s.creator_name):''}" ${active?'aria-current="page"':''}>${icon('file')}<span>${esc(s.title)}</span></a>${typeof lifecycleSidebarTrigger==='function'?lifecycleSidebarTrigger(s):''}</div>`;
}
function projectNavEntry(project){
 const scripts=projectNavScripts(project.id),open=projectNavOpen.get(project.id)===true,all=projectNavAll.get(project.id)===true,r=route(),pid=activeProject(),listId='project-scripts-'+project.id;
 const visible=all?scripts:scripts.slice(0,5);
 return `<div class="project-nav-row ${pid===project.id?'current-project':''}"><button type="button" class="project-disclosure" data-action="project-nav-toggle" data-id="${esc(project.id)}" aria-expanded="${open}" aria-controls="${esc(listId)}" aria-label="${open?'收起':'展开'}项目 ${esc(project.name)} 的脚本" title="${open?'收起':'展开'}脚本">${icon('chevron')}</button><a class="project-nav-link" data-action="project-nav-open" data-id="${esc(project.id)}" href="#project/${esc(project.id)}" title="${esc(project.name)} · ${r.page==='project'&&r.id===project.id?(open?'点击收起':'点击展开'):'进入项目'}" ${r.page==='project'&&r.id===project.id?`aria-current="page" aria-expanded="${open}" aria-controls="${esc(listId)}"`:''}>${icon('folder')}<span class="project-nav-name">${esc(project.name)}</span><span class="project-nav-count" aria-label="${scripts.length} 份脚本">${scripts.length}</span></a><button type="button" class="project-manage-trigger" data-action="project-manage" data-id="${esc(project.id)}" aria-label="管理项目 ${esc(project.name)}" aria-haspopup="menu" aria-expanded="false">⋯</button></div><div id="${esc(listId)}" class="project-script-list" ${open?'':'hidden'}>${visible.map(s=>projectNavScriptEntry(s,r)).join('')||'<p class="project-script-empty">暂无脚本</p>'}${scripts.length>5?`<button type="button" class="project-script-more" data-action="project-nav-more" data-id="${esc(project.id)}" aria-expanded="${all}" aria-controls="${esc(listId)}">${all?'收起为 5 份':'展开其余 '+(scripts.length-5)+' 份'}${icon(all?'down':'chevron')}</button>`:''}</div>`;
}
function projectNavigation(){
 syncProjectNavRoute();
 return S.projects.map(p=>`<div class="project-nav-group" data-project="${esc(p.id)}">${projectNavEntry(p)}</div>`).join('');
}
function toggleProjectNavigation(id,all=false,focusAction=all?'project-nav-more':'project-nav-toggle'){
 const project=S.projects.find(p=>p.id===id);if(!project)return;
 const state=all?projectNavAll:projectNavOpen;state.set(id,!state.get(id));
 const group=$$('.project-nav-group').find(node=>node.dataset.project===id);if(!group)return;
 const nav=$('.project-nav'),scroll=nav?.scrollTop;
 group.innerHTML=projectNavEntry(project);
 group.querySelector(`[data-action="${focusAction}"]`)?.focus({preventScroll:true});
 if(nav)nav.scrollTop=scroll;
}

function sidebar(){
 const r=route();
 const management=[['skills','skill','审稿 Skill'],['cases','history','项目案例库'],['runs','clock','运行记录'],['settings','settings','工作台设置']];
 const managing=management.some(([page])=>page===r.page);
 return `<aside class="sidebar" id="workspace-sidebar"><button type="button" class="icon-button mobile-close" data-action="close-menu" aria-label="关闭导航">${icon('close')}</button>
 <nav aria-label="主导航"><a class="nav-item ${r.page==='overview'?'active':''}" href="#overview" ${r.page==='overview'?'aria-current="page"':''}>${icon('sidebar')}工作台总览</a>
 <a class="nav-item ${['manuscripts','script'].includes(r.page)?'active':''}" href="#manuscripts" ${r.page==='manuscripts'?'aria-current="page"':''}>${icon('file')}全部稿件</a>
 <a class="nav-item ${['projects','project'].includes(r.page)?'active':''}" href="#projects" ${r.page==='projects'?'aria-current="page"':''}>${icon('folder')}项目空间</a></nav>
 <div class="project-nav-heading"><a href="#projects" class="nav-label">常用项目 ${icon('chevron')}</a><button type="button" class="project-add" data-action="new-project" aria-label="新建项目" title="新建项目">${icon('plus')}</button></div><nav class="project-nav" aria-label="我的项目与脚本">${projectNavigation()}</nav>
 <details class="management-nav" ${managing?'open':''}><summary class="nav-item ${managing?'management-current':''}">${icon('settings')}管理与设置<span class="management-chevron">${icon('chevron')}</span></summary><nav aria-label="管理与设置">${management.map(([p,i,n])=>`<a class="nav-item ${r.page===p?'active':''}" ${r.page===p?'aria-current="page"':''} href="#${p}">${icon(i)}${n}</a>`).join('')}</nav></details>
 </aside>`;
}
const narrowSidebar=window.matchMedia?.('(max-width: 700px)');
let desktopSidebarCollapsed=false;
try{desktopSidebarCollapsed=localStorage.getItem('workbench-sidebar-collapsed')==='true'}catch{}
function syncSidebar(open=false,focus=false){
 const shell=$('.shell'),sidebar=$('#workspace-sidebar'),trigger=$('[data-action="menu"]');
 if(!shell||!sidebar||!trigger)return;
 const narrow=!!narrowSidebar?.matches;
 const drawerOpen=narrow&&open, expanded=narrow?drawerOpen:!desktopSidebarCollapsed;
 const main=$('main.main');
 if(main)main.inert=drawerOpen;
 const masthead=$('.studio-masthead');
 if(masthead)masthead.inert=drawerOpen;
 const focusTrigger=(!expanded&&(focus||sidebar.contains(document.activeElement)))||
   (!narrow&&document.activeElement===sidebar.querySelector('[data-action="close-menu"]'));
 if(focusTrigger)trigger.focus({preventScroll:true});
 shell.classList.toggle('sidebar-collapsed',!narrow&&!expanded);
 shell.classList.toggle('mobile-open',drawerOpen);
 sidebar.inert=!expanded;
 const label=expanded?'收起侧栏':'展开侧栏';
 trigger.setAttribute('aria-label',label);
 trigger.setAttribute('title',label);
 trigger.setAttribute('aria-expanded',String(expanded));
 if(drawerOpen&&focus)sidebar.querySelector('[data-action="close-menu"]').focus();
}
function toggleSidebar(){
 if(narrowSidebar?.matches){syncSidebar(!$('.shell.mobile-open'),true);return}
 desktopSidebarCollapsed=!desktopSidebarCollapsed;
 try{localStorage.setItem('workbench-sidebar-collapsed',String(desktopSidebarCollapsed))}catch{}
 syncSidebar();
}
narrowSidebar?.addEventListener('change',()=>syncSidebar());
document.addEventListener('keydown',e=>{
 if(!$('.shell.mobile-open')||modalRoot?.children.length)return;
 if(e.key==='Escape'){syncSidebar(false,true);return}
 if(e.key!=='Tab')return;
 const links=$$('a[href],button:not(:disabled),summary',$('#workspace-sidebar')).filter(el=>el.offsetParent!==null);
 const first=links[0],last=links.at(-1);
 if(e.shiftKey&&document.activeElement===first){e.preventDefault();last?.focus()}
 if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first?.focus()}
});
document.addEventListener('click',e=>{
 if(!$('.shell.mobile-open'))return;
 const current=e.target.closest('#workspace-sidebar a[aria-current="page"]');
 if(current&&!current.hasAttribute('data-action'))syncSidebar(false,true);
 else if(!e.target.closest('#workspace-sidebar,[data-action="menu"]'))syncSidebar();
});
let previousShellHash='';
function shell(content){
 if(!presentedModelRevision)presentedModelRevision=S.settings.model_revision;
 const r=route(),names={overview:'工作台',manuscripts:'稿件',project:'项目空间',projects:'项目空间',cases:'项目案例库',skills:'审稿 Skill',runs:'运行记录',settings:'工作台设置'};
 const management=[['skills','审稿 Skill'],['cases','项目案例库'],['runs','运行记录'],['settings','工作台设置']];
 const managementNav=management.some(([page])=>page===r.page)?`<nav class="studio-management-tabs" aria-label="管理与设置">${management.map(([page,label])=>`<a href="#${page}" ${page===r.page?'aria-current="page"':''}>${label}</a>`).join('')}</nav>`:'';
 let context='';
 if(r.page==='script'&&detail?.project){
   context=`<a href="#project/${esc(detail.project_id)}">${esc(detail.project.name)}</a>`;
 }else if(names[r.page]){
   context=r.page==='project'?'<a href="#projects">项目空间</a>':esc(names[r.page]);
 }
 const header=`<header class="topbar studio-masthead"><div class="studio-identity"><button type="button" class="icon-button mobile-toggle" data-action="menu" aria-label="展开侧栏" aria-controls="workspace-sidebar">${icon('sidebar')}</button>
 <a class="brand" href="#overview" aria-label="稿序首页"><img src="/static/favicon.svg" alt="" width="32" height="32"><strong>稿序</strong></a>
 ${context?`<div class="studio-context">${context}</div>`:''}</div>
 <div class="top-right"><a class="btn studio-global-search" href="#manuscripts/search" data-action="global-manuscript-search" aria-label="搜索稿件" title="搜索稿件">${icon('search')}<span>搜索稿件</span></a>${themePicker()}<button class="icon-button studio-help" data-action="help" aria-label="使用说明" title="使用说明">${icon('help')}</button></div></header>`;
 const navScroll=$('.project-nav')?.scrollTop||0;
 const focused=document.activeElement;
 const focusedLink=$('#workspace-sidebar')?.contains(focused)?focused.closest('a[href]')?.getAttribute('href'):null;
 const keepDrawer=previousShellHash===location.hash&&!!$('.shell.mobile-open');
 previousShellHash=location.hash;
 app.innerHTML=`<div class="shell studio-shell${r.page==='script'?' focus-shell':''}" data-page="${esc(r.page)}">${header}${sidebar()}<button type="button" class="nav-scrim" data-action="close-menu" aria-label="关闭导航" tabindex="-1"></button><main class="main" id="workspace-main"><div class="content">${managementNav}${content}</div></main></div>`;
 syncSidebar(keepDrawer);
 const nav=$('.project-nav');
 if(nav)nav.scrollTop=navScroll;
 if(focusedLink){
   const rail=$('#workspace-sidebar');
   const next=rail.inert?$('[data-action="menu"]'):$$('a[href]',rail).find(link=>link.getAttribute('href')===focusedLink);
   next?.focus({preventScroll:true});
 }
}
function pageHeading(title,desc,actions=''){return `<div class="page-heading"><div><h1>${esc(title)}</h1>${desc?`<p>${esc(desc)}</p>`:''}</div><div class="actions">${actions}</div></div>`}
function newScriptButton(label='新建脚本'){return button(icon('plus')+label,'new-script','primary')}
function metrics(scripts){const items=[['待 AI 审稿',scripts.filter(s=>s.status==='draft').length,'稿件已保存，等待 AI 检查','file'],['待你处理',scripts.filter(s=>s.status==='reviewed').length,'AI 已给出意见，等你查看和处理','user'],['累计脚本',scripts.length,'原稿与每一版修改都留存','folder'],['已归档',scripts.filter(s=>s.status==='approved').length,'已结束编辑的稿件','check']];return `<div class="metrics">${items.map(([t,n,d,i])=>`<div class="metric"><div class="metric-top">${t}${icon(i)}</div><div class="metric-value">${String(n).padStart(2,'0')}</div><div class="metric-foot">${d}</div></div>`).join('')}</div>`}
function scriptTable(scripts){
 const filtered=scripts.filter(s=>(ui.filter==='all'||s.status===ui.filter)&&(ui.projectFilter==='all'||s.project_id===ui.projectFilter)&&`${s.title} ${s.creator_name} ${s.project_name}`.toLowerCase().includes(ui.search.toLowerCase()));
 return filtered.length?`<div class="table-wrap"><table><thead><tr><th>内容 / 达人</th><th>状态</th><th>版本</th><th>更新</th><th></th></tr></thead><tbody>${filtered.map(s=>`<tr class="script-row" data-action="open-script" data-id="${s.id}" tabindex="0" role="link" aria-label="打开脚本 ${esc(s.title)}"><td><div class="script-title"><div class="file-icon">${icon('file')}</div><div><strong>${esc(s.title)}</strong><div class="subline">${esc(s.creator_name)} · ${esc(s.platform||'未设置平台')}</div></div></div></td><td>${badge(s.status)}</td><td><span class="version-badge">V${s.version_number}</span></td><td class="small muted">${rel(s.updated_at)}</td><td class="muted">${icon('chevron')}</td></tr>`).join('')}</tbody></table></div><div class="table-bottom"><span>共 ${filtered.length} 份脚本</span><span>每次保存均生成独立版本 ${icon('shield')}</span></div>`:empty('这里还没有脚本',ui.search||ui.filter!=='all'?'试试其他筛选条件':'添加达人并提交第一份脚本，开启你的审核流程');
}
function taskPanel(scripts,project=false){return `<section class="panel"><div class="panel-head"><h2>内容审核队列</h2><span class="label">${scripts.length} 份内容</span></div><div class="tabs">${[['all','全部脚本'],['draft',statusNames.draft],['reviewed',statusNames.reviewed],['approved',statusNames.approved]].map(([v,n])=>`<button class="tab ${ui.filter===v?'active':''}" data-action="filter" data-value="${v}">${n}<span>${v==='all'?scripts.length:scripts.filter(s=>s.status===v).length}</span></button>`).join('')}</div><div class="table-tools"><label class="search">${icon('search')}<input id="search-scripts" aria-label="搜索脚本或达人" placeholder="搜索脚本、达人…" value="${esc(ui.search)}"></label>${!project?`<select class="filter-select" id="project-filter" aria-label="按项目筛选"><option value="all">所有项目</option>${S.projects.map(p=>`<option value="${p.id}" ${ui.projectFilter===p.id?'selected':''}>${esc(p.name)}</option>`).join('')}</select>`:''}</div><div id="script-table">${scriptTable(scripts)}</div></section>`}
function workflow(){return `<section class="panel workflow"><div class="workflow-top"><span class="agent-symbol">${icon('sparkle')}</span><h2>交给你的内容 Agent</h2></div><p>从脚本到改稿，把重复的事交给 AI。</p><div class="steps">${[['接收达人脚本','按项目与达人自动归档'],['加载专属 Skill','结合品牌 Brief 与达人语气'],['审核 · 改稿 · 复核','分步执行，过程随时可见'],['保存完整版本','修改有记录，原稿可追溯']].map(([a,b],i)=>`<div class="step"><span class="step-num">${i+1}</span><div><h3>${a}</h3><p>${b}</p></div></div>`).join('')}</div>${button((ready()?icon('play'):icon('link'))+(ready()?'开始审核第一份脚本':'连接 AI 模型'),ready()?'new-script':'settings','lime full')}<div class="micro-note">${ready()?'模型已配置 · 定稿由你最终确认':'连接后即可与稿序 AI 对话'}</div></section>`}
function activity(){return `<section class="panel activity"><h2>最近动态</h2>${S.events.slice(0,4).map(e=>`<div class="activity-item"><span class="dot"></span><div><p>${esc(e.action)}</p><small>${esc(e.detail.slice(0,24))} · ${rel(e.created_at)}</small></div></div>`).join('')||'<p class="small muted">工作记录会出现在这里</p>'}</section>`}
function overview(){const scripts=S.scripts.filter(s=>ui.projectFilter==='all'||s.project_id===ui.projectFilter);return pageHeading('审核工作台','创作向前一步，记录留在这里。',button(icon('folder')+'项目空间','projects','secondary-action')+newScriptButton())+`<div class="hero"><div><div class="eyebrow">YOUR CONTENT, IN GOOD HANDS</div><h2>让好内容，有序发生。</h2><p>从达人原稿到最终定稿，一个工作空间，全程留存。</p></div><div class="hero-art" aria-hidden="true"><div class="sheet-art"><i></i><i></i><i></i></div><span>···</span><span class="star">✳</span><span>···</span><div class="sheet-art"><i></i><i></i><i></i></div></div></div>`+metrics(scripts)+`<div class="dashboard-grid">${taskPanel(scripts)}<div class="dashboard-aside">${workflow()}${activity()}</div></div>`}
function projects(){
 const create=button(icon('plus')+'新建项目','new-project','primary');
 const cards=S.projects.map(p=>{
  const creators=S.creators.filter(c=>c.project_id===p.id).length;
  const scripts=S.scripts.filter(s=>s.project_id===p.id).length;
  const brief=projectBriefSummary(p);
  return `<li><a class="desk-project-card" href="#project/${encodeURIComponent(p.id)}" aria-label="打开项目 ${esc(p.name)}">
   <div class="desk-project-card-heading"><span class="desk-folder-mark">${icon('folder')}</span><h2 title="${esc(p.name)}">${esc(p.name)}</h2>${p.sample?'<small>示例</small>':''}</div>
   ${brief?`<p class="desk-brief-excerpt">${esc(brief.slice(0,180))}</p>`:''}
   <div class="desk-project-card-footer"><span>${icon('file')}${scripts} 篇稿件</span><span>${icon('user')}${creators} 位达人</span>${icon('arrow')}</div>
  </a></li>`;
 }).join('');
 return `<div class="manuscript-desk desk-projects">${pageHeading('项目空间','',((S.inactive_projects||[]).length?button('归档与回收站','project-inactive','ghost'):'')+create)}${cards?`<ul class="desk-project-directory" aria-label="项目">${cards}</ul>`:empty('还没有项目','新建项目后，可以在这里查看稿件、达人和审稿经验。')}</div>`;
}
function projectCreatorList(creators){
 const add=button(icon('plus')+'添加达人','new-creator');
 const rows=creators.map(c=>`<article class="desk-creator-row"><span class="avatar">${esc(initials(c.name))}</span><div><h3>${esc(c.name)}</h3><small>${esc(c.platform)}</small>${c.notes?`<p>${esc(c.notes)}</p>`:''}${typeof styleReferenceEntry==='function'?styleReferenceEntry(c.project_id,{creatorId:c.id}):''}</div><button class="icon-button" data-action="edit-creator" data-id="${esc(c.id)}" aria-label="编辑 ${esc(c.name)}">${icon('edit')}</button></article>`).join('');
 return `<section class="desk-project-section"><div class="desk-section-head"><h2>达人档案</h2>${add}</div>${rows||empty('还没有达人档案','添加达人的平台、表达习惯和审稿注意事项。')}</section>`;
}
function projectBriefPanel(p){
 const pid=esc(p.id);
 return `<section class="desk-project-section"><div class="desk-section-head"><h2>项目 Brief</h2>${button(icon('edit')+'编辑要求','edit-project','ghost',`data-id="${pid}"`)}</div>
  ${p.brief||!p.brief_file_id?`<div class="desk-brief-body">${esc(p.brief||'尚未填写项目要求。')}</div>`:''}
  ${p.brief_file_id?`<div class="desk-resource-row"><span>Brief 附件</span>${briefDownloadLink(p)}</div>`:''}
  ${typeof styleReferenceEntry==='function'?`<div class="desk-resource-row"><span>项目样稿</span>${styleReferenceEntry(p.id)}</div>`:''}
  ${typeof projectSkillActions==='function'?`<div class="desk-resource-row"><span>审稿 Skill</span><div>${projectSkillActions(p.id)}</div></div>`:''}</section>`;
}
function projectView(id){
 const p=S.projects.find(p=>p.id===id);
 if(!p)return empty('项目不存在','请从项目空间重新选择项目。');
 const scripts=S.scripts.filter(s=>s.project_id===id),creators=S.creators.filter(c=>c.project_id===id);
 const options=`<details class="desk-project-options"><summary>${icon('settings')} 项目设置</summary><div>${button('编辑项目','edit-project','ghost',`data-id="${esc(id)}"`)}<a href="/api/export?project=${encodeURIComponent(id)}" download>${icon('download')}导出项目</a></div></details>`;
 const tabs=[['scripts','稿件'],['brief','项目资料'],['creators','达人档案'],['cases','审稿经验']];
 const nav=tabs.map(([value,label])=>`<button type="button" class="tab ${ui.projectTab===value?'active':''}" data-action="project-tab" data-value="${value}" aria-pressed="${ui.projectTab===value}">${label}</button>`).join('');
 let body;
 if(ui.projectTab==='brief')body=projectBriefPanel(p);
 else if(ui.projectTab==='creators')body=projectCreatorList(creators);
 else if(ui.projectTab==='cases')body=(typeof projectMemoryDisclosure==='function'?projectMemoryDisclosure(id,scripts):'')+projectCasesPanel(id);
 else body=(typeof reviewLinkEntry==='function'?`<div class="desk-project-intake">${reviewLinkEntry()}</div>`:'')+taskPanel(scripts,true);
 return `<div class="manuscript-desk desk-project"><header class="desk-project-head"><span class="desk-folder-mark">${icon('folder')}</span><div><h1>${esc(p.name)}</h1><p>${p.sample?'示例项目 · ':''}${scripts.length} 篇稿件 · ${creators.length} 位达人</p></div>${options}</header><nav class="desk-project-nav" aria-label="项目内容">${nav}</nav><div class="desk-project-body">${body}</div></div>`;
}
function skillsView(){return pageHeading('审稿 Skill','把你的审核经验写成规则，让每一次 AI 执行都有依据。',button(icon('plus')+'新建 Skill','new-skill','primary'))+`<div class="scope-banner">${icon('skill')}用 Markdown 编写审核规则。通用 Skill 可跨项目复用；项目专属 Skill 只在对应项目中加载。</div><div class="skill-grid">${S.skills.map(s=>`<section class="panel skill-card"><div class="card-top"><span class="card-symbol">${icon('skill')}</span><span class="version-badge">V${s.number}</span></div><h2>${esc(s.name)}</h2><div class="skill-detail-meta"><span class="scope-tag">${s.project_id?esc(S.projects.find(p=>p.id===s.project_id)?.name||'项目专属'):'通用 Skill'}</span><span class="scope-tag">${s.enabled?'已启用':'已停用'}</span></div><p>${esc(s.content.replace(/^#+\s/gm,'').slice(0,160))}</p><div class="card-bottom"><span>运行时保留规则快照</span>${button(icon('edit')+'编辑 Skill','edit-skill','ghost',`data-id="${s.id}"`)}</div></section>`).join('')}<button class="new-card" data-action="new-skill">${icon('plus')}<span>把经验变成下一个 Skill</span><small>品牌要求、脚本结构、口吻检查…</small></button></div>`}
function runsView(){
 const days=new Map();
 for(const run of S.runs){
  const date=new Date(run.created_at).toLocaleDateString('zh-CN',{year:'numeric',month:'long',day:'numeric'});
  if(!days.has(date))days.set(date,[]);
  days.get(date).push(run);
 }
 const list=Array.from(days,([date,runs])=>`<section class="history-day"><h2>${esc(date)}</h2><ul>${runs.map(r=>`<li><button type="button" class="history-entry" data-action="run-detail" data-id="${esc(r.id)}"><span class="history-entry-copy"><strong>${esc(r.title)}</strong><small>${esc(r.project_name)} · ${esc(r.creator_name)}${r.stage?' · '+esc(r.stage):''}</small></span>${badge(r.status)}<time datetime="${esc(r.created_at)}">${new Date(r.created_at).toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit',hour12:false})}</time>${icon('chevron')}</button></li>`).join('')}</ul></section>`).join('');
 return `<div class="studio-tools-page studio-history">${pageHeading('运行记录','')}${list||empty('还没有运行记录','第一次审稿完成后，可以在这里查看使用的模型、规则和结果。','<a class="btn" href="#manuscripts">打开稿件列表</a>')}</div>`;
}
let modelReturnContext=null;
const modelReturnKey=()=>'workbench.model-return.'+S.data_path;
function openModelSetupForReview({roundId=null,action='chat'}={}){
 requireSaved();
 if(!detail)return;
 ui.modelReturn='#script/'+detail.id;
 modelReturnContext={target:ui.modelReturn,roundId:roundId||ui.feedbackRound||null,action,instruction:ui.instruction||'',version:detail.current_version_id};
 try{sessionStorage.setItem(modelReturnKey(),JSON.stringify(modelReturnContext))}catch{}
 navigate('#settings');
}
function readModelReturn(){
 if(!modelReturnContext){
  try{modelReturnContext=JSON.parse(sessionStorage.getItem(modelReturnKey())||'null')}catch{}
 }
 if(modelReturnContext&&!S.scripts.some(s=>'#script/'+s.id===modelReturnContext.target))clearModelReturn();
 return modelReturnContext;
}
function clearModelReturn(){
 modelReturnContext=null;ui.modelReturn=null;
 try{sessionStorage.removeItem(modelReturnKey())}catch{}
}
function providerSettingsForm(provider,mode,canCancel){
 const cfg=provider||{},addModel=mode==='add-model',fresh=mode==='new',model=addModel?'':cfg.model||'';
 const title=addModel?'为 '+cfg.name+' 添加模型':fresh?'添加供应商':'编辑供应商';
 const knownModels=(cfg.model_options||[]).map(option=>option.model);
 return `<form id="settings-form" class="settings-form" data-provider="${esc(cfg.id||'')}" data-mode="${mode}" data-model-revision="${esc(S.settings.model_revision||'')}">
 <header class="provider-form-head"><strong>${esc(title)}</strong>${canCancel?button('取消','provider-cancel','ghost'):''}</header>
 <div id="settings-error"></div>
 ${addModel?'':`<div class="form-row"><label for="provider-name">供应商名称 <small>选填</small></label><input id="provider-name" name="provider_name" autocomplete="off" maxlength="100" placeholder="例如：我的中转站" value="${esc(cfg.name||'')}"></div>
 <div class="form-row"><label for="model-base">接口地址</label><input id="model-base" name="base_url" value="${esc(cfg.base_url||'')}" placeholder="https://…/v1" required></div>
 <div class="form-row"><label for="model-key">API Key</label><input id="model-key" type="password" name="api_key" autocomplete="new-password" placeholder="${cfg.api_key_set?'留空沿用这个供应商的密钥':'粘贴供应商提供的密钥'}"></div>
 ${cfg.api_key_set?'<label class="check-line"><input type="checkbox" name="clear_key">清除这个供应商的密钥</label>':''}` }
 <div class="form-row"><label for="model-name">模型 ID</label><div class="model-id-entry"><input id="model-name" name="model" value="${esc(model)}" list="saved-model-ids" placeholder="直接填写，或从列表选择" required maxlength="200">${button('获取模型列表','provider-list','')}</div>
 <datalist id="saved-model-ids">${knownModels.map(id=>`<option value="${esc(id)}">`).join('')}</datalist><div id="provider-choices"></div></div>
 ${typeof modelMediaOptions==='function'?modelMediaOptions(addModel?{}:cfg,addModel):''}
 ${cfg.key_storage==='session'?'<div class="notice error">此接口密钥仅在本次运行有效。</div>':''}
 <div id="connection-result" role="status" class="field-help"></div>
 <div class="actions"><button class="btn primary" type="submit">${ui.modelReturn?'保存并返回对话':addModel?'保存模型':'保存连接'}</button>${!addModel&&cfg.api_key_set?button('测试已保存的连接','test-model'):''}${ui.modelReturn?`<a class="btn ghost" href="${esc(ui.modelReturn)}">返回此稿</a>`:''}</div></form>`;
}
function providerSettingsContent(cfg){
 const providers=cfg.providers||[],target=providers.find(p=>p.id===ui.modelEditor?.id);
 if(ui.modelEditor&&(target||ui.modelEditor.mode==='new'))return providerSettingsForm(target,ui.modelEditor.mode,providers.length>0);
 if(!providers.length)return providerSettingsForm(null,'new',false);
 const rows=providers.map(p=>{
  const models=p.model_options?.length?p.model_options:[{model:p.model}];
  const keyNote=p.key_storage==='session'?'密钥在本次运行有效，重启后需重新填写。':!p.api_key_set?'需要 API Key':'';
  return `<article class="provider-card"><div class="provider-card-head"><div><strong>${esc(p.name)}</strong><small>${esc(p.base_url)}</small>${keyNote?`<small>${esc(keyNote)}</small>`:''}</div>${button('编辑','provider-edit','ghost',`data-id="${esc(p.id)}"`)}</div>
  <div class="provider-models">${models.filter(m=>m.model).map(m=>{
   const attrs=`data-id="${esc(p.id)}" data-value="${esc(m.model)}"`;
   const primary=p.id===cfg.provider_id&&m.model===cfg.model;
   return `<div><span>${esc(m.model)}</span><div class="provider-model-actions">${primary?'<small>默认模型</small>':button('设为默认','provider-default','ghost',attrs)}${m.model!==p.model?button('移除','provider-remove-option','ghost',attrs+` aria-label="移除已保存的 ${esc(m.model)}"`):''}</div></div>`;
  }).join('')}</div>
  <div class="provider-card-actions">${button('＋ 添加模型','provider-add-model','ghost',`data-id="${esc(p.id)}"`)}${button('移除供应商','provider-remove','ghost',`data-id="${esc(p.id)}"`)}</div></article>`;
 }).join('');
 return `<div class="provider-settings">${rows}<div class="actions">${button('＋ 添加供应商','provider-new')}${ui.modelReturn?`<a class="btn ghost" href="${esc(ui.modelReturn)}">返回此稿</a>`:''}</div></div>`;
}
async function listProviderModels(form,trigger){
 const provider=S.settings.providers?.find(p=>p.id===form.dataset.provider);
 const {base_url,api_key,model}=form.elements;
 const address=base_url?.value.trim()||provider?.base_url||'',key=api_key?.value.trim()||'';
 const saved=provider?.api_key_set&&address===provider.base_url&&!key&&!form.elements.clear_key?.checked;
 const status=form.querySelector('#connection-result'),choices=form.querySelector('#provider-choices');
 choices.replaceChildren();
 if(!saved&&(!address||!key)){status.textContent='先填写接口地址和 API Key，或直接填写模型 ID。';return}
 trigger.disabled=true;status.textContent='正在获取可用模型…';
 const stamp=++modelTestRequest;
 try{
  const data=await api('/api/models/list',saved?{provider_id:provider.id}:{create_provider:true,base_url:address,api_key:key});
  if(!form.isConnected||stamp!==modelTestRequest)return;
  if(!data.models?.length){status.textContent=data.warning||'没有取得模型列表，可以直接填写模型 ID。';return}
  const select=document.createElement('select');select.className='field';select.setAttribute('aria-label','可用模型');
  select.add(new Option('选择一个模型…',''));
  for(const id of data.models)select.add(new Option(id,id));
  select.addEventListener('change',()=>{if(select.value){model.value=select.value;model.dispatchEvent(new Event('input',{bubbles:true}));model.focus()}});
  choices.replaceChildren(select);select.focus();
  status.textContent=`读到 ${data.models.length} 个模型。`;
 }catch(error){if(form.isConnected&&stamp===modelTestRequest)status.textContent=error.message}
 finally{if(trigger.isConnected)trigger.disabled=false}
}
async function saveProviderForm(form,data){
 modelTestRequest++;
 const {mode,provider}=form.dataset;
 const vision=!!form.elements.vision_enabled?.checked;
 const windowSize=data.context_window?Number(data.context_window):null;
 const model=data.model.trim();
 const payload=mode==='add-model'
  ?{save_only:true,provider_id:provider,model,vision_enabled:vision,context_window:windowSize}
  :{...data,...(provider?{provider_id:provider}:{create_provider:true}),model,clear_key:!!form.elements.clear_key?.checked,
    vision_enabled:vision,context_window:windowSize};
 const controls=Array.from(form.elements).filter(el=>!el.disabled);controls.forEach(el=>el.disabled=true);
 try{
  await api(mode==='add-model'?'/api/models/select':'/api/settings',payload);
  settingsDirty=false;ui.modelEditor=null;ui.modelPanelOpen=true;await refresh();
  if(ui.modelReturn&&ready())navigate(ui.modelReturn);else await render();
  const result=S.settings.providers?.find(p=>p.id===provider||(!provider&&p.base_url===data.base_url&&p.model===model));
  toast(result?.key_storage==='session'?'已保存连接，密钥仅在本次运行有效。':mode==='add-model'?'已添加模型，可以在对话中切换。':'模型连接已保存。',result?.key_storage==='session');
 }finally{controls.forEach(el=>el.disabled=false)}
}
async function providerSettingsAction(action,id,value,el){
 ui.modelPanelOpen=true;
 if(action==='provider-list'){await listProviderModels(el.closest('form'),el);return}
 if(action==='provider-cancel'&&settingsDirty&&!confirm('放弃本次尚未保存的修改？'))return;
 if(['provider-default','provider-remove','provider-remove-option'].includes(action)){
  const provider=S.settings.providers.find(p=>p.id===id);if(!provider)return;
  if(action==='provider-remove'&&!confirm(`移除“${provider.name}”的连接和已保存模型？`))return;
  el.disabled=true;
  try{
   if(action==='provider-default')await api('/api/models/select',{provider_id:id,model:value,base_url:provider.base_url});
   else if(action==='provider-remove-option')await api('/api/models/remove-option',{provider_id:id,model:value});
   else await api('/api/models/remove-provider',{provider_id:id});
   await refresh();
   if(action==='provider-remove-option')toast('已从这个供应商的保存列表移除。');
  }finally{if(el.isConnected)el.disabled=false}
 }
 const mode={'provider-new':'new','provider-edit':'edit','provider-add-model':'add-model'}[action];
 ui.modelEditor=mode?{mode,id}:null;settingsDirty=false;await render();
 if(mode)$('#settings-form input:not([type=hidden])')?.focus();
}
function settingsView(){
 ui.modelReturn=readModelReturn()?.target||null;
 const cfg=S.settings,configured=ready(),needsAttention=!!cfg.configuration_warning;
 const form=(cfg.configuration_warning?`<p class="notice error" role="status">${esc(cfg.configuration_warning)}</p>`:'')+providerSettingsContent(cfg);
 return `<div class="studio-tools-page studio-settings">${pageHeading('工作台设置','')}
 <nav class="studio-settings-sections" aria-label="设置分区">${[['studio-model-settings','AI 模型连接'],['studio-feishu-settings','飞书连接'],['studio-backup-settings','本地数据与备份']].map(([id,label])=>button(label,'settings-section','ghost',`data-id="${id}" aria-controls="${id}"`)).join('')}</nav>
 <div class="settings-layout">
 <details class="panel studio-setting-group" id="studio-model-settings" ${!configured||ui.modelReturn||ui.modelPanelOpen||needsAttention?'open':''}><summary><span class="setting-glyph">${icon('bot')}</span><span class="setting-caption"><strong id="model-panel-title" tabindex="-1">AI 模型连接</strong><small>${needsAttention?'连接设置需要核对':configured?esc(cfg.model)+' · 默认模型':'添加供应商和模型'}</small></span>${icon('down')}</summary>${form}</details><!-- model-connections-end -->
 <details class="panel studio-setting-group" id="studio-backup-settings"><summary><span class="setting-glyph">${icon('download')}</span><span class="setting-caption"><strong>本地数据与备份</strong><small>备份、恢复工作区和管理本机服务</small></span>${icon('down')}</summary>
 <section class="studio-backup"><a class="btn" href="/api/export" download>${icon('download')}备份全部工作数据</a><p class="field-help">包含稿件、版本、规则和运行记录。API Key 单独保存在本机。</p><details class="storage-location"><summary>查看存储位置</summary><code>${esc(S.data_path)}</code></details></section></details>
 </div></div>`;
}
function selectedRun(){return detail.runs.find(r=>r.id===ui.runId)||detail.runs[0]}
function agentPanel(){const skills=S.skills.filter(s=>s.enabled&&(!s.project_id||s.project_id===detail.project_id));const active=detail.runs.find(r=>['queued','running'].includes(r.status));return `<section class="panel agent-panel"><h2><span class="agent-symbol">${icon('sparkle')}</span>内容 Agent</h2><p class="muted">只读取当前项目与达人的资料</p><div class="agent-section"><div class="agent-section-title">执行方式</div><select id="agent-mode" class="field"><option value="pipeline" ${ui.mode==='pipeline'?'selected':''}>审核 → 改稿 → 复核</option><option value="review" ${ui.mode==='review'?'selected':''}>仅审核，保留原稿</option></select></div><div class="agent-section"><div class="agent-section-title">本次使用的 Skill <a href="#skills">管理 ↗</a></div>${typeof reviewSkillsSummary==='function'?reviewSkillsSummary()+button('选择 Skill','review-skills','ghost'):''}</div><div class="agent-section"><label for="agent-instruction" class="agent-section-title">补充要求 <span>选填</span></label><textarea id="agent-instruction" class="field" placeholder="例如：保留原开场，让产品植入更自然。">${esc(ui.instruction)}</textarea></div>${button(icon('play')+(active?'Agent 正在执行':'开始执行'),'run-agent','primary full',active?'disabled':'')}<div class="micro-note">基于当前已保存版本运行 · 定稿由你确认</div>${!ready()?'<div class="notice">尚未连接 AI 模型。<a href="#settings">前往配置 ↗</a></div>':''}<div id="agent-progress">${active?`<div class="run-progress"><span class="status running pulse">${esc(active.stage)}</span><p>可以离开本页，保持本地服务运行即可。</p>${button('查看执行记录','run-detail','ghost',`data-id="${active.id}"`)}</div>`:''}</div></section><section class="panel activity"><h2>版本轨迹 <span class="muted small">${detail.versions.length} 次留存</span></h2>${detail.versions.slice().reverse().slice(0,5).map(v=>`<div class="mini-version"><span class="version-badge">V${v.number}</span><div><div>${{original:'达人原稿',manual:'人工修改',ai:'Agent 改稿',restore:'恢复历史'}[v.source]||esc(v.source)}</div><p>${fmt(v.created_at)}</p></div>${button('查看','view-version','ghost',`data-id="${v.id}"`)}</div>`).join('')}</section>`}
function editorBody(){const latest=detail.versions.at(-1),run=selectedRun();
 if(ui.editorTab==='edit')return `<div class="editor-content"><div class="document-top"><span><b>V${latest.number} · 当前版本</b> &nbsp; ${esc(detail.creator.name)} / ${esc(detail.creator.platform)}</span><span id="save-state" class="save-state">已保存到本地</span></div><textarea class="editor-textarea" id="script-editor" aria-label="脚本正文" spellcheck="false">${esc(latest.content)}</textarea><div class="document-top"><span id="word-count">${latest.content.length} 字符</span><span>编辑后点击保存新版本</span></div></div><div class="editor-note"><input type="text" id="edit-note" placeholder="记录本次修改原因，例如：调整开场，补充产品卖点" aria-label="修改原因" maxlength="2000">${button(icon('check')+'保存新版本','save-version','primary')}</div>`;
 if(ui.editorTab==='report')return `<div class="editor-content">${run?`<div class="report-meta">${badge(run.status)}<span>${fmt(run.created_at)}</span><span>${esc(run.model)}</span><select id="report-run" class="filter-select" aria-label="查看哪次审核">${detail.runs.map(r=>`<option value="${r.id}" ${r.id===run.id?'selected':''}>V${r.snapshot.version.number} · ${fmt(r.created_at)}</option>`).join('')}</select></div>${run.error?`<div class="notice error">${esc(run.error)}</div>`:''}${run.steps.length?run.steps.map(s=>`<section class="report-block"><h3>${esc(s.stage)}</h3><pre class="pre-wrap">${esc(s.content)}</pre></section>`).join(''):empty('Agent 正在准备','执行过程会保存在运行记录中。')}`:empty('审核结果将在这里汇总','在右侧选择 Skill，开始第一次审核。')}</div>`;
 if(ui.editorTab==='diff'){ui.left=detail.versions.some(v=>v.id===ui.left)?ui.left:detail.versions[0].id;ui.right=detail.versions.some(v=>v.id===ui.right)?ui.right:latest.id;return `<div class="editor-content"><div class="diff-controls"><select id="diff-left" class="field" aria-label="对比旧版本">${detail.versions.map(v=>`<option value="${v.id}" ${v.id===ui.left?'selected':''}>V${v.number} · ${esc(v.note.slice(0,25))}</option>`).join('')}</select>${icon('arrow')}<select id="diff-right" class="field" aria-label="对比新版本">${detail.versions.map(v=>`<option value="${v.id}" ${v.id===ui.right?'selected':''}>V${v.number} · ${esc(v.note.slice(0,25))}</option>`).join('')}</select></div><p class="field-help section-space">绿色表示新增，红色表示删除。历史版本只读，恢复时会生成新版本。</p><div id="diff-version-actions" class="actions"></div><div id="diff-output" aria-live="polite"></div></div>`}
 return `<div class="editor-content">${detail.events.map(e=>`<div class="log-item"><span class="log-time">${fmt(e.created_at)}</span><div><strong>${esc(e.action)}</strong><p>${esc(e.actor)} · ${esc(e.detail)}</p></div></div>`).join('')}</div>`;
}
function editorView(){return `<div class="page-heading editor-heading"><div><div class="eyebrow">CONTENT REVIEW</div><h1>${esc(detail.title)}</h1><div class="editor-sub"><a href="#project/${detail.project_id}">${esc(detail.project.name)}</a><span>/</span><span>${esc(detail.creator.name)}</span>${badge(detail.status)}</div></div><div class="actions"><a class="btn secondary-action" href="/api/export?script=${detail.id}" download>${icon('download')}导出记录</a>${button(icon('check')+'记录客户确认','confirm-stage','primary')}</div></div><div class="editor-layout"><section class="panel"><div class="tabs">${[['edit','整篇笔记'],['media','图片 / 视频'],['feedback','反馈与轮次'],['memory','历史命中'],['report','审核结果'],['diff','版本对比'],['log','操作记录']].map(([v,n])=>`<button class="tab ${ui.editorTab===v?'active':''}" data-action="editor-tab" data-value="${v}">${n}${v==='diff'?`<span>${detail.versions.length}</span>`:''}</button>`).join('')}</div><div id="editor-body">${editorBody()}</div></section><aside class="editor-side">${agentPanel()}</aside></div>`}
async function render(){
 if(!S)return;const r=route(),renderEpoch=editorEpoch;
 if(r.page==='project'&&typeof rememberSkillProject==='function')rememberSkillProject(r.id);
 if(r.page==='script'){
   const changed=detail?.id!==r.id;
   const fresh=await api('/api/scripts/'+r.id+(ui.historyScript===r.id?'?history=all':''));
   if(typeof reviewDraftStorage!=='undefined')await reviewDraftStorage.load(fresh.id);
   if(route().page!==r.page||route().id!==r.id||renderEpoch!==editorEpoch||(dirty&&detail?.id===r.id))return;
   detail=fresh;
   if(typeof rememberSkillProject==='function')rememberSkillProject(fresh.project_id);
   if(changed){
     ui.historyScript=null;ui.editorTab='edit';ui.selectedSkills=[];ui.instruction='';ui.runId=null;ui.left=null;ui.right=null;
     if(typeof restoreReviewChoices==='function')restoreReviewChoices(fresh);
   }
   const [, ,destination,recordId]=location.hash.split('/');
   const openingRecord=activeHash!==location.hash&&!fresh.archived_at&&fresh.status!=='approved';
   if(openingRecord&&destination==='feedback'&&fresh.delivery?.rounds.some(round=>round.id===recordId)){
     ui.editorTab='feedback';ui.feedbackRound=recordId;
     if(typeof chatWide!=='undefined')chatWide=false;
   }
   if(ui.editorTab==='report'&&selectedRun()?.summary_only){
     if(!await loadReviewRun(selectedRun().id)||renderEpoch!==editorEpoch||dirty)return;
   }
   const chatPosition=typeof captureStudioChatPosition==='function'?captureStudioChatPosition(r.id):null;
   const returning=readModelReturn();
   const returnToRound=returning?.target===location.hash&&['feedback-review','feedback-rewrite'].includes(returning.action);
   if(returning?.target===location.hash){
    ui.instruction=returning.instruction;
    if(returning.roundId&&fresh.delivery?.rounds.some(round=>round.id===returning.roundId))ui.feedbackRound=returning.roundId;
    if(returnToRound)ui.editorTab='feedback';
   }
   shell(editorView());
   if(openingRecord&&destination==='opinion'&&fresh.review_workflow?.opinions.some(opinion=>opinion.id===recordId)){
     workflowOpinion(recordId);
   }
   if(typeof restoreStudioChatPosition==='function')restoreStudioChatPosition(chatPosition);
   if(returning?.target===location.hash){
    clearModelReturn();
    if(returnToRound&&typeof setReviewLayout==='function'&&document.querySelector('[data-studio-script]')){
     setReviewLayout('split');
     document.querySelector('[data-action="'+returning.action+'"]')?.focus();
    }else document.getElementById('review-message')?.focus({preventScroll:true});
    if(returning.version!==fresh.current_version_id)toast('稿件已有新版，请核对原要求后再继续。');
   }
   if(ui.editorTab==='diff')await drawDiff();
   if(ui.editorTab==='revision'&&typeof drawStudioRevision==='function')await drawStudioRevision();
   if(pendingDetailRefresh===r.id)pendingDetailRefresh=null;
 }else{
  detail=null;
  const entering=activeHash!==location.hash;
  if(entering&&r.page==='manuscripts')ui.filter=listViews.get(location.hash)?.filter||manuscriptRouteFilter(r.id);
  shell(({overview:workbenchDashboard,manuscripts:overview,projects,skills:skillsView,runs:runsView,settings:settingsView,project:()=>projectView(r.id)})[r.page]?.()||workbenchDashboard());
  if(entering&&r.page==='manuscripts'&&r.id==='search')focusManuscriptSearch();
 }
 activeHash=location.hash;
}
async function loadReviewRun(id){
 const scriptId=detail?.id,run=detail?.runs.find(r=>r.id===id);
 if(!run?.summary_only)return !!run;
 const full=await api('/api/runs/'+id);
 if(detail?.id!==scriptId||route().id!==scriptId)return false;
 const index=detail.runs.findIndex(r=>r.id===id);
 if(index<0)return false;
 detail.runs[index]=full;
 return true;
}
let comparisonRequest=0;
async function drawDiff(){
 const output=$('#diff-output');
 if(!output||!detail)return;
 const request=++comparisonRequest,scriptId=detail.id,left=ui.left,right=ui.right;
 const current=()=>request===comparisonRequest&&output===$('#diff-output')&&detail?.id===scriptId&&ui.left===left&&ui.right===right;
 const actions=$('#diff-version-actions');
 if(actions){
   actions.innerHTML=detail.versions.filter(v=>(v.id===left||v.id===right)&&v.id!==detail.current_version_id)
     .map(v=>button('查看 / 恢复 V'+v.number,'view-version','ghost',`data-id="${esc(v.id)}"`)).join('');
 }
 output.textContent='正在读取这两个版本…';
 try{
   const data=await api(`/api/diff?script=${scriptId}&left=${left}&right=${right}`);
   if(current())output.innerHTML=data.lines.map(l=>`<div class="diff-line ${l.type==='+'?'add':l.type==='-'?'remove':'equal'}">${l.type==='+'?'+ ':l.type==='-'?'− ':'  '}${esc(l.text)||'&nbsp;'}</div>`).join('');
 }catch(e){if(current())output.textContent=e.message}
}
let modalOpener=null,modalOpenerHash='';
function showModal(title,body,submit='保存',wide=false,kind='',id=''){
 if(!modalRoot.children.length){
   modalOpener=document.activeElement;
   modalOpenerHash=location.hash;
 }
 if(kind.startsWith('delivery-')&&kind!=='delivery-feishu'&&detail?.id&&route().id===detail.id){
   body='<p class="field-help">稿件归属：'+esc(detail.project?.name||'')+' / '+esc(detail.title)+'</p>'+body;
 }
 modalDirty=false;modalRoot.innerHTML=`<div class="modal-overlay"><section class="modal ${wide?'wide':''}" role="dialog" aria-modal="true" aria-labelledby="modal-title"><header class="modal-head"><h2 id="modal-title">${esc(title)}</h2><button class="icon-button" data-action="close-modal" aria-label="关闭">${icon('close')}</button></header><form id="modal-form" data-kind="${kind}" data-id="${id}"><div class="modal-body"><div id="modal-error"></div>${body}</div><footer class="modal-foot">${kind==='skill'?'<p>保存后会生成新版本</p>':''}<div class="actions">${button(submit?'取消':'关闭','close-modal')}${submit?`<button type="submit" class="btn primary">${esc(submit)}</button>`:''}</div></footer></form></section></div>`;
 if(presentedModelRevision)modalRoot.firstElementChild.dataset.modelRevision=presentedModelRevision;
 const form=$('#modal-form');form.style.display='contents';setTimeout(()=>{
   if(form.isConnected)$('.modal input,.modal textarea,.modal select,.modal button')?.focus();
 },30);
}
function closeModal(force=false){
 if(!force&&modalRoot.querySelector('form[aria-busy="true"]')){toast('正在保存或更新，请稍候。');return}
 if(!force&&modalDirty&&!confirm('关闭将放弃本次未保存的输入，是否继续？'))return;
 modalRoot.innerHTML='';modalDirty=false;
 if(modalOpener?.isConnected&&location.hash===modalOpenerHash)modalOpener.focus({preventScroll:true});
 modalOpener=null;
}
function field(label,name,value='',placeholder='',type='text'){return `<div class="form-row"><label for="field-${name}">${label}</label><input id="field-${name}" type="${type}" name="${name}" value="${esc(value)}" placeholder="${esc(placeholder)}" required></div>`}
function projectBriefSummary(project){
 if(!project?.brief_file_id)return project?.brief||'';
 const saved=S?.projects?.find(p=>p.id===project.id&&p.brief_file_id===project.brief_file_id);
 return [project.brief,project.brief_file_name||saved?.brief_file_name||'项目 Brief 附件'].filter(Boolean).join('\n');
}
function briefDownloadLink(p){
 return `<a href="/api/project/brief-file?project=${encodeURIComponent(p.id)}&amp;id=${encodeURIComponent(p.brief_file_id)}" download>${esc(p.brief_file_name||'下载 Brief 附件')}</a>`;
}
function projectModal(id){
 const p=S.projects.find(project=>project.id===id);
 const body=field('项目名称','name',p?.name||'','例如：品牌秋季上新计划')+`
   <div class="form-row"><label for="field-brief">项目 Brief（选填）</label>
     <textarea id="field-brief" class="field" name="brief" rows="4" placeholder="写下或粘贴项目背景、要传达的卖点和审稿要求…">${esc(p?.brief||'')}</textarea>
     <div class="brief-attachment">
       <button type="button" class="btn" id="choose-brief-file">${p?.brief_file_id?'更换附件':'添加附件'}</button>
       <small>Word（.doc、.docx）或 PDF</small>
       <input type="file" id="brief-file" accept=".pdf,.doc,.docx" hidden>
     </div>
     <div class="brief-file-line" id="brief-file-status" aria-live="polite"></div>
   </div>`;
 showModal(p?'项目设置':'新建项目',body,'保存项目',false,'project',id||'');
 const form=$('#modal-form'),input=$('#brief-file',form),choose=$('#choose-brief-file',form),status=$('#brief-file-status',form);
 form.savedBrief=p;
 if(p)form.dataset.editBase=JSON.stringify({name:p.name,brief:p.brief,brief_file_id:p.brief_file_id||null});
 function showAttachment(){
   const selected=form.briefFile,removing=form.removeBriefFile;
   const saved=form.savedBrief?.brief_file_id&&!removing;
   choose.textContent=selected||saved?'更换附件':'添加附件';
   if(!selected&&!saved&&!removing){status.innerHTML='';return}
   const file=selected?esc(selected.name):removing?'保存后移除附件':briefDownloadLink(form.savedBrief);
   const action=selected?'取消选择':removing?'撤销':'移除';
   status.innerHTML=`<span>${file}</span><button type="button" class="btn ghost">${action}</button>`;
   $('button',status).onclick=()=>{
     if(input.disabled)return;
     if(selected)form.briefFile=null;else form.removeBriefFile=!removing;
     modalDirty=true;showAttachment();choose.focus();
   };
 }
 form.showAttachment=showAttachment;
 showAttachment();
 choose.onclick=()=>{if(!input.disabled)input.click()};
 input.onchange=()=>{
   const file=input.files[0];
   if(!file)return;
   if(!/\.(pdf|docx?)$/i.test(file.name)||!file.size){
     toast('请选择有内容的 Word（.doc、.docx）或 PDF 文件。',true);
   }else{
     form.briefFile=file;
     modalDirty=true;showAttachment();
   }
   input.value='';
 };
}
function projectOptions(selected){return S.projects.map(p=>`<option value="${p.id}" ${selected===p.id?'selected':''}>${esc(p.name)}</option>`).join('')}
function creatorModal(id){const c=S.creators.find(c=>c.id===id);const platforms=['小红书','抖音','视频号','哔哩哔哩','其他'];if(c&&!platforms.includes(c.platform))platforms.unshift(c.platform);showModal(c?'编辑达人':'添加达人',`<div class="form-row"><label for="creator-project">所属项目</label><select id="creator-project" class="field" name="project_id" ${c?'disabled':''}>${projectOptions(c?.project_id||activeProject())}</select></div>`+field('达人名称','name',c?.name||'','例如：林间日记')+`<div class="form-row"><label for="creator-platform">内容平台</label><select id="creator-platform" class="field" name="platform">${platforms.map(p=>`<option value="${esc(p)}" ${p===c?.platform?'selected':''}>${esc(p||'未设置平台')}</option>`).join('')}</select></div><div class="form-row"><label for="creator-notes">达人风格与注意事项</label><textarea id="creator-notes" class="field" name="notes" placeholder="口吻、常用表达、受众、内容偏好…">${esc(c?.notes||'')}</textarea></div>`,'保存达人',false,'creator',id||'');if(c)$('#modal-form').dataset.editBase=JSON.stringify({name:c.name,platform:c.platform,notes:c.notes})}
function creatorOptions(projectId){return S.creators.filter(c=>c.project_id===projectId).map(c=>`<option value="${c.id}">${esc(c.name)} · ${esc(c.platform)}</option>`).join('')}
function scriptModal(){
 if(!S.projects.length){projectModal();toast('先创建一个项目，再添加达人和脚本。');return}
 const pid=activeProject()||S.projects[0].id;
 showModal('提交一份新脚本',`<div class="form-grid"><div class="form-row"><label for="script-project">所属项目</label><select id="script-project" class="field" name="project_id">${projectOptions(pid)}</select></div><div class="form-row"><label for="script-creator">归属达人</label><select id="script-creator" class="field" name="creator_id" required>${creatorOptions(pid)||'<option value="">请先添加达人</option>'}</select></div></div><div class="form-row"><label for="new-creator-name">快速添加达人 <small>已有达人时留空；填写后会新建档案并关联这份脚本。</small></label><input type="text" id="new-creator-name" name="new_creator_name" placeholder="也可以在这里输入新达人的名称"></div>`+field('脚本标题','title','','给这份内容起一个名字')+`<div class="form-row"><div class="section-heading"><label for="script-content">达人原稿</label><label class="btn file-label">${icon('upload')}导入文档<input type="file" id="script-upload" accept=".txt,.md,.docx,.xlsx"></label></div><textarea id="script-content" name="content" class="field large-text" required placeholder="粘贴达人提交的脚本，或导入 TXT / Markdown / Word / Excel 文档…"></textarea><small>首次保存作为 V1 原稿永久留存，后续修改生成新的版本。</small></div>`,'保存脚本',true,'script')
}
function skillModal(id){const s=S.skills.find(s=>s.id===id);showModal(s?'编辑 Skill':'新建审稿 Skill',field('Skill 名称','name',s?.name||'','例如：开头吸引力检查')+`<div class="form-row"><label for="skill-project">适用范围</label><select id="skill-project" class="field" name="project_id" ${s?'disabled':''}><option value="">通用 · 所有项目</option>${projectOptions(s?.project_id||'')}</select></div><div class="form-row"><div class="section-heading"><label for="skill-content">审核规则 · Markdown</label><label class="btn file-label">${icon('upload')}导入 .md<input type="file" id="skill-upload" accept=".md,.txt"></label></div><textarea id="skill-content" name="content" class="field code-text" required>${esc(s?.content||'# 目标\n说明这个 Skill 要解决什么问题。\n\n# 检查规则\n- 第一条规则\n- 第二条规则\n\n# 输出要求\n引用原句，解释原因，给出可直接使用的修改建议。')}</textarea><small>Agent 会同时获得项目 Brief、达人档案和当前脚本，无需在这里重复粘贴。</small></div><label class="check-line"><input type="checkbox" name="enabled" ${s?.enabled!==0?'checked':''}>启用这个 Skill</label>`,'保存 Skill',true,'skill',id||'');if(s&&!s.project_id)$('#skill-project').value=''}
function versionModal(id){const v=detail.versions.find(x=>x.id===id);showModal(`V${v.number} · ${v.note}`,`<div class="report-meta"><span>${fmt(v.created_at,true)}</span><span>${esc(v.source)}</span></div><pre class="pre-wrap">${esc(v.content)}</pre>${v.id!==detail.current_version_id&&!detail.archived_at&&detail.status!=='approved'?button(icon('history')+'将这一版恢复为新版本','restore-version','',`data-id="${v.id}" data-script="${detail.id}" data-base="${detail.current_version_id}"`):(v.id===detail.current_version_id?'<div class="notice">这是当前最新版本</div>':'')}`,'',true)}
async function runModal(id){const r=await api('/api/runs/'+id);showModal('Agent 执行记录',`<div class="report-meta">${badge(r.status)}<span>${esc(r.model)}</span><span>${fmt(r.created_at,true)}</span></div><p class="field-help">输入：${esc(r.snapshot.project.name)} / ${esc(r.snapshot.creator.name)} / V${r.snapshot.version.number}</p><p class="field-help">Skill：${r.snapshot.skills.map(s=>esc(s.name)+' V'+s.number).join('、')||'未选择 Skill'}</p>${r.error?`<div class="notice error">${esc(r.error)}</div>`:''}<details class="report-block"><summary>查看运行时的输入与规则快照</summary><pre class="pre-wrap">${esc(JSON.stringify(r.snapshot,null,2))}</pre></details>${r.steps.map(s=>`<section class="report-block"><h3>${esc(s.stage)}</h3><pre class="pre-wrap">${esc(s.content)}</pre></section>`).join('')||'<div class="notice">尚无已完成的执行步骤。运行中可稍后重新查看。</div>'}`,'',true)}
function help(){showModal('你的本地创作工作空间',`<div class="pre-wrap">1. 创建项目，填写产品 Brief 与审核要求。\n2. 添加达人档案，记录平台、口吻和偏好。\n3. 在「审稿 Skill」里写下审核规则。\n4. 在模型与连接中连接自己的 AI 服务。\n5. 提交脚本，执行审核、改稿与复核。\n6. 查看版本差异，人工确认后定稿。\n\n所有脚本、修改和执行记录均保存在本机。首次打开包含明确标记的示例项目。\n\n稿件支持 TXT、Markdown、Word（.docx）和 Excel（.xlsx）。项目 Brief 可以直接写文字，也可以添加附件。\n\n关闭页面不影响正在运行的任务；关闭本地服务会中断执行，下次打开会将中断任务标记为失败，可手动重试。</div>`,'',false)}

async function lockEditor(operation){
 if(editorBusy)throw new Error('正在保存或更新，请稍候。');
 editorBusy=true;editorEpoch++;const fields=[$('#script-editor'),$('#edit-note'),...$$('.note-field')].filter(Boolean);fields.forEach(e=>e.disabled=true);
 try{return await operation()}finally{fields.forEach(e=>e.disabled=false);editorBusy=false;editorEpoch++}
}
async function saveVersion(){const content=$('#script-editor')?.value;if(content===undefined)return;const note=$('#edit-note').value.trim();if(!note){$('#edit-note').focus();throw new Error('请记录本次修改原因，方便以后回溯。')}return lockEditor(async()=>{const saved=await api('/api/versions',{script_id:detail.id,content,note,base_version_id:detail.current_version_id});dirty=false;await refresh();await render();toast(saved.learning_warning||'新版本已保存，原稿与历史修改完整保留。',!!saved.learning_warning)})}
function requireSaved(){if(dirty)throw new Error('请先保存当前修改，再执行此操作。');if(editorBusy)throw new Error('正在保存或更新，请稍候。')}
async function importFile(input,target){const file=input.files[0];if(!file)return;if(file.size>20000000)throw new Error('稿件文件最多支持 20 MB');const arr=new Uint8Array(await file.arrayBuffer());let binary='';for(let i=0;i<arr.length;i+=8192)binary+=String.fromCharCode(...arr.subarray(i,i+8192));const result=await api('/api/import',{name:file.name,data:btoa(binary),text_only:true});$(target).value=result.content;modalDirty=true;toast('文档正文已导入，请核对后保存。')}

document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-action]');if(!el||el.disabled)return;const {action,id,value}=el.dataset;
 try{
 if(action==='project-nav-open'){
  const r=route();
  if(!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&!e.altKey&&(!e.button||e.button===0)&&r.page==='project'&&r.id===id){e.preventDefault();toggleProjectNavigation(id,false,'project-nav-open')}
  return;
 }
 if(action==='project-nav-toggle'||action==='project-nav-more'){toggleProjectNavigation(id,action==='project-nav-more');return}
 if(action==='menu'){toggleSidebar();return}
 if(action==='close-menu'){syncSidebar(false,true);return}
 if(action==='close-modal'){closeModal();return}
 if(action==='new-project'){projectModal();return}
 if(action==='edit-project'){projectModal(id);return}
 if(action==='new-creator'){creatorModal();return}
 if(action==='edit-creator'){creatorModal(id);return}
 if(action==='new-script'){scriptModal();return}
 if(action==='new-skill'){skillModal();return}
 if(action==='edit-skill'){skillModal(id);return}
 if(action==='help'){help();return}
 if(action==='settings'||action==='projects'){navigate('#'+action);return}
 if(action==='global-manuscript-search'){
   if(location.hash===el.hash&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&!e.altKey){e.preventDefault();focusManuscriptSearch()}
   return;
 }
 if(action==='dashboard-filter'){
   if(!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&!e.altKey)listViews.delete(el.hash);
   return;
 }
 if(action==='open-script'){if(el.tagName!=='A')navigate('#script/'+id);return}
 if(action==='open-project'){navigate('#project/'+id);return}
 if(action==='filter'){ui.filter=value;await render();($('.desk-mine-filter')||$('#manuscript-status-filter'))?.focus({preventScroll:true});return}
 if(action==='project-tab'){ui.projectTab=value;await render();return}
 if(action==='model-setup-from-script'){e.preventDefault();openModelSetupForReview();return}
 if(action==='settings-section'){
   const section=document.getElementById(id);
   if(section?.tagName==='DETAILS')section.open=true;
   (section?.querySelector('summary')||section?.querySelector('button'))?.focus({preventScroll:true});
   section?.scrollIntoView({block:'start'});
   return;
 }
 if(action==='editor-tab'){
   requireSaved();const manuscriptTab=el.closest('.review-primary-tabs');const changed=ui.editorTab!==value;
   const toConversation=el.hasAttribute('data-studio-conversation');
   const fromReviewMenu=el.closest('.workflow-page-menu');
   if(toConversation&&typeof setReviewLayout==='function')setReviewLayout($('.studio-chat')?.clientWidth<=760?'chat':'split');
   ui.editorTab=value;await render();
   const panel=$('#studio-manuscript');
   if(changed&&panel&&(manuscriptTab||value==='report'))panel.scrollTop=0;
   if(manuscriptTab&&ui.editorTab===value){
     $$('[data-action="editor-tab"]',panel||document).find(tab=>tab.dataset.value===value)?.focus({preventScroll:true});
   }
   if(toConversation)$('#review-message')?.focus({preventScroll:true});
   else if(fromReviewMenu)$('[data-studio-conversation]')?.focus({preventScroll:true});
   return;
 }
 if(action==='view-version'){versionModal(id);return}
 if(action==='run-detail'){await runModal(id);return}
 if(action==='save-version'){el.disabled=true;await saveVersion();return}
 if(action==='restore-version'){
  requireSaved();const targetScript=el.dataset.script,base=el.dataset.base;
  if(detail?.id!==targetScript||route().id!==targetScript||detail.current_version_id!==base)throw new Error('当前稿件已变化，请重新打开要恢复的历史版本。');
  await lockEditor(async()=>{await api('/api/restore',{script_id:targetScript,version_id:id,base_version_id:base});closeModal(true);ui.editorTab='edit';await refresh();await render()});
  toast('已恢复为新版本，原有历史全部保留。');return
 }
 if(action==='approve'){requireSaved();await lockEditor(async()=>{await api('/api/status',{script_id:detail.id,status:'approved',base_version_id:detail.current_version_id});await refresh();await render()});toast('已确认定稿。后续改稿仍会保留本次版本。');return}
 if(action==='run-agent'){requireSaved();el.disabled=true;await lockEditor(async()=>{const run=await startManuscriptRun(ui.mode,selectedFeedbackRoundId());ui.runId=run.id;ui.editorTab='report';closeModal(true);await refresh();await render()});toast('Agent 已启动，执行过程将自动保存。');return}
 if(action==='test-model'){await testSavedModel(el);return}
 if(action.startsWith('provider-')){await providerSettingsAction(action,id,value,el);return}
 }catch(err){toast(err.message,true)}
 finally{if(el.isConnected)el.disabled=false}
});

document.addEventListener('submit',async e=>{
 if(!['modal-form','settings-form'].includes(e.target.id))return;e.preventDefault();const form=e.target;
 const submit=$('[type=submit]',form),data=Object.fromEntries(new FormData(form));submit.disabled=true;
 const errorBox=form.id==='settings-form'?$('#settings-error'):$('#modal-error');errorBox.innerHTML='';
 try{
 if(form.id==='settings-form'){await saveProviderForm(form,data);return}
 const kind=form.dataset.kind,id=form.dataset.id;
 if(typeof handleDeliveryForm==='function'&&await handleDeliveryForm(kind,data,form))return;
 if(typeof handleCaseForm==='function'&&await handleCaseForm(kind,data,form))return;
 if(kind==='project'){
   if(id){data.id=id;data.base=JSON.parse(form.dataset.editBase)}
   else{form.dataset.requestId||=crypto.randomUUID();data.request_id=form.dataset.requestId}
   if(form.removeBriefFile&&!form.briefFile)data.remove_brief_file=true;
   const fields=$$('input,textarea,select,button[type=button]',form).filter(field=>!field.disabled);
   fields.forEach(field=>field.disabled=true);form.setAttribute('aria-busy','true');
   try{
     const project=await api(id?'/api/project/update':'/api/projects',data,form.briefFile);
     await refresh();
     if($('#modal-form')!==form)return;
     closeModal(true);
     if(id)await render();else{ui.projectTab='scripts';navigate('#project/'+project.id)}
     toast('项目已保存。')
   }finally{fields.forEach(field=>field.disabled=false);form.removeAttribute('aria-busy')}
 }
 if(kind==='creator'){const old=S.creators.find(c=>c.id===id);await api(id?'/api/creator/update':'/api/creators',{...data,...(id?{id,project_id:old.project_id,base:JSON.parse(form.dataset.editBase)}:{})});closeModal(true);await refresh();await render();toast('达人档案已保存。')}
 if(kind==='script'){
   if(typeof packageFromForm==='function')data.package=packageFromForm(data);
   if(data.new_creator_name?.trim())delete data.creator_id;
   if(globalThis.crypto?.randomUUID){
    form.dataset.requestId||=crypto.randomUUID();
    data.request_id=form.dataset.requestId;
   }
   const s=await api('/api/scripts',data);closeModal(true);await refresh();navigate('#script/'+s.id);toast('原稿 V1 已保存。')
 }
 if(kind==='skill'){data.enabled=!!form.elements.enabled.checked;data.project_id=id?S.skills.find(s=>s.id===id).project_id:data.project_id==='general'?null:data.project_id||null;await api('/api/skills',{...data,id:id||null});closeModal(true);await refresh();await render();toast('Skill 新版本已保存。历史运行仍使用当时的规则快照。')}
 }catch(err){showEditError(form,errorBox,submit,err)}
 finally{if(submit.isConnected)submit.disabled=false}
});
function showEditError(form,errorBox,submit,err){
   errorBox.innerHTML=`<div class="form-error">${esc(err.message)}</div>`;
   if(err.currentFields){
     const base=JSON.parse(form.dataset.editBase),current=err.currentFields;
     const labels={
       project:{name:'项目名称',brief:'项目 Brief'},
       creator:{name:'达人名称',platform:'内容平台',notes:'达人风格与注意事项'},
       'content-form':{name:'形式名称',brief:'本组具体要求'}
     }[form.dataset.kind];
     for(const key of Object.keys(labels)){
       const input=form.elements[key];
       if(key in current&&input.value===base[key])input.value=current[key];
     }
     for(const key of err.conflictingFields){
       let label=labels[key],saved=current[key],draft=form.elements[key]?.value;
       if(key==='brief_file_id'){
         label='Brief 附件';saved=current.brief_file_name||'无附件';draft=form.briefFile?.name||'移除附件';
         form.savedBrief={...form.savedBrief,...current};
         form.showAttachment();
       }
       if(label)errorBox.insertAdjacentHTML('beforeend',`<section class="notice"><strong>${esc(label)}</strong><p>另一窗口已保存</p><pre class="pre-wrap">${esc(saved||'（空白）')}</pre><p>本窗口的输入</p><pre class="pre-wrap">${esc(draft||'（空白）')}</pre></section>`);
     }
     form.dataset.editBase=JSON.stringify({...base,...current});
     submit.textContent='核对后保存我的修改';
     errorBox.scrollIntoView({block:'nearest'});
   }
}
document.addEventListener('input',e=>{
 if(e.target.closest('#modal-form'))modalDirty=true;
 if(e.target.closest('#settings-form')){
   settingsDirty=true;modelTestRequest++;
   const result=$('#connection-result');if(result)result.textContent='';
   if(['base_url','api_key','clear_key'].includes(e.target.name))$('#provider-choices')?.replaceChildren();
 }
 if(e.target.id==='script-editor'){dirty=e.target.value!==detail.versions.at(-1).content;$('#save-state').textContent=dirty?'有未保存的修改':'已保存到本地';$('#save-state').classList.toggle('dirty',dirty);$('#word-count').textContent=e.target.value.length+' 字符'}
 if(e.target.id==='search-scripts'){ui.search=e.target.value;const r=route();$('#script-table').innerHTML=scriptTable(r.page==='project'?S.scripts.filter(s=>s.project_id===r.id):S.scripts)}
 if(e.target.id==='agent-instruction')ui.instruction=e.target.value;
 if(e.target.id==='new-creator-name')$('#script-creator').required=!e.target.value.trim();
});
document.addEventListener('change',async e=>{try{
 const id=e.target.id;
 if(id==='project-filter'){ui.projectFilter=e.target.value;await render()}
 if(id==='manuscript-status-filter'){
   ui.filter=e.target.value;
   const mine=$('.desk-mine-filter');
   if(mine){
     mine.dataset.value=ui.filter==='mine'?'all':'mine';
     mine.setAttribute('aria-pressed',String(ui.filter==='mine'));
   }
   $('#script-table').innerHTML=scriptTable(S.scripts);
 }
 if(id==='script-project'){$('#script-creator').innerHTML='<option value="">请选择这份稿件的达人</option>'+creatorOptions(e.target.value)}
 if(id==='agent-mode')ui.mode=e.target.value;
 if(e.target.name==='agent-skill')rememberReviewSkills($$('input[name=agent-skill]:checked').map(x=>x.value));
 if(id==='report-run'){ui.runId=e.target.value;await render()}
 if(id==='diff-left'||id==='diff-right'){ui.left=$('#diff-left').value;ui.right=$('#diff-right').value;await drawDiff()}
 if(id==='script-upload')await importFile(e.target,'#script-content');
 if(id==='skill-upload')await importFile(e.target,'#skill-content');
 }catch(err){toast(err.message,true)}});
document.addEventListener('keydown',e=>{
 if(e.key==='Enter'&&e.target.matches('.script-row'))e.target.click();
 if(e.key==='Escape'&&modalRoot.children.length)closeModal();
 if((e.ctrlKey||e.metaKey)&&e.key==='s'&&route().page==='script'&&$('#script-editor')){e.preventDefault();saveVersion().catch(err=>toast(err.message,true))}
 if(e.key==='Tab'&&modalRoot.children.length){const focusable=$$('button,input,textarea,select,a[href]',modalRoot).filter(el=>!el.disabled&&el.offsetParent!==null),first=focusable[0],last=focusable.at(-1);if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus()}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus()}}
});
let routePosition=0;
function markRoutePosition(){
 if(typeof history==='undefined'||!history.go)return;
 if(Number.isInteger(history.state?.workbenchPosition)){routePosition=history.state.workbenchPosition;return}
 history.replaceState({...history.state,workbenchPosition:++routePosition},'');
}
function keepCurrentRoute(){
 const target=history.state?.workbenchPosition;
 const distance=Number.isInteger(target)?routePosition-target:-1;
 if(history.go&&distance)history.go(distance);
 else history.replaceState(history.state,'',activeHash);
}
window.addEventListener('hashchange',async event=>{
 if(loading)return;
 if(event?.newURL&&new URL(event.newURL).hash!==location.hash)return;
 if(location.hash===activeHash)return;
 if(editorBusy){keepCurrentRoute();toast('正在保存或更新，请稍候。');return}
 if(dirty&&!confirm('当前脚本有未保存的修改。离开会丢弃这些修改，是否继续？')){keepCurrentRoute();return}
 if(settingsDirty&&!confirm('模型与连接尚未保存。离开会丢弃这些修改，是否继续？')){keepCurrentRoute();return}
 if(modalRoot.children.length){
   const suspendedIntake=typeof feishuConnectReturn!=='undefined'&&feishuConnectReturn;
   if((modalDirty||suspendedIntake?.dirty)&&!confirm('弹窗中还有未保存的输入。确定放弃输入并离开当前页面？')){keepCurrentRoute();return}
   if(suspendedIntake){feishuConnectReturn=null;discardIntakePreview(reviewState.intake);reviewState.intake=null}
   closeModal(true);
 }
 markRoutePosition();
 if(activeHash==='#settings'&&location.hash!=='#settings'&&location.hash!==readModelReturn()?.target)clearModelReturn();
 if(activeHash&&isListPage(activeHash)){
   const prior=listViews.get(activeHash)||{};
   listViews.set(activeHash,{...prior,filter:ui.filter,search:ui.search,projectFilter:ui.projectFilter,projectTab:ui.projectTab});
 }
 const destination=location.hash,view=listViews.get(destination);
 dirty=false;settingsDirty=false;ui.modelEditor=null;ui.modelPanelOpen=false;ui.filter=view?.filter||'all';ui.search=view?.search||'';
 ui.projectFilter=view?.projectFilter||'all';ui.projectTab=view?.projectTab||'scripts';
 try{
   await refresh();
   if(location.hash!==destination)return;
   await render();
   if(location.hash!==destination)return;
   if(destination!=='#manuscripts/search')window.scrollTo?.(0,view?.top||0);
   if(destination==='#settings'&&ui.modelReturn){
     const title=$('#model-panel-title');
     title?.focus({preventScroll:true});
     title?.closest('.panel')?.scrollIntoView({block:'start'});
   }
 }catch(e){toast(e.message,true)}
});
window.addEventListener('beforeunload',e=>{
 const hasReviewDraft=typeof reviewDraftStorage!=='undefined'?reviewDraftStorage.unsafe():
  typeof reviewState!=='undefined'&&(Object.values(reviewState.drafts).some(text=>text.trim())||reviewImageDrafts.size>0);
 if(dirty||modalDirty||settingsDirty||editorBusy||hasReviewDraft){e.preventDefault();e.returnValue=''}
});
async function poll(){
 if(!S||pollBusy||modalRoot.children.length)return;
 const running=r=>r.status==='queued'||r.status==='running';
 const active=S.runs.filter(running);
 const ids=active.map(r=>r.id);
 const current=route().page==='script'?route().id:null;
 if(pendingDetailRefresh!==current)pendingDetailRefresh=null;
 if(current&&detail?.id===current&&detail.runs?.some(r=>running(r)&&!ids.includes(r.id)))pendingDetailRefresh=current;
 if(!ids.length&&!pendingDetailRefresh)return;
 const stateAtStart=S;
 pollBusy=true;
 try{
   const updates=new Map();
   for(let start=0;start<ids.length;start+=64){
     const query=ids.slice(start,start+64).map(id=>'id='+encodeURIComponent(id)).join('&');
     for(const row of await api('/api/run-progress?'+query))updates.set(row.id,row);
   }
   if(S!==stateAtStart||modalRoot.children.length)return;
   const done=[...updates.values()].filter(row=>!running(row));
   if(current&&active.some(r=>r.script_id===current&&(!updates.has(r.id)||!running(updates.get(r.id)))))pendingDetailRefresh=current;
   if(current&&done.some(row=>row.script_id===current))pendingDetailRefresh=current;
   if(done.length||updates.size!==ids.length)await refresh();
   else for(const row of S.runs)if(updates.has(row.id))Object.assign(row,updates.get(row.id));
   if(modalRoot.children.length)return;
   if(route().page==='script'&&detail?.id===route().id){
     const finishedHere=done.some(row=>row.script_id===detail.id);
     for(const row of detail.runs)if(updates.has(row.id))Object.assign(row,updates.get(row.id));
     if(pendingDetailRefresh===detail.id&&!dirty&&!editorBusy)await render();
     else{
       const active=detail.runs.find(running),box=$('#agent-progress');
       if(box)box.innerHTML=active?`<div class="run-progress"><span class="status running pulse">${esc(active.stage)}</span><p>执行中的结果将自动保存</p>${button('查看执行记录','run-detail','ghost',`data-id="${active.id}"`)}</div>`:'';
       for(const turn of $$('.review-turn[data-run]')){
         if(!updates.has(turn.dataset.run))continue;
         const run=detail.runs.find(item=>item.id===turn.dataset.run);
         if(run)refreshReviewActivity(turn,run);
       }
       for(const stage of $$('[data-feedback-run-stage]')){
         const update=updates.get(stage.dataset.feedbackRunStage);
         if(update&&running(update))stage.textContent=update.stage;
       }
       if(finishedHere&&dirty)toast('Agent 已结束。你的未保存修改仍在编辑框内，请先复制备份后查看最新记录。');
     }
   }else if(route().page!=='script'&&route().page!=='settings'&&!['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName))await render();
   for(const run of done)if(!dirty){
     if(run.status==='cancelled')toast('本轮审稿已停止。');
     else if(run.status==='completed')toast('Agent 已完成，结果与版本已留存。');
     else toast(run.error||'Agent 执行失败，请查看运行记录。',run.status==='failed');
   }
 }catch(e){toast(e.message,true)}finally{pollBusy=false}
}
async function boot(){try{await refresh();if(!location.hash)history.replaceState(null,'','#overview');markRoutePosition();await render();setInterval(poll,3000)}catch(e){app.innerHTML=`<div class="initial-loading"><h2>工作台暂时无法打开</h2><p>${esc(e.message)}</p><p>请重新运行「启动工作台.cmd」后刷新页面。</p></div>`}}
// The first view needs every deferred module, including content forms and lifecycle.
document.addEventListener('DOMContentLoaded',boot,{once:true});
