"""Transactional, explicitly requested manuscript erasure, including derived memory."""
import hashlib
import json
import sqlite3
from contextlib import closing
from domain import Conflict


def quoted(name):return '"'+name.replace('"','""')+'"'


def purge_script(store,c,script_id):
    # Another AI task may hold these memories in its frozen prompt and write them
    # back. Wait for all in-flight AI work before erasing its source material.
    if any(c.execute(f"SELECT 1 FROM {table} WHERE status IN ('queued','running') LIMIT 1").fetchone() for table in ('runs','learning_jobs')):
        raise Conflict('有 AI 任务正在运行，请等待完成后再彻底删除，避免正在使用的资料被重新写入')
    c.execute('PRAGMA secure_delete=ON')
    c.execute('PRAGMA defer_foreign_keys=ON')
    tables=[r['name'] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    columns={t:{r['name'] for r in c.execute(f'PRAGMA table_info({quoted(t)})')} for t in tables}
    selected={t:set() for t in tables}
    def mark(t,where,args=()):
        if t not in selected:return
        selected[t].update(r[0] for r in c.execute(f'SELECT rowid FROM {quoted(t)} WHERE '+where,args))
    mark('scripts','id=?',(script_id,))
    for t in tables:
        if 'script_id' in columns[t]:mark(t,'script_id=?',(script_id,))
    run_ids=[r['id'] for r in c.execute('SELECT id FROM runs WHERE script_id=?',(script_id,))]
    # Explicit lineage in memory and reference versions; legacy case evidence
    # records the exact run ID even before source_script_id was introduced.
    removed_revisions=set()
    touched_memories=set()
    for r in c.execute('SELECT rowid,id,memory_id,payload FROM learned_memory_versions'):
        source=json.loads(r['payload']).get('source') or {}
        if source.get('script_id')==script_id:
            selected['learned_memory_versions'].add(r['rowid'])
            removed_revisions.add(r['id'])
            touched_memories.add(r['memory_id'])
    for mid in touched_memories:
        history=c.execute('SELECT id,payload FROM learned_memory_versions WHERE memory_id=? ORDER BY number DESC',(mid,)).fetchall()
        surviving=next((r for r in history if r['id'] not in removed_revisions),None)
        if surviving is None:
            mark('learned_memories','id=?',(mid,))
        elif store.one(c,'learned_memories',mid)['current_version_id'] in removed_revisions:
            # A superseded rule must not become active merely because its
            # replacement was erased. Retain its independent history for review.
            store._memory_revision(c,mid,dict(store._memory_payload(c,mid,surviving['payload']),enabled=False))
    for r in c.execute('SELECT rowid,version_id,previous_payload FROM explicit_memory_receipts').fetchall():
        if r['version_id'] in removed_revisions:
            selected['explicit_memory_receipts'].add(r['rowid'])
        elif r['previous_payload'] and (json.loads(r['previous_payload']).get('source') or {}).get('script_id')==script_id:
            c.execute('UPDATE explicit_memory_receipts SET previous_payload=NULL WHERE rowid=?',(r['rowid'],))
    for versions,parent,key in [('style_reference_versions','style_references','reference_id'),('case_versions','review_cases','case_id')]:
        for r in c.execute(f'SELECT {key},payload FROM {versions}'):
            p=json.loads(r['payload']);source=p.get('source')
            linked=p.get('source_script_id')==script_id or (isinstance(source,dict) and source.get('script_id')==script_id)
            if versions=='case_versions':linked=linked or any(run in p.get('evidence','') for run in run_ids)
            if linked:mark(parent,'id=?',(r[key],))
    # Transitive child records include versions, packages, opinions, receipts,
    # feedback attachments and SDK messages. Defer cyclic FK checks until commit.
    edges={t:list(c.execute(f'PRAGMA foreign_key_list({quoted(t)})')) for t in tables}
    while True:
        before=sum(map(len,selected.values()))
        for child,links in edges.items():
            for link in links:
                parent=link['table']
                if not selected.get(parent):continue
                ids=','.join(str(i) for i in selected[parent])
                mark(child,f'{quoted(link["from"])} IN (SELECT {quoted(link["to"])} FROM {quoted(parent)} WHERE rowid IN ({ids}))')
        if before==sum(map(len,selected.values())):break
    memory_ids=[r['id'] for r in c.execute('SELECT rowid,id FROM learned_memories') if r['rowid'] in selected['learned_memories']]
    for mid in memory_ids:
        mark('memory_candidates','memory_id=?',(mid,));mark('explicit_memory_receipts','memory_id=?',(mid,))
    # Other manuscripts may have consumed this source's project memory. Keep
    # their human work/audit chat, but never replay those answers as AI context.
    # Invalidate subsequent turns too, since they may quote an earlier answer.
    source_ids={script_id,*run_ids,*memory_ids,*removed_revisions}
    for table in ('review_cases','style_references','versions'):
        source_ids.update(r['id'] for r in c.execute(f'SELECT rowid,id FROM {table}') if r['rowid'] in selected[table])
    def references_source(value):
        if isinstance(value,dict):return any(references_source(v) for v in value.values())
        if isinstance(value,list):return any(references_source(v) for v in value)
        return isinstance(value,str) and any(identifier in value for identifier in source_ids)
    def clean_catalog(value):
        if isinstance(value,list):return [clean_catalog(v) for v in value if not references_source(v)]
        if isinstance(value,dict):return {k:clean_catalog(v) for k,v in value.items()}
        return value
    # Selection steps duplicate catalog records. Scrub just the affected
    # structured entries under the same transaction as the immutable revisions.
    step_edits=[]
    affected_runs=set()
    for r in c.execute("SELECT id,run_id,stage,content FROM run_steps WHERE stage IN ('审稿经验检索','项目案例检索','风格参考')"):
        if r['run_id'] in run_ids or not references_source(r['content']):continue
        try:recall=clean_catalog(json.loads(r['content']))
        except (ValueError,TypeError):recall=[] if r['stage']=='风格参考' else {'memories' if r['stage']=='审稿经验检索' else 'cases':[]}
        step_edits.append((json.dumps(recall,ensure_ascii=False),r['id']))
        affected_runs.add(r['run_id'])
    if step_edits:
        guard=c.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' AND name='immutable_run_steps_UPDATE'").fetchone()
        if guard:c.execute('DROP TRIGGER '+quoted(guard['name']))
        c.executemany('UPDATE run_steps SET content=? WHERE id=?',step_edits)
        if guard:c.execute(guard['sql'])
    affected_scripts=set();cache_snapshots=[]
    for r in c.execute('SELECT id,script_id,snapshot FROM runs ORDER BY rowid').fetchall():
        snap=json.loads(r['snapshot'])
        if r['script_id']==script_id:cache_snapshots.append(snap);continue
        catalogs={k:snap.get(k) for k in ('memory_catalog','case_catalog','style_references','retrieval')}
        if r['id'] in affected_runs or r['script_id'] in affected_scripts or references_source(catalogs):
            affected_scripts.add(r['script_id']);cache_snapshots.append(snap)
            for key,value in catalogs.items():
                if key in snap:snap[key]=clean_catalog(value)
            snap['conversation']=[];snap['context_erased']=True
            snap.pop('suggestion_followup', None)
            c.execute('UPDATE runs SET snapshot=? WHERE id=?',(json.dumps(snap,ensure_ascii=False),r['id']))
    for snap in cache_snapshots:
        s=snap['script'];opinion=(snap.get('review_workflow') or {}).get('confirmed_opinion') or {}
        raw=json.dumps([s['project_id'],s['id'],s.get('content_form_id'),opinion.get('id')],ensure_ascii=False,separators=(',',':'))
        sid='review:'+hashlib.sha256(raw.encode()).hexdigest()
        for t in ('agent_messages','agent_sessions','agent_history_summaries'):mark(t,'session_id=?',(sid,))
    # Uploaded originals are deduplicated: erase only target files with no other
    # manuscript reference, including files held by a not-yet-adopted read.
    file_columns={'version_packages':'payload','review_reads':'source','review_source_snapshots':'payload','runs':'snapshot','assets':'metadata','publication_previews':'payload'}
    owned_files=set();shared_files=set()
    def file_ids(value):
        if isinstance(value,dict):
            for k,v in value.items():
                if k in ('file_id','image_file_id') and isinstance(v,str):yield v
                yield from file_ids(v)
        elif isinstance(value,list):
            for v in value:yield from file_ids(v)
    for t,col in file_columns.items():
        if t not in tables:continue
        for r in c.execute(f'SELECT rowid,{col} FROM {t}'):
            try:ids=set(file_ids(json.loads(r[col])))
            except (ValueError,TypeError):continue
            (owned_files if r['rowid'] in selected[t] else shared_files).update(ids)
    for fid in owned_files-shared_files:mark('review_files','id=?',(fid,))
    # Immutable history remains immutable in all ordinary paths. Suspend only
    # DELETE guards inside this exclusive transaction, restore before commit.
    affected={t for t,ids in selected.items() if ids}
    triggers=[dict(r) for r in c.execute("SELECT name,tbl_name,sql FROM sqlite_master WHERE type='trigger'") if r['tbl_name'] in affected and r['name'].startswith('immutable_') and 'BEFORE DELETE' in (r['sql'] or '').upper()]
    for trigger in triggers:c.execute('DROP TRIGGER '+quoted(trigger['name']))
    for table,ids in selected.items():
        if ids:c.execute(f'DELETE FROM {quoted(table)} WHERE rowid IN ({",".join(str(i) for i in ids)})')
    for trigger in triggers:c.execute(trigger['sql'])
    if c.execute('PRAGMA foreign_key_check').fetchone():raise Conflict('删除关联记录校验失败，稿件尚未删除')
    return {t:len(ids) for t,ids in selected.items() if ids}


def reclaim_database(path):
    # BLOBs live in SQLite, not loose files. Compact freed pages and truncate WAL.
    try:
        with closing(sqlite3.connect(path,timeout=20)) as c:
            c.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            c.execute('VACUUM')
            result=c.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
            return result[0]==0 and c.execute('PRAGMA freelist_count').fetchone()[0]==0
    except sqlite3.OperationalError:return False
