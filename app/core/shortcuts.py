from ..extensions.flask_shortcuts import ShortcutSpec

shortcuts = [
    ShortcutSpec(key="core.home", name="Home", endpoint="core.index", icon="bi-house"),
    ShortcutSpec(key="core.notifications", name="Notifications", endpoint="core.all_notifications", icon="bi-bell"),
    ShortcutSpec(key="core.users", name="User Management", endpoint="core.user_settings", icon="bi-person", permission="users"),
    ShortcutSpec(key="core.groups", name="Group Management", endpoint="core.group_settings", icon="bi-people", permission="groups"),
    ShortcutSpec(key="core.system", name="System Settings", endpoint="core.system_settings", icon="bi-database", permission="system.update"),
    ShortcutSpec(key="core.api_keys", name="API Keys", endpoint="core.api_keys", icon="bi-key", permission="api_keys.manage"),
    ShortcutSpec(key="core.admin", name="Admin Panel", endpoint="core.admin", icon="bi-sliders2-vertical",
                 permission="system.admin", config_flag="ADMIN_PANEL"),
]
