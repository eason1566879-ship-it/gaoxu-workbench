"""Local delivery API. All external reads require an explicit sync request."""
from domain import Conflict, ValidationError, required
from feedback_ai import organise_evidence,extract_text

def post(server,path,d):
    store=server.store
    if path in ('/api/feedback/rounds','/api/feedback/first-item'):
        base=required(d.get('base_version_id'),'打开表单时的稿件版本')
        feedback={name:d.get(name,'') for name in ('text','location','quote')} if path.endswith('/first-item') else None
        return store.new_round(d['script_id'],d['phase'],base,first_feedback=feedback,source_version_id=d.get('source_version_id'),
                               request_id=d.get('request_id'),join_collecting=feedback is not None and d.get('join_collecting') is True)
    if path=='/api/feedback/items':return store.add_feedback(d['round_id'],d,request_id=d.get('request_id'))
    if path=='/api/feedback/discard-empty':return store.discard_empty_round(d['id'],d['base_revision'])
    if path=='/api/feedback/update':return store.edit_feedback(d['id'],d['base_revision_id'],d)
    if path=='/api/feedback/status':return store.set_feedback_status(d['id'],d['status'],d['base_revision_id'],d.get('confirmed'))
    if path=='/api/feedback/seal':return store.seal_round(d['id'],d['base_revision'])
    if path=='/api/feedback/sources':return store.add_source(d['script_id'],d['url'],d['owner'],d['identity'])
    if path=='/api/feedback/sync':
        source=store.source(d['source_id'])
        with store.db() as c:r=store.writable_round(c,d['round_id'])
        if r['script_id']!=source['script_id'] or r['status']!='collecting':raise ValidationError('请选择当前任务收集中的轮次')
        try:return store.sync_feedback(source['id'],r['id'],server.feishu.comments(source))
        except ValidationError as e:store.sync_failure(source['id'],str(e));raise
        except (ValueError,KeyError,TypeError,AttributeError):
            message='飞书返回的数据结构不完整，本次未同步，请稍后重试或使用文字 / 文件入口'
            store.sync_failure(source['id'],message);raise ValidationError(message) from None
    if path=='/api/feedback/organise':return organise_evidence(store,server.settings,d['evidence_id'],d)
    if path=='/api/feedback/extract':
        evidence,blob=store.evidence(d['evidence_id']);return dict(content=extract_text(evidence['name'],blob))
    if path=='/api/feedback/confirm':
        if d.get('phase')=='final' and not isinstance(d.get('base_feedback'),list):
            raise Conflict('请重新打开最终确认窗口，核对当前客户意见后再归档。')
        return store.confirm_delivery(d['script_id'],d['phase'],d['version_id'],d['note'],
                                      d.get('base_revision'),d.get('base_version_id'),d.get('base_confirmation_id'),d.get('base_feedback'))
    if path=='/api/feishu/cli/start':return server.feishu.start_cli()
    if path in ('/api/feishu/connect/start','/api/feishu/authorize'):
        write='sheet' if d.get('sheet_write') is True else d.get('write') is True
        if path.endswith('/authorize'):
            return dict(url=server.feishu.authorize_url(write=write))
        return server.feishu.start_auto(reauthorize=d.get('reauthorize') is True or bool(write),write=write)
    if path=='/api/feishu/connect/status':return server.feishu.public()
    if path=='/api/feishu/connect/check':
        server.feishu.automatic.check()
        return server.feishu.public()
    if path=='/api/feishu/connect/cancel':return server.feishu.automatic.cancel()
    if path=='/api/feishu/cli/status':return server.feishu.public()
    if path=='/api/feishu/cli/check':
        server.feishu.cli.check()
        return server.feishu.public()
    if path=='/api/feishu/cli/cancel':return server.feishu.cli.cancel()
    if path=='/api/feishu/settings':return server.feishu.save(d)
    if path=='/api/feishu/disconnect':return server.feishu.disconnect()
    raise ValidationError('不支持的反馈操作')
