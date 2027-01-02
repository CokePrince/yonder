"""Full Live Interview Runner with 03 Knowledge Base and Interactive Components.

Performs a comprehensive, authentic interview on topic '涡旋振荡器使用体验',
covering all interactive components:
  1. C09 - 左右对比 (小管点动 vs 大管连续)
  2. C05 - 选项辅助 (高转速连续振荡痛点清单)
  3. C08 - 步骤排序 (高粘度样品混匀SOP)
  4. C02 - 核心经历卡片 (病毒裂解液翻车事故)
  5. C10 - 自由归类 (零散细节要素分类)
  6. C04 - 空间位置标记 (03实物设备照片 PHOTO-001)
  7. C07b - 方向澄清与俯瞰图 (03实验台俯瞰示意图 BENCH-001)
  8. C11 - 媒体片段选段 (03知识库参考视频 VIDEO-001)
  9. C03 - 探讨方向 (话题回顾与分支选择)
  10. C06 - 语义核对 (核心观点确认)
  11. C12 - 全场核心收获回顾 (收尾概览与访谈结束)

Monitors 03 domain knowledge injection at each turn,
captures browser screenshots of each active component in Chrome,
and records the full conversation trajectory and verification evidence.
"""
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
import urllib.request
import uuid

from playwright.sync_api import sync_playwright, expect

API_URL = "http://127.0.0.1:8000"
WEB_URL = "http://127.0.0.1:5173"
DB_PATH = Path("02_interview_platform/data/interview.db")

ARTIFACT_SCREENSHOTS = Path("screenshots")
LOCAL_SCREENSHOTS = Path("02_interview_platform/test-results/live_interview_components")

ARTIFACT_SCREENSHOTS.mkdir(parents=True, exist_ok=True)
LOCAL_SCREENSHOTS.mkdir(parents=True, exist_ok=True)

def http_post(url, data, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=json.dumps(data).encode("utf-8"), headers=headers)
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))

def http_get(url, token=None):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))

def get_latest_trace(session_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute(
        "SELECT kind, request, response, started_at FROM api_traces "
        "WHERE session_id = ? AND kind = 'local_policy' ORDER BY started_at DESC LIMIT 1",
        (session_id,)
    )
    row = c.fetchone()
    conn.close()
    if not row:
        return None
    req = json.loads(row[1]) if row[1] else {}
    resp = json.loads(row[2]) if row[2] else {}
    ctx = {}
    if req.get("messages") and len(req["messages"]) > 1:
        try:
            ctx = json.loads(req["messages"][1]["content"])
        except Exception:
            pass
    return {
        "domain_knowledge": ctx.get("domain_knowledge", []),
        "effective_evidence": ctx.get("effective_evidence", []),
        "request": req,
        "response": resp
    }

def main():
    print("=== Step 1: Create Session with Topic '涡旋振荡器使用体验' ===")
    session_data = http_post(f"{API_URL}/api/sessions", {
        "topic": "涡旋振荡器使用体验",
        "participant_id": "P008",
        "idempotency_key": str(uuid.uuid4())
    })
    sid = session_data["session_id"]
    token = session_data["token"]
    print(f"Created Session: {sid}")

    # Check knowledge binding
    kb_info = http_get(f"{API_URL}/api/sessions/{sid}/knowledge", token=token)
    print("Knowledge binding:", json.dumps(kb_info.get("binding"), ensure_ascii=False))
    assert kb_info.get("binding", {}).get("status") == "bound", "03 Knowledge Base MUST be bound!"

    # Submit full consent
    print("\n=== Step 2: Grant Consents (including third_party_model & image_upload) ===")
    consent_data = http_post(f"{API_URL}/api/sessions/{sid}/consent", {
        "accepted": True,
        "audio_processing": True,
        "audio_storage": True,
        "image_upload": True,
        "third_party_model": True,
        "idempotency_key": str(uuid.uuid4())
    }, token=token)
    print("Consent accepted, session status:", consent_data.get("status"))

    # Initial session snapshot
    snapshot = http_get(f"{API_URL}/api/sessions/{sid}", token=token)
    opening_text = snapshot.get("events", [])[-1].get("payload", {}).get("action", {}).get("question", "")
    print(f"Assistant Opening Question:\n{opening_text}\n")

    # Launch Playwright Chrome
    print("=== Step 3: Launch Chrome via Playwright & Connect Session ===")
    results_record = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 950})
        page = context.new_page()

        creds = {"session_id": sid, "token": token, "theme_primary": session_data.get("theme_primary", "#1e594a")}
        page.goto(WEB_URL)
        page.evaluate('(val) => localStorage.setItem("interview-session-v1", JSON.stringify(val))', creds)
        page.reload()
        page.wait_for_selector(".interview-experience", timeout=15000)
        print("Connected to InterviewExperience in Chrome!")

        TURNS = [
            {
                "cid": "C09",
                "name": "左右对比 (小管点动 vs 大管连续)",
                "utterance": "平时做实验用涡旋振荡器主要是两种模式：一种是用1.5ml离心管点动，按一下几秒钟就混匀了，特别利索；另一种是用50ml大离心管开连续振荡档，按着手酸而且管子容易打滑脱手，这两种操作体验反差太大了。我想在左右两边对比一下这两种模式。",
            },
            {
                "cid": "C05",
                "name": "选项辅助 (高转速连续振荡痛点清单)",
                "utterance": "在高转速连续振荡或者粗离心管混匀时，我们实验室大家经常碰到好多头疼的问题：机身在台面剧烈位移乱跑、调速旋钮阻尼太松容易误触、橡胶碗状振荡头老化磨损、长时间按压导致手腕发麻，还有剧烈震荡导致管内液体飞溅起泡。这几个阻碍和痛点能不能在屏幕上列出来，让我挑挑最符合的？",
            },
            {
                "cid": "C08",
                "name": "步骤排序 (高粘度样品混匀SOP)",
                "utterance": "平时我混匀高粘度样品有一套特别固定的标准步骤：第一步先检查离心管盖子有没有盖紧防漏液；第二步调节调速旋钮从低速平缓升到中高转速；第三步以大约45度角把管底斜压在橡胶振荡头中心；第四步观察管内液体形成稳定涡旋流且无飞溅；第五步松手移开离心管并关停机器。请把这几个先后步骤列出来，我来排排顺序。",
            },
            {
                "cid": "C02",
                "name": "核心经历卡片 (病毒裂解液翻车事故)",
                "utterance": "上个月我有一次特别崩溃的翻车经历：当时我戴着两层乳胶手套正在配病毒裂解液，手里拿着一个15ml的玻璃离心管在涡旋机上剧烈震荡，结果机器震动太猛直接从实验台边沿颠簸滑移，管子瞬间撞在旁边的移液器架上粉碎，高危液体全溅在手套和实验服上，整个人都吓傻了。我想把这次翻车事故的完整经过记录下来。",
            },
            {
                "cid": "C10",
                "name": "自由归类 (零散细节要素分类)",
                "utterance": "关于涡旋振荡器的使用体验，零散的细节实在太多了：点动按压、连续混匀、橡胶垫积灰变粘、机底吸盘失效、调速旋钮松动、液体起泡飞溅、机身发热噪音、震动导致隔壁天平跳数。这些涉及操作方式、机械隐患、实验台环境等方方面面，我想把它们归类整理一下。",
            },
            {
                "cid": "C04",
                "name": "空间位置标记 (03实物设备照片 PHOTO-001)",
                "utterance": "刚才说到橡胶垫老化磨损和调速旋钮误触的问题，我们实验室那台涡旋仪，最容易出问题的就是顶部的橡胶碗状振荡头，还有侧面的转速旋钮。请调出部件指认组件展示知识库设备照片PHOTO-001，我在图片上把这两个具体部件圈出来标注指认一下。",
            },
            {
                "cid": "C07b",
                "name": "方向澄清与俯瞰图 (03实验台俯瞰示意图 BENCH-001)",
                "utterance": "关于实验台上的放置和振动位移，涡旋机放在实验台中央，离我大概三十公分，每次高速震荡时它总是向着操作者右后方的方向倾斜滑动，甚至会碰倒右边的试剂瓶。请打开实验台俯瞰示意图，我在俯瞰图上标一下当时操作者的站位和机器滑动漂移的方向。",
            },
            {
                "cid": "C11",
                "name": "媒体片段选段 (03参考视频 VIDEO-001)",
                "utterance": "关于离心管内漩涡形成的动态过程，在振荡器启动后第1秒到第3秒之间，管底刚好形成稳定漩涡且无飞溅，这个时间窗口最关键。请调出时间片段组件展示参考视频VIDEO-001，我来用滑块选段标出这段关键操作时间。",
            },
            {
                "cid": "C03",
                "name": "探讨方向 (话题回顾与分支选择)",
                "utterance": "刚才我们已经把操作模式对比、步骤流程、事故经历、实物部件以及参考视频都探讨过了。现在告一段落，我想先回顾一下今天聊过的几个主要主题，看看接下来探讨哪个方向。",
            },
            {
                "cid": "C06",
                "name": "语义核对 (核心观点确认)",
                "utterance": "针对刚才聊的关于高转速连续振荡安全隐患的核心结论，请在屏幕上打开语义核对组件（C06），帮我核对一下你整理的是不是准确符合我的原意。",
            },
            {
                "cid": "C12",
                "name": "全场核心收获回顾 (收尾概览与访谈结束)",
                "utterance": "今天聊得非常透彻完整了，所有平时的经验、痛点、操作习惯和意外事故都梳理清楚了，我没有其他想补充的了。请在屏幕上打开全场总结概览卡片（C12），不要直接结束，让我最后确认一遍全场总结。",
            }
        ]

        turn_idx = 1
        for turn in TURNS:
            target_cid = turn["cid"]
            print(f"\n==================================================")
            print(f"--- Turn {turn_idx}: Testing {target_cid} ({turn['name']}) ---")
            print(f"Interviewee Utterance:\n{turn['utterance']}\n")

            # Post message to session
            msg_res = http_post(f"{API_URL}/api/sessions/{sid}/messages", {
                "text": turn["utterance"],
                "idempotency_key": str(uuid.uuid4())
            }, token=token)

            active_comp_id = msg_res.get("active_component_id")
            comps = msg_res.get("components", [])
            active_comp = next((c for c in comps if c["component_instance_id"] == active_comp_id), None) if active_comp_id else None

            # Trace inspection
            trace = get_latest_trace(sid)
            domain_hits = trace.get("domain_knowledge", []) if trace else []
            print(f"03 Knowledge Injected ({len(domain_hits)} hits):")
            for hit in domain_hits:
                print(f"  - [{hit.get('id')}] {hit.get('text')} (Locator: {hit.get('locator')})")

            assistant_question = ""
            for evt in reversed(msg_res.get("events", [])):
                if evt.get("event_type") == "assistant.question.approved":
                    assistant_question = evt.get("payload", {}).get("action", {}).get("question", "")
                    break

            if active_comp:
                print(f"\n[SUCCESS] Component Invoked: {active_comp.get('component_id')}")
                print(f"Assistant Text: {assistant_question}")
                print(f"Config: {json.dumps(active_comp.get('config'), ensure_ascii=False, indent=2)}")
            else:
                print(f"\n[NOTICE] Assistant text response without immediate component:")
                print(f"{assistant_question}")

            # Reload or wait for page to render component
            page.reload()
            page.wait_for_selector(".interview-experience", timeout=15000)

            # Wait for component if active
            comp_rendered = False
            if active_comp:
                try:
                    page.wait_for_selector(f'[data-component-instance="{active_comp_id}"]', timeout=8000)
                    comp_rendered = True
                except Exception:
                    if page.locator(".live-component").count() > 0:
                        comp_rendered = True

            # Wait for media/image assets if needed
            if target_cid in ("C04", "C07a", "C07b"):
                time.sleep(2.5)
            elif target_cid == "C11":
                time.sleep(3.0)
            else:
                time.sleep(1.2)

            # Take screenshots
            shot_name = f"{turn_idx:02d}_{target_cid}_{turn['name'].split()[0]}"
            file_name = f"{shot_name}.png"
            art_path = ARTIFACT_SCREENSHOTS / file_name
            loc_path = LOCAL_SCREENSHOTS / file_name

            page.screenshot(path=str(art_path), full_page=True)
            page.screenshot(path=str(loc_path), full_page=True)
            print(f"[SCREENSHOT SAVED]: {file_name}")

            record = {
                "turn": turn_idx,
                "target_cid": target_cid,
                "name": turn["name"],
                "utterance": turn["utterance"],
                "assistant_text": assistant_question,
                "invoked_cid": active_comp.get("component_id") if active_comp else None,
                "config": active_comp.get("config") if active_comp else None,
                "domain_knowledge": domain_hits,
                "screenshot": file_name,
                "rendered": comp_rendered
            }
            results_record.append(record)

            # Perform interaction & submit
            if active_comp and comp_rendered:
                region = page.locator(f'[data-component-instance="{active_comp_id}"]')
                btn_name = {"C12": "结束访谈", "C10": "保存分组", "C08": "确认顺序", "C11": "确认片段"}.get(active_comp.get("component_id"), "保存")
                
                try:
                    actual_cid = active_comp.get("component_id")
                    if actual_cid == "C09":
                        right_btn = region.locator(".comparison-card").nth(1).locator("button.comparison-select")
                        if right_btn.count():
                            right_btn.click()
                        notes = region.locator("textarea.comparison-notes")
                        if notes.count():
                            notes.fill("50ml大离心管连续档最容易手滑和手酸，必须双手操作。")
                    elif actual_cid == "C05":
                        tiles = region.locator("button.topic-tile")
                        if tiles.count():
                            tiles.first.click()
                    elif actual_cid == "C08":
                        pass
                    elif actual_cid == "C02":
                        pass
                    elif actual_cid == "C10":
                        pass
                    elif actual_cid in ("C04", "C07a", "C07b"):
                        img = region.locator('img[alt="待标注图片"]')
                        if img.count():
                            box = img.bounding_box()
                            if box:
                                page.mouse.move(box["x"] + box["width"]*0.4, box["y"] + box["height"]*0.4)
                                page.mouse.down()
                                page.mouse.move(box["x"] + box["width"]*0.6, box["y"] + box["height"]*0.6)
                                page.mouse.up()
                                time.sleep(0.5)
                    elif actual_cid == "C11":
                        trim_start = region.locator('input[aria-label="片段起点"]')
                        trim_end = region.locator('input[aria-label="片段终点"]')
                        if trim_start.count() and trim_end.count():
                            try:
                                trim_start.fill("1.0")
                                trim_end.fill("3.0")
                            except Exception:
                                pass
                    elif actual_cid == "C03":
                        card_btn = region.locator(".topic-card button, .topic-tile").first
                        if card_btn.count():
                            card_btn.click()
                    elif actual_cid == "C06":
                        pass
                    elif actual_cid == "C12":
                        pass

                    save_btn = region.get_by_role("button", name=btn_name, exact=True)
                    if save_btn.count() and save_btn.is_enabled():
                        save_btn.click()
                        time.sleep(1.2)
                        print(f"Submitted {active_comp.get('component_id')} via UI button '{btn_name}'")
                except Exception as e:
                    print(f"Interaction error on {target_cid}: {e}")

            turn_idx += 1

        browser.close()

    # Save summary
    summary_path = LOCAL_SCREENSHOTS / "summary.json"
    summary_path.write_text(json.dumps(results_record, ensure_ascii=False, indent=2), encoding="utf-8")
    
    # Also save summary in artifact dir
    art_summary = ARTIFACT_SCREENSHOTS / "summary.json"
    art_summary.write_text(json.dumps(results_record, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== INTERVIEW COMPLETED SUCCESSFULLY! ===")
    print(f"Summary written to: {summary_path}")

if __name__ == "__main__":
    main()
