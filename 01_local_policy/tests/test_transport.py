import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from local_policy.transport import HttpsTransport, ModelConfig, NoRedirect, load_config


class TransportTests(unittest.TestCase):
    def test_config_requires_explicit_safe_https_and_key_is_not_represented(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', {}, clear=True):
            path = Path(directory) / 'model.env'
            for url in ('http://bad.example', 'https://key@bad.example', 'https://bad.example?secret=x'):
                path.write_text('LLM_API_KEY=synthetic-key\nLLM_MODEL=fake\nLLM_BASE_URL=' + url, encoding='utf-8')
                with self.assertRaises(ValueError):
                    load_config(path)
            path.write_text('LLM_API_KEY=synthetic-key\nLLM_MODEL=fake\nLLM_BASE_URL=https://example.invalid', encoding='utf-8')
            config = load_config(path)
            self.assertNotIn('synthetic-key', repr(config))

    def test_native_body_and_metadata_without_secret_or_transcript_logging(self):
        response = {'model': 'fake', 'usage': {'prompt_tokens': 11, 'completion_tokens': 3},
                    'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': 'hello'}}]}
        class Opener:
            def open(self, req, timeout):
                body = json.loads(req.data)
                self.assertion = (body['thinking']['type'] == 'disabled' and timeout == 40)
                return io.BytesIO(json.dumps(response).encode())
        opener = Opener()
        transport = HttpsTransport(ModelConfig('https://example.invalid', 'fake', 'synthetic-key'))
        with patch('local_policy.transport.build_opener', return_value=opener):
            self.assertEqual(transport({'messages': [{'role': 'user', 'content': 'private-test-text'}]}), response)
        self.assertTrue(opener.assertion)
        self.assertNotIn('synthetic-key', str(transport.metadata))
        self.assertNotIn('private-test-text', str(transport.metadata))

    def test_redirect_and_http_errors_do_not_reveal_provider_response(self):
        with self.assertRaises(ValueError):
            NoRedirect().redirect_request(None, None, 302, '', {}, 'https://other.invalid')
        transport = HttpsTransport(ModelConfig('https://example.invalid', 'fake', 'synthetic-key'))
        with patch('local_policy.transport.build_opener') as opener:
            opener.return_value.open.side_effect = HTTPError('private-url', 401, 'secret-body', {}, None)
            with self.assertRaisesRegex(ValueError, '^Model HTTP 401$'):
                transport({'messages': []})

    def test_wire_body_matches_request_and_keeps_modes_separate(self):
        config = ModelConfig('https://example.invalid', 'fake', 'synthetic-key')
        body = {'messages': [], 'reasoning_effort': 'high', 'thinking': {'type': 'enabled'}}
        local = HttpsTransport(config)
        planner = HttpsTransport(config, thinking='enabled', reasoning_effort='low')
        self.assertEqual(local.wire_body(body)['thinking'], {'type': 'disabled'})
        self.assertNotIn('reasoning_effort', local.wire_body(body))
        expected = planner.wire_body(body)
        self.assertEqual(expected['thinking'], {'type': 'enabled'})
        self.assertEqual(expected['reasoning_effort'], 'low')
        self.assertEqual(body['reasoning_effort'], 'high')
        class Opener:
            def open(self, req, timeout):
                self.sent = json.loads(req.data)
                return io.BytesIO(b'{}')
        opener = Opener()
        with patch('local_policy.transport.build_opener', return_value=opener):
            planner(body)
        self.assertEqual(opener.sent, expected)
        with self.assertRaises(ValueError):
            HttpsTransport(config, reasoning_effort='low')


if __name__ == '__main__':
    unittest.main()
