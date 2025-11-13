# /edificio-login/app/resident/routes.py
import os
import json
import datetime as dt
from collections import defaultdict

from flask import (
    Blueprint, render_template, request, redirect, url_for, flash,
    jsonify, abort, current_app
)
from flask_login import current_user
from sqlalchemy import func

from ..extensions import db
from ..utils import (
    role_required, utcnow, get_checklist_for_area, save_upload_image, send_mail,
    sign_reserva_token, generate_qr_png_from_payload
)
from ..utils import refresh_votaciones_states
import base64
from ..models import (
    Residente, TicketIncidencia, Activo,
    AreaComun, Reserva, ControlEntrega,
    Usuario, Rol, UsuarioRol, Consumo, PagoPersonal
)

from ..models import Buzon, Votacion, VotacionPregunta, VotacionOpcion, Voto

# ========= Blueprint ÚNICO =========
from . import resident_bp  # blueprint residente
# resident_bp = Blueprint('resident', __name__, template_folder='templates')

# ========= Helpers genéricos =========

def _parse_time(s: str):
    try:
        return dt.datetime.strptime(s.strip(), '%H:%M').time()
    except Exception:
        return None

def _parse_date(s: str):
    try:
        return dt.datetime.strptime(s.strip(), '%Y-%m-%d').date()
    except Exception:
        return None

def _parse_horario(h: str):
    """Devuelve (ini: time, fin: time) si horario es 'HH:MM-HH:MM'."""
    if not h:
        return (None, None)
    try:
        a, b = [x.strip() for x in h.split('-', 1)]
        return (_parse_time(a), _parse_time(b))
    except Exception:
        return (None, None)


def _to_utc_iso(dtobj):
    """Return an ISO string in UTC with trailing Z for a datetime or None.
    If dtobj is a string, return as-is.
    """
    if not dtobj:
        return None
    try:
        # if already a string, assume it's an ISO-like value
        if isinstance(dtobj, str):
            return dtobj
        # if tz-naive, assume it's UTC
        if dtobj.tzinfo is None:
            return dtobj.replace(microsecond=0).isoformat() + 'Z'
        # if tz-aware, convert to UTC
        utc = dtobj.astimezone(dt.timezone.utc)
        return utc.replace(microsecond=0).isoformat().replace('+00:00', 'Z')
    except Exception:
        try:
            return str(dtobj)
        except Exception:
            return None

def _overlap(a1, a2, b1, b2) -> bool:
    """True si [a1,a2) solapa con [b1,b2)."""
    return (a1 < b2) and (b1 < a2)

def _abs_url(endpoint: str):
    """Construye URL absoluta usando url_root + url_for(endpoint)."""
    base = (request.url_root or '').rstrip('/')
    path = url_for(endpoint) if endpoint.startswith(('admin.', 'resident.', 'auth.')) else endpoint
    return f'{base}{path}'

def _admin_emails():
    """Correos de usuarios con rol 'Administrador'; si no hay, usa ADMIN_NOTIFY_EMAILS del .env."""
    admins = (Usuario.query
              .join(UsuarioRol, Usuario.id_usuario == UsuarioRol.id_usuario)
              .join(Rol, Rol.id_rol == UsuarioRol.id_rol)
              .filter(func.lower(Rol.nombre) == 'administrador')
              .all())
    emails = [u.correo for u in admins if getattr(u, 'correo', None)]
    if emails:
        return emails
    env_list = (os.getenv('ADMIN_NOTIFY_EMAILS','') or '').strip()
    if env_list:
        return [e.strip() for e in env_list.split(',') if e.strip()]
    return []

# ========= Dashboard =========

@resident_bp.route('/dashboard', methods=['GET'])
@role_required('Residente')
def dashboard():
    # Build a recent activity feed for the resident dashboard
    events = []
    try:
        from ..models import Anuncio, Buzon, TicketIncidencia, ChatMessage, Residente
        res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first()

        # Últimos anuncios (globales/dirigidos) — mostrar título y enlace a comunicados
        try:
            anuncios = Anuncio.query.order_by(Anuncio.publicado_en.desc()).limit(5).all()
            for a in anuncios:
                events.append({'type': 'Anuncio', 'title': getattr(a, 'titulo', 'Anuncio'), 'ts': getattr(a, 'publicado_en', None), 'url': url_for('resident.comunicados_anuncios')})
        except Exception:
            pass

        # Entradas de buzón del residente
        try:
            if res:
                buzon_rows = Buzon.query.filter_by(id_residente=res.id_residente).order_by(Buzon.creado_en.desc()).limit(5).all()
                for b in buzon_rows:
                    events.append({'type': 'Buzón', 'title': getattr(b, 'titulo', 'Queja'), 'ts': getattr(b, 'creado_en', None), 'url': url_for('resident.buzon_index')})
        except Exception:
            pass

        # Tickets del residente
        try:
            if res:
                tks = TicketIncidencia.query.filter_by(id_residente=res.id_residente).order_by(TicketIncidencia.creado_en.desc()).limit(5).all()
                for t in tks:
                    events.append({'type': 'Ticket', 'title': f"#{getattr(t,'id_ticket','')} {getattr(t,'titulo','')}", 'ts': getattr(t, 'creado_en', None), 'url': url_for('resident.tickets_index')})
        except Exception:
            pass

        # Mensajes de chat recientes (globales)
        try:
            chats = ChatMessage.query.order_by(ChatMessage.enviado_en.desc()).limit(5).all()
            for m in chats:
                uname = getattr(getattr(m, 'usuario', None), 'username', 'Anon')
                snippet = (getattr(m, 'mensaje', '') or '')[:80]
                events.append({'type': 'Chat', 'title': f"{uname}: {snippet}", 'ts': getattr(m, 'enviado_en', None), 'url': url_for('chat.index')})
        except Exception:
            pass

    except Exception:
        current_app.logger.exception('Error building recent events for resident dashboard')

    # Normalize timestamps to string and sort by newest
    for e in events:
        try:
            e['ts'] = e.get('ts').strftime('%Y-%m-%d %H:%M') if e.get('ts') else ''
        except Exception:
            e['ts'] = str(e.get('ts') or '')
    events = sorted(events, key=lambda x: x.get('ts') or '', reverse=True)

    # ==== Residente moroso: reunir residentes que tengan pagos marcados como 'moroso'
    morosos = []
    try:
        from ..models import PagoMantenimiento, PagoAlquiler
        from sqlalchemy.orm import joinedload
        moroso_map = {}

        rows = db.session.query(PagoMantenimiento.id_residente).filter(PagoMantenimiento.estado == 'moroso').distinct().all()
        for r in rows:
            rid = r[0]
            if rid not in moroso_map:
                moroso_map[rid] = {'mantenimiento': False, 'alquiler': False}
            moroso_map[rid]['mantenimiento'] = True

        rows = db.session.query(PagoAlquiler.id_residente).filter(PagoAlquiler.estado == 'moroso').distinct().all()
        for r in rows:
            rid = r[0]
            if rid not in moroso_map:
                moroso_map[rid] = {'mantenimiento': False, 'alquiler': False}
            moroso_map[rid]['alquiler'] = True

        if moroso_map:
            ids = list(moroso_map.keys())
            residents = Residente.query.options(joinedload(Residente.usuario)).filter(Residente.id_residente.in_(ids)).all()
            # attach flags for template
            for rr in residents:
                flags = moroso_map.get(rr.id_residente, {})
                setattr(rr, 'moroso_mantenimiento', bool(flags.get('mantenimiento')))
                setattr(rr, 'moroso_alquiler', bool(flags.get('alquiler')))
            morosos = residents
    except Exception:
        current_app.logger.exception('Error cargando residentes morosos')

    return render_template('resident/dashboard.html', recent_events=events, morosos=morosos)


# ========== Comunicados (Residente) ==========
@resident_bp.route('/comunicados', methods=['GET'])
@role_required('Residente')
def comunicados_index():
    return render_template('resident/comunicados/index.html')


@resident_bp.route('/comunicados/anuncios', methods=['GET'])
@role_required('Residente')
def comunicados_anuncios():
    """Lista de anuncios visibles para el residente según su rol (o globales)."""
    # import local para evitar ciclos
    from ..models import Anuncio, UsuarioRol, Rol

    # obtener roles del usuario actual
    try:
        user_roles = (Rol.query
                      .join(UsuarioRol, UsuarioRol.id_rol == Rol.id_rol)
                      .filter(UsuarioRol.id_usuario == current_user.id_usuario)
                      .all())
        role_names = { (r.nombre or '').strip().lower() for r in user_roles }
    except Exception:
        role_names = set()

    anuncios = Anuncio.query.order_by(Anuncio.publicado_en.desc()).all()

    # cargar tickets vinculados (si los hay) para mostrar detalle
    ticket_map = {}
    try:
        ticket_ids = [a.id_ticket for a in anuncios if getattr(a, 'id_ticket', None)]
        if ticket_ids:
            from ..models import TicketIncidencia
            tickets = TicketIncidencia.query.filter(TicketIncidencia.id_ticket.in_(ticket_ids)).all()
            ticket_map = {tt.id_ticket: tt for tt in tickets}
    except Exception:
        current_app.logger.exception('Error cargando tickets para anuncios (resident)')

    # Filtrar: incluir si dirigido_a es NULL/empty (para todos) o si hay intersección
    visibles = []
    for a in anuncios:
        if not (a.dirigido_a and str(a.dirigido_a).strip()):
            visibles.append(a)
            continue
        try:
            parts = [p.strip().lower() for p in (a.dirigido_a or '').split(',') if p.strip()]
            # si alguno de los partes coincide con un rol del usuario, incluir
            if set(parts) & role_names:
                visibles.append(a)
                continue
            # soporte para anuncios dirigidos a un usuario: 'user:<id>' o 'usuario:<id>'
            try:
                uid = getattr(current_user, 'id_usuario', None)
                if uid is not None:
                    for p in parts:
                        if p.startswith('user:') or p.startswith('usuario:'):
                            try:
                                pid = int(p.split(':', 1)[1])
                                if pid == uid:
                                    visibles.append(a)
                                    break
                            except Exception:
                                continue
            except Exception:
                pass
        except Exception:
            # si algo falla, no incluirlo
            continue

    return render_template('resident/comunicados/anuncios.html', anuncios=visibles, ticket_map=ticket_map)


# ========== Votaciones (Residente) ==========
@resident_bp.route('/votaciones', methods=['GET'])
@role_required('Residente')
def votaciones_index():
    # listar votaciones activas (estado abierta y dentro de fechas si aplican)
    # La BD guarda timestamps en UTC-4 (wall-clock local). Para comparar correctamente
    # convertimos 'now' al mismo offset. Usamos la configuración CONSUMPTION_TZ_OFFSET_HOURS si existe.
    # refrescar estados según fechas antes de listar (si corresponde)
    try:
        refresh_votaciones_states()
    except Exception:
        pass
    try:
        tz_offset_hours = int(current_app.config.get('CONSUMPTION_TZ_OFFSET_HOURS', os.getenv('CONSUMPTION_TZ_OFFSET_HOURS', '-4')))
    except Exception:
        tz_offset_hours = -4
    now = dt.datetime.utcnow() + dt.timedelta(hours=tz_offset_hours)
    q = Votacion.query.filter(Votacion.estado == 'abierta')
    q = q.filter((Votacion.fecha_inicio.is_(None)) | (Votacion.fecha_inicio <= now))
    q = q.filter((Votacion.fecha_fin.is_(None)) | (Votacion.fecha_fin >= now))
    votaciones = q.order_by(Votacion.id_votacion.desc()).all()
    return render_template('resident/votaciones/index.html', votaciones=votaciones)


@resident_bp.route('/votaciones/<int:id_votacion>', methods=['GET','POST'])
@role_required('Residente')
def votaciones_view(id_votacion):
    try:
        refresh_votaciones_states()
    except Exception:
        pass
    v = Votacion.query.get_or_404(id_votacion)
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first()
    if request.method == 'POST':
        # guardar votos por cada pregunta: esperamos campo pregunta_{id_pregunta}
        try:
            # Debe existir un Residente vinculado para guardar id_residente no nulo
            if not res:
                flash('Tu cuenta no está vinculada a un Residente. No se puede registrar el voto.', 'danger')
                return redirect(url_for('resident.votaciones_view', id_votacion=id_votacion))

            for p in v.preguntas:
                field = f'pregunta_{p.id_pregunta}'
                opt_id_raw = request.form.get(field, None)
                if not opt_id_raw:
                    continue
                try:
                    opt_id = int(opt_id_raw)
                except Exception:
                    flash(f'Opción inválida para la pregunta {p.id_pregunta}.', 'danger')
                    return redirect(url_for('resident.votaciones_view', id_votacion=id_votacion))

                # evitar doble voto: si existe voto por esta pregunta y residente, actualizar
                existing = Voto.query.filter_by(id_residente=res.id_residente, id_pregunta=p.id_pregunta).first()
                if existing:
                    existing.id_opcion = opt_id
                    existing.emitido_en = db.func.current_timestamp()
                else:
                    nv = Voto(id_votacion=v.id_votacion, id_residente=res.id_residente, id_pregunta=p.id_pregunta, id_opcion=opt_id)
                    db.session.add(nv)
            db.session.commit()
            # Enviar correo de confirmación al residente
            try:
                if res and res.usuario and getattr(res.usuario, 'correo', None):
                    to = res.usuario.correo
                    asunto = f'Confirmación de voto: {v.titulo}'
                    cuerpo = f"""
                        <p>Hola {res.usuario.username},</p>
                        <p>Hemos registrado tu(s) voto(s) en la votación <b>{v.titulo}</b>.</p>
                        <p>Gracias por participar.</p>
                    """
                    try:
                        send_mail(subject=asunto, recipients=[to], html=cuerpo)
                    except Exception:
                        current_app.logger.exception('Error enviando confirmación de voto')
            except Exception:
                current_app.logger.exception('Error procesando confirmación por correo')

            flash('Votos registrados. Gracias.', 'success')
            return redirect(url_for('resident.votaciones_index'))
        except Exception as e:
            db.session.rollback()
            current_app.logger.exception('Error guardando votos: %s', e)
            flash(f'No se pudieron guardar tus votos: {e}', 'danger')
            return redirect(url_for('resident.votaciones_view', id_votacion=id_votacion))

    # GET → mostrar formulario
    # además, cargar votos previos del residente para marcar opciones
    votos_prev = {}
    res_id = None
    try:
        if res:
            res_id = res.id_residente
            rows = Voto.query.filter_by(id_residente=res_id, id_votacion=v.id_votacion).all()
            for r in rows:
                votos_prev[r.id_pregunta] = r.id_opcion
    except Exception:
        votos_prev = {}

    return render_template('resident/votaciones/view.html', votacion=v, votos_prev=votos_prev)

# ========= Tickets de incidencia (Residente) =========

@resident_bp.route('/tickets', methods=['GET'])
@role_required('Residente')
def tickets_index():
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first()
    if not res:
        flash('Tu cuenta no está vinculada a un Residente.', 'danger')
        return redirect(url_for('resident.dashboard'))

    tickets = (TicketIncidencia.query
               .filter_by(id_residente=res.id_residente)
               .order_by(TicketIncidencia.id_ticket.desc())
               .all())
    return render_template('resident/tickets/index.html', tickets=tickets)

@resident_bp.route('/tickets/new', methods=['GET','POST'])
@role_required('Residente')
def tickets_new():
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first()
    if not res:
        flash('Tu cuenta no está vinculada a un Residente.', 'danger')
        return redirect(url_for('resident.dashboard'))

    activos = Activo.query.order_by(Activo.nombre.asc()).all()
    PRIORITY_CHOICES = {'baja', 'media', 'alta', 'critica'}

    if request.method == 'POST':
        id_activo   = request.form.get('id_activo', type=int)
        titulo      = (request.form.get('titulo') or '').strip()
        descripcion = (request.form.get('descripcion') or '').strip()
        prioridad_in = (request.form.get('prioridad','media') or 'media').strip().lower()

        if not id_activo or not titulo or not descripcion:
            flash('Completa activo, título y descripción.', 'danger')
            return render_template('resident/tickets/new.html', activos=activos)

        if prioridad_in not in PRIORITY_CHOICES:
            flash('Prioridad inválida. Usa: baja, media, alta o crítica.', 'danger')
            return render_template('resident/tickets/new.html', activos=activos)

        prioridad = {
            'baja': 'Baja', 'media': 'Media', 'alta': 'Alta', 'critica': 'Critica'
        }[prioridad_in]

        activo = Activo.query.get(id_activo)
        if not activo:
            flash('El activo seleccionado no existe.', 'danger')
            return render_template('resident/tickets/new.html', activos=activos)

        # Procesar fotos
        fotos_paths = []
        files = request.files.getlist('fotos')
        for f in files[:4]:
            p = save_upload_image(f, subdir='tickets')
            if p: fotos_paths.append(p)

        t = TicketIncidencia(
            id_residente = res.id_residente,
            id_admin     = None,
            id_activo    = id_activo,
            titulo       = titulo,
            descripcion  = descripcion,
            prioridad    = prioridad,
            estado       = 'Abierto',
            creado_en    = utcnow(),
            asignado_a   = None,
            # Añade campo fotos si existe en el modelo
            fotos        = json.dumps(fotos_paths, ensure_ascii=False) if fotos_paths else None
        )
        db.session.add(t)
        db.session.commit()
        flash(f'Ticket #{t.id_ticket} creado con prioridad "{prioridad}".', 'success')
        return redirect(url_for('resident.tickets_index'))

    return render_template('resident/tickets/new.html', activos=activos)

# ========= Reservas (Residente) =========
from sqlalchemy.orm import joinedload
import datetime as dt
from ..models import Residente, Reserva, ControlEntrega, AreaComun

# app/resident/routes.py
from sqlalchemy.orm import joinedload
import datetime as dt
from collections import defaultdict

@resident_bp.route('/reservas', methods=['GET'])
@role_required('Residente')
def reservas_index():
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first_or_404()

    reservas = (Reserva.query
                .options(joinedload(Reserva.area))
                .filter_by(id_residente=res.id_residente)
                .order_by(Reserva.id_reserva.desc())  # <-- antes: fecha/hora
                .all())

    # Map de controles por reserva
    ids = [r.id_reserva for r in reservas]
    controles = (ControlEntrega.query
                 .filter(ControlEntrega.id_reserva.in_(ids))
                 .all()) if ids else []
    controls_map = defaultdict(dict)
    for c in controles:
        controls_map[c.id_reserva][c.tipo] = c  # 'check_in' / 'check_out'

    # Map "¿se puede cancelar?" por reserva (regla: futura y estado pendiente/confirmada)
    now = dt.datetime.now()
    can_cancel_map = {}
    for r in reservas:
        est = (r.estado or '').lower()
        es_futuro = (r.fecha > now.date()) or (r.fecha == now.date() and r.hora_inicio > now.time())
        can_cancel_map[r.id_reserva] = bool(es_futuro and est in ('pendiente', 'confirmada'))

    return render_template(
        'resident/reservas/index.html',
        reservas=reservas,
        controls_map=controls_map,
        can_cancel_map=can_cancel_map
    )

@resident_bp.route('/reservas/new', methods=['GET','POST'])
@role_required('Residente')
def reservas_new():
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first()
    if not res:
        flash('Tu cuenta no está vinculada a un Residente.', 'danger')
        return redirect(url_for('resident.dashboard'))

    areas = (AreaComun.query
             .filter(AreaComun.estado == 'disponible')
             .order_by(AreaComun.nombre.asc())
             .all())

    if request.method == 'POST':
        area_id   = request.form.get('id_area', type=int)
        fecha_str = (request.form.get('fecha') or '').strip()
        hi_str    = (request.form.get('hora_inicio') or '').strip()
        hf_str    = (request.form.get('hora_fin') or '').strip()

        if not area_id or not fecha_str or not hi_str or not hf_str:
            flash('Completa área, fecha, hora inicio y hora fin.', 'danger')
            return render_template('resident/reservas/new.html', areas=areas)

        area = AreaComun.query.get(area_id)
        if not area or area.estado != 'disponible':
            flash('El área seleccionada no está disponible.', 'danger')
            return render_template('resident/reservas/new.html', areas=areas)

        fecha = _parse_date(fecha_str)
        hi    = _parse_time(hi_str)
        hf    = _parse_time(hf_str)
        if not fecha or not hi or not hf or not (hi < hf):
            flash('Fecha u horas inválidas. Asegúrate de usar HH:MM y que inicio < fin.', 'danger')
            return render_template('resident/reservas/new.html', areas=areas)

        h_ini, h_fin = _parse_horario(area.horario or '')
        if h_ini and h_fin:
            if not (h_ini <= hi < hf <= h_fin):
                flash(f'Esta área solo admite reservas dentro de {h_ini.strftime("%H:%M")}-{h_fin.strftime("%H:%M")}.', 'warning')
                return render_template('resident/reservas/new.html', areas=areas)

        existentes = (Reserva.query
                      .filter_by(id_area=area_id, fecha=fecha)
                      .filter(Reserva.estado.in_(['pendiente','confirmada','usada']))
                      .all())

        if any(_overlap(hi, hf, r.hora_inicio, r.hora_fin) for r in existentes):
            flash('Ese horario se solapa con una reserva existente.', 'danger')
            return render_template('resident/reservas/new.html',
                                   areas=areas, fecha_pref=fecha_str, area_sel=area_id)

        r = Reserva(
            id_area=area_id,
            id_residente=res.id_residente,
            fecha=fecha,
            hora_inicio=hi,
            hora_fin=hf,
            estado='pendiente'
        )
        db.session.add(r)
        db.session.commit()

        # Notificar admins (no detiene flujo si falla)
        try:
            admins = _admin_emails()
            if admins:
                link_admin = _abs_url('admin.reservas_index')
                subject = f'Nueva reserva #{r.id_reserva} — {area.nombre} ({fecha} {hi.strftime("%H:%M")}-{hf.strftime("%H:%M")})'
                html = f"""
                    <p>Se registró una <b>nueva reserva</b>:</p>
                    <ul>
                        <li><b>ID:</b> {r.id_reserva}</li>
                        <li><b>Área:</b> {area.nombre}</li>
                        <li><b>Fecha:</b> {fecha}</li>
                        <li><b>Horario:</b> {hi.strftime("%H:%M")}–{hf.strftime("%H:%M")}</li>
                        <li><b>Estado:</b> Pendiente</li>
                    </ul>
                    <p>Gestionar en: <a href="{link_admin}">{link_admin}</a></p>
                """
                send_mail(subject=subject, recipients=admins, html=html)
        except Exception:
            pass

        # Generar QR de pago para que el residente lo use (payload firmado)
        try:
            token = sign_reserva_token(r.id_reserva)
            payload = {
                't': token,
                'type': 'reserva',
                'rid': int(r.id_reserva),
                'monto': float(area.costo) if getattr(area, 'costo', None) is not None else 0.0
            }
            qr_bytes = generate_qr_png_from_payload(payload)
            qr_b64 = base64.b64encode(qr_bytes).decode('ascii')
        except Exception:
            qr_b64 = None

        # Renderizar página de confirmación/pago para el residente
        return render_template('resident/reservas/confirm_payment.html', reserva=r, area=area, qr_b64=qr_b64)

    # Mapa costo por área para uso en cliente (JS)
    costs_map = { str(a.id_area): float(a.costo) if getattr(a, 'costo', None) is not None else 0.0 for a in areas }
    return render_template('resident/reservas/new.html', areas=areas, costs_map=costs_map)

@resident_bp.route('/reservas/<int:reserva_id>/cancel', methods=['POST'])
@role_required('Residente')
def reservas_cancel(reserva_id):
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first()
    if not res:
        flash('Tu cuenta no está vinculada a un Residente.', 'danger')
        return redirect(url_for('resident.reservas_index'))

    r = Reserva.query.filter_by(id_reserva=reserva_id, id_residente=res.id_residente).first()
    if not r:
        flash('Reserva no encontrada.', 'danger')
        return redirect(url_for('resident.reservas_index'))

    ahora = dt.datetime.now()
    hoy   = ahora.date()
    hora  = ahora.time()

    if (r.estado or '').lower() in ('cancelada', 'usada'):
        flash('Esta reserva ya no puede cancelarse.', 'warning')
        return redirect(url_for('resident.reservas_index'))

    if (r.fecha < hoy) or (r.fecha == hoy and r.hora_inicio <= hora):
        flash('No puedes cancelar una reserva ya iniciada o pasada.', 'warning')
        return redirect(url_for('resident.reservas_index'))

    try:
        r.estado = 'cancelada'
        db.session.commit()
        flash(f'Reserva #{r.id_reserva} cancelada.', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'No se pudo cancelar: {e}', 'danger')

    return redirect(url_for('resident.reservas_index'))


@resident_bp.route('/reservas/<int:reserva_id>/pagar', methods=['POST'])
@role_required('Residente')
def reservas_pagar(reserva_id):
    """Marca una reserva como pagada creando un PagoPersonal y actualizando el estado de la reserva."""
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first()
    if not res:
        flash('Tu cuenta no está vinculada a un Residente.', 'danger')
        return redirect(url_for('resident.reservas_index'))

    r = Reserva.query.filter_by(id_reserva=reserva_id, id_residente=res.id_residente).first()
    if not r:
        flash('Reserva no encontrada.', 'danger')
        return redirect(url_for('resident.reservas_index'))

    if (r.estado or '').lower() in ('cancelada','usada'):
        flash('No se puede pagar esta reserva en su estado actual.', 'warning')
        return redirect(url_for('resident.reservas_index'))

    area = AreaComun.query.get(r.id_area)
    monto = float(area.costo) if getattr(area, 'costo', None) is not None else 0.0


    try:
        pago = PagoPersonal(
            id_usuario=current_user.id_usuario,
            monto_personal=monto,
            fecha_inicial=None,
            fecha_final=None,
            concepto=f'Pago reserva #{r.id_reserva} — {area.nombre}',
            especialidad='Reserva de área',
            estado='pagado',
            enviado_en=dt.datetime.utcnow(),
            pagado_en=dt.datetime.utcnow(),
        )
        db.session.add(pago)
        # No cambiamos el estado de la reserva aquí: el admin debe verificar el pago
        db.session.commit()
        flash('Pago reportado. El administrador verificará y confirmará la reserva.', 'success')
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception('Error registrando pago de reserva: %s', e)
        flash('No se pudo registrar el pago. Intenta de nuevo o contacta al administrador.', 'danger')

    return redirect(url_for('resident.reservas_index'))

@resident_bp.route('/reservas/api/disponibilidad', methods=['GET'])
@role_required('Residente')
def reservas_disponibilidad():
    area_id   = request.args.get('area_id', type=int)
    fecha_str = (request.args.get('fecha') or '').strip()
    fecha     = _parse_date(fecha_str)
    if not area_id or not fecha:
        return jsonify({'ok': False, 'error': 'Parámetros inválidos'}), 400

    area = AreaComun.query.get(area_id)
    if not area:
        return jsonify({'ok': False, 'error': 'Área no existe'}), 404

    reservas = (Reserva.query
                .filter_by(id_area=area_id, fecha=fecha)
                .filter(Reserva.estado.in_(['pendiente','confirmada','usada']))
                .order_by(Reserva.hora_inicio.asc())
                .all())
    data = [{
        'id': r.id_reserva,
        'inicio': r.hora_inicio.strftime('%H:%M'),
        'fin': r.hora_fin.strftime('%H:%M'),
        'estado': r.estado
    } for r in reservas]

    h_ini, h_fin = _parse_horario(area.horario or '')
    horario = {
        'ini': h_ini.strftime('%H:%M') if h_ini else None,
        'fin': h_fin.strftime('%H:%M') if h_fin else None
    }
    return jsonify({'ok': True, 'reservas': data, 'horario': horario})

# ========= Check-in / Check-out con checklist y fotos =========

CHECKIN_OPEN_MINUTES_BEFORE  = 15
CHECKIN_OPEN_MINUTES_AFTER   = 15
CHECKOUT_OPEN_MINUTES_BEFORE = 15
CHECKOUT_OPEN_MINUTES_AFTER  = 30

def _now():
    return dt.datetime.now()

def _can_check_in(r: Reserva) -> bool:
    now = _now()
    start = dt.datetime.combine(r.fecha, r.hora_inicio)
    delta = (now - start).total_seconds() / 60.0
    return (-CHECKIN_OPEN_MINUTES_BEFORE) <= delta <= (CHECKIN_OPEN_MINUTES_AFTER)

def _can_check_out(r: Reserva) -> bool:
    now = _now()
    end = dt.datetime.combine(r.fecha, r.hora_fin)
    delta = (now - end).total_seconds() / 60.0
    return (-CHECKOUT_OPEN_MINUTES_BEFORE) <= delta <= (CHECKOUT_OPEN_MINUTES_AFTER)

@resident_bp.route('/reservas/<int:reserva_id>/checkin', methods=['GET','POST'])
@role_required('Residente')
def reservas_checkin(reserva_id):
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first()
    if not res:
        flash('Tu cuenta no está vinculada a un Residente.', 'danger')
        return redirect(url_for('resident.reservas_index'))

    r = (Reserva.query
         .filter_by(id_reserva=reserva_id, id_residente=res.id_residente)
         .join(AreaComun, AreaComun.id_area == Reserva.id_area)
         .with_entities(Reserva, AreaComun)
         .first())
    if not r:
        flash('Reserva no encontrada.', 'danger')
        return redirect(url_for('resident.reservas_index'))

    reserva, area = r[0], r[1]

    if request.method == 'POST':
        if not _can_check_in(reserva):
            flash('Fuera de la ventana de check-in.', 'warning')
            return redirect(url_for('resident.reservas_index'))

        # Checklist: items vienen en paralelo (labels y checkboxes ok_0, ok_1, ...)
        labels = request.form.getlist('item_label')
        items  = []
        for idx, label in enumerate(labels):
            ok = request.form.get(f'ok_{idx}') == 'on'
            items.append({'label': label, 'ok': bool(ok)})

        comentarios = (request.form.get('comentarios') or '').strip()
        firma       = (request.form.get('firma_nombre') or '').strip()

        # Fotos múltiples
        fotos_paths = []
        files = request.files.getlist('fotos')
        for f in files[:4]:
            p = save_upload_image(f, subdir='controles')
            if p: fotos_paths.append(p)

        ce = ControlEntrega(
            id_reserva   = reserva.id_reserva,
            tipo         = 'check_in',
            checklist    = json.dumps({'items': items}, ensure_ascii=False),
            comentarios  = comentarios or None,
            fotos        = json.dumps(fotos_paths, ensure_ascii=False),
            firma_nombre = (firma or None),
            created_by   = current_user.id_usuario
        )
        db.session.add(ce)
        db.session.commit()
        flash('Check-in registrado. ¡Gracias!', 'success')
        return redirect(url_for('resident.reservas_index'))

    if not _can_check_in(reserva):
        flash('Aún no está disponible el check-in para esta reserva.', 'info')

    checklist = get_checklist_for_area(area.tipo)
    return render_template('resident/control/form.html',
                           reserva=reserva, area=area, tipo='check_in',
                           checklist=checklist)

@resident_bp.route('/reservas/<int:reserva_id>/checkout', methods=['GET','POST'])
@role_required('Residente')
def reservas_checkout(reserva_id):
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first()
    if not res:
        flash('Tu cuenta no está vinculada a un Residente.', 'danger')
        return redirect(url_for('resident.reservas_index'))

    r = (Reserva.query
         .filter_by(id_reserva=reserva_id, id_residente=res.id_residente)
         .join(AreaComun, AreaComun.id_area == Reserva.id_area)
         .with_entities(Reserva, AreaComun)
         .first())
    if not r:
        flash('Reserva no encontrada.', 'danger')
        return redirect(url_for('resident.reservas_index'))

    reserva, area = r[0], r[1]

    if request.method == 'POST':
        if not _can_check_out(reserva):
            flash('Fuera de la ventana de check-out.', 'warning')
            return redirect(url_for('resident.reservas_index'))

        labels = request.form.getlist('item_label')
        items  = []
        for idx, label in enumerate(labels):
            ok = request.form.get(f'ok_{idx}') == 'on'
            items.append({'label': label, 'ok': bool(ok)})

        comentarios = (request.form.get('comentarios') or '').strip()
        firma       = (request.form.get('firma_nombre') or '').strip()

        fotos_paths = []
        files = request.files.getlist('fotos')
        for f in files[:4]:
            p = save_upload_image(f, subdir='controles')
            if p: fotos_paths.append(p)

        ce = ControlEntrega(
            id_reserva   = reserva.id_reserva,
            tipo         = 'check_out',
            checklist    = json.dumps({'items': items}, ensure_ascii=False),
            comentarios  = comentarios or None,
            fotos        = json.dumps(fotos_paths, ensure_ascii=False),
            firma_nombre = (firma or None),
            created_by   = current_user.id_usuario
        )
        db.session.add(ce)
        db.session.commit()
        flash('Check-out registrado. ¡Gracias!', 'success')
        return redirect(url_for('resident.reservas_index'))

    if not _can_check_out(reserva):
        flash('Aún no está disponible el check-out para esta reserva.', 'info')

    checklist = get_checklist_for_area(area.tipo)
    return render_template('resident/control/form.html',
                           reserva=reserva, area=area, tipo='check_out',
                           checklist=checklist)

# ========= Ver registro (read-only para residente) =========

# --- Ver un control (solo dueño de la reserva) ---
# app/resident/routes.py  (en la vista control_show)
@resident_bp.route('/reservas/control/<int:control_id>', methods=['GET'])
@role_required('Residente')
def control_show(control_id):
    import json
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first_or_404()

    control = (ControlEntrega.query
               .join(Reserva, ControlEntrega.id_reserva == Reserva.id_reserva)
               .filter(ControlEntrega.id_control == control_id,
                       Reserva.id_residente == res.id_residente)
               .first_or_404())

    # Carga fotos (lista) desde JSON y normaliza a rutas relativas a /static
    try:
        raw = json.loads(control.fotos or '[]')
    except Exception:
        raw = []

    fotos = []
    for p in raw:
        if not p:
            continue
        p = str(p).replace('\\', '/')        # backslashes → slashes
        if p.startswith('static/'):          # si alguien guardó 'static/...'
            p = p[len('static/'):]
        if p.startswith('/'):                # quitar slash inicial si lo hay
            p = p[1:]
        fotos.append(p)

    # resto igual...
    try:
        chk = json.loads(control.checklist or '{}')
        items = chk.get('items', [])
    except Exception:
        items = []

    reserva = Reserva.query.get(control.id_reserva)
    area = reserva.area if reserva else None

    return render_template('resident/reservas/control_show.html',
                           control=control, reserva=reserva, area=area,
                           items=items, fotos=fotos)


# =====================
# Gestión de recursos y consumo (Residente)
# =====================


@resident_bp.route('/consumo', methods=['GET'])
@role_required('Residente')
def consumo_index():
    """Página principal del módulo de consumo para el residente."""
    # obtenemos el departamento del residente
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first_or_404()
    departamento = res.id_departamento
    return render_template('resident/consumo/index.html', departamento_id=departamento)


# ========= Buzón (Residente) =========
@resident_bp.route('/buzon', methods=['GET'])
@role_required('Residente')
def buzon_index():
    # listar quejas del residente
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first()
    if not res:
        flash('Tu cuenta no está vinculada a un Residente.', 'danger')
        return redirect(url_for('resident.dashboard'))
    entries = (Buzon.query.filter_by(id_residente=res.id_residente).order_by(Buzon.creado_en.desc()).all())
    return render_template('resident/buzon/index.html', entries=entries)


@resident_bp.route('/buzon/new', methods=['GET','POST'])
@role_required('Residente')
def buzon_new():
    roles = Rol.query.order_by(Rol.nombre.asc()).all()
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first()
    if request.method == 'POST':
        titulo = (request.form.get('titulo') or '').strip()
        contenido = (request.form.get('contenido') or '').strip()
        dirigido_rol = request.form.get('dirigido_rol', type=int)
        if not titulo:
            flash('El título es requerido.', 'danger')
            return render_template('resident/buzon/new.html', roles=roles)
        b = Buzon(id_residente=(res.id_residente if res else None), id_usuario=current_user.id_usuario, titulo=titulo, contenido=contenido, dirigido_rol=dirigido_rol)
        try:
            from ..extensions import db
            db.session.add(b)
            db.session.commit()
            flash('Queja enviada al buzón.', 'success')
            # enviar notificación al rol seleccionado
            try:
                if dirigido_rol:
                    users_q = (Usuario.query
                               .join(UsuarioRol, UsuarioRol.id_usuario == Usuario.id_usuario)
                               .filter(UsuarioRol.id_rol == dirigido_rol))
                    usuarios = users_q.distinct(Usuario.id_usuario).all()
                    recipients = [u.correo for u in usuarios if getattr(u, 'correo', None)]
                    recipients = list(dict.fromkeys(recipients))
                    if recipients:
                        asunto = f'[Buzón] Nueva queja: {b.titulo}'
                        cuerpo = f"""
                            <p>Se creó una nueva queja en el buzón:</p>
                            <p><b>{b.titulo}</b></p>
                            <div>{b.contenido}</div>
                        """
                        try:
                            ok, reason = send_mail(subject=asunto, recipients=recipients, html=cuerpo)
                            if not ok:
                                current_app.logger.warning('No se pudo enviar correo de buzón: %s', reason)
                        except Exception:
                            current_app.logger.exception('Error enviando correo de buzón')
            except Exception:
                current_app.logger.exception('Error procesando notificación del buzón')
            return redirect(url_for('resident.buzon_index'))
        except Exception:
            db.session.rollback()
            current_app.logger.exception('Error guardando entrada buzón')
            flash('Error al enviar la queja.', 'danger')
            return render_template('resident/buzon/new.html', roles=roles)
    return render_template('resident/buzon/new.html', roles=roles)


@resident_bp.route('/consumo/api/current', methods=['GET'])
@role_required('Residente')
def consumo_api_current():
    """Devuelve lecturas simuladas (en tiempo real) para el departamento del residente.

    Responde JSON con lista de lecturas por tipo: agua, luz, gas.
    """
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first_or_404()
    dep_id = res.id_departamento
    # Intentar leer lecturas reales desde la BD
    try:
        # Por compatibilidad: por defecto mostramos todos los registros que ya existen en la BD.
        # Solo si la variable de entorno CONSUMPTION_IGNORE_PAST_RECORDS=1 se aplicará el filtro
        # CONSUMPTION_STARTED_AT (es decir: ignorar registros previos al inicio del scheduler).
        ignore_past = os.getenv('CONSUMPTION_IGNORE_PAST_RECORDS', '0') == '1'
        started_at = getattr(current_app, 'config', {}).get('CONSUMPTION_STARTED_AT') or current_app.config.get('CONSUMPTION_STARTED_AT')
        base_q = Consumo.query.filter_by(id_departamento=dep_id)
        if ignore_past and started_at:
            base_q = base_q.filter(Consumo.medido_en >= started_at)

        # current: suma del mes actual (alineada a CONSUMPTION_TZ_OFFSET_HOURS)
        try:
            tz_offset_hours = int(current_app.config.get('CONSUMPTION_TZ_OFFSET_HOURS', os.getenv('CONSUMPTION_TZ_OFFSET_HOURS', '-4')))
        except Exception:
            tz_offset_hours = -4

        # calcular inicio del mes local y convertir a UTC para filtrar la BD
        now_utc = dt.datetime.utcnow()
        now_local = now_utc + dt.timedelta(hours=tz_offset_hours)
        start_month_local = dt.datetime(now_local.year, now_local.month, 1)
        start_month_utc = start_month_local - dt.timedelta(hours=tz_offset_hours)

        subs = db.session.query(
            Consumo.tipo,
            func.sum(Consumo.lectura).label('sum'),
            func.max(Consumo.unidad).label('unidad')
        ).filter(Consumo.id_departamento == dep_id)
        # aplicar filtro por inicio de mes
        subs = subs.filter(Consumo.medido_en >= start_month_utc)
        # si además queremos ignorar registros anteriores al started_at, respetarlo (pero started_at podría ser anterior al mes)
        if ignore_past and started_at:
            subs = subs.filter(Consumo.medido_en >= started_at)
        subs = subs.group_by(Consumo.tipo).all()

        current = []
        for r in subs:
            tipo_key = (r.tipo or '').lower()
            item = {
                'tipo': tipo_key,
                'lectura': float(r.sum or 0),
                'unidad': (r.unidad or ''),
                'instant': None,
                    'medido_en': None,
            }
            # intentar añadir el último valor generado en memoria (no agregado)
            try:
                from app.services.consumption_impl import LAST_INSTANT
                key = (dep_id, tipo_key)
                inst = LAST_INSTANT.get(key)
                if inst:
                    # mantener 2 decimales
                    item['instant'] = float(round(float(inst.get('valor', 0.0)), 2))
                    try:
                        item['medido_en'] = inst.get('medido_en').isoformat()
                        # ensure we return UTC ISO
                        item['medido_en'] = _to_utc_iso(inst.get('medido_en'))
                    except Exception:
                        item['medido_en'] = None
            except Exception:
                pass
            current.append(item)

        # history: últimos 10 timestamps distintos (cada timestamp corresponde a una persistencia)
        times_q = db.session.query(Consumo.medido_en).filter(Consumo.id_departamento == dep_id)
        if ignore_past and started_at:
            times_q = times_q.filter(Consumo.medido_en >= started_at)

        # times already ordered desc (most recent first) by the query; keep that order
        times = [t.medido_en for t in times_q.distinct().order_by(Consumo.medido_en.desc()).limit(10).all()]

        history = []
        for t in times:
            group = {'hora': _to_utc_iso(t), 'agua': None, 'luz': None, 'gas': None}
            rows = base_q.filter(Consumo.medido_en == t).all()
            for r in rows:
                key = (r.tipo or '').lower()
                group[key] = float(r.lectura)
            history.append(group)

        return jsonify({'ok': True, 'departamento': dep_id, 'current': current, 'history': history})
    except Exception:
        # Fallback a simulación si hay cualquier error de BD
        rows = []

    # Si no hay datos reales, fallback a simulación (mismo comportamiento anterior)
    import random, datetime
    ahora = datetime.datetime.utcnow()

    # mk: genera un valor cercano a base aplicando una variación porcentual
    def mk(tipo, unidad, base, pct=0.1):
        val = round(base * (1 + random.uniform(-pct, pct)), 3)
        return {
            'tipo': tipo,
            'lectura': val,
            'unidad': unidad,
            'medido_en': ahora.isoformat() + 'Z',
            'instant': float(round(val, 2))
        }

    datos = [
        mk('agua', 'm3', 12.345, 0.05),
        mk('luz', 'kWh', 45.67, 0.1),
        mk('gas', 'm3', 3.21, 0.08),
    ]

    # También incluimos un historial corto simulado
    history = []
    # build simulated history with most recent first
    for i in range(0, 7):
        ts = (ahora - datetime.timedelta(hours=i)).isoformat() + 'Z'
        history.append({
            'hora': ts,
            'agua': round(12.0 + random.uniform(-0.5, 0.5), 3),
            'luz': round(44.0 + random.uniform(-2.0, 2.0), 3),
            'gas': round(3.0 + random.uniform(-0.3, 0.3), 3),
        })

    return jsonify({'ok': True, 'departamento': dep_id, 'current': datos, 'history': history})



@resident_bp.route('/consumo/api/series', methods=['GET'])
@role_required('Residente')
def consumo_api_series():
    """Devuelve series temporales para charting.

    Parámetros GET:
      - source: 'generated' (valores de LAST_INSTANT_HISTORY) o 'registered' (valores persistidos en BD). Default: 'generated'
      - range: 'day','week','month','3months','6months','year'. Default: 'day'
    """
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first_or_404()
    dep_id = res.id_departamento

    source = (request.args.get('source') or 'generated').lower()
    rng = (request.args.get('range') or 'day').lower()
    bucket = (request.args.get('bucket') or '1h').lower()

    # Map bucket string to seconds
    bucket_map = {
        '1m': 1 * 60,
        '3m': 3 * 60,
        '5m': 5 * 60,
        '15m': 15 * 60,
        '1h': 60 * 60,
        '1d': 24 * 60 * 60,
        '1w': 7 * 24 * 60 * 60,
        # special logical bucket for 1 calendar month; handled specially below
        '1mes': None,
    }
    bucket_s = bucket_map.get(bucket, 60 * 60)

    # Compute from_ts based on range.
    # For 'month', '3months', '6months' we want calendar-aligned months
    # (e.g. 'month' => start of current month local; '3months' => start of month two months ago)
    now = dt.datetime.utcnow()

    # get TZ offset for aligning calendar windows to local month boundaries
    try:
        tz_offset_hours = int(current_app.config.get('CONSUMPTION_TZ_OFFSET_HOURS', os.getenv('CONSUMPTION_TZ_OFFSET_HOURS', '-4')))
    except Exception:
        tz_offset_hours = -4

    # work in local time for calendar math, then convert back to UTC
    now_local = now + dt.timedelta(hours=tz_offset_hours)

    def first_day_of_month_local(dt_local, months_back=0):
        year = dt_local.year
        month = dt_local.month - months_back
        while month <= 0:
            month += 12
            year -= 1
        return dt.datetime(year, month, 1)

    if rng == 'day':
        from_ts = now - dt.timedelta(days=1)
    elif rng == 'week':
        from_ts = now - dt.timedelta(weeks=1)
    elif rng == 'month':
        # start of the current calendar month (local timezone)
        start_local = first_day_of_month_local(now_local, months_back=0)
        from_ts = start_local - dt.timedelta(hours=tz_offset_hours)
    elif rng == '3months':
        # include current + previous 2 months -> start at first day of month 2 months ago
        start_local = first_day_of_month_local(now_local, months_back=2)
        from_ts = start_local - dt.timedelta(hours=tz_offset_hours)
    elif rng == '6months':
        start_local = first_day_of_month_local(now_local, months_back=5)
        from_ts = start_local - dt.timedelta(hours=tz_offset_hours)
    elif rng == 'year':
        start_local = dt.datetime(now_local.year, 1, 1)
        from_ts = start_local - dt.timedelta(hours=tz_offset_hours)
    else:
        from_ts = now - dt.timedelta(days=1)

    try:
        # We'll aggregate points into buckets of size bucket_s seconds.
        # Align buckets to configured timezone offset so server grouping matches client display.
        try:
            tz_offset_hours = int(current_app.config.get('CONSUMPTION_TZ_OFFSET_HOURS', os.getenv('CONSUMPTION_TZ_OFFSET_HOURS', '-4')))
        except Exception:
            tz_offset_hours = -4

        # Helper to floor a datetime to bucket start aligned to tz_offset
        def bucket_start(dtobj, bs):
            try:
                epoch = int(dtobj.timestamp())
            except Exception:
                epoch = int((dtobj - dt.datetime(1970,1,1)).total_seconds())
            # shift epoch by tz offset to align to local time, floor, then shift back to UTC epoch
            shifted = epoch + (tz_offset_hours * 3600)
            start_local = (shifted // bs) * bs
            start_utc_epoch = start_local - (tz_offset_hours * 3600)
            return dt.datetime.utcfromtimestamp(start_utc_epoch)

        def month_bucket_start(dtobj):
            """Return a datetime (UTC) representing the start of the calendar month
            in local time (according to tz_offset_hours), converted back to UTC.
            """
            # convert to epoch then to local struct
            try:
                epoch = int(dtobj.timestamp())
            except Exception:
                epoch = int((dtobj - dt.datetime(1970,1,1)).total_seconds())
            shifted = epoch + (tz_offset_hours * 3600)
            # local datetime from shifted epoch
            local_dt = dt.datetime.utcfromtimestamp(shifted)
            # first day of local month at 00:00
            local_month_start = dt.datetime(local_dt.year, local_dt.month, 1)
            local_month_start_epoch = int((local_month_start - dt.datetime(1970,1,1)).total_seconds())
            # shift back to UTC epoch
            start_utc_epoch = local_month_start_epoch - (tz_offset_hours * 3600)
            return dt.datetime.utcfromtimestamp(start_utc_epoch)

        if source == 'generated':
            from importlib import import_module
            mod = import_module('app.services.consumption_impl')
            hist = getattr(mod, 'LAST_INSTANT_HISTORY', {})
            # accumulate into dicts: {(tipo, bucket_start): sum}
            acc = { 'agua': {}, 'luz': {}, 'gas': {} }
            for tipo in ('agua','luz','gas'):
                key = (dep_id, tipo)
                pts = hist.get(key, [])
                for p in pts:
                    ts = p.get('medido_en')
                    if isinstance(ts, str):
                        try:
                            ts = dt.datetime.fromisoformat(ts)
                        except Exception:
                            continue
                    if not ts or ts < from_ts:
                        continue
                    if bucket == '1mes':
                        bs = month_bucket_start(ts)
                    else:
                        bs = bucket_start(ts, bucket_s)
                    acc[tipo][bs] = acc[tipo].get(bs, 0.0) + float(p.get('valor', 0.0))
            series = { t: [] for t in ('agua','luz','gas') }
            for t in ('agua','luz','gas'):
                # sort bucket starts
                for bs in sorted(acc[t].keys()):
                    series[t].append({'hora': _to_utc_iso(bs), 'valor': round(acc[t][bs], 3)})
            return jsonify({'ok': True, 'source': source, 'range': rng, 'bucket': bucket, 'bucket_seconds': bucket_s, 'series': series})
        else:
            # registered: aggregate DB rows by bucket
            acc = { 'agua': {}, 'luz': {}, 'gas': {} }
            rows = (Consumo.query
                    .filter(Consumo.id_departamento == dep_id)
                    .filter(Consumo.medido_en >= from_ts)
                    .order_by(Consumo.medido_en.asc())
                    .all())
            for r in rows:
                k = (r.tipo or '').lower()
                if k not in acc:
                    continue
                if bucket == '1mes':
                    bs = month_bucket_start(r.medido_en)
                else:
                    bs = bucket_start(r.medido_en, bucket_s)
                acc[k][bs] = acc[k].get(bs, 0.0) + float(r.lectura)
            series = { t: [] for t in ('agua','luz','gas') }
            for t in ('agua','luz','gas'):
                for bs in sorted(acc[t].keys()):
                    series[t].append({'hora': _to_utc_iso(bs), 'valor': round(acc[t][bs], 3)})
            return jsonify({'ok': True, 'source': source, 'range': rng, 'bucket': bucket, 'bucket_seconds': bucket_s, 'series': series})
    except Exception:
        current_app.logger.exception('Error building series')
        return jsonify({'ok': False, 'error': 'internal error'}), 500


@resident_bp.route('/consumo/api/pause', methods=['GET'])
@role_required('Residente')
def consumo_get_pause():
    """Devuelve el estado de pausa de la generación (solo lectura)."""
    try:
        from app.services import consumption_impl as impl
        return jsonify({'ok': True, 'paused': bool(impl.is_generation_paused())})
    except Exception:
        return jsonify({'ok': False, 'error': 'internal error'}), 500


@resident_bp.route('/consumo/api/pause', methods=['POST'])
@role_required('Residente')
def consumo_toggle_pause():
    """Toggle o set del estado de pausa. Si se pasa JSON {'paused': true/false} lo setea; si no, invierte el estado."""
    try:
        from app.services import consumption_impl as impl
        data = request.get_json(silent=True) or {}
        if 'paused' in data:
            impl.set_generation_paused(bool(data.get('paused')))
        else:
            impl.set_generation_paused(not impl.is_generation_paused())
        try:
            current_app.logger.info('Pause toggled via HTTP by user %s -> %s', getattr(current_user, 'username', None), bool(impl.is_generation_paused()))
        except Exception:
            pass
        return jsonify({'ok': True, 'paused': bool(impl.is_generation_paused())})
    except Exception:
        current_app.logger.exception('Error toggling pause')
        return jsonify({'ok': False, 'error': 'internal error'}), 500


@resident_bp.route('/consumo/api/manual', methods=['POST'])
@role_required('Residente')
def consumo_manual():
    """Insert a manual consumo record. Expects JSON: { tipo: 'agua'|'luz'|'gas', lectura: number }
    The departamento is derived from the current user's Residente record.
    """
    try:
        data = request.get_json(silent=True) or {}
        tipo = (data.get('tipo') or '').strip().lower()
        lectura = data.get('lectura', None)
        if tipo not in ('agua', 'luz', 'gas'):
            return jsonify({'ok': False, 'error': 'tipo inválido'}), 400
        try:
            lectura = float(lectura)
        except Exception:
            return jsonify({'ok': False, 'error': 'lectura inválida'}), 400

        # Find resident and department
        res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first()
        if not res:
            return jsonify({'ok': False, 'error': 'Residente no vinculado'}), 400
        dep_id = res.id_departamento

        # basic validation: lectura no negativa
        try:
            if float(lectura) < 0:
                return jsonify({'ok': False, 'error': 'lectura debe ser >= 0'}), 400
        except Exception:
            return jsonify({'ok': False, 'error': 'lectura inválida'}), 400

        unidad = 'm3' if tipo in ('agua', 'gas') else 'kwh'
        # Respect CONSUMPTION_TZ_OFFSET_HOURS: we want to store the local timestamp for that offset
        # (e.g. UTC-4). We'll create a timezone-aware datetime set to that offset so the DB stores
        # the timestamp in that wall-clock timezone.
        try:
            tz_offset_hours = int(current_app.config.get('CONSUMPTION_TZ_OFFSET_HOURS', os.getenv('CONSUMPTION_TZ_OFFSET_HOURS', '-4')))
        except Exception:
            tz_offset_hours = -4

        # Align medido_en to the same tick used by the generator so records match
        # Generator computes: tick_epoch = int(time()) // persist_s * persist_s
        # then tick_dt = datetime.utcfromtimestamp(tick_epoch) + timedelta(hours=tz_offset)
        try:
            import time as _time
            persist_s = int(current_app.config.get('CONSUMPTION_PERSIST_SECONDS') or os.getenv('CONSUMPTION_PERSIST_SECONDS', '300'))
        except Exception:
            persist_s = int(os.getenv('CONSUMPTION_PERSIST_SECONDS', '300'))
        try:
            tick_epoch = int(_time.time()) // int(persist_s) * int(persist_s)
            tick_dt = dt.datetime.utcfromtimestamp(tick_epoch)
        except Exception:
            tick_dt = dt.datetime.utcnow()
        # Use UTC tick_dt for medido_en so it lines up with generator (which stores UTC instants)
        medido_local = tick_dt

        # Insert the requested tipo with provided lectura, and the other two tipos with lectura=0
        tipos = ['agua', 'luz', 'gas']
        inserted = []
        try:
            for t in tipos:
                val = float(lectura) if t == tipo else 0.0
                unidad_t = 'm3' if t in ('agua', 'gas') else 'kwh'
                c = Consumo(id_departamento=dep_id, tipo=t, lectura=val, unidad=unidad_t, medido_en=medido_local)
                db.session.add(c)
                # flush to get id when needed
                db.session.flush()
                inserted.append({'id_consumo': c.id_consumo, 'tipo': t, 'lectura': val, 'unidad': unidad_t})
            db.session.commit()
        except Exception:
            db.session.rollback()
            current_app.logger.exception('Error inserting manual consumo batch')
            return jsonify({'ok': False, 'error': 'internal error'}), 500

        # run alerts check for this departamento (notify resident if exceeded)
        try:
            from app.services import consumption_alerts as _alerts
            _alerts.check_and_notify_for_departamento(dep_id)
        except Exception:
            try:
                current_app.logger.exception('Error running consumption alerts after manual insert')
            except Exception:
                pass
        # run anomaly checks for this departamento (weekly-average based anomalies)
        anomalies = []
        try:
            from app.services import consumption_alerts as _alerts
            try:
                anomalies = _alerts.check_and_notify_anomaly_for_departamento(dep_id) or []
            except Exception:
                current_app.logger.exception('Error in anomaly check function')
                anomalies = []
        except Exception:
            try:
                current_app.logger.exception('Error running anomaly checks after manual insert')
            except Exception:
                pass

        # return metadata for the inserted record corresponding to the requested tipo
        primary = next((x for x in inserted if x['tipo'] == tipo), inserted[0])
        return jsonify({'ok': True, 'id_consumo': primary['id_consumo'], 'tipo': primary['tipo'], 'lectura': primary['lectura'], 'unidad': primary['unidad'], 'medido_en': medido_local.isoformat(), 'anomalies': anomalies})
    except Exception:
        current_app.logger.exception('Error inserting manual consumo')
        return jsonify({'ok': False, 'error': 'internal error'}), 500


@resident_bp.route('/consumo/api/limits', methods=['GET'])
@role_required('Residente')
def consumo_get_limits():
    try:
        res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first_or_404()
        from app.services import consumption_alerts as _alerts
        limits = _alerts.get_limits_for_user(current_user.id_usuario) or {}
        anomaly = _alerts.get_anomaly_thresholds_for_user(current_user.id_usuario) or {}
        return jsonify({'ok': True, 'limits': limits, 'anomaly_thresholds': anomaly})
    except Exception:
        current_app.logger.exception('Error getting consumption limits')
        return jsonify({'ok': False, 'error': 'internal error'}), 500


@resident_bp.route('/consumo/api/limits', methods=['POST'])
@role_required('Residente')
def consumo_set_limits():
    try:
        data = request.get_json(silent=True) or {}
        # expected { 'agua': number|null, 'luz': number|null, 'gas': number|null }
        limits = {}
        for k in ('agua','luz','gas'):
            v = data.get(k)
            if v is None or v == '':
                continue
            try:
                limits[k] = float(v)
            except Exception:
                return jsonify({'ok': False, 'error': f'valor inválido para {k}'}), 400

        from app.services import consumption_alerts as _alerts
        _alerts.set_limits_for_user(current_user.id_usuario, limits)
        return jsonify({'ok': True, 'limits': limits})
    except Exception:
        current_app.logger.exception('Error setting consumption limits')
        return jsonify({'ok': False, 'error': 'internal error'}), 500


@resident_bp.route('/consumo/api/prices', methods=['GET'])
@role_required('Residente')
def consumo_get_prices():
    try:
        from app.services import consumption_alerts as _alerts
        prices = _alerts.get_prices_for_user(current_user.id_usuario) or {}
        return jsonify({'ok': True, 'prices': prices})
    except Exception:
        current_app.logger.exception('Error getting prices')
        return jsonify({'ok': False, 'error': 'internal error'}), 500


@resident_bp.route('/consumo/api/prices', methods=['POST'])
@role_required('Residente')
def consumo_set_prices():
    try:
        data = request.get_json(silent=True) or {}
        # expect { luz: number, agua: number, gas: number }
        prices = {}
        for k in ('luz','agua','gas'):
            v = data.get(k)
            if v is None or v == '':
                continue
            try:
                prices[k] = float(v)
            except Exception:
                return jsonify({'ok': False, 'error': f'valor inválido para {k}'}), 400
        from app.services import consumption_alerts as _alerts
        _alerts.set_prices_for_user(current_user.id_usuario, prices)
        return jsonify({'ok': True, 'prices': prices})
    except Exception:
        current_app.logger.exception('Error setting prices')
        return jsonify({'ok': False, 'error': 'internal error'}), 500


@resident_bp.route('/tickets/<int:ticket_id>/history', methods=['GET'])
@role_required('Residente')
def tickets_history_resident(ticket_id):
    """Return ticket history for a ticket if the current user owns it (or is admin).
    """
    try:
        # verify ownership
        t = TicketIncidencia.query.get_or_404(ticket_id)
        # allow if current_user is admin or owner (residente)
        try:
            is_admin = getattr(current_user, 'has_role', lambda r: False)('Administrador')
        except Exception:
            is_admin = False
        if not is_admin:
            # check owner
            res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first()
            if not res or t.id_residente != res.id_residente:
                return jsonify({'ok': False, 'error': 'forbidden'}), 403

        from app.services import ticket_history
        hist = ticket_history.get_ticket_history(ticket_id)
        return jsonify({'ok': True, 'ticket_id': ticket_id, 'history': hist})
    except Exception:
        current_app.logger.exception('Error reading ticket history (resident)')
        return jsonify({'ok': False, 'error': 'internal error'}), 500


@resident_bp.route('/tickets/<int:ticket_id>/history/view', methods=['GET'])
@role_required('Residente')
def tickets_history_view_resident(ticket_id):
    """Render a simple HTML page with the ticket history (resident view)."""
    try:
        t = TicketIncidencia.query.get_or_404(ticket_id)
        # allow if current_user is admin or owner (residente)
        try:
            is_admin = getattr(current_user, 'has_role', lambda r: False)('Administrador')
        except Exception:
            is_admin = False
        if not is_admin:
            res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first()
            if not res or t.id_residente != res.id_residente:
                return abort(403)
        from app.services import ticket_history
        hist = ticket_history.get_ticket_history(ticket_id) or []
    except Exception:
        current_app.logger.exception('Error leyendo historial de ticket (resident view)')
        hist = []
    # convert ts to UTC-4 display
    try:
        import datetime as _dt
        def _to_utc_minus4(s):
            if not s:
                return None
            try:
                ss = s.rstrip('Z')
                utc_dt = _dt.datetime.fromisoformat(ss)
                local = utc_dt + _dt.timedelta(hours=-4)
                return local.strftime('%Y-%m-%d %H:%M:%S') + ' (UTC-4)'
            except Exception:
                return s
        for it in hist:
            it['ts_local'] = _to_utc_minus4(it.get('ts'))
    except Exception:
        pass
    return render_template('resident/tickets/history.html', ticket_id=ticket_id, history=hist)


# =======pago mantenimiento (Residente) =======

from flask import render_template
from flask_login import login_required



@resident_bp.route('/gestion_financiera')
@login_required
def gestion_financiera():
    """Panel financiero del residente"""
    return render_template('resident/gestion_financiera_dashboard.html')
