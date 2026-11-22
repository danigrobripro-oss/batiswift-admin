"""DÃ©pÃ´ts PostgreSQL du BFF Admin."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.audit import AuditEntry
from app.auth.session import SessionRecord
from app.auth.state import AttemptRecord
from app.db.models import (
    AdminAuditLog,
    AdminEnrollmentToken,
    AdminPasskey,
    AdminRecoveryAttempt,
    AdminRecoveryCode,
    AdminSession,
    AdminUser,
    AdminUserRole,
    OidcLoginAttempt,
    WebauthnChallenge,
)


class SqlSessionStore:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    async def create(self, record: SessionRecord) -> None:
        async with self._factory() as session:
            session.add(
                AdminSession(
                    id=record.id,
                    admin_user_id=record.admin_user_id,
                    token_hash=record.token_hash,
                    previous_token_hash=record.previous_token_hash,
                    previous_valid_until=record.previous_valid_until,
                    rotated_at=record.rotated_at,
                    created_at=record.created_at,
                    last_seen_at=record.last_seen_at,
                    expires_at=record.expires_at,
                    revoked_at=record.revoked_at,
                    ip=record.ip,
                    user_agent=record.user_agent,
                    oidc_sid=record.oidc_sid,
                    id_token_enc=record.id_token_enc,
                )
            )
            await session.commit()

    async def _one(self, clause) -> SessionRecord | None:
        async with self._factory() as session:
            row = (await session.execute(select(AdminSession).where(clause))).scalar_one_or_none()
            return _to_record(row) if row else None

    async def find_by_token_hash(self, token_hash: str) -> SessionRecord | None:
        return await self._one(AdminSession.token_hash == token_hash)

    async def find_by_previous_hash(self, token_hash: str) -> SessionRecord | None:
        return await self._one(AdminSession.previous_token_hash == token_hash)

    async def rotate(
        self,
        session_id: uuid.UUID,
        old_hash: str,
        new_hash: str,
        now: datetime,
        previous_valid_until: datetime,
    ) -> bool:
        async with self._factory() as session:
            result = await session.execute(
                update(AdminSession)
                .where(
                    AdminSession.id == session_id,
                    AdminSession.token_hash == old_hash,
                    AdminSession.revoked_at.is_(None),
                    AdminSession.expires_at > now,
                )
                .values(
                    token_hash=new_hash,
                    previous_token_hash=old_hash,
                    previous_valid_until=previous_valid_until,
                    rotated_at=now,
                    last_seen_at=now,
                )
            )
            await session.commit()
            return bool(result.rowcount)

    async def touch(self, session_id: uuid.UUID, now: datetime) -> None:
        async with self._factory() as session:
            await session.execute(
                update(AdminSession)
                .where(
                    AdminSession.id == session_id,
                    AdminSession.last_seen_at < now - timedelta(seconds=60),
                )
                .values(last_seen_at=now)
            )
            await session.commit()

    async def revoke(self, session_id: uuid.UUID, now: datetime) -> None:
        async with self._factory() as session:
            await session.execute(
                update(AdminSession)
                .where(AdminSession.id == session_id, AdminSession.revoked_at.is_(None))
                .values(revoked_at=now)
            )
            await session.commit()


def _to_record(row: AdminSession) -> SessionRecord:
    return SessionRecord(
        id=row.id,
        admin_user_id=row.admin_user_id,
        token_hash=row.token_hash,
        previous_token_hash=row.previous_token_hash,
        previous_valid_until=row.previous_valid_until,
        rotated_at=row.rotated_at,
        created_at=row.created_at,
        last_seen_at=row.last_seen_at,
        expires_at=row.expires_at,
        revoked_at=row.revoked_at,
        ip=str(row.ip) if row.ip else None,
        user_agent=row.user_agent,
        oidc_sid=row.oidc_sid,
        id_token_enc=row.id_token_enc,
    )


class SqlAttemptStore:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    async def create(self, record: AttemptRecord) -> None:
        async with self._factory() as session:
            session.add(
                OidcLoginAttempt(
                    id=record.id,
                    attempt_hash=record.attempt_hash,
                    state_hash=record.state_hash,
                    nonce_hash=record.nonce_hash,
                    code_verifier_enc=record.code_verifier_enc,
                    return_to=record.return_to,
                    ip=record.ip,
                    created_at=record.created_at,
                    expires_at=record.expires_at,
                    consumed_at=record.consumed_at,
                )
            )
            await session.commit()

    async def consume(
        self, attempt_hash: str, state_hash: str, now: datetime
    ) -> AttemptRecord | None:
        async with self._factory() as session:
            result = await session.execute(
                update(OidcLoginAttempt)
                .where(
                    OidcLoginAttempt.attempt_hash == attempt_hash,
                    OidcLoginAttempt.state_hash == state_hash,
                    OidcLoginAttempt.consumed_at.is_(None),
                    OidcLoginAttempt.expires_at > now,
                )
                .values(consumed_at=now)
                .returning(OidcLoginAttempt)
            )
            row = result.scalar_one_or_none()
            await session.commit()
            if row is None:
                return None
            return AttemptRecord(
                id=row.id,
                attempt_hash=row.attempt_hash,
                state_hash=row.state_hash,
                nonce_hash=row.nonce_hash,
                code_verifier_enc=row.code_verifier_enc,
                return_to=row.return_to,
                ip=str(row.ip) if row.ip else None,
                created_at=row.created_at,
                expires_at=row.expires_at,
                consumed_at=row.consumed_at,
            )


class SqlAuditStore:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    async def append(self, entry: AuditEntry, key: str) -> str:
        from app.audit import compute_hmac

        async with self._factory() as session:
            await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('admin_audit_log'))"))
            previous = await session.scalar(
                select(AdminAuditLog.entry_hmac).order_by(AdminAuditLog.id.desc()).limit(1)
            )
            entry_hmac = compute_hmac(key, previous, entry)
            session.add(
                AdminAuditLog(
                    admin_user_id=entry.admin_user_id,
                    action=entry.action,
                    target_type=entry.target_type,
                    target_id=entry.target_id,
                    result=entry.result,
                    request_id=entry.request_id,
                    ip=entry.ip,
                    prev_hmac=previous,
                    entry_hmac=entry_hmac,
                )
            )
            await session.commit()
            return entry_hmac


class AdminRepository:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    async def get_by_sub(self, sub: str) -> dict | None:
        async with self._factory() as session:
            user = (
                await session.execute(select(AdminUser).where(AdminUser.keycloak_sub == sub))
            ).scalar_one_or_none()
            if user is None:
                return None
            roles = (
                (
                    await session.execute(
                        select(AdminUserRole.role_code).where(
                            AdminUserRole.admin_user_id == user.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            return _user_dict(user, list(roles))

    async def get_by_email(self, email: str) -> dict | None:
        async with self._factory() as session:
            user = (
                await session.execute(
                    select(AdminUser).where(AdminUser.email == email.lower().strip())
                )
            ).scalar_one_or_none()
            if user is None:
                return None
            roles = (
                (
                    await session.execute(
                        select(AdminUserRole.role_code).where(
                            AdminUserRole.admin_user_id == user.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            return _user_dict(user, list(roles))

    async def get_by_user_handle(self, user_handle: bytes) -> dict | None:
        async with self._factory() as session:
            user = (
                await session.execute(
                    select(AdminUser).where(AdminUser.webauthn_user_handle == user_handle)
                )
            ).scalar_one_or_none()
            if user is None:
                return None
            roles = (
                (
                    await session.execute(
                        select(AdminUserRole.role_code).where(
                            AdminUserRole.admin_user_id == user.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            return _user_dict(user, list(roles))

    async def get_by_id(self, user_id: uuid.UUID) -> dict | None:
        async with self._factory() as session:
            user = await session.get(AdminUser, user_id)
            if user is None:
                return None
            roles = (
                (
                    await session.execute(
                        select(AdminUserRole.role_code).where(
                            AdminUserRole.admin_user_id == user.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            return _user_dict(user, list(roles))

    async def set_user_handle(self, user_id: uuid.UUID, user_handle: bytes) -> None:
        async with self._factory() as session:
            await session.execute(
                update(AdminUser)
                .where(AdminUser.id == user_id)
                .values(webauthn_user_handle=user_handle)
            )
            await session.commit()

    async def create(
        self,
        *,
        sub: str | None = None,
        email: str,
        role: str,
        display_name: str | None = None,
        webauthn_user_handle: bytes | None = None,
    ) -> uuid.UUID:
        async with self._factory() as session:
            user = AdminUser(
                id=uuid.uuid4(),
                keycloak_sub=sub,
                email=email.lower().strip(),
                display_name=display_name,
                webauthn_user_handle=webauthn_user_handle,
                status="active",
            )
            session.add(user)
            await session.flush()
            session.add(AdminUserRole(admin_user_id=user.id, role_code=role))
            await session.commit()
            return user.id

    async def mark_login(self, user_id: uuid.UUID, when: datetime) -> None:
        async with self._factory() as session:
            await session.execute(
                update(AdminUser).where(AdminUser.id == user_id).values(last_login_at=when)
            )
            await session.commit()

    async def revoke_all_sessions(self, user_id: uuid.UUID, now: datetime) -> None:
        async with self._factory() as session:
            await session.execute(
                update(AdminSession)
                .where(
                    AdminSession.admin_user_id == user_id,
                    AdminSession.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            await session.commit()


def _user_dict(user: AdminUser, roles: list[str]) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "status": user.status,
        "roles": roles,
        "webauthn_user_handle": user.webauthn_user_handle,
    }


class PasskeyRepository:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    async def get_by_credential_id(self, credential_id: bytes) -> AdminPasskey | None:
        async with self._factory() as session:
            stmt = select(AdminPasskey).where(
                AdminPasskey.credential_id == credential_id,
                AdminPasskey.revoked_at.is_(None),
            )
            return (await session.execute(stmt)).scalar_one_or_none()

    async def list_by_user_id(self, user_id: uuid.UUID) -> list[AdminPasskey]:
        async with self._factory() as session:
            stmt = (
                select(AdminPasskey)
                .where(
                    AdminPasskey.admin_user_id == user_id,
                    AdminPasskey.revoked_at.is_(None),
                )
                .order_by(AdminPasskey.created_at.desc())
            )
            return list((await session.execute(stmt)).scalars().all())

    async def count_active(self, user_id: uuid.UUID) -> int:
        async with self._factory() as session:
            stmt = select(func.count(AdminPasskey.id)).where(
                AdminPasskey.admin_user_id == user_id,
                AdminPasskey.revoked_at.is_(None),
            )
            return (await session.execute(stmt)).scalar() or 0

    async def create(
        self,
        *,
        admin_user_id: uuid.UUID,
        credential_id: bytes,
        public_key: bytes,
        sign_count: int = 0,
        aaguid: uuid.UUID | None = None,
        device_label: str = "Passkey",
        transports: str | None = None,
        backed_up: bool = False,
    ) -> AdminPasskey:
        async with self._factory() as session:
            passkey = AdminPasskey(
                id=uuid.uuid4(),
                admin_user_id=admin_user_id,
                credential_id=credential_id,
                public_key=public_key,
                sign_count=sign_count,
                aaguid=aaguid,
                device_label=device_label,
                transports=transports,
                backed_up=backed_up,
            )
            session.add(passkey)
            await session.commit()
            return passkey

    async def rename(self, passkey_id: uuid.UUID, user_id: uuid.UUID, new_label: str) -> bool:
        async with self._factory() as session:
            stmt = (
                update(AdminPasskey)
                .where(
                    AdminPasskey.id == passkey_id,
                    AdminPasskey.admin_user_id == user_id,
                    AdminPasskey.revoked_at.is_(None),
                )
                .values(device_label=new_label)
            )
            res = await session.execute(stmt)
            await session.commit()
            return bool(res.rowcount)

    async def update_sign_count(
        self, passkey_id: uuid.UUID, new_count: int, last_used_at: datetime
    ) -> None:
        async with self._factory() as session:
            await session.execute(
                update(AdminPasskey)
                .where(AdminPasskey.id == passkey_id)
                .values(sign_count=new_count, last_used_at=last_used_at)
            )
            await session.commit()

    async def revoke(self, passkey_id: uuid.UUID, user_id: uuid.UUID, now: datetime) -> bool:
        async with self._factory() as session:
            stmt = (
                update(AdminPasskey)
                .where(
                    AdminPasskey.id == passkey_id,
                    AdminPasskey.admin_user_id == user_id,
                    AdminPasskey.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            res = await session.execute(stmt)
            await session.commit()
            return bool(res.rowcount)

    async def revoke_all_for_user(self, user_id: uuid.UUID, now: datetime) -> int:
        async with self._factory() as session:
            stmt = (
                update(AdminPasskey)
                .where(
                    AdminPasskey.admin_user_id == user_id,
                    AdminPasskey.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            res = await session.execute(stmt)
            await session.commit()
            return res.rowcount or 0


class RecoveryCodeRepository:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    async def generate_codes(
        self, user_id: uuid.UUID, code_hashes: list[str], now: datetime
    ) -> None:
        async with self._factory() as session:
            await session.execute(
                update(AdminRecoveryCode)
                .where(
                    AdminRecoveryCode.admin_user_id == user_id,
                    AdminRecoveryCode.invalidated_at.is_(None),
                    AdminRecoveryCode.consumed_at.is_(None),
                )
                .values(invalidated_at=now)
            )
            for h in code_hashes:
                session.add(
                    AdminRecoveryCode(
                        id=uuid.uuid4(),
                        admin_user_id=user_id,
                        code_hash=h,
                        created_at=now,
                    )
                )
            await session.commit()

    async def count_active(self, user_id: uuid.UUID) -> int:
        async with self._factory() as session:
            stmt = select(func.count(AdminRecoveryCode.id)).where(
                AdminRecoveryCode.admin_user_id == user_id,
                AdminRecoveryCode.consumed_at.is_(None),
                AdminRecoveryCode.invalidated_at.is_(None),
            )
            return (await session.execute(stmt)).scalar() or 0

    async def consume_code(self, user_id: uuid.UUID, code_hash: str, now: datetime) -> bool:
        async with self._factory() as session:
            stmt = (
                update(AdminRecoveryCode)
                .where(
                    AdminRecoveryCode.admin_user_id == user_id,
                    AdminRecoveryCode.code_hash == code_hash,
                    AdminRecoveryCode.consumed_at.is_(None),
                    AdminRecoveryCode.invalidated_at.is_(None),
                )
                .values(consumed_at=now)
                .returning(AdminRecoveryCode.id)
            )
            res = (await session.execute(stmt)).scalar_one_or_none()
            await session.commit()
            return res is not None

    async def invalidate_all(self, user_id: uuid.UUID, now: datetime) -> int:
        async with self._factory() as session:
            stmt = (
                update(AdminRecoveryCode)
                .where(
                    AdminRecoveryCode.admin_user_id == user_id,
                    AdminRecoveryCode.invalidated_at.is_(None),
                    AdminRecoveryCode.consumed_at.is_(None),
                )
                .values(invalidated_at=now)
            )
            res = await session.execute(stmt)
            await session.commit()
            return res.rowcount or 0


class RecoveryAttemptRepository:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    async def record(self, user_id: uuid.UUID, ip: str | None, success: bool) -> None:
        async with self._factory() as session:
            session.add(
                AdminRecoveryAttempt(
                    admin_user_id=user_id,
                    ip=ip,
                    success=success,
                )
            )
            await session.commit()

    async def is_locked(
        self, user_id: uuid.UUID, window_minutes: int = 15, max_failed: int = 5
    ) -> bool:
        from datetime import UTC

        threshold = datetime.now(UTC) - timedelta(minutes=window_minutes)
        async with self._factory() as session:
            stmt = select(func.count(AdminRecoveryAttempt.id)).where(
                AdminRecoveryAttempt.admin_user_id == user_id,
                AdminRecoveryAttempt.attempted_at > threshold,
                AdminRecoveryAttempt.success.is_(False),
            )
            failed_count = (await session.execute(stmt)).scalar() or 0
            return failed_count >= max_failed


class SqlWebauthnChallengeStore:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    async def save_challenge(
        self,
        *,
        challenge_hash: str,
        purpose: str,
        expires_at: datetime,
        admin_user_id: uuid.UUID | None = None,
    ) -> None:
        async with self._factory() as session:
            record = WebauthnChallenge(
                id=uuid.uuid4(),
                challenge_hash=challenge_hash,
                admin_user_id=admin_user_id,
                purpose=purpose,
                expires_at=expires_at,
            )
            session.add(record)
            await session.commit()

    async def consume_challenge(
        self, challenge_hash: str, now: datetime, purpose: str | None = None
    ) -> WebauthnChallenge | None:
        async with self._factory() as session:
            clauses = [
                WebauthnChallenge.challenge_hash == challenge_hash,
                WebauthnChallenge.consumed_at.is_(None),
                WebauthnChallenge.expires_at > now,
            ]
            if purpose:
                clauses.append(WebauthnChallenge.purpose == purpose)
            stmt = (
                update(WebauthnChallenge)
                .where(*clauses)
                .values(consumed_at=now)
                .returning(WebauthnChallenge)
            )
            res = (await session.execute(stmt)).scalar_one_or_none()
            await session.commit()
            return res


class SqlEnrollmentTokenStore:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    async def create(
        self, *, token_hash: str, admin_user_id: uuid.UUID, expires_at: datetime
    ) -> None:
        async with self._factory() as session:
            record = AdminEnrollmentToken(
                id=uuid.uuid4(),
                token_hash=token_hash,
                admin_user_id=admin_user_id,
                expires_at=expires_at,
            )
            session.add(record)
            await session.commit()

    async def get_valid(self, token_hash: str, now: datetime) -> uuid.UUID | None:
        async with self._factory() as session:
            stmt = select(AdminEnrollmentToken.admin_user_id).where(
                AdminEnrollmentToken.token_hash == token_hash,
                AdminEnrollmentToken.consumed_at.is_(None),
                AdminEnrollmentToken.expires_at > now,
            )
            return (await session.execute(stmt)).scalar_one_or_none()

    async def consume(self, token_hash: str, now: datetime) -> uuid.UUID | None:
        async with self._factory() as session:
            stmt = (
                update(AdminEnrollmentToken)
                .where(
                    AdminEnrollmentToken.token_hash == token_hash,
                    AdminEnrollmentToken.consumed_at.is_(None),
                    AdminEnrollmentToken.expires_at > now,
                )
                .values(consumed_at=now)
                .returning(AdminEnrollmentToken.admin_user_id)
            )
            user_id = (await session.execute(stmt)).scalar_one_or_none()
            await session.commit()
            return user_id
