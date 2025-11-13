# edificio-login/app/services/consumption_impl.py
import os
import datetime as dt
import random
from collections import deque
from ..extensions import db
from ..models import Consumo, Departamento

# In-memory store for the last generated (non-aggregated) value per (departamento, tipo)
# Structure: {(id_departamento, 'agua'): {'valor': float, 'medido_en': datetime}}
LAST_INSTANT = {}
# Keep a short in-memory history of generated instants per (departamento, tipo).
# This enables plotting short-term generated series without persisting them.
try:
    _hist_points = int(os.getenv('CONSUMPTION_GENERATE_HISTORY_POINTS', '3600'))
except Exception:
    _hist_points = 3600
LAST_INSTANT_HISTORY = {}  # {(dep_id, tipo): deque([...], maxlen=_hist_points)}

# Per-(dep,tipo) state to simulate periods of activity / inactivity
LAST_STATE = {}  # {(dep_id, tipo): {'active': bool, 'last_change': datetime}}

# Global pause flag: when True, generation will still persist rows but with lectura=0
# Toggle using set_generation_paused / is_generation_paused from other modules
GENERATION_PAUSED = False

def set_generation_paused(val: bool):
    global GENERATION_PAUSED
    # Actualiza la variable del módulo y, si hay app context, también la config
    GENERATION_PAUSED = bool(val)
    try:
        # Evitar import circular en top-level
        from flask import current_app
        try:
            current_app.config['CONSUMPTION_GENERATION_PAUSED'] = bool(val)
            try:
                current_app.logger.info('set_generation_paused -> %s', bool(val))
            except Exception:
                pass
        except Exception:
            pass
    except Exception:
        # No hay app context disponible; ok
        pass
    # También persistir en disco para asegurar visibilidad entre procesos (reloader, uWSGI workers)
    try:
        import json, os
        filename = None
        try:
            from flask import current_app
            filename = os.path.join(getattr(current_app, 'instance_path', None) or getattr(current_app, 'root_path', '.'), 'consumption_paused.json')
        except Exception:
            # fallback a cwd
            filename = os.path.join(os.getcwd(), 'consumption_paused.json')
        with open(filename, 'w', encoding='utf-8') as fh:
            json.dump({'paused': bool(val), 'ts': dt.datetime.utcnow().isoformat()}, fh)
    except Exception:
        # No queremos bloquear por fallo de IO
        try:
            pass
        except Exception:
            pass

def is_generation_paused() -> bool:
    # Si existe una app config con el valor, preferirla (asegura sincronía entre imports)
    try:
        from flask import current_app
        try:
            v = current_app.config.get('CONSUMPTION_GENERATION_PAUSED')
            if v is not None:
                return bool(v)
        except Exception:
            pass
    except Exception:
        pass
    # Si hay un archivo de estado, respetarlo (permite visibilidad entre procesos)
    try:
        import json, os
        # intentar localizar archivo en instance_path o root_path
        filename = None
        try:
            from flask import current_app
            filename = os.path.join(getattr(current_app, 'instance_path', None) or getattr(current_app, 'root_path', '.'), 'consumption_paused.json')
        except Exception:
            filename = os.path.join(os.getcwd(), 'consumption_paused.json')
        if filename and os.path.exists(filename):
            try:
                with open(filename, 'r', encoding='utf-8') as fh:
                    data = json.load(fh)
                    if 'paused' in data:
                        return bool(data.get('paused'))
            except Exception:
                pass
    except Exception:
        pass
    return bool(GENERATION_PAUSED)


def _hour_local(ts, tz_offset_hours):
    try:
        return (ts + dt.timedelta(hours=tz_offset_hours)).hour
    except Exception:
        return ts.hour


def _prob_by_hour(tipo: str, hour: int):
    """Devuelve una probabilidad base de estar en uso según la hora y tipo.

    Simple heurística: mayor probabilidad en mañanas y tardes según tipo.
    """
    # default low
    if tipo == 'agua':
        # agua: picos por la mañana (6-9) y noche (18-21)
        if 6 <= hour <= 9 or 18 <= hour <= 21:
            return 0.6
        if 10 <= hour <= 17:
            return 0.25
        return 0.05
    if tipo == 'luz':
        # luz: más uso por la tarde-noche y por la mañana si hay actividad
        if 18 <= hour <= 23 or 6 <= hour <= 9:
            return 0.65
        if 10 <= hour <= 17:
            return 0.35
        return 0.05
    if tipo == 'gas':
        # gas: picos para cocinar mañana y noche
        if 6 <= hour <= 9 or 18 <= hour <= 20:
            return 0.5
        if 11 <= hour <= 14:
            return 0.25
        return 0.02
    return 0.1


def _generate_value_for(dep_id, tipo, base, pct, tz_offset):
    """Genera un valor realista (puede ser 0) usando estado e horario.

    - Usa LAST_STATE para dar inercia (periodos de uso continuado)
    - Usa perfiles horarios para probabilidades de inicio
    - Si está activo, genera un valor > 0; si inactivo, genera 0 o pequeño ruido
    """
    key = (dep_id, tipo)
    now = dt.datetime.utcnow()
    hour = _hour_local(now, tz_offset)

    base_prob = _prob_by_hour(tipo, hour)

    st = LAST_STATE.get(key, {'active': False, 'last_change': now})
    active = bool(st.get('active', False))

    # Transition probabilities
    # Si ya está activo, alta probabilidad de seguirlo por inercia
    stay_prob = 0.85
    # Probabilidad de empezar depende de base_prob
    start_prob = base_prob

    # Decide nuevo estado
    if active:
        if random.random() > stay_prob:
            active = False
    else:
        if random.random() < start_prob:
            active = True

    # Guarda estado
    if LAST_STATE.get(key) != {'active': active, 'last_change': st.get('last_change')}:
        LAST_STATE[key] = {'active': active, 'last_change': now}

    if active:
        # Generar un valor positivo: base * (1 + ruido) * burst_factor
        burst = 1 + random.uniform(0, 1.5)  # permite picos
        val = round(base * burst * (1 + random.uniform(-pct, pct)), 3)
        # asegurar mínimo (no negativo)
        if val < 0:
            val = 0.0
        return val, now
    else:
        # Inactivo: devolver 0 o pequeño ruido mínimo
        noise_pct = float(os.getenv('CONSUMPTION_MIN_NOISE_PCT', '0.0'))
        if noise_pct and random.random() < 0.1:
            return round(base * noise_pct * random.random(), 3), now
        return 0.0, now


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
            try:
                app.logger.info('No hay departamentos para generar consumo')
            except Exception:
                pass
            return

        try:
            inserted = 0
            # Alineamos el tick al múltiplo de persist_s para que múltiples procesos
            # que inicien al mismo tiempo calculen el mismo medido_en
            import time as _time
            tick_epoch = int(_time.time()) // int(persist_s) * int(persist_s)
            # Base tick in UTC
            # tick_dt is the canonical UTC instant aligned to persist_s boundaries
            tick_dt = dt.datetime.utcfromtimestamp(tick_epoch)
            # Note: Do NOT shift tick_dt by tz offset for storage. We store UTC instants in DB.
            try:
                tz_offset = int(os.getenv('CONSUMPTION_TZ_OFFSET_HOURS', '-4'))
            except Exception:
                tz_offset = -4

            import random
            for d in deps:
                # Agua
                exists = Consumo.query.filter_by(id_departamento=d.id_departamento, tipo='agua', medido_en=tick_dt).first()
                base_agua = float(inc_agua * factor)
                try:
                    pct = float(os.getenv('CONSUMPTION_VAR_AGUA_PCT', '0.1'))
                except Exception:
                    pct = 0.1
                # If generation is paused, insert 0 for consumo
                from . import consumption_impl as _impl
                if _impl.is_generation_paused():
                    lectura = 0.0
                else:
                    lectura = round(base_agua * (1 + random.uniform(-pct, pct)), 2)
                if not exists:
                    db.session.add(Consumo(id_departamento=d.id_departamento, tipo='agua', lectura=lectura, unidad=os.getenv('CONSUMPTION_UNIT_AGUA', 'm3'), medido_en=tick_dt))
                    inserted += 1

                # Luz
                exists = Consumo.query.filter_by(id_departamento=d.id_departamento, tipo='luz', medido_en=tick_dt).first()
                base_luz = float(inc_luz * factor)
                try:
                    pct = float(os.getenv('CONSUMPTION_VAR_LUZ_PCT', '0.1'))
                except Exception:
                    pct = 0.1
                if _impl.is_generation_paused():
                    lectura = 0.0
                else:
                    lectura = round(base_luz * (1 + random.uniform(-pct, pct)), 2)
                if not exists:
                    db.session.add(Consumo(id_departamento=d.id_departamento, tipo='luz', lectura=lectura, unidad=os.getenv('CONSUMPTION_UNIT_LUZ', 'kWh'), medido_en=tick_dt))
                    inserted += 1

                # Gas
                exists = Consumo.query.filter_by(id_departamento=d.id_departamento, tipo='gas', medido_en=tick_dt).first()
                base_gas = float(inc_gas * factor)
                try:
                    pct = float(os.getenv('CONSUMPTION_VAR_GAS_PCT', '0.1'))
                except Exception:
                    pct = 0.1
                if _impl.is_generation_paused():
                    lectura = 0.0
                else:
                    lectura = round(base_gas * (1 + random.uniform(-pct, pct)), 2)
                if not exists:
                    db.session.add(Consumo(id_departamento=d.id_departamento, tipo='gas', lectura=lectura, unidad=os.getenv('CONSUMPTION_UNIT_GAS', 'm3'), medido_en=tick_dt))
                    inserted += 1

            db.session.commit()
            try:
                # If we inserted rows, run alerts per department
                if inserted:
                    try:
                        from . import consumption_alerts as _alerts
                        for d in deps:
                            _alerts.check_and_notify_for_departamento(d.id_departamento)
                            try:
                                _alerts.check_and_notify_anomaly_for_departamento(d.id_departamento)
                            except Exception:
                                try:
                                    app.logger.exception('Error running anomaly checks after tick for dept %s', d.id_departamento)
                                except Exception:
                                    pass
                    except Exception:
                        try:
                            app.logger.exception('Error running consumption alerts after tick')
                        except Exception:
                            pass
                app.logger.info(f"consumption tick: inserted={inserted} rows for {len(deps)} departments at {tick_dt.isoformat()}")
            except Exception:
                pass
        except Exception:
            db.session.rollback()
            raise


def generate_once(app):
    """Genera un valor 'instantáneo' por departamento y tipo y lo guarda en LAST_INSTANT.

    Esta función no persiste en la BD; su propósito es representar el valor generado en tiempo real
    antes de agregarse en el siguiente persist tick.
    """
    with app.app_context():
        try:
            deps = Departamento.query.all()
            if not deps:
                return
            try:
                tz_offset = int(os.getenv('CONSUMPTION_TZ_OFFSET_HOURS', '-4'))
            except Exception:
                tz_offset = -4

            for d in deps:
                # Agua
                base_agua = float(_env_float('CONSUMPTION_INC_AGUA', 0.02))
                try:
                    pct = float(os.getenv('CONSUMPTION_VAR_AGUA_PCT', '0.1'))
                except Exception:
                    pct = 0.1
                val, ts = _generate_value_for(d.id_departamento, 'agua', base_agua, pct, tz_offset)
                # respect paused generation: generate 0 instants when paused
                if is_generation_paused():
                    val, ts = 0.0, dt.datetime.utcnow()
                else:
                    val, ts = _generate_value_for(d.id_departamento, 'agua', base_agua, pct, tz_offset)
                key = (d.id_departamento, 'agua')
                LAST_INSTANT[key] = {'valor': val, 'medido_en': ts}
                LAST_INSTANT_HISTORY.setdefault(key, deque(maxlen=_hist_points)).append({'valor': val, 'medido_en': ts})

                # Luz
                base_luz = float(_env_float('CONSUMPTION_INC_LUZ', 0.5))
                try:
                    pct = float(os.getenv('CONSUMPTION_VAR_LUZ_PCT', '0.1'))
                except Exception:
                    pct = 0.1
                val, ts = _generate_value_for(d.id_departamento, 'luz', base_luz, pct, tz_offset)
                if is_generation_paused():
                    val, ts = 0.0, dt.datetime.utcnow()
                else:
                    val, ts = _generate_value_for(d.id_departamento, 'luz', base_luz, pct, tz_offset)
                key = (d.id_departamento, 'luz')
                LAST_INSTANT[key] = {'valor': val, 'medido_en': ts}
                LAST_INSTANT_HISTORY.setdefault(key, deque(maxlen=_hist_points)).append({'valor': val, 'medido_en': ts})

                # Gas
                base_gas = float(_env_float('CONSUMPTION_INC_GAS', 0.01))
                try:
                    pct = float(os.getenv('CONSUMPTION_VAR_GAS_PCT', '0.1'))
                except Exception:
                    pct = 0.1
                val, ts = _generate_value_for(d.id_departamento, 'gas', base_gas, pct, tz_offset)
                if is_generation_paused():
                    val, ts = 0.0, dt.datetime.utcnow()
                else:
                    val, ts = _generate_value_for(d.id_departamento, 'gas', base_gas, pct, tz_offset)
                key = (d.id_departamento, 'gas')
                LAST_INSTANT[key] = {'valor': val, 'medido_en': ts}
                LAST_INSTANT_HISTORY.setdefault(key, deque(maxlen=_hist_points)).append({'valor': val, 'medido_en': ts})
        except Exception:
            # no queremos que fallos puntuales rompan el scheduler
            try:
                app.logger.exception('Error generating instant consumption')
            except Exception:
                pass
        try:
            app.logger.debug('generate_once updated LAST_INSTANT entries count=%d', len(LAST_INSTANT))
        except Exception:
            pass
