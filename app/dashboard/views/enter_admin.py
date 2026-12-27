from time import time

from flask import flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required
from flask_wtf import FlaskForm
from wtforms import HiddenField, validators

from app.config import ADMIN_FIDO_REQUIRED
from app.dashboard.base import dashboard_bp
from app.db import Session
from app.extensions import limiter
from app.log import LOG
from app.utils import sanitize_next_url
from app.webauthn_utils import assertion_options, verify_assertion


class FidoTokenForm(FlaskForm):
    sk_assertion = HiddenField("sk_assertion", validators=[validators.DataRequired()])


@dashboard_bp.route("/enter_admin", methods=["GET", "POST"])
@limiter.limit("10/minute")
@login_required
def enter_admin():
    next_url = sanitize_next_url(request.args.get("next"))
    if ADMIN_FIDO_REQUIRED == "none":
        return redirect(next_url or url_for("dashboard.index"))

    if not current_user.fido_enabled():
        flash(
            "A security key is required for admin access but none is configured on your account.",
            "warning",
        )
        return redirect(url_for("dashboard.index"))

    fido_token_form = FidoTokenForm()

    if fido_token_form.validate_on_submit():
        try:
            authenticator_attachment = verify_assertion(
                current_user,
                fido_token_form.sk_assertion.data,
                admin=True,
            )
        except Exception as e:
            Session.rollback()
            LOG.w("Admin security key verification failed: %s", type(e).__name__)
            flash("Key verification failed. Please try again.", "warning")
            return redirect(
                url_for("dashboard.enter_admin", next=request.args.get("next"))
            )

        if (
            ADMIN_FIDO_REQUIRED == "hardware"
            and authenticator_attachment != "cross-platform"
        ):
            Session.rollback()
            flash(
                "Only hardware security keys (e.g. YubiKey) are accepted for admin access.",
                "warning",
            )
            return redirect(
                url_for("dashboard.enter_admin", next=request.args.get("next"))
            )

        Session.commit()

        session["admin_time"] = int(time())
        session["admin_hardware_auth"] = authenticator_attachment == "cross-platform"

        LOG.d(f"Admin {current_user} FIDO auth success for user %s", current_user.id)

        if next_url:
            return redirect(next_url)
        return redirect(url_for("dashboard.index"))

    webauthn_assertion_options = assertion_options(current_user, admin=True)
    if ADMIN_FIDO_REQUIRED == "hardware":
        webauthn_assertion_options["extensions"] = {"uvm": True}
        webauthn_assertion_options["hints"] = ["security-key", "client-device"]
        for credential in webauthn_assertion_options["allowCredentials"]:
            credential["transports"] = ["usb", "nfc"]

    return render_template(
        "dashboard/enter_admin.html",
        fido_token_form=fido_token_form,
        webauthn_assertion_options=webauthn_assertion_options,
        next_url=next_url,
        hardware_required=ADMIN_FIDO_REQUIRED == "hardware",
    )
