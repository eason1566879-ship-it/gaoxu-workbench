import io
import json
import zipfile
from unittest.mock import patch
from test_review_workflow import ReviewWorkflowTests
from domain import Conflict, ValidationError


class HandoffTests(ReviewWorkflowTests):
    def creator_reply(self,items):
        from review_verdicts import parse_review
        run=self.store.create_run(self.sid,'review','test',instruction='整理成给达人的话',dialogue=True,base_version_id=self.current())
        envelope=parse_review(json.dumps(dict(kind='feedback',items=items)))
        self.store.add_step(run['id'],'审稿结构化结果',json.dumps(envelope,ensure_ascii=False))
        self.store.add_step(run['id'],'审核对话',envelope['answer'])
        self.store.finish_run(run['id'])
        return run

    def test_copy_chat_feedback_archives_exact_reply_and_is_retryable(self):
        run=self.creator_reply([dict(text='辛苦把封面标题缩短一点。',location='封面'),dict(text='正文的开头咱们保留。',kind='preserve',location='开头')])
        self.assertTrue(self.store.script(self.sid,compact=True)['runs'][0]['creator_feedback'])
        def copy():
            return self.store.confirm_review_opinion(self.sid,self.base,run['id'],'ignored',creator_reply=True)
        saved=copy()
        self.assertEqual(saved['text'],'辛苦把封面标题缩短一点。\n\n正文的开头咱们保留。')
        self.assertEqual(copy()['id'],saved['id'])
        workflow=self.store.review_workflow(self.sid)
        self.assertFalse(workflow['sent'])
        self.assertEqual(len(workflow['opinions']),1)
        self.assertEqual([i['location'] for i in workflow['feedback_items']],['封面','开头'])
        followup=self.creator_reply([dict(text='辛苦改短封面标题～',location='封面',previous_id=workflow['feedback_items'][0]['id'])])
        new=self.store.confirm_review_opinion(self.sid,self.base,followup['id'],'',supersedes=saved['id'],creator_reply=True)
        self.assertEqual(new['text'],'辛苦改短封面标题～')
        self.assertEqual(len(self.store.review_workflow(self.sid)['feedback_items']),2)
        with self.assertRaises(Conflict):
            self.store.confirm_review_opinion(self.sid,self.base,run['id'],'',supersedes=new['id'],creator_reply=True)

    def test_copy_chat_feedback_blocks_plain_answers_and_stale_versions(self):
        with self.assertRaises(ValidationError):
            self.store.confirm_review_opinion(self.sid,self.base,self.completed()['id'],'',creator_reply=True)
        run=self.creator_reply([dict(text='封面改短一点。')])
        self.store.save_version(self.sid,'已改','更新',self.base)
        with self.assertRaises(Conflict):
            self.store.confirm_review_opinion(self.sid,self.base,run['id'],'',creator_reply=True)

    def test_new_version_repeated_completed_issue_is_included_in_confirmed_feedback(self):
        from review_handoff import prepare_feedback, opinion_docx
        import xml.etree.ElementTree as ET
        first=self.confirm_items(self.completed(),[dict(text='首发价改为 99 元。',location='首段',kind='change')])
        fixed=self.store.save_version(self.sid,'首发价 99 元。','改价',self.base)
        item=self.store.review_workflow(self.sid)['feedback_items'][0]
        decision=self.store.resolve_review_item(self.sid,item['id'],fixed['id'],'done','已核对价格',item['revision_id'])
        returned=self.store.save_version(self.sid,'首发价 199 元。新增结尾：周末见。','普通返稿',fixed['id'])
        run=self.completed()
        self.store.add_step(run['id'],'审核对话','V3 新文案首发价写回了 199 元。首发价改为 99 元。')
        with patch('agent.Provider.complete',return_value=json.dumps({'items':[dict(text='首发价改为 99 元。',location='首段',kind='change')]})):
            draft=prepare_feedback(self.store,{},self.sid,run['id'],returned['id'])
        self.assertEqual([i['status'] for i in draft['items']],['done','open'])
        self.assertTrue(draft['items'][1]['include'])
        saved=self.confirm_items(run,draft['items'],first['id'])
        self.assertEqual(saved['text'],'修改意见\n1. 【首段】首发价改为 99 元。')
        self.store.mark_review_sent(self.sid,saved['id'],returned['id'])
        with zipfile.ZipFile(io.BytesIO(opinion_docx('普通返稿',3,saved['text']))) as archive:
            document=ET.fromstring(archive.read('word/document.xml'))
        self.assertIn('【首段】首发价改为 99 元。',''.join(document.itertext()))
        retained=self.store.review_workflow(self.sid)['feedback_items'][0]
        self.assertEqual((retained['status'],retained['resolved_version_id'],retained['decision_id']),('done',fixed['id'],decision['id']))

    def test_same_feedback_at_two_positions_survives_confirmation_and_word_export(self):
        from review_handoff import prepare_feedback, opinion_docx
        import xml.etree.ElementTree as ET
        run=self.completed()
        proposals=[dict(text='删除“全网第一”。',location=location,kind='change') for location in ('00:03','00:28','00:03')]
        with patch('agent.Provider.complete',return_value=json.dumps({'items':proposals})):
            draft=prepare_feedback(self.store,{},self.sid,run['id'],self.current())
        self.assertEqual([i['location'] for i in draft['items']],['00:03','00:28'])
        saved=self.confirm_items(run,draft['items'])
        self.assertEqual(saved['text'],'修改意见\n1. 【00:03】删除“全网第一”。\n2. 【00:28】删除“全网第一”。')
        with zipfile.ZipFile(io.BytesIO(opinion_docx('两个位置',1,saved['text']))) as archive:
            document=ET.fromstring(archive.read('word/document.xml'))
        self.assertIn('【00:03】删除“全网第一”。',''.join(document.itertext()))
        self.assertIn('【00:28】删除“全网第一”。',''.join(document.itertext()))

    def test_new_version_without_reported_recurrence_keeps_completed_feedback_closed(self):
        from review_handoff import prepare_feedback
        first=self.confirm_items(self.completed(),[dict(text='首发价改为 99 元。',location='首段',kind='change')])
        fixed=self.store.save_version(self.sid,'首发价 99 元。','改价',self.base)
        item=self.store.review_workflow(self.sid)['feedback_items'][0]
        self.store.resolve_review_item(self.sid,item['id'],fixed['id'],'done','已核对价格',item['revision_id'])
        returned=self.store.save_version(self.sid,'首发价 99 元。新增结尾：周末见。','普通返稿',fixed['id'])
        run=self.completed()
        with patch('agent.Provider.complete',return_value='{"items":[]}'):
            draft=prepare_feedback(self.store,{},self.sid,run['id'],returned['id'])
        self.assertEqual([i['status'] for i in draft['items']],['done'])
        self.assertEqual(self.confirm_items(run,draft['items'],first['id'])['text'],'本轮暂无需要发出的修改意见。')

    def test_repeated_proposal_does_not_override_completion_on_the_current_version(self):
        from review_handoff import prepare_feedback
        first=self.confirm_items(self.completed(),[dict(text='核对价格',location='首段',kind='change')])
        item=self.store.review_workflow(self.sid)['feedback_items'][0]
        self.store.resolve_review_item(self.sid,item['id'],self.current(),'done','本版已经核对',item['revision_id'])
        run=self.completed()
        with patch('agent.Provider.complete',return_value='{"items":[{"text":"核对价格","location":"首段","kind":"change"}]}'):
            draft=prepare_feedback(self.store,{},self.sid,run['id'],self.current())
        self.assertEqual([i['status'] for i in draft['items']],['done'])
        self.assertEqual(self.confirm_items(run,draft['items'],first['id'])['text'],'本轮暂无需要发出的修改意见。')

    def test_restoring_a_different_version_reopens_completed_feedback(self):
        store=self.store
        first=self.confirm_items(self.completed(),[dict(text='首发价改成99元',kind='change')])
        prior=store.save_version(self.sid,'首发价99元','改价',self.base)
        item=store.review_workflow(self.sid)['feedback_items'][0]
        store.resolve_review_item(self.sid,item['id'],prior['id'],'done','已改',item['revision_id'])
        store.restore(self.sid,self.base,prior['id'])
        items=store.review_workflow(self.sid)['feedback_items']
        self.assertEqual(items[0]['status'],'unclear')
        self.assertEqual(items[0]['resolved_version_id'],prior['id'])
        self.assertIn('首发价改成99元',self.confirm_items(self.completed(),items,first['id'])['text'])

    def test_frozen_rounds_separate_dialogue_and_outgoing_drafts(self):
        from review_handoff import prepare_feedback
        def start_round(text):
            r=self.store.new_round(self.sid,'production',first_feedback=dict(text=text))
            return self.store.seal_round(r['id'],1)['id']
        def review(r,text):
            run=self.store.create_run(self.sid,'review','test',instruction=text,feedback_round_id=r,dialogue=True)
            self.store.add_step(run['id'],'审核对话',text);self.store.finish_run(run['id'])
            return run
        prior=start_round('旧轮');first=review(prior,'旧基准颜色')
        second=review(prior,'同一轮继续')
        self.assertIn('旧基准颜色',str(second['snapshot']['conversation']))
        opinion=self.confirm_items(second,[dict(text='旧基准颜色',kind='change')])
        now=review(start_round('新轮'),'核对字幕')
        self.assertEqual(now['snapshot']['conversation'],[])
        self.assertIsNone(now['snapshot']['review_workflow']['confirmed_opinion'])
        with patch('agent.Provider.complete',return_value='{"items":[{"text":"核对字幕","kind":"change"}]}') as model:
            draft=prepare_feedback(self.store,{},self.sid,now['id'],self.current())
        self.assertNotIn('旧基准颜色',model.call_args.args[1])
        saved=self.confirm_items(now,draft['items'],opinion['id'])
        self.assertNotIn('旧基准颜色',saved['text'])
        self.assertIn('核对字幕',saved['text'])

    def test_changed_shooting_baseline_invalidates_live_review_but_preserves_frozen_round(self):
        from review_handoff import prepare_feedback
        store=self.store
        store.confirm_delivery(self.sid,'script',self.base,'批准红色')
        film=store.save_version(self.sid,'蓝色','粗剪',self.base)['id']
        store.set_review_stage(self.sid,'production',film)
        round_=store.new_round(self.sid,'production')
        store.add_feedback(round_['id'],dict(text='核对颜色'))
        store.seal_round(round_['id'],1)
        live=store.create_run(self.sid,'review','test',instruction='核对拍摄基准',dialogue=True)
        store.add_step(live['id'],'审核对话','改成红色')
        store.finish_run(live['id'])
        opinion=store.confirm_review_opinion(self.sid,film,live['id'],'改成红色')
        store.confirm_delivery(self.sid,'script',film,'改签蓝色')
        self.assertEqual(store.review_workflow(self.sid)['queue']['code'],'recheck')
        self.assertFalse(store.script(self.sid,compact=True)['runs'][0]['snapshot']['requirements_current'])
        with self.assertRaises(Conflict):store.mark_review_sent(self.sid,opinion['id'],film)
        with self.assertRaises(Conflict):store.confirm_review_opinion(self.sid,film,live['id'],'旧反馈',opinion['id'])
        with self.assertRaises(ValidationError):prepare_feedback(store,{},self.sid,live['id'],film)
        frozen=store.create_run(self.sid,'review','test',instruction='核对本轮意见',feedback_round_id=round_['id'],dialogue=True)
        store.add_step(frozen['id'],'审核对话','按该轮冻结的基准复核')
        store.finish_run(frozen['id'])
        self.assertEqual(frozen['snapshot']['approved_script']['version_id'],self.base)
        self.assertEqual(store.review_workflow(self.sid)['queue']['run_id'],frozen['id'])
        saved=store.confirm_review_opinion(self.sid,film,frozen['id'],'本轮完成',opinion['id'])
        store.mark_review_sent(self.sid,saved['id'],film)

    def test_change_of_stage_requires_fresh_review_for_confirmation_and_handoff(self):
        from review_handoff import prepare_feedback
        old=self.completed()
        opinion=self.store.confirm_review_opinion(self.sid,self.base,old['id'],'初审意见')
        changed=self.store.set_review_stage(self.sid,'prepublish',self.base)
        self.assertEqual(changed['queue']['code'],'recheck')
        with self.assertRaises(ValidationError):
            prepare_feedback(self.store,{},self.sid,old['id'],self.base)
        with self.assertRaises(Conflict):
            self.store.confirm_review_opinion(self.sid,self.base,old['id'],'旧报告',opinion['id'])
        with self.assertRaises(Conflict):
            self.store.mark_review_sent(self.sid,opinion['id'],self.base)
        new=self.completed()
        self.assertEqual(self.store.review_workflow(self.sid)['queue']['run_id'],new['id'])
        current=self.store.confirm_review_opinion(self.sid,self.base,new['id'],'发布前复核意见',opinion['id'])
        self.store.mark_review_sent(self.sid,current['id'],self.base)
        self.assertEqual(self.store.review_workflow(self.sid)['queue']['code'],'waiting')

    def test_restore_inherits_only_its_selected_versions_source_and_comments(self):
        a=self.read('A',comments=[dict(text='意见 A')])
        version_a=self.store.adopt_review_read(self.sid,a['id'],self.base)['version_id']
        manual=self.store.save_version(self.sid,'A 编辑稿','手工修改',version_a)
        b=self.store.capture_review_read(self.sid,dict(body='B',source=dict(kind='file',name='B.txt')),manual['id'],[dict(text='意见 B')],adopt=True)
        restored=self.store.restore(self.sid,manual['id'],b['version_id'])
        with self.store.db(True) as c:
            c.execute('DROP TABLE review_restores')
        self.store=type(self.store)(self.store.path,seed=False)
        self.store.save_version(self.sid,'A 编辑稿续改','文字修订',restored['id'])
        context=self.store.snapshot(self.sid)['review_workflow']
        self.assertEqual(context['source_read_id'],a['id'])
        self.assertEqual(context['source_comments'],[dict(text='意见 A')])
        self.store.restore(self.sid,self.base,self.current())
        self.assertIsNone(self.store.snapshot(self.sid)['review_workflow']['source_read_id'])

    def confirm_items(self, run, items, prior=None):
        decisions=self.store.review_workflow(self.sid)['decisions']
        return self.store.confirm_review_opinion(self.sid, self.current(), run['id'], '', prior, items=items,
            base_decision_id=decisions[0]['id'] if decisions else None)

    def test_structured_feedback_carries_previous_requirements_and_cannot_silently_drop(self):
        run = self.completed()
        first = self.confirm_items(run, [dict(text='保留开场', location='正文', kind='preserve')])
        items = self.store.review_workflow(self.sid)['feedback_items']
        self.assertEqual(items[0]['text'], '保留开场')
        run2 = self.completed()
        with self.assertRaises(Conflict):
            self.confirm_items(run2, [dict(text='新意见')], first['id'])
        second = self.confirm_items(run2, items + [dict(text='改第二段', location='正文')], first['id'])
        self.assertIn('保留开场', second['text'])
        next_run = self.completed()
        self.assertEqual(len(next_run['snapshot']['review_workflow']['feedback_items']), 2)

    def test_sent_is_explicit_idempotent_and_never_approves_or_changes_manuscript(self):
        run = self.completed()
        o = self.store.confirm_review_opinion(self.sid, self.current(), run['id'], '最终意见')
        self.assertEqual(self.store.review_workflow(self.sid)['queue']['code'], 'handoff')
        event = self.store.mark_review_sent(self.sid, o['id'], self.current())
        self.assertEqual(self.store.mark_review_sent(self.sid, o['id'], self.current())['id'], event['id'])
        self.assertEqual(self.store.review_workflow(self.sid)['queue']['code'], 'waiting')
        self.assertNotEqual(self.store.script(self.sid)['status'], 'approved')
        self.assertEqual(self.current(), self.base)
        self.store.save_version(self.sid, '返稿', '新稿', self.current())
        self.assertEqual(self.store.review_workflow(self.sid)['queue']['code'], 'recheck')
        with self.assertRaises(Conflict): self.store.mark_review_sent(self.sid, o['id'], self.current())

    def test_feedback_resolution_is_bound_to_version_and_preserves_history(self):
        o = self.confirm_items(self.completed(), [dict(text='修改规格', location='配图 1')])
        item = self.store.review_workflow(self.sid)['feedback_items'][0]
        self.store.resolve_review_item(self.sid, item['id'], self.current(), 'done', '已核对包装',item['revision_id'])
        self.assertEqual(self.store.review_workflow(self.sid)['feedback_items'][0]['status'], 'done')
        self.store.save_version(self.sid, '新版本', '新稿', self.current())
        with self.assertRaises(Conflict): self.store.resolve_review_item(self.sid, item['id'], self.base, 'open', '')
        self.assertEqual(self.store.review_workflow(self.sid)['feedback_items'][0]['resolved_version_id'], self.base)
        with self.assertRaises(ValidationError): self.store.resolve_review_item(self.sid, 'foreign', self.current(), 'done', '')

    def test_word_export_is_valid_and_retains_unicode_and_literal_markup(self):
        from review_handoff import opinion_docx
        blob = opinion_docx('稿件', 2, '核对 <规格> & 保留网感\n第二条')
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            import xml.etree.ElementTree as ET
            xml = ET.fromstring(archive.read('word/document.xml'))
            self.assertIn('核对 <规格> & 保留网感', ''.join(xml.itertext()))

    def test_prepare_uses_discussion_and_preserves_legacy_feedback(self):
        from review_handoff import prepare_feedback
        first=self.completed()
        self.store.confirm_review_opinion(self.sid,self.current(),first['id'],'保留口吻')
        second=self.completed()
        with patch('agent.Provider.complete',return_value=json.dumps({'items':[{'text':'修改规格','location':'配图 1','kind':'change'}]})) as provider:
            result=prepare_feedback(self.store,{},self.sid,second['id'],self.current())
        self.assertEqual(len(result['items']),2)
        self.assertIn('保留口吻',str(result['items']))
        self.assertIn('建议修改第二段',provider.call_args.args[1])

    def test_prepare_only_uses_discussion_after_confirmation(self):
        from review_handoff import prepare_feedback
        first=self.completed()
        self.store.add_step(first['id'],'审核对话','已经否决的早期建议')
        self.store.confirm_review_opinion(self.sid,self.current(),first['id'],'保留口吻')
        second=self.completed()
        with patch('agent.Provider.complete',return_value='{"items":[]}') as provider:
            prepare_feedback(self.store,{},self.sid,second['id'],self.current())
        self.assertNotIn('已经否决的早期建议',provider.call_args.args[1])

    def test_structured_items_cannot_be_replaced_by_legacy_text_confirmation(self):
        first=self.confirm_items(self.completed(),[dict(text='持续保留',kind='preserve')])
        with self.assertRaises(Conflict):
            self.store.confirm_review_opinion(self.sid,self.current(),self.completed()['id'],'只有新增',first['id'])

    def test_malformed_or_stale_model_draft_does_not_confirm_anything(self):
        from review_handoff import prepare_feedback
        run=self.completed()
        for raw in ('{"items":null}','{"items":[{"text":"建议","kind":"automatic_approval"}]}'):
            with patch('agent.Provider.complete',return_value=raw), self.assertRaises(ValidationError):
                prepare_feedback(self.store,{},self.sid,run['id'],self.current())
        base=self.current()
        def change_during_request(*args):
            self.store.save_version(self.sid,'返稿','新版本',base)
            return '{"items":[]}'
        with patch('agent.Provider.complete',side_effect=change_during_request), self.assertRaises(Conflict):
            prepare_feedback(self.store,{},self.sid,run['id'],base)
        self.assertEqual(self.store.review_workflow(self.sid)['opinions'],[])

    def test_optional_suggestions_are_not_selected_for_sending_by_default(self):
        from review_handoff import prepare_feedback
        run=self.completed()
        with patch('agent.Provider.complete',return_value=json.dumps({'items':[dict(text='可选调整顺序',kind='optional')]})):
            result=prepare_feedback(self.store,{},self.sid,run['id'],self.current())
        self.assertFalse(result['items'][0]['include'])

    def test_confirmation_rejects_decisions_changed_after_draft_was_opened(self):
        first=self.confirm_items(self.completed(),[dict(text='核对规格')])
        draft=self.store.review_workflow(self.sid)['feedback_items']
        self.store.resolve_review_item(self.sid,draft[0]['id'],self.current(),'done','其他窗口核对',draft[0]['revision_id'])
        with self.assertRaises(Conflict):
            self.store.confirm_review_opinion(self.sid,self.current(),self.completed()['id'],'',first['id'],items=draft,base_decision_id=None)
        self.assertEqual(len(self.store.review_workflow(self.sid)['opinions']),1)

    def test_maximum_length_legacy_opinion_carries_forward_losslessly(self):
        text='旧要求'*10000
        first=self.store.confirm_review_opinion(self.sid,self.current(),self.completed()['id'],text)
        items=self.store.review_workflow(self.sid)['feedback_items']
        second=self.confirm_items(self.completed(),items+[dict(text='新要求')],first['id'])
        self.assertIn(text,second['text'])
        self.assertIn('新要求',second['text'])

    def test_upgrade_retains_existing_source_reads_and_human_decisions(self):
        self.read(comments=[dict(text='旧批注')],adopt=True)
        run=self.completed()
        opinion=self.confirm_items(run,[dict(text='旧意见')])
        item=self.store.review_workflow(self.sid)['feedback_items'][0]
        self.store.resolve_review_item(self.sid,item['id'],self.base,'done','旧核对说明',item['revision_id'])
        with self.store.db(True) as c:
            c.execute('DROP TABLE review_comment_keys')
            c.execute('ALTER TABLE review_item_decisions DROP COLUMN item_revision_id')
            c.execute('DROP TRIGGER immutable_review_opinion_items_UPDATE')
            raw=json.loads(c.execute('SELECT payload FROM review_opinion_items WHERE opinion_id=?',(opinion['id'],)).fetchone()[0])
            raw[0].pop('revision_id')
            c.execute('UPDATE review_opinion_items SET payload=? WHERE opinion_id=?',(json.dumps(raw),opinion['id']))
        self.store=type(self.store)(self.store.path,seed=False)
        upgraded=self.store.review_workflow(self.sid)
        self.assertEqual(upgraded['queue']['code'],'handoff')
        self.assertEqual(upgraded['context']['source_comments'],[dict(text='旧批注')])
        retained=upgraded['feedback_items'][0]
        self.assertEqual((retained['status'],retained['resolution_note']),('done','旧核对说明'))
        self.confirm_items(run,[dict(retained,text='更新意见')],opinion['id'])
        self.assertEqual(self.store.review_workflow(self.sid)['feedback_items'][0]['status'],'open')

    def test_rejecting_all_optional_items_can_confirm_no_changes(self):
        result=self.confirm_items(self.completed(),[])
        self.assertIn('暂无需要发出',result['text'])
        self.assertEqual(self.store.review_workflow(self.sid)['feedback_items'],[])
