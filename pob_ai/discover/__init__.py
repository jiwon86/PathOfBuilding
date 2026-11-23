"""Finding build ideas: what reacts to what, measured by the engine on real characters.

    from pob_ai.discover import explain, survey_uniques
    from pob_ai.ladder import Corpus, described_characters

    corpus = Corpus()
    kept = described_characters(corpus)
    survey = survey_uniques(engine, kept, corpus.code, "Lightning Arrow")
    why = explain(engine, kept, corpus.code, "Lightning Arrow", survey.fits[:10])

A search maximises a number around an idea; this package looks for the idea: what fits a skill
unusually well and is not what the characters using it do, and why it fits. ``try_idea`` then
makes a whole build around one, next to the same search without it:

    trial = try_idea(engine, start_xml, Idea("chain", {"Amulet": {"unique": "Natural Hierarchy"}}),
                     balanced_goal(), options)
"""

from .errors import DiscoverError
from .ideas import Idea, IdeaTrial, TrialBuild, try_idea
from .reasons import Explanation, LineWorth, explain, line_worth, reacts_to
from .uniques import BREAKS, SLOTS, UniqueFit, UniqueSurvey, survey_uniques

__all__ = [
    "BREAKS",
    "SLOTS",
    "DiscoverError",
    "Explanation",
    "Idea",
    "IdeaTrial",
    "LineWorth",
    "TrialBuild",
    "UniqueFit",
    "UniqueSurvey",
    "explain",
    "line_worth",
    "reacts_to",
    "survey_uniques",
    "try_idea",
]
