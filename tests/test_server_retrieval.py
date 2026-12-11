import os
import shutil
import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient

_SRC_DB = Path("data/nigerian_law.db")
_TMP_DIR = tempfile.TemporaryDirectory()
_TMP_DB = Path(_TMP_DIR.name) / "nigerian_law.db"
shutil.copy2(_SRC_DB, _TMP_DB)
os.environ["JURISNG_DB_PATH"] = str(_TMP_DB)

import server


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
        sec_nums = {r["section_number"] for r in cfrn_sections.json()}
        for expected in ("1", "33", "254A", "254C", "319"):
            self.assertIn(expected, sec_nums)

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


if __name__ == "__main__":
    unittest.main()
