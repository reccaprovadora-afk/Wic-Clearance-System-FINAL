import io
import json
import os
import uuid
from datetime import datetime
from functools import wraps
from flask import session, redirect, flash, request, abort
from werkzeug.utils import secure_filename
from database import query, execute, UPLOAD_DIR

ALLOWED_EXT = {"pdf", "jpg", "jpeg", "png"}
MAX_FILE_BYTES = 5 * 1024 * 1024
YEAR_LEVELS = {"SHS": ["Grade 11", "Grade 12"],
               "College": ["1st Year", "2nd Year", "3rd Year", "4th Year"]}
DOC_TYPES = ["Certificate of Grades", "Good Moral Character",
             "Certificate of Enrollment", "Transcript of Records"]
DOC_STATUSES = ["Pending", "Processing", "Ready for Release / Pickup",
                "Completed", "Returned / Remarks"]
DEFICIENCIES = ["Missing Document", "Illegible File", "Wrong Form",
                "Outstanding Balance", "Incomplete Requirements", "Other"]
DOC_MANAGERS = {"office", "cashier", "registrar", "admin"}
STAFF_ROLES = {"adviser", "office", "cashier"}
ADMIN_ROLES = {"registrar", "admin"}


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def current_user():
    if "uid" not in session:
        return None
    return query("SELECT * FROM users WHERE id=? AND is_active=1", (session["uid"],), one=True)


def portal_home(role):
    if role == "student":
        return "/student"
    if role in STAFF_ROLES:
        return "/staff"
    if role in ADMIN_ROLES:
        return "/admin"
    return "/login"


def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not current_user():
            session.clear()
            flash("Please log in to continue.", "error")
            return redirect("/login")
        return fn(*a, **kw)
    return wrapper


def roles_required(*roles):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            user = current_user()
            if not user:
                session.clear()
                flash("Please log in to continue.", "error")
                return redirect("/login")
            if user["role"] not in roles:
                flash("Access denied: your role cannot open that page or action.", "error")
                return redirect(portal_home(user["role"]))
            return fn(*a, **kw)
        return wrapper
    return deco


def audit(action, details=""):
    user = current_user()
    execute("INSERT INTO audit_logs(actor_id,actor_role,action,details,created_at) VALUES(?,?,?,?,?)",
            (user["id"] if user else None, user["role"] if user else "system", action, details, now()))


def notify(user_id, message, link="/"):
    if user_id:
        execute("INSERT INTO notifications(user_id,message,link,is_read,created_at) VALUES(?,?,?,0,?)",
                (user_id, message, link, now()))


def active_term():
    return query("SELECT * FROM terms WHERE is_active=1", one=True)


def resolve_term(term_id=None):
    if term_id:
        row = query("SELECT * FROM terms WHERE id=?", (term_id,), one=True)
        if row:
            return row
    return active_term()


def is_active_term(term_id):
    t = active_term()
    return t and int(term_id) == t["id"]


def get_student(sid):
    return query("""
        SELECT s.*, u.full_name, u.username, u.is_active AS user_active, u.id AS uid,
               d.name AS dept_name, d.level_type, sec.name AS section_name
        FROM students s
        JOIN users u ON u.id = s.user_id
        JOIN departments d ON d.id = s.department_id
        JOIN sections sec ON sec.id = s.section_id
        WHERE s.id=?""", (sid,), one=True)


def tuition_balance(sid, term_id):
    row = query("SELECT COALESCE(SUM(amount),0) AS bal FROM tuition_entries "
                "WHERE student_id=? AND term_id=?", (sid, term_id), one=True)
    return round(row["bal"], 2)


def student_context(sid, term_id):
    student = get_student(sid)
    if not student:
        abort(404)
    term = resolve_term(term_id)
    clearance = query("SELECT * FROM clearances WHERE student_id=? AND term_id=?",
                      (sid, term["id"]), one=True)
    steps, files_by_step = [], {}
    if clearance:
        rows = query("""SELECT cs.*, o.name AS office_name, o.requirements, o.sample_file,
                               o.id AS office_id, u.full_name AS reviewer_name, u.position AS reviewer_position
                        FROM clearance_steps cs
                        JOIN offices o ON o.step_no = cs.step_no
                        LEFT JOIN users u ON u.id = cs.reviewed_by
                        WHERE cs.clearance_id=? ORDER BY cs.step_no""", (clearance["id"],))
        steps = [dict(r) for r in rows]
        for st in steps:
            ups = query("""SELECT up.*, u.full_name AS uploader_name FROM uploads up
                           JOIN users u ON u.id = up.uploaded_by
                           WHERE up.step_id=? ORDER BY up.id""", (st["id"],))
            files_by_step[st["step_no"]] = {
                "student": [dict(f) for f in ups if f["kind"] == "student"],
                "staff": [dict(f) for f in ups if f["kind"] == "staff"],
            }
    subjects = [dict(r) for r in query(
        "SELECT * FROM cor_subjects WHERE student_id=? AND term_id=? ORDER BY id",
        (sid, term["id"]))]
    entries = [dict(r) for r in query(
        """SELECT te.*, u.full_name AS encoder FROM tuition_entries te
           JOIN users u ON u.id = te.created_by
           WHERE te.student_id=? AND te.term_id=? ORDER BY te.id""", (sid, term["id"]))]
    docs = [dict(r) for r in query(
        "SELECT * FROM doc_requests WHERE student_id=? AND term_id=? ORDER BY id DESC",
        (sid, term["id"]))]
    enrollment = query("SELECT * FROM enrollments WHERE student_id=? AND term_id=?",
                       (sid, term["id"]), one=True)
    approved = sum(1 for s in steps if s["status"] == "approved")
    bal = tuition_balance(sid, term["id"])
    return {
        "student": dict(student), "term": dict(term),
        "clearance": dict(clearance) if clearance else None,
        "steps": steps, "files": files_by_step,
        "approved_count": approved, "subjects": subjects,
        "units_total": round(sum(s["units"] for s in subjects), 1),
        "entries": entries, "balance": bal,
        "balance_status": "Settled" if bal <= 0 else "With Balance",
        "docs": docs, "enrollment": dict(enrollment) if enrollment else None,
        "is_active_term": is_active_term(term["id"]),
        "cor_ref": f"COR-{term['id']}-{student['student_no']}",
    }


# ---------------------------------------------------------------- uploads
def save_upload(fs, step_id, user_id, kind):
    if fs is None or not fs.filename:
        raise ValueError("No file selected. Choose a PDF, JPG, JPEG, or PNG file.")
    original = secure_filename(fs.filename)
    ext = original.rsplit(".", 1)[-1].lower() if "." in original else ""
    if ext not in ALLOWED_EXT:
        raise ValueError("Invalid file type. Only PDF, JPG, JPEG, and PNG are allowed.")
    blob = fs.read()
    if len(blob) == 0:
        raise ValueError("The selected file is empty.")
    if len(blob) > MAX_FILE_BYTES:
        raise ValueError("File exceeds the 5 MB size limit.")
    stored = f"{uuid.uuid4().hex}.{ext}"
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    with open(os.path.join(UPLOAD_DIR, stored), "wb") as f:
        f.write(blob)
    return execute(
        "INSERT INTO uploads(step_id,uploaded_by,stored_name,original_name,kind,created_at) "
        "VALUES(?,?,?,?,?,?)", (step_id, user_id, stored, original, kind, now()))


# ---------------------------------------------------------------- workflow
def adviser_matches(user_id, student):
    row = query("""SELECT id FROM adviser_assignments
                   WHERE user_id=? AND department_id=?
                     AND (year_level IS NULL OR year_level=?)""",
                (user_id, student["department_id"], student["year_level"]), one=True)
    return row is not None


def can_review_step(user, student, step_no):
    if user["role"] == "admin":
        return True
    if step_no == 1:
        return user["role"] == "adviser" and adviser_matches(user["id"], student)
    if step_no == 8:
        return False  # admin-only (handled above)
    office = query("SELECT * FROM offices WHERE step_no=?", (step_no,), one=True)
    return bool(office and office["user_id"] == user["id"])


def reviewer_ids_for_step(student, step_no):
    if step_no == 1:
        rows = query("""SELECT u.id FROM users u JOIN adviser_assignments a ON a.user_id=u.id
                        WHERE u.role='adviser' AND u.is_active=1 AND a.department_id=?
                          AND (a.year_level IS NULL OR a.year_level=?)""",
                     (student["department_id"], student["year_level"]))
        return [r["id"] for r in rows]
    if step_no == 8:
        return [r["id"] for r in query("SELECT id FROM users WHERE role='admin' AND is_active=1")]
    office = query("SELECT user_id FROM offices WHERE step_no=?", (step_no,), one=True)
    return [office["user_id"]] if office and office["user_id"] else []


def _load_step(step_id):
    step = query("""SELECT cs.*, c.student_id, c.term_id, c.id AS cid FROM clearance_steps cs
                    JOIN clearances c ON c.id = cs.clearance_id WHERE cs.id=?""",
                 (step_id,), one=True)
    if not step:
        abort(404)
    return dict(step)


def approve_step(step_id, reviewer, remarks="", attach_fs=None, override=False, reason=""):
    step = _load_step(step_id)
    student = get_student(step["student_id"])
    if not is_active_term(step["term_id"]):
        return False, "Archived terms are read-only."
    if not override and step["status"] != "submitted":
        return False, "Only submitted requirements can be approved."
    if not override and not can_review_step(reviewer, student, step["step_no"]):
        return False, "You are not the assigned signatory for this step."
    if attach_fs is not None and attach_fs.filename:
        save_upload(attach_fs, step_id, reviewer["id"], "staff")
    execute("""UPDATE clearance_steps SET status='approved', remarks=?, deficiency='',
               hold_reason='', reviewed_at=?, reviewed_by=? WHERE id=?""",
            (remarks or step["remarks"], now(), reviewer["id"], step_id))
    n = step["step_no"]
    if n < 8:
        execute("UPDATE clearance_steps SET status='pending' WHERE clearance_id=? AND step_no=? "
                "AND status='locked'", (step["cid"], n + 1))
        execute("UPDATE clearances SET current_step=? WHERE id=?", (n + 1, step["cid"]))
        msg = f"Step {n} approved. Step {n + 1} is now open."
    else:
        execute("UPDATE clearances SET status='completed', current_step=8, completed_at=? WHERE id=?",
                (now(), step["cid"]))
        ref = f"WIC-ENR-{step['term_id']}-{student['student_no']}"
        execute("""INSERT OR IGNORE INTO enrollments(student_id,term_id,status,reference_code,created_at)
                   VALUES(?,?,?,?,?)""", (student["id"], step["term_id"], "ready", ref, now()))
        for r in query("SELECT id FROM users WHERE role IN ('registrar','admin') AND is_active=1"):
            notify(r["id"], f"{student['full_name']} ({student['student_no']}) completed all 8 steps — "
                            "ready for OFFICIALLY ENROLLED approval.", "/admin?tab=enrollment")
        msg = "All 8 clearance steps approved! Your record is now queued for OFFICIALLY ENROLLED approval."
    notify(student["uid"], msg, "/student")
    if override:
        audit("ADMIN_OVERRIDE", f"Force-approved Step {n} for {student['full_name']} "
              f"({student['student_no']}). Reason: {reason}. Previous status: {step['status']}.")
        notify(student["uid"], f"Admin override applied at Step {n}: {reason}", "/student")
    else:
        audit("CLEARANCE_APPROVE", f"Approved Step {n} for {student['full_name']} "
              f"({student['student_no']}). Remarks: {remarks or 'None'}")
    return True, f"Step {n} approved for {student['full_name']}."


def return_step(step_id, reviewer, remarks, deficiency, attach_fs=None):
    step = _load_step(step_id)
    student = get_student(step["student_id"])
    if not is_active_term(step["term_id"]):
        return False, "Archived terms are read-only."
    if step["status"] != "submitted":
        return False, "Only submitted requirements can be returned."
    if not can_review_step(reviewer, student, step["step_no"]):
        return False, "You are not the assigned signatory for this step."
    if not remarks.strip() or deficiency not in DEFICIENCIES:
        return False, "Return remarks and a valid deficiency category are required."
    if attach_fs is not None and attach_fs.filename:
        save_upload(attach_fs, step_id, reviewer["id"], "staff")
    execute("""UPDATE clearance_steps SET status='returned', remarks=?, deficiency=?,
               hold_reason='', reviewed_at=?, reviewed_by=? WHERE id=?""",
            (remarks, deficiency, now(), reviewer["id"], step_id))
    notify(student["uid"], f"Step {step['step_no']} returned ({deficiency}): {remarks}", "/student")
    audit("CLEARANCE_RETURN", f"Returned Step {step['step_no']} for {student['full_name']} "
          f"({student['student_no']}). Category: {deficiency}. Remarks: {remarks}")
    return True, f"Step {step['step_no']} returned to {student['full_name']} with remarks."


def hold_step(step_id, reviewer, reason, attach_fs=None):
    step = _load_step(step_id)
    student = get_student(step["student_id"])
    if not is_active_term(step["term_id"]):
        return False, "Archived terms are read-only."
    if step["status"] not in ("submitted", "pending", "returned"):
        return False, "This step cannot be placed on hold."
    if not can_review_step(reviewer, student, step["step_no"]):
        return False, "You are not the assigned signatory for this step."
    if not reason.strip():
        return False, "A hold reason is required."
    if attach_fs is not None and attach_fs.filename:
        save_upload(attach_fs, step_id, reviewer["id"], "staff")
    execute("""UPDATE clearance_steps SET status='hold', hold_reason=?, reviewed_at=?,
               reviewed_by=? WHERE id=?""", (reason, now(), reviewer["id"], step_id))
    notify(student["uid"], f"CLEARANCE HOLD at Step {step['step_no']}: {reason}", "/student")
    audit("CLEARANCE_HOLD", f"Hold on Step {step['step_no']} for {student['full_name']} "
          f"({student['student_no']}). Reason: {reason}")
    return True, f"Hold placed on Step {step['step_no']} for {student['full_name']}."


# ---------------------------------------------------------------- rosters / KPIs
def roster(term_id):
    out = []
    for s in query("""SELECT s.id, s.student_no, s.year_level, u.full_name, u.is_active,
                             d.name AS dept_name, sec.name AS section_name
                      FROM students s JOIN users u ON u.id=s.user_id
                      JOIN departments d ON d.id=s.department_id
                      JOIN sections sec ON sec.id=s.section_id
                      ORDER BY d.name, s.year_level, sec.name, u.full_name"""):
        row = dict(s)
        c = query("SELECT * FROM clearances WHERE student_id=? AND term_id=?",
                  (s["id"], term_id), one=True)
        if not c:
            row.update(progress="0/8", current_step="Not Started", clearance_status="Not Started")
        elif c["status"] == "completed":
            row.update(progress="8/8", current_step="Completed", clearance_status="Completed")
        else:
            n = c["current_step"]
            office = query("SELECT name FROM offices WHERE step_no=?", (n,), one=True)
            approved = query("SELECT COUNT(*) AS c FROM clearance_steps WHERE clearance_id=? "
                             "AND status='approved'", (c["id"],), one=True)["c"]
            st = query("SELECT status FROM clearance_steps WHERE clearance_id=? AND step_no=?",
                       (c["id"], n), one=True)
            row.update(progress=f"{approved}/8",
                       current_step=f"Step {n}: {office['name']}",
                       clearance_status=st["status"].replace("_", " ").title())
        e = query("SELECT status FROM enrollments WHERE student_id=? AND term_id=?",
                  (s["id"], term_id), one=True)
        row["enrollment_status"] = ("OFFICIALLY ENROLLED" if e and e["status"] == "enrolled"
                                    else "Ready for Approval" if e else "Pending")
        row["balance"] = tuition_balance(s["id"], term_id)
        out.append(row)
    return out


def my_step_numbers(user):
    if user["role"] == "admin":
        return [8]
    if user["role"] == "adviser":
        return [1]
    office = query("SELECT step_no FROM offices WHERE user_id=?", (user["id"],), one=True)
    return [office["step_no"]] if office else []


def my_queue(user, term_id):
    rows = query("""SELECT cs.id AS step_id, cs.step_no, cs.submitted_at, cs.status,
                           s.id AS student_id, s.student_no, s.year_level, u.full_name,
                           d.name AS dept_name, sec.name AS section_name
                    FROM clearance_steps cs
                    JOIN clearances c ON c.id=cs.clearance_id AND c.term_id=?
                    JOIN students s ON s.id=c.student_id
                    JOIN users u ON u.id=s.user_id
                    JOIN departments d ON d.id=s.department_id
                    JOIN sections sec ON sec.id=s.section_id
                    WHERE cs.status='submitted' ORDER BY cs.submitted_at""", (term_id,))
    out = []
    student_cache = {}
    for r in rows:
        sid = r["student_id"]
        if sid not in student_cache:
            student_cache[sid] = get_student(sid)
        if can_review_step(user, student_cache[sid], r["step_no"]):
            out.append(dict(r))
    return out


def staff_kpis(user, term_id):
    total = query("SELECT COUNT(*) AS c FROM students", one=True)["c"]
    if user["role"] in ADMIN_ROLES:
        pending = query("""SELECT COUNT(*) AS c FROM clearance_steps cs
                           JOIN clearances c ON c.id=cs.clearance_id
                           WHERE c.term_id=? AND cs.status='submitted'""", (term_id,), one=True)["c"]
    else:
        pending = len(my_queue(user, term_id))
    ready = query("SELECT COUNT(*) AS c FROM enrollments WHERE term_id=? AND status='ready'",
                  (term_id,), one=True)["c"]
    enrolled = query("SELECT COUNT(*) AS c FROM enrollments WHERE term_id=? AND status='enrolled'",
                     (term_id,), one=True)["c"]
    return {"total": total, "pending": pending, "ready": ready, "enrolled": enrolled}


def bottleneck(term_id):
    out = []
    for n in range(1, 9):
        office = query("SELECT name FROM offices WHERE step_no=?", (n,), one=True)
        c = query("""SELECT COUNT(*) AS c FROM clearances
                     WHERE term_id=? AND status='in_progress' AND current_step=?""",
                  (term_id, n), one=True)["c"]
        out.append({"step": n, "name": office["name"], "count": c})
    return out


# ---------------------------------------------------------------- account creation
def get_or_create_section(dept_id, year_level, name):
    name = (name or "A").strip().upper()[:12] or "A"
    row = query("SELECT id FROM sections WHERE department_id=? AND year_level=? AND name=?",
                (dept_id, year_level, name), one=True)
    if row:
        return row["id"]
    return execute("INSERT INTO sections(department_id,year_level,name) VALUES(?,?,?)",
                   (dept_id, year_level, name))


def create_student(student_no, full_name, dept_name, year_level, section_name,
                   password, initial_balance, cor_lines="", term_id=None):
    from werkzeug.security import generate_password_hash
    student_no = (student_no or "").strip()
    full_name = (full_name or "").strip()
    if not student_no or not full_name:
        return None, "Student ID and Full Name are required."
    if len(password or "") < 6:
        return None, "Password must be at least 6 characters."
    if query("SELECT id FROM users WHERE username=?", (student_no,), one=True):
        return None, f"Student ID {student_no} already exists."
    dept = query("SELECT * FROM departments WHERE name=?", ((dept_name or "").strip().upper(),), one=True)
    if not dept:
        return None, f"Department/Course '{dept_name}' does not exist."
    if year_level not in YEAR_LEVELS[dept["level_type"]]:
        return None, f"'{year_level}' is invalid for {dept['level_type']} ({dept['name']})."
    try:
        balance = round(float(initial_balance or 0), 2)
        if balance < 0:
            return None, "Initial balance cannot be negative."
    except ValueError:
        return None, "Initial balance must be a number."
    sec_id = get_or_create_section(dept["id"], year_level, section_name)
    uid = execute("INSERT INTO users(username,password_hash,role,full_name,position,created_at) "
                  "VALUES(?,?,?,?,?,?)",
                  (student_no, generate_password_hash(password), "student", full_name, "Student", now()))
    sid = execute("INSERT INTO students(user_id,student_no,department_id,year_level,section_id) "
                  "VALUES(?,?,?,?,?)", (uid, student_no, dept["id"], year_level, sec_id))
    term_id = term_id or active_term()["id"]
    if balance > 0:
        execute("""INSERT INTO tuition_entries(student_id,term_id,entry_type,description,amount,
                   reference,created_by,created_at) VALUES(?,?,?,?,?,?,?,?)""",
                (sid, term_id, "assessment", "Initial Tuition & Miscellaneous Fee Assessment",
                 balance, f"ASM-{student_no}", current_user()["id"], now()))
    added = 0
    for line in (cor_lines or "").splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) >= 3 and parts[0] and parts[1]:
            try:
                units = float(parts[2])
            except ValueError:
                continue
            execute("""INSERT INTO cor_subjects(student_id,term_id,code,title,units,schedule,room,faculty)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (sid, term_id, parts[0], parts[1], units,
                     parts[3] if len(parts) > 3 else "", parts[4] if len(parts) > 4 else "",
                     parts[5] if len(parts) > 5 else ""))
            added += 1
    audit("STUDENT_CREATE", f"Created student {full_name} ({student_no}), {dept['name']} "
          f"{year_level}, initial balance {balance}, COR subjects added: {added}.")
    return sid, f"Student {full_name} ({student_no}) created."


def qr_svg(data):
    import qrcode
    import qrcode.image.svg
    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=6, border=2)
    buf = io.BytesIO()
    img.save(buf)
    svg = buf.getvalue().decode("utf-8")
    return svg.replace("<svg ", "<svg class='qr' width='96' height='96' ", 1)


def json_diff(before, after):
    return json.dumps({"before": before, "after": after}, ensure_ascii=False)
