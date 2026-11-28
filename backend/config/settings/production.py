import os

from .base import *

DEBUG = False
ALLOWED_HOSTS = [
    "zirkusmond.de",
    "www.zirkusmond.de",
    "localhost",
    "127.0.0.1",
]

CSRF_TRUSTED_ORIGINS = ["https://zirkusmond.de", "https://www.zirkusmond.de"]

CORS_ALLOWED_ORIGINS = [
    "https://zirkusmond.de",
    "https://www.zirkusmond.de",
]
CORS_ALLOW_CREDENTIALS = True

SESSION_COOKIE_SECURE = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = True
CSRF_COOKIE_SAMESITE = "Lax"
# __Host- prefix: browsers reject these cookies if set with a Domain attribute, so a sibling
# subdomain (e.g. monditos.zirkusmond.de) cannot overwrite them ("cookie tossing").
SESSION_COOKIE_NAME = "__Host-sessionid"
CSRF_COOKIE_NAME = "__Host-csrftoken"

PAYMENT_USES_SSL = True
FRONTEND_URL = os.environ.get("FRONTEND_URL", "https://zirkusmond.de")
PAYMENT_HOST = "zirkusmond.de"
