"""Knowledge base ZIP parser: deterministic extraction + admin LLM API smart fallback."""
from __future__ import annotations

import io
import json
import os
import re
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
TEXT_SNIPPET_EXTENSIONS = {".md", ".txt", ".json", ".jsonl", ".csv"}
MAX_LLM_SNIPPET_CHARS = 6000

PLACEHOLDER_NAMES = {
    "knowledge_base",
    "knowledge_base_template",
    "kb_template",
    "template",
    "kb",
    "untitled",
    "default",
    "未命名",
    "未命名知识库",
    "新建知识库",
}


def _normalize_zip_member(raw_name: str) -> str:
    """Normalize zip member path and reject path traversal attempts."""
    if not raw_name:
        return ""
    norm = raw_name.replace("\\", "/")
    if norm.startswith("/") or os.path.isabs(raw_name) or re.match(r"^[A-Za-z]:", norm):
        raise ValueError(f"压缩包内包含非法路径: {raw_name}")
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if ".." in parts:
        raise ValueError(f"压缩包内包含非法路径: {raw_name}")
    return "/".join(parts)


def _is_ignored_member(norm_path: str) -> bool:
    if not norm_path:
        return True
    parts = norm_path.split("/")
    if parts[0] == "__MACOSX":
        return True
    basename = parts[-1]
    if basename in (".DS_Store", "Thumbs.db") or basename.startswith("._"):
        return True
    return False


def detect_single_root_prefix(zf: zipfile.ZipFile) -> str:
    """Return single top-level directory prefix (e.g. 'root/') if all files share it, else ''."""
    file_paths: list[str] = []
    for info in zf.infolist():
        norm = _normalize_zip_member(info.filename)
        if _is_ignored_member(norm) or info.is_dir():
            continue
        file_paths.append(norm)
    if not file_paths:
        return ""
    first_segments = {p.split("/", 1)[0] for p in file_paths if "/" in p}
    has_root_level_file = any("/" not in p for p in file_paths)
    if not has_root_level_file and len(first_segments) == 1:
        return next(iter(first_segments)) + "/"
    return ""


def resolve_extracted_root(target_dir: Path) -> Path:
    """If an extracted KB directory contains a single non-ignored subdirectory, descend into it."""
    if not target_dir.is_dir():
        return target_dir
    entries = [
        p for p in target_dir.iterdir()
        if p.name not in ("__MACOSX", ".DS_Store", "Thumbs.db") and not p.name.startswith("._")
    ]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return target_dir


def _open_and_validate_zip(zip_bytes: bytes) -> tuple[zipfile.ZipFile, dict[str, bytes]]:
    """Validate zip bytes, guard against path traversal, ignore __MACOSX, strip single root folder."""
    if not zip_bytes:
        raise ValueError("上传的文件内容为空")
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise ValueError("无法解析的 zip 压缩文件") from exc

    raw_files: dict[str, bytes] = {}
    for info in zf.infolist():
        norm = _normalize_zip_member(info.filename)
        if _is_ignored_member(norm) or info.is_dir():
            continue
        raw_files[norm] = zf.read(info)

    prefix = detect_single_root_prefix(zf)
    if prefix:
        files = {
            (k[len(prefix):] if k.startswith(prefix) else k): v
            for k, v in raw_files.items()
        }
    else:
        files = raw_files
    return zf, files


def _decode_text(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def _parse_jsonl(raw: bytes | None) -> list[dict[str, Any]]:
    if not raw:
        return []
    items: list[dict[str, Any]] = []
    for line in _decode_text(raw).splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                items.append(obj)
        except Exception:
            continue
    return items


def _find_file(files: dict[str, bytes], candidates: tuple[str, ...]) -> tuple[str | None, bytes | None]:
    lower_map = {k.lower(): k for k in files}
    for cand in candidates:
        if cand in files:
            return cand, files[cand]
        hit = lower_map.get(cand.lower())
        if hit is not None:
            return hit, files[hit]
    return None, None


def _extract_readme_title_and_summary(readme_text: str) -> tuple[str, str]:
    title = ""
    paragraphs: list[str] = []
    current_para: list[str] = []
    in_code_block = False

    for raw_line in readme_text.splitlines():
        line = raw_line.strip()
        if line.startswith("```"):
            in_code_block = not in_code_block
            if current_para:
                paragraphs.append(" ".join(current_para).strip())
                current_para = []
            continue
        if in_code_block:
            continue
        if line.startswith("#"):
            if current_para:
                paragraphs.append(" ".join(current_para).strip())
                current_para = []
            if not title and line.startswith("# "):
                title = line.lstrip("#").strip()
            continue
        if not line:
            if current_para:
                paragraphs.append(" ".join(current_para).strip())
                current_para = []
            continue
        if line.startswith(("-", "*", ">", "|")) or re.match(r"^\d+\.\s", line):
            if current_para:
                paragraphs.append(" ".join(current_para).strip())
                current_para = []
            continue
        current_para.append(line)

    if current_para:
        paragraphs.append(" ".join(current_para).strip())

    summary = ""
    for p in paragraphs:
        cleaned = re.sub(r"\s+", " ", p).strip()
        if len(cleaned) >= 8:
            summary = cleaned[:300]
            break
    return title, summary


def _clean_filename_to_name(filename: str) -> str:
    if not filename:
        return ""
    base = Path(filename.replace("\\", "/")).name
    if base.lower().endswith(".zip"):
        base = base[:-4]
    return base.strip()


def _is_placeholder_name(name: str) -> bool:
    if not name:
        return True
    norm = name.strip().casefold()
    return norm in PLACEHOLDER_NAMES


def _summarize_families(families: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for fam in families:
        label = str(fam.get("label") or fam.get("name") or fam.get("id") or "").strip()
        if not label:
            continue
        aliases = [str(a).strip() for a in (fam.get("aliases") or []) if str(a).strip()]
        desc = str(fam.get("description") or "").strip()
        examples = [str(e).strip() for e in (fam.get("examples") or []) if str(e).strip()]
        part = f"- {label}"
        if aliases:
            part += f"（常见叫法：{'、'.join(aliases[:4])}）"
        if desc:
            part += f"：{desc}"
        if examples:
            part += f"（示例：{'、'.join(examples[:3])}）"
        lines.append(part)
    return "\n".join(lines)


def parse_kb_zip_deterministic(zip_bytes: bytes, filename: str = "") -> dict[str, Any]:
    """Stage 1: deterministically extract KB metadata, interview_guide, and stats from a ZIP."""
    zf, files = _open_and_validate_zip(zip_bytes)
    try:
        manifest: dict[str, Any] = {}
        has_manifest = False
        _, manifest_raw = _find_file(files, ("manifest.json",))
        if manifest_raw:
            try:
                parsed_manifest = json.loads(_decode_text(manifest_raw))
                if isinstance(parsed_manifest, dict):
                    manifest = parsed_manifest
                    has_manifest = True
            except Exception:
                manifest = {}

        families = _parse_jsonl(_find_file(files, ("knowledge/families.jsonl", "families.jsonl"))[1])
        concepts = _parse_jsonl(_find_file(files, ("knowledge/concepts.jsonl", "concepts.jsonl"))[1])
        models = _parse_jsonl(_find_file(files, ("knowledge/models.jsonl", "models.jsonl"))[1])
        usage = _parse_jsonl(_find_file(files, ("knowledge/usage.jsonl", "usage.jsonl"))[1])

        photos_count = sum(
            1 for path in files
            if Path(path).suffix.lower() in IMAGE_EXTENSIONS
        )

        # Interview guide file lookup
        guide_candidates: list[str] = []
        manifest_guide_file = manifest.get("interview_guide_file")
        if isinstance(manifest_guide_file, str) and manifest_guide_file.strip():
            guide_candidates.append(manifest_guide_file.strip().lstrip("/"))
        guide_candidates.extend(["knowledge/interview_guide.md", "interview_guide.md"])
        _, guide_raw = _find_file(files, tuple(guide_candidates))
        guide_from_file = _decode_text(guide_raw).strip() if guide_raw else ""
        has_interview_guide_file = bool(guide_from_file)

        manifest_guide = str(manifest.get("interview_guide") or "").strip()
        interview_guide = guide_from_file or manifest_guide

        # Metadata from manifest.json
        name = str(manifest.get("name") or "").strip()
        name_source = "manifest" if name else "none"
        domain = str(manifest.get("domain") or "").strip()
        description = str(manifest.get("description") or "").strip()
        topic_aliases = [
            str(t).strip()
            for t in (manifest.get("topic_aliases") or [])
            if isinstance(t, str) and t.strip()
        ]
        suggested_topic_title = str(manifest.get("suggested_topic_title") or "").strip()
        if not suggested_topic_title and topic_aliases:
            suggested_topic_title = topic_aliases[0]

        # README.md fallback for name & description
        _, readme_raw = _find_file(files, ("README.md", "readme.md"))
        readme_title, readme_summary = ("", "")
        if readme_raw:
            readme_title, readme_summary = _extract_readme_title_and_summary(_decode_text(readme_raw))
        if not name and readme_title:
            name = readme_title
            name_source = "readme"
        if not description and readme_summary:
            description = readme_summary

        # Filename fallback for name
        if not name:
            fname = _clean_filename_to_name(filename)
            if fname:
                name = fname
                name_source = "filename"

        if not suggested_topic_title and domain:
            suggested_topic_title = domain if domain.endswith(("体验", "访谈", "调研")) else f"{domain}使用体验"

        families_summary = _summarize_families(families)

        return {
            "name": name,
            "domain": domain,
            "description": description,
            "interview_guide": interview_guide,
            "suggested_topic_title": suggested_topic_title,
            "topic_aliases": topic_aliases,
            "families_summary": families_summary,
            "name_source": name_source,
            "stats": {
                "files_count": len(files),
                "families_count": len(families),
                "concepts_count": len(concepts),
                "models_count": len(models),
                "usage_count": len(usage),
                "photos_count": photos_count,
                "has_interview_guide_file": has_interview_guide_file,
                "has_manifest": has_manifest,
            },
            "_families": families,
            "_concepts": concepts,
            "_files": files,
        }
    finally:
        zf.close()


def _extract_high_value_snippets(files: dict[str, bytes], max_chars: int = MAX_LLM_SNIPPET_CHARS) -> str:
    """Collect prioritized text excerpts from ZIP contents within max_chars budget."""
    priority_paths = [
        "README.md",
        "knowledge/interview_guide.md",
        "interview_guide.md",
        "knowledge/families.jsonl",
        "knowledge/concepts.jsonl",
        "knowledge/models.jsonl",
        "knowledge/usage.jsonl",
        "knowledge/hypotheses_NOT_RESPONDENT_FACTS.jsonl",
        "manifest.json",
        "AGENTS.md",
    ]
    lower_map = {k.lower(): k for k in files}
    ordered_keys: list[str] = []
    seen: set[str] = set()

    for p in priority_paths:
        real_key = lower_map.get(p.lower())
        if real_key and real_key not in seen:
            ordered_keys.append(real_key)
            seen.add(real_key)

    for k in sorted(files.keys()):
        if k in seen:
            continue
        if Path(k).suffix.lower() in TEXT_SNIPPET_EXTENSIONS:
            ordered_keys.append(k)
            seen.add(k)

    chunks: list[str] = []
    remaining = max_chars
    for key in ordered_keys:
        if remaining <= 120:
            break
        text = _decode_text(files[key]).strip()
        if not text:
            continue
        header = f"=== FILE: {key} ===\n"
        budget = min(len(text), max(0, remaining - len(header) - 2))
        if budget <= 0:
            break
        excerpt = text[:budget]
        if len(text) > budget:
            excerpt = excerpt.rstrip() + "\n...(已截断)"
        block = header + excerpt + "\n"
        chunks.append(block)
        remaining -= len(block)

    return "\n".join(chunks).strip()


def _strip_json_code_fence(raw_text: str) -> str:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json|JSON)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    text = text.strip()
    if not text.startswith("{"):
        match = re.search(r"\{.*\}", text, re.S)
        if match:
            text = match.group(0)
    return text


def _build_chat_completion_urls(base_url: str) -> list[str]:
    base = base_url.strip().rstrip("/")
    if not base:
        return []
    if base.endswith("/chat/completions"):
        return [base]
    if base.endswith("/v1"):
        return [f"{base}/chat/completions"]
    return [f"{base}/chat/completions", f"{base}/v1/chat/completions"]


def _call_llm_for_kb_metadata(
    snippets: str,
    det: dict[str, Any],
    llm_config: dict[str, str],
) -> dict[str, str]:
    """Call OpenAI-compatible /chat/completions endpoint to synthesize missing KB metadata."""
    api_key = (llm_config.get("llm_api_key") or "").strip()
    base_url = (llm_config.get("llm_base_url") or "").strip()
    model = (llm_config.get("llm_model") or "").strip()
    urls = _build_chat_completion_urls(base_url)
    if not (api_key and urls and model):
        raise ValueError("LLM 配置不完整")

    system_prompt = (
        "你是访谈平台的领域知识库解析专家。请严格基于用户提供的知识库压缩包内容片段，"
        "提炼结构化元信息与面向 AI 访谈员的中文访谈指引（interview_guide）。\n"
        "要求：\n"
        "1. 只返回合法 JSON 对象，不要附加解释文字；字段必须包含："
        "name, domain, description, interview_guide, suggested_topic_title。\n"
        "2. name：简洁准确的知识库名称。\n"
        "3. domain：核心领域或设备/研究对象名称（如“涡旋振荡器”、“家用咖啡机”）。\n"
        "4. description：50-150字简明中文描述，概括知识库覆盖范围。\n"
        "5. interview_guide：结构化中文访谈指引，面向 AI 访谈员，包含：\n"
        "   - 应优先自然了解的关键设备/机型分类或核心背景维度（若文件内容中有具体分类/机型清单务必具体列出）；\n"
        "   - 自然探索与中立追问建议；\n"
        "   - 去预设诱导提醒（不得将知识库假设或常见痛点作为既定事实诱导受访者）。\n"
        "6. suggested_topic_title：建议的访谈主题名称（如“XX使用体验”）。"
    )
    existing_hint = {
        "name": det.get("name", ""),
        "domain": det.get("domain", ""),
        "description": det.get("description", ""),
        "has_interview_guide": bool(det.get("interview_guide")),
        "families_summary": det.get("families_summary", ""),
    }
    user_prompt = (
        f"已知初步提取信息：\n{json.dumps(existing_hint, ensure_ascii=False, indent=2)}\n\n"
        f"知识库文件内容摘录：\n{snippets}\n\n"
        "请输出完整 JSON。"
    )

    payload = json.dumps(
        {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
        },
        ensure_ascii=False,
    ).encode("utf-8")

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "Antigravity-KBParser/1.0",
    }

    last_err: Exception | None = None
    for target_url in urls:
        try:
            req = urllib.request.Request(target_url, data=payload, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=25) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            choices = body.get("choices") or []
            if not choices:
                raise ValueError("LLM 返回为空")
            content = (choices[0].get("message") or {}).get("content") or ""
            cleaned = _strip_json_code_fence(content)
            parsed = json.loads(cleaned)
            if not isinstance(parsed, dict):
                raise ValueError("LLM 返回不是 JSON 对象")
            return {
                "name": str(parsed.get("name") or "").strip(),
                "domain": str(parsed.get("domain") or "").strip(),
                "description": str(parsed.get("description") or "").strip(),
                "interview_guide": str(parsed.get("interview_guide") or "").strip(),
                "suggested_topic_title": str(parsed.get("suggested_topic_title") or "").strip(),
            }
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code == 404:
                continue
            raise RuntimeError(f"HTTP {exc.code}: {exc.reason}") from exc
        except Exception as exc:
            last_err = exc
            break

    raise RuntimeError(str(last_err) if last_err else "LLM 请求失败")


def _build_basic_fallback(det: dict[str, Any]) -> dict[str, str]:
    """Rule-based graceful fallback when LLM is unavailable or fails."""
    families: list[dict[str, Any]] = det.get("_families") or []
    concepts: list[dict[str, Any]] = det.get("_concepts") or []
    stats = det.get("stats") or {}

    name = (det.get("name") or "").strip() or "未命名领域知识库"

    domain = (det.get("domain") or "").strip()
    if not domain:
        for c in concepts:
            if str(c.get("category") or "").lower() in ("device", "product", "equipment") and c.get("canonical"):
                domain = str(c["canonical"]).strip()
                break
    if not domain:
        domain = name

    description = (det.get("description") or "").strip()
    if not description:
        parts: list[str] = []
        if stats.get("families_count"):
            fam_labels = [
                str(f.get("label") or f.get("name") or "").strip()
                for f in families
                if str(f.get("label") or f.get("name") or "").strip()
            ]
            if fam_labels:
                parts.append(f"涵盖 {'、'.join(fam_labels[:5])} 等 {stats['families_count']} 类形态/分类")
            else:
                parts.append(f"包含 {stats['families_count']} 类产品分类")
        if stats.get("concepts_count"):
            parts.append(f"{stats['concepts_count']} 个核心概念术语")
        if stats.get("models_count"):
            parts.append(f"{stats['models_count']} 个典型型号")
        if stats.get("usage_count"):
            parts.append(f"{stats['usage_count']} 条场景背景")
        if parts:
            description = f"围绕「{domain}」整理的领域知识库，{'，'.join(parts)}。"
        else:
            description = f"围绕「{domain}」整理的自定义领域知识库（共包含 {stats.get('files_count', 0)} 个文件）。"

    interview_guide = (det.get("interview_guide") or "").strip()
    if not interview_guide:
        guide_lines = [
            f"## 访谈指引：{domain}",
            "",
            "### 1. 优先自然了解的关键背景维度",
            f"- 了解受访者日常接触或使用「{domain}」的具体场景、频率与核心任务。",
        ]
        families_summary = (det.get("families_summary") or "").strip()
        if families_summary:
            guide_lines.extend([
                "- 在自然对话中确认受访者实际使用的形态/机型类别（如有多种可顺带了解差异）：",
                families_summary,
            ])
        guide_lines.extend([
            "",
            "### 2. 自然探索与追问建议",
            "- 从受访者最近一次真实经历或最常遇到的操作环节切入，鼓励其按自身习惯自由描述。",
            "- 对受访者主动提及的具体细节、操作步骤或感受，结合上下文做开放、中立的追问。",
            "",
            "### 3. 去预设诱导提醒",
            "- 严禁预设痛点或将知识库中的待验证假设当作既定事实向受访者提问。",
            "- 仅在受访者自发提及相关现象时再做中立展开。",
        ])
        interview_guide = "\n".join(guide_lines)

    suggested_topic_title = (det.get("suggested_topic_title") or "").strip()
    if not suggested_topic_title:
        suggested_topic_title = domain if domain.endswith(("体验", "访谈", "调研")) else f"{domain}使用体验"

    return {
        "name": name,
        "domain": domain,
        "description": description,
        "interview_guide": interview_guide,
        "suggested_topic_title": suggested_topic_title,
    }


def _has_valid_llm_config(llm_config: dict[str, Any] | None) -> bool:
    if not isinstance(llm_config, dict):
        return False
    return bool(
        str(llm_config.get("llm_api_key") or "").strip()
        and str(llm_config.get("llm_base_url") or "").strip()
        and str(llm_config.get("llm_model") or "").strip()
    )


def parse_kb_zip_with_fallback(
    zip_bytes: bytes,
    *,
    filename: str = "",
    llm_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Stage 1 deterministic parse + Stage 2 admin LLM API smart fallback (with rule fallback)."""
    det = parse_kb_zip_deterministic(zip_bytes, filename=filename)
    stats = det["stats"]

    det_name = det["name"]
    det_domain = det["domain"]
    det_description = det["description"]
    det_guide = det["interview_guide"]
    det_topic = det["suggested_topic_title"]
    name_source = det["name_source"]

    missing_name = (not det_name) or (name_source == "filename") or _is_placeholder_name(det_name)
    missing_domain = not det_domain
    missing_description = not det_description
    missing_guide = not det_guide

    needs_llm = missing_name or missing_domain or missing_description or missing_guide

    if not needs_llm:
        suggested = det_topic or (det_domain if det_domain.endswith(("体验", "访谈", "调研")) else f"{det_domain}使用体验")
        return {
            "name": det_name,
            "domain": det_domain,
            "description": det_description,
            "interview_guide": det_guide,
            "suggested_topic_title": suggested,
            "parse_method": "deterministic",
            "llm_used": False,
            "llm_notice": "",
            "stats": stats,
        }

    # Track whether any authoritative deterministic content was already present
    had_deterministic_fields = any([
        not missing_name,
        not missing_domain,
        not missing_description,
        not missing_guide,
    ])

    if _has_valid_llm_config(llm_config):
        try:
            snippets = _extract_high_value_snippets(det["_files"], max_chars=MAX_LLM_SNIPPET_CHARS)
            llm_out = _call_llm_for_kb_metadata(snippets, det, llm_config)  # type: ignore[arg-type]

            basic = _build_basic_fallback(det)
            final_name = det_name if not missing_name else (llm_out["name"] or basic["name"])
            final_domain = det_domain if not missing_domain else (llm_out["domain"] or basic["domain"])
            final_description = det_description if not missing_description else (llm_out["description"] or basic["description"])
            final_guide = det_guide if not missing_guide else (llm_out["interview_guide"] or basic["interview_guide"])
            final_topic = det_topic or llm_out["suggested_topic_title"] or basic["suggested_topic_title"]

            return {
                "name": final_name,
                "domain": final_domain,
                "description": final_description,
                "interview_guide": final_guide,
                "suggested_topic_title": final_topic,
                "parse_method": "hybrid" if had_deterministic_fields else "llm_fallback",
                "llm_used": True,
                "llm_notice": "",
                "stats": stats,
            }
        except Exception as exc:
            basic = _build_basic_fallback(det)
            return {
                "name": basic["name"],
                "domain": basic["domain"],
                "description": basic["description"],
                "interview_guide": basic["interview_guide"],
                "suggested_topic_title": basic["suggested_topic_title"],
                "parse_method": "fallback_basic",
                "llm_used": False,
                "llm_notice": f"LLM 智能解析暂不可用（{exc}），已按规则提取基础内容，可手动补充或重试",
                "stats": stats,
            }

    basic = _build_basic_fallback(det)
    return {
        "name": basic["name"],
        "domain": basic["domain"],
        "description": basic["description"],
        "interview_guide": basic["interview_guide"],
        "suggested_topic_title": basic["suggested_topic_title"],
        "parse_method": "fallback_basic",
        "llm_used": False,
        "llm_notice": "未检测到可用 LLM API 配置，已按规则提取基础内容，可手动补充或配置 API Key 后重试",
        "stats": stats,
    }
