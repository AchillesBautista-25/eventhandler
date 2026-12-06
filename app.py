from flask import Flask, render_template
from config import Config
from extensions import db, login_manager, oauth
from seed import init_db


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    db.init_app(app)
    login_manager.init_app(app)
    oauth.init_app(app)

    if app.config["GOOGLE_CLIENT_ID"] and app.config["GOOGLE_CLIENT_SECRET"]:
        oauth.register(
            name="google",
            client_id=app.config["GOOGLE_CLIENT_ID"],
            client_secret=app.config["GOOGLE_CLIENT_SECRET"],
            server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
            client_kwargs={"scope": "openid email profile"},
        )

    from blueprints.auth       import bp as auth_bp
    from blueprints.dashboard  import bp as dash_bp
    from blueprints.approvals  import bp as approvals_bp
    from blueprints.events     import bp as events_bp
    from blueprints.reports    import bp as reports_bp
    from blueprints.settings   import bp as settings_bp
    from blueprints.attendance import bp as attendance_bp
    from blueprints.student    import bp as student_bp

    app.register_blueprint(auth_bp,       url_prefix="/auth")
    app.register_blueprint(dash_bp,       url_prefix="")
    app.register_blueprint(approvals_bp,  url_prefix="/approvals")
    app.register_blueprint(events_bp,     url_prefix="/events")
    app.register_blueprint(reports_bp,    url_prefix="/reports")
    app.register_blueprint(settings_bp,   url_prefix="/settings")
    app.register_blueprint(attendance_bp, url_prefix="/attendance")
    app.register_blueprint(student_bp,    url_prefix="/student")

    @app.context_processor
    def inject_globals():
        from flask_login import current_user
        from models import Event
        pending = 0
        # Approvals badge is SSG-only (SAS is monitoring-only)
        if current_user.is_authenticated and current_user.role == "SSG":
            pending = Event.query.filter_by(status="PENDING_SSG").count()
        return {"pending_badge": pending}

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("errors.html", code=403,
                               message="You don't have permission to access this page."), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("errors.html", code=404,
                               message="Page not found."), 404

    return app


def _migrate_users_schema(app):
    """
    Idempotent in-place migration for student sign-up columns on `users`.

    Runs BEFORE init_db(app) so seed_db() never queries a column that
    hasn't been added yet on an existing SQLite database.
    """
    from sqlalchemy import text, inspect
    with app.app_context():
        try:
            insp = inspect(db.engine)
            tables = set(insp.get_table_names())

            # Fresh DB — table doesn't exist yet; create_all() in init_db()
            # will create it with all columns already present.
            if "users" not in tables:
                return

            cols = {c["name"] for c in insp.get_columns("users")}
            new_cols = {
                "age": "INTEGER",
                "birthday": "DATE",
                "place_of_birth": "VARCHAR(200)",
                "face_photo_path": "VARCHAR(255)",
                "id_front_path": "VARCHAR(255)",
                "id_back_path": "VARCHAR(255)",
                "cor_file_path": "VARCHAR(255)",
            }
            for name, col_type in new_cols.items():
                if name not in cols:
                    with db.engine.begin() as conn:
                        conn.execute(
                            text(f"ALTER TABLE users ADD COLUMN {name} {col_type}")
                        )
        except Exception as exc:
            print(f"[users-migration] {exc}")


app = create_app()

# Run users migration BEFORE seeding, so seed_db() never hits a missing column.
_migrate_users_schema(app)

# init_db() additionally re-runs a broader _migrate_schema() (users/events/
# attendance_logs) right after create_all() and before seed_db() — both
# helpers are idempotent, so running them twice is harmless.
init_db(app)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=app.config["PORT"], debug=True)