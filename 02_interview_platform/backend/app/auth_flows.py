"""Registration, password reset, and pre-authentication LLM/Voice catalog endpoints."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
import smtplib
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Integer, String, func, or_, select, update
from sqlalchemy.orm import Mapped, mapped_column

from .admin import (
    Admin,
    ConsentBrandingUpdate,
    derive_palette,
    generate_admin_token,
    hash_password,
    normalize_consent_image,
)
from .main import Base, Session, uid, utc
from .topic_report_store import NO_STORE

logger = logging.getLogger(__name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CODE_EXPIRES_SECONDS = 600
CODE_RETRY_AFTER_SECONDS = 60
CODE_MAX_ATTEMPTS = 5
RESET_TOKEN_EXPIRES_SECONDS = 300
REGISTER_TOKEN_EXPIRES_SECONDS = 600
DEFAULT_BETA_REGISTER_LIMIT = 15
BETA_FULL_MESSAGE = "内测阶段自助注册已结束，敬请等候正式上线。您可以联系 support@example.com 获取内测账号。"

# Optional injectable async email sender for tests: (to_email, purpose, code) -> None
_EMAIL_SENDER: Callable[[str, str, str], Awaitable[None]] | None = None


def set_email_sender(sender: Callable[[str, str, str], Awaitable[None]] | None) -> None:
    global _EMAIL_SENDER
    _EMAIL_SENDER = sender


class VerificationChallenge(Base):
    __tablename__ = "verification_challenges"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    purpose: Mapped[str] = mapped_column(String(32), index=True, nullable=False)  # "register" | "password_reset"
    email: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    admin_id: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=CODE_MAX_ATTEMPTS)
    expires_at: Mapped[str] = mapped_column(String, nullable=False)
    consumed_at: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    client_ip: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[str] = mapped_column(String, default=utc)


class AuthActionToken(Base):
    __tablename__ = "auth_action_tokens"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    purpose: Mapped[str] = mapped_column(String(32), index=True, nullable=False)  # "register" | "password_reset"
    email: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    admin_id: Mapped[str | None] = mapped_column(String, index=True, nullable=True, default=None)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    expires_at: Mapped[str] = mapped_column(String, nullable=False)
    consumed_at: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    created_at: Mapped[str] = mapped_column(String, default=utc)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _iso_after(seconds: int) -> str:
    return (_now_utc() + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _error_response(status_code: int, code: str, detail: str, **extra: Any) -> JSONResponse:
    body: dict[str, Any] = {"code": code, "detail": detail, **extra}
    return JSONResponse(body, status_code=status_code, headers=NO_STORE)


def _normalize_email(raw: str) -> str | None:
    email = (raw or "").strip().lower()
    if not email or len(email) > 254 or not EMAIL_RE.match(email):
        return None
    return email


def _validate_password_strength(password: str) -> bool:
    if not isinstance(password, str) or len(password) < 8 or len(password) > 128:
        return False
    has_alpha = any("a" <= ch.lower() <= "z" for ch in password)
    has_digit = any(ch.isdigit() for ch in password)
    return has_alpha and has_digit


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    if forwarded:
        return forwarded[:64]
    return (request.client.host if request.client else "")[:64]


def _render_verification_email_html(purpose: str, code: str) -> str | None:
    app_dir = Path(__file__).resolve().parent
    candidates = [
    ]
    template = None
    for path in candidates:
        if path.is_file():
            template = path.read_text(encoding="utf-8")
            break
    if not template:
        return None
    html = template.replace("{{code}}", code)
    if purpose == "password_reset":
        html = (
            html.replace("注册验证码", "密码重置验证码")
            .replace("验证您的邮箱", "重置您的密码")
            .replace("欢迎使用远见。请输入以下验证码，继续完成设置。", "请在页面输入以下验证码，继续设置新密码。")
            .replace("如果您没有申请注册，忽略这封邮件即可。", "如果您没有申请重置密码，忽略这封邮件即可。")
        )
    return html


def _send_smtp_sync(to_email: str, subject: str, body: str, html_body: str | None = None) -> None:
    host = os.getenv("SMTP_HOST", "").strip()
    port = int(os.getenv("SMTP_PORT", "465").strip() or "465")
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASSWORD", "").strip()
    sender = os.getenv("SMTP_FROM", "").strip() or user
    use_ssl = os.getenv("SMTP_USE_SSL", "true").strip().lower() in {"1", "true", "yes"}

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    if use_ssl:
        with smtplib.SMTP_SSL(host, port, timeout=10) as smtp:
            if user and password:
                smtp.login(user, password)
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=10) as smtp:
            smtp.starttls()
            if user and password:
                smtp.login(user, password)
            smtp.send_message(msg)


def _beta_register_limit() -> int:
    raw = os.getenv("REGISTER_BETA_LIMIT", str(DEFAULT_BETA_REGISTER_LIMIT)).strip()
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_BETA_REGISTER_LIMIT


def _is_email_channel_configured() -> bool:
    if _EMAIL_SENDER is not None:
        return True
    if os.getenv("BREVO_API_KEY", "").strip():
        return True
    if os.getenv("SMTP_HOST", "").strip():
        return True
    return os.getenv("ALLOW_DEV_EMAIL_CODE", "").strip().lower() in {"1", "true", "yes"}


async def _count_beta_registrations(db) -> int:
    return int(
        await db.scalar(
            select(func.count(AuthActionToken.id)).where(
                AuthActionToken.purpose == "register",
                AuthActionToken.consumed_at.is_not(None),
            )
        )
        or 0
    )


def _send_brevo_sync(to_email: str, subject: str, body: str, html_body: str | None = None) -> None:
    api_key = os.getenv("BREVO_API_KEY", "").strip()
    sender_email = (os.getenv("BREVO_SENDER_EMAIL") or os.getenv("SMTP_FROM") or "support@example.com").strip()
    sender_name = (os.getenv("BREVO_SENDER_NAME") or "远见 Yonder").strip()
    data: dict[str, Any] = {
        "sender": {"name": sender_name, "email": sender_email},
        "to": [{"email": to_email}],
        "subject": subject,
        "textContent": body,
    }
    if html_body:
        data["htmlContent"] = html_body
    payload = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(
        "https://api.brevo.com/v3/smtp/email",
        data=payload,
        headers={
            "api-key": api_key,
            "content-type": "application/json",
            "accept": "application/json",
            "user-agent": "YonderStudio/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        if resp.status >= 400:
            raise RuntimeError(f"Brevo API HTTP {resp.status}")


async def _deliver_verification_email(to_email: str, purpose: str, code: str) -> bool:
    """Deliver verification code via configured email channel. Returns False if unavailable."""
    if _EMAIL_SENDER is not None:
        await _EMAIL_SENDER(to_email, purpose, code)
        return True
    subject = "Yonder Studio 密码重置验证码" if purpose == "password_reset" else "Yonder Studio 注册验证码"
    body = (
        f"您的验证码为：{code}\n\n"
        f"验证码在 {CODE_EXPIRES_SECONDS // 60} 分钟内有效。如非本人操作，请忽略此邮件。"
    )
    html_body = _render_verification_email_html(purpose, code)
    if os.getenv("BREVO_API_KEY", "").strip():
        try:
            await asyncio.to_thread(_send_brevo_sync, to_email, subject, body, html_body)
            return True
        except Exception:
            logger.exception("Failed to send verification email via Brevo API")
            return False
    smtp_host = os.getenv("SMTP_HOST", "").strip()
    if smtp_host:
        try:
            await asyncio.to_thread(_send_smtp_sync, to_email, subject, body, html_body)
            return True
        except Exception:
            logger.exception("Failed to send verification email via SMTP")
            return False
    if os.getenv("ALLOW_DEV_EMAIL_CODE", "").strip().lower() in {"1", "true", "yes"}:
        logger.warning("DEV_EMAIL_CODE enabled: purpose=%s email=%s (code suppressed from logs)", purpose, to_email)
        return True
    return False


async def _check_rate_limit(db, *, purpose: str, email: str, ip: str) -> int | None:
    """Return retry_after seconds if rate limited, else None."""
    now_dt = _now_utc()
    recent_email = await db.scalar(
        select(VerificationChallenge)
        .where(
            VerificationChallenge.purpose == purpose,
            VerificationChallenge.email == email,
        )
        .order_by(VerificationChallenge.created_at.desc())
        .limit(1)
    )
    if recent_email:
        created_dt = _parse_iso(recent_email.created_at)
        if created_dt:
            elapsed = (now_dt - created_dt).total_seconds()
            if elapsed < CODE_RETRY_AFTER_SECONDS:
                return max(1, int(CODE_RETRY_AFTER_SECONDS - elapsed))
    if ip:
        window_start = (now_dt - timedelta(minutes=10)).isoformat().replace("+00:00", "Z")
        recent_ip_rows = list(await db.scalars(
            select(VerificationChallenge.id).where(
                VerificationChallenge.purpose == purpose,
                VerificationChallenge.client_ip == ip,
                VerificationChallenge.created_at >= window_start,
            )
        ))
        if len(recent_ip_rows) >= 20:
            return CODE_RETRY_AFTER_SECONDS
    return None


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class EmailCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=1, max_length=254)


class VerifyCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    challenge_id: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=1, max_length=16)


class PasswordResetConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reset_token: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=128)


class RegisterPlanSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")
    api_source: Literal["byok", "platform"] = "platform"
    billing: Literal["payg", "monthly", "quarterly", "beta"] = "beta"
    tier: Literal["experience", "advanced", "pro", "beta"] = "experience"
    pricing_version: str | None = None


class RegisterProfileSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")
    display_name: str | None = None
    name: str | None = None
    organization: str = ""
    title: str = ""
    contact: str = ""
    show_org_in_consent: bool = True
    show_title_in_consent: bool = True
    show_contact_in_consent: bool = False
    theme_primary: str = "#1e594a"
    consent_branding: ConsentBrandingUpdate | None = None


class RegisterServicesSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    dashscope_api_key: str = ""
    ai_voice: str = ""
    voice_id: str | None = None


class RegistrationToken(BaseModel):
    model_config = ConfigDict(extra="ignore")
    registration_token: str = Field(min_length=1, max_length=256)


class RegisterPaymentRequest(RegistrationToken):
    confirm: str | None = None
    recharge: int = 10
    plan: RegisterPlanSchema = Field(default_factory=RegisterPlanSchema)


class RegisterCompleteRequest(RegisterPaymentRequest):
    password: str = Field(min_length=1, max_length=128)
    username: str | None = None
    terms_version: str = Field(min_length=1, max_length=64)
    profile: RegisterProfileSchema = Field(default_factory=RegisterProfileSchema)
    services: RegisterServicesSchema | None = None


class PreAuthLLMModelsRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    base_url: str = Field(min_length=1, max_length=512)
    api_key: str = Field(min_length=1, max_length=512)


class PreAuthVoiceListRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    dashscope_api_key: str = Field(min_length=1, max_length=512)
    tts_model: str | None = None


class PreAuthVoicePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    dashscope_api_key: str = Field(min_length=1, max_length=512)
    voice_id: str | None = None
    voice: str | None = None
    text: str = "您好，我是自动化访谈助手，很高兴与您交流。"
    tts_model: str = "cosyvoice-v3.5-flash"


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

auth_router = APIRouter(tags=["auth-flows"])


# ---- Password Reset ----

@auth_router.post("/api/admin/password-reset/code")
async def request_password_reset_code(req: EmailCodeRequest, request: Request):
    email = _normalize_email(req.email)
    if not email:
        return _error_response(422, "INVALID_EMAIL", "请输入有效的邮箱地址")

    ip = _client_ip(request)
    async with Session() as db:
        retry_after = await _check_rate_limit(db, purpose="password_reset", email=email, ip=ip)
        if retry_after is not None:
            return _error_response(429, "RATE_LIMITED", "请求过于频繁，请稍后再试", retry_after=retry_after)

        # Invalidate previous unconsumed password_reset challenges for this email
        await db.execute(
            update(VerificationChallenge)
            .where(
                VerificationChallenge.purpose == "password_reset",
                VerificationChallenge.email == email,
                VerificationChallenge.consumed_at.is_(None),
            )
            .values(consumed_at=utc())
        )

        # Find unique active admin matching email or username==email
        matches = list(await db.scalars(
            select(Admin).where(
                Admin.is_active == True,
                or_(Admin.email == email, Admin.username == email),
            )
        ))
        matched_admin = matches[0] if len(matches) == 1 else None

        challenge_id = f"ch_{secrets.token_urlsafe(18)}"
        code = f"{secrets.randbelow(1_000_000):06d}"

        if matched_admin is not None:
            delivered = await _deliver_verification_email(email, "password_reset", code)
            if not delivered:
                await db.rollback()
                return _error_response(503, "UNAVAILABLE", "邮件服务暂不可用，请稍后重试")

        db.add(VerificationChallenge(
            id=challenge_id,
            purpose="password_reset",
            email=email,
            admin_id=matched_admin.id if matched_admin else None,
            code_hash=_hash_secret(code) if matched_admin else _hash_secret(secrets.token_hex(16)),
            attempts=0,
            max_attempts=CODE_MAX_ATTEMPTS,
            expires_at=_iso_after(CODE_EXPIRES_SECONDS),
            client_ip=ip,
            created_at=utc(),
        ))
        await db.commit()

    return JSONResponse(
        {
            "challenge_id": challenge_id,
            "expires_in": CODE_EXPIRES_SECONDS,
            "retry_after": CODE_RETRY_AFTER_SECONDS,
        },
        status_code=202,
        headers=NO_STORE,
    )


@auth_router.post("/api/admin/password-reset/verify")
async def verify_password_reset_code(req: VerifyCodeRequest):
    code = (req.code or "").strip()
    if len(code) != 6 or not code.isdigit():
        return _error_response(400, "INVALID_CODE", "验证码格式不正确")

    async with Session() as db:
        ch = await db.get(VerificationChallenge, req.challenge_id.strip())
        now_dt = _now_utc()
        if not ch or ch.purpose != "password_reset" or ch.consumed_at is not None:
            return _error_response(410, "CHALLENGE_EXPIRED", "验证码已失效，请重新获取")
        exp_dt = _parse_iso(ch.expires_at)
        if not exp_dt or now_dt > exp_dt or ch.attempts >= ch.max_attempts:
            ch.consumed_at = utc()
            await db.commit()
            return _error_response(410, "CHALLENGE_EXPIRED", "验证码已过期或尝试次数已耗尽，请重新获取")

        if not ch.admin_id or not secrets.compare_digest(ch.code_hash, _hash_secret(code)):
            ch.attempts = int(ch.attempts or 0) + 1
            if ch.attempts >= ch.max_attempts:
                ch.consumed_at = utc()
                await db.commit()
                return _error_response(410, "CHALLENGE_EXPIRED", "验证码尝试次数已耗尽，请重新获取")
            await db.commit()
            return _error_response(400, "INVALID_CODE", "验证码不正确，请重新输入")

        ch.consumed_at = utc()
        raw_token = f"rt_{secrets.token_urlsafe(32)}"
        db.add(AuthActionToken(
            id=uid(),
            purpose="password_reset",
            email=ch.email,
            admin_id=ch.admin_id,
            token_hash=_hash_secret(raw_token),
            expires_at=_iso_after(RESET_TOKEN_EXPIRES_SECONDS),
            created_at=utc(),
        ))
        await db.commit()

    return JSONResponse(
        {"reset_token": raw_token, "expires_in": RESET_TOKEN_EXPIRES_SECONDS},
        status_code=200,
        headers=NO_STORE,
    )


@auth_router.post("/api/admin/password-reset/confirm")
async def confirm_password_reset(req: PasswordResetConfirmRequest):
    # Preserve leading/trailing characters of new_password
    if not _validate_password_strength(req.new_password):
        return _error_response(422, "WEAK_PASSWORD", "密码长度至少 8 位，且需同时包含英文字母和数字")

    token_hash = _hash_secret(req.reset_token.strip())
    async with Session() as db:
        token_row = await db.scalar(
            select(AuthActionToken).where(
                AuthActionToken.purpose == "password_reset",
                AuthActionToken.token_hash == token_hash,
            )
        )
        now_dt = _now_utc()
        exp_dt = _parse_iso(token_row.expires_at) if token_row else None
        if not token_row or token_row.consumed_at is not None or not exp_dt or now_dt > exp_dt or not token_row.admin_id:
            return _error_response(410, "RESET_EXPIRED", "重设凭证已过期或无效，请重新验证邮箱")

        admin_row = await db.get(Admin, token_row.admin_id)
        if not admin_row or not admin_row.is_active:
            return _error_response(410, "RESET_EXPIRED", "账号不可用，请重新验证邮箱")

        now_iso = utc()
        token_row.consumed_at = now_iso
        # Revoke all other pending reset tokens for this account
        await db.execute(
            update(AuthActionToken)
            .where(
                AuthActionToken.purpose == "password_reset",
                AuthActionToken.admin_id == admin_row.id,
                AuthActionToken.consumed_at.is_(None),
            )
            .values(consumed_at=now_iso)
        )
        # Update password and bump token_version to invalidate all existing bearer sessions
        admin_row.password_hash = hash_password(req.new_password)
        admin_row.token_version = int(admin_row.token_version or 1) + 1
        admin_row.updated_at = now_iso
        await db.commit()

    return Response(status_code=204, headers=NO_STORE)
