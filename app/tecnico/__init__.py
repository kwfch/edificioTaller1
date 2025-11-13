# edificio-login/app/tecnico/__init__.py
from flask import Blueprint

tecnico_bp = Blueprint('tecnico', __name__, template_folder='templates')

from . import routes  # importa las rutas
