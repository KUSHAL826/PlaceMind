"""SSRF and unsafe URL validation helpers."""

from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urlparse

_SAFE_HOST_RE = re.compile(r"^[a-zA-Z0-9.-]+(:\d{1,5})?$")
_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata",
}


class UnsafeURLError(ValueError):
    """Raised when a URL fails scheme, hostname, or SSRF validation."""


def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_external_url(
    raw_url: str | None,
    *,
    field_name: str = "URL",
    allow_empty: bool = True,
    resolve_dns: bool = False,
) -> str:
    """Validate that a user-supplied external URL is HTTP(S) and not an SSRF/internal target."""
    cleaned = str(raw_url or "").strip()
    if not cleaned:
        if allow_empty:
            return ""
        raise UnsafeURLError(f"{field_name} is required.")

    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"}:
        raise UnsafeURLError(f"{field_name} must use http:// or https://.")
    if parsed.username or parsed.password:
        raise UnsafeURLError(f"{field_name} must not contain embedded credentials.")

    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise UnsafeURLError(f"{field_name} must include a valid hostname.")
    if host in _BLOCKED_HOSTNAMES or host.endswith(".local") or host.endswith(".internal"):
        raise UnsafeURLError(f"{field_name} cannot target internal or localhost hosts.")

    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if _is_disallowed_ip(ip_obj):
            raise UnsafeURLError(
                f"{field_name} cannot target private, loopback, or metadata IP addresses."
            )
    elif resolve_dns:
        try:
            infos = socket.getaddrinfo(host, None)
            for info in infos:
                resolved_ip = ipaddress.ip_address(info[4][0])
                if _is_disallowed_ip(resolved_ip):
                    raise UnsafeURLError(
                        f"{field_name} resolves to a disallowed private/internal IP."
                    )
        except socket.gaierror:
            pass

    return cleaned


def sanitize_request_base_url(raw_host_url: str) -> str:
    """Validate Flask request.host_url against Host-header injection."""
    parsed = urlparse(str(raw_host_url or "").strip())
    scheme = (parsed.scheme or "").lower()
    netloc = (parsed.netloc or "").strip()
    if scheme in {"http", "https"} and netloc and _SAFE_HOST_RE.match(netloc):
        return f"{scheme}://{netloc}"
    return ""
