import json
import mimetypes
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from functools import wraps

from dotenv import load_dotenv
from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    psycopg2 = None
    RealDictCursor = None

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

load_dotenv()

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/tmp/uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-secret-key-before-deployment")
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
app.config["UPLOAD_FOLDER"] = UPLOAD_DIR

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

USE_POSTGRES = bool(DATABASE_URL and psycopg2 is not None)
DB_PATH = os.environ.get("DB_PATH", os.path.join(BASE_DIR, "sugarcane.db"))

INTEGRITY_ERRORS = (
    (sqlite3.IntegrityError, psycopg2.IntegrityError)
    if psycopg2 is not None
    else (sqlite3.IntegrityError,)
)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
ALLOWED_LANGUAGES = {
    "en": "English",
    "mr": "Marathi (मराठी)",
    "hi": "Hindi (हिंदी)",
}

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip()


@contextmanager
def db():
    if USE_POSTGRES:
        kwargs = {"cursor_factory": RealDictCursor}
        if "sslmode=" not in DATABASE_URL:
            kwargs["sslmode"] = "require"
        conn = psycopg2.connect(DATABASE_URL, **kwargs)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def execute_query(conn, sql: str, params=()):
    if USE_POSTGRES:
        sql = sql.replace("?", "%s")
    cur = conn.cursor()
    cur.execute(sql, params)
    return cur


def init_db():
    id_col = "SERIAL PRIMARY KEY" if USE_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"
    with db() as conn:
        execute_query(
            conn,
            f"""CREATE TABLE IF NOT EXISTS users (
                id {id_col},
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )""",
        )
        execute_query(
            conn,
            f"""CREATE TABLE IF NOT EXISTS uploads (
                id {id_col},
                user_id INTEGER NOT NULL,
                filename TEXT NOT NULL,
                crop TEXT NOT NULL,
                location TEXT,
                notes TEXT,
                language TEXT DEFAULT 'English',
                crop_quality TEXT,
                disease TEXT,
                confidence TEXT,
                surety_percent INTEGER DEFAULT 0,
                symptoms TEXT,
                reasons TEXT,
                diagnosis TEXT,
                preventive_measures TEXT,
                status TEXT NOT NULL DEFAULT 'Pending AI integration',
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )""",
        )
        execute_query(
            conn,
            f"""CREATE TABLE IF NOT EXISTS posts (
                id {id_col},
                user_id INTEGER NOT NULL,
                message TEXT NOT NULL,
                location TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )""",
        )

        new_cols = [
            ("crop_quality", "TEXT"),
            ("disease", "TEXT"),
            ("confidence", "TEXT"),
            ("symptoms", "TEXT"),
            ("reasons", "TEXT"),
            ("diagnosis", "TEXT"),
            ("language", "TEXT DEFAULT 'English'"),
            ("surety_percent", "INTEGER DEFAULT 0"),
            ("preventive_measures", "TEXT"),
        ]

        if USE_POSTGRES:
            for col_name, col_type in new_cols:
                execute_query(
                    conn,
                    f"ALTER TABLE uploads ADD COLUMN IF NOT EXISTS {col_name} {col_type}",
                )
        else:
            existing_cols = {
                row["name"]
                for row in execute_query(conn, "PRAGMA table_info(uploads)").fetchall()
            }
            for col_name, col_type in new_cols:
                if col_name not in existing_cols:
                    execute_query(
                        conn, f"ALTER TABLE uploads ADD COLUMN {col_name} {col_type}"
                    )


init_db()


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return jsonify({"ok": False, "error": "Please log in to continue."}), 401
            flash("Please log in to continue.", "info")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)

    return wrapper


def analyze_crop_image(
    image_path: str, crop: str, location: str, notes: str, lang_code: str = "en"
) -> dict:
    lang_label = ALLOWED_LANGUAGES.get(lang_code, "English")

    if not GEMINI_API_KEY:
        return {
            "language": lang_label,
            "crop_quality": "Pending",
            "disease": "Pending AI setup",
            "confidence": "",
            "surety_percent": 0,
            "symptoms": "",
            "reasons": "",
            "diagnosis": "GEMINI_API_KEY is not set on the server yet.",
            "preventive_measures": "",
            "status": "Pending AI integration",
        }

    if genai is None or types is None:
        return {
            "language": lang_label,
            "crop_quality": "Error",
            "disease": "SDK missing",
            "confidence": "",
            "surety_percent": 0,
            "symptoms": "",
            "reasons": "",
            "diagnosis": "google-genai package is not installed.",
            "preventive_measures": "",
            "status": "Error",
        }

    mime_type = mimetypes.guess_type(image_path)[0] or "image/jpeg"
    with open(image_path, "rb") as f:
        image_bytes = f.read()

    prompt = (
        f"You are an expert agricultural pathologist inspecting a {crop or 'sugarcane'} photo. "
        f"Farm location: {location or 'unknown'}. Farmer notes: {notes or 'none'}. "
        f"IMPORTANT: Write ALL text values in {lang_label} using simple, farmer-friendly wording. "
        "Keep the JSON keys strictly in English. Return ONLY valid JSON with these exact keys:\n"
        '- "crop_quality": Rating (Excellent/Good/Fair/Poor translated to the chosen language) with a short 3-6 word reason.\n'
        '- "disease": Short disease name (or Healthy / Unclear) in the chosen language.\n'
        '- "confidence": High, Medium, or Low.\n'
        '- "surety_percent": An integer from 0 to 100 representing your percentage certainty of the predicted disease.\n'
        '- "symptoms": Concise bullet-style text describing visible leaf/stem symptoms.\n'
        '- "reasons": Likely causes (fungal/bacterial/viral pathogen, pest, weather, or nutrient deficiency).\n'
        '- "diagnosis": Clear, practical step-by-step treatment advice; remind the farmer to confirm severe cases with a local Krishi Vigyan Kendra / agronomist.\n'
        '- "preventive_measures": 3 to 5 clear, actionable preventive steps to stop this disease from spreading or returning in future crops.'
    )

    try:
        client = genai.Client(api_key=GEMINI_API_KEY)
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=[
                types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                prompt,
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.2,
            ),
        )
        raw_text = (response.text or "").strip()
        data = json.loads(raw_text)

        try:
            surety = int(round(float(data.get("surety_percent", 0))))
            surety = max(0, min(100, surety))
        except (TypeError, ValueError):
            surety = 0

        return {
            "language": lang_label,
            "crop_quality": str(data.get("crop_quality") or "Fair"),
            "disease": str(data.get("disease") or "Unclear"),
            "confidence": str(data.get("confidence") or "Medium"),
            "surety_percent": surety,
            "symptoms": str(data.get("symptoms") or ""),
            "reasons": str(data.get("reasons") or ""),
            "diagnosis": str(data.get("diagnosis") or raw_text),
            "preventive_measures": str(data.get("preventive_measures") or ""),
            "status": "Diagnosed",
        }
    except json.JSONDecodeError:
        return {
            "language": lang_label,
            "crop_quality": "Review required",
            "disease": "Review required",
            "confidence": "Low",
            "surety_percent": 0,
            "symptoms": "",
            "reasons": "",
            "diagnosis": raw_text if "raw_text" in locals() and raw_text else "Could not parse AI response.",
            "preventive_measures": "",
            "status": "Diagnosed",
        }
    except Exception as exc:
        return {
            "language": lang_label,
            "crop_quality": "Unavailable",
            "disease": "Analysis failed",
            "confidence": "",
            "surety_percent": 0,
            "symptoms": "",
            "reasons": "",
            "diagnosis": f"AI analysis error: {exc}",
            "preventive_measures": "",
            "status": "Error",
        }


@app.route("/set-language/<lang_code>")
def set_language(lang_code):
    if lang_code in ALLOWED_LANGUAGES:
        session["lang"] = lang_code
    return redirect(request.referrer or url_for("home"))


@app.route("/")
def home():
    with db() as conn:
        recent = execute_query(
            conn,
            """SELECT posts.message, posts.location, posts.created_at, users.name
               FROM posts JOIN users ON users.id = posts.user_id
               ORDER BY posts.id DESC LIMIT 3""",
        ).fetchall()
    return render_template("index.html", recent=recent, ai_ready=bool(GEMINI_API_KEY))


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not name or not email or len(password) < 8:
            flash("Enter your name, a valid email, and a password with at least 8 characters.", "error")
            return render_template("signup.html")
        try:
            with db() as conn:
                if USE_POSTGRES:
                    cur = execute_query(
                        conn,
                        "INSERT INTO users(name, email, password_hash, created_at) VALUES(?,?,?,?) RETURNING id",
                        (name, email, generate_password_hash(password), datetime.utcnow().isoformat()),
                    )
                    user_id = cur.fetchone()["id"]
                else:
                    cur = execute_query(
                        conn,
                        "INSERT INTO users(name, email, password_hash, created_at) VALUES(?,?,?,?)",
                        (name, email, generate_password_hash(password), datetime.utcnow().isoformat()),
                    )
                    user_id = cur.lastrowid
                session["user_id"] = user_id
                session["user_name"] = name
            flash("Your account has been created.", "success")
            return redirect(url_for("dashboard"))
        except INTEGRITY_ERRORS:
            flash("That email is already registered. Please log in.", "error")
    return render_template("signup.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        with db() as conn:
            user = execute_query(
                conn, "SELECT * FROM users WHERE email=?", (email,)
            ).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            return redirect(url_for("dashboard"))
        flash("Email or password is incorrect.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("home"))


@app.route("/dashboard")
@login_required
def dashboard():
    with db() as conn:
        rows = execute_query(
            conn,
            "SELECT * FROM uploads WHERE user_id=? ORDER BY id DESC",
            (session["user_id"],),
        ).fetchall()
    uploads = [dict(r) for r in rows]
    return render_template("dashboard.html", uploads=uploads)


@app.route("/uploads/<path:filename>")
@login_required
def uploaded_file(filename):
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)


@app.route("/identify", methods=["GET", "POST"])
@login_required
def identify():
    if request.method == "POST":
        is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
        photo = request.files.get("photo")
        crop = request.form.get("crop", "Sugarcane").strip() or "Sugarcane"
        location = request.form.get("location", "").strip()
        notes = request.form.get("notes", "").strip()
        lang_code = request.form.get("language", session.get("lang", "en")).strip().lower()
        if lang_code not in ALLOWED_LANGUAGES:
            lang_code = "en"
        session["lang"] = lang_code

        if not photo or not photo.filename:
            if is_ajax:
                return jsonify({"ok": False, "error": "Please choose a leaf or crop photo."}), 400
            flash("Please choose a leaf or crop photo.", "error")
            return redirect(url_for("identify"))

        filename = secure_filename(photo.filename)
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if ext not in ALLOWED_EXTENSIONS:
            if is_ajax:
                return jsonify({"ok": False, "error": "Upload a JPG, JPEG, PNG, or WEBP image."}), 400
            flash("Upload a JPG, JPEG, PNG, or WEBP image.", "error")
            return redirect(url_for("identify"))

        safe_name = f"{session['user_id']}_{int(datetime.utcnow().timestamp())}_{filename}"
        save_path = os.path.join(app.config["UPLOAD_FOLDER"], safe_name)
        photo.save(save_path)

        ai = analyze_crop_image(save_path, crop, location, notes, lang_code)

        with db() as conn:
            execute_query(
                conn,
                """INSERT INTO uploads(
                    user_id, filename, crop, location, notes, language,
                    crop_quality, disease, confidence, surety_percent,
                    symptoms, reasons, diagnosis, preventive_measures, status, created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    session["user_id"],
                    safe_name,
                    crop,
                    location,
                    notes,
                    ai["language"],
                    ai["crop_quality"],
                    ai["disease"],
                    ai["confidence"],
                    ai["surety_percent"],
                    ai["symptoms"],
                    ai["reasons"],
                    ai["diagnosis"],
                    ai["preventive_measures"],
                    ai["status"],
                    datetime.utcnow().isoformat(),
                ),
            )

        if ai["status"] == "Diagnosed":
            flash(
                f"Analysis complete: {ai['disease']} ({ai['surety_percent']}% surety).",
                "success",
            )
        elif ai["status"] == "Pending AI integration":
            flash("Photo saved! Add GEMINI_API_KEY in environment variables to enable AI diagnosis.", "info")
        else:
            flash("Photo saved, but AI analysis returned an error. Check your dashboard for details.", "error")

        if is_ajax:
            return jsonify({"ok": True, "redirect": url_for("dashboard")})

        return redirect(url_for("dashboard"))

    return render_template("identify.html", ai_ready=bool(GEMINI_API_KEY))


@app.route("/community", methods=["GET", "POST"])
@login_required
def community():
    if request.method == "POST":
        message = request.form.get("message", "").strip()
        location = request.form.get("location", "").strip()
        if message:
            with db() as conn:
                execute_query(
                    conn,
                    "INSERT INTO posts(user_id, message, location, created_at) VALUES(?,?,?,?)",
                    (session["user_id"], message[:1000], location, datetime.utcnow().isoformat()),
                )
            flash("Your community post has been shared.", "success")
            return redirect(url_for("community"))
    with db() as conn:
        posts = execute_query(
            conn,
            """SELECT posts.*, users.name FROM posts
               JOIN users ON users.id = posts.user_id
               ORDER BY posts.id DESC""",
        ).fetchall()
    return render_template("community.html", posts=posts)


@app.route("/location")
@login_required
def location():
    return render_template("location.html")


@app.errorhandler(413)
def too_large(e):
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": False, "error": "Image is too large. Maximum size is 8 MB."}), 413
    flash("Image is too large. Maximum upload size is 8 MB.", "error")
    return redirect(url_for("identify"))


@app.context_processor
def inject_user():
    return {
        "current_user": session.get("user_name"),
        "current_lang": session.get("lang", "en"),
    }


if __name__ == "__main__":
    init_db()
    app.run(debug=True)
