import re
from dataclasses import dataclass, field

from flask import current_app, url_for
from werkzeug.routing import BuildError


@dataclass(frozen=True)
class ShortcutSpec:
    key: str
    name: str
    endpoint: str
    icon: str
    values: dict = field(default_factory=dict)
    permission: str | None = None
    config_flag: str | None = None


class ShortcutManager:
    def __init__(self):
        self._registry: dict[str, ShortcutSpec] = {}

    def register_many(self, shortcuts: list[ShortcutSpec]):
        new_shortcuts = {}
        for shortcut in shortcuts:
            if not re.fullmatch(r'[a-z][a-z0-9_.-]{0,127}', shortcut.key) or shortcut.key in {'custom', 'true', 'false'}:
                raise ValueError(f"Invalid shortcut key: {shortcut.key}")
            if shortcut.key in self._registry or shortcut.key in new_shortcuts:
                raise ValueError(f"Shortcut already registered: {shortcut.key}")
            new_shortcuts[shortcut.key] = shortcut
        self._registry.update(new_shortcuts)

    def get(self, key: str) -> ShortcutSpec | None:
        return self._registry.get(key)

    def all(self) -> list[ShortcutSpec]:
        return sorted(self._registry.values(), key=lambda shortcut: (shortcut.name.casefold(), shortcut.key))

    def url(self, shortcut: ShortcutSpec) -> str | None:
        from .. import pm

        if shortcut.permission is not None and not pm.can(shortcut.permission):
            return None
        if shortcut.config_flag is not None and not current_app.config.get(shortcut.config_flag):
            return None
        try:
            return url_for(shortcut.endpoint, **shortcut.values)
        except BuildError as error:
            current_app.logger.debug("Could not build URL for shortcut %r: %s", shortcut.key, error)
            return None
