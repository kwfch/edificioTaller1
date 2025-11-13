# /edificio-login/app/pago_alquiler/__init__.py
from flask import Blueprint

pago_alquiler_bp = Blueprint(
    'pago_alquiler',
    __name__,
    template_folder='templates',
    static_folder='../static'  # o 'static' si prefieres
)

from . import routes
