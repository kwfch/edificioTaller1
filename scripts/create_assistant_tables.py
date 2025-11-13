"""Script de ayuda: crea las tablas nuevas del asistente (AssistantConversation/AssistantMessage).

Usage (PowerShell):
    Set-Location 'C:/Users/PC/Desktop/edificioTaller/edificio-login'
    python ./scripts/create_assistant_tables.py

Esto llamará a `db.create_all()` dentro del contexto de la aplicación. Asegúrate de tener
las variables de entorno (DATABASE_URL) configuradas como en tu ejecución normal.
"""
import os
import sys
import pathlib
# Ensure project root is on sys.path when running this script from scripts/
project_root = pathlib.Path(__file__).resolve().parents[1]
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from app import create_app
from app.extensions import db


def main():
    app = create_app()
    with app.app_context():
        print('Creando tablas (si no existen) ...')
        db.create_all()
        print('Hecho. Revisa la base de datos para confirmar las nuevas tablas: assistant_conversation, assistant_message')


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        print('Error ejecutando create_all():', e)
        sys.exit(1)
