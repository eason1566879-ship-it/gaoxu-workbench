const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const c=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/manuscript-fields.js'),'utf8'),c);
const project=(p,title='稿件.docx')=>JSON.parse(JSON.stringify(c.noteDocumentProjection(p,title)));
const compose=(p,fields,title='稿件.docx')=>JSON.parse(JSON.stringify(c.noteComposeDocument(p,title,fields)));
const raw='合作产品：迪巧小粉条\r\n达人昵称：多喝美式\r\n\r\n标题：天天上班熬到浑身酸，终于找到适合我们的液体钙！\r\n\r\n文案：\r\n不知道有没有跟我一样\r\n挖到一款喝着像果汁的补钙小粉条🍎\r\n\r\n\u00a0#迪巧小粉条K2液体钙#迪巧小粉条\u00a0#女性液体钙 #女性\r\n\r\n图片（包括压字也给到）：\r\n';
const pkg=()=>({publish_title:'稿件.docx',body:raw,tags:[],asset_ids:['image1'],source:{kind:'file',name:'稿件.docx'},cover_text:'',content_type:'image'});
test('real Word layout projects title, four adjacent hashtags, body and metadata',()=>{
 const p=project(pkg());
 assert.equal(p.title,'天天上班熬到浑身酸，终于找到适合我们的液体钙！');
 assert.deepEqual(p.tags,['迪巧小粉条K2液体钙','迪巧小粉条','女性液体钙','女性']);
 assert.equal(p.body,'不知道有没有跟我一样\r\n挖到一款喝着像果汁的补钙小粉条🍎');
 assert.equal(p.metadata,'合作产品：迪巧小粉条\r\n达人昵称：多喝美式');
 assert.equal(p.structured,true);
 const saved=compose(pkg(),p);
 assert.equal(saved.body,raw);assert.equal(saved.publish_title,p.title);assert.deepEqual(saved.tags,p.tags);assert.deepEqual(saved.asset_ids,['image1']);
});
test('edits round-trip without duplicate title, tags or metadata and retain the image marker',()=>{
 const p=project(pkg()),fields={...p,title:'新的发布标题',tags:['新话题','日常'],body:p.body+'\r\n新增一句',metadata:p.metadata+'\r\n初稿日期：11.06'};
 const saved=compose(pkg(),fields),again=project(saved);
 for(const key of ['title','tags','body','metadata'])assert.deepEqual(again[key],fields[key]);
 assert.equal((saved.body.match(/标题：/g)||[]).length,1);assert.equal((saved.body.match(/#新话题/g)||[]).length,1);
 assert.match(saved.body,/图片（包括压字也给到）：/);assert.doesNotMatch(saved.body,/#女性|天天上班熬/);
 assert.equal(compose(saved,again).body,saved.body);
});
test('clearing identified title and tags does not infer them again',()=>{
 const p=project(pkg()),saved=compose(pkg(),{...p,title:'',tags:[]});
 assert.equal(saved.publish_title,'');assert.deepEqual(saved.tags,[]);
 const again=project(saved);assert.equal(again.title,'');assert.deepEqual(again.tags,[]);assert.equal(again.body,p.body);
});
test('explicit separate fields win and no edits preserve every source character',()=>{
 const p={...pkg(),publish_title:'人工确认的独立标题',tags:['已确认']},view=project(p),saved=compose(p,view);
 assert.equal(view.title,p.publish_title);assert.deepEqual(view.tags,p.tags);assert.equal(saved.body,raw);
});
test('next-line title is read and blank lines do not turn a body marker into a title',()=>{
 const p={body:'标题：\n\n真正标题\n\n正文：\n正文原句\n\n#话题',publish_title:'稿件.docx',tags:[]};
 assert.equal(project(p).title,'真正标题');assert.equal(project(p).body,'正文原句');
 const cleared=compose(p,{...project(p),title:''});assert.equal(project(cleared).title,'');assert.match(cleared.body,/正文原句/);
 const empty={body:'标题：\n\n正文：\n正文原句',publish_title:'',tags:[]};assert.equal(project(empty).title,'');
});
test('ambiguous title candidates are not guessed or removed',()=>{
 const p={body:'标题：方案一\n标题：方案二\n文案：\n原稿\n#标签',publish_title:'稿件.docx',tags:[]};
 const view=project(p);assert.equal(view.title,'');assert.equal(view.body,p.body);assert.equal(view.structured,false);
 assert.equal(compose(p,view).body,p.body);
});
test('an image heading followed by actual text remains editable as manuscript information',()=>{
 const p={body:'标题：测试\n文案：\n正文\n图片（包括压字也给到）：\n第一张写这些字',tags:[],publish_title:''};
 assert.match(project(p).metadata,/第一张写这些字/);assert.equal(compose(p,project(p)).body,p.body);
});
test('unstructured prose is not split and a field edit synchronizes only the explicit source title',()=>{
 const p={body:'标题：原标题\n一段自由格式正文，有 #自然表达 但不是标签行。\n最后一句',tags:[],publish_title:'稿件.docx'};
 const view=project(p);assert.equal(view.structured,false);assert.equal(view.body,p.body);assert.deepEqual(view.tags,[]);
 const saved=compose(p,{...view,title:'改后标题',body:view.body.replace('最后一句','修改后的最后一句')});
 assert.match(saved.body,/标题：改后标题/);assert.match(saved.body,/修改后的最后一句/);assert.doesNotMatch(saved.body,/标题：原标题/);
});
test('spreadsheets bypass prose parsing and retain table data',()=>{
 const p={...pkg(),sheets:[{name:'Sheet1',rows:[['标题','单元格标题']]}]};
 const view=project(p);assert.equal(view.structured,false);assert.equal(view.body,raw);assert.equal(view.title,'稿件.docx');
 assert.deepEqual(compose(p,view),p);
});
test('tag input accepts hash, Chinese punctuation, NBSP and deduplicates while preserving internal spaces',()=>{
 assert.deepEqual(Array.from(c.noteParseTags('#甲#乙，甲\u00a0＃丙\n丁 戊')),['甲','乙','丙','丁 戊']);
});
test('empty body can be edited again without invalid ranges or lost image markers',()=>{
 const blank=compose(pkg(),{...project(pkg()),body:''});
 assert.equal(project(blank).body,'');
 const restored=compose(blank,{...project(blank),body:'重新填写正文'});
 assert.equal(project(restored).body,'重新填写正文');assert.match(restored.body,/图片（包括压字也给到）：/);
});
test('an explicit tag array keeps internal whitespace',()=>{
 const p={...pkg(),tags:['春日 穿搭','tag two']};assert.deepEqual(project(p).tags,p.tags);
 assert.deepEqual(compose(p,project(p)).tags,p.tags);
 assert.deepEqual(Array.from(c.noteParseTags(project(p).tags.map(t=>'#'+t).join(' '))),p.tags);
});
test('an empty title does not borrow the next metadata field',()=>{
 const p={body:'标题：\n达人昵称：测试作者\n文案：\n正文',publish_title:'稿件.docx',tags:[]};
 assert.equal(project(p).title,'');assert.match(project(p).metadata,/达人昵称：测试作者/);
});
test('adding body and tags to an empty labeled manuscript preserves their order',()=>{
 const p={body:'标题：\n文案：\n\n图片：\n',publish_title:'',tags:[]};
 const saved=compose(p,{...project(p),title:'新标题',body:'新正文',tags:['新标签']});
 assert.equal(project(saved).body,'新正文');assert.deepEqual(project(saved).tags,['新标签']);assert.equal(project(saved).title,'新标题');
});
test('editing retained image notes does not drop either metadata section',()=>{
 const p={body:'作者：某某\n标题：测试\n文案：\n正文\n#话题\n图片：\n图一补充文字',publish_title:'',tags:[]};
 const v=project(p),saved=compose(p,{...v,metadata:v.metadata.replace('图一补充文字','图一修改文字')});
 assert.match(saved.body,/作者：某某/);assert.match(saved.body,/图一修改文字/);assert.doesNotMatch(saved.body,/图一补充文字/);
 assert.equal(project(saved).body,'正文');assert.equal((saved.body.match(/图一修改文字/g)||[]).length,1);
});
test('an explicit title mentioning a filename is never treated as the imported filename',()=>{
 const p={body:'标题：Source title\n文案：\nSource body',publish_title:'How to write AGENTS.md',tags:[],source:{name:'manuscript.docx'}};
 const view=project(p,'manuscript.docx');assert.equal(view.title,'How to write AGENTS.md');
 assert.equal(compose(p,view,'manuscript.docx').publish_title,p.publish_title);
});
test('a normal title shared with the task name is preserved even without a source title',()=>{
 const p={body:'文案：\n正文',publish_title:'真实发布标题',tags:[],source:{name:'manuscript.docx'}};
 assert.equal(project(p,'真实发布标题').title,'真实发布标题');
 const labeled={...p,body:'标题：原稿标题\n文案：\n正文'};assert.equal(project(labeled,'真实发布标题').title,'真实发布标题');
});
