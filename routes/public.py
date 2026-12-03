import os
import mimetypes
from flask import (Blueprint, request, session, jsonify, render_template,
                   send_from_directory, abort, redirect, flash)
from database import query, execute, UPLOAD_DIR
from helpers import current_user, login_required, get_student, tuition_balance

bp = Blueprint("public", __name__)


@bp.route("/verify/<code>")
def verify(code):
    code = code.strip().upper()
    data = None
    e = query("SELECT * FROM enrollments WHERE reference_code=?", (code,), one=True)
    kind = None
    if e:
        kind = "enrollment"
        sid, tid = e["student_id"], e["term_id"]
    elif code.startswith("COR-"):
        parts = code.split("-", 2)
        if len(parts) == 3 and parts[1].isdigit():
            s = query("SELECT * FROM students WHERE student_no=?", (parts[2],), one=True)
            t = query("SELECT * FROM terms WHERE id=?", (parts[1],), one=True)
            if s and t:
                kind, sid, tid = "cor", s["id"], t["id"]
                e = query("SELECT * FROM enrollments WHERE student_id=? AND term_id=?",
                          (sid, tid), one=True)
    if kind:
        s = get_student(sid)
        t = query("SELECT * FROM terms WHERE id=?", (tid,), one=True)
        c = query("SELECT * FROM clearances WHERE student_id=? AND term_id=?",
                  (sid, tid), one=True)
        units = query("SELECT COALESCE(SUM(units),0) AS u, COUNT(*) AS n FROM cor_subjects "
                      "WHERE student_id=? AND term_id=?", (sid, tid), one=True)
        data = {
            "kind": kind, "code": code, "student_no": s["student_no"],
            "name": s["full_name"], "program": f"{s['dept_name']} — {s['year_level']} "
                     f"(Section {s['section_name']})", "level": s["level_type"],
            "term": t["name"],
            "clearance": ("Completed (8/8)" if c and c["status"] == "completed"
                          else f"In Progress ({c['current_step']}/8)" if c else "Not Started"),
            "enrolled": bool(e and e["status"] == "enrolled"),
            "enrolled_at": e["approved_at"] if e else None,
            "subjects": units["n"], "units": units["u"],
        }
    return render_template("verify.html", data=data, code=code)


@bp.route("/files/<int:file_id>")
@login_required
def serve_file(file_id):
    f = query("""SELECT up.*, cs.step_no, c.student_id FROM uploads up
                 JOIN clearance_steps cs ON cs.id=up.step_id
                 JOIN clearances c ON c.id=cs.clearance_id WHERE up.id=?""",
              (file_id,), one=True)
    if not f:
        abort(404)
    user = current_user()
    if user["role"] == "student":
        s = query("SELECT id FROM students WHERE user_id=?", (user["id"],), one=True)
        if not s or s["id"] != f["student_id"]:
            abort(403)
    mime = mimetypes.guess_type(f["original_name"])[0] or "application/octet-stream"
    return send_from_directory(UPLOAD_DIR, f["stored_name"], mimetype=mime,
                               as_attachment=bool(request.args.get("download")),
                               download_name=f["original_name"])


@bp.route("/offices/<int:oid>/sample")
@login_required
def office_sample(oid):
    office = query("SELECT * FROM offices WHERE id=?", (oid,), one=True)
    if not office or not office["sample_file"]:
        abort(404)
    path = os.path.join(UPLOAD_DIR, office["sample_file"])
    if not os.path.exists(path):
        abort(404)
    mime = mimetypes.guess_type(office["sample_file"])[0] or "application/octet-stream"
    return send_from_directory(UPLOAD_DIR, office["sample_file"], mimetype=mime,
                               as_attachment=bool(request.args.get("download")),
                               download_name=f"WIC-Step-{office['step_no']}-Sample-Form."
                               + office["sample_file"].rsplit(".", 1)[-1])


@bp.route("/api/notifications")
@login_required
def notifications_api():
    user = current_user()
    rows = query("""SELECT id, message, link, is_read, created_at FROM notifications
                    WHERE user_id=? ORDER BY id DESC LIMIT 15""", (user["id"],))
    unread = query("SELECT COUNT(*) AS c FROM notifications WHERE user_id=? AND is_read=0",
                   (user["id"],), one=True)["c"]
    return jsonify({"unread": unread, "items": [dict(r) for r in rows]})


@bp.route("/notifications/read", methods=["POST"])
@login_required
def notifications_read():
    user = current_user()
    execute("UPDATE notifications SET is_read=1 WHERE user_id=? AND is_read=0", (user["id"],))
    return jsonify({"ok": True})
