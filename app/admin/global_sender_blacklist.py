from flask_admin.form import SecureForm
from wtforms import ValidationError

from app.admin.base import SLModelView
from app.regex_utils import validate_sender_blacklist_pattern


class GlobalSenderBlacklistAdmin(SLModelView):
    form_base_class = SecureForm

    can_create = True
    can_edit = True
    can_delete = True

    column_searchable_list = ("pattern", "comment")
    column_filters = ("enabled", "user_id")
    column_editable_list = ("enabled", "comment")

    # Help text for admins when adding patterns
    form_args = {
        "pattern": {
            "description": r"Regex, i.e. `@domain\.com$`",
        }
    }

    def on_model_change(self, form, model, is_created):
        error = validate_sender_blacklist_pattern(model.pattern or "")
        if error:
            raise ValidationError(error)
        return super().on_model_change(form, model, is_created)
