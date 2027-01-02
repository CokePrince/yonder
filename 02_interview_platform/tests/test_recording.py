from uuid import uuid4


def test_record_requires_authorization_and_consent_and_exports(client, api_module, participant, researcher):
    from backend.app.recording import register_recording_routes
    if not any(getattr(r, 'path', '') == '/api/research/sessions/{sid}/record' for r in api_module.app.routes):
        register_recording_routes(api_module.app, api_module)
    prefix, headers = participant
    path = prefix.replace('/api/sessions/', '/api/research/sessions/') + '/record'
    assert client.get(path).status_code == 401
    assert client.get(path, headers=researcher).status_code == 403
    response = client.post(prefix + '/consent', headers=headers, json={'idempotency_key':str(uuid4()), 'accepted':True})
    assert response.status_code == 200
    response = client.post(prefix + '/messages', headers=headers, json={'idempotency_key':str(uuid4()), 'text':'<script>record</script>'})
    assert response.status_code == 200, response.text
    result = client.get(path, headers=researcher)
    assert result.status_code == 200, result.text
    body = result.json()
    assert any(e['payload'].get('text') == '<script>record</script>' for e in body['events'])
    assert body['model_runs'] is None
    rendered = client.get(path + '?format=html', headers=researcher)
    assert rendered.status_code == 200
    assert '&lt;script&gt;record&lt;/script&gt;' in rendered.text
    assert '<script>record</script>' not in rendered.text
    response = client.post(prefix + '/consent', headers=headers, json={'idempotency_key':str(uuid4()), 'accepted':False})
    assert response.status_code == 200
    assert client.get(path, headers=researcher).status_code == 403


def test_human_readable_html_keeps_operations_separate():
    from backend.app.recording import _dialogue, _html
    events = [
        {'sequence_no': 1, 'event_type': 'participant.utterance.final', 'actor': 'participant', 'occurred_at': '2026-11-08T01:00:00+00:00', 'payload': {'text': 'actual speech'}},
        {'sequence_no': 2, 'event_type': 'component.action', 'actor': 'participant', 'occurred_at': '2026-11-08T01:01:00+00:00', 'payload': {'text': 'not speech'}},
    ]
    assert [e['display_text'] for e in _dialogue(events)] == ['actual speech']
    record = {'session': {'study': {'title': 'topic'}}, 'events': events, 'evidence': [], 'intelligence_tasks': [], 'intelligence_strategies': [], 'intelligence_curations': [], 'intelligence_curation_history': [], 'model_runs': None, 'api_traces': [{'id': 'trace', 'started_at': '2026-11-08T01:02:00+00:00', 'kind': 'local_policy', 'status': 'succeeded', 'duration_ms': 3, 'request': {'message': '<safe>'}}]}
    document = _html(record)
    assert 'actual speech' in document and 'component.action' in document
    assert '2026-11-08 09:00:00 UTC+08:00' in document
    assert 'local_policy' in document and '&lt;safe&gt;' in document


def test_deterministic_record_export_md_pdf_docx(client, api_module, participant, researcher):
    import io
    from docx import Document
    from PIL import Image

    from backend.app.recording import register_recording_routes
    if not any(getattr(r, 'path', '') == '/api/research/sessions/{sid}/record' for r in api_module.app.routes):
        register_recording_routes(api_module.app, api_module)

    prefix, headers = participant
    path = prefix.replace('/api/sessions/', '/api/research/sessions/') + '/record'
    assert client.post(prefix + '/consent', headers=headers, json={
        'idempotency_key': str(uuid4()), 'accepted': True, 'image_upload': True,
    }).status_code == 200
    assert client.post(prefix + '/messages', headers=headers, json={
        'idempotency_key': str(uuid4()), 'text': '我平时主要用台式涡旋仪混匀 15 毫升离心管。',
    }).status_code == 200

    # Attach an image and verify it embeds cleanly without LLM
    img = Image.new('RGB', (120, 80), 'white')
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    up = client.post(prefix + '/images/upload', headers=headers, data={'idempotency_key': str(uuid4())},
                     files={'file': ('bench.png', buf.getvalue(), 'image/png')})
    assert up.status_code == 200
    asset_id = up.json()['images'][-1]['asset_id']

    from backend.app.record_export import export_session_record
    base_record = client.get(path, headers=researcher).json()
    base_record['events'].extend([
        {
            'sequence_no': len(base_record['events']) + 1,
            'event_id': str(uuid4()),
            'event_type': 'component.dispatched',
            'actor': 'system',
            'occurred_at': '2026-11-30T02:00:00+00:00',
            'payload': {
                'component_instance_id': 'inst-c09',
                'component_id': 'C09',
                'trigger_type': 'T1',
                'config': {'title': '手持 vs 固定', 'left': '手拿管子按', 'right': '放孔位里震'},
            },
        },
        {
            'sequence_no': len(base_record['events']) + 2,
            'event_id': str(uuid4()),
            'event_type': 'component.action',
            'actor': 'participant',
            'occurred_at': '2026-11-30T02:00:10+00:00',
            'payload': {
                'component_instance_id': 'inst-c09',
                'component_id': 'C09',
                'status': 'submitted',
                'data': {'left': '手拿管子按', 'right': '放孔位里震', 'selected_side': 'left'},
            },
        },
    ])
    md1, _, _ = export_session_record(base_record, 'md', images={f'img:{asset_id}': buf.getvalue()})
    md2, _, _ = export_session_record(base_record, 'md', images={f'img:{asset_id}': buf.getvalue()})
    assert md1 == md2  # strictly deterministic across runs
    md_text = md1.decode('utf-8')
    assert '一、访谈实录还原' in md_text
    assert '我平时主要用台式涡旋仪混匀 15 毫升离心管。' in md_text
    assert '界面交互卡片 · 观点对比选择 · C09' in md_text
    assert '附录 A：已验证的访谈证据清单' in md_text

    # Test real HTTP endpoints for md, pdf, docx + invalid format
    r_md = client.get(path + '?format=md', headers=researcher)
    assert r_md.status_code == 200
    assert 'text/markdown' in r_md.headers['content-type']
    assert '一、访谈实录还原' in r_md.text

    r_pdf = client.get(path + '?format=pdf', headers=researcher)
    assert r_pdf.status_code == 200
    assert r_pdf.headers['content-type'] == 'application/pdf'
    assert r_pdf.content.startswith(b'%PDF-')

    r_docx = client.get(path + '?format=docx', headers=researcher)
    assert r_docx.status_code == 200
    assert 'wordprocessingml.document' in r_docx.headers['content-type']
    doc = Document(io.BytesIO(r_docx.content))
    full_text = '\n'.join(p.text for p in doc.paragraphs)
    assert '一、访谈实录还原' in full_text
    assert '二、附录：已验证证据与系统运行摘要' in full_text

    assert client.get(path + '?format=xml', headers=researcher).status_code == 422


def test_record_export_splits_qualified_and_candidate_claims_with_real_reasons():
    from backend.app.record_export import export_session_record

    record = {
        'session': {'id': 'sid-split', 'study': {'title': '测试主题'}},
        'events': [
            {'sequence_no': 1, 'event_id': 'e1', 'event_type': 'participant.utterance.final', 'actor': 'participant', 'occurred_at': '2026-12-01T01:00:00+00:00', 'payload': {'text': '一次混匀3-4管'}},
            {'sequence_no': 2, 'event_id': 'e2', 'event_type': 'participant.utterance.final', 'actor': 'participant', 'occurred_at': '2026-12-01T01:00:20+00:00', 'payload': {'text': '不太清楚'}},
            {'sequence_no': 3, 'event_id': 'e3', 'event_type': 'component.action', 'actor': 'participant', 'occurred_at': '2026-12-01T01:00:40+00:00', 'payload': {'component_instance_id': 'inst-c09', 'component_id': 'C09', 'status': 'submitted', 'data': {'left': '左选项', 'right': '右选项'}}},
        ],
        'dialogue': [
            {'sequence_no': 1, 'event_id': 'e1', 'actor': 'participant', 'occurred_at': '2026-12-01T01:00:00+00:00', 'display_text': '一次混匀3-4管'},
        ],
        'evidence': [
            {'claim_id': 'c1', 'text': '受访者一次混匀3-4管', 'source_event_ids': ['e1'], 'source_quote': '3-4', 'unresolved_critical_ambiguity': False, 'unresolved_conflict': False},
            {'claim_id': 'c2', 'text': '不太清楚', 'source_event_ids': ['e2'], 'unresolved_critical_ambiguity': True, 'ambiguity_reason': '受访者明确表示不清楚', 'unresolved_conflict': False},
            {'claim_id': 'c3', 'text': '左选项', 'source_event_ids': ['e3'], 'unresolved_critical_ambiguity': False, 'unresolved_conflict': False},
        ],
        'progress': {
            'offline_veu_validated': None,
            'units': [
                {'unit_id': 'u1', 'topic_ids': ['usage_frequency'], 'online_status': 'provisionally_qualified',
                 'claim_ids': ['c1', 'c2'], 'qualified_claim_ids': ['c1'], 'candidate_claim_ids': ['c2'],
                 'source_event_ids': ['e1', 'e2'], 'unresolved_critical_ambiguity': True, 'unresolved_conflict': False},
                {'unit_id': 'u2', 'topic_ids': ['preference'], 'online_status': 'candidate',
                 'claim_ids': ['c3'], 'qualified_claim_ids': [], 'candidate_claim_ids': ['c3'],
                 'source_event_ids': ['e3'], 'unresolved_critical_ambiguity': False, 'unresolved_conflict': False},
            ],
        },
        'intelligence_curation_history': [],
        'intelligence_strategies': [],
    }
    md, _, _ = export_session_record(record, 'md')
    text = md.decode('utf-8')
    assert '#### 已核验有效证据（暂定有效）' in text
    assert '受访者一次混匀3-4管' in text
    assert '#### 待人工复核 / 需追问的候选陈述' in text
    assert '受访者明确表示不清楚' in text
    assert '观点对比组件未明确选边' in text
    assert '依赖对话上下文指代' not in text
