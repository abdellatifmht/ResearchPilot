"""Budgets for one research run. Word and fact counts are goals, never quotas."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    words: tuple[int, int]
    max_topics: int
    facts_per_topic: int
    page_chars: int
    followup_queries: int


PROFILES = {
    "brief": Profile((500, 800), 3, 2, 6000, 1),
    "standard": Profile((1500, 2500), 5, 4, 12000, 2),
    "deep": Profile((3000, 5000), 7, 6, 20000, 3),
}
