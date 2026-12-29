# ipwho-django

IP geolocation middleware for [Django](https://www.djangoproject.com), using the [IPWho.org](https://www.ipwho.org) IP geolocation API. Add one line to `MIDDLEWARE` and each request carries the visitor's country, currency, time zone and VPN and Tor flags. Block or allow countries with a setting or a decorator.

No dependencies beyond Django. Tested with Django 5.2 on Python 3.10 and Django 6.1 on Python 3.15.

## Install

```bash
pip install ipwho-django
```

Until the first release, install from GitHub: `pip install git+https://github.com/lavrox/ipwho-integration-django.git`.

## Set up

Get an API key from the [free plan](https://www.ipwho.org/free-plan) (2,000 lookups a day, no card), and keep it on your server:

```bash
export IPWHO_API_KEY=your-key
```

Then add the middleware:

```python
# settings.py
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # "whitenoise.middleware.WhiteNoiseMiddleware",  # above IPWho: its files cost no lookups
    "ipwho_django.middleware.IPWhoMiddleware",       # sets request.ipwho
    # ...
]

# IPWHO = {"TRUSTED_PROXIES": 1}  # ONLY behind your own proxy: see "Behind a proxy"
```

## Use

```python
# views.py
from django.http import JsonResponse
from ipwho_django import allow_countries, block_countries


def home(request):
    info = request.ipwho
    return JsonResponse({"country": info.country_code, "currency": info.currency,
                         "timezone": info.timezone, "vpn": info.is_vpn})


@block_countries(["AQ"])
def shop(request):
    ...


@allow_countries(["AU", "NZ"])
def members(request):
    ...
```

The decorators work on sync and async views. For a class-based view, wrap it in `urls.py`: `path("shop/", block_countries(["AQ"])(ShopView.as_view()))`. Use that form for async class-based views: with `method_decorator` on an async view's `dispatch`, a visitor who should be refused gets a 500 instead.

The package ships type hints. For a checked setting, write `IPWHO: IPWhoSettings = {...}` (`from ipwho_django import IPWhoSettings`). Type checkers don't know that Django's `HttpRequest` has `ipwho`, so they may flag `request.ipwho`.

## What `request.ipwho` holds

For the address `91.0.0.1`:

| Field | Example | |
| --- | --- | --- |
| `ip` | `"91.0.0.1"` | The public address that was looked up. |
| `country_code` | `"DE"` | Two-letter country code. |
| `country` | `"Germany"` | |
| `is_eu` | `True` | Is the country in the EU. |
| `currency` | `"EUR"` | The currency of the country. |
| `timezone` | `"Europe/Berlin"` | IANA time zone name. |
| `is_vpn` | `False` | VPN flag. |
| `is_tor` | `False` | Tor flag. |
| `data` | `{"geoLocation": ..., "timezone": ..., "currency": ..., "security": ...}` | The API's reply, with its own key names (for example `postal_Code`). |
| `error` | `None` | Why there is no answer, if there is none. |

Any field can be `None`. `region` and `city` often are. Location from an IP address is an estimate, and a visitor using a VPN can appear to be in another country. The VPN and Tor flags are basic signals, not a fraud check.

`request.ipwho` is a frozen dataclass, so `dataclasses.asdict(request.ipwho)` gives a plain dictionary.

## Block or allow countries

For the whole site, in `settings.py`:

```python
IPWHO = {"BLOCK_COUNTRIES": ["AQ"]}
# or: IPWHO = {"ALLOW_COUNTRIES": ["AU"], "UNKNOWN": "block", "BLOCK_STATUS": 451}
```

For single views, one of these above the view:

```python
@block_countries(["AQ"])                      # 403 for these
@block_countries(["AQ"], status=451)          # your own status
@allow_countries(["AU"], unknown="block")     # only these
@block_countries(["AQ"], on_block=lambda request: redirect("/not-available"))  # your own response
```

The decorators need the middleware; without it they raise `ImproperlyConfigured` rather than let anyone through. A refusal is marked `Cache-Control: private, no-store` (your own response keeps a `Cache-Control` header if it sets one). If a CDN or page cache answers without running your app, your rules don't run, so don't let it cache the pages you guard. That includes Django's own cache: put `cache_page` below a country decorator, not above it, and with the site-wide cache middleware use the settings rules.

## When there is no answer

**By default, a visitor whose country is unknown is let through**, by both block and allow lists. This includes the case where your daily lookups have run out. Pass `unknown="block"` (or set `"UNKNOWN": "block"` for the site-wide lists) to refuse unknown visitors instead. That also refuses visitors on your own machine or private network, and every new visitor while lookups can't be made.

A country that is already known stays known: if a later lookup for that address fails or is refused, the last answer is used.

A failed lookup never fails the request (an error raised by your own `GET_IP` or `SKIP` function does, like any other error in your code). `request.ipwho.error` says what happened:

| `error` | Meaning |
| --- | --- |
| `no_public_ip` | The address is private, local or missing. Nothing was sent. |
| `not_found` | The API does not recognise the address. |
| `skipped` | Your `SKIP` function returned true. |
| `timeout`, `network_error`, `bad_response`, `http_500`, `runtime_unavailable` and similar | The lookup failed. It is tried again after a minute. |
| `invalid_api_key`, `missing_entitlement`, `rate_limit_exceeded`, `burst_limit_exceeded` and other [API refusals](https://www.ipwho.org/docs/gettingstarted/errors) (401, 403, 429) | The API refused. The middleware stops calling for a minute (a second for the burst limit), then tries again. |

Failures are logged as warnings on the `ipwho_django` logger. Set `ON_ERROR` to send them elsewhere. Your key is never in them.

## Behind a proxy

Django has no setting that says which proxies to trust, so by default the middleware looks up `REMOTE_ADDR` and ignores `X-Forwarded-For`. Behind a proxy or load balancer, set `TRUSTED_PROXIES` to the number of proxies you control; the address is then taken that many entries from the right of `X-Forwarded-For`. Too low, and every visitor looks like your proxy: they all get no country, or the proxy's country, and no error says so. Too high, and a visitor can choose their own address and get past your rules. With no proxy, leave it at 0. It assumes that visitors can't reach your app except through those proxies.

If something in front of Django already puts the visitor's address in `REMOTE_ADDR`, leave it at 0. On a host that puts the address in its own header, set `GET_IP`:

```python
IPWHO = {"GET_IP": lambda request: request.META.get("HTTP_CF_CONNECTING_IP")}  # only if Cloudflare is in front
```

The guide to [a visitor's real IP address](https://www.ipwho.org/guides/get-visitor-ip-address) covers common hosts.

## Lookups and caching

Each new visitor address uses one lookup (IPv6 addresses in the same /64 share one). The answer is kept in memory for 24 hours, and requests that arrive together share one lookup. At most 100 calls to the API can be in progress in one process: if that many are stuck (a DNS fault, say), further new addresses get `network_error` without a call until one returns. A restart empties the cache, and each process keeps its own. Bots have IP addresses too, so count their traffic when you choose a plan.

## Options

Keys of the `IPWHO` setting. `GET_IP`, `SKIP`, `ON_ERROR`, `ON_BLOCK` and `TRANSPORT` take a function or its dotted path.

| Key | Default | |
| --- | --- | --- |
| `API_KEY` | the `IPWHO_API_KEY` environment variable | Sent in the `X-API-Key` header, never in the URL. |
| `TIMEOUT` | `1.5` | Longest a request waits for a lookup, in seconds. |
| `CACHE_TTL` | `86400` | How long an answer is kept, in seconds. |
| `MAX_ENTRIES` | `10000` | Most addresses kept in memory. |
| `TRUSTED_PROXIES` | `0` | See "Behind a proxy". |
| `GET_IP(request)` | none | Where the visitor's address comes from. Replaces `TRUSTED_PROXIES`. |
| `SKIP(request)` | none | Return true to make no lookup. Country rules then treat the country as unknown. |
| `BLOCK_COUNTRIES`, `ALLOW_COUNTRIES` | none | Site-wide rules. |
| `UNKNOWN` | `"allow"` | For the site-wide rules: `"block"` refuses unknown countries. |
| `BLOCK_STATUS` | `403` | For the site-wide rules. |
| `ON_BLOCK(request)` | none | Your own response for the site-wide rules. |
| `ON_ERROR(error)` | logs a warning | Has `error.code` and `error.status`. |
| `TRANSPORT(url, headers, timeout)` | standard library HTTPS | Returns `(status, body)`. For tests or an outbound proxy. It must not follow redirects. |

The built-in transport does not read the `HTTPS_PROXY` environment variable.

## Privacy

The middleware sends visitors' IP addresses to IPWho.org. IP addresses can be personal data, so say so in your privacy notice.

## Links

- [IPWho.org](https://www.ipwho.org)
- [Free API key](https://www.ipwho.org/free-plan)
- [API documentation](https://www.ipwho.org/docs)
- [Block or redirect visitors by country](https://www.ipwho.org/guides/block-countries)
- [Source](https://github.com/lavrox/ipwho-integration-django)

Built and run by [Lavrox](https://lavrox.com). MIT licence.
