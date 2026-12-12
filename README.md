# Django CUBRID

An experimental Django ORM backend for CUBRID using [pycubrid](https://github.com/cubrid-lab/pycubrid).

The first target is Django 5.2, Python 3.11 or later, and CUBRID 11.4. Install from
this checkout while the package is in development.

```sh
python -m pip install -e .
```

Set your Django database engine to `django_pycubrid`.

```python
DATABASES = {
    "default": {
        "ENGINE": "django_pycubrid",
        "NAME": "your_cubrid_database",
        "HOST": "localhost",
        "PORT": 33000,
        "USER": "your_db_user",
        "PASSWORD": os.environ["CUBRID_PASSWORD"],
    }
}
```

Import `os` in your settings module. Use a disposable database while evaluating migrations.
For a pre-existing table, map its columns explicitly in a model with `managed = False`
and use an account with read-only grants.

## Validation

```sh
python -m unittest discover -s tests
CUBRID_DATABASE=testdb CUBRID_USER=dba CUBRID_PASSWORD='' python tests/live_smoke.py
```

The live smoke test expects an empty, disposable CUBRID database. It applies and
reverses a Django migration, exercises ORM CRUD, verifies an atomic rollback,
and reads a pre-existing table through an unmanaged model. The smoke test
creates Django's migration tracking table. `CUBRID_HOST` and `CUBRID_PORT` default
to `localhost` and `33000`.

The current scope is simple single-table models and basic lookups. Broader
Django migration operations, savepoints, relation handling, and `inspectdb`
are future compatibility work.
