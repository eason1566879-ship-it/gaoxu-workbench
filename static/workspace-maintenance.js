'use strict';

const WorkspaceSettingsView = settingsView;
function workspaceCounts(info){
 const counts=`${info.projects} 个项目 · ${info.scripts} 份稿件 · ${info.versions} 个版本`;
 return counts+(info.global_skills?` · ${info.global_skills} 条自建通用 Skill`:'')+(info.global_memories?` · ${info.global_memories} 条通用经验`:'');
}
function workspaceExamples(info){
 const rows=[];
 if(info.project_names?.length)rows.push('项目：'+info.project_names.join('、'));
 if(info.recent_scripts?.length)rows.push('最近稿件：'+info.recent_scripts.map(s=>s.title+(s.updated_at?'（'+fmt(s.updated_at,true)+'）':'')).join('、'));
 if(info.skill_names?.length)rows.push('通用 Skill：'+info.skill_names.join('、'));
 if(info.backup_created_at)rows.push('备份生成时间：'+new Date(info.backup_created_at).toLocaleString('zh-CN',{hour12:false}));
 if(Number.isInteger(info.feedback_revision_count))rows.push('客户意见记录（含历次修改）：'+info.feedback_revision_count+' 条');
 for(const item of info.recent_feedback||[])rows.push('最近意见 · '+item.title+' · 第 '+item.round_number+' 轮：'+item.text);
 return rows.map(row=>`<div class="field-help">${esc(row)}</div>`).join('');
}
settingsView=()=>{
 const page=WorkspaceSettingsView();
 const controls=`<div class="section-space"><label for="workspace-backup-file">恢复整库备份</label>
 <input class="field" id="workspace-backup-file" type="file" accept=".sqlite3,.sqlite,.db">
 <small>选择文件后先核对内容。恢复前的工作区会自动留作回退副本。</small>
 <div id="workspace-history" role="status"></div>
 ${button('安全退出本机服务','workspace-stop','ghost')}</div>`;
 queueMicrotask(async()=>{
  const backup=document.querySelector('a[download][href="/api/export"]');
  if(!backup||$('#workspace-history'))return;
  backup.closest('section').insertAdjacentHTML('beforeend',controls);
  const target=$('#workspace-history');if(!target)return;
  try{
   const data=await api('/api/workspace/status');
   if(!target.isConnected)return;
   if(data.migration?.path)target.innerHTML=`<p>已从 ${esc(data.migration.path)} 迁入 ${esc(workspaceCounts(data.migration))}。</p>${workspaceExamples(data.migration)}`;
   for(const path of data.migration?.unreadable||[])target.insertAdjacentHTML('beforeend',`<p>另一个旧库读取失败，请核对备份：${esc(path)}</p>`);
   if(data.last?.id)target.insertAdjacentHTML('beforeend',`<p>上次恢复 · ${esc(workspaceCounts(data.last))}</p>`);
   if(data.failure)target.insertAdjacentHTML('beforeend',`<p class="form-error">${esc(data.failure)}</p>`);
   for(const old of data.legacy_previews||[])target.insertAdjacentHTML('beforeend',`<div><p>发现未标记的旧预览候选文件（${esc(String(old.bytes))} 字节）</p><code>${esc(old.path)}</code> ${button('核对并清理此文件','workspace-legacy','ghost',`data-name="${esc(old.name)}" data-path="${esc(old.path)}"`)}</div>`);
   if(data.can_rollback)target.insertAdjacentHTML('beforeend',button('预览并回退到恢复前','workspace-rollback'));
  }catch(error){if(target.isConnected)target.textContent=error.message}
 });
 return page;
};

function discardWorkspacePreview(key){
 return fetch('/api/workspace/discard-preview',{method:'POST',keepalive:true,
  headers:{'Content-Type':'application/json','X-Workbench-Token':S.token},body:JSON.stringify({preview_id:key})});
}
function workspacePreview(result,filename){
 showModal('核对工作区恢复',`<p>${esc(filename)}</p>
 <p>当前工作区：${esc(workspaceCounts(result.current))}</p>${workspaceExamples(result.current)}
 <p>即将恢复：${esc(workspaceCounts(result.backup))}</p>${workspaceExamples(result.backup)}
 <p>确认后将安全退出服务。请重新双击启动工作台以载入备份；如需撤销，可在设置中回退到恢复前。请先保存其他窗口中的输入。</p>
 ${button('确认恢复并退出','workspace-apply','primary',`data-preview="${esc(result.preview_id)}"`)}`,'',false,'workspace-maintenance');
 const form=$('#modal-form');
 const observer=new MutationObserver(()=>{if(!form.isConnected)release()});
 function release(event){
  observer.disconnect();
  window.removeEventListener('pagehide',release);
  if(form.dataset.applied!=='true')discardWorkspacePreview(result.preview_id).catch(()=>{});
  if(event?.persisted&&form.isConnected)closeModal(true);
 }
 observer.observe(modalRoot,{childList:true});
 window.addEventListener('pagehide',release);
}
function workspaceReady(){
 if(settingsDirty){toast('请先保存或撤销当前设置修改。',true);return false}
 return true;
}
let previewPending=false;
async function loadWorkspacePreview(control,filename,read){
 if(previewPending){toast('正在读取另一份恢复预览，请稍候。');return}
 previewPending=true;
 control.disabled=true;
 try{
  const result=await read();
  if(control.isConnected&&!settingsDirty&&!modalRoot.children.length){
   workspacePreview(result,filename);
  }else{
   await discardWorkspacePreview(result.preview_id);
   if(control.isConnected)toast('已保留当前编辑。需要恢复时请重新预览。');
  }
 }catch(error){toast(error.message,true)}
 finally{control.disabled=false;previewPending=false}
}
document.addEventListener('change',async e=>{
 const input=e.target;if(input.id!=='workspace-backup-file'||!input.files?.length)return;
 const file=input.files[0];input.value='';
 if(!workspaceReady())return;
 await loadWorkspacePreview(input,file.name,async()=>{
  toast('正在校验备份并读取项目数量…');
  const response=await fetch('/api/workspace/preview',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-Workbench-Token':S.token},body:file});
  const result=await response.json();if(!response.ok)throw new Error(result.error||'读取备份失败');
  return result;
 });
});
document.addEventListener('click',async e=>{
 const control=e.target.closest('[data-action^="workspace-"]');
 if(!control||control.disabled||!workspaceReady())return;
 const action=control.dataset.action;
 if(action==='workspace-legacy'){
  if(!confirm('请先退出使用这份文件的旧工作台。仅在确定它是作废的恢复预览、无需作为备份保留时清理。\n\n'+control.dataset.path+'\n\n确认清理此文件？'))return;
  control.disabled=true;
  try{await api('/api/workspace/discard-legacy-preview',{name:control.dataset.name});control.parentElement?.remove();toast('已清理所选旧预览。')}
  catch(error){toast(error.message,true);control.disabled=false}
  return;
 }
 if(action==='workspace-stop'){
  showModal('退出本机服务',`<p>所有打开此工作区的窗口将断开连接。请先保存其他窗口中的输入。下次双击启动工作台即可继续。</p>
   ${button('确认退出本机服务','workspace-stop-confirm','primary')}`,'',false,'workspace-maintenance');
  return;
 }
 if(action==='workspace-rollback'){
  await loadWorkspacePreview(control,'恢复前的自动备份',()=>api('/api/workspace/preview-rollback',{}));
  return;
 }
 control.disabled=true;
 try{
  if(!['workspace-stop-confirm','workspace-apply'].includes(action))return;
  const restore=action==='workspace-apply';
  await api(restore?'/api/workspace/restore':'/api/workspace/stop',restore?{preview_id:control.dataset.preview}:{});
  if(restore&&control.isConnected)control.closest('form').dataset.applied='true';
  closeModal(true);
  document.querySelector('#app').innerHTML=`<main class="initial-loading"><h1>${restore?'已安排恢复工作区':'工作台正在安全退出'}</h1><p>请重新双击「启动工作台」${restore?'载入备份并核对设置页的恢复结果':'继续使用'}。</p></main>`;
 }catch(error){toast(error.message,true)}finally{control.disabled=false}
});
