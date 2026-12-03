from datetime import timedelta
from flask import render_template, request, flash, redirect, url_for, current_app, abort, session, \
    render_template_string
from flask_login import login_required, current_user, login_user
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError, IntegrityError
from app.core import core
from app import db, twilio_client, audit, sm
from .forms import ChangePasswordForm, ProfileSettingsForm, NotificationSettingsForm, SecuritySettingsForm, \
    SetupAccountForm, NewUserForm, TOTPVerifyForm, CreateAccountForm, DeviceManagerForm, \
    build_edit_user_form, ApplicationSettingsForm, build_system_settings_form, FeedbackForm, build_group_form, \
    TestEmailForm, TestSMSForm, ConfirmActionForm, build_api_key_form, MassNotificationForm
import phonenumbers
from app.model_managers import UserManager, UserDeviceManager, FileManager, NotificationManager, SystemManager, APIKeyManager
from .helper import send_sms, parse_user_agent, get_routes, get_blueprints, get_extensions, get_update_status, \
    get_platform_info, is_safe_read_query, modify_query, send_email, normalize_external_url, get_messaging_error, logout_session
from ..model_managers import LoginTokenManager
from ..extensions.flask_permissions import require_permission
from app import pm
from ..models import NotificationCategory, User, APIKey
from .speed_dial import speed_dial_links


@core.app_context_processor
def action_forms():
    return dict(action_form=ConfirmActionForm())


@core.app_template_global()
def user_speed_dial_links():
    return speed_dial_links(current_user) if current_user.is_authenticated else []


def _send_phone_verification(user):
    new_token_obj, new_token = LoginTokenManager.create_login_token(expiration_minutes=30, user_id=user.id, auth_source='phone number verification')
    new_token_obj.verify_phone_number = True
    db.session.commit()
    verify_url = url_for('auth.login_with_token', raw_token=new_token, _external=True)
    message = f'Click the following link to verify the phone number in your {sm.system_setting("application.name")} account: {verify_url}\n\nIf you did not request this link, please ignore this text.'
    send_sms(body=message, recipient=user.phone_number)


def _create_user_from_form(form, trust_phone=False):
    try:
        return UserManager.create_user(name=form.name.data.strip(), email=form.email.data.strip().lower(),
                                       send_welcome_email=True, status='pending',
                                       phone_number=form.normalized_phone_number,
                                       phone_number_verified=bool(trust_phone and form.normalized_phone_number))
    except IntegrityError:
        db.session.rollback()
        # Another account may have claimed the number after form validation.
        if form.normalized_phone_number and db.session.scalar(db.select(User).where(User.phone_number == form.normalized_phone_number)):
            form.phone_number.errors.append('An account with that phone number already exists.')
            return None
        raise


def _save_group_permissions(group, form):
    values = {'': None, 'allow': True, 'deny': False}
    for field_name, permission_key in form.permission_field_map.items():
        if permission_key in form.editable_permission_keys:
            group.set_permission(permission_key, values[form[field_name].data])


def _warn_group_permission_conflicts(users):
    conflicts = []
    hidden_permission_keys = {spec.permission for spec in pm.all(include_hidden=True) if spec.hidden}
    for user in users:
        keys = [key for key, sources in user.inherited_permissions().items() if sources['conflict'] and key not in hidden_permission_keys]
        if keys:
            conflicts.append(f'{user.name} ({", ".join(sorted(keys))})')
    if conflicts:
        flash('Conflicting group permissions affect ' + '; '.join(conflicts) + '. Allow (Enabled for authentication policies) wins when groups disagree.', 'warning')


@core.route('/')
def index():
    return render_template('index.html')


@core.route('/setup-account', methods=['GET', 'POST'])
@login_required
def setup_account():
    if current_user.status != 'pending':
        abort(403)
    form = SetupAccountForm()
    if form.validate_on_submit():
        with audit.track(current_user, actor=current_user, message="User setting up account"):
            current_user.name = form.name.data.strip()
            current_user.set_password(form.password.data)
            current_user.refresh_uuid36()
            LoginTokenManager.invalidate_user_tokens(current_user.id)
            current_user.status = 'active'
            if sm.can_manage('security.two_factor_auth') and not current_user.can('authentication_policies.2fa_required'):
                current_user.set_setting('security.two_factor_auth', form.two_factor_auth.data)
            db.session.commit()
        login_user(current_user._get_current_object())
        flash('Your account has been set up. You can now login using email and password or social logins.', 'success')
        LoginTokenManager.invalidate_create_account_token(current_user.id)
        return redirect(url_for('docs.articles', slug='core/getting-started'))
    form.name.data = current_user.name
    form.two_factor_auth.data = current_user.can('authentication_policies.2fa_required') or current_user.get_setting('security.two_factor_auth')
    return render_template('setup-account.html', title="Setup Account", form=form)


@core.route('/create-account', methods=['GET', 'POST'])
def create_account():
    if not SystemManager.get_setting('authentication.allow_account_creation'):
        flash('Account creation is not enabled. Please contact an administrator for an account.', 'error')
        abort(403)
    form = CreateAccountForm()
    if form.validate_on_submit():
        if UserManager.get_user_by_email(form.email.data.lower().strip()):
            flash('An account with that email already exists. Please login or reset your password to continue.', 'error')
            return redirect(url_for('auth.login'))
        user = _create_user_from_form(form)
        if user is None:
            return render_template('create-account.html', title="Create Account", form=form)
        audit.log("User created an account", target=user, actor=user)
        if user.phone_number:
            _send_phone_verification(user)
            flash('A link has been sent to your phone via text. Please click this link to verify your phone number.', 'info')
        flash('Your account has been created. Please check your email to finish setting up your account.', 'success')
        return redirect(url_for('auth.login'))
    return render_template('create-account.html', title="Create Account", form=form)


@core.route('/account-settings/profile', methods=['GET', 'POST'])
@login_required
def profile_settings():
    form = ProfileSettingsForm(phone_user_id=current_user.id)

    if form.validate_on_submit():
        picture_url = form.profile_picture_url.data
        picture_changed = picture_url != current_user.profile_picture_url
        file = None
        if picture_changed and picture_url:
            file = FileManager.get_file_by_uuid36(picture_url, uploader_id=current_user.id,
                                                  attached=False, context='profile_picture')
            if file is None:
                form.profile_picture_url.errors.append('Error uploading profile picture')
                return render_template('account-settings/profile.html', title="Profile Settings", tab='profile', form=form)

        with audit.track(current_user, actor=current_user, message="User updating profile settings"):
            current_user.name = form.name.data.strip()
            if file is not None:
                file.public = True
                file.attached = True
                current_user.profile_picture_url = url_for('api.get_file_url', uuid36=file.uuid36)
            elif picture_changed:
                current_user.profile_picture_url = f'https://api.dicebear.com/10.x/initials/svg?size=50&initialsVariant=alt:1&lettersVariant=double:1&seed={current_user.name}'
            normalized_phone = form.normalized_phone_number
            if normalized_phone != current_user.phone_number:
                current_user.phone_number = normalized_phone
                current_user.phone_number_verified = False
                if normalized_phone:
                    _send_phone_verification(current_user)
                    flash('A link has been sent to your phone via text. Please click this link to verify your phone number.', 'info')
            db.session.commit()
        flash('Your profile settings have been updated.', 'success')
        return redirect(url_for('core.profile_settings'))

    if request.method == 'POST':
        return render_template('account-settings/profile.html', title="Profile Settings", tab='profile', form=form)

    form.name.data = current_user.name
    form.profile_picture_url.data = current_user.profile_picture_url

    # If stored as E.164, phonenumbers can infer region when possible; fallback to US
    if current_user.phone_number:
        try:
            parsed = phonenumbers.parse(current_user.phone_number, None)
            region = phonenumbers.region_code_for_number(parsed) or "US"
            if any(code == region for code, _ in form.country_code.choices):
                form.country_code.data = region
            form.phone_number.data = phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.NATIONAL)
        except phonenumbers.NumberParseException:
            form.country_code.data = "US"
            form.phone_number.data = current_user.phone_number
    else:
        form.country_code.data = "US"
        form.phone_number.data = ""

    return render_template('account-settings/profile.html', title="Profile Settings", tab='profile', form=form)


@core.route('/account-settings/application', methods=['GET', 'POST'])
@login_required
def application_settings():
    form = ApplicationSettingsForm(current_user)
    if ('theme' in form or form.shortcut_fields) and form.validate_on_submit():
        with audit.track(current_user, actor=current_user, message="User updating application settings"):
            if 'theme' in form:
                current_user.set_setting('preferences.theme', form.theme.data)
            for shortcut in form.shortcut_fields:
                value = shortcut.form.setting_value()
                if value is not None:
                    current_user.set_setting(f'preferences.{shortcut.name}', value)
            db.session.commit()
        if 'theme' in form:
            session['theme'] = form.theme.data
        flash('Your application settings have been updated.', 'success')
        return redirect(url_for('core.application_settings'))
    return render_template('account-settings/application.html', title="Application Settings", tab='application', form=form)


@core.route('/account-settings/profile/verify-phone-number', methods=['POST'])
@login_required
def send_phone_number_verification():
    if 'HX-Request' not in request.headers:
        return abort(404)
    _send_phone_verification(current_user)
    audit.log("User requested phone number verification", target=current_user, actor=current_user)
    return '''<button type="button" class="btn join-item" disabled>Link Sent</button>'''


@core.route('/account-settings/notifications', methods=['GET', 'POST'])
@login_required
def notification_settings():
    form = NotificationSettingsForm()
    editable_settings = {field: key for field, key in form.setting_fields.items() if sm.can_manage(key)}
    if editable_settings and form.validate_on_submit():
        with audit.track(current_user, actor=current_user, message="User updating notification settings"):
            for field, key in editable_settings.items():
                current_user.set_setting(key, form[field].data)
            db.session.commit()
        flash('Your notification settings have been updated.', 'success')
        return redirect(url_for('core.notification_settings'))
    for field, key in editable_settings.items():
        form[field].data = current_user.get_setting(key)
    return render_template('account-settings/notifications.html', title="Notification Settings", tab='notifications',
                           form=form, editable_settings=editable_settings)


@core.route('/account-settings/notifications/all')
@login_required
def all_notifications():
    page = request.args.get('page', 1, type=int)
    query = request.args.get("query", "").strip()
    htmx = request.headers.get('HX-Request', False)
    np = NotificationManager.get_web_notifications(current_user, page=page, recent_only=False, include_read=True, query=query)
    return render_template('account-settings/all-notifications.html', title="Notifications", tab='notifications', htmx=htmx, notifications=np)


@core.route("/account-settings/notifications/<uuid36>/read", methods=["POST"])
@login_required
def mark_notification_read(uuid36):
    notification = NotificationManager.mark_notification_as_read(uuid36)
    if notification is not None:
        audit.log("User marked notification as read", target=notification, actor=current_user)
    template_string = """
    {% from 'account-settings/macros.html' import notification_row %}
    {{ notification_row(notification) }}
    """
    return render_template_string(template_string, notification=notification)


@core.route('/account-settings/security', methods=['GET', 'POST'])
@login_required
def security_settings():
    form = SecuritySettingsForm()
    locked_settings = {field_name: current_user.can(policy) for field_name, (_, policy) in form.authentication_settings.items()}
    visible_settings = {field: key for field, (key, _) in form.authentication_settings.items() if sm.can_manage(key)}
    if visible_settings and form.validate_on_submit():
        with audit.track(current_user, actor=current_user, message="User updating security settings"):
            two_factor_enabled = locked_settings['two_factor_auth'] or (
                form.two_factor_auth.data if 'two_factor_auth' in visible_settings
                else current_user.get_setting('security.two_factor_auth')
            )
            for field_name, setting in visible_settings.items():
                if locked_settings[field_name]:
                    continue
                # Preserve the alternative-login preference while its control is hidden.
                if field_name == 'two_factor_alternative_logins' and not two_factor_enabled:
                    continue
                current_user.set_setting(setting, form[field_name].data)
            db.session.commit()
        flash('Your security settings have been updated.', 'success')
        return redirect(url_for('core.security_settings'))
    for field_name, (setting, _) in form.authentication_settings.items():
        form[field_name].data = bool(locked_settings[field_name] or current_user.get_setting(setting))
    return render_template('account-settings/security.html', title="Security Settings", tab='security',
                           form=form, locked_settings=locked_settings, visible_settings=visible_settings)


@core.route('/account-settings/security/change-password', methods=['GET', 'POST'])
@login_required
def change_password():
    form = ChangePasswordForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.current_password.data):
            audit.log("Password change rejected: incorrect current password", target=current_user, actor=current_user)
            flash('Current password is incorrect.', 'error')
            return render_template('account-settings/change-password.html', title="Change Password", form=form), 401
        current_user.set_password(form.new_password.data)
        current_user.refresh_uuid36()
        LoginTokenManager.invalidate_user_tokens(current_user.id)
        db.session.commit()
        audit.log("User changed their password", target=current_user, actor=current_user)
        message = 'You password has been changed. If you did not make this change, please take action to secure your account'
        NotificationManager.send_notification(current_user, 'Password Changed', message, NotificationCategory.PASSWORD_CHANGE)
        login_user(current_user._get_current_object())
        flash('Your password has been updated.', 'success')
        return redirect(url_for('core.security_settings'))
    return render_template('account-settings/change-password.html', title="Change Password", tab="security", form=form)


@core.route('/account-settings/security/enable-totp', methods=['GET', 'POST'])
@login_required
def enable_totp():
    if current_user.totp_verified:
        flash('TOTP is already enabled for your account.', 'info')
        return redirect(url_for('core.security_settings'))
    verify = request.args.get('verify', False)
    sid = current_app.config["TWILIO_SERVICE_SID"]
    if not verify:
        form = ConfirmActionForm()
        if request.method != 'POST':
            return render_template('account-settings/enable-totp.html', title='Enable TOTP', form=form, binding_url=None)
        if not form.validate_on_submit():
            abort(400)
        new_factor = (
            twilio_client.verify.v2.services(sid)
            .entities(current_user.totp_entity)
            .new_factors.create(friendly_name=sm.system_setting('application.name'), factor_type="totp")
        )
        current_user.totp_factor = new_factor.sid
        db.session.commit()
        audit.log("User started TOTP setup", target=current_user, actor=current_user)
        return render_template('account-settings/enable-totp.html', title="Enable TOTP", binding_url=new_factor.binding['uri'], form=form)
    if not current_user.totp_factor:
        return redirect(url_for('core.enable_totp'))
    form = TOTPVerifyForm()
    if form.validate_on_submit():
        factor = (
            twilio_client.verify.v2.services(sid)
            .entities(current_user.totp_entity)
            .factors(current_user.totp_factor)
            .update(form.code.data.strip())
        )
        if factor.status == 'verified':
            current_user.totp_verified = True
            db.session.commit()
            audit.log("User enabled TOTP", target=current_user, actor=current_user)
            flash('TOTP has been enabled for your account.', 'success')
            return redirect(url_for('core.security_settings'))
        else:
            audit.log("TOTP setup rejected: incorrect code", target=current_user, actor=current_user)
            flash('The code you entered is incorrect. Please try again.', 'error')
    return render_template('account-settings/verify-totp.html', title="Verify TOTP", form=form)


@core.route('/account-settings/security/disable-totp', methods=['POST'])
@login_required
def disable_totp():
    if not ConfirmActionForm().validate_on_submit():
        abort(400)
    current_user.totp_verified = False
    current_user.refresh_totp_entity()
    current_user.totp_factor = None
    db.session.commit()
    audit.log("User disabled TOTP", target=current_user, actor=current_user)
    flash('Your TOTP method has been disabled.', 'info')
    return redirect(url_for('core.security_settings'))


@core.route('/account-settings/security/login-history')
@login_required
def login_history():
    page = request.args.get('page', 1, type=int)
    records = UserManager.get_logins(current_user.id, page=page)
    current_device = UserDeviceManager.find_device(current_user.id)
    return render_template('account-settings/login-history.html', title="Login History", tab="security", records=records,
                           current_device_id=current_device.id if current_device else None)


@core.route('/account-settings/security/manage-device/<string:uuid36>', methods=['GET', 'POST'])
@login_required
def manage_device(uuid36):
    device = UserDeviceManager.get_device_by_uuid36(uuid36)
    # Make sure the device exists and the user owns it
    if device is None or device.user_id != current_user.id:
        abort(403)

    user = UserManager.get_user_by_id(device.user_id)

    form = DeviceManagerForm()
    if form.validate_on_submit():
        with audit.track(device, actor=user, message="User managing new device"):
            if device.has_active_credential:
                device.device_trusted = form.device_trusted.data
            db.session.commit()
        flash('Device trust status has been updated.', 'success')
        return redirect(url_for('core.login_history'))
    form.device_trusted.data = device.device_trusted
    parsed_device = parse_user_agent(device.user_agent)
    return render_template('account-settings/manage-device.html', title="Manage Device", tab="security", device=device, parsed_device=parsed_device, user_ip=request.remote_addr, form=form)


@core.route('/account-settings/security/lockdown/<string:uuid36>', methods=['POST'])
@core.route('/account-settings/security/lockdown', methods=['POST'])
@login_required
def lockdown(uuid36: str = None):
    if not ConfirmActionForm().validate_on_submit():
        abort(400)
    # If the user is locking down another account, make sure they have permission
    if uuid36 is None:
        user = current_user
    else:
        if not current_user.can('users.update'):
            abort(403)
        user = UserManager.get_user_by_uuid36(uuid36)
        if user is None:
            abort(404)
    UserManager.lockdown_user(user)
    audit.log("User locked down account", target=user, actor=current_user)
    if uuid36 is None:
        logout_session()
        flash('Your account has been locked down.', 'success')
        return redirect(url_for('auth.login'))
    flash('User has been locked down.', 'success')
    return redirect(url_for('core.user_settings'))


@core.route('/system-settings/users')
@login_required
@require_permission('users')
def user_settings():
    page = request.args.get('page', 1, type=int)
    users = UserManager.get_all_users(page=page)
    return render_template('system-settings/users.html', title="User Management", tab='users', users=users)


@core.route('/system-settings/users/new', methods=['GET', 'POST'])
@login_required
@require_permission('users.create')
def new_user():
    form = NewUserForm()
    if form.validate_on_submit():
        if UserManager.get_user_by_email(form.email.data.lower().strip()):
            flash('An account with that email already exists.', 'error')
            return render_template('system-settings/new-user.html', title="New User", form=form)
        user = _create_user_from_form(form, trust_phone=True)
        if user is None:
            return render_template('system-settings/new-user.html', title="New User", tab='users', form=form)
        audit.log("User created another account", target=user, actor=current_user)
        flash('New user has been created and a welcome email has been sent.', 'success')
        return redirect(url_for('core.user_settings'))
    return render_template('system-settings/new-user.html', title="New User", tab='users', form=form)


@core.route('/system-settings/users/<string:uuid36>', methods=['GET', 'POST'])
@login_required
@require_permission('users.update')
def edit_user(uuid36):
    user = UserManager.get_user_by_uuid36(uuid36)
    if not user:
        abort(404)

    EditUserForm = build_edit_user_form(pm)
    form = EditUserForm()
    inherited_permissions = user.inherited_permissions()
    editable_permission_keys = {spec.permission for spec in pm.all() if current_user.can(spec.management_permission)}

    if form.validate_on_submit():
        with audit.track(user, actor=current_user, message="User updating other user's settings"):
            user.name = form.name.data.strip()
            user.status = form.status.data.strip()

            if form.password.data:
                user.set_password(form.password.data)
                user.refresh_uuid36()
                LoginTokenManager.invalidate_user_tokens(user.id)

            for field_name, permission_key in form.permission_field_map.items():
                field = getattr(form, field_name)
                if permission_key in editable_permission_keys and permission_key not in inherited_permissions:
                    user.set_permission(permission_key, field.data)

            db.session.commit()

        if form.password.data:
            audit.log("User reset another user's password", target=user, actor=current_user)

        flash('Your changes have been saved.', 'success')
        return redirect(url_for('core.user_settings'))

    form.name.data = user.name
    form.status.data = user.status

    for field_name, permission_key in form.permission_field_map.items():
        field = getattr(form, field_name)
        if request.method == 'GET' or permission_key in inherited_permissions:
            field.data = user.can(permission_key)

    return render_template('system-settings/edit-user.html', title="Edit User", tab="users", form=form, user=user, permission_groups=pm.grouped(), inherited_permissions=inherited_permissions)


@core.route('/system-settings/users/delete/<string:uuid36>', methods=['POST'])
@login_required
@require_permission('users.delete')
def delete_user(uuid36):
    if not ConfirmActionForm().validate_on_submit():
        abort(400)
    user = UserManager.get_user_by_uuid36(uuid36)
    if not user:
        abort(404)
    UserManager.delete_user(user)
    audit.log("User deleted account", target=user, actor=current_user)
    flash('User has been deleted.', 'success')
    return redirect(url_for('core.user_settings'))


@core.route('/system-settings/users/impersonate', methods=['POST'])
@core.route('/system-settings/users/impersonate/<string:uuid36>', methods=['POST'])
@login_required
def impersonate_user(uuid36: str = None):
    if not ConfirmActionForm().validate_on_submit():
        abort(400)
    # If ending the session
    if uuid36 is None:
        real_user = UserManager.get_user_by_uuid36(session.get('actual_user', None))
        # If the actual user was not found, error out
        if real_user is None:
            logout_session()
            flash('Error ending session. You have been logged out.', 'error')
            return redirect(url_for('auth.login'))
        # If the actual user was found, log them out and back in
        audit.log("User stopped impersonating", target=current_user, actor=real_user)
        next_url_after_logout = url_for('core.user_settings')
        _, raw_token = LoginTokenManager.create_login_token(immediate_login=True, next_url=next_url_after_logout, user_id=real_user.id, auth_source='restoring from impersonation session')
        next_url = url_for('auth.login_with_token', raw_token=raw_token)
        logout_session()
        flash('Ended impersonation session.', 'success')
        return redirect(next_url)

    if not current_user.can('users.impersonate'):
        abort(403)
    # If starting the session
    user = UserManager.get_user_by_uuid36(uuid36)
    if user is None:
        flash('User not found.', 'error')
        return redirect(url_for('core.user_settings'))
    audit.log("User started impersonating", target=user, actor=current_user)
    NotificationManager.send_notification(user, "Impersonation Alert", f"Your account was accessed by {current_user.name}. No action is needed from you.", NotificationCategory.ACCOUNT_IMPERSONATION)
    # Save the actual user's ID in the session
    session['actual_user'] = current_user.uuid36
    _, raw_token = LoginTokenManager.create_login_token(immediate_login=True, for_impersonation=True, user_id=user.id, auth_source='starting impersonation session')
    next_url = url_for('auth.login_with_token', raw_token=raw_token)
    logout_session(preserve_user=True)
    return redirect(next_url)


@core.route('/system-settings/groups')
@login_required
@require_permission('groups')
def group_settings():
    page = request.args.get('page', 1, type=int)
    groups = UserManager.get_all_user_groups(page=page)
    hidden_permission_keys = {spec.permission for spec in pm.all(include_hidden=True) if spec.hidden}
    return render_template('system-settings/groups.html', title="Group Management", tab='groups', groups=groups, hidden_permission_keys=hidden_permission_keys)


@core.route('/system-settings/groups/send-notification', methods=['GET', 'POST'])
@login_required
@require_permission('groups.send_notification')
def mass_notification():
    form = MassNotificationForm()
    groups = UserManager.get_all_user_groups(paginate=False)
    form.groups.choices = [(group.id, group.title) for group in groups]
    if form.validate_on_submit():
        recipient_count = NotificationManager.send_mass_notification(
            form.groups.data, form.subject.data.strip(), form.message.data.strip(), form.channel.data,
            link=(form.link.data or '').strip() or None, sender=current_user._get_current_object())
        if not recipient_count:
            form.groups.errors.append('The selected groups have no users to notify.')
        else:
            audit.log(f"User sent mass notification to {recipient_count} users in groups: " + ', '.join(str(group_id) for group_id in form.groups.data), actor=current_user)
            group_count = len(set(form.groups.data))
            flash(f'Notification sent to {group_count} {"group" if group_count == 1 else "groups"}.', 'success')
            return redirect(url_for('core.group_settings'))
    return render_template('system-settings/mass-notification.html', title="Send Notification", tab='groups', form=form)


@core.route('/system-settings/groups/new', methods=['GET', 'POST'])
@login_required
@require_permission('groups.create')
def new_group():
    manage_permissions = current_user.can('users.update_permissions')
    GroupForm = build_group_form(pm, manage_permissions=manage_permissions, manage_policies=current_user.can('users.update_authentication_policies'))
    form = GroupForm()
    if form.validate_on_submit():
        group = UserManager.create_user_group(form.title.data.strip(), (form.description.data or '').strip())
        audit.log("User created group", target=group, actor=current_user)
        if form.editable_permission_keys:
            with audit.track(group, actor=current_user, message="User set new group's permissions and authentication policies"):
                _save_group_permissions(group, form)
                db.session.commit()
        flash('New group has been created.', 'success')
        return redirect(url_for('core.group_settings'))
    return render_template('system-settings/new-group.html', title="New Group", tab='groups', form=form, permission_groups=pm.grouped(), manage_permissions=manage_permissions)


@core.route('/system-settings/groups/<string:uuid36>', methods=['GET', 'POST'])
@login_required
@require_permission('groups.update')
def edit_group(uuid36):
    group = UserManager.get_user_group_by_uuid36(uuid36)
    if not group:
        abort(404)

    manage_permissions = current_user.can('users.update_permissions')
    GroupForm = build_group_form(pm, editing=True, manage_permissions=manage_permissions, manage_policies=current_user.can('users.update_authentication_policies'))
    form = GroupForm()

    users = UserManager.get_all_users(paginate=False)
    form.users.choices = [(user.id, user.name) for user in users]

    if form.validate_on_submit():
        with audit.track(group, actor=current_user, message="User updating group's settings"):
            group.title = form.title.data.strip()
            group.description = (form.description.data or '').strip()
            selected_user_ids = set(form.users.data)
            group.users = [user for user in users if user.id in selected_user_ids]
            _save_group_permissions(group, form)

            db.session.commit()
        _warn_group_permission_conflicts(group.users)
        flash('Your changes have been saved.', 'success')
        return redirect(url_for('core.group_settings'))

    if request.method == 'GET':
        form.title.data = group.title
        form.description.data = group.description
        form.users.data = [user.id for user in group.users]
        definitions = {record.key: record.value for record in group.permissions}
        for field_name, permission_key in form.permission_field_map.items():
            value = definitions.get(permission_key)
            form[field_name].data = '' if value is None else ('allow' if value else 'deny')
    return render_template('system-settings/edit-group.html', title="Edit Group", tab="groups", form=form, group=group, permission_groups=pm.grouped(), manage_permissions=manage_permissions)


@core.route('/system-settings/groups/delete/<string:uuid36>', methods=['POST'])
@login_required
@require_permission('groups.delete')
def delete_group(uuid36):
    if not ConfirmActionForm().validate_on_submit():
        abort(400)
    group = UserManager.get_user_group_by_uuid36(uuid36)
    if not group:
        abort(404)
    UserManager.delete_user_group(group)
    audit.log("User deleted group", target=group, actor=current_user)
    flash('Group has been deleted.', 'success')
    return redirect(url_for('core.group_settings'))


@core.route('/system-settings/system', methods=['GET', 'POST'])
@login_required
@require_permission('system.update')
def system_settings():
    form = build_system_settings_form(sm)()
    if form.setting_field_map and form.validate_on_submit():
        for field_name, key in form.setting_field_map.items():
            sm.set_system_setting(key, form[field_name].data)
        audit.log("User updated system settings: " + ", ".join(form.setting_field_map.values()), actor=current_user)
        flash('Your changes have been saved.', 'success')
    if request.method == 'GET':
        for field_name, key in form.setting_field_map.items():
            form[field_name].data = sm.system_setting(key)
    return render_template('system-settings/system.html', title="System Settings", tab='system', form=form)


@core.route('/system-settings/admin', methods=['GET', 'POST'])
@login_required
@require_permission('system.admin')
def admin():
    if not current_app.config.get('ADMIN_PANEL', False):
        flash('Admin panel is disabled.', 'error')
        abort(403)
    email_form = TestEmailForm(prefix='email')
    sms_form = TestSMSForm(prefix='sms')
    if request.method == 'POST' and not (email_form.submit.data or sms_form.submit.data):
        abort(400)

    if email_form.submit.data and email_form.validate_on_submit():
        error = 'SendGrid did not return a message ID. Check the SendGrid email activity for delivery details.'
        try:
            missing = [key for key in ('SENDGRID_API_KEY', 'SENDGRID_EMAIL_TEMPLATE_ID', 'FROM_EMAIL') if not current_app.config.get(key)]
            if missing:
                raise ValueError('Missing configuration: ' + ', '.join(missing))
            message_id = send_email(subject=email_form.subject.data, body=email_form.message.data, recipient=email_form.email.data, raise_errors=True)
        except Exception as exception:
            error = get_messaging_error(exception)
            message_id = None
        if message_id:
            audit.log("User sent admin test email", actor=current_user)
            flash('Test email submitted for delivery.', 'success')
            return redirect(url_for('core.admin'))
        audit.log("Admin test email failed", actor=current_user)
        current_app.logger.warning('Admin test email failed: %s', error)
        flash(f'Unable to send test email. {error}', 'error')

    elif sms_form.submit.data and sms_form.validate_on_submit():
        error = 'Twilio did not return a message ID. Check the Twilio messaging logs for delivery details.'
        try:
            missing = [key for key in ('TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN', 'FROM_PHONE_NUMBER') if not current_app.config.get(key)]
            if missing:
                raise ValueError('Missing configuration: ' + ', '.join(missing))
            message_id = send_sms(body=sms_form.body.data, recipient=sms_form.phone_number.data)
        except Exception as exception:
            error = get_messaging_error(exception)
            message_id = None
        if message_id:
            audit.log("User sent admin test sms", actor=current_user)
            flash('Test sms submitted for delivery.', 'success')
            return redirect(url_for('core.admin'))
        audit.log("Admin test sms failed", actor=current_user)
        current_app.logger.warning('Admin test sms failed: %s', error)
        flash(f'Unable to send test sms. {error}', 'error')

    if request.method == 'GET':
        email_form.email.data = current_user.email
        sms_form.phone_number.data = current_user.phone_number
    audit.log("User accessed admin page", actor=current_user)
    num_users = db.session.query(User).count()
    platform = get_platform_info()
    config = current_app.config
    routes = get_routes()
    blueprints = get_blueprints()
    extensions = get_extensions()
    update_status = get_update_status()
    return render_template('system-settings/admin.html', title="Admin", tab='system', num_users=num_users, platform=platform, config=config, routes=routes, blueprints=blueprints, extensions=extensions, update_status=update_status, email_form=email_form, sms_form=sms_form)


@core.route('/system-settings/admin/audit-log')
@login_required
@require_permission('system.admin')
def admin_audit_log():
    if not current_app.config.get('ADMIN_PANEL', False):
        flash('Admin panel is disabled.', 'error')
        abort(403)
    actor = request.args.get('user', '').strip()
    event_type = request.args.get('event_type', '').strip()
    page = max(1, request.args.get('page', 1, type=int))
    records, actors, event_types = audit.browse(actor=actor, event_type=event_type, page=page)
    events = [{'record': record, **audit.describe_event(record.message)} for record in records.items]
    audit.log("User accessed audit log", actor=current_user)
    return render_template('system-settings/audit-log.html', title="Audit Log", tab='system', records=records,
                           events=events, actors=actors, event_types=event_types, actor=actor, event_type=event_type)


@core.route('/system-settings/admin/sql-console', methods=["POST"])
@login_required
@require_permission('system.admin')
def admin_sql_console():
    if not current_app.config.get('ADMIN_PANEL', False):
        flash('Admin panel is disabled.', 'error')
        abort(403)
    query = request.form.get("query", "").strip()
    is_safe, error = is_safe_read_query(query)
    if not is_safe:
        audit.log("Blocked admin SQL console query", actor=current_user)
        return render_template("system-settings/sql-results.html", error=error, query=query, columns=[], rows=[], row_count=0)
    query = modify_query(query)
    try:
        result = db.session.execute(text(query))

        columns = list(result.keys())
        rows = [dict(row._mapping) for row in result.fetchall()]

        audit.log("User executed admin SQL console query", actor=current_user)
        return render_template("system-settings/sql-results.html", error=None, query=query, columns=columns, rows=rows, row_count=len(rows))

    except SQLAlchemyError as e:
        db.session.rollback()

        audit.log("Admin SQL console query failed", actor=current_user)
        return render_template("system-settings/sql-results.html", error=str(e), query=query, columns=[], rows=[], row_count=0)


@core.route('/bug-report', methods=["GET", "POST"], endpoint='bug_report')
@core.route('/feedback', methods=["GET", "POST"])
@login_required
def feedback():
    if not sm.system_setting('application.enable_feedback'):
        abort(404)
    form = FeedbackForm()
    if form.validate_on_submit():
        admin_email = sm.system_setting('application.admin_email')
        if not admin_email:
            flash('Feedback is unavailable until an admin email is configured in system settings.', 'error')
            return render_template('feedback.html', title="Feedback", form=form)
        subject = f"New Feedback Submission for {sm.system_setting('application.name')}"
        body = (f"User: {current_user.name} ({current_user.email})\n\n"
                f"Feedback Subject: {form.subject.data.strip()}\n"
                f"Feedback Message:\n{form.message.data.strip()}\n")
        send_email(subject, body, admin_email)
        audit.log("User submitted feedback", actor=current_user)
        flash('Your feedback has been sent.', 'success')
        return redirect(url_for('core.feedback'))
    return render_template('feedback.html', title="Feedback", form=form)


@core.route("/external-redirect")
def external_redirect():
    next_url = request.args.get("next", None)
    destination = normalize_external_url(next_url)
    if destination is None:
        abort(400)
    return render_template("external-redirect.html", title="External Website", url=destination)


@core.after_request
def api_key_security_headers(response):
    if request.endpoint in ('core.api_keys', 'core.edit_api_key', 'core.api_key_action', 'core.api_key_audit_log'):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Content-Security-Policy'] = "frame-ancestors 'none'"
    return response


def _api_key_response(key, raw_key):
    title = 'API Key Rotated' if key.rotated_at else 'API Key Created'
    response = current_app.make_response(render_template('system-settings/api-key-secret.html', title=title,
                                                         tab='api_keys', key=key, raw_key=raw_key))
    response.headers['Cache-Control'] = 'no-store'
    return response


@core.route('/system-settings/api-keys')
@login_required
@require_permission('api_keys.manage')
def api_keys():
    page = max(1, request.args.get('page', 1, type=int))
    keys = APIKeyManager.get_all_api_keys(page=page)
    return render_template('system-settings/api-keys.html', title='API Keys', tab='api_keys', keys=keys)


@core.route('/system-settings/api-keys/new', methods=['GET', 'POST'])
@core.route('/system-settings/api-keys/<string:uuid36>', methods=['GET', 'POST'])
@login_required
@require_permission('api_keys.manage')
def edit_api_key(uuid36=None):
    key = APIKeyManager.get_api_key_by_uuid36(uuid36) if uuid36 else None
    if uuid36 and key is None:
        abort(404)

    KeyForm = build_api_key_form(pm)
    form = KeyForm()
    form.submit.label.text = 'Save' if key else 'Create API Key'
    expiration = (key.utc(key.expires_at) - timedelta(days=1)).date() if key and key.expires_at else None
    form.original_expiration = expiration
    if form.validate_on_submit():
        permissions = [permission_key for field_name, permission_key in form.permission_field_map.items()
                       if form[field_name].data]
        values = dict(name=form.name.data, expires=form.expires.data,
                      permissions=permissions, actor=current_user)
        try:
            if key is None:
                key, raw_key = APIKeyManager.create(**values, creator=current_user._get_current_object())
                return _api_key_response(key, raw_key)
            APIKeyManager.update(key, **values)
        except ValueError as error:
            flash(str(error), 'error')
        else:
            flash('API key saved.', 'success')
            return redirect(url_for('core.edit_api_key', uuid36=key.uuid36))
    if request.method == 'GET' and key:
        form.name.data = key.name
        form.expires.data = expiration
        definitions = {record.key: record.value for record in key.permissions}
        for field_name, permission_key in form.permission_field_map.items():
            form[field_name].data = definitions.get(permission_key, False)
    return render_template('system-settings/edit-api-key.html', title='Edit API Key' if key else 'New API Key',
                           tab='api_keys', key=key, form=form, permission_groups=pm.grouped(scope='api', include_hidden=True),
                           permission_values={field_name: bool(form[field_name].data)
                                              for field_name in form.permission_field_map})


@core.route('/system-settings/api-keys/<string:uuid36>/<any(rotate,revoke):action>', methods=['POST'])
@login_required
@require_permission('api_keys.manage')
def api_key_action(uuid36, action):
    key = APIKeyManager.get_api_key_by_uuid36(uuid36)
    if key is None:
        abort(404)
    if not ConfirmActionForm().validate_on_submit():
        abort(400)
    if action == 'rotate':
        try:
            raw_key = APIKeyManager.rotate(key, actor=current_user)
        except ValueError as error:
            flash(str(error), 'error')
        else:
            return _api_key_response(key, raw_key)
    else:
        APIKeyManager.revoke(key, actor=current_user)
        flash('API key revoked.', 'success')
    return redirect(url_for('core.edit_api_key', uuid36=key.uuid36))


@core.route('/system-settings/api-keys/audit-log')
@login_required
@require_permission('api_keys.manage')
def api_key_audit_log():
    actor = request.args.get('user', '').strip()
    event_type = request.args.get('event_type', '').strip()
    page = max(1, request.args.get('page', 1, type=int))
    records, actors, event_types = audit.browse(actor=actor, event_type=event_type, page=page, category='api_keys')
    events = [{'record': record, **audit.describe_event(record.message)} for record in records.items]
    representations = set(actors) | {event['target'] for event in events}
    identifiers = [value[8:-1] for value in representations if value.startswith('<APIKey ') and value.endswith('>')]
    keys = db.session.scalars(db.select(APIKey).where(APIKey.uuid36.in_(identifiers))).all()
    key_labels = {repr(key): f'{key.name} ({key.masked_key})' for key in keys}
    key_urls = {repr(key): url_for('core.edit_api_key', uuid36=key.uuid36) for key in keys}
    for event in events:
        event['target_label'] = key_labels.get(event['target'], event['target'])
        event['target_url'] = key_urls.get(event['target'])
    return render_template('system-settings/audit-log.html', title='API Key Audit Log', tab='api_keys', records=records,
                           events=events, actors=actors, event_types=event_types, actor=actor, event_type=event_type, api_key_labels=key_labels)
