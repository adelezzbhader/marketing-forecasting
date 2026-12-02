# Marketing Forecasting & ML Web Application

**Forecast Studio** is an end-to-end, local-first marketing analytics project. It includes a web application that turns marketing CSV/XLSX data into validated KPIs, plain-language business insights, and an automatically selected time-series forecast with downloadable dashboard reports, plus a **Power BI dashboard** (`المشروع.pbix`) for interactive executive/product/marketing analysis.

> **Arabic guide (pages, buttons, code):** [GUIDE_AR.md](GUIDE_AR.md)  
> **Project summary:** [Project Description.docx](Project%20Description.docx)  
> **Full technical documentation:** [Project Documentation.docx](Project%20Documentation.docx)

## What the project includes

### Web app (Forecast Studio)
- **Upload & validate**: Upload up to 5 datasets (CSV/XLSX) or load bundled demo data. Auto-detects dataset type, allows remapping, validates quality, and shows blocking issues.
- **Business insights**: KPI cards, monthly revenue chart, top categories/channels, and a generated business story (headline, summary, highlights, watchouts, recommendations).
- **Auto best-model forecasting**: Trains available models on chronological splits, selects the best model by validation WAPE (with a small baseline-preference rule), and produces holdout metrics when possible.
- **Dashboard report**: Forecast chart with 80%/95% intervals, reliability notes, model comparison, and caveats.
- **Exports**: Colored 2-page **PDF dashboard** (ReportLab + Matplotlib) and styled **Excel workbook** (OpenPyXL) with KPI cards, charts, and supporting sheets.

### Power BI dashboard (`المشروع.pbix`)
- **Executive Overview**: KPI cards (Revenue, Transactions, Quantity, Avg Transaction Value), revenue by country, monthly revenue trend, customer loyalty, and product/category pivot with slicers.
- **Product**: Revenue/customers by brand, category, country, and acquisition channel.
- **Marketing**: Expected uplift by channel, events by traffic source/device type/event type, with marketing slicers.

## Simplified workflow (UI)

1. **Upload data** (`/upload`) — Add files or use demo data. Fix mapping/validation issues until ready.
2. **Insights** (`/insights`) — Review KPIs and business story, choose horizon (30/60/90 days), then click **Train the best model**.
3. **Forecast report** (`/report`) — Watch progress, review the dashboard report, download PDF/Excel.

Legacy routes redirect: `/configure` → `/insights`; `/training`, `/results`, `/export` → `/report`.

## Tech stack

| Layer | Tools |
|---|---|
| Backend | Python, FastAPI, Uvicorn, Pandas, NumPy, scikit-learn, statsmodels, SciPy |
| Exports | ReportLab, Matplotlib, OpenPyXL |
| Frontend | React 19, TypeScript, Vite, React Router, Recharts |
| BI Dashboard | Microsoft Power BI Desktop (`.pbix`) |
| Testing | Pytest, httpx |

## Model catalog (backend)

The engine supports chronological training/evaluation for:

- **Baselines**: Naive, Seasonal Naive, Moving Average
- **Statistical**: ETS (Exponential Smoothing), ARIMA/SARIMA
- **Machine learning**: Ridge Regression, Random Forest, Gradient Boosting

The simplified UI always sends `models: ["auto"]` with `use_auto_selection: true`. The engine evaluates available models on a validation window and keeps the most accurate one by validation WAPE; a simpler baseline is preferred only when improvement is under ~0.5%.

## Repository structure

```text
.
├── backend/                  # FastAPI app, ML engine, exports, tests
│   ├── app/                  # API, pipeline, engine, insights, exports, store, schemas...
│   ├── tests/                # Pytest tests
│   ├── requirements.txt
│   └── storage/              # Runtime sessions/uploads/jobs (generated; ignored by git)
├── frontend/                 # React + Vite + TypeScript app
│   ├── src/
│   └── dist/                 # Production build served by FastAPI (generated)
├── transactions.csv          # Bundled demo dataset
├── events.csv
├── campaigns.csv
├── products.csv
├── customers.csv
├── المشروع.pbix              # Power BI dashboard (Executive/Product/Marketing)
├── GUIDE_AR.md               # Arabic detailed guide
├── Project Description.docx  # Short project description
├── Project Documentation.docx# Full project documentation
├── start.bat                 # Windows start script
└── start.ps1                 # PowerShell start script
```

## Prerequisites

- Python 3.11+ (tested with newer 3.x)
- Node.js 18+ (tested with Node 22)
- Microsoft Power BI Desktop (optional, to open `المشروع.pbix`)

## Setup

### Backend

```bash
cd backend
pip install -r requirements.txt
```

### Frontend

```bash
cd frontend
npm install
npm run build
```

## Run

### Recommended (FastAPI serves frontend build)

```bash
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --loop app.loop:selector_loop_factory
```

Open http://127.0.0.1:8000

### Windows convenience scripts

From repo root:

```powershell
.\start.ps1
```

or

```bat
start.bat
```

These scripts build the frontend if `frontend/dist` is missing, then start the backend.

### Frontend dev mode

```bash
cd frontend
npm run dev   # http://localhost:5173
```

> **Windows note**: `--loop app.loop:selector_loop_factory` avoids noisy `WinError 64` asyncio tracebacks on some Python 3.14 Windows setups; it does not change application behavior.

## Testing

Backend tests:

```bash
cd backend
python -m pytest tests -q
```

Frontend build/typecheck:

```bash
cd frontend
npm run build
```

## API

With the server running, visit Swagger UI: http://127.0.0.1:8000/docs

Main endpoint groups:

- **Health**: `GET /api/health`
- **Upload/sessions**: `POST /api/upload`, `POST /api/demo`, `GET/DELETE /api/sessions/{id}`, mapping/validation/preview endpoints
- **Insights**: `GET /api/sessions/{id}/insights`
- **Forecast**: `POST /api/forecast/configure`, `POST /api/forecast/train`, `GET /api/forecast/jobs/{id}`, `GET /api/forecast/results/{id}`
- **Exports**: `GET /api/forecast/export/{job_id}/{kind}` (`report_pdf`, `forecast_excel`, etc.)

## Notes and caveats

- Revenue uses `transactions.gross_revenue`; refunds are excluded in the simplified flow.
- Missing periods are never silently zero-filled; missing/outlier handling is explicit and reported.
- Prediction intervals are **uncertainty ranges**, not guaranteed min/max.
- `expected_uplift` from campaigns is treated as a planning assumption only.
- Forecasts are trained/evaluated from uploaded data (no mocks/hardcoded predictions).
- Sessions and jobs are stored locally under `backend/storage/`.
- `events.csv` (~84MB) and `المشروع.pbix` (~54MB) are large files; GitHub accepts them under the 100MB file limit, but Git LFS is recommended if the repo grows further.
- The project is designed for local/demo and technical review; production multi-user hardening is out of scope.

## Documentation

- [Project Description.docx](Project%20Description.docx) — short overview.
- [Project Documentation.docx](Project%20Documentation.docx) — full technical/project documentation.
- [GUIDE_AR.md](GUIDE_AR.md) — Arabic step-by-step guide.