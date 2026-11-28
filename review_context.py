"""Decide which frozen sources a dialogue turn needs before loading the libraries."""
import hashlib
import json
import re


SCOPE_LABELS = {'reply':'沿用上轮回复', 'brief':'查项目 Brief', 'cases':'查项目卡审案例',
                'manuscript':'读取当前稿件','lookup':'按需核对来源','full':'结合稿件与项目资料'}
_EDIT = re.compile(
    r'(?:请|帮我|麻烦|能不能|可以|直接|就|只|继续|把|它|将|让|再|稍微|写得|说得|改得|改成|一点点|'
    r'刚才|刚刚|上面|上一[轮版条]|你[写说]的|的|这句话|那句话|那[句话段条]|这[句话段条]|开头|标题|结尾|第一句|最后一句|反馈|回复|语气|措辞|表达|文案|'
    r'更|一点|一些|一下|点|些|吧|呢|吗|了|改|写|压到|控制在|缩到|字以内|个字|字|\d+|短|精简|简短|'
    r'自然|口语化?|委婉|柔和|客气|简洁|简练|压缩|缩短|[\s，,。.!！?？])')
_EDIT_ACTION = re.compile(r'短|精简|自然|口语|委婉|柔和|客气|简洁|简练|压缩|\d+个?字')
_BRIEF = re.compile(r'brief|项目简报',re.I)
_CASE = re.compile(r'卡审(案例|记录|经验|库)|历史退回(记录|原因)|案例库')
_LOOKUP = re.compile(r'查|找|搜|列出|有哪些|有没有|怎么写|怎么说|写了什么|是什么|要求什么|提到|规定|原话|哪[些条]|什么要求')
_BASIS = re.compile(r'依据|根据是什么|理由是什么|出自哪里|从哪.{0,3}(得出|看到|来的)|有什么佐证|为什么.{0,5}(这么|这样)(改|说|判断)')
_WORK = re.compile(r'全文|整篇|全面|逐项|审稿|审查|审核|改稿|重写|改写|润色|优化|核对|结合|对照|能不能过|我这|本稿|这篇|这段|这句|稿件|脚本|记住|以后|所有项目|达人档案|样稿|评论|配图|附件里的图|然后|顺便|同时|再帮|并且|写一版|帮我改')


def reference_revision(c,snap):
    """Compare source versions without reading case, memory or example bodies."""
    pid=snap['script']['project_id']
    revisions=[]
    if snap['use_project_memory']:
        queries=('SELECT id,current_version_id FROM review_cases WHERE project_id=? ORDER BY id',
                 'SELECT id,current_version_id FROM style_references WHERE project_id=? ORDER BY id',
                 "SELECT id,current_version_id FROM learned_memories WHERE project_id=? OR scope='personal' ORDER BY id")
        revisions=[[tuple(row) for row in c.execute(query,(pid,))] for query in queries]
    project=snap['project']
    values=[snap['version']['id'], project.get('brief'),project.get('brief_file_id'),snap['creator'],snap['content_form'],
            snap['skills'],snap['media'],snap['review_workflow'],snap.get('approved_script'),snap['use_project_memory'],revisions]
    return hashlib.sha256(json.dumps(values,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def turn_scope(c,snap):
    if (not snap.get('dialogue') or snap.get('full_review') or snap.get('feedback_round') or
            snap.get('chat_images') or snap.get('suggestion_followup')):
        return 'full'
    task=snap['instruction'].strip()
    if _LOOKUP.search(task) and not _WORK.search(task) and not re.search(r'类似|刚才|上面|上一轮',task):
        brief,case=bool(_BRIEF.search(task)),bool(_CASE.search(task))
        if brief != case:
            return 'brief' if brief else 'cases'
    from review_verdicts import dialogue_reading
    if (dialogue_reading(snap,'review') and not re.search(r'项目|客户|品牌要求|经验|案例|样稿|达人档案|飞书评论|brief',task,re.I)):
        return 'manuscript'
    window=snap.get('history_window') or {}
    basis=bool(_BASIS.search(task)) and not _WORK.search(re.sub(r'这句(?:话)?|这段(?:话)?','',task))
    if not window.get('through') or len(task)>100 or (not basis and (_EDIT.sub('',task) or not _EDIT_ACTION.search(task))):
        return 'full'
    # Never carry the preceding answer over a changed manuscript, project rule,
    # feedback boundary, archived context, incomplete reply or fresh attachment.
    previous=c.execute("""SELECT json_extract(snapshot,'$.reference_revision') AS revision,
        json_extract(snapshot,'$.instruction') AS instruction,json_extract(snapshot,'$.reference_scope') AS scope
        FROM runs WHERE id=? AND status='completed' AND coalesce(json_extract(snapshot,'$.context_erased'),0)=0
        AND coalesce(json_extract(snapshot,'$.legacy_private_reply'),0)=0
        AND json_extract(snapshot,'$.dialogue')=1 AND json_extract(snapshot,'$.feedback_round.id') IS NULL
        AND EXISTS (SELECT 1 FROM run_steps WHERE run_id=runs.id AND stage='审核对话' AND length(trim(content))>0)""",
        (window['through'],)).fetchone()
    if previous and previous['revision']==snap['reference_revision'] and window['after']!=window['through']:
        if not basis and re.search(r'开头|标题|结尾|第一句|最后一句',task) and previous['scope']!='reply':
            from review_verdicts import dialogue_rewrite
            if not dialogue_rewrite(dict(dialogue=True,instruction=previous['instruction']),'review'):
                return 'full'
        return 'lookup' if basis else 'reply'
    return 'full'


def scoped_dialogue(snap,scope):
    """Full frozen data remains available in the run for provenance and replay."""
    if scope=='manuscript':
        return dict(snap,project=dict(snap['project'],brief='',brief_file_id=None))
    version=dict(snap['version'],content='',package=dict(content_type='script',body='',publish_title='',cover_text='',
                 tags=[],transcript='',subtitles='',visual_notes='',asset_ids=[]))
    project=snap['project'] if scope=='brief' else dict(snap['project'],brief='',brief_file_id=None)
    return dict(snap,version=version,project=project,creator={},content_form=None,media=[],skills=[],review_workflow={},
                approved_script=None,conversation=snap.get('conversation',[])[-1:] if scope in ('reply','lookup') else [])


def case_lookup(cases,query,ranked):
    if re.fullmatch(r'(?:请|帮我|查一下|查下|查|列出|看一下|看看|有哪些|最近|最新|本项目|当前项目|项目|的|卡审案例|卡审记录|历史退回记录|案例库|[？?。，\s])+',query):
        return [dict(c,match_basis='最近收录或更新') for c in cases[:8]]
    phrase=query.casefold()
    matching=[c for c in cases if any(t and t.casefold() in phrase for t in (c['reason'],c['title']))]
    ids={c['id'] for c in matching}
    return ([dict(c,match_basis='问题中的标题或退回原因') for c in matching]+[c for c in ranked if c['id'] not in ids])[:8]


def lookup_reference(store,snap,source,query):
    """Fetch a bounded excerpt from the version and project captured for this turn."""
    from content import package_text
    from review_memory import tokens
    query=query.strip()[:160]
    if source in ('cases','memories') and not snap['use_project_memory']:
        return '本轮已关闭项目记忆。'
    if source=='cases':
        cases=snap['case_catalog']
        matches=case_lookup(cases,query,store.rank_cases(cases,query))
        entries=[(c['title'],'\n'.join((c['original'],c['reason'],c['revised']))) for c in matches]
    elif source=='memories':
        entries=[(m['title'],m['content']) for m in snap['memory_catalog']]
    elif source=='brief':
        project=snap['project']
        entries=[('项目 Brief',project['brief'])]
        if project.get('brief_file_id'):
            from project_brief import review_brief
            doc=review_brief(store,project['id'],project['brief_file_id'])
            entries.extend((doc['name']+' · '+str(s.get('location') or s.get('page','')),s['text']) for s in doc['sections'])
    elif source=='manuscript':
        entries=[('稿件 V'+str(snap['version']['number']),package_text(snap['version']['package']))]
    elif source=='feedback':
        workflow=snap['review_workflow']
        entries=[('人工反馈',i['text']) for i in workflow.get('feedback_items',[]) if i.get('text') and i.get('status')!='ignored']
    else:
        return '没有这类来源。'
    wanted=set(tokens(query))
    passages=[]
    for label,body in entries:
        for start in range(0,len(body),700):
            excerpt=body[start:start+800]
            text=label+' '+excerpt
            score=len(wanted.intersection(tokens(text)))+(10 if query and query.casefold() in text.casefold() else 0)
            if score or not query or source=='cases':
                passages.append((score,label,excerpt))
    passages.sort(key=lambda entry:-entry[0])
    return json.dumps([dict(source=name,excerpt=excerpt) for _,name,excerpt in passages[:3]],ensure_ascii=False) if passages else '该来源未找到匹配文字。'
