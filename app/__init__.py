import inspect
import logging
from pathlib import Path
from sendgrid import SendGridAPIClient
from flask_qrcode import QRcode
from qrcode.image.svg import SvgPathImage
from config import Config
from flask import Flask
from flask_migrate import Migrate
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from flask_compress import Compress
import sentry_sdk
from sentry_sdk.scrubber import DEFAULT_DENYLIST, EventScrubber
from werkzeug.middleware.proxy_fix import ProxyFix
from .commands import create_admin, update_users, update_app, doctor
from .extensions.flask_permissions import PermissionManager
from .extensions.flask_settings import SettingsManager
from .extensions.flask_shortcuts import ShortcutManager
from .extensions.flask_audit import AuditManager
from .extensions.twilio import create_twilio_client, twilio_client

# Create global instances of extensions
db = SQLAlchemy(add_models_to_shell=True)
migrate = Migrate()
login = LoginManager()
sendgrid_client = SendGridAPIClient()
qr = QRcode()
compress = Compress()
pm = PermissionManager()
sm = SettingsManager()
shortcuts = ShortcutManager()
audit = AuditManager()
event_scrubber = EventScrubber(
    denylist=DEFAULT_DENYLIST + ['raw_key', 'hashed_key', 'previous_hashed_key', 'TWILIO_API_KEY_SECRET'],
    recursive=True, send_default_pii=True,
)


def create_app(cfg: Config = Config) -> Flask:
    # If the config has not been instantiated, do so
    if inspect.isclass(cfg):
        cfg = cfg()
        logging.info("Manually instantiated config class.")

    app = Flask(__name__, template_folder=getattr(cfg, "TEMPLATE_FOLDER", None), static_folder=getattr(cfg, "STATIC_FOLDER", None))

    app.config.from_object(cfg)

    if app.config.get("BEHIND_PROXY"):
        app.wsgi_app = ProxyFix(
            app.wsgi_app,
            x_for=app.config.get("PROXY_X_FOR_HOPS", 1),
            x_proto=1,
            x_host=1,
            x_port=1,
        )

    db.init_app(app)
    migrate.init_app(app, db)
    login.init_app(app)
    login.login_view = 'auth.login'
    if (app.config.get('TWILIO_ACCOUNT_SID') and app.config.get('TWILIO_API_KEY_SID')
            and app.config.get('TWILIO_API_KEY_SECRET')):
        app.extensions["twilio"] = create_twilio_client(app.config)
    sendgrid_client.api_key = app.config.get('SENDGRID_API_KEY')
    sendgrid_client.auth = f'Bearer {sendgrid_client.api_key}'
    sendgrid_client.reset_request_headers()
    qr.init_app(app)
    app.add_template_global(SvgPathImage, "qr_svg_factory")
    compress.init_app(app)
    pm.init_app(app)
    sm.init_app(app)
    audit.init_app(app, db)
    if app.config.get('SENTRY_DSN'):
        sentry_sdk.init(
            dsn=app.config.get('SENTRY_DSN'),
            send_default_pii=True,
            event_scrubber=event_scrubber,
            traces_sample_rate=1.0,
            environment=app.config.get('FLASK_ENV'),
        )

    # Context processors
    @app.context_processor
    def app_name():
        return dict(app_name=sm.system_setting("application.name"))

    @app.context_processor
    def app_abbr():
        return dict(app_abbr=sm.system_setting("application.abbreviation"))

    @app.context_processor
    def site_theme():
        return dict(site_theme=sm.system_setting("application.default_theme"))

    @app.context_processor
    def branding_assets():
        if not app.has_static_folder:
            return {}
        logo_directory = Path(app.static_folder) / "logo"

        def find_asset(name, extensions):
            for extension in extensions:
                filename = f"{name}.{extension}"
                if (logo_directory / filename).is_file():
                    return f"logo/{filename}"
            return None

        return dict(
            header_logo=find_asset("logo", ("svg", "png", "webp", "jpg", "jpeg")),
            favicon=find_asset("favicon", ("ico", "png", "svg")),
        )

    # Register CLI commands
    app.cli.add_command(create_admin)
    app.cli.add_command(update_users)
    app.cli.add_command(update_app)
    app.cli.add_command(doctor)

    from . import models

    from .core import core as core_blueprint
    app.register_blueprint(core_blueprint)
    from .core.helper import route_url, datetime_iso, format_datetime, is_external_url
    app.add_template_global(route_url, name="route_url")
    app.add_template_global(is_external_url, name="is_external_url")
    app.add_template_filter(datetime_iso, name="datetime_iso")
    app.add_template_filter(format_datetime, name="format_datetime")

    from .auth import auth as auth_blueprint
    app.register_blueprint(auth_blueprint, url_prefix='/auth')

    from .api import apiv1 as api_blueprint
    app.register_blueprint(api_blueprint, url_prefix='/api/v1')
    from .api.helper import log_api_key_usage
    app.after_request(log_api_key_usage)

    from .docs import docs as docs_blueprint
    app.register_blueprint(docs_blueprint, url_prefix='/docs')

    from .errors import errors
    app.register_blueprint(errors)

    from .cli import tools
    app.cli.add_command(tools)

    return app
