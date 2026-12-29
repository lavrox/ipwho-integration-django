"""A real Django app, with a stand-in for the API. No key, no network."""

import asyncio
import json
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from unittest import mock

import django
from django.conf import settings

if not settings.configured:
    settings.configure(
        ALLOWED_HOSTS=["testserver"],
        ROOT_URLCONF="tests.urls",
        MIDDLEWARE=["ipwho_django.middleware.IPWhoMiddleware"],
        SECRET_KEY="test",
    )
    django.setup()

from asgiref.testing import ApplicationCommunicator
from django.core.asgi import get_asgi_application
from django.core.exceptions import ImproperlyConfigured
from django.test import AsyncClient, Client, override_settings

from ipwho_django import allow_countries, block_countries

from .fake import FakeApi, reply

REFUSALS = {"invalid_api_key": 401, "missing_entitlement": 403, "rate_limit_exceeded": 429}


@contextmanager
def site(api=None, **config):
    """A fresh app (and cache) behind one trusted proxy. Yields (api, get)."""
    api = api or FakeApi()
    config = {
        "API_KEY": "test-key",
        "TRANSPORT": api,
        "ON_ERROR": lambda error: None,
        "TRUSTED_PROXIES": 1,
        **config,
    }
    with override_settings(IPWHO=config):
        client = Client()

        def get(ip=None, path="/"):
            return client.get(path, headers={"X-Forwarded-For": ip} if ip else {})

        yield api, get


def body(response):
    return json.loads(response.content)


class LookupTest(unittest.TestCase):
    def test_sets_country_currency_time_zone_and_vpn_tor_flags(self):
        with site() as (api, get):
            info = body(get("91.0.0.1"))
        expected = {
            "ip": "91.0.0.1", "country_code": "DE", "country": "Germany", "is_eu": True,
            "currency": "EUR", "timezone": "Europe/Berlin", "is_vpn": False, "is_tor": False,
            "error": None,
        }
        self.assertEqual({key: info[key] for key in expected}, expected)
        self.assertEqual(info["data"]["geoLocation"]["postal_Code"], "40211")  # the API's own key names
        self.assertNotIn("current_time", info["data"]["timezone"])

    def test_no_known_country_gives_none_not_in_the_eu(self):
        # The shape returned for 2606:4700:4700::1111 on 29 December 2026.
        data = {"currency": None, "geoLocation": {"countryCode": None, "country": None, "is_in_eu": True}}
        with site(FakeApi(lambda n: reply(200, {"success": True, "data": data}))) as (api, get):
            info = body(get("2606:4700:4700::1111"))
        for field in ("country_code", "is_eu", "currency", "timezone", "is_vpn", "error"):
            self.assertIsNone(info[field], field)

    def test_sends_the_key_in_a_header_only(self):
        with site() as (api, get):
            get("91.0.0.1")
        url, headers, timeout = api.calls[0]
        self.assertEqual(url, "https://api.ipwho.org/ip/91.0.0.1?get=geoLocation,timezone,currency,security")
        self.assertEqual(headers["X-API-Key"], "test-key")
        self.assertEqual(headers["User-Agent"], "ipwho-django/0.1.0")
        self.assertEqual(timeout, 1.5)

    def test_key_can_come_from_the_environment(self):
        with mock.patch.dict(os.environ, {"IPWHO_API_KEY": "from-env"}):
            with site(API_KEY=None) as (api, get):
                get("91.0.0.1")
        self.assertEqual(api.calls[0][1]["X-API-Key"], "from-env")

    def test_one_lookup_for_repeat_and_simultaneous_requests(self):
        def slow(n):
            time.sleep(0.05)
            return reply(200)

        with site(FakeApi(slow)) as (api, get):
            get()  # loads the middleware before the threads start
            with ThreadPoolExecutor(3) as pool:
                list(pool.map(get, ["91.0.0.1"] * 3))
            get("91.0.0.1")
        self.assertEqual(len(api.calls), 1)

    def test_looks_an_address_up_again_when_the_cache_time_is_over(self):
        with site(CACHE_TTL=0.001) as (api, get):
            get("91.0.0.1")
            time.sleep(0.01)
            get("91.0.0.1")
        self.assertEqual(len(api.calls), 2)

    def test_keeps_at_most_max_entries_addresses(self):
        with site(MAX_ENTRIES=1) as (api, get):
            for ip in ("91.0.0.1", "91.0.0.2", "91.0.0.1"):
                get(ip)
        self.assertEqual(len(api.calls), 3)

    def test_private_local_and_reserved_addresses_are_not_sent(self):
        with site() as (api, get):
            for ip in (None, "10.0.0.1", "192.168.1.5", "::1", "fd00::1", "::ffff:127.0.0.1", "garbage",
                       "192.0.2.1", "198.51.100.7", "203.0.113.9", "2001:db8::1", "64:ff9b::5b00:1"):
                self.assertEqual(body(get(ip))["error"], "no_public_ip", ip)
        self.assertEqual(api.calls, [])

    def test_cleans_ports_and_mapped_forms_and_handles_ipv6(self):
        with site() as (api, get):
            self.assertEqual(body(get("91.0.0.1:5555"))["ip"], "91.0.0.1")
            self.assertEqual(body(get("::ffff:91.0.0.2"))["ip"], "91.0.0.2")
            self.assertEqual(body(get("[2a02:8100::1]:443"))["ip"], "2a02:8100::1")

    def test_ipv6_addresses_in_one_64_share_a_lookup_each_keeping_its_own_ip(self):
        with site() as (api, get):
            self.assertEqual(body(get("2a02:8100:1:2::1"))["ip"], "2a02:8100:1:2::1")
            second = body(get("2a02:8100:0001:0002:ffff:ffff:ffff:ffff"))
            self.assertEqual(second["ip"], "2a02:8100:0001:0002:ffff:ffff:ffff:ffff")
            self.assertEqual(second["country_code"], "DE")
            self.assertEqual(len(api.calls), 1)
            get("2a02:8100:1:3::1")
            get("2a02:8100::1")
        self.assertEqual(len(api.calls), 3)

    def test_skip_makes_no_lookup(self):
        with site(SKIP=lambda request: request.path == "/health") as (api, get):
            self.assertEqual(body(get("91.0.0.1", "/health"))["error"], "skipped")
        self.assertEqual(api.calls, [])

    def test_get_ip_and_skip_can_be_dotted_paths(self):
        with site(GET_IP="tests.test_django.fixed_ip") as (api, get):
            self.assertEqual(body(get())["ip"], "91.0.0.9")


def fixed_ip(request):
    return "91.0.0.9"


class ProxyTest(unittest.TestCase):
    def test_a_visitor_cannot_pick_their_address_past_the_trusted_proxy(self):
        with site() as (api, get):
            self.assertEqual(body(get("8.8.4.4, 91.0.0.1"))["ip"], "91.0.0.1")
            self.assertEqual(body(get("8.8.4.4,, 91.0.0.2"))["ip"], "91.0.0.2")

    def test_two_proxies(self):
        with site(TRUSTED_PROXIES=2) as (api, get):
            self.assertEqual(body(get("8.8.4.4, 91.0.0.1, 10.0.0.2"))["ip"], "91.0.0.1")
            # Fewer entries than proxies: the header is not used at all.
            self.assertEqual(body(get("8.8.4.4"))["error"], "no_public_ip")

    def test_the_header_is_ignored_by_default(self):
        with site(TRUSTED_PROXIES=0) as (api, get):
            self.assertEqual(body(get("91.0.0.1"))["error"], "no_public_ip")  # REMOTE_ADDR is 127.0.0.1
        self.assertEqual(api.calls, [])

    def test_all_header_lines_are_counted(self):
        async def ask():
            scope = {
                "type": "http", "method": "GET", "path": "/", "query_string": b"",
                "headers": [(b"host", b"testserver"), (b"x-forwarded-for", b"8.8.4.4"),
                            (b"x-forwarded-for", b"91.0.0.1")],
                "client": ["10.0.0.9", 1], "server": ["testserver", 80],
            }
            app = ApplicationCommunicator(get_asgi_application(), scope)
            await app.send_input({"type": "http.request", "body": b""})
            await app.receive_output(5)
            content = (await app.receive_output(5))["body"]
            await app.send_input({"type": "http.disconnect"})
            await app.wait(5)
            return json.loads(content)

        with site():
            self.assertEqual(asyncio.run(ask())["ip"], "91.0.0.1")

    def test_warns_once_when_a_forwarded_request_has_no_public_address(self):
        seen = []
        with site(ON_ERROR=seen.append) as (api, get):
            get()
            self.assertEqual(seen, [])  # local development: nothing forwarded, nothing to say
            get("10.0.0.1")
            get("10.0.0.2")
        self.assertEqual(len(seen), 1)
        self.assertIn("TRUSTED_PROXIES", str(seen[0]))


class FailureTest(unittest.TestCase):
    def test_failures_never_fail_the_request_and_say_why(self):
        def raise_oserror(n):
            raise ConnectionRefusedError("refused")

        cases = [
            ("not_found", lambda n: reply(404, {"success": False, "message": "Reserved range/Invalid IP address"})),
            ("http_404", lambda n: reply(404, b"<html>not found</html>")),
            ("invalid_api_key", lambda n: reply(401, {"error": "invalid_api_key"})),
            ("missing_entitlement", lambda n: reply(403, {"error": "missing_entitlement"})),
            ("rate_limit_exceeded", lambda n: reply(429, {"error": "rate_limit_exceeded"})),
            ("runtime_unavailable", lambda n: reply(503, {"error": "runtime_unavailable"})),
            ("http_500", lambda n: reply(500, {"success": False, "message": "lookup error"})),
            ("http_302", lambda n: reply(302, b"")),
            ("bad_response", lambda n: reply(200, b"<html>")),
            ("bad_response", lambda n: reply(200, b"[1]")),
            ("network_error", raise_oserror),
        ]
        for code, answer in cases:
            with self.subTest(code=code), site(FakeApi(answer)) as (api, get):
                response = get("91.0.0.1")
                self.assertEqual(response.status_code, 200)
                info = body(response)
                self.assertEqual(info["error"], code)
                self.assertIsNone(info["country_code"])
                self.assertIsNone(info["data"])

    def test_a_404_that_is_not_from_the_api_is_reported(self):
        seen = []
        api = FakeApi(lambda n: reply(404, b"<html>not found</html>"))
        with site(api, ON_ERROR=lambda error: seen.append(error.code)) as (api, get):
            get("91.0.0.1")
        self.assertEqual(seen, ["http_404"])

    def test_a_slow_api_is_given_up_on_after_timeout(self):
        def slow(n):
            time.sleep(1)
            return reply(200)

        with site(FakeApi(slow), TIMEOUT=0.02) as (api, get):
            started = time.monotonic()
            self.assertEqual(body(get("91.0.0.1"))["error"], "timeout")
            self.assertLess(time.monotonic() - started, 0.5)

    def test_after_a_refusal_it_stops_calling_for_a_while(self):
        for code, status in REFUSALS.items():
            with self.subTest(status=status), site(FakeApi(lambda n: reply(status, {"error": code}))) as (api, get):
                get("91.0.0.1")
                self.assertEqual(body(get("91.0.0.2"))["error"], code)
                self.assertEqual(len(api.calls), 1)

    def test_after_a_burst_limit_it_calls_again_about_a_second_later(self):
        api = FakeApi(lambda n: reply(429, {"error": "burst_limit_exceeded"}) if n == 1 else reply(200))
        with site(api) as (api, get):
            get("91.0.0.1")
            time.sleep(1.1)
            self.assertEqual(body(get("91.0.0.1"))["country_code"], "DE")

    def test_a_known_country_is_kept_when_a_later_lookup_fails_or_is_refused(self):
        for status in (500, 429):
            api = FakeApi(lambda n: reply(200) if n == 1 else reply(status, {"error": "rate_limit_exceeded"}))
            with self.subTest(status=status), site(api, CACHE_TTL=0.001) as (api, get):
                for _ in range(3):
                    self.assertEqual(get("91.0.0.1", "/blocked").status_code, 403)
                    time.sleep(0.01)

    def test_errors_and_logs_never_contain_the_key(self):
        def leak(n):
            raise ValueError("bad header: secret-key-123")

        with self.assertLogs("ipwho_django", "WARNING") as logs:
            with site(FakeApi(leak), API_KEY="secret-key-123", ON_ERROR=None) as (api, get):
                get("91.0.0.1")
            echo = FakeApi(lambda n: reply(401, {"error": "bad key secret-key-123"}))
            with site(echo, API_KEY="secret-key-123", ON_ERROR=None) as (api, get):
                get("91.0.0.1")
        self.assertEqual(len(logs.output), 2)
        self.assertNotIn("secret-key-123", "".join(logs.output))

    def test_a_throwing_on_error_does_not_fail_the_request(self):
        def broken(error):
            raise RuntimeError("logger down")

        with site(FakeApi(lambda n: reply(500, {})), ON_ERROR=broken) as (api, get):
            self.assertEqual(get("91.0.0.1").status_code, 200)


class CountryRuleTest(unittest.TestCase):
    def test_block_countries_refuses_a_listed_country_and_lets_others_through(self):
        with site() as (api, get):
            blocked = get("91.0.0.1", "/blocked")
            self.assertEqual(blocked.status_code, 403)
            self.assertEqual(blocked["Cache-Control"], "private, no-store")
            self.assertEqual(get("91.0.0.1", "/legal").status_code, 451)
            self.assertEqual(get("91.0.0.1", "/other").status_code, 200)
            custom = get("91.0.0.1", "/custom")
            self.assertEqual((custom.status_code, custom["Location"]), (302, "/sorry"))
            self.assertEqual(custom["Cache-Control"], "private, no-store")
            self.assertEqual(get("91.0.0.1", "/class").status_code, 403)
            self.assertEqual(get("91.0.0.1", "/class-async").status_code, 403)

    def test_allow_countries_lets_through_only_the_listed_countries(self):
        with site() as (api, get):
            self.assertEqual(get("91.0.0.1", "/eu").status_code, 200)
            self.assertEqual(get("91.0.0.1", "/au").status_code, 403)

    def test_an_unknown_country_is_let_through_unless_unknown_is_block(self):
        with site(FakeApi(lambda n: reply(500, {}))) as (api, get):
            self.assertEqual(get("91.0.0.1", "/lenient").status_code, 200)
            self.assertEqual(get("91.0.0.1", "/strict").status_code, 403)

    def test_async_views(self):
        async def ask():
            client = AsyncClient()
            headers = {"X-Forwarded-For": "91.0.0.1"}
            return [(await client.get(path, headers=headers)).status_code
                    for path in ("/async", "/async-blocked", "/async-au", "/async-other", "/class-async")]

        with site():
            self.assertEqual(asyncio.run(ask()), [200, 403, 403, 200, 403])

    def test_method_decorator_on_an_async_dispatch_fails_closed(self):
        async def ask():
            await AsyncClient().get("/class-async-dispatch", headers={"X-Forwarded-For": "91.0.0.1"})

        with site():
            with self.assertRaisesRegex(TypeError, "await"):  # a 500, as the README says
                asyncio.run(ask())

    def test_a_host_header_cannot_get_a_blocked_visitor_skipped(self):
        with site(SKIP=lambda request: request.path == "/favicon.ico"):
            response = Client().get("/blocked", headers={"X-Forwarded-For": "91.0.0.1", "Host": "x/favicon.ico?"})
            self.assertEqual(response.status_code, 403)

    def test_app_wide_rules_from_settings(self):
        with site(BLOCK_COUNTRIES=["de"]) as (api, get):
            response = get("91.0.0.1")
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response["Cache-Control"], "private, no-store")
        with site(ALLOW_COUNTRIES=["DE"]) as (api, get):
            self.assertEqual(get("91.0.0.1").status_code, 200)
            self.assertEqual(get().status_code, 200)  # unknown is let through
        with site(ALLOW_COUNTRIES=["AU"], BLOCK_STATUS=451) as (api, get):
            self.assertEqual(get("91.0.0.1").status_code, 451)
        with site(ALLOW_COUNTRIES=["DE"], UNKNOWN="block") as (api, get):
            self.assertEqual(get().status_code, 403)

    def test_a_country_rule_without_the_middleware_is_an_error_not_a_silent_pass(self):
        with override_settings(MIDDLEWARE=[]):
            for path in ("/blocked", "/au"):
                with self.assertRaisesRegex(ImproperlyConfigured, "IPWhoMiddleware"):
                    Client().get(path)


class SetupTest(unittest.TestCase):
    def assert_setup_fails(self, message, **config):
        with site(**config) as (api, get):
            with self.assertRaisesRegex(ImproperlyConfigured, message):
                get("91.0.0.1")

    def test_missing_key(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("IPWHO_API_KEY", None)
            self.assert_setup_fails("IPWHO_API_KEY", API_KEY=None)
        self.assert_setup_fails("IPWHO_API_KEY", API_KEY="  ")

    def test_settings_of_the_wrong_type_or_range(self):
        for name, value in (
            ("TIMEOUT", "1.5"), ("TIMEOUT", 0), ("TIMEOUT", 1500), ("TIMEOUT", float("nan")),
            ("CACHE_TTL", "50"), ("CACHE_TTL", -1), ("MAX_ENTRIES", 0), ("MAX_ENTRIES", 1.5),
            ("TRUSTED_PROXIES", True), ("TRUSTED_PROXIES", -1), ("TRUSTED_PROXIES", "1"),
            ("GET_IP", 5), ("SKIP", True), ("API_KEY", 5),
        ):
            with self.subTest(name=name, value=value):
                self.assert_setup_fails("(?i)ipwho", **{name: value})

    def test_async_functions_are_refused_not_silently_truthy(self):
        async def never(*args):
            return False

        for name in ("GET_IP", "SKIP", "ON_ERROR", "ON_BLOCK", "TRANSPORT"):
            with self.subTest(name=name):
                self.assert_setup_fails("plain function", **{name: never})
        with self.assertRaisesRegex(TypeError, "plain function"):
            block_countries(["DE"], on_block=never)

    def test_a_misspelt_setting(self):
        self.assert_setup_fails("TRUSTED_PROXY", TRUSTED_PROXY=1)

    def test_bad_app_wide_rules(self):
        for name, value, message in (
            ("BLOCK_COUNTRIES", "DE", "list"), ("BLOCK_COUNTRIES", ["UK"], "GB"),
            ("ALLOW_COUNTRIES", [], "empty"), ("ALLOW_COUNTRIES", [""], "empty"),
            ("UNKNOWN", "deny", "unknown"), ("BLOCK_STATUS", 200, "status"),
        ):
            with self.subTest(name=name, value=value):
                self.assert_setup_fails(message, **{name: value})

    def test_bad_decorator_arguments(self):
        for call, message in (
            (lambda: block_countries("DE"), "list"),
            (lambda: block_countries(["Germany"]), "two-letter"),
            (lambda: block_countries(["ß"]), "two-letter"),
            (lambda: block_countries(["UK"]), "GB"),
            (lambda: block_countries(["eu"]), "not a country"),
            (lambda: allow_countries([]), "empty"),
            (lambda: block_countries(["DE"], unknown="deny"), "unknown"),
            (lambda: block_countries(["DE"], status="403"), "status"),
            (lambda: block_countries(["DE"], on_block="x"), "on_block"),
        ):
            with self.assertRaisesRegex((TypeError, ValueError), message):
                call()
        block_countries("".split(","))  # an empty setting from the environment blocks nothing
