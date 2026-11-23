"""Searching for good builds with the Path of Building engine as the judge.

A search takes an :class:`~pob_ai.engine.Engine` holding a build and a :class:`Goal`, and changes the
build in the engine. It only uses the engine's public API.
"""

from .build import (
    PARTS,
    BuildSearchOptions,
    BuildSearchResult,
    BuildSeed,
    SearchRound,
    search_build,
)
from .errors import SearchError
from .gear import (
    EQUIPMENT_SLOTS,
    FLASK_SLOTS,
    GearMove,
    GearSearchOptions,
    GearSearchResult,
    RejectedItem,
    search_gear,
)
from .goal import Goal, Requirement, balanced_goal
from .jewels import (
    JEWEL_KINDS,
    JewelSearchOptions,
    JewelSearchResult,
    search_jewels,
)
from .rares import RareQuality
from .supports import (
    DELIVERY_TAGS,
    RejectedSupport,
    SupportMove,
    SupportSearchOptions,
    SupportSearchResult,
    search_supports,
)
from .tree import (
    Misprediction,
    TreeMove,
    TreeSearchOptions,
    TreeSearchResult,
    search_tree,
)

__all__ = [
    "BuildSearchOptions",
    "BuildSearchResult",
    "BuildSeed",
    "DELIVERY_TAGS",
    "EQUIPMENT_SLOTS",
    "FLASK_SLOTS",
    "GearMove",
    "GearSearchOptions",
    "GearSearchResult",
    "Goal",
    "JEWEL_KINDS",
    "JewelSearchOptions",
    "JewelSearchResult",
    "Misprediction",
    "PARTS",
    "RareQuality",
    "RejectedItem",
    "RejectedSupport",
    "Requirement",
    "SearchError",
    "SearchRound",
    "SupportMove",
    "SupportSearchOptions",
    "SupportSearchResult",
    "TreeMove",
    "TreeSearchOptions",
    "TreeSearchResult",
    "balanced_goal",
    "search_build",
    "search_gear",
    "search_jewels",
    "search_supports",
    "search_tree",
]
