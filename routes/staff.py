from flask import (Blueprint, request, redirect, flash, render_template, abort)
from database import query, execute
from helpers import (current_user, roles_required, resolve_term, active_term,
                     is_active_term, student_context, get_student, roster,
                     staff_kpis, my_queue, can_review_step, approve_step,
                     return_step, hold_step, save_upload, notify, audit, now,
                     json_diff, DEFICIENCIES, DOC_STATUSES, DOC_MANAGERS,
                     STAFF_ROLES, ADMIN_ROLES)

bp = Blueprint("staff", __name__)

REVIEW_ROLES = tuple(STAFF_ROLES | ADMIN_ROLES)


@bp.route("/staff")
@roles_required("adviser", "office", "cashier")
def dashboard():
    user = current_user()
    term = resolve_term(request.args.get("term"))
    return render_template("staff/dashboard.html",
                           term=dict(term), kpis=staff_kpis(user, term["id"]),
                           roster=roster(term["id"]), queue=my_queue(user, term["id"]),
                           is_active_term=is_active_term(term["id"]))


@bp.route("/staff/student/<int:sid>")
@roles_required(*REVIEW_ROLES)
def student_detail(sid):
    user = current_user()
    ctx = student_context(sid, request.args.get("term"))
    for st in ctx["steps"]:
        st["can_review"] = can_review_step(user, ctx["student"], st["step_no"])
    ctx.update(
        can_edit_cor=True,
        can_tuition=user["role"] in ("cashier", "admin"),
        can_docs=user["role"] in DOC_MANAGERS,
        can_override=user["role"] == "admin",
        can_enroll=user["role"] in ("registrar", "admin"),
        deficiencies=DEFICIENCIES, doc_statuses=DOC_STATUSES,
    )
    return render_template("staff/student.html", **ctx)


def _review_redirect(sid):
    return redirect(f"/staff/student/{sid}")


@bp.route("/staff/student/<int:sid>/step/<int:step_id>/approve", methods=["POST"])
@roles_required(*REVIEW_ROLES)
def approve(sid, step_id):
    ok, msg = approve_step(step_id, current_user(),
                           remarks=request.form.get("remarks", "").strip(),
                           attach_fs=request.files.get("file"))
    flash(msg, "success" if ok else "error")
    return _review_redirect(sid)


@bp.route("/staff/student/<int:sid>/step/<int:step_id>/return", methods=["POST"])
@roles_required(*REVIEW_ROLES)
def return_with_remarks(sid, step_id):
    ok, msg = return_step(step_id, current_user(),
                          request.form.get("remarks", ""),
                          request.form.get("deficiency", ""),
                          attach_fs=request.files.get("file"))
    flash(msg, "success" if ok else "error")
    return _review_redirect(sid)


@bp.route("/staff/student/<int:sid>/step/<int:step_id>/hold", methods=["POST"])
@roles_required(*REVIEW_ROLES)
def hold(sid, step_id):
    ok, msg = hold_step(step_id, current_user(),
                        request.form.get("hold_reason", ""),
                        attach_fs=request.files.get("file"))
    flash(msg, "success" if ok else "error")
    return _review_redirect(sid)


@bp.route("/staff/batch/approve", methods=["POST"])
@roles_required("adviser", "office", "cashier", "admin")
def batch_approve():
    ids = request.form.getlist("step_ids")
    if not ids:
        flash("Select at least one pending submission to batch-approve.", "error")
        return redirect("/staff")
    user = current_user()
    done, failed = 0, 0
    for step_id in ids:
        try:
            ok, _ = approve_step(int(step_id), user, remarks="Batch approved.")
            done += ok
            failed += (not ok)
        except (ValueError, TypeError):
            failed += 1
    audit("BATCH_APPROVE", f"Batch approval: {done} approved, {failed} skipped.")
    flash(f"Batch approval finished: {done} approved, {failed} skipped "
          "(not submitted / not your step).", "success" if done else "error")
    return redirect("/staff")


# ---------------------------------------------------------------- COR editing
def _cor_fields():
    f = {k: request.form.get(k, "").strip()
         for k in ("code", "title", "schedule", "room", "faculty")}
    try:
        f["units"] = float(request.form.get("units", ""))
        if f["units"] <= 0 or f["units"] > 12:
            raise ValueError
    except ValueError:
        return None, "Units must be a number between 0.5 and 12."
    if not f["code"] or not f["title"]:
        return None, "Subject Code and Subject Title are required."
    return f, None


@bp.route("/staff/student/<int:sid>/cor/add", methods=["POST"])
@roles_required(*REVIEW_ROLES)
def cor_add(sid):
    term = active_term()
    fields, err = _cor_fields()
    if err:
        flash(err, "error")
        return _review_redirect(sid)
    execute("""INSERT INTO cor_subjects(student_id,term_id,code,title,units,schedule,room,faculty)
               VALUES(?,?,?,?,?,?,?,?)""",
            (sid, term["id"], fields["code"], fields["title"], fields["units"],
             fields["schedule"], fields["room"], fields["faculty"]))
    student = get_student(sid)
    notify(student["uid"], f"Your COR was updated: {fields['code']} added.", "/student")
    audit("COR_EDIT", f"Added COR subject for {student['student_no']}: {fields}")
    flash(f"Subject {fields['code']} added to COR.", "success")
    return _review_redirect(sid)


@bp.route("/staff/student/<int:sid>/cor/<int:sub_id>/edit", methods=["POST"])
@roles_required(*REVIEW_ROLES)
def cor_edit(sid, sub_id):
    old = query("SELECT * FROM cor_subjects WHERE id=? AND student_id=?",
                (sub_id, sid), one=True)
    if not old:
        abort(404)
    if not is_active_term(old["term_id"]):
        flash("Archived term CORs are read-only.", "error")
        return _review_redirect(sid)
    fields, err = _cor_fields()
    if err:
        flash(err, "error")
        return _review_redirect(sid)
    execute("""UPDATE cor_subjects SET code=?,title=?,units=?,schedule=?,room=?,faculty=?
               WHERE id=?""",
            (fields["code"], fields["title"], fields["units"],
             fields["schedule"], fields["room"], fields["faculty"], sub_id))
    student = get_student(sid)
    notify(student["uid"], f"Your COR was updated: {fields['code']} edited.", "/student")
    audit("COR_EDIT", f"Edited COR subject {sub_id} for {student['student_no']}: "
          + json_diff(dict(old), fields))
    flash(f"Subject {fields['code']} updated.", "success")
    return _review_redirect(sid)


@bp.route("/staff/student/<int:sid>/cor/<int:sub_id>/delete", methods=["POST"])
@roles_required(*REVIEW_ROLES)
def cor_delete(sid, sub_id):
    old = query("SELECT * FROM cor_subjects WHERE id=? AND student_id=?",
                (sub_id, sid), one=True)
    if not old:
        abort(404)
    if not is_active_term(old["term_id"]):
        flash("Archived term CORs are read-only.", "error")
        return _review_redirect(sid)
    execute("DELETE FROM cor_subjects WHERE id=?", (sub_id,))
    student = get_student(sid)
    notify(student["uid"], f"Your COR was updated: {old['code']} removed.", "/student")
    audit("COR_EDIT", f"Deleted COR subject for {student['student_no']}: {dict(old)}")
    flash(f"Subject {old['code']} removed from COR.", "success")
    return _review_redirect(sid)


# ---------------------------------------------------------------- tuition
@bp.route("/staff/student/<int:sid>/tuition/add", methods=["POST"])
@roles_required("cashier", "admin")
def tuition_add(sid):
    import uuid
    term = active_term()
    entry_type = request.form.get("entry_type", "")
    description = request.form.get("description", "").strip()
    reference = request.form.get("reference", "").strip()
    if entry_type not in ("assessment", "payment", "adjustment"):
        flash("Invalid ledger entry type.", "error")
        return _review_redirect(sid)
    if not description:
        flash("A description is required for the ledger entry.", "error")
        return _review_redirect(sid)
    try:
        amount = round(float(request.form.get("amount", "")), 2)
    except ValueError:
        flash("Amount must be a valid number.", "error")
        return _review_redirect(sid)
    if entry_type in ("assessment", "payment"):
        if amount <= 0:
            flash("Enter a positive amount; payments are deducted automatically.", "error")
            return _review_redirect(sid)
        if entry_type == "payment":
            amount = -amount
    elif amount == 0:
        flash("Adjustment amount cannot be zero (use negative for discounts).", "error")
        return _review_redirect(sid)
    if not reference:
        prefix = {"assessment": "ASM", "payment": "RCP", "adjustment": "ADJ"}[entry_type]
        reference = f"{prefix}-{uuid.uuid4().hex[:6].upper()}"
    user = current_user()
    execute("""INSERT INTO tuition_entries(student_id,term_id,entry_type,description,amount,
               reference,created_by,created_at) VALUES(?,?,?,?,?,?,?,?)""",
            (sid, term["id"], entry_type, description, amount, reference, user["id"], now()))
    student = get_student(sid)
    from helpers import tuition_balance
    bal = tuition_balance(sid, term["id"])
    notify(student["uid"], f"Tuition update: {entry_type.title()} of {abs(amount):,.2f} "
           f"({reference}). Remaining balance: {bal:,.2f}.", "/student")
    audit("TUITION_UPDATE", f"{entry_type.title()} {amount} for {student['student_no']} "
          f"({reference}). {description}. New balance: {bal}.")
    flash(f"Ledger entry recorded ({reference}). New balance: \u20b1{bal:,.2f}.", "success")
    return _review_redirect(sid)


# ---------------------------------------------------------------- documents (staff side)
@bp.route("/staff/documents/<int:doc_id>/status", methods=["POST"])
@roles_required("office", "cashier", "registrar", "admin")
def doc_status_staff(doc_id):
    from routes.admin import apply_doc_status
    apply_doc_status(doc_id)
    doc = query("SELECT student_id FROM doc_requests WHERE id=?", (doc_id,), one=True)
    return _review_redirect(doc["student_id"])
