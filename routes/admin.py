import csv
import io
import uuid
from flask import (Blueprint, request, session, redirect, flash,
                   render_template, abort, Response)
from werkzeug.security import generate_password_hash
from database import query, execute, reseed, UPLOAD_DIR
from helpers import (current_user, roles_required, resolve_term, active_term,
                     is_active_term, roster, staff_kpis, bottleneck,
                     get_student, student_context, approve_step, notify, audit,
                     now, save_upload, create_student, get_or_create_section,
                     DOC_STATUSES, YEAR_LEVELS, STAFF_ROLES, ADMIN_ROLES)
import os

bp = Blueprint("admin", __name__, url_prefix="/admin")


def admin_only(fn):
    return roles_required("admin")(fn)


@bp.route("")
@roles_required("registrar", "admin")
def dashboard():
    user = current_user()
    term = resolve_term(request.args.get("term"))
    tid = term["id"]
    students = roster(tid)
    users = [dict(r) for r in query("SELECT * FROM users ORDER BY role, full_name")]
    for u in users:
        if u["role"] == "student":
            s = query("""SELECT s.student_no, d.name AS dept, s.year_level, sec.name AS section
                         FROM students s JOIN departments d ON d.id=s.department_id
                         JOIN sections sec ON sec.id=s.section_id WHERE s.user_id=?""",
                      (u["id"],), one=True)
            u["student_info"] = dict(s) if s else None
        u["assignments"] = [dict(r) for r in query(
            """SELECT a.*, d.name AS dept FROM adviser_assignments a
               JOIN departments d ON d.id=a.department_id WHERE a.user_id=?""", (u["id"],))]
        office = query("SELECT * FROM offices WHERE user_id=?", (u["id"],), one=True)
        u["office"] = dict(office) if office else None
    docs = [dict(r) for r in query(
        """SELECT dr.*, s.student_no, u.full_name FROM doc_requests dr
           JOIN students s ON s.id=dr.student_id JOIN users u ON u.id=s.user_id
           WHERE dr.term_id=? ORDER BY dr.id DESC""", (tid,))]
    doc_summary = {st: sum(1 for d in docs if d["status"] == st) for st in DOC_STATUSES}
    queue = [dict(r) for r in query(
        """SELECT e.*, s.id AS sid, s.student_no, s.year_level, u.full_name,
                  d.name AS dept, sec.name AS section
           FROM enrollments e JOIN students s ON s.id=e.student_id
           JOIN users u ON u.id=s.user_id JOIN departments d ON d.id=s.department_id
           JOIN sections sec ON sec.id=s.section_id
           WHERE e.term_id=? AND e.status='ready' ORDER BY e.created_at""", (tid,))]
    enrolled = [dict(r) for r in query(
        """SELECT e.*, s.id AS sid, s.student_no, u.full_name, d.name AS dept,
                  ap.full_name AS approver_name
           FROM enrollments e JOIN students s ON s.id=e.student_id
           JOIN users u ON u.id=s.user_id JOIN departments d ON d.id=s.department_id
           LEFT JOIN users ap ON ap.id=e.approved_by
           WHERE e.term_id=? AND e.status='enrolled' ORDER BY e.approved_at DESC""", (tid,))]
    import_results = session.pop("import_results", None)
    return render_template(
        "admin/dashboard.html",
        term=dict(term), is_active_term=is_active_term(tid),
        kpis=staff_kpis(user, tid), roster=students, bottleneck=bottleneck(tid),
        users=users, departments=[dict(r) for r in query("SELECT * FROM departments ORDER BY level_type, name")],
        sections=[dict(r) for r in query(
            """SELECT sec.*, d.name AS dept FROM sections sec
               JOIN departments d ON d.id=sec.department_id
               ORDER BY d.name, sec.year_level, sec.name""")],
        offices=[dict(r) for r in query(
            """SELECT o.*, u.full_name AS signatory FROM offices o
               LEFT JOIN users u ON u.id=o.user_id ORDER BY o.step_no""")],
        docs=docs, doc_summary=doc_summary, doc_statuses=DOC_STATUSES,
        queue=queue, enrolled=enrolled,
        logs=[dict(r) for r in query(
            """SELECT a.*, u.full_name AS actor_name FROM audit_logs a
               LEFT JOIN users u ON u.id=a.actor_id ORDER BY a.id DESC LIMIT 200""")],
        year_levels=YEAR_LEVELS, import_results=import_results,
        tab=request.args.get("tab", "overview"),
        staff_accounts=[dict(r) for r in query(
            "SELECT * FROM users WHERE role IN ('office','cashier') AND is_active=1 ORDER BY full_name")],
    )


# ---------------------------------------------------------------- students
@bp.route("/students/create", methods=["POST"])
@admin_only
def students_create():
    sid, msg = create_student(
        request.form.get("student_no"), request.form.get("full_name"),
        request.form.get("department"), request.form.get("year_level"),
        request.form.get("section", "A"), request.form.get("password"),
        request.form.get("initial_balance", "0"), request.form.get("cor_lines", ""))
    flash(msg, "success" if sid else "error")
    return redirect("/admin?tab=students")


@bp.route("/students/<int:sid>/update", methods=["POST"])
@admin_only
def students_update(sid):
    s = get_student(sid)
    if not s:
        abort(404)
    full_name = request.form.get("full_name", "").strip()
    dept = query("SELECT * FROM departments WHERE name=?",
                 (request.form.get("department", "").strip().upper(),), one=True)
    year = request.form.get("year_level", "")
    if not full_name or not dept or year not in YEAR_LEVELS[dept["level_type"]]:
        flash("Valid name, department, and year level are required.", "error")
        return redirect("/admin?tab=students")
    sec_id = get_or_create_section(dept["id"], year, request.form.get("section", "A"))
    execute("UPDATE users SET full_name=? WHERE id=?", (full_name, s["uid"]))
    execute("UPDATE students SET department_id=?, year_level=?, section_id=? WHERE id=?",
            (dept["id"], year, sec_id, sid))
    audit("STUDENT_UPDATE", f"Updated {s['student_no']}: {full_name}, {dept['name']} {year}.")
    flash(f"Student {s['student_no']} updated.", "success")
    return redirect("/admin?tab=students")


@bp.route("/users/<int:uid>/reset-password", methods=["POST"])
@admin_only
def reset_password(uid):
    target = query("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not target:
        abort(404)
    pw = request.form.get("password", "")
    if len(pw) < 6:
        flash("New password must be at least 6 characters.", "error")
        return redirect(request.referrer or "/admin?tab=users")
    execute("UPDATE users SET password_hash=? WHERE id=?",
            (generate_password_hash(pw), uid))
    notify(uid, "Your password was reset by the Administrator. Use your new credentials.", "/")
    audit("PASSWORD_RESET", f"Admin reset password for {target['username']} ({target['role']}).")
    flash(f"Password reset for {target['full_name']} ({target['username']}).", "success")
    return redirect(request.referrer or "/admin?tab=users")


@bp.route("/users/<int:uid>/toggle", methods=["POST"])
@admin_only
def toggle_user(uid):
    if uid == session["uid"]:
        flash("You cannot deactivate your own account.", "error")
        return redirect("/admin?tab=users")
    target = query("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not target:
        abort(404)
    new = 0 if target["is_active"] else 1
    execute("UPDATE users SET is_active=? WHERE id=?", (new, uid))
    audit("ACCOUNT_TOGGLE", f"{'Activated' if new else 'Deactivated'} {target['username']}.")
    flash(f"Account {target['username']} {'activated' if new else 'deactivated'}.", "success")
    return redirect("/admin?tab=users")


# ---------------------------------------------------------------- staff / offices
@bp.route("/staff/create", methods=["POST"])
@admin_only
def staff_create():
    username = request.form.get("username", "").strip()
    full_name = request.form.get("full_name", "").strip()
    role = request.form.get("role", "")
    position = request.form.get("position", "").strip()
    password = request.form.get("password", "")
    if not username or not full_name or len(password) < 6:
        flash("Username, full name, and a password (min 6 chars) are required.", "error")
        return redirect("/admin?tab=users")
    if role not in ("adviser", "office", "cashier", "registrar", "admin"):
        flash("Invalid staff role.", "error")
        return redirect("/admin?tab=users")
    if query("SELECT id FROM users WHERE username=?", (username,), one=True):
        flash(f"Username '{username}' already exists.", "error")
        return redirect("/admin?tab=users")
    uid = execute("INSERT INTO users(username,password_hash,role,full_name,position,created_at) "
                  "VALUES(?,?,?,?,?,?)",
                  (username, generate_password_hash(password), role, full_name, position, now()))
    if role == "adviser":
        dept = query("SELECT * FROM departments WHERE name=?",
                     (request.form.get("department", "").strip().upper(),), one=True)
        year = request.form.get("year_level") or None
        if dept:
            execute("INSERT INTO adviser_assignments(user_id,department_id,year_level) VALUES(?,?,?)",
                    (uid, dept["id"], year if year in YEAR_LEVELS[dept["level_type"]] else None))
    if role in ("office", "cashier"):
        office_id = request.form.get("office_id")
        if office_id:
            execute("UPDATE offices SET user_id=? WHERE id=?", (uid, office_id))
    audit("STAFF_CREATE", f"Created {role} account {username} ({full_name}).")
    flash(f"Staff account {username} created.", "success")
    return redirect("/admin?tab=users")


@bp.route("/staff/<int:uid>/assign", methods=["POST"])
@admin_only
def adviser_assign(uid):
    target = query("SELECT * FROM users WHERE id=? AND role='adviser'", (uid,), one=True)
    if not target:
        flash("Adviser account not found.", "error")
        return redirect("/admin?tab=users")
    dept = query("SELECT * FROM departments WHERE name=?",
                 (request.form.get("department", "").strip().upper(),), one=True)
    if not dept:
        flash("Department not found.", "error")
        return redirect("/admin?tab=users")
    year = request.form.get("year_level") or None
    if year not in YEAR_LEVELS[dept["level_type"]]:
        year = None
    execute("INSERT OR IGNORE INTO adviser_assignments(user_id,department_id,year_level) VALUES(?,?,?)",
            (uid, dept["id"], year))
    audit("ADVISER_ASSIGN", f"Assigned {target['username']} to {dept['name']} ({year or 'all years'}).")
    flash(f"Assignment added for {target['full_name']}.", "success")
    return redirect("/admin?tab=users")


@bp.route("/departments/create", methods=["POST"])
@admin_only
def dept_create():
    name = request.form.get("name", "").strip().upper()
    level = request.form.get("level_type", "")
    if not name or level not in ("SHS", "College"):
        flash("Department name and level (SHS/College) are required.", "error")
        return redirect("/admin?tab=academic")
    if query("SELECT id FROM departments WHERE name=?", (name,), one=True):
        flash(f"Department {name} already exists.", "error")
        return redirect("/admin?tab=academic")
    execute("INSERT INTO departments(name,level_type) VALUES(?,?)", (name, level))
    audit("DEPT_CREATE", f"Created {level} department {name}.")
    flash(f"Department {name} created.", "success")
    return redirect("/admin?tab=academic")


@bp.route("/sections/create", methods=["POST"])
@admin_only
def section_create():
    dept = query("SELECT * FROM departments WHERE name=?",
                 (request.form.get("department", "").strip().upper(),), one=True)
    year = request.form.get("year_level", "")
    name = request.form.get("name", "").strip().upper()
    if not dept or year not in YEAR_LEVELS[dept["level_type"]] or not name:
        flash("Valid department, year level, and section name are required.", "error")
        return redirect("/admin?tab=academic")
    get_or_create_section(dept["id"], year, name)
    audit("SECTION_CREATE", f"Section {dept['name']} {year} - {name}.")
    flash(f"Section {dept['name']} {year} - {name} ready.", "success")
    return redirect("/admin?tab=academic")


@bp.route("/offices/<int:oid>/update", methods=["POST"])
@admin_only
def office_update(oid):
    office = query("SELECT * FROM offices WHERE id=?", (oid,), one=True)
    if not office:
        abort(404)
    name = request.form.get("name", "").strip() or office["name"]
    requirements = request.form.get("requirements", "").strip()
    signatory = request.form.get("user_id") or None
    if signatory:
        ok = query("SELECT id FROM users WHERE id=? AND role IN ('office','cashier')",
                   (signatory,), one=True)
        signatory = ok["id"] if ok else None
    sample = office["sample_file"]
    fs = request.files.get("sample")
    if fs and fs.filename:
        try:
            from helpers import ALLOWED_EXT, MAX_FILE_BYTES
            from werkzeug.utils import secure_filename
            original = secure_filename(fs.filename)
            ext = original.rsplit(".", 1)[-1].lower()
            if ext not in ALLOWED_EXT:
                raise ValueError("Sample form must be PDF, JPG, JPEG, or PNG.")
            blob = fs.read()
            if not blob or len(blob) > MAX_FILE_BYTES:
                raise ValueError("Sample form is empty or exceeds 5 MB.")
            sample = f"office-sample-{office['step_no']}-{uuid.uuid4().hex[:6]}.{ext}"
            with open(os.path.join(UPLOAD_DIR, sample), "wb") as f:
                f.write(blob)
        except ValueError as e:
            flash(str(e), "error")
            return redirect("/admin?tab=offices")
    execute("UPDATE offices SET name=?, requirements=?, user_id=?, sample_file=? WHERE id=?",
            (name, requirements, signatory, sample, oid))
    audit("OFFICE_UPDATE", f"Updated office step {office['step_no']} ({name}).")
    flash(f"Step {office['step_no']} office updated.", "success")
    return redirect("/admin?tab=offices")


# ---------------------------------------------------------------- documents
def apply_doc_status(doc_id):
    doc = query("SELECT * FROM doc_requests WHERE id=?", (doc_id,), one=True)
    if not doc:
        abort(404)
    if not is_active_term(doc["term_id"]):
        flash("Archived term requests are read-only.", "error")
        return
    status = request.form.get("status", "")
    remarks = request.form.get("remarks", "").strip()
    if status not in DOC_STATUSES:
        flash("Invalid document status.", "error")
        return
    if status == "Returned / Remarks" and not remarks:
        flash("Remarks are required when returning a document request.", "error")
        return
    user = current_user()
    execute("UPDATE doc_requests SET status=?, remarks=?, updated_at=?, updated_by=? WHERE id=?",
            (status, remarks, now(), user["id"], doc_id))
    student = get_student(doc["student_id"])
    notify(student["uid"], f"Document request {doc['tracking_code']} ({doc['doc_type']}): "
           f"{status}. {remarks}", "/student")
    audit("DOC_STATUS", f"{doc['tracking_code']} -> {status}. Remarks: {remarks or 'None'}")
    flash(f"Request {doc['tracking_code']} updated to {status}.", "success")


@bp.route("/documents/<int:doc_id>/status", methods=["POST"])
@roles_required("registrar", "admin")
def doc_status(doc_id):
    apply_doc_status(doc_id)
    return redirect("/admin?tab=documents")


# ---------------------------------------------------------------- enrollment
@bp.route("/enroll/<int:sid>/approve", methods=["POST"])
@roles_required("registrar", "admin")
def enroll_approve(sid):
    term = active_term()
    e = query("SELECT * FROM enrollments WHERE student_id=? AND term_id=?",
              (sid, term["id"]), one=True)
    student = get_student(sid)
    if not e:
        flash("This student has not completed clearance yet. Use Admin Override if intentional.",
              "error")
        return redirect("/admin?tab=enrollment")
    if e["status"] == "enrolled":
        flash("Student is already OFFICIALLY ENROLLED.", "error")
        return redirect("/admin?tab=enrollment")
    user = current_user()
    execute("UPDATE enrollments SET status='enrolled', approved_by=?, approved_at=? WHERE id=?",
            (user["id"], now(), e["id"]))
    notify(student["uid"], f"You are OFFICIALLY ENROLLED for {term['name']}! "
           f"Verification ref: {e['reference_code']}. Print your confirmation.", "/student")
    audit("ENROLLED", f"{student['full_name']} ({student['student_no']}) marked OFFICIALLY "
          f"ENROLLED by {user['full_name']}. Ref {e['reference_code']}.")
    flash(f"{student['full_name']} is now OFFICIALLY ENROLLED.", "success")
    return redirect("/admin?tab=enrollment")


@bp.route("/override/<int:sid>/step/<int:step_id>", methods=["POST"])
@admin_only
def override_step(sid, step_id):
    reason = request.form.get("reason", "").strip()
    if not reason:
        flash("An override reason is required for the audit log.", "error")
        return redirect(f"/staff/student/{sid}")
    ok, msg = approve_step(step_id, current_user(), remarks=f"ADMIN OVERRIDE: {reason}",
                           override=True, reason=reason)
    flash(msg, "success" if ok else "error")
    return redirect(f"/staff/student/{sid}")


@bp.route("/override/<int:sid>/enroll", methods=["POST"])
@admin_only
def override_enroll(sid):
    reason = request.form.get("reason", "").strip()
    if not reason:
        flash("An override reason is required for the audit log.", "error")
        return redirect(f"/staff/student/{sid}")
    term = active_term()
    student = get_student(sid)
    ref = f"WIC-ENR-{term['id']}-{student['student_no']}"
    user = current_user()
    execute("""INSERT INTO enrollments(student_id,term_id,status,reference_code,approved_by,
               approved_at,override,created_at) VALUES(?,?, 'enrolled', ?,?,?,1,?)
               ON CONFLICT(student_id,term_id) DO UPDATE SET status='enrolled',
               approved_by=excluded.approved_by, approved_at=excluded.approved_at, override=1""",
            (sid, term["id"], ref, user["id"], now(), now()))
    notify(student["uid"], f"ADMIN OVERRIDE: You are OFFICIALLY ENROLLED for {term['name']}. "
           f"Reason: {reason}. Ref {ref}.", "/student")
    audit("ADMIN_OVERRIDE", f"Override enrollment for {student['full_name']} "
          f"({student['student_no']}). Reason: {reason}. Ref {ref}.")
    flash(f"Override applied: {student['full_name']} is OFFICIALLY ENROLLED.", "success")
    return redirect(f"/staff/student/{sid}")


# ---------------------------------------------------------------- CSV import
CSV_HEADERS = ["student_no", "full_name", "department", "year_level",
               "section", "password", "initial_balance"]


@bp.route("/import/template")
@roles_required("registrar", "admin")
def import_template():
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_HEADERS)
    w.writerow(["2026-0101", "Sample Student", "STEM", "Grade 11", "A", "student123", "15000"])
    w.writerow(["2026-0102", "Sample College", "BSIS", "1st Year", "A", "student123", "22500"])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=wic-students-template.csv"})


@bp.route("/import", methods=["POST"])
@admin_only
def import_csv():
    fs = request.files.get("csv")
    if not fs or not fs.filename.lower().endswith(".csv"):
        flash("Upload a valid .csv file (use the downloadable template).", "error")
        return redirect("/admin?tab=import")
    try:
        text = fs.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        flash("CSV must be UTF-8 encoded.", "error")
        return redirect("/admin?tab=import")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or [h.strip().lower() for h in reader.fieldnames] != CSV_HEADERS:
        flash("CSV headers must exactly match: " + ", ".join(CSV_HEADERS), "error")
        return redirect("/admin?tab=import")
    results, ok_count = [], 0
    for i, row in enumerate(reader, start=2):
        row = {k.strip().lower(): (v or "").strip() for k, v in row.items()}
        sid, msg = create_student(row.get("student_no"), row.get("full_name"),
                                  row.get("department"), row.get("year_level"),
                                  row.get("section", "A"), row.get("password"),
                                  row.get("initial_balance", "0"))
        results.append({"row": i, "student_no": row.get("student_no", ""),
                        "ok": bool(sid), "message": msg})
        ok_count += bool(sid)
    audit("CSV_IMPORT", f"Bulk import: {ok_count} created, {len(results) - ok_count} failed.")
    session["import_results"] = results
    flash(f"Import finished: {ok_count} created, {len(results) - ok_count} failed. "
          "See row-by-row results below.", "success" if ok_count else "error")
    return redirect("/admin?tab=import")


# ---------------------------------------------------------------- demo reset
@bp.route("/reset", methods=["POST"])
@admin_only
def demo_reset():
    if request.form.get("confirm") != "RESET":
        flash("Type RESET exactly to confirm the demo data reset.", "error")
        return redirect("/admin?tab=tools")
    from flask import g
    if "db" in g:
        g.db.close()
        g.pop("db")
    reseed()
    session.clear()
    flash("Demo data reset complete. All accounts restored to seed credentials. Log in again.",
          "success")
    return redirect("/login")
