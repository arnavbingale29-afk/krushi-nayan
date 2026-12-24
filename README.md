# Krushi Nayan — Complete AI Crop Health Website

A ready-to-deploy Flask + Gemini Vision web app that analyzes sugarcane/crop photos and returns **Crop Quality, Disease Name, Confidence, Symptoms, Reasons/Causes, and Diagnosis/Steps**.

## 1. Run Locally
1. Open a terminal inside this folder.
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Set your Google AI Studio API key:
   - **Windows PowerShell:**
     ```powershell
     $env:GEMINI_API_KEY="AIza..."
     ```
   - **macOS / Linux:**
     ```bash
     export GEMINI_API_KEY="AIza..."
     ```
4. Start the app:
   ```bash
   python app.py
   ```
5. Open `http://127.0.0.1:5000` in your browser.

## 2. Deploy to GitHub + Render
1. Upload **all files inside this folder directly to the root** of `https://github.com/arnavbingale29-afk/krushi-nayan` (so `requirements.txt` and `app.py` are at the top level, not inside a subfolder).
2. In Render **Settings**:
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `gunicorn app:app`
   - **Environment Variables:**
     - `GEMINI_API_KEY` = your Google AI Studio API key
     - `GEMINI_MODEL` = `gemini-2.5-flash` (or your preferred Gemini model)
     - `SECRET_KEY` = a long random string
3. Click **Manual Deploy** → **Deploy latest commit**.
