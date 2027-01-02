"""Admin account system, participant code management, topic KB configuration, and theme palette system."""
from __future__ import annotations

from dotenv import load_dotenv
load_dotenv()

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import os
import random
import secrets
import string
import urllib.request
import uuid
from datetime import datetime, timezone
import io
from pathlib import Path
import shutil
from typing import Any, Literal
import zipfile

from fastapi import APIRouter, Depends, Header, HTTPException, Query, UploadFile, File, Form
from fastapi.responses import FileResponse
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Boolean, Index, Integer, JSON, String, Text, select, update, delete, or_, text, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from .main import Base, Event, Interview, Session, Settings, locks, utc, uid


# ---------------------------------------------------------------------------
# Theme Presets & Palette Color System
# ---------------------------------------------------------------------------

THEME_PRESETS = [
    {"id": "teal", "name": "水鸭青 (默认)", "primary": "#1e594a", "description": "雅致内敛的冷调松青色，远见视觉默认色彩"},
    {"id": "navy", "name": "黛蓝", "primary": "#1e3a8a", "description": "沉稳深邃的研学经典蓝"},
    {"id": "azure", "name": "天青", "primary": "#0284c7", "description": "明朗澄澈的科技晴空色"},
    {"id": "emerald", "name": "翠竹", "primary": "#059669", "description": "清新自然的生命翠绿"},
    {"id": "forest", "name": "松柏绿", "primary": "#15803d", "description": "端庄厚重的常青古木绿"},
    {"id": "olive", "name": "竹青", "primary": "#4d7c0f", "description": "素雅淡然的草木绿"},
    {"id": "indigo", "name": "暮靛", "primary": "#4338ca", "description": "典雅深邃的知识紫蓝"},
    {"id": "purple", "name": "远山紫", "primary": "#7e22ce", "description": "灵动高贵的空山紫烟"},
    {"id": "rose", "name": "胭脂红", "primary": "#be123c", "description": "温润典雅的东方绯红"},
    {"id": "vermilion", "name": "朱砂", "primary": "#c2410c", "description": "传统中国朱漆暖红"},
    {"id": "amber", "name": "古铜赭", "primary": "#b45309", "description": "温和典雅的琥珀赤金"},
    {"id": "slate", "name": "玄石灰", "primary": "#334155", "description": "中性极简的石墨深灰"},
]


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    hex_color = hex_color.lstrip("#").strip()
    if len(hex_color) == 3:
        hex_color = "".join(c * 2 for c in hex_color)
    if len(hex_color) != 6 or not all(c in "0123456789abcdefABCDEF" for c in hex_color):
        raise ValueError(f"无效的十六进制颜色值: #{hex_color}")
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))


def rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"


def rgb_to_hsl(r: int, g: int, b: int) -> tuple[int, float, float]:
    r_norm, g_norm, b_norm = r / 255.0, g / 255.0, b / 255.0
    max_c = max(r_norm, g_norm, b_norm)
    min_c = min(r_norm, g_norm, b_norm)
    l = (max_c + min_c) / 2.0
    if max_c == min_c:
        h, s = 0.0, 0.0
    else:
        d = max_c - min_c
        s = d / (2.0 - max_c - min_c) if l > 0.5 else d / (max_c + min_c)
        if max_c == r_norm:
            h = (g_norm - b_norm) / d + (6.0 if g_norm < b_norm else 0.0)
        elif max_c == g_norm:
            h = (b_norm - r_norm) / d + 2.0
        else:
            h = (r_norm - g_norm) / d + 4.0
        h *= 60.0
    return int(round(h)), s, l


def hsl_to_rgb(h: int, s: float, l: float) -> tuple[int, int, int]:
    s = max(0.0, min(1.0, s))
    l = max(0.0, min(1.0, l))
    if s == 0.0:
        val = int(round(l * 255))
        return val, val, val

    def hue_to_rgb(p: float, q: float, t: float) -> float:
        if t < 0.0:
            t += 1.0
        if t > 1.0:
            t -= 1.0
        if t < 1.0 / 6.0:
            return p + (q - p) * 6.0 * t
        if t < 1.0 / 2.0:
            return q
        if t < 2.0 / 3.0:
            return p + (q - p) * (2.0 / 3.0 - t) * 6.0
        return p

    q = l * (1.0 + s) if l < 0.5 else l + s - l * s
    p = 2.0 * l - q
    h_norm = (h % 360) / 360.0
    r = hue_to_rgb(p, q, h_norm + 1.0 / 3.0)
    g = hue_to_rgb(p, q, h_norm)
    b = hue_to_rgb(p, q, h_norm - 1.0 / 3.0)
    return int(round(r * 255)), int(round(g * 255)), int(round(b * 255))


def derive_palette(primary_hex: str) -> dict[str, str]:
    """Derive consistent cohesive color system from a single primary hex."""
    r, g, b = hex_to_rgb(primary_hex)
    h, s, l = rgb_to_hsl(r, g, b)

    hover_l = min(1.0, l + 0.08) if l < 0.25 else max(0.0, l - 0.06)
    hover_r, hover_g, hover_b = hsl_to_rgb(h, s, hover_l)
    hover_hex = rgb_to_hex(hover_r, hover_g, hover_b)

    dark_r, dark_g, dark_b = hsl_to_rgb(h, min(1.0, s * 1.05), max(0.12, l * 0.72))
    dark_hex = rgb_to_hex(dark_r, dark_g, dark_b)

    darker_r, darker_g, darker_b = hsl_to_rgb(h, min(1.0, s * 1.1), max(0.08, l * 0.50))
    darker_hex = rgb_to_hex(darker_r, darker_g, darker_b)

    # Surface & Tints
    surf_r, surf_g, surf_b = hsl_to_rgb(h, min(0.40, s * 0.75), 0.94)
    surface_hex = rgb_to_hex(surf_r, surf_g, surf_b)

    surf_h_r, surf_h_g, surf_h_b = hsl_to_rgb(h, min(0.45, s * 0.8), 0.90)
    surface_hover_hex = rgb_to_hex(surf_h_r, surf_h_g, surf_h_b)

    # Typography
    title_r, title_g, title_b = hsl_to_rgb(h, min(0.60, s * 0.9), 0.14)
    text_title_hex = rgb_to_hex(title_r, title_g, title_b)

    # Atmosphere & Page
    page_r, page_g, page_b = hsl_to_rgb(h, min(0.20, s * 0.3), 0.96)
    bg_page_hex = rgb_to_hex(page_r, page_g, page_b)

    parch_r, parch_g, parch_b = hsl_to_rgb(h, min(0.18, s * 0.25), 0.975)
    bg_parchment_hex = rgb_to_hex(parch_r, parch_g, parch_b)

    # Mountain Filter
    base_hue = 165
    hue_delta = round(h - base_hue)
    if hue_delta > 180:
        hue_delta -= 360
    elif hue_delta < -180:
        hue_delta += 360
    sat_ratio = max(0.6, min(1.8, round(s / 0.50, 2)))
    bright_ratio = max(0.75, min(1.35, round(l / 0.23, 2)))
    mountain_filter = f"hue-rotate({hue_delta}deg) saturate({sat_ratio}) brightness({bright_ratio})"

    return {
        "primary": primary_hex,
        "primary_hover": hover_hex,
        "primary_dark": dark_hex,
        "primary_darker": darker_hex,
        "primary_light": f"rgba({r}, {g}, {b}, 0.08)",
        "primary_light_15": f"rgba({r}, {g}, {b}, 0.15)",
        "primary_light_25": f"rgba({r}, {g}, {b}, 0.25)",
        "primary_surface": surface_hex,
        "primary_surface_hover": surface_hover_hex,
        "primary_border": f"rgba({r}, {g}, {b}, 0.25)",
        "primary_shadow": f"rgba({r}, {g}, {b}, 0.24)",
        "gradient": f"linear-gradient(135deg, {primary_hex}, {dark_hex})",
        "text_title": text_title_hex,
        "bg_page": bg_page_hex,
        "bg_parchment": bg_parchment_hex,
        "mountain_filter": mountain_filter,
        "mountain_hue_delta": str(hue_delta),
    }


def mask_api_key(key: str | None) -> str:
    """Mask API key replacing middle with asterisks (specifically ******)."""
    if not key:
        return ""
    val = key.strip()
    if not val:
        return ""
    if val.startswith("sk-"):
        core = val[3:]
        if len(core) <= 12:
            return f"sk-{core[:3]}***{core[-3:]}"
        return f"sk-{core[:6]}******{core[-6:]}"
    elif val.startswith("sk") and not val.startswith("sk-"):
        core = val[2:]
        if len(core) <= 12:
            return f"sk{core[:3]}***{core[-3:]}"
        return f"sk{core[:6]}******{core[-6:]}"
    else:
        if len(val) <= 12:
            return f"{val[:3]}***{val[-3:]}"
        return f"{val[:6]}******{val[-6:]}"


# ---------------------------------------------------------------------------
# Database Models
# ---------------------------------------------------------------------------

class Admin(Base):
    __tablename__ = "admins"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    username: Mapped[str] = mapped_column(String, unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String, nullable=False)
    display_name: Mapped[str] = mapped_column(String, nullable=False)
    organization: Mapped[str] = mapped_column(String, default="")
    title: Mapped[str] = mapped_column(String, default="")
    role: Mapped[str] = mapped_column(String, default="admin")  # "super_admin" | "admin"
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    show_in_consent: Mapped[bool] = mapped_column(Boolean, default=True)  # legacy fallback
    show_org_in_consent: Mapped[bool] = mapped_column(Boolean, default=True)  # whether to show organization in consent
    show_title_in_consent: Mapped[bool] = mapped_column(Boolean, default=True)  # whether to show title in consent
    email: Mapped[str | None] = mapped_column(String, unique=True, index=True, nullable=True, default=None)
    contact: Mapped[str] = mapped_column(String, default="")
    show_contact_in_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    token_version: Mapped[int] = mapped_column(Integer, default=1)
    preferences: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    theme_primary: Mapped[str] = mapped_column(String(20), default="#1e594a")  # account-bound theme primary
    consent_branding: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    saved_byok: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # API configuration & quota isolation
    llm_base_url: Mapped[str] = mapped_column(String, default="")
    llm_api_key: Mapped[str] = mapped_column(String, default="")
    llm_model: Mapped[str] = mapped_column(String, default="")
    dashscope_api_key: Mapped[str] = mapped_column(String, default="")
    ai_voice: Mapped[str] = mapped_column(String, default="")
    allocated_system_keys: Mapped[bool] = mapped_column(Boolean, default=False)  # whether super admin assigned system default keys
    created_at: Mapped[str] = mapped_column(String, default=utc)
    updated_at: Mapped[str] = mapped_column(String, default=utc)

    def to_dict(self, *, include_branding: bool = False) -> dict[str, Any]:
        theme = self.theme_primary or "#1e594a"
        return {
            "id": self.id,
            "username": self.username,
            "display_name": self.display_name,
            "organization": self.organization,
            "title": self.title,
            "role": self.role,
            "is_active": self.is_active,
            "show_in_consent": self.show_in_consent,
            "show_org_in_consent": self.show_org_in_consent,
            "show_title_in_consent": self.show_title_in_consent,
            "email": self.email or "",
            "contact": self.contact or "",
            "show_contact_in_consent": bool(getattr(self, "show_contact_in_consent", False)),
            "theme_primary": theme,
            **({"consent_branding": self.consent_branding or {}} if include_branding else {}),
            "palette": derive_palette(theme),
            "allocated_system_keys": self.allocated_system_keys,
            "has_custom_llm_key": bool(self.llm_api_key),
            "has_custom_dashscope_key": bool(self.dashscope_api_key),
            "llm_base_url": self.llm_base_url or "",
            "llm_model": self.llm_model or "",
            "ai_voice": self.ai_voice or "",
            "llm_api_key_masked": mask_api_key(self.llm_api_key),
            "dashscope_api_key_masked": mask_api_key(self.dashscope_api_key),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class KnowledgeBase(Base):
    __tablename__ = "knowledge_bases"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    domain: Mapped[str] = mapped_column(String, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    interview_guide: Mapped[str] = mapped_column(Text, default="")
    suggested_topic_title: Mapped[str] = mapped_column(String, default="")
    owner_id: Mapped[str] = mapped_column(String, nullable=False)  # "system" 或 admin_id
    source_kb_id: Mapped[str | None] = mapped_column(String)
    is_shared: Mapped[bool] = mapped_column(Boolean, default=False)  # 默认私有
    file_path: Mapped[str] = mapped_column(String, default="")
    created_at: Mapped[str] = mapped_column(String, default=utc)
    updated_at: Mapped[str] = mapped_column(String, default=utc)

    def to_dict(self, current_admin_id: str | None = None) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "domain": self.domain or "",
            "description": self.description or "",
            "interview_guide": self.interview_guide or "",
            "suggested_topic_title": self.suggested_topic_title or "",
            "owner_id": self.owner_id,
            "is_shared": self.is_shared,
            "file_path": self.file_path or "",
            "is_owner": (self.owner_id == current_admin_id) if current_admin_id else False,
            "is_system": self.owner_id == "system",
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def format_admin_display(admin_row: Admin | None, fallback: str = "平台管理员") -> str:
    """Format admin display text: organization, name, title in order separated by space."""
    if not admin_row:
        return fallback
    parts = []
    if getattr(admin_row, "show_org_in_consent", True) and admin_row.organization:
        parts.append(admin_row.organization.strip())
    if admin_row.display_name:
        parts.append(admin_row.display_name.strip())
    if getattr(admin_row, "show_title_in_consent", True) and admin_row.title:
        parts.append(admin_row.title.strip())
    res = " ".join(filter(None, parts))
    return res or admin_row.display_name or fallback


class InterviewTopic(Base):
    __tablename__ = "interview_topics"
    __table_args__ = (Index("ix_interview_topics_admin_title", "admin_id", "title", unique=True),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    knowledge_base_id: Mapped[str] = mapped_column(String, default="none")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[str] = mapped_column(String, default=utc)
    updated_at: Mapped[str] = mapped_column(String, default=utc)
    admin_id: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    source_topic_id: Mapped[str | None] = mapped_column(String)
    version: Mapped[int] = mapped_column(Integer, default=1)
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    source_topic_version: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    source_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    sync_group_id: Mapped[str | None] = mapped_column(String, index=True, nullable=True, default=None)
    component_settings: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)


class Participant(Base):
    __tablename__ = "participants"
    id: Mapped[str] = mapped_column(String(8), primary_key=True)  # 8-digit random string
    name: Mapped[str] = mapped_column(String, default="")
    organization: Mapped[str] = mapped_column(String, default="")
    title: Mapped[str] = mapped_column(String, default="")
    allowed_topic_mode: Mapped[str] = mapped_column(String, default="all")  # "all" | "custom"
    allowed_topics: Mapped[list[str]] = mapped_column(JSON, default=list)
    default_topic: Mapped[str] = mapped_column(String, default="")
    can_create_topic: Mapped[bool] = mapped_column(Boolean, default=False)
    admin_id: Mapped[str] = mapped_column(String, nullable=False)
    admin_display_text: Mapped[str] = mapped_column(String, default="")
    status: Mapped[str] = mapped_column(String, default="unused")  # "unused" | "active" | "completed"
    used_session_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=utc)
    updated_at: Mapped[str] = mapped_column(String, default=utc)


class ParticipantTransferRequest(Base):
    __tablename__ = "participant_transfers"
    id: Mapped[str] = mapped_column(String, primary_key=True)  # UUID
    sender_admin_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    target_admin_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    participant_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    participant_count: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(Text, default="")
    topic_mode: Mapped[str] = mapped_column(String(20), default="copy")  # "copy" | "sync" | "assign_existing"
    status: Mapped[str] = mapped_column(String(20), default="pending")  # "pending" | "accepted" | "rejected" | "cancelled"
    handle_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(String, default=utc)
    handled_at: Mapped[str | None] = mapped_column(String, nullable=True, default=None)


class AdminNotification(Base):
    __tablename__ = "admin_notifications"
    id: Mapped[str] = mapped_column(String, primary_key=True)  # UUID
    recipient_admin_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    sender_admin_id: Mapped[str | None] = mapped_column(String, nullable=True)
    notification_type: Mapped[str] = mapped_column(String(40), default="system")  # "transfer_request" | "transfer_accepted" | "transfer_rejected" | "system"
    title: Mapped[str] = mapped_column(String, nullable=False)
    content: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[str] = mapped_column(String, default=utc)


# ---------------------------------------------------------------------------
# Password and Token Utilities
# ---------------------------------------------------------------------------

def hash_password(password: str, salt: str | None = None) -> str:
    if not salt:
        salt = secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}:{key.hex()}"


def verify_password(password: str, password_hash: str) -> bool:
    try:
        salt, key_hex = password_hash.split(":", 1)
        expected = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
        return hmac.compare_digest(expected, key_hex)
    except Exception:
        return False


SECRET_KEY = os.getenv("ADMIN_JWT_SECRET", "antigravity-admin-secure-key-2026")


def generate_admin_token(admin_id: str, username: str, role: str, token_version: int = 1) -> str:
    timestamp = str(int(datetime.now(timezone.utc).timestamp()))
    payload = f"{admin_id}:{username}:{role}:{timestamp}:{token_version}"
    sig = hmac.new(SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


def verify_admin_token(token: str) -> dict[str, str] | None:
    try:
        parts = token.split(":")
        if len(parts) == 5:
            admin_id, username, role, timestamp, sig = parts
            token_version = "1"
            payload = f"{admin_id}:{username}:{role}:{timestamp}"
        elif len(parts) == 6:
            admin_id, username, role, timestamp, token_version, sig = parts
            payload = f"{admin_id}:{username}:{role}:{timestamp}:{token_version}"
        else:
            return None
        expected_sig = hmac.new(SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        created_time = int(timestamp)
        now = int(datetime.now(timezone.utc).timestamp())
        if now - created_time > 86400 * 30:
            return None
        return {"admin_id": admin_id, "username": username, "role": role, "token_version": token_version}
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Random 8-digit participant code generator
# ---------------------------------------------------------------------------

def generate_random_8digit_code() -> str:
    return str(random.randint(10000000, 99999999))


async def generate_unique_code(db: AsyncSession) -> str:
    for _ in range(100):
        code = generate_random_8digit_code()
        existing = await db.get(Participant, code)
        if not existing:
            return code
    raise RuntimeError("Failed to generate unique participant code after 100 attempts")


# ---------------------------------------------------------------------------
# Request and Response Schemas
# ---------------------------------------------------------------------------

class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AdminLoginRequest(StrictModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=100)


class AdminChangePasswordRequest(StrictModel):
    old_password: str
    new_password: str = Field(min_length=6, max_length=100)


class ConsentBrandingUpdate(StrictModel):
    avatar_image: str | None = None
    organization_logo: str | None = None
    use_logo_watermark: bool | None = None


def normalize_consent_image(value: str) -> str:
    if not value:
        return ""

    header, _, encoded = value.partition(",")
    formats = {
        "data:image/png;base64": "PNG",
        "data:image/jpeg;base64": "JPEG",
        "data:image/webp;base64": "WEBP",
    }
    max_bytes = 5 * 1024 * 1024
    if len(encoded) > 4 * ((max_bytes + 2) // 3):
        raise HTTPException(status_code=400, detail="图片大小不能超过 5 MB")
    if header not in formats:
        raise HTTPException(status_code=400, detail="请上传 PNG、JPEG 或 WebP 图片")
    try:
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) > max_bytes:
            raise HTTPException(status_code=400, detail="图片大小不能超过 5 MB")
        with Image.open(io.BytesIO(raw), formats=[formats[header]]) as original:
            if original.width * original.height > 24_000_000:
                raise HTTPException(status_code=400, detail="图片像素数不能超过 2400 万")
            image = ImageOps.exif_transpose(original)
            image.thumbnail((256, 256), Image.Resampling.LANCZOS)
            output = io.BytesIO()
            image.convert("RGBA").save(output, format="WEBP", quality=90)
    except (binascii.Error, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise HTTPException(status_code=400, detail="图片无法读取，请重新选择") from exc
    return "data:image/webp;base64," + base64.b64encode(output.getvalue()).decode("ascii")


class AdminProfileUpdateRequest(StrictModel):
    display_name: str
    organization: str = ""
    title: str = ""
    contact: str | None = None
    show_in_consent: bool = True  # legacy compatibility
    show_org_in_consent: bool = True
    show_title_in_consent: bool = True
    show_contact_in_consent: bool | None = None
    theme_primary: str | None = None
    consent_branding: ConsentBrandingUpdate | None = None


class AdminCreateRequest(StrictModel):
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=6, max_length=100)
    display_name: str
    email: str | None = None
    organization: str = ""
    title: str = ""
    contact: str = ""
    role: Literal["super_admin", "admin"] = "admin"
    show_in_consent: bool = True
    show_org_in_consent: bool = True
    show_title_in_consent: bool = True
    theme_primary: str = "#1e594a"
    allocated_system_keys: bool = False
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    dashscope_api_key: str = ""
    ai_voice: str = ""
    voice_id: str | None = None


class AdminUpdateRequest(StrictModel):
    display_name: str | None = None
    email: str | None = None
    organization: str | None = None
    title: str | None = None
    contact: str | None = None
    role: Literal["super_admin", "admin"] | None = None
    is_active: bool | None = None
    show_in_consent: bool | None = None
    show_org_in_consent: bool | None = None
    show_title_in_consent: bool | None = None
    theme_primary: str | None = None
    new_password: str | None = None
    allocated_system_keys: bool | None = None
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    dashscope_api_key: str | None = None
    ai_voice: str | None = None
    voice_id: str | None = None


class AdminApiConfigRequest(StrictModel):
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    dashscope_api_key: str | None = None
    ai_voice: str | None = None
    voice_id: str | None = None


class LLMModelsQueryRequest(StrictModel):
    base_url: str | None = None
    api_key: str | None = None


class VoicePreviewRequest(StrictModel):
    voice: str = Field(min_length=1, max_length=100)
    dashscope_api_key: str | None = None
    text: str = "您好，我是自动化访谈助手，很高兴与您交流。"
    tts_model: str = "cosyvoice-v3.5-flash"


class VoiceListRequest(StrictModel):
    dashscope_api_key: str | None = None
    tts_model: str | None = None


class ParticipantGenerateRequest(StrictModel):
    count: int = Field(ge=1, le=200, default=1)
    name: str = ""
    organization: str = ""
    title: str = ""
    allowed_topic_mode: Literal["all", "custom"] = "all"
    allowed_topics: list[str] = Field(default_factory=list)
    default_topic: str | None = None
    can_create_topic: bool = False


class ParticipantUpdateRequest(StrictModel):
    name: str | None = None
    organization: str | None = None
    title: str | None = None
    allowed_topic_mode: Literal["all", "custom"] | None = None
    allowed_topics: list[str] | None = None
    default_topic: str | None = None
    can_create_topic: bool | None = None


class ParticipantBatchUpdateRequest(StrictModel):
    participant_ids: list[str]
    allowed_topic_mode: Literal["all", "custom"] | None = None
    allowed_topics: list[str] | None = None
    default_topic: str | None = None
    can_create_topic: bool | None = None
    organization: str | None = None
    title: str | None = None


class SweepInactiveRequest(StrictModel):
    timeout_seconds: int | None = Field(default=None, ge=1)


class TopicCreateRequest(StrictModel):
    title: str = Field(min_length=1, max_length=100)
    description: str = ""
    knowledge_base_id: str = "none"


class TopicUpdateRequest(StrictModel):
    title: str | None = None
    description: str | None = None
    knowledge_base_id: str | None = None
    is_active: bool | None = None


class KnowledgeBaseUpdateRequest(StrictModel):
    name: str | None = None
    description: str | None = None
    domain: str | None = None
    interview_guide: str | None = None
    suggested_topic_title: str | None = None
    is_shared: bool | None = None


class ThemeUpdateRequest(StrictModel):
    preset_id: str | None = None
    primary: str | None = None
    name: str | None = None


class CreateTransferRequest(StrictModel):
    participant_ids: list[str] = Field(min_length=1)
    target_username: str = Field(min_length=1)
    note: str = ""
    topic_mode: Literal["copy", "sync"] = "copy"


class HandleTransferActionRequest(StrictModel):
    action: Literal["accept", "reject"]
    handle_note: str = ""
    merge_token: str | None = None
    topic_mode: Literal["copy", "sync", "assign_existing"] | None = None
    target_topic_id: str | None = None
    topic_mapping: dict[str, str] | None = None


# ---------------------------------------------------------------------------
# Dependencies
# ---------------------------------------------------------------------------

async def get_current_admin(authorization: str | None = Header(None)) -> dict[str, str]:
    if not authorization:
        raise HTTPException(status_code=401, detail="缺少管理员鉴权信息")
    parts = authorization.split()
    token = parts[1] if len(parts) == 2 and parts[0].lower() == "bearer" else authorization
    data = verify_admin_token(token)
    if not data:
        raise HTTPException(status_code=401, detail="管理员鉴权无效或已过期，请重新登录")

    async with Session() as db:
        admin = await db.get(Admin, data["admin_id"])
        if not admin or not admin.is_active:
            raise HTTPException(status_code=401, detail="管理员账号已被停用或不存在")
        if int(data.get("token_version", "1")) != int(admin.token_version or 1):
            raise HTTPException(status_code=401, detail="登录状态已失效，请重新登录")
        data["display_name"] = admin.display_name
        data["organization"] = admin.organization
        data["title"] = admin.title
        data["role"] = admin.role
        data["show_in_consent"] = "1" if admin.show_in_consent else "0"
    return data


async def get_current_super_admin(admin: dict[str, str] = Depends(get_current_admin)) -> dict[str, str]:
    if admin.get("role") != "super_admin":
        raise HTTPException(status_code=403, detail="此操作需要超级管理员权限")
    return admin


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

admin_router = APIRouter(prefix="/api/admin", tags=["admin"])
ops_accounts_router = APIRouter(prefix="/api/ops", tags=["ops"])


@admin_router.post("/login")
async def admin_login(req: AdminLoginRequest):
    async with Session() as db:
        query = select(Admin).where(Admin.username == req.username)
        admin = await db.scalar(query)
        if not admin or not verify_password(req.password, admin.password_hash):
            raise HTTPException(status_code=400, detail="用户名或密码错误")
        if not admin.is_active:
            raise HTTPException(status_code=403, detail="该管理员账号已被停用")

        token = generate_admin_token(admin.id, admin.username, admin.role, int(admin.token_version or 1))
        return {
            "token": token,
            "admin": admin.to_dict(include_branding=True),
        }


@admin_router.get("/me")
async def admin_me(admin: dict[str, str] = Depends(get_current_admin)):
    async with Session() as db:
        row = await db.get(Admin, admin["admin_id"])
        if not row:
            raise HTTPException(status_code=404, detail="未找到管理员记录")
        return row.to_dict(include_branding=True)


@admin_router.put("/profile")
async def update_profile(req: AdminProfileUpdateRequest, admin: dict[str, str] = Depends(get_current_admin)):
    display = req.display_name.strip()
    if not display:
        raise HTTPException(status_code=400, detail="显示姓名不能为空")

    theme_color = None
    if req.theme_primary:
        try:
            derive_palette(req.theme_primary)
            theme_color = req.theme_primary.strip()
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    branding_update = {}
    if req.consent_branding is not None:
        branding_update = req.consent_branding.model_dump(exclude_none=True)
        for key in ("avatar_image", "organization_logo"):
            if key in branding_update:
                branding_update[key] = await asyncio.to_thread(normalize_consent_image, branding_update[key])

    async with Session() as db:
        row = await db.get(Admin, admin["admin_id"])
        if not row:
            raise HTTPException(status_code=404, detail="未找到管理员记录")

        row.display_name = display
        row.organization = req.organization.strip()  # Allow empty string
        row.title = req.title.strip()                # Allow empty string
        if req.contact is not None:
            row.contact = req.contact.strip()
        row.show_in_consent = req.show_in_consent
        row.show_org_in_consent = req.show_org_in_consent
        row.show_title_in_consent = req.show_title_in_consent
        if req.show_contact_in_consent is not None:
            row.show_contact_in_consent = req.show_contact_in_consent
        if theme_color:
            row.theme_primary = theme_color
        if branding_update:
            branding = {**(row.consent_branding or {}), **branding_update}
            if not branding.get("organization_logo"):
                branding["use_logo_watermark"] = False
            row.consent_branding = branding
        row.updated_at = utc()

        # Update all participants created by this admin to immediately reflect the new identity
        new_admin_display = format_admin_display(row)
        await db.execute(
            update(Participant)
            .where(Participant.admin_id == row.id)
            .values(admin_display_text=new_admin_display, updated_at=utc())
        )
        await db.commit()

        res = row.to_dict(include_branding=True)
        res["message"] = "个人资料已更新"
        return res


@admin_router.post("/change-password")
async def change_password(req: AdminChangePasswordRequest, admin: dict[str, str] = Depends(get_current_admin)):
    async with Session() as db:
        row = await db.get(Admin, admin["admin_id"])
        if not row:
            raise HTTPException(status_code=404, detail="未找到管理员记录")
        if not verify_password(req.old_password, row.password_hash):
            raise HTTPException(status_code=400, detail="旧密码不正确")
        row.password_hash = hash_password(req.new_password)
        row.token_version = int(row.token_version or 1) + 1
        row.updated_at = utc()
        await db.commit()
        return {"status": "ok", "message": "密码修改成功"}


# ---------------------------------------------------------------------------
# Super Admin: Admin Accounts Management (mounted under /api/ops)
# Note: GET /api/ops/accounts lives in ops.py with enriched usage/subscription data.
# ---------------------------------------------------------------------------

@ops_accounts_router.post("/accounts")
async def create_admin_account(req: AdminCreateRequest, super_admin: dict[str, str] = Depends(get_current_super_admin)):
    name = req.display_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="显示姓名不能为空")

    default_base_url = os.getenv("LLM_BASE_URL", "https://api.deepseek.com").strip()
    default_llm_key = (os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY", "")).strip()
    default_model = os.getenv("LLM_MODEL", os.getenv("DEEPSEEK_MODEL", "deepseek-flash")).strip()
    default_dashscope_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    default_voice = os.getenv("DASHSCOPE_TTS_VOICE", "").strip()

    # Rule 4: All normal admin keys are initial empty unless explicitly configured by super admin
    custom_base_url = req.llm_base_url.strip() if req.llm_base_url else ""
    custom_llm_key = req.llm_api_key.strip() if req.llm_api_key else ""
    custom_model = req.llm_model.strip() if req.llm_model else ""
    custom_dashscope_key = req.dashscope_api_key.strip() if req.dashscope_api_key else ""
    custom_voice = (req.ai_voice if req.ai_voice is not None else (req.voice_id if req.voice_id is not None else "")).strip()

    if bool(custom_llm_key) != bool(custom_dashscope_key):
        raise HTTPException(
            status_code=422,
            detail="自备 API 时必须同时提供语言模型和语音模型 API Key，不能只提供一种",
        )

    async with Session() as db:
        existing = await db.scalar(select(Admin).where(Admin.username == req.username))
        if existing:
            raise HTTPException(status_code=400, detail="该用户名已存在")

        clean_email = (req.email or "").strip().lower() or None
        if clean_email:
            dup_email = await db.scalar(select(Admin.id).where(Admin.email == clean_email).limit(1))
            if dup_email:
                raise HTTPException(status_code=400, detail="该邮箱已被其他账号使用")

        new_admin = Admin(
            id=uid(),
            username=req.username,
            email=clean_email,
            password_hash=hash_password(req.password),
            display_name=name,
            organization=req.organization.strip(),
            title=req.title.strip(),
            contact=req.contact.strip(),
            role=req.role,
            show_in_consent=req.show_in_consent,
            show_org_in_consent=req.show_org_in_consent,
            show_title_in_consent=req.show_title_in_consent,
            theme_primary=req.theme_primary or "#1e594a",
            allocated_system_keys=bool(req.allocated_system_keys),
            llm_base_url=custom_base_url,
            llm_api_key=custom_llm_key,
            llm_model=custom_model,
            dashscope_api_key=custom_dashscope_key,
            ai_voice=custom_voice,
            is_active=True,
            created_at=utc(),
            updated_at=utc(),
        )
        db.add(new_admin)
        await db.commit()
        return new_admin.to_dict()


@ops_accounts_router.put("/accounts/{aid}")
async def update_admin_account(aid: str, req: AdminUpdateRequest, super_admin: dict[str, str] = Depends(get_current_super_admin)):
    default_base_url = os.getenv("LLM_BASE_URL", "https://api.deepseek.com").strip()
    default_llm_key = (os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY", "")).strip()
    default_model = os.getenv("LLM_MODEL", os.getenv("DEEPSEEK_MODEL", "deepseek-flash")).strip()
    default_dashscope_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    default_voice = os.getenv("DASHSCOPE_TTS_VOICE", "").strip()

    async with Session() as db:
        admin = await db.get(Admin, aid)
        if not admin:
            raise HTTPException(status_code=404, detail="未找到该管理员账号")

        if req.display_name is not None:
            name = req.display_name.strip()
            if not name:
                raise HTTPException(status_code=400, detail="显示姓名不能为空")
            admin.display_name = name
        if req.email is not None:
            clean_email = req.email.strip().lower() or None
            if clean_email and clean_email != admin.email:
                dup_email = await db.scalar(select(Admin.id).where(Admin.email == clean_email, Admin.id != admin.id).limit(1))
                if dup_email:
                    raise HTTPException(status_code=400, detail="该邮箱已被其他账号使用")
            admin.email = clean_email
        if req.organization is not None:
            admin.organization = req.organization.strip()  # Allow empty string
        if req.title is not None:
            admin.title = req.title.strip()                # Allow empty string
        if req.contact is not None:
            admin.contact = req.contact.strip()
        if req.show_in_consent is not None:
            admin.show_in_consent = req.show_in_consent
        if req.show_org_in_consent is not None:
            admin.show_org_in_consent = req.show_org_in_consent
        if req.show_title_in_consent is not None:
            admin.show_title_in_consent = req.show_title_in_consent
        if req.theme_primary is not None:
            admin.theme_primary = req.theme_primary
        if req.role is not None:
            if admin.role == "super_admin" and req.role != "super_admin":
                super_count = int(await db.scalar(
                    select(func.count(Admin.id)).where(Admin.role == "super_admin", Admin.is_active == True)
                ) or 0)
                if super_count <= 1:
                    raise HTTPException(status_code=400, detail="系统必须保留至少一位启用的超级管理员")
            admin.role = req.role
        if req.is_active is not None:
            if admin.id == super_admin["admin_id"] and not req.is_active:
                raise HTTPException(status_code=400, detail="不能停用当前登录的超管账号")
            admin.is_active = req.is_active
        if req.new_password:
            admin.password_hash = hash_password(req.new_password)
            admin.token_version = int(admin.token_version or 1) + 1

        if req.allocated_system_keys is not None:
            admin.allocated_system_keys = req.allocated_system_keys

        if req.llm_base_url is not None:
            admin.llm_base_url = req.llm_base_url.strip()
        if req.llm_model is not None:
            admin.llm_model = req.llm_model.strip()
        voice_val = req.ai_voice if req.ai_voice is not None else req.voice_id
        if voice_val is not None:
            admin.ai_voice = voice_val.strip()
        if req.llm_api_key is not None:
            val = req.llm_api_key.strip()
            if "*" not in val and "..." not in val:
                admin.llm_api_key = val
        if req.dashscope_api_key is not None:
            val = req.dashscope_api_key.strip()
            if "*" not in val and "..." not in val:
                admin.dashscope_api_key = val
        if bool((admin.llm_api_key or "").strip()) != bool((admin.dashscope_api_key or "").strip()):
            raise HTTPException(
                status_code=422,
                detail="自备 API 时必须同时提供语言模型和语音模型 API Key，不能只提供一种",
            )
        admin.updated_at = utc()

        # Update participants' displayed text if admin identity changed
        new_admin_display = format_admin_display(admin)
        await db.execute(
            update(Participant)
            .where(Participant.admin_id == admin.id)
            .values(admin_display_text=new_admin_display, updated_at=utc())
        )
        await db.commit()
        return {
            "status": "ok",
            "message": "管理员账号更新成功",
            "admin": admin.to_dict(),
        }


@ops_accounts_router.delete("/accounts/{aid}")
async def delete_admin_account(aid: str, super_admin: dict[str, str] = Depends(get_current_super_admin)):
    from .topic_report_store import TopicReport, delete_reports

    if aid == super_admin["admin_id"]:
        raise HTTPException(status_code=400, detail="不能删除当前登录的超管账号")
    async with Session() as db:
        admin = await db.get(Admin, aid)
        if not admin:
            raise HTTPException(status_code=404, detail="未找到该管理员账号")
        if admin.role == "super_admin":
            super_count = int(await db.scalar(select(func.count(Admin.id)).where(Admin.role == "super_admin")) or 0)
            if super_count <= 1:
                raise HTTPException(status_code=400, detail="系统必须保留至少一位超级管理员")
        await delete_reports(db, TopicReport.admin_id == aid)
        await db.delete(admin)
        await db.commit()
        return {"status": "ok", "message": "管理员账号已删除"}


# ---------------------------------------------------------------------------
# Participant Management & 8-Digit Code Generation
# ---------------------------------------------------------------------------

@admin_router.post("/participants/generate")
async def generate_participants(req: ParticipantGenerateRequest, current_admin: dict[str, str] = Depends(get_current_admin)):
    async with Session() as db:
        admin_row = await db.get(Admin, current_admin["admin_id"])
        admin_display = format_admin_display(admin_row, fallback="平台管理员")

        created_codes: list[str] = []
        for _ in range(req.count):
            code = await generate_unique_code(db)
            participant = Participant(
                id=code,
                name=req.name.strip(),
                organization=req.organization.strip(),
                title=req.title.strip(),
                allowed_topic_mode=req.allowed_topic_mode,
                allowed_topics=req.allowed_topics,
                default_topic=(req.default_topic or "").strip(),
                can_create_topic=req.can_create_topic,
                admin_id=current_admin["admin_id"],
                admin_display_text=admin_display,
                status="unused",
                created_at=utc(),
                updated_at=utc(),
            )
            db.add(participant)
            created_codes.append(code)
        await db.commit()
        return {
            "status": "ok",
            "count": len(created_codes),
            "codes": created_codes,
            "administered_by": admin_display,
        }


@admin_router.get("/participants")
async def list_participants(
    status: str | None = None,
    query: str | None = None,
    current_admin: dict[str, str] = Depends(get_current_admin)
):
    try:
        from .main import sweep_inactive_sessions
        await sweep_inactive_sessions()
    except Exception:
        pass

    async with Session() as db:
        stmt = select(Participant).order_by(Participant.created_at.desc())
        # Rule 4: Normal admin can ONLY see participant codes created by themselves
        if current_admin.get("role") != "super_admin":
            stmt = stmt.where(Participant.admin_id == current_admin["admin_id"])

        if status:
            stmt = stmt.where(Participant.status == status)
        participants = (await db.scalars(stmt)).all()

        # Dynamic lookup for latest admin identities
        admin_ids = {p.admin_id for p in participants if p.admin_id}
        admin_map: dict[str, Admin] = {}
        if admin_ids:
            admin_rows = (await db.scalars(select(Admin).where(Admin.id.in_(admin_ids)))).all()
            admin_map = {a.id: a for a in admin_rows}

        items = []
        for p in participants:
            admin_row = admin_map.get(p.admin_id)
            display_text = format_admin_display(admin_row, fallback=p.admin_display_text or "平台管理员")

            if query:
                q = query.lower()
                matches = (
                    q in p.id.lower()
                    or q in p.name.lower()
                    or q in p.organization.lower()
                    or q in p.title.lower()
                    or q in display_text.lower()
                )
                if not matches:
                    continue
            items.append({
                "id": p.id,
                "name": p.name,
                "organization": p.organization,
                "title": p.title,
                "allowed_topic_mode": p.allowed_topic_mode,
                "allowed_topics": p.allowed_topics or [],
                "default_topic": p.default_topic or "",
                "can_create_topic": p.can_create_topic,
                "admin_id": p.admin_id,
                "admin_display_text": display_text,
                "status": p.status,
                "used_session_id": p.used_session_id,
                "created_at": p.created_at,
                "updated_at": p.updated_at,
            })
        return {"items": items}


@admin_router.put("/participants/{pid}")
async def update_participant(pid: str, req: ParticipantUpdateRequest, current_admin: dict[str, str] = Depends(get_current_admin)):
    async with Session() as db:
        p = await db.get(Participant, pid)
        if not p:
            raise HTTPException(status_code=404, detail="未找到该受访者编号")
        if current_admin.get("role") != "super_admin" and p.admin_id != current_admin["admin_id"]:
            raise HTTPException(status_code=403, detail="只能管理自己创建的受访者编号")

        if req.name is not None:
            p.name = req.name.strip()
        if req.organization is not None:
            p.organization = req.organization.strip()
        if req.title is not None:
            p.title = req.title.strip()
        if req.allowed_topic_mode is not None:
            p.allowed_topic_mode = req.allowed_topic_mode
        if req.allowed_topics is not None:
            p.allowed_topics = req.allowed_topics
        if req.default_topic is not None:
            p.default_topic = req.default_topic.strip()
        if req.can_create_topic is not None:
            p.can_create_topic = req.can_create_topic
        p.updated_at = utc()
        await db.commit()
        return {"status": "ok", "message": "受访者权限及身份信息已更新"}


@admin_router.post("/participants/batch-update")
async def batch_update_participants(req: ParticipantBatchUpdateRequest, current_admin: dict[str, str] = Depends(get_current_admin)):
    async with Session() as db:
        updated_count = 0
        for pid in req.participant_ids:
            p = await db.get(Participant, pid)
            if not p:
                continue
            if current_admin.get("role") != "super_admin" and p.admin_id != current_admin["admin_id"]:
                continue
            if req.allowed_topic_mode is not None:
                p.allowed_topic_mode = req.allowed_topic_mode
            if req.allowed_topics is not None:
                p.allowed_topics = req.allowed_topics
            if req.default_topic is not None:
                p.default_topic = req.default_topic.strip()
            if req.can_create_topic is not None:
                p.can_create_topic = req.can_create_topic
            if req.organization is not None:
                p.organization = req.organization.strip()
            if req.title is not None:
                p.title = req.title.strip()
            p.updated_at = utc()
            updated_count += 1
        await db.commit()
        return {"status": "ok", "updated_count": updated_count}


@admin_router.delete("/participants/{pid}")
async def delete_participant(pid: str, current_admin: dict[str, str] = Depends(get_current_admin)):
    async with Session() as db:
        p = await db.get(Participant, pid)
        if not p:
            raise HTTPException(status_code=404, detail="未找到该受访者编号")
        if current_admin.get("role") != "super_admin" and p.admin_id != current_admin["admin_id"]:
            raise HTTPException(status_code=403, detail="只能删除自己创建的受访者编号")
        if p.status == "active" and p.used_session_id:
            try:
                from .main import reconcile_active_participants
                await reconcile_active_participants(db, participant_ids=[p.id], commit=False)
            except Exception:
                pass
        if p.status == "active":
            raise HTTPException(status_code=400, detail="该受访者正在访谈中，无法删除")
        await db.delete(p)
        await db.commit()
        return {"status": "ok", "message": "受访者编号已删除"}


@admin_router.post("/sessions/sweep-inactive")
async def sweep_inactive_endpoint(
    req: SweepInactiveRequest | None = None,
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    from .main import sweep_inactive_sessions, INACTIVITY_TIMEOUT_SECONDS
    sec = req.timeout_seconds if (req and req.timeout_seconds is not None) else INACTIVITY_TIMEOUT_SECONDS
    terminated = await sweep_inactive_sessions(timeout_seconds=sec)
    return {"status": "ok", "terminated_sessions": terminated, "count": len(terminated)}


# ---------------------------------------------------------------------------
# Participant Transfer & Handover Management
# ---------------------------------------------------------------------------

@admin_router.post("/transfers")
async def create_participant_transfer(
    req: CreateTransferRequest,
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    current_admin_id = current_admin["admin_id"]
    current_role = current_admin.get("role")

    pids = list(dict.fromkeys([pid.strip() for pid in req.participant_ids if pid.strip()]))
    if not pids:
        raise HTTPException(status_code=400, detail="请至少选择一位受访者编号")

    async with Session() as db:
        target_username = req.target_username.strip()
        target_admin = await db.scalar(select(Admin).where(Admin.username == target_username))
        if not target_admin:
            raise HTTPException(status_code=404, detail=f"未找到目标管理员账号: {target_username}")
        if not target_admin.is_active:
            raise HTTPException(status_code=400, detail="目标管理员账号已被禁用，无法转入")
        if target_admin.id == current_admin_id:
            raise HTTPException(status_code=400, detail="不能将受访者转移给自己")

        participants = (await db.scalars(select(Participant).where(Participant.id.in_(pids)))).all()
        found_map = {p.id: p for p in participants}
        missing_ids = [pid for pid in pids if pid not in found_map]
        if missing_ids:
            raise HTTPException(status_code=404, detail=f"部分受访者编号不存在: {missing_ids}")

        if current_role != "super_admin":
            alien_ids = [p.id for p in participants if p.admin_id != current_admin_id]
            if alien_ids:
                raise HTTPException(status_code=403, detail=f"只能转移您名下的受访者，无权操作: {alien_ids}")

        active_ids = [p.id for p in participants if p.status == "active"]
        if active_ids:
            raise HTTPException(status_code=400, detail=f"受访者当前正在访谈中，无法转移: {active_ids}")

        pending_transfers = (await db.scalars(
            select(ParticipantTransferRequest).where(ParticipantTransferRequest.status == "pending")
        )).all()
        pending_pids = set()
        for pt in pending_transfers:
            pending_pids.update(pt.participant_ids or [])
        conflict_pids = [pid for pid in pids if pid in pending_pids]
        if conflict_pids:
            raise HTTPException(status_code=400, detail=f"以下受访者已有待确认的转移申请，无法重复发起: {conflict_pids}")

        sender_admin = await db.get(Admin, current_admin_id)
        sender_display = format_admin_display(sender_admin, fallback=current_admin.get("username", "管理员"))
        transfer_id = uid()
        transfer = ParticipantTransferRequest(
            id=transfer_id,
            sender_admin_id=current_admin_id,
            target_admin_id=target_admin.id,
            participant_ids=pids,
            participant_count=len(pids),
            note=req.note.strip(),
            topic_mode=req.topic_mode,
            status="pending",
            created_at=utc(),
        )
        db.add(transfer)

        notif = AdminNotification(
            id=uid(),
            recipient_admin_id=target_admin.id,
            sender_admin_id=current_admin_id,
            notification_type="transfer_request",
            title=f"收到来自 {sender_display} 的受访者转移申请",
            content=f"管理员 {sender_display} ({sender_admin.username if sender_admin else ''}) 请求向您转入 {len(pids)} 位受访者。" + (f"附言：{req.note.strip()}" if req.note.strip() else ""),
            payload={
                "transfer_id": transfer_id,
                "participant_count": len(pids),
                "participant_ids": pids,
                "sender_username": sender_admin.username if sender_admin else "",
                "sender_name": sender_display,
            },
            is_read=False,
            created_at=utc(),
        )
        db.add(notif)
        await db.commit()

        return {
            "status": "ok",
            "transfer_id": transfer_id,
            "participant_count": len(pids),
            "target_admin_username": target_admin.username,
            "target_admin_name": target_admin.display_name,
            "message": "转移申请已发起，等待对方确认",
        }


@admin_router.get("/transfers")
async def list_participant_transfers(
    type: Literal["received", "sent", "all"] = "received",
    status: Literal["pending", "accepted", "rejected", "cancelled", "all"] = "all",
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    current_admin_id = current_admin["admin_id"]
    async with Session() as db:
        stmt = select(ParticipantTransferRequest).order_by(ParticipantTransferRequest.created_at.desc())
        if type == "received":
            stmt = stmt.where(ParticipantTransferRequest.target_admin_id == current_admin_id)
        elif type == "sent":
            stmt = stmt.where(ParticipantTransferRequest.sender_admin_id == current_admin_id)
        else:
            if current_admin.get("role") != "super_admin":
                stmt = stmt.where(or_(
                    ParticipantTransferRequest.target_admin_id == current_admin_id,
                    ParticipantTransferRequest.sender_admin_id == current_admin_id,
                ))

        if status != "all":
            stmt = stmt.where(ParticipantTransferRequest.status == status)

        rows = (await db.scalars(stmt)).all()

        admin_ids = set()
        for r in rows:
            admin_ids.add(r.sender_admin_id)
            admin_ids.add(r.target_admin_id)
        admin_rows = (await db.scalars(select(Admin).where(Admin.id.in_(admin_ids)))).all() if admin_ids else []
        admin_map = {a.id: a for a in admin_rows}

        all_pids = set()
        for r in rows:
            all_pids.update(r.participant_ids or [])
        p_rows = (await db.scalars(select(Participant).where(Participant.id.in_(all_pids)))).all() if all_pids else []
        p_map = {p.id: p for p in p_rows}

        items = []
        for r in rows:
            s_admin = admin_map.get(r.sender_admin_id)
            t_admin = admin_map.get(r.target_admin_id)
            p_details = []
            for pid in (r.participant_ids or []):
                p = p_map.get(pid)
                if p:
                    p_details.append({
                        "id": p.id,
                        "name": p.name,
                        "organization": p.organization,
                        "title": p.title,
                        "status": p.status,
                        "current_admin_id": p.admin_id,
                    })
                else:
                    p_details.append({"id": pid, "name": "已删除", "status": "unknown"})
            items.append({
                "id": r.id,
                "sender_admin_id": r.sender_admin_id,
                "sender_username": s_admin.username if s_admin else "未知",
                "sender_display_name": format_admin_display(s_admin, fallback="管理员"),
                "target_admin_id": r.target_admin_id,
                "target_username": t_admin.username if t_admin else "未知",
                "target_display_name": format_admin_display(t_admin, fallback="管理员"),
                "participant_ids": r.participant_ids or [],
                "participant_count": r.participant_count,
                "participants": p_details,
                "note": r.note or "",
                "topic_mode": getattr(r, "topic_mode", None) or "copy",
                "status": r.status,
                "handle_note": r.handle_note or "",
                "created_at": r.created_at,
                "handled_at": r.handled_at,
                "is_sender": r.sender_admin_id == current_admin_id,
                "is_target": r.target_admin_id == current_admin_id,
            })
        return {"items": items}


async def pending_transfer(db, transfer_id, current_admin, *, lock=False):
    transfer = await db.get(ParticipantTransferRequest, transfer_id, with_for_update=lock)
    if not transfer:
        raise HTTPException(404, "转移申请不存在")
    if current_admin.get("role") != "super_admin" and transfer.target_admin_id != current_admin["admin_id"]:
        raise HTTPException(403, "只能处理发给自己的转移申请")
    if transfer.status != "pending":
        raise HTTPException(400, f"该转移申请已被处理（当前状态：{transfer.status}）")
    return transfer


@admin_router.get("/transfers/{transfer_id}/merge-preview")
async def preview_participant_transfer(
    transfer_id: str,
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    from .account_resources import participant_interviews, resource_transaction
    from .transfer_merge import preview_merges

    async with resource_transaction() as db:
        transfer = await pending_transfer(db, transfer_id, current_admin)
        participants = (await db.scalars(select(Participant).where(
            Participant.id.in_(transfer.participant_ids or []),
        ))).all()
        interviews = (await db.scalars(participant_interviews(participants))).all()
        preview, _, _ = await preview_merges(db, transfer, participants, interviews)
        return preview


@admin_router.post("/transfers/{transfer_id}/action")
async def handle_participant_transfer(
    transfer_id: str,
    req: HandleTransferActionRequest,
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    from .account_resources import (
        interview_resources, link_interview_resources, participant_interviews, resource_transaction,
        transfer_topic_preferences,
    )
    from .transfer_merge import TransferCopies, preview_merges

    async with resource_transaction() as db:
        transfer = await pending_transfer(db, transfer_id, current_admin, lock=True)

        target_admin = await db.get(Admin, transfer.target_admin_id)
        if not target_admin:
            raise HTTPException(status_code=404, detail="目标管理员不存在")
        target_display = format_admin_display(target_admin, fallback=target_admin.display_name or "管理员")

        if req.action == "accept":
            pids = transfer.participant_ids or []
            participants = (await db.scalars(
                select(Participant).where(Participant.id.in_(pids)).with_for_update()
            )).all()
            if any(p.status == "active" for p in participants):
                raise HTTPException(400, "受访者当前正在访谈中，无法转移")

            interviews = (await db.scalars(participant_interviews(participants))).all()
            effective_mode = req.topic_mode or getattr(transfer, "topic_mode", None) or "copy"
            if req.target_topic_id or req.topic_mapping:
                effective_mode = "assign_existing"

            assigned_topics = {}
            if effective_mode == "assign_existing":
                if not req.target_topic_id and not req.topic_mapping:
                    raise HTTPException(400, "归属已有主题模式需要提供 target_topic_id 或 topic_mapping")
                if req.target_topic_id:
                    target_topic = await db.get(InterviewTopic, req.target_topic_id)
                    if not target_topic or target_topic.admin_id != target_admin.id:
                        raise HTTPException(400, "指定的目标已有主题不存在或不属于接收方")
                    assigned_topics["*"] = target_topic
                for src_key, dst_tid in (req.topic_mapping or {}).items():
                    dst_topic = await db.get(InterviewTopic, dst_tid)
                    if not dst_topic or dst_topic.admin_id != target_admin.id:
                        raise HTTPException(400, f"指定的目标已有主题无效或不属于接收方: {dst_tid}")
                    assigned_topics[src_key] = dst_topic

            matches = {}
            interview_inputs = {}
            if req.merge_token is not None and effective_mode == "copy":
                preview, matches, interview_inputs = await preview_merges(db, transfer, participants, interviews)
                if req.merge_token != preview["merge_token"]:
                    raise HTTPException(409, "主题或知识库已变动，请重新确认转入")
            copies = TransferCopies(
                db,
                target_admin.id,
                matches,
                topic_mode=effective_mode,
                assigned_topics=assigned_topics,
            )
            copied_titles = {p.id: {} for p in participants}
            transferred_sessions = []
            for inv in interviews:
                study = dict(inv.study or {})
                transferred_sessions.append(inv.id)
                if not study.get("participant_id"):
                    study["participant_id"] = next(p.id for p in participants if p.used_session_id == inv.id)
                study["administered_by"] = target_display
                inv.study = study
                resources = interview_inputs.get(inv.id) or await interview_resources(db, study)
                title, _, _, original_topic, _ = resources
                copied = await link_interview_resources(db, inv, target_admin.id, copies=copies, resources=resources)
                titles = copied_titles.get(study["participant_id"])
                if titles is not None:
                    titles[original_topic.title if original_topic else title] = copied.title

            for p in participants:
                await transfer_topic_preferences(db, p, copies, copied_titles[p.id])
                p.admin_id = target_admin.id
                p.admin_display_text = target_display
                p.updated_at = utc()
            if transferred_sessions:
                from .topic_report_store import forget_sources
                await forget_sources(db, transferred_sessions)

            transfer.status = "accepted"
            transfer.handled_at = utc()
            transfer.handle_note = req.handle_note.strip()

            notif = AdminNotification(
                id=uid(),
                recipient_admin_id=transfer.sender_admin_id,
                sender_admin_id=target_admin.id,
                notification_type="transfer_accepted",
                title=f"{target_display} 已同意接收受访者转移",
                content=f"管理员 {target_display} 已确认接收您转移的 {len(pids)} 位受访者。" + (f"附言：{req.handle_note.strip()}" if req.handle_note.strip() else ""),
                payload={"transfer_id": transfer.id, "participant_ids": pids},
                is_read=False,
                created_at=utc(),
            )
            db.add(notif)
            await db.commit()
            message = f"已成功接收 {len(participants)} 位受访者"
            if matches:
                merged_topics = len({match.topic_id for match in matches.values() if match.topic_id})
                merged_kbs = len({match.kb_id for match in matches.values() if match.kb_id})
                message += f"，合并 {merged_topics} 个主题和 {merged_kbs} 个知识库"
            return {"status": "ok", "action": "accept", "message": message}

        elif req.action == "reject":
            transfer.status = "rejected"
            transfer.handled_at = utc()
            transfer.handle_note = req.handle_note.strip()

            notif = AdminNotification(
                id=uid(),
                recipient_admin_id=transfer.sender_admin_id,
                sender_admin_id=target_admin.id,
                notification_type="transfer_rejected",
                title=f"{target_display} 拒绝了受访者转移申请",
                content=f"管理员 {target_display} 拒绝了您转移 {len(transfer.participant_ids)} 位受访者的申请。" + (f"理由：{req.handle_note.strip()}" if req.handle_note.strip() else ""),
                payload={"transfer_id": transfer.id, "participant_ids": transfer.participant_ids},
                is_read=False,
                created_at=utc(),
            )
            db.add(notif)
            await db.commit()
            return {"status": "ok", "action": "reject", "message": "已拒绝该受访者转移申请"}


@admin_router.post("/transfers/{transfer_id}/cancel")
async def cancel_participant_transfer(
    transfer_id: str,
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    current_admin_id = current_admin["admin_id"]
    current_role = current_admin.get("role")

    async with Session() as db:
        transfer = await db.get(ParticipantTransferRequest, transfer_id)
        if not transfer:
            raise HTTPException(status_code=404, detail="转移申请不存在")
        if transfer.status != "pending":
            raise HTTPException(status_code=400, detail=f"该转移申请已被处理（当前状态：{transfer.status}），无法撤回")

        if current_role != "super_admin" and transfer.sender_admin_id != current_admin_id:
            raise HTTPException(status_code=403, detail="只能撤回由您发起的转移申请")

        transfer.status = "cancelled"
        transfer.handled_at = utc()
        await db.commit()
        return {"status": "ok", "message": "转移申请已成功撤回"}


# ---------------------------------------------------------------------------
# In-Site Notifications Management
# ---------------------------------------------------------------------------

@admin_router.get("/notifications")
async def list_admin_notifications(
    unread_only: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    current_admin_id = current_admin["admin_id"]
    async with Session() as db:
        stmt = (
            select(AdminNotification)
            .where(AdminNotification.recipient_admin_id == current_admin_id)
            .order_by(AdminNotification.created_at.desc())
            .limit(limit)
        )
        if unread_only:
            stmt = stmt.where(AdminNotification.is_read == False)
        rows = (await db.scalars(stmt)).all()

        unread_count = await db.scalar(
            select(func.count(AdminNotification.id))
            .where(AdminNotification.recipient_admin_id == current_admin_id)
            .where(AdminNotification.is_read == False)
        ) or 0

        pending_transfers_count = await db.scalar(
            select(func.count(ParticipantTransferRequest.id))
            .where(ParticipantTransferRequest.target_admin_id == current_admin_id)
            .where(ParticipantTransferRequest.status == "pending")
        ) or 0

        return {
            "unread_count": int(unread_count),
            "pending_transfers_count": int(pending_transfers_count),
            "items": [
                {
                    "id": n.id,
                    "recipient_admin_id": n.recipient_admin_id,
                    "sender_admin_id": n.sender_admin_id,
                    "notification_type": n.notification_type,
                    "title": n.title,
                    "content": n.content,
                    "payload": n.payload or {},
                    "is_read": n.is_read,
                    "created_at": n.created_at,
                }
                for n in rows
            ],
        }


@admin_router.post("/notifications/{nid}/read")
async def mark_notification_read(
    nid: str,
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    async with Session() as db:
        n = await db.get(AdminNotification, nid)
        if not n:
            raise HTTPException(status_code=404, detail="通知不存在")
        if n.recipient_admin_id != current_admin["admin_id"] and current_admin.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="无权操作此通知")
        n.is_read = True
        await db.commit()
        return {"status": "ok"}


@admin_router.post("/notifications/read-all")
async def mark_all_notifications_read(
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    async with Session() as db:
        await db.execute(
            update(AdminNotification)
            .where(AdminNotification.recipient_admin_id == current_admin["admin_id"])
            .where(AdminNotification.is_read == False)
            .values(is_read=True)
        )
        await db.commit()
        return {"status": "ok"}


@admin_router.get("/sync-state")
async def get_admin_sync_state(
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    """Lightweight pulse endpoint for proactive admin workspace and inbox sync."""
    current_admin_id = current_admin["admin_id"]
    async with Session() as db:
        unread_count = await db.scalar(
            select(func.count(AdminNotification.id))
            .where(AdminNotification.recipient_admin_id == current_admin_id)
            .where(AdminNotification.is_read == False)
        ) or 0

        notif_total = await db.scalar(
            select(func.count(AdminNotification.id))
            .where(AdminNotification.recipient_admin_id == current_admin_id)
        ) or 0

        latest_notif = await db.scalar(
            select(AdminNotification)
            .where(AdminNotification.recipient_admin_id == current_admin_id)
            .order_by(AdminNotification.created_at.desc())
            .limit(1)
        )

        pending_transfers_count = await db.scalar(
            select(func.count(ParticipantTransferRequest.id))
            .where(ParticipantTransferRequest.target_admin_id == current_admin_id)
            .where(ParticipantTransferRequest.status == "pending")
        ) or 0

        transfer_stats = (
            await db.execute(
                select(
                    func.count(ParticipantTransferRequest.id),
                    func.max(ParticipantTransferRequest.created_at),
                    func.max(ParticipantTransferRequest.handled_at),
                ).where(
                    or_(
                        ParticipantTransferRequest.sender_admin_id == current_admin_id,
                        ParticipantTransferRequest.target_admin_id == current_admin_id,
                    )
                )
            )
        ).one()

        topic_stats = (
            await db.execute(
                select(func.count(InterviewTopic.id), func.max(InterviewTopic.updated_at))
                .where(InterviewTopic.admin_id == current_admin_id)
            )
        ).one()

        participant_stats = (
            await db.execute(
                select(func.count(Participant.id), func.max(Participant.updated_at))
                .where(Participant.admin_id == current_admin_id)
            )
        ).one()

        kb_stats = (
            await db.execute(
                select(func.count(KnowledgeBase.id), func.max(KnowledgeBase.updated_at))
                .where(
                    or_(
                        KnowledgeBase.owner_id == current_admin_id,
                        KnowledgeBase.owner_id == "system",
                        KnowledgeBase.is_shared == True,
                    )
                )
            )
        ).one()

        interview_stats = (
            await db.execute(
                select(func.count(Interview.id), func.max(Interview.created_at))
            )
        ).one()

        event_count = await db.scalar(select(func.count(Event.id))) or 0

        inbox_version = (
            f"{int(notif_total)}:{int(unread_count)}:"
            f"{latest_notif.id if latest_notif else ''}:"
            f"{int(pending_transfers_count)}:{int(transfer_stats[0] or 0)}:"
            f"{transfer_stats[1] or ''}:{transfer_stats[2] or ''}"
        )
        workspace_version = (
            f"t:{int(topic_stats[0] or 0)}:{topic_stats[1] or ''}|"
            f"p:{int(participant_stats[0] or 0)}:{participant_stats[1] or ''}|"
            f"k:{int(kb_stats[0] or 0)}:{kb_stats[1] or ''}|"
            f"i:{int(interview_stats[0] or 0)}:{interview_stats[1] or ''}|"
            f"e:{int(event_count)}"
        )

        return {
            "unread_count": int(unread_count),
            "pending_transfers_count": int(pending_transfers_count),
            "inbox_version": inbox_version,
            "workspace_version": workspace_version,
            "latest_notification": (
                {
                    "id": latest_notif.id,
                    "title": latest_notif.title,
                    "content": latest_notif.content,
                    "is_read": bool(latest_notif.is_read),
                    "created_at": latest_notif.created_at,
                }
                if latest_notif
                else None
            ),
        }


# ---------------------------------------------------------------------------
# Topics & Knowledge Base Management
# ---------------------------------------------------------------------------

@admin_router.get("/topics")
async def list_topics(current_admin: dict[str, str] = Depends(get_current_admin)):
    async with Session() as db:
        topics = (await db.scalars(
            select(InterviewTopic)
            .where(InterviewTopic.admin_id == current_admin["admin_id"])
            .order_by(InterviewTopic.created_at.asc())
        )).all()
        return {
            "items": [
                {
                    "id": t.id,
                    "title": t.title,
                    "description": t.description,
                    "knowledge_base_id": t.knowledge_base_id,
                    "is_active": t.is_active,
                    "admin_id": t.admin_id,
                    "version": int(t.version or 1),
                    "content_hash": t.content_hash or "",
                    "sync_group_id": t.sync_group_id,
                    "source_topic_id": t.source_topic_id,
                    "source_topic_version": t.source_topic_version,
                    "created_at": t.created_at,
                    "updated_at": t.updated_at,
                }
                for t in topics
            ]
        }


@admin_router.post("/topics")
async def create_topic(req: TopicCreateRequest, current_admin: dict[str, str] = Depends(get_current_admin)):
    from .account_resources import owned_knowledge, resource_transaction, stamp_topic_version

    admin_id = current_admin["admin_id"]
    async with resource_transaction() as db:
        existing = await db.scalar(select(InterviewTopic).where(
            InterviewTopic.title == req.title, InterviewTopic.admin_id == admin_id,
        ))
        if existing:
            raise HTTPException(status_code=400, detail="该访谈主题名称已存在")
        topic = InterviewTopic(
            id=uid(),
            title=req.title,
            description=req.description,
            knowledge_base_id=await owned_knowledge(db, admin_id, req.knowledge_base_id),
            admin_id=admin_id,
            is_active=True,
            version=1,
            created_at=utc(),
            updated_at=utc(),
        )
        await stamp_topic_version(db, topic, is_new=True)
        db.add(topic)
        await db.commit()
        return {
            "id": topic.id,
            "title": topic.title,
            "description": topic.description,
            "knowledge_base_id": topic.knowledge_base_id,
            "is_active": topic.is_active,
            "admin_id": topic.admin_id,
            "version": topic.version,
            "content_hash": topic.content_hash,
            "sync_group_id": topic.sync_group_id,
        }


@admin_router.put("/topics/{tid}")
async def update_topic(tid: str, req: TopicUpdateRequest, current_admin: dict[str, str] = Depends(get_current_admin)):
    from .account_resources import owned_knowledge, resource_transaction, stamp_topic_version, sync_topic_group

    async with resource_transaction() as db:
        topic = await db.get(InterviewTopic, tid)
        if not topic:
            raise HTTPException(status_code=404, detail="未找到该访谈主题")
        if topic.admin_id and topic.admin_id != current_admin["admin_id"] and current_admin.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="只能修改自己创建的访谈主题")
        if req.title is not None:
            if req.title != topic.title:
                conflict = await db.scalar(select(InterviewTopic).where(
                    InterviewTopic.title == req.title, InterviewTopic.admin_id == topic.admin_id,
                ))
                if conflict:
                    raise HTTPException(status_code=400, detail="该访谈主题名称已被占用")
            topic.title = req.title
        if req.description is not None:
            topic.description = req.description
        if req.knowledge_base_id is not None:
            topic.knowledge_base_id = await owned_knowledge(db, topic.admin_id, req.knowledge_base_id)
        if req.is_active is not None:
            topic.is_active = req.is_active
        changed = await stamp_topic_version(db, topic)
        synced_count = 0
        if changed and topic.sync_group_id:
            synced_count = await sync_topic_group(db, topic)
        topic.updated_at = utc()
        await db.commit()
        return {
            "status": "ok",
            "message": "主题及知识库配置已更新",
            "version": topic.version,
            "content_hash": topic.content_hash,
            "synced_peers": synced_count,
        }


@admin_router.delete("/topics/{tid}")
async def delete_topic(tid: str, current_admin: dict[str, str] = Depends(get_current_admin)):
    from .account_resources import resource_transaction
    from .main import Interview

    async with resource_transaction() as db:
        topic = await db.get(InterviewTopic, tid)
        if not topic:
            raise HTTPException(status_code=404, detail="未找到该访谈主题")
        if topic.admin_id and topic.admin_id != current_admin["admin_id"] and current_admin.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="只能删除自己创建的访谈主题")
        if await db.scalar(select(Interview.id).where(Interview.study["topic_id"].as_string() == tid).limit(1)):
            raise HTTPException(409, "该主题仍有关联访谈，可停用主题")
        await db.delete(topic)
        await db.commit()
        return {"status": "ok", "message": "主题已删除"}


# ---------------------------------------------------------------------------
# Knowledge Base Management & Storage
# ---------------------------------------------------------------------------

TEMPLATE_PATH = Path(__file__).resolve().parent / "resources" / "knowledge_base_template.zip"
KB_STORAGE_DIR = Path(os.getenv("DATA_DIR", "data")) / "knowledge_bases"


def _get_knowledge_catalog():
    try:
        from . import main as main_module
        return getattr(main_module.app.state, "knowledge_catalog", None)
    except Exception:
        return None


def _register_custom_kb_in_catalog(kb_id: str, file_path: str):
    catalog = _get_knowledge_catalog()
    if catalog is not None and hasattr(catalog, "register_custom_kb"):
        try:
            catalog.register_custom_kb(kb_id, file_path)
        except Exception:
            pass


def _unregister_kb_in_catalog(kb_id: str):
    catalog = _get_knowledge_catalog()
    if catalog is not None and hasattr(catalog, "unregister_by_id"):
        try:
            catalog.unregister_by_id(kb_id)
        except Exception:
            pass


async def get_admin_llm_config(admin_id: str) -> dict[str, str] | None:
    """Resolve usable LLM API configuration for an admin following quota isolation rules.

    Personal llm_api_key takes precedence; otherwise falls back to environment defaults
    only for super_admin or admins with allocated_system_keys=True. Returns None if unavailable.
    """
    if not admin_id:
        return None
    async with Session() as db:
        admin_row = await db.get(Admin, admin_id)
    if not admin_row:
        return None

    default_base_url = os.getenv("LLM_BASE_URL", "https://api.deepseek.com").strip()
    default_llm_key = (os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY", "")).strip()
    default_model = os.getenv("LLM_MODEL", os.getenv("DEEPSEEK_MODEL", "deepseek-flash")).strip()

    personal_key = (admin_row.llm_api_key or "").strip()
    if personal_key:
        base_url = (admin_row.llm_base_url or "").strip() or default_base_url
        model = (admin_row.llm_model or "").strip() or default_model
        if base_url and model:
            return {
                "llm_api_key": personal_key,
                "llm_base_url": base_url,
                "llm_model": model,
                "source": "personal",
            }
        return None

    can_use_system = (admin_row.role == "super_admin" or bool(admin_row.allocated_system_keys))
    if can_use_system and default_llm_key:
        base_url = (admin_row.llm_base_url or "").strip() or default_base_url
        model = (admin_row.llm_model or "").strip() or default_model
        if base_url and model:
            return {
                "llm_api_key": default_llm_key,
                "llm_base_url": base_url,
                "llm_model": model,
                "source": "system",
            }
    return None


@admin_router.get("/knowledge-bases/template")
async def download_kb_template():
    """Download the official domain knowledge base zip template with complete structure & AGENTS.md."""
    if not TEMPLATE_PATH.exists():
        from .resources.build_template import build_template_zip
        build_template_zip(TEMPLATE_PATH)
    return FileResponse(
        path=str(TEMPLATE_PATH),
        filename="knowledge_base_template.zip",
        media_type="application/zip",
    )


@admin_router.post("/knowledge-bases/parse-preview")
async def parse_knowledge_base_preview(
    file: UploadFile = File(...),
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    """Parse an uploaded knowledge base ZIP and return extracted metadata & interview_guide preview."""
    filename = (file.filename or "").lower()
    if not filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="只支持上传 .zip 格式的知识库压缩包")

    content = await file.read()
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="上传的文件内容为空")

    from .kb_parser import parse_kb_zip_with_fallback

    llm_cfg = await get_admin_llm_config(current_admin["admin_id"])
    try:
        return await asyncio.to_thread(
            parse_kb_zip_with_fallback,
            content,
            filename=file.filename or "",
            llm_config=llm_cfg,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@admin_router.post("/knowledge-bases/upload")
async def upload_knowledge_base(
    file: UploadFile = File(...),
    name: str = Form(""),
    description: str = Form(""),
    domain: str = Form(""),
    interview_guide: str = Form(""),
    suggested_topic_title: str = Form(""),
    is_shared: bool = Form(False),
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    filename = (file.filename or "").lower()
    if not filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="只支持上传 .zip 格式的知识库压缩包")

    content = await file.read()
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="上传的文件内容为空")

    # Anti path-traversal validation
    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="无法解析的 zip 压缩文件")

    kb_id = f"kb_{uid()[:12]}"
    target_dir = KB_STORAGE_DIR / kb_id
    target_dir_abs = target_dir.resolve()

    for member in zf.infolist():
        member_name = member.filename
        if os.path.isabs(member_name) or member_name.startswith(("/", "\\")) or ".." in Path(member_name.replace("\\", "/")).parts:
            zf.close()
            raise HTTPException(status_code=400, detail=f"压缩包内包含非法路径: {member_name}")
        dest_path = (target_dir / member_name).resolve()
        if not str(dest_path).startswith(str(target_dir_abs)):
            zf.close()
            raise HTTPException(status_code=400, detail=f"检测到路径穿越尝试: {member_name}")

    name = name.strip()
    description = description.strip()
    domain = domain.strip()
    interview_guide = interview_guide.strip()
    suggested_topic_title = suggested_topic_title.strip()

    from .kb_parser import (
        parse_kb_zip_deterministic,
        parse_kb_zip_with_fallback,
        resolve_extracted_root,
    )

    try:
        if not name or (not description and not interview_guide):
            llm_cfg = await get_admin_llm_config(current_admin["admin_id"])
            parsed = await asyncio.to_thread(
                parse_kb_zip_with_fallback,
                content,
                filename=file.filename or "",
                llm_config=llm_cfg,
            )
            name = name or (parsed.get("name") or "").strip()
            description = description or (parsed.get("description") or "").strip()
            domain = domain or (parsed.get("domain") or "").strip()
            interview_guide = interview_guide or (parsed.get("interview_guide") or "").strip()
            suggested_topic_title = suggested_topic_title or (parsed.get("suggested_topic_title") or "").strip()
        elif not domain or not interview_guide or not suggested_topic_title:
            det = await asyncio.to_thread(
                parse_kb_zip_deterministic,
                content,
                filename=file.filename or "",
            )
            domain = domain or (det.get("domain") or "").strip()
            interview_guide = interview_guide or (det.get("interview_guide") or "").strip()
            suggested_topic_title = suggested_topic_title or (det.get("suggested_topic_title") or "").strip()
    except ValueError as exc:
        zf.close()
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not name:
        zf.close()
        raise HTTPException(status_code=400, detail="知识库名称不能为空")

    target_dir.mkdir(parents=True, exist_ok=True)
    zip_save_path = KB_STORAGE_DIR / f"{kb_id}.zip"
    zip_save_path.parent.mkdir(parents=True, exist_ok=True)
    zip_save_path.write_bytes(content)

    try:
        for member in zf.infolist():
            norm_parts = Path(member.filename.replace("\\", "/")).parts
            if norm_parts and norm_parts[0] == "__MACOSX":
                continue
            dest_path = (target_dir / member.filename).resolve()
            if member.is_dir():
                dest_path.mkdir(parents=True, exist_ok=True)
            else:
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member) as source, open(dest_path, "wb") as target:
                    shutil.copyfileobj(source, target)
    finally:
        zf.close()

    # Keep knowledge/interview_guide.md in sync with database
    if interview_guide:
        eff_root = resolve_extracted_root(target_dir_abs)
        guide_file = eff_root / "knowledge" / "interview_guide.md"
        guide_file.parent.mkdir(parents=True, exist_ok=True)
        guide_file.write_text(interview_guide, encoding="utf-8")

    async with Session() as db:
        kb = KnowledgeBase(
            id=kb_id,
            name=name,
            domain=domain,
            description=description,
            interview_guide=interview_guide,
            suggested_topic_title=suggested_topic_title,
            owner_id=current_admin["admin_id"],
            is_shared=is_shared,
            file_path=str(target_dir_abs),
            created_at=utc(),
            updated_at=utc(),
        )
        db.add(kb)
        await db.commit()
        _register_custom_kb_in_catalog(kb_id, str(target_dir_abs))
        return kb.to_dict(current_admin_id=current_admin["admin_id"])


@admin_router.put("/knowledge-bases/{kb_id}")
async def update_knowledge_base(
    kb_id: str,
    req: KnowledgeBaseUpdateRequest,
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    from .account_resources import pin_package, resource_transaction
    from .main import Interview

    is_super = current_admin.get("role") == "super_admin"
    async with resource_transaction() as db:
        kb = await db.get(KnowledgeBase, kb_id)
        if not kb:
            raise HTTPException(status_code=404, detail="未找到该知识库")

        if kb.owner_id == "system":
            if not is_super:
                raise HTTPException(status_code=403, detail="仅超级管理员可编辑系统内置知识库")
            if kb.id == "none":
                raise HTTPException(status_code=400, detail="「无知识库」为系统保留选项，不可修改")
            if req.is_shared is False:
                raise HTTPException(status_code=400, detail="系统内置知识库必须保持全局共享")
        else:
            if kb.owner_id != current_admin["admin_id"] and not is_super:
                raise HTTPException(status_code=403, detail="只能编辑自己创建的知识库")

        if req.name is not None:
            new_name = req.name.strip()
            if not new_name:
                raise HTTPException(status_code=400, detail="知识库名称不能为空")
            kb.name = new_name
        if req.description is not None:
            kb.description = req.description.strip()
        if req.domain is not None:
            kb.domain = req.domain.strip()
        if req.interview_guide is not None:
            kb.interview_guide = req.interview_guide.strip()
        if req.suggested_topic_title is not None:
            kb.suggested_topic_title = req.suggested_topic_title.strip()
        if req.is_shared is not None and kb.owner_id != "system":
            kb.is_shared = req.is_shared

        package = Path(kb.file_path) if kb.owner_id != "system" and kb.file_path else None
        sync_guide = req.interview_guide is not None and package is not None and package.is_dir()
        if sync_guide:
            interviews = await db.scalars(select(Interview).where(
                Interview.study["knowledge_binding"]["file_path"].as_string() == kb.file_path,
            ))
            for interview in interviews:
                study = dict(interview.study)
                binding = dict(study["knowledge_binding"])
                binding["file_path"] = await pin_package(db, binding, kb.id)
                study["knowledge_binding"] = binding
                interview.study = study
        kb.updated_at = utc()
        await db.commit()
        db.info.pop("copied_packages", None)
        if sync_guide:
            from .kb_parser import resolve_extracted_root

            guide_file = resolve_extracted_root(package) / "knowledge" / "interview_guide.md"
            guide_file.parent.mkdir(parents=True, exist_ok=True)
            guide_file.write_text(kb.interview_guide, encoding="utf-8")
            _register_custom_kb_in_catalog(kb.id, str(package))
        return kb.to_dict(current_admin_id=current_admin["admin_id"])


@admin_router.get("/knowledge-bases")
async def list_available_knowledge_bases(current_admin: dict[str, str] = Depends(get_current_admin)):
    async with Session() as db:
        # 私有库只有本账号才能访问：(is_shared == True) 或 (owner_id == current_admin["admin_id"])
        stmt = select(KnowledgeBase).where(
            or_(
                KnowledgeBase.is_shared == True,
                KnowledgeBase.owner_id == current_admin["admin_id"],
            )
        ).order_by(KnowledgeBase.created_at.asc())
        rows = (await db.scalars(stmt)).all()
        return {
            "items": [r.to_dict(current_admin_id=current_admin["admin_id"]) for r in rows]
        }


@admin_router.delete("/knowledge-bases/{kb_id}")
async def delete_knowledge_base(kb_id: str, current_admin: dict[str, str] = Depends(get_current_admin)):
    from .account_resources import resource_transaction
    from .main import Interview

    async with resource_transaction() as db:
        kb = await db.get(KnowledgeBase, kb_id)
        if not kb:
            raise HTTPException(status_code=404, detail="未找到该知识库")

        if kb.owner_id == "system":
            raise HTTPException(status_code=403, detail="系统内置知识库不可删除")

        if kb.owner_id != current_admin["admin_id"] and current_admin.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="只能删除自己创建的知识库")
        if await db.scalar(select(Interview.id).where(or_(
            Interview.study["topic_kb_id"].as_string() == kb_id,
            Interview.study["knowledge_binding"]["admin_kb_id"].as_string() == kb_id,
        )).limit(1)):
            raise HTTPException(409, "该知识库仍有关联访谈")

        await db.execute(
            update(InterviewTopic)
            .where(InterviewTopic.knowledge_base_id == kb_id)
            .values(knowledge_base_id="none", updated_at=utc())
        )
        await db.delete(kb)
        await db.commit()

        _unregister_kb_in_catalog(kb_id)

        try:
            if kb.file_path and os.path.exists(kb.file_path):
                shutil.rmtree(kb.file_path, ignore_errors=True)
            shutil.rmtree(KB_STORAGE_DIR / "versions" / kb_id, ignore_errors=True)
            zip_file = KB_STORAGE_DIR / f"{kb_id}.zip"
            if zip_file.exists():
                zip_file.unlink(missing_ok=True)
        except Exception:
            pass

        return {"status": "ok", "message": "知识库已删除"}


# ---------------------------------------------------------------------------
# Admin API Configuration & Quota Isolation
# ---------------------------------------------------------------------------

@admin_router.get("/settings/api-config")
async def get_admin_api_config(current_admin: dict[str, str] = Depends(get_current_admin)):
    async with Session() as db:
        admin_row = await db.get(Admin, current_admin["admin_id"])
        if not admin_row:
            raise HTTPException(status_code=404, detail="未找到管理员账号")

        default_llm_key = (os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY", "")).strip()
        default_dashscope_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
        default_base_url = os.getenv("LLM_BASE_URL", "https://api.deepseek.com").strip()
        default_model = os.getenv("LLM_MODEL", os.getenv("DEEPSEEK_MODEL", "deepseek-flash")).strip()
        default_voice = os.getenv("DASHSCOPE_TTS_VOICE", "").strip()

        is_super = (current_admin.get("role") == "super_admin")
        is_allocated = bool(admin_row.allocated_system_keys)
        is_using_personal_llm = bool(admin_row.llm_api_key)
        is_using_personal_dashscope = bool(admin_row.dashscope_api_key)
        can_use_system = is_super or is_allocated
        is_using_system_llm = (not is_using_personal_llm) and can_use_system and bool(default_llm_key)
        is_using_system_dashscope = (not is_using_personal_dashscope) and can_use_system and bool(default_dashscope_key)
        has_effective_llm = is_using_personal_llm or is_using_system_llm
        has_effective_dashscope = is_using_personal_dashscope or is_using_system_dashscope
        llm_status = "personal" if is_using_personal_llm else ("system" if is_using_system_llm else "none")
        dashscope_status = "personal" if is_using_personal_dashscope else ("system" if is_using_system_dashscope else "none")

        # Never expose any characters of platform/system API keys (even masked) to admin config pages.
        personal_llm_masked = mask_api_key(admin_row.llm_api_key) if is_using_personal_llm else ""
        personal_ds_masked = mask_api_key(admin_row.dashscope_api_key) if is_using_personal_dashscope else ""

        res = {
            "can_view_defaults": is_super,
            "allocated_system_keys": is_allocated,
            "is_super": is_super,
            "is_allocated": is_allocated,
            "can_use_system": can_use_system,
            "is_using_personal_llm": is_using_personal_llm,
            "is_using_personal_dashscope": is_using_personal_dashscope,
            "is_using_system_llm": is_using_system_llm,
            "is_using_system_dashscope": is_using_system_dashscope,
            "has_effective_llm": has_effective_llm,
            "has_effective_dashscope": has_effective_dashscope,
            "llm_status": llm_status,
            "dashscope_status": dashscope_status,
            "llm_base_url": admin_row.llm_base_url or (default_base_url if can_use_system else ""),
            "llm_model": admin_row.llm_model or (default_model if can_use_system else ""),
            "ai_voice": admin_row.ai_voice or (default_voice if can_use_system else ""),
            "voice_id": admin_row.ai_voice or (default_voice if can_use_system else ""),
            # Only return masked personal key; platform/system keys are never exposed
            "llm_api_key": personal_llm_masked,
            "llm_api_key_is_custom": is_using_personal_llm,
            "llm_api_key_has_default": bool(default_llm_key),
            "has_llm_key": has_effective_llm,
            "dashscope_api_key": personal_ds_masked,
            "dashscope_api_key_is_custom": is_using_personal_dashscope,
            "dashscope_api_key_has_default": bool(default_dashscope_key),
            "has_dashscope_key": has_effective_dashscope,
            # UI status flags
            "has_system_llm_key": bool(default_llm_key),
            "has_system_dashscope_key": bool(default_dashscope_key),
            "masked_llm_key": personal_llm_masked,
            "masked_dashscope_key": personal_ds_masked,
            # Defaults info (omit platform key prefixes/suffixes for security)
            "defaults": {
                "llm_base_url": default_base_url,
                "llm_model": default_model,
                "ai_voice": default_voice,
                "voice_id": default_voice,
                "has_default_llm_key": bool(default_llm_key),
                "has_default_dashscope_key": bool(default_dashscope_key),
                "llm_api_key_preview": "",
                "dashscope_api_key_preview": "",
            }
        }
        return res


@admin_router.put("/settings/api-config")
async def update_admin_api_config(
    req: AdminApiConfigRequest,
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    async with Session() as db:
        admin_row = await db.get(Admin, current_admin["admin_id"])
        if not admin_row:
            raise HTTPException(status_code=404, detail="未找到管理员账号")

        if req.llm_base_url is not None:
            admin_row.llm_base_url = req.llm_base_url.strip()
        if req.llm_model is not None:
            admin_row.llm_model = req.llm_model.strip()
        voice_val = req.ai_voice if req.ai_voice is not None else req.voice_id
        if voice_val is not None:
            admin_row.ai_voice = voice_val.strip()

        if req.llm_api_key is not None:
            val = req.llm_api_key.strip()
            if "*" not in val and "..." not in val:
                admin_row.llm_api_key = val

        if req.dashscope_api_key is not None:
            val = req.dashscope_api_key.strip()
            if "*" not in val and "..." not in val:
                admin_row.dashscope_api_key = val

        if bool((admin_row.llm_api_key or "").strip()) != bool((admin_row.dashscope_api_key or "").strip()):
            raise HTTPException(
                status_code=422,
                detail="自备 API 时必须同时提供语言模型和语音模型 API Key，不能只提供一种",
            )

        admin_row.updated_at = utc()
        await db.commit()
        return {"status": "ok", "message": "API 配置已更新"}


@admin_router.post("/llm/models")
async def query_llm_models(
    req: LLMModelsQueryRequest,
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    async with Session() as db:
        admin_row = await db.get(Admin, current_admin["admin_id"])
        if not admin_row:
            raise HTTPException(status_code=404, detail="未找到管理员账号")

    default_llm_key = (os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY", "")).strip()
    default_base_url = os.getenv("LLM_BASE_URL", "https://api.deepseek.com").strip()

    base_url = (req.base_url or "").strip() or admin_row.llm_base_url.strip() or default_base_url
    if req.api_key is not None and not req.api_key.strip():
        raise HTTPException(status_code=400, detail="未配置有效 API Key，请先输入 API Key")
    key = (req.api_key or "").strip()
    if not key or "..." in key or "*" in key:
        key = admin_row.llm_api_key.strip()
        if not key and (admin_row.role == "super_admin" or admin_row.allocated_system_keys):
            key = default_llm_key

    if not key:
        raise HTTPException(status_code=400, detail="未配置有效 API Key，请先输入 API Key")

    import urllib.request, json
    candidates = [f"{base_url.rstrip('/')}/models", f"{base_url.rstrip('/')}/v1/models"]
    last_err = None
    for target_url in candidates:
        try:
            http_req = urllib.request.Request(
                target_url,
                headers={"Authorization": f"Bearer {key}", "User-Agent": "Antigravity/1.0"}
            )
            with urllib.request.urlopen(http_req, timeout=8) as resp:
                raw = resp.read().decode("utf-8")
                data = json.loads(raw)
                models_list = [m["id"] for m in data.get("data", []) if isinstance(m, dict) and "id" in m]
                if not models_list and isinstance(data, list):
                    models_list = [m["id"] for m in data if isinstance(m, dict) and "id" in m]
                return {"status": "ok", "models": sorted(models_list), "endpoint": target_url}
        except urllib.error.HTTPError as e:
            last_err = f"HTTP {e.code}: {e.reason}"
            if e.code == 404:
                continue
            raise HTTPException(status_code=400, detail=f"请求模型接口失败: {last_err}")
        except Exception as e:
            last_err = str(e)
            break
    raise HTTPException(status_code=400, detail=f"无法获取可用模型列表: {last_err}")


@admin_router.post("/voice/preview")
async def preview_voice(
    req: VoicePreviewRequest,
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    async with Session() as db:
        admin_row = await db.get(Admin, current_admin["admin_id"])
        if not admin_row:
            raise HTTPException(status_code=404, detail="未找到管理员账号")

    default_dashscope_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    if req.dashscope_api_key is not None and not req.dashscope_api_key.strip():
        raise HTTPException(status_code=400, detail="未配置有效百炼 API Key，无法试听")
    key = (req.dashscope_api_key or "").strip()
    if not key or "..." in key or "*" in key:
        key = admin_row.dashscope_api_key.strip()
        if not key and (admin_row.role == "super_admin" or admin_row.allocated_system_keys):
            key = default_dashscope_key

    if not key:
        raise HTTPException(status_code=400, detail="未配置有效百炼 API Key，无法试听")

    workspace_id = os.getenv("DASHSCOPE_WORKSPACE_ID", "").strip()
    tts_model = (req.tts_model or "").strip() or os.getenv("DASHSCOPE_TTS_MODEL", "cosyvoice-v3.5-flash").strip()
    voice = req.voice.strip()

    import aiohttp, uuid, base64
    url = f"wss://{workspace_id}.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference" if workspace_id else "wss://dashscope.aliyuncs.com/api-ws/v1/inference"
    task_id = str(uuid.uuid4())
    payload = {
        "task_group": "audio", "task": "tts", "function": "SpeechSynthesizer",
        "model": tts_model, "input": {},
        "parameters": {"text_type": "PlainText", "voice": voice, "format": "wav", "sample_rate": 24000}
    }
    audio_chunks = []
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
            async with session.ws_connect(url, headers={"Authorization": f"Bearer {key}"}) as ws:
                await ws.send_json({"header": {"action": "run-task", "task_id": task_id, "streaming": "duplex"}, "payload": payload})
                init_msg = await ws.receive_json()
                event = init_msg.get("header", {}).get("event")
                if event != "task-started":
                    err_desc = init_msg.get("header", {}).get("error_message") or init_msg.get("payload", {}).get("message") or str(init_msg)
                    raise HTTPException(status_code=400, detail=f"百炼音色服务启动失败: {err_desc}")
                
                await ws.send_json({"header": {"action": "continue-task", "task_id": task_id, "streaming": "duplex"}, "payload": {"input": {"text": req.text}}})
                await ws.send_json({"header": {"action": "finish-task", "task_id": task_id, "streaming": "duplex"}, "payload": {"input": {}}})
                while True:
                    msg = await ws.receive()
                    if msg.type == aiohttp.WSMsgType.BINARY:
                        audio_chunks.append(msg.data)
                    elif msg.type == aiohttp.WSMsgType.TEXT:
                        data = msg.json()
                        ev = data.get("header", {}).get("event")
                        if ev == "task-finished":
                            break
                        elif ev == "task-failed":
                            err_desc = data.get("header", {}).get("error_message") or data.get("payload", {}).get("message") or "合成失败"
                            raise HTTPException(status_code=400, detail=f"音色试听合成失败: {err_desc}")
                    elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                        break
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"试听连接百炼失败: {e}")

    if not audio_chunks:
        raise HTTPException(status_code=400, detail="未收到音频数据，请检查音色代号与 Key 是否正确")

    wav_bytes = b"".join(audio_chunks)
    b64_audio = base64.b64encode(wav_bytes).decode("ascii")
    return {"status": "ok", "audio_base64": b64_audio, "format": "wav"}


@admin_router.post("/voice/voices")
async def list_dashscope_voices(
    req: VoiceListRequest | None = None,
    current_admin: dict[str, str] = Depends(get_current_admin),
):
    if req is None:
        req = VoiceListRequest()

    async with Session() as db:
        admin_row = await db.get(Admin, current_admin["admin_id"])
        if not admin_row:
            raise HTTPException(status_code=404, detail="未找到管理员账号")

    default_dashscope_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    key = (req.dashscope_api_key or "").strip()
    if not key or "..." in key or "*" in key:
        key = (admin_row.dashscope_api_key or "").strip()
        if not key and (admin_row.role == "super_admin" or admin_row.allocated_system_keys):
            key = default_dashscope_key

    system_voices = [
        {"id": "cosyvoice-v3.5-flash-vd-bailian-00c6be813c0c42a9816d734b5a2e97ff", "name": "知性女声 (推荐)", "type": "system"},
    ]
    voices = list(system_voices)

    default_voice = os.getenv("DASHSCOPE_TTS_VOICE", "").strip()
    if default_voice and default_voice not in [v["id"] for v in voices]:
        voices.append({"id": default_voice, "name": f"默认配置音色 ({default_voice[:18]}...)", "type": "system"})

    if key:
        try:
            workspace_id = os.getenv("DASHSCOPE_WORKSPACE_ID", "").strip()
            url = f"https://{workspace_id}.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/customization" if workspace_id else "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization"
            headers = {
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            }

            def do_query(action_name: str):
                payload = json.dumps({"model": "voice-enrollment", "input": {"action": action_name}}).encode("utf-8")
                req_obj = urllib.request.Request(url, data=payload, headers=headers, method="POST")
                with urllib.request.urlopen(req_obj, timeout=5) as resp:
                    if resp.status == 200:
                        return json.loads(resp.read().decode("utf-8"))
                    return None

            # Model Studio supports "list_voice", with fallback to "list_voices"
            data = await asyncio.to_thread(do_query, "list_voice")
            if not data:
                data = await asyncio.to_thread(do_query, "list_voices")
            if data:
                custom_list = data.get("output", {}).get("voices") or data.get("voices") or []
                for v in custom_list:
                    vid = v.get("voice_id") or v.get("id") or v.get("target_model")
                    vname = v.get("name") or v.get("voice_name") or vid
                    if vid and vid not in [x["id"] for x in voices]:
                        voices.append({"id": vid, "name": f"{vname} (复刻音色)", "type": "custom"})
        except Exception:
            pass

    return {"status": "ok", "voices": voices}


async def get_effective_api_config(
    *,
    admin_id: str | None = None,
    participant_id: str | None = None,
    session_id: str | None = None,
) -> dict[str, str]:
    """Resolve effective LLM & Voice API configuration with fallback hierarchy:
    session -> participant -> admin config -> system env defaults (only if super_admin or allocated).
    """
    target_admin_id = admin_id

    async with Session() as db:
        if not target_admin_id and session_id:
            from .main import Interview
            interview = await db.get(Interview, session_id)
            if interview and interview.study:
                participant_id = interview.study.get("participant_id")

        if not target_admin_id and participant_id:
            p = await db.get(Participant, participant_id)
            if p:
                target_admin_id = p.admin_id

        admin_row = None
        if target_admin_id:
            admin_row = await db.get(Admin, target_admin_id)

    default_base_url = os.getenv("LLM_BASE_URL", "https://api.deepseek.com").strip()
    default_llm_key = (os.getenv("LLM_API_KEY") or os.getenv("DEEPSEEK_API_KEY", "")).strip()
    default_model = os.getenv("LLM_MODEL", os.getenv("DEEPSEEK_MODEL", "deepseek-flash")).strip()
    default_dashscope_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    default_voice = os.getenv("DASHSCOPE_TTS_VOICE", "").strip()

    if not admin_row:
        return {
            "llm_base_url": "",
            "llm_api_key": "",
            "llm_model": "",
            "dashscope_api_key": "",
            "ai_voice": "",
            "source": "unconfigured",
        }

    can_use_default = (admin_row.role == "super_admin" or admin_row.allocated_system_keys)

    eff_base_url = admin_row.llm_base_url.strip() if admin_row.llm_base_url else (default_base_url if can_use_default else "")
    eff_llm_key = admin_row.llm_api_key.strip() if admin_row.llm_api_key else (default_llm_key if can_use_default else "")
    eff_model = admin_row.llm_model.strip() if admin_row.llm_model else (default_model if can_use_default else "")
    eff_dashscope_key = admin_row.dashscope_api_key.strip() if admin_row.dashscope_api_key else (default_dashscope_key if can_use_default else "")
    eff_voice = admin_row.ai_voice.strip() if admin_row.ai_voice else (default_voice if can_use_default else "")

    return {
        "llm_base_url": eff_base_url,
        "llm_api_key": eff_llm_key,
        "llm_model": eff_model,
        "dashscope_api_key": eff_dashscope_key,
        "ai_voice": eff_voice,
        "admin_id": admin_row.id,
        "source": "admin_bound" if (admin_row.llm_api_key or admin_row.dashscope_api_key) else ("allocated_default" if can_use_default else "unconfigured"),
    }


# ---------------------------------------------------------------------------
# Theme Palette Configuration Endpoint (Admin update)
# ---------------------------------------------------------------------------

@admin_router.put("/theme")
async def update_theme(req: ThemeUpdateRequest, current_admin: dict[str, str] = Depends(get_current_admin)):
    preset = None
    if req.preset_id:
        preset = next((p for p in THEME_PRESETS if p["id"] == req.preset_id), None)

    primary = preset["primary"] if preset else (req.primary or "#1e594a")
    name = preset["name"] if preset else (req.name or "自定义主题色")
    preset_id = preset["id"] if preset else (req.preset_id or "custom")

    try:
        palette = derive_palette(primary)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    theme_data = {
        "id": preset_id,
        "name": name,
        "primary": primary,
        "palette": palette,
    }

    async with Session() as db:
        # Update current admin's bound theme
        admin_row = await db.get(Admin, current_admin["admin_id"])
        if admin_row:
            admin_row.theme_primary = primary
            admin_row.updated_at = utc()

        settings = await db.get(Settings, "system_theme")
        if not settings:
            settings = Settings(key="system_theme", value=theme_data)
            db.add(settings)
        else:
            settings.value = theme_data
        await db.commit()

    return {"status": "ok", "theme": theme_data}


# ---------------------------------------------------------------------------
# Public Endpoints (Verification & Theme)
# ---------------------------------------------------------------------------

public_router = APIRouter(prefix="/api", tags=["public"])


@public_router.get("/theme")
async def get_system_theme():
    """Public theme endpoint loaded by both admin and participant interfaces."""
    async with Session() as db:
        settings = await db.get(Settings, "system_theme")
        if settings and settings.value:
            current = settings.value
            if "palette" not in current or not current["palette"]:
                current["palette"] = derive_palette(current.get("primary", "#1e594a"))
            return {
                "current": current,
                "presets": THEME_PRESETS,
            }

    # Default fallback to teal
    default_theme = {
        "id": "teal",
        "name": "水鸭青 (默认)",
        "primary": "#1e594a",
        "palette": derive_palette("#1e594a"),
    }
    return {
        "current": default_theme,
        "presets": THEME_PRESETS,
    }


@public_router.get("/participants/verify/{code}")
async def verify_participant_code(code: str):
    from .account_resources import DEFAULT_TOPICS, participant_topics

    code = code.strip()
    if not code:
        raise HTTPException(status_code=400, detail="受访者编号不能为空")

    async with Session() as db:
        p = await db.get(Participant, code)
        if not p:
            # Fallback for default test ID during local testing
            if code.upper() == "P008" or code.startswith("TEST"):
                all_topics = list(DEFAULT_TOPICS)
                return {
                    "valid": True,
                    "participant_id": code,
                    "participant_info": {
                        "name": "测试受访者",
                        "organization": "测试实验室",
                        "title": "体验工程师",
                    },
                    "admin_info": {
                        "organization": "平台运行中心",
                        "name": "系统管理员",
                        "title": "自动化测试组",
                        "show_in_consent": True,
                        "theme_primary": "#1e594a",
                    },
                    "allowed_topic_mode": "all",
                    "allowed_topics": all_topics,
                    "default_topic": "",
                    "can_create_topic": True,
                    "administered_by": "平台运行中心 系统管理员 自动化测试组",
                    "status": "unused",
                }
            raise HTTPException(status_code=404, detail="未找到该受访者编号，请输入管理员发放的有效 8 位编号")

        if p.status == "active" and p.used_session_id:
            try:
                from .main import reconcile_active_participants, terminate_inactive_session
                if await terminate_inactive_session(p.used_session_id):
                    await db.refresh(p)
                if p.status == "active":
                    await reconcile_active_participants(db, participant_ids=[p.id])
            except Exception:
                pass

        # Fetch admin info
        admin_row = await db.get(Admin, p.admin_id)
        admin_theme = admin_row.theme_primary if (admin_row and admin_row.theme_primary) else "#1e594a"
        admin_palette = derive_palette(admin_theme)
        branding = (admin_row.consent_branding or {}) if admin_row else {}

        admin_info = {
            "name": admin_row.display_name if admin_row else "访谈管理团队",
            "organization": admin_row.organization if (admin_row and getattr(admin_row, "show_org_in_consent", True)) else "",
            "title": admin_row.title if (admin_row and getattr(admin_row, "show_title_in_consent", True)) else "",
            "contact": (admin_row.contact or "") if (admin_row and getattr(admin_row, "show_contact_in_consent", False)) else "",
            "show_in_consent": admin_row.show_in_consent if admin_row else True,
            "show_org_in_consent": getattr(admin_row, "show_org_in_consent", True) if admin_row else True,
            "show_title_in_consent": getattr(admin_row, "show_title_in_consent", True) if admin_row else True,
            "show_contact_in_consent": getattr(admin_row, "show_contact_in_consent", False) if admin_row else False,
            "theme_primary": admin_theme,
            "theme_palette": admin_palette,
            "avatar_image": branding.get("avatar_image") or None,
            "logo_watermark": branding.get("organization_logo") if branding.get("use_logo_watermark") else None,
        }
        admin_display = format_admin_display(admin_row, fallback="平台管理员")

        topics_to_show = list(await participant_topics(db, p))

        return {
            "valid": True,
            "participant_id": p.id,
            "participant_info": {
                "name": p.name,
                "organization": p.organization,
                "title": p.title,
            },
            "admin_info": admin_info,
            "allowed_topic_mode": p.allowed_topic_mode,
            "allowed_topics": topics_to_show,
            "default_topic": p.default_topic or "",
            "can_create_topic": p.can_create_topic,
            "administered_by": admin_display,
            "status": p.status,
            "used_session_id": p.used_session_id,
        }


# ---------------------------------------------------------------------------
# Database Initialization Seed Function
# ---------------------------------------------------------------------------

DEFAULT_VORTEX_INTERVIEW_GUIDE = """# 访谈指引：涡旋振荡器使用体验

本指引面向 AI 访谈员，用于在自然对话中把握核心背景维度与中立边界。

## 1. 优先自然了解的关键维度
- **机型/形态分类**：在自然对话前期，了解受访者平时使用的涡旋振荡器形态（如使用多种可顺带了解各自场景与差异）：
  - **迷你固定点动型**（如小蘑菇头 / 迷你掌上型）：体积小、单管按压即转、通常固定转速。
  - **标准台式调速型**（经典旋钮台式机）：底座较重、配点动/连续切换开关及转速旋钮，可更换不同振荡头。
  - **多管/微孔板型**：可同时放置多支离心管或酶标板/微孔板，支持批量混匀。
  - **数字/定时控速型**：带数显转速或定时功能，可按固定参数重复运行。
- **使用场景与操作流程**：常见样本与容器类型（EP 管、15/50mL 离心管、微孔板等）、混匀频率、单次处理量及上下游衔接环节。
- **操作体验与判断依据**：受访者如何判断混匀是否充分、如何调节转速/按压力度、桌面摆放及日常清洁维护习惯。

## 2. 自然探索与追问建议
- 从受访者最近一次真实实验操作或最常遇到的混匀任务切入，鼓励其按自身习惯自由描述。
- 如受访者主动表达记不清机型外观或希望参照图片辨认，再按需调用相应辅助组件。

## 3. 去预设诱导红线
- 严禁预设“抖动/移位”“噪音大”“按压手酸”“发热”等痛点，不得将领域知识库中的待验证假设作为既定事实向受访者提问。
- 仅在受访者自发提及相关现象或困扰后，再进行中立、开放的进一步了解。
"""


def _load_default_vortex_interview_guide() -> str:
    """Read default vortex interview_guide from 03 RetrievalClient or knowledge/interview_guide.md."""
    try:
        from domain_knowledge import RetrievalClient
        desc = RetrievalClient().describe() or {}
        guide = str(desc.get("interview_guide") or "").strip()
        if guide:
            return guide
    except Exception:
        pass
    try:
        guide_file = Path(__file__).resolve().parents[3] / "03_domain_knowledge" / "knowledge" / "interview_guide.md"
        if guide_file.is_file():
            text_val = guide_file.read_text(encoding="utf-8-sig").strip()
            if text_val:
                return text_val
    except Exception:
        pass
    return DEFAULT_VORTEX_INTERVIEW_GUIDE.strip()


async def init_admin_system():
    # 0. Ensure schema compatibility for dynamic columns (SQLite & PostgreSQL compatible)
    try:
        from .main import engine
        async with engine.begin() as conn:
            def _migrate_admin_tables(sync_conn):
                from sqlalchemy import inspect
                inspector = inspect(sync_conn)
                tables = set(inspector.get_table_names())
                if "admins" in tables:
                    cols = {c["name"] for c in inspector.get_columns("admins")}
                    for col_name in ["llm_base_url", "llm_api_key", "llm_model", "dashscope_api_key", "ai_voice", "contact"]:
                        if col_name not in cols:
                            sync_conn.execute(text(f"ALTER TABLE admins ADD COLUMN {col_name} VARCHAR DEFAULT ''"))
                    if "allocated_system_keys" not in cols:
                        sync_conn.execute(text("ALTER TABLE admins ADD COLUMN allocated_system_keys BOOLEAN DEFAULT FALSE"))
                    if "email" not in cols:
                        sync_conn.execute(text("ALTER TABLE admins ADD COLUMN email VARCHAR DEFAULT NULL"))
                    if "show_contact_in_consent" not in cols:
                        sync_conn.execute(text("ALTER TABLE admins ADD COLUMN show_contact_in_consent BOOLEAN DEFAULT FALSE"))
                    if "token_version" not in cols:
                        sync_conn.execute(text("ALTER TABLE admins ADD COLUMN token_version INTEGER DEFAULT 1"))
                    if "preferences" not in cols:
                        sync_conn.execute(text("ALTER TABLE admins ADD COLUMN preferences JSON DEFAULT NULL"))
                if "participants" in tables:
                    cols_p = {c["name"] for c in inspector.get_columns("participants")}
                    if "default_topic" not in cols_p:
                        sync_conn.execute(text("ALTER TABLE participants ADD COLUMN default_topic VARCHAR DEFAULT ''"))
                if "knowledge_bases" in tables:
                    cols_kb = {c["name"] for c in inspector.get_columns("knowledge_bases")}
                    if "domain" not in cols_kb:
                        sync_conn.execute(text("ALTER TABLE knowledge_bases ADD COLUMN domain VARCHAR DEFAULT ''"))
                    if "interview_guide" not in cols_kb:
                        sync_conn.execute(text("ALTER TABLE knowledge_bases ADD COLUMN interview_guide TEXT DEFAULT ''"))
                    if "suggested_topic_title" not in cols_kb:
                        sync_conn.execute(text("ALTER TABLE knowledge_bases ADD COLUMN suggested_topic_title VARCHAR DEFAULT ''"))
                if "interview_topics" in tables:
                    cols_topic = {c["name"] for c in inspector.get_columns("interview_topics")}
                    if "admin_id" not in cols_topic:
                        sync_conn.execute(text("ALTER TABLE interview_topics ADD COLUMN admin_id VARCHAR DEFAULT NULL"))
                    if "version" not in cols_topic:
                        sync_conn.execute(text("ALTER TABLE interview_topics ADD COLUMN version INTEGER DEFAULT 1"))
                    if "content_hash" not in cols_topic:
                        sync_conn.execute(text("ALTER TABLE interview_topics ADD COLUMN content_hash VARCHAR(64) DEFAULT ''"))
                    if "source_topic_version" not in cols_topic:
                        sync_conn.execute(text("ALTER TABLE interview_topics ADD COLUMN source_topic_version INTEGER DEFAULT NULL"))
                    if "source_content_hash" not in cols_topic:
                        sync_conn.execute(text("ALTER TABLE interview_topics ADD COLUMN source_content_hash VARCHAR(64) DEFAULT NULL"))
                    if "sync_group_id" not in cols_topic:
                        sync_conn.execute(text("ALTER TABLE interview_topics ADD COLUMN sync_group_id VARCHAR DEFAULT NULL"))
                    if "component_settings" not in cols_topic:
                        sync_conn.execute(text("ALTER TABLE interview_topics ADD COLUMN component_settings JSON DEFAULT NULL"))
                if "participant_transfers" in tables:
                    cols_tr = {c["name"] for c in inspector.get_columns("participant_transfers")}
                    if "topic_mode" not in cols_tr:
                        sync_conn.execute(text("ALTER TABLE participant_transfers ADD COLUMN topic_mode VARCHAR(20) DEFAULT 'copy'"))
            await conn.run_sync(_migrate_admin_tables)
    except Exception:
        pass

    async with Session() as db:

        # 1. Initialize default super admin if none exists
        admin_row = await db.scalar(select(Admin).order_by(Admin.created_at.asc()).limit(1))
        if not admin_row:
            default_pwd = os.getenv("SUPER_ADMIN_PASSWORD", "admin123456")
            super_admin = Admin(
                id=uid(),
                username="admin",
                password_hash=hash_password(default_pwd),
                display_name="系统超级管理员",
                organization="访谈研究中心",
                title="总协调员",
                role="super_admin",
                is_active=True,
                show_in_consent=True,
                allocated_system_keys=True,
                created_at=utc(),
                updated_at=utc(),
            )
            db.add(super_admin)
            await db.commit()
            admin_row = super_admin

        # Assign existing topics without admin_id to the first super_admin
        if admin_row:
            await db.execute(
                update(InterviewTopic)
                .where(InterviewTopic.admin_id == None)
                .values(admin_id=admin_row.id)
            )
            await db.commit()

        # 2. Initialize default topics if none exists
        topic_count = await db.scalar(select(InterviewTopic.id).limit(1))
        if not topic_count:
            default_topics = [
                InterviewTopic(
                    id=uid(),
                    title="涡旋振荡器使用体验",
                    description="了解实验室操作人员使用涡旋振荡器的真实流程、痛点与交互习惯",
                    knowledge_base_id="vortex",
                    admin_id=admin_row.id if admin_row else None,
                    is_active=True,
                    created_at=utc(),
                    updated_at=utc(),
                ),
                InterviewTopic(
                    id=uid(),
                    title="实验室设备使用体验",
                    description="探索实验室内常见基础设备的综合使用体验及工作流瓶颈",
                    knowledge_base_id="none",
                    admin_id=admin_row.id if admin_row else None,
                    is_active=True,
                    created_at=utc(),
                    updated_at=utc(),
                ),
            ]
            for t in default_topics:
                db.add(t)
            await db.commit()

        # 3. Initialize default theme if none exists
        theme_setting = await db.get(Settings, "system_theme")
        if not theme_setting:
            default_theme = {
                "id": "teal",
                "name": "水鸭青 (默认)",
                "primary": "#1e594a",
                "palette": derive_palette("#1e594a"),
            }
            db.add(Settings(key="system_theme", value=default_theme))
            await db.commit()

        # 4. Migrate legacy '03_vortex' kb if present
        legacy_kb = await db.get(KnowledgeBase, "03_vortex")
        if legacy_kb:
            vortex_kb = await db.get(KnowledgeBase, "vortex")
            if not vortex_kb:
                db.add(KnowledgeBase(
                    id="vortex",
                    name="涡旋振荡器领域知识库",
                    domain="涡旋振荡器",
                    description=legacy_kb.description,
                    interview_guide=_load_default_vortex_interview_guide(),
                    suggested_topic_title="涡旋振荡器使用体验",
                    owner_id="system",
                    is_shared=True,
                    file_path=legacy_kb.file_path,
                    created_at=legacy_kb.created_at,
                    updated_at=utc(),
                ))
            await db.execute(
                update(InterviewTopic)
                .where(InterviewTopic.knowledge_base_id == "03_vortex")
                .values(knowledge_base_id="vortex")
            )
            await db.delete(legacy_kb)
            await db.commit()

        # 5. Initialize built-in knowledge bases (vortex, builtin, none)
        vortex_default_guide = _load_default_vortex_interview_guide()
        default_kbs = [
            {
                "id": "vortex",
                "name": "涡旋振荡器领域知识库",
                "domain": "涡旋振荡器",
                "description": "包含设备结构、操作规范、故障假设及带来源的专业领域资料与图库",
                "interview_guide": vortex_default_guide,
                "suggested_topic_title": "涡旋振荡器使用体验",
                "owner_id": "system",
                "is_shared": True,
                "file_path": "domain_knowledge",
            },
            {
                "id": "builtin",
                "name": "平台通用设备知识库",
                "domain": "通用实验室设备",
                "description": "通用实验室与仪器操作背景知识",
                "interview_guide": "",
                "suggested_topic_title": "实验室设备使用体验",
                "owner_id": "system",
                "is_shared": True,
                "file_path": "",
            },
            {
                "id": "none",
                "name": "无知识库（纯开放自适应访谈）",
                "domain": "",
                "description": "不注入预设设备事实，适用于全新发现类或泛日常话题",
                "interview_guide": "",
                "suggested_topic_title": "",
                "owner_id": "system",
                "is_shared": True,
                "file_path": "",
            },
        ]
        for kb_def in default_kbs:
            existing = await db.get(KnowledgeBase, kb_def["id"])
            if not existing:
                db.add(KnowledgeBase(
                    id=kb_def["id"],
                    name=kb_def["name"],
                    domain=kb_def["domain"],
                    description=kb_def["description"],
                    interview_guide=kb_def["interview_guide"],
                    suggested_topic_title=kb_def["suggested_topic_title"],
                    owner_id=kb_def["owner_id"],
                    is_shared=kb_def["is_shared"],
                    file_path=kb_def["file_path"],
                    created_at=utc(),
                    updated_at=utc(),
                ))
            else:
                # Update existing name if it contains legacy '03' prefix
                if "03" in existing.name:
                    existing.name = kb_def["name"]
                # Backfill empty metadata without overwriting manual admin edits
                if kb_def["domain"] and not (existing.domain or "").strip():
                    existing.domain = kb_def["domain"]
                if kb_def["interview_guide"] and not (existing.interview_guide or "").strip():
                    existing.interview_guide = kb_def["interview_guide"]
                if kb_def["suggested_topic_title"] and not (existing.suggested_topic_title or "").strip():
                    existing.suggested_topic_title = kb_def["suggested_topic_title"]
        await db.commit()

        # 6. Best-effort pre-registration of custom uploaded KBs in knowledge_catalog
        try:
            custom_kbs = (await db.scalars(
                select(KnowledgeBase).where(KnowledgeBase.owner_id != "system")
            )).all()
            for kb in custom_kbs:
                if kb.file_path and os.path.isdir(kb.file_path):
                    _register_custom_kb_in_catalog(kb.id, kb.file_path)
        except Exception:
            pass
