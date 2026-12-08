"""Human-confirmed experience, with scoped immutable revisions and durable extraction jobs."""
import difflib
import json
from domain import ValidationError, Conflict, required, uid, now, rows
from content import package_text
from review_memory import normalise
from explicit_memory import ExplicitMemoryMixin, explicit_memory_request, limits_project_sharing
from learning_history import isolate_legacy_replies,PRIVATE_REPLY_NOTICE,REPLY_STAGES

SCOPE_FIELDS=('scope','project_id','creator_id','content_form_id')


def validated_candidate(value, human_text):
    if not isinstance(value, dict):raise ValidationError('经验提炼格式不正确')
    result={k:required(value.get(k),label,size) for k,label,size in [('title','经验标题',120),('content','经验内容',1500),('quote','人工原话',2000)]}
    result['scope']=value.get('scope','project')
    if result['scope'] not in ('personal','project','creator','content_form'):raise ValidationError('经验适用范围不正确')
    if len(result['quote'])<4 or result['quote'] not in human_text:raise ValidationError('经验缺少可核对的人工原话，未保存候选')
    if result['scope']=='personal' and limits_project_sharing(human_text):result['scope']='project'
    return result


def effective_memory(memory):
    source=memory.get('source') or {}
    # Earlier releases widened a negative "remember" command automatically.
    if memory.get('scope')=='personal' and source.get('explicit_request') and not memory.get('scope_confirmed'):
        command=source.get('human_text') or source.get('quote') or ''
        rule=explicit_memory_request(command,source)
        if not rule or rule['scope']!='personal':
            return dict(memory,scope='project',project_id=source.get('project_id'))
    return memory


def project_memory(memory,project_id):
    memory=effective_memory(memory)
    if memory.get('scope')!='personal':
        return memory if project_id and memory.get('project_id')==project_id else None
    if project_id and (memory.get('source') or {}).get('project_id')==project_id:return memory
    # A confirmed rule can travel. Its manuscript, quotes and original project
    # bindings stay within the source project, including on historical reads.
    shared={k:memory[k] for k in ('id','version_id','current_version_id','number','scope','title','content','enabled','updated_at','created_at') if k in memory}
    if memory.get('removed_by_user'):shared['removed_by_user']=True
    return dict(shared,source={})


def memory_scope(scope,evidence):
    """Bind scopes to the frozen human source, never the script's later assignment."""
    if scope not in ('personal','project','creator','content_form'):raise ValidationError('经验适用范围不正确')
    form=evidence.get('content_form_id') if scope in ('content_form','creator') else None
    if scope=='content_form' and not form:raise ValidationError('这条经验的来源未指定内容形式，请选择项目或达人范围')
    return scope,evidence['project_id'] if scope!='personal' else None,evidence['creator_id'] if scope=='creator' else None,form


class LearningMixin(ExplicitMemoryMixin):
    @staticmethod
    def init_learning(c):
        c.executescript('''
          CREATE TABLE IF NOT EXISTS learning_jobs(id TEXT PRIMARY KEY,script_id TEXT NOT NULL REFERENCES scripts(id),version_id TEXT NOT NULL REFERENCES versions(id),source_kind TEXT NOT NULL,source_id TEXT NOT NULL,evidence TEXT NOT NULL,status TEXT NOT NULL,error TEXT NOT NULL DEFAULT '',created_at TEXT NOT NULL,finished_at TEXT,UNIQUE(source_kind,source_id));
          CREATE TABLE IF NOT EXISTS memory_candidates(id TEXT PRIMARY KEY,job_id TEXT NOT NULL REFERENCES learning_jobs(id),script_id TEXT NOT NULL REFERENCES scripts(id),payload TEXT NOT NULL,status TEXT NOT NULL,memory_id TEXT,created_at TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS learned_memories(id TEXT PRIMARY KEY,scope TEXT NOT NULL,project_id TEXT REFERENCES projects(id),creator_id TEXT REFERENCES creators(id),current_version_id TEXT,created_at TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS learned_memory_versions(id TEXT PRIMARY KEY,memory_id TEXT NOT NULL REFERENCES learned_memories(id),number INTEGER NOT NULL,payload TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(memory_id,number));
          CREATE TABLE IF NOT EXISTS learned_memory_legacy_scopes(memory_id TEXT PRIMARY KEY REFERENCES learned_memories(id) ON DELETE CASCADE,binding TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS learning_jobs_script ON learning_jobs(script_id);
          CREATE INDEX IF NOT EXISTS memory_candidates_script ON memory_candidates(script_id);
        ''')
        if 'content_form_id' not in {r[1] for r in c.execute('PRAGMA table_info(learned_memories)')}:
            c.execute('ALTER TABLE learned_memories ADD COLUMN content_form_id TEXT REFERENCES content_forms(id)')
        ExplicitMemoryMixin.init_explicit_memory(c)
        isolate_legacy_replies(c)

    @staticmethod
    def _decode_job(job):
        return dict(job,evidence=json.loads(job['evidence']))

    def learning_job(self, job_id):
        with self.db() as c:return self._decode_job(self.one(c,'learning_jobs',job_id))

    def create_learning_job(self, kind, source_id, allow_explicit=False):
        with self.db(True) as c:
            old=c.execute('SELECT * FROM learning_jobs WHERE source_kind=? AND source_id=?',(kind,source_id)).fetchone()
            if old:return self._decode_job(dict(old))
            if kind=='run':
                run=self.one(c,'runs',source_id)
                snap=json.loads(run['snapshot']);script=snap['script'];version=snap['version']
                form=snap.get('content_form')
                explicit_failure = (run['status']=='failed' and allow_explicit and snap.get('dialogue')
                                    and explicit_memory_request(snap.get('instruction',''),dict(content_form_id=form['id'] if form else None)))
                if run['status']!='completed' and not explicit_failure:
                    raise ValidationError('审核完成后才能整理经验')
                human=required(snap.get('instruction'),'人工补充要求',10000)
                evidence=dict(human_text=human,changes='',source_label='审核对话',script_title=script['title'],version_number=version['number'])
            elif kind=='version':
                version=self.one(c,'versions',source_id);script=self.one(c,'scripts',version['script_id'])
                form=self.version_content_form(c,version['id'])
                if version['source']!='manual' or not version['parent_id']:raise ValidationError('只从人工修改整理经验')
                before=self.one(c,'versions',version['parent_id'])
                old=package_text(self.package_for(c,before,script));new=package_text(self.package_for(c,version,script))
                if old==new:raise ValidationError('正文与文字资料未改变，无需提炼经验')
                changes='\n'.join(difflib.unified_diff(old.splitlines(),new.splitlines(),fromfile='修改前',tofile='修改后',n=2))
                evidence=dict(human_text=version['note'],changes=changes[:14000],changes_truncated=len(changes)>14000,source_label='人工改稿',script_title=script['title'],version_number=version['number'])
            else:raise ValidationError('未知经验来源')
            evidence.update(project_id=script['project_id'],creator_id=script['creator_id'],
                            content_form_id=form['id'] if form else None,content_form_name=form['name'] if form else '')
            job_id=uid()
            c.execute('INSERT INTO learning_jobs VALUES (?,?,?,?,?,?,?,?,?,?)',(job_id,script['id'],version['id'],kind,source_id,json.dumps(evidence,ensure_ascii=False),'queued','',now(),None))
            return self._decode_job(self.one(c,'learning_jobs',job_id))

    def claim_learning_job(self, job_id):
        with self.db(True) as c:return bool(c.execute("UPDATE learning_jobs SET status='running',error='' WHERE id=? AND status='queued'",(job_id,)).rowcount)

    def retry_learning_job(self, job_id):
        with self.db(True) as c:
            self.one(c,'learning_jobs',job_id)
            return bool(c.execute("UPDATE learning_jobs SET status='queued',error='',finished_at=NULL WHERE id=? AND status='failed'",(job_id,)).rowcount)

    def recover_learning_jobs(self):
        with self.db(True) as c:c.execute("UPDATE learning_jobs SET status='failed',error='上次整理因工作台关闭而中断，可以重试。',finished_at=? WHERE status IN ('queued','running')",(now(),))

    def finish_learning_job(self, job_id, candidates=None, error=''):
        with self.db(True) as c:
            job=self._decode_job(self.one(c,'learning_jobs',job_id))
            if job['status'] not in ('queued','running'):return
            if error:
                c.execute("UPDATE learning_jobs SET status='failed',error=?,finished_at=? WHERE id=?",(str(error)[:1000],now(),job_id));return
            if not isinstance(candidates,list) or len(candidates)>3:raise ValidationError('每次最多整理 3 条经验')
            valid=[validated_candidate(x,job['evidence']['human_text']) for x in candidates]
            for item in valid:
                binding=memory_scope(item['scope'],job['evidence'])
                item.update(content_form_id=binding[3],content_form_name=job['evidence'].get('content_form_name','') if binding[3] else '')
                # Remember ignored suggestions too: repeating a correction should not repeatedly nag.
                known=rows(c.execute("SELECT m.payload,j.evidence FROM memory_candidates m JOIN learning_jobs j ON j.id=m.job_id WHERE m.status IN ('pending','dismissed')"))
                known=[(json.loads(r['payload']),json.loads(r['evidence'])) for r in known]
                # Confirmed rules may have been edited or narrowed since the proposal.
                known.extend((m,m) for m in self._memories(c,include_disabled=True))
                duplicate=False
                for p,evidence in known:
                    if memory_scope(p['scope'],evidence)==binding and normalise(p['content'])==normalise(item['content']):duplicate=True;break
                if not duplicate:
                    c.execute('INSERT INTO memory_candidates VALUES (?,?,?,?,?,?,?)',(uid(),job_id,job['script_id'],json.dumps(item,ensure_ascii=False),'pending',None,now()))
            c.execute("UPDATE learning_jobs SET status='completed',finished_at=? WHERE id=?",(now(),job_id))

    def _memories(self,c,script=None,include_disabled=False):
        result=rows(c.execute('SELECT m.*,f.name content_form_name,v.id version_id,v.number,v.payload,v.created_at updated_at FROM learned_memories m JOIN learned_memory_versions v ON v.id=m.current_version_id LEFT JOIN content_forms f ON f.id=m.content_form_id ORDER BY v.created_at DESC,v.rowid DESC'))
        result=[effective_memory(dict(m,**json.loads(m.pop('payload')))) for m in result]
        if script:
            result=[m for m in result if m['scope']=='personal' or (m['project_id']==script['project_id'] and (
                m['scope']=='project' or
                (m['scope']=='content_form' and m['content_form_id']==script.get('content_form_id')) or
                (m['scope']=='creator' and m['creator_id']==script['creator_id'] and (not m['content_form_id'] or m['content_form_id']==script.get('content_form_id')))))]
            result=[project_memory(m,script['project_id']) for m in result]
        if not include_disabled:result=[m for m in result if m['enabled']]
        return result

    def project_memories(self, project_id, include_disabled=False):
        with self.db() as c:
            self.one(c,'projects',project_id)
            visible = (project_memory(m,project_id) for m in self._memories(c,include_disabled=include_disabled))
            return [m for m in visible if m is not None]

    @staticmethod
    def scope_run_memories(item):
        snap=item['snapshot']
        project_id=item.get('project_id') or (snap.get('script') or {}).get('project_id')
        def visible(items):
            projected=(project_memory(m,project_id) for m in items if isinstance(m,dict))
            return [m for m in projected if m is not None]
        if 'memory_catalog' in snap:snap['memory_catalog']=visible(snap['memory_catalog'])
        for step in item.get('steps',[]):
            if snap.get('legacy_private_reply') and step['stage'] in REPLY_STAGES:
                step['content']=PRIVATE_REPLY_NOTICE
            if step['stage']!='审稿经验检索':continue
            try:
                recall=json.loads(step['content'])
                recall['memories']=visible(recall['memories'])
            except (ValueError,KeyError,TypeError):
                recall=dict(method='历史检索记录',notice='旧记录的经验格式无法核对。',memories=[])
            step['content']=json.dumps(recall,ensure_ascii=False)
        return item

    def learning_state(self,script_id):
        with self.db() as c:
            script=self.one(c,'scripts',script_id)
            candidates=rows(c.execute("SELECT m.*,j.version_id,j.source_kind,j.source_id,j.evidence FROM memory_candidates m JOIN learning_jobs j ON j.id=m.job_id WHERE m.script_id=? AND m.status='pending' ORDER BY m.created_at,m.rowid",(script_id,)))
            for item in candidates:
                item.update(json.loads(item.pop('payload')));item['evidence']=json.loads(item['evidence'])
                if item['scope']=='personal' and limits_project_sharing(item['evidence']['human_text']):item['scope']='project'
            jobs=[self._decode_job(j) for j in rows(c.execute('SELECT * FROM learning_jobs WHERE script_id=? ORDER BY created_at DESC,rowid DESC LIMIT 12',(script_id,)))]
            return dict(candidates=candidates,memories=self._memories(c,script,True),jobs=jobs,receipts=self.explicit_memory_receipts(c,script_id))

    def memory(self,memory_id,script_id=None):
        with self.db() as c:
            m=self.one(c,'learned_memories',memory_id)
            project_id=self.one(c,'scripts',script_id)['project_id'] if script_id else None
            versions=rows(c.execute('SELECT * FROM learned_memory_versions WHERE memory_id=? ORDER BY number',(memory_id,)))
            visible=[]
            for v in versions:
                raw=self._memory_payload(c,memory_id,v['payload'])
                view=project_memory(dict(m,**raw),project_id or (m['project_id'] if not script_id else None))
                if v['id']==m['current_version_id']:
                    if view is None:raise ValidationError('这条经验不在当前项目范围内')
                    scope=view['scope']
                if view is not None:
                    payload={k:view[k] for k in ('title','content','enabled','source')}
                    if not script_id:payload['source']={}
                    visible.append(dict(v,payload=payload))
            return dict(m,scope=scope,versions=visible)

    @staticmethod
    def _memory_payload(c,memory_id,encoded):
        payload=json.loads(encoded)
        if 'scope' not in payload:
            legacy=c.execute('SELECT binding FROM learned_memory_legacy_scopes WHERE memory_id=?',(memory_id,)).fetchone()
            if legacy:payload.update(json.loads(legacy['binding']))
        return payload

    def _memory_revision(self,c,memory_id,payload):
        item=self.one(c,'learned_memories',memory_id)
        binding={k:payload.get(k,item[k]) for k in SCOPE_FIELDS}
        if any(item[k]!=binding[k] for k in SCOPE_FIELDS):
            # Old records used a single scope on their parent. Preserve it once
            # for historical reads without rewriting the immutable revisions.
            c.execute('INSERT OR IGNORE INTO learned_memory_legacy_scopes VALUES (?,?)',(memory_id,json.dumps({k:item[k] for k in SCOPE_FIELDS})))
        payload=dict(payload,**binding)
        version_id=uid();number=c.execute('SELECT COALESCE(MAX(number),0)+1 FROM learned_memory_versions WHERE memory_id=?',(memory_id,)).fetchone()[0]
        c.execute('INSERT INTO learned_memory_versions VALUES (?,?,?,?,?)',(version_id,memory_id,number,json.dumps(payload,ensure_ascii=False),now()))
        c.execute('UPDATE learned_memories SET scope=?,project_id=?,creator_id=?,content_form_id=?,current_version_id=? WHERE id=?',(*binding.values(),version_id,memory_id))
        return next(m for m in self._memories(c,include_disabled=True) if m['id']==memory_id)

    def confirm_candidate(self,candidate_id,data):
        with self.db(True) as c:
            item=self.one(c,'memory_candidates',candidate_id)
            if item['status']=='confirmed':
                current=next(m for m in self._memories(c,include_disabled=True) if m['id']==item['memory_id'])
                changed=any(k in data and data[k]!=current[k] for k in ('title','content','scope'))
                if changed or not current['enabled'] or (data.get('replace_id') and data['replace_id']!=current['id']):
                    raise Conflict('这条候选已在其他窗口确认或修改，请刷新后核对经验')
                current_script=self.one(c,'scripts',item['script_id'])
                current=project_memory(current,current_script['project_id'])
                if current is None:raise Conflict('这条经验适用范围已改变，请刷新后核对')
                return current
            if item['status']!='pending':raise Conflict('这条候选已经忽略，请刷新查看')
            proposal=json.loads(item['payload']);job=self._decode_job(self.one(c,'learning_jobs',item['job_id']));script=self.one(c,'scripts',item['script_id'])
            if proposal['scope']=='personal' and limits_project_sharing(job['evidence']['human_text']):proposal['scope']='project'
            scope=data.get('scope',proposal['scope'])
            binding=memory_scope(scope,job['evidence']);_,project,creator,form_id=binding
            if form_id:
                form=self.one(c,'content_forms',form_id)
                if form['project_id']!=project:raise ValidationError('内容形式不属于经验来源项目')
            payload=dict(title=required(data.get('title',proposal['title']),'经验标题',120),content=required(data.get('content',proposal['content']),'经验内容',1500),enabled=True,source=dict(script_id=script['id'],version_id=job['version_id'],source_kind=job['source_kind'],source_id=job['source_id'],quote=proposal['quote'],**job['evidence']))
            memory_id=data.get('replace_id');result=None
            if memory_id:
                old=self.one(c,'learned_memories',memory_id)
                prior=json.loads(self.one(c,'learned_memory_versions',old['current_version_id'])['payload'])
                old=effective_memory(dict(old,**prior))
                if memory_scope(old['scope'],old)!=binding:raise ValidationError('只能替换同一适用范围的经验')
                if data.get('base_version_id')!=old['current_version_id']:raise Conflict('经验已有新版本，请重新核对后替换')
                payload.update(zip(SCOPE_FIELDS,binding))
            else:
                matching=[m for m in self._memories(c,include_disabled=True) if memory_scope(m['scope'],m)==binding and normalise(m['content'])==normalise(payload['content'])]
                if matching:
                    if not matching[0]['enabled']:raise Conflict('相同经验已停用，请在管理经验中核对后启用')
                    memory_id=matching[0]['id'];result=matching[0]
                else:
                    memory_id=uid();c.execute('INSERT INTO learned_memories (id,scope,project_id,creator_id,current_version_id,created_at,content_form_id) VALUES (?,?,?,?,?,?,?)',(memory_id,scope,project,creator,None,now(),form_id))
            if result is None:result=self._memory_revision(c,memory_id,payload)
            c.execute("UPDATE memory_candidates SET status='confirmed',memory_id=? WHERE id=?",(memory_id,candidate_id))
            self.event(c,script['project_id'],script['id'],'确认审稿经验',payload['title'])
            return project_memory(result,script['project_id'])

    def dismiss_candidate(self,candidate_id):
        with self.db(True) as c:
            item=self.one(c,'memory_candidates',candidate_id)
            if item['status']=='confirmed':raise Conflict('该经验已确认，请在管理经验中停用')
            c.execute("UPDATE memory_candidates SET status='dismissed' WHERE id=?",(candidate_id,))
        return dict(ok=True)

    def update_memory(self,memory_id,data):
        with self.db(True) as c:
            item=self.one(c,'learned_memories',memory_id)
            if data.get('base_version_id')!=item['current_version_id']:raise Conflict('经验已有新版本，请刷新后修改')
            old=json.loads(self.one(c,'learned_memory_versions',item['current_version_id'])['payload'])
            current=effective_memory(dict(item,**old))
            script_id=data.get('script_id')
            project=self.one(c,'scripts',script_id)['project_id'] if script_id else current.get('project_id')
            if data.get('project_id'):
                project=self.one(c,'projects',data['project_id'])['id']
                if script_id or set(data)-{'id','project_id','enabled','base_version_id'}:
                    raise ValidationError('项目经验列表仅支持移除和恢复经验。')
            if project_memory(current,project) is None:raise ValidationError('这条经验不在当前项目范围内')
            enabled=data.get('enabled',old['enabled'])
            if not isinstance(enabled,bool):raise ValidationError('经验启用状态不正确')
            payload=dict(old,title=required(data.get('title',old['title']),'经验标题',120),content=required(data.get('content',old['content']),'经验内容',1500),enabled=enabled)
            if 'enabled' in data:
                payload['removed_by_user']=not enabled
            if 'scope' in data and data['scope']!=current['scope']:
                if not script_id or project!=(old.get('source') or {}).get('project_id'):
                    raise ValidationError('请在经验的来源项目中修改适用范围')
                binding=memory_scope(data['scope'],old['source'])
                if any(m['id']!=memory_id and memory_scope(m['scope'],m)==binding and normalise(m['content'])==normalise(payload['content']) for m in self._memories(c,include_disabled=True)):
                    raise Conflict('所选范围已经有相同经验')
                payload.update(zip(SCOPE_FIELDS,binding))
                payload['scope_confirmed']=True
            result=self._memory_revision(c,memory_id,payload)
            self.event(c,item['project_id'],None,'更新审稿经验',payload['title'])
            view=project_memory(result,project)
            if view is None:raise ValidationError('这条经验不在当前项目范围内')
            if not script_id:view=dict(view,source={})
            return view
