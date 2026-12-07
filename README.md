# py_service_name_port

Resolve IANA service names to their canonical port numbers and protocols using
the platform's built-in services file.

```python
from py_service_name_port import lookup_by_name, lookup_by_port, list_services

entry = lookup_by_name("https", protocol="tcp")
print(entry.name, entry.port, entry.protocol)  # https 443 tcp

# Ports are keyed by protocol, so 53/tcp and 53/udp are separate entries.
print(lookup_by_port(53, protocol="udp").name)  # domain

# Names that exist on more than one protocol must be disambiguated.
print(lookup_by_name("ssh", protocol="tcp").port)  # 22

for entry in list_services()[:3]:
    print(entry)
```

## Why this exists

`socket.getservbyname` already does the lookup, but it raises a bare `OSError`
with no structured detail and it cannot enumerate the database at all. If you
want to list every known service, tell "no such name" apart from "that name
exists only on UDP", or match an alias, you have to read the file yourself.

This library parses the services file directly and returns typed, immutable
`ServiceEntry` objects. The trade-off is that it owns the file format: it has to
decide what a malformed line means, and it has to pick a file to read. It reads
the first existing path from `/etc/services`, `/etc/networks/services`,
`/usr/etc/services`, `/usr/local/etc/services`, unless the
`PY_SERVICE_NAME_PORT_FILE` environment variable names a specific file. That
variable exists so tests and fixtures can point at a known file without
monkeypatching module internals.

## The awkward edge

A service name is not unique on its own. `ssh` is usually both 22/tcp and
22/udp, and `domain` is both 53/tcp and 53/udp. `lookup_by_name("ssh")` with no
protocol therefore raises `UnknownServiceError` rather than guessing; pass
`protocol="tcp"` or `protocol="udp"` to choose. `lookup_by_port` always takes a
protocol and defaults to `"tcp"`, because a port number without one is not a
key. Name matching is case-sensitive, matching `getservbyname`.

## API

- `ServiceEntry` — frozen dataclass with `name`, `port`, `protocol`, `aliases`.
- `list_services()` — every entry, in file order.
- `lookup_all_by_name(name)` — every entry matching a name or alias; `[]` if none.
- `lookup_by_name(name, protocol=None)` — one entry, or `UnknownServiceError`.
- `lookup_by_port(port, protocol="tcp")` — one entry, or `UnknownPortError`.
- `ServiceNamePortError` — base class for `UnknownServiceError` and
  `UnknownPortError`.

A malformed data line raises `ValueError` rather than being skipped, and a
services file that cannot be found on any candidate path raises `OSError`.
Both are deliberate: silently shrinking the database turns a configuration
problem into a confusing "unknown service" error later.
