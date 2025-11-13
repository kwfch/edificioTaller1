# /edificio-login/app/resident/__init__.py
from flask import Blueprint

resident_bp = Blueprint(
    'resident',
    __name__,
    template_folder='templates',
    static_folder='static'
)

from . import routes
