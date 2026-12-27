"""Decide which Silver dates to rebuild (decision 19). No I/O except reading dbt files.

A date is rebuilt when it is new, its Bronze load changed, the Silver model
changed, or its last build failed. Any number of runs gives the same result,
because the decision depends only on state, never on the clock.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml

PUBLISHED = "published"
FAILED = "failed"

# Files that decide what Silver contains. Tests are left out on purpose:
# changing a test does not change the data.
MODEL_DIRS = ("models/staging", "models/silver", "macros")
MODEL_CONFIG_KEYS = ("staging", "silver")


@dataclass(frozen=True)
class ControlRow:
    """What the control table says about one date."""

    bronze_fingerprint: str
    model_version: str
    status: str


def dates_to_build(
    bronze: Mapping[dt.date, str | None],
    control: Mapping[dt.date, ControlRow],
    model_version: str,
) -> dict[dt.date, str]:
    """Return the dates to rebuild, each with the reason.

    `bronze` maps each Bronze date to its fingerprint, or None while its latest
    load failed its audit: such a date waits for a good load.
    """
    reasons = {}
    for date, fingerprint in sorted(bronze.items()):
        if fingerprint is None:
            continue
        row = control.get(date)
        if row is None:
            reasons[date] = "new date"
        elif row.status != PUBLISHED:
            reasons[date] = "last build failed"
        elif row.bronze_fingerprint != fingerprint:
            reasons[date] = "Bronze reloaded"
        elif row.model_version != model_version:
            reasons[date] = "model changed"
    return reasons


def held_back(
    bronze: Mapping[dt.date, str | None],
    control: Mapping[dt.date, ControlRow],
    planned: Iterable[dt.date],
) -> list[dt.date]:
    """Dates where Silver knowingly differs from Bronze and is not rebuilt now.

    Their old Silver rows stay; the tests that compare Silver with Bronze skip them,
    otherwise one bad date would fail every later run.
    """
    planned = set(planned)
    waiting = {date for date, fingerprint in bronze.items() if fingerprint is None}
    failed = {date for date, row in control.items() if row.status != PUBLISHED}
    return sorted((waiting | failed) - planned)


def to_ranges(dates: Iterable[dt.date]) -> list[tuple[dt.date, dt.date]]:
    """Group dates into continuous ranges, both ends included.

    dbt microbatch builds one continuous range per run.
    """
    ranges: list[tuple[dt.date, dt.date]] = []
    for date in sorted(set(dates)):
        if ranges and date - ranges[-1][1] == dt.timedelta(days=1):
            ranges[-1] = (ranges[-1][0], date)
        else:
            ranges.append((date, date))
    return ranges


def model_version(project_dir: Path) -> str:
    """Hash of the files that define Silver; any change marks every date outdated."""
    digest = hashlib.sha256()
    for folder in MODEL_DIRS:
        for path in sorted((project_dir / folder).rglob("*")):
            if path.is_file() and path.suffix in (".sql", ".yml"):
                # The name counts too, so renaming a model is a change.
                digest.update(str(path.relative_to(project_dir)).encode() + b"\0")
                digest.update(path.read_bytes() + b"\0")

    # Only the Silver part of dbt_project.yml, so a later Gold setting does not
    # rebuild Silver.
    project = yaml.safe_load((project_dir / "dbt_project.yml").read_text())
    models = project["models"][project["name"]]
    config = {key: models.get(key) for key in MODEL_CONFIG_KEYS}
    digest.update(json.dumps(config, sort_keys=True, default=str).encode())
    return digest.hexdigest()[:16]
