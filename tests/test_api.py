import os
import sqlite3
import tempfile
import unittest

from tests.support import Api, make_db, read_csv, run_cycle


class ApiBase(unittest.TestCase):
    IMPORT = False

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="mediatheque_test_")
        cls.db = os.path.join(cls.tmp, "test.db")
        make_db(cls.db)
        cls.api = Api(cls.db)
        if cls.IMPORT:
            status, _ = cls.api.command("setup-import", "import", "U3", {"project": "PR1", "text": read_csv("input.csv"), "fileName": "input.csv"})
            assert status == 200

    @classmethod
    def tearDownClass(cls):
        cls.api.close()

    def sql(self, query, params=()):
        conn = sqlite3.connect(self.db)
        try:
            return conn.execute(query, params).fetchall()
        finally:
            conn.close()


class ImportTests(ApiBase):
    def test_a_invalid_file_rejected_completely(self):
        status, data = self.api.command("t-imp-1", "import", "U3", {"project": "PR1", "text": read_csv("invalid.csv"), "fileName": "invalid.csv"})
        self.assertEqual(status, 422)
        self.assertIn("строка 4", data["error"])
        self.assertEqual(self.sql("SELECT count(*) FROM file")[0][0], 0)
        self.assertEqual(self.sql("SELECT accepted, reason IS NOT NULL FROM import_run"), [(0, 1)])

    def test_b_invalid_preview_shows_error(self):
        status, data = self.api.call("POST", "/api/import/preview", {"project": "PR1", "text": read_csv("invalid.csv")})
        self.assertEqual(status, 200)
        self.assertEqual(data["errors"], [{"line": 4, "field": "name", "reason": "В имени нет точки"}])
        self.assertEqual(data["total"], 3)

    def test_c_valid_import_and_summary(self):
        status, data = self.api.command("t-imp-2", "import", "U3", {"project": "PR1", "text": read_csv("input.csv"), "fileName": "input.csv"})
        self.assertEqual(status, 200)
        self.assertEqual(data["accepted"], 2)
        self.assertEqual(data["keys"], [["jpeg", 1], ["jpg", 1]])

    def test_d_repeat_import_creates_no_duplicates(self):
        self.api.command("t-imp-2", "import", "U3", {"project": "PR1", "text": read_csv("input.csv"), "fileName": "input.csv"})
        status, data = self.api.command("t-imp-2", "import", "U3", {"project": "PR1", "text": read_csv("input.csv"), "fileName": "input.csv"})
        self.assertEqual((status, data["repeated"]), (200, True))
        self.assertEqual(self.sql("SELECT count(*) FROM file")[0][0], 2)
        status, data = self.api.command("t-imp-3", "import", "U3", {"project": "PR1", "text": read_csv("input.csv"), "fileName": "input.csv"})
        self.assertEqual((status, data["accepted"], data["skipped"]), (200, 0, 2))
        self.assertEqual(self.sql("SELECT count(*) FROM file")[0][0], 2)
        self.assertEqual(self.sql("SELECT count(*) FROM batch")[0][0], 1)

    def test_e_same_key_other_content_rejected(self):
        text = "file;folder;name;bytes\nF1;X;b.JPG;5\n"
        status, data = self.api.command("t-imp-4", "import", "U3", {"project": "PR1", "text": text, "fileName": "x.csv"})
        self.assertEqual(status, 422)
        self.assertIn("F1", data["error"])

    def test_f_import_forbidden_for_editor(self):
        status, _ = self.api.command("t-imp-5", "import", "U2", {"project": "PR1", "text": read_csv("input.csv"), "fileName": "input.csv"})
        self.assertEqual(status, 403)


class CycleTests(ApiBase):
    IMPORT = True

    def test_a_full_cycle(self):
        status, data = self.api.command("t-c-1", "create_case", "U1", {"project": "PR1", "items": [{"file": "F1", "folder": "Y", "name": "a.jpg", "bytes": 1024}]})
        self.assertEqual((status, data["caseId"], data["version"], data["status"]), (200, "PL-0001", 1, "sent"))
        status, data = self.api.command("t-c-2", "review", "U2", {"caseId": "PL-0001", "version": 1, "action": "return", "reason": "Уточните папку"})
        self.assertEqual((status, data["status"], data["version"]), (200, "returned", 2))
        status, data = self.api.command("t-c-3", "review", "U2", {"caseId": "PL-0001", "version": 1, "action": "approve"})
        self.assertEqual(status, 409)
        self.assertEqual(data["current"]["version"], 2)
        status, data = self.api.command("t-c-4", "revise_case", "U1", {"caseId": "PL-0001", "version": 2, "items": [{"file": "F1", "folder": "Z", "name": "a.jpg", "bytes": 1024}]})
        self.assertEqual((status, data["version"], data["status"]), (200, 3, "sent"))
        status, data = self.api.command("t-c-5", "review", "U2", {"caseId": "PL-0001", "version": 3, "action": "approve"})
        self.assertEqual((status, data["status"], data["version"]), (200, "approved", 4))
        status, data = self.api.command("t-c-6", "decide", "U4", {"caseId": "PL-0001", "version": 4, "action": "accept", "manifest": ["F1"], "flat": True})
        self.assertEqual((status, data["status"], data["release"]), (200, "accepted", "R-0001"))
        status, data = self.api.command("t-c-7", "apply", "U2", {"caseId": "PL-0001", "version": 5})
        self.assertEqual((status, data["status"], data["version"]), (200, "applied", 6))
        status, data = self.api.call("GET", "/api/files?project=PR1&q=F1")
        self.assertEqual(data["rows"][0]["path"], "Z/a.jpg")
        self.assertEqual(data["rows"][0]["code"], "F1")
        self.assertEqual(data["rows"][0]["old_path"], "X/a.JPG")

    def test_b_history_and_decisions_kept(self):
        status, data = self.api.call("GET", "/api/cases/PL-0001?role=U2")
        self.assertEqual(status, 200)
        self.assertEqual([e["kind"] for e in data["events"]], ["created", "returned", "revised", "approved", "accepted", "applied"])
        self.assertEqual([r["version"] for r in data["revisions"]], [1, 3])
        self.assertEqual(data["decisions"][0]["reason"], "Уточните папку")

    def test_c_conflict_blocks_approval(self):
        status, data = self.api.command("t-c-8", "create_case", "U1", {"project": "PR1", "items": [{"file": "F2", "folder": "Z", "name": "a.jpg", "bytes": 2048}]})
        self.assertEqual(status, 200)
        self.assertEqual(data["items"][0]["conflict"], 1)
        self.assertEqual(data["items"][0]["occupied_by"], "F1")
        status, data = self.api.command("t-c-9", "review", "U2", {"caseId": "PL-0002", "version": 1, "action": "approve"})
        self.assertEqual(status, 422)
        self.assertEqual(data["conflicts"], ["F2"])


class CommandTests(ApiBase):
    IMPORT = True

    def test_a_replay_returns_stored_answer(self):
        body = {"project": "PR1", "items": [{"file": "F2", "folder": "Y", "name": "b.mp4", "bytes": 2048}]}
        status, data = self.api.command("t-x-1", "create_case", "U1", body)
        self.assertEqual(status, 200)
        self.assertEqual(data["caseId"], "PL-0001")
        status, data = self.api.command("t-x-1", "create_case", "U1", body)
        self.assertEqual((status, data["repeated"]), (200, True))
        self.assertEqual(self.sql("SELECT count(*) FROM plan WHERE number = 'PL-0001'")[0][0], 1)

    def test_b_same_code_other_body_conflict(self):
        status, data = self.api.command("t-x-1", "create_case", "U1", {"project": "PR2", "items": []})
        self.assertEqual(status, 409)
        self.assertEqual(data["commandId"], "t-x-1")

    def test_c_stale_version_reported(self):
        status, data = self.api.command("t-x-2", "review", "U2", {"caseId": "PL-0001", "version": 1, "action": "return", "reason": "x"})
        self.assertEqual((status, data["version"]), (200, 2))
        status, data = self.api.command("t-x-3", "review", "U2", {"caseId": "PL-0001", "version": 1, "action": "approve"})
        self.assertEqual(status, 409)
        self.assertEqual(data["current"]["version"], 2)


class FaultTests(ApiBase):
    def test_a_fault_rolls_back_transaction(self):
        self.api.command("t-f-0", "setting", "U3", {"name": "fault", "value": "import"})
        text = "file;folder;name;bytes\nF3;X;c.mp4;5\nF4;Y;d.mp4;7\n"
        status, data = self.api.command("t-f-1", "import", "U3", {"project": "PR1", "text": text, "fileName": "extra.csv"})
        self.assertEqual(status, 500)
        self.assertEqual(self.sql("SELECT count(*) FROM file WHERE code IN ('F3', 'F4')")[0][0], 0)
        self.assertEqual(self.sql("SELECT accepted, reason IS NOT NULL FROM import_run WHERE file_name = 'extra.csv'"), [(0, 1)])
        self.api.command("t-f-2", "setting", "U3", {"name": "fault", "value": ""})
        status, data = self.api.command("t-f-1", "import", "U3", {"project": "PR1", "text": text, "fileName": "extra.csv"})
        self.assertEqual((status, data["accepted"]), (200, 2))

    def test_b_hidden_response_then_repeat(self):
        self.api.command("t-h-0", "setting", "U3", {"name": "hide_response", "value": "1"})
        body = {"project": "PR1", "items": [{"file": "F3", "folder": "X", "name": "c.mp4", "bytes": 5}]}
        status, data = self.api.command("t-h-1", "create_case", "U1", body)
        self.assertEqual(status, 503)
        status, data = self.api.command("t-h-1", "create_case", "U1", body)
        self.assertEqual((status, data["repeated"]), (200, True))
        self.api.command("t-h-2", "setting", "U3", {"name": "hide_response", "value": "0"})


class JournalTests(ApiBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        make_data = cls.api.command("setup-import", "import", "U3", {"project": "PR1", "text": read_csv("input.csv"), "fileName": "input.csv"})
        assert make_data[0] == 200
        run_cycle(cls.api, "setup-cycle")

    def test_a_report_and_export(self):
        status, data = self.api.command("t-j-1", "save_filter", "U4", {"filter": {"project": "PR1", "folder": "Y"}})
        self.assertEqual(status, 200)
        code = data["code"]
        self.assertEqual([g["ext"] for g in data["rows"]], ["jpeg"])
        status, data = self.api.call("GET", f"/api/report?saved={code}")
        self.assertEqual(status, 200)
        self.assertEqual(data["filter"], {"project": "PR1", "folder": "Y"})
        self.assertEqual(data["code"], code)
        status, data = self.api.call("GET", f"/api/export.csv?saved={code}")
        self.assertEqual(data.splitlines()[0], "folder;extension;count;bytes;renamed;conflicts")

    def test_b_events_paging_and_search(self):
        status, data = self.api.call("GET", "/api/events?size=5")
        self.assertEqual((status, data["page"], len(data["rows"])), (200, 1, 5))
        self.assertEqual(data["total"], 8)
        status, data = self.api.call("GET", "/api/events?q=PL-0001")
        self.assertEqual(data["total"], 7)
        status, data = self.api.call("GET", "/api/events?size=0")
        self.assertEqual(status, 400)

    def test_c_diagnostics_panel_data(self):
        status, data = self.api.call("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(data["service"], "ok")
        self.assertIn("last_command", data)
        self.assertIn("last_refusal", data)


if __name__ == "__main__":
    unittest.main()
