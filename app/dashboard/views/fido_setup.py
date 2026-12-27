import uuid

from flask import flash, redirect, render_template, session, url_for
from flask_login import current_user, login_required
from flask_wtf import FlaskForm
from sqlalchemy.exc import IntegrityError
from webauthn.helpers import bytes_to_base64url
from wtforms import HiddenField, StringField, validators

from app.dashboard.base import dashboard_bp
from app.dashboard.views.enter_sudo import sudo_required
from app.db import Session
from app.log import LOG
from app.models import Fido, MfaBrowser, RecoveryCode
from app.user_settings import regenerate_user_alternative_id
from app.webauthn_utils import registration_options, verify_registration


class FidoTokenForm(FlaskForm):
    key_name = StringField(
        "key_name", validators=[validators.DataRequired(), validators.Length(max=128)]
    )
    sk_assertion = HiddenField("sk_assertion", validators=[validators.DataRequired()])


@dashboard_bp.route("/fido_setup", methods=["GET", "POST"])
@login_required
@sudo_required
def fido_setup():
    fido_token_form = FidoTokenForm()

    if fido_token_form.validate_on_submit():
        fido_uuid = session.pop("fido_uuid", None)
        try:
            credential, verified = verify_registration(
                current_user, fido_token_form.sk_assertion.data
            )
            if not fido_uuid or current_user.fido_uuid not in (None, fido_uuid):
                raise ValueError("Registration session expired")

            credential_id = bytes_to_base64url(verified.credential_id)
            public_key = bytes_to_base64url(verified.credential_public_key)
            if (
                len(credential_id) > Fido.credential_id.type.length
                or len(public_key) > Fido.public_key.type.length
            ):
                raise ValueError("Credential exceeds storage limit")
        except Exception as e:
            LOG.w("Security key registration failed: %s", type(e).__name__)
            flash("Key registration failed. Please try again.", "warning")
            return redirect(url_for("dashboard.index"))

        try:
            if current_user.fido_uuid is None:
                current_user.fido_uuid = fido_uuid
                Session.flush()

            Fido.create(
                credential_id=credential_id,
                uuid=fido_uuid,
                public_key=public_key,
                sign_count=verified.sign_count,
                name=fido_token_form.key_name.data,
                user_id=current_user.id,
                credential_type=credential.type,
                authenticator_attachment=credential.authenticator_attachment,
                transports=credential.response.transports,
                aaguid=verified.aaguid,
                flush=True,
            )
        except IntegrityError:
            Session.rollback()
            flash("Key registration failed. Please try another key.", "warning")
            return redirect(url_for("dashboard.index"))

        regenerate_user_alternative_id(current_user)
        MfaBrowser.filter_by(user_id=current_user.id).delete()
        Session.commit()

        flash("Security key has been activated", "success")
        recovery_codes = RecoveryCode.generate(current_user)
        return render_template(
            "dashboard/recovery_code.html", recovery_codes=recovery_codes
        )

    fido_uuid = current_user.fido_uuid or str(uuid.uuid4())
    session["fido_uuid"] = fido_uuid
    return render_template(
        "dashboard/fido_setup.html",
        fido_token_form=fido_token_form,
        credential_create_options=registration_options(current_user, fido_uuid),
    )
