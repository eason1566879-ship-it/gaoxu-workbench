import io
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from core import Store, Conflict, ValidationError


class ContentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'db.sqlite3'
        self.store=Store(self.path,seed=False)
        self.p=self.store.create_project('品牌一','不虚构效果')
        self.c=self.store.create_creator(self.p['id'],'达人','小红书')
        self.s=self.store.create_script(self.p['id'],self.c['id'],'内部名称','正文 V1')

    def tearDown(self):
        self.tmp.cleanup()

    def test_entire_note_revision_and_restore_are_atomic(self):
        package=dict(content_type='image',publish_title='通勤的一杯茶',body='正文 V2',cover_text='周一慢一点',tags=['通勤','茶'],transcript='',subtitles='',visual_notes='')
        v2=self.store.save_package(self.s['id'],package,'整篇修改',self.s['current_version_id'])
        self.store.restore(self.s['id'],self.s['current_version_id'],v2['id'])
        loaded=Store(self.path,seed=False).script(self.s['id'])
        self.assertEqual(loaded['versions'][1]['package']['publish_title'],'通勤的一杯茶')
        self.assertEqual(loaded['versions'][1]['package']['tags'],['通勤','茶'])
        self.assertEqual(loaded['versions'][2]['package']['body'],'正文 V1')
        self.assertEqual(loaded['versions'][2]['package']['tags'],[])
        with closing(sqlite3.connect(self.path)) as c:
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute('DELETE FROM version_packages')

    def test_case_retrieval_matches_cover_terms_and_excludes_other_projects(self):
        other=self.store.create_project('品牌二','无关资料')
        wanted=self.store.save_case(None,dict(project_id=self.p['id'],title='功效承诺',location='cover_text',original='三天见效',reason='品牌不接受未经支持的功效承诺',revised='我的日常体验',source='brand',outcome='rejected',confirmed=True,enabled=True,trigger_terms=['三天见效'],pinned=False))
        self.store.save_case(None,dict(project_id=other['id'],title='另一个项目',original='三天见效',reason='另一项目',confirmed=True,trigger_terms=['三天见效']))
        matches=self.store.search_cases(self.p['id'],'封面：三天见效')
        self.assertEqual([m['id'] for m in matches],[wanted['id']])
        self.assertIn('三天见效',matches[0]['matched_terms'])
        self.assertEqual(matches[0]['source'],'brand')

    def test_case_correction_does_not_change_run_evidence(self):
        case=self.store.save_case(None,dict(project_id=self.p['id'],title='常用要求',original='正文',reason='旧原因',confirmed=True,pinned=True))
        run=self.store.create_run(self.s['id'],'review','test')
        self.store.save_case(case['id'],dict(project_id=self.p['id'],title='常用要求',original='正文',reason='新原因',confirmed=True,pinned=True))
        snap=self.store.run(run['id'])['snapshot']
        self.assertEqual(snap['retrieval']['cases'][0]['reason'],'旧原因')
        self.assertEqual(snap['retrieval']['cases'][0]['version_number'],1)

    def test_unconfirmed_and_disabled_cases_are_not_treated_as_rules(self):
        for flags in [dict(confirmed=False,enabled=True),dict(confirmed=True,enabled=False)]:
            self.store.save_case(None,dict(project_id=self.p['id'],title='猜测',original='正文',reason='原因未验证',pinned=True,**flags))
        self.assertEqual(self.store.snapshot(self.s['id'])['retrieval']['cases'],[])

    def test_media_cannot_be_used_by_another_script(self):
        from PIL import Image
        buf=io.BytesIO();Image.new('RGB',(20,20),'red').save(buf,format='PNG')
        asset=self.store.add_media(self.s['id'],'cover','cover.png',buf.getvalue())['asset']
        another=self.store.create_script(self.p['id'],self.c['id'],'另一篇','正文')
        with self.assertRaises(ValidationError):
            self.store.save_package(another['id'],dict(body='正文',asset_ids=[asset['id']]),'错误关联',another['current_version_id'])

    def test_complete_photo_draft_is_not_a_publication_checklist(self):
        from content import coverage, normalise_package
        package=normalise_package(dict(content_type='image',body='图文初稿'))
        images=[dict(kind='image',metadata={}) for _ in range(5)]
        result=coverage(package,images,vision=True)
        self.assertEqual(result['visuals_sent'],5)
        self.assertEqual(result['gaps'],[])
        self.assertNotIn('发布前',result['basis'])
        partial=dict(package,source=dict(image_status='partial'))
        self.assertTrue(coverage(partial,images,vision=True)['gaps'])
        unseen=coverage(package,images,vision=False)
        self.assertEqual(unseen['visuals_sent'],0)
        self.assertTrue(unseen['gaps'])

    def test_case_stale_edit_is_rejected(self):
        data=dict(project_id=self.p['id'],title='卡审',original='正文',reason='原因',confirmed=True)
        case=self.store.save_case(None,data)
        self.store.save_case(case['id'],dict(data,reason='第二版',base_version_id=case['version_id']))
        with self.assertRaises(Conflict):
            self.store.save_case(case['id'],dict(data,reason='过期意见',base_version_id=case['version_id']))

    def test_v1_schema_is_upgraded_without_replacing_existing_versions(self):
        old=Path(self.tmp.name)/'v1.sqlite3'
        with closing(sqlite3.connect(old)) as c:
            c.executescript('''CREATE TABLE projects(id TEXT PRIMARY KEY,name TEXT,brief TEXT,auto_run INTEGER,sample INTEGER,created_at TEXT);
            CREATE TABLE creators(id TEXT PRIMARY KEY,project_id TEXT,name TEXT,platform TEXT,notes TEXT,created_at TEXT);
            CREATE TABLE scripts(id TEXT PRIMARY KEY,project_id TEXT,creator_id TEXT,title TEXT,status TEXT,current_version_id TEXT,created_at TEXT,updated_at TEXT);
            CREATE TABLE versions(id TEXT PRIMARY KEY,script_id TEXT,number INTEGER,content TEXT,note TEXT,source TEXT,parent_id TEXT,run_id TEXT,created_at TEXT);
            INSERT INTO projects VALUES ('p','已有项目','已有要求',0,0,'2026-10-25');
            INSERT INTO creators VALUES ('c','p','已有达人','小红书','','2026-10-25');
            INSERT INTO scripts VALUES ('s','p','c','旧稿标题','draft','v', '2026-10-25','2026-10-25');
            INSERT INTO versions VALUES ('v','s',1,'重要旧正文','原稿','original',NULL,NULL,'2026-10-25');''')
            c.commit()
        migrated=Store(old,seed=False);loaded=migrated.script('s')
        self.assertEqual(loaded['versions'][0]['package']['publish_title'],'旧稿标题')
        migrated.save_package('s',dict(body='新的整篇正文',tags=['测试']),'升级后改稿','v')
        after=migrated.script('s')
        self.assertEqual(after['versions'][0]['id'],'v');self.assertEqual(after['versions'][0]['content'],'重要旧正文')
        self.assertEqual(after['versions'][1]['package']['tags'],['测试'])


if __name__=='__main__':unittest.main()
