import os
from flask import Flask, session, redirect, request, flash, g
from database import init_app_db, seed_if_empty, query, DB_PATH
from helpers import current_user, active_term, portal_home

from routes.auth import bp as auth_bp
from routes.student import bp as student_bp
from routes.staff import bp as staff_bp
from routes.admin import bp as admin_bp
from routes.public import bp as public_bp

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("WIC_SECRET", "wic-capstone-dev-secret-change-in-prod")
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # hard request cap; per-file 5 MB enforced in helpers
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

init_app_db(app)
seed_if_empty()

app.register_blueprint(auth_bp)
app.register_blueprint(student_bp)
app.register_blueprint(staff_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(public_bp)


@app.template_filter("money")
def money(v):
    try:
        return "\u20b1{:,.2f}".format(float(v or 0))
    except (TypeError, ValueError):
        return "\u20b10.00"


@app.context_processor
def inject_globals():
    user = current_user()
    terms = query("SELECT * FROM terms ORDER BY id DESC")
    ctx = {
        "current_user": user,
        "terms": terms,
        "active_term": active_term(),
        "unread_count": 0,
        "brand_name": "Winzelle International College (WIC) Inc.",
    }
    if user:
        row = query("SELECT COUNT(*) AS c FROM notifications WHERE user_id=? AND is_read=0",
                    (user["id"],), one=True)
        ctx["unread_count"] = row["c"]
        ctx["portal_home"] = portal_home(user["role"])
    return ctx


@app.errorhandler(413)
def too_large(e):
    flash("Upload rejected: file exceeds the size limit (max 5 MB per file).", "error")
    return redirect(request.referrer or "/")


@app.errorhandler(404)
def not_found(e):
    return ("<div style='font-family:sans-serif;text-align:center;padding:60px'>"
            "<h1 style='color:#4A151B'>404 — Page Not Found</h1>"
            "<a href='/' style='color:#C59B27'>Return to portal</a></div>"), 404


@app.errorhandler(403)
def forbidden(e):
    flash("You do not have permission to perform that action.", "error")
    return redirect(portal_home(session.get("role", "")) if session.get("uid") else "/login")


if __name__ == "__main__":
    print(f" * WIC database: {DB_PATH}")
    app.run(host="0.0.0.0", port=5000, debug=True)
