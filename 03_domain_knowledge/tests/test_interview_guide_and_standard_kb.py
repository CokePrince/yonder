import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from domain_knowledge import RetrievalClient


class InterviewGuideAndStandardKBTests(unittest.TestCase):
    def test_builtin_interview_guide_exposed_in_describe_and_resource(self):
        client = RetrievalClient()
        desc = client.describe()
        self.assertIn("interview_guide", desc)
        guide = desc["interview_guide"]
        self.assertIsInstance(guide, str)
        self.assertGreater(len(guide), 200)
        for keyword in ("标准台式振荡器", "小型点动振荡器", "多管", "微孔板", "C07m"):
            self.assertIn(keyword, guide)
        res = client.resource("interview_guide")
        self.assertEqual(res, {"text": guide})
        self.assertIn("interview_guide", desc["resources"])

    def test_standard_template_directory_nested_wrapper_and_assets(self):
        with TemporaryDirectory() as directory:
            outer = Path(directory)
            # Simulate macOS zip extraction wrapper + __MACOSX noise
            (outer / "__MACOSX").mkdir()
            pkg = outer / "centrifuge_kb"
            (pkg / "knowledge").mkdir(parents=True)
            (pkg / "asr").mkdir(parents=True)
            (pkg / "stimuli" / "photos").mkdir(parents=True)

            (pkg / "knowledge" / "concepts.jsonl").write_text(
                json.dumps({
                    "id": "CON-001",
                    "category": "part",
                    "canonical": "转子",
                    "aliases": ["角转子", "rotor"],
                    "definition": "离心机内部承载离心管的旋转部件。",
                    "source_ids": [],
                }, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            (pkg / "knowledge" / "usage.jsonl").write_text(
                json.dumps({
                    "id": "METH-001",
                    "terms": ["机型", "离心机"],
                    "text": "开场先了解受访者使用的是台式微量还是立式大容量离心机。",
                    "source_type": "INTERVIEW_METHOD",
                    "source_locator": "knowledge/usage.jsonl#METH-001",
                    "purposes": ["local_context", "planner"],
                }, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            (pkg / "knowledge" / "families.jsonl").write_text(
                json.dumps({
                    "id": "FAM-BENCH",
                    "label": "台式微量离心机",
                    "title": "台式微量离心机",
                    "photo_id": "PHOTO-CACHE",
                }, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            (pkg / "knowledge" / "interview_guide.md").write_text(
                "# 离心机访谈指引\n\n开场自然确认离心机形态，避免诱导未提及的痛点。\n",
                encoding="utf-8",
            )
            (pkg / "asr" / "hotwords.csv").write_text(
                "term,weight\n转子,10\n",
                encoding="utf-8",
            )
            (pkg / "asr" / "normalization_rules.json").write_text(
                json.dumps({"专子": "转子"}, ensure_ascii=False),
                encoding="utf-8",
            )
            (pkg / "stimuli" / "photos" / "local.jpg").write_bytes(b"\xff\xd8local")
            (pkg / "stimuli" / "photos" / "cached.jpg").write_bytes(b"\xff\xd8cached")
            (pkg / "stimuli" / "manifest.jsonl").write_text(
                "\n".join([
                    json.dumps({"id": "PHOTO-LOCAL", "local_path": "stimuli/photos/local.jpg"}),
                    json.dumps({"id": "PHOTO-CACHE", "cache_target": "stimuli/photos/cached.jpg"}),
                ]) + "\n",
                encoding="utf-8",
            )

            client = RetrievalClient(kb_path=outer)
            self.assertTrue(client.kb_version.startswith("sha256:"))
            desc = client.describe()
            self.assertEqual(desc["kb_id"], "centrifuge_kb")
            self.assertEqual(desc["domain"], "centrifuge_kb")
            self.assertIn("开场自然确认离心机形态", desc["interview_guide"])
            self.assertEqual(client.resource("interview_guide"), {"text": desc["interview_guide"]})
            self.assertEqual(len(client.resource("families")), 1)
            self.assertEqual(client.resource("families")[0]["id"], "FAM-BENCH")
            self.assertEqual(client.resource("asr_normalization"), {"专子": "转子"})
            self.assertEqual(client.resource("asr_hotwords")[0]["term"], "转子")

            concept_hits = client.retrieve("换角转子")
            self.assertEqual([h["id"] for h in concept_hits], ["CON-001"])
            self.assertEqual(concept_hits[0]["source_type"], "FIELD_CONTEXT")

            method_hits = client.retrieve("离心机")
            self.assertTrue(any(h["id"] == "METH-001" and h["source_type"] == "INTERVIEW_METHOD" for h in method_hits))

            self.assertEqual(client.asset("PHOTO-LOCAL")["data"], b"\xff\xd8local")
            self.assertEqual(client.asset("PHOTO-CACHE")["data"], b"\xff\xd8cached")

            # Adding manifest.json overrides metadata and changes kb_version
            prev_version = client.kb_version
            (pkg / "manifest.json").write_text(
                json.dumps({
                    "kb_id": "centrifuge-v1",
                    "name": "离心机知识库",
                    "domain": "离心机",
                    "description": "离心机领域知识与访谈指引",
                    "language": "zh",
                    "topic_aliases": ["离心机", "centrifuge"],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            client2 = RetrievalClient(kb_path=outer)
            self.assertNotEqual(prev_version, client2.kb_version)
            desc2 = client2.describe()
            self.assertEqual(desc2["kb_id"], "centrifuge-v1")
            self.assertEqual(desc2["domain"], "离心机")
            self.assertEqual(desc2["topic_aliases"], ["离心机", "centrifuge"])

    def test_records_external_package_supports_interview_method_and_guide(self):
        with TemporaryDirectory() as directory:
            outer = Path(directory)
            pkg = outer / "wrapped_pkg"
            pkg.mkdir()
            manifest = {
                "schema_version": 1,
                "kb_id": "method-test",
                "domain": "测试领域",
                "description": "支持访谈方法与指引",
                "records": "records.jsonl",
            }
            records = [
                {
                    "id": "M1",
                    "text": "优先了解受访者的常见使用形态。",
                    "terms": ["使用形态"],
                    "source_type": "INTERVIEW_METHOD",
                    "source_locator": "guide#M1",
                }
            ]
            (pkg / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            (pkg / "records.jsonl").write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
                encoding="utf-8",
            )
            (pkg / "interview_guide.md").write_text("# 外部包访谈指引\n先聊设备再聊感受。", encoding="utf-8")

            client = RetrievalClient(kb_path=outer)
            desc = client.describe()
            self.assertEqual(desc["kb_id"], "method-test")
            self.assertIn("先聊设备再聊感受", desc["interview_guide"])
            self.assertEqual(client.resource("interview_guide"), {"text": desc["interview_guide"]})
            hits = client.retrieve("使用形态")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["source_type"], "INTERVIEW_METHOD")


if __name__ == "__main__":
    unittest.main()
