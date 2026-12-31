"""Characterize connection settings, autocommit and usability checks without a database."""

import os
import subprocess
import sys
import textwrap
from unittest import TestCase
from unittest.mock import Mock, PropertyMock, patch

import django
from django.conf import settings

if not settings.configured:
    settings.configure(
        DATABASES={"default": {"ENGINE": "django_pycubrid", "NAME": "sample"}},
        USE_TZ=True,
    )
    django.setup()

import pycubrid
from django.core.exceptions import ImproperlyConfigured
from django.db import OperationalError
from django.db.utils import ConnectionHandler

from django_pycubrid.base import DatabaseWrapper

ALIAS = "characterized"


def make_wrapper(**database):
    """Build an unconnected wrapper with Django's default settings filled in."""
    databases = ConnectionHandler().configure_settings(
        {
            "default": {"ENGINE": "django_pycubrid", "NAME": "sample"},
            ALIAS: {"ENGINE": "django_pycubrid", **database},
        }
    )
    return DatabaseWrapper(databases[ALIAS], alias=ALIAS)


def fake_driver_connection():
    connection = Mock(name="pycubrid connection")
    connection.get_server_version.return_value = "11.4.7.1995"
    return connection


class ConnectionSettingsTests(TestCase):
    def test_defaults_reach_the_driver(self):
        wrapper = make_wrapper(NAME="sample")
        with patch.object(pycubrid, "connect", return_value=fake_driver_connection()) as connect:
            wrapper.connect()
        connect.assert_called_once_with(
            host="localhost", port=33000, database="sample", user="dba", password=""
        )

    def test_explicit_settings_and_options_reach_the_driver(self):
        wrapper = make_wrapper(
            NAME="orders",
            HOST="db.internal",
            PORT="33100",
            USER="app",
            PASSWORD="secret",
            OPTIONS={"connect_timeout": 5, "charset": "utf-8"},
        )
        with patch.object(pycubrid, "connect", return_value=fake_driver_connection()) as connect:
            wrapper.connect()
        connect.assert_called_once_with(
            host="db.internal",
            port=33100,
            database="orders",
            user="app",
            password="secret",
            connect_timeout=5,
            charset="utf-8",
        )

    def test_integer_port_is_accepted(self):
        params = make_wrapper(NAME="sample", PORT=33200).get_connection_params()
        self.assertEqual(params["port"], 33200)

    def test_missing_name_fails_before_any_network_io(self):
        wrapper = make_wrapper(NAME="")
        with patch.object(pycubrid, "connect") as connect:
            with self.assertRaisesRegex(ImproperlyConfigured, "NAME"):
                wrapper.ensure_connection()
        connect.assert_not_called()
        self.assertIsNone(wrapper.connection)

    def test_whitespace_only_name_fails_before_any_network_io(self):
        for name in ("   ", "\t"):
            with self.subTest(NAME=repr(name)):
                wrapper = make_wrapper(NAME=name)
                with patch.object(pycubrid, "connect") as connect:
                    with self.assertRaisesRegex(
                        ImproperlyConfigured, rf"DATABASES\['{ALIAS}'\]\['NAME'\]"
                    ):
                        wrapper.ensure_connection()
                connect.assert_not_called()
                self.assertIsNone(wrapper.connection)

    def test_nonblank_name_reaches_the_driver_unchanged(self):
        wrapper = make_wrapper(NAME="order_data", OPTIONS={"connect_timeout": 5})
        with patch.object(pycubrid, "connect", return_value=fake_driver_connection()) as connect:
            wrapper.connect()
        connect.assert_called_once_with(
            host="localhost",
            port=33000,
            database="order_data",
            user="dba",
            password="",
            connect_timeout=5,
        )

    def test_driver_connection_error_becomes_django_operational_error(self):
        wrapper = make_wrapper(NAME="sample")
        failure = pycubrid.OperationalError("connection refused")
        with patch.object(pycubrid, "connect", side_effect=failure):
            with self.assertRaises(OperationalError) as raised:
                wrapper.ensure_connection()
        self.assertIs(raised.exception.__cause__, failure)
        self.assertIsNone(wrapper.connection)


class AutocommitTests(TestCase):
    def test_autocommit_setting_is_forwarded_on_connect(self):
        for autocommit in (True, False):
            with self.subTest(AUTOCOMMIT=autocommit):
                wrapper = make_wrapper(NAME="sample", AUTOCOMMIT=autocommit)
                driver = fake_driver_connection()
                with patch.object(pycubrid, "connect", return_value=driver):
                    wrapper.connect()
                self.assertIs(driver.autocommit, autocommit)
                self.assertIs(wrapper.get_autocommit(), autocommit)

    def test_autocommit_transitions_reach_the_driver(self):
        wrapper = make_wrapper(NAME="sample")
        driver = fake_driver_connection()
        with patch.object(pycubrid, "connect", return_value=driver):
            wrapper.connect()
        wrapper.set_autocommit(False)
        self.assertIs(driver.autocommit, False)
        wrapper.set_autocommit(True)
        self.assertIs(driver.autocommit, True)

    def test_driver_error_while_switching_autocommit_is_wrapped(self):
        wrapper = make_wrapper(NAME="sample")
        driver = fake_driver_connection()
        with patch.object(pycubrid, "connect", return_value=driver):
            wrapper.connect()
        failure = pycubrid.OperationalError("connection lost")
        type(driver).autocommit = PropertyMock(side_effect=failure)
        with self.assertRaises(OperationalError) as raised:
            wrapper.set_autocommit(False)
        self.assertIs(raised.exception.__cause__, failure)


class DriverAccessorTests(TestCase):
    def test_returns_the_open_driver_connection(self):
        wrapper = make_wrapper(NAME="sample")
        driver = fake_driver_connection()
        with patch.object(pycubrid, "connect", return_value=driver):
            wrapper.connect()
        self.assertIs(wrapper.driver, driver)

    def test_unopened_connection_raises_a_clear_error(self):
        wrapper = make_wrapper(NAME="sample")
        with self.assertRaisesRegex(pycubrid.InterfaceError, "is not open"):
            wrapper.driver

    def test_importing_the_backend_does_not_import_the_driver_connection(self):
        # pycubrid.connection is needed only for annotations; pycubrid loads it itself
        # when a connection is opened. Run in a fresh interpreter, since this process
        # has imported it already.
        script = textwrap.dedent(
            """
            import sys

            import django
            from django.conf import settings

            settings.configure(
                DATABASES={"default": {"ENGINE": "django_pycubrid", "NAME": "sample"}}
            )
            django.setup()
            import django_pycubrid.base
            from django.db import connection

            connection.ops, connection.introspection, connection.creation
            print(sorted(m for m in ("pycubrid.connection", "pycubrid.cursor") if m in sys.modules))
            """
        )
        env = {key: value for key, value in os.environ.items() if key != "DJANGO_SETTINGS_MODULE"}
        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            env=env,
            check=False,
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "[]")


class UsabilityTests(TestCase):
    def setUp(self):
        self.wrapper = make_wrapper(NAME="sample")
        self.wrapper.connection = Mock(name="pycubrid connection")

    def test_ping_is_called_without_reconnecting(self):
        self.wrapper.connection.ping.return_value = True
        self.assertIs(self.wrapper.is_usable(), True)
        self.wrapper.connection.ping.assert_called_once_with(reconnect=False)

    def test_failed_ping_result_is_returned(self):
        self.wrapper.connection.ping.return_value = False
        self.assertIs(self.wrapper.is_usable(), False)

    def test_driver_error_means_unusable(self):
        self.wrapper.connection.ping.side_effect = pycubrid.OperationalError("gone")
        self.assertIs(self.wrapper.is_usable(), False)

    def test_other_errors_are_not_swallowed(self):
        self.wrapper.connection.ping.side_effect = RuntimeError("bug")
        with self.assertRaises(RuntimeError):
            self.wrapper.is_usable()


class SavepointSqlTests(TestCase):
    def test_savepoint_statements(self):
        ops = make_wrapper(NAME="sample").ops
        self.assertEqual(ops.savepoint_create_sql("s1_x2"), 'SAVEPOINT "s1_x2"')
        self.assertEqual(ops.savepoint_rollback_sql("s1_x2"), 'ROLLBACK TO SAVEPOINT "s1_x2"')

    def test_savepoints_are_never_released(self):
        wrapper = make_wrapper(NAME="sample")
        driver = fake_driver_connection()
        with patch.object(pycubrid, "connect", return_value=driver):
            wrapper.connect()
        wrapper.set_autocommit(False)
        cursor = driver.cursor.return_value
        sid = wrapper.savepoint()
        wrapper.savepoint_commit(sid)
        executed = [call.args[0] for call in cursor.execute.call_args_list]
        self.assertEqual(executed, [f'SAVEPOINT "{sid}"'])


class DbshellTests(TestCase):
    def args(self, **database):
        wrapper = make_wrapper(**database)
        return wrapper.client.settings_to_cmd_args_env(wrapper.settings_dict, [])

    def test_defaults(self):
        self.assertEqual(
            self.args(NAME="sample"), (["csql", "-C", "-u", "dba", "sample@localhost"], None)
        )

    def test_explicit_settings_and_parameters(self):
        wrapper = make_wrapper(NAME="orders", HOST="db.internal", PORT="33100", USER="app")
        args, env = wrapper.client.settings_to_cmd_args_env(
            wrapper.settings_dict, ["-c", "SELECT 1"]
        )
        self.assertEqual(args, ["csql", "-C", "-u", "app", "orders@db.internal", "-c", "SELECT 1"])
        self.assertIsNone(env)

    def test_password_never_reaches_the_command_line(self):
        args, env = self.args(NAME="sample", USER="app", PASSWORD="s3cret!")
        self.assertNotIn("s3cret!", " ".join(args))
        self.assertNotIn("-p", args)
        self.assertIsNone(env)

    def test_empty_or_missing_name_raises_improperly_configured(self):
        for bad_name in ("", "   ", None):
            with self.assertRaisesRegex(ImproperlyConfigured, "NAME"):
                self.args(NAME=bad_name)

        wrapper = make_wrapper(NAME="sample")
        settings = dict(wrapper.settings_dict)
        settings.pop("NAME", None)
        with self.assertRaisesRegex(ImproperlyConfigured, "NAME"):
            wrapper.client.settings_to_cmd_args_env(settings, [])
