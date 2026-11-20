"""Auth (spec S1, S2, §5.3, §16-4): sign up, verify email, log in, log out, reset password.

fastapi-users supplies the routes, password hashing (argon2) and the signed
verification / reset tokens. This module supplies the three pieces it leaves to us:

- `UserStore`: users in our own `users` table, through plain SQL.
- `SessionStrategy`: sessions in the `sessions` table. The cookie holds a random token,
  and the table holds only its SHA-256, so the database can't be replayed as cookies.
- `UserManager`: password rules, and what happens after each step (send mail, end
  sessions after a password reset).

`current_user` is the only way a route learns who is calling (spec S2).
"""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from typing import Annotated, Any, Protocol

from fastapi import Depends, Request
from fastapi_users import BaseUserManager, FastAPIUsers, InvalidPasswordException, UUIDIDMixin
from fastapi_users import schemas as fu_schemas
from fastapi_users.authentication import AuthenticationBackend, CookieTransport
from fastapi_users.db import BaseUserDatabase
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from api.settings import Settings

COOKIE_NAME = "archimap_session"
SESSION_LIFETIME_S = 14 * 24 * 3600
VERIFY_LIFETIME_S = 24 * 3600
RESET_LIFETIME_S = 3600
PASSWORD_MIN, PASSWORD_MAX = 10, 128  # the cap bounds the cost of hashing one request


@dataclass
class User:
    """A row of `users`, in the shape fastapi-users expects."""

    id: uuid.UUID
    email: str
    hashed_password: str
    is_active: bool
    is_verified: bool
    is_superuser: bool
    plan_id: int


class UserRead(fu_schemas.BaseUser[uuid.UUID]):
    pass


class UserCreate(fu_schemas.BaseUserCreate):
    pass


# --- mail --------------------------------------------------------------------------------------


class Mailer(Protocol):
    async def send(self, to: str, kind: str, link: str) -> None:
        """Deliver one message. `kind` is "verify" or "reset"."""


class ConsoleMailer:
    """Local development only: prints the link instead of sending mail (spec §16-25)."""

    async def send(self, to: str, kind: str, link: str) -> None:
        print(f"[mail:{kind}] {link}", flush=True)


class NoMailer:
    """The default until a mail provider is configured: refuses loudly, never drops mail
    silently and never logs a token."""

    async def send(self, to: str, kind: str, link: str) -> None:
        raise RuntimeError("no mail provider configured (set MAIL_MODE)")


def mailer_for(settings: Settings) -> Mailer:
    return ConsoleMailer() if settings.mail_mode == "console" else NoMailer()


# --- users -------------------------------------------------------------------------------------

_COLUMNS = "id, email, hashed_password, is_active, is_verified, is_superuser, plan_id"
# Columns the library may write. `is_superuser` and `plan_id` are never among them.
_WRITABLE = ("email", "hashed_password", "is_active", "is_verified")


class UserStore(BaseUserDatabase[User, uuid.UUID]):
    """Each call is its own committed transaction, so a response never races its write."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def _one(self, sql: str, **params: Any) -> User | None:
        async with self.engine.begin() as conn:
            row = (await conn.execute(text(sql), params)).mappings().first()
        return User(**row) if row else None

    async def get(self, id: uuid.UUID) -> User | None:
        return await self._one(
            f"SELECT {_COLUMNS} FROM users WHERE id = :id AND deleted_at IS NULL",  # noqa: S608
            id=id,
        )

    async def get_by_email(self, email: str) -> User | None:
        # `email` is citext: the comparison ignores case.
        return await self._one(
            f"SELECT {_COLUMNS} FROM users WHERE email = :email AND deleted_at IS NULL",  # noqa: S608
            email=email,
        )

    async def create(self, create_dict: dict[str, Any]) -> User:
        user = await self._one(
            "INSERT INTO users (email, hashed_password) VALUES (:email, :hashed_password) "  # noqa: S608
            f"RETURNING {_COLUMNS}",
            email=create_dict["email"],
            hashed_password=create_dict["hashed_password"],
        )
        assert user is not None  # noqa: S101  INSERT ... RETURNING always returns the row
        return user

    async def update(self, user: User, update_dict: dict[str, Any]) -> User:
        changes = {k: v for k, v in update_dict.items() if k in _WRITABLE}
        if not changes:
            return user
        assignments = ", ".join(f"{column} = :{column}" for column in changes)  # our constants
        updated = await self._one(
            f"UPDATE users SET {assignments} WHERE id = :id RETURNING {_COLUMNS}",  # noqa: S608
            id=user.id,
            **changes,
        )
        return updated or user

    async def delete(self, user: User) -> None:
        raise NotImplementedError("account deletion has its own flow (spec §4.3)")


# --- sessions ----------------------------------------------------------------------------------


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class SessionStrategy:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def read_token(self, token: str | None, user_manager: "UserManager") -> User | None:
        if not token:
            return None
        async with self.engine.begin() as conn:
            user_id = (
                await conn.execute(
                    text(
                        "SELECT user_id FROM sessions WHERE token_hash = :h AND expires_at > now()"
                    ),
                    {"h": _hash(token)},
                )
            ).scalar()
        return await user_manager.user_db.get(user_id) if user_id else None

    async def write_token(self, user: User) -> str:
        token = secrets.token_urlsafe(32)
        async with self.engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO sessions (token_hash, user_id, expires_at) "
                    "VALUES (:h, :user_id, now() + make_interval(secs => :ttl))"
                ),
                {"h": _hash(token), "user_id": user.id, "ttl": SESSION_LIFETIME_S},
            )
        return token

    async def destroy_token(self, token: str, user: User) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM sessions WHERE token_hash = :h"), {"h": _hash(token)}
            )

    async def destroy_all(self, user: User) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM sessions WHERE user_id = :user_id"), {"user_id": user.id}
            )


# --- the manager -------------------------------------------------------------------------------


class UserManager(UUIDIDMixin, BaseUserManager[User, uuid.UUID]):
    reset_password_token_lifetime_seconds = RESET_LIFETIME_S
    verification_token_lifetime_seconds = VERIFY_LIFETIME_S

    def __init__(
        self, store: UserStore, sessions: SessionStrategy, mailer: Mailer, settings: Settings
    ) -> None:
        super().__init__(store)
        self.sessions = sessions
        self.mailer = mailer
        self.web_origin = settings.web_origin
        self.skip_verification = settings.skip_email_verification
        secret = settings.auth_secret.get_secret_value()
        self.reset_password_token_secret = secret
        self.verification_token_secret = secret

    async def validate_password(self, password: str, user: Any) -> None:
        if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
            raise InvalidPasswordException(
                f"Use between {PASSWORD_MIN} and {PASSWORD_MAX} characters."
            )
        if user.email.split("@")[0].lower() in password.lower():
            raise InvalidPasswordException("Don't use your email address in your password.")

    async def on_after_register(self, user: User, request: Request | None = None) -> None:
        if self.skip_verification:
            await self.user_db.update(user, {"is_verified": True})
        else:
            await self.request_verify(user, request)

    async def on_after_request_verify(
        self, user: User, token: str, request: Request | None = None
    ) -> None:
        await self.mailer.send(user.email, "verify", f"{self.web_origin}/verify?token={token}")

    async def on_after_forgot_password(
        self, user: User, token: str, request: Request | None = None
    ) -> None:
        await self.mailer.send(user.email, "reset", f"{self.web_origin}/reset?token={token}")

    async def on_after_reset_password(self, user: User, request: Request | None = None) -> None:
        # Whoever knew the old password is logged out everywhere.
        await self.sessions.destroy_all(user)


# --- wiring ------------------------------------------------------------------------------------


def get_sessions(request: Request) -> SessionStrategy:
    return SessionStrategy(request.app.state.engine)


def get_user_manager(
    request: Request, sessions: Annotated[SessionStrategy, Depends(get_sessions)]
) -> UserManager:
    state = request.app.state
    return UserManager(UserStore(state.engine), sessions, state.mailer, state.settings)


def build(
    cookie_secure: bool,
) -> tuple[FastAPIUsers[User, uuid.UUID], AuthenticationBackend[User, uuid.UUID]]:
    transport = CookieTransport(
        cookie_name=COOKIE_NAME,
        cookie_max_age=SESSION_LIFETIME_S,
        cookie_secure=cookie_secure,
        cookie_httponly=True,
        cookie_samesite="lax",
    )
    backend = AuthenticationBackend(name="session", transport=transport, get_strategy=get_sessions)
    return FastAPIUsers[User, uuid.UUID](get_user_manager, [backend]), backend
