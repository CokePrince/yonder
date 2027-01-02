import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from domain_knowledge import RetrievalClient


class ExternalPackageTests(unittest.TestCase):
    def test_external_package_and_disabled_provider(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = {"schema_version": 1, "kb_id": "coffee", "domain": "coffee",
                        "description": "Coffee brewing knowledge", "language": "en",
                        "records": "records.jsonl", "resources": {"visual_index": {"path": "images.json", "format": "json"}}}
            records = [
                {"id": "grind", "text": "Grind size affects extraction.", "terms": ["GRIND"],
                 "source_type": "FIELD_CONTEXT", "source_locator": "guide#grind"},
                {"id": "hyp", "text": "Hypothesis", "terms": ["grind"],
                 "source_type": "MARKET_HYPOTHESIS", "source_locator": "guide#hyp"},
                {"id": "scoped", "text": "Model specification", "terms": ["grind"],
                 "source_type": "DEVICE_VERIFIED", "source_locator": "guide#model", "model_scope": "M1"}]
            (root / 'manifest.json').write_text(json.dumps(manifest), encoding='utf8')
            (root / 'records.jsonl').write_text('\n'.join(map(json.dumps, records)), encoding='utf8')
            (root / 'images.json').write_text('[{"id":"cup"}]', encoding='utf8')
            provider = RetrievalClient(kb_path=root)
            self.assertEqual(provider.describe()['domain'], 'coffee')
            self.assertEqual(provider.resource('visual_index'), [{'id': 'cup'}])
            self.assertEqual([x['id'] for x in provider.retrieve('grind')], ['grind'])
            self.assertEqual([x['id'] for x in provider.retrieve('extraction')], ['grind'])
            self.assertEqual(provider.retrieve('specification'), [])
            self.assertEqual([x['id'] for x in provider.retrieve('specification', model_id='M1')], ['scoped'])
            self.assertEqual(provider.retrieve('hypothesis'), [])
            self.assertEqual([x['id'] for x in provider.retrieve('GrInd', purpose='planner', model_id='M1')], ['grind', 'hyp', 'scoped'])
            self.assertTrue(all(x['kb_version'] == provider.kb_version for x in provider.retrieve('grind')))
            previous = provider.kb_version
            (root / 'images.json').write_text('[]', encoding='utf8')
            self.assertEqual(provider.resource('visual_index'), [{'id': 'cup'}])
            updated = RetrievalClient(kb_path=root)
            self.assertNotEqual(previous, updated.kb_version)
            self.assertEqual(updated.resource('visual_index'), [])
            manifest['records'] = '../outside.jsonl'
            (root / 'manifest.json').write_text(json.dumps(manifest), encoding='utf8')
            with self.assertRaises(ValueError):
                RetrievalClient(kb_path=root)
        empty = RetrievalClient.disabled()
        self.assertIsNone(empty.describe())
        self.assertEqual(empty.retrieve('anything'), [])
        with self.assertRaises(KeyError):
            empty.resource('visual_index')

    def test_builtin_metadata_resources(self):
        provider = RetrievalClient()
        self.assertEqual(provider.describe()['kb_id'], 'vortex-example')
        self.assertIn('涡旋振荡器使用体验', provider.describe()['topic_aliases'])
        self.assertTrue(provider.resource('visual_index'))
        self.assertTrue(provider.resource('asr_normalization'))
        self.assertEqual(len(provider.resource('asr_hotwords')), 177)
        photo = provider.asset('PHOTO-001')
        self.assertEqual((photo['media_type'], photo['filename']), ('image/jpeg', 'PHOTO-001.jpg'))
        self.assertTrue(photo['data'].startswith(b'\xff\xd8'))
        self.assertEqual(photo['metadata']['id'], 'PHOTO-001')
        with self.assertRaises(KeyError):
            provider.asset('VIS-001')

    def test_external_asset_and_missing_resource(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = {'schema_version': 1, 'kb_id': 'test', 'domain': 'test',
                        'description': 'test', 'records': 'records.jsonl',
                        'topic_aliases': ['topic'],
                        'resources': {'visual_index': {'path': 'images.json', 'format': 'json'}}}
            (root / 'manifest.json').write_text(json.dumps(manifest), encoding='utf8')
            (root / 'records.jsonl').write_text('', encoding='utf8')
            (root / 'images.json').write_text(json.dumps([
                {'id': 'photo', 'local_path': 'photo.jpg', 'source_page': 'source'},
                {'id': 'escape', 'local_path': '../photo.jpg'}]), encoding='utf8')
            (root / 'photo.jpg').write_bytes(b'example')
            provider = RetrievalClient(root)
            self.assertEqual(provider.describe()['topic_aliases'], ['topic'])
            self.assertEqual(provider.asset('photo')['data'], b'example')
            self.assertEqual(provider.asset('photo')['metadata']['source_page'], 'source')
            for asset_id in ('escape', 'unknown'):
                with self.assertRaises(KeyError):
                    provider.asset(asset_id)
            del manifest['resources']
            (root / 'manifest.json').write_text(json.dumps(manifest), encoding='utf8')
            with self.assertRaises(KeyError):
                RetrievalClient(root).asset('photo')


if __name__ == '__main__':
    unittest.main()
