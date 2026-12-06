"""Core resolution logic for service names and port numbers.

The implementation deliberately parses the services file itself rather than
calling ``socket.getservbyname``. The socket helpers raise a bare ``OSError``
with no structured detail, and they cannot enumerate entries, so a caller who
wants to list every known service or distinguish "no such name" from "name
exists but not for this protocol" has no way to do so. Parsing the file gives
us both, at the cost of having to handle the file format ourselves.

The file format is the classic ``/etc/services`` layout:

    <name> <port>/<proto> [aliases...] [# comment]

Fields are whitespace separated, ``#`` starts a comment that runs to the end
of the line, and blank lines are ignored. Aliases are optional and may be
zero or more. Port numbers are decimal in the range 0-65535.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

__all__ = [
    "ServiceEntry",
    "ServiceNamePortError",
    "UnknownServiceError",
    "UnknownPortError",
    "list_services",
    "lookup_by_name",
    "lookup_by_port",
    "lookup_all_by_name",
]


class ServiceNamePortError(Exception):
    """Base class for every error raised by this package."""


class UnknownServiceError(ServiceNamePortError):
    """Raised when a service name is not present in the services database."""


class UnknownPortError(ServiceNamePortError):
    """Raised when a port/protocol pair is not present in the database."""


@dataclass(frozen=True)
class ServiceEntry:
    """A single line from the services database.

    ``aliases`` is a tuple so the entry stays hashable and immutable; callers
    that want a list can wrap it themselves.
    """

    name: str
    port: int
    protocol: str
    aliases: Tuple[str, ...] = ()

    def __str__(self) -> str:  # pragma: no cover - trivial formatting
        return f"{self.name} {self.port}/{self.protocol}"


# Locations to try, in order. The environment variable is honoured first so a
# caller can point at a fixture file without monkeypatching module internals.
_ENV_OVERRIDE = "PY_SERVICE_NAME_PORT_FILE"

_DEFAULT_PATHS: Tuple[str, ...] = (
    "/etc/services",
    "/etc/networks/services",
    "/usr/etc/services",
    "/usr/local/etc/services",
)


def _candidate_paths() -> List[str]:
    override = os.environ.get(_ENV_OVERRIDE)
    if override:
        return [override]
    return list(_DEFAULT_PATHS)


def _parse_line(line: str) -> Optional[ServiceEntry]:
    """Parse one line, returning ``None`` for blank or comment-only lines.

    Raises ``ValueError`` for lines that look like data but are malformed. We
    do not silently skip those: a corrupt services file should be visible, not
    quietly produce a smaller database.
    """
    # Strip the comment first. A '#' inside a token is not a thing in this
    # format, so splitting on the first '#' is safe and matches every
    # implementation of getservbyname we care about.
    hash_index = line.find("#")
    if hash_index != -1:
        line = line[:hash_index]
    line = line.strip()
    if not line:
        return None

    fields = line.split()
    if len(fields) < 2:
        raise ValueError(f"malformed services line: {line!r}")

    name = fields[0]
    port_proto = fields[1]
    aliases = tuple(fields[2:])

    if "/" not in port_proto:
        raise ValueError(f"missing protocol in services line: {line!r}")

    port_text, _, protocol = port_proto.partition("/")
    protocol = protocol.strip().lower()
    if not protocol:
        raise ValueError(f"empty protocol in services line: {line!r}")

    try:
        port = int(port_text, 10)
    except ValueError as exc:
        raise ValueError(f"non-numeric port in services line: {line!r}") from exc

    if not 0 <= port <= 65535:
        raise ValueError(f"port out of range in services line: {line!r}")

    return ServiceEntry(name=name, port=port, protocol=protocol, aliases=aliases)


def _read_entries() -> List[ServiceEntry]:
    """Read and parse the first services file that exists.

    A missing file on every candidate path is an ``OSError``, not a silent
    empty database: an empty result would make every lookup look like an
    unknown service, which is a misleading failure mode.
    """
    last_error: Optional[OSError] = None
    for path in _candidate_paths():
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                raw_lines = handle.readlines()
        except OSError as exc:
            last_error = exc
            continue
        entries: List[ServiceEntry] = []
        for raw in raw_lines:
            entry = _parse_line(raw)
            if entry is not None:
                entries.append(entry)
        return entries
    assert last_error is not None
    raise last_error


def list_services() -> List[ServiceEntry]:
    """Return every entry in the services database, in file order.

    The order matches the file so callers can rely on it for stable output;
    it is not sorted, because the file order is the only ordering the format
    actually defines.
    """
    return _read_entries()


def _index_by_name(entries: Iterable[ServiceEntry]) -> Dict[str, List[ServiceEntry]]:
    index: Dict[str, List[ServiceEntry]] = {}
    for entry in entries:
        for key in (entry.name,) + entry.aliases:
            index.setdefault(key, []).append(entry)
    return index


def lookup_all_by_name(name: str) -> List[ServiceEntry]:
    """Return every entry whose canonical name or alias equals ``name``.

    Name matching is case-sensitive, matching the behaviour of
    ``getservbyname`` on every platform we could test. A service can appear
    once per protocol, so the result is a list even for a name that looks
    unique.
    """
    if not isinstance(name, str):
        raise TypeError("name must be a string")
    index = _index_by_name(_read_entries())
    return list(index.get(name, ()))


def lookup_by_name(name: str, protocol: Optional[str] = None) -> ServiceEntry:
    """Resolve a service name to a single entry.

    If ``protocol`` is given, only entries with that protocol are considered.
    If it is omitted and the name maps to exactly one protocol, that entry is
    returned. If the name maps to several protocols and no protocol was given,
    ``UnknownServiceError`` is raised rather than picking one arbitrarily.
    """
    if not isinstance(name, str):
        raise TypeError("name must be a string")
    matches = lookup_all_by_name(name)
    if protocol is not None:
        wanted = protocol.lower()
        matches = [entry for entry in matches if entry.protocol == wanted]
        if not matches:
            raise UnknownServiceError(
                f"no service named {name!r} for protocol {wanted!r}"
            )
    elif not matches:
        raise UnknownServiceError(f"no service named {name!r}")
    elif len(matches) > 1:
        protocols = sorted({entry.protocol for entry in matches})
        raise UnknownServiceError(
            f"service {name!r} is ambiguous across protocols {protocols}; "
            "pass protocol= to disambiguate"
        )
    return matches[0]


def lookup_by_port(port: int, protocol: str = "tcp") -> ServiceEntry:
    """Resolve a port number and protocol to the first matching entry.

    ``protocol`` defaults to ``"tcp"`` because that is the overwhelmingly
    common case, but it is always part of the key: port 53 is both ``domain``
    (udp) and ``domain`` (tcp) on most systems, and they are distinct entries.

    The first match in file order wins. The file is conventionally sorted by
    port, so this is the canonical name for the port rather than an alias.
    """
    if isinstance(port, bool) or not isinstance(port, int):
        raise TypeError("port must be an int")
    if not 0 <= port <= 65535:
        raise ValueError("port must be in the range 0-65535")
    if not isinstance(protocol, str):
        raise TypeError("protocol must be a string")
    wanted = protocol.lower()
    for entry in _read_entries():
        if entry.port == port and entry.protocol == wanted:
            return entry
    raise UnknownPortError(f"no service on port {port}/{wanted}")
