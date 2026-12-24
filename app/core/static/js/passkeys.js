const passkeyForm = document.querySelector('[data-passkey-form]');
const passkeySubmit = passkeyForm.querySelector('[type="submit"]');
const passkeyError = passkeyForm.querySelector('[data-error]');
const isPasskeyEnrollment = passkeyForm.dataset.passkeyForm === 'create';
const passkeyFailureMessage = isPasskeyEnrollment
    ? 'Unable to add the passkey. Please try again.'
    : 'Passkey sign-in failed. Try again or use another method.';

function showPasskeyError(message) {
    passkeyError.textContent = message;
    passkeyError.hidden = false;
}

async function postPasskeyForm(url, body) {
    const response = await fetch(url, {
        method: 'POST',
        body
    });
    if (response.redirected) {
        window.location.assign(response.url);
        return null;
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        showPasskeyError(data.error || passkeyFailureMessage);
        return null;
    }
    return data;
}

const parseOptions = isPasskeyEnrollment
    ? window.PublicKeyCredential?.parseCreationOptionsFromJSON
    : window.PublicKeyCredential?.parseRequestOptionsFromJSON;

if (!window.isSecureContext || !parseOptions || !window.PublicKeyCredential.prototype.toJSON) {
    showPasskeyError('This browser cannot use passkeys. Try a supported browser.');
} else {
    passkeySubmit.disabled = false;
    passkeyForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (passkeySubmit.disabled) {
            return;
        }
        passkeySubmit.disabled = true;
        passkeyError.hidden = true;
        try {
            const data = new FormData(passkeyForm);
            const challenge = await postPasskeyForm(passkeyForm.action, data);
            if (!challenge) {
                return;
            }
            const publicKey = parseOptions.call(PublicKeyCredential, challenge.options);
            const credential = isPasskeyEnrollment
                ? await navigator.credentials.create({publicKey})
                : await navigator.credentials.get({publicKey});
            data.set('credential', JSON.stringify(credential.toJSON()));
            const result = await postPasskeyForm(passkeyForm.dataset.verifyUrl, data);
            if (result) {
                window.location.assign(result.location);
            }
        } catch (error) {
            showPasskeyError(error.name === 'NotAllowedError'
                ? 'The passkey prompt was canceled or timed out. Try again.'
                : passkeyFailureMessage);
        } finally {
            passkeySubmit.disabled = false;
        }
    });
}
