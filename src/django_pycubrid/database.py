"""The DB-API module Django sees as ``DatabaseWrapper.Database``.

It is pycubrid, except that ``Binary()`` also accepts ``memoryview``, which Django
documents as a value for ``BinaryField`` and passes to ``Database.Binary()``.
pycubrid 1.18's ``Binary()`` accepts only ``bytes``, ``bytearray`` and ``str``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pycubrid
from pycubrid import (
    DatabaseError,
    DataError,
    Error,
    IntegrityError,
    InterfaceError,
    InternalError,
    NotSupportedError,
    OperationalError,
    ProgrammingError,
    Warning,
    apilevel,
    paramstyle,
    threadsafety,
)

if TYPE_CHECKING:
    from pycubrid.connection import Connection

# Everything Django reads from DatabaseWrapper.Database: the PEP 249 exceptions (the
# same classes as pycubrid's), connect() and Binary().
__all__ = [
    "Binary",
    "DataError",
    "DatabaseError",
    "Error",
    "IntegrityError",
    "InterfaceError",
    "InternalError",
    "NotSupportedError",
    "OperationalError",
    "ProgrammingError",
    "Warning",
    "apilevel",
    "connect",
    "paramstyle",
    "threadsafety",
]


def Binary(value: bytes | bytearray | memoryview | str) -> bytes:
    if isinstance(value, memoryview):
        value = value.tobytes()
    return pycubrid.Binary(value)


def connect(*args: Any, **kwargs: Any) -> Connection:
    # Looked up on pycubrid at call time, so tests can patch pycubrid.connect.
    return pycubrid.connect(*args, **kwargs)
