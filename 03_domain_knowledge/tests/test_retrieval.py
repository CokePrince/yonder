import unittest

from domain_knowledge import RetrievalClient


class RetrievalTests(unittest.TestCase):
    def test_annotation_assets_and_provenance(self):
        import hashlib
        client=RetrievalClient()
        for asset_id,media_type in [('BENCH-001','image/png'),('VIDEO-001','video/mp4')]:
            asset=client.asset(asset_id)
            self.assertEqual(asset['media_type'],media_type)
            self.assertEqual(hashlib.sha256(asset['data']).hexdigest(),asset['metadata']['sha256'])
        self.assertEqual(client.asset('BENCH-001')['metadata']['origin_type'],'synthetic')
        self.assertTrue(client.asset('VIDEO-001')['metadata']['source_page'].startswith('https://'))

    def test_families_resource(self):
        client = RetrievalClient()
        families = client.resource("families")
        self.assertTrue(len(families) >= 3)
        ids = {f["id"] for f in families}
        self.assertTrue({"FAM-DESKTOP", "FAM-MINI", "FAM-MULTI"}.issubset(ids))
        desktop = next(f for f in families if f["id"] == "FAM-DESKTOP")
        self.assertEqual(desktop["title"], "标准台式振荡器")
        self.assertEqual(desktop.get("photo_id"), "PHOTO-003")
    @classmethod
    def setUpClass(cls):
        cls.client = RetrievalClient()

    def test_alias_and_provenance(self):
        results = self.client.retrieve("我用EP管混匀")
        self.assertTrue(any(result["id"] == "CONT-001" for result in results))
        for result in results:
            self.assertEqual(result["source_type"], "FIELD_CONTEXT")
            self.assertIn("SRC-", result["source_locator"])
            self.assertEqual(result["kb_version"], self.client.kb_version)
            self.assertIsNone(result["model_scope"])

    def test_hypotheses_stay_out_of_local_context(self):
        query = "高速共振位移/走位甚至跌落台面，机器走位"
        local = self.client.retrieve(query, limit=100)
        self.assertFalse(any(x["id"].startswith(("H", "EXPR-")) for x in local))
        planner = self.client.retrieve(query, purpose="planner", limit=100)
        self.assertTrue(any(x["id"] == "H01" and x["source_type"] == "MARKET_HYPOTHESIS" for x in planner))

    def test_only_explicit_verified_model(self):
        self.assertFalse(any(x["source_type"] == "DEVICE_VERIFIED" for x in self.client.retrieve("Vortex 1")))
        result = self.client.retrieve("规格", model_id="MODEL-IKA-V1")[0]
        self.assertEqual((result["source_type"], result["model_scope"]), ("DEVICE_VERIFIED", "MODEL-IKA-V1"))
        self.assertIn("SRC-IKA-V1", result["source_locator"])
        self.assertEqual(self.client.retrieve("规格", model_id="unknown"), [])

    def test_limits_empty_and_unknown_purpose(self):
        self.assertEqual(self.client.retrieve(""), [])
        self.assertEqual(self.client.retrieve("EP管", limit=0), [])
        with self.assertRaises(ValueError):
            self.client.retrieve("EP管", purpose="other")

    def test_description_retrieval_without_complete_alias(self):
        hits = self.client.retrieve("施加接触压力才激活振荡")
        self.assertIn("MODE-001", [hit["id"] for hit in hits])
        self.assertTrue(all(hit["source_locator"] and hit["kb_version"] for hit in hits))
        self.assertTrue(all(hit["source_type"] == "FIELD_CONTEXT" for hit in hits))

    def test_exact_alias_precedes_partial_description_and_noise_stays_empty(self):
        self.assertEqual(self.client.retrieve("EP管", limit=1)[0]["id"], "CONT-001")
        for query in ("这个怎么样", "规格", "完全无关的天气预报", "the and what"):
            self.assertEqual(self.client.retrieve(query), [], query)

    def test_description_cannot_bypass_experience_or_model_filters(self):
        local = self.client.retrieve("高速共振位移跌落台面", limit=100)
        self.assertFalse(any(hit["id"].startswith(("H", "EXPR-")) for hit in local))
        self.assertFalse(any(hit["source_type"] == "DEVICE_VERIFIED" for hit in local))

    def test_usage_context_and_model_specific_maintenance(self):
        hits = self.client.retrieve("清洁维护", limit=100)
        self.assertIn("USE-005", [hit["id"] for hit in hits])
        self.assertNotIn("USE-007", [hit["id"] for hit in hits])
        scoped = self.client.retrieve("清洁维护", model_id="MODEL-CORNING-6774", limit=100)
        detail = next(hit for hit in scoped if hit["id"] == "USE-007")
        self.assertEqual(detail["model_scope"], "MODEL-CORNING-6774")
        self.assertIn("#page=4", detail["source_locator"])
        wrong = self.client.retrieve("清洁维护", model_id="MODEL-IKA-V3", limit=100)
        self.assertNotIn("USE-007", [hit["id"] for hit in wrong])


if __name__ == "__main__":
    unittest.main()
