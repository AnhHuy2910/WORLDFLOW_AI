"""Pure validation helpers for PostgreSQL test database targets.

This module deliberately does not import application settings or read dotenv
files. Callers must supply the process environment explicitly.
"""

import ipaddress
import re
import socket

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


def _parsed_postgres_url(url, label):
    try:
        parsed = make_url(url)
    except (ArgumentError, TypeError, ValueError):
        raise ValueError(f"{label} is not a valid SQLAlchemy URL") from None
    if parsed.drivername != "postgresql+psycopg":
        raise ValueError(f"{label} must use PostgreSQL with psycopg")
    if not parsed.database:
        raise ValueError(f"{label} must identify a database name")
    return parsed


def _normalized_host_addresses(host, label):
    """Resolve aliases without opening a database connection; fail closed."""
    if not host:
        raise ValueError(f"{label} must identify a hostname")
    hostname = host.strip().lower().rstrip(".")
    if hostname in {"localhost", "localhost.localdomain"}:
        return frozenset({"127.0.0.1", "::1"})

    try:
        address = ipaddress.ip_address(hostname.split("%", 1)[0])
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        return frozenset({address.compressed})
    except ValueError:
        pass

    try:
        results = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except OSError:
        raise ValueError(f"Could not resolve {label} hostname") from None
    addresses = set()
    for result in results:
        raw_address = result[4][0].split("%", 1)[0]
        try:
            address = ipaddress.ip_address(raw_address)
        except ValueError:
            raise ValueError(f"Could not normalize {label} hostname") from None
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        addresses.add(address.compressed)
    if not addresses:
        raise ValueError(f"Could not resolve {label} hostname")
    return frozenset(addresses)


def validate_test_database_urls(test_url, source_url):
    """Validate both PostgreSQL targets before any engine or connection exists."""
    test = _parsed_postgres_url(test_url, "TEST_DATABASE_URL")
    source = _parsed_postgres_url(source_url, "DATABASE_URL")
    database_name = test.database.strip().lower()
    markers = set(re.split(r"[^a-z0-9]+", database_name))
    if database_name == "wordflow" or not markers.intersection({"test", "testing", "e2e", "ci"}):
        raise ValueError("TEST_DATABASE_URL database name must explicitly identify an isolated test database")

    test_hosts = _normalized_host_addresses(test.host, "TEST_DATABASE_URL")
    source_hosts = _normalized_host_addresses(source.host, "DATABASE_URL")
    test_port = test.port or 5432
    source_port = source.port or 5432
    if (test.database.lower() == source.database.lower()
            and test_port == source_port
            and test_hosts.intersection(source_hosts)):
        raise ValueError("TEST_DATABASE_URL and DATABASE_URL identify the same or an ambiguous database")
    return test


def validate_test_database_environment(environ):
    """Validate only explicit environment values; never consult application settings."""
    test_url = environ.get("TEST_DATABASE_URL")
    source_url = environ.get("DATABASE_URL")
    if not test_url or not source_url:
        raise ValueError("Both TEST_DATABASE_URL and DATABASE_URL must be explicitly set")
    return validate_test_database_urls(test_url, source_url)
