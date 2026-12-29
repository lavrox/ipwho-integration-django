"""Sets `request.ipwho`. Add it to MIDDLEWARE and configure it with the IPWHO
setting; see the README for the keys."""

from typing import Any, Callable, Dict

from asgiref.sync import iscoroutinefunction
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpRequest
from django.http.response import HttpResponseBase
from django.utils.module_loading import import_string

from ._core import Client, CountryRule, IPWho, public_ip
from ._version import __version__
from .decorators import _refusal

_CLIENT_SETTINGS = {
    "API_KEY": "api_key",
    "TIMEOUT": "timeout",
    "CACHE_TTL": "cache_ttl",
    "MAX_ENTRIES": "max_entries",
    "ON_ERROR": "on_error",
    "TRANSPORT": "transport",
}
_OTHER_SETTINGS = {
    "TRUSTED_PROXIES",
    "GET_IP",
    "SKIP",
    "BLOCK_COUNTRIES",
    "ALLOW_COUNTRIES",
    "UNKNOWN",
    "BLOCK_STATUS",
    "ON_BLOCK",
}
_FUNCTIONS = ("ON_ERROR", "TRANSPORT", "GET_IP", "SKIP", "ON_BLOCK")


def _read_settings() -> Dict[str, Any]:
    config = getattr(settings, "IPWHO", {})
    if not isinstance(config, dict):
        raise ImproperlyConfigured("ipwho: the IPWHO setting must be a dictionary")
    unknown = set(config) - set(_CLIENT_SETTINGS) - _OTHER_SETTINGS
    if unknown:
        raise ImproperlyConfigured(f"ipwho: unknown keys in IPWHO: {', '.join(sorted(map(str, unknown)))}")
    config = dict(config)
    for name in _FUNCTIONS:
        value = config.get(name)
        if isinstance(value, str):  # a dotted path, as elsewhere in Django settings
            config[name] = value = import_string(value)
        # An async function would return a coroutine here, which reads as true:
        # an async SKIP would skip every request and let it past the country rules.
        if value is not None and (not callable(value) or iscoroutinefunction(value)):
            raise ImproperlyConfigured(f"ipwho: IPWHO['{name}'] must be a plain function or its dotted path")
    return config


class IPWhoMiddleware:
    """Looks up the visitor's IP address. It never fails the request: if there is
    no answer, the fields of `request.ipwho` are None and `error` says why."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponseBase]) -> None:
        self.get_response = get_response
        config = _read_settings()
        proxies = config.get("TRUSTED_PROXIES", 0)
        if isinstance(proxies, bool) or not isinstance(proxies, int) or proxies < 0:
            raise ImproperlyConfigured("ipwho: IPWHO['TRUSTED_PROXIES'] must be a whole number, 0 or more")
        self.trusted_proxies = proxies
        self.get_ip = config.get("GET_IP")
        self.skip = config.get("SKIP")
        self.on_block = config.get("ON_BLOCK")
        try:
            self.client = Client(
                user_agent=f"ipwho-django/{__version__}",
                **{argument: config[name] for name, argument in _CLIENT_SETTINGS.items() if name in config},
            )
            # App-wide country rules.
            unknown = config.get("UNKNOWN", "allow")
            status = config.get("BLOCK_STATUS", 403)
            CountryRule("IPWHO['UNKNOWN'/'BLOCK_STATUS']", [], allow=False, unknown=unknown, status=status)
            self.rules = [
                CountryRule(f"IPWHO['{name}']", config[name], allow=allow, unknown=unknown, status=status)
                for name, allow in (("BLOCK_COUNTRIES", False), ("ALLOW_COUNTRIES", True))
                if config.get(name) is not None
            ]
        except (TypeError, ValueError) as error:
            raise ImproperlyConfigured(str(error)) from None

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        info = self._resolve(request)
        setattr(request, "ipwho", info)
        for rule in self.rules:
            if rule.refuses(info):
                return _refusal(request, rule, self.on_block)
        return self.get_response(request)

    def _client_ip(self, request: HttpRequest) -> object:
        # Django has no setting for trusted proxies, so X-Forwarded-For is read
        # only when TRUSTED_PROXIES says how many of its entries, counted from
        # the right, were written by your own proxies.
        if self.trusted_proxies:
            forwarded = request.META.get("HTTP_X_FORWARDED_FOR")  # repeated headers arrive joined
            if forwarded:
                chain = forwarded.split(",")
                if len(chain) >= self.trusted_proxies:
                    return chain[-self.trusted_proxies].strip()
        return request.META.get("REMOTE_ADDR")

    def _resolve(self, request: HttpRequest) -> IPWho:
        if self.skip is not None and self.skip(request):
            return IPWho(error="skipped")
        ip = public_ip((self.get_ip or self._client_ip)(request))
        if ip is None:
            return self.client.no_public_ip(
                "HTTP_X_FORWARDED_FOR" in request.META, "Check IPWHO['TRUSTED_PROXIES'] or ['GET_IP']."
            )
        return self.client.lookup(ip)
