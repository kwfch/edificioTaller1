# /edificio-login/app/admin/routes.py
from flask import Blueprint, json, render_template, request, redirect, url_for, flash, current_app, jsonify
import os
import uuid
import datetime as dt
from flask_login import current_user
from sqlalchemy.exc import IntegrityError
from sqlalchemy import func
from werkzeug.security import generate_password_hash
from decimal import Decimal

from ..utils import role_required, validate_password, send_mail
from ..utils import refresh_votaciones_states
from ..extensions import db
# modelos principales
from ..models import Usuario, Rol, UsuarioRol, Departamento, Residente, Activo, Consumo
# arriba
from ..models import Usuario, Rol, UsuarioRol, Departamento, Residente, Activo, Edificio, Buzon, \
    Votacion, VotacionPregunta, VotacionOpcion, Voto

from app.services import ticket_history

from flask import request
from sqlalchemy import desc
from ..models import TicketIncidencia, PersonalTecnico, Administrador

from sqlalchemy import desc, func
from ..models import TicketIncidencia, PersonalTecnico, Administrador, Usuario, Residente

from sqlalchemy.exc import IntegrityError
from ..models import Rol

from sqlalchemy.exc import IntegrityError
from sqlalchemy import func
from ..models import Usuario, Rol, UsuarioRol, Residente  # agrega los que falten

from sqlalchemy.orm import joinedload
from sqlalchemy import func
from ..models import Usuario, Rol, UsuarioRol



admin_bp = Blueprint('admin', __name__, template_folder='templates')

# --- Simple JSON storage for announcements in instance/announcements.json
def _announcements_path():
    inst = current_app.instance_path
    return os.path.join(inst, 'announcements.json')

def _load_announcements():
    p = _announcements_path()
    try:
        if not os.path.exists(p):
            return []
        with open(p, 'r', encoding='utf-8') as fh:
            return json.load(fh) or []
    except Exception:
        current_app.logger.exception('Error cargando announcements.json')
        return []

def _save_announcements(lst):
    p = _announcements_path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8') as fh:
            json.dump(lst, fh, ensure_ascii=False, indent=2)
        return True
    except Exception:
        current_app.logger.exception('Error guardando announcements.json')
        return False

# =========== DASHBOARD =========== #
@admin_bp.route('/dashboard', methods=['GET'])
@role_required('Administrador')
def dashboard():
    try: users_count = Usuario.query.count()
    except: users_count = 0
    try: roles_count = Rol.query.count()
    except: roles_count = 0
    try: activos_count = Activo.query.count()
    except: activos_count = 0

    # Construir feed de actividad reciente (mezcla de tickets, anuncios, buzon y chat)
    events = []
    try:
        # tickets recientes
        recent_tickets = TicketIncidencia.query.order_by(TicketIncidencia.creado_en.desc()).limit(8).all()
        for t in recent_tickets:
            ts = getattr(t, 'creado_en', None)
            ts_s = ts.strftime('%Y-%m-%d %H:%M') if ts else ''
            text = f"<b>Ticket #{t.id_ticket}</b>: {t.titulo} — {t.prioridad or ''}"
            events.append({'ts': ts_s, 'text': text})
    except Exception:
        current_app.logger.exception('Error cargando tickets recientes')

    try:
        from ..models import Anuncio, Buzon
        recent_anuncios = Anuncio.query.order_by(Anuncio.publicado_en.desc()).limit(6).all()
        for a in recent_anuncios:
            ts = getattr(a, 'publicado_en', None)
            ts_s = ts.strftime('%Y-%m-%d %H:%M') if ts else ''
            text = f"<b>Anuncio</b>: {a.titulo}"
            events.append({'ts': ts_s, 'text': text})
    except Exception:
        current_app.logger.exception('Error cargando anuncios recientes')

    try:
        recent_buzon = Buzon.query.order_by(Buzon.creado_en.desc()).limit(6).all()
        for b in recent_buzon:
            ts = getattr(b, 'creado_en', None)
            ts_s = ts.strftime('%Y-%m-%d %H:%M') if ts else ''
            text = f"<b>Buzón</b>: {b.titulo}"
            events.append({'ts': ts_s, 'text': text})
    except Exception:
        current_app.logger.exception('Error cargando buzon reciente')

    try:
        from ..models import ChatMessage
        recent_chat = ChatMessage.query.order_by(ChatMessage.enviado_en.desc()).limit(6).all()
        for c in recent_chat:
            ts = getattr(c, 'enviado_en', None)
            ts_s = ts.strftime('%Y-%m-%d %H:%M') if ts else ''
            text = f"<b>Chat</b> {c.usuario.username if getattr(c,'usuario',None) else ''}: {c.mensaje[:120]}"
            events.append({'ts': ts_s, 'text': text})
    except Exception:
        current_app.logger.exception('Error cargando chat reciente')

    # ordenar por timestamp descendente y limitar
    try:
        events_sorted = sorted(events, key=lambda x: x.get('ts') or '', reverse=True)[:12]
    except Exception:
        events_sorted = events[:12]

    return render_template('admin/dashboard.html',
                           users_count=users_count,
                           roles_count=roles_count,
                           activos_count=activos_count,
                           recent_events=events_sorted)


@admin_bp.route('/stats', methods=['GET'])
@role_required('Administrador')
def stats():
    """Devuelve JSON con series para el dashboard: últimos N días de tickets creados y consumo.
    Query params: days=int (default 30)
    """
    days = request.args.get('days', type=int) or 30
    try:
        end = dt.date.today()
        start = end - dt.timedelta(days=days - 1)

        # fechas como strings
        dates = [(start + dt.timedelta(days=i)).isoformat() for i in range(days)]

        # tickets por día (creado_en)
        ticket_rows = (db.session.query(func.date(TicketIncidencia.creado_en).label('d'), func.count(TicketIncidencia.id_ticket))
                       .filter(func.date(TicketIncidencia.creado_en) >= start)
                       .group_by(func.date(TicketIncidencia.creado_en)).all())
        tickets_map = {r[0].isoformat(): int(r[1]) for r in ticket_rows}

        # consumo por día (sum lectura)
        consumo_rows = (db.session.query(func.date(Consumo.medido_en).label('d'), func.sum(Consumo.lectura))
                        .filter(func.date(Consumo.medido_en) >= start)
                        .group_by(func.date(Consumo.medido_en)).all())
        consumo_map = {r[0].isoformat(): float(r[1] or 0.0) for r in consumo_rows}

        tickets_series = [tickets_map.get(d, 0) for d in dates]
        consumo_series = [consumo_map.get(d, 0.0) for d in dates]

        # totales rápidos
        users_count = Usuario.query.count() if 'Usuario' in globals() else Usuario.query.count()
        activos_count = Activo.query.count() if 'Activo' in globals() else Activo.query.count()
        tickets_open = TicketIncidencia.query.filter(TicketIncidencia.estado.ilike('%abierto%')).count()

        return jsonify({
            'ok': True,
            'dates': dates,
            'tickets': tickets_series,
            'consumo': consumo_series,
            'totals': {
                'users_count': int(users_count or 0),
                'activos_count': int(activos_count or 0),
                'tickets_open': int(tickets_open or 0)
            }
        })
    except Exception:
        current_app.logger.exception('Error generando stats')
        return jsonify({'ok': False, 'error': 'internal error'}), 500


@admin_bp.route('/stats/export', methods=['GET'])
@role_required('Administrador')
def stats_export():
    """Export CSV simple con columnas: date,tickets,consumo"""
    days = request.args.get('days', type=int) or 30
    try:
        end = dt.date.today()
        start = end - dt.timedelta(days=days - 1)
        dates = [(start + dt.timedelta(days=i)).isoformat() for i in range(days)]

        ticket_rows = (db.session.query(func.date(TicketIncidencia.creado_en).label('d'), func.count(TicketIncidencia.id_ticket))
                       .filter(func.date(TicketIncidencia.creado_en) >= start)
                       .group_by(func.date(TicketIncidencia.creado_en)).all())
        tickets_map = {r[0].isoformat(): int(r[1]) for r in ticket_rows}

        consumo_rows = (db.session.query(func.date(Consumo.medido_en).label('d'), func.sum(Consumo.lectura))
                        .filter(func.date(Consumo.medido_en) >= start)
                        .group_by(func.date(Consumo.medido_en)).all())
        consumo_map = {r[0].isoformat(): float(r[1] or 0.0) for r in consumo_rows}

        # construir CSV
        import io, csv
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(['date', 'tickets', 'consumo'])
        for d in dates:
            w.writerow([d, tickets_map.get(d, 0), round(consumo_map.get(d, 0.0), 3)])
        csv_data = out.getvalue()
        return current_app.response_class(csv_data, mimetype='text/csv', headers={
            'Content-Disposition': f'attachment; filename="admin_stats_{start.isoformat()}_to_{end.isoformat()}.csv"'
        })
    except Exception:
        current_app.logger.exception('Error exportando stats CSV')
        return jsonify({'ok': False, 'error': 'internal error'}), 500


# Panel específico para técnicos
@admin_bp.route('/tecnico', methods=['GET'])
@role_required('Tecnico')
def tecnico_dashboard():
    """Redirige al nuevo panel del módulo técnico."""
    from flask import redirect, url_for
    return redirect(url_for('tecnico.dashboard'))



# --- Comunicados: Anuncios CRUD (DB-backed)
@admin_bp.route('/comunicados', methods=['GET'])
@role_required('Administrador')
def comunicados_index():
    return render_template('admin/comunicados/index.html')


@admin_bp.route('/comunicados/buzon', methods=['GET'])
@role_required('Administrador')
def comunicados_buzon():
    from ..models import Buzon
    entries = Buzon.query.order_by(Buzon.creado_en.desc()).all()
    return render_template('admin/comunicados/buzon_index.html', entries=entries)


@admin_bp.route('/comunicados/buzon/<int:id_buzon>', methods=['GET'])
@role_required('Administrador')
def comunicados_buzon_view(id_buzon):
    buzon = Buzon.query.get_or_404(id_buzon)
    return render_template('admin/comunicados/buzon_view.html', buzon=buzon)


@admin_bp.route('/comunicados/anuncios', methods=['GET'])
@role_required('Administrador', 'Tecnico')
def comunicados_anuncios():
    from ..models import Anuncio
    # Para técnicos mostramos SOLO los anuncios dirigidos a ese usuario (user:<id>).
    # Para administradores mostramos todos.
    try:
        if current_user.has_role('Tecnico'):
            needle = f'user:{getattr(current_user, "id_usuario", "")}'
            anuncios = Anuncio.query.filter(Anuncio.dirigido_a.like(f'%{needle}%')).order_by(Anuncio.publicado_en.desc()).all()
        else:
            anuncios = Anuncio.query.order_by(Anuncio.publicado_en.desc()).all()
    except Exception as e:
        msg = str(e) or ''
        if 'Unknown column' in msg or 'id_ticket' in msg:
            current_app.logger.exception('Falta columna anuncio.id_ticket en la BD')
            flash('La base de datos no tiene la columna `anuncio.id_ticket`. Ejecuta el script scripts/add_anuncio_id_ticket.sql y reinicia la aplicación (haz backup antes).', 'danger')
            return render_template('admin/comunicados/anuncios.html', anuncios=[], ticket_map={})
        # Si es otro error, relanzamos para que se vea en logs/debug
        raise

    # cargar tickets vinculados para mostrar detalle estructurado
    ticket_map = {}
    try:
        ticket_ids = [a.id_ticket for a in anuncios if getattr(a, 'id_ticket', None)]
        if ticket_ids:
            from ..models import TicketIncidencia
            tickets = TicketIncidencia.query.filter(TicketIncidencia.id_ticket.in_(ticket_ids)).all()
            ticket_map = {tt.id_ticket: tt for tt in tickets}
    except Exception:
        current_app.logger.exception('Error cargando tickets para anuncios')

    return render_template('admin/comunicados/anuncios.html', anuncios=anuncios, ticket_map=ticket_map)


@admin_bp.route('/comunicados/anuncios/new', methods=['GET', 'POST'])
@role_required('Administrador')
def comunicados_anuncios_new():
    from ..models import Anuncio
    roles = Rol.query.order_by(Rol.nombre.asc()).all()
    if request.method == 'POST':
        title = (request.form.get('title','') or '').strip()
        body = (request.form.get('body','') or '').strip()
        dirigido = request.form.getlist('dirigido_a') or []
        dirigido_s = ','.join(dirigido) if dirigido else None
        if not title:
            flash('El título es requerido', 'danger')
            return redirect(url_for('admin.comunicados_anuncios'))
        admin_obj = Administrador.query.filter_by(id_usuario=current_user.id_usuario).first()
        a = Anuncio(id_admin=(admin_obj.id_admin if admin_obj else None), titulo=title, contenido=body, dirigido_a=dirigido_s)
        try:
            db.session.add(a)
            db.session.commit()
            flash('Anuncio creado', 'success')
            # Enviar correo a usuarios de los roles seleccionados
            try:
                if dirigido_s:
                    # obtener usuarios con esos roles
                    roles_list = [r.strip() for r in dirigido_s.split(',') if r.strip()]
                    if roles_list:
                        users_q = (Usuario.query
                                   .join(UsuarioRol, UsuarioRol.id_usuario == Usuario.id_usuario)
                                   .join(Rol, Rol.id_rol == UsuarioRol.id_rol)
                                   .filter(func.lower(Rol.nombre).in_([r.lower() for r in roles_list])))
                        # evitar duplicados
                        usuarios = users_q.distinct(Usuario.id_usuario).all()
                        recipients = [u.correo for u in usuarios if getattr(u, 'correo', None)]
                        recipients = list(dict.fromkeys(recipients))  # unique preserving order
                        if recipients:
                            asunto = f'[Comunicado] {a.titulo}'
                            ticket_link = (request.url_root or '').rstrip('/') + url_for('admin.comunicados_anuncios')
                            cuerpo = f"""
                                <p>Hola,</p>
                                <p>Se publicó un nuevo comunicado: <b>{a.titulo}</b></p>
                                <div>{a.contenido}</div>
                                <p>Ver más en: <a href=\"{ticket_link}\">{ticket_link}</a></p>
                            """
                            try:
                                ok, reason = send_mail(subject=asunto, recipients=recipients, html=cuerpo)
                                if not ok:
                                    current_app.logger.warning('No se pudo enviar correo a destinatarios anuncios: %s', reason)
                            except Exception:
                                current_app.logger.exception('Error enviando correos de anuncio')
            except Exception:
                current_app.logger.exception('Error procesando notificación por roles')
        except Exception:
            db.session.rollback()
            current_app.logger.exception('Error creando anuncio')
            flash('Error guardando anuncio', 'danger')
        return redirect(url_for('admin.comunicados_anuncios'))
    return render_template('admin/comunicados/anuncios_form.html', anuncio=None, roles=roles)


@admin_bp.route('/comunicados/anuncios/<int:id>/edit', methods=['GET', 'POST'])
@role_required('Administrador')
def comunicados_anuncios_edit(id):
    from ..models import Anuncio
    a = Anuncio.query.get_or_404(id)
    roles = Rol.query.order_by(Rol.nombre.asc()).all()
    if request.method == 'POST':
        title = (request.form.get('title','') or '').strip()
        body = (request.form.get('body','') or '').strip()
        dirigido = request.form.getlist('dirigido_a') or []
        dirigido_s = ','.join(dirigido) if dirigido else None
        if not title:
            flash('El título es requerido', 'danger')
            return redirect(url_for('admin.comunicados_anuncios_edit', id=id))
        a.titulo = title
        a.contenido = body
        a.dirigido_a = dirigido_s
        try:
            db.session.commit()
            flash('Anuncio actualizado', 'success')
            # Enviar correo a roles seleccionados (opcional, reenviamos)
            try:
                if dirigido_s:
                    roles_list = [r.strip() for r in dirigido_s.split(',') if r.strip()]
                    if roles_list:
                        users_q = (Usuario.query
                                   .join(UsuarioRol, UsuarioRol.id_usuario == Usuario.id_usuario)
                                   .join(Rol, Rol.id_rol == UsuarioRol.id_rol)
                                   .filter(func.lower(Rol.nombre).in_([r.lower() for r in roles_list])))
                        usuarios = users_q.distinct(Usuario.id_usuario).all()
                        recipients = [u.correo for u in usuarios if getattr(u, 'correo', None)]
                        recipients = list(dict.fromkeys(recipients))
                        if recipients:
                            asunto = f'[Comunicado actualizado] {a.titulo}'
                            ticket_link = (request.url_root or '').rstrip('/') + url_for('admin.comunicados_anuncios')
                            cuerpo = f"""
                                <p>Hola,</p>
                                <p>Se actualizó el comunicado: <b>{a.titulo}</b></p>
                                <div>{a.contenido}</div>
                                <p>Ver más en: <a href=\"{ticket_link}\">{ticket_link}</a></p>
                            """
                            try:
                                ok, reason = send_mail(subject=asunto, recipients=recipients, html=cuerpo)
                                if not ok:
                                    current_app.logger.warning('No se pudo enviar correo a destinatarios anuncios: %s', reason)
                            except Exception:
                                current_app.logger.exception('Error enviando correos de anuncio (update)')
            except Exception:
                current_app.logger.exception('Error procesando notificación por roles (update)')
        except Exception:
            db.session.rollback()
            current_app.logger.exception('Error actualizando anuncio')
            flash('Error guardando anuncio', 'danger')
        return redirect(url_for('admin.comunicados_anuncios'))
    # prepare selected roles
    selected = (a.dirigido_a or '').split(',') if a.dirigido_a else []
    return render_template('admin/comunicados/anuncios_form.html', anuncio=a, roles=roles, selected=selected)


@admin_bp.route('/comunicados/anuncios/<int:id>/delete', methods=['POST'])
@role_required('Administrador')
def comunicados_anuncios_delete(id):
    from ..models import Anuncio
    a = Anuncio.query.get_or_404(id)
    try:
        db.session.delete(a)
        db.session.commit()
        flash('Anuncio eliminado', 'success')
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error eliminando anuncio')
        flash('Error eliminando anuncio', 'danger')
    return redirect(url_for('admin.comunicados_anuncios'))


# ========== Votaciones (Admin) ==========
@admin_bp.route('/votaciones', methods=['GET'])
@role_required('Administrador')
def votaciones_index():
    # refrescar estados antes de listar
    try:
        refresh_votaciones_states()
    except Exception:
        pass
    votaciones = Votacion.query.order_by(Votacion.id_votacion.desc()).all()
    return render_template('admin/votaciones/index.html', votaciones=votaciones)


@admin_bp.route('/votaciones/new', methods=['GET','POST'])
@role_required('Administrador')
def votaciones_new():
    # Form simple: titulo, descripcion, fecha_inicio, fecha_fin
    edificios = Edificio.query.order_by(Edificio.nombre.asc()).all()
    if request.method == 'POST':
        titulo = (request.form.get('titulo') or '').strip()
        descripcion = (request.form.get('descripcion') or '').strip()
        id_edificio = request.form.get('id_edificio') or None
        try:
            id_edificio = int(id_edificio) if id_edificio not in (None, '', 'None') else None
        except Exception:
            id_edificio = None
        # fecha y hora separados (date + time inputs)
        fecha_inicio_date = (request.form.get('fecha_inicio_date') or '').strip() or None
        fecha_inicio_time = (request.form.get('fecha_inicio_time') or '').strip() or None
        fecha_fin_date = (request.form.get('fecha_fin_date') or '').strip() or None
        fecha_fin_time = (request.form.get('fecha_fin_time') or '').strip() or None
        if not titulo:
            flash('Título es requerido.', 'danger')
            return redirect(url_for('admin.votaciones_new'))
        # Si tu esquema requiere id_edificio NOT NULL, validamos que exista.
        v = Votacion(titulo=titulo, descripcion=descripcion)
        if id_edificio:
            if not Edificio.query.get(id_edificio):
                flash('El edificio seleccionado no existe.', 'danger')
                return redirect(url_for('admin.votaciones_new'))
            v.id_edificio = id_edificio
        def _combine_date_time(d, t):
            if not d:
                return None
            try:
                if not t:
                    return dt.datetime.fromisoformat(d)
                # combine date 'YYYY-MM-DD' and time 'HH:MM' or 'HH:MM:SS'
                s = f"{d}T{t}"
                return dt.datetime.fromisoformat(s)
            except Exception:
                try:
                    return dt.datetime.fromisoformat(d)
                except Exception:
                    return None

        v.fecha_inicio = _combine_date_time(fecha_inicio_date, fecha_inicio_time)
        v.fecha_fin = _combine_date_time(fecha_fin_date, fecha_fin_time)

        # preguntas: esperamos campos pregunta_1..pregunta_n and opcion_{i}_1.. opcion_{i}_m
        try:
            db.session.add(v)
            db.session.flush()
            # recoger preguntas
            i = 1
            while True:
                p_key = f'pregunta_{i}'
                p_text = (request.form.get(p_key) or '').strip()
                if not p_text:
                    break
                p = VotacionPregunta(id_votacion=v.id_votacion, texto=p_text)
                db.session.add(p)
                db.session.flush()
                # opciones para esta pregunta
                j = 1
                while True:
                    o_key = f'opcion_{i}_{j}'
                    o_text = (request.form.get(o_key) or '').strip()
                    if not o_text:
                        break
                    o = VotacionOpcion(id_pregunta=p.id_pregunta, texto=o_text)
                    db.session.add(o)
                    j += 1
                i += 1
            db.session.commit()
            flash('Votación creada.', 'success')
            # Notificar a residentes: si id_edificio está presente, filtrar por ese edificio
            try:
                if v.id_edificio:
                    # residentes del edificio
                    users_q = (Usuario.query
                               .join(Residente, Residente.id_usuario == Usuario.id_usuario)
                               .join(Departamento, Departamento.id_departamento == Residente.id_departamento)
                               .filter(Departamento.id_edificio == v.id_edificio))
                else:
                    users_q = (Usuario.query
                               .join(Residente, Residente.id_usuario == Usuario.id_usuario))
                usuarios = users_q.distinct(Usuario.id_usuario).all()
                recipients = [u.correo for u in usuarios if getattr(u, 'correo', None)]
                recipients = list(dict.fromkeys(recipients))
                if recipients and os.getenv('VOTACION_REMIND_ENABLED', '1') == '1':
                    asunto = f'[Votación] Nueva votación: {v.titulo}'
                    link = (request.url_root or '').rstrip('/') + url_for('resident.votaciones_view', id_votacion=v.id_votacion)
                    cuerpo = f"""
                        <p>Hola,</p>
                        <p>Se creó una nueva votación: <b>{v.titulo}</b></p>
                        <p>{(v.descripcion or '')}</p>
                        <p>Puedes votar aquí: <a href=\"{link}\">{link}</a></p>
                    """
                    try:
                        ok, reason = send_mail(subject=asunto, recipients=recipients, html=cuerpo)
                        if not ok:
                            current_app.logger.warning('No se pudo enviar correo de votación: %s', reason)
                    except Exception:
                        current_app.logger.exception('Error enviando correos de votación')
            except Exception:
                current_app.logger.exception('Error procesando notificaciones de votación')
            return redirect(url_for('admin.votaciones_index'))
        except Exception as e:
            db.session.rollback()
            current_app.logger.exception('Error creando votación')
            flash(f'Error creando votación: {e}', 'danger')
            return redirect(url_for('admin.votaciones_new'))

    return render_template('admin/votaciones/form.html', edificios=edificios)


@admin_bp.route('/votaciones/<int:id_votacion>', methods=['GET'])
@role_required('Administrador')
def votaciones_view(id_votacion):
    try:
        refresh_votaciones_states()
    except Exception:
        pass
    v = Votacion.query.get_or_404(id_votacion)
    return render_template('admin/votaciones/view.html', votacion=v)


@admin_bp.route('/votaciones/<int:id_votacion>/results', methods=['GET'])
@role_required('Administrador')
def votaciones_results(id_votacion):
    v = Votacion.query.get_or_404(id_votacion)
    # calcular recuentos por pregunta/opción
    results = []
    for p in v.preguntas:
        # total de votos para esta pregunta
        total = db.session.query(func.count(Voto.id_voto)).filter(Voto.id_pregunta == p.id_pregunta).scalar() or 0
        opts = []
        for o in p.opciones:
            cnt = db.session.query(func.count(Voto.id_voto)).filter(Voto.id_pregunta == p.id_pregunta, Voto.id_opcion == o.id_opcion).scalar() or 0
            pct = (cnt / total * 100.0) if total > 0 else 0.0
            opts.append({'opcion': o, 'count': int(cnt), 'pct': round(pct,2)})
        results.append({'pregunta': p, 'total': int(total), 'opciones': opts})
    return render_template('admin/votaciones/results.html', votacion=v, results=results)


@admin_bp.route('/votaciones/<int:id_votacion>/delete', methods=['POST'])
@role_required('Administrador')
def votaciones_delete(id_votacion):
    v = Votacion.query.get_or_404(id_votacion)
    try:
        db.session.delete(v)
        db.session.commit()
        flash('Votación eliminada.', 'success')
    except Exception:
        db.session.rollback()
        flash('No se pudo eliminar la votación.', 'danger')
    return redirect(url_for('admin.votaciones_index'))

# =========== USERS (página separada) =========== #
@admin_bp.route('/users', methods=['GET'])
@role_required('Administrador')
def users():
    roles = Rol.query.order_by(Rol.nombre).all()
    usuarios = Usuario.query.order_by(Usuario.id_usuario.desc()).all()
    # Traer departamentos para el formulario de creación (antes no se pasaban aquí)
    try:
        departamentos = Departamento.query.order_by(Departamento.id_departamento.asc()).all()
    except Exception:
        departamentos = []
    return render_template('admin/users.html', roles=roles, usuarios=usuarios, departamentos=departamentos)

@admin_bp.route('/users/create', methods=['POST'])
@role_required('Administrador')
def create_user():
    username = request.form.get('username', '').strip()
    correo = request.form.get('correo', '').strip()
    telefono = request.form.get('telefono', '').strip()
    numero_cuenta = (request.form.get('numero_cuenta') or '').strip() or None
    tipo_cuenta = (request.form.get('tipo_cuenta') or '').strip() or None
    password = request.form.get('password', '')
    password2 = request.form.get('password2', '')
    estado = request.form.get('estado', 'activo')
    rol_id = request.form.get('rol_id', type=int)
    id_departamento = request.form.get('id_departamento', type=int)
    tipo_residente = request.form.get('tipo_residente', 'propietario')

    if not username or not correo or not password or not rol_id:
        flash('Completa usuario, correo, contraseña y rol.', 'danger')
        return redirect(url_for('admin.users'))

    if password != password2:
        flash('Las contraseñas no coinciden.', 'danger')
        return redirect(url_for('admin.users'))

    ok_pwd, errs = validate_password(password, username=username, email=correo)
    if not ok_pwd:
        for e in errs: flash(e, 'danger')
        return redirect(url_for('admin.users'))

    rol = Rol.query.get(rol_id)
    if not rol:
        flash('Rol inválido.', 'danger')
        return redirect(url_for('admin.users'))

    necesita_dep = (rol.nombre.lower() == 'residente')
    if necesita_dep and not id_departamento:
        flash('Para rol Residente debes indicar ID de departamento.', 'danger')
        return redirect(url_for('admin.users'))

    if necesita_dep:
        dep = Departamento.query.get(id_departamento)
        if not dep:
            flash('El departamento indicado no existe.', 'danger')
            return redirect(url_for('admin.users'))

    try:
        user = Usuario(
            username=username,
            correo=correo,
            hash_password=generate_password_hash(password),
            telefono=telefono or None,
            estado=estado,
            numero_cuenta=numero_cuenta,
            tipo_cuenta=tipo_cuenta
        )
        db.session.add(user)
        db.session.flush()

        db.session.add(UsuarioRol(id_usuario=user.id_usuario, id_rol=rol.id_rol))

        if necesita_dep:
                db.session.add(Residente(
                    id_usuario=user.id_usuario,
                    id_departamento=id_departamento,
                    tipo=tipo_residente
                ))
                # Registrar al usuario como propietario del departamento seleccionado
                try:
                    dep.propietario_id = user.id_usuario
                    db.session.add(dep)
                except Exception:
                    # no bloquear la creación por este update; se intentará guardar con el commit
                    pass

        db.session.commit()
        flash(f'Usuario "{username}" creado y asignado al rol {rol.nombre}.', 'success')
    except IntegrityError:
        db.session.rollback()
        flash('Usuario o correo ya existen (únicos).', 'danger')
    except Exception as e:
        db.session.rollback()
        flash(f'Error al crear usuario: {e}', 'danger')

    return redirect(url_for('admin.users'))


# --- ELIMINAR USUARIO ---
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from ..models import Usuario, UsuarioRol, Rol

@admin_bp.route('/users/<int:user_id>/delete', methods=['POST'])
@role_required('Administrador')
def users_delete(user_id):
    user = Usuario.query.get_or_404(user_id)

    # ¿El usuario es Admin? No permitir borrar si es el ÚNICO admin que queda
    ur_admin = (UsuarioRol.query
                .filter_by(id_usuario=user.id_usuario)
                .join(Rol, Rol.id_rol == UsuarioRol.id_rol)
                .filter(func.lower(Rol.nombre) == 'administrador')
                .first())
    if ur_admin:
        admins_count = (db.session.query(UsuarioRol)
                        .join(Rol, Rol.id_rol == UsuarioRol.id_rol)
                        .filter(func.lower(Rol.nombre) == 'administrador',
                                UsuarioRol.id_usuario != user.id_usuario)
                        .count())
        if admins_count == 0:
            flash('No puedes eliminar al único administrador restante.', 'warning')
            # Ajusta el redirect a tu listado de usuarios real:
            return redirect(url_for('admin.users_index'))  # o admin.dashboard

    try:
        # Elimina relaciones dependientes antes de borrar el usuario
        from ..models import Residente, PersonalTecnico, Administrador, ControlEntrega, WebAuthnCredential
        Residente.query.filter_by(id_usuario=user.id_usuario).delete()
        PersonalTecnico.query.filter_by(id_usuario=user.id_usuario).delete()
        Administrador.query.filter_by(id_usuario=user.id_usuario).delete()
        ControlEntrega.query.filter_by(created_by=user.id_usuario).delete()
        UsuarioRol.query.filter_by(id_usuario=user.id_usuario).delete()
        WebAuthnCredential.query.filter_by(user_id=user.id_usuario).delete()
        db.session.delete(user)
        db.session.commit()
        flash('Usuario eliminado correctamente.', 'success')
    except IntegrityError as e:
        db.session.rollback()
        flash(f'No se pudo eliminar por restricciones de clave foránea: {e.orig}', 'danger')
    except Exception as e:
        db.session.rollback()
        flash(f'Error al eliminar: {e}', 'danger')

    # Ajusta el redirect a tu listado real:
    return redirect(url_for('admin.users_index'))  # o admin.dashboard



@admin_bp.route('/users/<int:user_id>/edit', methods=['GET','POST'])
@role_required('Administrador')
def users_edit(user_id):
    user = Usuario.query.get_or_404(user_id)
    roles = Rol.query.order_by(Rol.nombre.asc()).all()

    if request.method == 'POST':
        username = (request.form.get('username','') or '').strip()
        correo   = (request.form.get('correo','') or '').strip()
        estado   = (request.form.get('estado','activo') or 'activo').strip().lower()
        rol_id   = request.form.get('rol_id', type=int)
        numero_cuenta = (request.form.get('numero_cuenta') or '').strip() or None
        tipo_cuenta = (request.form.get('tipo_cuenta') or '').strip() or None

        if not username or not correo or not rol_id:
            flash('Completa nombre de usuario, correo y rol.', 'danger')
            return redirect(url_for('admin.users_edit', user_id=user.id_usuario))

        # Unicidad (excluyendo al propio usuario)
        if Usuario.query.filter(Usuario.username == username, Usuario.id_usuario != user.id_usuario).first():
            flash('El nombre de usuario ya existe.', 'danger')
            return redirect(url_for('admin.users_edit', user_id=user.id_usuario))

        if Usuario.query.filter(Usuario.correo == correo, Usuario.id_usuario != user.id_usuario).first():
            flash('El correo ya está en uso.', 'danger')
            return redirect(url_for('admin.users_edit', user_id=user.id_usuario))

        if estado not in {'activo','inactivo','bloqueado'}:
            estado = 'activo'

        role = Rol.query.get(rol_id)
        if not role:
            flash('Rol inválido.', 'danger')
            return redirect(url_for('admin.users_edit', user_id=user.id_usuario))

    # Actualiza datos del usuario
        user.username = username
        user.correo   = correo
        user.estado   = estado
        # actualizar datos bancarios
        user.numero_cuenta = numero_cuenta
        user.tipo_cuenta = tipo_cuenta

        # Mapeo único usuario-rol (ajusta si en tu sistema un usuario puede tener varios roles)
        ur = UsuarioRol.query.filter_by(id_usuario=user.id_usuario).first()

        # Protección: no quitar el ÚLTIMO administrador
        def es_admin(rol_obj): 
            return (rol_obj and (rol_obj.nombre or '').lower() == 'administrador')

        if ur:
            rol_anterior = Rol.query.get(ur.id_rol)
            if es_admin(rol_anterior) and not es_admin(role):
                admins_count = (db.session.query(UsuarioRol)
                                .join(Rol, Rol.id_rol == UsuarioRol.id_rol)
                                .filter(func.lower(Rol.nombre) == 'administrador',
                                        UsuarioRol.id_usuario != user.id_usuario)
                                .count())
                if admins_count == 0:
                    flash('No puedes quitar el único rol Administrador que queda en el sistema.', 'warning')
                    return redirect(url_for('admin.users_edit', user_id=user.id_usuario))
            ur.id_rol = role.id_rol
        else:
            db.session.add(UsuarioRol(id_usuario=user.id_usuario, id_rol=role.id_rol))

        # Gestión del vínculo con departamento si el rol es Residente
        try:
            necesita_dep = (role.nombre.lower() == 'residente')
            if necesita_dep:
                id_departamento = request.form.get('id_departamento', type=int)
                tipo_residente = (request.form.get('tipo_residente') or 'propietario')
                if not id_departamento:
                    flash('Para rol Residente debes indicar ID de departamento.', 'danger')
                    return redirect(url_for('admin.users_edit', user_id=user.id_usuario))

                new_dep = Departamento.query.get(id_departamento)
                if not new_dep:
                    flash('Departamento indicado inválido.', 'danger')
                    return redirect(url_for('admin.users_edit', user_id=user.id_usuario))

                # Residente existente (si había) -> actualizar o crear según corresponda
                prev_res = Residente.query.filter_by(id_usuario=user.id_usuario).first()
                if prev_res:
                    prev_res.id_departamento = id_departamento
                    prev_res.tipo = tipo_residente
                    db.session.add(prev_res)
                else:
                    # crear registro de Residente
                    db.session.add(Residente(id_usuario=user.id_usuario, id_departamento=id_departamento, tipo=tipo_residente))

                # LIMPIAR cualquier departamento que (por inconsistencia) apunte a este usuario
                try:
                    other_deps = Departamento.query.filter(Departamento.propietario_id == user.id_usuario, Departamento.id_departamento != id_departamento).all()
                    for od in other_deps:
                        od.propietario_id = None
                        db.session.add(od)
                except Exception:
                    pass

                # asignar propietario en la tabla Departamento (nuevo)
                try:
                    new_dep.propietario_id = user.id_usuario
                    db.session.add(new_dep)
                except Exception:
                    pass
            else:
                # Si el usuario dejó de ser Residente, borrar relación Residente y limpiar propietario si apuntaba a este usuario
                prev_res = Residente.query.filter_by(id_usuario=user.id_usuario).first()
                if prev_res:
                    try:
                        old_dep = Departamento.query.get(prev_res.id_departamento)
                        if old_dep and getattr(old_dep, 'propietario_id', None) == user.id_usuario:
                            old_dep.propietario_id = None
                            db.session.add(old_dep)
                    except Exception:
                        pass
                    Residente.query.filter_by(id_usuario=user.id_usuario).delete()

            db.session.commit()
            flash('Usuario actualizado correctamente.', 'success')
            # Si tu listado está en otra ruta, cámbialo por la que uses (p.ej. 'admin.dashboard')
            return redirect(url_for('admin.users_index'))
        except IntegrityError:
            db.session.rollback()
            flash('Conflicto de unicidad. Revisa usuario/correo.', 'danger')
        except Exception as e:
            db.session.rollback()
            flash(f'No se pudo actualizar: {e}', 'danger')
        return redirect(url_for('admin.users_edit', user_id=user.id_usuario))

    # GET
    # cargar departamentos para el select (si se va a editar rol Residente)
    try:
        departamentos = Departamento.query.order_by(Departamento.id_departamento.asc()).all()
    except Exception:
        departamentos = []

    return render_template('admin/users/edit.html', user=user, roles=roles, departamentos=departamentos)



from sqlalchemy.orm import joinedload
from sqlalchemy import func

@admin_bp.route('/users', methods=['GET'])
@role_required('Administrador')
def users_index():
    # Parseo robusto (evita que '' o basura rompa el filtrado)
    raw_rol_id = request.args.get('rol_id', '')
    rol_id = int(raw_rol_id) if str(raw_rol_id).isdigit() else None

    q = (Usuario.query
         .options(joinedload(Usuario.roles))
         .order_by(Usuario.id_usuario.desc()))

    if rol_id is not None:
        q = (q.join(UsuarioRol, UsuarioRol.id_usuario == Usuario.id_usuario)
               .filter(UsuarioRol.id_rol == rol_id))

    # evita duplicados si un usuario tiene múltiples roles
    usuarios = q.distinct(Usuario.id_usuario).all()

    roles = Rol.query.order_by(Rol.nombre.asc()).all()

    # Traer departamentos para los formularios (create + edit select)
    try:
        departamentos = Departamento.query.order_by(Departamento.id_departamento.asc()).all()
    except Exception:
        departamentos = []

    return render_template('admin/users.html',
                           usuarios=usuarios,
                           roles=roles,
                           departamentos=departamentos,
                           rol_id=rol_id)   # <-- asegura pasar este valor


# =========== ACTIVOS (página separada) =========== #
from ..models import Usuario, Rol, UsuarioRol, Departamento, Residente, Activo, Edificio
# ... el resto igual ...

@admin_bp.route('/activos', methods=['GET'])
@role_required('Administrador')
def activos_index():
    activos = Activo.query.order_by(Activo.id_activo.desc()).all()
    edificios = Edificio.query.order_by(Edificio.nombre.asc()).all()
    return render_template('admin/activos.html', activos=activos, edificios=edificios)

@admin_bp.route('/activos/create', methods=['POST'])
@role_required('Administrador')
def activos_create():
    id_edificio = request.form.get('id_edificio', type=int)
    nombre      = request.form.get('nombre','').strip()
    categoria   = request.form.get('categoria','').strip()
    estado      = request.form.get('estado','operativo').strip()
    ubicacion   = request.form.get('ubicacion','').strip()

    if not nombre:
        flash('El nombre del activo es obligatorio.', 'danger')
        return redirect(url_for('admin.activos_index'))

    if not id_edificio:
        flash('Debes seleccionar un edificio.', 'danger')
        return redirect(url_for('admin.activos_index'))

    if not Edificio.query.get(id_edificio):
        flash('El edificio seleccionado no existe.', 'danger')
        return redirect(url_for('admin.activos_index'))

    try:
        a = Activo(
            id_edificio=id_edificio,
            nombre=nombre,
            categoria=categoria or None,
            estado=estado or 'operativo',
            ubicacion=ubicacion or None
        )
        db.session.add(a)
        db.session.commit()
        flash(f'Activo "{nombre}" creado.', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'No se pudo crear el activo: {e}', 'danger')

    return redirect(url_for('admin.activos_index'))

# --- Gestión simple de Edificios ---
@admin_bp.route('/edificios', methods=['GET'])
@role_required('Administrador')
def edificios_index():
    edificios = Edificio.query.order_by(Edificio.id_edificio.desc()).all()
    return render_template('admin/edificios.html', edificios=edificios)

@admin_bp.route('/edificios/create', methods=['POST'])
@role_required('Administrador')
def edificios_create():
    nombre    = request.form.get('nombre','').strip()
    direccion = request.form.get('direccion','').strip()
    if not nombre:
        flash('El nombre del edificio es obligatorio.', 'danger')
        return redirect(url_for('admin.edificios_index'))
    try:
        e = Edificio(nombre=nombre, direccion=direccion or None)
        db.session.add(e)
        db.session.commit()
        flash(f'Edificio "{nombre}" creado.', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'No se pudo crear el edificio: {e}', 'danger')
    return redirect(url_for('admin.edificios_index'))




# ===================== Incidencias (Admin) =====================

PRIORIDADES = {'baja','media','alta','critica'}
ESTADOS     = {'abierto','en_proceso','resuelto','cerrado'}

def _norm_estado(col):
    # normaliza valores guardados como "Abierto" o "En progreso" => "abierto" / "en_proceso"
    return func.replace(func.lower(col), ' ', '_')


# imports arriba del archivo
from sqlalchemy import desc, func
from sqlalchemy.orm import joinedload
from ..models import (
    TicketIncidencia, PersonalTecnico, Usuario, Rol, Residente
)

# constantes y helper (pueden ir arriba del módulo)
PRIORIDADES = {'baja','media','alta','critica'}
ESTADOS     = {'abierto','en_proceso','resuelto','cerrado'}

def _norm_estado(col):
    # normaliza valores "Abierto" / "En progreso" => "abierto"/"en_proceso"
    return func.replace(func.lower(col), ' ', '_')

@admin_bp.route('/tickets', methods=['GET'])
@role_required('Administrador')
def tickets_index():
    # Comprobación rápida: si las columnas scheduling faltan en la BD, intentar crearlas
    try:
        from sqlalchemy import inspect
        insp = inspect(db.engine)
        cols = [c['name'] for c in insp.get_columns('ticket_incidencia')]
        missing = []
        if 'scheduled_fecha' not in cols:
            missing.append('scheduled_fecha')
        if 'scheduled_hora' not in cols:
            missing.append('scheduled_hora')
        # columnas agregadas recientemente por desarrollo: costo y costo_guardado_en
        if 'costo' not in cols:
            missing.append('costo')
        if 'costo_guardado_en' not in cols:
            missing.append('costo_guardado_en')
        if missing:
            try:
                stmts = []
                if 'scheduled_fecha' in missing:
                    stmts.append('ADD COLUMN scheduled_fecha DATE NULL')
                if 'scheduled_hora' in missing:
                    stmts.append('ADD COLUMN scheduled_hora TIME NULL')
                if 'costo' in missing:
                    stmts.append('ADD COLUMN costo DECIMAL(10,2) NULL')
                if 'costo_guardado_en' in missing:
                    stmts.append('ADD COLUMN costo_guardado_en DATETIME NULL')
                alter = 'ALTER TABLE ticket_incidencia ' + ', '.join(stmts) + ';'
                db.session.execute(alter)
                db.session.commit()
                current_app.logger.info('Columnas añadidas automáticamente a ticket_incidencia: %s', ','.join(missing))
                flash('Se añadieron columnas faltantes a ticket_incidencia automáticamente.', 'info')
            except Exception:
                db.session.rollback()
                current_app.logger.exception('No se pudo crear columnas scheduled_* automáticamente; ejecuta scripts/add_ticket_schedule.sql manualmente')
                flash('Columnas scheduled_fecha/hora faltantes. Ejecuta scripts/add_ticket_schedule.sql y reinicia la app.', 'danger')
    except Exception:
        current_app.logger.exception('Error comprobando columnas de ticket_incidencia')

    # Filtros GET
    f_estado     = (request.args.get('estado', '') or '').strip().lower()
    f_prioridad  = (request.args.get('prioridad', '') or '').strip().lower()
    f_asignado   = (request.args.get('asignado', '') or '').strip()     # '' | 'sin' | <id_tecnico>
    f_usuario_id = request.args.get('usuario_id', type=int)             # id_usuario seleccionado

    # Base query de tickets
    q = TicketIncidencia.query

    # Filtro por estado (normalizado)
    if f_estado in ESTADOS:
        q = q.filter(_norm_estado(TicketIncidencia.estado) == f_estado)

    # Filtro por prioridad
    if f_prioridad in PRIORIDADES:
        q = q.filter(func.lower(TicketIncidencia.prioridad) == f_prioridad)

    # Filtro por asignación (técnico)
    if f_asignado == 'sin':
        q = q.filter(TicketIncidencia.asignado_a.is_(None))
    elif f_asignado.isdigit():
        q = q.filter(TicketIncidencia.asignado_a == int(f_asignado))

    # Filtro por usuario (dueño del ticket = residente.id_usuario)
    if f_usuario_id:
        q = (q.join(Residente, Residente.id_residente == TicketIncidencia.id_residente)
               .filter(Residente.id_usuario == f_usuario_id))

    # Trae tickets con relaciones comunes (evita N+1)
    tickets = (
        q.options(
            joinedload(TicketIncidencia.activo),                               # t.activo
            joinedload(TicketIncidencia.tecnico_asignado)
                .joinedload(PersonalTecnico.usuario),                          # t.tecnico_asignado.usuario
            joinedload(TicketIncidencia.residente)
                .joinedload(Residente.usuario)                                 # t.residente.usuario
        )
        .order_by(desc(TicketIncidencia.id_ticket))
        .all()
    )

    # Técnicos con sus usuarios y roles (para el modal "Asignar")
    tecnicos = (
        PersonalTecnico.query
        .options(
            joinedload(PersonalTecnico.usuario).joinedload(Usuario.roles)
        )
        .all()
    )

    # Usuarios que pueden ser asignables (lista completa con roles) - usaremos esto
    assignable_users = (
        Usuario.query
        .options(joinedload(Usuario.roles))
        .order_by(Usuario.username.asc())
        .all()
    )

    # Mapear usuario.id_usuario -> personal_tecnico.id_tecnico (si existe)
    user_to_tec = {}
    try:
        pts = PersonalTecnico.query.all()
        for p in pts:
            if getattr(p, 'id_usuario', None) is not None:
                user_to_tec[p.id_usuario] = p.id_tecnico
    except Exception:
        user_to_tec = {}

    # Todos los roles (para filtrar el combo de asignación por rol)
    roles = Rol.query.order_by(Rol.nombre.asc()).all()

    # Poblamos el combo de USUARIOS (residentes) para filtro superior
    usuarios = (
        Usuario.query
        .join(Residente, Residente.id_usuario == Usuario.id_usuario)
        .order_by(Usuario.username.asc())
        .all()
    )

    import json
    for t in tickets:
        try:
            t.fotos_list = json.loads(t.fotos) if t.fotos else []
        except Exception:
            t.fotos_list = []

    return render_template(
        'admin/tickets/index.html',
        tickets=tickets,
        tecnicos=tecnicos,
        assignable_users=assignable_users,
        user_to_tec=user_to_tec,
        roles=roles,                 # para el filtro "Rol → Usuario" del modal
        usuarios=usuarios,          # para el filtro de usuarios arriba de la tabla
        f_estado=f_estado,
        f_prioridad=f_prioridad,
        f_asignado=f_asignado,
        f_usuario_id=f_usuario_id
    )

PRIORIDADES = {'baja','media','alta','critica'}
ESTADOS     = {'abierto','en_proceso','resuelto','cerrado'}  # ajusta a lo que tengas en BD

@admin_bp.route('/tickets/<int:ticket_id>/update', methods=['POST'])
@role_required('Administrador')
def tickets_update(ticket_id):
    from ..models import Usuario  # por si no estaba importado arriba
    from ..utils import send_mail # usa tu helper existente

    t = TicketIncidencia.query.get_or_404(ticket_id)

    # Normaliza a minúsculas (tu app usa: abierto, en_proceso, resuelto, cerrado)
    prioridad = (request.form.get('prioridad','') or '').strip().lower()
    estado    = (request.form.get('estado','') or '').strip().lower()
    asig_val  = (request.form.get('asignado_a','') or '').strip()

    PRIORIDADES = {'baja','media','alta','critica'}
    ESTADOS     = {'abierto','en_proceso','resuelto','cerrado'}

    if prioridad not in PRIORIDADES:
        flash('Prioridad inválida.', 'danger')
        return redirect(url_for('admin.tickets_index'))
    if estado not in ESTADOS:
        flash('Estado inválido.', 'danger')
        return redirect(url_for('admin.tickets_index'))

    # Guardar quién tocó el ticket (si tienes mapeo Administrador)
    admin = Administrador.query.filter_by(id_usuario=current_user.id_usuario).first()
    if admin:
        t.id_admin = admin.id_admin

    # Asignación de técnico (opcional). Soportamos dos valores de select:
    # - un id_tecnico existente (int)
    # - o 'user:<id_usuario>' cuando elegimos un usuario que aún no tiene fila en personal_tecnico
    prev_asignado = t.asignado_a
    if asig_val == '':
        t.asignado_a = None
    else:
        try:
            if str(asig_val).startswith('user:'):
                # crear o reutilizar PersonalTecnico para ese usuario
                try:
                    id_usuario_sel = int(asig_val.split(':', 1)[1])
                except Exception:
                    flash('Usuario técnico inválido.', 'danger')
                    return redirect(url_for('admin.tickets_index'))
                personal = PersonalTecnico.query.filter_by(id_usuario=id_usuario_sel).first()
                if not personal:
                    # crear registro temporal/definitivo para soportar la FK
                    personal = PersonalTecnico(id_usuario=id_usuario_sel)
                    db.session.add(personal)
                    db.session.flush()
                t.asignado_a = personal.id_tecnico
            else:
                id_tecnico = int(asig_val)
                if not PersonalTecnico.query.get(id_tecnico):
                    flash('El técnico seleccionado no existe.', 'danger')
                    return redirect(url_for('admin.tickets_index'))
                t.asignado_a = id_tecnico
        except ValueError:
            flash('Técnico inválido.', 'danger')
            return redirect(url_for('admin.tickets_index'))

    # Programación: recoger fecha y hora desde el formulario (opcional)
    scheduled_fecha_raw = (request.form.get('scheduled_fecha') or '').strip() or None
    scheduled_hora_raw  = (request.form.get('scheduled_hora') or '').strip() or None
    try:
        if scheduled_fecha_raw:
            try:
                t.scheduled_fecha = dt.date.fromisoformat(scheduled_fecha_raw)
            except Exception:
                t.scheduled_fecha = None
        else:
            t.scheduled_fecha = None

        if scheduled_hora_raw:
            try:
                # time.fromisoformat supports HH:MM or HH:MM:SS
                t.scheduled_hora = dt.time.fromisoformat(scheduled_hora_raw)
            except Exception:
                t.scheduled_hora = None
        else:
            t.scheduled_hora = None
    except Exception:
        # no bloquear el flujo por parseo
        t.scheduled_fecha = None
        t.scheduled_hora = None

    # Detectar cambio de estado
    estado_anterior = (t.estado or '').lower()
    t.prioridad = prioridad
    t.estado    = estado

    # Nota: el costo NO puede ser fijado ni editado por administradores desde este formulario.
    # El registro del costo lo realiza exclusivamente el técnico asignado a través
    # de la ruta POST /tickets/<id>/set-cost, que valida escritura única.

    try:
        db.session.commit()
        # registrar historial de cambio de estado (si cambió)
        try:
            if estado_anterior != estado:
                ticket_history.add_ticket_state_change(
                    ticket_id=t.id_ticket,
                    old_state=estado_anterior,
                    new_state=estado,
                    changed_by_id=getattr(current_user, 'id_usuario', None),
                    changed_by_username=getattr(current_user, 'username', None)
                )
        except Exception:
            current_app.logger.exception('Error registrando historial de ticket')

        # Notificar al técnico asignado si la asignación cambió a un técnico válido
        try:
            if prev_asignado != t.asignado_a and t.asignado_a:
                tech = PersonalTecnico.query.options(joinedload(PersonalTecnico.usuario)).get(t.asignado_a)
                if tech and getattr(tech, 'usuario', None) and getattr(tech.usuario, 'correo', None):
                    to = tech.usuario.correo
                    ticket_link = (request.url_root or '').rstrip('/') + url_for('admin.tickets_index')
                    asunto = f'Nueva asignación: Ticket #{t.id_ticket} — {t.titulo}'
                    ubic = (t.activo.nombre if getattr(t, 'activo', None) else 'Ubicación no especificada')
                    # include scheduled date/time in the email if present
                    sched_line = ''
                    try:
                        if t.scheduled_fecha:
                            sched_line += t.scheduled_fecha.isoformat()
                        if t.scheduled_hora:
                            sched_line += (' ' + t.scheduled_hora.strftime('%H:%M'))
                    except Exception:
                        sched_line = ''

                    cuerpo = f'''
                        <p>Hola {tech.usuario.username},</p>
                        <p>Se te ha asignado el ticket <b>#{t.id_ticket}</b> con título <i>{t.titulo}</i>.</p>
                        <ul>
                          <li><b>Ubicación:</b> {ubic}</li>
                          <li><b>Prioridad:</b> {t.prioridad or '—'}</li>
                          <li><b>Estado:</b> {t.estado or '—'}</li>
                        </ul>
                    '''
                    if sched_line:
                        cuerpo += f"<p><b>Programado para:</b> {sched_line}</p>"
                    cuerpo += f"<p>Puedes ver la lista de incidencias aquí: <a href=\"{ticket_link}\">{ticket_link}</a></p>\n<p>Saludos.</p>"
                    try:
                        ok_mail, reason = send_mail(subject=asunto, recipients=[to], html=cuerpo)
                        if not ok_mail:
                            current_app.logger.warning('No se pudo enviar correo al técnico %s: %s', to, reason)
                    except Exception:
                        current_app.logger.exception('Error enviando correo al técnico asignado')
                    # Además: crear un Anuncio dirigido SOLO al técnico asignado con info y horario
                    try:
                        from ..models import Anuncio
                        tech_user_id = None
                        try:
                            tech_user_id = tech.id_usuario if getattr(tech, 'id_usuario', None) else (tech.usuario.id_usuario if getattr(tech, 'usuario', None) else None)
                        except Exception:
                            tech_user_id = None

                        if tech_user_id:
                            # construir título y contenido del anuncio
                            sched_text = ''
                            try:
                                if t.scheduled_fecha:
                                    sched_text += t.scheduled_fecha.isoformat()
                                if t.scheduled_hora:
                                    sched_text += (' ' + t.scheduled_hora.strftime('%H:%M'))
                            except Exception:
                                sched_text = ''

                            titulo_a = f'Asignación Ticket #{t.id_ticket} — {t.titulo}'
                            contenido_a = f"""
                                <p>Hola,</p>
                                <p>Te han asignado el ticket <b>#{t.id_ticket}</b>:</p>
                                <ul>
                                  <li><b>Título:</b> {t.titulo}</li>
                                  <li><b>Ubicación:</b> {t.activo.nombre if getattr(t, 'activo', None) else '-'}</li>
                                  <li><b>Prioridad:</b> {t.prioridad or '-'}</li>
                                  <li><b>Estado:</b> {t.estado or '-'}</li>
                                </ul>
                                """
                            if sched_text:
                                contenido_a += f"<p><b>Programado para:</b> {sched_text}</p>"
                            contenido_a += f"<p>Puedes ver la incidencia en el panel de técnicos.</p>"

                            a = Anuncio(id_admin=(admin.id_admin if admin else None), titulo=titulo_a, contenido=contenido_a, dirigido_a=f'user:{tech_user_id}', id_ticket=t.id_ticket)
                            try:
                                db.session.add(a)
                                db.session.commit()
                            except Exception:
                                db.session.rollback()
                                current_app.logger.exception('Error creando anuncio para técnico asignado')
                    except Exception:
                        current_app.logger.exception('Error preparando anuncio para técnico asignado')
        except Exception:
            current_app.logger.exception('Error procesando notificación a técnico asignado')
        except Exception:
            current_app.logger.exception('Error registrando historial de ticket')
    except Exception as e:
        # Detectar errores de integridad relacionados con la clave foránea
        db.session.rollback()
        msg = str(e) or ''
        if ('fk_tk_rol' in msg) or ('REFERENCES `rol`' in msg) or ('foreign key constraint fails' in msg.lower()):
            # Mensaje más amigable y log con detalle. Proporcionamos un script SQL sugerido
            current_app.logger.exception('IntegrityError: posible mismatch en FK de ticket_incidencia.asignado_a (espera rol vs personal_tecnico)')
            flash('No se pudo actualizar: error de integridad por la relación de la columna "asignado_a". Parece que la columna está vinculada a la tabla "rol" en la base de datos mientras que la aplicación espera referenciar "personal_tecnico". Revisa el archivo scripts/fix_ticket_asignado_fk.sql y realiza la migración en la base de datos (haz backup antes).', 'danger')
        else:
            current_app.logger.exception('Error actualizando ticket')
            flash(f'No se pudo actualizar: {e}', 'danger')
        return redirect(url_for('admin.tickets_index'))

    # Enviar correo SOLO si cambió el estado
    if estado_anterior != estado:
        # Obtener correo del residente de forma robusta
        email_residente = None
        try:
            # Intentamos resolver desde la relación actualizada en DB
            if getattr(t, 'id_residente', None):
                res = Residente.query.get(t.id_residente)
            else:
                res = getattr(t, 'residente', None)

            if res:
                # Preferir la relación residente.usuario si está cargada
                if getattr(res, 'usuario', None) and getattr(res.usuario, 'correo', None):
                    email_residente = res.usuario.correo
                else:
                    # Intentar obtener Usuario por id_usuario del residente
                    if getattr(res, 'id_usuario', None):
                        u = Usuario.query.get(res.id_usuario)
                        email_residente = getattr(u, 'correo', None)
        except Exception:
            current_app.logger.exception('Error obteniendo correo del residente para notificación')
            email_residente = None

        if email_residente:
            nice_estado = estado.replace('_', ' ').title()       # "En Proceso"
            nice_prev   = estado_anterior.replace('_', ' ').title() if estado_anterior else '—'
            nice_prio   = prioridad.title()                      # "Alta"

            asunto = f'Actualización de tu ticket #{t.id_ticket}: {nice_estado}'
            cuerpo = f'''
                <p>Hola,</p>
                <p>Tu ticket <b>#{t.id_ticket}</b> (<i>{t.titulo}</i>) cambió de estado.</p>
                <ul>
                  <li><b>Estado anterior:</b> {nice_prev}</li>
                  <li><b>Estado actual:</b> {nice_estado}</li>
                  <li><b>Prioridad:</b> {nice_prio}</li>
                </ul>
                <p>Puedes revisar el detalle entrando a tu panel de residente.</p>
                <p style="color:#6c757d;font-size:12px">Este es un mensaje automático, no respondas a este correo.</p>
            '''

            try:
                ok_mail, reason_mail = send_mail(
                    subject=asunto,
                    recipients=[email_residente],
                    html=cuerpo
                )
                if not ok_mail:
                    flash(f'Ticket actualizado, pero no se pudo enviar el correo al residente: {reason_mail}', 'warning')
            except Exception:
                current_app.logger.exception('Error enviando correo al residente')
                flash('Ticket actualizado, pero falló el envío del correo al residente.', 'warning')
        else:
            # No pudimos resolver el email; lo registramos en logs pero evitamos mostrar un mensaje confuso al usuario
            current_app.logger.info('Notificación de ticket: no se obtuvo correo del residente para ticket %s', t.id_ticket)

    flash(f'Ticket #{t.id_ticket} actualizado.', 'success')
    return redirect(url_for('admin.tickets_index'))


@admin_bp.route('/tickets/<int:ticket_id>/history', methods=['GET'])
@role_required('Administrador')
def tickets_history(ticket_id):
    try:
        hist = ticket_history.get_ticket_history(ticket_id)
        return jsonify({'ok': True, 'ticket_id': ticket_id, 'history': hist})
    except Exception:
        current_app.logger.exception('Error obteniendo historial de ticket')
        return jsonify({'ok': False, 'error': 'internal error'}), 500


@admin_bp.route('/tickets/<int:ticket_id>/change-state', methods=['POST'])
@role_required('Tecnico')
def tickets_change_state(ticket_id):
    """Permite al técnico asignado cambiar SOLO el estado del ticket.
    Verifica que el usuario actual corresponde al personal_tecnico asignado.
    """
    from ..models import PersonalTecnico
    t = TicketIncidencia.query.get_or_404(ticket_id)
    # buscar personal_tecnico vinculado al current_user
    try:
        pt = PersonalTecnico.query.filter_by(id_usuario=current_user.id_usuario).first()
    except Exception:
        pt = None

    if not pt or t.asignado_a != pt.id_tecnico:
        flash('No estás autorizado para cambiar el estado de este ticket.', 'danger')
        return redirect(url_for('admin.comunicados_anuncios'))

    nuevo = (request.form.get('estado') or '').strip().lower()
    if nuevo not in {'abierto','en_proceso','resuelto','cerrado'}:
        flash('Estado inválido.', 'danger')
        return redirect(url_for('admin.comunicados_anuncios'))

    estado_anterior = (t.estado or '').lower()
    t.estado = nuevo
    try:
        db.session.commit()
        # registrar historial
        try:
            ticket_history.add_ticket_state_change(
                ticket_id=t.id_ticket,
                old_state=estado_anterior,
                new_state=nuevo,
                changed_by_id=getattr(current_user, 'id_usuario', None),
                changed_by_username=getattr(current_user, 'username', None)
            )
        except Exception:
            current_app.logger.exception('Error registrando historial desde técnico')
        flash(f'Stado del ticket #{t.id_ticket} actualizado a {nuevo}.', 'success')
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception('Error actualizando estado desde técnico: %s', e)
        flash('No se pudo actualizar el estado.', 'danger')

    return redirect(url_for('admin.comunicados_anuncios'))


@admin_bp.route('/tickets/<int:ticket_id>/set-cost', methods=['POST'])
@role_required('Tecnico')
def tickets_set_cost(ticket_id):
    """Permite al técnico asignado fijar un costo una sola vez.
    Verifica identidad del técnico y que el campo costo esté vacío antes de escribirlo.
    """
    from ..models import PersonalTecnico
    t = TicketIncidencia.query.get_or_404(ticket_id)

    # validar técnico actual
    try:
        pt = PersonalTecnico.query.filter_by(id_usuario=current_user.id_usuario).first()
    except Exception:
        pt = None

    if not pt or t.asignado_a != pt.id_tecnico:
        flash('No estás autorizado para fijar el costo de este ticket.', 'danger')
        return redirect(url_for('admin.tickets_mis'))

    # No permitir reescritura por técnicos
    if getattr(t, 'costo', None) is not None:
        flash('El costo ya fue registrado y no puede modificarse desde el panel de técnico.', 'warning')
        return redirect(url_for('admin.tickets_mis'))

    costo_raw = (request.form.get('costo') or '').strip()
    if not costo_raw:
        flash('Debes indicar un valor de costo.', 'danger')
        return redirect(url_for('admin.tickets_mis'))

    try:
        val = Decimal(costo_raw)
        if val < 0:
            flash('El costo debe ser un número mayor o igual a 0.', 'danger')
            return redirect(url_for('admin.tickets_mis'))
        t.costo = val
        try:
            t.costo_guardado_en = dt.datetime.utcnow()
        except Exception:
            pass
        db.session.commit()
        # opcional: registrar evento en ticket_history
        try:
            ticket_history.add_ticket_state_change(
                ticket_id=t.id_ticket,
                old_state='costo_no_registrado',
                new_state=f'costo_registrado:{str(val)}',
                changed_by_id=getattr(current_user, 'id_usuario', None),
                changed_by_username=getattr(current_user, 'username', None)
            )
        except Exception:
            current_app.logger.exception('Error registrando historial de costo')

        flash(f'Costo de {val} registrado para ticket #{t.id_ticket}.', 'success')
    except Exception:
        db.session.rollback()
        flash('Formato de costo inválido.', 'danger')

    return redirect(url_for('admin.tickets_mis'))


@admin_bp.route('/tickets/mis', methods=['GET'])
@role_required('Tecnico')
def tickets_mis():
    """Muestra el listado de tickets en el mismo formato que el admin, pero filtrado a los tickets asignados al técnico actual."""
    from sqlalchemy.orm import joinedload
    try:
        from ..models import PersonalTecnico, TicketIncidencia, Usuario, Rol, UsuarioRol, Residente, Activo
        pt = PersonalTecnico.query.filter_by(id_usuario=getattr(current_user, 'id_usuario', None)).first()
    except Exception:
        pt = None

    # Construir lista de posibles identificadores de asignación que representan "yo".
    # Caso ideal: asignado_a == pt.id_tecnico. Datos legacy: asignado_a puede ser id_usuario.
    possible_assigned = []
    try:
        if pt and getattr(pt, 'id_tecnico', None) is not None:
            possible_assigned.append(pt.id_tecnico)
    except Exception:
        pass

    try:
        uid = getattr(current_user, 'id_usuario', None)
        if uid is not None and uid not in possible_assigned:
            # incluir como fallback (si la columna almacenó id_usuario en lugar de id_tecnico)
            possible_assigned.append(uid)
    except Exception:
        pass

    if not possible_assigned:
        # No hay forma de relacionar este usuario a un técnico conocido -> mostrar aviso y redirigir
        flash('No se encontró el perfil de técnico para tu usuario (ni id_tecnico ni id_usuario vinculados).', 'warning')
        return redirect(url_for('admin.dashboard'))

    # Base query: tickets cuya columna asignado_a coincide con alguno de los identificadores válidos
    q = TicketIncidencia.query.filter(TicketIncidencia.asignado_a.in_(possible_assigned))

    # Trae tickets con relaciones comunes (evita N+1)
    tickets = (
        q.options(
            joinedload(TicketIncidencia.activo),
            joinedload(TicketIncidencia.tecnico_asignado).joinedload(PersonalTecnico.usuario),
            joinedload(TicketIncidencia.residente).joinedload(Residente.usuario)
        )
        .order_by(desc(TicketIncidencia.id_ticket))
        .all()
    )

    # Técnicos con sus usuarios y roles (para el modal "Asignar")
    tecnicos = (
        PersonalTecnico.query
        .options(joinedload(PersonalTecnico.usuario).joinedload(Usuario.roles))
        .all()
    )

    assignable_users = (
        Usuario.query
        .options(joinedload(Usuario.roles))
        .order_by(Usuario.username.asc())
        .all()
    )

    # Mapear usuario.id_usuario -> personal_tecnico.id_tecnico (si existe)
    user_to_tec = {}
    try:
        pts = PersonalTecnico.query.all()
        for p in pts:
            if getattr(p, 'id_usuario', None) is not None:
                user_to_tec[p.id_usuario] = p.id_tecnico
    except Exception:
        user_to_tec = {}

    roles = Rol.query.order_by(Rol.nombre.asc()).all()

    usuarios = (
        Usuario.query
        .join(Residente, Residente.id_usuario == Usuario.id_usuario)
        .order_by(Usuario.username.asc())
        .all()
    )

    import json
    for t in tickets:
        try:
            t.fotos_list = json.loads(t.fotos) if t.fotos else []
        except Exception:
            t.fotos_list = []

    # Pasamos filtros vacíos para mantener compatibilidad con la plantilla
    f_estado = ''
    f_prioridad = ''
    f_asignado = str(pt.id_tecnico)
    f_usuario_id = None

    return render_template(
        'admin/tickets/index.html',
        tickets=tickets,
        tecnicos=tecnicos,
        assignable_users=assignable_users,
        user_to_tec=user_to_tec,
        roles=roles,
        usuarios=usuarios,
        f_estado=f_estado,
        f_prioridad=f_prioridad,
        f_asignado=f_asignado,
        f_usuario_id=f_usuario_id
    )


@admin_bp.route('/tickets/<int:ticket_id>/history/view', methods=['GET'])
@role_required('Administrador')
def tickets_history_view(ticket_id):
    """Render a simple HTML page with the ticket history (admin view)."""
    try:
        hist = ticket_history.get_ticket_history(ticket_id) or []
    except Exception:
        current_app.logger.exception('Error leyendo historial de ticket (admin view)')
        hist = []
    # convert ts (ISO UTC like 2025-10-15T12:34:56Z) to UTC-4 display string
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
    return render_template('admin/tickets/history.html', ticket_id=ticket_id, history=hist)


# =============== ROLES (Admin) ===============

@admin_bp.route('/roles', methods=['GET'])
@role_required('Administrador')
def roles_index():
    roles = Rol.query.order_by(Rol.nombre.asc()).all()
    return render_template('admin/roles/index.html', roles=roles)

@admin_bp.route('/roles/create', methods=['POST'])
@role_required('Administrador')
def roles_create():
    nombre = (request.form.get('nombre', '') or '').strip()
    descripcion = (request.form.get('descripcion', '') or '').strip()
    costo_raw = (request.form.get('costo') or '').strip()

    if not nombre:
        flash('El nombre del rol es obligatorio.', 'danger')
        return redirect(url_for('admin.roles_index'))

    if len(nombre) > 50:
        flash('El nombre del rol no debe exceder 50 caracteres.', 'danger')
        return redirect(url_for('admin.roles_index'))

    try:
        r = Rol(nombre=nombre, descripcion=descripcion or None)
        # manejar costo opcional
        if costo_raw != '':
            try:
                val = Decimal(costo_raw)
                if val < 0:
                    flash('El costo debe ser mayor o igual a 0.', 'danger')
                    return redirect(url_for('admin.roles_index'))
                r.costo = val
            except Exception:
                flash('Formato de costo inválido.', 'danger')
                return redirect(url_for('admin.roles_index'))

        db.session.add(r)
        db.session.commit()
        flash(f'Rol "{nombre}" creado correctamente.', 'success')
    except IntegrityError:
        db.session.rollback()
        flash('Ya existe un rol con ese nombre (único).', 'warning')
    except Exception as e:
        db.session.rollback()
        flash(f'No se pudo crear el rol: {e}', 'danger')

    return redirect(url_for('admin.roles_index'))


@admin_bp.route('/roles/<int:id_rol>/edit', methods=['GET', 'POST'])
@role_required('Administrador')
def roles_edit(id_rol):
    r = Rol.query.get_or_404(id_rol)
    if request.method == 'POST':
        nombre = (request.form.get('nombre', '') or '').strip()
        descripcion = (request.form.get('descripcion', '') or '').strip()
        costo_raw = (request.form.get('costo') or '').strip()

        if not nombre:
            flash('El nombre del rol es obligatorio.', 'danger')
            return redirect(url_for('admin.roles_edit', id_rol=id_rol))
        if len(nombre) > 50:
            flash('El nombre del rol no debe exceder 50 caracteres.', 'danger')
            return redirect(url_for('admin.roles_edit', id_rol=id_rol))

        try:
            r.nombre = nombre
            r.descripcion = descripcion or None
            # costo opcional
            if costo_raw != '':
                try:
                    val = Decimal(costo_raw)
                    if val < 0:
                        flash('El costo debe ser mayor o igual a 0.', 'danger')
                        return redirect(url_for('admin.roles_edit', id_rol=id_rol))
                    r.costo = val
                except Exception:
                    flash('Formato de costo inválido.', 'danger')
                    return redirect(url_for('admin.roles_edit', id_rol=id_rol))
            else:
                r.costo = None

            db.session.commit()
            flash('Rol actualizado.', 'success')
        except IntegrityError:
            db.session.rollback()
            flash('Ya existe un rol con ese nombre (único).', 'warning')
        except Exception as e:
            db.session.rollback()
            flash(f'Error actualizando rol: {e}', 'danger')
        return redirect(url_for('admin.roles_index'))

    return render_template('admin/roles/edit.html', rol=r)



#areas comunes:
import re
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload
from ..extensions import db
from ..utils import role_required
from ..models import AreaComun, Edificio

ESTADOS_AREA = {'disponible', 'ocupado', 'fuera_de_servicio'}
HORA_RE = re.compile(r'^\d{2}:\d{2}\s*-\s*\d{2}:\d{2}$')  # "08:00-20:00"

def _valid_horario(s: str) -> bool:
    s = (s or '').strip()
    return (not s) or bool(HORA_RE.match(s))


@admin_bp.route('/areas', methods=['GET'])
@role_required('Administrador')
def areas_index():
    edificios = Edificio.query.order_by(Edificio.nombre.asc()).all()
    areas = (
        AreaComun.query
        .options(joinedload(AreaComun.edificio))
        .order_by(AreaComun.id_area.desc())
        .all()
    )
    # Sugerencias de tipos (libre: puedes escribir otro)
    tipos_sugeridos = ['gimnasio','piscina','cancha','sala_de_juegos','terraza','parrillero','salon_multiuso','otro']

    return render_template('admin/areas/index.html',
                           areas=areas,
                           edificios=edificios,
                           tipos_sugeridos=tipos_sugeridos,
                           ESTADOS_AREA=ESTADOS_AREA)


# =========== Departamentos (Admin CRUD) =========== #
@admin_bp.route('/departamentos', methods=['GET'])
@role_required('Administrador')
def departamentos_index():
    edificios = Edificio.query.order_by(Edificio.nombre.asc()).all()
    deps = Departamento.query.order_by(Departamento.id_departamento.desc()).all()
    return render_template('admin/departamentos.html', departamentos=deps, edificios=edificios)

@admin_bp.route('/departamentos/create', methods=['POST'])
@role_required('Administrador')
def departamentos_create():
    try:
        id_edificio = request.form.get('id_edificio', type=int)
        numero = (request.form.get('numero', '') or '').strip()
        piso = request.form.get('piso')
        metros2 = request.form.get('metros2')
        alquiler = request.form.get('alquiler')          # 🆕 nuevo campo
        mantenimiento = request.form.get('mantenimiento')  # 🆕 nuevo campo
        estado = (request.form.get('estado', 'desocupado') or 'desocupado').strip().lower()

        if not id_edificio or not numero:
            flash('Completa edificio y número.', 'danger')
            return redirect(url_for('admin.departamentos_index'))

        if estado not in {'ocupado', 'desocupado', 'mantenimiento'}:
            estado = 'desocupado'

        if not Edificio.query.get(id_edificio):
            flash('Edificio inválido.', 'danger')
            return redirect(url_for('admin.departamentos_index'))

        d = Departamento(id_edificio=id_edificio, numero=numero, piso=piso or None)

        # optional numeric fields
        try:
            d.metros2 = float(metros2) if metros2 not in (None, '') else None
        except Exception:
            d.metros2 = None

        try:
            d.alquiler = float(alquiler) if alquiler not in (None, '') else None
        except Exception:
            d.alquiler = None

        try:
            d.mantenimiento = float(mantenimiento) if mantenimiento not in (None, '') else None
        except Exception:
            d.mantenimiento = None

        d.estado = estado
        db.session.add(d)
        db.session.commit()
        flash('Departamento creado.', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error creando departamento: {e}', 'danger')
    return redirect(url_for('admin.departamentos_index'))



@admin_bp.route('/departamentos/<int:dep_id>/edit', methods=['GET', 'POST'])
@role_required('Administrador')
def departamentos_edit(dep_id):
    d = Departamento.query.get_or_404(dep_id)
    if request.method == 'POST':
        try:
            id_edificio = request.form.get('id_edificio', type=int)
            numero = (request.form.get('numero', '') or '').strip()
            piso = request.form.get('piso')
            metros2 = request.form.get('metros2')
            alquiler = request.form.get('alquiler')           # 🆕 nuevo campo
            mantenimiento = request.form.get('mantenimiento') # 🆕 nuevo campo
            estado = (request.form.get('estado', 'desocupado') or 'desocupado').strip().lower()

            if not id_edificio or not numero:
                flash('Completa edificio y número.', 'danger')
                return redirect(url_for('admin.departamentos_edit', dep_id=dep_id))

            d.id_edificio = id_edificio
            d.numero = numero
            d.piso = piso or None

            # valores numéricos opcionales
            try:
                d.metros2 = float(metros2) if metros2 not in (None, '') else None
            except Exception:
                d.metros2 = None

            try:
                d.alquiler = float(alquiler) if alquiler not in (None, '') else None
            except Exception:
                d.alquiler = None

            try:
                d.mantenimiento = float(mantenimiento) if mantenimiento not in (None, '') else None
            except Exception:
                d.mantenimiento = None

            if estado not in {'ocupado', 'desocupado', 'mantenimiento'}:
                estado = 'desocupado'
            d.estado = estado

            db.session.commit()
            flash('Departamento actualizado.', 'success')
            return redirect(url_for('admin.departamentos_index'))

        except Exception as e:
            db.session.rollback()
            flash(f'Error actualizando departamento: {e}', 'danger')
            return redirect(url_for('admin.departamentos_edit', dep_id=dep_id))

    edificios = Edificio.query.order_by(Edificio.nombre.asc()).all()
    return render_template('admin/departamentos/edit.html', departamento=d, edificios=edificios)

@admin_bp.route('/departamentos/<int:dep_id>/delete', methods=['POST'])
@role_required('Administrador')
def departamentos_delete(dep_id):
    d = Departamento.query.get_or_404(dep_id)
    try:
        db.session.delete(d)
        db.session.commit()
        flash('Departamento eliminado.', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'No se pudo eliminar: {e}', 'danger')
    return redirect(url_for('admin.departamentos_index'))

@admin_bp.route('/areas/create', methods=['POST'])
@role_required('Administrador')
def areas_create():
    id_edificio = request.form.get('id_edificio', type=int)
# Después (respeta mayúsculas/minúsculas que escriba el admin)
    tipo = (request.form.get('tipo','') or '').strip()
    nombre      = (request.form.get('nombre','') or '').strip()
    capacidad   = request.form.get('capacidad', type=int)
    horario     = (request.form.get('horario','') or '').strip()
    estado      = (request.form.get('estado','disponible') or 'disponible').strip().lower()

    if not id_edificio or not tipo or not nombre:
        flash('Debes completar edificio, tipo y nombre.', 'danger')
        return redirect(url_for('admin.areas_index'))

    if capacidad is not None and capacidad < 0:
        flash('La capacidad no puede ser negativa.', 'danger')
        return redirect(url_for('admin.areas_index'))

    if not _valid_horario(horario):
        flash('Formato de horario inválido. Usa "HH:MM-HH:MM" (ej: 08:00-20:00).', 'danger')
        return redirect(url_for('admin.areas_index'))

    if estado not in ESTADOS_AREA:
        estado = 'disponible'

    if not Edificio.query.get(id_edificio):
        flash('El edificio indicado no existe.', 'danger')
        return redirect(url_for('admin.areas_index'))

    try:
        a = AreaComun(
            id_edificio=id_edificio,
            tipo=tipo,
            nombre=nombre,
            capacidad=capacidad,
            horario=horario or None,
            estado=estado,
            costo = (Decimal(request.form.get('costo')) if (request.form.get('costo') not in (None, '') ) else None)
        )
        db.session.add(a)
        db.session.commit()
        flash('Área creada correctamente.', 'success')
    except IntegrityError:
        db.session.rollback()
        flash('Ya existe un área con ese nombre en el edificio (único).', 'warning')
    except Exception as e:
        db.session.rollback()
        flash(f'No se pudo crear el área: {e}', 'danger')

    return redirect(url_for('admin.areas_index'))

@admin_bp.route('/areas/<int:area_id>/update', methods=['POST'])
@role_required('Administrador')
def areas_update(area_id):
    a = AreaComun.query.get_or_404(area_id)

    id_edificio = request.form.get('id_edificio', type=int)
# Después (respeta mayúsculas/minúsculas que escriba el admin)
    tipo = (request.form.get('tipo','') or '').strip()
    nombre      = (request.form.get('nombre','') or '').strip()
    capacidad   = request.form.get('capacidad', type=int)
    horario     = (request.form.get('horario','') or '').strip()
    estado      = (request.form.get('estado','disponible') or 'disponible').strip().lower()

    if not id_edificio or not tipo or not nombre:
        flash('Debes completar edificio, tipo y nombre.', 'danger')
        return redirect(url_for('admin.areas_index'))

    if capacidad is not None and capacidad < 0:
        flash('La capacidad no puede ser negativa.', 'danger')
        return redirect(url_for('admin.areas_index'))

    if not _valid_horario(horario):
        flash('Formato de horario inválido. Usa "HH:MM-HH:MM".', 'danger')
        return redirect(url_for('admin.areas_index'))

    if estado not in ESTADOS_AREA:
        estado = 'disponible'

    if not Edificio.query.get(id_edificio):
        flash('El edificio indicado no existe.', 'danger')
        return redirect(url_for('admin.areas_index'))

    try:
        a.id_edificio = id_edificio
        a.tipo        = tipo
        a.nombre      = nombre
        a.capacidad   = capacidad
        a.horario     = horario or None
        a.estado      = estado
        # costo opcional
        try:
            costo_raw = request.form.get('costo')
            a.costo = Decimal(costo_raw) if (costo_raw not in (None, '')) else None
        except Exception:
            a.costo = None

        db.session.commit()
        flash('Área actualizada.', 'success')
    except IntegrityError:
        db.session.rollback()
        flash('Conflicto de unicidad (nombre por edificio).', 'warning')
    except Exception as e:
        db.session.rollback()
        flash(f'No se pudo actualizar: {e}', 'danger')

    return redirect(url_for('admin.areas_index'))


@admin_bp.route('/areas/<int:area_id>/delete', methods=['POST'])
@role_required('Administrador')
def areas_delete(area_id):
    a = AreaComun.query.get_or_404(area_id)
    try:
        db.session.delete(a)
        db.session.commit()
        flash('Área eliminada.', 'success')
    except IntegrityError as e:
        db.session.rollback()
        flash(f'No se pudo eliminar por restricciones (¿reservas vinculadas?): {e.orig}', 'danger')
    except Exception as e:
        db.session.rollback()
        flash(f'Error al eliminar: {e}', 'danger')
    return redirect(url_for('admin.areas_index'))



#ver reservas
from sqlalchemy.orm import joinedload
from ..models import Reserva, AreaComun, Residente, Usuario
from ..models import PagoPersonal

ESTADOS_RESERVA = {'pendiente','confirmada','cancelada','usada'}

@admin_bp.route('/reservas', methods=['GET'])
@role_required('Administrador')
def reservas_index():
    # Filtros GET (estado, usuario, mes, rango de fechas)
    f_estado = (request.args.get('estado', '') or '').strip().lower()

    raw_rol_id = request.args.get('rol_id', '')
    rol_id = int(raw_rol_id) if str(raw_rol_id).isdigit() else None

    f_usuario_id = request.args.get('usuario_id', type=int)

    month = (request.args.get('month') or '').strip()  # formato YYYY-MM
    start_date_raw = (request.args.get('start_date') or '').strip()
    end_date_raw = (request.args.get('end_date') or '').strip()

    # Base query con relaciones para evitar N+1
    q = (Reserva.query
         .options(
             joinedload(Reserva.area),
             joinedload(Reserva.residente).joinedload(Residente.usuario)
         ))

    # Filtrar por rol (si se pasó) y por usuario. Para evitar joins duplicados
    # unimos la tabla Residente SOLO una vez cuando sea necesario.
    user_ids = None
    try:
        if rol_id is not None:
            # obtener ids de usuario que tengan ese rol
            user_ids = [u.id_usuario for u in (Usuario.query
                                               .join(UsuarioRol, UsuarioRol.id_usuario == Usuario.id_usuario)
                                               .filter(UsuarioRol.id_rol == rol_id)
                                               .all())]
            if not user_ids:
                # Si no hay usuarios con ese rol, dejamos una condición falsa para no devolver nada
                q = q.filter(False)
    except Exception:
        current_app.logger.exception('Error aplicando filtro por rol en reservas_index')

    # Si necesitamos filtrar por rol (user_ids) o por usuario individual, hacemos una única join a Residente
    need_join_residente = False
    if user_ids:
        need_join_residente = True
    if f_usuario_id:
        need_join_residente = True

    try:
        if need_join_residente:
            q = q.join(Residente, Residente.id_residente == Reserva.id_reserva)

        if user_ids:
            q = q.filter(Residente.id_usuario.in_(user_ids))

        if f_usuario_id:
            q = q.filter(Residente.id_usuario == f_usuario_id)
    except Exception:
        current_app.logger.exception('Error aplicando filtro por usuario/rol en reservas_index')

    # Filtrar por mes (YYYY-MM) o por rango de fechas
    try:
        if month:
            ym = dt.datetime.strptime(month, '%Y-%m')
            start_dt = ym.date()
            if ym.month == 12:
                next_month = dt.date(ym.year + 1, 1, 1)
            else:
                next_month = dt.date(ym.year, ym.month + 1, 1)
            q = q.filter(Reserva.fecha >= start_dt, Reserva.fecha < next_month)
        elif start_date_raw and end_date_raw:
            fi = dt.date.fromisoformat(start_date_raw)
            ff = dt.date.fromisoformat(end_date_raw)
            q = q.filter(Reserva.fecha >= fi, Reserva.fecha <= ff)
    except Exception:
        current_app.logger.exception('Error parseando filtros de fecha en reservas_index')

    # Filtrar por estado si se indicó
    try:
        if f_estado in ESTADOS_RESERVA:
            q = q.filter(Reserva.estado == f_estado)
    except Exception:
        current_app.logger.exception('Error aplicando filtro por estado en reservas_index')

    reservas = q.order_by(Reserva.fecha.desc(), Reserva.hora_inicio.desc()).all()
    # Buscar pagos reportados que mencionen la reserva en el campo `concepto`.
    # Convención: el concepto incluye "#<id_reserva>" (ej: "Pago reserva #123 - ...").
    payments_map = {}
    try:
        reserva_ids = [r.id_reserva for r in reservas]
        # Para compatibilidad y simplicidad hacemos una búsqueda por cada reserva (normalmente listado pequeño)
        for rid in reserva_ids:
            try:
                p = (PagoPersonal.query
                     .filter(PagoPersonal.estado == 'pagado')
                     .filter(PagoPersonal.concepto.like(f"%#{rid}%"))
                     .order_by(PagoPersonal.pagado_en.desc(), PagoPersonal.creado_en.desc())
                     .first())
                if p:
                    payments_map[rid] = p
            except Exception:
                current_app.logger.exception('Error buscando PagoPersonal para reserva %s', rid)
    except Exception:
        current_app.logger.exception('Error construyendo mapa de pagos para reservas')

    # datos para los filtros en la plantilla
    try:
        roles = Rol.query.order_by(Rol.nombre.asc()).all()
    except Exception:
        roles = []

    try:
        usuarios = (
            Usuario.query
            .join(Residente, Residente.id_usuario == Usuario.id_usuario)
            .order_by(Usuario.username.asc())
            .all()
        )
    except Exception:
        usuarios = []

    # construir lista de últimos 12 meses (valor YYYY-MM)
    months = []
    try:
        today = dt.date.today()
        for i in range(0, 12):
            y = today.year
            m = today.month - i
            while m <= 0:
                m += 12
                y -= 1
            months.append({'value': f"{y:04d}-{m:02d}", 'label': f"{y}-{m:02d}"})
    except Exception:
        months = []

    return render_template('admin/reservas/index.html', reservas=reservas, payments_map=payments_map,
                           roles=roles, usuarios=usuarios, months=months,
                           rol_id=rol_id, usuario_id=f_usuario_id, month=month,
                           start_date=start_date_raw, end_date=end_date_raw,
                           estado=f_estado)

ESTADOS_RESERVA = {'pendiente','confirmada','cancelada','usada'}

@admin_bp.route('/reservas/<int:reserva_id>/update', methods=['POST'])
@role_required('Administrador')
def reservas_update(reserva_id):
    r = Reserva.query.get_or_404(reserva_id)
    nuevo_estado = (request.form.get('estado','') or '').strip().lower()

    if nuevo_estado not in ESTADOS_RESERVA:
        flash('Estado inválido.', 'danger')
        return redirect(url_for('admin.reservas_index'))

    try:
        estado_anterior = r.estado
        r.estado = nuevo_estado
        db.session.commit()
        flash(f'Reserva #{r.id_reserva}: estado actualizado a "{nuevo_estado}".', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'No se pudo actualizar: {e}', 'danger')
        return redirect(url_for('admin.reservas_index'))

    # Notificar por email (no revierte el cambio si falla el correo)
    try:
        ok_mail, reason = _notify_reserva_estado(r, estado_anterior)
        if ok_mail:
            flash('Se notificó al residente por correo.', 'info')
        else:
            flash(f'Estado actualizado, pero no se envió correo: {reason}', 'warning')
    except Exception as e:
        flash(f'Estado actualizado, pero el envío de correo falló: {e}', 'warning')

    return redirect(url_for('admin.reservas_index'))


@admin_bp.route('/reservas/report', methods=['GET'])
@role_required('Administrador')
def reservas_report():
    """Genera un PDF (si está disponible) o HTML con las reservas resultantes según los mismos filtros que la lista."""
    # Re-parse filters (mismo comportamiento que reservas_index)
    f_estado = (request.args.get('estado', '') or '').strip().lower()
    f_usuario_id = request.args.get('usuario_id', type=int)
    month = (request.args.get('month') or '').strip()
    start_date_raw = (request.args.get('start_date') or '').strip()
    end_date_raw = (request.args.get('end_date') or '').strip()

    # Base query
    q = (Reserva.query
         .options(
             joinedload(Reserva.area),
             joinedload(Reserva.residente).joinedload(Residente.usuario)
         ))

    # Filtrar por mes o rango
    try:
        if month:
            ym = dt.datetime.strptime(month, '%Y-%m')
            start_dt = ym.date()
            if ym.month == 12:
                next_month = dt.date(ym.year + 1, 1, 1)
            else:
                next_month = dt.date(ym.year, ym.month + 1, 1)
            q = q.filter(Reserva.fecha >= start_dt, Reserva.fecha < next_month)
        elif start_date_raw and end_date_raw:
            fi = dt.date.fromisoformat(start_date_raw)
            ff = dt.date.fromisoformat(end_date_raw)
            q = q.filter(Reserva.fecha >= fi, Reserva.fecha <= ff)
    except Exception:
        current_app.logger.exception('Error parseando filtros de fecha en reservas_report')

    # Filtrar por usuario/estado similar a reservas_index
    try:
        need_join_residente = False
        if f_usuario_id:
            need_join_residente = True
        if need_join_residente:
            q = q.join(Residente, Residente.id_residente == Reserva.id_reserva)
        if f_usuario_id:
            q = q.filter(Residente.id_usuario == f_usuario_id)
    except Exception:
        current_app.logger.exception('Error aplicando filtro por usuario en reservas_report')

    try:
        if f_estado in ESTADOS_RESERVA:
            q = q.filter(Reserva.estado == f_estado)
    except Exception:
        current_app.logger.exception('Error aplicando filtro por estado en reservas_report')

    reservas = q.order_by(Reserva.fecha.desc(), Reserva.hora_inicio.desc()).all()

    # payments_map (mismo heurístico)
    payments_map = {}
    try:
        reserva_ids = [r.id_reserva for r in reservas]
        for rid in reserva_ids:
            try:
                p = (PagoPersonal.query
                     .filter(PagoPersonal.estado == 'pagado')
                     .filter(PagoPersonal.concepto.like(f"%#{rid}%"))
                     .order_by(PagoPersonal.pagado_en.desc(), PagoPersonal.creado_en.desc())
                     .first())
                if p:
                    payments_map[rid] = p
            except Exception:
                current_app.logger.exception('Error buscando PagoPersonal para reserva %s en reporte', rid)
    except Exception:
        current_app.logger.exception('Error construyendo mapa de pagos para reporte de reservas')

    # Generar PDF bytes con ReportLab (consistente con otros reportes financieros)
    try:
        pdf_bytes = _generate_reporte_pdf_bytes_reservas(reservas, payments_map, {'estado': f_estado, 'usuario_id': f_usuario_id, 'month': month, 'start_date': start_date_raw, 'end_date': end_date_raw})
        import io
        fname = f"reporte_reservas_{dt.datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.pdf"
        from flask import send_file
        return send_file(io.BytesIO(pdf_bytes), download_name=fname, as_attachment=True, mimetype='application/pdf')
    except Exception:
        current_app.logger.exception('Error generando PDF reporte reservas')
        # Fallback: render HTML
        html = render_template('admin/reservas/report.html', reservas=reservas, payments_map=payments_map, utcnow=dt.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S'))
        return current_app.response_class(html, mimetype='text/html')


def _generate_reporte_pdf_bytes_reservas(reservas, payments_map, filtros) -> bytes:
    """Genera un PDF tipo reporte para la lista de reservas usando reportlab."""
    try:
        import io
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.lib.units import mm
        import datetime as _dt

        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15*mm, rightMargin=15*mm, topMargin=15*mm, bottomMargin=15*mm)
        styles = getSampleStyleSheet()
        title_style = styles['Heading1']
        title_style.alignment = 1
        small = ParagraphStyle('small', parent=styles['Normal'], fontSize=9)

        elems = []
        elems.append(Paragraph('Reporte de Reservas', title_style))
        gen_info = f"Generado: {_dt.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}"
        elems.append(Paragraph(gen_info, small))
        # Añadir información de quién generó el reporte (si está disponible)
        try:
            created_by = getattr(current_user, 'username', None) or getattr(current_user, 'email', None) or f"id:{getattr(current_user, 'id_usuario', '-') }"
        except Exception:
            created_by = ''
        if created_by:
            elems.append(Paragraph(f"Generado por: {created_by}", small))
        applied = ', '.join([f"{k}={v}" for k, v in filtros.items() if v]) or 'Sin filtros'
        elems.append(Paragraph(f"Filtros: {applied}", small))
        elems.append(Spacer(1, 6))

        data = [[ 'ID', 'Área', 'Residente', 'Fecha', 'Horario', 'Estado', 'Pago' ]]
        # suma total de montos para las reservas mostradas
        from decimal import Decimal as _D
        total = _D('0.00')
        for r in reservas:
            area = r.area.nombre if getattr(r, 'area', None) else '-'
            residente = (r.residente.usuario.username if (getattr(r, 'residente', None) and getattr(r.residente, 'usuario', None)) else '-')
            fecha = r.fecha.isoformat() if getattr(r, 'fecha', None) else '-'
            horario = f"{r.hora_inicio.strftime('%H:%M')} – {r.hora_fin.strftime('%H:%M')}" if getattr(r, 'hora_inicio', None) else '-'
            estado = r.estado or '-'
            pago = '-'
            p = payments_map.get(r.id_reserva)
            if p:
                try:
                    monto_val = _D(str(p.monto_personal)) if getattr(p, 'monto_personal', None) is not None else _D('0.00')
                except Exception:
                    try:
                        monto_val = _D(float(p.monto_personal))
                    except Exception:
                        monto_val = _D('0.00')
                total += monto_val
                pago = f"{float(monto_val):.2f}"
                if getattr(p, 'pagado_en', None):
                    pago += f" ({p.pagado_en.date().isoformat()})"
            data.append([str(r.id_reserva), area, residente, fecha, horario, estado, pago])

        # Añadir fila de total al final (si hay al menos una fila de datos)
        try:
            if len(data) > 1:
                total_row = ['','', '', '', '', 'Total recibido', f"{float(total):.2f}"]
                data.append(total_row)
        except Exception:
            # en caso de problemas al formatear total, omitimos la fila
            pass

        table = Table(data, repeatRows=1, hAlign='LEFT')
        # estilos de tabla
        table.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#2F6F9F')),
            ('TEXTCOLOR', (0,0), (-1,0), colors.white),
            ('ALIGN', (0,0), (0,-1), 'LEFT'),
            ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
            ('INNERGRID', (0,0), (-1,-1), 0.25, colors.grey),
            ('BOX', (0,0), (-1,-1), 0.5, colors.black),
            ('FONTSIZE', (0,0), (-1,-1), 9),
            ('LEFTPADDING', (0,0), (-1,-1), 6),
            ('RIGHTPADDING', (0,0), (-1,-1), 6),
        ]))

        # resaltar la última fila si es la fila de total
        try:
            last_row_idx = len(data) - 1
            if last_row_idx > 0:
                table.setStyle(TableStyle([
                    ('BACKGROUND', (0, last_row_idx), (-1, last_row_idx), colors.HexColor('#f8f9fa')),
                    ('FONTNAME', (0, last_row_idx), (-1, last_row_idx), 'Helvetica-Bold'),
                ]))
        except Exception:
            pass

        elems.append(table)
        doc.build(elems)
        pdf = buf.getvalue()
        buf.close()
        return pdf
    except Exception:
        current_app.logger.exception('Error generando PDF reporte reservas (reportlab)')
        return b''


#notificacion de cambio de estado de reserva
from flask import request
from sqlalchemy.orm import joinedload
from ..models import Reserva, AreaComun, Residente, Usuario
from ..utils import send_mail


def _title(s: str) -> str:
    return (s or '').replace('_', ' ').title()

def _abs_url(rel_path: str) -> str:
    """Construye URL absoluta a partir de url_root."""
    base = (request.url_root or '').rstrip('/')
    return f"{base}{rel_path}"

# app/admin/routes.py (reemplaza tu helper por este)
from flask import request, url_for
from ..utils import send_mail, send_mail_with_inline_image, generate_qr_png_from_payload, sign_reserva_token

def _title(s: str) -> str:
    return (s or '').replace('_', ' ').title()

def _abs_url(rel_path: str) -> str:
    base = (request.url_root or '').rstrip('/')
    return f"{base}{rel_path}"

def _notify_reserva_estado(reserva, estado_anterior: str) -> tuple[bool, str]:
    """
    Envía correo al residente informando cambio de estado.
    Si el nuevo estado es 'confirmada', adjunta QR inline con la info.
    """
    if not reserva or not reserva.residente or not reserva.residente.usuario:
        return (False, 'Sin usuario vinculado')
    user = reserva.residente.usuario
    to = user.correo
    if not to:
        return (False, 'Usuario sin correo')

    fecha = reserva.fecha.strftime('%Y-%m-%d')
    hi    = reserva.hora_inicio.strftime('%H:%M')
    hf    = reserva.hora_fin.strftime('%H:%M')
    area  = reserva.area.nombre if reserva.area else '-'

    old_ = _title(estado_anterior)
    new_ = _title(reserva.estado)

    try:
        link_res = _abs_url(url_for('resident.reservas_index'))
    except Exception:
        link_res = ''

    # Si se confirmó, generamos QR (JSON + token firmado)
    from ..utils import (
    send_mail, send_mail_with_inline_image,
    generate_qr_png_from_text, sign_reserva_token
)

# ...

    if (reserva.estado or '').lower() == 'confirmada':
        token = sign_reserva_token(reserva.id_reserva)

        # Texto legible con saltos de línea
        qr_text = (
            f"RESERVA #{reserva.id_reserva}\n"
            f"Area: {area}\n"
            f"Residente: {user.username}\n"
            f"Fecha: {fecha}\n"
            f"Horario: {hi}–{hf}\n"
        )

        png = generate_qr_png_from_text(qr_text)

        html = f"""
        <p>Hola {user.username},</p>
        <p>Tu reserva fue <b>Confirmada</b>:</p>
        <ul>
            <li><b>Área:</b> {area}</li>
            <li><b>Fecha:</b> {fecha}</li>
            <li><b>Horario:</b> {hi} – {hf}</li>
        </ul>
        <p>Presenta este código QR al ingresar:</p>
        <p><img src="cid:qrreserva" alt="QR de reserva" style="max-width:220px;border:1px solid #eee;padding:6px;border-radius:8px"></p>
        <p>Puedes ver tus reservas aquí: {f'<a href="{link_res}">{link_res}</a>' if link_res else 'Mis reservas'}</p>
        <p>Saludos.</p>
        """

        return send_mail_with_inline_image(
            subject=f'Reserva #{reserva.id_reserva} confirmada',
            recipients=[to],
            html=html,
            inline_images=[('reserva_qr.png', 'qrreserva', png, 'image/png')]
        )


    # Para otros cambios de estado, correo simple
    subject = f'Actualización de tu reserva #{reserva.id_reserva}: {new_}'
    html = f"""
      <p>Hola {user.username},</p>
      <p>Tu reserva del área <b>{area}</b> para el <b>{fecha}</b> de <b>{hi}</b> a <b>{hf}</b> cambió de estado:</p>
      <p><b>{old_}</b> → <b>{new_}</b></p>
      <p>Puedes ver tus reservas en: {f'<a href="{link_res}">{link_res}</a>' if link_res else 'Mis reservas'}</p>
      <p>Saludos.</p>
    """
    return send_mail(subject=subject, recipients=[to], html=html)



#notificaciones de reservas al admin
# arriba del archivo (junto con los otros imports)
from flask import jsonify
from sqlalchemy import func
from ..models import Reserva  # ya lo estás usando en reservas_index

@admin_bp.route('/alerts/pending-reservas-count', methods=['GET'])
@role_required('Administrador')
def pending_reservas_count():
    n = db.session.query(func.count(Reserva.id_reserva))\
                  .filter(Reserva.estado == 'pendiente')\
                  .scalar()
    return jsonify({'count': int(n or 0)})



#calendario de reservas
# imports arriba
import datetime as dt
from flask import jsonify, request, render_template, url_for, flash, redirect
from sqlalchemy.orm import joinedload
from ..extensions import db
from ..utils import role_required
from ..models import Reserva, AreaComun, Residente, Usuario

# Colores por estado (borde)
STATE_COLORS = {
    'pendiente':  '#f0ad4e',  # warning
    'confirmada': '#198754',  # success
    'cancelada':  '#6c757d',  # secondary
    'usada':      '#0d6efd',  # primary
}

def bg_for_area(area_tipo: str) -> str:
    t = (area_tipo or '').lower()
    palette = {
        'gimnasio':        '#d1e7dd',  # verde clarito
        'piscina':         '#cfe2ff',  # celeste claro
        'terraza':         '#ffe5d0',  # naranja claro
        'canchas_tenis':   '#e2e3e5',  # gris claro
        'area_recreacion': '#fff3cd',  # amarillo claro
    }
    return palette.get(t, '#e7f1ff')   # default azul muy claro

@admin_bp.route('/reservas/calendar', methods=['GET'])
@role_required('Administrador')
def reservas_calendar():
    areas = AreaComun.query.order_by(AreaComun.nombre.asc()).all()
    return render_template('admin/reservas/calendar.html', areas=areas)

@admin_bp.route('/reservas/api/events', methods=['GET'])
@role_required('Administrador')
def reservas_events():
    """
    FullCalendar pasa ?start=YYYY-MM-DD&end=YYYY-MM-DD (límites del rango visible).
    Filtros opcionales: area_id, estado
    """
    start_s = (request.args.get('start') or '')[:10]
    end_s   = (request.args.get('end') or '')[:10]
    area_id = request.args.get('area_id', type=int)
    estado  = (request.args.get('estado') or '').strip().lower()

    try:
        start_d = dt.date.fromisoformat(start_s) if start_s else None
        end_d   = dt.date.fromisoformat(end_s)   if end_s   else None
    except ValueError:
        return jsonify({'ok': False, 'error': 'Rango inválido'}), 400

    q = (Reserva.query
         .options(
             joinedload(Reserva.area),
             joinedload(Reserva.residente).joinedload(Residente.usuario)
         ))

    if start_d and end_d:
        # FullCalendar end es exclusivo; usamos <= end-1
        q = q.filter(Reserva.fecha >= start_d, Reserva.fecha < end_d)
    if area_id:
        q = q.filter(Reserva.id_area == area_id)
    if estado in {'pendiente','confirmada','cancelada','usada'}:
        q = q.filter(Reserva.estado == estado)

    eventos = []
    for r in q.all():
        area_nombre = r.area.nombre if r.area else '-'
        area_tipo   = r.area.tipo if r.area else ''
        user_name   = r.residente.usuario.username if (r.residente and r.residente.usuario) else 'Residente'
        bg = bg_for_area(area_tipo)
        border = STATE_COLORS.get((r.estado or '').lower(), '#adb5bd')

        start_dt = f"{r.fecha.isoformat()}T{r.hora_inicio.strftime('%H:%M')}:00"
        end_dt   = f"{r.fecha.isoformat()}T{r.hora_fin.strftime('%H:%M')}:00"

        eventos.append({
            'id': str(r.id_reserva),
            'title': f"{area_nombre} · {user_name}",
            'start': start_dt,
            'end':   end_dt,
            'backgroundColor': bg,
            'borderColor': border,
            'textColor': '#000',
            'extendedProps': {
                'reservaId': r.id_reserva,
                'area': area_nombre,
                'tipo': area_tipo,
                'usuario': user_name,
                'estado': r.estado,
                'fecha': r.fecha.isoformat(),
                'hi': r.hora_inicio.strftime('%H:%M'),
                'hf': r.hora_fin.strftime('%H:%M'),
            }
        })

    return jsonify(eventos)



#verificar estado de area comun
from flask import render_template
from sqlalchemy.orm import joinedload
from ..models import Reserva, ControlEntrega, AreaComun, Residente, Usuario

# app/admin/routes.py
import json
from types import SimpleNamespace

# ...

@admin_bp.route('/reservas/<int:reserva_id>/control', methods=['GET'])
@role_required('Administrador')
def reservas_control_view(reserva_id):
    r = (Reserva.query
         .options(
             joinedload(Reserva.area),
             joinedload(Reserva.residente).joinedload(Residente.usuario),
             joinedload(Reserva.controles)
         )
         .filter_by(id_reserva=reserva_id)
         .first_or_404())

    checkin  = next((c for c in r.controles if c.tipo == 'check_in'), None)
    checkout = next((c for c in r.controles if c.tipo == 'check_out'), None)

    def parse(c: ControlEntrega):
        if not c:
            return SimpleNamespace(items=[], fotos=[])
        try:
            items = (json.loads(c.checklist or '{}').get('items') or [])
        except Exception:
            items = []
        try:
            fotos = json.loads(c.fotos or '[]')
        except Exception:
            fotos = []
        return SimpleNamespace(items=items, fotos=fotos)  # <-- atributos, no dict

    ci = parse(checkin)
    co = parse(checkout)

    # diferencias…
    diffs = []
    labels = {i['label'] for i in ci.items} | {i['label'] for i in co.items}
    for lbl in sorted(labels):
        ci_ok = next((i['ok'] for i in ci.items if i['label'] == lbl), None)
        co_ok = next((i['ok'] for i in co.items if i['label'] == lbl), None)
        if ci_ok is not None or co_ok is not None:
            if ci_ok != co_ok:
                diffs.append({'label': lbl, 'checkin': ci_ok, 'checkout': co_ok})

    return render_template('admin/reservas/control.html',
                           reserva=r, checkin=checkin, checkout=checkout,
                           ci=ci, co=co, diffs=diffs)


# =========== Consumo (Admin) =========== #
@admin_bp.route('/consumo', methods=['GET'])
@role_required('Administrador')
def consumo_index():
    departamentos = Departamento.query.order_by(Departamento.id_departamento.asc()).all()
    return render_template('admin/consumo.html', departamentos=departamentos)


@admin_bp.route('/consumo/api/current', methods=['GET'])
@role_required('Administrador')
def consumo_api_current_admin():
    """Devuelve lecturas actuales (mes a la fecha) y un historial corto para un departamento.
    Parámetro GET: departamento_id (int)
    """
    try:
        dep_id = request.args.get('departamento_id', type=int)
        if not dep_id:
            return jsonify({'ok': False, 'error': 'departamento_id requerido'}), 400

        # reusar lógica similar a la del blueprint residente
        ignore_past = os.getenv('CONSUMPTION_IGNORE_PAST_RECORDS', '0') == '1'
        started_at = getattr(current_app, 'config', {}).get('CONSUMPTION_STARTED_AT') or current_app.config.get('CONSUMPTION_STARTED_AT')

        try:
            tz_offset_hours = int(current_app.config.get('CONSUMPTION_TZ_OFFSET_HOURS', os.getenv('CONSUMPTION_TZ_OFFSET_HOURS', '-4')))
        except Exception:
            tz_offset_hours = -4

        now_utc = dt.datetime.utcnow()
        now_local = now_utc + dt.timedelta(hours=tz_offset_hours)
        start_month_local = dt.datetime(now_local.year, now_local.month, 1)
        start_month_utc = start_month_local - dt.timedelta(hours=tz_offset_hours)

        subs = db.session.query(
            Consumo.tipo,
            func.sum(Consumo.lectura).label('sum'),
            func.max(Consumo.unidad).label('unidad')
        ).filter(Consumo.id_departamento == dep_id)
        subs = subs.filter(Consumo.medido_en >= start_month_utc)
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
            try:
                from app.services.consumption_impl import LAST_INSTANT
                key = (dep_id, tipo_key)
                inst = LAST_INSTANT.get(key)
                if inst:
                    item['instant'] = float(round(float(inst.get('valor', 0.0)), 2))
                    item['medido_en'] = inst.get('medido_en') and inst.get('medido_en').isoformat()
            except Exception:
                pass
            current.append(item)

        base_q = Consumo.query.filter(Consumo.id_departamento == dep_id)
        times_q = db.session.query(Consumo.medido_en).filter(Consumo.id_departamento == dep_id)
        if ignore_past and started_at:
            times_q = times_q.filter(Consumo.medido_en >= started_at)

        times = [t.medido_en for t in times_q.distinct().order_by(Consumo.medido_en.desc()).limit(10).all()]

        history = []
        for t in times:
            group = {'hora': t.isoformat()+'Z' if t else None, 'agua': None, 'luz': None, 'gas': None}
            rows = base_q.filter(Consumo.medido_en == t).all()
            for r in rows:
                key = (r.tipo or '').lower()
                group[key] = float(r.lectura)
            history.append(group)

        return jsonify({'ok': True, 'departamento': dep_id, 'current': current, 'history': history})
    except Exception:
        current_app.logger.exception('Error admin consumo current')
        return jsonify({'ok': False, 'error': 'internal error'}), 500


@admin_bp.route('/consumo/api/series', methods=['GET'])
@role_required('Administrador')
def consumo_api_series_admin():
    """Series para charting para un departamento.
    GET params: departamento_id (int), source, range, bucket
    """
    try:
        dep_id = request.args.get('departamento_id', type=int)
        if not dep_id:
            return jsonify({'ok': False, 'error': 'departamento_id requerido'}), 400

        source = (request.args.get('source') or 'generated').lower()
        rng = (request.args.get('range') or 'day').lower()
        bucket = (request.args.get('bucket') or '1h').lower()

        bucket_map = {
            '1m': 1 * 60,
            '3m': 3 * 60,
            '5m': 5 * 60,
            '15m': 15 * 60,
            '1h': 60 * 60,
            '1d': 24 * 60 * 60,
            '1w': 7 * 24 * 60 * 60,
            '1mes': None,
        }
        bucket_s = bucket_map.get(bucket, 60 * 60)

        now = dt.datetime.utcnow()
        try:
            tz_offset_hours = int(current_app.config.get('CONSUMPTION_TZ_OFFSET_HOURS', os.getenv('CONSUMPTION_TZ_OFFSET_HOURS', '-4')))
        except Exception:
            tz_offset_hours = -4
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
            start_local = first_day_of_month_local(now_local, months_back=0)
            from_ts = start_local - dt.timedelta(hours=tz_offset_hours)
        elif rng == '3months':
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

        def bucket_start(dtobj, bs):
            try:
                epoch = int(dtobj.timestamp())
            except Exception:
                epoch = int((dtobj - dt.datetime(1970,1,1)).total_seconds())
            shifted = epoch + (tz_offset_hours * 3600)
            start_local = (shifted // bs) * bs
            start_utc_epoch = start_local - (tz_offset_hours * 3600)
            return dt.datetime.utcfromtimestamp(start_utc_epoch)

        def month_bucket_start(dtobj):
            try:
                epoch = int(dtobj.timestamp())
            except Exception:
                epoch = int((dtobj - dt.datetime(1970,1,1)).total_seconds())
            shifted = epoch + (tz_offset_hours * 3600)
            local_dt = dt.datetime.utcfromtimestamp(shifted)
            local_month_start = dt.datetime(local_dt.year, local_dt.month, 1)
            local_month_start_epoch = int((local_month_start - dt.datetime(1970,1,1)).total_seconds())
            start_utc_epoch = local_month_start_epoch - (tz_offset_hours * 3600)
            return dt.datetime.utcfromtimestamp(start_utc_epoch)

        if source == 'generated':
            from importlib import import_module
            mod = import_module('app.services.consumption_impl')
            hist = getattr(mod, 'LAST_INSTANT_HISTORY', {})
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
                for bs in sorted(acc[t].keys()):
                    series[t].append({'hora': bs.isoformat()+'Z', 'valor': round(acc[t][bs], 3)})
            return jsonify({'ok': True, 'source': source, 'range': rng, 'bucket': bucket, 'bucket_seconds': bucket_s, 'series': series})
        else:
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
                    series[t].append({'hora': bs.isoformat()+'Z', 'valor': round(acc[t][bs], 3)})
            return jsonify({'ok': True, 'source': source, 'range': rng, 'bucket': bucket, 'bucket_seconds': bucket_s, 'series': series})
    except Exception:
        current_app.logger.exception('Error admin consumo series')
        return jsonify({'ok': False, 'error': 'internal error'}), 500


@admin_bp.route('/consumo/api/limits', methods=['GET'])
@role_required('Administrador')
def consumo_get_limits_admin():
    """Return limits and anomaly_thresholds for a departamento (by departamento_id query param)."""
    try:
        dep_id = request.args.get('departamento_id', type=int)
        if not dep_id:
            return jsonify({'ok': False, 'error': 'departamento_id requerido'}), 400
        # find residente -> usuario
        res = Residente.query.filter_by(id_departamento=dep_id).first()
        if not res:
            return jsonify({'ok': False, 'error': 'departamento no vinculado a residente'}), 404
        usuario = Usuario.query.get(res.id_usuario)
        if not usuario:
            return jsonify({'ok': False, 'error': 'usuario no encontrado'}), 404

        from app.services import consumption_alerts as _alerts
        limits = _alerts.get_limits_for_user(usuario.id_usuario) or {}
        anomaly = _alerts.get_anomaly_thresholds_for_user(usuario.id_usuario) or {}
        return jsonify({'ok': True, 'departamento': dep_id, 'limits': limits, 'anomaly_thresholds': anomaly})
    except Exception:
        current_app.logger.exception('Error admin consumo get limits')
        return jsonify({'ok': False, 'error': 'internal error'}), 500
