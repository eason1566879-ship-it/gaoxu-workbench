'use strict';
const DeliveryBase={editorBody,editorView,agentPanel,settingsView,renderStep,help};
const feedbackStatuses={pending:'待修改',partial:'部分完成',done:'已处理',unclear:'待核对',ignored:'无需修改（人工）'};
const phaseNames={script:'脚本阶段',production:'图文 / 视频阶段',final:'最终成片'};
const deliveryData=()=>detail?.delivery||{rounds:[],sources:[],confirmations:[]};
function selectedRound(){
 const rounds=deliveryData().rounds;
 return rounds.find(round=>round.id===ui.feedbackRound)||
  rounds.find(round=>round.source_version_id===detail?.current_version_id)||rounds[0];
}
const selectedFeedbackRoundId=()=>{const r=selectedRound();return r?.status==='ready'?r.id:null};
const versionNumber=id=>detail?.versions.find(v=>v.id===id)?.number||'?';
const feedbackItem=id=>deliveryData().rounds.flatMap(r=>r.items).find(i=>i.id===id);
const feedbackEvidence=id=>deliveryData().rounds.flatMap(r=>r.evidence).find(i=>i.id===id);
const phaseSelect=(name,value,final=false)=>`<div class="form-row"><label for="delivery-phase">${final?'客户确认什么':'这轮修改什么'}</label><select class="field" id="delivery-phase" name="${name}">${(final?['script','final']:['script','production']).map(v=>`<option value="${v}" ${v===value?'selected':''}>${phaseNames[v]}</option>`).join('')}</select></div>`;
function deliveryBanner(){const d=deliveryData(),baseline=d.confirmations.find(c=>c.phase==='script'),final=d.confirmations.find(c=>c.phase==='final'),r=d.rounds[0];return `<div class="delivery-banner"><div><b>${final?.version_id===detail.current_version_id?'当前成片已确认':baseline?'脚本已确认，继续成片修改':'脚本确认前'}</b><p>${baseline?`拍摄基准 V${versionNumber(baseline.version_id)} · `:''}${r?`第 ${r.number} 轮 · ${phaseNames[r.phase]} · ${r.status==='collecting'?'收集意见中':'本轮已冻结'}`:'先保存达人原稿，再集中收集本轮客户意见'}</p></div>${button('管理反馈与轮次','feedback-open','ghost')}</div>`}
editorView=()=>DeliveryBase.editorView().replace('<div class="editor-layout">',deliveryBanner()+'<div class="editor-layout">');
editorBody=()=>ui.editorTab==='feedback'?feedbackView():DeliveryBase.editorBody();
agentPanel=()=>{const r=selectedRound();return DeliveryBase.agentPanel().replace('<div class="micro-note">',`<div class="round-agent-hint">${r?(r.status==='ready'?`本次关联已冻结的第 ${r.number} 轮`:`第 ${r.number} 轮仍在收集，可独立审稿。按客户意见改稿前请先冻结。`):'未建立反馈轮次，可直接审核当前稿'}<br>${r?button('选择 / 查看轮次','feedback-open','ghost'):''}</div><div class="micro-note">`)};

function sourceCard(s,r,original=false){return `<article class="feedback-source"><div class="section-heading"><a href="${esc(s.url)}" target="_blank" rel="noreferrer">${s.file_type==='sheet'?'飞书表格':s.file_type==='wiki'?'知识库文档':'飞书文档'} ↗</a><span class="status ${s.status==='error'?'failed':s.status==='connected'?'completed':'draft'}">${{unverified:'未验证',connected:'上次读取成功',error:'读取失败'}[s.status]||'未验证'}</span></div><p class="source-url">${esc(s.url)}</p><p class="field-help">${s.owner==='ours'?'我方创建':'客户创建'} · ${s.identity==='user'?'按我的飞书身份读取':'按应用身份读取'}<br>上次成功：${fmt(s.last_success,true)}</p><p class="field-help">${esc(s.message)}</p><div class="actions">${button(original?'同步原稿评论':'同步本轮意见','feedback-sync','',`data-id="${s.id}" ${r?.status==='collecting'?'':'disabled'}`)}${button('设置','feedback-source-edit','ghost',`data-id="${s.id}"`)}</div></article>`}
function feedbackCard(i,r){const source=deliveryData().sources.find(s=>s.id===i.source_id),e=i.evidence_id?feedbackEvidence(i.evidence_id):null;return `<article class="feedback-item"><div class="section-heading"><span class="feedback-origin">${i.origin==='feishu'?'飞书评论':i.origin==='ai'?(i.confirmed?'AI 整理 · 已核对':'AI 整理 · 需核对原件'):'人工录入'} ${i.confirmed?'':'· 待核对'}</span><span class="status ${i.status==='done'?'completed':'draft'}">${feedbackStatuses[i.status]}</span></div><h3>${esc(i.location||'位置待补充')}</h3>${i.quote?`<blockquote>${esc(i.quote)}</blockquote>`:''}<p class="pre-wrap feedback-text">${esc(i.text)}</p><div class="field-help">${source?`<a href="${esc(source.url)}" target="_blank" rel="noreferrer">查看飞书原文 ↗</a> · 评论 ${esc(i.external_id)}${i.remote_resolved?' · 飞书已标解决（不代表客户通过）':''}`:''}${e?`<a href="/api/feedback/evidence/${e.id}" download>原始证据：${esc(e.name)}</a>`:''}</div><div class="feedback-actions"><label>处理状态 <select class="field" data-feedback-status="${i.id}" aria-label="处理状态 ${esc(i.location||i.text.slice(0,20))}">${Object.entries(feedbackStatuses).map(([v,n])=>`<option value="${v}" ${v===i.status?'selected':''}>${n}</option>`).join('')}</select></label>${!i.confirmed?button('已核对原件','feedback-verify','',`data-id="${i.id}"`):''}${r.status==='collecting'?button('编辑意见','feedback-edit','ghost',`data-id="${i.id}"`):''}${button('存为项目案例','feedback-promote','ghost',`data-id="${i.id}"`)}</div><details><summary>意见留痕 · ${i.history.length} 次记录</summary>${i.history.slice().reverse().map(h=>`<div class="feedback-history"><small>${fmt(h.created_at,true)} · ${feedbackStatuses[h.payload.status]} · ${h.payload.confirmed?'已核对':'待核对'}</small><p class="pre-wrap">${esc(h.payload.text)}</p>${h.payload.evidence_id?`<small>关联证据：${esc(feedbackEvidence(h.payload.evidence_id)?.name||'原始附件')}</small>`:''}</div>`).join('')}</details></article>`}
function evidenceCard(e,r){const associated=r.items.filter(i=>i.evidence_id===e.id);return `<article class="feedback-evidence">${e.mime.startsWith('image/')?`<a href="/api/feedback/evidence/${e.id}" download><img src="/api/feedback/evidence/${e.id}?preview=1" alt="${esc(e.name)}"></a>`:''}<div><b>${esc(e.name)}</b><p class="field-help">${associated.length?`已关联 ${associated.length} 条意见`:'尚未整理 · 收齐前需要录入意见'} · 原文件已留存</p><div class="actions"><a class="btn ghost" href="/api/feedback/evidence/${e.id}" download>下载原件</a>${!e.mime.startsWith('image/')?button('查看文字','feedback-extract','ghost',`data-id="${e.id}"`):''}${r.status==='collecting'?button('AI 整理','feedback-organise','',`data-id="${e.id}"`)+button('手动录入意见','feedback-from-evidence','ghost',`data-id="${e.id}"`):''}</div></div></article>`}
function collectingForVersion(versionId){
 return deliveryData().rounds.find(round=>round.status==='collecting'&&round.source_version_id===versionId);
}
function availableRoundVersions(){
 return detail.versions.filter(version=>!collectingForVersion(version.id));
}
function startManuscriptRun(mode,roundId){
 const options=reviewTurnOptions();
 return api('/api/runs',{script_id:detail.id,base_version_id:detail.current_version_id,mode,
  instruction:ui.instruction,feedback_round_id:roundId,skill_ids:activeReviewSkillIds(),
  ...options,use_history:options.use_history!==false});
}
function feedbackRunResult(roundId){
 const run=detail.runs?.find(run=>!run.snapshot.dialogue&&(run.snapshot.feedback_round?.id||run.snapshot.feedback_round_id)===roundId);
 if(!run)return '';
 const active=['queued','running'].includes(run.status);
 const version=run.output_version_id&&detail.versions.find(v=>v.id===run.output_version_id);
 const label=active?run.stage:run.status==='failed'?'执行失败':version?`修改稿 V${version.number} 已保存`:
  run.mode==='pipeline'?'本次改稿未生成新版本':'本轮意见已复核';
 return `<div class="notice"><strong role="status" data-feedback-run-stage="${esc(run.id)}">${esc(label)}</strong>
  ${run.error?`<p class="form-error">${esc(run.error)}</p>`:''}<div class="actions">
  ${version?button('查看修改稿 V'+version.number,'view-version','primary',`data-id="${esc(version.id)}"`):''}
  ${version?.id===detail.current_version_id&&typeof workflowAnnotationAction==='function'?workflowAnnotationAction(run):''}
  ${button('查看执行记录','run-detail','ghost',`data-id="${esc(run.id)}"`)}</div></div>`;
}
function feedbackView(){
 const d=deliveryData(),r=selectedRound(),collecting=r?.status==='collecting';
 const original=collecting&&r.origin,linked=original&&d.sources.find(s=>s.url.replace(/\/$/,'')===original.url.replace(/\/$/,''));
 const pending=r?.items.filter(item=>!['done','ignored'].includes(item.status)).length||0;
 const version=r&&versionNumber(r.source_version_id),current=versionNumber(detail.current_version_id);
 const busy=detail.runs?.some(run=>['queued','running'].includes(run.status))?'disabled':'';
 const newRound=availableRoundVersions().length?button(icon('plus')+'新建轮次','feedback-new-round'):'';
 const list=r?`<section class="feedback-section feedback-checklist">
  <h3 id="feedback-checklist" tabindex="-1">本轮修改清单</h3>
  ${r.items.map(item=>feedbackCard(item,r)).join('')||'<p class="muted">还没有客户意见。</p>'}
  ${r.evidence.length?`<h4>原始反馈文件</h4>${r.evidence.map(file=>evidenceCard(file,r)).join('')}`:''}
  ${collecting&&r.items.length?button(`收齐并冻结本轮 · V${version} · ${r.items.length} 条意见`,'feedback-seal','primary'):''}
  ${collecting&&!r.items.length&&!r.evidence.length?button('撤销空轮次','feedback-discard-empty','ghost'):''}
  ${collecting?'':`${feedbackRunResult(r.id)}<div class="actions">${button(ready()?'按本轮意见复核当前版本':'连接模型后复核当前版本','feedback-review','primary',busy)}${button(ready()?'生成改稿新版':'连接模型后生成改稿','feedback-rewrite','',busy)}</div>
   <p class="field-help">按 V${version} 的客户意见处理当前 V${current}。有可执行的修改时，改稿将另存为新版。</p>`}
 </section>`:'';
 const channels=`<details class="feedback-channels"${collecting&&!r.items.length?' open':''}><summary>${collecting?'添加意见':'飞书反馈来源'}</summary>
 ${collecting?`<section class="feedback-input-grid"><div><h3>文字意见</h3>${button('粘贴 / 录入意见','feedback-add')}</div><div><h3>截图与文件</h3><label class="btn file-label">${icon('upload')}上传反馈文件<input id="feedback-upload" type="file" accept=".png,.jpg,.jpeg,.webp,.docx,.xlsx,.txt,.md,.csv" multiple></label><small class="field-help">每份最多 8 MB，可在上传后手动录入或用 AI 整理。</small></div></section>`:''}
 <section class="feedback-section"><div class="section-heading"><h3>飞书评论</h3>${button('关联飞书链接','feedback-source-new','ghost')}</div>
 <p class="field-help">读取身份需要有文档访问权限。<a href="#settings">配置飞书连接 ↗</a></p>
 ${original&&!linked?`<div class="feedback-source"><a href="${esc(original.url)}" target="_blank" rel="noreferrer">V${version} 原稿的飞书文档 ↗</a>
 ${button('同步原稿评论','feedback-origin-sync','',`data-id="${esc(r.id)}"`)}</div>`:''}
 <div class="feedback-source-grid">${d.sources.map(source=>sourceCard(source,r,linked?.id===source.id)).join('')||(!original?'<p class="muted">尚未关联飞书文档。</p>':'')}</div></section></details>`;
 return `<div class="editor-content feedback-view"><div class="section-heading"><h2>反馈与轮次</h2>${r?newRound:''}</div>
 ${r?`<div class="feedback-round-bar"><label for="feedback-round">查看轮次</label><select id="feedback-round" class="field">${d.rounds.map(round=>`<option value="${round.id}" ${round.id===r.id?'selected':''}>第 ${round.number} 轮 · ${phaseNames[round.phase]} · 客户查看 V${versionNumber(round.source_version_id)} · ${round.status==='collecting'?'收集中':'已冻结'}</option>`).join('')}</select></div>
 <div class="round-summary"><span>客户查看 <b>V${version}</b> · 本次复核 <b>V${current}</b></span><button type="button" class="btn ghost" data-action="feedback-show-list">查看清单 · ${r.items.length} 条意见 · ${pending} 条待处理</button></div>`:
 empty('从第一轮客户反馈开始','选择客户实际看过的稿件版本，再收集这版的意见。',button('创建第一轮','feedback-new-round','primary'))}
 ${list}<div id="feedback-progress" class="busy-text" role="status"></div><div id="feedback-upload-results">${feedbackUploadResults(r?.id)}</div>${channels}
 <section class="feedback-section"><div class="section-heading"><h3>客户确认记录</h3>${button('记录客户确认','confirm-stage','ghost')}</div>${d.confirmations.map(c=>`<article class="feedback-history"><b>${phaseNames[c.phase]}确认 · V${versionNumber(c.version_id)}</b><small>${fmt(c.created_at,true)}</small><p class="pre-wrap">${esc(c.note)}</p>${button('查看当时版本','view-version','ghost',`data-id="${c.version_id}"`)}</article>`).join('')||'<p class="muted">客户明确确认后，记录批准版本和确认依据。</p>'}</section></div>`;
}

function customerVersionField(name='source_version_id',label='客户查看的稿件版本',versions=detail.versions){
 const options=versions.slice().reverse().map(v=>{
  const current=v.id===detail.current_version_id;
  return `<option value="${esc(v.id)}" ${current?'selected':''}>V${v.number}${current?'（当前）':''}${v.note?' · '+esc(v.note):''}</option>`;
 });
 return `<div class="form-row"><label for="feedback-source-version">${label}</label><select id="feedback-source-version" class="field" name="${name}" required>${options.join('')}</select></div>`;
}
function roundModal(){
 requireSaved();
 const versions=availableRoundVersions();
 if(!versions.length)throw new Error('每个版本都已有收集中的轮次。请选择对应轮次继续录入。');
 showModal('创建反馈轮次',customerVersionField('source_version_id','客户查看的稿件版本',versions)+phaseSelect('phase',deliveryData().confirmations.some(c=>c.phase==='script')?'production':'script')+`<input type="hidden" name="script_id" value="${detail.id}"><input type="hidden" name="base_version_id" value="${detail.current_version_id}">`,'创建轮次',false,'delivery-round');
}
function sourceModal(id,round=null){
 requireSaved();
 const saved=deliveryData().sources.find(s=>s.id===id),origin=round?.origin;
 const identity=saved?.identity||origin?.identity||(origin?'':'user');
 const link=origin?`<p class="field-help">将该文档的评论读入第 ${round.number} 轮 · V${versionNumber(round.source_version_id)}。</p>
  <p><a href="${esc(origin.url)}" target="_blank" rel="noreferrer">${esc(origin.url)} ↗</a></p>
  <input name="url" type="hidden" value="${esc(origin.url)}"><input name="round_id" type="hidden" value="${esc(round.id)}">`:
  field('飞书文档 / 表格链接','url',saved?.url||'','https://公司.feishu.cn/sheets/…','url');
 showModal(origin?'同步原稿评论':'关联飞书反馈来源',link+`<div class="form-row"><label for="source-owner">文档由谁创建</label>
  <select class="field" id="source-owner" name="owner" required>${origin?'<option value="" selected disabled>请选择文档归属</option>':''}
  <option value="ours" ${saved?.owner==='ours'?'selected':''}>我们公司创建</option><option value="client" ${!origin&&(!saved||saved.owner==='client')?'selected':''}>客户创建</option></select></div>
  <div class="form-row"><label for="source-identity">用哪个身份读取</label><select class="field" id="source-identity" name="identity" required>
  ${!identity?'<option value="" selected disabled>请选择读取身份</option>':''}
  <option value="user" ${identity==='user'?'selected':''}>我的飞书身份（先连接用户授权）</option><option value="app" ${identity==='app'?'selected':''}>应用身份（需给应用文档访问权）</option></select></div>
  <input type="hidden" name="script_id" value="${esc(detail.id)}">`,origin?'关联并同步评论':'保存链接',false,origin?'delivery-source-sync':'delivery-source');
}
function customerFeedbackFields(item){
 return `<div class="form-row"><label for="feedback-location">发生位置 / 时间点</label><input id="feedback-location" name="location" type="text" value="${esc(item?.location||'')}" placeholder="例如：脚本 B12、封面、视频 00:18–00:24"></div><div class="form-row"><label for="feedback-text">客户修改意见</label><textarea id="feedback-text" class="field large-text" name="text" required maxlength="20000" placeholder="保留客户原话；有冲突或不确定的要求也一并记录。">${esc(item?.text||'')}</textarea></div><div class="form-row"><label for="feedback-quote">被标注的原文 / 画面描述（选填）</label><textarea id="feedback-quote" name="quote" class="field">${esc(item?.quote||'')}</textarea></div>`;
}
function quickFeedbackModal(){
 requireSaved();
 const version=detail.current_version_id;
 const phase=deliveryData().confirmations.some(c=>c.phase==='script')?'production':'script';
 showModal('录入客户意见',`<input type="hidden" name="script_id" value="${esc(detail.id)}"><input type="hidden" name="base_version_id" value="${esc(version)}">${customerVersionField()}<p class="field-help" role="status" id="feedback-destination"></p>${phaseSelect('phase',phase)}${customerFeedbackFields(null)}<div id="feedback-quick-evidence"></div>`,'保存意见',true,'delivery-quick');
 updateQuickDestination($('#modal-form'));
}
function updateQuickDestination(form){
 const round=collectingForVersion(form.elements.source_version_id.value);
 const phase=form.elements.phase;
 phase.disabled=!!round;
 phase.closest('.form-row').hidden=!!round;
 const version=versionNumber(form.elements.source_version_id.value);
 $('#feedback-destination').textContent=round?
  `将加入第 ${round.number} 轮 · ${phaseNames[round.phase]} · 客户查看 V${version}。`:
  `将把意见收集到客户查看的 V${version}。目前还没有收集轮次，保存时会建立。`;
 form.dataset.roundId=round?.id||'';
 $('#feedback-quick-evidence').innerHTML=round?.evidence.length?feedbackEvidenceField(round):'';
}
function feedbackEvidenceField(round,selected){
 const options=round.evidence.map(e=>`<option value="${esc(e.id)}" ${e.id===selected?'selected':''}>${esc(e.name)}</option>`).join('');
 return `<div class="form-row"><label for="feedback-evidence-select">关联原始证据（选填）</label><select class="field" id="feedback-evidence-select" name="evidence_id"><option value="">无附件 / 文字说明</option>${options}</select></div>`;
}
function feedbackModal(id,evidenceId){
 requireSaved();
 const r=selectedRound(),item=id?feedbackItem(id):null;
 if(!r||r.status!=='collecting')throw new Error('请先创建收集中的轮次');
 const selected=item?.evidence_id||evidenceId;
 const selector=feedbackEvidenceField(r,selected);
 showModal(item?'编辑并核对意见':'录入客户意见',`<input type="hidden" name="round_id" value="${r.id}"><input type="hidden" name="base_revision_id" value="${item?.revision_id||''}"><p class="field-help">第 ${r.number} 轮 · ${phaseNames[r.phase]} · 客户查看的稿件 V${versionNumber(r.source_version_id)}</p>${customerFeedbackFields(item)}${selector}<p class="field-help">保存表示你已核对这条意见。</p>`,'保存意见',true,item?'delivery-edit':'delivery-item',id||'')
}
function archiveFeedbackSummary(rounds){
 const collecting=rounds.filter(r=>r.status==='collecting').length;
 const outstanding=rounds.flatMap(r=>r.items.filter(i=>!['done','ignored'].includes(i.status)).map(i=>
  `第 ${r.number} 轮（${r.status==='collecting'?'收集中':'已冻结'}）· ${feedbackStatuses[i.status]}：${i.text}`));
 const unlinked=rounds.flatMap(r=>r.evidence.filter(e=>!r.items.some(i=>i.evidence_id===e.id)).map(e=>`第 ${r.number} 轮 · ${e.name}`));
 return [collecting?`${collecting} 个轮次仍在收集。`:'',outstanding.length?`${outstanding.length} 条意见待处理：\n${outstanding.join('\n')}`:'',
  unlinked.length?`${unlinked.length} 个附件尚未整理：\n${unlinked.join('\n')}`:''].filter(Boolean).join('\n');
}
function updateConfirmationForm(form){
 const final=form.elements.phase.value==='final', select=form.elements.version_id;
 select.closest('.form-row').hidden=final;
 $('#confirmation-impact').textContent=final
   ? [`确认后将归档当前成片 V${versionNumber(form.elements.base_version_id.value)}。`,archiveFeedbackSummary(form.confirmationRounds),'归档后可查看原件和记录，需要修改时可重新打开。'].filter(Boolean).join('\n')
   : `客户确认的 V${versionNumber(select.value)} 将作为后续成片审核的拍摄基准。当前编辑版本是 V${versionNumber(form.elements.base_version_id.value)}。`;
 if(final && form.feedbackChanges){
  const changes=document.createElement('p');
  changes.className='pre-wrap';changes.textContent='打开确认窗口后更新的客户反馈\n'+form.feedbackChanges;
  $('#confirmation-impact').appendChild(changes);
 }
 form.querySelector('[type="submit"]').textContent=final?(form.feedbackChanges?'已核对更新，确认归档':'确认成片并归档'):'记录脚本确认';
}
function confirmModal(){
 requireSaved();
 const phase=deliveryData().confirmations.some(c=>c.phase==='script')?'final':'script';
 showModal('记录客户明确确认',phaseSelect('phase',phase,true)+customerVersionField('version_id','客户实际批准的脚本版本')+
   `<div class="notice" id="confirmation-impact" role="status"></div><div class="form-row"><label for="confirmation-note">客户确认依据</label><textarea id="confirmation-note" name="note" class="field" required maxlength="2000" placeholder="填写确认人、客户原话或回复链接"></textarea></div><input type="hidden" name="script_id" value="${esc(detail.id)}"><input type="hidden" name="base_version_id" value="${esc(detail.current_version_id)}"><input type="hidden" name="base_confirmation_id" value="${esc(deliveryData().confirmations[0]?.id||'')}"><input type="hidden" name="base_revision" value="${detail.lifecycle_revision||0}">`,
   '记录确认',false,'delivery-confirm');
 const form=$('#modal-form');form.confirmationRounds=deliveryData().rounds;
 updateConfirmationForm(form);
}
function feishuModal(){const f=S.feishu||{};showModal('配置飞书连接',`<p class="field-help">使用飞书企业自建应用。先在开放平台开通并发布「获取云文档中的评论」权限；知识库链接另需「查看知识库」。用户授权需要 offline_access。</p><label class="check-line"><input type="checkbox" name="wiki_enabled" ${f.wiki_enabled?'checked':''}>同时读取知识库链接（需开通 wiki:wiki:readonly；更改后重新授权用户）</label>`+field('App ID','app_id',f.app_id||'')+`<div class="form-row"><label for="feishu-secret">App Secret ${f.configured?'（留空沿用）':''}</label><input id="feishu-secret" type="password" name="app_secret" autocomplete="off" ${f.configured?'':'required'}></div><p>请把以下地址加入应用的网页回调白名单：</p><code class="feedback-code">${esc(f.redirect_uri)}</code><div class="notice">密钥使用本机加密保存；若系统加密不可用，则仅在本次服务运行中保留。客户文档仍需拥有者允许你或应用访问。</div>`,'保存连接配置',true,'delivery-feishu')}
settingsView=()=>DeliveryBase.settingsView();
renderStep=s=>{if(s.stage!=='逐项反馈复核')return DeliveryBase.renderStep(s);try{const result=JSON.parse(s.content);return `<section class="report-block"><h3>客户意见逐项复核</h3><p class="field-help">${esc(result.notice)}</p>${result.items.map(x=>`<article class="feedback-history"><b>${feedbackStatuses[x.status]||esc(x.status)}</b><span class="field-help"> · ${esc(feedbackItem(x.id)?.text||x.id)}</span><p class="pre-wrap">${esc(x.reason)}</p></article>`).join('')}</section>`}catch{return DeliveryBase.renderStep(s)}};

async function deliveryRefresh(){await refresh();await render()}
function feedbackRevisions(rounds){
 return rounds.map(round=>[round.id,round.status,round.revision]);
}
function archiveFeedbackChanges(prior,rounds){
 const before=new Map(prior.map(r=>[r.id,r]));
 const changed=rounds.filter(r=>r.status!==before.get(r.id)?.status||r.revision!==before.get(r.id)?.revision);
 const removed=prior.filter(r=>!rounds.some(now=>now.id===r.id));
 return [
  ...changed.map(r=>`第 ${r.number} 轮 · ${r.status==='collecting'?'收集中':'已冻结'}\n`+
   [...r.items.map(i=>`${feedbackStatuses[i.status]}：${i.text}`),...r.evidence.map(e=>'附件：'+e.name)].join('\n')),
  ...removed.map(r=>`第 ${r.number} 轮已撤销`)
 ].join('\n\n');
}

async function submitDeliveryConfirmation(data,form){
 data.base_revision=Number(data.base_revision);
 if(data.phase!=='final')return api('/api/feedback/confirm',data);
 data.version_id=data.base_version_id;
 data.base_feedback=feedbackRevisions(form.confirmationRounds);
 try{return await api('/api/feedback/confirm',data)}
 catch(error){
  if(error.status===409 && form.isConnected){
   const latest=await api('/api/scripts/'+data.script_id);
   if(form.isConnected && JSON.stringify(data.base_feedback)!==JSON.stringify(feedbackRevisions(latest.delivery.rounds))){
    form.feedbackChanges=archiveFeedbackChanges(form.confirmationRounds,latest.delivery.rounds);
    form.confirmationRounds=latest.delivery.rounds;
    updateConfirmationForm(form);
   }
  }
  throw error;
 }
}

async function handleDeliveryForm(kind,data,form){
 if(!kind.startsWith('delivery-'))return false;
 requireSaved();
 form.setAttribute('aria-busy','true');
 try{return await lockEditor(async()=>{
  let result,message;
  if(kind==='delivery-confirm')result=await submitDeliveryConfirmation(data,form);
  else if(kind==='delivery-feishu')result=await api('/api/feishu/settings',{...data,wiki_enabled:form.elements.wiki_enabled.checked});
  else if(kind==='delivery-source-sync'){
   const source=await api('/api/feedback/sources',{script_id:data.script_id,url:data.url,owner:data.owner,identity:data.identity});
   try{message=await syncRoundComments(source.id,data.round_id)}
   catch(error){throw new Error('已关联原稿，评论同步失败。'+error.message+' 可在此重试。')}
   ui.feedbackRound=data.round_id;
  }else{
   const routes={'delivery-round':'rounds','delivery-first-item':'first-item','delivery-source':'sources','delivery-item':'items','delivery-edit':'update'};
   if(kind==='delivery-quick'){
    data.round_id=form.dataset.roundId;
    kind=data.round_id?'delivery-item':'delivery-first-item';
    if(!data.round_id)data.join_collecting=true;
   }
   if(['delivery-round','delivery-first-item','delivery-item'].includes(kind)){
    form.dataset.requestId ||= crypto.randomUUID();data.request_id=form.dataset.requestId;
   }
   result=await api('/api/feedback/'+routes[kind],{...data,...(form.dataset.id?{id:form.dataset.id}:{})});
  }
  if(['delivery-round','delivery-first-item'].includes(kind))ui.feedbackRound=result.id;
  if(kind==='delivery-item')ui.feedbackRound=data.round_id;
  if(detail)ui.editorTab='feedback';
  form.querySelector('[type="submit"]').textContent='已保存，正在更新页面…';
  try{await deliveryRefresh()}
  catch(error){toast('已保存到本地。页面更新失败，请刷新查看最新记录。',true);return true}
  finally{if(form.isConnected)closeModal(true)}
  toast(message||(kind==='delivery-confirm'?'客户确认及当时版本已留存。':'已保存到本地。'));return true;
 })}finally{form.removeAttribute('aria-busy')}
}
const feedbackBatches=new Map();

function feedbackUploadResults(roundId){
 const batch=feedbackBatches.get(roundId);
 if(!batch)return '';
 const entries=batch.entries;
 const list=entries.map(entry=>'<li>'+esc(entry.name)+' · '+esc(entry.status)+'</li>').join('');
 const retry=entries.some(entry=>entry.retry)&&!batch.busy;
 return '<div role="status"><ul>'+list+'</ul></div>'+(retry?button('重试未确认的文件','feedback-upload-retry','ghost'):'');
}

function feedbackFileEntry(file){
 let problem='';
 if(!file.size)problem='文件为空，请重新选择';
 else if(file.size>8000000)problem='超过 8 MB，请缩小后重新选择';
 else if(!/\.(?:png|jpe?g|webp|docx|xlsx|txt|md|csv)$/i.test(file.name))problem='格式不支持，请重新选择';
 return {name:file.name,status:problem||'待保存',file:problem?null:file,retry:!problem};
}

async function uploadFeedback(file,roundId){
 let response;
 try{response=await fetch('/api/feedback/evidence?round='+roundId,{method:'POST',headers:{'X-Workbench-Token':S.token,'X-File-Name':encodeURIComponent(file.name)},body:file})}
 catch{throw new Error('未收到保存回执，可重试确认')}
 let value;
 try{value=await response.json()}catch{throw new Error('未收到完整的保存回执，可重试确认')}
 if(!response.ok){
  const error=new Error(value.error||'反馈文件上传失败');error.status=response.status;throw error;
 }
 return value;
}

async function saveFeedbackBatch(batch){
 if(!batch||batch.busy||batch.roundId!==selectedRound()?.id)return;
 batch.busy=true;
 const paint=()=>{const box=$('#feedback-upload-results');if(box&&selectedRound()?.id===batch.roundId&&feedbackBatches.get(batch.roundId)===batch)box.innerHTML=feedbackUploadResults(batch.roundId)};
 let received=false;
 try{
  for(const entry of batch.entries){
   if(!entry.retry)continue;
   entry.status='正在保存';paint();
   try{
    const result=await uploadFeedback(entry.file,batch.roundId);
    entry.status=result.already_saved?'此前已保存':'已保存';
    entry.retry=false;entry.file=null;received=true;
   }catch(error){
    entry.status=error.message;
    if(error.status>=400&&error.status<500){entry.retry=false;entry.file=null}
   }
  }
 }finally{batch.busy=false;paint()}
 if(received)await deliveryRefresh();
}
window.addEventListener('hashchange',()=>feedbackBatches.clear());
function feedbackProgress(message){const p=$('#feedback-progress');if(p)p.textContent=message}
async function syncRoundComments(sourceId,roundId){
 const x=await api('/api/feedback/sync',{source_id:sourceId,round_id:roundId});
 return `同步完成：新增 ${x.added} 条，更新 ${x.updated} 条，未变化 ${x.unchanged} 条。`;
}
document.addEventListener('click',async e=>{const el=e.target.closest('[data-action]');if(!el||el.disabled)return;const {action,id}=el.dataset;if(!action.startsWith('feedback-')&&!action.startsWith('feishu-')&&action!=='confirm-stage')return;try{
 if(action==='feedback-open'){requireSaved();ui.editorTab='feedback';await render();return}
 if(action==='feedback-quick'){quickFeedbackModal();return}
 if(action==='feedback-show-list'){$('#feedback-checklist')?.focus();return}
 if((action==='feedback-review'||action==='feedback-rewrite')&&!ready()){
  requireSaved();openModelSetupForReview({roundId:selectedRound().id,action});return;
 }
 if(action==='feedback-upload-retry'){requireSaved();await lockEditor(()=>saveFeedbackBatch(feedbackBatches.get(selectedRound()?.id)));return}
 if(action==='feedback-new-round'){roundModal();return}
 if(action==='feedback-origin-sync'){
  const round=selectedRound();
  if(round?.id===id&&round.status==='collecting'&&round.origin)sourceModal(null,round);
  return;
 }
 if(action==='feedback-source-new'||action==='feedback-source-edit'){sourceModal(id);return}
 if(action==='feedback-add'||action==='feedback-edit'){feedbackModal(id);return}
 if(action==='feedback-from-evidence'){feedbackModal(null,id);return}
 if(action==='confirm-stage'){confirmModal();return}
 if(action==='feishu-config'){feishuModal();return}
 if(action==='feedback-promote'){const i=feedbackItem(id);ui.caseProject=detail.project_id;caseModal();$('#case-original').value=i.quote||i.text;$('#case-reason').value=i.text;$('#field-title').value=(i.location||'客户反馈')+' · 待核实是否适用后续内容';$('#case-evidence').value=`任务：${detail.title}\n意见 ID：${i.id}\n来源：${i.source_id?deliveryData().sources.find(s=>s.id===i.source_id)?.url:'人工 / 反馈附件'}\n仅在确认可复用后，勾选已核实。`;modalDirty=true;return}
 requireSaved();el.disabled=true;
 if(action==='feishu-authorize'){const r=await api('/api/feishu/authorize',{});$('#feishu-authorize-result').innerHTML=`<div class="notice"><a href="${esc(r.url)}" target="_blank" rel="noreferrer">打开飞书，登录并确认只读授权 ↗</a><p>授权完成后返回工作台并刷新，再到任务同步文档意见。</p></div>`;return}
 if(action==='feishu-disconnect'){await api('/api/feishu/disconnect',{});await deliveryRefresh();toast('本机连接已清除；飞书侧授权可在飞书账户设置撤销。');return}
 await lockEditor(async()=>{
  const r=selectedRound();
  if(action==='feedback-discard-empty'){
   if(!r||!confirm(`撤销第 ${r.number} 轮空反馈？撤销后可以重选阶段和版本创建轮次。`))return;
   await api('/api/feedback/discard-empty',{id:r.id,base_revision:r.revision});
   ui.feedbackRound=null;toast('已撤销空轮次。');
  }
  if(action==='feedback-sync'){if(!r)throw new Error('先创建反馈轮次');feedbackProgress('正在完整读取评论与回复，分页完成后一次保存…');toast(await syncRoundComments(id,r.id))}
  if(action==='feedback-seal'){await api('/api/feedback/seal',{id:r.id,base_revision:r.revision});toast('本轮已冻结。')}
  if(action==='feedback-review'||action==='feedback-rewrite'){
   const rewriting=action==='feedback-rewrite';
   const run=await startManuscriptRun(rewriting?'pipeline':'review',r.id);
   ui.runId=run.id;ui.feedbackRound=r.id;ui.editorTab='feedback';
   toast(rewriting?'已开始按本轮意见改稿。':'已开始按本轮意见复核。');
  }
  if(action==='feedback-verify'){const i=feedbackItem(id);await api('/api/feedback/status',{id,status:i.status,confirmed:true,base_revision_id:i.revision_id});toast('已记录人工核对。')}
  if(action==='feedback-organise'){feedbackProgress('AI 正在整理原始反馈，请稍候；原件已经保存…');const x=await api('/api/feedback/organise',{evidence_id:id});toast(`已整理 ${x.length} 条待核对意见。请逐条检查原件后确认。`)}
  if(action==='feedback-extract'){const x=await api('/api/feedback/extract',{evidence_id:id});showModal('原文件文字 · 请对照原件核对',`<pre class="pre-wrap">${esc(x.content)}</pre>`,'',true);return}
  await deliveryRefresh();
 });
 }catch(err){toast(err.message,true);feedbackProgress(err.message);if(action==='feedback-sync')await render().catch(()=>{})}finally{if(el.isConnected)el.disabled=false}
});
document.addEventListener('change',async e=>{try{
 if(e.target.id==='feedback-source-version'&&e.target.form?.dataset.kind==='delivery-quick')updateQuickDestination(e.target.form);
 const confirmForm=e.target.closest('form[data-kind="delivery-confirm"]');
 if(confirmForm&&['phase','version_id'].includes(e.target.name))updateConfirmationForm(confirmForm);
 if(e.target.id==='feedback-round'){requireSaved();ui.feedbackRound=e.target.value;await render()}
 if(e.target.dataset.feedbackStatus){requireSaved();const i=feedbackItem(e.target.dataset.feedbackStatus),status=e.target.value;await lockEditor(async()=>{await api('/api/feedback/status',{id:i.id,status,base_revision_id:i.revision_id});await deliveryRefresh()})}
 if(e.target.id==='feedback-upload'){
  requireSaved();const r=selectedRound();if(!r)throw new Error('请先创建轮次');
  const files=[...e.target.files];if(!files.length)return;
  e.target.value='';
  const batch={roundId:r.id,entries:files.map(feedbackFileEntry),busy:false};
  feedbackBatches.set(r.id,batch);
  await lockEditor(()=>saveFeedbackBatch(batch));
 }
 }catch(err){toast(err.message,true);await render().catch(()=>{})}
});
help=()=>showModal('从脚本到成片的交付流程',`<ol><li>建立项目与达人，导入 Word / Excel 脚本文字并保存版本；表格排版与内嵌图片请核对原件。</li><li>在「反馈与轮次」创建轮次，绑定客户正在看的版本。</li><li>关联飞书文档并同步评论；无法读取的意见可粘贴文字、上传截图或文件。原件永久留存。</li><li>核对所有意见，点击「收齐并冻结本轮」，然后统一审核改稿。</li><li>客户明确确认脚本后，记录确认版本，作为拍摄基准。上传图文或视频新版本后，按本轮意见逐项复核。</li><li>新意见放入下一轮。每次改稿、评论更新、处理状态、AI 运行和客户确认分别留痕。</li></ol><p>AI 不会实际剪辑视频或修改图片像素。飞书需先配置并授权，暂为点击同步；不会向飞书自动写回。普通反馈只有经你明确保存并核实，才成为长期项目案例。</p><p>项目历史检索目前是关键词 / 中文片段检索，还不是向量语义检索。不能保证平台审核通过。</p>`,'',true);
