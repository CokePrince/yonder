"""Portable public knowledge sample; never imports session evidence."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from domain_knowledge import RetrievalClient


class InterviewPackageTests(unittest.TestCase):
    def test_export_load_sources_and_scope(self):
        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location("export_package", root / "tools/export_interview_package.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with TemporaryDirectory() as directory:
            count = module.export_package(Path(directory))
            provider = RetrievalClient(directory)
            self.assertGreater(count, 70)
            self.assertEqual(len(provider.resource("sources")), 37)
            local = provider.retrieve("清洁维护和太吵高速共振位移", limit=100)
            self.assertIn("USE-005", [hit["id"] for hit in local])
            self.assertFalse(any(hit["id"].startswith(("EXPR-", "H")) for hit in local))
            self.assertFalse(any(hit["source_type"] == "DEVICE_VERIFIED" for hit in local))
            scoped = provider.retrieve("清洁维护", model_id="MODEL-CORNING-6774", limit=100)
            self.assertIn("USE-007", [hit["id"] for hit in scoped])
            # Every portable record points to a declared source.
            sources = {source["id"] for source in provider.resource("sources")}
            self.assertTrue(all(set(record["source_ids"]) <= sources for record in provider._records))
