"""Account resolution at provider callback (DES-22).

STUB — the full logic is task B4 (next wave). The provider
flows (google.py, github.py) are complete up to the call into
resolve_login(); B4 implements it here without changing the
provider code.

Contract for the B4 implementation:

    resolve_login(provider, subject, email, user_agent, ip)
        -> {"user_id": <uuid str>, "token": <raw session token>}

    1. (provider, subject) known -> log that user in.
    2. Else the verified email matches an existing identity's
       email -> link the new identity to that user, log in,
       audit identity_linked.
    3. Else the verified email is on the allowlist -> create
       user + identity, audit account_created, log in.
    4. Else raise AllowlistDenied (audit allowlist_denied; no
       account or session is created).

    "Log in" = create_session(user_id, user_agent, ip) from
    app.auth.sessions, update users.last_login_at, audit
    login_success.
"""


class AllowlistDenied(Exception):
    """The verified email is not invited (DES-22 step 4)."""


class ResolutionNotImplemented(NotImplementedError):
    """Raised by the stub until B4 lands."""


def resolve_login(provider, subject, email, user_agent, ip):
    raise ResolutionNotImplemented(
        "account resolution is task B4; provider flow reached "
        "resolve_login(provider=%r, subject=%r, email=%r)"
        % (provider, subject, email)
    )
