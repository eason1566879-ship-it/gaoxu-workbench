'use strict';
// A lossless view over the imported text. Nothing is written until the user saves.
function noteParseTags(value){
 if(Array.isArray(value))return [...new Set(value.map(text=>String(text).trim().replace(/^[#＃]+/,'')).filter(Boolean))];
 return [...new Set(String(value||'').split(/[#＃,，、;；\r\n]+/u).map(text=>text.trim()).filter(Boolean))];
}
function noteTextLines(text){
 const lines=[];let start=0;
 for(const part of text.matchAll(/[^\r\n]*(?:\r\n|\r|\n|$)/g)){
  if(!part[0])continue;
  const value=part[0].replace(/[\r\n]+$/,'');
  lines.push({start,end:start+value.length,fullEnd:start+part[0].length,text:value});start+=part[0].length;
 }
 return lines;
}
function noteTrimSpan(text,start,end){
 const value=text.slice(start,end),leading=value.length-value.trimStart().length;
 if(!value.trim())return {start,end:start};
 return {start:start+leading,end:Math.max(start+leading,start+value.trimEnd().length)};
}
function noteDocumentMap(raw){
 const lines=noteTextLines(raw),titles=[];
 const label=/^[\t \u00a0]*(?:发布标题|笔记标题|标题)[\t \u00a0]*[:：][\t \u00a0]*/;
 const section=/^[\t \u00a0]*(?:正文(?:\s*\/\s*视频脚本)?|文案)[\t \u00a0]*[:：][\t \u00a0]*/;
 const reserved=/^(?:正文|文案|标题|发布标题|笔记标题|话题|话题标签|标签|封面|图片|视频|口播|字幕|合作产品|达人|主页链接|初稿日期|发布日期|卖点|细分场景)[^:：]*[:：]/;
 lines.forEach((line,index)=>{
  const match=line.text.match(label);if(!match)return;
  let valueLine=line,start=line.start+match[0].length;
  if(!line.text.slice(match[0].length).trim()){
   let next=index+1;while(next<lines.length&&!lines[next].text.trim())next++;
   if(next<lines.length&&!reserved.test(lines[next].text.trim())&&!/^[#＃]/.test(lines[next].text.trim())){valueLine=lines[next];start=valueLine.start}
  }
  const span=noteTrimSpan(raw,start,valueLine.end);
  titles.push({...span,fullStart:line.start,fullEnd:valueLine.fullEnd,value:raw.slice(span.start,span.end)});
 });
 const bodies=lines.map(line=>{const match=line.text.match(section);return match?{...line,valueStart:line.start+match[0].length}:null}).filter(Boolean);
 let cursor=lines.length-1;while(cursor>=0&&!lines[cursor].text.trim())cursor--;
 let imageStart=raw.length;
 const imageLines=lines.map((line,index)=>({line,index})).filter(({line})=>line.start>(bodies[0]?.valueStart??-1)&&/^图片(?:[（(][^）)]*[）)])?\s*[:：]?\s*$/.test(line.text.trim()));
 if(imageLines.length===1){imageStart=imageLines[0].line.start;cursor=imageLines[0].index-1}
 const tagLines=[];
 while(cursor>=0){
  const line=lines[cursor],value=line.text.trim();
  if(!value){cursor--;continue}
  const tagged=value.match(/^(?:话题标签|话题|标签)\s*[:：]\s*(.*)$/);
  const onlyHashes=/^(?:[#＃][^\s#＃][^#＃]*)+$/u.test(value);
  if((tagged&&tagged[1])||onlyHashes){tagLines.unshift({...line,tags:noteParseTags(tagged?tagged[1]:value)});cursor--;continue}
  if(tagLines.length&&/^(?:话题标签|话题|标签)\s*[:：]\s*$/.test(value)){tagLines.unshift({...line,tags:[]});cursor--;continue}
  break;
 }
 const title=titles.length===1?titles[0]:null;
 const structured=bodies.length===1&&titles.length<=1&&(!title||title.fullEnd<=bodies[0].start);
 const bodyMarker=structured?bodies[0]:null;
 const bodyEnd=tagLines.length?tagLines[0].start:imageStart;
 const bodySpan=structured&&bodyEnd>=bodyMarker.valueStart?noteTrimSpan(raw,bodyMarker.valueStart,bodyEnd):null;
 const metadataSpans=bodySpan?(title?[{start:0,end:title.fullStart},{start:title.fullEnd,end:bodyMarker.start}]:[{start:0,end:bodyMarker.start}]):[];
 // A picture section with real notes remains editable as manuscript information.
 if(bodySpan&&imageLines.length===1&&raw.slice(imageLines[0].line.fullEnd).trim())metadataSpans.push({start:imageStart,end:raw.length});
 return {title,titles,tagLines,bodySpan,bodyMarker,metadataSpans,newline:raw.includes('\r\n')?'\r\n':'\n'};
}
function noteDocumentProjection(packageValue,taskTitle=''){
 const p=packageValue||{},raw=String(p.body||''),storedTitle=String(p.publish_title||''),storedTags=noteParseTags(p.tags);
 if(p.sheets?.length)return {title:storedTitle,tags:storedTags,body:raw,metadata:'',structured:false};
 const map=noteDocumentMap(raw),trimmedTitle=storedTitle.trim();
 // A real publishing title may mention a file, or equal a human task name.
 // Only a matching imported filename is evidence of the old filename fallback.
 const filenamePlaceholder=/\.(?:docx?|xlsx?|csv|txt|md)$/i.test(trimmedTitle)&&[String(taskTitle).trim(),String(p.source?.name||'').trim()].includes(trimmedTitle);
 const fallback=!trimmedTitle||filenamePlaceholder;
 const title=fallback?(map.title?.value||''):storedTitle;
 return {title,tags:storedTags.length?storedTags:noteParseTags(map.tagLines.flatMap(line=>line.tags)),body:map.bodySpan?raw.slice(map.bodySpan.start,map.bodySpan.end):raw,metadata:map.metadataSpans.map(span=>raw.slice(span.start,span.end)).join('').trim(),structured:!!map.bodySpan};
}
function noteReplaceSpans(text,edits){
 // At a shared boundary, replace the following range before applying an insertion.
 for(const edit of edits.sort((a,b)=>b.start-a.start||b.end-a.end||(b.priority||0)-(a.priority||0)))text=text.slice(0,edit.start)+edit.value+text.slice(edit.end);
 return text;
}
function noteComposeDocument(packageValue,taskTitle='',fields={}){
 const p=packageValue||{},base=noteDocumentProjection(p,taskTitle),title=String(fields.title??base.title),tags=noteParseTags(fields.tags??base.tags),body=String(fields.body??base.body),metadata=String(fields.metadata??base.metadata);
 if(p.sheets?.length)return {...p,publish_title:title,tags,body};
 let raw=String(p.body||''),map=noteDocumentMap(raw);const edits=[];
 const titleChanged=title!==base.title,tagsChanged=JSON.stringify(tags)!==JSON.stringify(base.tags);
 if(map.bodySpan){
  if(body!==base.body)edits.push({...map.bodySpan,value:body});
  if(metadata!==base.metadata){
   map.metadataSpans.forEach((span,index)=>edits.push({...span,value:index===0&&metadata?metadata+map.newline+map.newline:''}));
  }
 }else if(body!==base.body){raw=body;map=noteDocumentMap(raw)}
 if(titleChanged&&map.title){
  edits.push(title?{start:map.title.start,end:map.title.end,value:title}:{start:map.title.fullStart,end:map.title.fullEnd,value:''});
 }else if(titleChanged&&title&&map.bodyMarker){edits.push({start:map.bodyMarker.start,end:map.bodyMarker.start,value:'标题：'+title+map.newline+map.newline})}
 if(tagsChanged&&map.tagLines.length){
  map.tagLines.forEach((line,index)=>edits.push({start:line.start,end:line.fullEnd,value:index===0&&tags.length?tags.map(tag=>'#'+tag).join(' ')+(line.fullEnd>line.end?map.newline:''):''}));
 }else if(tagsChanged&&tags.length&&map.bodySpan){edits.push({start:map.bodySpan.end,end:map.bodySpan.end,priority:1,value:map.newline+map.newline+tags.map(tag=>'#'+tag).join(' ')})}
 return {...p,publish_title:title,tags,body:noteReplaceSpans(raw,edits)};
}
