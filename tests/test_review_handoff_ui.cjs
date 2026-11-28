const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
function setup(){
 const listeners={};
 const c=vm.createContext({listeners,document:{documentElement:{dataset:{},style:{}},querySelector:()=>null,querySelectorAll:()=>[],addEventListener(type,fn){(listeners[type]??=[]).push(fn)}},window:{addEventListener(){}},location:{hash:'#script/s'},setTimeout(){},clearTimeout(){},setInterval(){},URL,Date,console,structuredClone});
 for(const f of ['app.js','manuscript-fields.js','note-ui.js','delivery-ui.js','review-ui.js','review-workflow.js','review-handoff.js']) vm.runInContext(fs.readFileSync('static/'+f,'utf8').replace(/\nboot\(\);\s*$/,''),c);
 vm.runInContext(`S={skills:[],scripts:[],settings:{},projects:[]};detail={id:'s',title:'稿件',status:'reviewed',project_id:'p',current_version_id:'v',project:{name:'项目',brief:''},creator:{name:'作者'},runs:[],versions:[{id:'v',number:2,created_at:'2026-11-06',package:{body:'正文',asset_ids:[]}}],delivery:{rounds:[],confirmations:[]},review_workflow:{queue:{code:'waiting',label:'等待返稿'},reads:[],opinions:[],feedback_items:[],sent:[],decisions:[],context:{}}}`,c);return c;
}
test('rechecking sends the current author request without replacing it with a canned prompt',async()=>{
 const c=setup();
 vm.runInContext("document.querySelector=selector=>selector==='#review-message'?{value:'请只核对折扣数字'}:null;reviewSend=async message=>{sent=message}",c);
 await vm.runInContext('workflowRecheck()',c);
 assert.equal(c.sent,'请只核对折扣数字');
});
test('current Feishu document and sheet drafts offer writeback before More, excluding stale replies',()=>{
 const c=setup();
 vm.runInContext(`detail.versions[0].package.source={kind:'feishu',url:'https://example.feishu.cn/wiki/TestNode'};
   detail.runs=[{id:'r',mode:'review',status:'completed',dialogue_draft:true,snapshot:{version:{id:'v'}}}]`,c);
 const html=vm.runInContext(`handoffReplyActions(detail.runs[0],'')`,c);
 assert.ok(html.indexOf('annotation-open')>=0&&html.indexOf('annotation-open')<html.indexOf('<details'));
 assert.match(html,/data-action="annotation-open"[^>]*>预览写回飞书</);
 vm.runInContext("detail.versions[0].package.source={kind:'feishu',sheet_id:'s',url:'https://example.feishu.cn/sheets/Test'}",c);
 assert.match(vm.runInContext("handoffReplyActions(detail.runs[0],'')",c),/annotation-open/);
 assert.match(vm.runInContext('workflowPanel()',c).split('<details')[0],/annotation-open/);
 vm.runInContext("detail.runs[0].snapshot.version.id='old'",c);
 assert.doesNotMatch(vm.runInContext("handoffReplyActions(detail.runs[0],'')",c),/annotation-open/);
 vm.runInContext("detail.runs[0].sheet_writeback_current=true",c);
 assert.match(vm.runInContext("handoffReplyActions(detail.runs[0],'')",c),/annotation-open/);
 vm.runInContext("detail.runs[0].dialogue_draft=false;detail.runs[0].dialogue_answer=true",c);
 assert.match(vm.runInContext("handoffReplyActions(detail.runs[0],'')",c).split('<details')[0],/annotation-open/);
 assert.match(vm.runInContext('workflowPanel()',c).split('<details')[0],/annotation-open/);
 vm.runInContext("detail.runs[0].snapshot.legacy_private_reply=true",c);
 assert.doesNotMatch(vm.runInContext("handoffReplyActions(detail.runs[0],'')",c),/annotation-open/);
});
test('header read and annotation preview target distinct actions and the latest eligible reply',()=>{
 const c=setup();
 vm.runInContext(`detail.versions[0].package.source={kind:'feishu',url:'https://example.feishu.cn/docx/DocA'};
   detail.runs=[
    {id:'follow-up',status:'completed',dialogue_answer:true,snapshot:{version:{id:'v'}}},
    {id:'interrupted',status:'failed',snapshot:{version:{id:'v'}}},
    {id:'private',status:'completed',snapshot:{version:{id:'v'},legacy_private_reply:true}},
    {id:'stale',status:'completed',snapshot:{version:{id:'other'}}},
    {id:'latest',status:'completed',dialogue_draft:true,snapshot:{version:{id:'v'}}},
    {id:'earlier',status:'completed',snapshot:{version:{id:'v'}}}]`,c);
 const bar=()=>vm.runInContext('workflowPanel()',c).split('<details')[0];
 assert.match(bar(),/data-action="flow-refresh"[^>]*>从飞书更新</);
 assert.match(bar(),/data-action="annotation-open"[^>]*data-id="latest"[^>]*>预览写回飞书</);
 assert.doesNotMatch(bar(),/annotation-write|data-id="earlier"/);
 vm.runInContext("detail.review_workflow.queue.code='reviewing'",c);
 assert.match(bar(),/data-action="annotation-open"[^>]*disabled/);
 vm.runInContext("detail.review_workflow.queue.code='draft';detail.runs=[]",c);
 assert.doesNotMatch(bar(),/annotation-open/);
 vm.runInContext("detail.versions[0].package.source.sheet_id='Sheet1'",c);
 assert.match(bar(),/flow-refresh/);assert.doesNotMatch(bar(),/annotation-open/);
 vm.runInContext("detail.versions[0].package.source={kind:'file'}",c);
 assert.doesNotMatch(bar(),/flow-refresh|annotation-open/);
});
test('the composer shows comments from the adopted Feishu read and flags a stale result',()=>{
 const c=setup();
 vm.runInContext(`detail.review_workflow.reads=[
   {id:'pending',source:{kind:'feishu'},comment_count:9},{id:'current',source:{kind:'feishu'},comment_count:2}];
   detail.review_workflow.context={source_read_id:'current',source_comments:[{text:'加时间'},{resolved:true}]};`,c);
 const status=()=>vm.runInContext('workflowCommentStatus()',c);
 assert.match(status(),/已带入 2 条飞书评论/);assert.match(status(),/data-id="current"/);
 assert.equal(vm.runInContext('workflowHasOpenComments()',c),true);
 vm.runInContext("detail.review_workflow.context.source_comments_warning='无读取权限'",c);
 assert.match(status(),/评论未更新 · 上次 2 条/);assert.equal(vm.runInContext('workflowHasOpenComments()',c),false);
});
test('feedback identifies a full sheet name beside its cell and asks when no sheet is explicit',()=>{
 const c=setup();
 const match=location=>JSON.parse(vm.runInContext("JSON.stringify(handoffCellLocation("+JSON.stringify(location)+",[{name:'脚本'},{name:'脚本续页'},{name:'脚本 B2'}]))",c));
 assert.deepEqual(match('脚本续页 B2'),{sheet:1,cells:['B2']});
 assert.deepEqual(match("'脚本 B2'!$C$14"),{sheet:2,cells:['C14']});
 assert.deepEqual(match('请核对 B2'),{sheet:-1,cells:['B2']});
 assert.deepEqual(match('别的脚本 B2'),{sheet:-1,cells:['B2']});
});
test('out-of-order comparison responses cannot replace the last chosen versions',async()=>{
 const c=setup();let finishOld;
 c.oldReply=new Promise(r=>finishOld=r);
 vm.runInContext("const output={innerHTML:'',textContent:''};document.querySelector=s=>s==='#diff-output'?output:null;ui.left='v1';ui.right='v3';api=async url=>url.includes('right=v3')?oldReply:{lines:[{type:'+',text:'V2 返回'}]}",c);
 const old=vm.runInContext('drawDiff()',c);
 await vm.runInContext("ui.right='v2';drawDiff()",c);finishOld({lines:[{type:'+',text:'V3 返回'}]});await old;
 assert.match(vm.runInContext('output.innerHTML',c),/V2 返回/);
});
test('waiting state offers next manuscript instead of starting another audit',()=>{const c=setup();const html=vm.runInContext('workflowPanel()',c);assert.match(html,/等待返稿/);assert.match(html,/手动导入新版/);assert.doesNotMatch(html,/data-action="review-start"/)});
test('draft cards distinguish old requirements and escape model text',()=>{const c=setup();const html=vm.runInContext(`feedbackDraftBody([{id:'i',text:'<img onerror=x>保留',location:'B14',kind:'preserve',status:'open'},{text:'新增建议',kind:'change'}])`,c);assert.match(html,/上轮保留/);assert.match(html,/新增建议/);assert.match(html,/&lt;img/);assert.doesNotMatch(html,/<img/)});
test('review detail confirmation copies the saved text and falls back to its receipt if clipboard is denied',async()=>{
 for(const canCopy of [true,false]){
  const c=setup(),calls=[],copied=[],receipts=[];
  c.api=async(path,data)=>{calls.push({path,data});return {id:'opinion',text:'已留档文字'}};
  c.navigator={clipboard:{writeText:async text=>{if(!canCopy)throw Error('denied');copied.push(text)}}};
  c.workflowOpinion=id=>receipts.push(id);
  vm.runInContext(`closeModal=toast=()=>{}; refresh=render=async()=>{}; document.querySelector=()=>({disabled:false});
    handoffDraft={script_id:'s',version_id:'v',run_id:'r',items:[{text:'送出'},{text:'略过',include:false}]};`,c);
  const event={target:{dataset:{kind:'handoff-confirm'},isConnected:true,querySelector:()=>({disabled:false})},preventDefault(){},stopImmediatePropagation(){}};
  for(const listener of c.listeners.submit)await listener(event);
  assert.equal(calls.length,1);
  assert.equal(calls[0].path,'/api/review/confirm');
  assert.deepEqual(Array.from(calls[0].data.items,i=>i.text),['送出']);
  assert.deepEqual(copied,canCopy?['已留档文字']:[]);
  assert.deepEqual(receipts,canCopy?[]:['opinion']);
 }
});
test('creator wording has one inline copy action, stores the returned version and never marks feedback sent',async()=>{
 const c=setup();
 vm.runInContext(`detail.runs=[{id:'r',status:'completed',creator_feedback:true,steps:[{stage:'审核对话',content:'辛苦改下封面～'}],snapshot:{version:{id:'v',number:2},requirements_current:true}}];detail.review_workflow.queue.run_id='r';requireSaved=()=>{};toast=()=>{};refresh=render=async()=>{};`,c);
 const html=vm.runInContext("reviewConversation()",c);
 assert.match(html,/辛苦改下封面～/);assert.match(html,/handoff-copy-reply/);assert.ok(html.indexOf('handoff-copy-reply')<html.indexOf('逐条整理反馈'));
 const requests=[],copied=[];
 c.api=async(path,params)=>{requests.push([path,params]);return {id:'o',text:'辛苦改下封面～'}};
 c.navigator={clipboard:{writeText:async t=>copied.push(t)}};
 await vm.runInContext("copyCreatorReply('r')",c);
 assert.deepEqual(copied,['辛苦改下封面～']);assert.equal(requests.length,1);assert.equal(requests[0][0],'/api/review/confirm');
 assert.equal(requests[0][1].creator_reply,true);assert.equal(requests[0][1].version_id,'v');
});
test('a reading question renders the answer without rewrite labels or creator feedback actions',()=>{
 const c=setup();
 vm.runInContext(`detail.review_workflow.queue.run_id='r';
   detail.runs=[{id:'r',status:'completed',dialogue_answer:true,snapshot:{version:{id:'v',number:2},instruction:'看下这篇文章的主要内容结构',requirements_current:true},steps:[{stage:'审核对话',content:'全文分为**三段**。'}]}]`,c);
 const html=vm.runInContext('reviewConversation()',c);
 assert.match(html,/全文分为<strong>三段<\/strong>/);
 assert.doesNotMatch(html,/对话改稿草案|flow-confirm|handoff-wording|annotation-open|review-retry/);
});
test('change records distinguish confirmed requests from Feishu comments saved with the source',async()=>{
 const c=setup();
 let html=vm.runInContext('workflowHistory()',c);
 assert.match(html,/V2/);assert.match(html,/给达人的修改意见/);
 assert.doesNotMatch(html,/flow-comments|创建第一轮/);
 vm.runInContext(`const source={kind:'feishu',url:'https://sample.feishu.cn/docx/A'};
  detail.versions[0].package.source=source;
  detail.review_workflow.reads=[
   {id:'failed',source,error:'读取失败'},
   {id:'other',snapshot_id:'x',source:{kind:'feishu',url:'https://sample.feishu.cn/docx/B'}},
   {id:'read',snapshot_id:'y',source,comments_error:'权限不足',created_at:'2026-11-06'},
   {id:'older',snapshot_id:'z',source}
  ];`,c);
 html=vm.runInContext('workflowHistory()',c);
 assert.match(html,/data-action="flow-comments"[^>]+data-id="read"/);
 assert.match(html,/评论未完整读到/);
 const paths=[];
 c.api=async path=>{paths.push(path);return {source:{name:'原稿'},created_at:'2026-11-06',comments_error:'权限不足',comments:[{text:'核对标题'}]}};
 c.showModal=(title,body)=>{c.dialog={title,body}};
 await vm.runInContext("workflowRead('read',null,true)",c);
 assert.deepEqual(paths,['/api/review/read?script=s&read=read']);
 assert.equal(c.dialog.title,'飞书评论');
 assert.match(c.dialog.body,/权限不足/);assert.match(c.dialog.body,/核对标题/);
 assert.doesNotMatch(c.dialog.body,/flow-adopt|flow-refresh|正文快照/);
});
test('the recent list keeps update order and exposes pending work without hiding other conversations',()=>{
 const c=setup();
 vm.runInContext(`S.scripts=[
  {id:'older',title:'先讨论的稿',updated_at:'2026-11-24T12:00:00',review_queue:{code:'confirm',label:'待确认反馈'}},
  {id:'latest',title:'刚更新的稿',updated_at:'2026-11-27T12:00:00',review_queue:{code:'recheck',label:'待复核'}}
 ];ui.filter='waiting'`,c);
 const html=vm.runInContext('overview()',c);
 assert.match(html,/href="#script\/latest"/);
 assert.match(html,/href="#script\/older"/);
 assert.ok(html.indexOf('刚更新的稿')<html.indexOf('先讨论的稿'));
 assert.match(html,/待确认反馈/);assert.match(html,/需要我处理/);
 vm.runInContext("ui.filter='mine';S.scripts[0].pending_rounds=[{id:'round-2',number:2,pending:3}];S.scripts[1].review_queue={code:'waiting',label:'等待返稿'}",c);
 const filtered=vm.runInContext('overview()',c);
 assert.match(filtered,/href="#script\/older"/);assert.doesNotMatch(filtered,/\/feedback\/round-2/);
 assert.match(filtered,/3 条客户意见待处理/);assert.doesNotMatch(filtered,/刚更新的稿/);
});
test('Feishu coverage explicitly distinguishes unread images and failed comments',()=>{const c=setup();const html=vm.runInContext(`reviewReadCoverage({source:{kind:'feishu'},coverage:{text:true,images:false,comments:'unavailable'},comments_error:'权限不足'})`,c);assert.match(html,/图片未读取/);assert.match(html,/评论未读到/);assert.match(html,/权限不足/);assert.doesNotMatch(html,/图片已读取/)});
test('reopening confirmation loads the latest human decisions before binding the draft',async()=>{const c=setup();vm.runInContext(`detail.runs=[{id:'r',status:'completed',snapshot:{version:{id:'v'}}}];detail.review_workflow.opinions=[{id:'o',run_id:'r'}];api=async()=>({...detail,review_workflow:{...detail.review_workflow,decisions:[{id:'new-decision'}]}});showHandoffDraft=()=>{};requireSaved=()=>{};toast=(message)=>{throw Error(message)}`,c);await vm.runInContext("workflowConfirm('r')",c);assert.equal(vm.runInContext('handoffDraft.base_decision_id',c),'new-decision')});

test('manuscript actions leave the conversation, with settings available on demand',()=>{
 const c=setup();vm.runInContext(`detail.review_workflow.stages={draft:'图文初稿 / 视频脚本'};detail.review_workflow.stage='draft'`,c);const html=vm.runInContext('editorView()',c),agent=vm.runInContext('reviewAgent()',c),settings=vm.runInContext('reviewSettingsBody()',c);
 assert.ok(html.indexOf('workflow-page-actions')<html.indexOf('review-layout'));
 assert.equal((html.match(/class="workflow-page-actions"/g)||[]).length,1);
 assert.doesNotMatch(agent,/workflow-page-actions|workflow-panel|workflow-stage|learning-candidates|review-tools/);
 assert.match(agent,/handoff-settings/);assert.match(html,/studio-chat chat-wide/);
 assert.match(html,/aria-controls="studio-manuscript" aria-expanded="false">查看原稿/);
 for(const entry of ['learning-memory','flow-history'])assert.ok(settings.includes(entry),entry);
 assert.doesNotMatch(settings,/workflow-stage|审稿阶段|learning-candidates/);
 assert.doesNotMatch(settings,/data-action="review-skills"/);
 assert.doesNotMatch(settings,/aria-label="选择审稿 Skill"/);
 assert.match(agent,/aria-label="选择审稿 Skill"/);
});

test('changing pane width preserves live draft, scroll and unsaved manuscript nodes without rendering',()=>{
 const c=setup(),classes=new Set(),page={classList:{toggle(name,on){on?classes.add(name):classes.delete(name)}}};
 const chat={textContent:'放大对话',setAttribute(name,value){this[name]=value}},manuscript={textContent:'放大稿件',setAttribute(name,value){this[name]=value}};
 const input={value:'未发送的要求'},conversation={scrollTop:217},editor={value:'未保存的正文'};
 const nodes={'.review-page':page,'[data-action="handoff-chat-wide"]':chat,'[data-action="handoff-wide"]':manuscript,'#review-message':input,'.review-conversation':conversation,'#script-editor':editor};
 c.document.querySelector=s=>nodes[s]||null;
 page.querySelector=c.document.querySelector;
 vm.runInContext(`dirty=true;render=()=>{throw Error('must not rerender')};setReviewLayout('split');setReviewLayout('chat')`,c);
 assert.ok(classes.has('chat-wide'));assert.equal(chat.textContent,'查看原稿');assert.equal(chat['aria-expanded'],'false');
 conversation.scrollTop=100; // The wider pane reflows the answer and may clamp its scroll.
 vm.runInContext(`setReviewLayout('manuscript')`,c);
 assert.ok(classes.has('manuscript-wide'));assert.ok(!classes.has('chat-wide'));assert.equal(chat.textContent,'收起原稿');
 vm.runInContext(`setReviewLayout('split')`,c);
 assert.equal(classes.size,0);assert.equal(manuscript.textContent,'专注读稿');
 assert.equal(input.value,'未发送的要求');assert.equal(conversation.scrollTop,217);assert.equal(editor.value,'未保存的正文');
});

test('chat reopens at the latest reply, but refreshing cannot displace someone reading an earlier turn',()=>{
 const c=setup(),chat={scrollHeight:1400,clientHeight:400,scrollTop:260},source={scrollTop:90};
 const page={dataset:{studioScript:'s'},querySelector:q=>q==='.review-conversation'?chat:source};
 c.document.querySelector=q=>q==='[data-studio-script]'?page:null;
 const snapshot=vm.runInContext("captureStudioChatPosition('s')",c);
 assert.equal(snapshot.nearEnd,false);
 assert.equal(vm.runInContext("captureStudioChatPosition('other')",c),null);
 c.previous=snapshot;chat.scrollTop=0;source.scrollTop=0;
 vm.runInContext('restoreStudioChatPosition(previous)',c);
 assert.equal(chat.scrollTop,260);assert.equal(source.scrollTop,90);
 vm.runInContext('restoreStudioChatPosition(null)',c);
 assert.equal(chat.scrollTop,chat.scrollHeight);
});
