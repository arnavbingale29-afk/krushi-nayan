import json
import mimetypes
import os
import sqlite3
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

DB_PATH = os.environ.get("DB_PATH", os.path.join(BASE_DIR, "sugarcane.db"))
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
ALLOWED_LANGUAGES = {
    "en": "English",
    "mr": "Marathi (मराठी)",
    "hi": "Hindi (हिंदी)",
}

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip()


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS uploads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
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
            )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                message TEXT NOT NULL,
                location TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )"""
        )

        existing_cols = {
            row["name"] for row in conn.execute("PRAGMA table_info(uploads)").fetchall()
        }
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
        for col_name, col_type in new_cols:
            if col_name not in existing_cols:
                conn.execute(f"ALTER TABLE uploads ADD COLUMN {col_name} {col_type}")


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


@app.route("/")
def home():
    with db() as conn:
        recent = conn.execute(
            """SELECT posts.message, posts.location, posts.created_at, users.name
               FROM posts JOIN users ON users.id = posts.user_id
               ORDER BY posts.id DESC LIMIT 3"""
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
                cur = conn.execute(
                    "INSERT INTO users(name, email, password_hash, created_at) VALUES(?,?,?,?)",
