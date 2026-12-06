from flask import (Blueprint, render_template, request, redirect,
                   url_for, flash, abort)
from flask_login import login_required, current_user

from extensions import db
from models import User
from utils.decorators import role_required

bp = Blueprint("settings", __name__)


@bp.route("/")
@login_required
def index():
    users = None
    if current_user.role == "SAS":
        users = User.query.order_by(User.created_at.desc()).all()
    return render_template("settings.html", users=users)


@bp.route("/members")
@login_required
def members():
    """
    Roster visible at /settings/members.

    - CLUB officers see only members of their own organization.
    - SSG and SAS (whose organization_name is office-specific, not a
      student org) see every user — otherwise their filter would
      return only themselves.
    """
    q = User.query
    if current_user.role == "CLUB" and current_user.organization_name:
        q = q.filter_by(organization_name=current_user.organization_name)

    members = q.order_by(User.full_name).all()
    return render_template("members.html", members=members)


@bp.route("/profile", methods=["POST"])
@login_required
def update_profile():
    current_user.full_name = request.form.get(
        "full_name", current_user.full_name
    ).strip()
    current_user.email = request.form.get(
        "email", current_user.email
    ).strip()
    current_user.organization_name = (
        request.form.get("organization_name", "").strip() or None
    )
    db.session.commit()
    flash("Profile updated.", "success")
    return redirect(url_for("settings.index"))


@bp.route("/password", methods=["POST"])
@login_required
def update_password():
    """
    Change the signed-in user's password.

    Validates:
      • current_password matches the stored hash
      • new_password meets the minimum length (8 chars)
      • new_password != current_password (cannot reuse the same password)
      • confirm_password == new_password

    On success: persists the new hash and flashes a confirmation.
    """
    current_pw = request.form.get("current_password", "")
    new_pw = request.form.get("new_password", "")
    confirm_pw = request.form.get("confirm_password", "")

    MIN_LENGTH = 8

    # ---- Validation ----
    if not current_pw or not current_user.check_password(current_pw):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("settings.index") + "#change-password")

    if len(new_pw) < MIN_LENGTH:
        flash(
            f"New password must be at least {MIN_LENGTH} characters.",
            "error",
        )
        return redirect(url_for("settings.index") + "#change-password")

    if new_pw == current_pw:
        flash(
            "New password must be different from the current password.",
            "error",
        )
        return redirect(url_for("settings.index") + "#change-password")

    if new_pw != confirm_pw:
        flash("New passwords do not match.", "error")
        return redirect(url_for("settings.index") + "#change-password")

    # ---- Persist ----
    current_user.set_password(new_pw)
    db.session.commit()
    flash("Password updated successfully.", "success")
    return redirect(url_for("settings.index") + "#change-password")


@bp.route("/users/<int:uid>/role", methods=["POST"])
@login_required
@role_required("SAS")
def change_role(uid):
    user = db.session.get(User, uid) or abort(404)
    new_role = request.form.get("role")
    if new_role not in ("CLUB", "SSG", "SAS"):
        abort(400)
    user.role = new_role
    db.session.commit()
    flash(f"{user.full_name} is now {new_role}.", "success")
    return redirect(url_for("settings.index"))