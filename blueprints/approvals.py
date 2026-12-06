from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user

from extensions import db
from models import Event
from utils.decorators import role_required

bp = Blueprint("approvals", __name__)


def _pending_query():
    """Queue of events awaiting SSG action."""
    return Event.query.filter_by(status="PENDING_SSG")


@bp.route("/")
@login_required
@role_required("SSG")
def index():
    filter_tab = request.args.get("tab", "pending")

    # SSG sees: queue (PENDING_SSG), history (APPROVED), rejections (REJECTED)
    all_q = Event.query.filter(
        Event.status.in_(["PENDING_SSG", "APPROVED", "REJECTED"])
    )

    if filter_tab == "pending":
        q = _pending_query().order_by(Event.created_at.desc()).all()
    elif filter_tab == "approved":
        q = all_q.filter_by(status="APPROVED").order_by(Event.event_date.desc()).all()
    elif filter_tab == "rejected":
        q = all_q.filter_by(status="REJECTED").order_by(Event.event_date.desc()).all()
    else:
        q = all_q.order_by(Event.created_at.desc()).all()

    counts = {
        "pending":  _pending_query().count(),
        "approved": Event.query.filter_by(status="APPROVED").count(),
        "rejected": Event.query.filter_by(status="REJECTED").count(),
        "all":      all_q.count(),
    }

    return render_template("approvals.html", events=q, tab=filter_tab, counts=counts)


@bp.route("/<int:eid>/approve", methods=["POST"])
@login_required
@role_required("SSG")
def approve(eid):
    ev = db.session.get(Event, eid) or abort(404)
    if ev.status != "PENDING_SSG":
        flash("Only PENDING_SSG proposals can be approved.", "warning")
        return redirect(url_for("approvals.index"))

    remarks = request.form.get("remarks", "").strip()
    ev.status = "APPROVED"
    ev.remarks = remarks or "Approved by SSG."
    db.session.commit()
    flash(f"\u201c{ev.title}\u201d APPROVED.", "success")
    return redirect(url_for("approvals.index"))


@bp.route("/<int:eid>/reject", methods=["POST"])
@login_required
@role_required("SSG")
def reject(eid):
    ev = db.session.get(Event, eid) or abort(404)
    if ev.status != "PENDING_SSG":
        flash("Only PENDING_SSG proposals can be rejected.", "warning")
        return redirect(url_for("approvals.index"))

    ev.status = "REJECTED"
    ev.remarks = request.form.get("remarks", "No reason provided.").strip()
    db.session.commit()
    flash(f"\u201c{ev.title}\u201d rejected.", "info")
    return redirect(url_for("approvals.index"))