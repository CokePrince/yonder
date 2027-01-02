"""Researcher-only complete session record, including persisted intelligence artifacts."""
import asyncio
import html
import json
from urllib.parse import quote

from fastapi import Header, HTTPException
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import MetaData, Table, inspect, select


async def _table_rows(db, table_name, sid):
    connection = await db.connection()
    def reflect(conn):
        if not inspect(conn).has_table(table_name):
            return None
        return Table(table_name, MetaData(), autoload_with=conn)
    table = await connection.run_sync(reflect)
    if table is None or 'session_id' not in table.c:
        return None
    query = select(table).where(table.c.session_id == sid)
    sort_column = {'intelligence_tasks': 'updated_at', 'api_traces': 'started_at', 'intelligence_curation_history': 'published_at'}.get(table_name)
    if sort_column and sort_column in table.c:
        query = query.order_by(table.c[sort_column])
    rows = (await db.execute(query)).mappings().all()
    return [dict(row) for row in rows]


def _dialogue(events):
    result = []
    for event in events:
        kind, payload = event.get('event_type'), event.get('payload', {})
        if kind in ('participant.utterance.final', 'participant.utterance.corrected'):
            text = payload.get('text')
        elif kind == 'assistant.question.approved':
            text = payload.get('action', {}).get('question')
        elif kind == 'session.handoff':
            text = payload.get('message')
        else:
            continue
        if text:
            result.append({**event, 'display_text': text})
    return result


def _html(record):
    from datetime import datetime, timedelta, timezone

    def esc(value):
        return html.escape(str(value if value is not None else '—'))

    def raw(value):
        return esc(json.dumps(value, ensure_ascii=False, indent=2, default=str))

    def times(value):
        if not value:
            return '—'
        try:
            dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return f'{dt.astimezone(timezone.utc):%Y-%m-%d %H:%M:%S} UTC / {dt.astimezone(timezone(timedelta(hours=8))):%Y-%m-%d %H:%M:%S} UTC+08:00'
        except (ValueError, TypeError):
            return esc(value)

    events = record['events']
    dialogue = _dialogue(events)
    operations = [e for e in events if e.get('event_type', '').startswith(('decision.', 'interview.decision', 'tool.', 'component.', 'card.'))]
    traces = record.get('api_traces') or []
    study = record['session'].get('study') or {}
    roles = {'participant': '受访者', 'assistant': '访谈助手', 'researcher': '研究者'}
    conversation = ''.join(f'<article><div class="meta">#{esc(e.get("sequence_no"))} · {esc(roles.get(e.get("actor"), e.get("actor")))} · {times(e.get("occurred_at"))} · {esc(e.get("event_type"))}</div><p>{esc(e["display_text"])}</p></article>' for e in dialogue) or '<p>暂无发言记录</p>'
    op_rows = ''.join(f'<tr><td>#{esc(e.get("sequence_no"))}</td><td>{times(e.get("occurred_at"))}</td><td>{esc(e.get("event_type"))}</td><td><details><summary>查看内容</summary><pre>{raw(e.get("payload"))}</pre></details></td></tr>' for e in operations)
    trace_rows = ''.join(f'<tr><td>{times(t.get("started_at"))}</td><td>{esc(t.get("kind"))}</td><td>{esc(t.get("model"))}</td><td>{esc(t.get("status"))}</td><td>{esc(t.get("duration_ms"))}</td><td>{esc(t.get("trigger_event_id"))}</td><td>{esc(t.get("task_id"))}</td><td><details><summary>查看请求与响应</summary><pre>{raw(t)}</pre></details></td></tr>' for t in traces)
    sections = [('完整 L0 事件', events), ('证据列表', record['evidence']),
                ('在线 VEU 与进度（非离线核验）', record.get('progress')),
                ('05 任务', record['intelligence_tasks']), ('05 策略', record['intelligence_strategies']),
                ('05 整理记录', record['intelligence_curations']), ('05 整理历史', record['intelligence_curation_history']),
                ('模型运行', record['model_runs']), ('完整 JSON', record)]
    originals = ''.join(f'<details><summary>{esc(title)}</summary><pre>{raw(value)}</pre></details>' for title, value in sections)
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>访谈完整记录</title>'
            '<style>body{font:15px system-ui;max-width:1200px;margin:2em auto;padding:0 1em;color:#20352b;line-height:1.6}'
            'pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f7f3;padding:1em}article{padding:12px;border-bottom:1px solid #ddd}article p{white-space:pre-wrap}.meta{color:#657a6e;font-size:12px}table{border-collapse:collapse;width:100%;font-size:13px}td,th{border-bottom:1px solid #ddd;padding:8px;text-align:left;vertical-align:top}h2{border-bottom:1px solid #ddd}summary{cursor:pointer}nav a{margin-right:1em}.scroll{overflow:auto}</style>'
            f'<h1>访谈完整记录</h1><p>主题：{esc(study.get("title"))} · 会话：{esc(record["session"].get("session_id"))} · 状态：{esc(record["session"].get("status"))}</p>'
            f'<p>知识库绑定：{raw(study.get("knowledge_binding"))} · 发言 {len(dialogue)} 条 · L0 {len(events)} 条 · 操作 {len(operations)} 条 · API {len(traces)} 次</p>'
            '<nav><a href="#dialogue">对话</a><a href="#operations">工具与组件</a><a href="#api">API 调用</a><a href="#raw">原始记录</a></nav>'
            f'<section id="dialogue"><h2>对话时间线</h2>{conversation}</section>'
            f'<section id="operations"><h2>工具与组件时间线</h2><div class="scroll"><table><tr><th>序号</th><th>时间</th><th>事件</th><th>详情</th></tr>{op_rows}</table></div></section>'
            f'<section id="api"><h2>原始 API 调用</h2><div class="scroll"><table><tr><th>开始时间</th><th>类型</th><th>模型</th><th>状态</th><th>耗时 ms</th><th>触发事件</th><th>任务</th><th>详情</th></tr>{trace_rows}</table></div></section>'
            f'<section id="raw"><h2>原始记录</h2><p>空数组表示表存在但无记录；null 表示表不存在。</p>{originals}</section></html>')


async def _export_context(app, api, db, interview, state):
    from .admin import Admin, Participant

    study = interview.study or {}
    participant_meta = None
    pid = study.get("participant_id")
    if pid:
        p = await db.get(Participant, pid)
        if p:
            participant_meta = {"id": p.id, "name": p.name, "organization": p.organization, "title": p.title}

    admin_meta = None
    admin_id = await api.get_session_admin_id(db, interview)
    if admin_id:
        a = await db.get(Admin, admin_id)
        if a:
            admin_meta = {"display_name": a.display_name, "organization": a.organization, "title": a.title}

    images: dict[str, bytes] = {}
    if state["consent"].get("image_upload"):
        for img in state.get("images") or []:
            aid = img.get("asset_id")
            if aid:
                path = api.IMAGES / aid
                if path.is_file():
                    images[f"img:{aid}"] = path.read_bytes()

    catalog = getattr(app.state, "knowledge_catalog", None)
    provider = catalog.for_study(study) if catalog is not None else None
    if provider is not None and hasattr(provider, "asset"):
        photo_ids = set()
        needs_default = False
        for ev in state.get("events") or []:
            pl = ev.get("payload") or {}
            if ev.get("event_type") == "component.action" and pl.get("component_id") == "C07m" and pl.get("status") == "submitted":
                data = pl.get("data") or {}
                if data.get("photo_id"):
                    photo_ids.add(data["photo_id"])
                elif data.get("confirm"):
                    needs_default = True
        for photo_id in photo_ids:
            try:
                images[f"kb:{photo_id}"] = provider.asset(photo_id)["data"]
            except KeyError:
                pass
        if needs_default and hasattr(provider, "resource"):
            try:
                fams = [f for f in (provider.resource("families") or []) if f.get("photo_id")]
                if fams:
                    images["kb:DEFAULT"] = provider.asset(fams[0]["photo_id"])["data"]
            except KeyError:
                pass

    return participant_meta, admin_meta, images


def register_recording_routes(app, api):
    @app.get('/api/research/sessions/{sid}/record')
    async def session_record(sid: str, format: str = 'json', authorization: str | None = Header(None)):
        auth_data = api.researcher(authorization)
        if format not in ('json', 'html', 'md', 'pdf', 'docx'):
            raise HTTPException(422, 'Format must be json, html, md, pdf, or docx')
        participant_meta, admin_meta, images = None, None, {}
        async with api.locks.setdefault(sid, asyncio.Lock()), api.Session() as db:
            interview = await db.get(api.Interview, sid)
            if not interview:
                raise HTTPException(404, 'Session not found')
            await api.check_session_admin_access(db, interview, auth_data)
            events = await api.get_events(db, sid)
            state = api.snapshot(sid, events, interview.study or api.STUDY)
            api.ensure_research_consent(state)
            state = await api.evidence_snapshot(db, sid, events, interview.study or api.STUDY)
            record = {
                'session': {'session_id': sid, 'created_at': interview.created_at,
                            'study': interview.study or api.STUDY, 'status': state['status']},
                'dialogue': _dialogue(events),
                'events': events, 'evidence': state['claims'],
            }
            for table in ('intelligence_tasks', 'intelligence_strategies', 'intelligence_curations', 'intelligence_curation_history', 'model_runs', 'api_traces'):
                record[table] = await _table_rows(db, table, sid)
            from interview_intelligence.adapters.platform02 import committed_snapshot
            from interview_intelligence.context_evidence.curator.curator import project_curator_history
            from interview_intelligence.context_evidence.ledger import project_ledger
            from interview_intelligence.context_evidence.progress import project_progress
            snapshot = committed_snapshot(sid, events)
            history = [row['body'] for row in (record['intelligence_curation_history'] or record['intelligence_curations'] or [])]
            record['progress'] = project_progress(snapshot, [*project_ledger(snapshot.events), *project_curator_history(snapshot, history)])
            record['session']['lifecycle'] = state['lifecycle']
            if format in ('md', 'pdf', 'docx'):
                participant_meta, admin_meta, images = await _export_context(app, api, db, interview, state)
        if format == 'html':
            return HTMLResponse(_html(record))
        if format in ('md', 'pdf', 'docx'):
            from .record_export import export_session_record
            content, media_type, filename = await asyncio.to_thread(
                export_session_record, record, format,
                participant_meta=participant_meta, admin_meta=admin_meta, images=images,
            )
            return Response(
                content=content,
                media_type=media_type,
                headers={'Content-Disposition': f"attachment; filename*=UTF-8''{quote(filename)}"},
            )
        return record
