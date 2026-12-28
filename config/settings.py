"""Settings for the KL-CIIE event portal.

Every value that differs between machines comes from an environment variable
(or a local .env file). See .env.example for the full list.
"""

from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

DEBUG = env.bool("DEBUG", default=False)
TESTING = env.bool("TESTING", default=False)

SECRET_KEY = env("SECRET_KEY", default="")
if not SECRET_KEY:
    if DEBUG or TESTING:
        SECRET_KEY = "dev-only-insecure-key"
    else:
        raise ImproperlyConfigured("Set SECRET_KEY in the environment.")

ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])
SITE_URL = env("SITE_URL", default="http://localhost:8000").rstrip("/")

INSTALLED_APPS = [
    "ops.apps.RepairsConfig",  # Django's admin
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "pgtrigger",
    "pghistory",
    "people",
    "ops",
    "mailer",
    "events",
    "access",
    "registrations",
    "teams",
    "attendance",
    "checkin",
    "results",
    "feedback",
    "certificates",
    "reports",
    "judging",
    "details",
    "uploads",
    "hackathon",
    "times",
    "programme",
    "helpdesk",
    "notices",
    "sqlconsole",
]

MIDDLEWARE = [
    "ops.middleware.HealthCheckMiddleware",
    "ops.once.OnceAPageMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "ops.middleware.WholePageMiddleware",
    "people.middleware.PasswordChangeRequiredMiddleware",
    "pghistory.middleware.HistoryMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "ops.context_processors.portal",
                "access.context_processors.work",
                "admins.context_processors.to_do",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": env.db(
        "DATABASE_URL", default="postgres://ciie:ciie@localhost:5432/ciie"
    )
}
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=60)
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True

# Shared through the database, so rate limits hold across processes without Redis.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "django_cache",
    }
}
if TESTING:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "people.Person"
# Person.email is unique through a case-insensitive constraint, not unique=True,
# because walk-ins may have no email at all.
SILENCED_SYSTEM_CHECKS = ["auth.W004"]

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG or TESTING
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}

# --- Sessions and security -------------------------------------------------
SESSION_COOKIE_AGE = 60 * 60 * 24 * 60  # 60 days: people sign in once a season
SESSION_COOKIE_SECURE = env.bool("SECURE_COOKIES", default=not DEBUG)
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=False)
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=0)
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

# --- Sign-in (django-allauth) ----------------------------------------------
# Everyone signs in with an email or ID of theirs and a password. An emailed code is only for a new
# account and for a forgotten password: it shows that the email is theirs, and then they choose a password.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "signin"
LOGIN_REDIRECT_URL = "my_events"
ACCOUNT_LOGOUT_REDIRECT_URL = "event_list"
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*"]
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_LOGIN_BY_CODE_ENABLED = True  # the second door of the sign-in page (people.views.CodeDoor)
ACCOUNT_EMAIL_VERIFICATION_BY_CODE_ENABLED = True  # another email for your account
# Six numbers, which a phone's number keys type quickly. Few tries for each code, and few codes for each email, keep them safe.
ACCOUNT_LOGIN_BY_CODE_FORMAT = ACCOUNT_EMAIL_VERIFICATION_BY_CODE_FORMAT = {"numeric": True, "length": 6, "dashed": False}
ACCOUNT_LOGIN_BY_CODE_TIMEOUT = ACCOUNT_EMAIL_VERIFICATION_BY_CODE_TIMEOUT = 15 * 60  # emails can be slow in a rush
ACCOUNT_LOGIN_BY_CODE_MAX_ATTEMPTS = ACCOUNT_EMAIL_VERIFICATION_BY_CODE_MAX_ATTEMPTS = 5
ACCOUNT_SESSION_REMEMBER = True
ACCOUNT_PREVENT_ENUMERATION = False
ACCOUNT_EMAIL_SUBJECT_PREFIX = "[KL-CIIE] "
ACCOUNT_ADAPTER = "people.adapters.AccountAdapter"
ACCOUNT_FORMS = {"add_email": "people.forms.AddEmailForm"}
# Caddy stands in front of the site and passes on each visitor's own address. Without this, every visitor would seem to
# come from Caddy's address, and the limits per address would count them all as one person.
ALLAUTH_TRUSTED_PROXY_COUNT = 1
# A whole campus can share one address, so this fits a full hall asking for codes at once. The limits for each email stay small.
ACCOUNT_RATE_LIMITS = {"request_login_code": "300/m/ip,5/m/key,10/h/key"}
SOCIALACCOUNT_ADAPTER = "people.adapters.SocialAccountAdapter"
SOCIALACCOUNT_AUTO_SIGNUP = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION = False
SOCIALACCOUNT_ONLY = False

# Each of these two is there only once its client ID is set. Whether its button shows is a switch of the website (ops/switches.py).
SOCIALACCOUNT_PROVIDERS = {}
GOOGLE_CLIENT_ID = env("GOOGLE_CLIENT_ID", default="")
if GOOGLE_CLIENT_ID:
    INSTALLED_APPS.append("allauth.socialaccount.providers.google")
    SOCIALACCOUNT_PROVIDERS["google"] = {
        "APPS": [{"client_id": GOOGLE_CLIENT_ID, "secret": env("GOOGLE_CLIENT_SECRET", default=""), "key": ""}],
        "SCOPE": ["profile", "email"],
        "AUTH_PARAMS": {"prompt": "select_account"},
        # Google confirms the address, so a Google login may join an existing person with the same verified email.
        "EMAIL_AUTHENTICATION": True,
        "EMAIL_AUTHENTICATION_AUTO_CONNECT": True,
    }
MICROSOFT_CLIENT_ID = env("MICROSOFT_CLIENT_ID", default="")
KL_MICROSOFT_TENANT_ID = env("KL_MICROSOFT_TENANT_ID", default="")
if MICROSOFT_CLIENT_ID:
    INSTALLED_APPS.append("allauth.socialaccount.providers.microsoft")
    SOCIALACCOUNT_PROVIDERS["microsoft"] = {
        "APPS": [{
            "client_id": MICROSOFT_CLIENT_ID, "secret": env("MICROSOFT_CLIENT_SECRET", default=""), "key": "",
            "settings": {"tenant": KL_MICROSOFT_TENANT_ID or "organizations"},  # a specific tenant ID lets only KL accounts sign in
        }],
        "SCOPE": ["User.Read"],
    }

# --- KL-specific rules -------------------------------------------------------
KL_EMAIL_DOMAINS = [d.lower() for d in env.list("KL_EMAIL_DOMAINS", default=["kluniversity.in"])]
# KL addresses are the student ID plus the KL domain.
KL_STUDENT_ID_PATTERN = env("KL_STUDENT_ID_PATTERN", default=r"^\d{8,12}$")
# How a KL ID that somebody types becomes an email.
KL_STUDENT_EMAIL_FORMAT = env("KL_STUDENT_EMAIL_FORMAT", default="{id}@kluniversity.in")

CLUB_NAME = env("CLUB_NAME", default="KL-CIIE")
CLUB_CONTACT_EMAIL = env("CLUB_CONTACT_EMAIL", default="klciie@kluniversity.in")

# --- Email -------------------------------------------------------------------
# The Gmail API sends the emails once GMAIL_REFRESH_TOKEN is set; the token comes from `manage.py gmail_authorize`. Without it EMAIL_URL
# says how: consolemail:// prints them, smtp+tls://user:password@smtp.example.com:587 takes any mail server.
_email = env.email_url("EMAIL_URL", default="consolemail://")
EMAIL_BACKEND = _email["EMAIL_BACKEND"]
for _key in ("EMAIL_HOST", "EMAIL_PORT", "EMAIL_HOST_USER", "EMAIL_HOST_PASSWORD", "EMAIL_USE_TLS", "EMAIL_USE_SSL"):
    if _key in _email:
        globals()[_key] = _email[_key]
EMAIL_TIMEOUT = 30  # seconds: a mail server that doesn't answer never holds up the queue
GMAIL_CLIENT_ID = env("GMAIL_CLIENT_ID", default="")
GMAIL_CLIENT_SECRET = env("GMAIL_CLIENT_SECRET", default="")
GMAIL_REFRESH_TOKEN = env("GMAIL_REFRESH_TOKEN", default="")
if GMAIL_REFRESH_TOKEN:
    EMAIL_BACKEND = "ops.gmail.GmailAPIBackend"
if TESTING:
    EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default=f"{CLUB_NAME} <noreply@localhost>")
SERVER_EMAIL = DEFAULT_FROM_EMAIL

MAIL_SEND_INLINE = env.bool("MAIL_SEND_INLINE", default=True)
MAIL_DAILY_CAP = env.int("MAIL_DAILY_CAP", default=450)
MAIL_CODE_RESERVE = env.int("MAIL_CODE_RESERVE", default=100)
# Kept for emails to one person, such as login details: letters to many people at once stop this much earlier.
MAIL_SINGLE_RESERVE = env.int("MAIL_SINGLE_RESERVE", default=50)
# Emails per minute (an Outlook mailbox allows about 30). MAIL_PER_MINUTE_CAP wins over the older name.
MAIL_RATE_PER_MINUTE = env.int("MAIL_PER_MINUTE_CAP", default=env.int("MAIL_RATE_PER_MINUTE", default=20))
# Codes go faster, because people are waiting for them: the Gmail API takes 60 emails a minute from one account.
MAIL_CODES_PER_MINUTE = env.int("MAIL_CODES_PER_MINUTE", default=50 if GMAIL_REFRESH_TOKEN else MAIL_RATE_PER_MINUTE)

# --- Backups -----------------------------------------------------------------
# Comma-separated rclone remotes, e.g. "gdrive:klciie-backups,onedrive:klciie-backups"
BACKUP_RCLONE_REMOTES = env.list("BACKUP_RCLONE_REMOTES", default=[])
BACKUP_AGE_RECIPIENT = env("BACKUP_AGE_RECIPIENT", default="")  # public key; private key stays in the password manager
BACKUP_INTERVAL_MINUTES = env.int("BACKUP_INTERVAL_MINUTES", default=60)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
}
