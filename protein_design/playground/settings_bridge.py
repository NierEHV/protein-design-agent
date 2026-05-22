from __future__ import annotations
"""Settings bridge: model profile management and environment resolution.

Manages ModelProfiles (provider, api_key, base_url, model) for the LLM gateway.
Follows M-A-P pattern: active profile resolved from stored data, fallback to env vars.
"""

import os
from dataclasses import dataclass, field
from typing import Optional

from .store import PlaygroundStore


@dataclass
class ModelProfile:
    """A single LLM provider configuration."""
    id: str
    provider: str = "custom"
    name: str = "Default"
    api_key: str = ""
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"

    def is_complete(self) -> bool:
        return bool(self.api_key and self.model)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "provider": self.provider,
            "name": self.name,
            "api_key": self.api_key,
            "base_url": self.base_url,
            "model": self.model,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ModelProfile":
        return cls(
            id=data.get("id", ""),
            provider=data.get("provider", "custom"),
            name=data.get("name", "Default"),
            api_key=data.get("api_key", ""),
            base_url=data.get("base_url", "https://api.openai.com/v1"),
            model=data.get("model", "gpt-4o-mini"),
        )


@dataclass
class AppSettingsBridge:
    """Manages model profiles and active profile resolution.

    Loads model profiles from the store, resolves the active profile,
    and provides fallback to environment variables.
    """

    store: Optional[PlaygroundStore] = None
    model_profiles: list[ModelProfile] = field(default_factory=list)
    active_model_profile_id: Optional[str] = None
    env_vars: list[dict] = field(default_factory=list)
    env_path: str = ""

    def load(self, store: PlaygroundStore) -> None:
        """Load settings from the store."""
        self.store = store
        raw = store.get_app_settings_payload()
        self.model_profiles = [
            ModelProfile.from_dict(p) for p in raw.get("model_profiles", [])
        ]
        self.active_model_profile_id = raw.get("active_model_profile_id")
        self.env_vars = raw.get("env_vars", [])
        self.env_path = raw.get("env_path", "")

    def save(self) -> None:
        """Persist current settings to the store."""
        if not self.store:
            return
        self.store.save_app_settings_payload({
            "model_profiles": [p.to_dict() for p in self.model_profiles],
            "active_model_profile_id": self.active_model_profile_id,
            "env_vars": self.env_vars,
            "env_path": self.env_path,
        })

    def get_active_profile(self) -> ModelProfile:
        """Resolve the active model profile. Falls back to env vars."""
        # 1. Look up the active profile by ID
        for mp in self.model_profiles:
            if mp.id == self.active_model_profile_id:
                # Fill missing fields from env
                if not mp.api_key:
                    mp.api_key = os.environ.get("OPENAI_API_KEY", "")
                if not mp.base_url or mp.base_url == "https://api.openai.com/v1":
                    mp.base_url = os.environ.get("OPENAI_BASE_URL", mp.base_url)
                if not mp.model:
                    mp.model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
                return mp

        # 2. No active profile — create one from env vars
        return ModelProfile(
            id="env_default",
            provider="custom",
            name="Environment Default",
            api_key=os.environ.get("OPENAI_API_KEY", ""),
            base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
        )

    def apply_env_vars(self) -> None:
        """Inject stored env vars into os.environ."""
        for entry in self.env_vars:
            key = entry.get("key", "")
            if key:
                os.environ[key] = entry.get("value", "")


def get_default_settings() -> dict:
    """Return default settings payload for first-time initialization."""
    return {
        "model_profiles": [
            {
                "id": "default",
                "provider": "custom",
                "name": "Default",
                "api_key": os.environ.get("OPENAI_API_KEY", ""),
                "base_url": os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
                "model": os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
            },
        ],
        "active_model_profile_id": "default",
        "env_vars": [],
        "env_path": "",
    }
