"""Real synthetic media: upload inspection and C11 bounds in both execution paths."""
import io
import json
import subprocess
import wave
from uuid import uuid4

import pytest
from local_policy.policy import ModelTurn
from test_all_components_flow import display
from test_components_runtime import action
from test_local_loop import native, send, internal


def wav():
    out = io.BytesIO()
    with wave.open(out, 'wb') as stream:
        stream.setnchannels(1); stream.setsampwidth(2); stream.setframerate(8000)
        stream.writeframes(bytes(32000))
    return out.getvalue()


@pytest.fixture(scope='module')
def videos(tmp_path_factory):
    folder = tmp_path_factory.mktemp('synthetic-video')
    results = {}
    for ext, codec in [('mp4', 'libx264'), ('webm', 'libvpx')]:
        path = folder / ('test.' + ext)
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=32x32:r=10:d=2',
                        '-c:v', codec, '-pix_fmt', 'yuv420p', '-y', str(path)], check=True)
        results[ext] = path.read_bytes()
    for name, codec, pixel_format in [('unsupported-codec', 'mpeg4', 'yuv420p'), ('unsupported-pixels', 'libx264', 'yuv444p')]:
        path = folder / (name + '.mp4')
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=32x32:r=10:d=1',
                        '-c:v', codec, '-pix_fmt', pixel_format, '-y', str(path)], check=True)
        results[name] = path.read_bytes()
    return results


def grant(client, consented):
    prefix, headers = consented
    response = client.post(prefix + '/consent', headers=headers, json={'idempotency_key': str(uuid4()),
        'accepted': True, 'audio_processing': True, 'audio_storage': True, 'image_upload': True})
    assert response.status_code == 200


def upload(client, consented, content, mime, key=None, headers=None):
    prefix, participant_headers = consented
    return client.post(prefix + '/media/upload', headers=participant_headers if headers is None else headers,
        data={'idempotency_key': key or str(uuid4())}, files={'file': ('test', content, mime)})


@pytest.mark.parametrize('kind,mime,codec', [('wav', 'audio/wav', 'pcm_s16le'),
    ('mp4', 'video/mp4', 'h264'), ('webm', 'video/webm', 'vp8')])
def test_upload_inspects_content_and_idempotency(client, consented, videos, kind, mime, codec):
    grant(client, consented)
    content = wav() if kind == 'wav' else videos[kind]
    key = str(uuid4())
    result = upload(client, consented, content, mime, key)
    assert result.status_code == 200, result.text
    asset = result.json()['media'][-1]
    assert asset['duration_seconds'] == pytest.approx(2, abs=.05)
    assert any(stream['codec'] == codec for stream in asset['streams'])
    duplicate = upload(client, consented, content, mime, key)
    assert duplicate.status_code == 200
    assert [a['asset_id'] for a in duplicate.json()['media']] == [asset['asset_id']]
    assert upload(client, consented, content, mime, headers={}).status_code in (401, 403, 404)


def test_rejects_invalid_and_mislabelled_media(client, consented, videos):
    grant(client, consented)
    assert upload(client, consented, b'not media', 'audio/wav').status_code == 415
    assert upload(client, consented, wav(), 'video/mp4').status_code == 415
    assert upload(client, consented, videos['mp4'], 'audio/mp4').status_code == 415
    assert upload(client, consented, videos['unsupported-codec'], 'video/mp4').status_code == 415
    assert upload(client, consented, videos['unsupported-pixels'], 'video/mp4').status_code == 415


def test_missing_inspector_is_reported_and_consent_is_required(client, consented, monkeypatch):
    assert upload(client, consented, wav(), 'audio/wav').status_code == 403
    grant(client, consented)
    monkeypatch.setenv('FFPROBE_PATH', 'nonexistent-ffprobe-for-test')
    response = upload(client, consented, wav(), 'audio/wav')
    assert response.status_code == 503
    assert 'ffprobe' in response.json()['detail']


def test_bounds_direct_and_proxy(client, consented, native, researcher):
    grant(client, consented)
    asset = upload(client, consented, wav(), 'audio/wav').json()['media'][-1]
    component = display(client, consented, native, 'C11', 'T2', {'asset_id': asset['asset_id']})
    assert action(client, consented, component, 'rendered').status_code == 200
    data = {'asset_id': asset['asset_id'], 'start_seconds': .1, 'end_seconds': 2.01}
    assert action(client, consented, component, 'submitted', data=data).status_code == 422
    def response(messages, tools):
        if any(m['role'] == 'tool' for m in messages):
            return ModelTurn({'role': 'assistant', 'content': 'Invalid selection.'})
        args = {'component_instance_id': component['component_instance_id'], 'action': 'submit', 'data': data}
        return ModelTurn({'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'out-of-bounds',
            'type': 'function', 'function': {'name': 'submit_component', 'arguments': json.dumps(args)}}]})
    native.response = response
    assert send(client, consented, 'Save this range.').status_code == 200
    events = internal(client, consented, researcher)
    assert not any(e['event_type'] == 'component.action' and e['payload']['status'] == 'submitted' for e in events)
    assert any(e['event_type'] == 'tool.receipt' and e['payload']['name'] == 'submit_component' and e['payload']['status'] != 'succeeded' for e in events)
    assert action(client, consented, component, 'submitted', data={**data, 'end_seconds': 2}).status_code == 200


def test_legacy_duration_reads_actual_file(client, consented, api_module):
    from backend.app.component_contracts import validate_data
    grant(client, consented)
    asset = upload(client, consented, wav(), 'audio/wav').json()['media'][-1]
    asset.pop('duration_seconds')
    state = {'media': [asset]}
    resolver = lambda a: api_module.asset_duration(a, api_module.MEDIA)
    data = {'asset_id': asset['asset_id'], 'start_seconds': 0, 'end_seconds': 2.01}
    with pytest.raises(ValueError):
        validate_data('C11', data, {}, state, resolver)
    validate_data('C11', {**data, 'end_seconds': 2}, {}, state, resolver)


def test_media_inspection_does_not_block_other_requests(client, consented, api_module, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    grant(client, consented)
    started, release = threading.Event(), threading.Event()
    original = api_module.probe_media
    def waiting_probe(*args):
        started.set()
        assert release.wait(5)
        return original(*args)
    monkeypatch.setattr(api_module, 'probe_media', waiting_probe)
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(upload, client, consented, wav(), 'audio/wav')
        try:
            assert started.wait(3)
            health = pool.submit(client.get, '/api/health')
            assert health.result(timeout=2).status_code == 200
        finally:
            release.set()
        assert pending.result(timeout=5).status_code == 200
