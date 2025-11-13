"""
Script sencillo para poblar la tabla `consumo` con datos de ejemplo.
Usa el contexto de Flask para acceder a la DB. Ejecutar desde la raíz del proyecto:

python -m scripts.seed_consumo

Ajusta DEPARTAMENTO_ID y número de muestras si lo deseas.
"""
from app import create_app
from app.extensions import db
from app.models import Consumo
import random, datetime

app = create_app()

DEPARTAMENTO_ID = 1
NUM_SAMPLES = 20

with app.app_context():
    now = datetime.datetime.utcnow()
    for i in range(NUM_SAMPLES):
        ts = now - datetime.timedelta(minutes=15 * (NUM_SAMPLES - i))
        c = Consumo(
            id_departamento=DEPARTAMENTO_ID,
            tipo=random.choice(['agua','luz','gas']),
            lectura=round(random.uniform(1.0, 50.0), 3),
            unidad='m3' if random.random() < 0.5 else 'kWh',
            medido_en=ts
        )
        db.session.add(c)
    db.session.commit()
    print(f'Inserted {NUM_SAMPLES} sample consumo rows for departamento {DEPARTAMENTO_ID}')
