"""Source adapters. Nine sources by default, meeting FR-3.1 (Devfolio, Unstop, Luma, plus three or
more community and college sources: Devpost, HackerEarth, Hack2skill, MLH, Reskilll, and
live-discovered college sites)."""

from ..config import Settings
from .base import Adapter, AdapterResult, SearchContext
from .college import CollegeSitesAdapter
from .devfolio import DevfolioAdapter
from .devpost import DevpostAdapter
from .hack2skill import Hack2skillAdapter
from .hackerearth import HackerEarthAdapter
from .luma import LumaAdapter
from .mlh import MLHAdapter
from .reskilll import ReskilllAdapter
from .unstop import UnstopAdapter


def default_adapters(settings: Settings) -> list[Adapter]:
    adapters: list[Adapter] = [UnstopAdapter(), LumaAdapter(), DevpostAdapter(), HackerEarthAdapter(), Hack2skillAdapter(),
                               MLHAdapter(), ReskilllAdapter()]
    if settings.enable_devfolio:
        adapters.insert(1, DevfolioAdapter())
    if settings.enable_college_sites:
        adapters.append(CollegeSitesAdapter())
    return adapters


__all__ = ["Adapter", "AdapterResult", "SearchContext", "default_adapters"]
