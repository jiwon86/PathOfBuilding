"""Anonymous time and workspace screen counts, separate from page and feature events."""

from __future__ import annotations

import sqlite3
from typing import Any, NamedTuple


WORKSPACE_TABS = ("tree", "skills", "items", "config", "calcs")


class ScreenSample(NamedTuple):
    screen: str
    views: int
    active_ms: int


def parse_engagement(body: dict[str, Any]) -> list[ScreenSample]:
    """Only fixed screen names and bounded increments. No paths or client timestamps."""
    samples: list[ScreenSample] = []
    for screen, values in body.items():
        if (
            screen not in (*WORKSPACE_TABS, "site")
            or not isinstance(values, dict)
            or set(values) != {"views", "activeMs"}
        ):
            raise ValueError("Invalid engagement screen")
        views, active_ms = values["views"], values["activeMs"]
        if (
            type(views) is not int
            or type(active_ms) is not int
            or views < 0
            or active_ms < 0
            or (not views and not active_ms)
            or (screen == "site" and views)
        ):
            raise ValueError("Invalid engagement counters")
        samples.append(ScreenSample(screen, views, active_ms))
    if (
        not samples
        or sum(s.views for s in samples) > 120
        or sum(s.active_ms for s in samples) > 60_000
    ):
        raise ValueError("Invalid engagement batch")
    return samples


def initialize_engagement_schema(db: sqlite3.Connection) -> None:
    db.execute(
        """CREATE TABLE IF NOT EXISTS engagement (
               occurred_at REAL NOT NULL, visitor BLOB, screen TEXT NOT NULL,
               views INTEGER NOT NULL, active_ms INTEGER NOT NULL
           )"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS engagement_time ON engagement(occurred_at)")


def query_engagement(
    db: sqlite3.Connection, bounds: dict[str, float]
) -> dict[str, Any]:
    # A visitor can use several screens. Count that visitor once in the overall mean.
    totals = dict(
        db.execute(
            """SELECT COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :day_ago)
                          AS activeUv24h,
                      COUNT(DISTINCT visitor) AS activeUv7d
               FROM engagement WHERE occurred_at BETWEEN :week_ago AND :now
                   AND active_ms > 0""",
            bounds,
        ).fetchone()
    )
    rows = {
        row["screen"]: dict(row)
        for row in db.execute(
            """SELECT screen,
                      SUM(CASE WHEN occurred_at >= :day_ago THEN views ELSE 0 END) AS views24h,
                      SUM(views) AS views7d,
                      COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :day_ago) AS uv24h,
                      COUNT(DISTINCT visitor) AS uv7d,
                      SUM(CASE WHEN occurred_at >= :day_ago THEN active_ms ELSE 0 END) AS activeMs24h,
                      SUM(active_ms) AS activeMs7d
               FROM engagement WHERE occurred_at BETWEEN :week_ago AND :now
               GROUP BY screen""",
            bounds,
        )
    }
    return {
        **totals,
        "activeMs24h": sum(row["activeMs24h"] for row in rows.values()),
        "activeMs7d": sum(row["activeMs7d"] for row in rows.values()),
        "tabs": [
            rows.get(
                tab,
                {
                    "screen": tab,
                    "views24h": 0,
                    "views7d": 0,
                    "uv24h": 0,
                    "uv7d": 0,
                    "activeMs24h": 0,
                    "activeMs7d": 0,
                },
            )
            for tab in WORKSPACE_TABS
        ],
    }
