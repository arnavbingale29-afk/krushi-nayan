import os, sqlite3
from datetime import datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "static", "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-secret-key-before-deployment")
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
app.config["UPLOAD_FOLDER"] = UPLOAD_DIR
DB_PATH = os.path.join(BASE_DIR, "sugarcane.db")
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL, created_at TEXT NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS uploads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL, filename TEXT NOT NULL,
            crop TEXT NOT NULL, location TEXT, notes TEXT,
            status TEXT NOT NULL DEFAULT 'Pending AI integration',
            created_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL, message TEXT NOT NULL,
            location TEXT, created_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id))""")

def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "info")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper

@app.route("/")
def home():
    with db() as conn:
        recent = conn.execute("""SELECT posts.message, posts.location, posts.created_at, users.name
            FROM posts JOIN users ON users.id=posts.user_id
            ORDER BY posts.id DESC LIMIT 3""").fetchall()
    return render_template("home.html", recent=recent)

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
                cur = conn.execute("INSERT INTO users(name,email,password_hash,created_at) VALUES(?,?,?,?)",
                    (name, email, generate_password_hash(password), datetime.utcnow().isoformat()))
                session["user_id"] = cur.lastrowid
                session["user_name"] = name
            flash("Your account has been created.", "success")
            return redirect(url_for("dashboard"))
        except sqlite3.IntegrityError:
            flash("That email is already registered. Please log in.", "error")
    return render_template("signup.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        with db() as conn:
            user = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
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
        uploads = conn.execute("SELECT * FROM uploads WHERE user_id=? ORDER BY id DESC", (session["user_id"],)).fetchall()
    return render_template("dashboard.html", uploads=uploads)

@app.route("/identify", methods=["GET", "POST"])
@login_required
def identify():
    if request.method == "POST":
        photo = request.files.get("photo")
        crop = request.form.get("crop", "Sugarcane").strip()
        location = request.form.get("location", "").strip()
        notes = request.form.get("notes", "").strip()
        if not photo or not photo.filename:
            flash("Please choose a leaf or crop photo.", "error")
            return redirect(url_for("identify"))
        filename = secure_filename(photo.filename)
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if ext not in ALLOWED_EXTENSIONS:
            flash("Upload a JPG, JPEG, PNG, or WEBP image.", "error")
            return redirect(url_for("identify"))
        safe_name = f"{session['user_id']}_{int(datetime.utcnow().timestamp())}_{filename}"
        photo.save(os.path.join(app.config["UPLOAD_FOLDER"], safe_name))
        with db() as conn:
            conn.execute("""INSERT INTO uploads(user_id,filename,crop,location,notes,created_at)
                VALUES(?,?,?,?,?,?)""", (session["user_id"], safe_name, crop, location, notes, datetime.utcnow().isoformat()))
        flash("Photo received! AI diagnosis is not connected yet, so this submission is saved as pending.", "success")
        return redirect(url_for("dashboard"))
    return render_template("identify.html")

@app.route("/community", methods=["GET", "POST"])
@login_required
def community():
    if request.method == "POST":
        message = request.form.get("message", "").strip()
        location = request.form.get("location", "").strip()
        if message:
            with db() as conn:
                conn.execute("INSERT INTO posts(user_id,message,location,created_at) VALUES(?,?,?,?)",
                    (session["user_id"], message[:1000], location, datetime.utcnow().isoformat()))
            flash("Your community post has been shared.", "success")
            return redirect(url_for("community"))
    with db() as conn:
        posts = conn.execute("""SELECT posts.*, users.name FROM posts
            JOIN users ON users.id=posts.user_id ORDER BY posts.id DESC""").fetchall()
    return render_template("community.html", posts=posts)

@app.route("/location")
@login_required
def location():
    return render_template("location.html")

@app.errorhandler(413)
def too_large(e):
    flash("Image is too large. Maximum upload size is 8 MB.", "error")
    return redirect(url_for("identify"))

@app.context_processor
def inject_user():
    return {"current_user": session.get("user_name")}

if __name__ == "__main__":
    init_db()
    app.run(debug=True)
