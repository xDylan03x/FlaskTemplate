# Flask Template

This is an opinionated template for a Flask web application. It includes the necessary structure and functionality to get started with a Flask project.  
The project assumes the app will be used in a single-tenant environment.

## Features

- Authentication handled with Flask-Login and extras (2FA and password-less login) with email/text (with Twilio)
- User management with email-based accounts
- Permission-based access control with easy extendability
- User groups for easy group-based features
- Support for email, text, and in-app notifications
- Database integration using SQLAlchemy (PostgreSQL by default)
- Frontend styled with TailwindCSS 4 and DaisyUI (default themes included)
- Auditing and logging of user actions

## Structure

The application is structured into 'modules' (flask blueprints) for better organization.
Each module contains files for its own routes, forms, helper functions, decorators, permissions, settings, asynchronous jobs (to be used with
something like Celery), and templates (except for the API module).  
The user permissions and settings system is built with extendability in mind. It allows developers to add new features with minimal effort.

- The core module contains the application's base template (including assets like CSS, JS, and images) and account/system management functionality.
- The auth module handles user authentication and management.
- The api module provides API endpoints (like notifications).
- Other modules can be built out as needed.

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

---

## Getting Started

1. Clone the repository and create a Python virtual environment:

   ```sh
   python3 -m venv .venv
   source .venv/bin/activate
   make setup_project
   ```

   Python, Node.js/npm, and a running PostgreSQL server are needed. Git is used for cloning and the template update tools; running the app does not require Git or a `.git` directory. The setup command installs the locked dependencies and creates `.env` from `.env.example` if it does not already exist. On Windows, activate the environment with `.venv\Scripts\Activate.ps1` and use a shell with `make`, or run the installation commands from the Makefile individually.

2. Complete the [environment and service setup](#setting-up-your-environment) below. Configure SendGrid and Twilio Verify email before creating the administrator: `create_admin` enables 2FA for that account by default.
3. When ready, apply the database migrations and initialize the application:

   ```sh
   flask --app app db upgrade
   flask --app app update_app
   flask --app app create_admin
   ```

   The application loads `.env` automatically. `update_app` initializes system settings, including application identity and self-service registration. `create_admin` prompts for the initial administrator's name and email and grants every registered user capability, including permission to manage authentication policies. The authentication policies themselves use their defaults. The command generates a secure random 16-character password and prints it to the terminal after saving the account. Save this password for your first login. It does not update an account that already exists or change the application contact email. To synchronize defaults on existing users after adding registered settings or permissions, run `flask --app app update_users`.

4. Build the frontend assets:

   ```sh
   make tailwind
   make vite
   ```

5. Check configured services, then start the development server:

   ```sh
   flask --app app doctor
   flask --app app run --port 8080 --debug
   ```

   Open [http://localhost:8080](http://localhost:8080). Keep the chosen hostname consistent with your Google OAuth callback and storage CORS settings.

Run `make help` to see the available commands. `make git` fetches and merges template changes. `make update` also installs dependencies, rebuilds assets, applies database migrations, and synchronizes application defaults; review the Makefile before using it on an existing application.

### Authentication policies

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

### Remembered browsers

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

### Command-line administration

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

### API keys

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

### Service API

Bearer-authenticated routes under `/api/v1` support key introspection, selected
application settings, user lookup/provisioning and account lifecycle, preferences,
effective user permissions, group management/membership, and notifications.
Each action has its own API permission. Existing keys need explicit grants for
these routes; user permissions and browser sessions do not provide access.

The route catalog, JSON fields, and security behavior are documented in
[Service API](app/docs/content/core/service-api.md), also available in-app under
**Core → Service API**. User and group routes use numeric IDs and paginated lists.
Profile updates cannot write passwords, verification flags, or permissions.
Membership changes apply existing inherited permissions and authentication policies.
Notifications use the recipient's existing delivery preferences.

### Cloning The Repository
To make things easier in the future, you can set up your application repository
in a way that allows you to merge new updates from this template repository.
To do this, follow these steps:
1. Navigate to wherever you want to store this project and run `git clone git@github.com:xDylan03x/FlaskTemplate.git NEW_APP_NAME`
2. Navigate into the new directory and run `git remote rename origin template` to set the template repository as such.
3. Visit the GitHub website and make a new repository with the same name you used above. Then copy the SSH URL.
4. Run `git remote add origin SSH_URL` to set the new repository as the origin.
5. Lastly, run `git push -u origin master` to push the initial commit to your new repository.
From here, you can continue with step 1 of the "Getting Started" section above.

Whenever you want to pull in new updates from this template repository, run the following commands:
1. `git fetch template`
2. `git merge template/master`

Alternatively, run `make git` for those two steps, or `make update` for the full update workflow.

### Setting up Your Environment

Use `.env.example` for local development. For a new production installation, copy `.env.production.example` to `.env` and replace its placeholders. Keep `.env` out of source control; it is already ignored. The example files contain placeholder credentials and do not create any provider accounts or resources.

The database and secret key are the foundation. SendGrid provides account emails and email notifications; Twilio Verify provides 2FA codes, including email codes. Twilio Messaging provides ordinary text messages, and S3-compatible storage provides file uploads. Google login and Sentry are optional integrations, although the login page displays the Google button even when its credentials are empty. Leaving a service blank does not automatically hide or disable its related UI.

#### Application settings and secret key

| Variable | What to enter |
|----------|---------------|
| `SECRET_KEY` | A random, persistent secret used to sign sessions and protect forms. |

Application identity is stored in the database and can be edited on the System
Settings page: `application.name`, `application.abbreviation`,
`application.default_theme`, and `application.admin_email`. The admin email
receives feedback and appears as the contact address in documentation; it is
independent of the account email entered at the `create_admin` prompts.

In **System Settings → Application**, use **Show App Name in Header** and
**Show Logo In Header** to control each item independently.
Place your branding files in [`app/core/static/logo/`](app/core/static/logo/).
The app checks filenames in the order listed and uses the first match.

- Header logo — `logo.svg`, `logo.png`, `logo.webp`, `logo.jpg`, `logo.jpeg`
- Browser favicon — `favicon.ico`, `favicon.png`, `favicon.svg`

The header scales large logos down to fit the navbar height while preserving
their aspect ratio. Choose a logo width that fits alongside your navigation.

The favicon loads independently of the header settings. A missing asset is
omitted, so a logo-only header needs a logo file.
You'll probably want to leave the app name setting enabled unless your logo includes it.

For an existing installation, run `flask --app app update_app` with your old
environment values still present. Missing rows are initialized from `APP_NAME`,
`APP_ABBR`, `SITE_THEME`, and `ADMIN_EMAIL`; existing database values are preserved.
Afterward those variables can be removed from `.env`. The admin name is entered
only when creating an account and has no application setting.

Generate a secret locally and paste the result into `SECRET_KEY`:

```sh
python -c "import secrets; print(secrets.token_hex(32))"
```

Keep the same key across application workers and restarts. Production configuration refuses to start with an empty `SECRET_KEY`; development otherwise falls back to `dev_secret`.

#### PostgreSQL database

Create a PostgreSQL login role and a database owned by that role. With a local server running, execute these commands as a database administrator (add `-U postgres` if that is your administrator login):

```sh
createuser --pwprompt flask_template
createdb --owner=flask_template ft_dev
```

Set the connection URL using the password supplied to `createuser`:

```dotenv
DATABASE_URL="postgresql://flask_template:YOUR_URL_ENCODED_PASSWORD@localhost:5432/ft_dev"
```

URL-encode special characters in the username or password. For a hosted database, use its connection details and required TLS options, such as `?sslmode=require`. The database must exist before you apply migrations; migrations create the application's tables.

Both development and production require an explicit `DATABASE_URL`; there is no
fallback based on the application's abbreviation.

See PostgreSQL's [createuser](https://www.postgresql.org/docs/current/app-createuser.html) and [createdb](https://www.postgresql.org/docs/current/app-createdb.html) documentation for administrator connection options.

#### SendGrid: account emails and notifications

1. Create a [Twilio SendGrid account](https://signup.sendgrid.com/).
2. Verify the sender you will use for `FROM_EMAIL`. For a domain you control, set up domain authentication and add SendGrid's DNS records; for a development sender, complete Single Sender Verification. Use the resulting verified address in `FROM_EMAIL`.
3. Create an API key with **Mail Send** access. Add **Template Engine: Read** access so `flask --app app doctor` can validate the configured template. Save the key in `SENDGRID_API_KEY`.
4. Create a Dynamic Template, add a version, and make that version active. Copy its `d-...` template ID into `SENDGRID_EMAIL_TEMPLATE_ID`.

Set the template's subject to `{{subject}}`. The application supplies a minimal
content fragment in `body`, including the title, message paragraphs, optional
**View details** link, and sender attribution. It uses the application's system
font stack and compact typography, inheriting the surrounding text color. Your
SendGrid template controls branding, backgrounds, width, and outer spacing; the
fragment adds no card, border, background, or repeated application name. A basic
SendGrid HTML version can use:

```html
<!doctype html>
<html>
  <body>
    <div style="display:none">{{preheader}}</div>
    <div>{{{body}}}</div>
  </body>
</html>
```

Keep `{{{body}}}` in triple braces to preserve the application's HTML layout.
Message content is escaped before rendering, with paragraph spacing, line breaks,
and clickable URLs. Existing templates containing `{{{body}}}` receive the new
formatting automatically and can retain their own branding and layout. This
template handles welcome emails, magic links, password reset links,
and notifications. The separate Twilio Verify template below handles numeric 2FA codes.

Set the template's plain-text version to `{{{text_body}}}` to preserve literal
URLs and punctuation. The app also supplies
`app_name`, `title`, `message`, `author_name`, `author_email`, `action_url`, and
`action_label` for custom templates. Use escaped double braces for these text
fields. An omitted preheader defaults to a short excerpt of the message.

User-sent notification emails keep the verified application address as **From**,
show the author's display name and email beneath the message, and use their
email as **Reply-To**. System messages omit that attribution. SMS notifications
use `Application Name: Title`, followed by the message and optional URL, without
the email footer or verbose link labels. Message bodies are not truncated.

Root-relative notification links become full URLs for email and SMS, using the
current request's origin. Background jobs that send root-relative links must set
Flask's `SERVER_NAME` and `PREFERRED_URL_SCHEME` configuration, or pass an absolute
HTTP(S) URL. Web notification records retain their original content and links.

See [SendGrid sender verification](https://www.twilio.com/docs/sendgrid/ui/account-and-settings/verifying-your-account), [API keys](https://www.twilio.com/docs/sendgrid/ui/account-and-settings/api-keys), and [Dynamic Templates](https://www.twilio.com/docs/sendgrid/ui/sending-email/how-to-send-an-email-with-dynamic-templates).

#### Twilio: verification codes and text messages

1. Create a [Twilio account](https://www.twilio.com/try-twilio). Copy the Account SID (`AC...`) and Auth Token from the account console into `TWILIO_ACCOUNT_SID` and `TWILIO_AUTH_TOKEN`.
2. Create a **Verify Service**, give it your app's display name, and configure six-digit verification codes to match the code-entry forms. Put the service SID (`VA...`) in `TWILIO_SERVICE_SID`. This is a Verify Service SID, not a Messaging Service SID.
3. To support email 2FA, create a second active SendGrid Dynamic Template containing `{{twilio_code}}` in its body. Create a Verify email integration using the verified sender, a SendGrid API key, and that template ID, then associate it with your Verify Service. This template ID is configured in Twilio, not in `SENDGRID_EMAIL_TEMPLATE_ID`.
4. For ordinary text messages, obtain an SMS-capable Twilio phone number and complete any messaging setup required by Twilio for its use. Store it in `FROM_PHONE_NUMBER` in E.164 format, such as `+12025550123`. Replace the example file's placeholder number.
5. Configure the Verify channels and destination permissions needed for SMS and voice verification if you plan to offer those options.

The application uses Verify for email, SMS, voice, and authenticator-code verification. It uses Twilio Messaging separately for magic links, profile phone verification links, and text notifications. A Verify Service alone does not supply the number used by those ordinary texts.

Follow the official [Verify quickstarts](https://www.twilio.com/docs/verify/quickstarts) and [Verify email integration guide](https://www.twilio.com/docs/verify/email), including its SendGrid key permissions. The initial administrator uses email 2FA, so test that integration before relying on the administrator login.

#### File storage: Cloudflare R2 or another S3-compatible provider

The current storage client signs requests with `region_name="auto"`, matching Cloudflare R2. For R2:

1. In Cloudflare's R2 dashboard, create a bucket for this application and use its name as `S3_BUCKET_NAME`.
2. Create an R2 API token with **Object Read & Write** permissions limited to that bucket. Copy the generated S3 Access Key ID and Secret Access Key into `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`. These variable names are used by Boto3 even for R2 credentials.
3. Copy the provider's S3 API endpoint into `S3_UPLOAD_ENDPOINT_URL`, typically `https://<ACCOUNT_ID>.r2.cloudflarestorage.com`. Use the account endpoint, not a bucket URL or public website URL.

See Cloudflare's [S3 setup guide](https://developers.cloudflare.com/r2/get-started/s3/) and [token documentation](https://developers.cloudflare.com/r2/api/tokens/).

Browser uploads also require a bucket CORS policy. In the bucket settings, allow your application's origins and the upload/read methods:

```json
[
  {
    "AllowedOrigins": ["http://localhost:8080", "http://127.0.0.1:8080"],
    "AllowedMethods": ["GET", "HEAD", "PUT"],
    "AllowedHeaders": ["Content-Type"],
    "ExposeHeaders": ["ETag"],
    "MaxAgeSeconds": 3600
  }
]
```

Add your production HTTPS origin when deploying. Origins include the scheme and port and have no trailing path. Keep the bucket private: this app uploads and retrieves objects through presigned URLs, including files marked public within the application's database. See [R2 CORS configuration](https://developers.cloudflare.com/r2/buckets/cors/).

For AWS S3, create a bucket and grant the application principal the required bucket and object access, including `s3:ListBucket`, `s3:GetObject`, `s3:PutObject`, and `s3:DeleteObject`, scoped to the application bucket. Update the fixed `auto` region in both `get_s3_client()` and the S3 doctor check to the bucket's AWS region before using AWS S3. Setting an AWS endpoint alone does not change that region. Other S3-compatible providers may need the same adjustment. See [AWS presigned URL permissions](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html) and [S3 CORS configuration](https://docs.aws.amazon.com/AmazonS3/latest/userguide/enabling-cors-examples.html).

#### Google login (optional)

The login page automatically shows configured Google, Facebook, X, Apple, Microsoft, Slack, and LinkedIn
entries from `OAUTH2_PROVIDERS` when both `client_id` and `client_secret` are set. Buttons use
[DaisyUI's provider colors and logos](https://daisyui.com/components/button/#login-buttons).
The `twitter` key also uses X branding; an optional `name` overrides the button label. Configure each
provider's authorization URL, token URL, scopes, and user-info mapping to suit the existing OAuth callback,
which requires a verified email address.

1. Create a project in [Google Cloud Console](https://console.cloud.google.com/), then configure Google Auth Platform's branding, audience, and requested data access. This app requests the `email` scope.
2. If the app is in testing mode with an external audience, add the accounts that will test login as test users.
3. Create an OAuth client with application type **Web application**. Register the exact callback URLs you use:

   ```text
   http://localhost:8080/auth/oauth/callback/google
   http://127.0.0.1:8080/auth/oauth/callback/google
   https://app.example.com/auth/oauth/callback/google
   ```

4. Copy the client ID and client secret into `OAUTH2_GOOGLE_CLIENT_ID` and `OAUTH2_GOOGLE_CLIENT_SECRET`. Replace the production example hostname with your real hostname.

The callback is built from the request's hostname and scheme. An existing app account with the same email is required; Google login does not create an account automatically. See [Google's OpenID Connect setup documentation](https://developers.google.com/identity/openid-connect/openid-connect).

#### Sentry error monitoring (optional)

Create a Python/Flask project in Sentry and copy its project DSN into `SENTRY_DSN`. The DSN is a project client key, not a personal API auth token. Leaving it blank skips Sentry initialization. The application already initializes the installed SDK when this value is present. See [Sentry project client keys](https://docs.sentry.io/api/projects/create-a-new-client-key/).

#### Environment, hostnames, proxy, and server settings

| Variable | Purpose and setup |
|----------|-------------------|
| `FLASK_ENV` | Use `development` locally and `production` in production. This controls application configuration; use `--debug` separately for Flask's development server. |
| `BYPASS_AUTHENTICATION` | Set `true` to log in with an eligible account's email and leave the password blank. Only works when `FLASK_ENV=development`; skips password checks and 2FA and flashes a warning after login. Defaults to `false`. |
| `ADMIN_PANEL` | Enables the diagnostic/admin panel when `true`; the production example uses `false`. Access also requires the relevant user permission. |
| `TRUSTED_HOSTS` | Comma-separated accepted hostnames, without schemes or paths, such as `localhost:8080,127.0.0.1:8080` or `app.example.com`. Whitespace and empty entries are ignored. Production requires at least one hostname; missing or empty values use localhost defaults in development. Keep this aligned with the URLs people use. |
| `BEHIND_PROXY` | Set `true` only when the app is behind one trusted reverse proxy that supplies forwarding headers. The app applies ProxyFix for one proxy hop. Use `false` for direct local access. |
| `APP_PORT` | Gunicorn's local bind port. The Flask development server still needs its own `--port` argument. |
| `GUNICORN_WORKERS` | Number of worker processes; example value `2`. |
| `GUNICORN_THREADS` | Threads per worker; example value `4`. |
| `GUNICORN_TIMEOUT` | Worker timeout in seconds; example value `60`. |
| `GUNICORN_GRACEFUL_TIMEOUT` | Graceful restart/shutdown timeout in seconds; example value `30`. |
| `GUNICORN_KEEPALIVE` | Keep-alive timeout in seconds; example value `5`. |

For production, configure your domain, DNS, HTTPS, and reverse proxy before using the production callback URLs and CORS origins. Export the server settings before Gunicorn reads its configuration. For a trusted `.env` file containing the example's shell-compatible assignments, a POSIX shell can use:

```sh
set -a
. ./.env
set +a
gunicorn --config gunicorn.conf.py wsgi:app
```

Gunicorn binds to `127.0.0.1:$APP_PORT`; the reverse proxy forwards traffic to that port. Use your deployment platform's secret/environment configuration instead of sourcing a file when available.

#### Checking the completed setup

Run `flask --app app doctor` after configuring the database and providers. It checks database connectivity, Twilio account/service/number access, SendGrid key/template access, and storage bucket access. A successful check does not test browser CORS, OAuth callbacks, or actual message delivery; verify those through the application's registration, login, and upload flows.

Common setup failures:

- **Email 2FA fails:** In Twilio Console, open the Verify Service matching
  `TWILIO_SERVICE_SID` and check that its **Email** tab has the SendGrid integration
  selected. Verify uses the sender, API key, and active code template configured in
  that integration. The Flask server log records Twilio's numeric error code for
  rejected requests. Look up the code in the [Verify error codes](https://www.twilio.com/docs/verify/api/error-codes).
- **A magic-link email fails to send:** Check the app's `FROM_EMAIL`,
  `SENDGRID_API_KEY`, and `SENDGRID_EMAIL_TEMPLATE_ID`. These settings control
  email sent directly by the app, including magic links.
- **Welcome emails are missing:** Confirm the sender is verified, the app template version is active, and the API key can send mail.
- **Google reports a redirect mismatch:** Compare the full callback URL, including scheme, host, port, and path, with the OAuth client's registered URLs.
- **Uploads fail in the browser:** Check CORS origins, bucket permissions, endpoint, and the signing region. A successful bucket check alone does not prove a browser upload can complete.
- **The app rejects the hostname:** Add the actual hostname to `TRUSTED_HOSTS` and check reverse-proxy forwarding settings.

---

## AI Disclaimer
Some of the code in this repository was generated with AI. This includes (non-comprehensively):
- Some portions of this `README.md` file
- Uppy uploader script (`uploader.js`)
- Some portions of the `commands.py` file and supporting items
- Large portions of the `flask_audit.py` extension
- Some portions of the admin page
