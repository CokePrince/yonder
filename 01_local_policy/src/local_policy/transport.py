"""Bounded HTTPS transport; host 02 owns participant consent and execution policy."""
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener


@dataclass
class ModelConfig:
    base_url: str
    model: str
    api_key: str = field(repr=False)


def load_config(path=None):
    values = {}
    if path is not None:
        for line in Path(path).read_text(encoding='utf-8-sig').splitlines():
            if '=' in line and not line.strip().startswith('#'):
                key, value = line.split('=', 1)
                values[key.strip()] = value.strip().strip('"\'')
    for name in ('LLM_API_KEY', 'LLM_BASE_URL', 'LLM_MODEL'):
        values[name] = os.environ.get(name) or values.get(name)
        if not values[name]:
            raise ValueError('Missing model configuration: ' + name)
    parsed = urlparse(values['LLM_BASE_URL'])
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment):
        raise ValueError('Model base URL must be HTTPS without embedded credentials/query/fragment')
    return ModelConfig(values['LLM_BASE_URL'].rstrip('/'), values['LLM_MODEL'], values['LLM_API_KEY'])


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('Model redirect refused')


class HttpsTransport:
    """No retries or response logging; every external call is visible to its caller."""
    def __init__(self, config, *, temperature=0.3, max_tokens=640, timeout=40,
                 thinking='disabled', reasoning_effort=None):
        if thinking not in ('disabled', 'enabled'):
            raise ValueError('thinking must be disabled or enabled')
        if reasoning_effort is not None and (thinking != 'enabled' or reasoning_effort not in ('low', 'high')):
            raise ValueError('reasoning_effort requires enabled thinking and must be low or high')
        self.config = config
        self.temperature, self.max_tokens, self.timeout = temperature, max_tokens, timeout
        self.thinking, self.reasoning_effort = thinking, reasoning_effort
        self.metadata = []

    def wire_body(self, body):
        body = {**body, 'temperature': self.temperature, 'max_tokens': self.max_tokens,
                'thinking': {'type': self.thinking}}
        body.pop('reasoning_effort', None)
        if self.reasoning_effort is not None:
            body['reasoning_effort'] = self.reasoning_effort
        return body

    def __call__(self, body):
        body = self.wire_body(body)
        request = Request(self.config.base_url + '/chat/completions',
                          data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
                          headers={'Authorization': 'Bearer ' + self.config.api_key, 'Content-Type': 'application/json'},
                          method='POST')
        start = time.monotonic()
        try:
            with build_opener(NoRedirect).open(request, timeout=self.timeout) as response:
                raw = json.load(response)
        except HTTPError as exc:
            raise ValueError(f'Model HTTP {exc.code}') from None
        except (TimeoutError, URLError, OSError):
            raise ValueError('Model transport unavailable or timed out') from None
        except (json.JSONDecodeError, UnicodeError):
            raise ValueError('Invalid model response JSON') from None
        if not isinstance(raw, dict):
            raise ValueError('Invalid model response envelope')
        self.metadata.append({'model': raw.get('model'), 'system_fingerprint': raw.get('system_fingerprint'),
                              'usage': raw.get('usage', {}), 'elapsed_ms': round((time.monotonic() - start) * 1000)})
        return raw
