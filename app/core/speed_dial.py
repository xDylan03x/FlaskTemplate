import json
import re
from urllib.parse import urlsplit

from flask import request

from app import shortcuts, sm
from app.models import UserSetting
from .helper import normalize_external_url
from .settings import SHORTCUT_SLOTS

DEFAULT_SHORTCUT_ICON = 'bi-link-45deg'
SHORTCUT_ICON_CHOICES = [
    (DEFAULT_SHORTCUT_ICON, 'Link'),
    ('bi-house', 'Home'),
    ('bi-star', 'Star'),
    ('bi-bookmark', 'Bookmark'),
    ('bi-globe', 'Globe'),
    ('bi-folder', 'Folder'),
    ('bi-calendar', 'Calendar'),
    ('custom', 'Custom'),
]


def normalize_shortcut_icon(value: str) -> str | None:
    match = re.fullmatch(r'(?:bi\s+)?(bi-[a-z0-9]+(?:-[a-z0-9]+)*)', value.strip())
    return match[1] if match and len(match[1]) <= 80 else None


def shortcut_url(value: str) -> str | None:
    value = value.strip()
    if not value or '\\' in value or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value):
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme:
            if normalize_external_url(value):
                # Accessing port also checks that a supplied port is numeric and in range.
                return value if parts.port != 0 else None
            return None
    except ValueError:
        return None
    if value.startswith('//'):
        return None
    if value.startswith('/'):
        return value
    return f'{request.script_root}/{value}'


def shortcut_preferences(user) -> dict:
    keys = {f'preferences.{slot}': slot for slot in SHORTCUT_SLOTS}
    records = user.settings.filter(UserSetting.key.in_(keys)).order_by(UserSetting.id)
    preferences = {}
    for record in records:
        slot = keys[record.key]
        if slot in preferences:
            continue
        value = record.value
        if value.startswith('{'):
            try:
                custom = json.loads(value)
                url, icon = custom['url'], custom['icon']
                custom_icon = custom.get('custom_icon', '')
            except (ValueError, KeyError, TypeError):
                continue
            if all(isinstance(part, str) for part in (url, icon, custom_icon)):
                preferences[slot] = {'choice': 'custom', 'url': url, 'icon': icon, 'custom_icon': custom_icon}
        elif value != 'custom':
            preferences[slot] = {'choice': value}
    return preferences


def speed_dial_links(user) -> list[dict]:
    preferences = shortcut_preferences(user)
    links = []
    for slot in SHORTCUT_SLOTS:
        if not sm.can_manage(f'preferences.{slot}'):
            continue
        preference = preferences.get(slot, {})
        choice = preference.get('choice', '')
        if choice == 'custom':
            url = shortcut_url(preference['url'])
            icon = normalize_shortcut_icon(preference['custom_icon'] or preference['icon']) or DEFAULT_SHORTCUT_ICON
            name = preference['url']
        elif shortcut := shortcuts.get(choice):
            url = shortcuts.url(shortcut)
            icon = normalize_shortcut_icon(shortcut.icon) or DEFAULT_SHORTCUT_ICON
            name = shortcut.name
        else:
            continue
        if url:
            links.append({'name': name, 'url': url, 'icon': icon})
    return links
