import io
import wave
from uuid import uuid4


def test_topic_trail_uses_summary_sources_and_corrections(api_module):
    events = [
        {'event_id': 'a', 'actor': 'participant', 'event_type': 'participant.utterance.final', 'payload': {}},
        {'event_id': 'b', 'actor': 'participant', 'event_type': 'participant.utterance.corrected', 'payload': {'correction_of': 'a'}},
    ]
    def item(topic, summary, source):
        return {'topic': topic, 'summary': summary, 'source_event_ids': [source]}
    publications = [{'session_id': 's', 'based_on_event_seq': 2, 'topic_summaries': [
        item('旧内容', '旧内容已更正', 'a'), item('无小结', '', 'b'), item('当前话题', '更正后的总结', 'b')]}]
    assert api_module.participant_topics('s', events, publications) == [item('当前话题', '更正后的总结', 'b')]


def test_participant_topics_localizes_english_keys_and_drops_raw_internal_keys(api_module):
    events = [
        {'event_id': 'e1', 'actor': 'participant', 'event_type': 'participant.utterance.final', 'payload': {}},
        {'event_id': 'e2', 'actor': 'participant', 'event_type': 'participant.utterance.final', 'payload': {}},
        {'event_id': 'e3', 'actor': 'participant', 'event_type': 'participant.utterance.final', 'payload': {}},
    ]

    def item(topic, summary, source):
        return {'topic': topic, 'summary': summary, 'source_event_ids': [source]}

    publications = [{'session_id': 's', 'based_on_event_seq': 3, 'topic_summaries': [
        item('pain_points', '高速下机身会移位', 'e1'),
        item('improvement_expectation', '希望底脚更稳', 'e2'),
        item('overall_evaluation_and_purchase_intent', '整体还行但不会优先复购', 'e3'),
        item('raw_internal_key', '不该泄露的内部键', 'e1'),
        item('unmapped lower words', '也不该泄露', 'e2'),
    ]}]
    result = api_module.participant_topics('s', events, publications)
    assert [entry['topic'] for entry in result] == [
        '整体评价与购买意愿',
        '改进期待',
        '主要痛点',
    ]
    assert all('raw_internal_key' not in entry['topic'] for entry in result)


def test_recording_final_segment_after_pause_and_end(client, participant):
    prefix, headers = participant
    response = client.post(prefix + '/consent', headers=headers, json={
        'idempotency_key': str(uuid4()), 'accepted': True, 'audio_processing': True, 'audio_storage': True})
    assert response.status_code == 200
    audio = io.BytesIO()
    with wave.open(audio, 'wb') as output:
        output.setnchannels(1); output.setsampwidth(2); output.setframerate(16000)
        output.writeframes(b'\0\0' * 16000)
    for action in ('pause', 'end'):
        assert client.post(prefix + '/control', headers=headers, json={'idempotency_key': str(uuid4()), 'action': action}).status_code == 200
        key = str(uuid4())
        def upload():
            return client.post(prefix + '/media/upload', headers=headers,
                data={'idempotency_key': key, 'recording': 'true'}, files={'file': ('recording.wav', audio.getvalue(), 'audio/wav')})
        response = upload()
        assert response.status_code == 200, response.text
        media = response.json()['media']
        assert media[-1]['session_recording'] is True
        assert media[-1]['duration_seconds'] == 1
        assert upload().json()['media'] == media
        asset = client.get(prefix + '/media/' + media[-1]['asset_id'], headers=headers)
        assert asset.content == audio.getvalue()
    # Revoked authorization also rejects late recording chunks.
    response = client.post(prefix + '/consent', headers=headers, json={'idempotency_key': str(uuid4()), 'accepted': False})
    assert response.status_code == 200
    response = client.post(prefix + '/media/upload', headers=headers,
        data={'idempotency_key': str(uuid4()), 'recording': 'true'}, files={'file': ('recording.wav', audio.getvalue(), 'audio/wav')})
    assert response.status_code == 403
