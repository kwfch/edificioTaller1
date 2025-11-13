# /edificio-login/app/pago_personal/_routes_safe.py
from flask import render_template, redirect, url_for, request, flash, current_app
from flask_login import current_user
from . import pago_bp
from ..utils import role_required
from ..extensions import db
from ..models import Usuario, Rol, TicketIncidencia, PersonalTecnico, PagoPersonal
from typing import List
import datetime as dt
import re
import json
from sqlalchemy import and_, or_
import io
from flask import send_file


def _build_pdf_bytes(title: str, columns: list, rows: list, subtitle: str = '', meta: dict = None):
    """Build a professional PDF using ReportLab and return bytes buffer.
    columns: list of column headings
    rows: list of row tuples/iterables matching columns
    subtitle: optional subtitle line under the title
    """
    try:
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
    except Exception:
        raise

    buf = io.BytesIO()
    # document margins tuned for a modern look
    doc = SimpleDocTemplate(buf, pagesize=A4,
                            leftMargin=18*mm, rightMargin=18*mm,
                            topMargin=22*mm, bottomMargin=18*mm)

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('title', parent=styles['Heading1'], alignment=1, fontSize=18, leading=20, spaceAfter=4)
    subtitle_style = ParagraphStyle('subtitle', parent=styles['Normal'], alignment=1, fontSize=10, textColor=colors.HexColor('#666666'), spaceAfter=10)
    small_style = ParagraphStyle('small', parent=styles['Normal'], fontSize=9, textColor=colors.HexColor('#444444'))

    elements = []

    # Header: title centered with a subtle rule under
    elements.append(Paragraph(title, title_style))
    if subtitle:
        elements.append(Paragraph(subtitle, subtitle_style))
    elements.append(Spacer(1, 6))

    # Meta block (created by / date / total) - render if provided
    if meta:
        try:
            created_by = meta.get('created_by') or ''
            created_at = meta.get('created_at') or ''
            total = meta.get('total')
            meta_cells = []
            left_lines = []
            if created_by:
                left_lines.append(f"Generado por: {created_by}")
            if created_at:
                left_lines.append(f"Fecha: {created_at}")
            right_lines = []
            if total is not None:
                # total may be numeric
                try:
                    right_lines.append(f"Total: {float(total):.2f} Bs.")
                except Exception:
                    right_lines.append(str(total))

            left = Paragraph('<br/>'.join(left_lines), small_style) if left_lines else Paragraph('', small_style)
            right = Paragraph('<br/>'.join(right_lines), small_style) if right_lines else Paragraph('', small_style)
            meta_table = Table([[left, right]], colWidths=[doc.width*0.6, doc.width*0.4])
            meta_table.setStyle(TableStyle([
                ('BACKGROUND', (0,0), (-1,-1), colors.HexColor('#f6f7fb')),
                ('BOX', (0,0), (-1,-1), 0.25, colors.HexColor('#e8eaf6')),
                ('INNERPADDING', (0,0), (-1,-1), 6),
            ]))
            elements.append(meta_table)
            elements.append(Spacer(1, 8))
        except Exception:
            # if meta rendering fails, continue without stopping PDF generation
            current_app.logger.exception('Error rendering PDF meta block')

    # Summary
    # Build table data
    data = [columns]
    for r in rows:
        row = []
        for cell in r:
            if cell is None:
                row.append('')
            else:
                s = str(cell)
                if len(s) > 300:
                    s = s[:297] + '...'
                row.append(s)
        data.append(row)

    # Create a clean table with spacing and subtle borders
    table = Table(data, repeatRows=1, hAlign='LEFT', colWidths=None)
    tbl_style = TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#0d6efd')),
        ('TEXTCOLOR', (0,0), (-1,0), colors.white),
        ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
        ('FONTSIZE', (0,0), (-1,-1), 10),
        ('BOTTOMPADDING', (0,0), (-1,0), 8),
        ('TOPPADDING', (0,0), (-1,0), 6),
        ('GRID', (0,0), (-1,-1), 0.25, colors.HexColor('#dddddd')),
    ])

    # alternate row background
    for i in range(1, len(data)):
        if i % 2 == 0:
            tbl_style.add('BACKGROUND', (0,i), (-1,i), colors.HexColor('#f8f9fa'))
        else:
            tbl_style.add('BACKGROUND', (0,i), (-1,i), colors.white)

    # align last column (amount) to right if there are at least 2 columns
    if len(columns) >= 2:
        last_col_idx = len(columns) - 1
        tbl_style.add('ALIGN', (last_col_idx, 1), (last_col_idx, len(data)-1), 'RIGHT')

    table.setStyle(tbl_style)
    elements.append(table)

    # footer and page template
    def _on_page(canvas, doc):
        canvas.saveState()
        footer_text = f'Generado: {dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")}'
        canvas.setFont('Helvetica', 8)
        canvas.setFillColor(colors.HexColor('#666666'))
        canvas.drawString(doc.leftMargin, 12*mm, footer_text)
        page_num = f'Página {canvas.getPageNumber()}'
        canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 12*mm, page_num)
        canvas.restoreState()

    doc.build(elements, onFirstPage=_on_page, onLaterPages=_on_page)
    buf.seek(0)
    return buf


def _compute_costo_for_usuario(id_usuario: int):
    """Compute a reasonable cost for a user:
    - Prefer role-based costo if any role has a numeric costo (take the first non-null)
    - Otherwise sum unpaid ticket costs assigned to the technician record for that user
    Returns (valor: float|None, fuente: str)
    """
    try:
        u = Usuario.query.get(id_usuario)
        if not u:
            return (None, None)
        # role-based
        for r in (u.roles or []):
            if getattr(r, 'costo', None) is not None:
                try:
                    return (float(r.costo), 'rol')
                except Exception:
                    pass
        # ticket-based: find PersonalTecnico for this user
        tec = PersonalTecnico.query.filter_by(id_usuario=id_usuario).first()
        if tec:
            tickets = TicketIncidencia.query.filter(TicketIncidencia.asignado_a == tec.id_tecnico, TicketIncidencia.costo != None).all()
            total = 0.0
            for t in tickets:
                try:
                    total += float(t.costo or 0.0)
                except Exception:
                    pass
            if total > 0:
                return (total, 'tickets')
    except Exception:
        current_app.logger.exception('Error computing cost for user %s', id_usuario)
    return (None, None)


@pago_bp.route('/admin/tecnicos', methods=['GET'])
@role_required('Administrador')
def admin_tecnicos_list():
    # Minimal: load roles, usuarios and tickets with cost to allow template rendering.
    roles = Rol.query.order_by(Rol.nombre).all() if hasattr(Rol, 'query') else []
    usuarios = Usuario.query.order_by(Usuario.username).all() if hasattr(Usuario, 'query') else []
    tickets_with_cost = TicketIncidencia.query.filter(TicketIncidencia.costo != None).all() if hasattr(TicketIncidencia, 'query') else []

    # annotate tickets with pago_estado by checking PagoPersonal.concepto for ticket references
    for t in tickets_with_cost:
        try:
            # look for PagoPersonal entries that mention this ticket id in concepto
            needle = f"#{t.id_ticket}"
            found = PagoPersonal.query.filter(PagoPersonal.concepto.like(f"%{needle}%")).first() if hasattr(PagoPersonal, 'query') else None
            t.pago_estado = 'pagado' if found else 'pendiente'
        except Exception:
            t.pago_estado = 'pendiente'

    # annotate usuarios with costo_calculado_str and costo_origen
    for u in usuarios:
        try:
            valor, fuente = _compute_costo_for_usuario(u.id_usuario)
            if valor is not None:
                u.costo_calculado_str = f"{float(valor):.2f}"
                u.costo_calculado = float(valor)
                u.costo_origen = fuente
            else:
                u.costo_calculado_str = None
                u.costo_calculado = None
                u.costo_origen = None
        except Exception:
            u.costo_calculado_str = None
            u.costo_calculado = None
            u.costo_origen = None

    return render_template('pago_personal/admin_tecnicos_list.html', roles=roles, usuarios=usuarios, tickets_with_cost=tickets_with_cost)


@pago_bp.route('/tecnico/pagos', methods=['GET'])
@role_required('Tecnico')
def tecnico_pagos_list():
    pagos = PagoPersonal.query.filter_by(id_usuario=current_user.id_usuario).order_by(PagoPersonal.creado_en.desc()).all() if current_user and hasattr(PagoPersonal, 'query') else []
    return render_template('pago_personal/tecnico_list.html', pagos=pagos)


@pago_bp.route('/admin/tecnicos/pay_preview', methods=['GET'])
@role_required('Administrador')
def admin_pay_preview():
    # Accept query params user_ids (multiple)
    raw = request.args.getlist('user_ids') or request.args.getlist('user_id') or []
    try:
        ids = [int(x) for x in raw if str(x).isdigit()]
    except Exception:
        ids = []
    pagables = []
    no_pagables = []
    for uid in ids:
        u = Usuario.query.get(uid)
        if not u:
            continue
        valor, fuente = _compute_costo_for_usuario(uid)
        if valor is None:
            no_pagables.append(u)
        else:
            # attach helper attrs for template
            u.costo_calculado = float(valor)
            u.costo_origen = fuente
            pagables.append(u)
    return render_template('pago_personal/admin_tecnicos_bulk_pay.html', pagables=pagables, no_pagables=no_pagables)


@pago_bp.route('/admin/tecnicos/pay_preview_tickets', methods=['GET'])
@role_required('Administrador')
def admin_pay_preview_tickets():
    raw = request.args.getlist('ticket_ids') or request.args.getlist('ticket_id') or []
    try:
        ids = [int(x) for x in raw if str(x).isdigit()]
    except Exception:
        ids = []
    tickets = TicketIncidencia.query.filter(TicketIncidencia.id_ticket.in_(ids)).all() if ids else []
    # group by technician user
    groups = {}
    no_pagables = []
    for t in tickets:
        if t.costo is None:
            no_pagables.append(t)
            continue
        tec = t.tecnico_asignado
        usuario = tec.usuario if tec else None
        if not usuario:
            no_pagables.append(t)
            continue
        uid = usuario.id_usuario
        grp = groups.setdefault(uid, {'usuario': usuario, 'tickets': [], 'total': 0.0})
        grp['tickets'].append(t)
        try:
            grp['total'] += float(t.costo or 0.0)
        except Exception:
            pass
    pagables = list(groups.values())
    return render_template('pago_personal/admin_tecnicos_bulk_pay_tickets.html', pagables=pagables, no_pagables=no_pagables)


@pago_bp.route('/admin/tecnicos/pay_execute', methods=['POST'])
@role_required('Administrador')
def admin_pay_execute():
    raw_ids = request.form.getlist('user_ids') or []
    try:
        ids = [int(x) for x in raw_ids if str(x).isdigit()]
    except Exception:
        ids = []
    pagos_creados = []
    usuarios_sin_costo = []
    for uid in ids:
        u = Usuario.query.get(uid)
        if not u:
            continue
        valor, fuente = _compute_costo_for_usuario(uid)
        if valor is None:
            usuarios_sin_costo.append(u)
            continue
        try:
            pago = PagoPersonal(
                id_usuario=u.id_usuario,
                monto_personal=float(valor),
                fecha_inicial=None,
                fecha_final=None,
                concepto=f'Pago masivo ({fuente})',
                especialidad='Pago masivo',
                estado='pagado',
                enviado_en=dt.datetime.utcnow(),
                pagado_en=dt.datetime.utcnow(),
            )
            db.session.add(pago)
            db.session.commit()
            pagos_creados.append(u.username)
        except Exception:
            db.session.rollback()
            current_app.logger.exception('Error creando PagoPersonal masivo para usuario %s', uid)
    msg = []
    if pagos_creados:
        msg.append(f'Pagos ejecutados para: {", ".join(pagos_creados)}')
    if usuarios_sin_costo:
        msg.append(f'Usuarios sin costo (no se pagaron): {", ".join([u.username for u in usuarios_sin_costo])}')
    flash('\n'.join(msg), 'info')
    return redirect(url_for('pago_personal.admin_tecnicos_list'))


@pago_bp.route('/admin/tecnicos/pay_execute_tickets', methods=['POST'])
@role_required('Administrador')
def admin_pay_execute_tickets():
    raw_ids = request.form.getlist('ticket_ids') or []
    try:
        ids = [int(x) for x in raw_ids if str(x).isdigit()]
    except Exception:
        ids = []
    tickets = TicketIncidencia.query.filter(TicketIncidencia.id_ticket.in_(ids)).all() if ids else []
    groups = {}
    for t in tickets:
        if t.costo is None:
            continue
        tec = t.tecnico_asignado
        usuario = tec.usuario if tec else None
        if not usuario:
            continue
        uid = usuario.id_usuario
        grp = groups.setdefault(uid, {'usuario': usuario, 'tickets': [], 'total': 0.0})
        grp['tickets'].append(t)
        try:
            grp['total'] += float(t.costo or 0.0)
        except Exception:
            pass
    pagos_creados = []
    for uid, grp in groups.items():
        u = grp['usuario']
        try:
            pago = PagoPersonal(
                id_usuario=u.id_usuario,
                monto_personal=float(grp['total']),
                fecha_inicial=None,
                fecha_final=None,
                concepto='Pago agregado por tickets: ' + ','.join([f"#{t.id_ticket}" for t in grp['tickets']]),
                especialidad='Ticket agregado',
                estado='pagado',
                enviado_en=dt.datetime.utcnow(),
                pagado_en=dt.datetime.utcnow(),
            )
            db.session.add(pago)
            db.session.commit()
            pagos_creados.append(f"{u.username} ({len(grp['tickets'])} tickets)")
        except Exception:
            db.session.rollback()
            current_app.logger.exception('Error creando PagoPersonal por tickets usuario %s', uid)
    msg = []
    if pagos_creados:
        msg.append(f'Pagos ejecutados: {", ".join(pagos_creados)}')
    flash('\n'.join(msg), 'info')
    return redirect(url_for('pago_personal.admin_tecnicos_list'))


@pago_bp.route('/admin/tecnicos/tickets_history', methods=['GET'])
@role_required('Administrador')
def admin_tickets_history():
    # We want to show only pagos that reference tickets AND were paid to the technician assigned to those tickets.
    role_id = request.args.get('role_id') or None
    user_id = request.args.get('user_id') or None
    month = request.args.get('month') or None
    start = request.args.get('start_date') or None
    end = request.args.get('end_date') or None

    roles = Rol.query.order_by(Rol.nombre).all() if hasattr(Rol, 'query') else []
    usuarios = Usuario.query.order_by(Usuario.username).all() if hasattr(Usuario, 'query') else []

    pagos_q = PagoPersonal.query.order_by(PagoPersonal.creado_en.desc())
    try:
        if role_id:
            rid = int(role_id)
            users_in_role = Usuario.query.join(Usuario.roles).filter(Rol.id_rol == rid).all()
            user_ids = [u.id_usuario for u in users_in_role]
            usuarios = users_in_role
            if user_ids:
                pagos_q = pagos_q.filter(PagoPersonal.id_usuario.in_(user_ids))
        if user_id:
            uid = int(user_id)
            pagos_q = pagos_q.filter(PagoPersonal.id_usuario == uid)
        if start:
            pagos_q = pagos_q.filter(PagoPersonal.creado_en >= start)
        if end:
            pagos_q = pagos_q.filter(PagoPersonal.creado_en <= end)
    except Exception:
        pass

    # Restrict to pagos that reference at least one ticket (we'll parse concepto for #<id>)
    pagos = pagos_q.limit(1000).all() if hasattr(pagos_q, 'limit') else []

    history = []
    ticket_id_re = re.compile(r"#(\d+)")
    for p in pagos:
        try:
            if not p.concepto:
                continue
            ids = [int(m.group(1)) for m in ticket_id_re.finditer(p.concepto)]
            if not ids:
                continue
            # load tickets and keep only those whose assigned technician's user matches pago.id_usuario
            tickets = TicketIncidencia.query.filter(TicketIncidencia.id_ticket.in_(ids)).all()
            matching_tickets = []
            for t in tickets:
                try:
                    tec = t.tecnico_asignado
                    if tec and getattr(tec, 'id_usuario', None) == getattr(p, 'id_usuario', None):
                        matching_tickets.append(t)
                except Exception:
                    continue
            if matching_tickets:
                history.append({'pago': p, 'tickets': matching_tickets, 'ticket_ids': [t.id_ticket for t in matching_tickets]})
        except Exception:
            current_app.logger.exception('Error processing pago %s for ticket history', getattr(p, 'id_pago', None))

    return render_template('pago_personal/admin_tecnicos_tickets_history.html', roles=roles, usuarios=usuarios, history=history, selected_role=role_id, selected_user=user_id, selected_month=month, selected_start=start, selected_end=end)


@pago_bp.route('/admin/tecnicos/tickets_history/report', methods=['GET'])
@role_required('Administrador')
def admin_tickets_history_report():
    # Build the same history as admin_tickets_history, then generate a PDF for download
    role_id = request.args.get('role_id') or None
    user_id = request.args.get('user_id') or None
    start = request.args.get('start_date') or None
    end = request.args.get('end_date') or None

    pagos_q = PagoPersonal.query.order_by(PagoPersonal.creado_en.desc())
    try:
        if role_id:
            rid = int(role_id)
            users_in_role = Usuario.query.join(Usuario.roles).filter(Rol.id_rol == rid).all()
            user_ids = [u.id_usuario for u in users_in_role]
            if user_ids:
                pagos_q = pagos_q.filter(PagoPersonal.id_usuario.in_(user_ids))
        if user_id:
            uid = int(user_id)
            pagos_q = pagos_q.filter(PagoPersonal.id_usuario == uid)
        if start:
            pagos_q = pagos_q.filter(PagoPersonal.creado_en >= start)
        if end:
            pagos_q = pagos_q.filter(PagoPersonal.creado_en <= end)
    except Exception:
        pass

    pagos = pagos_q.limit(1000).all() if hasattr(pagos_q, 'limit') else []
    history = []
    ticket_id_re = re.compile(r"#(\d+)")
    for p in pagos:
        try:
            if not p.concepto:
                continue
            ids = [int(m.group(1)) for m in ticket_id_re.finditer(p.concepto)]
            if not ids:
                continue
            tickets = TicketIncidencia.query.filter(TicketIncidencia.id_ticket.in_(ids)).all()
            matching_tickets = []
            for t in tickets:
                try:
                    tec = t.tecnico_asignado
                    if tec and getattr(tec, 'id_usuario', None) == getattr(p, 'id_usuario', None):
                        matching_tickets.append(t)
                except Exception:
                    continue
            if matching_tickets:
                history.append({'pago': p, 'tickets': matching_tickets, 'ticket_ids': [t.id_ticket for t in matching_tickets]})
        except Exception:
            current_app.logger.exception('Error processing pago %s for ticket report', getattr(p, 'id_pago', None))

    # Build rows for summary table: Pago ID, Usuario, Monto, Fecha, Tickets
    rows = []
    for item in history:
        p = item['pago']
        try:
            username = getattr(p.usuario, 'username', None) or str(p.id_usuario)
            ticket_count = len(item.get('ticket_ids') or [])
            fecha = (p.pagado_en or p.creado_en)
            rows.append((f"#{p.id_pago}", username, f"{float(p.monto_personal):.2f} Bs.", str(fecha), str(ticket_count)))
        except Exception:
            rows.append((f"#{getattr(p, 'id_pago', '?')}", '', '', '', '0'))

    columns = ['ID Pago', 'Usuario', 'Monto', 'Fecha', 'Tickets']
    subtitle = f'Historial de pagos por tickets — {len(rows)} registros'
    try:
        # compute total
        total = 0.0
        for r in rows:
            try:
                # monto is in column index 2 as '123.45 Bs.'
                monto_str = str(r[2]).replace(' Bs.', '').replace(',', '')
                total += float(monto_str or 0.0)
            except Exception:
                continue
        meta = {'created_by': getattr(current_user, 'username', getattr(current_user, 'id_usuario', 'Sistema')),
                'created_at': dt.datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC'),
                'total': total}
        buf = _build_pdf_bytes('Historial de pagos por tickets', columns, rows, subtitle=subtitle, meta=meta)
    except Exception:
        flash('La generación de PDF requiere la librería reportlab (no instalada o falla en la generación).', 'warning')
        return redirect(url_for('pago_personal.admin_tickets_history'))

    return send_file(buf, mimetype='application/pdf', as_attachment=True, download_name='tickets_history.pdf')


@pago_bp.route('/admin/usuarios/history', methods=['GET'])
@role_required('Administrador')
def admin_usuarios_history():
    # Similar behaviour: build 'history' rows where each row has pago and usuario for template
    role_id = request.args.get('role_id') or None
    user_id = request.args.get('user_id') or None
    month = request.args.get('month') or None
    start = request.args.get('start_date') or None
    end = request.args.get('end_date') or None


    roles = Rol.query.order_by(Rol.nombre).all() if hasattr(Rol, 'query') else []

    # if role selected, restrict usuarios to those in the role (for the user select)
    usuarios = Usuario.query.order_by(Usuario.username).all() if hasattr(Usuario, 'query') else []
    pagos_q = PagoPersonal.query.order_by(PagoPersonal.creado_en.desc())
    try:
        user_ids = None
        if role_id:
            rid = int(role_id)
            users_in_role = Usuario.query.join(Usuario.roles).filter(Rol.id_rol == rid).all()
            user_ids = [u.id_usuario for u in users_in_role]
            usuarios = users_in_role
            if user_ids:
                pagos_q = pagos_q.filter(PagoPersonal.id_usuario.in_(user_ids))
        if user_id:
            uid = int(user_id)
            pagos_q = pagos_q.filter(PagoPersonal.id_usuario == uid)
        if start:
            pagos_q = pagos_q.filter(PagoPersonal.creado_en >= start)
        if end:
            pagos_q = pagos_q.filter(PagoPersonal.creado_en <= end)
    except Exception:
        pass

    # Include pagos dirigidos a usuarios (excluir pagos de reservas y pagos por tickets).
    # Regla: aceptar pagos cuyo especialidad != 'Reserva de área' AND cuyo concepto NO referencia un ticket (#<id>).
    try:
        pagos_q = pagos_q.filter(
            ((PagoPersonal.especialidad == None) | (PagoPersonal.especialidad != 'Reserva de área')),
            ((PagoPersonal.concepto == None) | (~PagoPersonal.concepto.like('%#%')))
        )
    except Exception:
        try:
            pagos_q = pagos_q.filter(
                ((PagoPersonal.especialidad == None) | (PagoPersonal.especialidad != 'Reserva de área')),
                ((PagoPersonal.concepto == None) | (~PagoPersonal.concepto.like('%#%')))
            )
        except Exception:
            pass

    pagos = pagos_q.limit(500).all() if hasattr(pagos_q, 'limit') else []

    history = []
    for p in pagos:
        try:
            u = Usuario.query.get(p.id_usuario)
        except Exception:
            u = None
        history.append({'pago': p, 'usuario': u})

    return render_template('pago_personal/admin_tecnicos_usuarios_history.html', roles=roles, usuarios=usuarios, history=history, selected_role=role_id, selected_user=user_id, selected_month=month, selected_start=start, selected_end=end)


@pago_bp.route('/admin/usuarios/history/report', methods=['GET'])
@role_required('Administrador')
def admin_usuarios_history_report():
    # build history same as admin_usuarios_history and produce a PDF
    role_id = request.args.get('role_id') or None
    user_id = request.args.get('user_id') or None
    start = request.args.get('start_date') or None
    end = request.args.get('end_date') or None

    pagos_q = PagoPersonal.query.order_by(PagoPersonal.creado_en.desc())
    try:
        if role_id:
            rid = int(role_id)
            user_ids = [u.id_usuario for u in Usuario.query.join(Usuario.roles).filter(Rol.id_rol == rid).all()]
            pagos_q = pagos_q.filter(PagoPersonal.id_usuario.in_(user_ids))
        if user_id:
            uid = int(user_id)
            pagos_q = pagos_q.filter(PagoPersonal.id_usuario == uid)
        if start:
            pagos_q = pagos_q.filter(PagoPersonal.creado_en >= start)
        if end:
            pagos_q = pagos_q.filter(PagoPersonal.creado_en <= end)
    except Exception:
        pass

    # include payments to users (exclude reservations and ticket payments) so report matches totals por rol
    try:
        pagos_q = pagos_q.filter(
            ((PagoPersonal.especialidad == None) | (PagoPersonal.especialidad != 'Reserva de área')),
            ((PagoPersonal.concepto == None) | (~PagoPersonal.concepto.like('%#%')))
        )
    except Exception:
        try:
            pagos_q = pagos_q.filter(
                ((PagoPersonal.especialidad == None) | (PagoPersonal.especialidad != 'Reserva de área')),
                ((PagoPersonal.concepto == None) | (~PagoPersonal.concepto.like('%#%')))
            )
        except Exception:
            pass

    pagos = pagos_q.limit(1000).all() if hasattr(pagos_q, 'limit') else []

    # Build rows for usuarios PDF: Pago ID, Usuario, Monto, Fecha, Estado, Concepto (trimmed)
    rows = []
    for p in pagos:
        try:
            usern = getattr(p.usuario, 'username', p.id_usuario)
            fecha = (p.pagado_en or p.creado_en)
            concepto = (p.concepto or '')
            if len(concepto) > 120:
                concepto = concepto[:117] + '...'
            rows.append((f"#{p.id_pago}", str(usern), f"{float(p.monto_personal):.2f} Bs.", str(fecha), str(p.estado), concepto))
        except Exception:
            rows.append((f"#{getattr(p, 'id_pago', '?')}", '', '', '', '', ''))

    columns = ['ID Pago', 'Usuario', 'Monto', 'Fecha', 'Estado', 'Concepto']
    subtitle = f'Historial de pagos por rol — {len(rows)} registros'
    try:
        # compute total
        total = 0.0
        for r in rows:
            try:
                monto_str = str(r[2]).replace(' Bs.', '').replace(',', '')
                total += float(monto_str or 0.0)
            except Exception:
                continue
        meta = {'created_by': getattr(current_user, 'username', getattr(current_user, 'id_usuario', 'Sistema')),
                'created_at': dt.datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC'),
                'total': total}
        buf = _build_pdf_bytes('Historial de pagos por usuario', columns, rows, subtitle=subtitle, meta=meta)
    except Exception:
        flash('La generación de PDF requiere la librería reportlab (no instalada o falla en la generación).', 'warning')
        return redirect(url_for('pago_personal.admin_usuarios_history'))

    return send_file(buf, mimetype='application/pdf', as_attachment=True, download_name='usuarios_history.pdf')


@pago_bp.route('/admin/pagos/<int:id_pago>/download', methods=['GET'])
@role_required('Administrador')
def admin_pago_download(id_pago):
    pago = PagoPersonal.query.get_or_404(id_pago)
    if pago.recibo_pdf:
        import os
        path = os.path.join(current_app.root_path, pago.recibo_pdf)
        try:
            return current_app.send_static_file(pago.recibo_pdf) if pago.recibo_pdf.startswith('static/') else current_app.send_file(path)
        except Exception:
            current_app.logger.exception('Error sending recibo file %s', pago.recibo_pdf)
            from flask import abort
            abort(404)
    from flask import abort
    abort(404)


@pago_bp.route('/admin/pagos/<int:id_pago>/realizar_pago', methods=['POST'])
@role_required('Administrador')
def admin_pago_realizar(id_pago):
    pago = PagoPersonal.query.get_or_404(id_pago)
    try:
        pago.estado = 'pagado'
        pago.pagado_en = dt.datetime.utcnow()
        db.session.add(pago)
        db.session.commit()
        flash('Pago marcado como pagado.', 'success')
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error marcando pago %s como pagado', id_pago)
        flash('No se pudo marcar el pago.', 'danger')
    return redirect(url_for('pago_personal.admin_tecnicos_list'))


@pago_bp.route('/tecnico/pagos/<int:id_pago>/download', methods=['GET'])
@role_required('Tecnico')
def tecnico_pago_download(id_pago):
    pago = PagoPersonal.query.get_or_404(id_pago)
    if pago.recibo_pdf:
        import os
        path = os.path.join(current_app.root_path, pago.recibo_pdf)
        try:
            return current_app.send_static_file(pago.recibo_pdf) if pago.recibo_pdf.startswith('static/') else current_app.send_file(path)
        except Exception:
            current_app.logger.exception('Error sending recibo file %s', pago.recibo_pdf)
            from flask import abort
            abort(404)
    from flask import abort
    abort(404)


@pago_bp.route('/admin/tecnico/<int:id_usuario>/pagos', methods=['GET'])
@role_required('Administrador')
def admin_tecnico_pagos(id_usuario):
    tecnico = Usuario.query.get_or_404(id_usuario)
    pagos = PagoPersonal.query.filter_by(id_usuario=id_usuario).order_by(PagoPersonal.creado_en.desc()).all() if hasattr(PagoPersonal, 'query') else []
    return render_template('pago_personal/admin_pago_list.html', tecnico=tecnico, pagos=pagos)


@pago_bp.route('/admin/egresos/report', methods=['GET'])
@role_required('Administrador')
def admin_egresos_report():
    """Genera un informe combinado (tickets + pagos) según filtros (role_id, user_id, month, start_date, end_date).
    Esta implementación devuelve una página HTML resumida. Puede ampliarse para PDF.
    """
    role_id = request.args.get('role_id') or None
    user_id = request.args.get('user_id') or None
    month = request.args.get('month') or None
    start = request.args.get('start_date') or None
    end = request.args.get('end_date') or None

    # Filtrar tickets y pagos según filtros básicos
    tickets_q = TicketIncidencia.query
    pagos_q = PagoPersonal.query

    if role_id:
        try:
            rid = int(role_id)
            # usuarios con rol
            user_ids = [u.id_usuario for u in Usuario.query.join(Usuario.roles).filter(Rol.id_rol == rid).all()]
            tickets_q = tickets_q.filter(TicketIncidencia.asignado_a != None).join(PersonalTecnico, PersonalTecnico.id_tecnico == TicketIncidencia.asignado_a).filter(PersonalTecnico.id_usuario.in_(user_ids))
            pagos_q = pagos_q.filter(PagoPersonal.id_usuario.in_(user_ids))
        except Exception:
            pass
    if user_id:
        try:
            uid = int(user_id)
            # tickets assigned to technician with this user
            tec = PersonalTecnico.query.filter_by(id_usuario=uid).first()
            if tec:
                tickets_q = tickets_q.filter(TicketIncidencia.asignado_a == tec.id_tecnico)
            pagos_q = pagos_q.filter(PagoPersonal.id_usuario == uid)
        except Exception:
            pass
    # simple date filter: apply to creado_en for tickets and creado_en for pagos
    from sqlalchemy import and_
    try:
        if start:
            tickets_q = tickets_q.filter(TicketIncidencia.creado_en >= start)
            pagos_q = pagos_q.filter(PagoPersonal.creado_en >= start)
        if end:
            tickets_q = tickets_q.filter(TicketIncidencia.creado_en <= end)
            pagos_q = pagos_q.filter(PagoPersonal.creado_en <= end)
    except Exception:
        pass

    tickets = tickets_q.limit(500).all() if hasattr(tickets_q, 'limit') else []
    pagos = pagos_q.limit(500).all() if hasattr(pagos_q, 'limit') else []

    # If requested as PDF, generate a compact combined PDF (un solo listado):
    # - primera fila: 'Tickets' con el total pagado por tickets
    # - filas siguientes: cada rol con el total pagado a ese rol
    if request.args.get('format') == 'pdf':
        # compute total for tickets using the same logic as admin_tickets_history_report
        # i.e. sum PagoPersonal.monto_personal for pagos that reference tickets and
        # were paid to the technician assigned to those tickets.
        ticket_id_re = re.compile(r"#(\d+)")
        tickets_history = []
        tickets_total = 0.0
        for p in pagos:
            try:
                if not p.concepto:
                    continue
                ids = [int(m.group(1)) for m in ticket_id_re.finditer(p.concepto)]
                if not ids:
                    continue
                tickets_objs = TicketIncidencia.query.filter(TicketIncidencia.id_ticket.in_(ids)).all()
                matching = []
                for t in tickets_objs:
                    try:
                        tec = t.tecnico_asignado
                        if tec and getattr(tec, 'id_usuario', None) == getattr(p, 'id_usuario', None):
                            matching.append(t)
                    except Exception:
                        continue
                if matching:
                    tickets_history.append({'pago': p, 'tickets': matching, 'ticket_ids': [t.id_ticket for t in matching]})
                    try:
                        tickets_total += float(p.monto_personal or 0.0)
                    except Exception:
                        pass
            except Exception:
                current_app.logger.exception('Error processing pago %s for tickets total in consolidated report', getattr(p, 'id_pago', None))

        # Before computing totals per role, ensure pagos list excludes ticket payments
        filtered_pagos = []
        for p in pagos:
            try:
                concepto = (p.concepto or '')
                if '#' in concepto:
                    # skip pagos that reference tickets
                    continue
                # skip reservation payments by specialidad
                if getattr(p, 'especialidad', None) == 'Reserva de área':
                    continue
                filtered_pagos.append(p)
            except Exception:
                continue

        # compute totals per role from filtered_pagos
        roles_list = Rol.query.order_by(Rol.nombre).all() if hasattr(Rol, 'query') else []
        role_totals = []
        for r in roles_list:
            try:
                users_in_role = Usuario.query.join(Usuario.roles).filter(Rol.id_rol == r.id_rol).all()
                uids = {u.id_usuario for u in users_in_role}
                total = 0.0
                for p in filtered_pagos:
                    try:
                        if getattr(p, 'id_usuario', None) in uids:
                            total += float(p.monto_personal or 0.0)
                    except Exception:
                        continue
                # include role only if there was any amount paid
                if total and total > 0:
                    role_totals.append((r.nombre or '-', total))
            except Exception:
                continue

        # Build combined rows: first tickets row, then role rows
        combined_rows = []
        combined_rows.append(('Tickets', f"{tickets_total:.2f} Bs."))
        for nombre, total in role_totals:
            combined_rows.append((str(nombre), f"{total:.2f} Bs."))

        # Use helper to build a clean two-column PDF
        cols = ['Concepto', 'Monto']
        subtitle = f'Informe consolidado — Tickets: {len(tickets_history)} (Total {tickets_total:.2f} Bs.) — Roles con pagos: {len(role_totals)}'
        try:
            buf = _build_pdf_bytes('Informe Consolidado de Egresos', cols, combined_rows, subtitle=subtitle)
        except Exception:
            flash('La generación de PDF requiere la librería reportlab (no instalada o falla en la generación).', 'warning')
            return redirect(url_for('pago_personal.admin_egresos_report'))

        # attach meta: who generated and when, and total (sum of displayed rows)
        try:
            total_display = 0.0
            # first row is tickets, rest are roles of form (name, '1234.00 Bs.')
            for r in combined_rows:
                try:
                    monto_str = str(r[1]).replace(' Bs.', '').replace(',', '')
                    total_display += float(monto_str or 0.0)
                except Exception:
                    continue
        except Exception:
            total_display = None

        meta = {'created_by': getattr(current_user, 'username', getattr(current_user, 'id_usuario', 'Sistema')),
                'created_at': dt.datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC'),
                'total': total_display}

        try:
            buf = _build_pdf_bytes('Informe Consolidado de Egresos', cols, combined_rows, subtitle=subtitle, meta=meta)
        except Exception:
            flash('La generación de PDF requiere la librería reportlab (no instalada o falla en la generación).', 'warning')
            return redirect(url_for('pago_personal.admin_egresos_report'))

        return send_file(buf, mimetype='application/pdf', as_attachment=True, download_name='egresos_consolidado.pdf')

    # Render a simple report page
    return render_template('pago_personal/admin_egresos_report.html', tickets=tickets, pagos=pagos, filters={'role_id': role_id, 'user_id': user_id, 'month': month, 'start': start, 'end': end})


@pago_bp.route('/admin/egresos/debug_summary', methods=['GET'])
@role_required('Administrador')
def admin_egresos_debug_summary():
    """Ruta de diagnóstico (JSON) que devuelve los subtotales usados en el informe de egresos.
    Útil para comparar tickets_total vs pagos a personal (filtrados y no filtrados).
    """
    role_id = request.args.get('role_id') or None
    user_id = request.args.get('user_id') or None
    start = request.args.get('start_date') or None
    end = request.args.get('end_date') or None

    # reconstruir queries como en admin_egresos_report
    tickets_q = TicketIncidencia.query
    pagos_q = PagoPersonal.query
    try:
        if role_id:
            rid = int(role_id)
            user_ids = [u.id_usuario for u in Usuario.query.join(Usuario.roles).filter(Rol.id_rol == rid).all()]
            tickets_q = tickets_q.filter(TicketIncidencia.asignado_a != None).join(PersonalTecnico, PersonalTecnico.id_tecnico == TicketIncidencia.asignado_a).filter(PersonalTecnico.id_usuario.in_(user_ids))
            pagos_q = pagos_q.filter(PagoPersonal.id_usuario.in_(user_ids))
        if user_id:
            uid = int(user_id)
            tec = PersonalTecnico.query.filter_by(id_usuario=uid).first()
            if tec:
                tickets_q = tickets_q.filter(TicketIncidencia.asignado_a == tec.id_tecnico)
            pagos_q = pagos_q.filter(PagoPersonal.id_usuario == uid)
        if start:
            tickets_q = tickets_q.filter(TicketIncidencia.creado_en >= start)
            pagos_q = pagos_q.filter(PagoPersonal.creado_en >= start)
        if end:
            tickets_q = tickets_q.filter(TicketIncidencia.creado_en <= end)
            pagos_q = pagos_q.filter(PagoPersonal.creado_en <= end)
    except Exception:
        current_app.logger.exception('Error aplicando filtros en debug_summary')

    tickets = tickets_q.all()
    pagos = pagos_q.all()

    # totals
    tickets_total = 0.0
    for t in tickets:
        try:
            tickets_total += float(t.costo or 0.0)
        except Exception:
            pass

    all_pagos_total = 0.0
    pagos_ref_tickets_total = 0.0
    pagos_reservas_total = 0.0
    pagos_other_total = 0.0
    pagos_by_role = {}
    for p in pagos:
        try:
            monto = float(p.monto_personal or 0.0)
        except Exception:
            monto = 0.0
        all_pagos_total += monto
        concepto = (p.concepto or '')
        if '#' in concepto:
            pagos_ref_tickets_total += monto
            continue
        if getattr(p, 'especialidad', None) == 'Reserva de área':
            pagos_reservas_total += monto
            continue
        pagos_other_total += monto
        # add to role buckets
        try:
            # roles of user
            uid = getattr(p, 'id_usuario', None)
            if uid:
                user_roles = [r.nombre for r in Usuario.query.get(uid).roles] if Usuario.query.get(uid) else []
                for rn in user_roles:
                    pagos_by_role[rn] = pagos_by_role.get(rn, 0.0) + monto
        except Exception:
            continue

    # filtered_pagos as used for consolidated report (exclude tickets and reservas)
    filtered_pagos_total = pagos_other_total

    result = {
        'tickets_count': len(tickets),
        'tickets_total': tickets_total,
        'pagos_count': len(pagos),
        'pagos_all_total': all_pagos_total,
        'pagos_ref_tickets_total': pagos_ref_tickets_total,
        'pagos_reservas_total': pagos_reservas_total,
        'pagos_other_total': pagos_other_total,
        'filtered_pagos_total': filtered_pagos_total,
        'pagos_by_role': pagos_by_role,
    }
    return current_app.response_class(json.dumps(result, default=str), mimetype='application/json')
