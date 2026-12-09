import json
import os
import sqlite3
import uuid
from datetime import datetime
from functools import wraps
from flask import (
    Flask, render_template, request, redirect,
    url_for, session, send_from_directory, flash, abort
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "aether-vip-cloud-2026-key")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
STORAGE_DIR = os.path.join(BASE_DIR, "storage")
TRASH_DIR = os.path.join(BASE_DIR, "trash")
DB_PATH = os.path.join(BASE_DIR, "cloud_data.db")

os.makedirs(STORAGE_DIR, exist_ok=True)
os.makedirs(TRASH_DIR, exist_ok=True)

app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024

ALLOWED_CATEGORIES = {
    "images": {"png", "jpg", "jpeg", "gif", "webp"},
    "pdf": {"pdf"},
    "powerpoint": {"ppt", "pptx"},
    "excel": {"xls", "xlsx", "csv"},
}
ALL_ALLOWED_EXTENSIONS = set().union(*ALLOWED_CATEGORIES.values())


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner TEXT NOT NULL,
                stored_name TEXT UNIQUE NOT NULL,
                original_name TEXT NOT NULL,
                category TEXT NOT NULL,
                ext TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                uploaded_at TEXT NOT NULL,
                is_trashed INTEGER NOT NULL DEFAULT 0,
                trashed_at TEXT
            )
        """)
        # إنشاء حساب افتراضي للدكتور إذا لم يكن موجوداً
        existing = conn.execute("SELECT id FROM users WHERE username = ?", ("DrKarim",)).fetchone()
        if not existing:
            conn.execute(
                "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                ("DrKarim", generate_password_hash("cloud2026"), datetime.now().strftime("%Y-%m-%d %H:%M"))
            )
        conn.commit()


init_db()


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user" not in session:
            return redirect(url_for("auth"))
        return f(*args, **kwargs)
    return decorated_function


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALL_ALLOWED_EXTENSIONS


def detect_category(ext: str) -> str:
    ext = ext.lower()
    for cat, exts in ALLOWED_CATEGORIES.items():
        if ext in exts:
            return cat
    return "other"


def format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 ** 2:
        return f"{size_bytes / 1024:.1f} KB"
    elif size_bytes < 1024 ** 3:
        return f"{size_bytes / (1024 ** 2):.1f} MB"
    return f"{size_bytes / (1024 ** 3):.2f} GB"


@app.route("/", methods=["GET"])
@app.route("/auth", methods=["GET", "POST"])
def auth():
    if "user" in session:
        return redirect(url_for("dashboard"))

    active_tab = request.args.get("tab", "login")

    if request.method == "POST":
        action = request.form.get("action", "login")
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            flash("يرجى إدخال اسم المستخدم وكلمة المرور.", "error")
            return render_template("auth.html", active_tab=action)

        with get_db() as conn:
            if action == "register":
                active_tab = "register"
                if len(username) < 3:
                    flash("اسم المستخدم يجب أن يكون 3 أحرف على الأقل.", "error")
                    return render_template("auth.html", active_tab="register")
                if len(password) < 4:
                    flash("كلمة المرور يجب أن تكون 4 أحرف على الأقل.", "error")
                    return render_template("auth.html", active_tab="register")
                if password != confirm_password:
                    flash("كلمتا المرور غير متطابقتين.", "error")
                    return render_template("auth.html", active_tab="register")

                exists = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
                if exists:
                    flash("اسم المستخدم مسجل مسبقاً، اختر اسماً آخر.", "error")
                    return render_template("auth.html", active_tab="register")

                conn.execute(
                    "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), datetime.now().strftime("%Y-%m-%d %H:%M"))
                )
                conn.commit()
                session["user"] = username
                flash(f"تم إنشاء الحساب بنجاح، أهلاً بك يا {username}!", "success")
                return redirect(url_for("dashboard"))

            else:
                active_tab = "login"
                user_row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
                if user_row and check_password_hash(user_row["password_hash"], password):
                    session["user"] = username
                    flash("تم تسجيل الدخول بنجاح إلى السحابة.", "success")
                    return redirect(url_for("dashboard"))
                flash("بيانات تسجيل الدخول غير صحيحة.", "error")

    return render_template("auth.html", active_tab=active_tab)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth"))


@app.route("/dashboard")
@login_required
def dashboard():
    current_user = session["user"]
    category = request.args.get("category", "all")
    q = request.args.get("q", "").strip().lower()

    with get_db() as conn:
        active_rows = conn.execute(
            "SELECT * FROM files WHERE owner = ? AND is_trashed = 0 ORDER BY id DESC",
            (current_user,)
        ).fetchall()
        trashed_rows = conn.execute(
            "SELECT * FROM files WHERE owner = ? AND is_trashed = 1 ORDER BY id DESC",
            (current_user,)
        ).fetchall()

    stats = {
        "all": len(active_rows),
        "images": sum(1 for r in active_rows if r["category"] == "images"),
        "pdf": sum(1 for r in active_rows if r["category"] == "pdf"),
        "powerpoint": sum(1 for r in active_rows if r["category"] == "powerpoint"),
        "excel": sum(1 for r in active_rows if r["category"] == "excel"),
        "trash": len(trashed_rows),
    }

    total_bytes = sum(r["size_bytes"] for r in active_rows)

    source_rows = trashed_rows if category == "trash" else active_rows
    filtered = []
    for r in source_rows:
        if category not in ("all", "trash") and r["category"] != category:
            continue
        if q and q not in r["original_name"].lower():
            continue
        filtered.append({
            "id": r["id"],
            "stored_name": r["stored_name"],
            "name": r["original_name"],
            "category": r["category"],
            "ext": r["ext"],
            "size": format_size(r["size_bytes"]),
            "uploaded_at": r["uploaded_at"],
            "is_trashed": bool(r["is_trashed"]),
        })

    gallery_images = [
        f for f in filtered if f["category"] == "images" and not f["is_trashed"]
    ]

    return render_template(
        "dashboard.html",
        user=current_user,
        files=filtered,
        gallery_images=gallery_images,
        stats=stats,
        total_size=format_size(total_bytes),
        active_category=category,
        search_query=request.args.get("q", "").strip(),
    )


@app.route("/upload", methods=["POST"])
@login_required
def upload():
    current_user = session["user"]
    uploaded_files = request.files.getlist("files")
    if not uploaded_files or all(f.filename == "" for f in uploaded_files):
        flash("يرجى اختيار ملف أو صورة واحدة على الأقل.", "error")
        return redirect(url_for("dashboard"))

    saved_count = 0
    rejected = []
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    with get_db() as conn:
        for file in uploaded_files:
            if not file or not file.filename:
                continue
            safe_name = secure_filename(file.filename)
            if not safe_name or not allowed_file(safe_name):
                rejected.append(file.filename)
                continue

            ext = safe_name.rsplit(".", 1)[1].lower()
            category = detect_category(ext)
            stored_name = f"{uuid.uuid4().hex[:12]}_{safe_name}"
            dest_path = os.path.join(STORAGE_DIR, stored_name)
            file.save(dest_path)
            size_bytes = os.path.getsize(dest_path)

            conn.execute("""
                INSERT INTO files (owner, stored_name, original_name, category, ext, size_bytes, uploaded_at, is_trashed)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0)
            """, (current_user, stored_name, safe_name, category, ext.upper(), size
