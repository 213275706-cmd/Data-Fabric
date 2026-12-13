import io
import tempfile
import unittest
from zipfile import ZipFile
from xml.etree.ElementTree import fromstring
from unittest.mock import patch
from datetime import date,timedelta
from fastapi.testclient import TestClient
from api.weave import requirements
from execution.weave import BASE,EXTRA,DomainError
from execution.weave_models import predict
from platform_core.bootstrap import create_app


class ProductTests(unittest.TestCase):
    def test_goal(self):
        self.assertEqual(requirements('覆盖率至少98%，重复率≤0.1%，每周生成'),dict(coverage=98,repeat=.1,period=7))
        self.assertEqual(requirements('未来7天预测'),{})
        with self.assertRaises(DomainError):requirements('每月生成')

    def test_validation(self):
        rows=[dict(day=str(date(2026,1,1)+timedelta(days=i)),target=i%7) for i in range(70)]
        output=predict(rows)
        self.assertEqual(output['validation'][0]['mae'],0)
        self.assertEqual(len(output['forecast']),7)
        self.assertEqual(len(output['validation']),6)
        with self.assertRaises(DomainError):predict(rows[:10]+rows[11:])

    def test_cycle(self):
        root=self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))
        app=create_app(root,start_runtime=False)
        rt=app.state.runtime
        store=rt.management.store
        store.save('source','synthetic',dict(name='fixture',connector='managed_sql',managed_connector='postgresql'),0)
        tables={}
        for name,fields in EXTRA.items():
            names=(BASE+' '+fields).split()
            tables[name]=dict(columns=names,physical_name=name,column_details=[dict(name=c,type='TEXT') for c in names])
        rt.management.catalog.ingest('synthetic',{'tables':tables})
        a=app.state.accounts
        credentials=dict(username='weave_test',password='Example-test-12345')
        a.register_account(*credentials.values(),'tester')
        a.update_account('weave_test',level=5)
        c=self.enterContext(TestClient(app,client=('127.0.0.1',4050)))
        for prefix in ('','admin/'):
            self.assertEqual(c.post('/api/'+prefix+'auth/login',json=credentials).status_code,200)
        def post(action,**b):
            return c.post('/api/portal/resident/product-'+action,json=b)
        def ref(j):return dict(id=j['id'],version=j['version'])
        def execute(j):return post('execute',confirmed=True,**ref(j)).json()
        row=dict(source='air',rows=10,days=30,coverage=95,repeat=0,usable=9)
        with patch('execution.weave.read',return_value=[row]) as read:
            r=post('plan',source='synthetic',op='audit',params={'coverage':90,'period':1})
            self.assertEqual(r.status_code,200,r.text)
            j=r.json()
            self.assertFalse('result' in j)
            self.assertGreaterEqual(post('execute',**ref(j)).status_code,400)
            read.assert_not_called()
            j=execute(j)
            self.assertEqual(j['edition'],1)
            self.assertEqual(j['status'],'ready')
            j=execute(j)
            self.assertEqual(j['edition'],1)
            with ZipFile(io.BytesIO(post('export',format='docx',**ref(j)).content)) as doc:
                fromstring(doc.read('word/document.xml'))
            read.return_value=[dict(row,coverage=80)]
            j=execute(j)
            self.assertTrue(j['warning'])
            self.assertEqual(j['result']['checks']['coverage'],95)
            j2=execute(post('plan',source='synthetic',op='audit',params={'coverage':90}).json())
            self.assertEqual(j2['status'],'rejected')
            self.assertGreaterEqual(post('export',**ref(j2)).status_code,400)
            admin='/api/admin/residency'
            self.assertEqual(c.post(admin,json=dict(key='source:synthetic',mode='database',version=0)).status_code,200)
            self.assertEqual(post('plan',source='synthetic',op='share').status_code,403)
            self.assertGreaterEqual(post('export',**ref(j)).status_code,400)
            self.assertTrue(all(x['status']=='stale' for x in post('list').json()['jobs']))
