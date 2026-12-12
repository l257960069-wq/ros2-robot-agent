"""Unified semantic map loader shared across planning, validation, and skills."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class SemanticLocation:
    """A named semantic place mapped to a 2D map pose."""

    name: str
    x: float
    y: float
    yaw: float
    description: str = ""
    allow_for_llm: bool = True


def _default_semantic_map_candidates() -> list[Path]:
    """Return candidate paths for semantic_map.yaml in priority order."""
    here = Path(__file__).resolve()
    candidates = [
        here.parent / "semantic_map.yaml",
    ]
    # Walk up to workspace root (e.g., <repo>/configs/semantic_map.yaml)
    for parent in here.parents:
        candidate = parent / "configs" / "semantic_map.yaml"
        if candidate not in candidates:
            candidates.append(candidate)
    return candidates


def load_semantic_map(
    config_path: str | Path | None = None,
) -> dict[str, SemanticLocation]:
    """Load semantic locations from YAML, returning a name -> SemanticLocation mapping."""
    resolved_path: Path | None = None
    if config_path is not None:
        resolved_path = Path(config_path)
    else:
        for candidate in _default_semantic_map_candidates():
            if candidate.exists():
                resolved_path = candidate
                break

    if resolved_path is None or not resolved_path.exists():
        raise FileNotFoundError(
            "Could not locate semantic_map.yaml in package config or workspace configs/."
        )

    with resolved_path.open("r", encoding="utf-8") as handle:
        raw: dict[str, Any] = yaml.safe_load(handle) or {}

    locations_raw = raw.get("locations")
    if not isinstance(locations_raw, dict) or not locations_raw:
        raise ValueError("semantic_map.yaml must define a non-empty 'locations' mapping.")

    result: dict[str, SemanticLocation] = {}
    for name, meta in locations_raw.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Location name must be a non-empty string.")
        if not isinstance(meta, dict) or not isinstance(meta.get("pose"), dict):
            raise ValueError(f"Location '{name}' must define a 'pose' mapping.")
        pose = meta["pose"]
        result[name.strip()] = SemanticLocation(
            name=name.strip(),
            x=float(pose["x"]),
            y=float(pose["y"]),
            yaw=float(pose.get("yaw", 0.0)),
            description=str(meta.get("description", "")),
            allow_for_llm=bool(meta.get("allow_for_llm", True)),
        )
    return result


def get_llm_allowed_locations(
    config_path: str | Path | None = None,
) -> list[str]:
    """Return location names permitted for LLM planning."""
    semantic_map = load_semantic_map(config_path)
    return [
        name
        for name, loc in semantic_map.items()
        if loc.allow_for_llm
    ]


def format_locations_for_prompt(
    config_path: str | Path | None = None,
) -> str:
    """Format LLM-allowed locations with descriptions for system prompt grounding."""
    semantic_map = load_semantic_map(config_path)
    lines = []
    for name, loc in semantic_map.items():
        if loc.allow_for_llm:
            desc = f"（{loc.description}）" if loc.description else ""
            lines.append(f"- {name}{desc}")
    return "\n".join(lines)
