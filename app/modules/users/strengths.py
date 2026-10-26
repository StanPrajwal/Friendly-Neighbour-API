"""
What a player says they're good at, per sport. A fixed list (not free text) so organizers
can filter on it; keys are stored, labels are for display.
"""
from typing import Dict, List

MAX_STRENGTH_TAGS = 3  # "your best 3" keeps tags meaningful

STRENGTH_TAGS: Dict[str, Dict[str, str]] = {
    "cricket": {
        "opener": "Opener",
        "top_order": "Top order",
        "anchor": "Anchor",
        "finisher": "Finisher",
        "power_hitter": "Power hitter",
        "fast_bowler": "Fast bowler",
        "medium_pace": "Medium pace",
        "spinner": "Spinner",
        "death_bowler": "Death bowler",
        "wicket_keeper": "Wicket-keeper",
        "all_rounder": "All-rounder",
        "safe_fielder": "Safe fielder",
    },
    "football": {
        "goalkeeper": "Goalkeeper",
        "defender": "Defender",
        "midfielder": "Midfielder",
        "winger": "Winger",
        "striker": "Striker",
        "playmaker": "Playmaker",
        "finisher": "Finisher",
        "pace": "Pace",
        "stamina": "Stamina",
        "set_pieces": "Set pieces",
    },
}

# When a player is usually free; the match time is matched against these
AVAILABILITY_SLOTS: List[str] = ["WEEKDAY_MORNING", "WEEKDAY_EVENING", "WEEKEND_MORNING", "WEEKEND_EVENING"]


def invalid_tags(sport_slug: str, tags: List[str]) -> List[str]:
    allowed = STRENGTH_TAGS.get(sport_slug, {})
    return [t for t in tags if t not in allowed]
