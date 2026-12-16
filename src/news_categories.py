"""Classify English news articles with title and body keyword matches."""

import re


CATEGORY_KEYWORDS = {
    "International": (
        "international cooperation", "international exchange", "cross border cooperation",
        "international partnership", "global ai network", "confucius institute",
        "confucius institutes", "collaboration council", "international delegation",
        "global partnership", "joint research platform", "delegation", "collaboration",
    ),
    "Research": (
        "research", "researchers", "researcher", "patent", "patents", "journal",
        "scientific", "laboratory", "technological breakthrough", "highly cited",
        "science and technology awards", "publishes a review", "nature paper",
    ),
    "Education": (
        "admissions", "accreditation", "teaching", "curriculum", "education",
        "degree program", "doctoral program", "english speaking competition",
        "scholarship", "scholarships", "talent development", "knowledge competition",
    ),
    "Campus Life": (
        "opening ceremony", "graduation ceremony", "university games", "sports meeting",
        "campus festival", "campus event", "concert", "student club", "welcome party",
        "new year gala", "volunteer activity", "cultural festival", "athletes",
    ),
}


def _normalise(text: str | None) -> str:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return " " + " ".join(words) + " "


def classify_news(title: str | None, content: str | None) -> str:
    """Return one category. Title matches count more than body matches."""
    normalised_title = _normalise(title)
    normalised_content = _normalise(content)
    best_category = "Other"
    best_score = (0, 0)

    for category, keywords in CATEGORY_KEYWORDS.items():
        title_hits = 0
        body_hits = 0
        for keyword in keywords:
            phrase = f" {keyword} "
            if phrase in normalised_title:
                title_hits += 1
            elif phrase in normalised_content:
                body_hits += 1

        # Compare the weighted total first, then prefer more title matches.
        score = (3 * title_hits + body_hits, title_hits)
        if score > best_score:
            best_category = category
            best_score = score

    return best_category
