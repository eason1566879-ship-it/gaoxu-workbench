const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

function setup(mode='table'){
 const context=vm.createContext({
  reviewState:{sheetView:mode},document:{addEventListener(){}},
  esc:value=>String(value??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),
  button:(label,action,cls,extra)=>'<button data-action="'+action+'" '+extra+'>'+label+'</button>'
 });
 const src=fs.readFileSync('static/review-ui.js','utf8');
 vm.runInContext(src.slice(src.indexOf('function reviewColumn('),src.indexOf('// End spreadsheet reading view.')),context);
 return context;
}

test('opens value-only scripts as grids with useful column widths and original addresses',()=>{
 const c=setup(),rows=Array.from({length:199},()=>Array(20).fill(''));
 rows[0][0]='短视频';rows[1][0]='产品';rows[1][1]='杯子';
 rows[14][0]='广告脚本';rows[15].splice(0,5,'景别','画面内容','字幕内容','时长','画面参考');
 rows[16][2]='<script>字幕';rows[17][2]='第二句';
 const s={rows,name:'脚本',start_col:2,start_row:3},before=JSON.stringify(s);
 const html=c.reviewSheetView(s);
 assert.match(html,/data-view="table" aria-pressed="true"/);
 assert.match(html,/B3:F20/);assert.match(html,/data-cell="D19"/);
 assert.match(html,/colspan="5"/);assert.match(html,/<col width="340">/);
 assert.match(html,/2 个镜头/);assert.match(html,/&lt;script>字幕/);assert.doesNotMatch(html,/<script>|data-cell="G20"|data-cell="B21"/);
 assert.equal(JSON.stringify(s),before);
 const edit=c.reviewSheetView(s,1,true);
 assert.match(edit,/data-sheet="1" data-row="198" data-col="19"/);assert.doesNotMatch(edit,/colspan=/);
 assert.match(c.reviewTable(s,0,false,'H23'),/data-cell="H23"/);
});

test('formats faithful source merges, sizes and rich runs without hiding occupied cells',()=>{
 const c=setup(),sheet={
  start_row:4,start_col:3,rows:[['片名','',''],['口播','画面','时间'],['前后','<说明>','10s']],
  layout:{merges:[[0,0,1,3],[1,0,1,2]],widths:{1:231},heights:{2:85},cells:{
   '0,0':{bg:'#123456',color:'#ffffff',bold:true,align:'center'},
   '2,0':{runs:[{text:'前'},{text:'后',color:'#ff0000',strike:true}]},
   '2,1':{bg:'invalid',runs:[{text:'stale'}]}
  }}
 };
 const html=c.reviewTable(sheet);
 assert.equal((html.match(/colspan="/g)||[]).length,1);
 assert.match(html,/data-cell="C4"[^>]*colspan="3"[^>]*data-bg="#123456"[^>]*data-fg="#ffffff"[^>]*data-bold[^>]*data-align="center"/);
 assert.match(html,/<col width="231">/);assert.match(html,/<tr height="85">/);
 assert.match(html,/data-fg="#ff0000" data-strike>后/);
 assert.match(html,/data-cell="D5"/);assert.match(html,/&lt;说明>/);assert.doesNotMatch(html,/stale|invalid/);
});

test('reading pairs picture and speech, keeps source row numbers and secondary fields, and skips blank rows',()=>{
 const c=setup('reading');
 const s={name:'脚本',start_row:5,start_col:2,rows:[
  ['产品','杯子','','',''],['景别','口播（同期声）','画面内容','时长',''],
  ['近景','一段长口播\n保留换行','拿起杯子','3s','额外说明'],['','','','',''],['','第二段','','','']
 ]};
 const html=c.reviewSheetView(s);
 assert.match(html,/基本资料/);assert.match(html,/镜头 01[\s\S]*近景[\s\S]*3s[\s\S]*第 7 行<\/small><\/header>/);
 assert.match(html,/class="shot-main"[\s\S]*拿起杯子[\s\S]*data-cell="C7">一段长口播\n保留换行/);
 assert.match(html,/class="shot-aside"[\s\S]*F 列[\s\S]*额外说明/);
 assert.equal((html.match(/class="sheet-reading-segment"/g)||[]).length,2);
 assert.match(html,/第 9 行/);
});

test('plain sheets stay in grid view even when a sentence happens to mention shot terms',()=>{
 const c=setup('reading');
 const html=c.reviewSheetView({rows:[['这段口播需要保留达人表达','这段画面内容仅用于说明'],['正文','正文']]});
 assert.match(html,/<table class="sheet-grid"/);assert.doesNotMatch(html,/data-view=|sheet-reading-segment/);
});
