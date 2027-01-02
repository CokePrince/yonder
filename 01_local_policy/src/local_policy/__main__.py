"""One decision step; emit tool proposals for 02, never execute tools."""
import argparse
import json
from pathlib import Path
import sys

from . import NativeChatAdapter, REFERENCE_TOOLS, decide
from .transport import HttpsTransport, load_config


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, help='LocalPolicyContext JSON')
    parser.add_argument('--config', help='Explicit credential file; otherwise use environment variables')
    parser.add_argument('--tools', help='02 current native tool whitelist JSON; default empty')
    parser.add_argument('--fake', action='store_true', help='Contract demo only; no LLM request')
    args = parser.parse_args()
    context = json.loads(Path(args.input).read_text(encoding='utf-8-sig'))
    tools = json.loads(Path(args.tools).read_text(encoding='utf-8-sig')) if args.tools else []
    if args.fake:
        def transport(body):
            return {'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant',
                    'content': '你想从哪方面继续聊？（fake adapter 演示）'}}]}
        adapter = NativeChatAdapter('fake-scripted', transport)
    else:
        config = load_config(args.config)
        adapter = NativeChatAdapter(config.model, HttpsTransport(config))
    output = decide(context, tools, adapter)
    print(json.dumps({'mode': 'fake_adapter' if args.fake else 'real_llm', 'result': output.result,
                      'assistant_message': output.assistant_message, 'current_event_id': output.current_event_id},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
