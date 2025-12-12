# Job Search Intelligence System (Local Streamlit App)

A lightweight, **local** job search tracker that keeps your data in a SQLite file and shows:
- Stage funnel (Prospecting → Offer)
- Overdue follow-ups
- Time metrics (days since applied, time-to-first-response)
- Recent interactions

## Quick Start

1) Install Python 3.10+ (recommended).

2) Install dependencies:
```bash
pip install -r requirements.txt
```

3) Run:
```bash
streamlit run streamlit_app.py
```

Your data is stored locally in `job_intel.sqlite3` (created automatically).

## Workflow (simple + “hands off”)

- Add Companies
- Add Applications (with stage + follow-up date)
- Add Interactions (email/call/LinkedIn) → this powers response-time metrics
- Use Dashboard to see what’s overdue and how you’re converting

## Import/Export

Use the **Import/Export** page to download your data as CSV or import CSV back in.
- **Append**: adds rows
- **Replace all**: clears the table then imports

## Notes

- If you want this to match your Google Sheets headers exactly, export `contacts.csv` and format columns there.
- You can keep this in Dropbox/Google Drive for sync, but be careful running the DB from multiple computers simultaneously.
