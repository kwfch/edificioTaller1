# /edificio-login/app/ediafio-login/app/utils.py
from functools import wraps
from flask import abort
from flask_login import current_user, login_required

def role_required(*roles):
    """Uso: @role_required('Administrador') o @role_required('Residente','Administrador')"""
    def decorator(fn):
        @wraps(fn)
        @login_required
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                return abort(401)
            if any(current_user.has_role(r) for r in roles):
                return fn(*args, **kwargs)
            return abort(403)
        return wrapper
    return decorator
    


#seguridad
# app/utils.py
import os, random, string, datetime as dt, requests
from flask_mail import Message
from .extensions import mail

def generate_otp(length=6) -> str:
    return ''.join(random.choices(string.digits, k=length))

def minutes_from_now(m=10):
    return dt.datetime.utcnow() + dt.timedelta(minutes=m)

def send_mail(subject: str, recipients: list[str], html: str) -> tuple[bool, str | None]:
    """
    Envía un correo. Si falla y DEV_EMAIL_TO_CONSOLE=1, imprime en consola (para dev).
    """
    try:
        msg = Message(subject=subject, recipients=recipients, html=html)
        mail.send(msg)
        return (True, None)
    except Exception as e:
        if os.getenv('DEV_EMAIL_TO_CONSOLE', '0') == '1':
            print("\n[DEV EMAIL Fallback]")
            print("To:", recipients)
            print("Subject:", subject)
            print("Body (HTML):\n", html, "\n")
            return (True, None)
        return (False, str(e))


def send_mail_with_attachment(subject: str, recipients: list[str], html: str,
                              attachment_bytes: bytes, filename: str, mimetype: str = 'application/pdf') -> tuple[bool, str | None]:
    """Envía un correo con un adjunto (bytes). Usa fallback DEV_EMAIL_TO_CONSOLE si está activo."""
    try:
        msg = Message(subject=subject, recipients=recipients, html=html)
        if attachment_bytes is not None:
            msg.attach(filename, mimetype, attachment_bytes)
        mail.send(msg)
        return (True, None)
    except Exception as e:
        if os.getenv('DEV_EMAIL_TO_CONSOLE', '0') == '1':
            print('\n[DEV EMAIL Fallback - with attachment]')
            print('To:', recipients)
            print('Subject:', subject)
            print('Body (HTML):\n', html)
            print(f'Attachment: {filename} ({len(attachment_bytes) if attachment_bytes else 0} bytes)')
            return (True, None)
        return (False, str(e))

def verify_recaptcha(token: str):
    secret = os.getenv('RECAPTCHA_SECRET')
    if not secret:
        return (False, 'Falta RECAPTCHA_SECRET en .env')
    try:
        r = requests.post(
            'https://www.google.com/recaptcha/api/siteverify',
            data={'secret': secret, 'response': token},
            timeout=5
        )
        data = r.json()
        if data.get('success'):
            return (True, 'ok')
        return (False, 'error-codes: ' + ','.join(data.get('error-codes', [])))
    except Exception as e:
        return (False, f'exception: {e}')



#politicas de contraseña
# app/utils.py
import re

# Lista corta de contraseñas comunes (puedes ampliarla)
_COMMON = {
    'password','123456','12345678','qwerty','111111','123456789','12345',
    'abc123','password1','admin','123123','000000','iloveyou'
}

def validate_password(password: str, username: str | None = None, email: str | None = None) -> tuple[bool, list[str]]:
    """
    Política propuesta:
      - Mínimo 10 caracteres
      - Al menos 1 minúscula, 1 mayúscula, 1 dígito y 1 especial
      - Sin espacios
      - No contener username ni el local-part del email
      - No estar en lista común
    """
    errors = []
    if password is None:
        return False, ['La contraseña es obligatoria.']
    pwd = password.strip()

    if len(pwd) < 10:
        errors.append('Debe tener al menos 10 caracteres.')
    if re.search(r'\s', pwd):
        errors.append('No debe contener espacios.')
    if not re.search(r'[a-z]', pwd):
        errors.append('Debe incluir al menos una letra minúscula (a-z).')
    if not re.search(r'[A-Z]', pwd):
        errors.append('Debe incluir al menos una letra mayúscula (A-Z).')
    if not re.search(r'\d', pwd):
        errors.append('Debe incluir al menos un número (0-9).')
    if not re.search(r'[^\w\s]', pwd):
        errors.append('Debe incluir al menos un carácter especial (p. ej. !@#$%&*?).')

    low = pwd.lower()
    if username and username.strip() and username.strip().lower() in low:
        errors.append('No debe contener el nombre de usuario.')
    if email and '@' in email:
        local = email.split('@', 1)[0].lower()
        if local and local in low:
            errors.append('No debe contener tu correo (parte antes de @).')

    if low in _COMMON:
        errors.append('Es demasiado común. Elige otra.')

    return (len(errors) == 0, errors)



import os, datetime as dt
from flask import request
from .extensions import mail
from flask_mail import Message
from .extensions import db  # si lo necesitas en otras utils

def get_client_ip() -> str:
    xff = request.headers.get('X-Forwarded-For', '')
    if xff:
        return xff.split(',')[0].strip()
    return request.remote_addr or 'desconocida'

def send_login_lock_alert(user, minutes: int):
    """Envía un mail al usuario cuando su cuenta queda bloqueada por intentos fallidos."""
    if os.getenv('LOGIN_ALERTS_EMAIL', '1') != '1':
        return
    try:
        ip = get_client_ip()
        ua = request.headers.get('User-Agent', 'desconocido')
        subject = 'Alerta de seguridad: bloqueo temporal de tu cuenta'
        html = f"""
        <p>Hola {user.username},</p>
        <p>Detectamos múltiples intentos fallidos de inicio de sesión en tu cuenta y la hemos <b>bloqueado temporalmente</b> por {minutes} minutos.</p>
        <ul>
          <li><b>IP:</b> {ip}</li>
          <li><b>Navegador:</b> {ua}</li>
          <li><b>Fecha (UTC):</b> {dt.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')}</li>
        </ul>
        <p>Si fuiste tú y olvidaste tu contraseña, usa la opción <i>“Olvidé mi contraseña”</i>.</p>
        <p>Si <b>no</b> fuiste tú, te recomendamos cambiar tu contraseña cuando recuperes el acceso.</p>
        """
        msg = Message(subject=subject, recipients=[user.correo], html=html)
        mail.send(msg)
    except Exception:
        # En producción podrías loguearlo; no interrumpas el flujo por fallas de correo.
        pass

def send_login_notify(user):
    """
    Envía un correo al usuario cuando inicia sesión exitosamente.
    No interrumpe el flujo si falla el envío.
    """
    if os.getenv('LOGIN_NOTIFY_EMAIL', '1') != '1':
        return (True, None)
    try:
        ip = get_client_ip()
        ua = request.headers.get('User-Agent', 'desconocido')
        now = dt.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
        subject = 'Nuevo inicio de sesión en tu cuenta'
        html = f"""
            <p>Hola {user.username},</p>
            <p>Se registró un <b>nuevo inicio de sesión</b> en tu cuenta.</p>
            <ul>
              <li><b>Fecha (UTC):</b> {now}</li>
              <li><b>IP:</b> {ip}</li>
              <li><b>Navegador:</b> {ua}</li>
            </ul>
            <p>Si no reconoces esta actividad, cambia tu contraseña y contacta al administrador.</p>
        """
        # Reusa tu util existente que devuelve (ok, reason)
        return send_mail(subject=subject, recipients=[user.correo], html=html)
    except Exception as e:
        return (False, str(e))
    


# app/utils.py
from datetime import datetime, timezone
try:
    from zoneinfo import ZoneInfo  # Python 3.9+
except ImportError:
    from backports.zoneinfo import ZoneInfo  # por si acaso

APP_TZ = ZoneInfo("America/La_Paz")

def utcnow():
    """Fecha/hora consciente de zona en UTC."""
    return datetime.now(timezone.utc)

def to_local(dt_utc):
    """Convierte un datetime (UTC o naive) a America/La_Paz."""
    if not dt_utc:
        return None
    if dt_utc.tzinfo is None:
        # asumimos que lo guardaste en UTC naive
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    return dt_utc.astimezone(APP_TZ)

def format_dt(dt_utc, fmt="%Y-%m-%d %H:%M"):
    d = to_local(dt_utc)
    return d.strftime(fmt) if d else ""




#generar codigo qr
# app/utils.py
import json
from io import BytesIO
import qrcode
from itsdangerous import URLSafeSerializer
from flask_mail import Message
from flask import current_app
from .extensions import mail

def generate_qr_png_from_payload(payload: dict) -> bytes:
    """
    Genera una imagen PNG (bytes) con un QR que codifica el payload (JSON).
    """
    data = json.dumps(payload, ensure_ascii=False, separators=(',',':'))
    img = qrcode.make(data)
    buf = BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()

def sign_reserva_token(reserva_id: int) -> str:
    """
    Crea un token firmado para la reserva (opcional para validación futura).
    """
    s = URLSafeSerializer(current_app.config.get('SECRET_KEY', 'dev-secret'), salt='reserva-qr')
    return s.dumps({'rid': int(reserva_id)})

# app/utils.py
from flask_mail import Message
from .extensions import mail

def send_mail_with_inline_image(subject: str, recipients: list[str], html: str,
                                inline_images: list[tuple[str,str,bytes,str]]|None=None) -> tuple[bool,str]:
    """
    inline_images: lista de (filename, cid, content_bytes, mime)
    En el HTML referenciar como: <img src="cid:el_cid">
    """
    try:
        msg = Message(subject=subject, recipients=recipients)
        msg.html = html
        if inline_images:
            for filename, cid, content, mime in inline_images:
                # OJO: headers debe ser un dict; además, disposition='inline'
                msg.attach(
                    filename=filename,
                    content_type=mime,
                    data=content,
                    disposition='inline',
                    headers={'Content-ID': f'<{cid}>'}  # ✅ dict, no lista
                )
        mail.send(msg)
        return (True, '')
    except Exception as e:
        return (False, str(e))


# app/utils.py
from io import BytesIO
import qrcode

def generate_qr_png_from_text(text: str) -> bytes:
    """Genera PNG a partir de un texto legible (con saltos de línea)."""
    img = qrcode.make(text)
    buf = BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()



#verificar estado de area comun
import os, json, re, secrets
from werkzeug.utils import secure_filename
from flask import current_app

ALLOWED_IMAGE_EXTS = {'png','jpg','jpeg','webp'}

def allowed_image(filename: str) -> bool:
    return '.' in filename and filename.rsplit('.',1)[1].lower() in ALLOWED_IMAGE_EXTS

# app/utils.py
import os, time
from werkzeug.utils import secure_filename
from flask import current_app

def save_upload_image(file, subdir='controles') -> str | None:
    """
    Guarda la imagen dentro de <app_root>/static/uploads/<subdir>/...
    y retorna SIEMPRE una ruta RELATIVA a /static, con slashes forward, ej:
    'uploads/controles/1696480123456_foto.jpg'
    """
    if not file or not getattr(file, "filename", ""):
        return None

    fname = secure_filename(file.filename)
    name, ext = os.path.splitext(fname)
    uniq = f"{int(time.time()*1000)}_{name}{ext}"

    base_dir = current_app.config['UPLOAD_FOLDER']  # <app_root>/static/uploads
    abs_dir  = os.path.join(base_dir, subdir)       # .../static/uploads/controles
    os.makedirs(abs_dir, exist_ok=True)

    abs_path = os.path.join(abs_dir, uniq)
    file.save(abs_path)

    # IMPORTANTE: devolvemos ruta relativa a /static, sin 'static/' delante
    rel_path = f"uploads/{subdir}/{uniq}"
    return rel_path.replace('\\', '/')


def refresh_votaciones_states():
    """Sincroniza el campo `estado` de las filas en la tabla `votacion`
    según las fechas `fecha_inicio`/`fecha_fin` y la hora actual local (CONFIG: CONSUMPTION_TZ_OFFSET_HOURS).
    - 'anulada' se deja intacta.
    - si ahora está dentro de la ventana -> 'abierta'
    - si ahora está fuera de la ventana -> 'cerrada'
    Esta función es idempotente y segura para llamarse desde views.
    """
    try:
        from flask import current_app
        import datetime as _dt
        from .extensions import db
        # importamos el modelo localmente para evitar ciclos
        from .models import Votacion

        try:
            tz_offset_hours = int(current_app.config.get('CONSUMPTION_TZ_OFFSET_HOURS', os.getenv('CONSUMPTION_TZ_OFFSET_HOURS', '-4')))
        except Exception:
            tz_offset_hours = -4

        now = _dt.datetime.utcnow() + _dt.timedelta(hours=tz_offset_hours)

        q = Votacion.query.filter(Votacion.estado != 'anulada').all()
        changed = False
        for v in q:
            is_active = (v.fecha_inicio is None or v.fecha_inicio <= now) and (v.fecha_fin is None or v.fecha_fin >= now)
            new_state = 'abierta' if is_active else 'cerrada'
            if (v.estado or '') != new_state:
                v.estado = new_state
                changed = True
        if changed:
            db.session.commit()
    except Exception:
        try:
            import logging
            logging.getLogger(__name__).exception('Error refrescando estados de votaciones')
        except Exception:
            pass

# Plantillas de checklist por tipo de área (editable)
CHECKLIST_TEMPLATES = {
    'gimnasio': [
        'Pisos limpios / sin derrames',
        'Máquinas en su sitio',
        'Mancuernas ordenadas',
        'Luces en funcionamiento',
    ],
    'piscina': [
        'Duchas y vestuarios limpios',
        'Sin residuos en zona húmeda',
        'Mobiliario ordenado',
    ],
    'terraza': [
        'Parrilla limpia',
        'Ceniceros vacíos',
        'Mesas y sillas completas',
    ],
    'canchas_tenis': [
        'Red en buen estado',
        'Líneas visibles',
        'Accesorios completos',
    ],
    'default': [
        'Limpieza general',
        'Mobiliario en su lugar',
        'Sin daños visibles',
        'Luces / energía correctas',
    ]
}

def get_checklist_for_area(area_tipo: str) -> list[str]:
    key = (area_tipo or '').strip().lower()
    return CHECKLIST_TEMPLATES.get(key, CHECKLIST_TEMPLATES['default'])



#login con huella
import base64

def b64url_encode(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode('ascii')

def b64url_decode(s: str) -> bytes:
    pad = '=' * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)
