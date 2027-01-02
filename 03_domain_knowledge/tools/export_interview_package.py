"""Export the curated built-in corpus into the reusable external package contract."""
import argparse
import json
from pathlib import Path

from domain_knowledge import RetrievalClient


def export_package(destination):
    client = RetrievalClient()
    records = []
    for item in client.concepts:
        records.append({
            "id": item["id"], "terms": [item["canonical"], *item["aliases"]],
            "text": f'术语候选：{item["canonical"]}。{item["definition"]} 需结合受访者原话理解。',
            "source_type": "FIELD_CONTEXT", "source_ids": item["source_ids"],
            "source_locator": client._locator(item, "concepts.jsonl"),
            "purposes": ["planner", "research"] if item["category"] == "experience"
                        else ["local_context", "planner", "research"],
        })
    for item in client.models:
        if item["verification"] != "manufacturer_checked":
            continue
        records.append({
            "id": item["id"], "terms": [item["model"], "规格", "参数", "specification"],
            "text": f'{item["brand"]} {item["model"]}：' + json.dumps(item["specs"], ensure_ascii=False)
                    + '。' + item["notes"],
            "source_type": "DEVICE_VERIFIED", "model_scope": item["id"],
            "source_ids": item["source_ids"], "source_locator": client._locator(item, "models.jsonl"),
        })
    for item in client.hypotheses:
        records.append({
            "id": item["id"], "terms": [item["topic"]],
            "text": f'未验证市场研究假设：{item["topic"]}。{item["evidence_note"]}',
            "source_type": "MARKET_HYPOTHESIS", "purposes": ["planner", "research"],
            "source_ids": item["source_ids"],
            "source_locator": client._locator(item, "hypotheses_NOT_RESPONDENT_FACTS.jsonl"),
        })
    records.extend(client.usage)
    destination.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema_version": 1, "kb_id": "vortex-interview-reference",
        "name": "涡旋振荡器使用体验访谈领域包", "domain": "涡旋振荡器", "language": "zh",
        "description": "带来源的术语、使用情境和限定型号资料；市场假设不是受访者事实。",
        "topic_aliases": ["涡旋振荡器使用体验", "涡旋振荡器", "vortex mixer"],
        "records": "records.jsonl", "resources": {
            "sources": {"path": "sources.json", "format": "json"}},
    }
    for name, value in (("manifest.json", manifest), ("sources.json", list(client.sources.values()))):
        (destination / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (destination / "records.jsonl").write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records), encoding="utf-8")
    return len(records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(f"Exported {export_package(args.destination)} records to {args.destination}")
