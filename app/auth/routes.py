from time import time
from urllib.parse import urlencode
from uuid import uuid4
import requests
from python_http_client.exceptions import HTTPError as SendGridHTTPError
from twilio.base.exceptions import TwilioRestException
from app.auth.helper import twilio_verify_send, twilio_verify_check, hibp_password_check, get_oauth_providers
from app.models import NotificationCategory, Passkey, UserDevice
from app.model_managers import UserManager, LoginTokenManager, LoginRecordManager, UserDeviceManager, \
    NotificationManager
from flask_login import current_user, login_user
from flask import flash, request, redirect, render_template, url_for, current_app, session, abort, g
from app.auth import auth
from .forms import LoginForm, TwoFactorAuthSelectForm, TwoFactorAuthCodeForm, MagicLinkEmailForm, MagicLinkSelectForm, \
    ForgotPasswordEmailForm, ResetPasswordForm, TwoFactorAuthPasskeyForm
from app import db, sm, audit, login as login_manager
from app.extensions.twilio import TwilioConfigurationError
from app.extensions.twilio_passkeys import active_passkeys, get_passkey_service_sid
from ..core.helper import send_email, send_sms, parse_user_agent, route_url, logout_session
from ..core.forms import ConfirmActionForm

CONTACT_ADMINISTRATOR_MESSAGE = 'There was an error logging you in. Please contact an administrator.'
TOKEN_EXPIRED_MESSAGE = 'The link or token you used has expired. Please try again.'
REQUIRES_2FA_MESSAGE = 'For security, please complete the two-factor authentication process to log in.'
WRONG_EMAIL_PASSWORD_MESSAGE = 'Incorrect email or password.'
NO_2FA_METHOD_MESSAGE = 'No eligible two-factor authentication method is available. Please use another login method or contact an administrator.'
PASSWORD_LOGIN_SOURCES = ('traditional login', 'traditional login needing 2fa')
PASSKEY_LOGIN_SOURCE = 'passkey'
DIRECT_LOGIN_SOURCES = (*PASSWORD_LOGIN_SOURCES, 'magic link', 'oauth authorization state', PASSKEY_LOGIN_SOURCE)
LOGIN_REFRESH_PREFIX = 'reauthenticate:'
LOGIN_REFRESH_TIMEOUT = 15 * 60


@login_manager.needs_refresh_handler
def refresh_login():
    if session.get('actual_user'):
        abort(403)
    if 'GET' in request.url_rule.methods:
        destination = url_for(request.endpoint, **request.view_args)
        query = urlencode(list(request.args.items(multi=True)))
        if query:
            destination += '?' + query
    else:
        destination = url_for('core.security_settings')
    refresh = {
        'next': LOGIN_REFRESH_PREFIX + uuid4().hex,
        'user': current_user.get_id(),
        'destination': destination,
        'expires': time() + LOGIN_REFRESH_TIMEOUT,
    }
    session['login_refresh'] = refresh
    flash('Please log in again to continue.', 'info')
    return redirect(url_for('auth.login', next=refresh['next']))


def _login_refresh(next_url, user=None):
    """Resolve the refresh marker carried through the existing login tokens."""
    if not next_url or not next_url.startswith(LOGIN_REFRESH_PREFIX):
        return None
    refresh = session.get('login_refresh')
    if (not refresh or refresh['next'] != next_url or refresh['expires'] <= time()
            or not current_user.is_authenticated or refresh['user'] != current_user.get_id()
            or session.get('actual_user') or (user is not None and user.get_id() != refresh['user'])):
        abort(403)
    return refresh


def _get_login_device(user, login_token):
    user_agent = request.headers.get('User-Agent', '')
    # Determine if the user is using a new device
    devices = g.setdefault('login_devices', {})
    if user.id in devices:
        return devices[user.id]
    user_device = UserDeviceManager.find_device(user.id)
    if not user_device:
        user_device = UserDeviceManager.create_user_device(user_id=user.id, user_agent=user_agent)
        secret = user_device.set_secret()
        g.setdefault('device_cookies', {})[user.id] = f'{user_device.uuid36}.{secret}'
        audit.log("User registered new login device", target=user_device, actor=user)
        if login_token.create_account:
            user_device.device_trusted = True
        manage_url = url_for('core.manage_device', uuid36=user_device.uuid36, _external=True)
        device = parse_user_agent(user_agent)
        device_parts = (device['device_type'], device['device_model'], device['device_os'], device['browser'])
        device_summary = ' · '.join(part for part in device_parts if part) or 'Unknown device'
        login_ip = request.remote_addr or 'Unavailable'
        body = 'A new device has logged in to your account. Please use the link below to manage it.'
        email_body = f'{body}\n\nDevice: {device_summary}\nLogin IP: {login_ip}'
        NotificationManager.send_notification(user, 'New Device Login', body, NotificationCategory.NEW_DEVICE_LOGIN,
                                              link=manage_url, email_body=email_body)

    devices[user.id] = user_device
    user_device.user_agent = user_agent[:256]
    return user_device


@auth.after_request
def set_device_cookies(response):
    for user_id, value in g.get('device_cookies', {}).items():
        response.set_cookie(
            UserDeviceManager.cookie_name(user_id), value,
            max_age=int(UserDevice.CREDENTIAL_LIFETIME.total_seconds()),
            secure=UserDeviceManager.secure_cookie(), httponly=True, samesite='Lax', path='/',
        )
    return response


def _requires_two_factor_auth(user, login_token, user_device):
    if (current_app.config.get('BYPASS_AUTHENTICATION', False)
            and login_token.auth_source != PASSKEY_LOGIN_SOURCE
            and not (login_token.next_url or '').startswith(LOGIN_REFRESH_PREFIX)):
        return False
    untrusted_device = not user_device or not user_device.device_trusted
    if login_token.create_account or login_token.for_impersonation or login_token.reset_password:
        return False
    # Preserve verification and session-restoration behavior outside normal logins.
    if login_token.verify_phone_number or login_token.auth_source == 'restoring from impersonation session':
        return untrusted_device
    if login_token.auth_source not in DIRECT_LOGIN_SOURCES:
        return False
    if untrusted_device and (user.can('authentication_policies.unknown_device_requires_2fa') or user.get_setting('security.unknown_device_requires_2fa')):
        return True
    password_rules_apply = login_token.auth_source in PASSWORD_LOGIN_SOURCES or user.can('authentication_policies.2fa_applies_to_alternative_login_methods') or user.get_setting('security.2fa_applies_to_alternative_login_methods')
    return password_rules_apply and (user.can('authentication_policies.2fa_required') or user.get_setting('security.two_factor_auth'))


def _two_factor_methods(user, magic_link_channel=None, auth_source=None):
    methods = []
    if user.email_verified and magic_link_channel != 'email':
        methods.append('Email')
    if user.phone_number_verified and magic_link_channel != 'text':
        methods.extend(['Text', 'Call'])
    if user.totp_verified:
        methods.append('Authenticator App')
    if (get_passkey_service_sid() and user.status == 'active'
            and auth_source in DIRECT_LOGIN_SOURCES and auth_source != PASSKEY_LOGIN_SOURCE
            and db.session.scalar(active_passkeys().where(Passkey.user_id == user.id).limit(1)) is not None):
        methods.append('Passkey')
    return methods


def _passkey_login_valid(login_token, user) -> bool:
    if not login_token.passkey_uuid:
        return login_token.auth_source != PASSKEY_LOGIN_SOURCE
    proof = session.get('passkey_login')
    if (not get_passkey_service_sid() or user.status != 'active'
            or proof != {'token': login_token.uuid36, 'user': user.get_id()}):
        return False
    return db.session.scalar(active_passkeys().where(
        Passkey.uuid36 == login_token.passkey_uuid, Passkey.user_id == user.id,
    )) is not None


def _can_trust_device(login_token, user_device) -> bool:
    return (not user_device or not user_device.device_trusted) and not (
        login_token.reset_password or login_token.for_impersonation or
        login_token.verify_phone_number or login_token.create_account
    )


def _complete_two_factor_auth(user, login_token, form, can_trust_device, passkey_uuid=None):
    # Revocation may have happened while the verification provider was responding.
    db.session.refresh(login_token)
    if not login_token.is_valid(request.view_args['raw_token']):
        abort(400)
    login_token.immediate_login = True
    login_token.two_factor_verified = True
    if passkey_uuid:
        login_token.passkey_uuid = passkey_uuid
    if can_trust_device and form.trust_device.data:
        user_device = _get_login_device(user, login_token)
        user_device.device_trusted = True
    db.session.commit()
    audit.log("User completed two-factor authentication", target=user, actor=user)
    if can_trust_device and form.trust_device.data:
        audit.log("User trusted login device", target=user_device, actor=user)


@auth.route('/login', methods=['GET', 'POST'])
def login():
    """The actual login form page"""
    next_url = request.args.get('next', None)
    refresh = _login_refresh(next_url)
    form = LoginForm()
    bypass_authentication = not refresh and current_app.config.get('BYPASS_AUTHENTICATION', False)
    if bypass_authentication:
        form.password.validators = []
        form.password.flags.required = False
    create_accounts = sm.system_setting('authentication.allow_account_creation')
    context = dict(title='Log In', form=form, next_url=next_url, create_accounts=create_accounts,
                   oauth_providers=get_oauth_providers(), passkeys_available=bool(get_passkey_service_sid()))
    if form.validate_on_submit():
        user = UserManager.get_user_by_email(form.email.data.lower().strip())

        # If the user isn't found
        if not user:
            audit.log("Login rejected: unknown account", actor="Anonymous")
            flash(WRONG_EMAIL_PASSWORD_MESSAGE, 'error')
            return render_template('login.html', **context), 401

        # If the user cannot log in
        if not user.can_login():
            audit.log("Login rejected: account cannot log in", target=user, actor="Anonymous")
            flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
            return render_template('login.html', **context), 401

        _login_refresh(next_url, user)
        authenticated_user_id = user.get_id()
        # If the password is incorrect
        if not bypass_authentication and not user.check_password(form.password.data):
            audit.log("Login rejected: incorrect password", target=user, actor="Anonymous")
            flash(WRONG_EMAIL_PASSWORD_MESSAGE, 'error')
            return render_template('login.html', **context), 401

        # If the user has enabled password breach checking
        if not bypass_authentication and (user.can('authentication_policies.password_breach_checking') or user.get_setting('security.password_breach_check')):
            # If their password has been found in a data breach, alert them
            if hibp_password_check(form.password.data):
                flash('Your password has been found in a data breach, consider changing it immediately.', 'warning')

        _, raw_token = LoginTokenManager.create_login_token(immediate_login=True, next_url=next_url, remember_login=form.remember_me.data, user_id=user.id, auth_source='development bypass' if bypass_authentication else 'traditional login')
        if user.get_id() != authenticated_user_id:
            LoginTokenManager.invalidate_login_token(LoginTokenManager.get_login_token(raw_token))
            flash(TOKEN_EXPIRED_MESSAGE, 'error')
            return redirect(url_for('auth.login'))
        return redirect(url_for('auth.login_with_token', raw_token=raw_token))
    return render_template('login.html', **context)


@auth.route('/forgot-password', methods=['GET', 'POST'])
@auth.route('/forgot-password/<string:raw_token>', methods=['GET', 'POST'])
def forgot_password(raw_token: str = None):
    """The forgot password page"""
    # If the user has not entered their email
    if raw_token is None:
        form = ForgotPasswordEmailForm()
        if form.validate_on_submit():
            user = UserManager.get_user_by_email(form.email.data)

            # If the user isn't found
            if not user:
                flash('A login link has been sent to your email.', 'info')
                return redirect(url_for('auth.login', next=request.args.get('next', None)))

            # If the user cannot log in
            if not user.can_login():
                flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
                return render_template('forgot_password_email.html', title='Forgot Password', form=form)

            # Create a token and email it to them
            _, raw_token = LoginTokenManager.create_login_token(user_id=user.id, next_url=request.args.get('next', None), reset_password=True, auth_source='forgot password')
            login_url = url_for('auth.forgot_password', raw_token=raw_token, _external=True)
            message = f'Click the following link to reset your password: {login_url}<br><br>If you did not request this link, please ignore this email.'
            send_email(subject=f'Your {sm.system_setting("application.name")} Password Reset Link', body=message, recipient=user.email)
            audit.log("Password reset requested", target=user, actor="Anonymous")
            flash('A login link has been sent to your email.', 'info')
            return redirect(url_for('auth.login', next=request.args.get('next', None)))
        return render_template('forgot_password_email.html', title='Forgot Password', form=form)

    login_token = LoginTokenManager.get_login_token(raw_token)

    # If the hashed token is not found
    if not login_token:
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # If the token was found, but not valid
    if not login_token.is_valid(raw_token):
        flash(TOKEN_EXPIRED_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # If the token is not for password reset
    if not login_token.reset_password:
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # If the user isn't found or cannot log in
    user = UserManager.get_user_by_id(login_token.user_id)
    if not user or not user.can_login():
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    form = ResetPasswordForm()
    if form.validate_on_submit():
        if not LoginTokenManager.claim_login_token(login_token):
            db.session.rollback()
            flash(TOKEN_EXPIRED_MESSAGE, 'error')
            return redirect(url_for('auth.login'))
        user.refresh_uuid36()
        user.set_password(form.password.data)
        LoginTokenManager.invalidate_user_tokens(user.id)
        db.session.commit()
        message = 'You password has been reset. If you did not make this change, please take action to secure your account'
        NotificationManager.send_notification(user, 'Password Reset', message, NotificationCategory.PASSWORD_RESET)
        audit.log("User reset forgotten password", target=user, actor=user)
        flash('Your password has been reset. You can now log in with your new password.', 'success')
        return redirect(url_for('auth.login', next=login_token.next_url))
    return render_template('reset_password.html', title='Reset Password', form=form)


@auth.route('/magic-link', methods=['GET', 'POST'])
@auth.route('/magic-link/<string:raw_token>', methods=['GET', 'POST'])
def magic_link(raw_token: str = None):
    """Page to generate and verify magic links"""
    # If the user has not entered their email
    if raw_token is None:
        next_url = request.args.get('next')
        _login_refresh(next_url)
        form = MagicLinkEmailForm()
        if form.validate_on_submit():
            user = UserManager.get_user_by_email(form.email.data)

            # If the user isn't found
            if not user:
                flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
                return render_template('magic_link_email.html', title='Login with Magic Link', form=form)

            # If the user cannot log in
            if not user.can_login():
                flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
                return render_template('magic_link_email.html', title='Login with Magic Link', form=form)

            _login_refresh(next_url, user)
            _, raw_token = LoginTokenManager.create_login_token(user_id=user.id, next_url=next_url, auth_source='magic link')
            return redirect(url_for('auth.magic_link', raw_token=raw_token))
        return render_template('magic_link_email.html', title='Login with Magic Link', form=form)

    login_token = LoginTokenManager.get_login_token(raw_token)

    # If the hashed token is not found
    if not login_token:
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # If the token was found, but not valid
    if not login_token.is_valid(raw_token):
        flash(TOKEN_EXPIRED_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # If the user isn't found or cannot log in
    user = UserManager.get_user_by_id(login_token.user_id)
    if not user or not user.can_login():
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    if login_token.auth_source != 'magic link' or login_token.immediate_login or login_token.magic_link_channel:
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    refresh = _login_refresh(login_token.next_url, user)
    form = MagicLinkSelectForm()
    form.method.choices = []
    user_device = UserDeviceManager.find_device(user.id)
    requires_2fa = _requires_two_factor_auth(user, login_token, user_device)
    if user.email_verified and (not requires_2fa or _two_factor_methods(user, 'email', login_token.auth_source)):
        form.method.choices.append('Email')
    if user.phone_number_verified and (not requires_2fa or _two_factor_methods(user, 'text', login_token.auth_source)):
        form.method.choices.append('Text')
    if not form.method.choices:
        flash(NO_2FA_METHOD_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # Send the login link when submitting
    if form.validate_on_submit():
        method = form.method.data
        new_token_obj, new_token = LoginTokenManager.create_login_token_from_existing(login_token)
        new_token_obj.immediate_login = True
        new_token_obj.magic_link_channel = method.lower()
        db.session.commit()
        login_url = url_for('auth.login_with_token', raw_token=new_token, _external=True)
        app_name = sm.system_setting('application.name')
        try:
            if method == 'Email':
                message = (
                    f'Click the following link to log in to your account:\n{login_url}\n\n'
                    'If you did not request this link, please ignore this email.'
                )
                send_email(subject=f'Your {app_name} Login Link', body=message,
                           recipient=user.email, raise_errors=True)
                destination = 'email'
            else:
                message = (
                    f'Click the following link to log in to your {app_name} account: {login_url}\n\n'
                    'If you did not request this link, please ignore this text.'
                )
                send_sms(body=message, recipient=user.phone_number)
                destination = 'phone via text'
        except (SendGridHTTPError, TwilioRestException, TwilioConfigurationError, OSError) as exception:
            LoginTokenManager.invalidate_login_token(new_token_obj)
            current_app.logger.warning(
                'Magic link delivery failed via %s (%s, HTTP %s, code %s)',
                method, type(exception).__name__,
                getattr(exception, 'status_code', None) or getattr(exception, 'status', None),
                getattr(exception, 'code', None),
            )
            flash('Unable to send the login link. Please try again or contact an administrator.', 'error')
            return redirect(url_for('auth.magic_link', raw_token=raw_token))
        audit.log(f'{method} login link requested', target=user, actor='Anonymous')
        flash(f'A login link has been sent to your {destination}.', 'info')
        if refresh:
            flash('Open the link in this browser to continue.', 'info')
            return redirect(url_for('auth.login', next=refresh['next']))
        return redirect(url_for('auth.login'))

    return render_template('magic_link_select_method.html', title='Login with Magic Link', form=form)


@auth.route('/oauth/authorize/<string:provider>')
def oauth_authorize(provider: str):
    """Page to generate and direct to oauth verification"""
    provider_data = current_app.config['OAUTH2_PROVIDERS'].get(provider)
    next_url = request.args.get('next', None)
    _login_refresh(next_url)

    # If the provider isn't supported
    if provider_data is None:
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # Save the OAuth2 state parameter in the session for later verification
    _, raw_token = LoginTokenManager.create_login_token(next_url=next_url, auth_source='oauth authorization state')
    session['oauth2_state'] = raw_token

    # Create a query string with all the OAuth2 parameters
    query_string = urlencode({
        'client_id': provider_data['client_id'],
        'redirect_uri': url_for('auth.oauth_callback', provider=provider, _external=True),
        'response_type': 'code',
        'scope': ' '.join(provider_data['scopes']),
        'state': session['oauth2_state'],
    })

    # Redirect the user to the OAuth2 provider authorization URL
    return redirect(provider_data['authorize_url'] + '?' + query_string)


@auth.route('/oauth/callback/<string:provider>')
def oauth_callback(provider: str):
    """Page to verify and sign the user in from an oauth attempt"""
    provider_data = current_app.config['OAUTH2_PROVIDERS'].get(provider)

    # If the provider isn't supported
    if provider_data is None:
        audit.log("OAuth login rejected: unsupported provider", actor="Anonymous")
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # If there was an authentication error, flash the error messages and exit
    if 'error' in request.args:
        audit.log("OAuth login rejected: provider reported an error", actor="Anonymous")
        for k, v in request.args.items():
            if k.startswith('error'):
                flash(f'{k}: {v}', 'error')
        return redirect(url_for('auth.login'))

    # Make sure that the state parameter matches the one we created in the authorization request
    raw_state = request.args.get('state')
    if not raw_state or raw_state != session.get('oauth2_state'):
        audit.log("OAuth login rejected: state mismatch", actor="Anonymous")
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # Make sure that the authorization code is present
    if 'code' not in request.args:
        audit.log("OAuth login rejected: missing authorization code", actor="Anonymous")
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # Authorization state is single-use and never becomes the account's login token.
    state_token = LoginTokenManager.get_login_token(raw_state)
    if (not state_token or not state_token.is_valid(raw_state) or
            state_token.auth_source != 'oauth authorization state' or state_token.user_id is not None or
            not LoginTokenManager.claim_login_token(state_token)):
        db.session.rollback()
        flash(TOKEN_EXPIRED_MESSAGE, 'error')
        return redirect(url_for('auth.login'))
    db.session.commit()
    session.pop('oauth2_state', None)

    # Exchange the authorization code for an access token
    response = requests.post(provider_data['token_url'], data={
        'client_id': provider_data['client_id'],
        'client_secret': provider_data['client_secret'],
        'code': request.args['code'],
        'grant_type': 'authorization_code',
        'redirect_uri': url_for('auth.oauth_callback', provider=provider,
                                _external=True),
    }, headers={'Accept': 'application/json'})
    if response.status_code != 200:
        audit.log("OAuth login rejected: provider request failed", actor="Anonymous")
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))
    oauth2_token = response.json().get('access_token')
    if not oauth2_token:
        audit.log("OAuth login rejected: missing access token", actor="Anonymous")
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # Use the access token to get the user's email address
    response = requests.get(provider_data['userinfo']['url'], headers={
        'Authorization': 'Bearer ' + oauth2_token,
        'Accept': 'application/json',
    })
    if response.status_code != 200:
        audit.log("OAuth login rejected: provider request failed", actor="Anonymous")
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))
    email = provider_data['userinfo']['email'](response.json())

    # Make sure the email is verified by the OAuth provider
    if response.json().get("email_verified", False) is not True:
        audit.log("OAuth login rejected: unverified email address", actor="Anonymous")
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        flash("Provider does not support email verification. Use another form of authentication to log in.", 'info')
        return redirect(url_for('auth.login'))

    # Find the user in the database
    user = UserManager.get_user_by_email(email)
    if user is None:
        audit.log("OAuth login rejected: account not found", actor="Anonymous")
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    if not user.can_login():
        audit.log("OAuth login rejected: account or login request unavailable", actor="Anonymous")
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))
    _login_refresh(state_token.next_url, user)
    _, raw_token = LoginTokenManager.create_login_token(
        user_id=user.id, immediate_login=True, next_url=state_token.next_url,
        auth_source='oauth authorization state')
    return redirect(url_for('auth.login_with_token', raw_token=raw_token))


@auth.route('/2fa/<string:raw_token>', methods=['GET', 'POST'])
def two_factor_auth(raw_token: str):
    """Page to generate and verify a two-factor authentication code."""
    login_token = LoginTokenManager.get_login_token(raw_token)
    verification_method = request.args.get('verification_method', None)
    code_sent = request.args.get('code_sent', False)

    # If the hashed token is not found
    if not login_token:
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # If the token was found, but not valid
    if not login_token.is_valid(raw_token):
        flash(TOKEN_EXPIRED_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # If the user isn't found or cannot log in
    user = UserManager.get_user_by_id(login_token.user_id)
    if not user or not user.can_login() or not _passkey_login_valid(login_token, user):
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    _login_refresh(login_token.next_url, user)
    if (login_token.reset_password or
            (not login_token.immediate_login and not login_token.verify_phone_number) or
            (login_token.auth_source == 'magic link' and login_token.magic_link_channel not in ('email', 'text'))):
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    methods = _two_factor_methods(user, login_token.magic_link_channel, login_token.auth_source)
    if not methods:
        flash(NO_2FA_METHOD_MESSAGE, 'error')
        return redirect(url_for('auth.login'))
    if code_sent and verification_method not in [method.lower().replace(' ', '_') for method in methods]:
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # If no verification method has been sent, show the selection page
    if not code_sent:
        form = TwoFactorAuthSelectForm()
        form.method.choices = methods

        if form.validate_on_submit():
            method = form.method.data
            channel = {'Email': 'email', 'Text': 'sms', 'Call': 'call'}.get(method)
            if channel:
                recipient = user.email if channel == 'email' else user.phone_number
                try:
                    twilio_verify_send(to=recipient, channel=channel)
                except (TwilioRestException, TwilioConfigurationError, OSError) as exception:
                    current_app.logger.warning(
                        'Twilio Verify delivery failed via %s (%s, HTTP %s, code %s)',
                        channel, type(exception).__name__,
                        getattr(exception, 'status', None), getattr(exception, 'code', None),
                    )
                    flash('Unable to send the verification code. Please try again or contact an administrator.', 'error')
                    return redirect(url_for('auth.two_factor_auth', raw_token=raw_token))
            return redirect(url_for('auth.two_factor_auth', raw_token=raw_token, code_sent=True,
                                    verification_method=method.lower().replace(' ', '_')))
        return render_template('2fa_select_method.html', title='Two-Factor Authentication', form=form)

    user_device = UserDeviceManager.find_device(user.id)
    can_trust_device = _can_trust_device(login_token, user_device)
    if verification_method == 'passkey':
        return render_template('2fa_enter_code.html', title='Two-Factor Authentication', raw_token=raw_token,
                               method=verification_method, form=TwoFactorAuthPasskeyForm(),
                               can_trust_device=can_trust_device)

    form = TwoFactorAuthCodeForm()

    # If the user chose email verification
    if verification_method == 'email':
        # Make sure the user's email is verified
        if not user.email_verified:
            flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
            return redirect(url_for('auth.login'))
        # If submitting, check the code
        if form.validate_on_submit():
            if twilio_verify_check(to=user.email, code=form.code.data):
                _complete_two_factor_auth(user, login_token, form, can_trust_device)
                return redirect(url_for('auth.login_with_token', raw_token=raw_token))
            else:
                audit.log("Two-factor authentication rejected: incorrect code", target=user, actor="Anonymous")
                flash('The code you entered is incorrect. Please try again.', 'warning')

    # If the user chose SMS verification
    if verification_method == 'text':
        # Make sure the user's phone number is verified
        if not user.phone_number_verified:
            flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
            return redirect(url_for('auth.login'))
        # If submitting, check the code
        if form.validate_on_submit():
            if twilio_verify_check(to=user.phone_number, code=form.code.data):
                _complete_two_factor_auth(user, login_token, form, can_trust_device)
                return redirect(url_for('auth.login_with_token', raw_token=raw_token))
            else:
                audit.log("Two-factor authentication rejected: incorrect code", target=user, actor="Anonymous")
                flash('The code you entered is incorrect. Please try again.', 'warning')

    # If the user chose call verification
    if verification_method == 'call':
        # Make sure the user's phone number is verified
        if not user.phone_number_verified:
            flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
            return redirect(url_for('auth.login'))
        # If submitting, check the code
        if form.validate_on_submit():
            if twilio_verify_check(to=user.phone_number, code=form.code.data):
                _complete_two_factor_auth(user, login_token, form, can_trust_device)
                return redirect(url_for('auth.login_with_token', raw_token=raw_token))
            else:
                audit.log("Two-factor authentication rejected: incorrect code", target=user, actor="Anonymous")
                flash('The code you entered is incorrect. Please try again.', 'warning')

    # If the user chose to use an authenticator app
    if verification_method == 'authenticator_app':
        # Make sure the user has set up TOTP
        if not user.totp_verified:
            flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
            return redirect(url_for('auth.login'))
        # If submitting, check the code
        if form.validate_on_submit():
            if twilio_verify_check(to=user.email, code=form.code.data, totp_entity=user.totp_entity, totp_factor=user.totp_factor):
                _complete_two_factor_auth(user, login_token, form, can_trust_device)
                return redirect(url_for('auth.login_with_token', raw_token=raw_token))
            else:
                audit.log("Two-factor authentication rejected: incorrect code", target=user, actor="Anonymous")
                flash('The code you entered is incorrect. Please try again.', 'warning')
    return render_template('2fa_enter_code.html', title='Two-Factor Authentication', raw_token=raw_token, method=verification_method, form=form, can_trust_device=can_trust_device)


@auth.route('/<string:raw_token>')
def login_with_token(raw_token: str):
    """The actual route that logs the user in. All other authentication routes eventually end up here."""
    login_token = LoginTokenManager.get_login_token(raw_token)
    user_agent = request.headers.get('User-Agent', '')

    # If suspicious user agents are not allowed to log in
    if sm.system_setting('authentication.strict_login') and parse_user_agent(user_agent)["is_bot"]:
        audit.log("Login rejected: bot user agent", actor="Anonymous")
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # If the hashed token is not found
    if not login_token:
        audit.log("Login rejected: unknown token", actor="Anonymous")
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # If the token was found, but not valid
    if not login_token.is_valid(raw_token):
        audit.log("Login rejected: expired or invalid token", actor="Anonymous")
        flash(TOKEN_EXPIRED_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # If the login token does not allow immediate login and is not for phone number verification
    if (not login_token.immediate_login) and (not login_token.verify_phone_number):
        audit.log("Login rejected: token does not allow login", actor="Anonymous")
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    # If the token is for password reset
    if login_token.reset_password:
        audit.log("Login rejected: password reset token", actor="Anonymous")
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    user = UserManager.get_user_by_id(login_token.user_id)

    # If the user does not exist
    if not user:
        audit.log("Login rejected: account not found", actor="Anonymous")
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    authenticated_user_id = user.get_id()
    refresh = _login_refresh(login_token.next_url, user)
    fresh = (login_token.auth_source in DIRECT_LOGIN_SOURCES and not login_token.verify_phone_number
             and not login_token.create_account and not login_token.for_impersonation
             and not session.get('actual_user'))
    if refresh and not fresh:
        abort(403)
    if login_token.auth_source == 'magic link' and login_token.magic_link_channel not in ('email', 'text'):
        flash('Please request a new magic link to log in.', 'error')
        return redirect(url_for('auth.login'))

    # For create-account tokens
    if login_token.create_account:
        if user and not user.email_verified:
            user.email_verified = True
            db.session.commit()
            audit.log("User verified email address", target=user, actor=user)

    if not user.can_login() or not _passkey_login_valid(login_token, user):
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    user_device = _get_login_device(user, login_token)
    db.session.commit()

    if not login_token.two_factor_verified and _requires_two_factor_auth(user, login_token, user_device):
        if not _two_factor_methods(user, login_token.magic_link_channel, login_token.auth_source):
            flash(NO_2FA_METHOD_MESSAGE, 'error')
            return redirect(url_for('auth.login'))
        flash(REQUIRES_2FA_MESSAGE, 'info')
        return redirect(url_for('auth.two_factor_auth', raw_token=raw_token))

    if not user.can_login():
        audit.log("Login rejected: account cannot log in", target=user, actor="Anonymous")
        flash(CONTACT_ADMINISTRATOR_MESSAGE, 'error')
        return redirect(url_for('auth.login'))
    # Welcome links remain usable during account setup; all other logins are single-use.
    if not login_token.create_account:
        if not LoginTokenManager.claim_login_token(login_token):
            db.session.rollback()
            flash(TOKEN_EXPIRED_MESSAGE, 'error')
            return redirect(url_for('auth.login'))
        db.session.commit()

    # If the token is to be used to verify a phone number, mark it as verified
    if login_token.verify_phone_number:
        user.phone_number_verified = True
        db.session.commit()
        audit.log("User verified phone number", target=user, actor=user)
        flash('Your phone number has been successfully verified.', 'success')
        body = f'The phone number ({user.phone_number}) associated with your {sm.system_setting("application.name")} account has just been verified.\n\nIf you did not perform this action, please secure your account immediately.'
        NotificationManager.send_notification(user, 'Phone Number Verified', body, NotificationCategory.PHONE_NUMBER_CHANGE)
    LoginRecordManager.create_login_record(user.id, request.remote_addr, user_agent, login_token, user_device)
    # A credential change during redemption must not grant a session with the new identity.
    if user.get_id() != authenticated_user_id or not user.can_login() or not _passkey_login_valid(login_token, user):
        flash(TOKEN_EXPIRED_MESSAGE, 'error')
        return redirect(url_for('auth.login'))
    login_user(user, remember=login_token.remember_login, fresh=fresh)
    session.pop('login_refresh', None)
    session.pop('passkey_login', None)
    session.pop('passkey_challenge', None)
    session['theme'] = user.get_setting('preferences.theme') or sm.system_setting('application.default_theme')
    if current_app.config.get('BYPASS_AUTHENTICATION', False) and not refresh and not login_token.passkey_uuid:
        flash('Password and two-factor authentication are bypassed.', 'info')

    actor = UserManager.get_user_by_uuid36(session['actual_user']) if session.get('actual_user') else user
    audit.log(f"User logged in ({login_token.auth_source})", target=user, actor=actor or user)

    next_url = refresh['destination'] if refresh else login_token.next_url
    if user.status == 'pending':
        next_url = url_for('core.setup_account')
    elif next_url is None:
        next_url = '/'

    return redirect(route_url(next_url))


@auth.route('/logout', methods=['POST'])
def logout():
    """Page to log the user out"""
    if not ConfirmActionForm().validate_on_submit():
        abort(400)
    next_url = request.args.get('next')
    logout_session()

    if next_url:
        return redirect(route_url(next_url))
    return redirect(url_for('auth.login'))
