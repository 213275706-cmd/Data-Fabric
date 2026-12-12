import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

import medsim
from tests.integration import test_query_revision, test_cleaning_product


class IdentityAccessTest(unittest.TestCase):
    setUp = test_query_revision.QueryRevisionTest.setUp
    tearDown = test_query_revision.QueryRevisionTest.tearDown
    post = test_query_revision.QueryRevisionTest.post
    query = test_cleaning_product.CleaningProductTest.query
    medical_fixture = test_query_revision.QueryRevisionTest.medical_fixture
    get = test_query_revision.QueryRevisionTest.get
    execute = test_query_revision.QueryRevisionTest.execute
    ask = test_query_revision.QueryRevisionTest.ask
    options = test_query_revision.QueryRevisionTest.options

    def test_identity(self):
        self.medical_fixture()
        with tempfile.TemporaryDirectory() as root:
            medsim.generate_base(data_dir=root)
            with closing(sqlite3.connect(root + "/his.db")) as db:
                rows = db.execute("SELECT patient_id,name,gender FROM patient ORDER BY patient_id").fetchall()
            with closing(sqlite3.connect(self.data / "his.db")) as db, db:
                db.execute("DELETE FROM patient")
                db.executemany("INSERT INTO patient VALUES (?,?,?)", rows)
        admin = dict(id="demo-platform", role="platform", level=5, enabled=True)
        with patch.object(self.runtime.account_store, "account", return_value=admin), patch.object(
            self.app.state.identity, "principal", return_value=admin
        ):
            path, d = self.query("SELECT patient_id, name FROM patient WHERE patient_id = 'P0001' LIMIT 10")
            self.assertEqual(d["result"]["rows"], [list(rows[0][:2])])
            intent = dict(
                entity="patient",
                summary="查询患者姓名和编号",
                outputs=["patient.name", "patient.patient_id"],
                filters=[dict(field="patient.patient_id", op="=", value="P0001")],
                order_by=[],
                limit=10,
                questions=[],
            )
            draft = self.ask("查询编号为P0001的患者姓名和编号", intent)
            fields = self.options(draft)["fields"]
            self.assertTrue(next(f for f in fields if f["name"] == "name")["returnable"])
            second = self.execute(draft)
            self.assertIn(rows[0][1], second["result"]["rows"][0])
            self.assertTrue(d["can_download"])
            self.assertFalse(d["can_share"])
            from execution.result_downloads import read_download

            _, export, _ = read_download(self.runtime, path.split("/")[-1], d["delivery_id"], admin)
            self.assertEqual(export["rows"], d["result"]["rows"])
            from platform_core.storage import DomainError

            with patch.object(
                self.runtime.account_store, "account", return_value={**admin, "level": 4, "role": "requester"}
            ):
                with self.assertRaises(DomainError):
                    read_download(self.runtime, path.split("/")[-1], d["delivery_id"], admin)
            with patch.object(self.runtime.account_store, "account", return_value=None):
                self.assertGreaterEqual(self.client.post(path + "/result", json={}).status_code, 400)
            with closing(sqlite3.connect(self.data / "his.db")) as db, db:
                db.execute("UPDATE patient SET name='changed' WHERE patient_id='P0001'")
            self.assertGreaterEqual(self.client.post(path + "/result", json={}).status_code, 400)
