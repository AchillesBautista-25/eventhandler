import os
import re
import uuid
from datetime import datetime

from flask import (Blueprint, render_template, request, redirect,
                   url_for, flash, current_app)
from flask_login import login_user, logout_user, login_required, current_user
from werkzeug.utils import secure_filename

from extensions import db, oauth
from models import User

bp = Blueprint("auth", __name__)


# ---------------------------------------------------------------------------
# Sign-up configuration
# ---------------------------------------------------------------------------

ALLOWED_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_COR_EXT = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}
MAX_UPLOAD_BYTES = 5 * 1024 * 1024   # 5 MB per file
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
DEFAULT_STUDENT_PASSWORD = "password123"


def _post_login_redirect(user):
    """Send STUDENT to their own home, everyone else to the staff dashboard."""
    if getattr(user, "role", "") == "STUDENT":
        return url_for("student.index")
    return url_for("dashboard.home")


def _save_registration_file(file_storage, school_id, prefix, allowed_ext):
    """
    Save an uploaded file under static/uploads/registrations/<school_id>/.

    Returns the public-relative path (e.g. "uploads/registrations/<sid>/face_<id>.png")
    or None on failure.
    """
    if not file_storage or not file_storage.filename:
        return None
    safe_name = secure_filename(file_storage.filename)
    if not safe_name:
        return None
    ext = os.path.splitext(safe_name)[1].lower()
    if ext not in allowed_ext:
        return None

    base_dir = os.path.join(
        current_app.root_path, "static", "uploads", "registrations", school_id
    )
    os.makedirs(base_dir, exist_ok=True)
    stored = f"{prefix}_{uuid.uuid4().hex[:12]}{ext}"
    dest = os.path.join(base_dir, stored)
    file_storage.save(dest)

    try:
        size = os.path.getsize(dest)
    except OSError:
        return None
    if size > MAX_UPLOAD_BYTES:
        try:
            os.remove(dest)
        except OSError:
            pass
        return None

    return f"uploads/registrations/{school_id}/{stored}"


# ---------------------------------------------------------------------------
# Sign in
# ---------------------------------------------------------------------------

@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(_post_login_redirect(current_user))

    if request.method == "POST":
        school_id = (request.form.get("school_id") or "").strip()
        password  = request.form.get("password") or ""
        user = User.query.filter_by(school_id=school_id).first()
        if user and user.check_password(password):
            login_user(user, remember=True)
            flash(f"Welcome back, {user.full_name.split()[0]}!", "success")
            return redirect(_post_login_redirect(user))
        flash("Invalid School ID or password.", "error")

    return render_template("login.html", mode="signin")


# ---------------------------------------------------------------------------
# Student sign-up
# ---------------------------------------------------------------------------

@bp.route("/signup", methods=["GET", "POST"])
def signup():
    if current_user.is_authenticated:
        return redirect(_post_login_redirect(current_user))

    form_data = {
        "full_name": "",
        "age": "",
        "birthday": "",
        "place_of_birth": "",
        "school_id": "",
        "email": "",
    }

    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        age_raw = (request.form.get("age") or "").strip()
        birthday_s = (request.form.get("birthday") or "").strip()
        place_of_birth = (request.form.get("place_of_birth") or "").strip()
        school_id = (request.form.get("school_id") or "").strip()
        email = (request.form.get("email") or "").strip().lower()

        form_data.update({
            "full_name": full_name,
            "age": age_raw,
            "birthday": birthday_s,
            "place_of_birth": place_of_birth,
            "school_id": school_id,
            "email": email,
        })

        errors = []

        # ---- Required text fields ----
        if not full_name:
            errors.append("Full name is required.")
        if not school_id:
            errors.append("School ID is required.")
        if not place_of_birth:
            errors.append("Place of birth is required.")

        # ---- Email validation ----
        if not email:
            errors.append("Email is required.")
        elif not EMAIL_RE.match(email):
            errors.append("Please enter a valid email address.")

        # ---- Age ----
        age_val = None
        if not age_raw:
            errors.append("Age is required.")
        else:
            try:
                age_val = int(age_raw)
                if age_val < 10 or age_val > 100:
                    errors.append("Age must be between 10 and 100.")
            except ValueError:
                errors.append("Age must be a number.")

        # ---- Birthday ----
        birthday_val = None
        if not birthday_s:
            errors.append("Birthday is required.")
        else:
            try:
                birthday_val = datetime.strptime(birthday_s, "%Y-%m-%d").date()
            except ValueError:
                errors.append("Birthday must be a valid date (YYYY-MM-DD).")

        # ---- Duplicate checks ----
        if school_id and User.query.filter_by(school_id=school_id).first():
            errors.append(f"School ID “{school_id}” is already registered.")
        if email and User.query.filter_by(email=email).first():
            errors.append(f"Email “{email}” is already registered.")

        # ---- Required uploads ----
        face_file = request.files.get("face_photo")
        id_front_file = request.files.get("id_front")
        id_back_file = request.files.get("id_back")
        cor_file = request.files.get("cor_file")

        for label, f in [
            ("Face photo", face_file),
            ("ID (front)", id_front_file),
            ("ID (back)", id_back_file),
            ("Certificate of Registration (COR)", cor_file),
        ]:
            if not f or not f.filename:
                errors.append(f"{label} is required.")

        if errors:
            for err in errors:
                flash(err, "error")
            return render_template("login.html", mode="signup", form_data=form_data)

        # ---- Save uploads ----
        try:
            face_path = _save_registration_file(
                face_file, school_id, "face", ALLOWED_IMAGE_EXT
            )
            id_front_path = _save_registration_file(
                id_front_file, school_id, "id_front", ALLOWED_IMAGE_EXT
            )
            id_back_path = _save_registration_file(
                id_back_file, school_id, "id_back", ALLOWED_IMAGE_EXT
            )
            cor_path = _save_registration_file(
                cor_file, school_id, "cor", ALLOWED_COR_EXT
            )
        except Exception as exc:
            current_app.logger.exception("Signup file upload failed")
            flash(f"File upload failed: {exc}", "error")
            return render_template("login.html", mode="signup", form_data=form_data)

        if not all([face_path, id_front_path, id_back_path, cor_path]):
            flash(
                "One or more files could not be saved — check file type and size "
                "(images ≤ 5 MB; COR may also be PDF).",
                "error",
            )
            return render_template("login.html", mode="signup", form_data=form_data)

        # ---- Create user ----
        try:
            user = User(
                school_id=school_id,
                full_name=full_name,
                email=email,
                role="STUDENT",
                age=age_val,
                birthday=birthday_val,
                place_of_birth=place_of_birth,
                face_photo_path=face_path,
                id_front_path=id_front_path,
                id_back_path=id_back_path,
                cor_file_path=cor_path,
            )
            user.set_password(DEFAULT_STUDENT_PASSWORD)
            db.session.add(user)
            db.session.commit()
        except Exception as exc:
            db.session.rollback()
            current_app.logger.exception("Signup DB write failed")
            flash(f"Could not create account: {exc}", "error")
            return render_template("login.html", mode="signup", form_data=form_data)

        login_user(user, remember=True)
        flash(
            f"Welcome, {full_name.split()[0]}! Your default password is "
            f"“{DEFAULT_STUDENT_PASSWORD}” — change it in Settings after signing in.",
            "success",
        )
        return redirect(_post_login_redirect(user))

    return render_template("login.html", mode="signup", form_data=form_data)


# ---------------------------------------------------------------------------
# Google OAuth
# ---------------------------------------------------------------------------

@bp.route("/google")
def google_login():
    if not current_app.config["GOOGLE_CLIENT_ID"]:
        flash("Google OAuth is not configured on this server.", "warning")
        return redirect(url_for("auth.login"))

    redirect_uri = os.getenv("REDIRECT_URI") or url_for(
        "auth.google_callback", _external=True
    )
    return oauth.google.authorize_redirect(redirect_uri)


@bp.route("/callback")
def google_callback():
    try:
        token = oauth.google.authorize_access_token()
        info = token.get("userinfo") or oauth.google.parse_id_token(token)
        email = info.get("email", "").lower()
        name  = info.get("name") or email.split("@")[0]
        avatar = info.get("picture")

        user = User.query.filter_by(email=email).first()
        if not user:
            sid = "G-" + email.split("@")[0][:16]
            user = User(
                school_id=sid,
                full_name=name,
                email=email,
                role="STUDENT",
                avatar_url=avatar,
            )
            user.set_password(None)
            db.session.add(user)
            db.session.commit()
        else:
            if avatar:
                user.avatar_url = avatar
                db.session.commit()

        login_user(user, remember=True)
        flash(f"Welcome, {user.full_name.split()[0]}!", "success")
        return redirect(_post_login_redirect(user))
    except Exception as exc:  # pragma: no cover
        current_app.logger.exception("Google OAuth failed")
        flash(f"Google sign-in failed: {exc}", "error")
        return redirect(url_for("auth.login"))


@bp.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You have been signed out.", "info")
    return redirect(url_for("auth.login"))