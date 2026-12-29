"""The keys of the IPWHO setting, for type checkers:

    IPWHO: IPWhoSettings = {"TRUSTED_PROXIES": 1}
"""

from typing import Callable, Optional, TypedDict, Union

from django.http import HttpRequest
from django.http.response import HttpResponseBase

from ._core import Countries, IPWhoError, Transport


class IPWhoSettings(TypedDict, total=False):
    API_KEY: Optional[str]
    TIMEOUT: float
    CACHE_TTL: float
    MAX_ENTRIES: int
    TRUSTED_PROXIES: int
    GET_IP: Union[str, Callable[[HttpRequest], Optional[str]], None]
    SKIP: Union[str, Callable[[HttpRequest], object], None]
    ON_ERROR: Union[str, Callable[[IPWhoError], object], None]
    TRANSPORT: Union[str, Transport, None]
    BLOCK_COUNTRIES: Optional[Countries]
    ALLOW_COUNTRIES: Optional[Countries]
    UNKNOWN: str
    BLOCK_STATUS: int
    ON_BLOCK: Union[str, Callable[[HttpRequest], HttpResponseBase], None]
