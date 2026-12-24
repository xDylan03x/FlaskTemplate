import base64
import json
import re

from flask import current_app, request
from twilio.http.http_client import TwilioHttpClient

from app import db
from app.models import Passkey
from .twilio import TwilioConfigurationError, create_twilio_client


def get_passkey_service_sid() -> str | None:
    if current_app.config.get('ENABLE_PASSKEYS'):
        return current_app.config.get('TWILIO_SERVICE_SID')
    return None


def passkey_service(service_sid: str):
    config = current_app.config
    if not (config.get('TWILIO_ACCOUNT_SID') and config.get('TWILIO_API_KEY_SID')
            and config.get('TWILIO_API_KEY_SECRET')):
        raise TwilioConfigurationError('Twilio API key credentials are required.')
    client = create_twilio_client(config, http_client=TwilioHttpClient(timeout=10, max_retries=0))
    return client.verify.v2.services(service_sid)


def active_passkeys():
    return db.select(Passkey).where(
        Passkey.service_sid == get_passkey_service_sid(),
        Passkey.credential_id.is_not(None), Passkey.verified_at.is_not(None), Passkey.revoked_at.is_(None),
    )


def log_passkey_provider_error(action: str, exception: Exception) -> None:
    current_app.logger.warning('Passkey %s failed (%s, HTTP %s, code %s)', action,
                               type(exception).__name__, getattr(exception, 'status', None),
                               getattr(exception, 'code', None))


def decode_webauthn_value(value: str) -> bytes:
    padding = '=' * (-len(value) % 4)
    return base64.b64decode(value + padding, altchars=b'-_', validate=True)


def read_passkey_credential(challenge: str, ceremony: str) -> dict:
    payload = request.form.get('credential', '')
    if len(payload) > 65536:
        raise ValueError('Passkey response is too large.')
    credential = json.loads(payload)
    client_data = json.loads(decode_webauthn_value(credential['response']['clientDataJSON']))
    if (credential['type'] != 'public-key' or credential['id'] != credential['rawId']
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,1400}', credential['id'])
            or credential['authenticatorAttachment'] not in ('platform', 'cross-platform')
            or client_data['type'] != ceremony or client_data['challenge'] != challenge
            or client_data['origin'] != request.host_url.rstrip('/') or client_data.get('crossOrigin')):
        raise ValueError('Invalid passkey response.')
    return credential
