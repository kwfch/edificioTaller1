# /edificio_login/app/pago_mantenimiento/__init__.py
from flask import Blueprint

pago_mantenimiento_bp = Blueprint(
    'pago_mantenimiento',
    __name__,
    template_folder='templates',
    static_folder='../static'  # reutilizamos static principal; ajusta si quieres un static propio
)

from . import routes  # importa rutas
