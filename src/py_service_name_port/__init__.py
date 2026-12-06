"""Resolve IANA service names to canonical port numbers and protocols.

This package reads the platform's built-in services database (the same file
``getservbyname`` consults) and exposes a small, typed API for looking up
service entries by name and by port.
"""

from .core import (
    ServiceEntry,
    ServiceNamePortError,
    UnknownServiceError,
    UnknownPortError,
    list_services,
    lookup_by_name,
    lookup_by_port,
    lookup_all_by_name,
)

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
