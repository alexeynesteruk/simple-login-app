from flask import render_template, flash, redirect, url_for, request
from flask_login import login_required, current_user

from app import alias_delete, alias_utils
from app.api.serializer import get_alias_info_v3
from app.dashboard.base import dashboard_bp
from app.log import LOG
from app.models import Alias, AliasDeleteReason, UserAliasDeleteAction
from app.utils import CSRFValidationForm


def handle_alias_action(alias: Alias, action: str):
    """Handle the shared delete/disable dialog after ownership and CSRF checks."""
    if action == "delete-alias":
        LOG.i(f"User {current_user} requested deletion of alias {alias}")
        email = alias.email
        alias_delete.delete_alias(
            alias, current_user, AliasDeleteReason.ManualAction, commit=True
        )
        if current_user.alias_delete_action == UserAliasDeleteAction.MoveToTrash:
            flash(f"Alias {email} has been moved to the trash", "success")
        else:
            flash(f"Alias {email} has been deleted", "success")
    elif action == "disable-alias":
        alias_utils.change_alias_status(
            alias,
            enabled=False,
            message="Set enabled=False from dashboard",
            commit=True,
        )
        flash(f"Alias {alias.email} has been disabled", "success")


@dashboard_bp.route("/aliases/<int:alias_id>", methods=["GET", "POST"])
@login_required
def aliases(alias_id):
    alias_info = get_alias_info_v3(current_user, alias_id)

    if not alias_info:
        flash("You do not have access to this page", "warning")
        return redirect(url_for("dashboard.index"))

    csrf_form = CSRFValidationForm()
    if request.method == "POST":
        if not csrf_form.validate():
            flash("Invalid request", "warning")
            return redirect(request.url)
        action = request.form.get("form-name")
        handle_alias_action(alias_info.alias, action)
        if action == "delete-alias":
            return redirect(url_for("dashboard.index"))
        return redirect(url_for("dashboard.aliases", alias_id=alias_id))

    return render_template(
        "dashboard/alias_detail.html",
        alias_info=alias_info,
        mailboxes=[mb for mb in current_user.mailboxes() if not mb.is_admin_disabled()],
        UserAliasDeleteAction=UserAliasDeleteAction,
        csrf_form=csrf_form,
    )
