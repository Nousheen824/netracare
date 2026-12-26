# NetraCare commands (Windows PowerShell, run from the `netracare` folder)

## Backend setup (once)
NOTES.md from iteration 2 says `..\venv\Scripts\activate`; on this machine the environment is `backend\.venv`.
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env          # skip if .env already exists, then add your key
```

## Run the backend
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload   # http://localhost:8000/docs
```

## Demo data and fixed test clock (optional, set before starting uvicorn)
```powershell
$env:NETRA_SEED="1"
$env:CLINIC_NOW="2026-11-02 10:00"
```

## Run the frontend
```powershell
cd frontend
npm install                      # first time only
npm run dev                      # http://localhost:5173
```

## Tests
```powershell
cd backend
python -m pytest
```

## Opt-in checks on the real model (use API quota)
```powershell
cd backend
.\.venv\Scripts\python scripts\check_red_flag_samples.py     # iteration 2 (optional: --delay 5)
.\.venv\Scripts\python scripts\score_chat.py                 # iteration 3 (optional: --delay 4)
```

## Iteration 3 only
```powershell
cd backend
.\.venv\Scripts\python scripts\build_index.py   # only after a document or EMBEDDING_MODEL changes
```

## Upgrading
Delete `backend\netracare.db` once (iteration 2 added columns, iteration 3 added `source` to urgent cases).

## Demo logins
- Patient: mobile `9000000001`, name `Asha Verma`
- Doctor: Dr. Anand Rao (D1) from the dropdown
- Staff: any name

