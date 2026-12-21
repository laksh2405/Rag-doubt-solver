import hashlib
import hmac
import secrets
from psycopg.errors import UniqueViolation
from .db import connect

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}:{dk.hex()}"

def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt_hex, dk_hex = stored_hash.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
    except ValueError:
        return False
    actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return hmac.compare_digest(actual, expected)

def create_user(username: str, password: str, role: str = "user") -> dict:
    username = username.strip().lower()
    pw_hash = hash_password(password)
    try:
        with connect() as conn:
            row = conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s) RETURNING id, username, role",
                (username, pw_hash, role),
            ).fetchone()
    except UniqueViolation:
        raise ValueError("Username is already taken")
    return {"id": str(row[0]), "user_pk": row[0], "username": row[1], "role": row[2], "courses": [f"user_{row[0]}"]}

def authenticate_user(username: str, password: str) -> dict | None:
    username = username.strip().lower()
    with connect() as conn:
        row = conn.execute(
            "SELECT id, username, password_hash, role FROM users WHERE username = %s",
            (username,),
        ).fetchone()
    if not row or not verify_password(password, row[2]):
        return None
    return {"id": str(row[0]), "user_pk": row[0], "username": row[1], "role": row[3], "courses": [f"user_{row[0]}"]}

def create_session(user_pk: int) -> str:
    token = secrets.token_urlsafe(32)
    with connect() as conn:
        conn.execute("INSERT INTO sessions (token, user_id) VALUES (%s, %s)", (token, user_pk))
    return token

def get_user_by_token(token: str) -> dict | None:
    if not token:
        return None
    with connect() as conn:
        row = conn.execute(
            """SELECT u.id, u.username, u.role
               FROM sessions s
               JOIN users u ON u.id = s.user_id
               WHERE s.token = %s AND s.created_at > now() - interval '7 days'""",
            (token,),
        ).fetchone()
    if not row:
        return None
    return {"id": str(row[0]), "user_pk": row[0], "username": row[1], "role": row[2], "courses": [f"user_{row[0]}"]}

def delete_session(token: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM sessions WHERE token = %s", (token,))
