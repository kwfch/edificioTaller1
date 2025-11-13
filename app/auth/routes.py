# edificio-login/app/auth/routes.py
import os, datetime as dt
from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from flask_login import login_user, logout_user, current_user
from werkzeug.security import check_password_hash, generate_password_hash
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

from ..models import Usuario, TwoFactorCode
from ..extensions import db
from ..utils import verify_recaptcha, send_mail, generate_otp, minutes_from_now




#huella
# --- WebAuthn v2.x imports (único bloque) ---

# --- fin WebAuthn imports ---
# imports WebAuthn compatibles
import os
import datetime as dt
from flask import Blueprint, render_template, request, jsonify, session, current_app, url_for
from flask_login import login_required, current_user, login_user

from webauthn.helpers.structs import AttestationConveyancePreference

try:
    #from webauthn.helpers import options_to_json
    from webauthn import (
        generate_registration_options,
        generate_authentication_options,
        options_to_json,
        verify_registration_response,
        verify_authentication_response,
    )
    from webauthn.helpers.structs import (
        AuthenticatorSelectionCriteria,
        ResidentKeyRequirement,
        PublicKeyCredentialDescriptor,
        AuthenticatorSelectionCriteria,
        ResidentKeyRequirement,
        UserVerificationRequirement,
        PublicKeyCredentialDescriptor,
        RegistrationCredential,
        AuthenticationCredential,
        AttestationConveyancePreference,
        AuthenticatorAttestationResponse,
        AuthenticatorAssertionResponse,
        PublicKeyCredentialType,
    )


except Exception:
    from webauthn.helpers.json import options_to_json  # algunas versiones
    from webauthn import (
        generate_registration_options,
        generate_authentication_options,
    )
    from webauthn.helpers.structs import (
        AuthenticatorSelectionCriteria,
        UserVerificationRequirement,
        PublicKeyCredentialDescriptor,
        RegistrationCredential,
        AuthenticationCredential,
        AttestationConveyancePreference,
    )


from ..extensions import db
from ..models import WebAuthnCredential, Usuario
from ..utils import b64url_encode, b64url_decode

#--------------------
auth_bp = Blueprint('auth', __name__, template_folder='templates')

# ----------------- Password check -----------------
def verify_password(stored_hash: str, password: str) -> bool:
    """
    Soporta hashes scrypt/pbkdf2; si alguna cuenta quedó en texto plano legacy, también compara.
    """
    if not stored_hash:
        return False
    try:
        return check_password_hash(stored_hash, password)
    except ValueError:
        return stored_hash == password

# ----------------- 2FA flag -----------------
def require_2fa() -> bool:
    return os.getenv('REQUIRE_2FA_FOR_ALL', '0') == '1'

# ----------------- Lockout config -----------------
MAX_ATTEMPTS = int(os.getenv('LOCKOUT_MAX_ATTEMPTS', '5'))
LOCK_MINUTES = int(os.getenv('LOCKOUT_MINUTES', '15'))

# ---------- LOGIN (Paso 1: contraseña + reCAPTCHA + lockout) ----------
@auth_bp.route('/login', methods=['GET','POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('admin.dashboard') if current_user.has_role('Administrador')
                        else url_for('resident.dashboard'))

    # Flags desde .env
    # - CAPTCHA_ENABLED=0 para desactivar
    # - RECAPTCHA_SITE_KEY y RECAPTCHA_SECRET_KEY para activar
    captcha_enabled = (os.getenv('CAPTCHA_ENABLED', '1') == '1')
    site_key_env    = os.getenv('RECAPTCHA_SITE_KEY', '').strip()

    # Solo mostramos/validamos si está habilitado y hay site_key
    show_captcha = bool(captcha_enabled and site_key_env)

    if request.method == 'POST':
        # (opcional) reCAPTCHA: solo si show_captcha es True
        if show_captcha:
            token = request.form.get('g-recaptcha-response', '')
            if not token:
                flash('Por favor resuelve el reCAPTCHA.', 'danger')
                return render_template('auth/login.html', site_key=site_key_env)
            ok, reason = verify_recaptcha(token)
            if not ok:
                flash(f'reCAPTCHA inválido: {reason}', 'danger')
                return render_template('auth/login.html', site_key=site_key_env)

        user_or_email = request.form.get('user_or_email','').strip()
        password      = request.form.get('password','')

        user = (Usuario.query.filter_by(username=user_or_email).first()
                or Usuario.query.filter_by(correo=user_or_email).first())

        if not user:
            flash('Usuario no encontrado.', 'danger')
            return render_template('auth/login.html', site_key=(site_key_env if show_captcha else None))

        # ¿Cuenta bloqueada actualmente?
        if getattr(user, 'bloqueado_hasta', None) and user.bloqueado_hasta > dt.datetime.utcnow():
            mins = int((user.bloqueado_hasta - dt.datetime.utcnow()).total_seconds() // 60) + 1
            flash(f'Cuenta bloqueada. Intenta nuevamente en ~{mins} min.', 'danger')
            return render_template('auth/login.html', site_key=(site_key_env if show_captcha else None))

        # Validar contraseña
        if not verify_password(user.hash_password, password):
            try:
                intentos = (getattr(user, 'intentos_fallidos', 0) or 0) + 1
                user.intentos_fallidos = intentos

                if intentos >= MAX_ATTEMPTS:
                    # Bloquear y avisar por correo
                    user.bloqueado_hasta = dt.datetime.utcnow() + dt.timedelta(minutes=LOCK_MINUTES)
                    user.intentos_fallidos = 0
                    db.session.commit()

                    # Alerta por correo (no interrumpe si falla)
                    try:
                        ip = (request.headers.get('X-Forwarded-For', '') or '').split(',')[0].strip() or request.remote_addr or 'desconocida'
                        ua = request.headers.get('User-Agent', 'desconocido')
                        send_mail(
                            subject='Alerta de seguridad: bloqueo temporal de tu cuenta',
                            recipients=[user.correo],
                            html=f"""
                                <p>Hola {user.username},</p>
                                <p>Detectamos múltiples intentos fallidos de inicio de sesión y tu cuenta fue <b>bloqueada</b> por {LOCK_MINUTES} minutos.</p>
                                <ul>
                                  <li><b>IP:</b> {ip}</li>
                                  <li><b>Navegador:</b> {ua}</li>
                                  <li><b>Fecha (UTC):</b> {dt.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')}</li>
                                </ul>
                                <p>Si fuiste tú y olvidaste tu contraseña, usa “Olvidé mi contraseña”. Si <b>no</b> fuiste tú, cambia tu contraseña cuando recuperes el acceso.</p>
                            """
                        )
                    except Exception:
                        pass

                    flash(f'Demasiados intentos. Cuenta bloqueada por {LOCK_MINUTES} minutos.', 'danger')
                else:
                    db.session.commit()
                    restantes = MAX_ATTEMPTS - intentos
                    flash(f'Credenciales inválidas. Intentos restantes: {restantes}', 'danger')
            except Exception:
                db.session.rollback()
                flash('Credenciales inválidas.', 'danger')

            return render_template('auth/login.html', site_key=(site_key_env if show_captcha else None))

        # Contraseña OK → resetear contador/bloqueo
        try:
            if hasattr(user, 'intentos_fallidos'):
                user.intentos_fallidos = 0
            if hasattr(user, 'bloqueado_hasta'):
                user.bloqueado_hasta = None
            db.session.commit()
        except Exception:
            db.session.rollback()

        # 2FA por correo (si aplica)
        if require_2fa():
            TwoFactorCode.query.filter_by(user_id=user.id_usuario, used=False).delete()

            code = generate_otp(6)
            db.session.add(TwoFactorCode(
                user_id=user.id_usuario,
                code=code,
                expires_at=minutes_from_now(10)
            ))
            db.session.commit()

            ok_mail, reason_mail = send_mail(
                subject='Tu código de verificación',
                recipients=[user.correo],
                html=f'''
                    <p>Hola {user.username},</p>
                    <p>Tu código de verificación es: <b style="font-size:18px">{code}</b></p>
                    <p>Vence en 10 minutos.</p>
                '''
            )
            if not ok_mail:
                flash(f'No se pudo enviar el código 2FA: {reason_mail}', 'danger')
                return render_template('auth/login.html', site_key=(site_key_env if show_captcha else None))

            session['pending_2fa_user_id'] = user.id_usuario
            flash('Te enviamos un código a tu correo.', 'info')
            return redirect(url_for('auth.two_factor'))

        # Si 2FA no es obligatorio → login directo
        login_user(user)
        try:
            from ..utils import send_login_notify
            send_login_notify(user)
        except Exception:
            pass

        if user.has_role('Administrador'):
            return redirect(url_for('admin.dashboard'))
        elif user.has_role('Residente'):
            return redirect(url_for('resident.dashboard'))
        elif user.has_role('Tecnico'):
            # técnicos ven su dashboard (con acceso a comunicados)
            return redirect(url_for('admin.tecnico_dashboard'))
        else:
            return redirect(url_for('auth.login'))

    # GET
    return render_template('auth/login.html', site_key=(site_key_env if show_captcha else None))

# ---------- LOGIN (Paso 2: ingresar OTP) ----------
from flask_login import login_user
from ..models import Usuario, TwoFactorCode

@auth_bp.route('/2fa', methods=['GET','POST'])
def two_factor():
    uid = session.get('pending_2fa_user_id')
    if not uid:
        return redirect(url_for('auth.login'))

    if request.method == 'POST':
        code = request.form.get('code','').strip()

        record = (TwoFactorCode.query
                  .filter_by(user_id=uid, code=code, used=False)
                  .order_by(TwoFactorCode.id.desc()).first())
        if not record:
            flash('Código inválido.', 'danger')
            return render_template('auth/2fa.html')

        if record.expires_at < dt.datetime.utcnow():
            flash('Código expirado.', 'danger')
            return render_template('auth/2fa.html')

        # marca usado
        record.used = True
        db.session.commit()

        user = Usuario.query.get(uid)
        session.pop('pending_2fa_user_id', None)
        login_user(user)

        # --- Notificación por correo de inicio de sesión ---
        try:
            from ..utils import send_login_notify
            send_login_notify(user)
        except Exception:
            pass

        flash('Verificación exitosa.', 'success')
        if user.has_role('Administrador'):
            return redirect(url_for('admin.dashboard'))
        elif user.has_role('Residente'):
            return redirect(url_for('resident.dashboard'))
        elif user.has_role('Tecnico'):
            return redirect(url_for('admin.tecnico_dashboard'))
        else:
            return redirect(url_for('auth.login'))

    return render_template('auth/2fa.html')

# ---------- Logout ----------
@auth_bp.route('/logout')
def logout():
    logout_user()
    flash('Sesión cerrada', 'success')
    return redirect(url_for('auth.login'))

# ---------- Olvidé mi contraseña ----------
@auth_bp.route('/forgot', methods=['GET','POST'])
def forgot():
    site_key = os.getenv('RECAPTCHA_SITE_KEY', '')
    if request.method == 'POST':
        token = request.form.get('g-recaptcha-response','')
        if not verify_recaptcha(token):
            flash('reCAPTCHA inválido.', 'danger')
            return render_template('auth/forgot.html', site_key=site_key)

        email = request.form.get('email','').strip()
        user = Usuario.query.filter_by(correo=email).first()
        if user:
            s = URLSafeTimedSerializer(os.getenv('SECRET_KEY','dev-secret'))
            tok = s.dumps({'uid': user.id_usuario}, salt='reset-password')
            reset_url = url_for('auth.reset', token=tok, _external=True)
            try:
                send_mail(
                    subject='Restablece tu contraseña',
                    recipients=[user.correo],
                    html=f'<p>Para restablecer tu contraseña haz clic: <a href="{reset_url}">Restablecer</a><br>'
                         f'Este enlace expira en 1 hora.</p>'
                )
            except Exception:
                flash('No se pudo enviar el correo. Revisa configuración SMTP.', 'danger')
                return render_template('auth/forgot.html', site_key=site_key)

        # No revelamos si existe o no
        flash('Si el correo existe, se enviará un enlace de restablecimiento.', 'info')
        return redirect(url_for('auth.login'))

    return render_template('auth/forgot.html', site_key=site_key)

# ---------- Reset con token firmado ----------
@auth_bp.route('/reset/<token>', methods=['GET','POST'])
def reset(token):
    s = URLSafeTimedSerializer(os.getenv('SECRET_KEY','dev-secret'))
    try:
        data = s.loads(token, salt='reset-password', max_age=3600)  # 1 hora
    except SignatureExpired:
        flash('Enlace expirado.', 'danger'); return redirect(url_for('auth.forgot'))
    except BadSignature:
        flash('Enlace inválido.', 'danger'); return redirect(url_for('auth.forgot'))

    uid = data.get('uid')
    user = Usuario.query.get(uid)
    if not user:
        flash('Usuario no válido.', 'danger'); return redirect(url_for('auth.forgot'))

    if request.method == 'POST':
        pwd1 = request.form.get('password','')
        pwd2 = request.form.get('password2','')
        if len(pwd1) < 8 or pwd1 != pwd2:
            flash('Contraseña inválida o no coincide.', 'danger')
            return render_template('auth/reset.html')

        user.hash_password = generate_password_hash(pwd1)
        db.session.commit()
        flash('Contraseña actualizada. Inicia sesión.', 'success')
        return redirect(url_for('auth.login'))

    return render_template('auth/reset.html')


#Boton momentaneo para intercambiar entre perfiles facilemente:
from flask import current_app, session
from flask_login import login_user, current_user
from sqlalchemy.orm import joinedload
from ..models import Usuario, Rol, UsuarioRol

def _impersonation_enabled():
    return current_app.config.get('DEBUG_IMPERSONATE', False)

@auth_bp.post('/impersonate/by-role')
def impersonate_by_role():
    # Sólo si el modo está habilitado
    if not _impersonation_enabled():
        flash('Impersonación deshabilitada.', 'warning')
        return redirect(url_for('index'))

    role_name = (request.form.get('role') or '').strip()
    if not role_name:
        flash('Debes indicar un rol (p.ej. Administrador o Residente).', 'danger')
        return redirect(url_for('index'))

    # Busca el primer usuario con ese rol (ajusta criterio si quieres)
    user = (Usuario.query
            .join(UsuarioRol, UsuarioRol.id_usuario == Usuario.id_usuario)
            .join(Rol, Rol.id_rol == UsuarioRol.id_rol)
            .filter(Rol.nombre == role_name)
            .options(joinedload(Usuario.roles))
            .first())

    if not user:
        flash(f'No se encontró usuario con rol "{role_name}".', 'danger')
        return redirect(url_for('index'))

    # Guarda quién eres realmente la primera vez
    if 'impersonator_id' not in session and current_user.is_authenticated:
        session['impersonator_id'] = current_user.get_id()

    login_user(user, remember=False, fresh=True)
    flash(f'Ahora estás impersonando a: {user.username} ({role_name}).', 'info')

    # Redirige al dashboard correspondiente del usuario impersonado
    if user.has_role('Administrador'):
        return redirect(url_for('admin.dashboard'))
    elif user.has_role('Residente'):
        return redirect(url_for('resident.dashboard'))
    elif user.has_role('Tecnico'):
        return redirect(url_for('admin.comunicados_anuncios'))
    else:
        return redirect(url_for('auth.login'))

@auth_bp.post('/impersonate/stop')
def stop_impersonate():
    if not _impersonation_enabled():
        flash('Impersonación deshabilitada.', 'warning')
        return redirect(url_for('index'))

    orig_id = session.pop('impersonator_id', None)
    if not orig_id:
        flash('No hay una sesión real para restaurar.', 'warning')
        return redirect(url_for('index'))

    original = Usuario.query.get(int(orig_id))
    if not original:
        flash('No se pudo restaurar la sesión original.', 'danger')
        return redirect(url_for('index'))

    login_user(original, remember=False, fresh=True)
    flash(f'Sesión restaurada: {original.username}', 'success')
    if original.has_role('Administrador'):
        return redirect(url_for('admin.dashboard'))
    elif original.has_role('Residente'):
        return redirect(url_for('resident.dashboard'))
    elif original.has_role('Tecnico'):
        return redirect(url_for('admin.comunicados_anuncios'))
    else:
        return redirect(url_for('auth.login'))



#login con huella
# --- PASSKEYS (WebAuthn) limpio: requiere webauthn==2.0.0 ---
# PÉGALO debajo de la definición de auth_bp y elimina bloque(s) anteriores de passkeys

import os, datetime as dt
from flask import jsonify, request, session, current_app, render_template, url_for
from flask_login import login_user, login_required, current_user

from ..extensions import db
from ..models import Usuario, WebAuthnCredential
from ..utils import b64url_decode, b64url_encode

# imports que debes tener arriba del archivo:
# from flask import render_template
# from flask_login import login_required, current_user
# from ..models import WebAuthnCredential

@auth_bp.route('/passkeys', methods=['GET'], endpoint='passkeys_page')
@login_required
def passkeys_page():
    """Pantalla para gestionar/registrar passkeys."""
    creds = WebAuthnCredential.query.filter_by(user_id=current_user.id_usuario).all()
    return render_template('auth/passkeys.html', creds=creds)


# ---------- Helpers ----------
def _use_passkeys() -> bool:
    return os.getenv('USE_PASSKEYS', '0') == '1'

# helpers WebAuthn: RP ID y ORIGIN
import os, json, datetime as dt
from flask import Blueprint, render_template, request, jsonify, session, current_app, url_for
from flask_login import login_required, current_user, login_user
from ..extensions import db
from ..models import Usuario, WebAuthnCredential
from ..utils import b64url_decode, b64url_encode

def _rp_id():
    # sólo el host (sin esquema ni puerto)
    if current_app.config.get('WEBAUTHN_RP_ID'):
        return current_app.config['WEBAUTHN_RP_ID']
    env = os.getenv('WEBAUTHN_RP_ID')
    if env:
        return env
    # fallback: host del request (e.g. 13f....ngrok-free.app)
    host = (request.host or 'localhost').split(':')[0]
    return host

def _origin():
    # con esquema + host (y puerto si aplica)
    if current_app.config.get('WEBAUTHN_ORIGIN'):
        return current_app.config['WEBAUTHN_ORIGIN']
    env = os.getenv('WEBAUTHN_ORIGIN')
    if env:
        return env
    # fallback: lo que llega en el request (útil con ngrok https)
    return f"{request.scheme}://{request.host}"

# Utilidad para leer una clave posible con varios nombres
def _first(d: dict, *names):
    for n in names:
        if n in d and d[n] is not None:
            return d[n]
    return None

# ---------- Página simple para gestionar passkeys del usuario (opcional) ----------
# app/auth/routes.py
from flask import render_template, current_app
from flask_login import login_required, current_user
import os

import os, json, datetime as dt
from flask import Blueprint, render_template, request, jsonify, session, current_app, url_for
from flask_login import login_required, current_user, login_user
from ..extensions import db
from ..models import Usuario, WebAuthnCredential
from ..utils import b64url_decode, b64url_encode
# ============================================================
# =============== REGISTRO (CREATE) PASSKEY ==================
# ============================================================

# Alias de rutas “viejas” y “nuevas” al mismo handler (compatibilidad)
from flask import current_app, jsonify



# ============================================================
# ================ LOGIN (GET) CON PASSKEY ===================
# ============================================================


@auth_bp.route('/webauthn/register/options', methods=['POST'])
@login_required
def webauthn_register_options():
    user = current_user

    # Construir exclude_credentials con tipos ENUM correctos
    exclude = []
    try:
        existing = WebAuthnCredential.query.filter_by(user_id=user.id_usuario).all()
        for c in existing:
            # credential_id lo guardamos como base64url string, lo convertimos a bytes
            try:
                cid_bytes = b64url_decode(c.credential_id)
            except Exception:
                # por si en tu BD está en hex u otro formato, ignora esa credencial
                continue

            exclude.append(
                PublicKeyCredentialDescriptor(
                    id=cid_bytes,
                    type=PublicKeyCredentialType.PUBLIC_KEY,  # <-- ENUM, no string
                    # transports opcional, si las tuvieras deberías pasarlas como enums AuthenticatorTransport
                    # transports=[AuthenticatorTransport.INTERNAL]
                )
            )
    except Exception:
        pass

    # user.id en bytes (WebAuthn exige bytes)
    user_id_str = str(user.id_usuario)  # ✅ SÍ, pásalo como string

    # Generar opciones de registro
    opts = generate_registration_options(
        rp_id=_rp_id(),  # tu helper que devuelve host/RP ID
        rp_name=os.getenv('WEBAUTHN_RP_NAME', 'EdificioTaller'),
        user_id=user_id_str,
        user_name=user.username or f'user-{user.id_usuario}',
        user_display_name=user.username or f'Usuario {user.id_usuario}',
        authenticator_selection=AuthenticatorSelectionCriteria(
            user_verification=UserVerificationRequirement.REQUIRED
        ),
        attestation=AttestationConveyancePreference.NONE,  # <-- ENUM, no string
        exclude_credentials=exclude or None,
    )

    # Guarda el challenge como base64url para serializarlo
    session['webauthn_reg_challenge'] = b64url_encode(opts.challenge)

    # Importante: options_to_json espera enums, ya se los dimos
    return current_app.response_class(options_to_json(opts), mimetype='application/json')
    # (Si prefieres devolver objeto JSON en lugar de string JSON):
    # return current_app.response_class(options_to_json(opts), mimetype='application/json')
# ========= REGISTRO: VERIFY =========

# --- REGISTRO: verificar respuesta ---
@auth_bp.route('/webauthn/register/verify', methods=['POST'])
@login_required
def webauthn_register_verify():
    data = request.get_json(force=True, silent=False)

    expected_chal_b64 = session.get('webauthn_reg_challenge')
    if not expected_chal_b64:
        return jsonify({'ok': False, 'error': 'Challenge no encontrado'}), 400

    # Construir el objeto esperado por webauthn v1 (Duo Labs)
    try:
        cred_model = RegistrationCredential(
            id=data['id'],  # string base64url tal cual
            raw_id=b64url_decode(data['rawId']),
            response=AuthenticatorAttestationResponse(
                client_data_json=b64url_decode(data['response']['clientDataJSON']),
                attestation_object=b64url_decode(data['response']['attestationObject']),
                transports=data.get('response', {}).get('transports') or []
            ),
            type=data.get('type', 'public-key'),
        )
    except KeyError as e:
        return jsonify({'ok': False, 'error': f'Campo faltante: {e}'}), 400

    verification = verify_registration_response(
        credential=cred_model,
        expected_challenge=b64url_decode(expected_chal_b64),
        expected_rp_id=_rp_id(),
        expected_origin=_origin(),
        require_user_verification=True,
    )

    # aaguid puede ser bytes o str (o no estar)
    aaguid_val = None
    aaguid_obj = getattr(verification, 'aaguid', None)
    if isinstance(aaguid_obj, (bytes, bytearray)):
        aaguid_val = aaguid_obj.hex()
    elif isinstance(aaguid_obj, str):
        aaguid_val = aaguid_obj

    # Campos que nos gustaría guardar (algunos quizás no existen en tu modelo)
    candidate_fields = {
        'user_id': current_user.id_usuario,
        'credential_id': b64url_encode(verification.credential_id),  # guardamos como base64url (coincide con rawId)
        'public_key': verification.credential_public_key,            # bytes COSE
        'sign_count': verification.sign_count or 0,
        'created_at': dt.datetime.utcnow(),
        # Opcionales: solo si tu modelo tiene estas columnas
        'aaguid': aaguid_val,
        'transports': ','.join(data.get('response', {}).get('transports') or []),
        'backup_eligible': (getattr(verification, 'credential_device_type', None) == 'multi_device'),
        'backup_state': bool(getattr(verification, 'credential_backed_up', False)),
        # 'name': 'Passkey',  # si tu modelo tiene un campo name y quieres rellenarlo
    }

    # Filtrar a solo columnas existentes del modelo para evitar TypeError
    model_cols = {c.name for c in WebAuthnCredential.__table__.columns}
    safe_kwargs = {k: v for k, v in candidate_fields.items() if k in model_cols}

    wc = WebAuthnCredential(**safe_kwargs)
    db.session.add(wc)
    db.session.commit()

    session.pop('webauthn_reg_challenge', None)
    return jsonify({'ok': True})

    # Guardar credencial
    wc = WebAuthnCredential(
        user_id=current_user.id_usuario,
        # guardamos credential_id como base64url string (coincide con rawId enviado por el cliente)
        credential_id=b64url_encode(verification.credential_id),
        public_key=verification.credential_public_key,  # bytes COSE
        sign_count=verification.sign_count or 0,
        aaguid=aaguid_val,
        created_at=dt.datetime.utcnow(),
    )
    db.session.add(wc)
    db.session.commit()

    session.pop('webauthn_reg_challenge', None)
    return jsonify({'ok': True})

    session.pop('webauthn_reg_challenge', None)
    return jsonify({'ok': True})

# ========= LOGIN: OPTIONS =========

@auth_bp.route('/webauthn/login/options', methods=['POST'])
def webauthn_login_options():
    payload = request.get_json(silent=True) or {}
    user_or_email = (payload.get('user_or_email') or '').strip()

    user = (Usuario.query.filter_by(username=user_or_email).first()
            or Usuario.query.filter_by(correo=user_or_email).first()) if user_or_email else None

    allow = []
    if user:
        for c in WebAuthnCredential.query.filter_by(user_id=user.id_usuario).all():
            try:
                allow.append(PublicKeyCredentialDescriptor(
                    id=b64url_decode(c.credential_id),
                    type='public-key'
                ))
            except Exception:
                pass

    opts = generate_authentication_options(
        rp_id=_rp_id(),
        user_verification=UserVerificationRequirement.REQUIRED,
        allow_credentials=allow or None,   # None => usernameless
    )

    session['webauthn_auth_challenge'] = b64url_encode(opts.challenge)
    # si filtraste por usuario, también puedes guardar su id en sesión si quieres
    session['webauthn_auth_user_hint'] = user.id_usuario if user else None

    return current_app.response_class(options_to_json(opts), mimetype='application/json')


# ========= LOGIN: VERIFY =========

# --- LOGIN: verificar respuesta ---
@auth_bp.route('/webauthn/login/verify', methods=['POST'])
def webauthn_login_verify():
    data = request.get_json(force=True, silent=False)

    expected_chal_b64 = session.get('webauthn_auth_challenge')
    if not expected_chal_b64:
        return jsonify({'ok': False, 'error': 'Challenge no encontrado'}), 400

    raw_id_b64 = data.get('rawId')
    if not raw_id_b64:
        return jsonify({'ok': False, 'error': 'Credential missing rawId'}), 400

    db_cred = WebAuthnCredential.query.filter_by(credential_id=raw_id_b64).first()
    if not db_cred:
        return jsonify({'ok': False, 'error': 'Credencial no registrada'}), 400

    try:
        cred_model = AuthenticationCredential(
            # id string base64url
            id=data['id'],
            # raw_id bytes
            raw_id=b64url_decode(data['rawId']),
            response=AuthenticatorAssertionResponse(
                client_data_json=b64url_decode(data['response']['clientDataJSON']),
                authenticator_data=b64url_decode(data['response']['authenticatorData']),
                signature=b64url_decode(data['response']['signature']),
                user_handle=(b64url_decode(data['response']['userHandle'])
                             if data['response'].get('userHandle') else None),
            ),
            type=data.get('type', 'public-key'),
        )
    except KeyError as e:
        return jsonify({'ok': False, 'error': f'Campo faltante: {e}'}), 400

    verification = verify_authentication_response(
        credential=cred_model,
        expected_challenge=b64url_decode(expected_chal_b64),
        expected_rp_id=_rp_id(),
        expected_origin=_origin(),
        credential_public_key=db_cred.public_key,
        credential_current_sign_count=db_cred.sign_count,
        require_user_verification=True,
    )

    if getattr(verification, 'new_sign_count', None) is not None:
        db_cred.sign_count = verification.new_sign_count
        db.session.commit()

    user = Usuario.query.get(db_cred.user_id)
    if not user:
        return jsonify({'ok': False, 'error': 'Usuario no encontrado'}), 400

    login_user(user)
    session.pop('webauthn_auth_challenge', None)
    session.pop('webauthn_auth_user_hint', None)

    if user.has_role('Administrador'):
        dest = url_for('admin.dashboard')
    elif user.has_role('Residente'):
        dest = url_for('resident.dashboard')
    elif user.has_role('Tecnico'):
        dest = url_for('admin.tecnico_dashboard')
    else:
        dest = url_for('auth.login')
    return jsonify({'ok': True, 'redirect': dest})



#boton de eliminar en cada registro de huella
# --- eliminar una credencial WebAuthn ---
# imports típicos
from flask import jsonify
from flask_login import login_required, current_user
from app import db
from app.models import WebAuthnCredential  # ajusta la ruta si cambia
# from app.extensions import csrf  # si usas CSRFProtect y quieres eximir

@auth_bp.route('/webauthn/credential/<int:cred_id>/delete', methods=['POST'])  # o ['DELETE'] si prefieres
@login_required
# @csrf.exempt  # <-- descomenta si tu cabecera X-CSRFToken no está siendo aceptada
def webauthn_credential_delete(cred_id):
    cred = WebAuthnCredential.query.get_or_404(cred_id)

    # Solo dueño o admin
    is_admin = getattr(current_user, "has_role", lambda r: False)("Administrador")
    if not (is_admin or cred.user_id == current_user.id_usuario):
        return jsonify({"ok": False, "error": "No autorizado"}), 403

    try:
        db.session.delete(cred)
        db.session.commit()
        return jsonify({"ok": True, "deleted_id": cred_id})
    except Exception as e:
        db.session.rollback()
        return jsonify({"ok": False, "error": str(e)}), 500
