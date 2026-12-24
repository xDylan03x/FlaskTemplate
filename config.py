import os
import logging
from dotenv import load_dotenv


class Config:
    def __init__(self):
        basedir = os.path.abspath(os.path.dirname(__file__))
        # After creating a .env file (you can use .env.example as a template), this will load it
        load_dotenv(os.path.join(basedir, ".env"))

        # Environment
        self.FLASK_ENV = os.environ.get("FLASK_ENV", "development")
        self.BYPASS_AUTHENTICATION = self.FLASK_ENV == "development" and os.getenv("BYPASS_AUTHENTICATION", 'False').lower() in ('true', '1', 't')

        # Site Basics
        self.ADMIN_PANEL = os.getenv("ADMIN_PANEL", 'False').lower() in ('true', '1', 't')

        # File uploads
        self.S3_UPLOAD_ENDPOINT_URL = os.environ.get("S3_UPLOAD_ENDPOINT_URL") or None
        self.S3_BUCKET_NAME = os.environ.get("S3_BUCKET_NAME") or None
        self.MAX_UPLOAD_SIZE = 25 * 1024 * 1024  # 25 MB
        self.ALLOWED_CONTENT_TYPES = {
            "image/jpeg",
            "image/png",
            "image/webp",
            "application/pdf",
            "text/csv",
        }

        # Trusted Hosts
        trusted = os.environ.get("TRUSTED_HOSTS")
        self.TRUSTED_HOSTS = (
            [item.strip() for item in trusted.split(",") if item.strip()]
            if trusted is not None else []
        )
        if not self.TRUSTED_HOSTS:
            if self.FLASK_ENV == "production":
                raise RuntimeError("TRUSTED_HOSTS must be configured in production.")
            self.TRUSTED_HOSTS = ["localhost:8080", "127.0.0.1:8080"]

        # Database URI
        self.SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", None)
        if not self.SQLALCHEMY_DATABASE_URI:
            raise RuntimeError("DATABASE_URL must be configured.")

        # Secret Key
        self.SECRET_KEY = os.environ.get('SECRET_KEY', None)
        if not self.SECRET_KEY:
            if self.FLASK_ENV == "production":
                raise RuntimeError("SECRET_KEY must be configured in production.")
            self.SECRET_KEY = "dev_secret"

        self.SSL_REDIRECT = False
        self.SQLALCHEMY_TRACK_MODIFICATIONS = False
        self.SQLALCHEMY_RECORD_QUERIES = True

        self.TEMPLATE_FOLDER = os.path.join(basedir, "app", "core", "templates")
        self.STATIC_FOLDER = os.path.join(basedir, "app", "core", "static")

        # For each OAuth2 provider, set up the necessary configuration below.
        self.OAUTH2_PROVIDERS = {
            "google": {
                "client_id": os.environ.get("OAUTH2_GOOGLE_CLIENT_ID"),
                "client_secret": os.environ.get("OAUTH2_GOOGLE_CLIENT_SECRET"),
                "authorize_url": "https://accounts.google.com/o/oauth2/auth",
                "token_url": "https://accounts.google.com/o/oauth2/token",
                "userinfo": {
                    "url": "https://www.googleapis.com/oauth2/v3/userinfo",
                    "email": lambda json: json["email"],
                },
                "scopes": ["https://www.googleapis.com/auth/userinfo.email"],
            },
        }

        # Twilio configuration - to use another provider, modify accordingly and
        # update the core/helper.py files and auth/helper.py files
        self.TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID", None)
        self.TWILIO_API_KEY_SID = os.environ.get("TWILIO_API_KEY_SID", None)
        self.TWILIO_API_KEY_SECRET = os.environ.get("TWILIO_API_KEY_SECRET", None)
        self.TWILIO_SERVICE_SID = os.environ.get("TWILIO_SERVICE_SID", None)
        self.ENABLE_PASSKEYS = os.getenv("ENABLE_PASSKEYS", 'False').lower() in ('true', '1', 't')
        self.FROM_PHONE_NUMBER = os.environ.get("FROM_PHONE_NUMBER", None)

        # Sendgrid configuration - to use another provider, modify accordingly and update the core/helper.py
        self.FROM_EMAIL = os.environ.get("FROM_EMAIL", None)
        self.SENDGRID_API_KEY = os.environ.get("SENDGRID_API_KEY", None)
        self.SENDGRID_EMAIL_TEMPLATE_ID = os.environ.get("SENDGRID_EMAIL_TEMPLATE_ID", None)

        # Sentry configuration
        self.SENTRY_DSN = os.environ.get("SENTRY_DSN", None)

        self.BEHIND_PROXY = os.getenv("BEHIND_PROXY", "false").lower() in ("true", "1", "t")
        try:
            self.PROXY_X_FOR_HOPS = int(os.environ.get("PROXY_X_FOR_HOPS", "1"))
        except ValueError as error:
            raise RuntimeError("PROXY_X_FOR_HOPS must be a positive integer.") from error
        if self.PROXY_X_FOR_HOPS < 1:
            raise RuntimeError("PROXY_X_FOR_HOPS must be a positive integer.")

        # Other Checks
        if self.ADMIN_PANEL:
            logging.warning("The admin panel contains sensitive information and should be disabled in production.")
        if self.SECRET_KEY == "dev_secret":
            logging.warning("Using default secret key. This is insecure and should be changed in production.")
        if (not self.TWILIO_ACCOUNT_SID or not self.TWILIO_API_KEY_SID or not self.TWILIO_API_KEY_SECRET
                or not self.TWILIO_SERVICE_SID or not self.FROM_PHONE_NUMBER):
            logging.fatal("Twilio configuration is incomplete.")
        if not self.FROM_EMAIL or not self.SENDGRID_API_KEY or not self.SENDGRID_EMAIL_TEMPLATE_ID:
            logging.fatal("Sendgrid configuration is incomplete.")
