'use strict';

// Session metadata isolates tabs. Screenshot sets are immutable so duplicating a
// tab cannot let one window's edits or successful send change the other's draft.
const reviewDraftStorage=(()=>{
 const loaded=new Set(),loads=new Map(),writes=new Map();
 const imageErrors=new Set(),metadataErrors=new Set(),leases=new Map();
 const cacheLifetime=7*24*60*60*1000;
 let database,lastSweep=0;
 const scope=id=>JSON.stringify([S.data_path,id]);
 const metadata=key=>'workbench.review.draft.'+key;
 const lockName=id=>'workbench.review.images.'+id;
 function openDatabase(){
  if(!database)database=new Promise((resolve,reject)=>{
   const request=indexedDB.open('workbench-review-drafts',2);
   request.onupgradeneeded=event=>{
    const store=event.oldVersion===0?request.result.createObjectStore('images',{keyPath:'key'}):request.transaction.objectStore('images');
    if(!store.indexNames.contains('script'))store.createIndex('script','scope');
    store.createIndex('saved','saved');
    if(event.oldVersion===1){
     const cursor=store.openCursor();
     cursor.onsuccess=()=>{const row=cursor.result;if(row){row.update({...row.value,saved:Date.now()});row.continue()}};
    }
   };
   request.onsuccess=()=>{
    const db=request.result;
    db.onversionchange=()=>{db.close();database=null};
    resolve(db);
   };
   request.onerror=()=>reject(request.error);
  }).catch(error=>{database=null;throw error});
  return database;
 }
 async function imagesTransaction(mode,operation){
  const db=await openDatabase();
  return new Promise((resolve,reject)=>{
   const tx=db.transaction('images',mode),request=operation(tx.objectStore('images'));
   tx.oncomplete=()=>resolve(request?.result);
   tx.onabort=()=>reject(tx.error||new Error('截图草稿保存未完成'));
  });
 }
 function hold(id){
  if(!id||leases.has(id)||!navigator.locks)return;
  let release;
  const lifetime=new Promise(resolve=>{release=resolve});
  const done=navigator.locks.request(lockName(id),{mode:'shared'},()=>lifetime).catch(()=>{});
  leases.set(id,{release,done});
 }
 async function retire(id){
  if(!id)return;
  const lease=leases.get(id);
  if(lease){leases.delete(id);lease.release();await lease.done}
  // A duplicated tab may still be reading this snapshot. Its shared lease
  // prevents deletion, including by the expiry sweep in another open tab.
  if(!navigator.locks)return;
  await navigator.locks.request(lockName(id),{ifAvailable:true},lock=>
   lock?imagesTransaction('readwrite',store=>store.delete(id)):undefined);
 }
 async function sweep(){
  if(!navigator.locks||Date.now()-lastSweep<24*60*60*1000)return;
  lastSweep=Date.now();
  const ids=await imagesTransaction('readonly',store=>store.index('saved').getAllKeys(IDBKeyRange.upperBound(Date.now()-cacheLifetime)));
  for(const id of ids)if(!leases.has(id))await retire(id);
 }
 function status(id){
  const key=scope(id);
  if(imageErrors.has(key)||metadataErrors.has(key))return '草稿未能完整保存，请保留原图和文字后再离开。';
  if(writes.has(key))return '正在保存截图草稿…';
  return reviewState.drafts[id]||reviewImagesFor(id).length?'草稿已保存在本标签页':'';
 }
 function paint(id){
  const label=document.getElementById('review-draft-status');
  if(label&&detail?.id===id&&label.textContent!==status(id))label.textContent=status(id);
 }
 function writeMetadata(key,text,imageSet){
  if(text||imageSet)sessionStorage.setItem(metadata(key),JSON.stringify({text,imageSet}));
  else sessionStorage.removeItem(metadata(key));
 }
 function save(id,imagesChanged=false){
  const key=scope(id),text=reviewState.drafts[id]||'',images=reviewImagesFor(id);
  const replace=imagesChanged||imageErrors.has(key)||metadataErrors.has(key);
  let previous;
  // Cancel the older intent even when writing the new text fails. Its callback
  // must never restore an attachment the user has just removed or sent.
  if(replace||!images.length)writes.delete(key);
  try{
   previous=JSON.parse(sessionStorage.getItem(metadata(key))||'{}').imageSet||null;
   writeMetadata(key,text,images.length?previous:null);
   metadataErrors.delete(key);
  }catch{metadataErrors.add(key);paint(id);return}
  if(!images.length){
   imageErrors.delete(key);
   retire(previous).catch(()=>{});
   paint(id);return;
  }
  if(!replace&&(previous||writes.has(key))){paint(id);return}
  if(!navigator.locks){imageErrors.add(key);paint(id);return}
  const imageSet=crypto.randomUUID();
  const snapshot=images.map(({key,id,name,file})=>({key,id,name,file}));
  hold(imageSet);
  imageErrors.delete(key);
  writes.set(key,imageSet);
  const write=imagesTransaction('readwrite',store=>store.put({key:imageSet,scope:key,saved:Date.now(),images:snapshot}));
  write.then(()=>{
   if(writes.get(key)!==imageSet){retire(imageSet).catch(()=>{});return}
   writes.delete(key);
   try{
    // Commit only a durable snapshot. Include text typed while saving.
    writeMetadata(key,reviewState.drafts[id]||'',imageSet);
    metadataErrors.delete(key);imageErrors.delete(key);
    retire(previous).catch(()=>{});
   }catch{
    metadataErrors.add(key);retire(imageSet).catch(()=>{});
   }
   paint(id);
  },()=>{
   if(writes.get(key)===imageSet){writes.delete(key);imageErrors.add(key);paint(id)}
   retire(imageSet).catch(()=>{});
  });
  paint(id);
 }
 async function load(id){
  const key=scope(id);
  if(loaded.has(key))return;
  if(loads.has(key))return loads.get(key);
  const work=(async()=>{
   try{
    let raw;
    try{raw=sessionStorage.getItem(metadata(key))}catch{return}
    if(!raw)return;
    const {text,imageSet}=JSON.parse(raw);
    reviewState.drafts[id]=text||'';
    if(imageSet){
     hold(imageSet);
     const record=await imagesTransaction('readonly',store=>store.get(imageSet));
     if(!record||record.scope!==key)throw new Error('截图草稿未找到');
     reviewImageDrafts.set(id,record.images.map(image=>({...image,preview:image.file?URL.createObjectURL(image.file):null})));
    }
   }catch{imageErrors.add(key)}
  })();
  loads.set(key,work);
  try{await work;loaded.add(key)}finally{loads.delete(key);sweep().catch(()=>{})}
 }
 async function purge(id){
  const key=scope(id);
  for(const image of reviewImagesFor(id))if(image.preview)URL.revokeObjectURL(image.preview);
  reviewImageDrafts.delete(id);delete reviewState.drafts[id];
  writes.delete(key);imageErrors.delete(key);metadataErrors.delete(key);loaded.delete(key);
  try{
   const previous=JSON.parse(sessionStorage.getItem(metadata(key))||'{}');
   sessionStorage.removeItem(metadata(key));
   await retire(previous.imageSet);
  }catch{}
  await imagesTransaction('readwrite',store=>{
   const cursor=store.index('script').openKeyCursor(key);
   cursor.onsuccess=()=>{const row=cursor.result;if(row){store.delete(row.primaryKey);row.continue()}};
  });
 }
 document.addEventListener('DOMContentLoaded',()=>{
  try{
   for(let i=0;i<sessionStorage.length;i++){
    const key=sessionStorage.key(i);
    if(key?.startsWith('workbench.review.draft.'))hold(JSON.parse(sessionStorage.getItem(key)).imageSet);
   }
  }catch{}
  sweep().catch(()=>{});
 },{once:true});
 return {load,save,purge,status,unsafe:()=>!!(writes.size||imageErrors.size||metadataErrors.size)};
})();
