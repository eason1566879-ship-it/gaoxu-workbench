const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const context = vm.createContext({document: {addEventListener() {}}, esc: String});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/feishu-annotations.js'), 'utf8'), context);

function render(fields, hasParagraphs = true) {
  return context.annotationCard({observation: '复核卖点', note: '补充说明', locations: [], ...fields}, 0, hasParagraphs);
}

test('a recovered quote shows the proposed red annotation and requires explicit selection', () => {
  const html = render({match_kind: 'suggested', locations: [{anchor: 'q', quote: '原句', context: '上下文'}]});
  assert.match(html, /<mark>原句（补充说明）<\/mark>/);
  assert.match(html, /核对原句后勾选/);
  assert.doesNotMatch(html, /data-include[^>]*(disabled|checked)|<select[^>]+data-anchor/);
});

test('a verified draft change is selected with a collapsed editor and its verified anchor', () => {
  const html=render({draft_candidate:true,match_kind:'verified',locations:[{anchor:'title',quote:'旧标题'}]});
  assert.match(html, /data-include[^>]*checked/);
  assert.match(html, /<dt>原文<\/dt><dd data-original>旧标题<\/dd><dt>括号改文<\/dt><dd data-replacement>补充说明<\/dd>/);
  assert.match(html, /<summary>查看标红效果<\/summary>/);
  assert.match(html, /<mark>旧标题（补充说明）<\/mark>/);
  assert.doesNotMatch(html, /class="annotation-editor" open|data-filter|data-toggle-location/);
});

test('a missing quote keeps its proposed text visible and manual choices folded; receipts are read-only', () => {
  const html = render({match_kind: 'manual'});
  assert.match(html, /data-manual="true"/);
  assert.match(html, /data-proposal-note>补充说明</);
  assert.match(html, /<select[^>]+data-paragraph/);
  assert.match(html, /data-include[^>]*disabled/);
  assert.doesNotMatch(html, /class="annotation-editor" open/);
  const written = render({written: true});
  assert.match(written, /已写回飞书/);
  assert.doesNotMatch(written, /<select|data-note|data-include/);
  const unresolved=render({match_kind:'manual',draft_candidate:true});
  assert.match(unresolved,/未能在飞书原文中定位/);
  assert.doesNotMatch(unresolved,/data-filter|data-note|data-include/);
});

test('incomplete previews show omitted draft text, while an empty preview has no blank form', async () => {
  const coverage={complete:false,reason:'部分改稿缺少对应原文。',unmatched_notes:['新加的结尾']};
  const summary=context.annotationSummary([],['原文'],coverage);
  assert.match(summary,/部分改稿缺少对应原文/);
  assert.match(summary,/查看未纳入的改稿文字（1）/);
  assert.match(summary,/<li>新加的结尾<\/li>/);
  const dialogs=[],calls=[],form={isConnected:true,querySelector:()=>null};
  const data={rows:[],paragraphs:[{anchor:'p',quote:'原文'}],url:'https://example.feishu.cn/docx/Test'};
  const c=vm.createContext({document:{addEventListener(){}},esc:String,detail:{id:'s',runs:[]},
    requireSaved(){},showModal(...args){dialogs.push(args)},$:()=>form,async api(route){calls.push(route);return data}});
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/feishu-annotations.js'),'utf8'),c);
  await c.openAnnotations('reply');
  assert.deepEqual(calls,['/api/review/annotation-preview']);
  const [title,body]=dialogs.at(-1);
  assert.equal(title,'写回飞书');
  assert.match(body,/data-action="review-finalize"/);
  assert.match(body,/<details[^>]*><summary>更多方式<\/summary>/);
  assert.doesNotMatch(body,/data-annotation="0"|<textarea/);
  assert.equal(data.rows.length,0);
});

test('exact phrase matches retain the code point offsets of repeated words after an emoji', () => {
  const matches = context.annotationOccurrences([{anchor:'p',quote:'😀温和，再温和'}],'温和');
  assert.deepEqual(Array.from(matches, value => [value.anchor,value.start,value.quote]), [['p',1,'温和'],['p',5,'温和']]);
  assert.equal(context.annotationOccurrences([{anchor:'p',quote:'温和'}],' ').length,0);
});

test('the bulk control is hidden for one eligible change, then reflects all, none, and mixed checks', () => {
  const checkbox={},count={};
  const toolbar={querySelector:sel=>sel==='[data-select-all]'?checkbox:count};
  const checks=Array.from({length:10},()=>({checked:true}));
  context.syncAnnotationBulk(toolbar,checks.slice(0,1));
  assert.equal(toolbar.hidden,true);
  context.syncAnnotationBulk(toolbar,checks);
  assert.equal(toolbar.hidden,false);
  assert.equal(checkbox.checked,true);
  assert.equal(checkbox.indeterminate,false);
  assert.equal(count.textContent,'已选 10 / 可选 10');
  checks.forEach(input=>input.checked=false);
  context.syncAnnotationBulk(toolbar,checks);
  assert.equal(checkbox.checked,false);
  assert.equal(checkbox.indeterminate,false);
  checks[0].checked=true;
  context.syncAnnotationBulk(toolbar,checks);
  assert.equal(checkbox.indeterminate,true);
  assert.equal(count.textContent,'已选 1 / 可选 10');
});

test('new paragraphs show the full draft text and only offer destinations in the response scope', () => {
  const note='新的一行，保留「原话」。\n再来一行 😀';
  const paragraphs=[{anchor:'out',quote:'另一篇的正文'},{anchor:'later',quote:'下一段'},{anchor:'allowed',quote:'我们的原段'}];
  const card=context.annotationInsertions([{id:'new',note,anchors:['allowed','later']}],paragraphs);
  assert.match(card,/加在哪段原文之后/);
  assert.match(card,/data-insert-include disabled/);
  assert.match(card,/<option value="">选择原文段落<\/option><option value="allowed">1\. 我们的原段<\/option>/);
  assert.match(card,/<option value="later">2\. 下一段<\/option>/);
  assert.ok(card.includes(note));
  assert.doesNotMatch(card,/另一篇的正文|<textarea|data-bulk-ready|data-include\b/);
  const unavailable=context.annotationInsertions([{id:'new',note,anchors:['stale']}],paragraphs);
  assert.match(unavailable,/没有可确认的插入位置/);
  assert.doesNotMatch(unavailable,/<select|data-insert-include/);
  const written=context.annotationInsertions([{id:'done',note,written:true,quote:'已选原段',anchors:['allowed']}],paragraphs);
  assert.match(written,/已写回飞书/);
  assert.match(written,/>已选原段<\/dd>/);
  assert.doesNotMatch(written,/<select|data-insert-include/);
});

test('partial coverage keeps only unrepresented occurrences in the old read-only list', () => {
  const html=context.annotationSummary([],['原稿'],{reason:'部分改稿缺少对应原文。',
    unmatched_notes:['重复文字','重复文字','只可查看'],insertions:[{id:'one',note:'重复文字'}]});
  assert.match(html,/查看未纳入的改稿文字（2）/);
  assert.equal(html.match(/<li>重复文字<\/li>/g).length,1);
  assert.match(html,/<li>只可查看<\/li>/);
  assert.doesNotMatch(context.annotationSummary([],['原稿'],{unmatched_notes:['新文'],insertions:[{note:'新文'}]}),/查看未纳入/);
});

test('opening 10 verified changes with 5 placeable new paragraphs starts both lists unselected', async () => {
  const rows=Array.from({length:10},(_,i)=>({id:'edit'+i,observation:'正文',note:'改文'+i,
    locations:[{anchor:'loc'+i,quote:'原句'+i}],match_kind:'verified',draft_candidate:true}));
  const pending=Array.from({length:5},(_,i)=>({id:'new'+i,note:'新增'+i,order:i,anchors:['p']}));
  const form={isConnected:true,querySelector:()=>null};
  let insertions=pending,body;
  const c=vm.createContext({document:{addEventListener(){}},esc:String,detail:{id:'s',runs:[]},
    requireSaved(){},showModal(_title,html){body=html},$:()=>form,
    async api(){return {rows,paragraphs:[{anchor:'p',quote:'原段'}],draft_coverage:{insertions}}}});
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/feishu-annotations.js'),'utf8'),c);
  await c.openAnnotations('reply',true);
  assert.equal((body.match(/data-insert-include\b/g)||[]).length,5);
  assert.equal((body.match(/data-include\b/g)||[]).length,10);
  assert.doesNotMatch(body,/data-(?:insert-)?include[^>]*checked/);
  assert.match(body,/全选已定位的修改/);
  for(const unavailable of [[],pending.map(item=>({...item,written:true})),pending.map(item=>({...item,anchors:['absent']}))]){
    insertions=unavailable;
    await c.openAnnotations('reply',true);
    assert.equal((body.match(/data-include[^>]*checked/g)||[]).length,10);
  }
});

test('an independent suggestion requires choosing it before confirming a write', async () => {
  const submit={},errorBox={},calls=[];
  let chooseSuggestion;
  const choice={addEventListener:(_event,listener)=>{chooseSuggestion=listener}};
  const form={isConnected:true,querySelector:selector=>selector==='[type=submit]'?submit:selector==='[data-write-error]'?errorBox:selector==='[data-clean-preview]'?choice:null,
    querySelectorAll:()=>[],addEventListener(){},setAttribute(){},removeAttribute(){}};
  const esc=value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
  const suggestion={heading:'建议稿',text:'第一段 <原样预览>\n\n下一段。',mode:'create'};
  const data={suggestion,rows:[],paragraphs:[],revision_id:53,title:'品牌脚本',url:'#'};
  let body,title,action;
  const c=vm.createContext({document:{addEventListener(){}},esc,detail:{id:'s',runs:[]},S:{},
    requireSaved(){},showModal(caption,html,label){title=caption;body=html;action=label;form.onsubmit=null},$:()=>form,closeModal(){},toast(){},refresh(){},render(){},
    async api(route,payload){calls.push([route,payload]);return route.endsWith('preview')?data:{written:1}}});
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/feishu-annotations.js'),'utf8'),c);
  const event={preventDefault(){},stopPropagation(){}};
  for(const [mode,enabled,msg] of [['create',true,'末尾新增建议稿'],['update',true,'更新飞书中已有'],['unchanged',false,'内容相同'],['blocked',false,'原建议稿已被人工编辑']]){
    calls.length=0;suggestion.mode=mode;suggestion.reason='原建议稿已被人工编辑';
    await c.openAnnotations('reply');
    assert.equal(title,'写回飞书');
    assert.match(body,/data-revision-preview aria-pressed="true">修订版/);
    assert.match(body,/data-clean-preview aria-pressed="false">完整建议版/);
    assert.equal(action,'');
    assert.match(body,/暂时无法在原文中标出改动/);
    assert.doesNotMatch(body,/第一段|确认添加建议稿/);
    chooseSuggestion();
    assert.equal(title,'写回飞书');
    assert.match(body,/data-clean-preview aria-pressed="true">完整建议版/);
    assert.doesNotMatch(body,/data-include|<select|加在哪段原文/);
    assert.ok(body.includes('第一段 &lt;原样预览&gt;\n\n下一段。')&&body.includes(msg));
    assert.equal(!!action,enabled);
    assert.deepEqual(calls.map(([route])=>route),['/api/review/annotation-preview']);
    await form.onsubmit?.(event);
    if(enabled){
      assert.equal(calls[1][0],'/api/review/annotation-write');
      assert.deepEqual(JSON.parse(JSON.stringify(calls[1][1])),{script_id:'s',run_id:'reply',revision_id:53,confirmed:true,write_mode:'suggestion'});
    }else assert.equal(calls.length,1);
  }
});

test('sheet draft switches modes without writing, then submits the chosen plan with sheet permission',async()=>{
 const writes=[],controls={},submit={},errors={};
 const form={isConnected:true,querySelector(selector){
   if(selector==='[type=submit]')return submit;
   if(selector==='[data-write-error]')return errors;
   return {addEventListener(_event,fn){controls[selector]=fn}};
 },querySelectorAll:()=>[],setAttribute(){},removeAttribute(){}};
 const data={source_type:'sheet',identity:'user',revision_id:'sheet-fingerprint',url:'#',title:'测试分镜',
   revision:{mode:'ready',count:1,plan_id:'marked',paragraphs:[{label:'C17 · 字幕',parts:[{kind:'delete',text:'旧台词'},{kind:'insert',text:'新台词'}]}]},
   suggestion:{mode:'create',plan_id:'clean',heading:'完整分镜',notice:'将新增工作表',table:{fields:[['标题','试稿']],headers:['镜头','字幕'],rows:[['1','台词<样例>']]}}};
 const S={feishu:{write_authorized:true,sheet_write_authorized:false}};
 let body,action;
 const c=vm.createContext({document:{addEventListener(){}},esc:value=>String(value).replaceAll('<','&lt;').replaceAll('>','&gt;'),detail:{id:'s',runs:[]},S,
   requireSaved(){},button:(label,_action,_css,attr)=>attr+label,showModal(_title,html,cta){body=html;action=cta;form.onsubmit=null},$:()=>form,closeModal(){},toast(){},refresh(){},render(){},
   async api(route,payload){if(route.endsWith('preview'))return data;writes.push(payload);return {written:1}}});
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/feishu-annotations.js'),'utf8'),c);
 await c.openAnnotations('r');
 const submitEvent={preventDefault(){},stopPropagation(){}};
 assert.equal(action,'在原表标出修订');
 assert.match(body,/C17 · 字幕/);
 assert.match(body,/<del>旧台词<\/del>/);
 controls['[data-clean-preview]']();
 assert.equal(action,'将完整建议版写入原表');
 assert.match(body,/<td>台词&lt;样例&gt;<\/td>/);
 assert.doesNotMatch(body,/<del>|更多方式/);
 await form.onsubmit(submitEvent);
 assert.equal(writes.length,0);
 assert.match(errors.innerHTML,/data-scope="sheet".*授权飞书表格编辑/);
 S.feishu={write_authorized:false,sheet_write_authorized:true};
 await form.onsubmit(submitEvent);
 assert.deepEqual(JSON.parse(JSON.stringify(writes[0])),{script_id:'s',run_id:'r',revision_id:'sheet-fingerprint',confirmed:true,write_mode:'suggestion',plan_id:'clean'});
 controls['[data-revision-preview]']();
 await form.onsubmit(submitEvent);
 assert.equal(writes[1].plan_id,'marked');assert.equal(writes[1].write_mode,'revision');
});

test('revision preview shows the exact sentence and only submits its frozen plan on confirmation',async()=>{
 const events=[],submit={},error={};
 const form={isConnected:true,querySelector:s=>s==='[type=submit]'?submit:s==='[data-write-error]'?error:null,
   querySelectorAll:()=>[],setAttribute(){},removeAttribute(){}};
 const revision={mode:'ready',count:1,plan_id:'plan-123',notice:'原有备选标题均保留。',paragraphs:[{parts:[
   {kind:'keep',text:'今天'},{kind:'insert',text:'天气正好，'},{kind:'keep',text:'真的很开心啊'}
 ]},{parts:[{kind:'delete',text:'<旧词>'},{kind:'insert',text:'新词'}]},{label:'恢复原文，移除上次标记',parts:[{kind:'keep',text:'原句'}]}]};
 const data={title:'春日笔记',url:'#',revision_id:10,rows:[{}],paragraphs:[{}],revision,
   suggestion:{mode:'create',heading:'建议稿',text:'不应在主预览显示的完整稿'}};
 let body,action;
 const ctx=vm.createContext({document:{addEventListener(){}},esc:t=>String(t).replaceAll('<','&lt;').replaceAll('>','&gt;'),detail:{id:'doc',runs:[],review_workflow:{writeback_modes:{run:['suggestion']}}},S:{},
   requireSaved(){},showModal(_title,html,label){body=html;action=label;form.onsubmit=null},$:()=>form,closeModal(){},toast(){},refresh(){},render(){},
   async api(path,input){events.push({path,input});return path.endsWith('preview')?data:{written:1}}});
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/feishu-annotations.js'),'utf8'),ctx);
 await ctx.openAnnotations('run');
 assert.match(body,/今天<ins>（天气正好，）<\/ins>真的很开心啊/);
 assert.match(body,/<del>&lt;旧词&gt;<\/del><ins>（新词）<\/ins>/);
 assert.match(body,/恢复原文，移除上次标记<\/small>原句/);
 assert.match(body,/原有备选标题均保留/);
 assert.doesNotMatch(body,/data-include|<select|不应在主预览显示/);
 assert.equal(action,'确认修订飞书原文');
 assert.equal(events.length,1);
 await form.onsubmit({preventDefault(){},stopPropagation(){}});
 assert.deepEqual(JSON.parse(JSON.stringify(events[1].input)),{script_id:'doc',run_id:'run',revision_id:10,confirmed:true,write_mode:'revision',plan_id:'plan-123'});
 revision.mode='unchanged';await ctx.openAnnotations('run');assert.equal(action,'');
 revision.mode='blocked';revision.reason='无法可靠定位两段之间的图片。';
 await ctx.openAnnotations('run');assert.match(body,/无法可靠定位/);assert.match(body,/data-clean-preview/);assert.equal(action,'');
 delete data.suggestion;await ctx.openAnnotations('run');assert.match(body,/无法可靠定位/);assert.doesNotMatch(body,/data-clean-preview|整理最终稿/);assert.equal(action,'');
});
