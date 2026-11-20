"""DÃ©pÃ´ts PostgreSQL du BFF Admin."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.audit import AuditEntry
from app.auth.session import SessionRecord
from app.auth.state import AttemptRecord
from app.db.models import AdminAuditLog, AdminSession, AdminUser, AdminUserRole, OidcLoginAttempt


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
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext('admin_audit_log'))")
            )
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
                await session.execute(
                    select(AdminUserRole.role_code).where(
                        AdminUserRole.admin_user_id == user.id
                    )
                )
            ).scalars().all()
            return _user_dict(user, list(roles))

    async def get_by_id(self, user_id: uuid.UUID) -> dict | None:
        async with self._factory() as session:
            user = await session.get(AdminUser, user_id)
            if user is None:
                return None
            roles = (
                await session.execute(
                    select(AdminUserRole.role_code).where(
                        AdminUserRole.admin_user_id == user.id
                    )
                )
            ).scalars().all()
            return _user_dict(user, list(roles))

    async def create(
        self, *, sub: str, email: str, role: str, display_name: str | None = None
    ) -> uuid.UUID:
        async with self._factory() as session:
            user = AdminUser(
                id=uuid.uuid4(),
                keycloak_sub=sub,
                email=email,
                display_name=display_name,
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
    }

