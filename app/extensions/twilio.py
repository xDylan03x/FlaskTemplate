from flask import current_app
from twilio.rest import Client
from werkzeug.local import LocalProxy


class TwilioConfigurationError(RuntimeError):
    pass


def create_twilio_client(config, *, http_client=None) -> Client:
    return Client(
        username=config["TWILIO_API_KEY_SID"],
        password=config["TWILIO_API_KEY_SECRET"],
        account_sid=config["TWILIO_ACCOUNT_SID"],
        http_client=http_client,
    )


def _get_twilio_client() -> Client:
    client = current_app.extensions.get("twilio")
    if client is None:
        raise TwilioConfigurationError("Twilio account SID and API key credentials are required.")
    return client


twilio_client = LocalProxy(_get_twilio_client)
