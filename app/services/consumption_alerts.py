# edificio-login/app/services/consumption_alerts.py
import os, json, datetime as dt
from sqlalchemy import func
from flask import current_app
from ..extensions import db
from ..models import Residente, Departamento, Consumo, Usuario, UsuarioRol, Rol
from ..utils import send_mail
import time as _time

_FILENAME = None

def _path():
    global _FILENAME
    if _FILENAME:
        return _FILENAME
    try:
        base = getattr(current_app, 'instance_path', None) or getattr(current_app, 'root_path', '.')
    except Exception:
        base = '.'
    # ensure directory exists
    try:
        os.makedirs(base, exist_ok=True)
    except Exception:
        pass
    _FILENAME = os.path.join(base, 'consumption_limits.json')
    return _FILENAME

def _load():
    fn = _path()
    if not os.path.exists(fn):
        return {}
    try:
        with open(fn, 'r', encoding='utf-8') as fh:
            return json.load(fh)
    except Exception:
        return {}

def _save(data):
    fn = _path()
    try:
        # ensure directory exists just before saving
        d = os.path.dirname(fn)
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass
        with open(fn, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
    except Exception:
        try:
            current_app.logger.exception('Error saving consumption limits to %s', fn)
        except Exception:
            pass

def get_limits_for_user(usuario_id):
    data = _load()
    return data.get(str(usuario_id), {}).get('limits', {})


def get_anomaly_thresholds_for_user(usuario_id):
    data = _load()
    return data.get(str(usuario_id), {}).get('anomaly_thresholds', {})


def get_prices_for_user(usuario_id):
    data = _load()
    return data.get(str(usuario_id), {}).get('prices', {})


def set_prices_for_user(usuario_id, prices: dict):
    data = _load()
    entry = data.get(str(usuario_id), {})
    entry['prices'] = prices
    # preserve existing fields
    if 'notified' not in entry:
        entry.setdefault('notified', {})
    if 'anomaly_notified' not in entry:
        entry.setdefault('anomaly_notified', {})
    data[str(usuario_id)] = entry
    _save(data)

def set_limits_for_user(usuario_id, limits: dict):
    data = _load()
    entry = data.get(str(usuario_id), {})
    entry['limits'] = limits
    # keep notified record if exists
    if 'notified' not in entry:
        entry['notified'] = {}
    data[str(usuario_id)] = entry
    _save(data)

def _mark_notified(usuario_id, month_key, tipo):
    data = _load()
    entry = data.get(str(usuario_id), {})
    notified = entry.get('notified', {})
    # keep set of months per tipo
    notified.setdefault(tipo, [])
    if month_key not in notified[tipo]:
        notified[tipo].append(month_key)
    entry['notified'] = notified
    data[str(usuario_id)] = entry
    _save(data)


def _mark_anomaly_notified(usuario_id, day_key, tipo):
    data = _load()
    entry = data.get(str(usuario_id), {})
    an = entry.get('anomaly_notified', {})
    an.setdefault(tipo, [])
    if day_key not in an[tipo]:
        an[tipo].append(day_key)
    entry['anomaly_notified'] = an
    data[str(usuario_id)] = entry
    _save(data)


def _was_anomaly_notified(usuario_id, day_key, tipo):
    data = _load()
    entry = data.get(str(usuario_id), {})
    an = entry.get('anomaly_notified', {})
    return day_key in an.get(tipo, [])


def compute_weekly_average(departamento_id, tipo):
    """Return average consumption per day over last 7 days for departamento and tipo."""
    try:
        now = dt.datetime.utcnow()
        week_ago = now - dt.timedelta(days=7)
        total = float(db.session.query(func.sum(Consumo.lectura)).filter(Consumo.id_departamento == departamento_id, Consumo.tipo == tipo, Consumo.medido_en >= week_ago).scalar() or 0.0)
        avg = total / 7.0
        return avg
    except Exception:
        try:
            current_app.logger.exception('Error computing weekly average')
        except Exception:
            pass
        return 0.0


def check_and_notify_anomaly_for_departamento(departamento_id):
    """Compute threshold (weekly avg) if not present, compare current tick consumption and notify once per day per tipo."""
    sent = []
    try:
        res = Residente.query.filter_by(id_departamento=departamento_id).first()
        if not res:
            return sent
        usuario = Usuario.query.get(res.id_usuario)
        if not usuario:
            return sent

        data = _load()
        entry = data.get(str(usuario.id_usuario), {})
        thresholds = entry.get('anomaly_thresholds', {})

        # compute UTC tick_dt matching generator
        try:
            persist_s = int(current_app.config.get('CONSUMPTION_PERSIST_SECONDS') or os.getenv('CONSUMPTION_PERSIST_SECONDS', '300'))
        except Exception:
            persist_s = int(os.getenv('CONSUMPTION_PERSIST_SECONDS', '300'))
        try:
            tick_epoch = int(_time.time()) // int(persist_s) * int(persist_s)
            tick_dt = dt.datetime.utcfromtimestamp(tick_epoch)
        except Exception:
            tick_dt = dt.datetime.utcnow()

        # day key for suppression (local date based on tz offset)
        try:
            tz_offset = int(current_app.config.get('CONSUMPTION_TZ_OFFSET_HOURS', os.getenv('CONSUMPTION_TZ_OFFSET_HOURS', '-4')))
        except Exception:
            tz_offset = -4
        local_now = dt.datetime.utcnow() + dt.timedelta(hours=tz_offset)
        day_key = f"{local_now.year}-{str(local_now.month).zfill(2)}-{str(local_now.day).zfill(2)}"

        for tipo in ('agua','luz','gas'):
            # ensure threshold exists: if not, compute weekly average and store it
            thr = thresholds.get(tipo)
            if thr is None:
                thr_val = compute_weekly_average(departamento_id, tipo)
                try:
                    # store the threshold (use avg directly as requested)
                    thresholds[tipo] = float(thr_val)
                except Exception:
                    thresholds[tipo] = 0.0
                entry['anomaly_thresholds'] = thresholds
                data[str(usuario.id_usuario)] = entry
                _save(data)
            try:
                threshold = float(thresholds.get(tipo, 0.0))
            except Exception:
                threshold = 0.0

            # fetch current tick total for tipo
            cur_val = float(db.session.query(func.sum(Consumo.lectura)).filter(Consumo.id_departamento == departamento_id, Consumo.tipo == tipo, Consumo.medido_en == tick_dt).scalar() or 0.0)

            if threshold > 0 and cur_val > threshold and not _was_anomaly_notified(usuario.id_usuario, day_key, tipo):
                # send email
                try:
                    subject = f"Alerta: consumo anormal detectado ({tipo})"
                    html = f"<p>Hola {getattr(usuario, 'username', '')},</p>\n"
                    html += f"<p>Se detectó un consumo anormal para <b>{tipo}</b> en tu departamento.\nConsumo en el periodo: <b>{cur_val:.3f}</b>, Umbral (promedio semanal): <b>{threshold:.3f}</b>.</p>\n"
                    html += f"<p>Revisa tu consumo en la sección Consumo del sistema.</p>\n"
                    # Collect admin emails (users with role Administrador)
                    try:
                        admin_rows = (db.session.query(Usuario.correo)
                                      .join(UsuarioRol, Usuario.id_usuario == UsuarioRol.id_usuario)
                                      .join(Rol, Rol.id_rol == UsuarioRol.id_rol)
                                      .filter(func.lower(Rol.nombre) == 'administrador')
                                      .all())
                        admin_emails = [r[0] for r in admin_rows if r and r[0]]
                    except Exception:
                        admin_emails = []

                    # recipients: resident + admins (unique)
                    recipients = []
                    if getattr(usuario, 'correo', None):
                        recipients.append(usuario.correo)
                    for a in admin_emails:
                        if a and a not in recipients:
                            recipients.append(a)

                    # send to all recipients (resident + admins)
                    send_mail(subject=subject, recipients=recipients or [usuario.correo], html=html)
                    _mark_anomaly_notified(usuario.id_usuario, day_key, tipo)
                    sent.append({'tipo': tipo, 'valor': cur_val, 'threshold': threshold, 'usuario_email': usuario.correo})
                except Exception:
                    try:
                        current_app.logger.exception('Error sending anomaly email')
                    except Exception:
                        pass
    except Exception:
        try:
            current_app.logger.exception('Error checking anomaly alerts')
        except Exception:
            pass
    return sent

def _was_notified(usuario_id, month_key, tipo):
    data = _load()
    entry = data.get(str(usuario_id), {})
    notified = entry.get('notified', {})
    return month_key in notified.get(tipo, [])

def check_and_notify_for_departamento(departamento_id):
    """Check monthly totals for departamento and notify resident if limit exceeded.

    Returns list of notifications sent: [{tipo, total, limit, usuario_email}]
    """
    sent = []
    try:
        # find residente and usuario
        res = Residente.query.filter_by(id_departamento=departamento_id).first()
        if not res:
            return sent
        usuario = Usuario.query.get(res.id_usuario)
        if not usuario:
            return sent

        # month key like '2025-10'
        now = dt.datetime.utcnow()
        month_key = f"{now.year}-{str(now.month).zfill(2)}"

        limits = get_limits_for_user(usuario.id_usuario) or {}
        if not limits:
            return sent

        # for each tipo with a limit, compute sum this month (alignment uses CONSUMPTION_TZ_OFFSET_HOURS to get local month)
        try:
            tz_offset = int(current_app.config.get('CONSUMPTION_TZ_OFFSET_HOURS', os.getenv('CONSUMPTION_TZ_OFFSET_HOURS', '-4')))
        except Exception:
            tz_offset = -4

        now_local = dt.datetime.utcnow() + dt.timedelta(hours=tz_offset)
        month_start_local = dt.datetime(now_local.year, now_local.month, 1)
        month_start_utc = month_start_local - dt.timedelta(hours=tz_offset)

        for tipo, limit in limits.items():
            try:
                limit = float(limit)
            except Exception:
                continue
            total = (db.session.query(func.sum(Consumo.lectura)).filter(Consumo.id_departamento == departamento_id, Consumo.tipo == tipo, Consumo.medido_en >= month_start_utc).scalar() or 0.0)
            total = float(total)
            if total >= limit and not _was_notified(usuario.id_usuario, month_key, tipo):
                # send email
                try:
                    subject = f"Alerta: límite mensual de {tipo} alcanzado"
                    html = f"<p>Hola {getattr(usuario, 'username', '')},</p>\n"
                    html += f"<p>Has alcanzado el límite mensual para <b>{tipo}</b>.\nTotal: <b>{total:.3f}</b>, Límite: <b>{limit:.3f}</b>.</p>\n"
                    html += f"<p>Periodo: {month_key}</p>\n"
                    send_mail(subject=subject, recipients=[usuario.correo], html=html)
                    _mark_notified(usuario.id_usuario, month_key, tipo)
                    sent.append({'tipo': tipo, 'total': total, 'limit': limit, 'usuario_email': usuario.correo})
                except Exception:
                    try:
                        current_app.logger.exception('Error sending consumption limit email')
                    except Exception:
                        pass
    except Exception:
        try:
            current_app.logger.exception('Error checking consumption alerts')
        except Exception:
            pass
    return sent
