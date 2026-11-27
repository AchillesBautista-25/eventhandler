from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user

from extensions import db
from models import Event
from utils.decorators import role_required

bp = Blueprint("approvals", __name__)

# Roles permitted to access /approvals/*.
# Keep in sync with the Approvals tab visibility rule in templates/_tabbar.html.
APPROVALS_ROLES = ("SSG", "SAS")


def _visible_query():
    """Events this role can currently act on."""
    if current_user.role == "SSG":
        return Event.query.filter_by(status="PENDING_SSG")
    if current_user.role == "SAS":
        return Event.query.filter_by(status="PENDING_SAS")
    return Event.query.filter(False)


@bp.route("/")
@login_required
@role_required(*APPROVALS_ROLES)
def index():
    filter_tab = request.args.get("tab", "pending")

    all_q = Event.query
    if current_user.role == "SSG":
        all_q = all_q.filter(Event.status.in_(["PENDING_SSG", "PENDING_SAS", "REJECTED"]))
    else:  # SAS
        all_q = all_q.filter(Event.status.in_(["PENDING_SAS", "APPROVED", "REJECTED"]))

    if filter_tab == "pending":
        q = _visible_query().order_by(Event.created_at.desc()).all()
    elif filter_tab == "approved":
        q = all_q.filter_by(status="APPROVED").order_by(Event.event_date.desc()).all()
    elif filter_tab == "rejected":
        q = all_q.filter_by(status="REJECTED").order_by(Event.event_date.desc()).all()
    else:
        q = all_q.order_by(Event.created_at.desc()).all()

    counts = {
        "pending":  _visible_query().count(),
        "approved": all_q.filter_by(status="APPROVED").count(),
        "rejected": all_q.filter_by(status="REJECTED").count(),
        "all":      all_q.count(),
    }

    return render_template("approvals.html", events=q, tab=filter_tab, counts=counts)


@bp.route("/<int:eid>/approve", methods=["POST"])
@login_required
@role_required(*APPROVALS_ROLES)
def approve(eid):
    ev = db.session.get(Event, eid) or abort(404)
    remarks = request.form.get("remarks", "").strip()

    if current_user.role == "SSG" and ev.status == "PENDING_SSG":
        ev.status = "PENDING_SAS"
        ev.remarks = remarks or "Endorsed by SSG."
        flash(f"\u201c{ev.title}\u201d endorsed to SAS.", "success")
    elif current_user.role == "SAS" and ev.status == "PENDING_SAS":
        ev.status = "APPROVED"
        ev.remarks = remarks or "Approved by SAS."
        flash(f"\u201c{ev.title}\u201d APPROVED.", "success")
    else:
        flash("Not awaiting your approval.", "warning")

    db.session.commit()
    return redirect(url_for("approvals.index"))


@bp.route("/<int:eid>/reject", methods=["POST"])
@login_required
@role_required(*APPROVALS_ROLES)
def reject(eid):
    ev = db.session.get(Event, eid) or abort(404)
    ev.status = "REJECTED"
    ev.remarks = request.form.get("remarks", "No reason provided.").strip()
    db.session.commit()
    flash(f"\u201c{ev.title}\u201d rejected.", "info")
    return redirect(url_for("approvals.index"))