# NetraCare: setup and run notes

All commands are PowerShell, starting from the `netracare` folder.

## One-time setup

### Backend
```
cd backend
python -m venv venv                  # skip if you already have the venv
..\venv\Scripts\activate             # venv sits in netracare\, one level up
pip install -r requirements.txt      # note the -r
```
If you create the venv inside `backend`, activate it with `.\venv\Scripts\activate`.

### Frontend
1. Install Node.js LTS from nodejs.org.
2. Close and reopen the terminal.
```
cd frontend
npm install
```

## Run every time

Terminal 1, backend (from `backend`, venv active):
```
uvicorn app.main:app --reload
```
- Must be `app.main:app`, not `main:app`.
- API: http://localhost:8000  |  Docs: http://localhost:8000/docs

Terminal 2, frontend (from `frontend`):
```
npm run dev
```
Open http://localhost:5173

## Optional settings (set before starting uvicorn)
```
$env:NETRA_SEED="1"                       # load demo appointments
$env:CLINIC_NOW="2026-11-02 10:00"        # fixed test clock (a Monday)
Remove-Item Env:NETRA_SEED, Env:CLINIC_NOW   # clear them
```

## Tests and build
```
cd backend
python -m pytest                          # expect 57 passed
cd ..\frontend
npm run build                             # type-check and build (not yet run)
```

## Demo logins (not real security)
| Role | Enter |
|---|---|
| Patient | Mobile 9000000001, name Asha Verma |
| Doctor | Pick Dr. Anand Rao from the dropdown |
| Staff | Any name, e.g. Reception |

## Mistakes and fixes
| Problem | Fix |
|---|---|
| No module named 'sqlmodel' | pip install -r requirements.txt (fastapi + uvicorn alone is not enough) |
| Could not import module "main" | uvicorn app.main:app --reload |
| pip install requirements.txt fails | Add -r: pip install -r requirements.txt |
| npm / node not recognised | Install Node.js, reopen the terminal |
| Stale database | Delete backend\netracare.db and restart (rebuilt from the CSVs) |


terminal 1- frontend
 http://localhost:5173/ -- localhost for dev
 
 
 .\.venv\Scripts\Activate.ps1 