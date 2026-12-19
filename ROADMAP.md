# Roadmap

django-cubrid is pre-release. This roadmap orders the work; it makes no promise about
version numbers or dates. Current, measured support is in
[docs/SUPPORT_MATRIX.md](docs/SUPPORT_MATRIX.md).

## Stage 0: project foundation

Locked uv environment (#1), uv-based CI that tests the installed wheel (#2),
contributor rules (#3), Makefile (#4), Ruff (#5), focused backend modules (#6), this
roadmap and the support matrix (#7), pytest runner (#8), typing baseline (#9), and
repository templates and checks (#25).

## Stage 1: connection and transaction contract

Settings forwarding, autocommit, usability checks and atomic commit/rollback (#10),
then savepoints and nested `atomic()` (#19). Python 3.11 and 3.13 in CI (#23).

## Stage 2: single-table fields and lookups

Round-trip verification of every mapped field type and the missing mappings (#20),
pattern lookups (#16) and date/time functions (#17). Each feature moves to
"Verified" in the support matrix only with a live test.

## Stage 3: Django tooling

Test database creation for `manage.py test` without `CREATE DATABASE` (#18),
focused upstream Django test groups in CI (#24, needs #18), and `dbshell` (#22).

## Stage 4: relations, schema changes and introspection

Foreign keys and relations, indexes and constraints, `AlterField` and renames,
catalog introspection and `inspectdb` (#21). This is broader than the single-table
scope of stages 1–3 and is split into separate pull requests.

## First-release gate

A maintainer decides when to publish the first release. Before that, all of these
hold on the release commit:

- Stages 0–2 are complete, and stage 3's test database support (#18) is in place.
- Every "Verified" row in the support matrix has a named test, and final-head CI on
  the release commit is green.
- README, the support matrix and `pyproject.toml` make no conflicting claims, and
  everything not verified is labelled as such.
- Focused upstream Django test groups (#24) run in CI with a recorded
  expected-failure list.
- A maintainer other than the author has reviewed the release changes.

Stage 4 is not required for the first release; until it lands, the release notes
state that relations, schema changes beyond create/drop, and `inspectdb` are
unsupported.
