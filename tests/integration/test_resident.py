import tempfile
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from platform_core.bootstrap import create_app
from platform_core.residency import guard_plan, DomainError
from execution.resident import review


class ResidentTests(unittest.TestCase):
    def test_review(self):
        for data in ({'rows':1,'name':'extra'}, {'rows':float('nan')}, {'rows':True}):
            with self.assertRaises(DomainError):
                review('count',data)

    def test_confirmation_and_revocation(self):
        tmp=self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))
        app=create_app(tmp,start_runtime=False)
        rt=app.state.runtime
        s=rt.management.store
        s.save('source','example',dict(name='Example',connector='managed_sql',managed_connector='postgresql'),0)
        rt.management.catalog.ingest('example',{'tables':{'observations':{'columns':['x'],
            'column_details':[{'name':'x','type':'INTEGER'}]}}})
        a=app.state.accounts
        creds=dict(username='resident_test',password='Example-test-12345')
        a.register_account(*creds.values(),'tester')
        a.update_account('resident_test',level=5)
        cl=self.enterContext(TestClient(app,client=('127.0.0.1',4050)))
        for prefix in ('','admin/'):
            self.assertEqual(cl.post('/api/'+prefix+'auth/login',json=creds).status_code,200)
        def policy(mode,version):
            r=cl.post('/api/admin/residency',json=dict(key='source:example',mode=mode,version=version))
            self.assertEqual(r.status_code,200,r.text)
        def post(action,**values):
            return cl.post('/api/portal/resident/'+action,json=values)
        policy('controlled',0)
        key=next(k for k,r in post('list').json()['resources'].items() if r['kind']=='table' and r['source']=='example')
        old={'output_policy':{'origin':'catalog','columns':{'x':{'source_fields':[{'id':key}]}}}}
        guard_plan(rt,old,'view')
        with self.assertRaises(DomainError):guard_plan(rt,old,'download')
        policy('compute',1)
        with self.assertRaises(DomainError):guard_plan(rt,old,'view')
        with patch('api.resident.aggregate',return_value={'rows':7}) as compute:
            j=post('plan',key=key,op='count',daily=True).json()
            args=dict(id=j['id'],version=j['version'])
            self.assertGreaterEqual(post('execute',**args).status_code,400)
            compute.assert_not_called()
            j=post('execute',confirmed=True,**args).json()
            self.assertEqual(j['result'],{'rows':7})
            self.assertEqual(post('execute',confirmed=True,**args).status_code,409)
            from api.resident import run
            updated=run(rt,a.account('resident_test'),j,scheduled=True)
            self.assertGreater(updated['version'],j['version'])
            policy('deny',2)
            self.assertEqual(post('list').json()['products'],[])
            self.assertEqual(post('history',id=j['id'],version=updated['version']).status_code,403)
            self.assertEqual(compute.call_count,2)
