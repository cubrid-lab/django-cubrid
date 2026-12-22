"""Validate the initial backend against a disposable, empty CUBRID database."""

import os
from uuid import uuid4

import django
from django.conf import settings
from django.core.management import call_command
from django.db import DatabaseError, connection, connections, transaction


def check_savepoints(Item):
    """Nested atomic blocks and explicit savepoints roll back only their own work."""
    from django.db import IntegrityError, connection, transaction

    class InnerFailure(Exception):
        pass

    with transaction.atomic():
        outer = Item.objects.create(name="outer", count=1)
        try:
            with transaction.atomic():
                Item.objects.create(name="inner rolled back", count=2)
                raise InnerFailure
        except InnerFailure:
            pass
        with transaction.atomic():
            Item.objects.create(name="inner kept", count=3)
        # A database error inside a savepoint leaves the outer transaction usable.
        try:
            with transaction.atomic():
                Item.objects.create(pk=outer.pk, name="duplicate key", count=4)
        except IntegrityError:
            pass
        sid = transaction.savepoint()
        Item.objects.create(name="explicit savepoint", count=5)
        transaction.savepoint_rollback(sid)
        Item.objects.create(name="after savepoint", count=6)
    connection.close()
    names = set(Item.objects.values_list("name", flat=True))
    assert names == {"outer", "inner kept", "after savepoint"}, names
    Item.objects.all().delete()


def check_lookups(Item):
    """Pattern, regex and comparison lookups against rows that contain wildcards."""
    from django.db.models import CharField, Value

    names = ["Apple", "apple pie", "Banana", "100% sure", "snake_case", "back\\slash", "Ünïcode"]
    Item.objects.bulk_create(Item(name=name, count=index) for index, name in enumerate(names))

    def matches(**lookup):
        return set(Item.objects.filter(**lookup).values_list("name", flat=True))

    def pattern(text):
        return Value(text, output_field=CharField())

    expected = [
        ({"name__exact": "Apple"}, {"Apple"}),
        ({"name__iexact": "APPLE"}, {"Apple"}),
        ({"name__iexact": "a_ple"}, set()),
        ({"name__iexact": "100%_SURE"}, set()),
        ({"name__iexact": "BACK\\SLASH"}, {"back\\slash"}),
        # = on VARCHAR values keeps trailing spaces significant, as LIKE did.
        ({"name__exact": "Apple "}, set()),
        ({"name__iexact": "APPLE "}, set()),
        ({"name__contains": "pp"}, {"Apple", "apple pie"}),
        ({"name__contains": "%"}, {"100% sure"}),
        ({"name__contains": "_"}, {"snake_case"}),
        ({"name__contains": "\\"}, {"back\\slash"}),
        ({"name__icontains": "APP"}, {"Apple", "apple pie"}),
        ({"name__startswith": "a"}, {"apple pie"}),
        ({"name__istartswith": "A"}, {"Apple", "apple pie"}),
        ({"name__endswith": "e"}, {"Apple", "apple pie", "100% sure", "snake_case", "Ünïcode"}),
        ({"name__iendswith": "NA"}, {"Banana"}),
        # CUBRID's UPPER() folds ASCII letters only with the default collation, so
        # case-insensitive matching of other letters is a documented limitation.
        ({"name__iexact": "ÜNÏCODE"}, set()),
        ({"name__iexact": "ÜnïCODE"}, {"Ünïcode"}),
        ({"name__regex": "^[A-Z]"}, {"Apple", "Banana"}),
        ({"name__iregex": "^a"}, {"Apple", "apple pie"}),
        ({"name__contains": pattern("_")}, {"snake_case"}),
        ({"name__icontains": pattern("E_C")}, {"snake_case"}),
        ({"name__startswith": pattern("100%")}, {"100% sure"}),
        ({"name__endswith": pattern("Pie")}, set()),
        ({"name__iendswith": pattern("Pie")}, {"apple pie"}),
        ({"count__gt": 4}, {"back\\slash", "Ünïcode"}),
        ({"count__gte": 5}, {"back\\slash", "Ünïcode"}),
        ({"count__lt": 1}, {"Apple"}),
        ({"count__lte": 1}, {"Apple", "apple pie"}),
        ({"count__in": [2, 3]}, {"Banana", "100% sure"}),
    ]
    for lookup, names_expected in expected:
        found = matches(**lookup)
        assert found == names_expected, (lookup, found, names_expected)
    Item.objects.all().delete()


def check_exists_comparisons(Item):
    """Exists() compared with a boolean, another Exists() or a lookup in filter()."""
    from django.db.models import Exists, F, OuterRef
    from django.db.models.lookups import Exact, GreaterThan, LessThan

    Item.objects.bulk_create(
        Item(name=name, count=count) for name, count in [("a", 1), ("b", 2), ("c", 3)]
    )
    has_bigger = Exists(Item.objects.filter(count__gt=OuterRef("count")))
    has_smaller = Exists(Item.objects.filter(count__lt=OuterRef("count")))

    def names(queryset):
        return set(queryset.values_list("name", flat=True))

    expected = [
        (Item.objects.filter(Exact(has_bigger, True)), {"a", "b"}),
        (Item.objects.filter(Exact(has_bigger, False)), {"c"}),
        (Item.objects.exclude(Exact(has_bigger, True)), {"c"}),
        (Item.objects.filter(Exact(has_bigger, has_smaller)), {"b"}),
        (Item.objects.annotate(top=has_bigger).filter(top=Exact(F("count"), 3)), set()),
        (Item.objects.annotate(low=has_smaller).filter(low=LessThan(F("count"), 3)), {"b"}),
        (Item.objects.filter(Exact(has_smaller, GreaterThan(F("count"), 2))), {"a", "c"}),
    ]
    for queryset, names_expected in expected:
        found = names(queryset)
        assert found == names_expected, (str(queryset.query), found, names_expected)
    Item.objects.all().delete()


def check_dml_subqueries(Item, Writer):
    """UPDATE and DELETE with an IN (SELECT ...) subquery act on the rows it selects now.

    CUBRID reuses a cached plan for statements that differ only in constants, and for
    an UPDATE or DELETE with an uncorrelated IN (SELECT ...) it also reused the
    subquery's result from the plan's first run, so a later statement changed the rows
    an earlier one chose (many-to-many remove() and set() through a manager with a
    filter hit this). django_pycubrid.compiler adds a RECOMPILE hint to such statements.
    """
    writers = [
        Writer.objects.create(name=f"dml {index}", email=f"dml-{index}@example.com")
        for index in range(3)
    ]
    Item.objects.bulk_create(Item(name="dml", count=writer.pk) for writer in writers)
    for writer in writers[:2]:
        chosen = Writer.objects.filter(pk=writer.pk).values("pk")
        updated = Item.objects.filter(count__in=chosen).update(name=f"updated {writer.pk}")
        assert updated == 1, (writer.pk, updated)
    found = dict(Item.objects.values_list("count", "name"))
    expected = {writer.pk: f"updated {writer.pk}" for writer in writers[:2]}
    expected[writers[2].pk] = "dml"
    assert found == expected, (found, expected)
    for writer in writers[:2]:
        chosen = Writer.objects.filter(pk=writer.pk).values("pk")
        deleted, _ = Item.objects.filter(count__in=chosen).delete()
        assert deleted == 1, (writer.pk, deleted)
        assert not Item.objects.filter(count=writer.pk).exists(), writer.pk
    assert list(Item.objects.values_list("count", flat=True)) == [writers[2].pk]
    Item.objects.all().delete()
    Writer.objects.filter(pk__in=[writer.pk for writer in writers]).delete()


def check_last_executed_query(Item):
    """Logged SQL shows parameters as literals that the server reads back unchanged."""
    from datetime import date, datetime, time, timedelta, timezone
    from decimal import Decimal
    from zoneinfo import ZoneInfo

    from django.test.utils import CaptureQueriesContext
    from pycubrid._cursor_common import bind_parameters

    from django_pycubrid.base import convert_placeholders

    zurich = ZoneInfo("Europe/Zurich")

    values = [
        None,
        True,
        42,
        -7,
        1.5,
        Decimal("12.3400"),
        "O'Reilly",
        "back\\slash \\'",
        "C:\\new\r\nline\\",
        "100% _?",
        b"\x00A\xff",
        datetime(2024, 1, 2, 3, 4, 5, 678000),
        datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone(timedelta(hours=9))),
        # A named zone keeps its region; the second 02:30 of 2024-10-27 adds "CET".
        datetime(2024, 7, 1, 12, 0, 0, 250000, tzinfo=zurich),
        datetime(2024, 10, 27, 2, 30, tzinfo=zurich, fold=1),
        date(999, 2, 28),
        time(23, 59, 1),
    ]
    sql = "SELECT " + ", ".join(["%s"] * len(values)) + " FROM db_root"
    with connection.cursor() as cursor:
        cursor.execute(sql, values)
        expected = cursor.fetchone()
        rendered = connection.ops.last_executed_query(cursor, sql, values)
        # The displayed SQL is the text pycubrid sent, in the negotiated backslash mode.
        mode = connection.driver._no_backslash_escapes
        assert mode is True, mode  # CUBRID's default, no_backslash_escapes=yes
        sent = bind_parameters(convert_placeholders(sql), values, no_backslash_escapes=mode)
        assert rendered == sent, (rendered, sent)
        assert "Europe/Zurich'" in rendered and "Europe/Zurich CET'" in rendered, rendered
        # Run the rendered text itself, without parameters.
        cursor.execute(rendered)
        found = cursor.fetchone()
    assert found == expected, (rendered, found, expected)

    Item.objects.create(name="O'Reilly", count=1)
    with CaptureQueriesContext(connection) as queries:
        assert Item.objects.filter(name="O'Reilly", count__in=[None, 1]).exists()
    logged = queries.captured_queries[-1]["sql"]
    assert "= 'O''Reilly'" in logged and "IN (1)" in logged, logged
    Item.objects.all().delete()


def check_iexact_expressions(Writer):
    """iexact against another column is an exact match: its wildcards stay literal."""
    from django.db.models import F

    rows = [
        ("ABC", "a_c"),  # would match as a LIKE pattern
        ("AXYZC", "a%c"),  # would match as a LIKE pattern
        ("A_C ", "A_c"),  # trailing spaces count in VARCHAR comparisons
        ("A_C", "a_C"),
        ("A\\C", "a\\c"),  # a backslash is an ordinary character
        ("AC", "a\\C"),  # would match as a LIKE pattern with ESCAPE '\\'
        ("Mixed_Case", "mIXED_cASE"),
    ]
    created = [Writer.objects.create(name=name, email=email) for name, email in rows]
    try:
        found = set(
            Writer.objects.filter(
                pk__in=[w.pk for w in created], name__iexact=F("email")
            ).values_list("name", flat=True)
        )
        assert found == {"A_C", "A\\C", "Mixed_Case"}, found
    finally:
        Writer.objects.filter(pk__in=[w.pk for w in created]).delete()


def check_dates(Event):
    """Date and time extraction, truncation and time zone conversion."""
    from datetime import date, datetime, time
    from zoneinfo import ZoneInfo

    from django.db.models import TimeField
    from django.db.models.functions import (
        ExtractIsoYear,
        ExtractYear,
        TruncDate,
        TruncDay,
        TruncHour,
        TruncMinute,
        TruncMonth,
        TruncQuarter,
        TruncSecond,
        TruncTime,
        TruncWeek,
        TruncYear,
    )
    from django.utils import timezone

    utc = ZoneInfo("UTC")
    seoul = ZoneInfo("Asia/Seoul")
    # 2024-12-30 is a Monday in ISO week 1 of 2025; 2021-01-03 is a Sunday in ISO
    # week 53 of 2020; 2026-05-17 is a Sunday in May, during daylight saving time in
    # New York.
    monday = Event.objects.create(
        when=datetime(2024, 12, 30, 10, 11, 12, tzinfo=utc),
        day=date(2024, 12, 30),
        at=time(23, 45, 12),
    )
    sunday = Event.objects.create(
        when=datetime(2021, 1, 3, 23, 30, tzinfo=utc), day=date(2021, 1, 3), at=time(8, 5, 59)
    )
    may = Event.objects.create(
        when=datetime(2026, 5, 17, 15, 0, tzinfo=utc), day=date(2026, 5, 17), at=time(15, 0)
    )

    def ids(**lookup):
        return set(Event.objects.filter(**lookup).values_list("pk", flat=True))

    expected = [
        ({"when__year": 2024}, {monday.pk}),
        ({"when__quarter": 2}, {may.pk}),
        ({"when__month": 5}, {may.pk}),
        ({"when__day": 3}, {sunday.pk}),
        ({"when__week_day": 1}, {sunday.pk, may.pk}),
        ({"when__iso_week_day": 1}, {monday.pk}),
        ({"when__week": 1}, {monday.pk}),
        ({"when__week": 53}, {sunday.pk}),
        ({"when__iso_year": 2025}, {monday.pk}),
        ({"when__iso_year": 2020}, {sunday.pk}),
        ({"when__hour": 23}, {sunday.pk}),
        ({"when__minute": 30}, {sunday.pk}),
        ({"when__second": 12}, {monday.pk}),
        ({"when__date": date(2021, 1, 3)}, {sunday.pk}),
        ({"when__time": time(15, 0)}, {may.pk}),
        ({"day__year": 2026}, {may.pk}),
        ({"day__week": 1}, {monday.pk}),
        ({"day__iso_year": 2020}, {sunday.pk}),
        ({"day__week_day": 2}, {monday.pk}),
        ({"at__hour": 23}, {monday.pk}),
        ({"at__minute": 5}, {sunday.pk}),
        ({"at__second": 59}, {sunday.pk}),
    ]
    for lookup, pks in expected:
        found = ids(**lookup)
        assert found == pks, (lookup, found, pks)

    # Year and ISO-year filters compile to BETWEEN ranges computed in Python, so read
    # the extracted values back to run the server-side SQL.
    years = Event.objects.annotate(
        y=ExtractYear("when"),
        iy=ExtractIsoYear("when"),
        dy=ExtractYear("day"),
        diy=ExtractIsoYear("day"),
    ).values_list("pk", "y", "iy", "dy", "diy")
    assert {pk: rest for pk, *rest in years} == {
        monday.pk: [2024, 2025, 2024, 2025],
        sunday.pk: [2021, 2020, 2021, 2020],
        may.pk: [2026, 2026, 2026, 2026],
    }, list(years)

    assert list(Event.objects.dates("when", "month")) == [
        date(2021, 1, 1),
        date(2024, 12, 1),
        date(2026, 5, 1),
    ]
    assert list(Event.objects.dates("day", "week")) == [
        date(2020, 12, 28),
        date(2024, 12, 30),
        date(2026, 5, 11),
    ]
    assert list(Event.objects.datetimes("when", "day")) == [
        datetime(2021, 1, 3, tzinfo=utc),
        datetime(2024, 12, 30, tzinfo=utc),
        datetime(2026, 5, 17, tzinfo=utc),
    ]

    row = Event.objects.annotate(
        year=TruncYear("when"),
        quarter=TruncQuarter("when"),
        month=TruncMonth("when"),
        week=TruncWeek("when"),
        day_start=TruncDay("when"),
        hour=TruncHour("when"),
        minute=TruncMinute("when"),
        second=TruncSecond("when"),
        date_part=TruncDate("when"),
        time_part=TruncTime("when"),
        at_hour=TruncHour("at"),
        day_month=TruncMonth("day"),
    ).get(pk=may.pk)
    assert row.year == datetime(2026, 1, 1, tzinfo=utc), row.year
    assert row.quarter == datetime(2026, 4, 1, tzinfo=utc), row.quarter
    assert row.month == datetime(2026, 5, 1, tzinfo=utc), row.month
    assert row.week == datetime(2026, 5, 11, tzinfo=utc), row.week
    assert row.day_start == datetime(2026, 5, 17, tzinfo=utc), row.day_start
    assert row.hour == datetime(2026, 5, 17, 15, tzinfo=utc), row.hour
    assert row.minute == datetime(2026, 5, 17, 15, tzinfo=utc), row.minute
    assert row.second == datetime(2026, 5, 17, 15, tzinfo=utc), row.second
    assert row.date_part == date(2026, 5, 17), row.date_part
    assert row.time_part == time(15, 0), row.time_part
    assert row.at_hour == time(15, 0), row.at_hour
    assert row.day_month == date(2026, 5, 1), row.day_month
    detail = Event.objects.annotate(minute=TruncMinute("when"), at_minute=TruncMinute("at"))
    detail = detail.get(pk=monday.pk)
    assert detail.minute == datetime(2024, 12, 30, 10, 11, tzinfo=utc), detail.minute
    assert detail.at_minute == time(23, 45), detail.at_minute

    # In another current time zone, values are converted before extraction.
    with timezone.override(seoul):
        assert ids(when__day=4) == {sunday.pk}
        assert ids(when__date=date(2021, 1, 4)) == {sunday.pk}
        local_day = Event.objects.annotate(local=TruncDay("when")).get(pk=sunday.pk).local
        assert local_day == datetime(2021, 1, 4, tzinfo=seoul), local_day
        # 23:30 UTC is 08:30 in Seoul; truncating to a time converts first.
        local_hour = (
            Event.objects.annotate(local=TruncHour("when", output_field=TimeField()))
            .get(pk=sunday.pk)
            .local
        )
        assert local_hour == time(8, 0), local_hour
    with timezone.override(ZoneInfo("America/New_York")):
        # 15:00 UTC is 11:00 in New York in May (EDT, UTC-4).
        assert ids(when__hour=11) == {may.pk}
    assert ids(when__hour=11, when__day=17) == set()
    Event.objects.all().delete()


def check_durations(Span):
    """Duration and datetime arithmetic: DurationField is BIGINT microseconds."""
    from datetime import date, datetime, time, timedelta
    from zoneinfo import ZoneInfo

    from django.db.models import DurationField, ExpressionWrapper, F, Sum, Value
    from django.db.models.functions import Now

    utc = ZoneInfo("UTC")
    start = datetime(2024, 1, 1, 10, 0, 0, 250000, tzinfo=utc)
    span = Span.objects.create(
        start=start,
        end=datetime(2024, 1, 2, 12, 30, 0, 750000, tzinfo=utc),
        day=date(2024, 1, 1),
        at=time(23, 30),
        length=timedelta(hours=1, minutes=30),
    )
    row = Span.objects.annotate(
        elapsed=F("end") - F("start"),
        later=F("start") + timedelta(days=1, milliseconds=500),
        later_by_column=F("start") + F("length"),
        earlier_by_column=F("start") - F("length"),
        column_first=F("length") + F("start"),
        day_later=F("day") + timedelta(hours=36),
        at_later=F("at") + timedelta(hours=1),
        at_earlier=F("at") - F("length"),
        days=F("day") - Value(date(2023, 12, 25)),
        hours=F("at") - Value(time(20, 0)),
        double=ExpressionWrapper(F("length") * 2, output_field=DurationField()),
        scaled=ExpressionWrapper(F("length") / 2.5, output_field=DurationField()),
        age=Now() - F("start"),
    ).get(pk=span.pk)
    expected = {
        "elapsed": timedelta(days=1, hours=2, minutes=30, milliseconds=500),
        "later": datetime(2024, 1, 2, 10, 0, 0, 750000, tzinfo=utc),
        "later_by_column": datetime(2024, 1, 1, 11, 30, 0, 250000, tzinfo=utc),
        "earlier_by_column": datetime(2024, 1, 1, 8, 30, 0, 250000, tzinfo=utc),
        "column_first": datetime(2024, 1, 1, 11, 30, 0, 250000, tzinfo=utc),
        # A date plus a duration is a datetime, as on Django's other backends.
        "day_later": datetime(2024, 1, 2, 12, 0, tzinfo=utc),
        # TIME arithmetic wraps around midnight.
        "at_later": time(0, 30),
        "at_earlier": time(22, 0),
        "days": timedelta(days=7),
        "hours": timedelta(hours=3, minutes=30),
        "double": timedelta(hours=3),
        "scaled": timedelta(minutes=36),
    }
    for name, value in expected.items():
        assert getattr(row, name) == value, (name, getattr(row, name), value)
    assert row.age > timedelta(days=365), row.age

    # Filters and updates with duration arithmetic on both sides.
    spans = Span.objects.filter(pk=span.pk)
    assert spans.filter(end__gt=F("start") + F("length")).exists()
    assert not spans.filter(end__lt=F("start") + F("length")).exists()
    assert spans.filter(length__lt=F("end") - F("start")).exists()
    assert spans.filter(start__lt=Value(start) + timedelta(milliseconds=1)).exists()
    assert not spans.filter(start__lt=Value(start) - timedelta(milliseconds=1)).exists()
    # Durations past 2**31 milliseconds (about 24.8 days), e.g. "the last 40 days".
    assert spans.filter(start__gt=Value(start) - timedelta(days=40)).exists()
    assert not spans.filter(start__gt=Value(start) + timedelta(days=40)).exists()
    assert spans.filter(start__lt=F("end") + timedelta(days=400)).exists()
    spans.update(end=F("end") + timedelta(hours=1), length=F("length") + timedelta(minutes=5))
    span.refresh_from_db()
    assert span.end == datetime(2024, 1, 2, 13, 30, 0, 750000, tzinfo=utc), span.end
    assert span.length == timedelta(hours=1, minutes=35), span.length

    # Sum of no rows falls back to a default computed in the database.
    empty = Span.objects.filter(pk=-1).aggregate(total=Sum("length", default=Now() - Now()))
    assert empty["total"] == timedelta(0), empty
    span.delete()


def check_field_types(Typed):
    """Every mapped field type round-trips, including NULL and boundary values."""
    from datetime import timedelta
    from decimal import Decimal
    from uuid import UUID

    from django.core.exceptions import ValidationError

    rows = [
        {
            "flag": True,
            "small": -32768,
            "big": 2**63 - 1,
            "text": "long text " * 2000,
            "amount": Decimal("-12345678.1234"),
            "ratio": 0.1,
            "uuid": UUID("12345678-1234-5678-1234-567812345678"),
            "payload": bytes(range(256)) * 4,
            "elapsed": timedelta(days=-1, microseconds=1),
            "positive_small": 32767,
            "positive": 2147483647,
            "positive_big": 2**63 - 1,
            "address": "2001:db8::8a2e:370:7334",
            "slug": "a-slug",
            "path": "/tmp/file.txt",
        },
        {
            "flag": False,
            "small": 0,
            "big": -(2**63),
            "text": "",
            "amount": Decimal("0.0001"),
            "ratio": -1.5e300,
            "uuid": UUID(int=0),
            "payload": b"",
            "elapsed": timedelta(days=3, hours=4, microseconds=5),
            "positive_small": 0,
            "positive": 0,
            "positive_big": 0,
            "address": "192.0.2.1",
            "slug": "",
            "path": "",
        },
        {name: None for name in ("flag", "small", "big", "text", "amount", "ratio", "uuid")}
        | {"payload": None, "elapsed": None, "positive_small": None, "positive": None}
        | {"positive_big": None, "address": None, "slug": None, "path": None},
    ]
    for values in rows:
        stored = Typed.objects.get(pk=Typed.objects.create(**values).pk)
        for name, value in values.items():
            got = getattr(stored, name)
            if name == "payload" and got is not None:
                got = bytes(got)
            assert got == value, (name, got, value)

    # BinaryField also accepts memoryview, which pycubrid's Binary() alone rejects.
    view = Typed.objects.create(payload=memoryview(b"view"))
    assert bytes(Typed.objects.get(pk=view.pk).payload) == b"view"

    # Lookups on the converted types.
    assert Typed.objects.filter(uuid=UUID(int=0)).count() == 1
    assert Typed.objects.filter(elapsed__gt=timedelta(days=1)).count() == 1
    assert Typed.objects.filter(flag=False).count() == 1

    # CUBRID doesn't enforce CHECK constraints, so a negative value in a positive field
    # is stored; model validation still rejects it.
    negative = Typed(positive=-1)
    try:
        negative.full_clean()
    except ValidationError as exc:
        assert "positive" in exc.message_dict, exc
    else:
        raise AssertionError("full_clean() accepted a negative PositiveIntegerField.")
    negative.save()
    assert Typed.objects.get(pk=negative.pk).positive == -1
    Typed.objects.all().delete()


def seed_before_schema_changes():
    """Rows that migration 0005 has to carry through its column changes."""
    with connection.cursor() as cursor:
        cursor.execute(
            'INSERT INTO "smoke_app_author" ("name", "email") VALUES (%s, %s)',
            ["Ann", "ann@example.com"],
        )
        cursor.execute('SELECT "id" FROM "smoke_app_author"')
        (author_id,) = cursor.fetchone()
        cursor.execute(
            'INSERT INTO "smoke_app_book" ("title", "author_id", "pages") VALUES (%s, %s, %s)',
            ["Seeded", author_id, None],
        )


def check_schema(Writer, Book):
    """Rows survive 0005; the resulting schema introspects and inspects correctly."""
    import io

    from django.db import IntegrityError, transaction

    seeded = Book.objects.select_related("author").get()
    assert (seeded.headline, seeded.pages, seeded.isbn) == ("Seeded", 0, ""), seeded.__dict__
    assert seeded.author.name == "Ann"

    bob = Writer.objects.create(name="B" * 120, email="bob@example.com")
    book = Book.objects.create(headline="Second", author=bob, editor=seeded.author, pages=10)
    assert set(
        Book.objects.filter(author__email="bob@example.com").values_list("pk", flat=True)
    ) == {book.pk}
    assert list(seeded.author.edited_books.all()) == [book]
    try:
        with transaction.atomic():
            Book.objects.create(headline="Second", author=bob)
    except IntegrityError:
        pass
    else:
        raise AssertionError("The unique constraint on (author, headline) was not created.")
    try:
        with transaction.atomic():
            Writer.objects.create(name="dup", email="bob@example.com")
    except IntegrityError:
        pass
    else:
        raise AssertionError("unique=True on Writer.email was not created.")

    introspection = connection.introspection
    with connection.cursor() as cursor:
        table = Book._meta.db_table
        writers = Writer._meta.db_table
        columns = {row.name: row for row in introspection.get_table_description(cursor, table)}
        assert list(columns) == ["id", "headline", "author_id", "pages", "isbn", "editor_id"], (
            columns
        )
        assert columns["id"].is_autofield and not columns["id"].null_ok
        assert columns["headline"].display_size == 100
        assert columns["pages"].type_code == "BIGINT" and not columns["pages"].null_ok
        assert columns["editor_id"].null_ok
        assert introspection.get_primary_key_column(cursor, table) == "id"
        assert introspection.get_sequences(cursor, table) == [{"table": table, "column": "id"}]
        assert introspection.get_relations(cursor, table) == {
            "author_id": ("id", writers),
            "editor_id": ("id", writers),
        }
        constraints = introspection.get_constraints(cursor, table)
        by_columns = {}
        for name, info in constraints.items():
            by_columns.setdefault(tuple(info["columns"]), []).append((name, info))
        [(_, primary)] = by_columns[("id",)]
        assert primary["primary_key"] and primary["unique"]
        foreign = [info for _, info in by_columns[("author_id",)] if info["foreign_key"]]
        assert [info["foreign_key"] for info in foreign] == [(writers, "id")], constraints
        unique = constraints["book_author_headline_uniq"]
        assert unique["unique"] and unique["columns"] == ["author_id", "headline"], unique
        index = constraints["book_headline_idx"]
        assert index["index"] and index["orders"] == ["ASC", "DESC"], index
        # 0005 added and then removed an index on rating; nothing of it may remain.
        assert not any("rating" in info["columns"] for info in constraints.values()), constraints
        writer_columns = [row.name for row in introspection.get_table_description(cursor, writers)]
        assert writer_columns == ["id", "name", "email"], writer_columns
        name_column = introspection.get_table_description(cursor, writers)[1]
        assert name_column.display_size == 120, name_column
        assert name_column.collation is None, name_column

    out = io.StringIO()
    call_command("inspectdb", table, stdout=out)
    models_source = out.getvalue()
    for expected in [
        "id = models.BigAutoField(primary_key=True)",
        "headline = models.CharField(max_length=100)",
        "author = models.ForeignKey('SmokeAppWriter', models.DO_NOTHING)",
        "pages = models.BigIntegerField()",
        "editor = models.ForeignKey('SmokeAppWriter', models.DO_NOTHING, related_name=",
        "unique_together = (('author', 'headline'),)",
    ]:
        assert expected in models_source, (expected, models_source)

    Book.objects.all().delete()
    Writer.objects.all().delete()


def check_flush(Writer, Book, Category):
    """flush empties tables that reference each other and themselves, with rows."""
    from django.core.management.color import no_style

    author = Writer.objects.create(name="Flush", email="flush@example.com")
    Book.objects.create(headline="Flushed", author=author, editor=author)
    root = Category.objects.create(name="root")
    child = Category.objects.create(name="child", parent=root)
    Category.objects.create(name="grandchild", parent=child)
    tables = [Writer._meta.db_table, Category._meta.db_table, Book._meta.db_table]
    statements = connection.ops.sql_flush(no_style(), tables)
    connection.ops.execute_sql_flush(statements)
    for model in (Writer, Book, Category):
        assert not model.objects.exists(), (model, statements)

    # Mixed-case table names, as a db_table may give them, and a NOT NULL self key.
    with connection.cursor() as cursor:
        cursor.execute('CREATE TABLE "AaParent" (id INT PRIMARY KEY)')
        cursor.execute(
            'CREATE TABLE "ZzChild" (id INT PRIMARY KEY, parent_id INT NOT NULL '
            'REFERENCES "AaParent" (id), self_id INT NOT NULL REFERENCES "ZzChild" (id))'
        )
        try:
            cursor.execute('INSERT INTO "AaParent" VALUES (1)')
            cursor.execute('INSERT INTO "ZzChild" VALUES (1, 1, 1)')
            statements = connection.ops.sql_flush(no_style(), ["AaParent", "ZzChild"])
            connection.ops.execute_sql_flush(statements)
            cursor.execute('SELECT COUNT(*) FROM "AaParent"')
            assert cursor.fetchone() == (0,), statements
        finally:
            cursor.execute('DROP TABLE IF EXISTS "ZzChild", "AaParent"')

    # allow_cascade also empties tables outside the set that reference it, through
    # another outside table too; without it they are left alone.
    writers = Writer._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(
            "CREATE TABLE smoke_cascade_note (id INT PRIMARY KEY, writer_id BIGINT NOT NULL "
            f"REFERENCES {writers} (id), self_id INT REFERENCES smoke_cascade_note (id))"
        )
        cursor.execute(
            "CREATE TABLE smoke_cascade_tag (id INT PRIMARY KEY, note_id INT NOT NULL "
            "REFERENCES smoke_cascade_note (id))"
        )
        try:
            plain = connection.ops.sql_flush(no_style(), [writers])
            assert not any("smoke_cascade" in sql for sql in plain), plain
            author = Writer.objects.create(name="Cascade", email="cascade@example.com")
            cursor.execute("INSERT INTO smoke_cascade_note VALUES (1, %s, NULL)", [author.pk])
            cursor.execute("INSERT INTO smoke_cascade_note VALUES (2, %s, 1)", [author.pk])
            cursor.execute("INSERT INTO smoke_cascade_tag VALUES (1, 2)")
            statements = connection.ops.sql_flush(no_style(), [writers], allow_cascade=True)
            connection.ops.execute_sql_flush(statements)
            assert not Writer.objects.exists(), statements
            for table in ("smoke_cascade_note", "smoke_cascade_tag"):
                cursor.execute(f"SELECT COUNT(*) FROM {table}")
                assert cursor.fetchone() == (0,), (table, statements)
        finally:
            cursor.execute("DROP TABLE IF EXISTS smoke_cascade_tag, smoke_cascade_note")


def check_relations():
    """ManyToManyField (automatic and explicit through tables) and OneToOneField."""
    from django.db import IntegrityError
    from django.test.utils import CaptureQueriesContext
    from smoke_relations.models import (
        Article,
        Club,
        Membership,
        Person,
        Place,
        Profile,
        Restaurant,
        Tag,
    )

    # Migrations that remove and add a many-to-many field (its through table).
    readers_table = Article.readers.through._meta.db_table
    assert readers_table in connection.introspection.table_names()
    call_command("migrate", "smoke_relations", "0001", interactive=False)
    assert readers_table not in connection.introspection.table_names()
    call_command("migrate", "smoke_relations", interactive=False)
    assert readers_table in connection.introspection.table_names()

    python, django_tag, cubrid = (
        Tag.objects.create(name=n) for n in ("python", "django", "cubrid")
    )
    first = Article.objects.create(title="first")
    second = Article.objects.create(title="second")
    first.tags.add(python, django_tag)
    # Adding rows that already exist, also twice in one call, adds nothing
    # (DatabaseFeatures.supports_ignore_conflicts is False, so Django skips them).
    first.tags.add(python, python)
    first.tags.add(python.pk)
    assert sorted(first.tags.values_list("name", flat=True)) == ["django", "python"]
    assert first.tags.through.objects.filter(article=first).count() == 2
    first.tags.remove(django_tag)
    assert list(first.tags.all()) == [python]
    first.tags.set([cubrid, python])
    assert sorted(t.name for t in first.tags.all()) == ["cubrid", "python"]
    second.tags.set([python])
    # Reverse access and filters across the relation.
    assert sorted(a.title for a in python.articles.all()) == ["first", "second"]
    assert list(Article.objects.filter(tags__name="cubrid")) == [first]
    assert Article.objects.filter(tags__name__in=["python", "cubrid"]).distinct().count() == 2
    assert Tag.objects.filter(articles__title="second").get() == python
    python.articles.remove(second)
    assert not second.tags.exists()
    first.tags.clear()
    assert not first.tags.exists()
    assert first.tags.through.objects.count() == 0

    # prefetch_related reads each relation in one query.
    first.tags.set([python, cubrid])
    second.tags.set([django_tag])
    with CaptureQueriesContext(connection) as queries:
        tags = {
            a.title: sorted(t.name for t in a.tags.all())
            for a in Article.objects.prefetch_related("tags")
        }
    assert tags == {"first": ["cubrid", "python"], "second": ["django"]}, tags
    assert len(queries) == 2, queries.captured_queries

    # Deleting either side removes its through rows.
    second.delete()
    assert first.tags.through.objects.count() == 2
    python.delete()
    assert list(first.tags.all()) == [cubrid]

    # The many-to-many field added by migration 0002.
    ann, bob = Person.objects.create(name="ann"), Person.objects.create(name="bob")
    first.readers.add(ann, bob)
    assert list(ann.read_articles.all()) == [first]

    # An explicit through model.
    club = Club.objects.create(name="chess")
    Membership.objects.create(person=ann, club=club, role="chair")
    club.members.add(bob, through_defaults={"role": "guest"})
    club.members.add(bob, through_defaults={"role": "ignored"})
    assert Membership.objects.get(person=bob).role == "guest"
    assert sorted(club.members.values_list("name", flat=True)) == ["ann", "bob"]
    assert list(ann.clubs.all()) == [club]
    assert list(Person.objects.filter(membership__role="chair")) == [ann]
    try:
        with transaction.atomic():
            Membership.objects.create(person=ann, club=club, role="again")
    except IntegrityError:
        pass
    else:
        raise AssertionError("A duplicate membership was stored.")
    club.members.remove(ann)
    assert list(club.members.all()) == [bob]
    club.members.set([ann], through_defaults={"role": "back"})
    assert list(Membership.objects.values_list("person__name", "role")) == [("ann", "back")]
    club.members.clear()
    assert not Membership.objects.exists()

    # OneToOneField: forward and reverse access, the unique constraint.
    profile = Profile.objects.create(person=ann, bio="hello")
    assert Person.objects.get(pk=ann.pk).profile == profile
    assert Profile.objects.select_related("person").get(pk=profile.pk).person.name == "ann"
    assert Person.objects.filter(profile__bio="hello").get() == ann
    try:
        Person.objects.get(pk=bob.pk).profile
    except Person.profile.RelatedObjectDoesNotExist:
        pass
    else:
        raise AssertionError("bob has no profile")
    try:
        with transaction.atomic():
            Profile.objects.create(person=ann, bio="second")
    except IntegrityError:
        pass
    else:
        raise AssertionError("A second profile for the same person was stored.")
    ann.delete()
    assert not Profile.objects.exists()

    # Multi-table inheritance: the child's primary key is a OneToOneField.
    restaurant = Restaurant.objects.create(name="slice", serves_pizza=True)
    assert restaurant.pk == restaurant.place_ptr_id
    place = Place.objects.get(name="slice")
    assert place.restaurant.serves_pizza
    assert list(Restaurant.objects.filter(name="slice")) == [restaurant]
    restaurant.delete()
    assert not Place.objects.exists()

    for model in (Article, Tag, Person, Club):
        model.objects.all().delete()


def check_composite_foreign_key():
    """Introspection reports every column of a foreign key over two columns."""
    parent, child = "smoke_composite_parent", "smoke_composite_child"
    with connection.cursor() as cursor:
        cursor.execute(f"CREATE TABLE {parent} (a INT, b VARCHAR(10), PRIMARY KEY (a, b))")
        cursor.execute(
            f"CREATE TABLE {child} (id INT PRIMARY KEY, y VARCHAR(10), x INT, "
            f"CONSTRAINT fk_smoke_composite FOREIGN KEY (x, y) REFERENCES {parent} (a, b))"
        )
        try:
            introspection = connection.introspection
            constraints = introspection.get_constraints(cursor, child)
            key = constraints["fk_smoke_composite"]
            assert key["columns"] == ["x", "y"], constraints
            assert key["foreign_key"] == (parent, "a"), constraints
            assert len(key["orders"]) == 2 and not key["index"], constraints
            assert introspection.get_relations(cursor, child) == {
                "x": ("a", parent),
                "y": ("b", parent),
            }
        finally:
            cursor.execute(f"DROP TABLE IF EXISTS {child}, {parent}")


def check_owner_isolation(Writer):
    """Introspection as DBA ignores another user's table with the same name."""
    owner = f"django_other_{uuid4().hex[:8]}"
    table = Writer._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(f"CREATE USER {owner}")
        try:
            cursor.execute(f"CREATE TABLE {owner}.{table} (other INT, extra INT)")
            cursor.execute(f"CREATE INDEX other_owner_idx ON {owner}.{table} (other)")
            introspection = connection.introspection
            columns = [row.name for row in introspection.get_table_description(cursor, table)]
            assert columns == ["id", "name", "email"], columns
            constraints = introspection.get_constraints(cursor, table)
            assert "other_owner_idx" not in constraints, constraints
            names = introspection.table_names(cursor)
            assert names.count(table) == 1, names
        finally:
            cursor.execute(f"DROP TABLE IF EXISTS {owner}.{table}")
            cursor.execute(f"DROP USER {owner}")


def check_flush_cross_owner_key():
    """A key into another owner's same-named table adds no edge to the flush order."""
    from django.core.management.color import no_style
    from pycubrid.constants import CCISchemaType

    owner = f"django_other_{uuid4().hex[:8]}"
    a, b = "smoke_owner_a", "smoke_owner_b"
    with connection.cursor() as cursor:
        cursor.execute(f"CREATE USER {owner}")
        try:
            cursor.execute(f"CREATE TABLE {owner}.{b} (id INT PRIMARY KEY)")
            cursor.execute(
                f"CREATE TABLE {a} (id INT PRIMARY KEY, b_id INT NOT NULL "
                f"REFERENCES {owner}.{b} (id))"
            )
            cursor.execute(
                f"CREATE TABLE {b} (id INT PRIMARY KEY, a_id INT NOT NULL REFERENCES {a} (id))"
            )
            # The driver reports the referenced table with its owner.
            driver = connection.introspection._driver()
            rows = driver.fetch_schema_info(driver.get_schema_info(CCISchemaType.IMPORTED_KEYS, a))
            assert [row[0].lower() for row in rows] == [f"{owner}.{b}"], rows

            cursor.execute(f"INSERT INTO {owner}.{b} VALUES (1)")
            cursor.execute(f"INSERT INTO {a} VALUES (1, 1)")
            cursor.execute(f"INSERT INTO {b} VALUES (1, 1)")
            statements = connection.ops.sql_flush(no_style(), [a], allow_cascade=True)
            assert statements == [f'DELETE FROM "{b}"', f'DELETE FROM "{a}"'], statements
            connection.ops.execute_sql_flush(statements)
            for table in (a, b):
                cursor.execute(f"SELECT COUNT(*) FROM {table}")
                assert cursor.fetchone() == (0,), (table, statements)
            cursor.execute(f"SELECT COUNT(*) FROM {owner}.{b}")
            assert cursor.fetchone() == (1,), statements
        finally:
            cursor.execute(f"DROP TABLE IF EXISTS {b}, {a}")
            cursor.execute(f"DROP TABLE IF EXISTS {owner}.{b}")
            cursor.execute(f"DROP USER {owner}")


def check_introspection_cross_owner_key():
    """A key into another owner's same-named table isn't reported as a local relation."""
    from io import StringIO

    owner = f"django_other_{uuid4().hex[:8]}"
    a, b = "smoke_xowner_a", "smoke_xowner_b"
    with connection.cursor() as cursor:
        cursor.execute(f"CREATE USER {owner}")
        try:
            cursor.execute(f"CREATE TABLE {owner}.{b} (id INT PRIMARY KEY)")
            # The connected user's own table with the same name, which the key does
            # not reference.
            cursor.execute(f"CREATE TABLE {b} (id INT PRIMARY KEY)")
            cursor.execute(
                f"CREATE TABLE {a} (id INT PRIMARY KEY, b_id INT, CONSTRAINT fk_xowner_b "
                f"FOREIGN KEY (b_id) REFERENCES {owner}.{b} (id))"
            )
            introspection = connection.introspection
            relations = introspection.get_relations(cursor, a)
            assert relations == {}, (relations, introspection._imported_key_rows(a))
            constraints = introspection.get_constraints(cursor, a)
            by_name = {name.lower(): c for name, c in constraints.items()}
            assert by_name["fk_xowner_b"]["foreign_key"] == (f"{owner}.{b}", "id"), by_name
            out = StringIO()
            call_command("inspectdb", a, stdout=out)
            # inspectdb's header mentions ForeignKey; look at the column's own line.
            lines = [line.strip() for line in out.getvalue().splitlines() if "b_id =" in line]
            assert len(lines) == 1, out.getvalue()
            assert lines[0].startswith("b_id = models.IntegerField("), out.getvalue()
        finally:
            cursor.execute(f"DROP TABLE IF EXISTS {a}, {b}")
            cursor.execute(f"DROP TABLE IF EXISTS {owner}.{b}")
            cursor.execute(f"DROP USER {owner}")


def check_mixed_case_identifiers():
    """Mixed-case db_table and db_column: migrate, introspect, query, flush, reverse."""
    from django.db.models import Count
    from smoke_case.models import Item, Owner

    call_command("migrate", "smoke_case", interactive=False)
    introspection = connection.introspection
    tables = introspection.table_names()
    for model in (Item, Owner):
        assert introspection.identifier_converter(model._meta.db_table) in tables, tables
    assert set(introspection.django_table_names(only_existing=True)) >= {
        Item._meta.db_table,
        Owner._meta.db_table,
    }
    with connection.cursor() as cursor:
        columns = [c.name for c in introspection.get_table_description(cursor, "Smoke_Case_Item")]
        assert columns == ["id", "itemlabel", "ownerref", "size_value"], columns
        constraints = introspection.get_constraints(cursor, Item._meta.db_table)
        relations = introspection.get_relations(cursor, Item._meta.db_table)
        sequences = introspection.get_sequences(cursor, Item._meta.db_table)
    assert relations == {"ownerref": ("id", "smoke_case_owner")}, relations
    assert [s["column"] for s in sequences] == ["id"], sequences
    by_name = {name.lower(): c for name, c in constraints.items()}
    assert by_name["smoke_case_size_idx"]["columns"] == ["size_value", "itemlabel"], by_name
    assert by_name["smoke_case_size_idx"]["orders"] == ["ASC", "DESC"], by_name
    assert by_name["smoke_case_owner_label"]["unique"], by_name
    assert any(c["foreign_key"] for c in constraints.values()), constraints
    assert any(c["index"] and c["columns"] == ["itemlabel"] for c in constraints.values())

    alice = Owner.objects.create(name="Alice")
    Item.objects.create(label="first", owner=alice, size=2)
    Item.objects.create(label="second", owner=alice, size=3)
    assert Owner.objects.annotate(n=Count("item")).get().n == 2
    assert list(
        Item.objects.filter(owner__name="Alice").order_by("-size").values_list("label", flat=True)
    ) == ["second", "first"]
    raw = Item.objects.raw('SELECT "id", "ItemLabel", "Size_Value" FROM "Smoke_Case_Item"')
    assert sorted((item.label, item.size) for item in raw) == [("first", 2), ("second", 3)]
    # A column rename that only changes case is a no-op in CUBRID.
    old_field = Item._meta.get_field("size")
    new_field = models_copy(old_field, db_column="SIZE_VALUE")
    with connection.schema_editor() as editor:
        editor.alter_field(Item, old_field, new_field)
    assert Item.objects.filter(size=3).count() == 1

    call_command("flush", interactive=False)
    assert not Item.objects.exists() and not Owner.objects.exists()
    call_command("migrate", "smoke_case", "zero", interactive=False)
    tables = connection.introspection.table_names()
    assert not {"smoke_case_item", "smoke_case_owner"} & set(tables), tables


def models_copy(field, **changes):
    """A copy of a model field with some constructor arguments changed."""
    name, path, args, kwargs = field.deconstruct()
    new_field = field.__class__(*args, **{**kwargs, **changes})
    new_field.set_attributes_from_name(name)
    new_field.model = field.model
    return new_field


def check_non_pk_foreign_key_alter(City, Country):
    """AlterField between a key to a unique column and a key to the primary key."""
    from django.db import models

    def visited_from(**kwargs):
        field = models.ForeignKey(
            Country, models.SET_NULL, null=True, related_name="visitors", **kwargs
        )
        field.set_attributes_from_name("visited_from")
        field.model = City
        return field

    def keys():
        with connection.cursor() as cursor:
            constraints = connection.introspection.get_constraints(cursor, City._meta.db_table)
        column = [c for c in constraints.values() if c["columns"] == ["visited_from_id"]]
        return [tuple(map(str.lower, c["foreign_key"])) for c in column if c["foreign_key"]], [
            c for c in column if c["index"]
        ]

    to_code, to_pk = visited_from(to_field="code"), visited_from()
    with connection.schema_editor() as editor:
        editor.alter_field(City, to_code, to_pk)
    foreign, indexes = keys()
    assert foreign == [(Country._meta.db_table, "id")] and not indexes, (foreign, indexes)
    with connection.schema_editor() as editor:
        editor.alter_field(City, to_pk, to_code)
    foreign, indexes = keys()
    assert not foreign and indexes, (foreign, indexes)


def check_non_pk_foreign_key():
    """ForeignKey(to_field=...) to a unique column that isn't the primary key.

    CUBRID only accepts foreign keys to the primary key, so these columns get an index
    and no database constraint, and the system check framework says so.
    """
    from django.core import checks
    from smoke_tofield.models import City, Country

    call_command("migrate", "smoke_tofield", interactive=False)
    warnings = [m for m in checks.run_checks(databases=["default"]) if m.id == "cubrid.W001"]
    assert {m.obj for m in warnings} == {
        City._meta.get_field("country"),
        City._meta.get_field("visited_from"),
    }, warnings
    with connection.cursor() as cursor:
        constraints = connection.introspection.get_constraints(cursor, City._meta.db_table)
    assert not [c for c in constraints.values() if c["foreign_key"]], constraints
    indexed = {tuple(c["columns"]) for c in constraints.values() if c["index"]}
    assert {("country_id",), ("visited_from_id",)} <= indexed, constraints

    check_non_pk_foreign_key_alter(City, Country)

    korea = Country.objects.create(code="KR", name="Korea")
    japan = Country.objects.create(code="JP", name="Japan")
    seoul = City.objects.create(name="Seoul", country=korea, visited_from=japan)
    City.objects.create(name="Busan", country_id="KR")
    City.objects.create(name="Osaka", country=japan)
    with connection.cursor() as cursor:
        cursor.execute(
            f'SELECT "country_id" FROM "{City._meta.db_table}" WHERE "id" = %s', [seoul.pk]
        )
        assert cursor.fetchone() == ("KR",)
    assert City.objects.select_related("country").get(name="Seoul").country.name == "Korea"
    assert set(korea.city_set.values_list("name", flat=True)) == {"Seoul", "Busan"}
    assert list(City.objects.filter(country__name="Japan").values_list("name", flat=True)) == [
        "Osaka"
    ]
    assert list(japan.visitors.values_list("name", flat=True)) == ["Seoul"]
    # Without a database constraint, Django's on_delete handling keeps rows consistent.
    japan.delete()
    assert City.objects.get(name="Seoul").visited_from is None
    assert set(City.objects.values_list("name", flat=True)) == {"Seoul", "Busan"}
    call_command("migrate", "smoke_tofield", "zero", interactive=False)
    tables = connection.introspection.table_names()
    assert not {City._meta.db_table, Country._meta.db_table} & set(tables), tables


def check_mixed_case_meta_index():
    """Removing db_index keeps an explicit mixed-case Meta.indexes index on the column."""
    from smoke_meta_index.models import Book

    def title_indexes():
        with connection.cursor() as cursor:
            constraints = connection.introspection.get_constraints(cursor, Book._meta.db_table)
        return {
            name: c["orders"]
            for name, c in constraints.items()
            if c["index"] and c["columns"] == ["title"]
        }

    call_command("migrate", "smoke_meta_index", "0001", interactive=False)
    indexes = title_indexes()
    assert indexes.get("book_title_idx") == ["DESC"] and len(indexes) == 2, indexes
    call_command("migrate", "smoke_meta_index", interactive=False)
    indexes = title_indexes()
    assert indexes == {"book_title_idx": ["DESC"]}, indexes
    call_command("migrate", "smoke_meta_index", "zero", interactive=False)
    assert Book._meta.db_table not in connection.introspection.table_names()


def check_case_only_renames():
    """Case-only table and column renames keep the deferred index and key in step."""
    from smoke_case_rename.models import Rack, Slot

    call_command("migrate", "smoke_case_rename", interactive=False)
    introspection = connection.introspection
    tables = introspection.table_names()
    assert "bar" in tables and "foo" not in tables, tables
    with connection.cursor() as cursor:
        columns = [c.name for c in introspection.get_table_description(cursor, "Bar")]
        constraints = introspection.get_constraints(cursor, "Bar")
        relations = introspection.get_relations(cursor, Slot._meta.db_table)
    assert columns == ["id", "title"], columns
    assert any(c["index"] and c["columns"] == ["title"] for c in constraints.values()), constraints
    assert relations == {"rack_id": ("id", "bar")}, relations
    rack = Rack.objects.create(label="top")
    Slot.objects.create(rack=rack)
    assert Slot.objects.get(rack__label="top").rack_id == rack.pk
    call_command("migrate", "smoke_case_rename", "zero", interactive=False)
    tables = introspection.table_names()
    assert not {"foo", "bar", Slot._meta.db_table} & set(tables), tables


def main():
    reader = f"django_reader_{uuid4().hex[:8]}"
    database = {
        "ENGINE": "django_pycubrid",
        "NAME": os.environ["CUBRID_DATABASE"],
        "HOST": os.environ.get("CUBRID_HOST", "localhost"),
        "PORT": os.environ.get("CUBRID_PORT", "33000"),
        "USER": "dba",
        "PASSWORD": os.environ["CUBRID_PASSWORD"],
    }
    settings.configure(
        INSTALLED_APPS=[
            "smoke_app",
            "smoke_durations",
            "smoke_relations",
            "smoke_case",
            "smoke_tofield",
            "smoke_meta_index",
            "smoke_case_rename",
        ],
        DEFAULT_AUTO_FIELD="django.db.models.BigAutoField",
        USE_TZ=True,
        TIME_ZONE="UTC",
        DATABASES={
            "default": database,
            "reader": {**database, "USER": reader, "PASSWORD": ""},
        },
    )
    django.setup()

    from smoke_app.models import Book, Category, Event, ExistingItem, Item, Typed, Writer
    from smoke_durations.models import Span

    if connection.introspection.table_names():
        raise RuntimeError("The smoke test requires an empty, disposable database.")

    class RollBack(Exception):
        pass

    try:
        # Stop before the schema changes in 0005 so they run against tables with rows.
        call_command("migrate", "smoke_app", "0004", interactive=False)
        seed_before_schema_changes()
        call_command("migrate", "smoke_app", interactive=False)
        call_command("migrate", "smoke_durations", interactive=False)
        call_command("migrate", "smoke_relations", interactive=False)

        item = Item.objects.create(name="O'Reilly", count=1)
        assert item.pk is not None
        assert Item.objects.get(pk=item.pk).name == "O'Reilly"
        Item.objects.filter(pk=item.pk).update(count=2)
        assert Item.objects.get(pk=item.pk).count == 2

        with transaction.atomic():
            Item.objects.create(name="committed", count=3)
        try:
            with transaction.atomic():
                Item.objects.create(name="rolled back", count=4)
                raise RollBack
        except RollBack:
            pass
        # A new connection sees only what was committed.
        connection.close()
        assert Item.objects.filter(name="committed").exists()
        assert not Item.objects.filter(name="rolled back").exists()
        Item.objects.filter(name="committed").delete()
        item.delete()
        assert not Item.objects.exists()

        check_savepoints(Item)
        check_lookups(Item)
        check_exists_comparisons(Item)
        check_dml_subqueries(Item, Writer)
        check_last_executed_query(Item)
        check_dates(Event)
        check_field_types(Typed)
        check_durations(Span)
        check_schema(Writer, Book)
        check_flush(Writer, Book, Category)
        check_composite_foreign_key()
        check_relations()
        check_owner_isolation(Writer)
        check_flush_cross_owner_key()
        check_introspection_cross_owner_key()
        check_iexact_expressions(Writer)
        check_mixed_case_identifiers()
        check_non_pk_foreign_key()
        check_mixed_case_meta_index()
        check_case_only_renames()

        with connection.cursor() as cursor:
            cursor.execute(
                "CREATE TABLE django_pycubrid_existing "
                "(id BIGINT PRIMARY KEY, name VARCHAR(120) NOT NULL)"
            )
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO django_pycubrid_existing (id, name) VALUES (%s, %s)",
                    [1, "existing record"],
                )
                cursor.execute(f"CREATE USER {reader}")
            try:
                with connection.cursor() as cursor:
                    cursor.execute(f"GRANT SELECT ON django_pycubrid_existing TO {reader}")
                    cursor.execute(
                        f"CREATE SYNONYM {reader}.django_pycubrid_existing "
                        "FOR dba.django_pycubrid_existing"
                    )
                try:
                    read_only_items = ExistingItem.objects.using("reader")
                    assert read_only_items.get(pk=1).name == "existing record"
                    try:
                        read_only_items.filter(pk=1).update(name="unexpected change")
                    except DatabaseError as exc:
                        if "update is not authorized" not in str(exc).lower():
                            raise
                    else:
                        raise AssertionError(
                            "The reader could update a table with only SELECT granted."
                        )
                    assert ExistingItem.objects.get(pk=1).name == "existing record"
                    # SELECTs without a table end in bare_select_suffix (FROM db_root);
                    # an account with no grants of its own must be able to run them.
                    suffix = connections["reader"].features.bare_select_suffix
                    with connections["reader"].cursor() as cursor:
                        cursor.execute(f"SELECT 1{suffix}")
                        assert cursor.fetchone() == (1,), suffix
                finally:
                    connections["reader"].close()
                    with connection.cursor() as cursor:
                        cursor.execute(f"DROP SYNONYM {reader}.django_pycubrid_existing")
            finally:
                with connection.cursor() as cursor:
                    cursor.execute(f"DROP USER {reader}")
        finally:
            with connection.cursor() as cursor:
                cursor.execute("DROP TABLE django_pycubrid_existing")

        call_command("migrate", "smoke_durations", "zero", interactive=False)
        call_command("migrate", "smoke_relations", "zero", interactive=False)
        call_command("migrate", "smoke_app", "zero", interactive=False)
        tables = connection.introspection.table_names()
        assert Item._meta.db_table not in tables
        assert Event._meta.db_table not in tables
        assert Typed._meta.db_table not in tables
        assert not {Writer._meta.db_table, Book._meta.db_table, "smoke_app_author"} & set(tables)
        assert Category._meta.db_table not in tables
        assert Span._meta.db_table not in tables
        assert not [t for t in tables if t.startswith("smoke_relations_")], tables
        print("PASS: CUBRID", ".".join(map(str, connection.get_database_version())))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
