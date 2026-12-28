"""The recording beside the HTTP proxy."""

import re
from typing import Final

__all__ = ["MAX_MESSAGE", "OVERSIZE", "EventParser"]

MAX_MESSAGE = 16 * 1024 * 1024
OVERSIZE: Final = object()

_LINE_END = re.compile(rb"\r\n|\r|\n")
_BYTE_ORDER_MARK = b"\xef\xbb\xbf"


class EventParser:
    """Takes the messages out of an event stream that arrives in parts cut anywhere.

    `feed` returns the data of each event a part completes, if its type is `message` or none and
    the data is not empty, and `OVERSIZE` in place of an event over `cap`. `held` is how many bytes
    of an unfinished event are kept, never more than `cap`.
    """

    def __init__(self, cap: int = MAX_MESSAGE) -> None:
        self.held = 0
        self._cap = cap
        self._line = bytearray()  # a line whose end has not come
        self._data = bytearray()  # the `data` lines of the event in hand, each with an LF
        self._other = False  # the event is of another type
        self._after_cr = False  # an LF now belongs to the line end before it
        self._at_start = True
        self._skipping = False  # up to the next blank line
        self._inside = False  # while skipping: something of the line in hand has come

    def feed(self, data: bytes) -> list[object]:
        if self._after_cr and data:
            data = data.removeprefix(b"\n")
            self._after_cr = False
        if not data:
            return []
        self._after_cr = data.endswith(b"\r")
        *lines, rest = _LINE_END.split(data)
        found: list[object] = []
        for line in lines:
            self._end_line(line, found)
        if self._skipping:
            self._inside = self._inside or bool(rest)
        elif self.held + len(rest) > self._cap:
            self._skip(inside=True)
            found.append(OVERSIZE)
        else:
            self._line += rest
            self.held += len(rest)
        return found

    def resync(self) -> None:
        """A part is missing: forget the event in hand, and go on after the next blank line that
        cannot be the end of a line that is missing."""
        self._after_cr = False
        self._skip(inside=True)

    def give_up(self) -> None:
        """Forget the event in hand and go on with the next."""
        self._skip(inside=bool(self._line))

    def _skip(self, *, inside: bool) -> None:
        self._skipping, self._inside = True, inside
        self._forget()

    def _forget(self) -> None:
        self._line.clear()
        self._data.clear()
        self._other = False
        self.held = 0

    def _end_line(self, line: bytes, found: list[object]) -> None:
        if self._skipping:
            self._skipping = self._inside or bool(line)
            self._inside = False
            return
        if self.held + len(line) > self._cap:
            self._skip(inside=False)
            found.append(OVERSIZE)
            return
        if self._line:
            line = bytes(self._line) + line
            self._line.clear()
        if self._at_start:
            line = line.removeprefix(_BYTE_ORDER_MARK)
            self._at_start = False
        if line:
            self._field(line)
            self.held = len(self._data)
            return
        if len(self._data) > 1 and not self._other:
            found.append(bytes(self._data[:-1]))
        self._forget()

    def _field(self, line: bytes) -> None:
        name, _, value = line.partition(b":")
        value = value.removeprefix(b" ")
        if name == b"data":
            self._data += value + b"\n"
        elif name == b"event":
            self._other = value not in (b"", b"message")
