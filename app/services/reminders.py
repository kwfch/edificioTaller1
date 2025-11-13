# edificio-login/app/services/reminders.py
import os, datetime as dt
from sqlalchemy.orm import joinedload
from flask import current_app
from ..extensions import db
from ..models import Reserva, Residente, Usuario, AreaComun, ControlEntrega
from ..utils import send_mail

def _now():
    # Usa la hora local del servidor (tal como guardas fecha/hora)
    return dt.datetime.now()

def _cfg_int(key, default):
    try:
        return int(os.getenv(key, str(default)))
    except Exception:
        return default

def _has_checkin(reserva_id: int) -> bool:
    return db.session.query(ControlEntrega.id_control).filter_by(
        id_reserva=reserva_id, tipo='check_in'
    ).first() is not None

def _has_checkout(reserva_id: int) -> bool:
    return db.session.query(ControlEntrega.id_control).filter_by(
        id_reserva=reserva_id, tipo='check_out'
    ).first() is not None

# app/services/reminders.py
def _reminder_fields_present():
    try:
        cols = {c.name for c in Reserva.__table__.columns}
        needed = {
            'checkin_reminder_before_sent_at',
            'checkin_reminder_after_sent_at',
            'checkout_reminder_before_sent_at',
            'checkout_reminder_after_sent_at',
        }
        missing = needed - cols
        if missing:
            print(f"[reminders] Faltan columnas en modelo/DB: {missing}. Scheduler pausado.")
            return False
        return True
    except Exception as e:
        print("[reminders] No se pudo inspeccionar columnas:", e)
        return False
# app/services/reminders.py
import os, datetime as dt
from sqlalchemy.orm import joinedload
from sqlalchemy import text  # <- NUEVO
from ..extensions import db
from ..models import Reserva, Residente
from ..utils import send_mail

# ... deja _reminder_fields_present() si lo agregaste


def _get_db_lock(lock_name='reminders_lock', timeout=0):
    # Exclusión mutua a nivel BD; retorna True si obtuvo el lock
    try:
        got = db.session.execute(text("SELECT GET_LOCK(:n, :t)"), {"n": lock_name, "t": timeout}).scalar()
        return bool(got)
    except Exception:
        return True  # si falla, continuamos sin lock (mejor que nada)

def _release_db_lock(lock_name='reminders_lock'):
    try:
        db.session.execute(text("SELECT RELEASE_LOCK(:n)"), {"n": lock_name})
    except Exception:
        pass

def run_reminders():
    if os.getenv('REMINDERS_ENABLED', '0') != '1':
        return
    # si hiciste el chequeo de columnas, déjalo aquí
    # if not _reminder_fields_present(): return

    if not _get_db_lock():
        # Otro proceso está enviando ahora mismo
        return

    try:
        now = _now()
        today = now.date()

        ck_in_before  = int(os.getenv('CHECKIN_REMIND_BEFORE_MIN', '15'))
        ck_in_after   = int(os.getenv('CHECKIN_REMIND_AFTER_MIN', '10'))
        ck_out_before = int(os.getenv('CHECKOUT_REMIND_BEFORE_MIN', '15'))
        ck_out_after  = int(os.getenv('CHECKOUT_REMIND_AFTER_MIN', '20'))

        date_from = today - dt.timedelta(days=1)
        date_to   = today + dt.timedelta(days=1)

        reservas = (Reserva.query
            .options(
                joinedload(Reserva.area),
                joinedload(Reserva.residente).joinedload(Residente.usuario),
            )
            .filter(Reserva.fecha >= date_from, Reserva.fecha <= date_to)
            .filter(Reserva.estado.in_(['pendiente','confirmada']))
            .all())

        def has_check(reserva_id, tipo):
            from ..models import ControlEntrega
            return db.session.query(ControlEntrega.id_control)\
                     .filter_by(id_reserva=reserva_id, tipo=tipo).first() is not None

        for r in reservas:
            if not r.residente or not r.residente.usuario or not r.residente.usuario.correo:
                continue

            start_dt = dt.datetime.combine(r.fecha, r.hora_inicio)
            end_dt   = dt.datetime.combine(r.fecha, r.hora_fin)
            user     = r.residente.usuario
            area_nom = r.area.nombre if r.area else '-'

            # CHECK-IN BEFORE
            if r.checkin_reminder_before_sent_at is None:
                if start_dt - dt.timedelta(minutes=ck_in_before) <= now < start_dt:
                    ok, _ = send_mail(
                        subject=f"Recordatorio check-in — {area_nom}",
                        recipients=[user.correo],
                        html=f"""
                        <p>Hola {user.username},</p>
                        <p>Tienes una reserva hoy a las <b>{r.hora_inicio.strftime('%H:%M')}</b> en
                        <b>{area_nom}</b>. Recuerda registrar el <b>check-in</b>.</p>
                        """
                    )
                    if ok:
                        r.checkin_reminder_before_sent_at = now
                        db.session.commit()   # COMMIT INMEDIATO

            # CHECK-IN AFTER (si no hizo check-in)
            if r.checkin_reminder_after_sent_at is None:
                if now >= start_dt + dt.timedelta(minutes=ck_in_after) and not has_check(r.id_reserva, 'check_in'):
                    ok, _ = send_mail(
                        subject=f"Check-in pendiente — {area_nom}",
                        recipients=[user.correo],
                        html=f"""
                        <p>Hola {user.username},</p>
                        <p>Tu reserva comenzó a las <b>{r.hora_inicio.strftime('%H:%M')}</b> en
                        <b>{area_nom}</b> y aún no registraste el <b>check-in</b>.</p>
                        """
                    )
                    if ok:
                        r.checkin_reminder_after_sent_at = now
                        db.session.commit()

            # CHECK-OUT BEFORE
            if r.checkout_reminder_before_sent_at is None:
                if end_dt - dt.timedelta(minutes=ck_out_before) <= now < end_dt:
                    ok, _ = send_mail(
                        subject=f"Recordatorio check-out — {area_nom}",
                        recipients=[user.correo],
                        html=f"""
                        <p>Hola {user.username},</p>
                        <p>Tu reserva termina a las <b>{r.hora_fin.strftime('%H:%M')}</b> en
                        <b>{area_nom}</b>. Recuerda registrar el <b>check-out</b>.</p>
                        """
                    )
                    if ok:
                        r.checkout_reminder_before_sent_at = now
                        db.session.commit()

            # CHECK-OUT AFTER (si no hizo check-out)
            if r.checkout_reminder_after_sent_at is None:
                if now >= end_dt + dt.timedelta(minutes=ck_out_after) and not has_check(r.id_reserva, 'check_out'):
                    ok, _ = send_mail(
                        subject=f"Check-out pendiente — {area_nom}",
                        recipients=[user.correo],
                        html=f"""
                        <p>Hola {user.username},</p>
                        <p>Tu reserva finalizó a las <b>{r.hora_fin.strftime('%H:%M')}</b> en
                        <b>{area_nom}</b> y aún no registraste el <b>check-out</b>.</p>
                        """
                    )
                    if ok:
                        r.checkout_reminder_after_sent_at = now
                        db.session.commit()
    finally:
        _release_db_lock()
