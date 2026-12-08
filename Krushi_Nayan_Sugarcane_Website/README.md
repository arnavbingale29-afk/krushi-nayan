# Krushi Nayan — Sugarcane Crop Health Website

A working starter website with a Flask backend, SQLite database, and HTML/CSS/JavaScript frontend.

## Features
- Sign up, login, logout (passwords are hashed)
- User dashboard
- Sugarcane photo upload with file type and size checks
- Upload records saved in SQLite
- Community posts saved in SQLite
- Browser geolocation permission and manual location entry (demo display only)
- AI integration placeholder: uploads are stored as pending; no diagnosis is made

## Run locally
1. Install Python 3.10+.
2. Open a terminal in this project folder.
3. Create and activate a virtual environment (optional but recommended).
4. Install dependencies: `pip install -r requirements.txt`
5. Start: `python app.py`
6. Open `http://127.0.0.1:5000` in your browser.

The SQLite database is created automatically on first run.

## Before public deployment
- Set a strong random `SECRET_KEY` environment variable.
- Turn off Flask debug mode and use a production WSGI server.
- Add CSRF protection, email verification, password reset, moderation/reporting, backups, HTTPS, and a privacy policy.
- Decide retention/access rules for uploaded farm photos and location data.
- The current location page does not save coordinates. The upload form's typed location is saved with the submission.
- Connect your trained model in a server-side inference endpoint when ready. Until then, the website deliberately does not show disease predictions.
