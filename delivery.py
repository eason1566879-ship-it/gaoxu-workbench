"""Version-bound feedback collection, immutable submissions and approval evidence."""
import hashlib,json,urllib.parse,re
from domain import ValidationError,Conflict,uid,now,required,rows

def document_link(url):
    url=required(url,'飞书链接',2000);p=urllib.parse.urlsplit(url)
    if p.scheme!='https' or p.username or p.password or p.port or not p.hostname or not p.hostname.endswith('.feishu.cn'):raise ValidationError('请输入 HTTPS 飞书中国区文档链接（feishu.cn）')
    m=re.fullmatch(r'/(docx|docs|sheets|file|wiki)/([A-Za-z0-9_-]+)/?',p.path)
    if not m:raise ValidationError('支持文档、表格、文件或知识库页面链接')
    kind={'docs':'doc','sheets':'sheet'}.get(m[1],m[1])
    return urllib.parse.urlunsplit((p.scheme,p.netloc,p.path,'','')),kind,m[2]

class DeliveryMixin:
    @staticmethod
    def init_delivery(c):
        c.executescript('''
        CREATE TABLE IF NOT EXISTS feedback_rounds(id TEXT PRIMARY KEY,script_id TEXT NOT NULL REFERENCES scripts(id),number INTEGER NOT NULL,phase TEXT NOT NULL,source_version_id TEXT NOT NULL REFERENCES versions(id),status TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 0,snapshot TEXT,created_at TEXT NOT NULL,sealed_at TEXT,UNIQUE(script_id,number));
        CREATE UNIQUE INDEX IF NOT EXISTS collecting_round_per_version
            ON feedback_rounds(script_id,source_version_id) WHERE status='collecting';
        DROP INDEX IF EXISTS collecting_round;
        CREATE TABLE IF NOT EXISTS feedback_sources(id TEXT PRIMARY KEY,script_id TEXT NOT NULL REFERENCES scripts(id),url TEXT NOT NULL,file_type TEXT NOT NULL,file_token TEXT NOT NULL,owner TEXT NOT NULL,identity TEXT NOT NULL,status TEXT NOT NULL,message TEXT NOT NULL,last_attempt TEXT,last_success TEXT,UNIQUE(script_id,url));
        CREATE TABLE IF NOT EXISTS feedback_items(id TEXT PRIMARY KEY,round_id TEXT NOT NULL REFERENCES feedback_rounds(id),source_id TEXT REFERENCES feedback_sources(id),external_id TEXT,current_revision_id TEXT,created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS feedback_item_by_comment ON feedback_items(round_id,source_id,external_id) WHERE source_id IS NOT NULL;
        CREATE TABLE IF NOT EXISTS feedback_submissions(request_id TEXT PRIMARY KEY,round_id TEXT NOT NULL REFERENCES feedback_rounds(id) ON DELETE CASCADE,fingerprint TEXT NOT NULL,result TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS feedback_revisions(id TEXT PRIMARY KEY,item_id TEXT NOT NULL REFERENCES feedback_items(id),payload TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS feedback_remote(source_id TEXT NOT NULL REFERENCES feedback_sources(id),external_id TEXT NOT NULL,fingerprint TEXT NOT NULL,item_id TEXT NOT NULL REFERENCES feedback_items(id),PRIMARY KEY(source_id,external_id));
        CREATE TABLE IF NOT EXISTS feedback_evidence(id TEXT PRIMARY KEY,round_id TEXT NOT NULL REFERENCES feedback_rounds(id),name TEXT NOT NULL,mime TEXT NOT NULL,content BLOB NOT NULL,created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS evidence_round_name ON feedback_evidence(round_id,name);
        CREATE TABLE IF NOT EXISTS delivery_confirmations(id TEXT PRIMARY KEY,script_id TEXT NOT NULL REFERENCES scripts(id),phase TEXT NOT NULL,version_id TEXT NOT NULL REFERENCES versions(id),note TEXT NOT NULL,created_at TEXT NOT NULL);
        ''')
        for table in ('feedback_revisions','feedback_evidence','delivery_confirmations'):
            for action in ('UPDATE','DELETE'):c.execute(f"CREATE TRIGGER IF NOT EXISTS immutable_{table}_{action} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'历史记录不可修改'); END")

    @staticmethod
    def feedback_receipt(c,request_id,payload):
        if request_id is None:return None,None
        required(request_id,'意见提交编号',100)
        fingerprint=hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        row=c.execute('SELECT fingerprint,result FROM feedback_submissions WHERE request_id=?',(request_id,)).fetchone()
        if row and row['fingerprint']!=fingerprint:raise Conflict('该次提交的意见已经保存，内容已变化，请核对本轮记录后再提交。')
        return fingerprint,json.loads(row['result']) if row else None

    @staticmethod
    def save_feedback_receipt(c,request_id,round_id,fingerprint,result):
        if request_id is not None:
            c.execute('INSERT INTO feedback_submissions VALUES (?,?,?,?)',(request_id,round_id,fingerprint,json.dumps(result,ensure_ascii=False)))

    def new_round(self,script_id,phase,base_version_id=None,first_feedback=None,source_version_id=None,request_id=None,*,join_collecting=False):
        if phase not in ('script','production'):raise ValidationError('请选择脚本或成片阶段')
        with self.db(True) as c:
            intent=['new',script_id,phase,base_version_id,source_version_id,first_feedback]
            if join_collecting:intent.append('join_collecting')
            fingerprint,previous=self.feedback_receipt(c,request_id,intent)
            if previous:return previous
            self.ensure_script_writable(c,script_id)
            script=self.one(c,'scripts',script_id)
            if base_version_id is not None and script['current_version_id']!=base_version_id:raise Conflict('稿件已有新版本，请刷新并确认客户所看的版本后创建轮次')
            source_version_id = script['current_version_id'] if source_version_id is None else source_version_id
            if not c.execute('SELECT 1 FROM versions WHERE id=? AND script_id=?',(source_version_id,script_id)).fetchone():
                raise ValidationError('请选择本稿件中客户查看的版本')
            existing=c.execute("SELECT * FROM feedback_rounds WHERE script_id=? AND source_version_id=? AND status='collecting'",(script_id,source_version_id)).fetchone()
            if existing:
                if not (join_collecting and first_feedback is not None and existing['phase']==phase):
                    raise Conflict('客户查看的这个版本已有收集中的轮次，请核对阶段后在该轮继续录入意见。')
                item=dict(existing)
            else:
                number=c.execute('SELECT COALESCE(MAX(number),0)+1 FROM feedback_rounds WHERE script_id=?',(script_id,)).fetchone()[0]
                item=dict(id=uid(),script_id=script_id,number=number,phase=phase,source_version_id=source_version_id,status='collecting',revision=0,snapshot=None,created_at=now(),sealed_at=None)
                c.execute('INSERT INTO feedback_rounds VALUES (:id,:script_id,:number,:phase,:source_version_id,:status,:revision,:snapshot,:created_at,:sealed_at)',item)
                self.event(c,script['project_id'],script_id,'创建反馈轮次',f'第 {number} 轮 · {phase}')
            if first_feedback is not None:
                self._write_feedback(c,item,first_feedback)
                item['revision']+=1
            self.save_feedback_receipt(c,request_id,item['id'],fingerprint,item)
        return item

    def writable_round(self,c,round_id):
        record = self.one(c,'feedback_rounds',round_id)
        self.ensure_script_writable(c,record['script_id'])
        return record

    def discard_empty_round(self,round_id,base_revision):
        with self.db(True) as c:
            r=self.writable_round(c,round_id)
            if r['status']!='collecting' or r['revision']!=base_revision:
                raise Conflict('本轮已发生变化，请刷新后核对')
            if (c.execute('SELECT 1 FROM feedback_items WHERE round_id=?',(round_id,)).fetchone()
                    or c.execute('SELECT 1 FROM feedback_evidence WHERE round_id=?',(round_id,)).fetchone()):
                raise Conflict('本轮已有意见或附件，请保留并整理')
            script=self.one(c,'scripts',r['script_id'])
            c.execute('DELETE FROM feedback_rounds WHERE id=?',(round_id,))
            self.event(c,script['project_id'],script['id'],'撤销空反馈轮次',f"第 {r['number']} 轮")
            return dict(discarded=True)

    def _round_items(self,c,round_id):
        items=rows(c.execute('SELECT i.*,v.id revision_id,v.payload FROM feedback_items i JOIN feedback_revisions v ON v.id=i.current_revision_id WHERE i.round_id=? ORDER BY i.created_at,i.rowid',(round_id,)))
        for item in items:item.update(json.loads(item.pop('payload')))
        return items

    def _feedback_payload(self,data):
        result=dict(text=required(data.get('text'),'客户意见',20000),quote=str(data.get('quote',''))[:10000],location=str(data.get('location',''))[:500],status=data.get('status','pending'),confirmed=bool(data.get('confirmed',True)),evidence_id=data.get('evidence_id') or None,origin=data.get('origin','manual'),remote_resolved=bool(data.get('resolved',False)),author=str(data.get('author',''))[:200])
        if result['status'] not in ('pending','done','partial','unclear','ignored'):raise ValidationError('反馈状态不正确')
        if 'raw' in data:result['raw']=data['raw']
        return result

    def _write_feedback(self,c,r,data,item_id=None,source_id=None,external_id=None):
        if r['status']!='collecting':raise ValidationError('这一轮已冻结，请创建下一轮收集新意见')
        payload=self._feedback_payload(data)
        if payload['evidence_id']:
            evidence = c.execute('SELECT round_id FROM feedback_evidence WHERE id=?',(payload['evidence_id'],)).fetchone()
            if not evidence or evidence['round_id']!=r['id']:raise ValidationError('反馈证据不属于当前轮次')
        if not item_id:
            item_id=uid();c.execute('INSERT INTO feedback_items VALUES (?,?,?,?,?,?)',(item_id,r['id'],source_id,external_id,None,now()))
        revision=uid();c.execute('INSERT INTO feedback_revisions VALUES (?,?,?,?)',(revision,item_id,json.dumps(payload,ensure_ascii=False),now()))
        c.execute('UPDATE feedback_items SET current_revision_id=? WHERE id=?',(revision,item_id))
        c.execute('UPDATE feedback_rounds SET revision=revision+1 WHERE id=?',(r['id'],))
        return dict(id=item_id,revision_id=revision,**payload)

    def add_feedback(self,round_id,data,request_id=None):
        with self.db(True) as c:
            fingerprint,previous=self.feedback_receipt(c,request_id,['item',round_id,self._feedback_payload(data)])
            if previous:return previous
            item=self._write_feedback(c,self.writable_round(c,round_id),data)
            self.save_feedback_receipt(c,request_id,round_id,fingerprint,item)
            return item

    def edit_feedback(self,item_id,base_revision_id,data):
        with self.db(True) as c:
            item=self.one(c,'feedback_items',item_id)
            if item['current_revision_id']!=base_revision_id:raise Conflict('意见已更新，请刷新后重试')
            payload=json.loads(self.one(c,'feedback_revisions',base_revision_id)['payload'])
            payload.update({k:data[k] for k in ('text','quote','location','evidence_id') if k in data})
            payload.update(confirmed=True,resolved=payload.get('remote_resolved',False))
            return self._write_feedback(c,self.writable_round(c,item['round_id']),payload,item_id)

    def set_feedback_status(self,item_id,status,base_revision_id,confirmed=None):
        with self.db(True) as c:
            item=self.one(c,'feedback_items',item_id)
            self.writable_round(c,item['round_id'])
            if item['current_revision_id']!=base_revision_id:raise Conflict('意见已有更新，请刷新后操作')
            payload=json.loads(self.one(c,'feedback_revisions',base_revision_id)['payload'])
            payload['status']=status
            if confirmed is not None:payload['confirmed']=bool(confirmed)
            payload=self._feedback_payload(dict(payload,resolved=payload['remote_resolved']))
            revision=uid();c.execute('INSERT INTO feedback_revisions VALUES (?,?,?,?)',(revision,item_id,json.dumps(payload,ensure_ascii=False),now()))
            c.execute('UPDATE feedback_items SET current_revision_id=? WHERE id=?',(revision,item_id))
            c.execute('UPDATE feedback_rounds SET revision=revision+1 WHERE id=?',(item['round_id'],))
        return dict(id=item_id,revision_id=revision,**payload)

    def seal_round(self,round_id,base_revision):
        with self.db(True) as c:
            r=self.writable_round(c,round_id)
            if r['status']!='collecting':raise Conflict('本轮已整理完成，请刷新查看')
            if r['revision']!=base_revision:raise Conflict('反馈刚有更新，请刷新并检查后提交')
            items=self._round_items(c,round_id)
            if any(not i['confirmed'] for i in items):raise ValidationError('请先核对 AI 整理的待确认意见')
            evidence_ids={e['id'] for e in c.execute('SELECT id FROM feedback_evidence WHERE round_id=?',(round_id,))}
            if evidence_ids-{i.get('evidence_id') for i in items}:raise ValidationError('还有反馈文件未整理，请为每份文件录入意见或记录无需修改的说明')
            if not items:raise ValidationError('请先录入本轮客户意见')
            snap=dict(id=r['id'],number=r['number'],phase=r['phase'],source_version_id=r['source_version_id'],items=items,approved_script=self.approved_script(c,r['script_id']))
            c.execute("UPDATE feedback_rounds SET status='ready',snapshot=?,sealed_at=? WHERE id=?",(json.dumps(snap,ensure_ascii=False),now(),round_id))
        return dict(r,status='ready',snapshot=snap)

    def add_source(self,script_id,url,owner,identity):
        url,kind,token=document_link(url)
        if owner not in ('ours','client') or identity not in ('app','user'):raise ValidationError('请选择文档归属与读取身份')
        with self.db(True) as c:
            self.ensure_script_writable(c,script_id)
            old=c.execute("SELECT * FROM feedback_sources WHERE script_id=? AND rtrim(url,'/')=rtrim(?,'/') ORDER BY rowid LIMIT 1",(script_id,url)).fetchone()
            if old:
                if (old['owner'],old['identity'])==(owner,identity):return dict(old)
                c.execute("UPDATE feedback_sources SET owner=?,identity=?,status='unverified',message='读取身份已更新，请同步验证' WHERE id=?",(owner,identity,old['id']));return self.one(c,'feedback_sources',old['id'])
            source=dict(id=uid(),script_id=script_id,url=url,file_type=kind,file_token=token,owner=owner,identity=identity,status='unverified',message='尚未验证读取权限',last_attempt=None,last_success=None)
            c.execute('INSERT INTO feedback_sources VALUES (:id,:script_id,:url,:file_type,:file_token,:owner,:identity,:status,:message,:last_attempt,:last_success)',source)
        return source

    def source(self,source_id):
        with self.db() as c:return self.one(c,'feedback_sources',source_id)

    def sync_failure(self,source_id,message):
        with self.db(True) as c:
            source=self.one(c,'feedback_sources',source_id)
            self.ensure_script_writable(c,source['script_id'])
            c.execute("UPDATE feedback_sources SET status='error',message=?,last_attempt=? WHERE id=?",(message[:500],now(),source_id))

    def sync_feedback(self,source_id,round_id,comments):
        result=dict(added=0,updated=0,unchanged=0)
        with self.db(True) as c:
            src=self.one(c,'feedback_sources',source_id);r=self.writable_round(c,round_id)
            if src['script_id']!=r['script_id']:raise ValidationError('飞书文档与反馈轮次不属于同一任务')
            if r['status']!='collecting':raise ValidationError('请在收集中的轮次同步意见')
            for comment in comments:
                external=required(comment.get('external_id'),'评论编号',200)
                fingerprint=hashlib.sha256(json.dumps(comment,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
                old=c.execute('SELECT * FROM feedback_remote WHERE source_id=? AND external_id=?',(source_id,external)).fetchone()
                if old and old['fingerprint']==fingerprint:result['unchanged']+=1;continue
                item=c.execute('''SELECT id,current_revision_id FROM feedback_items
                    WHERE round_id=? AND source_id=? AND external_id=? ORDER BY rowid DESC LIMIT 1''',
                    (round_id,source_id,external)).fetchone() if old else None
                item_id=item['id'] if item else None
                data = dict(comment,origin='feishu')
                if item_id:
                    previous = self.one(c,'feedback_revisions',item['current_revision_id'])
                    data['evidence_id'] = json.loads(previous['payload']).get('evidence_id')
                saved=self._write_feedback(c,r,data,item_id,source_id,external)
                c.execute('INSERT INTO feedback_remote VALUES (?,?,?,?) ON CONFLICT(source_id,external_id) DO UPDATE SET fingerprint=excluded.fingerprint,item_id=excluded.item_id',(source_id,external,fingerprint,saved['id']))
                result['updated' if item_id else 'added']+=1
            c.execute("UPDATE feedback_sources SET status='connected',message=?,last_attempt=?,last_success=? WHERE id=?",(f'评论与回复读取完成，共 {len(comments)} 条评论主题',now(),now(),source_id))
        return result

    def add_evidence(self,round_id,name,blob,mime):
        if not blob or len(blob)>8_000_000:raise ValidationError('反馈文件最多 8 MB')
        name=required(name,'文件名',255).replace('\\','/').split('/')[-1]
        with self.db(True) as c:
            r=self.writable_round(c,round_id)
            existing=c.execute('''SELECT id,round_id,name,mime,created_at FROM feedback_evidence
                WHERE round_id=? AND name=? AND content=? LIMIT 1''',(round_id,name,blob)).fetchone()
            if existing:return dict(existing,already_saved=True)
            if r['status']!='collecting':raise ValidationError('请先创建新的反馈轮次')
            e=dict(id=uid(),round_id=round_id,name=name,mime=mime,created_at=now())
            c.execute('INSERT INTO feedback_evidence VALUES (?,?,?,?,?,?)',(e['id'],round_id,name,mime,blob,e['created_at']))
            c.execute('UPDATE feedback_rounds SET revision=revision+1 WHERE id=?',(round_id,))
        return e

    def evidence(self,evidence_id):
        with self.db() as c:item=self.one(c,'feedback_evidence',evidence_id)
        blob=item.pop('content');return item,blob

    def confirm_delivery(self,script_id,phase,version_id,note,base_revision=None,base_version_id=None,base_confirmation_id=None,base_feedback=None):
        if phase not in ('script','final'):raise ValidationError('确认阶段不正确')
        note=required(note,'客户确认依据',2000)
        with self.db(True) as c:
            self.ensure_script_writable(c,script_id)
            script=self.one(c,'scripts',script_id);v=self.one(c,'versions',version_id)
            if v['script_id']!=script_id:raise ValidationError('不能确认其他任务的版本')
            if script['current_version_id']!=(base_version_id if base_version_id is not None else version_id):
                raise Conflict('当前已有更新版本，请核对后确认')
            if phase=='final' and version_id!=script['current_version_id']:
                raise Conflict('请核对并确认当前成片，归档版本必须与当前版本一致')
            if phase=='final' and base_feedback is not None:
                self.check_archive_feedback(c,script_id,base_feedback)
            if base_confirmation_id is not None:
                latest=c.execute('SELECT id FROM delivery_confirmations WHERE script_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1',(script_id,)).fetchone()
                if (latest['id'] if latest else '')!=base_confirmation_id:
                    raise Conflict('已有新的客户确认，请刷新并核对拍摄基准后重新登记')
            state = self.script_lifecycle(c, script_id)
            if base_revision is not None and (type(base_revision) is not int or base_revision != state['lifecycle_revision']):
                raise Conflict('稿件状态已变化，请重新核对后记录确认')
            item=dict(id=uid(),script_id=script_id,phase=phase,version_id=version_id,note=note,created_at=now())
            c.execute('INSERT INTO delivery_confirmations VALUES (:id,:script_id,:phase,:version_id,:note,:created_at)',item)
            if phase=='final':self._change_archive_state(c, script, state, 'finish')
            self.event(c,script['project_id'],script_id,'记录客户确认',note)
        return item

    def round_origin(self,c,version_id):
        read=self.current_source_read(c,{'current_version_id':version_id})
        if read:
            source=json.loads(read['source'])
            identity=read['identity']
        else:
            row=c.execute("SELECT json_extract(payload,'$.source') FROM version_packages WHERE version_id=?",(version_id,)).fetchone()
            source=json.loads(row[0]) if row and row[0] else {}
            identity=None
        if source.get('kind')=='feishu' and source.get('url'):
            return dict(url=source['url'],identity=identity)

    def delivery(self,script_id):
        with self.db() as c:
            self.one(c,'scripts',script_id)
            result=dict(rounds=rows(c.execute('SELECT * FROM feedback_rounds WHERE script_id=? ORDER BY number DESC',(script_id,))),sources=rows(c.execute('SELECT * FROM feedback_sources WHERE script_id=?',(script_id,))),confirmations=rows(c.execute('SELECT * FROM delivery_confirmations WHERE script_id=? ORDER BY created_at DESC,rowid DESC',(script_id,))))
            for r in result['rounds']:
                if r['status']=='collecting':
                    r['origin']=self.round_origin(c,r['source_version_id'])
                r['snapshot']=json.loads(r['snapshot']) if r['snapshot'] else None
                r['items']=self._round_items(c,r['id'])
                for i in r['items']:
                    i['history']=rows(c.execute('SELECT * FROM feedback_revisions WHERE item_id=? ORDER BY created_at,rowid',(i['id'],)))
                    for h in i['history']:h['payload']=json.loads(h['payload'])
                r['evidence']=rows(c.execute('SELECT id,round_id,name,mime,created_at FROM feedback_evidence WHERE round_id=?',(r['id'],)))
        return result

    def feedback_snapshot(self,c,script_id,round_id):
        if not round_id:return None
        r=self.one(c,'feedback_rounds',round_id)
        if r['script_id']!=script_id:raise ValidationError('反馈轮次不属于当前任务')
        if r['status']!='ready':raise ValidationError('请先收齐并确认本轮反馈，再开始审核')
        snap=json.loads(r['snapshot'])
        source=self.one(c,'versions',r['source_version_id']);script=self.one(c,'scripts',script_id)
        snap['source_package']=self.package_for(c,source,script)
        snap['current_statuses']={i['id']:i['status'] for i in self._round_items(c,round_id)}
        return snap

    def approved_script(self,c,script_id):
        baseline=c.execute("SELECT * FROM delivery_confirmations WHERE script_id=? AND phase='script' ORDER BY created_at DESC,rowid DESC LIMIT 1",(script_id,)).fetchone()
        if baseline:
            version=self.one(c,'versions',baseline['version_id']);script=self.one(c,'scripts',script_id)
            return dict(baseline,package=self.package_for(c,version,script))
        return None

    def add_feedback_proposals(self,round_id,evidence_id,proposals):
        with self.db(True) as c:
            r=self.writable_round(c,round_id)
            if self.one(c,'feedback_evidence',evidence_id)['round_id']!=round_id:raise ValidationError('证据不属于当前轮次')
            if any(i.get('evidence_id')==evidence_id and i.get('origin')=='ai' for i in self._round_items(c,round_id)):raise Conflict('这份证据已整理过，请核对已有意见，避免重复添加')
            return [self._write_feedback(c,r,dict(p,evidence_id=evidence_id,origin='ai',confirmed=False,status='pending')) for p in proposals]
