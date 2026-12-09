"""Process exit codes. An error is never a pass (fail closed, ADR 0002)."""

from enum import IntEnum


class ExitCode(IntEnum):
    PASS = 0
    BLOCKED = 1
    ERROR = 2
