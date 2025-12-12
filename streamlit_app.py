import streamlit as st
import sqlite3
from pathlib import Path
import pandas as pd
import datetime as dt
import numpy as np

APP_TITLE = "Job Search Intelligence System"
DB_PATH = Path(__file__).with_name("job_intel.sqlite3")

# ----------------------------
# DB helpers
# ----------------------------
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

def init_db():
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS companies (
        company_id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        website TEXT,
        location TEXT,
        notes TEXT,
        created_at TEXT NOT NULL
    );
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS contacts (
        contact_id INTEGER PRIMARY KEY AUTOINCREMENT,
        company_id INTEGER,
        name TEXT NOT NULL,
        title TEXT,
        email TEXT,
        source_url TEXT,
        notes TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY(company_id) REFERENCES companies(company_id) ON DELETE SET NULL
    );
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS applications (
        application_id INTEGER PRIMARY KEY AUTOINCREMENT,
        company_id INTEGER NOT NULL,
        role_title TEXT NOT NULL,
        role_type TEXT,
        location TEXT,
        job_url TEXT,
        stage TEXT NOT NULL,
        applied_date TEXT,
        last_updated TEXT NOT NULL,
        next_followup_date TEXT,
        next_followup_reason TEXT,
        priority INTEGER DEFAULT 3, -- 1 high, 5 low
        notes TEXT,
        FOREIGN KEY(company_id) REFERENCES companies(company_id) ON DELETE CASCADE
    );
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS interactions (
        interaction_id INTEGER PRIMARY KEY AUTOINCREMENT,
        application_id INTEGER NOT NULL,
        contact_id INTEGER,
        interaction_date TEXT NOT NULL,
        channel TEXT, -- email, linkedin, call, in-person, other
        outcome TEXT,
        notes TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY(application_id) REFERENCES applications(application_id) ON DELETE CASCADE,
        FOREIGN KEY(contact_id) REFERENCES contacts(contact_id) ON DELETE SET NULL
    );
    """)

    conn.commit()
    conn.close()

def now_iso():
    return dt.datetime.now().replace(microsecond=0).isoformat()

def to_date(s):
    if s in (None, "", "None"):
        return None
    try:
        return dt.date.fromisoformat(str(s))
    except Exception:
        return None

def df_query(q, params=None):
    conn = get_conn()
    df = pd.read_sql_query(q, conn, params=params or {})
    conn.close()
    return df

def exec_sql(q, params=None):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(q, params or {})
    conn.commit()
    conn.close()

def exec_many(q, rows):
    conn = get_conn()
    cur = conn.cursor()
    cur.executemany(q, rows)
    conn.commit()
    conn.close()

# ----------------------------
# Seed data (optional)
# ----------------------------
def maybe_seed():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM companies;")
    n = cur.fetchone()[0]
    conn.close()
    if n > 0:
        return

    seed_companies = [
        ("Garner", "https://www.garnerhealth.com", "NYC (Hybrid)", "Healthcare / benefits navigation"),
        ("Epic", "https://www.epic.com", "Madison, WI", "TSE / analytics adjacent"),
        ("Thermo Fisher Scientific", "https://www.thermofisher.com", "Buffalo/NYC", "Life sciences; large org"),
        ("Optum", "https://www.optum.com", "NYC / Remote", "Healthcare analytics / advisory"),
        ("Fanatics", "https://www.fanatics.com", "NYC (Hybrid)", "Sports commerce / data"),
    ]
    rows = [(n, w, l, notes, now_iso()) for (n, w, l, notes) in seed_companies]
    exec_many("INSERT INTO companies(name, website, location, notes, created_at) VALUES (?,?,?,?,?)", rows)

    companies = df_query("SELECT company_id, name FROM companies")
    cid = {r["name"]: int(r["company_id"]) for _, r in companies.iterrows()}

    seed_contacts = [
        (cid["Garner"], "Recruiting Team", "Recruiter", "", "", "Generic placeholder"),
        (cid["Optum"], "Networking Contact", "VP / Manager", "", "", "Add real contact details when you have them"),
    ]
    rows = [(c, n, t, e, u, notes, now_iso()) for (c, n, t, e, u, notes) in seed_contacts]
    exec_many("INSERT INTO contacts(company_id, name, title, email, source_url, notes, created_at) VALUES (?,?,?,?,?,?,?)", rows)

    seed_apps = [
        (cid["Garner"], "Analyst (Ops / Insights)", "Full-time", "NYC", "https://www.garnerhealth.com", "Prospecting", None, now_iso(), None, None, 2, "Start with outreach"),
        (cid["Epic"], "Technical Solutions Engineer", "Full-time", "Madison, WI", "https://www.epic.com", "Applied", (dt.date.today()-dt.timedelta(days=4)).isoformat(), now_iso(), (dt.date.today()+dt.timedelta(days=3)).isoformat(), "Follow up / check portal", 3, ""),
        (cid["Fanatics"], "Marketing Analytics Intern", "Internship", "NYC", "https://www.fanatics.com", "Networking", None, now_iso(), (dt.date.today()+dt.timedelta(days=2)).isoformat(), "Send LinkedIn message", 2, ""),
    ]
    exec_many("""
        INSERT INTO applications(
            company_id, role_title, role_type, location, job_url, stage, applied_date, last_updated,
            next_followup_date, next_followup_reason, priority, notes
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
    """, seed_apps)

    apps = df_query("SELECT application_id, role_title FROM applications ORDER BY application_id")
    app_ids = [int(x) for x in apps["application_id"].tolist()]
    seed_interactions = [
        (app_ids[1], None, (dt.date.today()-dt.timedelta(days=2)).isoformat(), "email", "confirmation", "Received application confirmation", now_iso()),
        (app_ids[2], None, (dt.date.today()-dt.timedelta(days=1)).isoformat(), "linkedin", "connected", "Sent message; waiting for reply", now_iso()),
    ]
    exec_many("""
        INSERT INTO interactions(application_id, contact_id, interaction_date, channel, outcome, notes, created_at)
        VALUES (?,?,?,?,?,?,?)
    """, seed_interactions)

# ----------------------------
# Analytics
# ----------------------------
STAGE_ORDER = [
    "Prospecting",
    "Networking",
    "Applied",
    "Phone Screen",
    "Interview",
    "Final Interview",
    "Offer",
    "Rejected",
    "Withdrawn",
]

TERMINAL_STAGES = {"Offer", "Rejected", "Withdrawn"}

def stage_funnel(df_apps: pd.DataFrame):
    # Count apps at/through each stage in a simple ordered funnel (non-terminal included)
    df = df_apps.copy()
    df["stage"] = df["stage"].fillna("Prospecting")
    counts = df["stage"].value_counts()
    funnel = []
    for s in STAGE_ORDER:
        funnel.append({"stage": s, "count": int(counts.get(s, 0))})
    return pd.DataFrame(funnel)

def add_time_metrics(df_apps: pd.DataFrame, df_inter: pd.DataFrame):
    df = df_apps.copy()
    if df.empty:
        df["days_since_applied"] = pd.Series(dtype="float")
        df["days_to_first_response"] = pd.Series(dtype="float")
        return df

    today = dt.date.today()

    def days_since(d):
        dd = to_date(d)
        return (today - dd).days if dd else np.nan

    df["days_since_applied"] = df["applied_date"].apply(days_since)

    # first response: first interaction_date after applied_date (or any interaction if applied_date missing)
    if df_inter.empty:
        df["days_to_first_response"] = np.nan
        return df

    df_inter2 = df_inter.copy()
    df_inter2["interaction_date"] = pd.to_datetime(df_inter2["interaction_date"], errors="coerce").dt.date

    first_inter = (df_inter2
        .sort_values(["application_id", "interaction_date"])
        .groupby("application_id", as_index=False)
        .first()[["application_id", "interaction_date"]]
        .rename(columns={"interaction_date":"first_interaction_date"})
    )

    df = df.merge(first_inter, on="application_id", how="left")

    def days_to_first(row):
        a = to_date(row.get("applied_date"))
        f = row.get("first_interaction_date")
        if pd.isna(f):
            return np.nan
        if a:
            return (f - a).days
        return np.nan

    df["days_to_first_response"] = df.apply(days_to_first, axis=1)
    return df

def overdue_followups(df_apps: pd.DataFrame):
    if df_apps.empty:
        return df_apps
    today = dt.date.today()
    df = df_apps.copy()
    df["next_followup_date"] = pd.to_datetime(df["next_followup_date"], errors="coerce").dt.date
    df = df[df["next_followup_date"].notna()]
    df = df[df["next_followup_date"] < today]
    return df.sort_values("next_followup_date")

# ----------------------------
# UI
# ----------------------------
def page_header():
    st.set_page_config(page_title=APP_TITLE, layout="wide")
    st.title(APP_TITLE)
    st.caption("A simple, local, analytics-focused tracker for applications, contacts, and follow-ups. Data lives in a local SQLite file next to this app.")

def sidebar_nav():
    return st.sidebar.radio(
        "Navigate",
        ["Dashboard", "Applications", "Companies", "Contacts", "Interactions", "Import/Export", "Settings"],
        index=0
    )

def pick_company():
    df = df_query("SELECT company_id, name FROM companies ORDER BY name;")
    if df.empty:
        st.warning("No companies yet. Add one first.")
        return None, None
    label_to_id = {row["name"]: int(row["company_id"]) for _, row in df.iterrows()}
    name = st.selectbox("Company", list(label_to_id.keys()))
    return name, label_to_id[name]

def pick_application():
    df = df_query("""
        SELECT a.application_id, c.name || ' — ' || a.role_title AS label
        FROM applications a
        JOIN companies c ON a.company_id = c.company_id
        ORDER BY a.last_updated DESC;
    """)
    if df.empty:
        st.warning("No applications yet. Add one first.")
        return None, None
    label_to_id = {row["label"]: int(row["application_id"]) for _, row in df.iterrows()}
    label = st.selectbox("Application", list(label_to_id.keys()))
    return label, label_to_id[label]

def dashboard():
    st.subheader("Overview")

    df_apps = df_query("""
        SELECT a.*, c.name AS company_name
        FROM applications a
        JOIN companies c ON a.company_id = c.company_id
    """)
    df_inter = df_query("SELECT * FROM interactions")

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Active applications", int(df_apps[~df_apps["stage"].isin(["Rejected","Withdrawn"])].shape[0]) if not df_apps.empty else 0)
    col2.metric("In interview", int(df_apps[df_apps["stage"].isin(["Phone Screen","Interview","Final Interview"])].shape[0]) if not df_apps.empty else 0)
    col3.metric("Offers", int(df_apps[df_apps["stage"].eq("Offer")].shape[0]) if not df_apps.empty else 0)
    col4.metric("Contacts", int(df_query("SELECT COUNT(*) AS n FROM contacts")["n"].iloc[0]) if not df_query("SELECT COUNT(*) AS n FROM contacts").empty else 0)

    st.divider()

    left, right = st.columns([1, 1])

    with left:
        st.markdown("### Funnel (by stage)")
        funnel = stage_funnel(df_apps)
        st.dataframe(funnel, use_container_width=True, hide_index=True)

    with right:
        st.markdown("### Follow-ups overdue")
        od = overdue_followups(df_apps)
        if od.empty:
            st.success("No overdue follow-ups 🎉")
        else:
            show = od[["company_name","role_title","stage","next_followup_date","next_followup_reason","priority"]].copy()
            st.dataframe(show, use_container_width=True, hide_index=True)

    st.divider()
    st.markdown("### Time metrics")
    dfm = add_time_metrics(df_apps, df_inter)
    if dfm.empty:
        st.info("Add applications and interactions to see time metrics.")
        return

    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Days since applied (summary)**")
        s = dfm["days_since_applied"].dropna()
        if s.empty:
            st.write("No applied dates yet.")
        else:
            st.write(pd.DataFrame({
                "metric":["mean","median","min","max"],
                "value":[float(s.mean()), float(s.median()), float(s.min()), float(s.max())]
            }))

    with c2:
        st.markdown("**Days to first response (summary)**")
        r = dfm["days_to_first_response"].dropna()
        if r.empty:
            st.write("No response data yet.")
        else:
            st.write(pd.DataFrame({
                "metric":["mean","median","min","max"],
                "value":[float(r.mean()), float(r.median()), float(r.min()), float(r.max())]
            }))

    st.markdown("### Recent activity")
    recent = df_query("""
        SELECT i.interaction_date, c.name AS company, a.role_title, i.channel, i.outcome, i.notes
        FROM interactions i
        JOIN applications a ON i.application_id = a.application_id
        JOIN companies c ON a.company_id = c.company_id
        ORDER BY i.interaction_date DESC, i.interaction_id DESC
        LIMIT 25;
    """)
    st.dataframe(recent, use_container_width=True, hide_index=True)

def applications_page():
    st.subheader("Applications")

    tabs = st.tabs(["View / Edit", "Add new"])
    with tabs[0]:
        df_apps = df_query("""
            SELECT a.application_id, c.name AS company, a.role_title, a.stage, a.applied_date,
                   a.next_followup_date, a.priority, a.last_updated
            FROM applications a
            JOIN companies c ON a.company_id = c.company_id
            ORDER BY a.last_updated DESC;
        """)
        st.dataframe(df_apps, use_container_width=True, hide_index=True)

        st.markdown("### Edit an application")
        label, app_id = pick_application()
        if app_id is None:
            return
        row = df_query("""
            SELECT a.*, c.name AS company_name
            FROM applications a
            JOIN companies c ON a.company_id = c.company_id
            WHERE a.application_id = :aid
        """, {"aid": app_id}).iloc[0]

        with st.form("edit_app"):
            st.write(f"**Company:** {row['company_name']}")
            role_title = st.text_input("Role title", value=row["role_title"] or "")
            role_type = st.text_input("Role type (e.g., Internship, Full-time)", value=row["role_type"] or "")
            location = st.text_input("Location", value=row["location"] or "")
            job_url = st.text_input("Job URL", value=row["job_url"] or "")
            stage = st.selectbox("Stage", STAGE_ORDER, index=max(0, STAGE_ORDER.index(row["stage"]) if row["stage"] in STAGE_ORDER else 0))
            applied_date = st.date_input("Applied date", value=to_date(row["applied_date"]) if row["applied_date"] else None)
            next_followup_date = st.date_input("Next follow-up date", value=to_date(row["next_followup_date"]) if row["next_followup_date"] else None)
            next_followup_reason = st.text_input("Next follow-up reason", value=row["next_followup_reason"] or "")
            priority = st.slider("Priority (1=highest, 5=lowest)", 1, 5, int(row["priority"] or 3))
            notes = st.text_area("Notes", value=row["notes"] or "", height=120)
            submitted = st.form_submit_button("Save changes")

        if submitted:
            exec_sql("""
                UPDATE applications
                SET role_title=:rt, role_type=:rty, location=:loc, job_url=:url, stage=:stg,
                    applied_date=:ad, next_followup_date=:nfd, next_followup_reason=:nfr,
                    priority=:pri, notes=:notes, last_updated=:lu
                WHERE application_id=:aid
            """, {
                "rt": role_title,
                "rty": role_type,
                "loc": location,
                "url": job_url,
                "stg": stage,
                "ad": applied_date.isoformat() if applied_date else None,
                "nfd": next_followup_date.isoformat() if next_followup_date else None,
                "nfr": next_followup_reason,
                "pri": int(priority),
                "notes": notes,
                "lu": now_iso(),
                "aid": int(app_id)
            })
            st.success("Saved.")

    with tabs[1]:
        st.markdown("### Add a new application")
        company_name, company_id = pick_company()
        if company_id is None:
            return
        with st.form("add_app"):
            role_title = st.text_input("Role title", value="")
            role_type = st.text_input("Role type", value="Full-time")
            location = st.text_input("Location", value="")
            job_url = st.text_input("Job URL", value="")
            stage = st.selectbox("Stage", STAGE_ORDER, index=0)
            applied_date = st.date_input("Applied date", value=None)
            next_followup_date = st.date_input("Next follow-up date", value=None)
            next_followup_reason = st.text_input("Next follow-up reason", value="")
            priority = st.slider("Priority (1=highest, 5=lowest)", 1, 5, 3)
            notes = st.text_area("Notes", value="", height=120)
            submitted = st.form_submit_button("Create application")

        if submitted:
            if not role_title.strip():
                st.error("Role title is required.")
            else:
                exec_sql("""
                    INSERT INTO applications(
                        company_id, role_title, role_type, location, job_url, stage, applied_date, last_updated,
                        next_followup_date, next_followup_reason, priority, notes
                    ) VALUES (:cid,:rt,:rty,:loc,:url,:stg,:ad,:lu,:nfd,:nfr,:pri,:notes)
                """, {
                    "cid": int(company_id),
                    "rt": role_title.strip(),
                    "rty": role_type.strip(),
                    "loc": location.strip(),
                    "url": job_url.strip(),
                    "stg": stage,
                    "ad": applied_date.isoformat() if applied_date else None,
                    "lu": now_iso(),
                    "nfd": next_followup_date.isoformat() if next_followup_date else None,
                    "nfr": next_followup_reason.strip(),
                    "pri": int(priority),
                    "notes": notes
                })
                st.success("Created.")
                st.info("Tip: Add an interaction (email/call/LinkedIn) to start tracking response time.")

def companies_page():
    st.subheader("Companies")
    tabs = st.tabs(["View / Edit", "Add new"])
    with tabs[0]:
        df = df_query("SELECT company_id, name, website, location, notes FROM companies ORDER BY name;")
        st.dataframe(df, use_container_width=True, hide_index=True)

        st.markdown("### Edit a company")
        name, cid = pick_company()
        if cid is None:
            return
        row = df_query("SELECT * FROM companies WHERE company_id=:cid", {"cid": cid}).iloc[0]

        with st.form("edit_company"):
            new_name = st.text_input("Name", value=row["name"] or "")
            website = st.text_input("Website", value=row["website"] or "")
            location = st.text_input("Location", value=row["location"] or "")
            notes = st.text_area("Notes", value=row["notes"] or "", height=120)
            submitted = st.form_submit_button("Save changes")

        if submitted:
            if not new_name.strip():
                st.error("Name is required.")
            else:
                exec_sql("""
                    UPDATE companies
                    SET name=:n, website=:w, location=:l, notes=:no
                    WHERE company_id=:cid
                """, {"n": new_name.strip(), "w": website.strip(), "l": location.strip(), "no": notes, "cid": int(cid)})
                st.success("Saved.")

    with tabs[1]:
        st.markdown("### Add a new company")
        with st.form("add_company"):
            name = st.text_input("Name", value="")
            website = st.text_input("Website", value="")
            location = st.text_input("Location", value="")
            notes = st.text_area("Notes", value="", height=120)
            submitted = st.form_submit_button("Create company")
        if submitted:
            if not name.strip():
                st.error("Name is required.")
            else:
                try:
                    exec_sql("INSERT INTO companies(name, website, location, notes, created_at) VALUES (?,?,?,?,?)",
                             (name.strip(), website.strip(), location.strip(), notes, now_iso()))
                    st.success("Created.")
                except Exception as e:
                    st.error(f"Could not create company: {e}")

def contacts_page():
    st.subheader("Contacts")
    tabs = st.tabs(["View / Edit", "Add new"])
    with tabs[0]:
        df = df_query("""
            SELECT ct.contact_id, c.name AS company, ct.name, ct.title, ct.email, ct.source_url, ct.notes
            FROM contacts ct
            LEFT JOIN companies c ON ct.company_id = c.company_id
            ORDER BY c.name, ct.name;
        """)
        st.dataframe(df, use_container_width=True, hide_index=True)

        st.markdown("### Edit a contact")
        df2 = df_query("""
            SELECT contact_id, (COALESCE(c.name,'(No company)') || ' — ' || ct.name) AS label
            FROM contacts ct
            LEFT JOIN companies c ON ct.company_id = c.company_id
            ORDER BY label;
        """)
        if df2.empty:
            st.info("No contacts yet.")
            return
        label_to_id = {row["label"]: int(row["contact_id"]) for _, row in df2.iterrows()}
        label = st.selectbox("Contact", list(label_to_id.keys()))
        contact_id = label_to_id[label]
        row = df_query("SELECT * FROM contacts WHERE contact_id=:id", {"id": contact_id}).iloc[0]

        with st.form("edit_contact"):
            # company selection
            companies = df_query("SELECT company_id, name FROM companies ORDER BY name;")
            company_names = ["(No company)"] + companies["name"].tolist()
            current_company = "(No company)"
            if pd.notna(row["company_id"]):
                current_company = companies.loc[companies["company_id"] == row["company_id"], "name"].iloc[0]
            company_sel = st.selectbox("Company", company_names, index=company_names.index(current_company))
            name = st.text_input("Name", value=row["name"] or "")
            title = st.text_input("Title", value=row["title"] or "")
            email = st.text_input("Email", value=row["email"] or "")
            source_url = st.text_input("Source/URL", value=row["source_url"] or "")
            notes = st.text_area("Notes", value=row["notes"] or "", height=120)
            submitted = st.form_submit_button("Save changes")

        if submitted:
            cid = None
            if company_sel != "(No company)":
                cid = int(companies.loc[companies["name"] == company_sel, "company_id"].iloc[0])
            exec_sql("""
                UPDATE contacts
                SET company_id=:cid, name=:n, title=:t, email=:e, source_url=:u, notes=:no
                WHERE contact_id=:id
            """, {"cid": cid, "n": name.strip(), "t": title.strip(), "e": email.strip(), "u": source_url.strip(), "no": notes, "id": int(contact_id)})
            st.success("Saved.")

    with tabs[1]:
        st.markdown("### Add a new contact")
        companies = df_query("SELECT company_id, name FROM companies ORDER BY name;")
        company_names = ["(No company)"] + companies["name"].tolist()
        with st.form("add_contact"):
            company_sel = st.selectbox("Company", company_names, index=0)
            name = st.text_input("Name", value="")
            title = st.text_input("Title", value="")
            email = st.text_input("Email", value="")
            source_url = st.text_input("Source/URL", value="")
            notes = st.text_area("Notes", value="", height=120)
            submitted = st.form_submit_button("Create contact")
        if submitted:
            if not name.strip():
                st.error("Name is required.")
            else:
                cid = None
                if company_sel != "(No company)":
                    cid = int(companies.loc[companies["name"] == company_sel, "company_id"].iloc[0])
                exec_sql("""
                    INSERT INTO contacts(company_id, name, title, email, source_url, notes, created_at)
                    VALUES (?,?,?,?,?,?,?)
                """, (cid, name.strip(), title.strip(), email.strip(), source_url.strip(), notes, now_iso()))
                st.success("Created.")

def interactions_page():
    st.subheader("Interactions")
    tabs = st.tabs(["View", "Add new"])
    with tabs[0]:
        df = df_query("""
            SELECT i.interaction_id, i.interaction_date, c.name AS company, a.role_title,
                   i.channel, i.outcome, i.notes
            FROM interactions i
            JOIN applications a ON i.application_id = a.application_id
            JOIN companies c ON a.company_id = c.company_id
            ORDER BY i.interaction_date DESC, i.interaction_id DESC;
        """)
        st.dataframe(df, use_container_width=True, hide_index=True)

    with tabs[1]:
        st.markdown("### Add an interaction")
        label, app_id = pick_application()
        if app_id is None:
            return

        # optional contact picker
        contacts = df_query("""
            SELECT ct.contact_id, (COALESCE(c.name,'(No company)') || ' — ' || ct.name) AS label
            FROM contacts ct
            LEFT JOIN companies c ON ct.company_id = c.company_id
            ORDER BY label;
        """)
        contact_labels = ["(No contact)"] + (contacts["label"].tolist() if not contacts.empty else [])

        with st.form("add_interaction"):
            interaction_date = st.date_input("Interaction date", value=dt.date.today())
            channel = st.selectbox("Channel", ["email","linkedin","call","in-person","other"], index=0)
            outcome = st.text_input("Outcome (short)", value="")
            contact_sel = st.selectbox("Contact (optional)", contact_labels, index=0)
            notes = st.text_area("Notes", value="", height=120)
            submitted = st.form_submit_button("Create interaction")

        if submitted:
            contact_id = None
            if contact_sel != "(No contact)" and not contacts.empty:
                contact_id = int(contacts.loc[contacts["label"] == contact_sel, "contact_id"].iloc[0])
            exec_sql("""
                INSERT INTO interactions(application_id, contact_id, interaction_date, channel, outcome, notes, created_at)
                VALUES (?,?,?,?,?,?,?)
            """, (int(app_id), contact_id, interaction_date.isoformat(), channel, outcome.strip(), notes, now_iso()))
            # bump application last_updated
            exec_sql("UPDATE applications SET last_updated=? WHERE application_id=?", (now_iso(), int(app_id)))
            st.success("Created.")
            st.info("Tip: This interaction is used to estimate 'time to first response'.")

def import_export_page():
    st.subheader("Import / Export")
    st.caption("Export your data to CSV at any time. Imports support clean 'replace-all' or 'append' workflows.")

    col1, col2 = st.columns(2)

    with col1:
        st.markdown("### Export")
        tables = {
            "companies": "SELECT * FROM companies",
            "contacts": "SELECT * FROM contacts",
            "applications": "SELECT * FROM applications",
            "interactions": "SELECT * FROM interactions",
        }
        table = st.selectbox("Choose table to export", list(tables.keys()), index=2)
        df = df_query(tables[table])
        st.download_button(
            label=f"Download {table}.csv",
            data=df.to_csv(index=False).encode("utf-8"),
            file_name=f"{table}.csv",
            mime="text/csv"
        )
        st.dataframe(df.head(50), use_container_width=True, hide_index=True)

    with col2:
        st.markdown("### Import")
        st.write("Upload a CSV that matches the chosen table's columns.")
        table2 = st.selectbox("Import into table", ["companies","contacts","applications","interactions"], index=2, key="import_table")
        mode = st.radio("Import mode", ["Append", "Replace all"], horizontal=True)
        file = st.file_uploader("CSV file", type=["csv"])
        if file is not None:
            df_in = pd.read_csv(file)
            st.write("Preview:")
            st.dataframe(df_in.head(20), use_container_width=True, hide_index=True)

            if st.button("Run import"):
                conn = get_conn()
                try:
                    if mode == "Replace all":
                        conn.execute("PRAGMA foreign_keys = OFF;")
                        conn.execute(f"DELETE FROM {table2};")
                        conn.execute("PRAGMA foreign_keys = ON;")
                    df_in.to_sql(table2, conn, if_exists="append", index=False)
                    conn.commit()
                    st.success("Import complete.")
                except Exception as e:
                    st.error(f"Import failed: {e}")
                finally:
                    conn.close()

def settings_page():
    st.subheader("Settings")
    st.write("Database file:", str(DB_PATH))
    if st.button("Initialize / repair database"):
        init_db()
        st.success("Database ready.")

    st.markdown("### Danger zone")
    st.warning("This will delete all records. This cannot be undone.")
    if st.button("Delete ALL data"):
        conn = get_conn()
        conn.execute("PRAGMA foreign_keys = OFF;")
        for t in ["interactions","applications","contacts","companies"]:
            conn.execute(f"DELETE FROM {t};")
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.commit()
        conn.close()
        st.success("All data deleted.")

# ----------------------------
# Main
# ----------------------------
def main():
    page_header()
    init_db()
    maybe_seed()

    page = sidebar_nav()

    if page == "Dashboard":
        dashboard()
    elif page == "Applications":
        applications_page()
    elif page == "Companies":
        companies_page()
    elif page == "Contacts":
        contacts_page()
    elif page == "Interactions":
        interactions_page()
    elif page == "Import/Export":
        import_export_page()
    elif page == "Settings":
        settings_page()

if __name__ == "__main__":
    main()
