"""Explicit human memory commands, separate from model-inferred candidates."""
import json
import re
from domain import Conflict, uid, now, rows
from review_memory import normalise


_BROAD_SCOPE = r'(?:所有项目|任何项目|我的通用偏好|跨项目)'


def limits_project_sharing(text):
    # Bind negation to sharing, not to the content of a generally applicable rule.
    return bool(re.search(
        r'(?:不|勿|别|禁止|避免|不得|拒绝|无需|严禁|不能|仅限|限于)[^，,。；;！？!?\n]{0,12}' + _BROAD_SCOPE
        + r'|跨项目(?:的)?(?:使用|分享|推广|应用|共享|复用|通用)?(?:不|需|须|前要|要先|要经|仅|除外)'
        + r'|(?:所有|任何)项目(?:中|里)?(?:都|均|也)?(?:不适用|不通用|不能复用|不允许复用|不可复用|除外)'
        + r'|(?:跨项目|所有项目|任何项目)[^。；;！？!?\n]{0,24}(?:同意|授权|许可|批准)后'
        + r'|(?:需要|必须|要先|只有|除非|未经|得到|获得|征得)[^，,。；;！？!?\n]{0,16}(?:批准|同意|授权|许可)'
        + r'|(?:只(?:给|在|限|供|用于|对)|仅(?:限|给|在|供|适用于)|限于)[^，,。；;！？!?\n]{0,14}(?:项目|客户)'
        + r'|(?:其他|其它|别的|别家|不同)(?:项目|客户)[^，,。；;！？!?\n]{0,5}(?:不|禁止|除外)'
        + r'|(?:禁止|不要|不得|不准|不允许)[^，,。；;！？!?\n]{0,12}(?:别的|其他|其它)(?:项目|客户)',text or ''))


def permits_project_sharing(rule):
    if limits_project_sharing(rule):return False
    return bool(re.search(
        r'(?:^|[，,。；;：:\s])(?:这是|我希望|我要求|以后|今后|请|可以|允许|要|在|对|适用于|应用到|用于|作为)*'
        r'(?:我的通用偏好|(?:所有|任何)项目(?:中|里|都|均|通用|适用|统一|可以|使用|采用|沿用|用|(?:的)?(?:脚本|稿件|文案)(?:都|均|一律|统一)|[，,：:\s])|跨项目(?:通用|复用|共享|适用|使用))',
        rule or ''))


def explicit_memory_request(text,evidence):
    # Only standalone affirmative commands. Quotes, questions, examples and
    # unclear references keep the existing human-confirmation path.
    match=re.fullmatch(r'\s*(?:请(?:帮我)?|帮我)?(?:记住|记下来|记下)(?:这条规则|这个要求)?[，,:：\s]*(.+?)\s*',text or '',re.S)
    if not match:return None
    rule=match.group(1).strip()
    if not 4<=len(rule)<=1500:return None
    # Classify the unquoted command for scope, retaining its exact wording.
    classified=re.sub(r'((?:不要|不用|避免|禁用|删掉|去掉|别)(?:再)?(?:使用|出现|写|用)?)(?:“([\w]{1,24})”|「([\w]{1,24})」|"([\w]{1,24})")',r'\1该表达',rule)
    if re.search(r'密钥|密码|身份证|api.?key|token|cookie',rule,re.I):return None
    if re.search(r'[?？“”「」"`]|是否|要不要|能不能|需不需要|(?:吗|么)[。！!\s]*$|这次|本次|这篇|本篇|仅限|临时|其他项目|另一个项目|刚才|上述|这样|那样',classified,re.I):return None
    scopes=[]
    broad=bool(re.search(_BROAD_SCOPE,classified))
    if permits_project_sharing(classified):scopes.append('personal')
    if re.search(r'这个项目|当前项目|本项目|该项目',classified):scopes.append('project')
    if re.search(r'这个达人|这位达人|当前达人|本达人',classified):scopes.append('creator')
    if re.search(r'^(?:以后|今后)?(?:这类|这一类)|(?:这类|这一类)(?:稿件|脚本|文案|内容)|这种内容形式|当前内容形式|本内容形式|这组稿',classified):scopes.append('content_form')
    if broad and 'personal' not in scopes and not scopes:scopes.append('project')
    if len(scopes)>1:return None
    if '项目' in rule and not any(s in scopes for s in ('project','personal')):return None
    if '达人' in rule and re.search(r'达人[甲乙丙A-Z]|另一位达人',rule):return None
    if re.fullmatch(r'(?:这|那)(?:句话|一点|个要求|条规则|件事)[。！!\s]*',rule):return None
    scope=scopes[0] if scopes else 'content_form' if evidence.get('content_form_id') else 'project'
    if scope=='content_form' and not evidence.get('content_form_id'):return None
    return dict(title=rule[:36],content=rule,quote=text.strip(),scope=scope)


class ExplicitMemoryMixin:
    @staticmethod
    def init_explicit_memory(c):
        c.execute('CREATE TABLE IF NOT EXISTS explicit_memory_receipts(id TEXT PRIMARY KEY,job_id TEXT UNIQUE NOT NULL REFERENCES learning_jobs(id),script_id TEXT NOT NULL,source_id TEXT NOT NULL,memory_id TEXT NOT NULL,version_id TEXT NOT NULL,status TEXT NOT NULL,previous_payload TEXT,created_at TEXT NOT NULL)')

    def save_explicit_memory(self,job_id):
        from learning_memory import memory_scope
        with self.db(True) as c:
            job=self._decode_job(self.one(c,'learning_jobs',job_id))
            if c.execute('SELECT 1 FROM explicit_memory_receipts WHERE job_id=?',(job_id,)).fetchone():return True
            if job['source_kind']!='run' or job['status'] not in ('queued','running'):return False
            request=explicit_memory_request(job['evidence']['human_text'],job['evidence'])
            if not request:return False
            scope,project,creator,form=memory_scope(request['scope'],job['evidence'])
            matches=[m for m in self._memories(c,include_disabled=True) if memory_scope(m['scope'],m)==(scope,project,creator,form) and normalise(m['content'])==normalise(request['content'])]
            previous=None;status='saved'
            if matches:
                memory=matches[0]
                if memory['enabled']:status='existing'
                else:
                    previous=self.one(c,'learned_memory_versions',memory['version_id'])['payload']
                    memory=self._memory_revision(c,memory['id'],dict(json.loads(previous),enabled=True))
            else:
                memory_id=uid()
                c.execute('INSERT INTO learned_memories (id,scope,project_id,creator_id,current_version_id,created_at,content_form_id) VALUES (?,?,?,?,?,?,?)',(memory_id,scope,project,creator,None,now(),form))
                payload=dict(title=request['title'],content=request['content'],enabled=True,source=dict(**job['evidence'],script_id=job['script_id'],version_id=job['version_id'],source_kind='run',source_id=job['source_id'],quote=request['quote'],explicit_request=True))
                memory=self._memory_revision(c,memory_id,payload)
            c.execute('INSERT INTO explicit_memory_receipts VALUES (?,?,?,?,?,?,?,?,?)',(uid(),job_id,job['script_id'],job['source_id'],memory['id'],memory['version_id'],status,previous,now()))
            c.execute("UPDATE learning_jobs SET status='completed',finished_at=?,error='' WHERE id=?",(now(),job_id))
            self.event(c,project,job['script_id'],'按明确要求记住' if status=='saved' else '已存在相同经验',request['content'])
            return True

    def explicit_memory_receipts(self,c,script_id):
        from learning_memory import effective_memory
        result=rows(c.execute('SELECT r.*,v.payload,m.current_version_id,j.evidence FROM explicit_memory_receipts r JOIN learned_memory_versions v ON v.id=r.version_id JOIN learned_memories m ON m.id=r.memory_id JOIN learning_jobs j ON j.id=r.job_id WHERE r.script_id=? ORDER BY r.created_at DESC,r.rowid DESC',(script_id,)))
        for r in result:
            payload=self._memory_payload(c,r['memory_id'],r.pop('payload'));evidence=json.loads(r.pop('evidence'))
            r.pop('previous_payload')
            record=self.one(c,'learned_memories',r['memory_id'])
            scope=effective_memory(dict(record,**payload))['scope']
            r.update(content=payload['content'],title=payload['title'],scope=scope,content_form_name=evidence.get('content_form_name'),can_undo=r['status']=='saved' and r['version_id']==r['current_version_id'])
        return result

    def memory_retractions(self,c,script):
        """Project undo receipts into current context without changing source dialogue."""
        from learning_memory import memory_scope,project_memory
        scope="(m.project_id=? OR m.scope='personal')"
        undone=c.execute(f"""SELECT 1 FROM explicit_memory_receipts r JOIN learned_memories m ON m.id=r.memory_id
                           WHERE r.status='undone' AND {scope} LIMIT 1""",(script['project_id'],)).fetchone()
        if not undone and not c.execute(f"""SELECT 1 FROM learned_memories m JOIN learned_memory_versions v
               ON v.id=m.current_version_id WHERE {scope} AND json_extract(v.payload,'$.removed_by_user')=1
               AND json_extract(v.payload,'$.enabled')=0 LIMIT 1""",(script['project_id'],)).fetchone():
            return []
        memories=self._memories(c,script,include_disabled=True)
        scoped={m['id']:m for m in memories}
        active={(memory_scope(m['scope'],m),normalise(m['content'])) for m in memories if m['enabled']}
        receipts=c.execute("SELECT r.memory_id,v.payload FROM explicit_memory_receipts r JOIN learned_memory_versions v ON v.id=r.version_id WHERE r.status='undone' ORDER BY r.created_at DESC,r.rowid DESC")
        result=[];seen=set()
        for receipt in receipts:
            memory=scoped.get(receipt['memory_id'])
            if memory is None:continue
            historical=dict(self.one(c,'learned_memories',memory['id']),**self._memory_payload(c,memory['id'],receipt['payload']))
            past=project_memory(historical,script['project_id'])
            if past is None or memory_scope(past['scope'],past)!=memory_scope(memory['scope'],memory):continue
            content=past['content']
            key=(memory_scope(memory['scope'],memory),normalise(content))
            # A later enable/remember action or an undo restoring an enabled
            # prior payload wins over the older receipt. Do not cancel it again.
            if key in active or key in seen:continue
            seen.add(key)
            result.append(dict(memory_id=memory['id'],content=content,status='undone'))
        for memory in memories:
            if memory['enabled'] or not memory.get('removed_by_user'):continue
            key=(memory_scope(memory['scope'],memory),normalise(memory['content']))
            if key in active or key in seen:continue
            seen.add(key)
            result.append(dict(memory_id=memory['id'],content=memory['content'],status='disabled'))
        return result

    def undo_explicit_memory(self,receipt_id):
        with self.db(True) as c:
            receipt=self.one(c,'explicit_memory_receipts',receipt_id)
            if receipt['status']=='undone':return dict(ok=True)
            if receipt['status']!='saved':raise Conflict('这条经验之前已存在，本次没有新增；可在管理经验中修改')
            memory=self.one(c,'learned_memories',receipt['memory_id'])
            if memory['current_version_id']!=receipt['version_id']:raise Conflict('经验后来已修改，请在管理经验中核对后处理')
            old=json.loads(self.one(c,'learned_memory_versions',receipt['version_id'])['payload'])
            payload=json.loads(receipt['previous_payload']) if receipt['previous_payload'] else dict(old,enabled=False)
            self._memory_revision(c,memory['id'],payload)
            c.execute("UPDATE explicit_memory_receipts SET status='undone' WHERE id=?",(receipt_id,))
            self.event(c,memory['project_id'],receipt['script_id'],'撤销本次记忆',old['title'])
        return dict(ok=True)
