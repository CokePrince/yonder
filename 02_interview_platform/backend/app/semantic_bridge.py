"""Load the sibling taxonomy prototype for researcher-only candidate evaluation."""
import asyncio
import importlib
import os
import sys
import threading
from pathlib import Path
from urllib.parse import urlparse

_IMPORT_LOCK = threading.Lock()
TAXONOMY_ROOT = Path(__file__).resolve().parents[3] / 'archive' / '01_public_data_taxonomy'


def taxonomy_modules():
    """Resolve the actual sibling modules and reject an unrelated ``src`` package."""
    root = TAXONOMY_ROOT.resolve()
    if not root.exists():
        raise ImportError('archived taxonomy prototype not present')
    with _IMPORT_LOCK:
        loaded = sys.modules.get('src')
        if loaded is not None:
            package_file = getattr(loaded, '__file__', None)
            if not package_file or not Path(package_file).resolve().is_relative_to(root):
                raise RuntimeError('taxonomy package name is already in use')
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        adapter = importlib.import_module('src.platform_adapter')
        assistant = importlib.import_module('src.interview_assistant')
        if not all(Path(module.__file__).resolve().is_relative_to(root) for module in (adapter, assistant)):
            raise RuntimeError('unexpected taxonomy module location')
        return adapter, assistant


class SemanticProvider:
    """Injected provider: mock by default; DeepSeek only when explicitly configured."""
    async def propose(self, data):
        mode = os.getenv('LLM_PROVIDER', 'mock')
        if mode == 'mock':
            return {'taxonomy_version': '0.1', 'proposal': {'labels': ['UNOBSERVABLE'],
                    'action': 'NO_INTERVENTION', 'utterance': '', 'policy_override': None},
                    'model': 'deterministic-mock-v1', 'temperature': None, 'usage': {}, 'mocked': True}
        if mode != 'deepseek':
            raise ValueError('unsupported provider')
        key = os.getenv('DEEPSEEK_API_KEY', '')
        if not key:
            raise ValueError('provider key missing')
        base = os.getenv('DEEPSEEK_BASE_URL', 'https://api.deepseek.com')
        url = urlparse(base)
        if url.scheme != 'https' or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError('invalid provider URL')
        config = {'LLM_API_KEY': key, 'LLM_BASE_URL': base, 'LLM_MODEL': os.getenv('DEEPSEEK_MODEL', 'deepseek-flash')}
        _, assistant = taxonomy_modules()
        return await asyncio.to_thread(assistant.propose, data, config, 1.0)
