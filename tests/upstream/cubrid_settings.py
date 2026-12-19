"""Settings for running Django's own test suite against CUBRID (tests/runtests.py).

CUBRID can't create databases from SQL, so both aliases name pre-created, empty test
databases in TEST.NAME (see CONTRIBUTING.md).
"""

import os

_common = {
    "ENGINE": "django_pycubrid",
    "HOST": os.environ.get("CUBRID_HOST", "localhost"),
    "PORT": os.environ.get("CUBRID_PORT", "33000"),
    "USER": os.environ.get("CUBRID_USER", "dba"),
    "PASSWORD": os.environ["CUBRID_PASSWORD"],
    "NAME": os.environ["CUBRID_DATABASE"],
}

DATABASES = {
    "default": {**_common, "TEST": {"NAME": os.environ["CUBRID_TEST_DATABASE"]}},
    "other": {**_common, "TEST": {"NAME": os.environ["CUBRID_OTHER_TEST_DATABASE"]}},
}

SECRET_KEY = "django-cubrid-upstream-tests"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"
USE_TZ = False
