from __future__ import annotations
"""Module-level singletons — avoids circular imports between main.py and routes.py."""

from .runtime import LLMGateway
from .settings_bridge import AppSettingsBridge
from .store import PlaygroundStore

store = PlaygroundStore()
settings_bridge = AppSettingsBridge()
gateway = LLMGateway(settings_bridge)
