"""Type-checked with mypy --strict against the installed wheel, never run. Each
"type: ignore" must be needed: if the annotations were missing, mypy would
report it as unused and fail."""

from django.http import HttpRequest, HttpResponse

from ipwho_django import IPWho, IPWhoSettings, allow_countries, block_countries

IPWHO: IPWhoSettings = {"TRUSTED_PROXIES": 1, "BLOCK_COUNTRIES": ["AQ"]}
WRONG: IPWhoSettings = {"TRUSTED_PROXIES": "1"}  # type: ignore[typeddict-item]


@block_countries(["AQ"], status=451)
def shop(request: HttpRequest) -> HttpResponse:
    return HttpResponse()


@allow_countries({"AU", "NZ"}, unknown="block")
async def members(request: HttpRequest) -> HttpResponse:
    return HttpResponse()


def currency(info: IPWho) -> str:
    return info.currency or "USD"


block_countries("DE")  # type: ignore[arg-type]
block_countries(["DE"], status="403")  # type: ignore[arg-type]
