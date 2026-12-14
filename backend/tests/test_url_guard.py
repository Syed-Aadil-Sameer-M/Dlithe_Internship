import asyncio
import unittest
from collections.abc import Sequence

from app.services.url_guard import URLGuard, URLGuardError


class FakeResolver:
    def __init__(self, addresses: Sequence[str]) -> None:
        self.addresses = addresses
        self.calls: list[tuple[str, int]] = []

    async def __call__(self, hostname: str, port: int) -> Sequence[str]:
        self.calls.append((hostname, port))
        return self.addresses


class URLGuardTests(unittest.IsolatedAsyncioTestCase):
    async def test_normalizes_public_https_url(self) -> None:
        resolver = FakeResolver(["93.184.216.34"])
        guard = URLGuard(resolver=resolver)

        result = await guard.validate("HTTPS://ExAmPlE.COM:443/products?q=shirt#top")

        self.assertEqual(result.normalized_url, "https://example.com/products?q=shirt")
        self.assertEqual(result.hostname, "example.com")
        self.assertEqual(result.port, 443)
        self.assertEqual(resolver.calls, [("example.com", 443)])

    async def test_rejects_non_http_schemes_before_resolution(self) -> None:
        resolver = FakeResolver(["93.184.216.34"])
        guard = URLGuard(resolver=resolver)

        with self.assertRaises(URLGuardError) as context:
            await guard.validate("file:///C:/Windows/win.ini")

        self.assertEqual(context.exception.code, "unsupported_scheme")
        self.assertEqual(resolver.calls, [])

    async def test_rejects_userinfo_and_unsupported_ports(self) -> None:
        resolver = FakeResolver(["93.184.216.34"])
        guard = URLGuard(resolver=resolver)

        with self.assertRaises(URLGuardError) as userinfo:
            await guard.validate("https://user@example.com/")
        with self.assertRaises(URLGuardError) as port:
            await guard.validate("https://example.com:8443/")

        self.assertEqual(userinfo.exception.code, "userinfo_not_allowed")
        self.assertEqual(port.exception.code, "unsupported_port")
        self.assertEqual(resolver.calls, [])

    async def test_blocks_local_and_private_destinations(self) -> None:
        guard = URLGuard(resolver=FakeResolver(["10.2.3.4"]))

        with self.assertRaises(URLGuardError) as localhost:
            await guard.validate("http://localhost/")
        with self.assertRaises(URLGuardError) as private:
            await guard.validate("https://store.example/")

        self.assertEqual(localhost.exception.code, "disallowed_host")
        self.assertEqual(private.exception.code, "disallowed_address")

    async def test_blocks_mixed_public_and_private_dns_answers(self) -> None:
        guard = URLGuard(resolver=FakeResolver(["93.184.216.34", "192.168.1.10"]))

        with self.assertRaises(URLGuardError) as context:
            await guard.validate("https://store.example/")

        self.assertEqual(context.exception.code, "disallowed_address")

    async def test_rejects_ambiguous_numeric_hostnames(self) -> None:
        resolver = FakeResolver(["93.184.216.34"])
        guard = URLGuard(resolver=resolver)

        with self.assertRaises(URLGuardError) as context:
            await guard.validate("http://2130706433/")

        self.assertEqual(context.exception.code, "invalid_host")
        self.assertEqual(resolver.calls, [])

    async def test_redirect_target_must_be_validated_independently(self) -> None:
        public_guard = URLGuard(resolver=FakeResolver(["93.184.216.34"]))
        private_guard = URLGuard(resolver=FakeResolver(["127.0.0.1"]))

        await public_guard.validate("https://store.example/")
        with self.assertRaises(URLGuardError) as context:
            await private_guard.validate("http://redirect.example/")

        self.assertEqual(context.exception.code, "disallowed_address")

    async def test_dns_failure_is_explicitly_unavailable(self) -> None:
        async def fail_resolution(hostname: str, port: int) -> Sequence[str]:
            raise OSError("resolver detail")

        guard = URLGuard(resolver=fail_resolution)

        with self.assertRaises(URLGuardError) as context:
            await guard.validate("https://store.example/")

        self.assertEqual(context.exception.status, "unavailable")
        self.assertEqual(context.exception.message, "The destination hostname could not be resolved.")

    async def test_dns_timeout_is_explicitly_unavailable(self) -> None:
        async def wait_forever(hostname: str, port: int) -> Sequence[str]:
            await asyncio.Event().wait()
            return ()

        guard = URLGuard(resolver=wait_forever, dns_timeout_seconds=0.01)

        with self.assertRaises(URLGuardError) as context:
            await guard.validate("https://store.example/")

        self.assertEqual(context.exception.code, "dns_resolution_failed")
        self.assertEqual(context.exception.status, "unavailable")
