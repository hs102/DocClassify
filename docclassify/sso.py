"""Sign-in with Google and Microsoft: OpenID Connect, authorization code flow with PKCE.

Someone is known by the provider and its subject. The email address in a token is only a label: an
administrator of another Microsoft tenant can set it to anything, so it never finds an account.
"""
import base64
import hashlib
import hmac
import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlencode

TIMEOUT = 10
MAX_ANSWER = 64 * 1024
LEEWAY = 60
_EXCHANGES = threading.BoundedSemaphore(8)  # anyone can reach the callback, and the API needs threads too
_GUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)


class SsoError(Exception):
    """`kind` is the only thing that may be logged: never tokens, codes, addresses or the provider's text."""

    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


@dataclass(frozen=True)
class Identity:
    subject: str
    email: str  # a label
    name: str  # may be empty


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # the client secret goes only where we sent it


_open = urllib.request.build_opener(_NoRedirect).open


def challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def _text(value, limit: int) -> str:
    return "".join(c for c in value if c.isprintable()).strip()[:limit] if isinstance(value, str) else ""


def _claims(token: str) -> dict:
    try:
        _, payload, _ = token.split(".")
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (ValueError, RecursionError):
        raise SsoError("bad_token") from None
    if not isinstance(claims, dict):
        raise SsoError("bad_token")
    return claims


@dataclass
class Provider:
    key: str
    name: str
    client_id: str
    client_secret: str = field(repr=False)
    authorize_endpoint: str
    token_endpoint: str
    tenant: str = ""  # Microsoft only

    def authorize_url(self, redirect_uri: str, state: str, nonce: str, verifier: str) -> str:
        return self.authorize_endpoint + "?" + urlencode({
            "client_id": self.client_id, "redirect_uri": redirect_uri, "response_type": "code",
            "scope": "openid email profile", "state": state, "nonce": nonce, "code_challenge": challenge(verifier),
            "code_challenge_method": "S256", "prompt": "select_account"})

    def exchange(self, code: str, redirect_uri: str, verifier: str) -> str:
        """Trade the code for the ID token."""
        request = urllib.request.Request(self.token_endpoint, urlencode({
            "grant_type": "authorization_code", "code": code, "client_id": self.client_id,
            "client_secret": self.client_secret, "redirect_uri": redirect_uri, "code_verifier": verifier,
        }).encode(), {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
        if not _EXCHANGES.acquire(blocking=False):
            raise SsoError("busy")
        try:
            deadline, data = time.monotonic() + TIMEOUT, b""
            with _open(request, timeout=TIMEOUT) as response:
                # The socket timeout starts again with every byte, so the body has a deadline of its own.
                while part := response.read1(MAX_ANSWER + 1 - len(data)):
                    data += part
                    if len(data) > MAX_ANSWER:
                        raise SsoError("too_large")
                    if time.monotonic() > deadline:
                        raise SsoError("network")
        except urllib.error.HTTPError as error:
            error.close()
            raise SsoError(f"http_{error.code}") from None
        except (OSError, http.client.HTTPException):  # URLError and timeouts are OSErrors
            raise SsoError("network") from None
        finally:
            _EXCHANGES.release()
        try:
            token = json.loads(data)["id_token"]
        except (ValueError, KeyError, TypeError, RecursionError):
            raise SsoError("bad_answer") from None
        if not isinstance(token, str):
            raise SsoError("bad_answer")
        return token

    def identity(self, code: str, redirect_uri: str, verifier: str, nonce: str) -> Identity:
        # The signature is not checked: the token comes straight from the token endpoint over TLS, which
        # OpenID Connect Core 3.1.3.7 point 6 accepts instead. Never take an ID token from anywhere else.
        claims = _claims(self.exchange(code, redirect_uri, verifier))
        subject = self._subject(claims)
        audience, expires, sent = claims.get("aud"), claims.get("exp"), claims.get("nonce")
        if audience not in (self.client_id, [self.client_id]):
            raise SsoError("bad_aud")
        if not isinstance(expires, (int, float)) or not expires + LEEWAY > time.time():
            raise SsoError("expired")
        if not isinstance(sent, str) or not hmac.compare_digest(sent.encode("utf-8", "surrogatepass"),
                                                                nonce.encode("utf-8", "surrogatepass")):
            raise SsoError("bad_nonce")
        email = _text(claims.get("email") or claims.get("preferred_username"), 254)
        return Identity(subject, email, _text(claims.get("name"), 100))

    def _subject(self, claims: dict) -> str:
        """Check the issuer and say who this is."""
        if self.key == "google":
            if claims.get("iss") not in ("https://accounts.google.com", "accounts.google.com"):
                raise SsoError("bad_iss")
            parts = [claims.get("sub")]
        else:
            tid = claims.get("tid")
            if not isinstance(tid, str) or not _GUID.fullmatch(tid):
                raise SsoError("bad_tid")
            if claims.get("iss") != f"https://login.microsoftonline.com/{tid}/v2.0":
                raise SsoError("bad_iss")
            if _GUID.fullmatch(self.tenant) and tid.lower() != self.tenant.lower():
                raise SsoError("other_tenant")
            parts = [tid, claims.get("oid")]
        if not all(isinstance(part, str) and part for part in parts):
            raise SsoError("no_subject")
        return ":".join(parts)


def google(client_id: str, client_secret: str) -> Provider:
    return Provider("google", "Google", client_id, client_secret,
                    "https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com/token")


def microsoft(client_id: str, client_secret: str, tenant: str = "organizations") -> Provider:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", tenant):
        raise ValueError("DOCCLASSIFY_MICROSOFT_TENANT is a tenant id, a domain, organizations or common")
    base = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0"
    return Provider("microsoft", "Microsoft", client_id, client_secret, f"{base}/authorize", f"{base}/token", tenant)


def providers(env_file: Path) -> dict[str, Provider]:
    """Those with both a client id and a secret, from the environment or the .env file."""
    settings = {}
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            name, _, value = line.partition("=")
            settings[name.strip()] = value.strip().strip("\"'")

    def setting(name: str) -> str:
        return os.environ.get(f"DOCCLASSIFY_{name}") or settings.get(f"DOCCLASSIFY_{name}", "")

    found = {}
    if (client := setting("GOOGLE_CLIENT_ID")) and (secret := setting("GOOGLE_CLIENT_SECRET")):
        found["google"] = google(client, secret)
    if (client := setting("MICROSOFT_CLIENT_ID")) and (secret := setting("MICROSOFT_CLIENT_SECRET")):
        found["microsoft"] = microsoft(client, secret, setting("MICROSOFT_TENANT") or "organizations")
    return found
