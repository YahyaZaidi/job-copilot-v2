import os
import json
import sqlite3
from dotenv import load_dotenv
load_dotenv()
from datetime import datetime, date, timedelta
from flask import Flask, render_template, request, jsonify, redirect, url_for, Response, stream_with_context
from collections import defaultdict

app = Flask(__name__)
app.config['DATABASE'] = os.path.join(os.path.dirname(__file__), 'jobcopilot.db')


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_db():
    conn = sqlite3.connect(app.config['DATABASE'])
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    with get_db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS applications (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                company     TEXT    NOT NULL,
                role        TEXT    NOT NULL,
                job_url     TEXT,
                date_applied TEXT   NOT NULL,
                status      TEXT    NOT NULL DEFAULT 'Applied',
                notes       TEXT,
                cv_tips     TEXT,
                created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS cv (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                content     TEXT    NOT NULL,
                updated_at  TEXT    NOT NULL DEFAULT (datetime('now'))
            );
        """)


init_db()


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

STATUS_COLORS = {
    'Applied':   {'bg': '#F0F0F0', 'text': '#555555'},
    'Interview': {'bg': '#E8F0FE', 'text': '#1A56DB'},
    'Offer':     {'bg': '#DCFCE7', 'text': '#166534'},
    'Rejected':  {'bg': '#FEE2E2', 'text': '#991B1B'},
    'Ghosted':   {'bg': '#FFF3E0', 'text': '#B45309'},
}

STATUSES = list(STATUS_COLORS.keys())


def app_to_dict(row):
    d = dict(row)
    d['status_color'] = STATUS_COLORS.get(d['status'], STATUS_COLORS['Applied'])
    # Chase-up flag: Applied for 14+ days
    try:
        applied_date = datetime.strptime(d['date_applied'], '%Y-%m-%d').date()
        d['chase_up'] = (d['status'] == 'Applied') and ((date.today() - applied_date).days >= 14)
    except Exception:
        d['chase_up'] = False
    return d


# ---------------------------------------------------------------------------
# Routes — Pages
# ---------------------------------------------------------------------------

@app.route('/')
def dashboard():
    with get_db() as conn:
        apps = [app_to_dict(r) for r in conn.execute(
            "SELECT * FROM applications ORDER BY date_applied DESC LIMIT 10"
        ).fetchall()]
        total = conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
        interviews = conn.execute("SELECT COUNT(*) FROM applications WHERE status='Interview'").fetchone()[0]
        offers = conn.execute("SELECT COUNT(*) FROM applications WHERE status='Offer'").fetchone()[0]
        awaiting = conn.execute(
            "SELECT COUNT(*) FROM applications WHERE status='Applied'"
        ).fetchone()[0]
        response_rate = round((interviews + offers) / total * 100) if total else 0

        # Status breakdown counts
        status_counts = {s: 0 for s in STATUSES}
        for row in conn.execute("SELECT status, COUNT(*) as cnt FROM applications GROUP BY status").fetchall():
            if row['status'] in status_counts:
                status_counts[row['status']] = row['cnt']

        # Chart data: applications per month (last 6 months)
        monthly = conn.execute("""
            SELECT strftime('%Y-%m', date_applied) as month,
                   COUNT(*) as apps,
                   SUM(CASE WHEN status='Interview' THEN 1 ELSE 0 END) as interviews
            FROM applications
            GROUP BY month
            ORDER BY month DESC
            LIMIT 6
        """).fetchall()
        monthly = list(reversed(monthly))
        chart_labels = [r['month'] for r in monthly]
        chart_apps   = [r['apps'] for r in monthly]
        chart_ivs    = [r['interviews'] for r in monthly]

    return render_template('dashboard.html',
        apps=apps, total=total, interviews=interviews, awaiting=awaiting,
        response_rate=response_rate, status_counts=status_counts,
        total_for_bars=total,
        chart_labels=json.dumps(chart_labels),
        chart_apps=json.dumps(chart_apps),
        chart_ivs=json.dumps(chart_ivs),
        statuses=STATUSES, status_colors=STATUS_COLORS,
    )


@app.route('/applications')
def applications():
    status_filter = request.args.get('status', '')
    sort_by = request.args.get('sort', 'date_applied')
    sort_dir = request.args.get('dir', 'desc')

    allowed_sorts = {'date_applied', 'company', 'role', 'status', 'created_at'}
    if sort_by not in allowed_sorts:
        sort_by = 'date_applied'
    if sort_dir not in ('asc', 'desc'):
        sort_dir = 'desc'

    with get_db() as conn:
        if status_filter and status_filter in STATUSES:
            rows = conn.execute(
                f"SELECT * FROM applications WHERE status=? ORDER BY {sort_by} {sort_dir}",
                (status_filter,)
            ).fetchall()
        else:
            rows = conn.execute(
                f"SELECT * FROM applications ORDER BY {sort_by} {sort_dir}"
            ).fetchall()
        apps = [app_to_dict(r) for r in rows]

    return render_template('applications.html',
        apps=apps, statuses=STATUSES, status_colors=STATUS_COLORS,
        status_filter=status_filter, sort_by=sort_by, sort_dir=sort_dir,
    )


@app.route('/cv')
def cv_page():
    with get_db() as conn:
        cv_row = conn.execute("SELECT * FROM cv ORDER BY id DESC LIMIT 1").fetchone()
    return render_template('cv.html', cv=dict(cv_row) if cv_row else None)


@app.route('/analytics')
def analytics():
    with get_db() as conn:
        total = conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
        interviews = conn.execute("SELECT COUNT(*) FROM applications WHERE status IN ('Interview','Offer')").fetchone()[0]
        response_rate = round(interviews / total * 100) if total else 0

        status_counts = {s: 0 for s in STATUSES}
        for row in conn.execute("SELECT status, COUNT(*) as cnt FROM applications GROUP BY status").fetchall():
            if row['status'] in status_counts:
                status_counts[row['status']] = row['cnt']

        monthly = conn.execute("""
            SELECT strftime('%Y-%m', date_applied) as month,
                   COUNT(*) as apps,
                   SUM(CASE WHEN status IN ('Interview','Offer') THEN 1 ELSE 0 END) as responses
            FROM applications
            GROUP BY month
            ORDER BY month ASC
        """).fetchall()
        chart_labels = [r['month'] for r in monthly]
        chart_apps   = [r['apps'] for r in monthly]
        chart_resp   = [r['responses'] for r in monthly]

        # Weekly trend (last 8 weeks)
        weekly = conn.execute("""
            SELECT strftime('%Y-W%W', date_applied) as week,
                   COUNT(*) as apps
            FROM applications
            GROUP BY week
            ORDER BY week DESC
            LIMIT 8
        """).fetchall()
        weekly = list(reversed(weekly))
        week_labels = [r['week'] for r in weekly]
        week_apps   = [r['apps'] for r in weekly]

    return render_template('analytics.html',
        total=total, response_rate=response_rate,
        status_counts=status_counts, statuses=STATUSES,
        chart_labels=json.dumps(chart_labels),
        chart_apps=json.dumps(chart_apps),
        chart_resp=json.dumps(chart_resp),
        week_labels=json.dumps(week_labels),
        week_apps=json.dumps(week_apps),
    )


@app.route('/ai-tools')
def ai_tools():
    with get_db() as conn:
        apps_list = conn.execute(
            "SELECT id, company, role FROM applications ORDER BY date_applied DESC"
        ).fetchall()
    return render_template('ai_tools.html', apps_list=apps_list)


# ---------------------------------------------------------------------------
# API — Applications CRUD
# ---------------------------------------------------------------------------

@app.route('/api/applications', methods=['POST'])
def create_application():
    data = request.json or {}
    required = ('company', 'role', 'date_applied', 'status')
    if not all(data.get(k) for k in required):
        return jsonify({'error': 'Missing required fields'}), 400

    with get_db() as conn:
        cur = conn.execute(
            """INSERT INTO applications (company, role, job_url, date_applied, status, notes)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (data['company'], data['role'], data.get('job_url', ''),
             data['date_applied'], data['status'], data.get('notes', ''))
        )
        conn.commit()
        row = conn.execute("SELECT * FROM applications WHERE id=?", (cur.lastrowid,)).fetchone()
    return jsonify(app_to_dict(row)), 201


@app.route('/api/applications/<int:app_id>', methods=['PUT'])
def update_application(app_id):
    data = request.json or {}
    with get_db() as conn:
        row = conn.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()
        if not row:
            return jsonify({'error': 'Not found'}), 404
        fields = {**dict(row), **data}
        conn.execute(
            """UPDATE applications SET company=?, role=?, job_url=?, date_applied=?,
               status=?, notes=?, cv_tips=? WHERE id=?""",
            (fields['company'], fields['role'], fields.get('job_url', ''),
             fields['date_applied'], fields['status'], fields.get('notes', ''),
             fields.get('cv_tips', ''), app_id)
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()
    return jsonify(app_to_dict(updated))


@app.route('/api/applications/<int:app_id>', methods=['DELETE'])
def delete_application(app_id):
    with get_db() as conn:
        conn.execute("DELETE FROM applications WHERE id=?", (app_id,))
        conn.commit()
    return jsonify({'ok': True})


@app.route('/api/applications/<int:app_id>/status', methods=['PUT'])
def update_status(app_id):
    data = request.json or {}
    new_status = data.get('status')
    if new_status not in STATUSES:
        return jsonify({'error': 'Invalid status'}), 400
    with get_db() as conn:
        conn.execute("UPDATE applications SET status=? WHERE id=?", (new_status, app_id))
        conn.commit()
        row = conn.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()
    return jsonify(app_to_dict(row))


@app.route('/api/applications/<int:app_id>/tips', methods=['PUT'])
def save_tips(app_id):
    data = request.json or {}
    tips = data.get('tips', '')
    with get_db() as conn:
        conn.execute("UPDATE applications SET cv_tips=? WHERE id=?", (tips, app_id))
        conn.commit()
    return jsonify({'ok': True})


@app.route('/api/applications/<int:app_id>', methods=['GET'])
def get_application(app_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()
    if not row:
        return jsonify({'error': 'Not found'}), 404
    return jsonify(app_to_dict(row))


# ---------------------------------------------------------------------------
# API — CV
# ---------------------------------------------------------------------------

@app.route('/api/cv', methods=['POST'])
def save_cv():
    data = request.json or {}
    content = data.get('content', '').strip()
    if not content:
        return jsonify({'error': 'CV content is empty'}), 400
    with get_db() as conn:
        conn.execute("DELETE FROM cv")
        conn.execute(
            "INSERT INTO cv (content, updated_at) VALUES (?, datetime('now'))",
            (content,)
        )
        conn.commit()
        row = conn.execute("SELECT * FROM cv ORDER BY id DESC LIMIT 1").fetchone()
    return jsonify(dict(row))


# ---------------------------------------------------------------------------
# API — PDF extraction
# ---------------------------------------------------------------------------

@app.route('/api/cv/extract-pdf', methods=['POST'])
def extract_pdf():
    if 'file' not in request.files:
        return jsonify({'error': 'No file uploaded'}), 400
    f = request.files['file']
    if not f.filename.lower().endswith('.pdf'):
        return jsonify({'error': 'File must be a PDF'}), 400
    try:
        import pdfplumber, io
        data = f.read()
        text_parts = []
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    text_parts.append(t)
        text = '\n\n'.join(text_parts).strip()
        if not text:
            return jsonify({'error': 'Could not extract text from this PDF. Try pasting the text manually.'}), 422
        return jsonify({'text': text})
    except Exception as e:
        return jsonify({'error': f'PDF extraction failed: {str(e)}'}), 500


# ---------------------------------------------------------------------------
# API — AI Streaming
# ---------------------------------------------------------------------------

def get_cv_content():
    with get_db() as conn:
        row = conn.execute("SELECT content FROM cv ORDER BY id DESC LIMIT 1").fetchone()
    return row['content'] if row else None


@app.route('/api/ai/cover-letter', methods=['POST'])
def stream_cover_letter():
    data = request.json or {}
    job_description = data.get('job_description', '').strip()
    app_id = data.get('app_id')

    if not job_description:
        return jsonify({'error': 'Job description is required'}), 400

    api_key = os.environ.get('ANTHROPIC_API_KEY')
    if not api_key:
        return jsonify({'error': 'ANTHROPIC_API_KEY environment variable is not set'}), 500

    cv_content = get_cv_content()
    if not cv_content:
        return jsonify({'error': 'No CV uploaded. Please upload your CV first on the My CV page.'}), 400

    app_context = ''
    if app_id:
        with get_db() as conn:
            row = conn.execute("SELECT company, role FROM applications WHERE id=?", (app_id,)).fetchone()
        if row:
            app_context = f"The role is {row['role']} at {row['company']}.\n\n"

    prompt = f"""You are a professional career coach. Write a compelling, personalized cover letter.

CV / Resume:
{cv_content}

{app_context}Job Description:
{job_description}

Write a professional cover letter that:
- Is tailored specifically to this job description
- Highlights relevant experience from the CV
- Is concise (3-4 paragraphs)
- Has a professional but engaging tone
- Starts with "Dear Hiring Manager,"
- Ends with "Yours sincerely," and a placeholder for the name

Output only the cover letter text, nothing else."""

    def generate():
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            with client.messages.stream(
                model="claude-opus-4-6",
                max_tokens=1024,
                messages=[{"role": "user", "content": prompt}]
            ) as stream:
                for text in stream.text_stream:
                    yield f"data: {json.dumps({'text': text})}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'error': str(e)})}\n\n"

    return Response(
        stream_with_context(generate()),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no',
        }
    )


@app.route('/api/ai/cv-tips', methods=['POST'])
def stream_cv_tips():
    data = request.json or {}
    job_description = data.get('job_description', '').strip()

    if not job_description:
        return jsonify({'error': 'Job description is required'}), 400

    api_key = os.environ.get('ANTHROPIC_API_KEY')
    if not api_key:
        return jsonify({'error': 'ANTHROPIC_API_KEY environment variable is not set'}), 500

    cv_content = get_cv_content()
    if not cv_content:
        return jsonify({'error': 'No CV uploaded. Please upload your CV first on the My CV page.'}), 400

    prompt = f"""You are a professional CV/resume coach. Analyze this CV against the job description and provide exactly 5 specific, actionable tips to improve the CV for this role.

CV / Resume:
{cv_content}

Job Description:
{job_description}

Provide exactly 5 numbered tips. Each tip should be:
- Specific (mention exact skills, keywords, or sections from the job description)
- Actionable (tell them exactly what to add, change, or emphasize)
- Concise (2-3 sentences max per tip)

Format:
1. [Tip title]: [Explanation]
2. [Tip title]: [Explanation]
...

Output only the 5 tips, nothing else."""

    def generate():
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            with client.messages.stream(
                model="claude-opus-4-6",
                max_tokens=800,
                messages=[{"role": "user", "content": prompt}]
            ) as stream:
                for text in stream.text_stream:
                    yield f"data: {json.dumps({'text': text})}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'error': str(e)})}\n\n"

    return Response(
        stream_with_context(generate()),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no',
        }
    )


if __name__ == '__main__':
    app.run(debug=True, port=8080)
