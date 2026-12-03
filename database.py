import os
import sqlite3
from flask import g
from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
DB_PATH = os.path.join(INSTANCE_DIR, "wic.db")
UPLOAD_DIR = os.path.join(INSTANCE_DIR, "uploads")

SCHEMA = """
CREATE TABLE IF NOT EXISTS terms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('student','adviser','office','cashier','registrar','admin')),
    full_name TEXT NOT NULL,
    position TEXT NOT NULL DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS departments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    level_type TEXT NOT NULL CHECK(level_type IN ('SHS','College'))
);
CREATE TABLE IF NOT EXISTS sections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    department_id INTEGER NOT NULL REFERENCES departments(id),
    year_level TEXT NOT NULL,
    name TEXT NOT NULL,
    UNIQUE(department_id, year_level, name)
);
CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER UNIQUE NOT NULL REFERENCES users(id),
    student_no TEXT UNIQUE NOT NULL,
    department_id INTEGER NOT NULL REFERENCES departments(id),
    year_level TEXT NOT NULL,
    section_id INTEGER NOT NULL REFERENCES sections(id)
);
CREATE TABLE IF NOT EXISTS adviser_assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    department_id INTEGER NOT NULL REFERENCES departments(id),
    year_level TEXT,
    UNIQUE(user_id, department_id, year_level)
);
CREATE TABLE IF NOT EXISTS offices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    step_no INTEGER UNIQUE NOT NULL,
    name TEXT NOT NULL,
    user_id INTEGER REFERENCES users(id),
    requirements TEXT NOT NULL DEFAULT '',
    sample_file TEXT
);
CREATE TABLE IF NOT EXISTS clearances (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id),
    term_id INTEGER NOT NULL REFERENCES terms(id),
    status TEXT NOT NULL DEFAULT 'in_progress',
    current_step INTEGER NOT NULL DEFAULT 1,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(student_id, term_id)
);
CREATE TABLE IF NOT EXISTS clearance_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    clearance_id INTEGER NOT NULL REFERENCES clearances(id),
    step_no INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'locked',
    remarks TEXT NOT NULL DEFAULT '',
    deficiency TEXT NOT NULL DEFAULT '',
    hold_reason TEXT NOT NULL DEFAULT '',
    submitted_at TEXT,
    reviewed_at TEXT,
    reviewed_by INTEGER REFERENCES users(id),
    UNIQUE(clearance_id, step_no)
);
CREATE TABLE IF NOT EXISTS uploads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    step_id INTEGER NOT NULL REFERENCES clearance_steps(id),
    uploaded_by INTEGER NOT NULL REFERENCES users(id),
    stored_name TEXT NOT NULL,
    original_name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('student','staff')),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cor_subjects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id),
    term_id INTEGER NOT NULL REFERENCES terms(id),
    code TEXT NOT NULL,
    title TEXT NOT NULL,
    units REAL NOT NULL DEFAULT 0,
    schedule TEXT NOT NULL DEFAULT '',
    room TEXT NOT NULL DEFAULT '',
    faculty TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS tuition_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id),
    term_id INTEGER NOT NULL REFERENCES terms(id),
    entry_type TEXT NOT NULL CHECK(entry_type IN ('assessment','payment','adjustment')),
    description TEXT NOT NULL,
    amount REAL NOT NULL,
    reference TEXT NOT NULL DEFAULT '',
    created_by INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS doc_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id),
    term_id INTEGER NOT NULL REFERENCES terms(id),
    doc_type TEXT NOT NULL,
    purpose TEXT NOT NULL,
    tracking_code TEXT UNIQUE NOT NULL,
    status TEXT NOT NULL DEFAULT 'Pending',
    remarks TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT,
    updated_by INTEGER REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS enrollments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id),
    term_id INTEGER NOT NULL REFERENCES terms(id),
    status TEXT NOT NULL DEFAULT 'ready' CHECK(status IN ('ready','enrolled')),
    reference_code TEXT UNIQUE NOT NULL,
    approved_by INTEGER REFERENCES users(id),
    approved_at TEXT,
    override INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE(student_id, term_id)
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    message TEXT NOT NULL,
    link TEXT NOT NULL DEFAULT '/',
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id INTEGER,
    actor_role TEXT NOT NULL DEFAULT 'system',
    action TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_app_db(app):
    @app.before_request
    def _open():
        g.db = connect()

    @app.teardown_appcontext
    def _close(exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()


def query(sql, args=(), one=False):
    cur = g.db.execute(sql, args)
    rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


def execute(sql, args=()):
    cur = g.db.execute(sql, args)
    g.db.commit()
    return cur.lastrowid


# ---------------------------------------------------------------- sample PDFs
def _pdf_bytes(title, lines):
    """Minimal valid single-page PDF (pure Python, no external deps)."""
    def esc(s):
        return str(s).replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
    stream = "BT /F1 16 Tf 50 780 Td (%s) Tj ET\n" % esc(title)
    y = 748
    for ln in lines:
        stream += "BT /F1 10 Tf 50 %d Td (%s) Tj ET\n" % (y, esc(ln))
        y -= 16
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] "
        "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        "<< /Length %d >>\nstream\n%sendstream" % (len(stream), stream),
    ]
    out = "%PDF-1.4\n"
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out.encode("latin-1")))
        out += "%d 0 obj\n%s\nendobj\n" % (i, o)
    xref = len(out.encode("latin-1"))
    out += "xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += "%010d 00000 n \n" % off
    out += "trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)
    return out.encode("latin-1")


def _write_sample(name, title, lines):
    path = os.path.join(UPLOAD_DIR, name)
    with open(path, "wb") as f:
        f.write(_pdf_bytes(title, lines))
    return name


# ---------------------------------------------------------------- seed data
OFFICE_DEFS = [
    (1, "Subject Teachers Signature",
     "Upload your signed Grade/Requirement Card or the Subject Teacher Clearance slip covering ALL subjects. "
     "Ensure teacher name and signature are visible."),
    (2, "Cashier",
     "Upload your latest Official Receipt or Statement of Account. Tuition balance must be settled or "
     "covered by an approved promissory arrangement."),
    (3, "Libraries/Property Custodian",
     "Upload the Library / Property Clearance Form showing all borrowed books and school property returned."),
    (4, "Academic Affair Officer",
     "Upload the Academic Affairs checklist (grades encoding, subject deficiencies, and academic records verified)."),
    (5, "Processing Officer",
     "Upload the Processing Officer form with complete enrollment documentary requirements (Form 137/138, PSA, ID photos)."),
    (6, "Guidance Marketing Officer",
     "Upload the Guidance exit interview slip / Good Moral recommendation and Marketing survey accomplishment form."),
    (7, "Registrar SHS Coordinator",
     "Upload the Registrar SHS Coordinator verification slip. All previous offices must be approved first."),
    (8, "School Administrator",
     "Final review by the School Administrator. Upload any endorsement letter if required; otherwise the "
     "administrator verifies the complete digital record."),
]

SHS_SUBJECTS = [
    ("ORCOM01", "Oral Communication", 1, "MWF 08:00-09:00", "Rm 201", "L. Ramos"),
    ("GENMATH01", "General Mathematics", 1, "MWF 09:00-10:00", "Rm 202", "J. Cruz"),
    ("UCSP01", "Understanding Culture, Society & Politics", 1, "TTh 08:00-09:30", "Rm 203", "M. Reyes"),
    ("EARTH01", "Earth and Life Science", 1, "TTh 10:00-11:30", "Lab 1", "A. Santos"),
    ("PEH01", "Physical Education and Health 1", 1, "F 13:00-15:00", "Gym", "C. Diaz"),
]
COLLEGE_SUBJECTS = {
    "BSIS": [
        ("CC101", "Introduction to Computing", 3, "MWF 08:00-09:00", "CL 1", "J. Cruz"),
        ("IS101", "Information Management", 3, "MWF 10:00-11:00", "CL 2", "R. Tan"),
        ("MATHMW", "Mathematics in the Modern World", 3, "TTh 08:00-09:30", "Rm 301", "E. Lim"),
        ("NSTP1", "National Service Training Program 1", 3, "SAT 08:00-11:00", "Rm 302", "P. Go"),
        ("PE1", "Physical Education 1", 2, "F 13:00-15:00", "Gym", "C. Diaz"),
    ],
    "BSIT": [
        ("CC102", "Computer Programming 2", 3, "MWF 09:00-10:00", "CL 1", "J. Cruz"),
        ("IT101", "Discrete Structures", 3, "TTh 09:30-11:00", "Rm 303", "R. Tan"),
        ("GEC04", "Purposive Communication", 3, "MWF 11:00-12:00", "Rm 304", "M. Reyes"),
        ("NSTP1", "National Service Training Program 1", 3, "SAT 08:00-11:00", "Rm 302", "P. Go"),
        ("PE1", "Physical Education 1", 2, "F 13:00-15:00", "Gym", "C. Diaz"),
    ],
    "BSBA": [
        ("BA101", "Principles of Management", 3, "MWF 08:00-09:00", "Rm 401", "S. Uy"),
        ("ACCT1", "Basic Accounting", 3, "MWF 10:00-11:00", "Rm 402", "G. Chua"),
        ("ECON1", "Microeconomics", 3, "TTh 08:00-09:30", "Rm 403", "S. Uy"),
        ("NSTP1", "National Service Training Program 1", 3, "SAT 08:00-11:00", "Rm 302", "P. Go"),
        ("PE1", "Physical Education 1", 2, "F 13:00-15:00", "Gym", "C. Diaz"),
    ],
}


def seed_if_empty():
    os.makedirs(INSTANCE_DIR, exist_ok=True)
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    fresh = not os.path.exists(DB_PATH)
    conn = connect()
    conn.executescript(SCHEMA)
    conn.commit()
    if not fresh and conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
        conn.close()
        return
    _seed(conn)
    conn.close()


def reseed():
    """Admin demo reset: wipe DB + uploads, then re-seed."""
    import shutil
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    shutil.rmtree(UPLOAD_DIR, ignore_errors=True)
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    conn = connect()
    conn.executescript(SCHEMA)
    _seed(conn)
    conn.close()


def _seed(conn):
    ex = conn.execute
    NOW = "2026-11-20 09:00:00"

    ex("INSERT INTO terms(name,is_active) VALUES('SY 2025-2026 | 2nd Semester',0)")
    ex("INSERT INTO terms(name,is_active) VALUES('SY 2026-2027 | 1st Semester',1)")
    ARCH, ACTIVE = 1, 2

    def user(username, pw, role, name, position=""):
        cur = ex("INSERT INTO users(username,password_hash,role,full_name,position,created_at) "
                 "VALUES(?,?,?,?,?,?)",
                 (username, generate_password_hash(pw), role, name, position, NOW))
        return cur.lastrowid

    admin_id = user("admin", "admin123", "admin", "System Administrator", "System Administrator")
    school_id = user("schooladmin", "admin123", "admin", "Dr. Corazon Villanueva", "School Administrator")
    registrar_id = user("registrar", "registrar123", "registrar", "Ms. Teresa Aquino", "College Registrar")
    adviser1 = user("adviser1", "teacher123", "adviser", "Ms. Liza Ramos", "SHS Class Adviser / Subject Teacher")
    adviser2 = user("adviser2", "teacher123", "adviser", "Mr. Joel Cruz", "College Adviser / Subject Teacher")
    cashier_id = user("cashier", "cashier123", "cashier", "Ms. Grace Bautista", "Cashier")
    library_id = user("library", "office123", "office", "Mr. Noel Garcia", "Library / Property Custodian")
    academic_id = user("academic", "office123", "office", "Ms. Irene Salazar", "Academic Affair Officer")
    process_id = user("processing", "office123", "office", "Mr. Mark Anthony Lopez", "Processing Officer")
    guidance_id = user("guidance", "office123", "office", "Ms. Faith Navarro", "Guidance Marketing Officer")
    regcoord_id = user("regcoord", "office123", "office", "Ms. Rowena David", "Registrar SHS Coordinator")

    office_users = {2: cashier_id, 3: library_id, 4: academic_id,
                    5: process_id, 6: guidance_id, 7: regcoord_id}
    for step_no, name, req in OFFICE_DEFS:
        sample = _write_sample(
            f"office-sample-{step_no}.pdf",
            f"WIC SAMPLE FORM - Step {step_no}",
            [name, "", "This is a downloadable sample/template form for students.",
             "Fill out all fields, secure the required signature, then scan or",
             "photograph the completed form and upload it in your Student Portal.",
             "", "Accepted formats: PDF, JPG, JPEG, PNG (max 5 MB)."])
        ex("INSERT INTO offices(step_no,name,user_id,requirements,sample_file) VALUES(?,?,?,?,?)",
           (step_no, name, office_users.get(step_no), req, sample))

    depts = {}
    for name, lvl in [("STEM", "SHS"), ("ABM", "SHS"), ("HUMSS", "SHS"), ("TVL", "SHS"),
                      ("BSIS", "College"), ("BSIT", "College"), ("BSBA", "College")]:
        cur = ex("INSERT INTO departments(name,level_type) VALUES(?,?)", (name, lvl))
        depts[name] = (cur.lastrowid, lvl)

    for dname, (did, lvl) in depts.items():
        years = ["Grade 11", "Grade 12"] if lvl == "SHS" else \
                ["1st Year", "2nd Year", "3rd Year", "4th Year"]
        for y in years:
            ex("INSERT INTO sections(department_id,year_level,name) VALUES(?,?,?)", (did, y, "A"))

    for dname in ("STEM", "ABM", "HUMSS", "TVL"):
        ex("INSERT INTO adviser_assignments(user_id,department_id,year_level) VALUES(?,?,NULL)",
           (adviser1, depts[dname][0]))
    for dname in ("BSIS", "BSIT", "BSBA"):
        ex("INSERT INTO adviser_assignments(user_id,department_id,year_level) VALUES(?,?,NULL)",
           (adviser2, depts[dname][0]))

    def section_id(dept, year):
        return ex("SELECT id FROM sections WHERE department_id=? AND year_level=? AND name='A'",
                  (depts[dept][0], year)).fetchone()[0]

    def student(no, name, dept, year, balance, fee):
        uid = user(no, "student123", "student", name, "Student")
        cur = ex("INSERT INTO students(user_id,student_no,department_id,year_level,section_id) "
                 "VALUES(?,?,?,?,?)", (uid, no, depts[dept][0], year, section_id(dept, year)))
        sid = cur.lastrowid
        subjects = SHS_SUBJECTS if depts[dept][1] == "SHS" else COLLEGE_SUBJECTS[dept]
        for t in (ARCH, ACTIVE):
            for code, title, units, sched, room, fac in subjects:
                ex("INSERT INTO cor_subjects(student_id,term_id,code,title,units,schedule,room,faculty) "
                   "VALUES(?,?,?,?,?,?,?,?)", (sid, t, code, title, units, sched, room, fac))
            ex("INSERT INTO tuition_entries(student_id,term_id,entry_type,description,amount,reference,created_by,created_at) "
               "VALUES(?,?,?,?,?,?,?,?)",
               (sid, ACTIVE, "assessment", "Tuition & Miscellaneous Fee Assessment", fee,
                f"ASM-{no}", admin_id, "2026-08-15 08:30:00"))
            paid = fee - balance
            if paid > 0:
                ex("INSERT INTO tuition_entries(student_id,term_id,entry_type,description,amount,reference,created_by,created_at) "
                   "VALUES(?,?,?,?,?,?,?,?)",
                   (sid, ACTIVE, "payment", "Tuition Payment (partial/full)", -paid,
                    f"RCP-{no}-01", cashier_id, "2026-09-10 10:20:00"))
            ex("INSERT INTO tuition_entries(student_id,term_id,entry_type,description,amount,reference,created_by,created_at) "
               "VALUES(?,?,?,?,?,?,?,?)",
               (sid, ARCH, "assessment", "Tuition & Miscellaneous Fee Assessment", fee,
                f"ASM-{no}-A", admin_id, "2026-01-10 08:30:00"))
            ex("INSERT INTO tuition_entries(student_id,term_id,entry_type,description,amount,reference,created_by,created_at) "
               "VALUES(?,?,?,?,?,?,?,?)",
               (sid, ARCH, "payment", "Full Settlement", -fee,
                f"RCP-{no}-A", cashier_id, "2026-02-01 10:00:00"))
        return sid, uid

    juan, juan_u = student("2026-0001", "Juan Dela Cruz", "STEM", "Grade 11", 4500, 15000)
    maria, maria_u = student("2026-0002", "Maria Santos", "ABM", "Grade 12", 0, 15000)
    pedro, pedro_u = student("2026-0003", "Pedro Reyes", "BSIS", "1st Year", 22500, 22500)
    ana, ana_u = student("2026-0004", "Ana Lim", "BSIT", "3rd Year", 7800, 22500)
    carlo, carlo_u = student("2026-0005", "Carlo Mendoza", "HUMSS", "Grade 11", 15000, 15000)
    bea, bea_u = student("2026-0006", "Bea Torres", "BSBA", "4th Year", 0, 22500)

    def upload(step_id, uid, kind, label, original):
        stored = _write_sample(f"seed-{step_id}-{kind}-{uid}.pdf",
                               "WIC CLEARANCE REQUIREMENT",
                               [label, "", "Uploaded via WIC Digital Clearance System.",
                                "This seeded sample file demonstrates in-app preview,",
                                "download, and review controls."])
        ex("INSERT INTO uploads(step_id,uploaded_by,stored_name,original_name,kind,created_at) "
           "VALUES(?,?,?,?,?,?)", (step_id, uid, stored, original, kind, "2026-11-21 09:30:00"))

    def make_clearance(sid, term, approved_upto, current_status="pending",
                       extra=None, completed=False, ts="2026-11-2"):
        cur = ex("INSERT INTO clearances(student_id,term_id,status,current_step,started_at,completed_at) "
                 "VALUES(?,?,?,?,?,?)",
                 (sid, term, "completed" if completed else "in_progress",
                  8 if completed else approved_upto + 1,
                  ts + "0 08:00:00", ts + "8 16:00:00" if completed else None))
        cid = cur.lastrowid
        steps = {}
        for n in range(1, 9):
            if n <= approved_upto:
                st, sub, rev = "approved", ts + f"{n} 09:00:00", ts + f"{n} 14:00:00"
            elif n == approved_upto + 1 and not completed:
                st, sub, rev = current_status, (ts + f"{n} 09:00:00" if current_status in
                               ("submitted", "hold", "returned") else None), None
            else:
                st, sub, rev = ("approved" if completed else "locked"), None, None
            cur = ex("INSERT INTO clearance_steps(clearance_id,step_no,status,submitted_at,reviewed_at,reviewed_by) "
                     "VALUES(?,?,?,?,?,?)",
                     (cid, n, st, sub, rev,
                      (office_users.get(n) or (adviser1 if n == 1 else school_id)) if st == "approved" else None))
            steps[n] = cur.lastrowid
        if extra:
            for n, fields in extra.items():
                sets = ",".join(f"{k}=?" for k in fields)
                ex(f"UPDATE clearance_steps SET {sets} WHERE id=?",
                   (*fields.values(), steps[n]))
        return cid, steps

    # Active term clearances
    _, js = make_clearance(juan, ACTIVE, 2, "submitted")
    upload(js[1], juan_u, "student", "Juan Dela Cruz - Grade Card (Step 1)", "grade-card.pdf")
    upload(js[1], adviser1, "staff", "Adviser verification attachment", "teacher-verification.pdf")
    upload(js[2], juan_u, "student", "Juan Dela Cruz - Official Receipt (Step 2)", "official-receipt.pdf")
    upload(js[2], cashier_id, "staff", "Cashier verification attachment", "cashier-verification.pdf")
    upload(js[3], juan_u, "student", "Juan Dela Cruz - Library Form (Step 3)", "library-form.pdf")

    make_clearance(maria, ACTIVE, 8, completed=True)
    ex("INSERT INTO enrollments(student_id,term_id,status,reference_code,created_at) "
       "VALUES(?,?,?,?,?)", (maria, ACTIVE, "ready", "WIC-ENR-2-2026-0002", "2026-11-28 16:05:00"))

    make_clearance(pedro, ACTIVE, 0, "pending")

    _, as_ = make_clearance(ana, ACTIVE, 1, "hold", extra={
        2: {"deficiency": "Outstanding Balance",
            "hold_reason": "Unsettled tuition balance of PHP 7,800.00. Coordinate with the Cashier.",
            "remarks": "Balance verification failed. Please settle or submit promissory approval.",
            "reviewed_at": "2026-11-24 11:00:00", "reviewed_by": cashier_id}})
    upload(as_[1], ana_u, "student", "Ana Lim - Grade Card (Step 1)", "grade-card.pdf")
    upload(as_[2], ana_u, "student", "Ana Lim - Statement of Account (Step 2)", "balance-statement.pdf")

    _, bs = make_clearance(bea, ACTIVE, 8, completed=True)
    for n in range(1, 9):
        upload(bs[n], bea_u, "student", f"Bea Torres - Step {n} requirement", f"step-{n}-requirement.pdf")
    ex("INSERT INTO enrollments(student_id,term_id,status,reference_code,approved_by,approved_at,created_at) "
       "VALUES(?,?,?,?,?,?,?)",
       (bea, ACTIVE, "enrolled", "WIC-ENR-2-2026-0006", registrar_id,
        "2026-11-29 10:15:00", "2026-11-28 15:00:00"))

    # Archived term: everyone completed + enrolled
    for sid, no in [(juan, "2026-0001"), (maria, "2026-0002"), (pedro, "2026-0003"),
                    (ana, "2026-0004"), (carlo, "2026-0005"), (bea, "2026-0006")]:
        make_clearance(sid, ARCH, 8, completed=True, ts="2026-05-")
        ex("INSERT INTO enrollments(student_id,term_id,status,reference_code,approved_by,approved_at,created_at) "
           "VALUES(?,?,?,?,?,?,?)",
           (sid, ARCH, "enrolled", f"WIC-ENR-1-{no}", admin_id,
            "2026-05-28 10:00:00", "2026-05-28 09:00:00"))

    def doc(sid, term, dtype, purpose, code, status, remarks, upd_by):
        ex("INSERT INTO doc_requests(student_id,term_id,doc_type,purpose,tracking_code,status,remarks,created_at,updated_at,updated_by) "
           "VALUES(?,?,?,?,?,?,?,?,?,?)",
           (sid, term, dtype, purpose, code, status, remarks,
            "2026-11-22 10:00:00", "2026-11-25 14:00:00", upd_by))

    doc(juan, ACTIVE, "Certificate of Grades", "Scholarship application",
        "WIC-DOC-2026-A1B2C3", "Processing", "Being verified by the Registrar.", registrar_id)
    doc(maria, ACTIVE, "Good Moral Character", "Employment requirement",
        "WIC-DOC-2026-D4E5F6", "Ready for Release / Pickup",
        "Claim at the Registrar window with your school ID.", registrar_id)
    doc(bea, ACTIVE, "Transcript of Records", "Board exam application",
        "WIC-DOC-2026-G7H8I9", "Completed", "Released 2026-11-26. Received by student.", registrar_id)
    doc(ana, ACTIVE, "Certificate of Enrollment", "Bank education loan",
        "WIC-DOC-2026-J1K2L3", "Returned / Remarks",
        "Resolve your clearance hold before this document can be processed.", registrar_id)

    def note(uid, msg, link):
        ex("INSERT INTO notifications(user_id,message,link,created_at) VALUES(?,?,?,?)",
           (uid, msg, link, "2026-11-25 14:05:00"))

    note(juan_u, "Step 2 (Cashier) approved. Step 3 (Libraries/Property Custodian) is now open.", "/student")
    note(juan_u, "Your Certificate of Grades request is now Processing.", "/student")
    note(ana_u, "CLEARANCE HOLD at Step 2 (Cashier): Unsettled tuition balance.", "/student")
    note(maria_u, "All 8 clearance steps approved! Your record is queued for OFFICIALLY ENROLLED approval.", "/student")
    note(bea_u, "You are OFFICIALLY ENROLLED for SY 2026-2027 | 1st Semester. Print your confirmation.", "/student")
    note(registrar_id, "Maria Santos (2026-0002) completed clearance and is ready for enrollment approval.", "/admin?tab=enrollment")
    note(library_id, "New submission: Juan Dela Cruz (2026-0001) at Step 3.", "/staff")

    def audit(aid, role, action, details):
        ex("INSERT INTO audit_logs(actor_id,actor_role,action,details,created_at) VALUES(?,?,?,?,?)",
           (aid, role, action, details, "2026-11-25 14:00:00"))

    audit(cashier_id, "cashier", "CLEARANCE_APPROVE", "Approved Step 2 for Juan Dela Cruz (2026-0001).")
    audit(cashier_id, "cashier", "CLEARANCE_HOLD", "Hold on Step 2 for Ana Lim (2026-0004): Outstanding Balance.")
    audit(registrar_id, "registrar", "DOC_STATUS", "WIC-DOC-2026-G7H8I9 -> Completed (Transcript of Records, Bea Torres).")
    audit(registrar_id, "registrar", "ENROLLED", "Bea Torres (2026-0006) marked OFFICIALLY ENROLLED. Ref WIC-ENR-2-2026-0006.")
    audit(admin_id, "admin", "SEED", "Demo database initialized with SHS and College records.")

    conn.commit()
