# Developer Guide

- [Application structure](#application-structure)
- [Extending modules](#extending-modules)
  - [Declaring module settings](#declaring-module-settings)
  - [Restricting settings by permission](#restricting-settings-by-permission)
  - [Hidden settings and user permissions](#hidden-settings-and-user-permissions)
  - [Declaring speed dial shortcuts and actions](#declaring-speed-dial-shortcuts-and-actions)
- [Authentication policies](#authentication-policies)
- [Remembered browsers](#remembered-browsers)
- [Command-line administration](#command-line-administration)
- [API keys](#api-keys)
- [Service API](#service-api)

## Application structure

The application is structured into 'modules' (flask blueprints) for better organization.
Each module contains files for its own routes, forms, helper functions, decorators, permissions, settings, asynchronous jobs (to be used with
something like Celery), and templates (except for the API module).  
The user permissions and settings system is built with extendability in mind. It allows developers to add new features with minimal effort.

- The core module contains the application's base template (including assets like CSS, JS, and images) and account/system management functionality.
- The auth module handles user authentication and management.
- The api module provides API endpoints (like notifications).
- Other modules can be built out as needed.

## Extending modules

### Declaring module settings

Keep user and system declarations together in a module's `settings.py`:

```python
from app.extensions.flask_settings import SettingSpec

settings = [
    SettingSpec(key="Compact View", group="Preferences", default=False),
    SettingSpec(key="Enabled", group="Exports", default=True, scope="system"),
    SettingSpec(key="Last Export", group="Exports", default="", scope="system", hidden=True),
    SettingSpec(key="Dismissed Tip", group="Preferences", default=False, hidden=True),
]
```

Describe the module in `module.py` and reference those declarations:

```python
from app.extensions.flask_settings import ModuleSpec
from .settings import settings

module = ModuleSpec(name="Website Additions", description="Reporting and exports.", settings=settings, version="1.0.0")
```

Register it with `sm.register_module(module, blueprint=reports)` in the module's
existing `__init__.py`, after creating its blueprint and before importing routes.
The module name is a display label and can include spaces and capitalization;
it does not need to match the directory or blueprint name. The admin panel shows
its name, description, and optional version beside the blueprint's technical details.

Both user and system keys use their group (`preferences.compact_view`,
`exports.enabled`). Settings are grouped across modules and must be unique
within their scope; they do not carry module ownership. Use `sm.all()` for user
definitions and `sm.all(scope="system")` for system definitions; `get` and
`grouped` accept the same scope argument. Inspect module metadata and its
declaration list with `sm.get_module("Website Additions")` or `sm.all_modules()`.

Read and write system values with `sm.system_setting("exports.enabled")` and
`sm.set_system_setting("exports.enabled", False)`. Templates can use
`system_setting(...)` alongside `user_setting(...)`. Missing system rows use
the declared default; saved values take precedence. Boolean defaults produce
checkboxes and string defaults produce text fields on the system settings page.

Run `flask --app app update_app` to insert missing system defaults and
`flask --app app update_users` to add missing user defaults. Neither overwrites
saved settings. The three original system settings retain their database keys
through `storage_key`, so both their old bare names and new group-prefixed names
access the same saved values. New settings normally omit `storage_key`.
Environment and deployment settings remain in `config.py`.

### Restricting settings by permission

Set `permission="users.update"` or `permission="users"` on a `SettingSpec` to control
who can see and change it in the web settings forms. The generated system form applies
the check automatically. In a hand-written settings form, use `can_manage_setting(key)`
in Jinja and `sm.can_manage(key)` in the POST handler, before writing the value.
Trusted application code can still read and use the setting. Service API and CLI
access follow their own permission and operator rules.

### Hidden settings and user permissions

Set `hidden=True` on a `SettingSpec` to omit it from generated web management
forms. User settings forms are manually defined, so the flag is metadata for
user settings until those forms use the filtered registry. User permissions can
also be hidden from user and group management:

```python
from app.extensions.flask_permissions import PermissionSpec

permissions = [
    PermissionSpec(action="Run", group="Internal Jobs", default=False, hidden=True),
]
```

Hidden user permissions are omitted from permission controls, group permission
counts, and web conflict warnings. Saving a generated web management form cannot
change hidden system settings or user permissions, even if their fields are
included in a crafted request.
Hidden entries remain registered: defaults, storage aliases, programmatic
updates, permission inheritance, and authorization checks still work normally.
Navigation links continue to follow those authorization checks.

Both managers exclude hidden entries by default in `all()` and `grouped()`;
hidden-only groups are omitted. Pass `include_hidden=True` when the full registry
is needed, for example `sm.grouped(scope="system", include_hidden=True)` or
`pm.all(include_hidden=True)`. Internal initialization, validation, and updates
include hidden entries explicitly so they continue to function normally. CLI and API
behavior, including API permission management, is unchanged. Existing specs
remain visible by default; no database migration is required.

### Declaring speed dial shortcuts and actions

Declare navigation shortcuts in a module's `shortcuts.py`:

```python
from app.extensions.flask_shortcuts import ShortcutSpec

shortcuts = [
    ShortcutSpec(
        key="reports.monthly",
        name="Monthly Report",
        endpoint="reports.summary",
        icon="bi-bar-chart",
        values={"period": "monthly"},
    ),
]
```

In the module's `__init__.py`, call `register_many` as you would for permissions:

```python
from app import shortcuts as shortcut_manager
from .shortcuts import shortcuts

shortcut_manager.register_many(shortcuts)
```

Use stable, globally unique keys so saved preferences survive display name and route changes.
Keys start with a lowercase letter and can contain lowercase letters, digits, dots,
underscores, and hyphens. The registry builds links using Flask's
`url_for(endpoint, **values)`. For a protected destination, set `permission` to the same
key or group used by `require_permission` on the route, such as `users.update` or `users`.
An optional `config_flag` names a Flask config key that must be enabled. Users can pick up
to four shortcuts under **Account Settings → Application**. If access to a saved
shortcut is lost, it is hidden from the dial and becomes available again when access returns.

For a page-specific action, import the macro and override `speed_dial_actions` in a template
that extends the base layout:

```jinja
{% extends 'base.html' %}
{% from 'macros/speed-dial.html' import speed_dial_action %}

{% block speed_dial_actions %}
    {{ super() }}
    {{ speed_dial_action('Print', 'bi-printer', 'window.print()') }}
{% endblock %}
```

The third argument is a developer-defined JavaScript `onclick` handler. Use trusted template
code for this argument. A page with an action displays the dial even if the user has no
saved shortcuts.

## Authentication policies

Users and groups have a separate **Authentication Policies** section in their editors.
Changing it requires **Users – Update Authentication Policies**, in addition to access
to the editor. All four policies default to disabled:

- **2FA Required** (`authentication_policies.2fa_required`): require a second factor on
  every password login. When disabled, the user's existing 2FA preference applies.
- **Unknown Device Requires 2FA** (`authentication_policies.unknown_device_requires_2fa`):
  require a second factor on untrusted devices for password, magic-link, and OAuth logins.
- **2FA Applies to Alternative Login Methods**
  (`authentication_policies.2fa_applies_to_alternative_login_methods`): extend Required
  or the personal 2FA preference to magic-link and OAuth logins.
- **Password Breach Checking** (`authentication_policies.password_breach_checking`):
  require the existing password breach check on password logins. It warns about
  compromised passwords without blocking login.

Group policies use **Not defined**, **Enabled**, and **Disabled**. Group definitions
supersede individual policy values; Enabled wins between groups. A disabled policy
removes the requirement and lets the user choose their personal setting. Inherited user controls
are locked and show their source groups. Required locks the personal 2FA checkbox
without overwriting the saved preference. Policies are preserved during account
lockdown and apply at subsequent login completion, including pending attempts;
existing authenticated sessions are not terminated.

Security settings include independent preferences for unknown-device 2FA and applying
2FA to alternative login methods. Both default to off. The alternative-login control
appears when 2FA is enabled or the alternative-login policy requires it; hiding it
preserves its saved value. Each enabled policy checks and locks its matching setting,
without overwriting the personal preference. Password breach checking keeps its
existing personal default of on. Run `update_users` to initialize missing settings
and the new policy; these additions need no further schema changes.

Magic links sent by email exclude Email as a second factor. Links sent by text
exclude both Text and Call. Delivery choices that cannot satisfy required 2FA are
removed before sending; eligibility is checked again when the link is used.
Welcome links, phone verification, password resets, impersonation, and development
bypass retain their special handling.

**Upgrading:** create and apply your database migration before running the updated
application. On `login_token`, add `two_factor_verified` as a non-null Boolean,
backfilling existing rows to false, and nullable `magic_link_channel` as `VARCHAR(16)`.
Remove `risk_score`, its index, and `risk_assessment`; risk-score logic has been removed.
Legacy issued magic links without a delivery channel are rejected; request new links.
No migration is supplied or run by this feature.

Run `flask --app app update_users` to initialize missing policy and permission defaults.
Existing administrators are not granted policy management automatically. Grant it explicitly:

```sh
flask --app app tools permissions set admin@example.com users.update_authentication_policies allow
```

New initial administrators created with `create_admin` receive this permission.
Existing CLI permission commands also inspect and edit policy keys, including group
`allow`, `deny`, and `unset` definitions.

## Remembered browsers

Device recognition uses the existing UUIDv4 `UserDevice.uuid36` as a public selector,
paired with a separate random 32-byte secret in a browser cookie. Only the secret's
SHA-256 hash is saved on the server. Device lookup checks the account, selector,
server-side expiry, and secret hash; User-Agent is descriptive metadata rather than
proof of device identity. The existing strict-login bot check still uses User-Agent.

Cookies are account-specific (`device_<user_id>`), HttpOnly, host-only, SameSite=Lax,
and scoped to `/`. HTTPS and non-development environments use Secure cookies with
an `__Host-` prefix. Plain HTTP development uses the unprefixed cookie without Secure
so local testing works. Browser credentials expire after 30 days and are not silently
extended by ordinary logins. Expiry affects recognition at the next login; it does
not terminate an already authenticated session. Account switching and impersonation retain independent
credentials for each account.

A newly registered browser is untrusted until the user trusts it after successful 2FA
or through the existing device-management settings. The existing welcome-link
onboarding exception is preserved. Trust only affects unknown-device checks; the
Required policy and enabled every-login preference still require 2FA. Ordinary logout
clears the login/remember cookie while retaining browser recognition. Rotating the
user's login identity (password change/reset, account setup, lockdown, deletion, or
applicable CLI changes) clears all saved device hashes, expirations, and trust flags.
Expired/inactive device records cannot be reactivated in the management page; the
browser must register again. Historical records remain available.

**Migration required before running this update:** add these nullable columns to
`user_device` using your own migration:

- `secret_hash`: `VARCHAR(64)`, nullable.
- `credential_expires_at`: timezone-aware timestamp, nullable.

The UUID column already exists and needs no replacement. Leave both new fields NULL
on existing rows: legacy User-Agent-only records must not inherit credential-based
trust. On their next login, browsers register a fresh credential and complete 2FA if
their effective policies/settings require it. Do not backfill secrets from UUIDs or
User-Agent strings. No migration is created or run by this change.

The cookie proves possession of a browser credential, not physical hardware identity.
A copied full cookie can be replayed until expiry or revocation; knowing a UUID or
reading the stored hash alone is insufficient.

## Command-line administration

Use `flask --app app tools --help` to explore the `settings`, `users`,
`permissions`, and `groups` command families. Each group also displays help when
run without a subcommand. These commands operate through your configured
database connection; they do not require a web login.

```sh
flask --app app tools settings list
flask --app app tools settings set application.name "My Application"
flask --app app tools users list --include-deleted
flask --app app tools users show person@example.com
flask --app app tools users update person@example.com --name "Alex Smith"
flask --app app tools users reset-password person@example.com
flask --app app tools permissions list person@example.com
flask --app app tools permissions set person@example.com users.create allow
flask --app app tools groups list
flask --app app tools groups update "Support Team" --description "Customer support"
flask --app app tools groups permissions set "Support Team" users.create allow
flask --app app tools groups members add "Support Team" person@example.com
```

Users accept a numeric ID or exact email; groups accept a numeric ID or an
unambiguous exact name. IDs remain stable after email/password changes. Settings
accept registered keys and existing storage aliases; listing shows canonical
keys, effective values, and whether each value is saved or a default. Omitting a
setting value prompts for it. User/group updates prompt for their fields when no
options are supplied; otherwise they change only the supplied fields.

Password resets generate and print a secure password, or accept a hidden,
confirmed password with `--prompt`. `users verify` verifies email and any existing
phone number without changing status. `users disable` preserves verification
and permissions, and `users enable` makes a non-deleted account active. Email
changes preserve verification. Email changes, password resets, disabling, and
deletion invalidate existing sessions and outstanding login tokens.

`users delete` soft-deletes an account. `users recover` restores it as disabled,
retaining settings, permissions, and group memberships without reviving old
access. Group permission values are `allow`, `deny`, or `unset`; they remain live
inherited definitions. User permission output distinguishes direct, inherited,
and effective values, including group conflicts. Membership `add`/`remove`
commands leave other members unchanged and tolerate repeated operations.
Changes are audited as CLI actions, and passwords are excluded from audit logs.

The admin panel's **Audit Log** browser lists events newest first, with filters for the user who performed
the action and the event type. Filters apply on selection; click an event name to see the full record. Access requires `ADMIN_PANEL=true`
and the `system.admin` permission; CLI, system, anonymous, and historical user events are included.

## API keys

Shared service credentials are managed under **System Settings → API Keys** by
users with `api_keys.manage`. New initial administrators receive this permission.
For an existing administrator, grant it explicitly:

```sh
flask --app app tools permissions set admin@example.com api_keys.manage allow
```

Generate and apply the database migration for `APIKey` and `APIKeyPermission`
before using this feature. Keys record their creator but remain independent of
that user's account. CLI-created keys show CLI as their creator.

New keys start with no grants. The **Full Control** button toggles all currently
registered API permission checkboxes; individual permissions remain editable.
Saved keys do not gain future permissions automatically.
The complete credential is shown only after creation or rotation. Rotation retains
one previous credential for seven days, capped by the key's expiration. Rotating
again replaces that previous credential. Revocation permanently disables both.
Expiration dates include the selected day in UTC; changing expiration can renew
an expired key. Revoked keys cannot be renewed.

```sh
flask --app app tools permissions list --scope api
flask --app app tools api-keys create --name "Partner app"
flask --app app tools api-keys create --name "Reader" --permission users.read --expires 2027-12-31
flask --app app tools api-keys create --name "Integration" --preset full-control
flask --app app tools api-keys list
flask --app app tools api-keys show 1
flask --app app tools api-keys rotate 1
flask --app app tools api-keys revoke 1
```

Existing-key commands accept a numeric ID or UUID. Only create and rotate print
the full credential. Custom grants use repeated `--permission` flags; these
cannot be combined with `--preset full-control`.

Register permissions with `scope="api"` in a blueprint's permission registration,
then protect new service routes using the existing permission decorator:

```python
from app import pm
from app.api.helper import current_api_key, token_required
from app.extensions.flask_permissions import PermissionSpec, require_permission

pm.register(PermissionSpec(action="Read", group="Widgets", scope="api"))

@apiv1.route('/widgets')
@token_required
@require_permission('widgets.read', scope='api')
def widgets():
    return {'key_id': current_api_key.uuid36}
```

Clients send `Authorization: Bearer <key>`. Missing/invalid keys return JSON 401;
insufficient permissions return JSON 403. Browser sessions do not authenticate
service routes. Keep `@token_required` above the permission decorator. Existing
permissions default to user scope, and names can exist independently in each scope.
Existing uploads, files, and notifications retain their current authentication.

The API key audit explorer uses the existing audit UI and works with
`ADMIN_PANEL=false`. It records key management and outcomes of requests reaching
`@token_required`, including rejected authentication and permissions. Events contain
the route template, method, response status, source IP, and known key identity;
headers, query strings, bodies, full keys, and key digests are excluded. Last-used
time records valid authentication, including subsequent permission denial.
Audit persistence retains the existing best-effort error handling.

## Service API

Bearer-authenticated routes under `/api/v1` support key introspection, selected
application settings, user lookup/provisioning and account lifecycle, preferences,
effective user permissions, group management/membership, and notifications.
Each action has its own API permission. Existing keys need explicit grants for
these routes; user permissions and browser sessions do not provide access.

The route catalog, JSON fields, and security behavior are documented in
[Service API](../app/docs/content/core/service-api.md), also available in-app under
**Core → Service API**. User and group routes use numeric IDs and paginated lists.
Profile updates cannot write passwords, verification flags, or permissions.
Membership changes apply existing inherited permissions and authentication policies.
Notifications use the recipient's existing delivery preferences.
