from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from django.core.exceptions import ImproperlyConfigured
from django.db.backends.base.client import BaseDatabaseClient


class DatabaseClient(BaseDatabaseClient):
    """``manage.py dbshell`` through CUBRID's ``csql`` in client-server mode.

    csql reaches the server through the CUBRID master process (``cubrid_port_id`` in
    cubrid.conf, 1523 by default), not through the broker, so ``PORT`` doesn't apply.
    The password is never put on the command line, where other local users could read
    it: csql asks for it on the terminal when the account has one.
    """

    executable_name = "csql"

    @classmethod
    def settings_to_cmd_args_env(
        cls, settings_dict: dict[str, Any], parameters: Iterable[str]
    ) -> tuple[list[str], dict[str, str] | None]:
        name = settings_dict.get("NAME")
        if not name or not str(name).strip():
            raise ImproperlyConfigured(
                "DATABASES['NAME'] is empty or missing; set a database name before running dbshell."
            )
        user = settings_dict["USER"] or "dba"
        host = settings_dict["HOST"] or "localhost"
        args = [cls.executable_name, "-C", "-u", user, f"{name}@{host}"]
        args.extend(parameters)
        return args, None
