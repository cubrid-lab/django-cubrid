# Contributing to django-cubrid

django-cubrid is an experimental Django 5.2 ORM backend for CUBRID built on
[pycubrid](https://github.com/cubrid-lab/pycubrid). The package name is
`django-pycubrid` and the backend module, used as `ENGINE`, is `django_pycubrid`.

## Who works on what

The project is in its bootstrap phase. Issues that say **Maintainer-owned
bootstrap task** are implemented and validated by the core team and are not open
for outside implementation. Once that baseline is in place, maintainers will
publish small community tasks separately, intended for human-led contributors.

- Only pick up an issue that a maintainer has explicitly opened to contributors.
- Ask on the issue before you start larger work, so effort isn't duplicated.
- The project uses no lifecycle labels and no automatic assignment. A maintainer
  assigns an issue by hand when someone takes it.

Once a task is explicitly open to outside contributors, people may work with
or without AI assistance. Maintainers manage newcomer tasks. Autonomous agents
must never interact with existing good first issues or other newcomer-reserved
tasks, even with permission. This includes claiming, commenting, editing,
assigning, relabeling, closing, implementing or submitting a PR. Agents may
suggest new opportunities separately without taking ownership.

Other autonomous work needs an issue that a maintainer has explicitly opened
(bootstrap tasks included), issue-specific maintainer permission, an accountable
human operator and a verified GitHub assignee. Check for overlapping work and agree on acceptance
criteria, exclusions and validation. Stop if scope, ownership, safety or evidence
becomes uncertain. Agents cannot approve or merge changes.

## Run CUBRID locally

You need Docker with Compose v2 and `make`.

```bash
make try                             # start CUBRID, wait for it and run a first query
make csql                            # open CUBRID's SQL shell; ;exit leaves it
make csql SQL="SELECT VERSION()"     # run one statement
make docker-down                     # stop it and keep the data
```

If port 33000 is taken, add `CUBRID_TEST_PORT=33522`, or any free port, to each command.
Tests and examples that connect to this server need the same port in their own setting.
The database is `testdb`, the user is `dba` and the password is empty.

## Development setup

Use [uv](https://docs.astral.sh/uv/) 0.12.17 (the version the other CUBRID Lab
Python projects pin) and the committed `uv.lock`.

```sh
uv --version                      # uv 0.12.17
uv lock --check                   # the lock must match pyproject.toml
uv sync --locked --python 3.12    # creates .venv from the lock
```

The Makefile wraps the common commands, all through uv and the lock:

| Target | What it does |
|---|---|
| `make install` | `uv sync --locked`; fails when the lock is stale |
| `make test` | Offline unit tests with pytest, no database or credentials |
| `make test-unittest` | The same tests with the standard-library unittest runner |
| `make lint` | `ruff check src tests` (never modifies files) |
| `make format-check` | `ruff format --check src tests` (never modifies files) |
| `make format` | Applies Ruff fixes and formatting |
| `make typecheck` | mypy on `src/django_pycubrid` |
| `make build` | `uv build`, wheel and sdist into `dist/` |
| `make live-smoke` | The live smoke test; requires `CUBRID_DATABASE` and `CUBRID_PASSWORD` |
| `make live-test-runner` | The live test-runner check; also requires `CUBRID_TEST_DATABASE` |
| `make upstream-tests` | Django's own test modules; also requires `CUBRID_OTHER_TEST_DATABASE` |
| `make help` | Lists the targets |

When you change dependencies in `pyproject.toml`, run `uv lock` and commit the
updated `uv.lock` in the same pull request. Don't widen or narrow the public
dependency bounds as a side effect of another change.

## Lint and formatting

[Ruff](https://docs.astral.sh/ruff/) 0.17.7 is pinned in the `dev` dependency group
(PEP 735), so `uv sync --locked` installs it and the package never depends on it.
The configuration in `pyproject.toml` targets Python 3.11, allows 100-character
lines and selects only the `E4`, `E7`, `E9` and `F` rules, like pycubrid and
sqlalchemy-cubrid.

```sh
uv run --locked ruff check src tests
uv run --locked ruff format --check src tests
```

## Type checking

mypy 2.4.1 (the version pycubrid pins) and django-stubs 5.2.9 (the stubs for the
Django 5.2 series) are in the `dev` group. `[tool.mypy]` in `pyproject.toml` checks
`src/django_pycubrid` in strict mode for Python 3.11; tests are not type-checked.

```sh
uv run --locked mypy    # or: make typecheck
```

- pycubrid ships inline types (`py.typed`), so the cursor and connection adapters are
  checked against the real driver signatures.
- The django-stubs mypy plugin is not enabled: it needs a Django settings module,
  and django-stubs 5.2.9 lists mypy below 1.20 as its tested range. The stubs alone
  type-check cleanly with mypy 2.4.1.
- Two overrides in `operations.py` carry `# type: ignore[override]`, each with a
  comment: django-stubs declares `no_limit_value` and `adapt_datetimefield_value` as
  returning `str | None`, while Django passes this backend's integer and `datetime`
  values to the driver unchanged.
- `BaseDatabaseWrapper.connection` is `Any` in the stubs, so calls through it are not
  checked. Call the driver through `DatabaseWrapper.driver` instead (typed as
  `pycubrid.connection.Connection`; it raises `InterfaceError` when no connection is
  open), or `DatabaseIntrospection._driver()`, which opens the connection first. A
  misspelled driver method or a wrong argument then fails `make typecheck`.
- Modules and classes needed only for annotations (such as `pycubrid.connection` and
  `pycubrid.cursor`) are imported under `if TYPE_CHECKING:`, so importing the backend
  doesn't load them; `tests/test_connection.py` checks this.
- Every module uses `from __future__ import annotations`, because annotations such
  as `Field[Any, Any]` are not valid at runtime.

There is no blanket `ignore_missing_imports` or `disallow_untyped_*` exception.

## Tests

There are two kinds of tests, and they are not interchangeable.

**Offline tests** need no database and no credentials. pytest (from the locked
`test` dependency group) is the runner; the tests are plain `unittest` test cases,
so the standard-library runner works too.

```sh
make test             # uv run --locked pytest tests
make test-unittest    # uv run --locked python -m unittest discover -s tests
```

pytest collects only `tests/test_*.py`. The live smoke test below is never
collected, so a pytest run is not a substitute for it.

**The live smoke test** (`tests/live_smoke.py`) runs Django migrations, CRUD, an
atomic rollback and a read-only account check against a real CUBRID server.

- It needs an **empty, disposable** database. It provisions fixtures as `dba`,
  creates and drops a user, and leaves Django's `django_migrations` table behind,
  so use a fresh database for every run. Never point it at a shared or
  production database.
- Pass connection settings through the environment (`CUBRID_DATABASE`,
  `CUBRID_PASSWORD`, and optionally `CUBRID_HOST` and `CUBRID_PORT`). Never commit
  credentials. `make live-smoke` stops with an error when `CUBRID_DATABASE` or
  `CUBRID_PASSWORD` is not set (an empty password must be set explicitly). It
  never creates, starts or deletes a database.

**The live test-runner check** (`tests/live_test_runner.py`) runs Django's
`DiscoverRunner` against a second, pre-created database named in `TEST.NAME`
(`CUBRID_TEST_DATABASE`). It checks a normal run, two `--keepdb` runs, the refusal of
a non-empty test database without `--keepdb` and of one without the test marker table
with `--keepdb`, the refusal of a table that only has the marker's name (another layout,
or rows) and that teardown never drops it, and that the main database is untouched. Run it before
the live smoke test, which needs an empty main database.

**Django's own test suite** runs in a separate CI job for the modules listed in
`tests/upstream/modules.txt`. `tests/upstream/run_upstream.py` makes a sparse checkout
of django/django at the installed Django version (in `.django-tests/`, ignored by git)
and runs `tests/runtests.py` with `tests/upstream/cubrid_settings.py`. It needs two
more pre-created test databases, for Django's `default` and `other` aliases:

```sh
make upstream-tests CUBRID_DATABASE=django_smoke CUBRID_TEST_DATABASE=django_test \
  CUBRID_OTHER_TEST_DATABASE=django_other CUBRID_PASSWORD=
```

Tests that fail for a known reason are listed, with the reason, in
`DatabaseFeatures.django_test_expected_failures` and `django_test_skips`. A listed
test that starts passing fails the run, so remove it from the list in the same pull
request that fixes it.

A throwaway container with the same image CI uses:

```sh
docker run --rm --detach --name django-cubrid-smoke \
  --publish 127.0.0.1:33000:33000 --env CUBRID_DB=django_smoke \
  cubrid/cubrid:11.4@sha256:a8c8792f8092cb4ddf200cf0ab1bb6caac164194d9aec9d6ff2a828c3ec1b604
# wait until the server accepts connections, then:
# second database for the test-runner check
docker exec django-cubrid-smoke su - cubrid -c \
  'mkdir -p $CUBRID_DATABASES/django_test && cd $CUBRID_DATABASES/django_test && cubrid createdb --db-volume-size=20M --log-volume-size=20M django_test en_US.utf8 && cubrid server start django_test'
make live-test-runner CUBRID_DATABASE=django_smoke CUBRID_TEST_DATABASE=django_test CUBRID_PASSWORD=
make live-smoke CUBRID_DATABASE=django_smoke CUBRID_PASSWORD=
docker rm -f django-cubrid-smoke
```

## Continuous integration

`.github/workflows/ci.yml` runs one job per supported Python version (3.11, 3.12
and 3.13). Each job:

1. checks that `uv.lock` is current (and, on 3.12 only, runs Ruff and mypy);
2. builds the wheel and sdist with `uv build`;
3. installs the **built wheel** with the locked runtime dependencies and the `test`
   group into a separate environment, and confirms that the module comes from that
   installation, not from `src/`, on the expected Python version;
4. checks that pytest and unittest collect the same offline tests, then runs both;
5. runs the live test-runner check and the live smoke test against the pinned
   CUBRID 11.4.7 image.

Keep that installed-wheel guarantee when you change the workflow.

## Pull requests

- One issue per pull request, linked with `Closes #N`, or with `Refs #N` when the
  change does not meet all of the issue's acceptance criteria.
- Titles follow Conventional Commits, as in the other CUBRID Lab projects:
  `type: description` or `type(scope): description`, where type is one of `feat`,
  `fix`, `docs`, `test`, `perf`, `refactor`, `ci`, `build`, `chore`, `style` or
  `revert`. Add `!` before the colon for a breaking change. Keep issue numbers
  and a trailing period out of the title. The `PR title` workflow checks this on
  every pull request, and also accepts GitHub's `Revert "<title>"` form.
- Issues use the forms in `.github/ISSUE_TEMPLATE/`, and new pull requests start
  from `.github/pull_request_template.md`.
- Say in the description what you ran locally (offline tests, live smoke, build)
  and what you could not run.
- CI must pass on the final head commit of the pull request. A result from an
  earlier commit does not count.
- Changes to CI workflows, dependencies or `uv.lock`, connection and transaction
  handling, and generated SQL need review by a maintainer other than the author.
  No one approves their own pull request, and required checks are not bypassed.

### Preparing a focused change

Check the current default branch (`main`) and related work before starting.
Use that branch for review unless a maintainer approved a documented exception.
Keep a change that depends on an unmerged PR local or draft and identify the
prerequisite. Once it merges, rebase or rebuild on the updated target, check
the resulting diff and rerun the checks on the final commit.

For a suspected backend gap, distinguish the observed result from its proposed
cause and try the closest supported Django or driver alternative. If it works,
correct the issue and stop unnecessary work. Before a maintainer-directed
implementation changes a stable public contract, runtime dependency or support
commitment, record the user need, alternatives, maintenance cost and maintainer
decision in the issue. Green CI alone cannot settle that decision.

- Name the concrete effect in the title. Describe the before/after behavior,
  rationale, scope, non-goals, dependencies and compatibility risks. Use
  `Closes #N` when the linked issue's acceptance criteria are met.
- For fixes, provide a minimal reproduction and a regression test, or explain
  why that is impractical. Identify backend, driver or server limitations.
  Record purpose, owner, local issue, evidence location and review or removal
  trigger for temporary tools. Explain recurring CI costs for one-time tasks.
- Before each push, run `make lint`, `make format-check`, `make typecheck` and
  `make test`. Report actual commands, versions, results, failures and skipped
  checks. Separate offline or mock results from live CUBRID evidence. Disclose
  material agent help and what a human verified. Review the final CI results
  and open findings. A stale or skipped review supplies no approval.

## Dependency updates

Dependabot (`.github/dependabot.yml`) opens weekly pull requests for GitHub
Actions and for the uv lock file. Minor and patch updates of development tools
come grouped in one pull request. Django and pycubrid always get their own pull
requests, because their versions define what this backend supports, and Django
feature releases are left out; update docs/SUPPORT_MATRIX.md and CI together with
them. django-stubs releases for a newer Django series are left out too, because
they type a Django release this backend doesn't support yet. Dependabot pull requests get the
same review and CI as any other.

## Support claims

Only describe support that a test or a final-head CI run shows. Today CI
exercises Python 3.11, 3.12 and 3.13 with Django 5.2 and CUBRID 11.4.7. Mark anything else as
planned or unverified.

## Releases

Nothing is published to PyPI yet. Versioning, tagging and publishing are done by
maintainers only; pull requests don't add release automation or bump the version.

## References

- [Django 5.2 database backend base classes](https://github.com/django/django/tree/stable/5.2.x/django/db/backends/base)
  and the [upstream test suite](https://github.com/django/django/tree/stable/5.2.x/tests)
  define the backend contract. Use focused upstream test groups as features are added.
- [pycubrid](https://github.com/cubrid-lab/pycubrid) and
  [sqlalchemy-cubrid](https://github.com/cubrid-lab/sqlalchemy-cubrid) show the
  CUBRID Lab conventions for tooling, CI and documentation.

## Issue difficulty (separate from size)

Alongside any existing priority and size review, maintainers and authorized
triagers apply **one difficulty label only when the evidence supports it**:

- `difficulty: beginner`: basic repository skills and clear, bounded checks.
- `difficulty: intermediate`: project-specific implementation or focused
  integration and failure-case validation.
- `difficulty: advanced`: specialist protocol, concurrency, data integrity,
  security, compatibility or architecture knowledge and correctness risk.

Consult the affected current default-branch source, issue evidence, acceptance
criteria, dependencies and overlapping PRs; do not infer difficulty from size,
priority, the title or keywords. If evidence is insufficient, leave difficulty
unset and record why. Re-fetch the saved labels and verify the difficulty or
the recorded reason it remains unset; where an intake label is used, remove it only after
overall triage is complete. Do not change unrelated labels, priority, size,
ownership or triage status solely to classify difficulty.

Autonomous agents must never relabel existing newcomer-reserved issues; only
human maintainers may classify them without changing the reservation. Difficulty
does not authorize implementation, workflow execution, merging or release.
See the [shared difficulty rubric](https://github.com/cubrid-lab/.github/blob/main/docs/ISSUE_DIFFICULTY.md)
for examples. Existing repository-specific review and validation rules remain
unchanged.
