from rest_framework.exceptions import APIException, ValidationError
from rest_framework.views import exception_handler as drf_handler


class WarehouseError(APIException):
    """A business-rule failure with a stable machine-readable `code`."""

    def __init__(self, message, code, status_code=409):
        self.status_code = status_code
        super().__init__(detail=message, code=code)


# FEATURE: Consistent errors - turns every failure into {detail, code, errors?} so the UI can show
# field-level messages and react to a stable code instead of parsing text.
def exception_handler(exc, context):
    """Every error is {"detail": str, "code": str, "errors"?: {field: [msgs]}}."""
    response = drf_handler(exc, context)
    if response is None:
        return None
    if isinstance(exc, ValidationError):
        errors = exc.detail if isinstance(exc.detail, dict) else {"non_field_errors": exc.detail}
        response.data = {
            "detail": "Please correct the highlighted fields.",
            "code": "validation_error",
            "errors": {k: [str(m) for m in (v if isinstance(v, list) else [v])] for k, v in errors.items()},
        }
    else:
        detail = response.data.get("detail", "Request failed") if isinstance(response.data, dict) else str(response.data)
        code = getattr(exc, "detail", None) and getattr(exc.detail, "code", None) or "error"
        response.data = {"detail": str(detail), "code": str(code)}
    return response
