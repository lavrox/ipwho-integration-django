"""Run against an installed package, outside the repository: one request
through a real Django app, with a stand-in for the API."""

import json

import django
from django.conf import settings
from django.http import JsonResponse
from django.urls import path

import ipwho_django


def transport(url, headers, timeout):
    data = {"geoLocation": {"countryCode": "DE"}}
    return 200, json.dumps({"success": True, "data": data}).encode()


def home(request):
    return JsonResponse({"country_code": request.ipwho.country_code})


urlpatterns = [path("", home), path("shop", ipwho_django.block_countries(["DE"])(home))]

settings.configure(
    ALLOWED_HOSTS=["testserver"],
    ROOT_URLCONF=__name__,
    MIDDLEWARE=["ipwho_django.middleware.IPWhoMiddleware"],
    IPWHO={"API_KEY": "test-key", "TRANSPORT": transport, "TRUSTED_PROXIES": 1},
)
django.setup()

from django.test import Client  # noqa: E402

assert "site-packages" in ipwho_django.__file__, ipwho_django.__file__
client = Client()
headers = {"X-Forwarded-For": "91.0.0.1"}
assert client.get("/", headers=headers).json() == {"country_code": "DE"}
assert client.get("/shop", headers=headers).status_code == 403
print(f"ok: ipwho-django {ipwho_django.__version__} installed from the wheel")
