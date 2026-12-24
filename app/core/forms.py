from datetime import datetime, timezone
import json
from flask_wtf import FlaskForm
from wtforms import SubmitField, PasswordField, StringField, SelectField, BooleanField, EmailField, SelectMultipleField, DateField, Form, FormField
from wtforms.fields.simple import TelField, HiddenField, TextAreaField
from wtforms.validators import DataRequired, Email, EqualTo, Optional, Length, ValidationError
import phonenumbers
from app import db, shortcuts, sm
from app.models import User
from app.extensions.twilio_passkeys import get_passkey_service_sid
from .helper import normalize_phone_number, route_url
from .settings import SHORTCUT_SLOTS
from .speed_dial import DEFAULT_SHORTCUT_ICON, SHORTCUT_ICON_CHOICES, normalize_shortcut_icon, shortcut_preferences, shortcut_url

COUNTRY_CODE_CHOICES = [
    ("US", "US +1"),
    ("CA", "CA +1"),
    ("GB", "GB +44"),
    ("AU", "AU +61"),
    ("DE", "DE +49"),
    ("FR", "FR +33"),
    ("ES", "ES +34"),
    ("IT", "IT +39"),
    ("JP", "JP +81"),
    ("KR", "KR +82"),
    ("IN", "IN +91"),
    ("CN", "CN +86"),
    ("MX", "MX +52"),
    ("BR", "BR +55"),
]

THEME_CHOICES = {
    "Core Themes": [
        ("light", "Light"),
        ("dark", "Dark"),
    ],
    "Other Themes": [
        ("cupcake", "Cupcake"),
        ("bumblebee", "Bumblebee"),
        ("emerald", "Emerald"),
        ("corporate", "Corporate"),
        ("synthwave", "Synthwave"),
        ("retro", "Retro"),
        ("cyberpunk", "Cyberpunk"),
        ("valentine", "Valentine"),
        ("halloween", "Halloween"),
        ("garden", "Garden"),
        ("forest", "Forest"),
        ("aqua", "Aqua"),
        ("lofi", "Lofi"),
        ("pastel", "Pastel"),
        ("fantasy", "Fantasy"),
        ("wireframe", "Wireframe"),
        ("black", "Black"),
        ("luxury", "Luxury"),
        ("dracula", "Dracula"),
        ("cmyk", "Cmyk"),
        ("autumn", "Autumn"),
        ("business", "Business"),
        ("acid", "Acid"),
        ("lemonade", "Lemonade"),
        ("night", "Night"),
        ("coffee", "Coffee"),
        ("winter", "Winter"),
        ("dim", "Dim"),
        ("nord", "Nord"),
        ("sunset", "Sunset"),
        ("caramellatte", "Caramellatte"),
        ("abyss", "Abyss"),
        ("silk", "Silk"),
    ],
}


class SetupAccountForm(FlaskForm):
    name = StringField('Name', validators=[DataRequired()])
    password = PasswordField('Password', validators=[DataRequired()])
    confirm_password = PasswordField('Confirm New Password', validators=[DataRequired(), EqualTo('password')])
    two_factor_auth = BooleanField('Two-Factor Authentication')
    submit = SubmitField('Setup Account')


class PhoneNumberForm(FlaskForm):
    country_code = SelectField("Country Code", choices=COUNTRY_CODE_CHOICES, default="US", validators=[DataRequired()])
    phone_number = TelField('Phone Number')

    def __init__(self, *args, phone_user_id=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.phone_user_id = phone_user_id
        self.normalized_phone_number = None

    def validate_phone_number(self, field):
        raw_phone = (field.data or '').strip()
        self.normalized_phone_number = None
        if not raw_phone:
            return
        try:
            normalized_phone = normalize_phone_number(raw_phone, self.country_code.data or "US")
        except phonenumbers.NumberParseException:
            raise ValidationError("Error validating phone number")
        except ValueError:
            raise ValidationError("Phone number is not valid")
        user = db.session.scalar(db.select(User).where(User.phone_number == normalized_phone))
        if user and user.id != self.phone_user_id:
            raise ValidationError("An account with that phone number already exists.")
        self.normalized_phone_number = normalized_phone


class CreateAccountForm(PhoneNumberForm):
    name = StringField('Name', validators=[DataRequired()])
    email = EmailField('Email', validators=[DataRequired()])
    submit = SubmitField('Create Account')


class DeviceManagerForm(FlaskForm):
    device_trusted = BooleanField('Trust This Device')
    submit = SubmitField('Save')


class ChangePasswordForm(FlaskForm):
    current_password = PasswordField('Current Password', validators=[DataRequired()])
    new_password = PasswordField('New Password', validators=[DataRequired()])
    confirm_password = PasswordField('Confirm New Password', validators=[DataRequired(), EqualTo('new_password')])
    submit = SubmitField('Change Password')


class ProfileSettingsForm(PhoneNumberForm):
    name = StringField('Name', validators=[DataRequired()])
    profile_picture_url = HiddenField('Profile Picture')
    submit = SubmitField('Save')


class ShortcutPreferenceForm(Form):
    unavailable_choice = '_unavailable'

    choice = SelectField('Destination', default='')
    url = StringField('URL')
    icon = SelectField('Icon', choices=SHORTCUT_ICON_CHOICES, default=DEFAULT_SHORTCUT_ICON)
    custom_icon = StringField('Bootstrap Icon class')

    def validate_url(self, field):
        if self.choice.data != 'custom':
            return
        field.data = (field.data or '').strip()
        if not shortcut_url(field.data):
            raise ValidationError('Enter a relative URL or an absolute HTTP or HTTPS URL.')
        if len(self.setting_value()) > 2048:
            raise ValidationError('Enter a shorter URL.')

    def validate_custom_icon(self, field):
        if self.choice.data == 'custom' and self.icon.data == 'custom':
            if not normalize_shortcut_icon(field.data or ''):
                raise ValidationError('Enter a Bootstrap Icon class such as bi-airplane.')

    def setting_value(self) -> str | None:
        if self.choice.data == self.unavailable_choice:
            return None
        if self.choice.data != 'custom':
            return self.choice.data
        preference = {'url': self.url.data, 'icon': self.icon.data}
        if self.icon.data == 'custom':
            preference['custom_icon'] = normalize_shortcut_icon(self.custom_icon.data or '')
        return json.dumps(preference, ensure_ascii=False, separators=(',', ':'))


class ApplicationSettingsForm(FlaskForm):
    theme = SelectField("Visual Theme", choices=THEME_CHOICES, default="light", validators=[DataRequired()])
    shortcut_1 = FormField(ShortcutPreferenceForm, label='Shortcut 1')
    shortcut_2 = FormField(ShortcutPreferenceForm, label='Shortcut 2')
    shortcut_3 = FormField(ShortcutPreferenceForm, label='Shortcut 3')
    shortcut_4 = FormField(ShortcutPreferenceForm, label='Shortcut 4')
    submit = SubmitField('Save')

    def __init__(self, user: User):
        choices = [('', 'None')]
        choices.extend((spec.key, spec.name) for spec in shortcuts.all() if shortcuts.url(spec))
        choices.append(('custom', 'Custom'))
        available = {key for key, _ in choices}
        icon_choices = {icon for icon, _ in SHORTCUT_ICON_CHOICES}
        preferences = shortcut_preferences(user)
        for preference in preferences.values():
            if preference['choice'] not in available:
                preference['choice'] = ShortcutPreferenceForm.unavailable_choice if shortcuts.get(preference['choice']) else ''
            if 'icon' in preference and preference['icon'] not in icon_choices:
                # Earlier preferences stored the typed class directly in the icon field.
                preference['custom_icon'] = preference['icon']
                preference['icon'] = 'custom'

        super().__init__(data={'theme': user.get_setting('preferences.theme') or 'light', **preferences})
        if not sm.can_manage('preferences.theme'):
            del self['theme']
        for slot in SHORTCUT_SLOTS:
            if not sm.can_manage(f'preferences.{slot}'):
                del self[slot]
        for field in self.shortcut_fields:
            field.choice.choices = choices
            if preferences.get(field.name, {}).get('choice') == ShortcutPreferenceForm.unavailable_choice:
                field.choice.choices = [*choices, (ShortcutPreferenceForm.unavailable_choice, 'Unavailable')]

    @property
    def shortcut_fields(self):
        return [self[slot] for slot in SHORTCUT_SLOTS if slot in self]


class NotificationSettingsForm(FlaskForm):
    security_alerts_email = BooleanField('Email')
    security_alerts_text = BooleanField('Text')
    submit = SubmitField('Save')

    setting_fields = {
        'security_alerts_email': 'notifications.security_alerts_via_email',
        'security_alerts_text': 'notifications.security_alerts_via_text',
    }


class MassNotificationForm(FlaskForm):
    subject = StringField('Subject', validators=[DataRequired(), Length(max=512)])
    message = TextAreaField('Message', validators=[DataRequired()])
    link = StringField('Link (Optional)', validators=[Optional(), Length(max=2048)])
    channel = SelectField('Channel', choices=[('web', 'Web'), ('email', 'Email and Web')], default='web', validators=[DataRequired()])
    groups = SelectMultipleField('Groups', coerce=int, validators=[DataRequired(message='Select at least one group.')])
    submit = SubmitField('Send Notification')

    def validate_link(self, field):
        field.data = field.data.strip()
        try:
            valid_link = route_url(field.data)
        except ValueError:
            raise ValidationError('Enter a valid link.')
        if valid_link == '/' and field.data != '/':
            raise ValidationError('Enter a valid link.')


class SecuritySettingsForm(FlaskForm):
    two_factor_auth = BooleanField('Two-Factor Authentication', description='Require another form of authentication for every password login.')
    two_factor_alternative_logins = BooleanField('Two-Factor Authentication Applies to Alternative Login Methods', description='Also apply your two-factor authentication setting to magic-link and OAuth logins.')
    unknown_device_requires_2fa = BooleanField('Unknown Device Requires Two-Factor Authentication', description='Require 2FA on untrusted devices, regardless of login method or your other 2FA settings.')
    password_breach_check = BooleanField('Password Breach Checking', description='When logging in with a password, check whether it has appeared in a known data breach.')
    submit = SubmitField('Save')

    authentication_settings = {
        'two_factor_auth': ('security.two_factor_auth', 'authentication_policies.2fa_required'),
        'two_factor_alternative_logins': ('security.2fa_applies_to_alternative_login_methods', 'authentication_policies.2fa_applies_to_alternative_login_methods'),
        'unknown_device_requires_2fa': ('security.unknown_device_requires_2fa', 'authentication_policies.unknown_device_requires_2fa'),
        'password_breach_check': ('security.password_breach_check', 'authentication_policies.password_breach_checking'),
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if get_passkey_service_sid():
            self.two_factor_alternative_logins.description = (
                'Also apply your two-factor authentication setting to passkey, magic-link, and OAuth logins.'
            )


class NewUserForm(PhoneNumberForm):
    name = StringField('Name', validators=[DataRequired()])
    email = EmailField('Email', validators=[DataRequired()])
    submit = SubmitField('Create User')


class BasicEditUserForm(FlaskForm):
    name = StringField('Name', validators=[DataRequired()])
    status = SelectField('Status', choices=[('active', 'Active'), ('disabled', 'Disabled'), ('pending', 'Pending')], validators=[DataRequired()])
    password = PasswordField('Password')
    user_manager = BooleanField('User Manager')
    submit = SubmitField('Save')


class TOTPVerifyForm(FlaskForm):
    code = StringField('Authentication Code', validators=[DataRequired()])
    submit = SubmitField('Submit')


class ConfirmActionForm(FlaskForm):
    submit = SubmitField('Confirm')


class PasskeyForm(FlaskForm):
    name = StringField('Passkey Name', validators=[DataRequired(), Length(max=64)],
                       filters=[lambda value: (value or '').strip()])
    submit = SubmitField('Add Passkey')


class SystemSettingsForm(FlaskForm):
    submit = SubmitField('Save')


class TestEmailForm(FlaskForm):
    email = EmailField('Email', validators=[DataRequired()])
    subject = StringField('Subject', validators=[DataRequired()])
    message = TextAreaField('Message', validators=[DataRequired()])
    submit = SubmitField('Send Test Email')

    def validate_email(self, field):
        field.data = field.data.strip()
        Email()(self, field)


class TestSMSForm(FlaskForm):
    phone_number = TelField('Phone Number', validators=[DataRequired()])
    body = TextAreaField('Body', validators=[DataRequired()])
    submit = SubmitField('Send Test SMS')

    def validate_phone_number(self, field):
        try:
            field.data = normalize_phone_number(field.data.strip())
        except (phonenumbers.NumberParseException, ValueError):
            raise ValidationError('Phone number is not valid')


def build_system_settings_form(settings_manager):
    fields = {}
    setting_field_map = {}
    setting_groups = {}
    for group, settings in settings_manager.grouped(scope="system").items():
        for setting in settings:
            if not settings_manager.can_manage(setting.setting, scope="system"):
                continue
            field_name = setting.setting_field_name
            options = dict(label=setting.key, description=setting.description)
            fields[field_name] = (
                BooleanField(**options) if isinstance(setting.default, bool)
                else StringField(**options, validators=[Length(max=2048)])
            )
            setting_field_map[field_name] = setting.setting
            setting_groups.setdefault(group, []).append(setting)

    DynamicSystemSettingsForm = type('DynamicSystemSettingsForm', (SystemSettingsForm,), fields)
    DynamicSystemSettingsForm.setting_field_map = setting_field_map
    DynamicSystemSettingsForm.setting_groups = setting_groups
    return DynamicSystemSettingsForm


class NewGroupForm(FlaskForm):
    title = StringField('Title', validators=[DataRequired()])
    description = StringField('Description', validators=[Length(max=256)])
    submit = SubmitField('Create Group')


class EditGroupForm(FlaskForm):
    title = StringField('Title', validators=[DataRequired()])
    description = StringField('Description', validators=[Length(max=256)])
    users = SelectMultipleField('Users', coerce=lambda v: int(v) if v else None, validators=[Optional()])
    submit = SubmitField('Save')


class APIKeyForm(FlaskForm):
    name = StringField('Name', validators=[DataRequired(), Length(max=256)])
    expires = DateField('Expiration Date (UTC)', validators=[Optional()])
    submit = SubmitField('Save')

    def validate_expires(self, field):
        if field.data and field.data < datetime.now(timezone.utc).date():
            # Allow unrelated edits without renewing an already expired key.
            if field.data != getattr(self, 'original_expiration', None):
                raise ValidationError('Expiration must be today or later (UTC).')


class FeedbackForm(FlaskForm):
    subject = SelectField(
        'Subject',
        choices=['General Feedback', 'Issue/Bug', 'Feature Request', 'Account/Access', 'Other'],
        default='General Feedback',
        validators=[DataRequired()],
    )
    message = TextAreaField('Message', validators=[DataRequired()])
    submit = SubmitField('Send Feedback')


def build_edit_user_form(permission_manager):
    fields = {}
    permission_field_map = {}
    permission_specs = []

    for permission in permission_manager.all():
        field_name = permission.permission_field_name

        fields[field_name] = BooleanField(
            label=permission.label,
            description=permission.description,
        )

        permission_field_map[field_name] = permission.permission
        permission_specs.append(permission)

    DynamicEditUserForm = type(
        "DynamicEditUserForm",
        (BasicEditUserForm,),
        fields,
    )

    DynamicEditUserForm.permission_field_map = permission_field_map
    DynamicEditUserForm.permission_specs = permission_specs

    return DynamicEditUserForm


def build_group_form(permission_manager, editing=False, manage_permissions=True, manage_policies=False):
    fields = {}
    permission_field_map = {}
    editable_permission_keys = set()
    for permission in permission_manager.all():
        can_edit = manage_policies if permission.is_authentication_policy else manage_permissions
        if can_edit:
            editable_permission_keys.add(permission.permission)
        field_name = permission.permission_field_name
        fields[field_name] = SelectField(
            label=permission.label,
            description=permission.description,
            choices=[('', 'Not defined'), ('allow', 'Enabled' if permission.is_authentication_policy else 'Allow'), ('deny', 'Disabled' if permission.is_authentication_policy else 'Deny')],
            default='',
        )
        permission_field_map[field_name] = permission.permission

    class GroupForm(EditGroupForm if editing else NewGroupForm):
        def validate(self, extra_validators=None):
            # Ignore unauthorized definitions, including invalid submitted values.
            for field_name, permission_key in self.permission_field_map.items():
                if permission_key not in editable_permission_keys:
                    self[field_name].data = ''
            return super().validate(extra_validators=extra_validators)

    DynamicGroupForm = type('DynamicGroupForm', (GroupForm,), fields)
    DynamicGroupForm.permission_field_map = permission_field_map
    DynamicGroupForm.editable_permission_keys = editable_permission_keys
    return DynamicGroupForm


def build_api_key_form(permission_manager):
    fields = {}
    permission_field_map = {}
    for permission in permission_manager.all(scope='api', include_hidden=True):
        field_name = permission.permission_field_name
        fields[field_name] = BooleanField(label=permission.label, description=permission.description)
        permission_field_map[field_name] = permission.permission

    DynamicAPIKeyForm = type('DynamicAPIKeyForm', (APIKeyForm,), fields)
    DynamicAPIKeyForm.permission_field_map = permission_field_map
    return DynamicAPIKeyForm
