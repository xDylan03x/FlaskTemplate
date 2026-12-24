import re

from flask import abort, current_app, jsonify, request, session, url_for
from flask_login import current_user
from twilio.base.exceptions import TwilioRestException
from twilio.rest.verify.v2.service.approve_challenge import ApproveChallengeList
from twilio.rest.verify.v2.service.new_challenge import NewChallengeList

from app import db
from app.auth import auth
from app.model_managers import LoginTokenManager, UserDeviceManager
from app.models import Passkey, User
from app.extensions.twilio import TwilioConfigurationError
from app.extensions.twilio_passkeys import active_passkeys, decode_webauthn_value, get_passkey_service_sid, \
    log_passkey_provider_error, passkey_service, read_passkey_credential
from ..core.forms import ConfirmActionForm
from .forms import TwoFactorAuthPasskeyForm
from .routes import PASSKEY_LOGIN_SOURCE, _can_trust_device, _complete_two_factor_auth, _login_refresh, _two_factor_methods


PASSKEY_CHALLENGE_SOURCE = 'passkey challenge'
PASSKEY_REJECTED = 'Passkey not accepted. Try another passkey or sign-in method.'
PASSKEY_RESTART = 'This passkey request is no longer valid. Start again.'
PASSKEY_UNAVAILABLE = 'Passkey sign-in is unavailable. Use another sign-in method.'


def _service_sid() -> str:
    service_sid = get_passkey_service_sid()
    if not service_sid:
        abort(404)
    if session.get('actual_user'):
        abort(403)
    return service_sid


def _second_factor_login(raw_token: str):
    login_token = LoginTokenManager.get_login_token(raw_token)
    if (not login_token or not login_token.is_valid(raw_token) or not login_token.immediate_login
            or login_token.two_factor_verified or login_token.reset_password or login_token.create_account
            or login_token.for_impersonation or login_token.verify_phone_number
            or (login_token.auth_source == 'magic link' and login_token.magic_link_channel not in ('email', 'text'))):
        abort(403)
    user = db.session.get(User, login_token.user_id) if login_token.user_id else None
    if (not user or not user.can_login()
            or 'Passkey' not in _two_factor_methods(user, login_token.magic_link_channel, login_token.auth_source)):
        abort(403)
    _login_refresh(login_token.next_url, user)
    return login_token, user


@auth.route('/passkey/challenge', methods=['POST'])
@auth.route('/2fa/<string:raw_token>/passkey/challenge', methods=['POST'])
def passkey_challenge(raw_token: str = None):
    service_sid = _service_sid()
    if not ConfirmActionForm().validate_on_submit():
        abort(400)

    if raw_token:
        login_token, user = _second_factor_login(raw_token)
        next_url = login_token.next_url
    else:
        login_token = None
        next_url = request.args.get('next')
        user = current_user if _login_refresh(next_url) else None

    credentials = []
    if user is not None:
        credentials = db.session.scalars(active_passkeys().where(Passkey.user_id == user.id)).all()
        if not credentials or not user.passkey_identity or not user.can_login() or user.status != 'active':
            return jsonify(error=PASSKEY_REJECTED), 400

    challenge_request = NewChallengeList.CreatePasskeysChallengeRequest({
        'identity': user.passkey_identity if user is not None else None,
    })
    try:
        provider_challenge = passkey_service(service_sid).new_challenge().create(challenge_request)
    except (TwilioRestException, TwilioConfigurationError, OSError) as exception:
        log_passkey_provider_error('challenge', exception)
        return jsonify(error=PASSKEY_UNAVAILABLE), 503

    options = provider_challenge.options or {}
    if isinstance(options, dict):
        options = options.get('publicKey', options)
    if (not isinstance(options, dict) or not isinstance(options.get('challenge'), str) or not options['challenge']
            or not re.fullmatch(r'YC[0-9a-fA-F]{32}', provider_challenge.sid or '')
            or provider_challenge.account_sid != current_app.config['TWILIO_ACCOUNT_SID']
            or provider_challenge.service_sid != service_sid or provider_challenge.factor_type != 'passkeys'
            or provider_challenge.status != 'pending'):
        return jsonify(error=PASSKEY_UNAVAILABLE), 503
    options['userVerification'] = 'required'
    if credentials:
        options['allowCredentials'] = [{'type': 'public-key', 'id': key.credential_id} for key in credentials]

    # Use a non-redeemable login token so even a replayed session cookie cannot reuse the challenge.
    _, attempt_token = LoginTokenManager.create_login_token(
        next_url=next_url, auth_source=PASSKEY_CHALLENGE_SOURCE, user_id=user.id if user is not None else None,
    )
    session['passkey_challenge'] = {
        'attempt': attempt_token,
        'challenge': options['challenge'],
        'sid': provider_challenge.sid,
        'service': service_sid,
        'parent': login_token.uuid36 if login_token else None,
        'user': user.get_id() if user is not None else None,
    }
    return jsonify(options=options)


def _approval_request(expected_challenge: str) -> ApproveChallengeList.ApprovePasskeysChallengeRequest:
    credential = read_passkey_credential(expected_challenge, 'webauthn.get')
    response = credential['response']
    authenticator_data = decode_webauthn_value(response['authenticatorData'])
    # Twilio verifies the signature over this data, including the presence and verification flags.
    if (len(authenticator_data) < 37 or (authenticator_data[32] & 0x05) != 0x05
            or not isinstance(response['signature'], str) or not response['signature']):
        raise ValueError('Invalid passkey assertion.')
    return ApproveChallengeList.ApprovePasskeysChallengeRequest({
        **credential,
        'response': ApproveChallengeList.ApprovePasskeysChallengeRequestResponse(response),
    })


@auth.route('/passkey/verify', methods=['POST'])
@auth.route('/2fa/<string:raw_token>/passkey/verify', methods=['POST'])
def verify_passkey(raw_token: str = None):
    service_sid = _service_sid()
    form = TwoFactorAuthPasskeyForm()
    if not form.validate_on_submit():
        abort(400)

    challenge = session.pop('passkey_challenge', None)
    if not challenge or challenge['service'] != service_sid:
        return jsonify(error=PASSKEY_RESTART), 400
    login_token, expected_user = _second_factor_login(raw_token) if raw_token else (None, None)
    if challenge['parent'] != (login_token.uuid36 if login_token else None):
        return jsonify(error=PASSKEY_RESTART), 400

    attempt_token = LoginTokenManager.get_login_token(challenge['attempt'])
    if (not attempt_token or attempt_token.auth_source != PASSKEY_CHALLENGE_SOURCE
            or not attempt_token.is_valid(challenge['attempt']) or not LoginTokenManager.claim_login_token(attempt_token)):
        db.session.rollback()
        return jsonify(error=PASSKEY_RESTART), 400
    db.session.commit()

    try:
        credential = _approval_request(challenge['challenge'])
    except (KeyError, TypeError, ValueError):
        return jsonify(error=PASSKEY_REJECTED), 400
    passkey = db.session.scalar(active_passkeys().where(Passkey.credential_id == credential.id))
    user = db.session.get(User, passkey.user_id) if passkey else None
    if (not user or not user.can_login() or user.status != 'active'
            or (expected_user is not None and expected_user.id != user.id)
            or (challenge['user'] is not None and challenge['user'] != user.get_id())):
        return jsonify(error=PASSKEY_REJECTED), 401
    _login_refresh(attempt_token.next_url, user)
    user_uuid = user.get_id()

    try:
        approval = passkey_service(service_sid).approve_challenge.update(credential)
    except (TwilioRestException, TwilioConfigurationError, OSError) as exception:
        log_passkey_provider_error('approval', exception)
        return jsonify(error=PASSKEY_UNAVAILABLE), 503

    db.session.refresh(user)
    if (approval.status != 'approved' or approval.sid != challenge['sid'] or approval.service_sid != service_sid
            or approval.account_sid != current_app.config['TWILIO_ACCOUNT_SID'] or approval.factor_type != 'passkeys'
            or (approval.identity and approval.identity != user.passkey_identity)
            or (approval.factor_sid and approval.factor_sid != passkey.factor_sid)
            or user.get_id() != user_uuid or not user.can_login() or user.status != 'active'
            or db.session.scalar(active_passkeys().where(Passkey.id == passkey.id)) is None):
        return jsonify(error=PASSKEY_REJECTED), 401
    _login_refresh(attempt_token.next_url, user)

    if raw_token:
        login_token, user = _second_factor_login(raw_token)
        device = UserDeviceManager.find_device(user.id)
        _complete_two_factor_auth(user, login_token, form, _can_trust_device(login_token, device), passkey.uuid36)
    else:
        login_token, raw_token = LoginTokenManager.create_login_token(
            user_id=user.id, immediate_login=True, next_url=attempt_token.next_url,
            auth_source=PASSKEY_LOGIN_SOURCE, passkey_uuid=passkey.uuid36,
        )
    session['passkey_login'] = {'token': login_token.uuid36, 'user': user_uuid}
    return jsonify(location=url_for('auth.login_with_token', raw_token=raw_token))
