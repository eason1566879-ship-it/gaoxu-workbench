"""Isolate old AI replies that could quote another project's raw memory evidence."""
import json
from bisect import bisect_right
from collections import defaultdict


PRIVATE_REPLY_NOTICE='旧版审稿引用了其他项目的原始依据，已隐藏这轮回答。请重新审稿。'
REPLY_STAGES=('审核报告','审核对话','AI 改稿','改稿复核')


def isolate_legacy_replies(c):
    c.execute('CREATE TABLE IF NOT EXISTS learning_migrations(name TEXT PRIMARY KEY)')
    migration='project_evidence_v1'
    if c.execute('SELECT 1 FROM learning_migrations WHERE name=?',(migration,)).fetchone():return
    direct=defaultdict(set)
    for r in c.execute("""SELECT r.id,r.script_id,r.project_id,s.content FROM runs r
            JOIN run_steps s ON s.run_id=r.id WHERE s.stage='审稿经验检索'"""):
        try:recall=json.loads(r['content'])
        except (TypeError,ValueError):continue
        for m in (recall.get('memories') or []) if isinstance(recall,dict) else []:
            if not isinstance(m,dict):continue
            source=m.get('source')
            if m.get('scope')=='personal' and isinstance(source,dict) and source and source.get('project_id')!=r['project_id']:
                direct[r['script_id']].add(r['id'])
                break
    for script_id,exposed in direct.items():
        positions={r['id']:r['rowid'] for r in c.execute('SELECT rowid,id FROM runs WHERE script_id=?',(script_id,))}
        affected_positions=defaultdict(list)
        affected_turns=set()
        for r in c.execute('SELECT rowid,id,status,snapshot FROM runs WHERE script_id=? ORDER BY rowid',(script_id,)):
            snap=json.loads(r['snapshot'])
            form=snap['script'].get('content_form_id')
            window=snap.get('history_window') or {}
            prior=snap.get('conversation') or []
            lower=positions.get(window.get('after'),0)
            upper=positions.get(window.get('through'),0)
            affected=affected_positions[form]
            inherited=bisect_right(affected,upper)>bisect_right(affected,lower) or any(
                (turn.get('version_id'),turn.get('user'),turn.get('assistant')) in affected_turns for turn in prior)
            if r['id'] not in exposed and not inherited:continue
            snap.update(context_erased=True,legacy_private_reply=True)
            snap.pop('suggestion_followup', None)
            if 'conversation' in snap:snap['conversation']=[]
            c.execute('UPDATE runs SET snapshot=? WHERE id=?',(json.dumps(snap,ensure_ascii=False),r['id']))
            if r['status']!='completed':continue
            answers=[s[0] for s in c.execute("""SELECT content FROM run_steps WHERE run_id=?
                       AND stage IN ('审核报告','审核对话') ORDER BY created_at,rowid""",(r['id'],))]
            if answers:
                affected_positions[form].append(r['rowid'])
                affected_turns.add((snap['version']['id'],snap.get('instruction') or '审核这篇稿件','\n'.join(answers)))
    c.execute('INSERT OR IGNORE INTO learning_migrations VALUES (?)',(migration,))
