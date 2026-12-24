"""
Shared utilities: rate limiting, password hashing, input sanitizing, safe SQL helpers.
"""

import os
import time
import hmac
import hashlib
import re
import html as _html
from collections import defaultdict

import bcrypt
from flask import request

# ══════════════════════════════════════════════════
# RATE LIMITING (DDoS protection — application layer)
# ══════════════════════════════════════════════════
_rate_store: dict[str, list[float]] = defaultdict(list)
RATE_LIMIT = 30  # general requests per minute per IP
RATE_LIMIT_AUTH = 5  # login/register attempts per minute per IP

# ── Brute-force protection ────────────────────
_login_fails: dict[str, list[float]] = defaultdict(list)  # ip -> timestamps of failed logins
_account_locks: dict[str, float] = {}  # ip -> locked until timestamp
MAX_LOGIN_FAILS = 5  # max failed logins before lockout
LOCKOUT_DURATION = 300  # 5 minutes lockout


def _get_client_ip() -> str:
    """Get real client IP, considering X-Real-IP from nginx proxy."""
    return request.headers.get('X-Real-IP') or request.remote_addr or "unknown"


def rate_limited(limit: int = RATE_LIMIT, bucket: str = "general") -> bool:
    """General rate limiter. Returns True if rate exceeded.

    Each limit counts in its own bucket: with a shared one, five ordinary
    page requests were enough to lock someone out of logging in.
    """
    key = f"{bucket}:{_get_client_ip()}"
    now = time.time()
    window = [t for t in _rate_store[key] if now - t < 60]
    _rate_store[key] = window
    if len(window) >= limit:
        return True
    _rate_store[key].append(now)
    return False


def rate_limited_auth() -> bool:
    """Stricter rate limiter for auth endpoints (login/register)."""
    return rate_limited(RATE_LIMIT_AUTH, "auth")


def check_brute_force() -> bool:
    """Check if IP is locked out due to too many failed login attempts.
    Returns True if blocked."""
    ip = _get_client_ip()
    now = time.time()
    # Check if currently locked out
    if ip in _account_locks and _account_locks[ip] > now:
        return True
    # Clean old locks
    if ip in _account_locks and _account_locks[ip] <= now:
        del _account_locks[ip]
    return False


def record_login_fail():
    """Record a failed login attempt for brute-force tracking."""
    ip = _get_client_ip()
    now = time.time()
    window = [t for t in _login_fails[ip] if now - t < 600]  # 10 min window
    window.append(now)
    _login_fails[ip] = window
    if len(window) >= MAX_LOGIN_FAILS:
        _account_locks[ip] = now + LOCKOUT_DURATION
        _login_fails[ip] = []
        print(f"🔒 IP {ip} locked out for {LOCKOUT_DURATION}s after {MAX_LOGIN_FAILS} failed logins")


def record_login_success():
    """Clear failed login attempts on successful login."""
    ip = _get_client_ip()
    _login_fails.pop(ip, None)
    _account_locks.pop(ip, None)


# ── Guessing one account's password from many addresses ──
# The limits above are per address and per worker. These counters live in the
# database, one row per login: from the 6th miss in a row the next try has to
# wait (5 s, 10 s, 20 s … up to 5 min). It is a delay, not a lock, and an
# address this account has signed in from before is not held up, so nobody can
# shut the real owner out by typing wrong passwords.
_FREE_FAILS = 5
_MAX_WAIT = 300


def _guard_ip() -> str:
    from .config import SECRET_KEY
    return hashlib.sha256(f"{SECRET_KEY}|{_get_client_ip()}".encode()).hexdigest()[:16]


def login_wait(cur, login: str) -> int:
    """Seconds this login has to wait before the next try, 0 = go ahead."""
    cur.execute(
        """SELECT fails, known_ips, EXTRACT(EPOCH FROM NOW() - last_fail_at) AS ago
           FROM ref_login_guard WHERE login = %s AND last_fail_at > NOW() - INTERVAL '1 day'""",
        (login[:255],),
    )
    row = cur.fetchone()
    if not row or (row["fails"] or 0) < _FREE_FAILS or _guard_ip() in (row["known_ips"] or "").split(","):
        return 0
    wait = min(_MAX_WAIT, 5 * 2 ** min(10, row["fails"] - _FREE_FAILS))
    return max(0, int(wait - float(row["ago"] or 0) + 0.999))


def login_result(cur, login: str, ok: bool):
    """Remember the outcome of a try. Must be committed even when it failed."""
    login = login[:255]
    if not ok:
        cur.execute(
            """INSERT INTO ref_login_guard (login, fails, last_fail_at) VALUES (%s, 1, NOW())
               ON CONFLICT (login) DO UPDATE SET last_fail_at = NOW(),
                 fails = CASE WHEN ref_login_guard.last_fail_at < NOW() - INTERVAL '1 day' THEN 1
                              ELSE LEAST(ref_login_guard.fails + 1, 1000) END""",
            (login,),
        )
        return
    ip = _guard_ip()
    cur.execute("SELECT known_ips FROM ref_login_guard WHERE login = %s", (login,))
    row = cur.fetchone()
    known = [ip] + [i for i in ((row or {}).get("known_ips") or "").split(",") if i and i != ip]
    cur.execute(
        """INSERT INTO ref_login_guard (login, fails, last_fail_at, known_ips) VALUES (%s, 0, NOW(), %s)
           ON CONFLICT (login) DO UPDATE SET fails = 0, known_ips = EXCLUDED.known_ips""",
        (login, ",".join(known[:10])),
    )


# ══════════════════════════════════════════════════
# PASSWORD HASHING (bcrypt)
# ══════════════════════════════════════════════════
def hash_password(pw: str) -> str:
    """Hash password with bcrypt. Returns bcrypt hash string."""
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt(rounds=12)).decode()


def verify_password(pw: str, stored_hash: str) -> bool:
    """Verify password against stored hash. Supports both bcrypt and legacy SHA-256."""
    if stored_hash.startswith('$2b$') or stored_hash.startswith('$2a$'):
        try:
            return bcrypt.checkpw(pw.encode(), stored_hash.encode())
        except Exception:
            return False
    # Legacy SHA-256 fallback
    return hmac.compare_digest(hashlib.sha256(pw.encode()).hexdigest(), stored_hash or "")


# ── SQL Injection Prevention ──────────────────
import re as _re_sql

_SAFE_COL_RE = _re_sql.compile(r'^[a-z_][a-z0-9_]*$')


def safe_update(cur, table: str, allowed_cols: set, data: dict, where_col: str, where_val, returning: bool = True):
    """Build a safe UPDATE query using only whitelisted column names.
    Prevents SQL injection through dynamic column names."""
    safe = {k: v for k, v in data.items() if k in allowed_cols and _SAFE_COL_RE.match(k)}
    if not safe:
        return None
    sets = ', '.join(f"{k} = %s" for k in safe)
    vals = list(safe.values()) + [where_val]
    sql = f"UPDATE {table} SET {sets} WHERE {where_col} = %s"
    if returning:
        sql += " RETURNING *"
    cur.execute(sql, vals)
    return cur.fetchone() if returning else None


def safe_insert(cur, table: str, allowed_cols: set, data: dict, returning: bool = True):
    """Build a safe INSERT query using only whitelisted column names."""
    safe = {k: v for k, v in data.items() if k in allowed_cols and _SAFE_COL_RE.match(k)}
    if not safe:
        return None
    cols = ', '.join(safe.keys())
    placeholders = ', '.join(['%s'] * len(safe))
    sql = f"INSERT INTO {table} ({cols}) VALUES ({placeholders})"
    if returning:
        sql += " RETURNING *"
    cur.execute(sql, list(safe.values()))
    return cur.fetchone() if returning else None


# ══════════════════════════════════════════════════
# XSS PROTECTION + INPUT SANITIZATION
# ══════════════════════════════════════════════════
def sanitize_string(s: str, max_len: int = 500) -> str:
    """Strip dangerous characters, escape HTML entities, limit length."""
    if not isinstance(s, str):
        return ''
    s = s.strip()[:max_len]
    # Remove null bytes and control chars (except newline/tab)
    s = _re_sql.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', s)
    # Escape HTML to prevent stored XSS
    s = _html.escape(s, quote=True)
    return s


# ══════════════════════════════════════════════════
# MALWARE PROTECTION — FILE UPLOAD VALIDATION
# ══════════════════════════════════════════════════
# SVG is deliberately absent: uploads are served from the site's own origin, so
# an SVG is an HTML document that can run scripts as us. Blacklisting tags is
# not a reliable defence, so the format simply isn't accepted.
ALLOWED_IMAGE_EXTENSIONS = {'jpg', 'jpeg', 'png', 'gif', 'webp'}
ALLOWED_AUDIO_EXTENSIONS = {'mp3', 'wav', 'ogg', 'flac'}
ALLOWED_VIDEO_EXTENSIONS = {'mp4', 'webm', 'mov'}
ALLOWED_UPLOAD_EXTENSIONS = ALLOWED_IMAGE_EXTENSIONS | ALLOWED_AUDIO_EXTENSIONS | ALLOWED_VIDEO_EXTENSIONS
MAX_UPLOAD_SIZE = 50 * 1024 * 1024  # 50 MB: video and audio
MAX_IMAGE_SIZE = 15 * 1024 * 1024  # a phone photo is 3-8 MB
DAILY_UPLOAD_BYTES = 300 * 1024 * 1024  # per member, over 24 hours

# Magic bytes per extension — the header must match the *claimed* type, not just
# any known type, otherwise a .png carrying a different payload slips through.
_MAGIC_BY_EXT = {
    'jpg': (b'\xff\xd8\xff',),
    'jpeg': (b'\xff\xd8\xff',),
    'png': (b'\x89PNG',),
    'gif': (b'GIF87a', b'GIF89a'),
    'webp': (b'RIFF',),           # RIFF....WEBP
    'mp3': (b'ID3', b'\xff\xfb', b'\xff\xf3', b'\xff\xf2'),
    'flac': (b'fLaC',),
    'ogg': (b'OggS',),
    'wav': (b'RIFF',),            # RIFF....WAVE
    'webm': (b'\x1aE\xdf\xa3',),
}


def validate_upload(file, allowed_extensions: set = None) -> tuple[bool, str]:
    """Validate uploaded file: extension, size, magic bytes.
    Returns (is_valid, error_message)."""
    if allowed_extensions is None:
        allowed_extensions = ALLOWED_UPLOAD_EXTENSIONS

    if not file or not file.filename:
        return False, "Файл не выбран"

    # Check extension
    ext = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else ''
    if ext not in allowed_extensions:
        return False, f"Недопустимый формат файла: .{ext}"

    # Check file size (read into memory to check)
    file.seek(0, 2)
    size = file.tell()
    file.seek(0)
    limit = MAX_IMAGE_SIZE if ext in ALLOWED_IMAGE_EXTENSIONS else MAX_UPLOAD_SIZE
    if size > limit:
        return False, f"Файл слишком большой ({size // 1024 // 1024} МБ, макс. {limit // 1024 // 1024} МБ)"
    if size == 0:
        return False, "Файл пустой"

    # Check magic bytes (first 16 bytes) against the claimed extension
    header = file.read(16)
    file.seek(0)

    expected = _MAGIC_BY_EXT.get(ext)
    if expected and not any(header.startswith(m) for m in expected):
        return False, "Содержимое файла не соответствует расширению"
    # Containers without a fixed first byte: the mark sits after the box size
    if ext in ('mp4', 'mov') and header[4:8] not in (b'ftyp', b'moov', b'mdat', b'wide', b'free', b'skip'):
        return False, "Содержимое файла не соответствует расширению"
    if ext == 'webp' and header[8:12] != b'WEBP' or ext == 'wav' and header[8:12] != b'WAVE':
        return False, "Содержимое файла не соответствует расширению"

    # Sanitize filename — remove path separators and special chars
    safe_name = _re_sql.sub(r'[^a-zA-Z0-9._-]', '_', file.filename)
    file.filename = safe_name

    return True, ""


def upload_quota_left(upload_dir: str, uid: int) -> int:
    """Bytes this member may still upload today: their files carry a u<id>_ prefix."""
    since, used, mark = time.time() - 86400, 0, f"u{uid}_"
    try:
        with os.scandir(upload_dir) as entries:
            for e in entries:
                if e.name.startswith(mark):
                    st = e.stat()
                    if st.st_mtime > since:
                        used += st.st_size
    except OSError:
        pass
    return DAILY_UPLOAD_BYTES - used


# ── Attached photos ────────────────────────────
MAX_ATTACHED_IMAGES = 4


def sanitize_image_urls(value, max_items: int = MAX_ATTACHED_IMAGES) -> str:
    """Normalise a client-supplied list of photo urls into a JSON array string.

    Only paths this server produced (/uploads/...) are kept: accepting arbitrary
    urls would let anyone store a remote address that every viewer's browser
    then fetches, and would make the stored value a place to smuggle
    javascript: into the page.
    """
    import json as _json

    if isinstance(value, str):
        try:
            value = _json.loads(value)
        except Exception:
            value = []
    if not isinstance(value, list):
        return "[]"

    clean = []
    for item in value[:max_items]:
        if not isinstance(item, str):
            continue
        url = item.strip()
        if is_upload_url(url):
            clean.append(url)
    return _json.dumps(clean, ensure_ascii=False)


# A file right in the uploads folder: no sub-folders, so nothing that could be
# read as a path elsewhere ("/uploads//app/server.py" once passed for a photo)
_UPLOAD_URL = re.compile(r"/uploads/[^/\\\x00-\x1f?#%]{1,280}")


def is_upload_url(url) -> bool:
    return isinstance(url, str) and bool(_UPLOAD_URL.fullmatch(url)) and ".." not in url


def is_picture_url(url) -> bool:
    """What an admin may set as a picture: an uploaded file or a web address."""
    return is_upload_url(url) or (isinstance(url, str) and len(url) <= 1000 and bool(re.fullmatch(r"https?://[^\s\"'<>\\]+", url)))


def delete_unused_uploads(cur, urls):
    """Remove the files of deleted product photos, except those another
    product still shows. Anything that is not a plain uploaded file is left alone."""
    from .config import UPLOAD_DIR
    for url in {u for u in urls if is_upload_url(u)}:
        cur.execute(
            "SELECT 1 FROM coop_products WHERE image_url = %s UNION ALL SELECT 1 FROM coop_product_images WHERE url = %s LIMIT 1",
            (url, url))
        if cur.fetchone():
            continue
        try:
            os.remove(os.path.join(UPLOAD_DIR, os.path.basename(url)))
        except FileNotFoundError:
            pass
        except OSError as e:
            print(f"[uploads] could not remove {os.path.basename(url)}: {e}")


def public_name(full_name: str) -> str:
    """'Иван Петров' → 'Иван П.': how a member is named where anyone can read
    it (forum, reviews). A full name in public would need a separate consent
    to its dissemination (152-ФЗ, ст. 10.1)."""
    parts = (full_name or "").split()
    if not parts:
        return "Покупатель"
    if len(parts) == 1:
        return parts[0]
    return f"{parts[0]} {parts[1][0]}."
