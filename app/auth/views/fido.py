import uuid

from flask import (
    flash,
    g,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import login_user
from flask_wtf import FlaskForm
from wtforms import BooleanField, HiddenField, validators

from app.auth.base import auth_bp
from app.config import MFA_USER_ID, URL
from app.db import Session
from app.extensions import limiter
from app.log import LOG
from app.models import MfaBrowser, User
from app.session import set_session_sudo_mode
from app.utils import sanitize_next_url
from app.webauthn_utils import assertion_options, verify_assertion


class FidoTokenForm(FlaskForm):
    sk_assertion = HiddenField("sk_assertion", validators=[validators.DataRequired()])
    remember = BooleanField(
        "attr", default=False, description="Remember this browser for 30 days"
    )


@auth_bp.route("/fido", methods=["GET", "POST"])
@limiter.limit(
    "10/minute", deduct_when=lambda r: hasattr(g, "deduct_limit") and g.deduct_limit
)
def fido():
    # passed from login page
    user_id = session.get(MFA_USER_ID)

    # user access this page directly without passing by login page
    if not user_id:
        flash("Unknown error, redirect back to main page", "warning")
        return redirect(url_for("auth.login"))

    user = User.get(user_id)

    if not (user and user.fido_enabled()):
        flash("Only user with security key linked should go to this page", "warning")
        return redirect(url_for("auth.login"))

    auto_activate = True
    fido_token_form = FidoTokenForm()

    next_url = sanitize_next_url(request.args.get("next"))

    if request.cookies.get("mfa"):
        browser = MfaBrowser.get_by(token=request.cookies.get("mfa"))
        if browser and not browser.is_expired() and browser.user_id == user.id:
            session.pop(MFA_USER_ID, None)
            session.pop("fido_challenge", None)
            # Rotate session ID to prevent session fixation
            session.session_id = str(uuid.uuid4())
            login_user(user)
            flash("Welcome back!", "success")
            # Redirect user to correct page
            return redirect(next_url or url_for("dashboard.index"))
        else:
            # Trigger rate limiter
            g.deduct_limit = True

    # Handling POST requests
    if fido_token_form.validate_on_submit():
        try:
            verify_assertion(user, fido_token_form.sk_assertion.data)
        except Exception as e:
            Session.rollback()
            LOG.w("Security key verification failed: %s", type(e).__name__)
            flash("Key verification failed. Please try again.", "warning")
            g.deduct_limit = True
            auto_activate = False
        else:
            Session.commit()
            del session[MFA_USER_ID]

            set_session_sudo_mode(user.id)
            # Rotate session ID to prevent session fixation
            session.session_id = str(uuid.uuid4())
            login_user(user)
            flash("Welcome back!", "success")

            # Redirect user to correct page
            response = make_response(redirect(next_url or url_for("dashboard.index")))

            if fido_token_form.remember.data:
                browser = MfaBrowser.create_new(user=user)
                Session.commit()
                response.set_cookie(
                    "mfa",
                    value=browser.token,
                    expires=browser.expires.datetime,
                    secure=True if URL.startswith("https") else False,
                    httponly=True,
                    samesite="Lax",
                )

            return response

    return render_template(
        "auth/fido.html",
        fido_token_form=fido_token_form,
        webauthn_assertion_options=assertion_options(user),
        enable_otp=user.enable_otp,
        auto_activate=auto_activate,
        next_url=next_url,
    )
