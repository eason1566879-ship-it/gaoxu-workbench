const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../static/review-drafts.js'),'utf8');

function session(values=new Map(),workspace='one'){
 const images=new Map();
 const context={
  S:{data_path:workspace},reviewState:{drafts:{}},reviewImagesFor:id=>images.get(id)||[],
  reviewImageDrafts:images,crypto:require('node:crypto').webcrypto,URL,detail:null,
  navigator:{locks:{request:async(_key,options,callback)=>callback({})}},
  sessionStorage:{
   getItem:key=>values.get(key)||null,
   setItem:(key,value)=>values.set(key,value),
   removeItem:key=>values.delete(key)
  },
  document:{getElementById:()=>null,addEventListener(){}},
  indexedDB:{open(){throw new Error('storage unavailable')}}
 };
 vm.runInNewContext(source+'\nthis.storage=reviewDraftStorage;',context);
 return context;
}

test('text drafts survive reload, stay scoped to manuscript and workspace, and clear on send',async()=>{
 const values=new Map(),first=session(values);
 first.reviewState.drafts.a='甲的意见';
 first.reviewState.drafts.b='乙的意见';
 first.storage.save('a');first.storage.save('b');
 const reloaded=session(values);
 await reloaded.storage.load('a');
 assert.equal(reloaded.reviewState.drafts.a,'甲的意见');
 assert.equal(reloaded.reviewState.drafts.b,undefined);
 const other=session(values,'two');await other.storage.load('a');
 assert.equal(other.reviewState.drafts.a,undefined);
 reloaded.reviewState.drafts.a='';reloaded.storage.save('a');
 const again=session(values);await again.storage.load('a');await again.storage.load('b');
 assert.equal(again.reviewState.drafts.a,undefined);
 assert.equal(again.reviewState.drafts.b,'乙的意见');
});

test('an image-only draft protects unload while pending or unwritable, clearing it releases the guard',async()=>{
 const app=session();
 app.reviewImageDrafts.set('a',[{key:'image',name:'截图',file:new Blob(['test'])}]);
 app.storage.save('a',true);
 assert.equal(app.storage.unsafe(),true);
 await new Promise(resolve=>setImmediate(resolve));
 assert.match(app.storage.status('a'),/未能完整保存/);
 assert.equal(app.reviewImagesFor('a').length,1);
 app.reviewImageDrafts.delete('a');app.storage.save('a',true);
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(app.storage.unsafe(),false);
});

test('failure to remove the last stored draft is visible until the deletion succeeds',()=>{
 const app=session();
 app.reviewState.drafts.a='原要求';app.storage.save('a');
 const remove=app.sessionStorage.removeItem;
 app.sessionStorage.removeItem=()=>{throw new Error('write blocked')};
 app.reviewState.drafts.a='';app.storage.save('a');
 assert.equal(app.storage.unsafe(),true);
 app.sessionStorage.removeItem=remove;app.storage.save('a');
 assert.equal(app.storage.unsafe(),false);
});

test('a failed screenshot append keeps the last committed set, and a late success cannot resurrect a cleared draft',async()=>{
 const values=new Map(),records=new Map(),pending=[];
 const db={
  transaction(){
   const tx={objectStore:()=>({
    put(row){
     pending.push(success=>{
      if(success){records.set(row.key,row);tx.oncomplete()}
      else{tx.error=new Error('QuotaExceeded');tx.onabort()}
     });
     return {};
    },
    delete(id){records.delete(id);setImmediate(()=>tx.oncomplete());return {}},
    get(id){setImmediate(()=>tx.oncomplete());return {result:records.get(id)}},
    index(){return {getAllKeys(){setImmediate(()=>tx.oncomplete());return {result:[]}}}}
   })};
   return tx;
  }
 };
 const open=()=>{const request={result:db};setImmediate(()=>request.onsuccess());return request};
 const tick=()=>new Promise(resolve=>setImmediate(resolve));
 const waitForPut=async()=>{
  for(let i=0;i<50&&!pending.length;i++)await tick();
  assert.ok(pending.length,'an attachment write was scheduled');
  return pending.shift();
 };
 const app=session(values);
 app.indexedDB.open=open;
 app.URL={createObjectURL:()=> 'blob:preview',revokeObjectURL(){}};
 const a={key:'a',name:'A.png',file:new Blob(['A'])}, b={key:'b',name:'B.png',file:new Blob(['B'])};
 app.reviewState.drafts.s='初稿';
 app.reviewImageDrafts.set('s',[a]);app.storage.save('s',true);
 (await waitForPut())(true);await tick();
 const key=[...values.keys()][0],first=JSON.parse(values.get(key)).imageSet;
 assert.ok(first);
 app.reviewImageDrafts.set('s',[a,b]);app.storage.save('s',true);
 app.reviewState.drafts.s='保存期间输入';app.storage.save('s');
 const fail=await waitForPut();assert.equal(JSON.parse(values.get(key)).imageSet,first);
 fail(false);await tick();
 assert.equal(JSON.parse(values.get(key)).imageSet,first);
 assert.equal(records.get(first).images.length,1);
 const reloaded=session(values);reloaded.indexedDB.open=open;reloaded.URL=app.URL;
 await reloaded.storage.load('s');
 assert.equal(reloaded.reviewState.drafts.s,'保存期间输入');
 assert.equal(reloaded.reviewImagesFor('s')[0].name,'A.png');
 app.storage.save('s',true);
 const finishLate=await waitForPut();
 app.reviewState.drafts.s='';app.reviewImageDrafts.delete('s');app.storage.save('s',true);
 finishLate(true);await tick();await tick();
 assert.equal(values.has(key),false);
 assert.equal(app.storage.unsafe(),false);
});
