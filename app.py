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
        if current_user.is_authenticated:
            if current_user.role == "SSG":
                pending = Event.query.filter_by(status="PENDING_SSG").count()
            elif current_user.role == "SAS":
                pending = Event.query.filter_by(status="PENDING_SAS").count()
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


app = create_app()
init_db(app)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=app.config["PORT"], debug=True)