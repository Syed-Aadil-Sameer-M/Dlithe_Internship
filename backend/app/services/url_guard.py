import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Literal
from urllib.parse import SplitResult, urlsplit, urlunsplit

Resolver = Callable[[str, int], Awaitable[Sequence[str]]]
URLGuardStatus = Literal["blocked", "unavailable"]

_METADATA_HOSTS = {
    "metadata",
    "metadata.google.internal",
    "metadata.azure.internal",
    "instance-data.ec2.internal",
}
_AMBIGUOUS_NUMERIC_HOST = re.compile(
    r"(?i)(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+)){0,3}\Z"
)
_DOMAIN_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_ALLOWED_PORTS = {"http": 80, "https": 443}


class URLGuardError(ValueError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: URLGuardStatus = "blocked",
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass(frozen=True)
class ValidatedURL:
    normalized_url: str
    hostname: str
    port: int
    resolved_addresses: tuple[str, ...]


async def _resolve_hostname(hostname: str, port: int) -> Sequence[str]:
    records = await asyncio.to_thread(
        socket.getaddrinfo,
        hostname,
        port,
        type=socket.SOCK_STREAM,
    )
    return tuple(dict.fromkeys(record[4][0] for record in records))


class URLGuard:
    def __init__(
        self,
        resolver: Resolver = _resolve_hostname,
        *,
        dns_timeout_seconds: float = 5.0,
    ) -> None:
        if dns_timeout_seconds <= 0:
            raise ValueError("dns_timeout_seconds must be greater than zero.")
        self._resolver = resolver
        self._dns_timeout_seconds = dns_timeout_seconds

    async def validate(self, value: str) -> ValidatedURL:
        parsed = self._parse(value)
        scheme = parsed.scheme.lower()
        hostname = self._normalize_hostname(parsed.hostname or "")
        port = self._port(parsed, scheme)

        if hostname == "localhost" or hostname.endswith(".localhost"):
            raise URLGuardError("disallowed_host", "Localhost destinations are not allowed.")
        if hostname in _METADATA_HOSTS:
            raise URLGuardError("disallowed_host", "Metadata destinations are not allowed.")

        try:
            literal_address = ipaddress.ip_address(hostname)
        except ValueError:
            literal_address = None

        if literal_address is not None:
            addresses = (str(literal_address),)
        else:
            try:
                answers = await asyncio.wait_for(
                    self._resolver(hostname, port),
                    timeout=self._dns_timeout_seconds,
                )
                addresses = tuple(dict.fromkeys(answers))
            except (OSError, TimeoutError) as error:
                raise URLGuardError(
                    "dns_resolution_failed",
                    "The destination hostname could not be resolved.",
                    status="unavailable",
                ) from error

        if not addresses:
            raise URLGuardError(
                "dns_resolution_failed",
                "The destination hostname returned no addresses.",
                status="unavailable",
            )

        for address in addresses:
            try:
                parsed_address = ipaddress.ip_address(address)
            except ValueError as error:
                raise URLGuardError(
                    "invalid_dns_answer",
                    "The destination hostname returned an invalid address.",
                ) from error
            if not parsed_address.is_global:
                raise URLGuardError(
                    "disallowed_address",
                    "The destination resolves to a non-public network address.",
                )

        normalized_url = self._normalized_url(parsed, hostname, port)
        return ValidatedURL(
            normalized_url=normalized_url,
            hostname=hostname,
            port=port,
            resolved_addresses=addresses,
        )

    @staticmethod
    def _parse(value: str) -> SplitResult:
        if not value or len(value) > 2048:
            raise URLGuardError("invalid_url", "A URL between 1 and 2048 characters is required.")
        if any(
            character.isspace() or ord(character) < 32 or 127 <= ord(character) <= 159
            for character in value
        ):
            raise URLGuardError("invalid_url", "Whitespace and control characters are not allowed.")
        if "\\" in value:
            raise URLGuardError("invalid_url", "Backslashes are not allowed in URLs.")

        try:
            parsed = urlsplit(value)
            hostname = parsed.hostname
        except ValueError as error:
            raise URLGuardError("invalid_url", "The URL is malformed.") from error

        if parsed.scheme.lower() not in _ALLOWED_PORTS:
            raise URLGuardError("unsupported_scheme", "Only HTTP and HTTPS URLs are allowed.")
        if not parsed.netloc or not hostname:
            raise URLGuardError("invalid_url", "The URL must include a hostname.")
        if "@" in parsed.netloc:
            raise URLGuardError("userinfo_not_allowed", "Credentials in URLs are not allowed.")
        if parsed.netloc.endswith(":"):
            raise URLGuardError("unsupported_port", "The destination port is not supported.")
        return parsed

    @staticmethod
    def _normalize_hostname(hostname: str) -> str:
        if "%" in hostname:
            raise URLGuardError("invalid_host", "Scoped IP addresses are not allowed.")

        try:
            return str(ipaddress.ip_address(hostname))
        except ValueError:
            pass

        if _AMBIGUOUS_NUMERIC_HOST.fullmatch(hostname):
            raise URLGuardError("invalid_host", "Ambiguous numeric hostnames are not allowed.")

        try:
            ascii_hostname = hostname.encode("idna").decode("ascii").lower().rstrip(".")
        except (UnicodeError, ValueError) as error:
            raise URLGuardError("invalid_host", "The hostname is invalid.") from error

        labels = ascii_hostname.split(".")
        if (
            not ascii_hostname
            or len(ascii_hostname) > 253
            or any(not _DOMAIN_LABEL.fullmatch(label) for label in labels)
        ):
            raise URLGuardError("invalid_host", "The hostname is invalid.")
        return ascii_hostname

    @staticmethod
    def _port(parsed: SplitResult, scheme: str) -> int:
        try:
            port = parsed.port
        except ValueError as error:
            raise URLGuardError("unsupported_port", "The destination port is invalid.") from error

        expected_port = _ALLOWED_PORTS[scheme]
        if port is not None and port != expected_port:
            raise URLGuardError(
                "unsupported_port",
                f"Only port {expected_port} is supported for {scheme.upper()}.",
            )
        return expected_port

    @staticmethod
    def _normalized_url(parsed: SplitResult, hostname: str, port: int) -> str:
        try:
            ip_address = ipaddress.ip_address(hostname)
        except ValueError:
            host_for_netloc = hostname
        else:
            host_for_netloc = f"[{hostname}]" if ip_address.version == 6 else hostname

        netloc = host_for_netloc
        if port != _ALLOWED_PORTS[parsed.scheme.lower()]:
            netloc = f"{netloc}:{port}"

        return urlunsplit(
            (
                parsed.scheme.lower(),
                netloc,
                parsed.path or "/",
                parsed.query,
                "",
            )
        )
