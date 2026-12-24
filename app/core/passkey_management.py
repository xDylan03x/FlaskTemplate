from datetime import datetime, timedelta, timezone
from functools import wraps
import re
from uuid import uuid4

from flask import abort, current_app, flash, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user
from sqlalchemy.exc import IntegrityError
from twilio.base.exceptions import TwilioRestException
from twilio.rest.verify.v2.service.new_factor import NewFactorList
from twilio.rest.verify.v2.service.new_verify_factor import NewVerifyFactorList

from app import audit, db
from app.core import core
from app.models import Passkey, User
from app.extensions.twilio import TwilioConfigurationError
from app.extensions.twilio_passkeys import get_passkey_service_sid, log_passkey_provider_error, passkey_service, \
    read_passkey_credential
from .forms import ConfirmActionForm, PasskeyForm
from .helper import parse_user_agent
from .routes import _fresh_account_login_required


ENROLLMENT_LIFETIME = timedelta(minutes=5)


def _passkey_management_required(view):
    protected_view = _fresh_account_login_required(view)

    @wraps(view)
    def manage_passkey(*args, **kwargs):
        if not current_app.config.get('ENABLE_PASSKEYS'):
            abort(404)
        return protected_view(*args, **kwargs)

    return manage_passkey


def _get_passkey_identity() -> str:
    if not current_user.passkey_identity:
        db.session.execute(db.update(User).where(
            User.id == current_user.id, User.passkey_identity.is_(None),
        ).values(passkey_identity=uuid4().hex))
        db.session.commit()
    return current_user.passkey_identity


def _enrollment_service_sid() -> str:
    service_sid = get_passkey_service_sid()
    if not service_sid or current_user.status != 'active':
        abort(404)
    return service_sid


def _matches_passkey_factor(factor, service_sid: str, identity: str, status: str) -> bool:
    return (factor.account_sid == current_app.config['TWILIO_ACCOUNT_SID']
            and factor.service_sid == service_sid and factor.identity == identity
            and factor.factor_type == 'passkeys' and factor.status == status)


def _get_credential_request(challenge: str) -> NewVerifyFactorList.VerifyPasskeysFactorRequest:
    credential = read_passkey_credential(challenge, 'webauthn.create')
    response = credential['response']
    if not isinstance(response['attestationObject'], str) or not response['attestationObject']:
        raise ValueError('Invalid passkey response.')
    return NewVerifyFactorList.VerifyPasskeysFactorRequest({
        **credential,
        'response': NewVerifyFactorList.VerifyPasskeysFactorRequestResponse(response),
    })


@core.route('/account-settings/security/passkeys')
@_passkey_management_required
def passkeys():
    records = db.session.scalars(db.select(Passkey).where(
        Passkey.user_id == current_user.id, Passkey.verified_at.is_not(None),
    ).order_by(Passkey.verified_at.desc(), Passkey.id.desc())).all()
    service_sid = get_passkey_service_sid()
    can_enroll = bool(service_sid) and current_user.status == 'active'
    if not can_enroll and not current_user.passkey_identity:
        abort(404)
    return render_template('account-settings/passkeys.html', title='Passkeys', tab='security',
                           records=records, confirm_form=ConfirmActionForm(),
                           can_enroll=can_enroll, service_sid=service_sid)


@core.route('/account-settings/security/passkeys/enroll', methods=['GET', 'POST'])
@_passkey_management_required
def enroll_passkey():
    service_sid = _enrollment_service_sid()
    if request.method == 'GET':
        device = parse_user_agent(request.user_agent.string)
        name = device['device_model'] or device['device_os'] or 'Passkey'
        form = PasskeyForm(name=name[:64])
        return render_template('account-settings/new-passkey.html', title='Add Passkey', tab='security', form=form)

    form = PasskeyForm()
    if not form.validate_on_submit():
        return jsonify(error='Check the passkey name and try again.'), 400

    identity = _get_passkey_identity()
    factor_request = NewFactorList.CreateNewPasskeysFactorRequest({
        'friendly_name': form.name.data,
        'identity': identity,
        'config': NewFactorList.CreateNewPasskeysFactorRequestConfig({
            'discoverable_credentials': 'required', 'user_verification': 'required',
        }),
    })
    try:
        factor = passkey_service(service_sid).new_factors.create(factor_request)
    except (TwilioRestException, TwilioConfigurationError, OSError) as exception:
        log_passkey_provider_error('enrollment', exception)
        return jsonify(error='Unable to start passkey setup. Please try again.'), 503

    options = factor.options or {}
    if isinstance(options, dict):
        options = options.get('publicKey', options)
    if (not isinstance(options, dict) or not isinstance(options.get('challenge'), str)
            or not options['challenge'] or not re.fullmatch(r'YF[0-9a-fA-F]{32}', factor.sid or '')
            or not _matches_passkey_factor(factor, service_sid, identity, 'unverified')):
        return jsonify(error='Unable to start passkey setup. Please try again.'), 503
    selection = options.setdefault('authenticatorSelection', {})
    selection.update(residentKey='required', requireResidentKey=True, userVerification='required')
    if isinstance(options.get('pubKeyCredParams'), dict):
        options['pubKeyCredParams'] = [options['pubKeyCredParams']]

    now = datetime.now(timezone.utc)
    db.session.execute(db.delete(Passkey).where(
        Passkey.user_id == current_user.id, Passkey.verified_at.is_(None), Passkey.created_at < now - timedelta(days=1),
    ))
    passkey = Passkey(user_id=current_user.id, name=form.name.data, service_sid=service_sid,
                      factor_sid=factor.sid, enrollment_expires_at=now + ENROLLMENT_LIFETIME)
    db.session.add(passkey)
    db.session.commit()
    session['passkey_enrollment'] = {'id': passkey.uuid36, 'challenge': options['challenge']}
    return jsonify(options=options)


@core.route('/account-settings/security/passkeys/verify', methods=['POST'])
@_passkey_management_required
def verify_passkey():
    service_sid = _enrollment_service_sid()
    user_uuid = current_user.get_id()
    if not ConfirmActionForm().validate_on_submit():
        abort(400)
    enrollment = session.pop('passkey_enrollment', None)
    if not enrollment:
        return jsonify(error='Passkey setup expired. Start again.'), 400
    try:
        credential = _get_credential_request(enrollment['challenge'])
    except (KeyError, TypeError, ValueError):
        return jsonify(error='Unable to verify the passkey. Start setup again.'), 400

    # Claim the attempt before calling Twilio so concurrent submissions cannot reuse it.
    claimed = db.session.execute(db.update(Passkey).where(
        Passkey.uuid36 == enrollment['id'], Passkey.user_id == current_user.id,
        Passkey.service_sid == service_sid, Passkey.enrollment_expires_at > datetime.now(timezone.utc),
    ).values(enrollment_expires_at=None).execution_options(synchronize_session=False))
    if claimed.rowcount != 1:
        db.session.rollback()
        return jsonify(error='Passkey setup expired. Start again.'), 400
    db.session.commit()
    passkey = db.session.scalar(db.select(Passkey).filter_by(uuid36=enrollment['id']))
    try:
        factor = passkey_service(service_sid).new_verify_factors.update(credential)
    except (TwilioRestException, TwilioConfigurationError, OSError) as exception:
        log_passkey_provider_error('verification', exception)
        return jsonify(error='Unable to verify the passkey. Start setup again.'), 503
    db.session.refresh(current_user._get_current_object())
    if (current_user.get_id() != user_uuid or not current_user.can_login() or current_user.status != 'active'
            or factor.sid != passkey.factor_sid
            or not _matches_passkey_factor(factor, service_sid, current_user.passkey_identity, 'verified')):
        return jsonify(error='Unable to verify the passkey. Start setup again.'), 400

    passkey.credential_id = credential.id
    passkey.verified_at = datetime.now(timezone.utc)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify(error='Unable to save the passkey. Start setup again.'), 409
    audit.log('User added a passkey', actor=current_user)
    flash('Passkey added.', 'success')
    return jsonify(location=url_for('core.passkeys'))


@core.route('/account-settings/security/passkeys/<string:uuid36>/remove', methods=['POST'])
@_passkey_management_required
def remove_passkey(uuid36: str):
    if not ConfirmActionForm().validate_on_submit():
        abort(400)
    passkey = db.session.scalar(db.select(Passkey).where(
        Passkey.uuid36 == uuid36, Passkey.user_id == current_user.id, Passkey.verified_at.is_not(None),
    ))
    if passkey is None:
        abort(404)
    if passkey.revoked_at is None:
        # Disable local use even if the provider removal has to be retried.
        passkey.revoked_at = datetime.now(timezone.utc)
        db.session.commit()
        audit.log('User revoked a passkey', actor=current_user)

    removed = False
    try:
        service = passkey_service(passkey.service_sid)
        removed = service.entities(current_user.passkey_identity).factors(passkey.factor_sid).delete()
    except TwilioRestException as exception:
        removed = exception.status == 404 and exception.code == 20404
        if not removed:
            log_passkey_provider_error('removal', exception)
    except (TwilioConfigurationError, OSError) as exception:
        log_passkey_provider_error('removal', exception)
    if removed:
        db.session.delete(passkey)
        db.session.commit()
        flash('Passkey removed.', 'success')
    else:
        flash('Passkey disabled. Please retry removal.', 'warning')
    return redirect(url_for('core.passkeys'), code=303)
