"""Human finish/archive, reopen, and explicit permanent deletion."""
from domain import Conflict, ValidationError, now


class ScriptLifecycleMixin:
    @staticmethod
    def init_script_lifecycle(c):
        c.execute('''CREATE TABLE IF NOT EXISTS script_lifecycle(
            script_id TEXT PRIMARY KEY REFERENCES scripts(id), archived_at TEXT,
            finalized_version_id TEXT REFERENCES versions(id),
            revision INTEGER NOT NULL DEFAULT 0)''')

    @staticmethod
    def script_lifecycle(c,script_id):
        row=c.execute('SELECT archived_at,finalized_version_id,revision AS lifecycle_revision FROM script_lifecycle WHERE script_id=?',(script_id,)).fetchone()
        return dict(row) if row else dict(archived_at=None,finalized_version_id=None,lifecycle_revision=0)

    def ensure_script_writable(self,c,script_id):
        state=self.script_lifecycle(c,script_id)
        if state['archived_at'] or self.one(c,'scripts',script_id)['status']=='approved':raise Conflict('稿件已归档，请先点击“继续修改”')

    def _change_archive_state(self, c, script, state, action):
        if c.execute("SELECT 1 FROM runs WHERE script_id=? AND status IN ('queued','running')", (script['id'],)).fetchone():
            raise Conflict('稿件正在审稿，请等待任务完成后再操作')
        closed = state['archived_at'] or script['status'] == 'approved'
        if action == 'finish':
            if closed: raise Conflict('稿件已归档')
            state.update(archived_at=now(), finalized_version_id=script['current_version_id'])
            script['status'] = 'approved'
        else:
            if not closed: raise Conflict('稿件仍在进行中')
            state['archived_at'] = None
            script['status'] = 'draft'
        state['lifecycle_revision'] += 1
        c.execute('''INSERT INTO script_lifecycle VALUES (?,?,?,?) ON CONFLICT(script_id) DO UPDATE SET
            archived_at=excluded.archived_at, finalized_version_id=excluded.finalized_version_id, revision=excluded.revision''',
            (script['id'], state['archived_at'], state['finalized_version_id'], state['lifecycle_revision']))
        c.execute('UPDATE scripts SET status=?,updated_at=? WHERE id=?', (script['status'], now(), script['id']))

    @staticmethod
    def check_archive_feedback(c,script_id,reviewed):
        current=[list(row) for row in c.execute(
            'SELECT id,status,revision FROM feedback_rounds WHERE script_id=? ORDER BY number DESC',(script_id,))]
        if current!=reviewed:
            raise Conflict('客户意见在打开确认窗口后有更新。请核对最新轮次与意见后重新决定是否归档。')

    def set_script_lifecycle(self,script_id,action,base_version_id,base_revision,base_feedback=None):
        names={'finish':'内部归档','reopen':'继续修改','delete':'彻底删除'}
        if action not in names:raise ValidationError('不支持的稿件操作')
        if type(base_revision) is not int:raise ValidationError('请刷新后重新操作稿件')
        with self.db(True) as c:
            script=self.one(c,'scripts',script_id);state=self.script_lifecycle(c,script_id)
            if script['current_version_id']!=base_version_id or state['lifecycle_revision']!=base_revision:
                raise Conflict('稿件内容或状态已有变化，请刷新后再操作')
            if action=='delete':
                from script_purge import purge_script
                counts=purge_script(self,c,script_id)
            else:
                if action=='finish' and base_feedback is not None:self.check_archive_feedback(c,script_id,base_feedback)
                self._change_archive_state(c, script, state, action)
                self.event(c,script['project_id'],script_id,names[action],f"{script['title']} · {base_version_id}")
        if action=='delete':
            self.media_uploads.discard(script_id)
            from script_purge import reclaim_database
            return dict(id=script_id,deleted=True,removed=counts,space_reclaimed=reclaim_database(self.path))
        return dict(id=script_id,status=script['status'],**state)
