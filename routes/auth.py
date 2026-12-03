from flask import Blueprint, request, session, redirect, flash, render_template
from werkzeug.security import check_password_hash
from database import query
from helpers import current_user, portal_home, audit

bp = Blueprint("auth", __name__)

PORTAL_ROLES = {
    "student": {"student"},
    "staff": {"adviser", "office", "cashier"},
    "admin": {"registrar", "admin"},
}


@bp.route("/")
def index():
    user = current_user()
    return redirect(portal_home(user["role"]) if user else "/login")


@bp.route("/login", methods=["GET"])
def login_page():
    user = current_user()
    if user:
        return redirect(portal_home(user["role"]))
    portal = request.args.get("portal", "student")
    if portal not in PORTAL_ROLES:
        portal = "student"
    return render_template("login.html", portal=portal)


@bp.route("/login", methods=["POST"])
def login_submit():
    portal = request.form.get("portal", "student")
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    if portal not in PORTAL_ROLES:
        flash("Invalid portal selection.", "error")
        return redirect("/login")
    if not username or not password:
        flash("Please enter your credentials.", "error")
        return redirect(f"/login?portal={portal}")
    user = query("SELECT * FROM users WHERE username=?", (username,), one=True)
    if not user or not check_password_hash(user["password_hash"], password):
        flash("Invalid ID/username or password.", "error")
        return redirect(f"/login?portal={portal}")
    if not user["is_active"]:
        flash("This account is deactivated. Contact the Administrator.", "error")
        return redirect(f"/login?portal={portal}")
    if user["role"] not in PORTAL_ROLES[portal]:
        labels = {"student": "Student Portal", "staff": "Adviser & Office Portal",
                  "admin": "Admin & Registrar Portal"}
        flash(f"This account cannot sign in through the {labels[portal]}. "
              "Use the correct portal tab.", "error")
        return redirect(f"/login?portal={portal}")
    session.clear()
    session["uid"] = user["id"]
    session["role"] = user["role"]
    session["portal"] = portal
    audit("LOGIN", f"{user['full_name']} signed in via {portal} portal.")
    flash(f"Welcome, {user['full_name']}!", "success")
    return redirect(portal_home(user["role"]))


@bp.route("/logout")
def logout():
    user = current_user()
    if user:
        audit("LOGOUT", f"{user['full_name']} signed out.")
    session.clear()
    flash("You have been logged out securely.", "success")
    return redirect("/login")
