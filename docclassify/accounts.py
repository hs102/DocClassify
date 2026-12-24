"""People who use the console: users, sessions, invites and password resets.

Part of Store. Only hashes of session, invite and reset tokens are kept.
"""
import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

ROLES = ("owner", "member")
SESSION_DAYS = 7
INVITE_DAYS = 7
RESET_HOURS = 24
CONNECT_MINUTES = 10  # to get to a provider and back; also how fresh a sign-in is without a password


class LastOwner(ValueError):
    """An organisation must keep at least one owner."""


class NotOwner(Exception):
    """The acting user is not, or is no longer, an owner of the organisation, or has not proved who they are."""


Proof = tuple[str, str]  # a session's token and the hash its user's password was just checked against, "" for none


@dataclass(frozen=True)
class Session:
    user_id: int
    org_id: int
    org_name: str
    email: str
    name: str
    role: str
    csrf: str


@dataclass(frozen=True)
class Invite:
    id: int
    org_id: int
    org_name: str
    email: str
    role: str


def normalise_email(email: str) -> str:
    email = email.strip().lower()
    local, at, domain = email.rpartition("@")
    if not (local and at and domain) or len(email) > 254 or any(c.isspace() or not c.isprintable() for c in email):
        raise ValueError("Enter an email address")
    return email


def _time(**ahead) -> str:
    return (datetime.now(timezone.utc) + timedelta(**ahead)).isoformat(timespec="milliseconds")


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Accounts:
    def create_invite(self, org_id: int, email: str, role: str, *, by: int | None = None,
                      proof: Proof | None = None) -> str:
        """Return the token. An earlier unused invite for the same address stops working."""
        email = normalise_email(email)
        if role not in ROLES:
            raise ValueError("The role is owner or member")
        self._require_org(org_id)
        token = secrets.token_urlsafe(32)
        with self._write() as db:
            self._require_proven_owner(db, org_id, by, proof)
            if db.execute("SELECT 1 FROM users WHERE org_id = ? AND email = ?", (org_id, email)).fetchone():
                raise ValueError("That person is already in this organisation")
            db.execute("DELETE FROM invites WHERE org_id = ? AND email = ? AND used_at IS NULL", (org_id, email))
            db.execute("INSERT INTO invites (hash, org_id, email, role, expires_at) VALUES (?, ?, ?, ?, ?)",
                       (_digest(token), org_id, email, role, _time(days=INVITE_DAYS)))
        return token

    def invite(self, token: str) -> Invite | None:
        """The invite behind a link, if it can still be used."""
        rows = self._rows(
            "SELECT i.id, i.org_id, o.name, i.email, i.role FROM invites i JOIN organisations o ON o.id = i.org_id "
            "WHERE i.hash = ? AND i.used_at IS NULL AND i.expires_at > ?", (_digest(token), _time()))
        return Invite(*rows[0]) if rows else None

    def pending_invites(self, org_id: int) -> list[dict]:
        rows = self._rows("SELECT id, email, role, expires_at FROM invites WHERE org_id = ? AND used_at IS NULL "
                          "AND expires_at > ? ORDER BY email", (org_id, _time()))
        return [dict(zip(("id", "email", "role", "expires_at"), row)) for row in rows]

    def cancel_invite(self, org_id: int, invite_id: int, *, by: int | None = None) -> bool:
        with self._write() as db:
            self._require_owner(db, org_id, by)
            return bool(db.execute("DELETE FROM invites WHERE id = ? AND org_id = ? AND used_at IS NULL",
                                   (invite_id, org_id)).rowcount)

    def accept_invite(self, token: str, name: str, password_hash: str) -> int:
        """Create the account and use up the invite, together. Return the user's id."""
        with self._write() as db:
            return self._use_invite(db, token, name, password_hash)

    def accept_invite_with_identity(self, token: str, provider: str, subject: str, email: str, name: str) -> int:
        """The same for someone who signs in with a provider, who gets no password. `email` is a label."""
        with self._write() as db:
            user_id = self._use_invite(db, token, name, "")
            self._add_identity(db, user_id, provider, subject, email)
        return user_id

    def _use_invite(self, db, token: str, name: str, password_hash: str) -> int:
        row = db.execute("SELECT id, org_id, email, role FROM invites WHERE hash = ? AND used_at IS NULL "
                         "AND expires_at > ?", (_digest(token), _time())).fetchone()
        if not row:
            raise ValueError("This link is no longer valid")
        invite_id, org_id, email, role = row
        if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise ValueError("This email address already has an account")
        db.execute("UPDATE invites SET used_at = ? WHERE id = ?", (_time(), invite_id))
        return db.execute("INSERT INTO users (org_id, email, name, password_hash, role, created_at) "
                          "VALUES (?, ?, ?, ?, ?, ?)",
                          (org_id, email, name or email.rpartition("@")[0][:100], password_hash, role,
                           _time())).lastrowid

    def login_details(self, email: str) -> tuple[int, str] | None:
        """(user id, password hash) of an active account."""
        rows = self._rows("SELECT id, password_hash FROM users WHERE email = ? AND disabled_at IS NULL",
                          (email.strip().lower(),))
        return rows[0] if rows else None

    def create_session(self, user_id: int, password_hash: str) -> str | None:
        """None if the account was disabled or its password changed since it was checked."""
        with self._write() as db:
            if not db.execute("SELECT 1 FROM users WHERE id = ? AND password_hash = ? AND disabled_at IS NULL",
                              (user_id, password_hash)).fetchone():
                return None
            return self._new_session(db, user_id)

    def create_identity_session(self, provider: str, subject: str) -> str | None:
        """None unless an active account has this identity attached."""
        with self._write() as db:
            row = db.execute("SELECT u.id FROM identities i JOIN users u ON u.id = i.user_id "
                             "WHERE i.provider = ? AND i.subject = ? AND u.disabled_at IS NULL",
                             (provider, subject)).fetchone()
            return self._new_session(db, row[0]) if row else None

    def _new_session(self, db, user_id: int) -> str:
        token = secrets.token_urlsafe(32)
        db.execute("DELETE FROM sessions WHERE expires_at <= ?", (_time(),))
        db.execute("INSERT INTO sessions (hash, user_id, csrf, created_at, expires_at) "
                   "VALUES (?, ?, ?, ?, ?)",
                   (_digest(token), user_id, secrets.token_urlsafe(32), _time(), _time(days=SESSION_DAYS)))
        return token

    def signed_in_recently(self, token: str) -> bool:
        return bool(self._rows("SELECT 1 FROM sessions WHERE hash = ? AND created_at > ?",
                               (_digest(token), _time(minutes=-CONNECT_MINUTES))))

    def identities(self, user_id: int) -> dict[str, str]:
        """provider: the address it gave, for each connected account."""
        return dict(self._rows("SELECT provider, email FROM identities WHERE user_id = ?", (user_id,)))

    def has_password(self, user_id: int) -> bool:
        return bool(self._rows("SELECT 1 FROM users WHERE id = ? AND password_hash != ''", (user_id,)))

    def begin_connect(self, token: str, password_hash: str, state: str) -> bool:
        """Let this session finish one connection, the one with this state. False without proof of who it is:
        `password_hash` is what the password was just checked against."""
        with self._write() as db:
            if self._proven_user(db, token, password_hash) is None:
                return False
            db.execute("UPDATE sessions SET connect_state = ?, connect_until = ? WHERE hash = ?",
                       (_digest(state), _time(minutes=CONNECT_MINUTES), _digest(token)))
        return True

    def attach_identity(self, token: str, state: str, provider: str, subject: str, email: str) -> bool:
        """Finish it. False unless this very session began it: a cookie can be forged, so it proves nothing."""
        with self._write() as db:
            row = db.execute(
                "SELECT s.user_id FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.hash = ? "
                "AND s.expires_at > ? AND s.connect_state = ? AND s.connect_until > ? AND u.disabled_at IS NULL",
                (_digest(token), _time(), _digest(state), _time())).fetchone()
            if not row:
                return False
            db.execute("UPDATE sessions SET connect_state = NULL, connect_until = NULL WHERE hash = ?",
                       (_digest(token),))
            self._add_identity(db, row[0], provider, subject, email)
        return True

    def detach_identity(self, token: str, password_hash: str, provider: str, usable: tuple[str, ...]) -> bool:
        """Also ends the user's other sessions, since one may have been opened with that identity.

        `usable` are the providers that are switched on: an identity of another is no way in.
        """
        with self._write() as db:
            user_id = self._proven_user(db, token, password_hash)
            if user_id is None:
                return False
            others = db.execute("SELECT provider FROM identities WHERE user_id = ? AND provider != ?",
                                (user_id, provider)).fetchall()
            if not password_hash and not any(other in usable for other, in others):
                raise ValueError("That is your only way to sign in, so it stays connected")
            db.execute("DELETE FROM identities WHERE user_id = ? AND provider = ?", (user_id, provider))
            db.execute("DELETE FROM sessions WHERE user_id = ? AND hash != ?", (user_id, _digest(token)))
        return True

    def _proven_user(self, db, token: str, password_hash: str) -> int | None:
        """The session's user, if the password still is the one just checked. Without a password, only soon
        after signing in."""
        row = db.execute(
            "SELECT u.id, u.password_hash, s.created_at FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.hash = ? AND s.expires_at > ? AND u.disabled_at IS NULL", (_digest(token), _time())).fetchone()
        if not row or row[1] != password_hash:
            return None
        return row[0] if password_hash or row[2] > _time(minutes=-CONNECT_MINUTES) else None

    def _add_identity(self, db, user_id: int, provider: str, subject: str, email: str) -> None:
        # Someone disabled at one customer may join another.
        db.execute("DELETE FROM identities WHERE provider = ? AND subject = ? AND user_id != ? AND user_id IN "
                   "(SELECT id FROM users WHERE disabled_at IS NOT NULL)", (provider, subject, user_id))
        taken = db.execute("SELECT user_id FROM identities WHERE provider = ? AND subject = ?",
                           (provider, subject)).fetchone()
        if taken:
            if taken[0] != user_id:
                raise ValueError("That account is already connected to another user")
            return
        if db.execute("SELECT 1 FROM identities WHERE user_id = ? AND provider = ?", (user_id, provider)).fetchone():
            raise ValueError("Disconnect the account you have connected before connecting another")
        db.execute("INSERT INTO identities (provider, subject, user_id, email, created_at) VALUES (?, ?, ?, ?, ?)",
                   (provider, subject, user_id, email, _time()))

    def session(self, token: str) -> Session | None:
        rows = self._rows(
            "SELECT u.id, u.org_id, o.name, u.email, u.name, u.role, s.csrf FROM sessions s "
            "JOIN users u ON u.id = s.user_id JOIN organisations o ON o.id = u.org_id "
            "WHERE s.hash = ? AND s.expires_at > ? AND u.disabled_at IS NULL", (_digest(token), _time()))
        return Session(*rows[0]) if rows else None

    def delete_session(self, token: str) -> None:
        with self._write() as db:
            db.execute("DELETE FROM sessions WHERE hash = ?", (_digest(token),))

    def users(self, org_id: int) -> list[dict]:
        rows = self._rows("SELECT id, name, email, role, disabled_at FROM users WHERE org_id = ? "
                          "ORDER BY disabled_at IS NOT NULL, email", (org_id,))
        return [dict(zip(("id", "name", "email", "role", "disabled_at"), row)) for row in rows]

    def set_role(self, org_id: int, user_id: int, role: str, *, by: int | None = None,
                 proof: Proof | None = None) -> bool:
        """False if the organisation has no such active user."""
        if role not in ROLES:
            raise ValueError("The role is owner or member")
        with self._write() as db:
            self._require_proven_owner(db, org_id, by, proof)
            if not self._active_user(db, org_id, user_id, keeps_owner=role == "owner"):
                return False
            db.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
            if role != "owner":
                self._cancel_invites(db, org_id)
        return True

    def disable_user(self, org_id: int, user_id: int, *, by: int | None = None) -> bool:
        with self._write() as db:
            self._require_owner(db, org_id, by)
            if not self._active_user(db, org_id, user_id, keeps_owner=False):
                return False
            if db.execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()[0] == "owner":
                self._cancel_invites(db, org_id)
            db.execute("UPDATE users SET disabled_at = ? WHERE id = ?", (_time(), user_id))
            db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            db.execute("DELETE FROM password_resets WHERE user_id = ?", (user_id,))
        return True

    def enable_user(self, org_id: int, user_id: int, *, by: int | None = None, proof: Proof | None = None) -> bool:
        with self._write() as db:
            self._require_proven_owner(db, org_id, by, proof)
            return bool(db.execute("UPDATE users SET disabled_at = NULL WHERE id = ? AND org_id = ? "
                                   "AND disabled_at IS NOT NULL", (user_id, org_id)).rowcount)

    def _require_owner(self, db, org_id: int, by: int | None) -> None:
        """Owner-only writes pass `by`, the acting user, and call this inside their own transaction, so that
        someone demoted or disabled after the web layer's check changes nothing. None is the operator's
        command line, which has no user.
        """
        if by is not None and not db.execute(
                "SELECT 1 FROM users WHERE id = ? AND org_id = ? AND role = 'owner' AND disabled_at IS NULL",
                (by, org_id)).fetchone():
            raise NotOwner

    def _require_proven_owner(self, db, org_id: int, by: int | None, proof: Proof | None) -> None:
        """For writes that let someone in: a stolen session must not be enough to keep access after it ends."""
        self._require_owner(db, org_id, by)
        if by is not None and (proof is None or self._proven_user(db, *proof) != by):
            raise NotOwner

    def _cancel_invites(self, db, org_id: int) -> None:
        """A former owner could otherwise come back through an invite they made for themselves."""
        db.execute("DELETE FROM invites WHERE org_id = ? AND used_at IS NULL", (org_id,))

    def account(self, email: str) -> tuple[str, str] | None:
        """(name, organisation) of an account, for the operator to check before helping someone in."""
        rows = self._rows("SELECT u.name, o.name FROM users u JOIN organisations o ON o.id = u.org_id "
                          "WHERE u.email = ?", (email.strip().lower(),))
        return rows[0] if rows else None

    def _active_user(self, db, org_id: int, user_id: int, keeps_owner: bool) -> bool:
        row = db.execute("SELECT role FROM users WHERE id = ? AND org_id = ? AND disabled_at IS NULL",
                         (user_id, org_id)).fetchone()
        if not row:
            return False
        if row[0] == "owner" and not keeps_owner and not db.execute(
                "SELECT 1 FROM users WHERE org_id = ? AND role = 'owner' AND disabled_at IS NULL AND id != ?",
                (org_id, user_id)).fetchone():
            raise LastOwner("An organisation needs at least one owner. Make someone else an owner first.")
        return True

    def create_reset(self, email: str) -> str:
        token = secrets.token_urlsafe(32)
        with self._write() as db:
            row = db.execute("SELECT id FROM users WHERE email = ? AND disabled_at IS NULL",
                             (email.strip().lower(),)).fetchone()
            if not row:
                raise ValueError("No active account has that email address")
            db.execute("DELETE FROM password_resets WHERE user_id = ?", (row[0],))
            db.execute("INSERT INTO password_resets (hash, user_id, expires_at) VALUES (?, ?, ?)",
                       (_digest(token), row[0], _time(hours=RESET_HOURS)))
        return token

    def reset_email(self, token: str) -> str | None:
        rows = self._rows("SELECT u.email FROM password_resets r JOIN users u ON u.id = r.user_id "
                          "WHERE r.hash = ? AND r.expires_at > ? AND u.disabled_at IS NULL",
                          (_digest(token), _time()))
        return rows[0][0] if rows else None

    def use_reset(self, token: str, password_hash: str) -> bool:
        """Set the password, use up the link and end every session. Connected accounts are removed, since a
        reset may follow a break-in."""
        with self._write() as db:
            row = db.execute("SELECT r.user_id FROM password_resets r JOIN users u ON u.id = r.user_id "
                             "WHERE r.hash = ? AND r.expires_at > ? AND u.disabled_at IS NULL",
                             (_digest(token), _time())).fetchone()
            if not row:
                return False
            db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, row[0]))
            db.execute("DELETE FROM identities WHERE user_id = ?", (row[0],))
            db.execute("DELETE FROM password_resets WHERE user_id = ?", (row[0],))
            db.execute("DELETE FROM sessions WHERE user_id = ?", (row[0],))
        return True
