# Meridian Credit — Manual Local Startup Quick Guide

Follow these 4 steps to start **MySQL 8**, the **FastAPI Backend**, and the **Frontend UI** manually on Windows.

---

## 1. Start MySQL 8 Service (Port `3306`)

Run PowerShell (as Administrator if starting the service):

```powershell
Get-Service MySQL80
Start-Service MySQL80
```

*(Only needed once on fresh setup or after migrations — inside `loan-app-backend`):*

```powershell
cd "c:\Users\Dasari Shiva prasad\project_hackathon\PS_KMIT\Loan Check and eligility risk\loan-app-backend"
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe scripts\seed_demo_data.py --activate-dev-accounts
```

---

## 2. Start FastAPI Backend (Terminal 1 — Port `8001`)

```powershell
cd "c:\Users\Dasari Shiva prasad\project_hackathon\PS_KMIT\Loan Check and eligility risk\loan-app-backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
```

- Health Check: http://127.0.0.1:8001/health
- Swagger API Docs: http://127.0.0.1:8001/docs

---

## 3. Start Frontend Server (Terminal 2 — Port `5500`)

```powershell
cd "c:\Users\Dasari Shiva prasad\project_hackathon\PS_KMIT\Loan Check and eligility risk\frontend"
python -m http.server 5500 --bind 127.0.0.1
```

---

## 4. Open Meridian Credit in Browser

- **Web Application:** http://localhost:5500/?backend=http://127.0.0.1:8001
- **Stakeholder Entry:** Click **Get Started** → choose **Loan Officer**, **Credit Manager**, or **System Admin**
- **External ML Service (Render — always online, no local start needed):** https://loan-risk-api-g7ij.onrender.com

---

## Optional: Run All Automated Tests

```powershell
cd "c:\Users\Dasari Shiva prasad\project_hackathon\PS_KMIT\Loan Check and eligility risk\loan-app-backend"
.\.venv\Scripts\python.exe -m pytest -v
```
