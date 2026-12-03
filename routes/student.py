import uuid
from datetime import datetime
from flask import (Blueprint, request, session, redirect, flash,
                   render_template, abort, url_for)
from database import query, execute
from helpers import (current_user, login_required, roles_required, resolve_term,
                     active_term, is_active_term, student_context, get_student,
                     save_upload, notify, audit, now, DOC_TYPES, qr_svg,
                     reviewer_ids_for_step)

bp = Blueprint("student", __name__)


def _my_student():
    return query("SELECT * FROM students WHERE user_id=?", (session["uid"],), one=True)


@bp.route("/student")
@roles_required("student")
def dashboard():
    s = _my_student()
    if not s:
        abort(404)
    ctx = student_context(s["id"], request.args.get("term"))
    ctx["active_docs"] = sum(1 for d in ctx["docs"] if d["status"] != "Completed")
    if ctx["enrollment"]:
        ctx["enroll_label"] = ("OFFICIALLY ENROLLED" if ctx["enrollment"]["status"] == "enrolled"
                               else "Ready for Approval")
    else:
        ctx["enroll_label"] = "Pending"
    ctx["doc_types"] = DOC_TYPES
    return render_template("student/dashboard.html", **ctx)


@bp.route("/student/clearance/start", methods=["POST"])
@roles_required("student")
def start_clearance():
    s = _my_student()
    term = active_term()
    if query("SELECT id FROM clearances WHERE student_id=? AND term_id=?",
             (s["id"], term["id"]), one=True):
        flash("Your clearance is already started for this term.", "error")
        return redirect("/student")
    cid = execute("INSERT INTO clearances(student_id,term_id,status,current_step,started_at) "
                  "VALUES(?,?, 'in_progress', 1, ?)", (s["id"], term["id"], now()))
    for n in range(1, 9):
        execute("INSERT INTO clearance_steps(clearance_id,step_no,status) VALUES(?,?,?)",
                (cid, n, "pending" if n == 1 else "locked"))
    student = get_student(s["id"])
    for rid in reviewer_ids_for_step(student, 1):
        notify(rid, f"{student['full_name']} ({student['student_no']}) started clearance.", "/staff")
    audit("CLEARANCE_START", f"{student['full_name']} ({student['student_no']}) started "
          f"clearance for {term['name']}.")
    flash("Clearance started! Step 1 (Subject Teachers Signature) is now open.", "success")
    return redirect("/student")


@bp.route("/student/clearance/<int:step_no>/submit", methods=["POST"])
@roles_required("student")
def submit_step(step_no):
    s = _my_student()
    term = active_term()
    clearance = query("SELECT * FROM clearances WHERE student_id=? AND term_id=?",
                      (s["id"], term["id"]), one=True)
    if not clearance:
        flash("Start your clearance first.", "error")
        return redirect("/student")
    step = query("SELECT * FROM clearance_steps WHERE clearance_id=? AND step_no=?",
                 (clearance["id"], step_no), one=True)
    if not step:
        abort(404)
    if step["status"] not in ("pending", "returned", "hold"):
        flash("This step is not open for submission (locked, under review, or approved).", "error")
        return redirect("/student")
    notes = request.form.get("notes", "").strip()
    try:
        save_upload(request.files.get("file"), step["id"], session["uid"], "student")
    except ValueError as e:
        flash(str(e), "error")
        return redirect("/student")
    prior = ""
    if step["status"] == "hold" and step["hold_reason"]:
        prior = f" [Resubmitted after hold: {step['hold_reason']}]"
    if step["status"] == "returned" and step["remarks"]:
        prior = f" [Resubmitted after return: {step['remarks']}]"
    execute("""UPDATE clearance_steps SET status='submitted', submitted_at=?,
               remarks=?, deficiency='', hold_reason='' WHERE id=?""",
            (now(), (notes + prior).strip(), step["id"]))
    student = get_student(s["id"])
    for rid in reviewer_ids_for_step(student, step_no):
        notify(rid, f"New submission: {student['full_name']} ({student['student_no']}) "
               f"at Step {step_no}.", "/staff")
    audit("CLEARANCE_SUBMIT", f"{student['full_name']} ({student['student_no']}) submitted "
          f"Step {step_no}. Notes: {notes or 'None'}{prior}")
    flash(f"Step {step_no} submitted for review. You will be notified of the result.", "success")
    return redirect("/student")


@bp.route("/student/documents/request", methods=["POST"])
@roles_required("student")
def request_document():
    s = _my_student()
    term = active_term()
    doc_type = request.form.get("doc_type", "")
    purpose = request.form.get("purpose", "").strip()
    if doc_type not in DOC_TYPES:
        flash("Select a valid document type.", "error")
        return redirect("/student")
    if not purpose:
        flash("Purpose / notes are required for a document request.", "error")
        return redirect("/student")
    code = f"WIC-DOC-{datetime.now().year}-{uuid.uuid4().hex[:6].upper()}"
    execute("""INSERT INTO doc_requests(student_id,term_id,doc_type,purpose,tracking_code,
               status,created_at) VALUES(?,?,?,?,?,'Pending',?)""",
            (s["id"], term["id"], doc_type, purpose, code, now()))
    student = get_student(s["id"])
    for r in query("SELECT id FROM users WHERE role IN ('registrar','admin') AND is_active=1"):
        notify(r["id"], f"Document request: {doc_type} for {student['full_name']} "
               f"({student['student_no']}). Track {code}.", "/admin?tab=documents")
    audit("DOC_REQUEST", f"{student['full_name']} ({student['student_no']}) requested "
          f"{doc_type}. Tracking {code}. Purpose: {purpose}")
    flash(f"Request submitted! Your tracking code is {code}.", "success")
    return redirect("/student")


# ------------------------------------------------ printable views (owner or staff)
def _print_guard(sid):
    user = current_user()
    if not user:
        flash("Please log in to continue.", "error")
        return redirect("/login")
    if user["role"] == "student":
        s = _my_student()
        if not s or s["id"] != sid:
            abort(403)
    return None


@bp.route("/print/cor/<int:sid>")
@login_required
def print_cor(sid):
    guard = _print_guard(sid)
    if guard:
        return guard
    ctx = student_context(sid, request.args.get("term"))
    verify_url = url_for("public.verify", code=ctx["cor_ref"], _external=True)
    return render_template("print/cor.html", qr=qr_svg(verify_url),
                           verify_url=verify_url, **ctx)


@bp.route("/print/enrollment/<int:sid>")
@login_required
def print_enrollment(sid):
    guard = _print_guard(sid)
    if guard:
        return guard
    ctx = student_context(sid, request.args.get("term"))
    if not ctx["enrollment"] or ctx["enrollment"]["status"] != "enrolled":
        flash("The OFFICIALLY ENROLLED confirmation is available only after Registrar/Admin approval.",
              "error")
        return redirect(request.referrer or "/")
    approver = query("SELECT full_name, position FROM users WHERE id=?",
                     (ctx["enrollment"]["approved_by"],), one=True)
    verify_url = url_for("public.verify", code=ctx["enrollment"]["reference_code"], _external=True)
    return render_template("print/clearance.html", qr=qr_svg(verify_url),
                           verify_url=verify_url, approver=approver, **ctx)
