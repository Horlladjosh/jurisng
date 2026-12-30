import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient

_SRC_DB = Path("data/nigerian_law.db")
_TMP_DIR = tempfile.TemporaryDirectory()
_TMP_DB = Path(_TMP_DIR.name) / "nigerian_law.db"
_TMP_APP_DB = Path(_TMP_DIR.name) / "app_state.db"
shutil.copy2(_SRC_DB, _TMP_DB)
os.environ["JURISNG_DB_PATH"] = str(_TMP_DB)
os.environ["JURISNG_APP_DB_PATH"] = str(_TMP_APP_DB)

import server
from engine.cleaner import clean_section_text


def tearDownModule():
    _TMP_DIR.cleanup()


class TestServerRetrieval(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Ensure deterministic offline test execution without external Gemini calls
        cls._orig_api_key = server.API_KEY
        server.API_KEY = ""
        cls.client = TestClient(server.app)

    @classmethod
    def tearDownClass(cls):
        server.API_KEY = cls._orig_api_key

    def test_health_and_corpus_metadata(self):
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json(), {"status": "ok"})

        statutes = self.client.get("/api/statutes")
        self.assertEqual(statutes.status_code, 200)
        rows = statutes.json()
        self.assertEqual(len(rows), 134)
        self.assertEqual(sum(r["total_sections"] for r in rows), 10179)

        cfrn_sections = self.client.get("/api/statute/sections", params={"statute": "Constitution of the Federal Republic of Nigeria"})
        self.assertEqual(cfrn_sections.status_code, 200)
        sec_list = cfrn_sections.json()
        sec_nums = [r["section_number"] for r in sec_list]
        for expected in ("1", "33", "254A", "254C", "319"):
            self.assertIn(expected, sec_nums)
        # Verify alphanumeric section ordering: 254 < 254A < 254B < 254C
        idx_254 = sec_nums.index("254")
        idx_254a = sec_nums.index("254A")
        idx_254b = sec_nums.index("254B")
        idx_254c = sec_nums.index("254C")
        self.assertLess(idx_254, idx_254a)
        self.assertLess(idx_254a, idx_254b)
        self.assertLess(idx_254b, idx_254c)

    def test_statute_sections_no_like_collisions(self):
        cyber_2015 = self.client.get("/api/statute/sections", params={"statute": "Cybercrimes (Prohibition, Prevention, etc.) Act, 2015"})
        self.assertEqual(cyber_2015.status_code, 200)
        rows_2015 = cyber_2015.json()
        self.assertEqual(len(rows_2015), 59)
        self.assertTrue(all(r["statute"] == "Cybercrimes (Prohibition, Prevention, etc.) Act, 2015" for r in rows_2015))

        itf = self.client.get("/api/statute/sections", params={"statute": "ITF Act"})
        self.assertEqual(itf.status_code, 200)
        rows_itf = itf.json()
        self.assertEqual(len(rows_itf), 17)
        self.assertTrue(all(r["statute"] == "ITF Act" for r in rows_itf))

    def test_cleaner_preserves_cap_english_words(self):
        prose = (
            "A company having a share capital, capable of increasing its issued share capital, "
            "or a captain in the Federal Capital Territory, Abuja, may capture capital."
        )
        self.assertEqual(clean_section_text(prose), prose)
        dirty = "Text here [Issue 1] Ll-30 CAP.Ll Trade Unions Act\n(2) Next sub."
        self.assertEqual(clean_section_text(dirty), "Text here\n(2) Next sub.")

    def test_restored_capital_text_in_database(self):
        cama_127 = self.client.get("/api/search", params={"q": "Section 127 CAMA"})
        self.assertEqual(cama_127.status_code, 200)
        txt_127 = cama_127.json()["results"][0]["full_text"]
        self.assertIn("share capital", txt_127)
        self.assertIn("issued share capital", txt_127)

        cfrn_2 = self.client.get("/api/search", params={"q": "Section 2 Constitution"})
        self.assertEqual(cfrn_2.status_code, 200)
        self.assertIn("Federal Capital Territory", cfrn_2.json()["results"][0]["full_text"])

    def test_direct_citation_lookup(self):
        resp = self.client.get("/api/search", params={"q": "Section 84 Evidence Act 2011"})
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertTrue(payload["results"])
        self.assertEqual(payload["results"][0]["section_number"], "84")
        self.assertIn("Evidence", payload["results"][0]["statute"])

        cfrn_resp = self.client.get("/api/search", params={"q": "Section 254C Constitution"})
        self.assertEqual(cfrn_resp.status_code, 200)
        cfrn_payload = cfrn_resp.json()
        self.assertTrue(cfrn_payload["results"])
        self.assertEqual(cfrn_payload["results"][0]["section_number"], "254C")
        self.assertIn("Constitution", cfrn_payload["results"][0]["statute"])

    def test_statute_overview_and_acronym_resolver(self):
        cases = [
            ("CFRN 1999", "Constitution of the Federal Republic of Nigeria"),
            ("CAMA", "Companies and Allied Matters Act"),
            ("POPA", "Public Officers Protection Act"),
            ("PIA", "Petroleum Industry Act"),
            ("NDLEA Act", "NDLEA Act"),
            ("Dishonoured Cheques Act", "Dishonoured Cheques Act"),
            ("National Lottery Act", "National Lottery Act"),
        ]
        for query, expected_statute_substr in cases:
            with self.subTest(query=query):
                resp = self.client.get("/api/search", params={"q": query})
                self.assertEqual(resp.status_code, 200)
                payload = resp.json()
                self.assertTrue(payload["results"], f"Expected overview results for {query}")
                self.assertIn(expected_statute_substr, payload["results"][0]["statute"])
                self.assertIn("Statute Overview", payload.get("statutory_concepts", []))

    def test_deterministic_legal_heuristics(self):
        resp = self.client.get("/api/search", params={"q": "fired me for taking maternity leave"})
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertTrue(payload["results"])
        self.assertEqual(payload["results"][0]["section_number"], "54")
        self.assertIn("Labour Act", payload["results"][0]["statute"])

        arrest_resp = self.client.get("/api/search", params={"q": "police arrested mother in lieu of suspect"})
        self.assertEqual(arrest_resp.status_code, 200)
        arrest_payload = arrest_resp.json()
        statutes = [r["statute"] for r in arrest_payload["results"]]
        self.assertTrue(any("Administration of Criminal Justice" in s or "Police" in s for s in statutes))

    def test_domain_locked_anti_bleed_retrieval(self):
        wages_resp = self.client.get("/api/search", params={"q": "employer refuses to pay unpaid wages"})
        self.assertEqual(wages_resp.status_code, 200)
        wages_payload = wages_resp.json()
        self.assertTrue(wages_payload["results"])
        self.assertTrue(
            any("Labour" in r["statute"] or "Constitution" in r["statute"] for r in wages_payload["results"]),
            f"Unexpected statutes returned: {[r['statute'] for r in wages_payload['results']]}",
        )

        # Unrelated gibberish should return empty results instead of padding with noise
        empty_resp = self.client.get("/api/search", params={"q": "zxqjvplm qwrtyz"})
        self.assertEqual(empty_resp.status_code, 200)
        self.assertEqual(empty_resp.json()["results"], [])

    def test_feedback_isolated_to_app_state_db(self):
        # Use strictly fictional test payload
        resp = self.client.post(
            "/api/feedback",
            json={
                "email": "test.researcher@example.test",
                "name": "Test Researcher",
                "category": "Bug Report",
                "statute_reference": "CAMA Sec 127",
                "message": "Fictional test bug submission verifying DB isolation.",
                "bot_check": "",
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["success"])
        self.assertIsNotNone(data["submission_id"])

        # Verify saved in app_state DB and NOT written into statutory DB
        app_conn = sqlite3.connect(_TMP_APP_DB)
        cnt_app = app_conn.execute("SELECT COUNT(*) FROM feedback_submissions WHERE email = 'test.researcher@example.test';").fetchone()[0]
        app_conn.close()
        self.assertEqual(cnt_app, 1)

        stat_conn = sqlite3.connect(_TMP_DB)
        has_tbl = stat_conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='feedback_submissions';").fetchone()
        stat_conn.close()
        self.assertIsNone(has_tbl)


if __name__ == "__main__":
    unittest.main()
