# Getting Started

- [Quick setup](#quick-setup)
- [Cloning the repository](#cloning-the-repository)
- [Setting up your environment](#setting-up-your-environment)
  - [Application settings and secret key](#application-settings-and-secret-key)
  - [PostgreSQL database](#postgresql-database)
  - [SendGrid](#sendgrid-account-emails-and-notifications)
  - [Twilio](#twilio-verification-codes-and-text-messages)
  - [File storage](#file-storage-cloudflare-r2-or-another-s3-compatible-provider)
  - [Google login](#google-login-optional)
  - [Sentry error monitoring](#sentry-error-monitoring-optional)
  - [Environment, hostnames, proxy, and server settings](#environment-hostnames-proxy-and-server-settings)
  - [Checking the completed setup](#checking-the-completed-setup)
- [Updating from the template](#updating-from-the-template)

## Quick setup

1. Clone the repository and create a Python virtual environment:

   ```sh
   python3 -m venv .venv
   source .venv/bin/activate
   make setup_project
   ```

   Python, Node.js/npm, and a running PostgreSQL server are needed. Git is used for cloning and the template update tools; running the app does not require Git or a `.git` directory. The setup command installs the locked dependencies and creates `.env` from `.env.example` if it does not already exist. On Windows, activate the environment with `.venv\Scripts\Activate.ps1` and use a shell with `make`, or run the installation commands from the Makefile individually.

   To configure a Git remote for template updates, see [Cloning the repository](#cloning-the-repository).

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

Run `make help` to see the available commands.

## Cloning the repository

To make things easier in the future, you can set up your application repository
in a way that allows you to merge new updates from this template repository.
To do this, follow these steps:

1. Navigate to wherever you want to store this project and run `git clone git@github.com:xDylan03x/FlaskTemplate.git NEW_APP_NAME`
2. Navigate into the new directory and run `git remote rename origin template` to set the template repository as such.
3. Visit the GitHub website and make a new repository with the same name you used above. Then copy the SSH URL.
4. Run `git remote add origin SSH_URL` to set the new repository as the origin.
5. Lastly, run `git push -u origin master` to push the initial commit to your new repository.

Continue with [Quick setup](#quick-setup).

## Setting up your environment

Use `.env.example` for local development. For a new production installation, copy `.env.production.example` to `.env` and replace its placeholders. Keep `.env` out of source control; it is already ignored. The example files contain placeholder credentials and do not create any provider accounts or resources.

The database and secret key are the foundation. SendGrid provides account emails and email notifications; Twilio Verify provides 2FA codes, including email codes. Twilio Messaging provides ordinary text messages, and S3-compatible storage provides file uploads. Google login and Sentry are optional integrations, although the login page displays the Google button even when its credentials are empty. Leaving a service blank does not automatically hide or disable its related UI.

### Application settings and secret key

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
Place your branding files in [`app/core/static/logo/`](../app/core/static/logo/).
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

### PostgreSQL database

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

### SendGrid: account emails and notifications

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

### Twilio: verification codes and text messages

1. In your [Twilio account](https://www.twilio.com/try-twilio), copy the Account SID (`AC...`) to `TWILIO_ACCOUNT_SID`. For deployments with passkeys disabled, create one [Restricted API key](https://www.twilio.com/docs/iam/api-keys/restricted-api-keys) in US1 per deployment and grant the permissions listed below. For deployments with passkeys enabled, use a Standard key as described under [Passkey management](#passkey-management). Save the key's SID (`SK...`) and secret as `TWILIO_API_KEY_SID` and `TWILIO_API_KEY_SECRET` in the deployment's runtime environment.
2. Set `TWILIO_SERVICE_SID` to your Verify Service SID (`VA...`). For a new setup, create a **Verify Service** with the app's display name and six-digit codes. When switching an existing deployment to an API key, keep its Account SID and Verify Service SID to preserve authenticator enrollments.
3. To support email 2FA, create a second active SendGrid Dynamic Template containing `{{twilio_code}}` in its body. Create a Verify email integration using the verified sender, a SendGrid API key, and that template ID, then associate it with your Verify Service. This template ID is configured in Twilio, not in `SENDGRID_EMAIL_TEMPLATE_ID`.
4. For ordinary text messages, obtain an SMS-capable Twilio phone number and complete any messaging setup required by Twilio for its use. Store it in `FROM_PHONE_NUMBER` in E.164 format, such as `+12025550123`. Replace the example file's placeholder number.
5. Configure the Verify channels and destination permissions needed for SMS and voice verification if you plan to offer those options.

| Twilio permission | Used for |
| --- | --- |
| `twilio/verify/verification/create` | Send email, SMS, and voice codes |
| `twilio/verify/verification-check/create` | Check email, SMS, and voice codes |
| `twilio/verify/factor/create`, `twilio/verify/factor/update` | Enroll and confirm an authenticator |
| `twilio/verify/challenge/create` | Check authenticator codes |
| `twilio/messaging/messages/create` | Send ordinary SMS |
| `twilio/verify/service/read` | Read the configured service in `flask doctor` |

See Twilio's [Verify permissions](https://docs-resources.prod.twilio.com/documents/Twilio_Restricted_API_Keys_Permissions_-_Verify_Permissions.pdf) and [Messaging permissions](https://docs-resources.prod.twilio.com/documents/Twilio_Restricted_API_Keys_Permissions_-_Messaging_Permissions.pdf). For an existing app, add the new variables before upgrading, then remove `TWILIO_AUTH_TOKEN` from that deployment's runtime configuration once the new key is verified.

The application uses Verify for email, SMS, voice, and authenticator-code verification. It uses Twilio Messaging separately for magic links, profile phone verification links, and text notifications. A Verify Service alone does not supply the number used by those ordinary texts.

Follow the official [Verify quickstarts](https://www.twilio.com/docs/verify/quickstarts) and [Verify email integration guide](https://www.twilio.com/docs/verify/email), including its SendGrid key permissions. The initial administrator uses email 2FA, so test that integration before relying on the administrator login.

#### Passkey management

Passkeys are off by default. Use a Standard Twilio API key for deployments that enable them. A Restricted key failed in testing, so a Standard key appears to be required for the Verify passkey endpoints. Set `TWILIO_API_KEY_SID` and `TWILIO_API_KEY_SECRET` to the Standard key's credentials. [Twilio API key types](https://www.twilio.com/docs/iam/api-keys#types-of-api-keys)

In [Twilio Verify](https://www.twilio.com/docs/verify/api/service), update the existing service identified by `TWILIO_SERVICE_SID` with your relying party domain, name, and exact HTTPS origin. The same service continues to handle verification codes and authenticator apps. Set `ENABLE_PASSKEYS="true"` in staging and test enrollment, sign-in, and removal before enabling it in production.

Users can manage their passkeys under **Account Settings → Security → Passkeys** after a fresh login. Choose **Add Passkey** to open the setup page. Enrollment requires a browser with native WebAuthn JSON support. Enrolled users can choose **Log In With A Passkey** or select **Passkey** when prompted for a second factor. When a passkey sign-in requires 2FA under the account’s policy, the user chooses a different method for the second factor.

Setting `ENABLE_PASSKEYS="false"` disables passkey management, sign-in, and 2FA. Stored enrollments are retained for use if passkeys are enabled again with the same Verify service.

If a user enrolled a passkey on a different Verify service, they must add a passkey on the current service to use it for sign-in or 2FA. They can remove the old passkey on the Passkeys page while the deployment’s API key can access its original service.

### File storage: Cloudflare R2 or another S3-compatible provider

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

### Google login (optional)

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

### Sentry error monitoring (optional)

Create a Python/Flask project in Sentry and copy its project DSN into `SENTRY_DSN`. The DSN is a project client key, not a personal API auth token. Leaving it blank skips Sentry initialization. The application already initializes the installed SDK when this value is present. See [Sentry project client keys](https://docs.sentry.io/api/projects/create-a-new-client-key/).

### Environment, hostnames, proxy, and server settings

| Variable | Purpose and setup |
|----------|-------------------|
| `FLASK_ENV` | Use `development` locally and `production` in production. This controls application configuration; use `--debug` separately for Flask's development server. |
| `BYPASS_AUTHENTICATION` | Set `true` to log in with an eligible account's email and leave the password blank. Only works when `FLASK_ENV=development`; skips password checks and 2FA and flashes a warning after login. Defaults to `false`. |
| `ADMIN_PANEL` | Enables the diagnostic/admin panel when `true`; the production example uses `false`. Access also requires the relevant user permission. |
| `TRUSTED_HOSTS` | Comma-separated accepted hostnames, without schemes or paths, such as `localhost:8080,127.0.0.1:8080` or `app.example.com`. Whitespace and empty entries are ignored. Production requires at least one hostname; missing or empty values use localhost defaults in development. Keep this aligned with the URLs people use. |
| `BEHIND_PROXY` | Set `true` only when Flask is reachable exclusively through a trusted reverse proxy that controls the forwarding headers. Use `false` for direct access. |
| `PROXY_X_FOR_HOPS` | Number of trusted proxy hops represented in `X-Forwarded-For` when `BEHIND_PROXY` is `true`. Defaults to `1`. Login history uses the resolved client address. The app trusts one hop for forwarded scheme, host, and port. |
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

#### Client IPs with Cloudflare and Coolify

For a proxied Cloudflare DNS record with Coolify's Traefik as the origin proxy, Cloudflare forwards the visitor's IP and Traefik appends Cloudflare's IP to `X-Forwarded-For`. With the default one-hop setting, Flask sees the Cloudflare IP. See [Cloudflare's forwarding header reference](https://developers.cloudflare.com/fundamentals/reference/http-headers/#x-forwarded-for).

1. In Coolify, open **Servers → your server → Proxy → Configuration**. On each Traefik entry point that serves the app through Cloudflare, set `forwardedHeaders.trustedIPs` to the current Cloudflare IPv4 and IPv6 ranges and keep `forwardedHeaders.insecure` disabled. For example, add `--entrypoints.https.forwardedheaders.trustedips=<comma-separated Cloudflare CIDRs>` to the proxy's Compose `command` list for the `https` entry point. Save the configuration and restart the proxy. [Coolify proxy configuration](https://coolify.io/docs/core/networking/proxy/traefik/overview), [Traefik forwarding headers](https://doc.traefik.io/traefik/reference/install-configuration/entrypoints/#forwarded-headers), [Cloudflare IP ranges](https://www.cloudflare.com/ips/)
2. When all requests for the app pass through both Cloudflare and Traefik, set `BEHIND_PROXY="true"` and `PROXY_X_FOR_HOPS="2"` in the app's runtime environment. Keep the app port private and restrict access to the app's origin route to Cloudflare. With a single reverse proxy, including Coolify with a DNS-only Cloudflare record, keep the hop count at `1`.
3. Redeploy the app, sign in through the public hostname, and check **Account Settings → Security → Login History** for the visitor IP on the new entry. Earlier entries show the address recorded at the time.

### Checking the completed setup

Run `flask --app app doctor` after configuring the database and providers. It checks database connectivity, whether the Twilio API key can read the configured Verify service in the configured account, SendGrid key/template access, and storage bucket access. Verify SMS delivery, email, SMS and voice code delivery and checks, and authenticator setup and login separately. Test browser CORS and OAuth callbacks through the application's registration, login, and upload flows.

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

## Updating from the template

Whenever you want to pull in new updates from this template repository, run the following commands:

1. `git fetch template`
2. `git merge template/master`

`make git` fetches and merges template changes. `make update` also installs dependencies, rebuilds assets, applies database migrations, and synchronizes application defaults; review the Makefile before using it on an existing application.
