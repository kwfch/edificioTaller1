# edificio-login/app/services/consumption.py
import os
import datetime as dt
from ..extensions import db
from ..models import Consumo, Departamento


def _env_float(key: str, default: float):
    try:
        return float(os.getenv(key, str(default)))
    except Exception:
        return default


def run_consumption_tick(app):
    """Genera lecturas de consumo para cada departamento y las guarda en la BD.

    Inserta una fila por recurso (agua/luz/gas) por departamento por cada persistencia.
    El valor insertado representa el consumo del intervalo: inc * factor.
    """
    with app.app_context():
        ahora = dt.datetime.utcnow()

        # increments por tick de generación (valores por generación)
        inc_agua = _env_float('CONSUMPTION_INC_AGUA', 0.02)
        inc_luz = _env_float('CONSUMPTION_INC_LUZ', 0.5)
        inc_gas = _env_float('CONSUMPTION_INC_GAS', 0.01)

        # Intervals
        try:
            persist_s = int(os.getenv('CONSUMPTION_PERSIST_SECONDS', '300'))
        except Exception:
            persist_s = 300
        try:
            gen_s = int(os.getenv('CONSUMPTION_GENERATE_SECONDS', '60'))
        except Exception:
            gen_s = 60

        try:
            factor = max(1, int(persist_s) // int(gen_s))
        except Exception:
            factor = 1

        deps = Departamento.query.all()
        if not deps:
            return

        try:
            inserted = 0
            # Alineamos el tick al múltiplo de persist_s para que múltiples procesos
            # que inicien al mismo tiempo calculen el mismo medido_en
            import time as _time
            tick_epoch = int(_time.time()) // int(persist_s) * int(persist_s)
            tick_dt = dt.datetime.utcfromtimestamp(tick_epoch)

            for d in deps:
                # Agua
                exists = Consumo.query.filter_by(id_departamento=d.id_departamento, tipo='agua', medido_en=tick_dt).first()
                lectura = float(inc_agua * factor)
                if not exists:
                    db.session.add(Consumo(id_departamento=d.id_departamento, tipo='agua', lectura=lectura, unidad=os.getenv('CONSUMPTION_UNIT_AGUA', 'm3'), medido_en=tick_dt))
                    inserted += 1

                # Luz
                exists = Consumo.query.filter_by(id_departamento=d.id_departamento, tipo='luz', medido_en=tick_dt).first()
                lectura = float(inc_luz * factor)
                if not exists:
                    db.session.add(Consumo(id_departamento=d.id_departamento, tipo='luz', lectura=lectura, unidad=os.getenv('CONSUMPTION_UNIT_LUZ', 'kWh'), medido_en=tick_dt))
                    inserted += 1

                # Gas
                exists = Consumo.query.filter_by(id_departamento=d.id_departamento, tipo='gas', medido_en=tick_dt).first()
                lectura = float(inc_gas * factor)
                if not exists:
                    db.session.add(Consumo(id_departamento=d.id_departamento, tipo='gas', lectura=lectura, unidad=os.getenv('CONSUMPTION_UNIT_GAS', 'm3'), medido_en=tick_dt))
                    inserted += 1

            db.session.commit()
            try:
                app.logger.info(f"consumption tick: inserted={inserted} rows for {len(deps)} departments at {tick_dt.isoformat()}")
            except Exception:
                pass
        except Exception:
            db.session.rollback()
            raise

import os
import datetime as dt
from ..extensions import db
from ..models import Consumo, Departamento


def _env_float(key: str, default: float):
    try:
        return float(os.getenv(key, str(default)))
    except Exception:
        return default


def run_consumption_tick(app):
    """Genera lecturas de consumo para cada departamento y las guarda en la BD.

    Inserta una fila por recurso (agua/luz/gas) por departamento por cada persistencia.
    El valor insertado representa el consumo del intervalo: inc * factor.
    """
    with app.app_context():
        ahora = dt.datetime.utcnow()

        # increments por tick de generación (valores por generación)
        inc_agua = _env_float('CONSUMPTION_INC_AGUA', 0.02)
        inc_luz = _env_float('CONSUMPTION_INC_LUZ', 0.5)
        inc_gas = _env_float('CONSUMPTION_INC_GAS', 0.01)

        # Intervals
        try:
            persist_s = int(os.getenv('CONSUMPTION_PERSIST_SECONDS', '300'))
        except Exception:
            persist_s = 300
        try:
            gen_s = int(os.getenv('CONSUMPTION_GENERATE_SECONDS', '60'))
        except Exception:
            gen_s = 60

        try:
            factor = max(1, int(persist_s) // int(gen_s))
        except Exception:
            factor = 1

        deps = Departamento.query.all()
        if not deps:
            return

        try:
            inserted = 0
            # Alineamos el tick al múltiplo de persist_s para que múltiples procesos
            # que inicien al mismo tiempo calculen el mismo medido_en
            import time as _time
            tick_epoch = int(_time.time()) // int(persist_s) * int(persist_s)
            tick_dt = dt.datetime.utcfromtimestamp(tick_epoch)

            for d in deps:
                # Agua
                exists = Consumo.query.filter_by(id_departamento=d.id_departamento, tipo='agua', medido_en=tick_dt).first()
                lectura = float(inc_agua * factor)
                if not exists:
                    db.session.add(Consumo(id_departamento=d.id_departamento, tipo='agua', lectura=lectura, unidad=os.getenv('CONSUMPTION_UNIT_AGUA', 'm3'), medido_en=tick_dt))
                    inserted += 1

                # Luz
                exists = Consumo.query.filter_by(id_departamento=d.id_departamento, tipo='luz', medido_en=tick_dt).first()
                lectura = float(inc_luz * factor)
                if not exists:
                    db.session.add(Consumo(id_departamento=d.id_departamento, tipo='luz', lectura=lectura, unidad=os.getenv('CONSUMPTION_UNIT_LUZ', 'kWh'), medido_en=tick_dt))
                    inserted += 1

                # Gas
                exists = Consumo.query.filter_by(id_departamento=d.id_departamento, tipo='gas', medido_en=tick_dt).first()
                lectura = float(inc_gas * factor)
                if not exists:
                    db.session.add(Consumo(id_departamento=d.id_departamento, tipo='gas', lectura=lectura, unidad=os.getenv('CONSUMPTION_UNIT_GAS', 'm3'), medido_en=tick_dt))
                    inserted += 1

            db.session.commit()
            try:
                app.logger.info(f"consumption tick: inserted={inserted} rows for {len(deps)} departments at {tick_dt.isoformat()}")
            except Exception:
                pass
        except Exception:
            db.session.rollback()
            raise
