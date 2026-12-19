# Django CUBRID

An experimental Django ORM backend for CUBRID using [pycubrid](https://github.com/cubrid-lab/pycubrid).

The first target is Django 5.2, Python 3.11 or later, and CUBRID 11.4. The package
is not published yet, so install it from a checkout of this repository into your
project's environment.

```sh
python -m pip install /path/to/django-cubrid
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

### Database shell

`manage.py dbshell` starts CUBRID's `csql` in client-server mode as
`csql -C -u USER NAME@HOST`, so the CUBRID client tools must be installed where you
run it. csql connects through the CUBRID master process rather than the broker, so
`PORT` isn't used. The password is never put on the command line; csql asks for it.

### Running your project's tests

CUBRID creates databases with the `cubrid createdb` utility and rejects SQL
`CREATE DATABASE`, so `manage.py test` can't create its own test database. Create an
empty database for it on the server and name it in `TEST`:

```python
DATABASES["default"]["TEST"] = {"NAME": "your_cubrid_test_database"}
```

The test name must differ from `NAME`. The test runner refuses to start if that
database isn't empty, unless you pass `--keepdb`. At the end of a normal run it drops
only the tables Django created there, and only in the database it prepared in that
run; it never creates or drops a database. `--parallel` is not supported. Test
suites without database tests don't need `TEST.NAME`.

When the test runner prepares the database it creates a marker table,
`django_pycubrid_test_marker`, there. `--keepdb` reuses a non-empty database only when
it has that marker, so a mistyped `TEST.NAME` that points at a real database is
refused before anything changes it. The marker is dropped together with the last
table at the end of a normal run, and stays while `--keepdb` keeps the tables. A
database kept with `--keepdb` before the marker existed is refused once: check that
`TEST.NAME` names your test database, then empty it, or mark it yourself with
`CREATE TABLE django_pycubrid_test_marker (created_at DATETIME)`.
The runner recognises its marker by that exact layout (one nullable `created_at
DATETIME` column) and by having no rows. A table that only has the marker's name is
not the marker: the runner refuses the database, with or without `--keepdb`, and
never drops that table.
For a pre-existing table, map its columns explicitly in a model with `managed = False`
and use an account with `SELECT` grants. When the reader differs from the table
owner, a CUBRID synonym gives Django a single table identifier for its generated
column references. A database administrator can grant access and create the synonym.

```sql
GRANT SELECT ON dba.existing_items TO app_reader;
CREATE SYNONYM app_reader.existing_items FOR dba.existing_items;
```

Point the model at the synonym and connect as `app_reader`.

```python
class Meta:
    managed = False
    db_table = "existing_items"
```

## Development setup

Contributors use [uv](https://docs.astral.sh/uv/) 0.12.17, the version that the
other CUBRID Lab Python projects pin, and the committed `uv.lock`.

```sh
uv --version                      # uv 0.12.17
uv lock --check                   # fails when pyproject.toml changed without a lock refresh
uv sync --locked --python 3.12    # creates .venv from the lock
```

After you change dependencies in `pyproject.toml`, run `uv lock` and commit the
updated `uv.lock` with the change.

The Makefile wraps the same commands: `make install`, `make test` (pytest), `make lint`,
`make format-check`, `make typecheck`, `make build`, and `make live-smoke` for the live test below. Run `make help` for the list.

Contribution rules, test boundaries and review expectations are in
[CONTRIBUTING.md](CONTRIBUTING.md); AI coding agents also follow [AGENTS.md](AGENTS.md).

## Validation

```sh
uv run --locked pytest tests
CUBRID_DATABASE=testdb CUBRID_PASSWORD='' uv run --locked python tests/live_smoke.py
```

The live smoke test expects an empty, disposable CUBRID database and uses the
`dba` account to provision fixtures. It applies and reverses a Django migration,
exercises ORM CRUD, and verifies that an atomic block commits and that a failed one
rolls back. It also checks that a
second account with `SELECT` grants can read an unmanaged model and cannot update
its rows. The smoke test creates Django's migration tracking table.
`CUBRID_HOST` and `CUBRID_PORT` default to `localhost` and `33000`.

The backend covers single-table models, foreign keys, many-to-many and one-to-one
relations, common migration operations, introspection and `inspectdb`; some index
and constraint kinds are not verified yet. CUBRID only accepts foreign keys
that reference a primary key, so a `ForeignKey(to_field=...)` that points at another
unique column gets an index but no database constraint, and the system check
`cubrid.W001` says so. [docs/SUPPORT_MATRIX.md](docs/SUPPORT_MATRIX.md)
lists what is verified, declared or unsupported, and [ROADMAP.md](ROADMAP.md)
gives the planned order and the first-release gate.

## Development references

- [Django 5.2's backend interfaces and test suite](https://github.com/django/django/tree/stable/5.2.x)
  define the ORM contract. Use focused upstream test groups as backend features are added.
- [zimbrul-co/django_cubrid](https://github.com/zimbrul-co/django_cubrid) documents
  CUBRID-specific behavior with `cubrid_db`. Use its feature and test notes as
  candidates to verify with Django 5.2 and `pycubrid`.
- [CUBRID Lab's Django Cookbook bridge](https://github.com/cubrid-lab/cubrid-cookbook-python/tree/main/templates/django)
  demonstrates reads with a separate CUBRID account. The ORM smoke test exercises
  that workflow using a CUBRID synonym and an unmanaged model.
- [SQLAlchemy CUBRID's support matrix](https://github.com/cubrid-lab/sqlalchemy-cubrid/blob/main/docs/SUPPORT_MATRIX.md)
  provides a model for documenting verified combinations. This project's live CI
  currently exercises Python 3.11, 3.12 and 3.13 with Django 5.2 and CUBRID 11.4.7.
