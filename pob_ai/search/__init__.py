"""Searching for good builds with the Path of Building engine as the judge.

A search takes an :class:`~pob_ai.engine.Engine` holding a build and a :class:`Goal`, and changes the
build in the engine. It only uses the engine's public API.
"""

from .anoints import search_anoint
from .clusters import (
    ClusterSearchOptions,
    ClusterSearchResult,
    eligible_cluster_sockets,
    search_clusters,
)
from ._sockets import main_link_limit, main_support_target, socket_space
from .tree import refund_to_budget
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
    WICKERMAN_SLOTS,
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
from .skills import (
    SkillPackageOptions,
    SkillPackageResult,
    best_life_reservation,
    package_is_sustainable,
    search_skills,
)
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
    "main_link_limit",
    "main_support_target",
    "socket_space",
    "best_life_reservation",
    "package_is_sustainable",
    "refund_to_budget",
    "BuildSearchOptions",
    "BuildSearchResult",
    "BuildSeed",
    "ClusterSearchOptions",
    "ClusterSearchResult",
    "eligible_cluster_sockets",
    "search_clusters",
    "DELIVERY_TAGS",
    "EQUIPMENT_SLOTS",
    "WICKERMAN_SLOTS",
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
    "SkillPackageOptions",
    "SkillPackageResult",
    "SupportMove",
    "SupportSearchOptions",
    "SupportSearchResult",
    "TreeMove",
    "TreeSearchOptions",
    "TreeSearchResult",
    "balanced_goal",
    "search_anoint",
    "search_build",
    "search_gear",
    "search_jewels",
    "search_skills",
    "search_supports",
    "search_tree",
]
