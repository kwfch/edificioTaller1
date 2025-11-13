"""Asegura que la tabla `anuncio` tiene la columna `dirigido_a`.

Ejecútalo desde la raíz del proyecto (donde está run.py):
python scripts/ensure_anuncio_schema.py
"""
from app import create_app
from app.extensions import db
import sqlalchemy

app = create_app()

with app.app_context():
    conn = db.engine.connect()
    inspector = sqlalchemy.inspect(db.engine)
    cols = [c['name'] for c in inspector.get_columns('anuncio')]
    if 'dirigido_a' in cols:
        print('La columna dirigido_a ya existe en anuncio.')
    else:
        print('Añadiendo columna dirigido_a a la tabla anuncio...')
        try:
            conn.execute(sqlalchemy.text("ALTER TABLE anuncio ADD COLUMN dirigido_a VARCHAR(255) NULL;"))
            print('Columna añadida correctamente.')
        except Exception as e:
            print('Error ejecutando ALTER TABLE:', e)
    conn.close()
