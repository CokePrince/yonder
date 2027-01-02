"""Resolve a session's knowledge terms to a verified Bailian vocabulary."""
from __future__ import annotations

import hashlib
import json
import logging

import aiohttp

logger = logging.getLogger(__name__)


def _terms(resource, model):
    terms = {}
    limit = 2000 if model == "fun-asr-realtime" else 500
    for item in resource:
        if not isinstance(item, dict) or item.get("trigger_context") == "conditional_brand_mention":
            continue
        term = item.get("term")
        if not isinstance(term, str) or not (term := term.strip()):
            continue
        if (not term.isascii() and len(term) > 15) or (term.isascii() and len(term.split()) > 7):
            continue
        try:
            weight = int(item.get("weight", item.get("boost_hint", 4)))
        except (TypeError, ValueError):
            weight = 4
        terms[term] = max(1, min(5, weight))
        if len(terms) >= limit:
            break
    return [{"text": term, "weight": weight} for term, weight in sorted(terms.items())]


async def resolve_vocabulary(adapter, config):
    """Return only a verified, available list; never log HTTP exceptions."""
    try:
        resource = await adapter.asr_hotwords()
        if not resource:
            logger.info("ASR knowledge hotwords unavailable")
            return None
        kb_id, version, data = resource["kb_id"], resource["kb_version"], resource["data"]
        if not isinstance(kb_id, str) or not isinstance(version, str) or not isinstance(data, list):
            raise ValueError("invalid resource")
        terms = _terms(data, config.asr_model)
        logger.info("ASR knowledge resource version=%r terms=%d usable=%d", version, len(data), len(terms))
        if not terms:
            return None
        fingerprint = json.dumps([kb_id, version, config.asr_model, terms], ensure_ascii=False, sort_keys=True)
        prefix = "i" + hashlib.sha256(fingerprint.encode()).hexdigest()[:9]
        url = f"https://{config.workspace_id}.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/asr/customization"
        headers = {"Authorization": f"Bearer {config.api_key}"}
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as client:
            async def call(action, **kwargs):
                async with client.post(url, headers=headers, json={"model": "speech-biasing", "input": {"action": action, **kwargs}}) as response:
                    response.raise_for_status()
                    return (await response.json())["output"]

            async def verified(vocabulary_id):
                result = await call("query_vocabulary", vocabulary_id=vocabulary_id)
                actual = sorted((item.get("text"), item.get("weight")) for item in result.get("vocabulary", []))
                expected = [(item["text"], item["weight"]) for item in terms]
                return result.get("status") == "OK" and result.get("target_model") == config.asr_model and actual == expected

            listing = await call("list_vocabulary", prefix=prefix, page_index=0, page_size=100)
            for entry in listing["vocabulary_list"]:
                vocabulary_id = entry.get("vocabulary_id", "")
                if vocabulary_id.startswith(f"vocab-{prefix}-"):
                    if entry.get("status") != "OK":
                        logger.warning("ASR knowledge vocabulary not ready; continuing without hotwords")
                        return None
                    if await verified(vocabulary_id):
                        logger.info("ASR knowledge vocabulary verified and reused")
                        return vocabulary_id
            result = await call("create_vocabulary", target_model=config.asr_model, prefix=prefix, vocabulary=terms)
            vocabulary_id = result["vocabulary_id"]
            if isinstance(vocabulary_id, str) and vocabulary_id and await verified(vocabulary_id):
                logger.info("ASR knowledge vocabulary created and verified")
                return vocabulary_id
        logger.warning("ASR knowledge vocabulary not ready; continuing without hotwords")
    except Exception:
        logger.warning("ASR knowledge vocabulary unavailable; continuing without hotwords")
    return None
