"""Project-scoped, explainable local retrieval; scores are relevance, not rejection probabilities."""
import json
import math
import re
from collections import Counter
from domain import Conflict,ValidationError,required,uid,now,rows

def normalise(text):return re.sub(r'\s+','',text.lower())
def tokens(text):
    chunks=re.findall(r'[a-z0-9]+|[\u4e00-\u9fff]+',text.lower())
    result=[]
    for word in chunks:
        if re.fullmatch(r'[\u4e00-\u9fff]+',word):
            result.extend(word[i:i+n] for n in (2,3) for i in range(max(0,len(word)-n+1)))
        else:result.append(word)
    return Counter(result)

class MemoryMixin:
    @staticmethod
    def init_memory(c):
        c.executescript('''
            CREATE TABLE IF NOT EXISTS review_cases(id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),current_version_id TEXT,created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS case_versions(id TEXT PRIMARY KEY,case_id TEXT NOT NULL REFERENCES review_cases(id),number INTEGER NOT NULL,payload TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(case_id,number));
            CREATE INDEX IF NOT EXISTS cases_project ON review_cases(project_id);
            CREATE TABLE IF NOT EXISTS project_case_sheets(
                project_id TEXT PRIMARY KEY REFERENCES projects(id), url TEXT NOT NULL,
                sheet_id TEXT NOT NULL, name TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS case_sheet_rows(
                project_id TEXT NOT NULL REFERENCES projects(id), workbook TEXT NOT NULL,
                sheet_id TEXT NOT NULL, row_key TEXT NOT NULL, case_id TEXT NOT NULL REFERENCES review_cases(id),
                baseline TEXT NOT NULL, PRIMARY KEY(project_id,workbook,sheet_id,row_key));
        ''')

    def save_case(self,case_id,data):
        with self.db(True) as c:
            return self._save_case(c,case_id,data)

    def _save_case(self,c,case_id,data):
        project_id=required(data.get('project_id'),'所属项目',100)
        payload={name:required(data.get(name),'案例名称' if name=='title' else '问题原文' if name=='original' else '退回原因',limit) for name,limit in [('title',150),('original',6000),('reason',3000)]}
        for name,limit in [('revised',6000),('evidence',3000),('source_url',2000),('occurred_at',100)]:
            value=data.get(name,'')
            if not isinstance(value,str) or len(value)>limit:raise ValidationError('案例说明格式或长度不正确')
            payload[name]=value.strip()
        for key,allowed,default in [('source',('platform','brand','internal','unknown'),'unknown'),('outcome',('rejected','needs_changes','passed','unknown'),'needs_changes'),('location',('publish_title','body','cover_text','image','tags','transcript','subtitles','video_frame','other'),'body')]:
            value=data.get(key,default)
            if value not in allowed:raise ValidationError('案例分类不正确')
            payload[key]=value
        trigger=data.get('trigger_terms',[])
        if isinstance(trigger,str):trigger=re.split('[,，\n]',trigger)
        if not isinstance(trigger,list) or len(trigger)>24 or any(not isinstance(t,str) or len(t)>100 for t in trigger):raise ValidationError('触发短语最多 24 个，每个不超过 100 字符')
        payload['trigger_terms']=list(dict.fromkeys(t.strip() for t in trigger if t.strip()))
        for key,default in [('confirmed',False),('enabled',True),('pinned',False)]:payload[key]=bool(data.get(key,default))
        self.one(c,'projects',project_id)
        if case_id:
            case=self.one(c,'review_cases',case_id)
            if case['project_id']!=project_id:raise ValidationError('不能更换案例的所属项目')
            if data.get('base_version_id',case['current_version_id'])!=case['current_version_id']:raise Conflict('案例已有新版本，请刷新后编辑')
            previous=json.loads(self.one(c,'case_versions',case['current_version_id'])['payload'])
            for field in ('source_url','occurred_at'):
                if field not in data:
                    payload[field] = previous.get(field,'')
        else:
            previous={}
            case_id=uid();c.execute('INSERT INTO review_cases VALUES (?,?,?,?)',(case_id,project_id,None,now()))
        form=self.checked_content_form(c,project_id,data.get('content_form_id',previous.get('content_form_id')))
        payload.update(content_form_id=form['id'] if form else None,content_form_name=form['name'] if form else '')
        number=c.execute('SELECT COALESCE(MAX(number),0)+1 FROM case_versions WHERE case_id=?',(case_id,)).fetchone()[0]
        version_id=uid()
        c.execute('INSERT INTO case_versions VALUES (?,?,?,?,?)',(version_id,case_id,number,json.dumps(payload,ensure_ascii=False),now()))
        c.execute('UPDATE review_cases SET current_version_id=? WHERE id=?',(version_id,case_id))
        self.event(c,project_id,None,'保存卡审案例',f'{payload["title"]} · V{number}')
        return dict(id=case_id,version_id=version_id,version_number=number,project_id=project_id,**payload)

    def _cases(self,c,project_id=None):
        sql='SELECT r.id,r.project_id,v.id version_id,v.number version_number,v.payload,v.created_at FROM review_cases r JOIN case_versions v ON v.id=r.current_version_id'
        result=rows(c.execute(sql+(' WHERE r.project_id=?' if project_id else '')+' ORDER BY v.created_at DESC', (project_id,) if project_id else ()))
        for item in result:item.update(json.loads(item.pop('payload')))
        return result

    def cases(self,project_id=None):
        with self.db() as c:return self._cases(c,project_id)

    def case(self,case_id):
        with self.db() as c:
            record=self.one(c,'review_cases',case_id)
            versions=rows(c.execute('SELECT * FROM case_versions WHERE case_id=? ORDER BY number',(case_id,)))
            for v in versions:v['payload']=json.loads(v['payload'])
        return dict(**record,versions=versions)

    def _search_cases(self,c,project_id,query,limit=8,content_form_id=None):
        candidates=[case for case in self._cases(c,project_id) if case['enabled'] and case['confirmed'] and case.get('content_form_id') in (None,content_form_id)]
        return self.rank_cases(candidates,query,limit)

    @staticmethod
    def rank_cases(candidates,query,limit=8):
        q=tokens(query);nq=normalise(query)
        documents=[tokens(' '.join([x['title'],x['original'],x['reason'],*x['trigger_terms']])) for x in candidates]
        frequency=Counter(t for doc in documents for t in doc)
        results=[]
        for item,doc in zip(candidates,documents):
            terms=[t for t in item['trigger_terms'] if normalise(t) in nq]
            if len(item['original'])>=4 and normalise(item['original']) in nq:terms.append(item['original'][:100])
            common=set(q)&set(doc)
            score=sum(math.log(1+(len(candidates)+.5)/(frequency[t]+.5))*min(doc[t],2) for t in common)/max(1,math.sqrt(sum(doc.values())))
            score+=len(terms)*15
            if item['pinned'] or terms or (len(common)>=3 and score>=.35):
                results.append(dict(item,matched_terms=list(dict.fromkeys(terms)) or sorted(common,key=lambda t:(-len(t),t))[:8],relevance=round(score,3),match_basis='项目固定要求' if item['pinned'] else '触发短语命中' if terms else '中文片段相关'))
        results.sort(key=lambda x:(not x['pinned'],-x['relevance'],x['id']))
        pinned=[x for x in results if x['pinned']]
        return pinned+[x for x in results if not x['pinned']][:limit]

    def search_cases(self,project_id,query,limit=8,content_form_id=None):
        with self.db() as c:
            self.one(c,'projects',project_id)
            self.checked_content_form(c,project_id,content_form_id)
            return self._search_cases(c,project_id,str(query)[:200000],max(1,min(20,int(limit))),content_form_id)
