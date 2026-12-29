"""A one-file Django app. From the repository root:

    pip install .
    IPWHO_API_KEY=your-key TRUSTED_PROXIES=1 python example/app.py runserver
    curl -H 'X-Forwarded-For: 91.0.0.1' http://localhost:8000/

TRUSTED_PROXIES=1 lets the header above stand in for a visitor's address while
you test. In production, set it to the number of proxies you really have.
"""

import os
import sys

from django.conf import settings
from django.core.management import execute_from_command_line
from django.http import HttpResponse, JsonResponse
from django.urls import path

from ipwho_django import allow_countries, block_countries

settings.configure(
    DEBUG=True,
    SECRET_KEY="example-only",
    ROOT_URLCONF=__name__,
    MIDDLEWARE=["ipwho_django.middleware.IPWhoMiddleware"],
    IPWHO={
        "TRUSTED_PROXIES": int(os.environ.get("TRUSTED_PROXIES", "0")),
        "SKIP": lambda request: request.path == "/favicon.ico",
    },
)


def home(request):
    info = request.ipwho
    return JsonResponse(
        {
            "country_code": info.country_code,
            "currency": info.currency,
            "timezone": info.timezone,
            "is_vpn": info.is_vpn,
            "is_tor": info.is_tor,
            "error": info.error,
        }
    )


# Refused for the listed countries.
@block_countries(os.environ.get("BLOCKED_COUNTRIES", "AQ").split(","))
def shop(request):
    return HttpResponse(f"Shop open. Prices in {request.ipwho.currency or 'USD'}.\n")


# Only for Australia and New Zealand, and refused when the country is unknown.
@allow_countries(["AU", "NZ"], unknown="block")
def anz(request):
    return HttpResponse("Kia ora, and g’day.\n")


urlpatterns = [path("", home), path("shop", shop), path("anz", anz)]

if __name__ == "__main__":
    execute_from_command_line(sys.argv)
