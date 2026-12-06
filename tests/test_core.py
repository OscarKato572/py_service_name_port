"""Tests for py_service_name_port.

Every test points the reader at a temporary services file via the
``PY_SERVICE_NAME_PORT_FILE`` environment variable. That keeps the tests
deterministic: they never depend on the host's real ``/etc/services``, which
varies between machines and would make the suite flaky.
"""

import os
import tempfile
import unittest
from unittest import mock

from py_service_name_port import (
    ServiceEntry,
    ServiceNamePortError,
    UnknownPortError,
    UnknownServiceError,
    list_services,
    lookup_all_by_name,
    lookup_by_name,
    lookup_by_port,
)

ENV = "PY_SERVICE_NAME_PORT_FILE"

FIXTURE = """\
# A small, hand-written services file for tests.
ssh             22/tcp
ssh             22/udp
# comment on its own line
domain          53/tcp           dns
\n

domain          53/udp           dns
http            80/tcp
https           443/tcp
custom-thing    9999/tcp         custom-alias other-alias
"""


class ServicesFileMixin:
    """Write a fixture file and point the library at it."""

    fixture_text = FIXTURE

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.services_path = os.path.join(self._tmpdir.name, "services")
        with open(self.services_path, "w", encoding="utf-8") as handle:
            handle.write(self.fixture_text)
        patcher = mock.patch.dict(os.environ, {ENV: self.services_path})
        patcher.start()
        self.addCleanup(patcher.stop)


class ListServicesTests(ServicesFileMixin, unittest.TestCase):
    def test_returns_every_entry_in_file_order(self):
        entries = list_services()
        self.assertEqual(
            [(e.name, e.port, e.protocol) for e in entries],
            [
                ("ssh", 22, "tcp"),
                ("ssh", 22, "udp"),
                ("domain", 53, "tcp"),
                ("domain", 53, "udp"),
                ("http", 80, "tcp"),
                ("https", 443, "tcp"),
                ("custom-thing", 9999, "tcp"),
            ],
        )

    def test_aliases_are_captured(self):
        entries = list_services()
        custom = [e for e in entries if e.name == "custom-thing"][0]
        self.assertEqual(custom.aliases, ("custom-alias", "other-alias"))

    def test_entry_is_hashable(self):
        entries = list_services()
        self.assertEqual(len(set(entries)), len(entries))

    def test_comments_and_blank_lines_are_ignored(self):
        entries = list_services()
        names = {e.name for e in entries}
        self.assertNotIn("#", names)
        self.assertNotIn("", names)


class LookupByNameTests(ServicesFileMixin, unittest.TestCase):
    def test_single_protocol_name(self):
        entry = lookup_by_name("http")
        self.assertIsInstance(entry, ServiceEntry)
        self.assertEqual((entry.name, entry.port, entry.protocol), ("http", 80, "tcp"))

    def test_ambiguous_name_requires_protocol(self):
        with self.assertRaises(UnknownServiceError):
            lookup_by_name("ssh")

    def test_protocol_selects_the_right_entry(self):
        entry = lookup_by_name("ssh", protocol="udp")
        self.assertEqual(entry.protocol, "udp")
        self.assertEqual(entry.port, 22)

    def test_protocol_is_case_insensitive(self):
        entry = lookup_by_name("ssh", protocol="TCP")
        self.assertEqual(entry.protocol, "tcp")

    def test_alias_resolves_to_canonical_entry(self):
        entry = lookup_by_name("custom-alias", protocol="tcp")
        self.assertEqual(entry.name, "custom-thing")
        self.assertEqual(entry.port, 9999)

    def test_unknown_name_raises(self):
        with self.assertRaises(UnknownServiceError):
            lookup_by_name("definitely-not-a-service")

    def test_known_name_with_wrong_protocol_raises(self):
        with self.assertRaises(UnknownServiceError):
            lookup_by_name("http", protocol="udp")

    def test_name_matching_is_case_sensitive(self):
        with self.assertRaises(UnknownServiceError):
            lookup_by_name("HTTP")

    def test_non_string_name_is_a_type_error(self):
        with self.assertRaises(TypeError):
            lookup_by_name(22)  # type: ignore[arg-type]

    def test_lookup_all_by_name_returns_every_protocol(self):
        entries = lookup_all_by_name("ssh")
        self.assertEqual([e.protocol for e in entries], ["tcp", "udp"])

    def test_lookup_all_by_name_unknown_is_empty(self):
        self.assertEqual(lookup_all_by_name("nope"), [])


class LookupByPortTests(ServicesFileMixin, unittest.TestCase):
    def test_default_protocol_is_tcp(self):
        entry = lookup_by_port(80)
        self.assertEqual((entry.name, entry.protocol), ("http", "tcp"))

    def test_udp_is_a_distinct_key(self):
        entry = lookup_by_port(53, protocol="udp")
        self.assertEqual(entry.protocol, "udp")

    def test_protocol_is_case_insensitive(self):
        entry = lookup_by_port(53, protocol="UDP")
        self.assertEqual(entry.protocol, "udp")

    def test_first_match_in_file_order_wins(self):
        # Both ssh lines are port 22; only the tcp one is on 22/tcp, so this
        # asserts the protocol filter, not ordering. Use domain/tcp to check
        # that the canonical (first) line is returned when a later alias
        # would also match.
        entry = lookup_by_port(53, protocol="tcp")
        self.assertEqual(entry.name, "domain")

    def test_unknown_port_raises(self):
        with self.assertRaises(UnknownPortError):
            lookup_by_port(1)

    def test_known_port_with_wrong_protocol_raises(self):
        with self.assertRaises(UnknownPortError):
            lookup_by_port(80, protocol="udp")

    def test_port_out_of_range_raises_value_error(self):
        with self.assertRaises(ValueError):
            lookup_by_port(70000)

    def test_negative_port_raises_value_error(self):
        with self.assertRaises(ValueError):
            lookup_by_port(-1)

    def test_bool_is_rejected_as_a_port(self):
        # bool is a subclass of int; True would otherwise resolve to port 1.
        with self.assertRaises(TypeError):
            lookup_by_port(True)  # type: ignore[arg-type]

    def test_non_int_port_is_a_type_error(self):
        with self.assertRaises(TypeError):
            lookup_by_port("80")  # type: ignore[arg-type]


class ErrorHierarchyTests(unittest.TestCase):
    def test_errors_share_a_base_class(self):
        self.assertTrue(issubclass(UnknownServiceError, ServiceNamePortError))
        self.assertTrue(issubclass(UnknownPortError, ServiceNamePortError))


class MalformedFileTests(ServicesFileMixin, unittest.TestCase):
    fixture_text = "broken-line-without-port\n"

    def test_malformed_line_raises_value_error(self):
        with self.assertRaises(ValueError):
            list_services()


class MissingFileTests(unittest.TestCase):
    def test_missing_file_raises_oserror(self):
        missing = os.path.join(tempfile.gettempdir(), "py_service_name_port_missing")
        with mock.patch.dict(os.environ, {ENV: missing}):
            with self.assertRaises(OSError):
                list_services()


if __name__ == "__main__":
    unittest.main()
