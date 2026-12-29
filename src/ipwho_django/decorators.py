"""Country rules for single views. They read `request.ipwho`, so
IPWhoMiddleware must be installed."""

from functools import wraps
from typing import Any, Callable, Optional, TypeVar, cast

from asgiref.sync import iscoroutinefunction, sync_to_async
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpRequest, HttpResponse
from django.http.response import HttpResponseBase

from ._core import REFUSAL_TEXT, Countries, CountryRule, IPWho

_View = TypeVar("_View", bound=Callable[..., Any])
_OnBlock = Callable[[HttpRequest], HttpResponseBase]


def _refusal(request: HttpRequest, rule: CountryRule, on_block: Optional[_OnBlock]) -> HttpResponseBase:
    response: HttpResponseBase
    if on_block is None:
        response = HttpResponse(REFUSAL_TEXT, status=rule.status, content_type="text/plain; charset=utf-8")
    else:
        response = on_block(request)
    response.headers.setdefault("Cache-Control", "private, no-store")
    return response


def _is_refused(request: HttpRequest, rule: CountryRule) -> bool:
    info = getattr(request, "ipwho", None)
    if not isinstance(info, IPWho):
        raise ImproperlyConfigured(
            f"{rule.name}: add 'ipwho_django.middleware.IPWhoMiddleware' to MIDDLEWARE"
        )
    return rule.refuses(info)


def _decorator(rule: CountryRule, on_block: Optional[_OnBlock]) -> Callable[[_View], _View]:
    if on_block is not None and (not callable(on_block) or iscoroutinefunction(on_block)):
        raise TypeError(f"{rule.name}: on_block must be a plain function")

    def decorate(view: _View) -> _View:
        if iscoroutinefunction(view):

            @wraps(view)
            async def async_wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> Any:
                if _is_refused(request, rule):
                    return await sync_to_async(_refusal)(request, rule, on_block)
                return await view(request, *args, **kwargs)

            return cast(_View, async_wrapper)


        @wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> Any:
            if _is_refused(request, rule):
                return _refusal(request, rule, on_block)
            return view(request, *args, **kwargs)

        return cast(_View, wrapper)

    return decorate


def block_countries(
    codes: Countries, *, unknown: str = "allow", status: int = 403, on_block: Optional[_OnBlock] = None
) -> Callable[[_View], _View]:
    """Refuses visitors from the listed countries."""
    return _decorator(
        CountryRule("block_countries", codes, allow=False, unknown=unknown, status=status), on_block
    )


def allow_countries(
    codes: Countries, *, unknown: str = "allow", status: int = 403, on_block: Optional[_OnBlock] = None
) -> Callable[[_View], _View]:
    """Lets through only visitors from the listed countries (see `unknown`)."""
    return _decorator(
        CountryRule("allow_countries", codes, allow=True, unknown=unknown, status=status), on_block
    )
