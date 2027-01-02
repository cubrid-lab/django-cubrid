# Support matrix

This page separates what the package **declares** from what has been **measured**.
Only the "Verified" rows are backed by a test or a CI run. Everything else is either
declared without measurement or not supported yet. There is no public release yet.

## Versions

| Component | Declared in `pyproject.toml` | Verified in CI | Locked for development (`uv.lock`) |
|---|---|---|---|
| Python | `>=3.11` | 3.11, 3.12, 3.13 (each runs the full job, live checks included) | not pinned; contributors use `--python 3.12` |
| Django | `>=5.2,<5.3` | 5.2.20 | 5.2.20 |
| pycubrid | `>=1.18,<2` | 1.18.0 | 1.18.0 |
| CUBRID server | 11.4 (`DatabaseFeatures.minimum_database_version`) | 11.4.7.1995, image `cubrid/cubrid:11.4@sha256:a8c8792f…` | — |

Python 3.14 and other CUBRID releases are untested.

**Evidence:** CI run [50427939278](https://github.com/cubrid-lab/django-cubrid/actions/runs/50427939278)
on commit `602209f` ran the job on CPython 3.11, 3.12 and 3.13. Each one installed
the built wheel with the locked dependencies, ran the offline tests and printed
`PASS: CUBRID 11.4.7.1995` from `tests/live_smoke.py`. The same workflow runs on
every pull request; check the final-head run before relying on this table.

## ORM features

Status values:

- **Verified:** exercised against a real CUBRID server by `tests/live_smoke.py`, or
  checked offline by `tests/test_backend.py` where no server is involved.
- **Declared:** mapped or flagged in the backend, but no test exercises it.
- **Not supported:** fails today, or is switched off by a feature flag.

| Area | Feature | Status | Evidence / tracking |
|---|---|---|---|
| Connection | Load `ENGINE = "django_pycubrid"` without connecting | Verified (offline) | `test_engine_loads_without_connecting` |
| Connection | `HOST`, `PORT` (default 33000), `NAME`, `USER` (default `dba`), `PASSWORD` and `OPTIONS` forwarded to `pycubrid.connect` | Verified (offline); smoke settings verified live | `tests/test_connection.py` (`ConnectionSettingsTests`), `tests/live_smoke.py` |
| Connection | Missing `NAME` fails before any network I/O; driver connection errors raise Django's `OperationalError` | Verified (offline) | `ConnectionSettingsTests` |
| Connection | `AUTOCOMMIT` setting and `set_autocommit()` reach the driver | Verified (offline) | `AutocommitTests` |
| Connection | `is_usable()` pings with `reconnect=False`; a driver error means unusable | Verified (offline) | `UsabilityTests` |
| Cursor | `%s` placeholders converted to `?`, `%%` kept as `%` | Verified (offline) | `test_percent_escapes_and_placeholders` |
| Cursor | Named (`%(name)s`) parameters | Not supported, raises `NotSupportedError` (`supports_paramstyle_pyformat = False`) | `test_named_parameters_fail_explicitly` |
| Cursor | `connection.queries` and the `django.db.backends` log show parameters as CUBRID literals (`last_executed_query()`, in pycubrid's forms: strings with `''` quoting, plus backslash, CR and LF escapes on a connection that negotiated `no_backslash_escapes=no`, bytes as `X'..'`, `DATE`/`TIME`/`DATETIME` literals, `DATETIMETZ` with the region of a named zone such as `Europe/Zurich` or a numeric offset, `NULL`); a string whose literal depends on a backslash mode that isn't known is shown in Django's base form; display only, statements still run with parameters. For `execute()`, the statement shown is the one the cursor received, after any `connection.execute_wrapper()` changed it; Django logs `executemany()` with the SQL it started with | Verified | `tests/test_last_executed_query.py` (`ExecutedStatementTests`), `check_last_executed_query`, upstream `backends` (`test_wrapper_debug`) |
| Queries | `update()` and `delete()` whose filter compiles to a subquery (`__in=` a queryset, a filter across a join, many-to-many `remove()`, `set()` and `clear()` through a manager with its own filter) act on the rows the subquery selects at that moment: such `UPDATE` and `DELETE` statements carry a `/*+ RECOMPILE */` hint, because CUBRID 11.4's cached plan for them kept the subquery's result from the plan's first run when only the constants changed (`SELECT` isn't affected). Raw SQL of that form needs the hint too. `connection.queries` and `last_executed_query()` show the statement with the hint, as it was sent | Verified | `check_dml_subqueries`, `tests/test_dml.py`, upstream `many_to_many`, `update` |
| Queries | Table-less `SELECT` with a `WHERE` clause (Django adds `bare_select_suffix`, `FROM db_root`, as it adds `FROM DUAL` on Oracle) | Verified by the upstream subset | `DatabaseFeatures.bare_select_suffix`, upstream `backends` (`test_queries_bare_where`) |
| Migrations | `CreateModel` and reversing it (drop table) | Verified | `tests/live_smoke.py` |
| Migrations | Django's `django_migrations` table | Verified | `tests/live_smoke.py` |
| Migrations | `AddField` (nullable, and `NOT NULL` with a default on a table with rows), `AlterField` (type, length, `NULL` to `NOT NULL` with a default, `db_index`), `RemoveField`, `RenameField`, `RenameModel`, `AddIndex`/`RemoveIndex` (with `DESC` columns), `AddConstraint` with `UniqueConstraint`, `unique=True`, `ForeignKey` (created and added later), each applied and reversed | Verified | `tests/live_smoke.py` (`check_schema`, migrations `0004`, `0005`), `tests/test_schema.py` |
| Migrations | A default that Django adds only to fill existing rows of a `NOT NULL` column stays on the column (CUBRID has no `DROP DEFAULT`); ORM inserts always send values | Limitation | `tests/test_schema.py` |
| Migrations | Partial (`condition=`) and expression indexes, check constraints, table and column comments | Not supported (feature flags off) | — |
| Relations | `ForeignKey` joins, `select_related`, reverse accessors; the database creates an index for each foreign key | Verified | `check_schema` |
| Relations | `ManyToManyField` with an automatic or explicit `through` table: `add()` (rows that already exist are skipped), `remove()`, `set()`, `clear()`, `through_defaults`, reverse accessors, filters across the relation, `prefetch_related`, cascading deletes of through rows, the unique constraint on a `through` model | Verified | `tests/live_smoke.py` (`check_relations`, `tests/smoke_relations`) |
| Relations | `OneToOneField`: forward and reverse access, `select_related`, the unique constraint (a second row raises `IntegrityError`), multi-table inheritance (`parent_link` primary key) | Verified | `check_relations` |
| Migrations | Adding and removing a `ManyToManyField` (creating and dropping its through table) | Verified | `check_relations` (`smoke_relations` migration `0002`, reversed and reapplied) |
| Fields | `BigAutoField`, `CharField`, `IntegerField` | Verified | `smoke_app.Item` |
| Fields | `DateField`, `DateTimeField`, `TimeField` | Verified; on save, values are truncated, not rounded: `DateTimeField` keeps milliseconds (microseconds are cut off), `TimeField` drops fractional seconds entirely, so `obj.created` can differ from the value read back by `refresh_from_db()`; for tests that compare values, drop the sub-second part explicitly (for example `replace(microsecond=0)`) | `smoke_app.Event` |
| Fields | `BooleanField` (filters compare with `= True`/`= False`), `SmallIntegerField`, `BigIntegerField`, `TextField`, `DecimalField`, `FloatField`, `SlugField`, `FilePathField` | Verified, including `NULL` and range limits | `smoke_app.Typed`, `check_field_types` |
| Fields | `UUIDField` (`CHAR(32)`), `BinaryField` (`BIT VARYING`, bytes or `memoryview`), `DurationField` (`BIGINT` microseconds), `PositiveSmallIntegerField`, `PositiveIntegerField`, `PositiveBigIntegerField`, `GenericIPAddressField` (`VARCHAR(39)`) | Verified | `smoke_app.Typed`, `check_field_types`, `tests/test_fields.py` |
| Fields | `FileField` (`VARCHAR(max_length)`) | Declared | `tests/test_fields.py` (column type only) |
| Fields | Positive fields reject negative values in the database | Not supported: CUBRID accepts `CHECK` constraints but doesn't enforce them, so the backend declares no check-constraint support; `full_clean()` still rejects negatives | `check_field_types` |
| Queries | Duration and datetime arithmetic: `DateTimeField`, `DateField` and `TimeField` differences (`F('end') - F('start')`, `Now() - F(...)`), a temporal field plus or minus a `timedelta` or a `DurationField`, durations multiplied or divided by a number, in `annotate()`, `filter()`, `update()` and aggregate defaults | Verified | `tests/live_smoke.py` (`check_durations`, `smoke_durations.Span`), `tests/test_durations.py`; upstream `aggregation` |
| Queries | Duration arithmetic precision: `DATETIME` keeps milliseconds, so sub-millisecond parts of a duration are dropped when added to a datetime; `TIME` arithmetic uses whole seconds and wraps around midnight; a `DateField` plus a duration is a datetime | Limitation | `check_durations` |
| Queries | `bulk_create(ignore_conflicts=True)` | Not supported (`supports_ignore_conflicts = False`); many-to-many `add()` skips existing rows instead | — |
| Queries | `Exists()` in `annotate()` or `values()` (wrapped in `CASE WHEN`) | Verified by the upstream subset | `lookup`, `aggregation` modules |
| Queries | `Exists()` or another condition compared in a lookup (`filter(Exact(Exists(...), Exists(...)))`, an `Exists()` annotation filtered against a lookup); wrapped in `CASE WHEN`, while `Exact(Exists(...), True/False)` stays `EXISTS(...)`/`NOT EXISTS(...)` | Verified | `check_exists_comparisons`, `ExistsComparisonTests`, upstream `lookup` module |
| Fields | `AutoField`, `SmallAutoField` | Declared | `DatabaseWrapper.data_types` | `DatabaseWrapper.data_types`; round-trip tests in #20 |
| Fields | `JSONField` | Not supported (`supports_json_field = False`) | — |
| Queries | `create`, `get`, `filter(pk=…)`, `update`, `delete`, `exists` | Verified | `tests/live_smoke.py` |
| Queries | `gt`, `gte`, `lt`, `lte`, `in` lookups | Verified | `tests/live_smoke.py` (`check_lookups`), `tests/test_lookups.py` |
| Queries | `iexact`, `contains`, `icontains`, `startswith`, `istartswith`, `endswith`, `iendswith`, with values or expressions on the right; `%`, `_` and `\` in values match literally | Verified | `tests/live_smoke.py` (`check_lookups`), `tests/test_lookups.py` |
| Queries | `iexact` compiles to `UPPER(a) = UPPER(b)`, so `%`, `_` and `\` in another column (`name__iexact=F("other")`) match literally too; trailing spaces count, as for `exact` on `VARCHAR` | Verified | `check_lookups`, `check_iexact_expressions`, `tests/test_lookups.py` |
| Queries | Case-insensitive lookups fold ASCII letters only (CUBRID's `UPPER()` with the default collation leaves `ü`, `ï` and other letters unchanged) | Limitation, verified | `check_lookups` |
| Queries | `regex` (case-sensitive, `REGEXP BINARY`) and `iregex` (`REGEXP`), using CUBRID's regular expression syntax rather than Python's | Verified for simple patterns | `check_lookups` |
| Queries | Date/time extraction (`year`, `quarter`, `month`, `week`, `week_day`, `iso_week_day`, `iso_year`, `day`, `hour`, `minute`, `second`), `__date`, `__time`, `dates()`, `datetimes()` and `Trunc*` on `DateTimeField`, `DateField` and `TimeField` | Verified | `tests/live_smoke.py` (`check_dates`), `tests/test_dates.py` |
| Queries | Extraction and truncation in another current time zone (`timezone.override`, `tzinfo=`), including daylight saving time | Verified for Asia/Seoul and America/New_York | `check_dates`; converted with CUBRID's `NEW_TIME` |
| Queries | `TruncTime` and `__time` drop fractional seconds (CUBRID `TIME` has whole seconds) | Limitation | — |
| Queries | Window functions, `INTERSECT`, `EXCEPT` | Not supported (feature flags off) | — |
| Transactions | `transaction.atomic()` rollback, checked from a new connection | Verified | `tests/live_smoke.py` |
| Transactions | `transaction.atomic()` commit, checked from a new connection | Verified | `tests/live_smoke.py` |
| Transactions | Nested `atomic()`, `transaction.savepoint()` / `savepoint_rollback()`, recovery after a database error inside a savepoint | Verified | `tests/live_smoke.py` (`check_savepoints`), `SavepointSqlTests` |
| Transactions | Releasing savepoints | Not supported by CUBRID (no `RELEASE SAVEPOINT`); `savepoint_commit()` is a no-op and savepoints last until the transaction ends | `SavepointSqlTests` |
| Time zones | `USE_TZ = True` with naive `DATETIME` columns, converted in Python | Declared | `DatabaseOperations` converters |
| Time zones | Database time zone support | Not supported (`supports_timezones = False`) | — |
| Accounts | Unmanaged model read through a synonym by a `SELECT`-only account; `UPDATE` denied | Verified | `tests/live_smoke.py` |
| Introspection | `get_table_list` (`table_names()`) | Verified | `tests/live_smoke.py` |
| Introspection | `get_table_description`, `get_sequences`, `get_relations`, `get_constraints`, `get_primary_key_column`; collations reported only when they differ from the database default; a foreign key over several columns reports every column in key order (`KEY_SEQ`), with the referenced table and first referenced column as on PostgreSQL | Verified | `check_schema`, `check_composite_foreign_key`, `tests/test_schema.py` |
| Introspection | `inspectdb` (auto fields, `CharField` lengths, `ForeignKey`, `unique_together`) | Verified on the smoke schema | `check_schema` |
| Introspection | Mixed-case `db_table` and `db_column` (CUBRID stores identifiers in lower case; quoted identifiers are case-insensitive): `CreateModel`, `AlterField`, `AddField`, `RenameField`, a column rename, `AddIndex` and `UniqueConstraint` with mixed-case names, introspection (`identifier_converter` lower-cases names; table and column names are reported in lower case), raw queries, `flush` and reversing the migrations. A rename that only changes the case of a table or column name changes nothing in the database; indexes and foreign keys that the migration still has to create follow it, also through a later real rename in the same migration. Removing `db_index` from a field keeps an explicit `Meta.indexes` index on the same column whatever the case of its name | Verified | `check_mixed_case_identifiers` (`tests/smoke_case`), `check_case_only_renames` (`tests/smoke_case_rename`), `check_mixed_case_meta_index` (`tests/smoke_meta_index`), `IdentifierCaseTests`, `SchemaSqlTests`, `MixedCaseIndexNameTests` |
| Introspection | Only the connected user's own tables are introspected, also for `DBA`, which sees every owner's tables in the catalog | Verified | `check_owner_isolation` |
| Introspection | A foreign key into another owner's table: `get_relations` leaves it out, so `inspectdb` makes the column a plain field (a Django model can't refer to another owner's table), and `get_constraints` reports its referenced table as `owner.table`, never as the connected user's table of the same name | Verified | `check_introspection_cross_owner_key`, `CrossOwnerForeignKeyTests` |
| Management | `manage.py test` with a pre-created, empty `TEST.NAME` database; `--keepdb` reuses only a database marked with the `django_pycubrid_test_marker` table that the runner creates, and refuses a non-empty unmarked database before changing it; the marker is recognised by its layout (one nullable `created_at DATETIME` column) and having no rows, and a same-named table that doesn't match makes the runner refuse the database and is never dropped; teardown drops only Django's tables (and the marker with the last of them) | Verified with `TransactionTestCase` and `TestCase` | `tests/live_test_runner.py`, `tests/test_creation.py` |
| Management | `manage.py test --parallel` | Not supported (databases can't be cloned) | — |
| Management | `flush` command and `TransactionTestCase` table flushing, with rows in tables that reference each other or themselves (referencing tables emptied first; nullable self or cyclic keys set to `NULL`); with `allow_cascade` (`TransactionTestCase.available_apps`, or `call_command("flush", allow_cascade=True)`) tables of the connected user outside the set that reference it are emptied too. Keys into another owner's tables, even one with a flushed table's name, don't affect the order | Verified | `tests/live_test_runner.py` (`CascadeFlushTests`), `check_flush`, `check_flush_cross_owner_key`, `FlushOrderTests`, `SqlFlushTests`, `FlushForeignKeyOwnerTests` |
| Management | Flushing tables that form a cycle of `NOT NULL` foreign keys | Not supported (CUBRID can't defer foreign key checks) | — |
| Management | `connection.constraint_checks_disabled()` / `disable_constraint_checking()`, so `loaddata` and `deserialize_db_from_string()` (`TransactionTestCase.serialized_rollback`) with rows that reference a row loaded later, or each other | Not supported: CUBRID checks foreign keys on every statement and can neither defer nor disable them, so such a row raises `IntegrityError`; load referenced rows first | Upstream expected failures in `backends` (`FkConstraintsTests`, `TestDeserializeDbFromString`) |
| Management | `manage.py dbshell` runs `csql -C -u USER NAME@HOST [parameters]`; the password is never passed on the command line, and csql asks for it on a terminal | Verified against csql 11.4.7 | `DbshellTests`; manual run recorded in the pull request |
| Management | `dbshell` with a non-default server port | Not supported: csql connects through the CUBRID master process (`cubrid_port_id`), not the broker `PORT` | — |
| Upstream | Django 5.2.20 test modules `basic`, `lookup`, `transactions`, `null_queries`, `dates`, `datetimes`, `ordering`, `get_or_create`, `aggregation`, `introspection`, `backends`, `update`, `many_to_many`, `one_to_one` | 964 tests: pass, except 14 listed expected failures (`DatabaseFeatures.django_test_expected_failures`, with reasons); 188 tests skip themselves, mostly other vendors' backend tests and feature flags | CI job "Django test suite subset", `tests/upstream/` |
| Upstream | Module `m2m_through` and the rest of Django's suite | Not run in CI yet | — |
| Relations | `ForeignKey(to_field=...)` / `OneToOneField(to_field=...)` pointing at a unique column that isn't the primary key | Limitation, verified: CUBRID 11.4 accepts a foreign key only to the parent's primary key (inline, table constraint or `ALTER TABLE ... ADD CONSTRAINT`, also when the column is `UNIQUE` or has a unique index), so the column gets an index but no database constraint, as with `db_constraint=False`. Queries, joins and `on_delete` work; the database doesn't reject rows that point at a missing parent. The system check `cubrid.W001` warns about each such field; set `db_constraint=False` to acknowledge it | `check_non_pk_foreign_key` (`tests/smoke_tofield`), `NonPrimaryKeyForeignKeyTests` |

## Keeping this page accurate

- Change a row to **Verified** only in the pull request that adds the test, and
  name the test here.
- Update the versions table from the final-head CI run of the change that alters CI
  or the lock.
- Keep README's summary consistent with this page.
