"""Load, validate and persist runtime settings sections."""

from __future__ import annotations

import threading
from typing import Any, TypeVar

from pydantic import BaseModel

from app.config import AppConfig
from app.db.repositories import Repository
from app.settings_schema import SECTIONS, CostSettings, RiskSettings, SimulationSettings, UiSettings

T = TypeVar("T", bound=BaseModel)


class SettingsService:
    def __init__(self, repo: Repository, config: AppConfig) -> None:
        self._repo = repo
        self._config = config
        self._cache: dict[str, BaseModel] = {}
        self._lock = threading.Lock()

    def _defaults(self, section: str) -> dict[str, Any]:
        if section == "simulation":
            return {"initial_balance": self._config.default_initial_balance}
        return {}

    def get(self, section: str) -> BaseModel:
        model = SECTIONS.get(section)
        if model is None:
            raise KeyError(f"Unknown settings section '{section}'.")
        with self._lock:
            cached = self._cache.get(section)
            if cached is not None:
                return cached
            stored = self._repo.get_setting(section) or {}
            data = {**self._defaults(section), **stored}
            try:
                value = model.model_validate(data)
            except ValueError:
                # Stored settings are invalid (e.g. edited by hand): fall back to defaults.
                value = model.model_validate(self._defaults(section))
            self._cache[section] = value
            return value

    def update(self, section: str, changes: dict[str, Any]) -> BaseModel:
        model = SECTIONS.get(section)
        if model is None:
            raise KeyError(f"Unknown settings section '{section}'.")
        current = self.get(section)
        merged = {**current.model_dump(mode="json"), **changes}
        value = model.model_validate(merged)  # raises pydantic.ValidationError on bad input
        with self._lock:
            self._repo.set_setting(section, value.model_dump(mode="json"))
            self._cache[section] = value
        return value

    def simulation(self) -> SimulationSettings:
        return self.get("simulation")  # type: ignore[return-value]

    def costs(self) -> CostSettings:
        return self.get("costs")  # type: ignore[return-value]

    def risk(self) -> RiskSettings:
        return self.get("risk")  # type: ignore[return-value]

    def ui(self) -> UiSettings:
        return self.get("ui")  # type: ignore[return-value]

    def all(self) -> dict[str, Any]:
        return {name: self.get(name).model_dump(mode="json") for name in SECTIONS}
