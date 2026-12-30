"""
Local user accounts -- a DEVELOPMENT scaffold, not production authentication.

READ THIS BEFORE RELYING ON IT
------------------------------
This module stores salted PBKDF2 password hashes in a local JSON file. That
is enough to keep testers out of each other's data on a dev machine. It is
NOT enough for real supplier data, because:

  * Streamlit Community Cloud serves the app publicly. Anyone with the URL
    reaches the login form, and there is no rate limiting, no lockout, no
    second factor, and no audit of sign-ins here.
  * The session is only Streamlit's in-memory session_state. There is no
    signed cookie and no server-side session store, so "logged in" survives
    exactly as long as the browser tab.
  * data/users.json sits on the app's filesystem. On Streamlit Cloud that
    filesystem is ephemeral and shared with every other process in the
    container.

Carbon Litmus exists to protect commercially sensitive supplier data. Before
a real factory's numbers go in, this must be replaced by a proper identity
provider (Auth0, Firebase Auth, Cognito, or your cloud database's own auth).
Treat the login below as a door with a lock but no walls.

WHAT IT DOES DO CORRECTLY
-------------------------
  * Never stores a plaintext password.
  * PBKDF2-HMAC-SHA256, per-user random salt, 240k iterations (stdlib only).
  * Constant-time comparison, so a wrong password cannot be found by timing.
  * Same wording for "no such user" and "wrong password", so the form does
    not confirm which usernames exist.

ADDING A USER FROM THE TERMINAL
-------------------------------
    python3 auth.py add-user alice
    python3 auth.py list-users
    python3 auth.py set-password alice

The password is read from a hidden prompt, never from a command-line
argument (arguments show up in shell history and in `ps`).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sys
from dataclasses import dataclass
from pathlib import Path

from storage import SCHEMA_VERSION, DEFAULT_DATA_DIR, JsonStore, StorageError, utc_now_iso

__all__ = [
    "PBKDF2_ITERATIONS",
    "MIN_PASSWORD_LENGTH",
    "AuthError",
    "UserExistsError",
    "WeakPasswordError",
    "UserStore",
    "hash_password",
    "verify_password",
    "normalize_username",
]

# OWASP's floor for PBKDF2-HMAC-SHA256 at time of writing. Raising this is
# safe: stored hashes record the iteration count they were made with.
PBKDF2_ITERATIONS = 240_000
SALT_BYTES = 16
MIN_PASSWORD_LENGTH = 10

GENERIC_FAILURE = "Incorrect username or password."


class AuthError(Exception):
    """Authentication or account management failed."""


class UserExistsError(AuthError):
    pass


class WeakPasswordError(AuthError):
    pass


def normalize_username(username: str) -> str:
    """Usernames are case-insensitive and trimmed.

    Prevents 'Alice' and 'alice' becoming two accounts with two separate
    sets of products -- a confusing way to appear to lose your data.
    """
    norm = str(username).strip().lower()
    if not norm:
        raise AuthError("username must not be empty")
    if len(norm) > 64:
        raise AuthError("username must be 64 characters or fewer")
    return norm


def hash_password(password: str, *, salt: bytes | None = None,
                  iterations: int = PBKDF2_ITERATIONS) -> dict:
    """Return the stored credential record for a password.

    Returns the algorithm and iteration count alongside the hash so the cost
    can be raised later without invalidating existing accounts.
    """
    if not isinstance(password, str):
        raise AuthError("password must be a string")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise WeakPasswordError(
            f"password must be at least {MIN_PASSWORD_LENGTH} characters"
        )

    salt = salt if salt is not None else secrets.token_bytes(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations
    )
    return {
        "algorithm": "pbkdf2_sha256",
        "iterations": iterations,
        "salt": salt.hex(),
        "hash": digest.hex(),
    }


def verify_password(password: str, credential: dict) -> bool:
    """Constant-time check of a password against a stored credential."""
    if not isinstance(credential, dict):
        return False
    if credential.get("algorithm") != "pbkdf2_sha256":
        raise AuthError(
            f"unsupported password algorithm {credential.get('algorithm')!r}"
        )
    try:
        salt = bytes.fromhex(credential["salt"])
        expected = bytes.fromhex(credential["hash"])
        iterations = int(credential["iterations"])
    except (KeyError, ValueError):
        return False

    actual = hashlib.pbkdf2_hmac(
        "sha256", str(password).encode("utf-8"), salt, iterations
    )
    return hmac.compare_digest(actual, expected)


@dataclass
class User:
    username: str
    display_name: str
    created_at: str
    last_login_at: str = ""


class UserStore:
    """Accounts in data/users.json.

    Shape:
        {
          "schema_version": 1,
          "users": {
            "alice": {
              "display_name": "Alice",
              "created_at": "...",
              "last_login_at": "...",
              "credential": {"algorithm": ..., "iterations": ..., "salt": ..., "hash": ...}
            }
          }
        }
    """

    def __init__(self, data_dir: Path | str = DEFAULT_DATA_DIR,
                 filename: str = "users.json"):
        self.store = JsonStore(
            Path(data_dir) / filename,
            default={"schema_version": SCHEMA_VERSION, "users": {}},
        )

    def _read(self) -> dict:
        data = self.store.read()
        data.setdefault("users", {})
        return data

    def is_empty(self) -> bool:
        """True when no account exists yet -- the app should offer signup."""
        return not self._read()["users"]

    def list_users(self) -> list[User]:
        data = self._read()
        return [
            User(
                username=name,
                display_name=rec.get("display_name", name),
                created_at=rec.get("created_at", ""),
                last_login_at=rec.get("last_login_at", ""),
            )
            for name, rec in sorted(data["users"].items())
        ]

    def exists(self, username: str) -> bool:
        return normalize_username(username) in self._read()["users"]

    def create_user(self, username: str, password: str,
                    display_name: str = "") -> User:
        name = normalize_username(username)
        data = self._read()
        if name in data["users"]:
            raise UserExistsError(f"user {name!r} already exists")

        now = utc_now_iso()
        data["users"][name] = {
            "display_name": display_name.strip() or username.strip(),
            "created_at": now,
            "last_login_at": "",
            "credential": hash_password(password),
        }
        self.store.write(data)
        return User(name, data["users"][name]["display_name"], now)

    def set_password(self, username: str, password: str) -> None:
        name = normalize_username(username)
        data = self._read()
        if name not in data["users"]:
            raise AuthError(f"no such user {name!r}")
        data["users"][name]["credential"] = hash_password(password)
        self.store.write(data)

    def delete_user(self, username: str) -> None:
        name = normalize_username(username)
        data = self._read()
        if name not in data["users"]:
            raise AuthError(f"no such user {name!r}")
        del data["users"][name]
        self.store.write(data)

    def authenticate(self, username: str, password: str) -> User:
        """Return the User on success, raise AuthError on any failure.

        The same message is raised whether the username is unknown or the
        password is wrong, so the form cannot be used to enumerate accounts.
        A dummy hash runs in the unknown-user case so the two paths take
        comparable time.
        """
        try:
            name = normalize_username(username)
        except AuthError:
            raise AuthError(GENERIC_FAILURE) from None

        data = self._read()
        record = data["users"].get(name)

        if record is None:
            # Burn roughly the same CPU as a real check.
            hashlib.pbkdf2_hmac(
                "sha256", str(password).encode("utf-8"),
                b"\x00" * SALT_BYTES, PBKDF2_ITERATIONS
            )
            raise AuthError(GENERIC_FAILURE)

        if not verify_password(password, record.get("credential", {})):
            raise AuthError(GENERIC_FAILURE)

        record["last_login_at"] = utc_now_iso()
        try:
            self.store.write(data)
        except StorageError:
            pass  # a read-only disk must not block a valid sign-in

        return User(
            username=name,
            display_name=record.get("display_name", name),
            created_at=record.get("created_at", ""),
            last_login_at=record["last_login_at"],
        )


# ---------------------------------------------------------------------------
# Terminal helper: python3 auth.py add-user alice
# ---------------------------------------------------------------------------

def _cli(argv: list[str]) -> int:
    import getpass

    if len(argv) < 2:
        print(__doc__.strip().split("ADDING A USER")[-1])
        return 1

    command = argv[1]
    store = UserStore()

    if command == "list-users":
        users = store.list_users()
        if not users:
            print("No users yet. Create one:  python3 auth.py add-user <name>")
            return 0
        for u in users:
            last = u.last_login_at or "never"
            print(f"{u.username:<20} {u.display_name:<24} last login: {last}")
        return 0

    if command in {"add-user", "set-password"}:
        if len(argv) < 3:
            print(f"usage: python3 auth.py {command} <username>")
            return 1
        username = argv[2]
        password = getpass.getpass("Password: ")
        confirm = getpass.getpass("Confirm:  ")
        if password != confirm:
            print("Passwords do not match.")
            return 1
        try:
            if command == "add-user":
                user = store.create_user(username, password)
                print(f"Created {user.username}.")
            else:
                store.set_password(username, password)
                print(f"Password updated for {normalize_username(username)}.")
        except AuthError as exc:
            print(f"Error: {exc}")
            return 1
        return 0

    if command == "delete-user":
        if len(argv) < 3:
            print("usage: python3 auth.py delete-user <username>")
            return 1
        try:
            store.delete_user(argv[2])
            print(f"Deleted {normalize_username(argv[2])}.")
        except AuthError as exc:
            print(f"Error: {exc}")
            return 1
        return 0

    print(f"Unknown command {command!r}")
    return 1


if __name__ == "__main__":
    raise SystemExit(_cli(sys.argv))
