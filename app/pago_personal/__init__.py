# /edificio-login/app/pago_personal/__init__.py
from flask import Blueprint

pago_bp = Blueprint('pago_personal', __name__, template_folder='templates')

# Import safe local routes if present, otherwise try original routes module.
try:
    from . import _routes_safe as routes  # noqa
except Exception:
    try:
        from . import routes  # noqa
    except Exception:
        routes = None
