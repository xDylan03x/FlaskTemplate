from ..extensions.flask_settings import SettingSpec

SHORTCUT_SLOTS = ('shortcut_1', 'shortcut_2', 'shortcut_3', 'shortcut_4')

settings = [
    SettingSpec(key="Two Factor Auth", group="Security", description="Enable two factor authentication", default=False),
    SettingSpec(key="Unknown Device Requires 2FA", group="Security", description="Require two-factor authentication on untrusted devices", default=False),
    SettingSpec(key="2FA Applies to Alternative Login Methods", group="Security", description="Apply two-factor authentication to magic-link and OAuth logins", default=False),
    SettingSpec(key="Password Breach Check", group="Security", description="Check for password breaches", default=True),
    SettingSpec(key="Security Alerts via Email", group="Notifications", description="Receive security alerts via email", default=True),
    SettingSpec(key="Security Alerts via Text", group="Notifications", description="Receive security alerts via text", default=False),
    SettingSpec(key="Theme", group="Preferences", description="Appearance of the application", default="light"),
    *(SettingSpec(key=f"Shortcut {number}", group="Preferences", description=f"Speed dial shortcut {number}")
      for number in range(1, len(SHORTCUT_SLOTS) + 1)),
    SettingSpec(key="Name", group="Application", description="Application name shown in pages and messages.", default="Unnamed App", scope="system"),
    SettingSpec(key="Abbreviation", group="Application", description="Short application name shown in page titles.", default="UA", scope="system"),
    SettingSpec(key="Show App Name in Header", group="Application", description="Display the application name in the header.", default=True, scope="system"),
    SettingSpec(key="Show Logo In Header", group="Application", description="Display the logo from the static logo directory when available.", default=False, scope="system"),
    SettingSpec(key="Default Theme", group="Application", description="Default appearance when a user has not chosen a theme.", default="light", scope="system"),
    SettingSpec(key="Admin Email", group="Application", description="Contact address shown in documentation and used for feedback.", default="", scope="system"),
    SettingSpec(key="Enable Feedback", group="Application", description="Allow users to submit feedback.", default=True, scope="system", storage_key="application.enable_bug_reports"),
    SettingSpec(key="Allow Account Creation", group="Authentication", description="Allow users to create an account (does not affect account creation in the user management tab).", default=True, scope="system", storage_key="allow_account_creation"),
    SettingSpec(key="Strict Login", group="Authentication", description="Block users from signing in with suspicious user agents.", default=True, scope="system", storage_key="strict_login"),
]
