const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
function setup(){
 const c=vm.createContext({document:{documentElement:{dataset:{},style:{}},querySelector:()=>null,querySelectorAll:()=>[],addEventListener(){}},window:{addEventListener(){}},location:{hash:'#script/s'},setTimeout(){},clearTimeout(){},setInterval(){},URL,Date,console});
 for(const file of ['app.js','manuscript-fields.js','note-ui.js','delivery-ui.js','review-ui.js','review-workflow.js'])vm.runInContext(fs.readFileSync(path.join(__dirname,'../static',file),'utf8').replace(/\nboot\(\);\s*$/,''),c);
 vm.runInContext(`S={skills:[],settings:{},projects:[{id:'p',name:'项目'}]};detail={id:'s',title:'稿件',project_id:'p',current_version_id:'v',project:{name:'项目',brief:'brief'},creator:{name:'作者'},matching_cases:[],runs:[],versions:[{id:'v',number:1,package:{body:'正文',publish_title:'标题',asset_ids:[],tags:[],content_type:'script'}}],delivery:{rounds:[]},review_workflow:{reads:[],opinions:[],stage:'script',stages:{script:'初稿'},context:{}}}`,c);
 return c;
}
test('confirmation action only applies to a completed current-version answer',()=>{
 const c=setup();
 assert.match(vm.runInContext(`workflowConfirmAction({id:'r',status:'completed',snapshot:{project:{brief:'brief'},version:{id:'v'}}})`,c),/flow-confirm/);
 assert.doesNotMatch(vm.runInContext(`workflowConfirmAction({id:'r',status:'completed',snapshot:{project:{brief:'brief'},version:{id:'old'}}})`,c),/data-action="flow-confirm"/);
 assert.doesNotMatch(vm.runInContext(`workflowConfirmAction({id:'r',status:'failed',snapshot:{project:{brief:'brief'},version:{id:'v'}}})`,c),/data-action="flow-confirm"/);
 assert.equal(vm.runInContext(`workflowConfirmAction({id:'r',status:'completed',dialogue_draft:true,snapshot:{project:{brief:'brief'},version:{id:'v'}}})`,c),'');
});
test('summary and full historical answers both reject changed project requirements',()=>{
 const c=setup();
 const html=vm.runInContext(`workflowConfirmAction({id:'r',status:'completed',snapshot:{version:{id:'v'},requirements_current:0}})`,c);
 assert.doesNotMatch(html,/data-action="flow-confirm"/);
 assert.match(html,/历史审稿/);
 assert.equal(vm.runInContext(`workflowRunIsCurrent({snapshot:{project:{brief:'旧要求'},version:{id:'v'}}})`,c),false);
});
test('saved pipeline output exposes writeback without confirming the review of its parent',()=>{
 const c=setup();
 vm.runInContext(`const pipe={id:'r',mode:'pipeline',status:'completed',output_version_id:'v2',snapshot:{requirements_current:1,version:{id:'v',number:1}}};
   detail.versions.push({id:'v2',number:2,parent_id:'v',run_id:'r',source:'ai',package:{source:{kind:'feishu',url:'https://example.feishu.cn/docx/A'}}});
   detail.runs=[pipe];detail.current_version_id='v2'`,c);
 assert.equal(vm.runInContext('workflowCanAnnotate(pipe)',c),true);
 assert.equal(vm.runInContext('reviewTurnVersionLabel(pipe)',c),'V1 → 改稿 V2');
 vm.runInContext("detail.review_workflow.writeback_modes={r:['revision']}",c);
 for(const action of ['workflowAnnotationAction(pipe)','workflowFeishuActions(detail.versions[1].package.source,false)']){
  const html=vm.runInContext(action,c);
  assert.match(html,/查看飞书写回记录/);
  assert.doesNotMatch(html,/预览写回飞书|条标注/);
 }
 assert.doesNotMatch(vm.runInContext('workflowConfirmAction(pipe)',c),/data-action="flow-confirm"/);
 vm.runInContext('pipe.snapshot.requirements_current=0',c);
 assert.equal(vm.runInContext('workflowCanAnnotate(pipe)',c),false);
 vm.runInContext("pipe.snapshot.requirements_current=1;detail.current_version_id='v3'",c);
 assert.equal(vm.runInContext('workflowCanAnnotate(pipe)',c),false);
});
test('history separates observations and opinions and escapes remote text',()=>{
 const c=setup();
 vm.runInContext(`detail.review_workflow.reads=[{id:'read',created_at:'2026-11-04',source:{name:'<script>bad</script>'},snapshot_id:'snap',version_id:'v',unchanged:true,comment_count:1,change_count:0}];detail.review_workflow.opinions=[{id:'o',revision:1,version_id:'v',text:'<img onerror=bad>保留口吻',created_at:'2026-11-04'}]`,c);
 const html=vm.runInContext('workflowHistory()',c);
 assert.match(html,/读取记录/);assert.match(html,/已确认意见/);assert.match(html,/内容未变/);assert.match(html,/review\/export/);
 assert.doesNotMatch(html,/<script>|<img onerror/);
});
test('confirmation form captures version and existing opinion revision at opening',()=>{
 const c=setup();
 vm.runInContext(`detail.runs=[{id:'r',status:'completed',snapshot:{project:{brief:'brief'},version:{id:'v',number:1}},steps:[{stage:'审核对话',content:'最终意见'}]}];detail.review_workflow.opinions=[{id:'o'}];showModal=(title,body)=>{dialogBody=body};workflowConfirm('r')`,c);
 assert.match(c.dialogBody,/最终意见/);assert.match(c.dialogBody,/确认的是审稿意见/);
 assert.equal(vm.runInContext('workflowDraft.version_id',c),'v');
 assert.equal(vm.runInContext('workflowDraft.supersedes',c),'o');
});
test('next-round button sends an explicit recheck request and keeps manual confirmation',async()=>{
 const c=setup();
 vm.runInContext(`reviewSend=async text=>{sent=text};`,c);
 await vm.runInContext('workflowRecheck()',c);
 assert.match(c.sent,/已确认/);assert.match(c.sent,/已落实/);
});
test('revising an archived opinion starts from the edited confirmation, not the original AI answer',()=>{
 const c=setup();
 vm.runInContext(`detail.runs=[{id:'r',status:'completed',snapshot:{project:{brief:'brief'},version:{id:'v',number:1}},steps:[{stage:'审核对话',content:'原AI长报告'}]}];detail.review_workflow.opinions=[{id:'o',run_id:'r',version_id:'v',text:'人工确认后的简短意见'}];showModal=(title,body)=>{dialogBody=body};workflowConfirm('r')`,c);
 assert.match(c.dialogBody,/<textarea[^>]*>人工确认后的简短意见<\/textarea>/);
});
test('AI recheck tables render as escaped tables rather than raw pipe text',()=>{
 const c=setup();
 const html=vm.runInContext("reviewRichText('| 意见 | 状态 |\\n|---|---|\\n| <img onerror=bad> | **已落实** |')",c);
 assert.match(html,/<table/);assert.match(html,/<strong>已落实<\/strong>/);assert.match(html,/&lt;img/);assert.doesNotMatch(html,/<img/);
});
test('next action follows review, recheck, confirmation and archived feedback states',()=>{
 const c=setup();
 assert.match(vm.runInContext('workflowPanel()',c),/data-action="review-start"/);
 vm.runInContext(`detail.review_workflow.opinions=[{id:'o',version_id:'old',run_id:'old-run'}]`,c);
 assert.match(vm.runInContext('workflowPanel()',c),/data-action="flow-recheck"/);
 vm.runInContext(`detail.runs=[{id:'r',status:'completed',snapshot:{project:{brief:'brief'},version:{id:'v',number:1}},steps:[]}]`,c);
 assert.match(vm.runInContext('workflowPanel()',c),/data-action="flow-confirm"/);
 vm.runInContext(`detail.review_workflow.opinions=[{id:'o',version_id:'v',run_id:'r'}]`,c);
 assert.match(vm.runInContext('workflowPanel()',c),/复制 \/ 导出反馈/);
 vm.runInContext(`detail.runs.unshift({id:'busy',status:'running'})`,c);
 assert.match(vm.runInContext('workflowPanel()',c),/审稿中…/);
});
test('an updated manuscript keeps earlier turns visible, in order, without inviting a new chat',()=>{
 const c=setup();
 vm.runInContext(`detail.runs=[{id:'now',status:'completed',snapshot:{project:{brief:'brief'},version:{id:'v',number:2}},steps:[{stage:'审核对话',content:'当前意见'}]},{id:'old',status:'completed',snapshot:{project:{brief:'brief'},version:{id:'old-v',number:1}},steps:[{stage:'审核对话',content:'旧版意见'}]}]`,c);
 const html=vm.runInContext('reviewConversation()',c);
 assert.match(html,/旧版意见[\s\S]*当前意见/);
 assert.doesNotMatch(html,/workflow-past|review-welcome|review-version-change/);
 vm.runInContext("detail.runs.shift();detail.runs[0].snapshot.dialogue=true",c);
 const updated=vm.runInContext('reviewConversation()',c);
 assert.match(updated,/旧版意见[\s\S]*稿件已更新至 V/);
 assert.doesNotMatch(updated,/review-welcome|data-action="annotation-open"/);
 assert.equal(vm.runInContext('reviewCanFinalize()',c),true);
 vm.runInContext("detail.runs[0].snapshot.legacy_private_reply=true",c);
 assert.equal(vm.runInContext('reviewCanFinalize()',c),false);
});
test('Feishu intake explains missing configuration before a read is attempted',()=>{
 const c=setup();
 const html=vm.runInContext('reviewFeishuInput()',c);
 assert.match(html,/尚未连接飞书/);
 assert.match(html,/data-action="review-read-feishu"[^>]*disabled/);
 vm.runInContext(`S.feishu={configured:true,script_enabled:true,user_connected:true}`,c);
 assert.doesNotMatch(vm.runInContext('reviewFeishuInput()',c),/disabled/);
});
test('the manuscript renders the unified image list once and exposes one collapsed upload entry',()=>{
 const c=setup();
 vm.runInContext(`S.settings.vision_enabled=true;detail.current_media=[{id:'embedded:f:0',kind:'image',embedded:true,name:'文档配图 1',preview_url:'/api/review/file/f?image=0',metadata:{}}];`,c);
 const html=vm.runInContext('editorView()',c);
 assert.equal((html.match(/alt="稿件配图 1"/g)||[]).length,1);
 assert.match(html,/1 张配图/);
 assert.equal((html.match(/class="review-manuscript-tools"/g)||[]).length,1);
 assert.match(html,/data-action="review-manuscript-info"/);
 assert.match(html,/<details class="review-add-media"><summary[^>]*>[\s\S]*?添加素材/);
 assert.equal((html.match(/data-media-kind="image"/g)||[]).length,1);
 assert.doesNotMatch(html,/<details[^>]*class="review-add-media"[^>]*\bopen\b/);
 assert.doesNotMatch(html,/识图已开启|class="review-material-summary"|class="review-source"/);
 assert.doesNotMatch(html,/data-value="media"|0 份素材/);
});

test('restoring a local version does not keep the later Feishu manuscript source',()=>{
 const c=setup();
 vm.runInContext(`currentPackage().source={kind:'file',file_id:'original',name:'原稿.docx'};detail.review_workflow.reads=[{version_id:'other-version',source:{kind:'feishu',url:'https://example.feishu.cn/docx/other'}}]`,c);
 assert.equal(vm.runInContext('workflowSource().kind',c),'file');
 assert.doesNotMatch(vm.runInContext('workflowPanel()',c),/data-action="flow-refresh"/);
});

test('original download follows the retained read source rather than stale package metadata',()=>{
 const c=setup();
 vm.runInContext(`currentPackage().source={kind:'file',file_id:'stale-file',name:'旧文档.docx'};detail.review_workflow.reads=[{version_id:'v',source:{kind:'file',file_id:'retained-file',name:'本轮原件.docx',imported_at:'2026-11-06T10:00:00Z'}}]`,c);
 const html=vm.runInContext('reviewDocument()',c);
 assert.match(html,/<a[^>]*class="review-original-link"[^>]*href="\/api\/review\/file\/retained-file"/);
 assert.doesNotMatch(html,/\/api\/review\/file\/stale-file/);
 vm.runInContext('showModal=(title,body)=>{dialogBody=body};reviewManuscriptInfo()',c);
 assert.match(c.dialogBody,/本轮原件\.docx/);
 assert.doesNotMatch(c.dialogBody,/旧文档\.docx/);
});

test('Feishu original and read limitations remain available without occupying manuscript space',()=>{
 const c=setup();
 vm.runInContext(`S.settings.vision_enabled=true;detail.review_workflow.reads=[{version_id:'v',source:{kind:'feishu',url:'https://example.feishu.cn/docx/current',name:'飞书稿件',range:'Sheet1!A1:C12',warning:'本轮未读取内嵌图片'}}]`,c);
 const html=vm.runInContext('reviewDocument()',c);
 assert.match(html,/href="https:\/\/example\.feishu\.cn\/docx\/current"/);
 assert.doesNotMatch(html,/Sheet1!A1:C12|本轮未读取内嵌图片/);
 vm.runInContext('showModal=(title,body)=>{dialogBody=body};reviewManuscriptInfo()',c);
 assert.match(c.dialogBody,/Sheet1!A1:C12/);
 assert.match(c.dialogBody,/本轮未读取内嵌图片/);
 assert.match(c.dialogBody,/本次审稿记录|实际.*覆盖|实际.*发送/);
});

test('embedded images do not erase spreadsheet formula and unconfirmed-comment limitations',()=>{
 const c=setup();
 vm.runInContext(`detail.current_media=[{id:'embedded:f:0',kind:'image',embedded:true,preview_url:'/api/review/file/f?image=0'}];currentPackage().source={kind:'file',file_id:'f',name:'视频脚本.xlsx',warning:'已读取单元格文字及位置；未读取内嵌图片、批注、合并样式，公式使用缓存值，请核对原文件。 批注已单独保存为来源意见，尚未经人工确认。 原件中有 1 张内嵌图片，接入后显示在稿件中，开启图片输入时一并送审。'};showModal=(title,body)=>{dialogBody=body};reviewManuscriptInfo()`,c);
 assert.match(c.dialogBody,/公式使用缓存值/);
 assert.match(c.dialogBody,/合并样式/);
 assert.match(c.dialogBody,/尚未经人工确认/);
 assert.doesNotMatch(c.dialogBody,/未读取内嵌图片/);
});
