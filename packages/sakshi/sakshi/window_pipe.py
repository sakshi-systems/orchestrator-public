"""What Zed starts for Sakshi's window: a pipe between two descriptors and a
socket.

Standard library only.  It knows no protocol and keeps nothing: what passes is
copied byte for byte both ways, each piece as soon as it comes, and is never
decoded, split into lines or looked at.
"""

from __future__ import annotations

import os
import socket
import threading
from enum import Enum, auto
from pathlib import Path
from queue import SimpleQueue

#: The most one read takes.
CHUNK = 64 * 1024
#: How long Sakshi is given to end the connection once the input has ended or
#: the reader is gone, past the one second its door takes at most.
END_SECONDS = 2.0


class WindowUnavailable(Exception):
    """Nothing listens, or Sakshi closed the connection; its text is the line
    for the person."""


class _End(Enum):
    """What ended one of the two directions."""

    INPUT_ENDED = auto()
    SAKSHI_CLOSED = auto()
    READER_GONE = auto()


def join_window(path: Path, source: int, sink: int) -> None:
    """Copy ``source`` to the socket at ``path`` and the socket to ``sink``.

    Returns where the source ended or the sink's reader is gone, once Sakshi
    has ended the connection too or ``END_SECONDS`` have passed.  Raises
    WindowUnavailable where nothing listens or Sakshi closed first.

    The caller ends the process after this.  A thread may still stand in a read
    or a write that nothing can interrupt, which is why both are daemons, why
    none is waited for without a bound and why the socket is left to the
    process's end.  The end of the input is seen only behind the bytes before
    it, so there is no bound where Sakshi takes nothing more.
    """
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    # Before anything is read, so that a command with no input still tells that
    # nothing listens.
    try:
        connection.connect(str(path))
    except OSError:
        connection.close()
        raise WindowUnavailable(
            f"Sakshi is not running: nothing answers at {path}") from None
    ends: SimpleQueue[_End] = SimpleQueue()
    threading.Thread(target=_copy_input, args=(source, connection, ends),
                     daemon=True).start()
    output = threading.Thread(target=_copy_output,
                              args=(connection, sink, ends), daemon=True)
    output.start()
    if ends.get() is _End.SAKSHI_CLOSED:
        raise WindowUnavailable(f"Sakshi has closed the window at {path}")
    # The connection stands until Sakshi has read what was sent: it drops what
    # it has not read yet where it writes to a connection that is gone.  The
    # output's thread ends only at Sakshi's end, and no later report is read,
    # so neither the wait nor the outcome changes by one.
    output.join(END_SECONDS)


# Bytes go through os.read and os.write alone, never through the buffers of
# sys.stdin and sys.stdout: a thread that stands in a buffered read holds a lock
# the interpreter wants at its exit, and a buffered output is flushed there,
# where a closed pipe gives another status.  No descriptor is made
# non-blocking, since that would change it for whoever shares it.


def _copy_input(source: int, connection: socket.socket,
                ends: SimpleQueue[_End]) -> None:
    """Copy the source to the socket until the source ends."""
    sending = True
    while True:
        try:
            chunk = os.read(source, CHUNK)
        except OSError:
            break
        if not chunk:
            break
        if sending:
            try:
                connection.sendall(chunk)
            except OSError:
                # The other thread tells Sakshi's end, once it has given out
                # what came before it.  The input is read on and dropped, so
                # that its own end is still seen.
                sending = False
    # Reported before the shutdown: Sakshi's end, which the shutdown brings
    # about, could otherwise be reported first.
    ends.put(_End.INPUT_ENDED)
    try:
        connection.shutdown(socket.SHUT_WR)
    except OSError:
        pass


def _copy_output(connection: socket.socket, sink: int,
                 ends: SimpleQueue[_End]) -> None:
    """Copy the socket to the sink until Sakshi ends the connection, which
    alone ends this."""
    writing = True
    while True:
        try:
            chunk = connection.recv(CHUNK)
        except OSError:
            break
        if not chunk:
            break
        if writing:
            try:
                _write_whole(sink, chunk)
            except OSError:
                # What comes is received on and dropped, so that Sakshi is not
                # held back and its end is still seen.
                writing = False
                ends.put(_End.READER_GONE)
    ends.put(_End.SAKSHI_CLOSED)


def _write_whole(sink: int, chunk: bytes) -> None:
    """Write the chunk, the rest after each partial write."""
    rest = memoryview(chunk)
    while rest:
        rest = rest[os.write(sink, rest):]
