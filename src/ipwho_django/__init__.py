"""IPWho.org IP geolocation for Django. API reference: https://www.ipwho.org/docs"""

from ._core import IPWho, IPWhoError
from ._version import __version__
from .decorators import allow_countries, block_countries
from .options import IPWhoSettings

__all__ = ["IPWho", "IPWhoError", "IPWhoSettings", "allow_countries", "block_countries", "__version__"]
