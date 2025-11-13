# /edificio-login/app/pago_mantenimiento/routes.py
import io
import os
import datetime as dt
from decimal import Decimal

from flask import (
    render_template, request, redirect, url_for, flash, current_app,
    send_file
)
from flask_login import login_required, current_user
from sqlalchemy.orm import joinedload

from ..extensions import db
from ..models import Usuario, Rol, UsuarioRol, Residente, Departamento, PagoMantenimiento
from ..utils import role_required  # asumo que lo tienes en utils
from ..models import PagoAlquiler, PagoPersonal, TicketIncidencia, Reserva, AreaComun

from . import pago_mantenimiento_bp


# Helper genérico a nivel de módulo: construye condición "usar pagado_en si existe, sino creado_en"
def model_in_window_cond(model, start_dt, end_dt):
    pagado_col = getattr(model, 'pagado_en', None)
    creado_col = getattr(model, 'creado_en', None)
    conds = []
    try:
        if pagado_col is not None:
            conds.append((pagado_col != None) & (pagado_col >= start_dt) & (pagado_col <= end_dt))
        if creado_col is not None:
            conds.append((creado_col != None) & (creado_col >= start_dt) & (creado_col <= end_dt))
    except Exception:
        # si algo falla, devolver True para no romper consultas; el caller puede filtrar después
        return True
    if not conds:
        return True
    from sqlalchemy import or_
    return or_(*conds)

# ---------- Helpers ----------
def _get_departamento_mantenimiento(id_departamento):
    dep = Departamento.query.get(id_departamento)
    if dep and getattr(dep, 'mantenimiento', None) is not None:
        return Decimal(dep.mantenimiento)
    return Decimal('0.00')

# --------- Rutas Admin ----------

@pago_mantenimiento_bp.route('/admin/gestionar_mantenimiento', methods=['GET', 'POST'])
@role_required('Administrador')
def admin_gestion_financiera():
    """
    Panel principal de gestión financiera.
    Muestra una tarjeta 'Cobro de mantenimiento'.
    Si el admin hace clic en 'Realizar Cobro', redirige a la lista de residentes.
    """
    if request.method == 'POST':
        return redirect(url_for('pago_mantenimiento.admin_list_residentes'))

    # Renderizamos la vista ubicada en app/admin/templates/admin/
    return render_template('admin/gestion_finanziera_dashboard.html')


@pago_mantenimiento_bp.route('/admin/residentes', methods=['GET'])
@role_required('Administrador')
def admin_list_residentes():
    # listar departamentos (arriba como checkboxes) y residentes opcionalmente filtrados
    try:
        departamentos = Departamento.query.options(joinedload(Departamento.edificio)).order_by(Departamento.id_departamento.asc()).all()
    except Exception:
        departamentos = []

    # Parámetros GET: ?departamento=1&departamento=2
    sel_raw = request.args.getlist('departamento') or []
    selected_ids = []
    for s in sel_raw:
        try:
            selected_ids.append(int(s))
        except Exception:
            continue

    q = Residente.query.options(joinedload(Residente.usuario)).order_by(Residente.id_residente.desc())
    # filtro por departamentos (si hay)
    if selected_ids:
        q = q.filter(Residente.id_departamento.in_(selected_ids))

    # filtro por estado de pagos: si se pasa ?estado=pendiente|verificando|pagado|moroso|cancelado
    estado = (request.args.get('estado') or '').strip()
    if estado:
        # listar sólo residentes que tienen al menos un pago con ese estado
        q = q.join(PagoMantenimiento, PagoMantenimiento.id_residente == Residente.id_residente)
        q = q.filter(PagoMantenimiento.estado == estado).distinct()
    residentes = q.all()

    # Pasamos también un mapa de mantenimiento por departamento para uso en la plantilla
    mantenimientos = {}
    try:
        for d in departamentos:
            mantenimientos[d.id_departamento] = (float(d.mantenimiento) if getattr(d, 'mantenimiento', None) is not None else 0.0)
    except Exception:
        mantenimientos = {}

    return render_template('pago_mantenimiento_list.html', mode='admin', residentes=residentes, departamentos=departamentos, selected_ids=selected_ids, mantenimientos=mantenimientos, selected_estado=estado)


@pago_mantenimiento_bp.route('/admin/historial_pagos', methods=['GET'])
@role_required('Administrador')
def admin_historial_pagos():
    """Historial completo de pagos de mantenimiento (ordenado por creado_en desc).
    Soporta filtros GET: estado (string) y departamento (id_departamento).
    """
    try:
        departamentos = Departamento.query.options(joinedload(Departamento.edificio)).order_by(Departamento.id_departamento.asc()).all()
    except Exception:
        departamentos = []

    estado = (request.args.get('estado') or '').strip()
    dep = request.args.get('departamento')
    mes = (request.args.get('mes') or '').strip()  # formato YYYY-MM
    fecha_inicio = (request.args.get('fecha_inicio') or '').strip()
    fecha_final = (request.args.get('fecha_final') or '').strip()

    q = PagoMantenimiento.query.options(joinedload(PagoMantenimiento.residente).joinedload(Residente.usuario), joinedload(PagoMantenimiento.departamento)).order_by(PagoMantenimiento.creado_en.desc())
    # filtros simples
    if estado:
        q = q.filter(PagoMantenimiento.estado == estado)
    if dep:
        try:
            dep_id = int(dep)
            q = q.filter(PagoMantenimiento.id_departamento == dep_id)
        except Exception:
            pass

    # filtro por mes (YYYY-MM)
    try:
        if mes:
            ym = dt.datetime.strptime(mes, '%Y-%m')
            start_dt = dt.datetime(ym.year, ym.month, 1)
            # calcular primer día del mes siguiente
            if ym.month == 12:
                next_month = dt.datetime(ym.year + 1, 1, 1)
            else:
                next_month = dt.datetime(ym.year, ym.month + 1, 1)
            q = q.filter(PagoMantenimiento.creado_en >= start_dt, PagoMantenimiento.creado_en < next_month)
    except Exception:
        # ignora filtro si formato inválido
        pass

    # filtro por rango de fechas (inclusive)
    try:
        if fecha_inicio and fecha_final:
            fi = dt.date.fromisoformat(fecha_inicio)
            ff = dt.date.fromisoformat(fecha_final)
            start_dt = dt.datetime.combine(fi, dt.time.min)
            end_dt = dt.datetime.combine(ff, dt.time.max)
            q = q.filter(PagoMantenimiento.creado_en >= start_dt, PagoMantenimiento.creado_en <= end_dt)
    except Exception:
        pass

    pagos = q.all()
    # generar lista de últimos 12 meses para el select (formato value: YYYY-MM, label: 'Mes Año' en español)
    MONTHS_ES = [None, 'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']
    meses = []
    today = dt.date.today()
    for n in range(0, 12):
        # calcular mes/año retrocediendo n meses
        m = today.month - n
        y = today.year
        while m <= 0:
            m += 12
            y -= 1
        val = f"{y}-{m:02d}"
        label = f"{MONTHS_ES[m]} {y}"
        meses.append({'value': val, 'label': label})

    return render_template('pago_mantenimiento_historial.html', pagos=pagos, departamentos=departamentos, selected_estado=estado, selected_departamento=dep, selected_mes=mes, selected_fecha_inicio=fecha_inicio, selected_fecha_final=fecha_final, meses=meses)

@pago_mantenimiento_bp.route('/admin/residente/<int:id_residente>/pagos', methods=['GET'])
@role_required('Administrador')
def admin_residente_pagos(id_residente):
    r = Residente.query.options(joinedload(Residente.usuario)).get_or_404(id_residente)
    pagos = PagoMantenimiento.query.filter_by(id_residente=id_residente).order_by(PagoMantenimiento.creado_en.desc()).all()
    return render_template('pago_mantenimiento_list.html', mode='admin', residente=r, pagos=pagos)

@pago_mantenimiento_bp.route('/admin/residente/<int:id_residente>/cobrar', methods=['POST'])
@role_required('Administrador')
def admin_realizar_cobro(id_residente):
    # datos vienen del modal: fecha_inicial, fecha_final, descripcion
    r = Residente.query.get_or_404(id_residente)
    fecha_inicial = request.form.get('fecha_inicial')
    fecha_final   = request.form.get('fecha_final')
    descripcion   = request.form.get('descripcion', '')
    # permitir que el admin indique un monto personalizado en el formulario
    mantenimiento_val = request.form.get('mantenimiento')
    try:
        fi = dt.date.fromisoformat(fecha_inicial)
        ff = dt.date.fromisoformat(fecha_final)
    except Exception:
        flash('Fechas inválidas.', 'danger')
        return redirect(url_for('pago_mantenimiento.admin_list_residentes'))

    # Si el admin envió un monto válido, usarlo; si no, tomarlo del departamento
    from decimal import Decimal, InvalidOperation
    if mantenimiento_val not in (None, ''):
        try:
            monto = Decimal(mantenimiento_val)
        except (InvalidOperation, ValueError):
            monto = _get_departamento_mantenimiento(r.id_departamento)
    else:
        monto = _get_departamento_mantenimiento(r.id_departamento)
    pago = PagoMantenimiento(
        id_residente = r.id_residente,
        id_departamento = r.id_departamento,
        fecha_inicial = fi,
        fecha_final = ff,
        descripcion = descripcion,
        monto_mantenimiento = monto,
        estado = 'pendiente'
    )
    try:
        db.session.add(pago)
        db.session.commit()
        flash('Cobro registrado con estado pendiente.', 'success')
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception('Error creando pago')
        flash('No se pudo crear el cobro.', 'danger')

    return redirect(url_for('pago_mantenimiento.admin_residente_pagos', id_residente=id_residente))


@pago_mantenimiento_bp.route('/admin/residentes/cobrar-masivo', methods=['POST'])
@role_required('Administrador')
def admin_cobrar_masivo():
    """Crear cobros de mantenimiento para todos los residentes filtrados por departamentos.
    Espera campos POST: fecha_inicial (YYYY-MM-DD), fecha_final, descripcion (opcional)
    y uno o varios campos 'departamento' con id_departamento. Si no se envían departamentos,
    se aplicará a todos los residentes.
    """
    fecha_inicial = request.form.get('fecha_inicial')
    fecha_final = request.form.get('fecha_final')
    descripcion = request.form.get('descripcion', '')
    # departamentos pueden venir como lista o como CSV
    dep_list = request.form.getlist('departamento') or []
    if not dep_list:
        # también soportar CSV en campo único
        csv = request.form.get('selected_departamentos', '') or ''
        if csv:
            dep_list = [s for s in csv.split(',') if s.strip()]

    try:
        fi = dt.date.fromisoformat(fecha_inicial)
        ff = dt.date.fromisoformat(fecha_final)
    except Exception:
        flash('Fechas inválidas para cobro masivo.', 'danger')
        return redirect(url_for('pago_mantenimiento.admin_list_residentes'))

    # parsear ids de departamento
    dep_ids = []
    for s in dep_list:
        try:
            dep_ids.append(int(s))
        except Exception:
            continue

    # obtener los residentes afectados
    q = Residente.query
    if dep_ids:
        q = q.filter(Residente.id_departamento.in_(dep_ids))
    residentes = q.all()

    created = 0
    from decimal import Decimal
    try:
        for r in residentes:
            # obtener monto desde departamento
            dep = Departamento.query.get(r.id_departamento)
            monto = Decimal(dep.mantenimiento) if (dep and getattr(dep, 'mantenimiento', None) is not None) else Decimal('0.00')
            pago = PagoMantenimiento(
                id_residente=r.id_residente,
                id_departamento=r.id_departamento,
                fecha_inicial=fi,
                fecha_final=ff,
                descripcion=descripcion,
                monto_mantenimiento=monto,
                estado='pendiente'
            )
            db.session.add(pago)
            created += 1
        db.session.commit()
        flash(f'Se registraron {created} cobros pendientes.', 'success')
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception('Error creando cobros masivos')
        flash('Ocurrió un error creando cobros masivos.', 'danger')

    return redirect(url_for('pago_mantenimiento.admin_list_residentes'))

# acciones rápidas: declarar moroso / cancelar
@pago_mantenimiento_bp.route('/admin/pago/<int:id_pago>/declarar_moroso', methods=['POST'])
@role_required('Administrador')
def admin_declarar_moroso(id_pago):
    p = PagoMantenimiento.query.get_or_404(id_pago)
    p.estado = 'moroso'
    try:
        db.session.commit()
        flash('Pago marcado como moroso.', 'success')
    except Exception:
        db.session.rollback()
        flash('Error cambiando estado.', 'danger')
    return redirect(request.referrer or url_for('pago_mantenimiento.admin_gestion_financiera'))

@pago_mantenimiento_bp.route('/admin/pago/<int:id_pago>/cancelar', methods=['POST'])
@role_required('Administrador')
def admin_cancelar_pago(id_pago):
    p = PagoMantenimiento.query.get_or_404(id_pago)
    try:
        # Si el pago está moroso O en verificación, el botón "Cancelar" lo marcará como PAGADO
        # (flujo: residente -> 'verificando' -> admin confirma -> 'pagado').
        if getattr(p, 'estado', None) in ('moroso', 'verificando'):
            p.estado = 'pagado'
            p.pagado_en = dt.datetime.utcnow()
            msg = 'Pago marcado como pagado.'
        else:
            p.estado = 'cancelado'
            msg = 'Pago cancelado.'
        db.session.commit()
        flash(msg, 'success')
    except Exception:
        db.session.rollback()
        flash('Error cambiando estado.', 'danger')
    return redirect(request.referrer or url_for('pago_mantenimiento.admin_gestion_financiera'))


@pago_mantenimiento_bp.route('/admin/pago/<int:id_pago>/confirmar', methods=['POST'])
@role_required('Administrador')
def admin_confirmar_pago(id_pago):
    """Confirmar manualmente un pago que está en 'verificando' (o marcar pagado en general).
    Ruta pensada para el botón claro 'Confirmar pago' en la UI admin.
    """
    p = PagoMantenimiento.query.get_or_404(id_pago)
    try:
        # Aceptar confirmación si el pago está en 'verificando' o incluso si está 'pendiente'/'moroso'
        if getattr(p, 'estado', None) in ('verificando', 'pendiente', 'moroso'):
            p.estado = 'pagado'
            p.pagado_en = dt.datetime.utcnow()
            db.session.commit()
            flash('Pago confirmado y marcado como pagado.', 'success')
        else:
            flash('El pago no está en un estado confirmable.', 'warning')
    except Exception:
        db.session.rollback()
        flash('Error confirmando el pago.', 'danger')
    return redirect(request.referrer or url_for('pago_mantenimiento.admin_gestion_financiera'))

# descargar recibo: sólo si estado == pagado
@pago_mantenimiento_bp.route('/pago/<int:id_pago>/recibo', methods=['GET'])
@login_required
def download_recibo(id_pago):
    p = PagoMantenimiento.query.get_or_404(id_pago)
    # permiso: admin o el propio residente
    if not (current_user.has_role('Administrador') or (getattr(current_user,'id_usuario',None) == getattr(p.residente, 'id_usuario', None))):
        flash('No autorizado', 'danger')
        return redirect(url_for('pago_mantenimiento.admin_gestion_financiera'))

    if p.estado != 'pagado':
        flash('Recibo disponible sólo para pagos pagados.', 'warning')
        return redirect(request.referrer or url_for('pago_mantenimiento.admin_gestion_financiera'))

    # Si ya existe archivo, lo servimos; sino generamos PDF on-the-fly
    if p.recibo_pdf and os.path.exists(os.path.join(current_app.root_path, p.recibo_pdf)):
        return send_file(os.path.join(current_app.root_path, p.recibo_pdf), as_attachment=True)
    # Generar pdf (simple) y enviar
    pdf_bytes = _generate_recibo_pdf_bytes(p)
    fname = f"recibo_mantenimiento_{p.id_pago}.pdf"
    return send_file(io.BytesIO(pdf_bytes), download_name=fname, as_attachment=True, mimetype='application/pdf')


# --------- Rutas Residente ----------
@pago_mantenimiento_bp.route('/resident/pagos', methods=['GET'])
@login_required
def resident_pagos():
    # asume que existe Residente para current_user
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first_or_404()
    pagos = PagoMantenimiento.query.filter_by(id_residente=res.id_residente).order_by(PagoMantenimiento.creado_en.desc()).all()
    return render_template('pago_mantenimiento_list.html', mode='resident', pagos=pagos, residente=res)

@pago_mantenimiento_bp.route('/resident/pago/<int:id_pago>/realizar_pago', methods=['POST'])
@login_required
def resident_realizar_pago(id_pago):
    p = PagoMantenimiento.query.get_or_404(id_pago)
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first_or_404()
    if p.id_residente != res.id_residente:
        flash('Pago no pertenece al residente.', 'danger')
        return redirect(url_for('pago_mantenimiento.resident_pagos'))
    if p.estado != 'pendiente':
        flash('Sólo pagos pendientes pueden pagarse.', 'warning')
        return redirect(url_for('pago_mantenimiento.resident_pagos'))

    # aquí podrías verificar comprobante / QR etc. Simplemente marcamos pagado:
    # En lugar de marcar directamente como pagado, lo enviamos para verificación por el admin.
    # Guardamos fecha de envío para seguimiento.
    p.estado = 'verificando'
    p.enviado_en = dt.datetime.utcnow()
    # no setear pagado_en hasta que el admin confirme el pago
    try:
        db.session.commit()
        flash('Pago enviado para verificación. Una vez confirmado por administración se marcará como pagado.', 'success')
    except Exception:
        db.session.rollback()
        flash('Error marcando como pagado.', 'danger')
    return redirect(url_for('pago_mantenimiento.resident_pagos'))

# ---------- PDF generator (ReportLab) ----------
def _generate_recibo_pdf_bytes(pago: PagoMantenimiento) -> bytes:
    # Genera un PDF simple con ReportLab en memoria
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=A4)
        w, h = A4

        # Header
        c.setFont("Helvetica-Bold", 14)
        c.drawString(40, h - 60, "Recibo de Pago de Mantenimiento")
        c.setFont("Helvetica", 10)
        # metadata: fecha y usuario que generó el recibo (a la derecha)
        try:
            created_at = dt.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')
        except Exception:
            created_at = ''
        try:
            created_by = getattr(current_user, 'username', None) or getattr(current_user, 'email', None) or f"id:{getattr(current_user, 'id_usuario', '-') }"
        except Exception:
            created_by = ''
        try:
            c.setFont('Helvetica', 9)
            c.drawRightString(w - 48, h - 60, f'Generado: {created_at}')
            c.drawRightString(w - 48, h - 76, f'Generado por: {created_by}')
        except Exception:
            pass

        # Datos
        y = h - 100
        def ln(k, v):
            nonlocal y
            c.drawString(40, y, f"{k}: {v}")
            y -= 18

        residente_nombre = getattr(getattr(pago, 'residente', None), 'usuario', None)
        residente_nombre = residente_nombre.username if residente_nombre else '-'

        ln("ID pago", pago.id_pago)
        ln("Residente", residente_nombre)
        ln("Departamento", getattr(pago.departamento, 'numero', '-'))
        ln("Periodo", f"{pago.fecha_inicial.isoformat()} a {pago.fecha_final.isoformat()}")
        ln("Monto", f"{float(pago.monto_mantenimiento):.2f}")
        ln("Estado", pago.estado)
        ln("Fecha pago", pago.pagado_en.isoformat() if pago.pagado_en else '-')
        y -= 10

        # Footer / firma
        c.line(40, y, 300, y)
        c.drawString(40, y - 14, "Firma representante")
        c.showPage()
        c.save()
        pdf = buf.getvalue()
        buf.close()
        return pdf
    except Exception:
        current_app.logger.exception("Error generando PDF recibo")
        return b''


@pago_mantenimiento_bp.route('/admin/historial_pagos/export_pdf', methods=['GET'])
@role_required('Administrador')
def admin_historial_export_pdf():
    """Genera un PDF con los pagos filtrados según los mismos parámetros de la vista de historial."""
    estado = (request.args.get('estado') or '').strip()
    dep = request.args.get('departamento')
    mes = (request.args.get('mes') or '').strip()
    fecha_inicio = (request.args.get('fecha_inicio') or '').strip()
    fecha_final = (request.args.get('fecha_final') or '').strip()

    q = PagoMantenimiento.query.options(joinedload(PagoMantenimiento.residente).joinedload(Residente.usuario), joinedload(PagoMantenimiento.departamento)).order_by(PagoMantenimiento.creado_en.desc())
    if estado:
        q = q.filter(PagoMantenimiento.estado == estado)
    if dep:
        try:
            dep_id = int(dep)
            q = q.filter(PagoMantenimiento.id_departamento == dep_id)
        except Exception:
            pass

    try:
        if mes:
            ym = dt.datetime.strptime(mes, '%Y-%m')
            start_dt = dt.datetime(ym.year, ym.month, 1)
            if ym.month == 12:
                next_month = dt.datetime(ym.year + 1, 1, 1)
            else:
                next_month = dt.datetime(ym.year, ym.month + 1, 1)
            q = q.filter(PagoMantenimiento.creado_en >= start_dt, PagoMantenimiento.creado_en < next_month)
    except Exception:
        pass

    try:
        if fecha_inicio and fecha_final:
            fi = dt.date.fromisoformat(fecha_inicio)
            ff = dt.date.fromisoformat(fecha_final)
            start_dt = dt.datetime.combine(fi, dt.time.min)
            end_dt = dt.datetime.combine(ff, dt.time.max)
            q = q.filter(PagoMantenimiento.creado_en >= start_dt, PagoMantenimiento.creado_en <= end_dt)
    except Exception:
        pass

    pagos = q.all()

    pdf_bytes = _generate_reporte_pdf_bytes_mantenimiento(pagos, {'estado': estado, 'departamento': dep, 'mes': mes, 'fecha_inicio': fecha_inicio, 'fecha_final': fecha_final})
    fname = f"reporte_pagos_mantenimiento_{dt.datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.pdf"
    return send_file(io.BytesIO(pdf_bytes), download_name=fname, as_attachment=True, mimetype='application/pdf')


def _generate_reporte_pdf_bytes_mantenimiento(pagos, filtros) -> bytes:
    """Genera un PDF tipo reporte para la lista de pagos (mantenimiento).
    Usa reportlab platypus para un layout más profesional.
    """
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.lib.units import mm

        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18*mm, rightMargin=18*mm, topMargin=18*mm, bottomMargin=18*mm)
        styles = getSampleStyleSheet()
        title_style = styles['Heading1']
        title_style.alignment = 1  # center
        small = ParagraphStyle('small', parent=styles['Normal'], fontSize=9)

        elems = []
        elems.append(Paragraph('Reporte de Pagos — Mantenimiento', title_style))
        gen_info = f"Generado: {dt.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}"
        elems.append(Paragraph(gen_info, small))
        # Mostrar también quién generó el reporte
        try:
            created_by = getattr(current_user, 'username', None) or getattr(current_user, 'email', None) or f"id:{getattr(current_user, 'id_usuario', '-') }"
        except Exception:
            created_by = ''
        if created_by:
            elems.append(Paragraph(f"Generado por: {created_by}", small))
        # mostrar filtros aplicados
        applied = ', '.join([f"{k}={v}" for k, v in filtros.items() if v]) or 'Sin filtros'
        elems.append(Paragraph(f"Filtros: {applied}", small))
        elems.append(Spacer(1, 6))

        # Table header + rows
        data = [[ 'ID', 'Residente', 'Departamento', 'Periodo', 'Monto', 'Estado', 'Creado en', 'Pagado en' ]]
        for p in pagos:
            residente_nombre = getattr(getattr(p, 'residente', None), 'usuario', None)
            residente_nombre = residente_nombre.username if residente_nombre else '-'
            periodo = f"{p.fecha_inicial.isoformat()} — {p.fecha_final.isoformat()}" if (p.fecha_inicial and p.fecha_final) else '-'
            monto = f"{float(p.monto_mantenimiento or 0):.2f}"
            creado = p.creado_en.strftime('%Y-%m-%d %H:%M:%S') if p.creado_en else '-'
            pagado = p.pagado_en.strftime('%Y-%m-%d %H:%M:%S') if getattr(p, 'pagado_en', None) else '-'
            data.append([str(p.id_pago), residente_nombre, str(p.id_departamento), periodo, monto, p.estado or '-', creado, pagado])

        table = Table(data, repeatRows=1, hAlign='LEFT')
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

        elems.append(table)
        doc.build(elems)
        pdf = buf.getvalue()
        buf.close()
        return pdf
    except Exception:
        current_app.logger.exception('Error generando PDF reporte mantenimiento')
        return b''


@pago_mantenimiento_bp.route('/admin/reportes_financieros', methods=['GET'])
@role_required('Administrador')
def admin_reportes_financieros():
    """Página de reportes financieros con gráfico de ingresos (alquiler + mantenimiento) vs egresos (pagos a personal).
    Genera gráfico PNG en servidor y lo inserta en la plantilla.
    """
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import base64

    # calcular últimos 12 meses (label y rango)
    today = dt.date.today()
    months = []  # list of (year, month)
    labels = []
    for n in range(11, -1, -1):
        m = today.month - n
        y = today.year
        while m <= 0:
            m += 12
            y -= 1
        months.append((y, m))
        labels.append(f"{y}-{m:02d}")

    ingresos = []
    egresos = []

    # --- Determinar ventana de fechas para resumen agregado ---
    # Si se pasó ?month o ?start_date/&end_date en la querystring, usar esa ventana.
    # Si no, usar el rango completo de los 12 meses calculados arriba (desde months[0]).
    req_month = request.args.get('month')
    req_start = request.args.get('start_date')
    req_end = request.args.get('end_date')
    window_start = None
    window_end = None
    import datetime as _dt
    if req_month:
        try:
            y, mon = [int(x) for x in req_month.split('-')]
            window_start = _dt.datetime(y, mon, 1)
            if mon == 12:
                window_end = _dt.datetime(y + 1, 1, 1) - _dt.timedelta(seconds=1)
            else:
                window_end = _dt.datetime(y, mon + 1, 1) - _dt.timedelta(seconds=1)
        except Exception:
            window_start = window_end = None
    elif req_start and req_end:
        try:
            s = _dt.datetime.fromisoformat(req_start)
            e = _dt.datetime.fromisoformat(req_end)
            if e < s:
                s, e = e, s
            window_start = _dt.datetime.combine(s.date(), _dt.time.min)
            window_end = _dt.datetime.combine(e.date(), _dt.time.max)
        except Exception:
            window_start = window_end = None
    else:
        # default: desde el inicio del primer mes calculado hasta ahora
        first = months[0]
        window_start = _dt.datetime(first[0], first[1], 1)
        window_end = _dt.datetime.combine(dt.date.today(), _dt.time.max)

    # (Se usa la función genérica model_in_window_cond a nivel de módulo)

    # Calcular resumen agregado (totales) para la ventana
    summary = {}
    try:
        # Ingresos: alquiler + mantenimiento + reservas pagados en la ventana
        alquiler_sum = db.session.query(db.func.coalesce(db.func.sum(PagoAlquiler.monto_alquiler), 0)).filter(
            model_in_window_cond(PagoAlquiler, window_start, window_end),
            PagoAlquiler.estado == 'pagado'
        ).scalar() or 0
        mantenimiento_sum = db.session.query(db.func.coalesce(db.func.sum(PagoMantenimiento.monto_mantenimiento), 0)).filter(
            model_in_window_cond(PagoMantenimiento, window_start, window_end),
            PagoMantenimiento.estado == 'pagado'
        ).scalar() or 0
        # Reservas: preferimos usar el total del recibo (PagoPersonal que referencia la reserva).
        # Si no existe recibo pagado para la reserva, incluimos el monto por area.costo
        # solo si la reserva tiene estado 'confirmada'. Evitamos doble conteo.
        reserva_sum = 0
        try:
            # Obtener reservas en la ventana (filtrando por fecha)
            rq = Reserva.query.options(joinedload(Reserva.area))
            if window_start and window_end:
                try:
                    rq = rq.filter(Reserva.fecha >= window_start.date(), Reserva.fecha <= window_end.date())
                except Exception:
                    # fallback: si window_start/ end no son datelike, no filtramos
                    pass
            reservas = rq.all()
            for r in reservas:
                try:
                    # buscar pago pagado que haga referencia a esta reserva (#<id_reserva>)
                    p = (PagoPersonal.query.filter(
                            PagoPersonal.estado == 'pagado',
                            PagoPersonal.concepto.like(f"%#{r.id_reserva}%")
                        ).order_by(PagoPersonal.pagado_en.desc(), PagoPersonal.creado_en.desc()).first())
                    if p and getattr(p, 'monto_personal', None) is not None:
                        reserva_sum += float(p.monto_personal)
                    else:
                        # si no hay recibo pagado, incluir el costo del área sólo si la reserva está confirmada
                        if (r.estado or '').lower() == 'confirmada':
                            reserva_sum += float(getattr(r.area, 'costo', 0) or 0)
                except Exception:
                    current_app.logger.exception('Error procesando reserva %s para resumen financiero', getattr(r, 'id_reserva', None))
                    continue
        except Exception:
            current_app.logger.exception('Error construyendo suma de reservas para resumen financiero')
            reserva_sum = 0
        ingresos_total = float(alquiler_sum) + float(mantenimiento_sum) + float(reserva_sum)

        # Egresos: pagos a personal pagados en la ventana (PagoPersonal) + costos de tickets resueltos en la ventana
        # Pagos a personal (excluir pagos de reservas): solo pagos pagados que NO sean 'Reserva de área'
        pagos_personal_sum = db.session.query(db.func.coalesce(db.func.sum(PagoPersonal.monto_personal), 0)).filter(
            model_in_window_cond(PagoPersonal, window_start, window_end),
            PagoPersonal.estado == 'pagado',
            (PagoPersonal.especialidad == None) | (PagoPersonal.especialidad != 'Reserva de área')
        ).scalar() or 0

        # Tickets: sumar costos de tickets resueltos en ventana que NO tengan un PagoPersonal pagado que los refiera
        subq_paid = db.session.query(PagoPersonal.id_pago).filter(
            PagoPersonal.concepto.like(db.func.concat('%#', TicketIncidencia.id_ticket, '%')),
            PagoPersonal.estado == 'pagado',
            model_in_window_cond(PagoPersonal, window_start, window_end)
        ).exists()

        ticket_sum = db.session.query(db.func.coalesce(db.func.sum(TicketIncidencia.costo), 0)).filter(
            TicketIncidencia.costo != None,
            TicketIncidencia.estado.ilike('resuelto'),
            db.func.coalesce(TicketIncidencia.costo_guardado_en, TicketIncidencia.creado_en) >= window_start,
            db.func.coalesce(TicketIncidencia.costo_guardado_en, TicketIncidencia.creado_en) <= window_end,
            ~subq_paid
        ).scalar() or 0

        # Totales por role: sumar pagos pagados (PagoPersonal) agrupados por Rol
        role_totals = []
        try:
            # Totales por rol: considerar solo pagos a personal (excluir reservas)
            role_rows = db.session.query(
                Rol.nombre,
                db.func.coalesce(db.func.sum(PagoPersonal.monto_personal), 0)
            ).join(UsuarioRol, UsuarioRol.id_rol == Rol.id_rol).join(Usuario, Usuario.id_usuario == UsuarioRol.id_usuario).join(PagoPersonal, PagoPersonal.id_usuario == Usuario.id_usuario).filter(
                model_in_window_cond(PagoPersonal, window_start, window_end),
                PagoPersonal.estado == 'pagado',
                (PagoPersonal.especialidad == None) | (PagoPersonal.especialidad != 'Reserva de área')
            ).group_by(Rol.nombre).all()
            for rn, val in role_rows:
                role_totals.append({'rol': rn, 'total': float(val)})
        except Exception:
            role_totals = []

        summary = {
            'ingresos': {
                'alquiler': float(alquiler_sum),
                'mantenimiento': float(mantenimiento_sum),
                'reservas': float(reserva_sum),
                'total': float(ingresos_total)
            },
            'egresos': {
                'pagos_personal': float(pagos_personal_sum),
                'tickets': float(ticket_sum),
                'por_rol': role_totals,
                'total': float(float(pagos_personal_sum) + float(ticket_sum))
            },
            'general': {
                'total_ingresos': float(ingresos_total),
                'total_egresos': float(float(pagos_personal_sum) + float(ticket_sum)),
                'balance': float(ingresos_total) - float(float(pagos_personal_sum) + float(ticket_sum))
            },
            'window_start': window_start,
            'window_end': window_end
        }
    except Exception:
        summary = {}

    # para cada mes sumar ingresos (alquiler + mantenimiento pagados en ese mes)
    for (y, m) in months:
        start_dt = dt.datetime(y, m, 1)
        if m == 12:
            next_dt = dt.datetime(y + 1, 1, 1)
        else:
            next_dt = dt.datetime(y, m + 1, 1)

        # Ingresos: PagoAlquiler.monto_alquiler (pagado) + PagoMantenimiento.monto_mantenimiento (pagado)
        try:
            alquiler_sum = db.session.query(db.func.coalesce(db.func.sum(PagoAlquiler.monto_alquiler), 0)).filter(PagoAlquiler.pagado_en >= start_dt, PagoAlquiler.pagado_en < next_dt, PagoAlquiler.estado == 'pagado').scalar() or 0
        except Exception:
            alquiler_sum = 0
        try:
            mantenimiento_sum = db.session.query(db.func.coalesce(db.func.sum(PagoMantenimiento.monto_mantenimiento), 0)).filter(PagoMantenimiento.pagado_en >= start_dt, PagoMantenimiento.pagado_en < next_dt, PagoMantenimiento.estado == 'pagado').scalar() or 0
        except Exception:
            mantenimiento_sum = 0
        # Reservas por mes: sumar para cada reserva en el mes el pago pagado (si existe en el mes)
        # o, si no hay pago, contarla si está confirmada usando area.costo
        try:
            # obtener reservas cuya fecha cae dentro del mes
            try:
                rqm = Reserva.query.options(joinedload(Reserva.area)).filter(Reserva.fecha >= start_dt.date(), Reserva.fecha < next_dt.date())
            except Exception:
                rqm = Reserva.query.options(joinedload(Reserva.area)).filter(Reserva.fecha >= start_dt.date(), Reserva.fecha < next_dt.date())
            reserva_sum = 0
            for r in rqm.all():
                try:
                    p = (PagoPersonal.query.filter(
                            PagoPersonal.estado == 'pagado',
                            PagoPersonal.pagado_en >= start_dt,
                            PagoPersonal.pagado_en < next_dt,
                            PagoPersonal.concepto.like(f"%#{r.id_reserva}%")
                        ).order_by(PagoPersonal.pagado_en.desc(), PagoPersonal.creado_en.desc()).first())
                    if p and getattr(p, 'monto_personal', None) is not None:
                        # match reservas report: only count pagos pagados that occurred in this month
                        reserva_sum += float(p.monto_personal)
                    else:
                        # si no hay recibo pagado en este mes, incluir costo del área si la reserva está confirmada
                        if (r.estado or '').lower() == 'confirmada':
                            reserva_sum += float(getattr(r.area, 'costo', 0) or 0)
                except Exception:
                    current_app.logger.exception('Error procesando reserva mensual %s', getattr(r, 'id_reserva', None))
                    continue
        except Exception:
            reserva_sum = 0
        ingresos.append(float(alquiler_sum) + float(mantenimiento_sum) + float(reserva_sum))

        # Egresos: PagoPersonal.monto_personal pagado + costos de tickets (tickets con costo en ese mes)
        try:
            # Egresos por pagos a personal en el mes (excluir pagos de reservas)
            egreso_sum_pagos = db.session.query(db.func.coalesce(db.func.sum(PagoPersonal.monto_personal), 0)).filter(
                PagoPersonal.pagado_en >= start_dt,
                PagoPersonal.pagado_en < next_dt,
                PagoPersonal.estado == 'pagado',
                (PagoPersonal.especialidad == None) | (PagoPersonal.especialidad != 'Reserva de área')
            ).scalar() or 0
        except Exception:
            egreso_sum_pagos = 0
        try:
            # Evitar doble conteo: muchos pagos de tickets están registrados como PagoPersonal
            # con un campo `concepto` que contiene "#<id_ticket>". Por eso el cálculo
            # de egresos debe sumar:
            #  - los montos de PagoPersonal pagados en el mes (egreso_sum_pagos)
            #  - los costos de tickets resueltos en el mes que NO tengan un PagoPersonal
            #    pagado que los refiera (tickets pagados fuera del flujo PagoPersonal).
            # Con esto el total coincide con la suma Historial(Tickets) + Historial(Pagos).
            subq_paid = db.session.query(PagoPersonal.id_pago).filter(
                PagoPersonal.concepto.like(db.func.concat('%#', TicketIncidencia.id_ticket, '%')),
                PagoPersonal.estado == 'pagado'
            ).exists()

            ticket_sum = db.session.query(db.func.coalesce(db.func.sum(TicketIncidencia.costo), 0)).filter(
                TicketIncidencia.costo != None,
                TicketIncidencia.estado.ilike('resuelto'),
                TicketIncidencia.costo_guardado_en >= start_dt,
                TicketIncidencia.costo_guardado_en < next_dt,
                ~subq_paid
            ).scalar() or 0
        except Exception:
            ticket_sum = 0
        egresos.append(float(egreso_sum_pagos) + float(ticket_sum))

    # generar gráfico
    fig, ax = plt.subplots(figsize=(10, 4))
    x = range(len(labels))
    ax.plot(x, ingresos, marker='o', label='Ingresos (Alquiler + Mantenimiento + Reservas)')
    ax.plot(x, egresos, marker='o', label='Egresos (Pago al personal)')
    ax.set_xticks(x)
    ax.set_xticklabels(labels, rotation=45, ha='right')
    ax.set_ylabel('Bs.')
    ax.set_title('Ingresos vs Egresos — últimos 12 meses')
    ax.grid(alpha=0.25)
    ax.legend()
    plt.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format='png')
    plt.close(fig)
    buf.seek(0)
    img_b64 = base64.b64encode(buf.getvalue()).decode('ascii')
    buf.close()

    total_ingresos = sum(ingresos)
    total_egresos = sum(egresos)

    return render_template('admin/reportes_financieros.html', chart_data=img_b64, labels=labels, ingresos=ingresos, egresos=egresos, total_ingresos=total_ingresos, total_egresos=total_egresos, summary=summary)


@pago_mantenimiento_bp.route('/admin/reportes_financieros/export', methods=['GET'])
@role_required('Administrador')
def admin_reportes_financieros_export():
    """Genera un PDF con el resumen agregado (ingresos/egresos/general).
    Parámetros GET: report=ingresos|egresos|general y los mismos filtros de fecha (month, start_date, end_date).
    """
    report_type = (request.args.get('report') or 'general')

    # Reusar la lógica de cálculo de ventana definida en admin_reportes_financieros
    req_month = request.args.get('month')
    req_start = request.args.get('start_date')
    req_end = request.args.get('end_date')
    import datetime as _dt
    window_start = None
    window_end = None
    if req_month:
        try:
            y, mon = [int(x) for x in req_month.split('-')]
            window_start = _dt.datetime(y, mon, 1)
            if mon == 12:
                window_end = _dt.datetime(y + 1, 1, 1) - _dt.timedelta(seconds=1)
            else:
                window_end = _dt.datetime(y, mon + 1, 1) - _dt.timedelta(seconds=1)
        except Exception:
            window_start = window_end = None
    elif req_start and req_end:
        try:
            s = _dt.datetime.fromisoformat(req_start)
            e = _dt.datetime.fromisoformat(req_end)
            if e < s:
                s, e = e, s
            window_start = _dt.datetime.combine(s.date(), _dt.time.min)
            window_end = _dt.datetime.combine(e.date(), _dt.time.max)
        except Exception:
            window_start = window_end = None
    else:
        # fallback: usar la misma ventana por defecto que la vista principal (últimos 12 meses)
        today = _dt.date.today()
        # calcular primer mes de la ventana de 12 meses (hace 11 meses hacia atrás)
        m = today.month - 11
        y = today.year
        while m <= 0:
            m += 12
            y -= 1
        window_start = _dt.datetime(y, m, 1)
        window_end = _dt.datetime.combine(today, _dt.time.max)

    # calcular resumen simple (similar a summary en la otra ruta)
    try:
        alquiler_sum = db.session.query(db.func.coalesce(db.func.sum(PagoAlquiler.monto_alquiler), 0)).filter(
            model_in_window_cond(PagoAlquiler, window_start, window_end),
            PagoAlquiler.estado == 'pagado'
        ).scalar() or 0
        mantenimiento_sum = db.session.query(db.func.coalesce(db.func.sum(PagoMantenimiento.monto_mantenimiento), 0)).filter(
            model_in_window_cond(PagoMantenimiento, window_start, window_end),
            PagoMantenimiento.estado == 'pagado'
        ).scalar() or 0
        # Reservas: preferimos usar el total del recibo (PagoPersonal que referencia la reserva).
        # Si no existe recibo pagado para la reserva, incluimos el monto por area.costo
        # solo si la reserva tiene estado 'confirmada'. Evitamos doble conteo.
        reserva_sum = 0
        try:
            # Obtener reservas en la ventana (filtrando por fecha)
            rq = Reserva.query.options(joinedload(Reserva.area))
            if window_start and window_end:
                try:
                    rq = rq.filter(Reserva.fecha >= window_start.date(), Reserva.fecha <= window_end.date())
                except Exception:
                    # fallback: si window_start/ end no son datelike, no filtramos
                    pass
            reservas = rq.all()
            for r in reservas:
                try:
                    # buscar pago pagado que haga referencia a esta reserva (#<id_reserva>)
                    p = (PagoPersonal.query.filter(
                            PagoPersonal.estado == 'pagado',
                            PagoPersonal.concepto.like(f"%#{r.id_reserva}%")
                        ).order_by(PagoPersonal.pagado_en.desc(), PagoPersonal.creado_en.desc()).first())
                    if p and getattr(p, 'monto_personal', None) is not None:
                        reserva_sum += float(p.monto_personal)
                    else:
                        # si no hay pago, contar solo si la reserva está confirmada
                        if (r.estado or '').lower() == 'confirmada':
                            reserva_sum += float(getattr(r.area, 'costo', 0) or 0)
                except Exception:
                    current_app.logger.exception('Error procesando reserva %s para resumen financiero', getattr(r, 'id_reserva', None))
                    continue
        except Exception:
            current_app.logger.exception('Error construyendo suma de reservas para resumen financiero')
            reserva_sum = 0
        ingresos_total = float(alquiler_sum) + float(mantenimiento_sum) + float(reserva_sum)

        # Pagos a personal (excluir pagos de reservas): solo pagos pagados que NO sean 'Reserva de área'
        pagos_personal_sum = db.session.query(db.func.coalesce(db.func.sum(PagoPersonal.monto_personal), 0)).filter(
            model_in_window_cond(PagoPersonal, window_start, window_end),
            PagoPersonal.estado == 'pagado',
            (PagoPersonal.especialidad == None) | (PagoPersonal.especialidad != 'Reserva de área')
        ).scalar() or 0

        subq_paid = db.session.query(PagoPersonal.id_pago).filter(
            PagoPersonal.concepto.like(db.func.concat('%#', TicketIncidencia.id_ticket, '%')),
            PagoPersonal.estado == 'pagado',
            model_in_window_cond(PagoPersonal, window_start, window_end)
        ).exists()

        ticket_sum = db.session.query(db.func.coalesce(db.func.sum(TicketIncidencia.costo), 0)).filter(
            TicketIncidencia.costo != None,
            TicketIncidencia.estado.ilike('resuelto'),
            db.func.coalesce(TicketIncidencia.costo_guardado_en, TicketIncidencia.creado_en) >= window_start,
            db.func.coalesce(TicketIncidencia.costo_guardado_en, TicketIncidencia.creado_en) <= window_end,
            ~subq_paid
        ).scalar() or 0

        role_rows = db.session.query(Rol.nombre, db.func.coalesce(db.func.sum(PagoPersonal.monto_personal), 0)).join(UsuarioRol, UsuarioRol.id_rol == Rol.id_rol).join(Usuario, Usuario.id_usuario == UsuarioRol.id_usuario).join(PagoPersonal, PagoPersonal.id_usuario == Usuario.id_usuario).filter(model_in_window_cond(PagoPersonal, window_start, window_end), PagoPersonal.estado == 'pagado').group_by(Rol.nombre).all()
        role_totals = [{'rol': rn, 'total': float(val)} for rn, val in role_rows]

        summary = {
            'ingresos': {'alquiler': float(alquiler_sum), 'mantenimiento': float(mantenimiento_sum), 'reservas': float(reserva_sum), 'total': float(ingresos_total)},
            'egresos': {'pagos_personal': float(pagos_personal_sum), 'tickets': float(ticket_sum), 'por_rol': role_totals, 'total': float(float(pagos_personal_sum) + float(ticket_sum))},
            'general': {'total_ingresos': float(ingresos_total), 'total_egresos': float(float(pagos_personal_sum) + float(ticket_sum)), 'balance': float(ingresos_total) - float(float(pagos_personal_sum) + float(ticket_sum))}
        }
    except Exception:
        summary = None

    # Calcular total estricto de reservas confirmadas (modo B) para mostrar en el PDF si se desea.
    reservas_confirmadas_total = None
    try:
        try:
            total_q = db.session.query(db.func.coalesce(db.func.sum(AreaComun.costo), 0)).join(Reserva, Reserva.id_area == AreaComun.id_area).filter(db.func.lower(Reserva.estado) == 'confirmada')
            reservas_confirmadas_total = float(total_q.scalar() or 0)
        except Exception:
            # fallback iterativo si la consulta directa falla
            reservas_confirmadas_total = 0.0
            rq = Reserva.query.options(joinedload(Reserva.area)).filter(Reserva.estado.ilike('confirmada'))
            for r in rq.all():
                try:
                    reservas_confirmadas_total += float(getattr(r.area, 'costo', 0) or 0)
                except Exception:
                    continue
    except Exception:
        current_app.logger.exception('Error calculando total de reservas confirmadas para export')
        reservas_confirmadas_total = None

    # Si tenemos summary, actualizar el campo de reservas y los totales para que reflejen
    # el total estricto de reservas confirmadas (modo B). Esto evita que el PDF muestre
    # el subtotal de reservas en 0 pero luego no lo sume en el total.
    if summary is not None and reservas_confirmadas_total is not None:
        try:
            summary['ingresos']['reservas'] = float(reservas_confirmadas_total)
            # recalcular total de ingresos
            summary['ingresos']['total'] = float(summary['ingresos'].get('alquiler', 0) + summary['ingresos'].get('mantenimiento', 0) + summary['ingresos'].get('reservas', 0))
            # recalcular generales
            eg_total_val = float(summary.get('egresos', {}).get('total', 0))
            summary['general']['total_ingresos'] = summary['ingresos']['total']
            summary['general']['total_egresos'] = eg_total_val
            summary['general']['balance'] = summary['general']['total_ingresos'] - summary['general']['total_egresos']
        except Exception:
            current_app.logger.exception('Error actualizando summary con reservas_confirmadas_total')

    # CALCULO ADICIONAL (solo usado en el PDF 'general'): sumar pagos registrados en PagoPersonal
    # que referencian tickets para que el PDF muestre el total real de tickets.
    pagos_personal_tickets_sum = 0
    tickets_total_all = None
    try:
        try:
            pagos_personal_tickets_sum = db.session.query(db.func.coalesce(db.func.sum(PagoPersonal.monto_personal), 0)).join(
                TicketIncidencia,
                PagoPersonal.concepto.like(db.func.concat('%#', TicketIncidencia.id_ticket, '%'))
            ).filter(
                PagoPersonal.estado == 'pagado',
                db.func.coalesce(TicketIncidencia.costo_guardado_en, TicketIncidencia.creado_en) >= window_start,
                db.func.coalesce(TicketIncidencia.costo_guardado_en, TicketIncidencia.creado_en) <= window_end
            ).scalar() or 0
        except Exception:
            pagos_personal_tickets_sum = 0
        try:
            tickets_total_all = float((summary.get('egresos', {}).get('tickets', 0) or 0) + (pagos_personal_tickets_sum or 0))
        except Exception:
            tickets_total_all = None
    except Exception:
        current_app.logger.exception('Error calculando pagos_personal_tickets_sum para el PDF general')

    # Generar PDF simple con los agregados solicitados (sin detalle)
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=A4)
        w, h = A4
        y = h - 60
        c.setFont('Helvetica-Bold', 14)
        c.drawString(40, y, 'Reporte Financiero - Resumen')
        y -= 24
        # Encabezado: fecha de creación y usuario que generó el reporte
        try:
            created_at = dt.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')
        except Exception:
            created_at = ''
        try:
            created_by = getattr(current_user, 'username', None) or getattr(current_user, 'email', None) or f"id:{getattr(current_user, 'id_usuario', '-') }"
        except Exception:
            created_by = ''
        c.setFont('Helvetica', 9)
        # Mostrar fecha y usuario a la derecha del header
        c.drawRightString(w - 48, y + 6, f'Generado: {created_at}')
        c.drawRightString(w - 48, y - 8, f'Generado por: {created_by}')
        y -= 18
        c.setFont('Helvetica', 10)
        c.drawString(40, y, f'Tipo: {report_type}')
        y -= 18
        c.drawString(40, y, f'Rango: {window_start.strftime("%Y-%m-%d") if window_start else "-"} a {window_end.strftime("%Y-%m-%d") if window_end else "-"}')
        y -= 24

        def ln(label, value):
            nonlocal y
            c.drawString(48, y, f'{label}:')
            c.drawRightString(w - 48, y, f'{value:,.2f} Bs.' if isinstance(value, (int, float)) else str(value))
            y -= 16

        if not summary:
            ln('No hay datos', '-')
        else:
            # Formato compacto para 'general': Ingresos | Egresos (tickets + roles) | Total | Balance
            if report_type == 'general':
                # Ingresos (mostrar detalle, sin total explícito)
                ln('Ingresos - Alquiler', summary['ingresos']['alquiler'])
                ln('Ingresos - Mantenimiento', summary['ingresos']['mantenimiento'])
                # Mostrar reservas en ingresos
                try:
                    ln('Ingresos - Reservas', summary['ingresos'].get('reservas', 0))
                except Exception:
                    ln('Ingresos - Reservas', 0)
                y -= 6
                # Egresos: tickets (mostramos total combinado y desglose si procede)
                try:
                    if tickets_total_all is not None:
                        ln('Tickets - Total', tickets_total_all)
                        # mostrar desglose: tickets sin PagoPersonal + pagos registrados vía PagoPersonal
                        ln('  - Tickets sin PagoPersonal', summary['egresos'].get('tickets', 0))
                        ln('  - Pagos de tickets (vía PagoPersonal)', pagos_personal_tickets_sum)
                    else:
                        ln('Tickets', summary['egresos'].get('tickets', 0))
                except Exception:
                    ln('Tickets', summary['egresos'].get('tickets', 0))

                # Luego roles (cada rol en su línea)
                for r in summary['egresos'].get('por_rol', []):
                    if y < 80:
                        c.showPage(); y = h - 60; c.setFont('Helvetica', 10)
                    ln(f"{r['rol']}", r['total'])
                y -= 6

                # Mostrar sólo el balance general (sin líneas separadas de totales)
                ln('Balance (Ingresos - Egresos)', summary['general']['balance'])
            else:
                # Para reportes 'ingresos' o 'egresos' mantenemos el formato específico reducido
                if report_type == 'ingresos':
                    ln('Ingresos - Alquiler', summary['ingresos']['alquiler'])
                    ln('Ingresos - Mantenimiento', summary['ingresos']['mantenimiento'])
                    # Mostrar el total estricto de reservas confirmadas (modo B) en lugar
                    # de la línea antigua que podía duplicar la info.
                    try:
                        if reservas_confirmadas_total is not None:
                            ln('Reservas (confirmadas - costo total)', reservas_confirmadas_total)
                        else:
                            # fallback: mostrar lo que haya en summary
                            ln('Reservas', summary['ingresos'].get('reservas', 0))
                    except Exception:
                        current_app.logger.exception('No se pudo mostrar reservas_confirmadas_total en PDF')
                    ln('Ingresos - Total', summary['ingresos']['total'])
                elif report_type == 'egresos':
                    ln('Egresos - Tickets', summary['egresos']['tickets'])
                    for r in summary['egresos'].get('por_rol', []):
                        if y < 80:
                            c.showPage(); y = h - 60; c.setFont('Helvetica', 10)
                        ln(f"{r['rol']}", r['total'])
                    y -= 6
                    ln('Egresos - Total', summary['egresos']['total'])

        c.showPage()
        c.save()
        pdf = buf.getvalue()
        buf.close()
        fname = f'reporte_financiero_{report_type}_{dt.datetime.utcnow().strftime("%Y%m%d_%H%M%S")}.pdf'
        return send_file(io.BytesIO(pdf), download_name=fname, as_attachment=True, mimetype='application/pdf')
    except Exception:
        current_app.logger.exception('Error generando PDF resumen financiero')
        flash('No se pudo generar el PDF.', 'danger')
        return redirect(url_for('pago_mantenimiento.admin_reportes_financieros'))


@pago_mantenimiento_bp.route('/admin/reportes_financieros/debug_reservas', methods=['GET'])
@role_required('Administrador')
def admin_reportes_financieros_debug_reservas():
    """Endpoint diagnóstico: devuelve las reservas consideradas para la ventana y los pagos asociados.
    Usa los mismos parámetros GET: month OR start_date & end_date.
    Útil para entender por qué el subtotal de 'reservas' es 0 en el export.
    """
    req_month = request.args.get('month')
    req_start = request.args.get('start_date')
    req_end = request.args.get('end_date')
    import datetime as _dt
    window_start = None
    window_end = None
    if req_month:
        try:
            y, mon = [int(x) for x in req_month.split('-')]
            window_start = _dt.datetime(y, mon, 1)
            if mon == 12:
                window_end = _dt.datetime(y + 1, 1, 1) - _dt.timedelta(seconds=1)
            else:
                window_end = _dt.datetime(y, mon + 1, 1) - _dt.timedelta(seconds=1)
        except Exception:
            window_start = window_end = None
    elif req_start and req_end:
        try:
            s = _dt.datetime.fromisoformat(req_start)
            e = _dt.datetime.fromisoformat(req_end)
            if e < s:
                s, e = e, s
            window_start = _dt.datetime.combine(s.date(), _dt.time.min)
            window_end = _dt.datetime.combine(e.date(), _dt.time.max)
        except Exception:
            window_start = window_end = None
    else:
        # mismo fallback: últimos 12 meses
        today = _dt.date.today()
        m = today.month - 11
        y = today.year
        while m <= 0:
            m += 12
            y -= 1
        window_start = _dt.datetime(y, m, 1)
        window_end = _dt.datetime.combine(today, _dt.time.max)

    # obtener reservas en la ventana
    try:
        rq = Reserva.query.options(joinedload(Reserva.area))
        if window_start and window_end:
            rq = rq.filter(Reserva.fecha >= window_start.date(), Reserva.fecha <= window_end.date())
        reservas = rq.order_by(Reserva.fecha.desc()).all()
    except Exception:
        current_app.logger.exception('Error listando reservas para debug')
        return ({'ok': False, 'error': 'no se pudo listar reservas'}, 500)

    out = []
    reserva_sum = 0.0
    for r in reservas:
        try:
            p = (PagoPersonal.query.filter(
                    PagoPersonal.estado == 'pagado',
                    PagoPersonal.concepto.like(f"%#{r.id_reserva}%")
                ).order_by(PagoPersonal.pagado_en.desc(), PagoPersonal.creado_en.desc()).first())
            pay = None
            if p:
                pay = {
                    'id_pago': getattr(p, 'id_pago', None),
                    'monto_personal': float(getattr(p, 'monto_personal', 0) or 0),
                    'pagado_en': getattr(p, 'pagado_en', None).isoformat() if getattr(p, 'pagado_en', None) else None,
                    'concepto': getattr(p, 'concepto', None)
                }
                reserva_sum += float(getattr(p, 'monto_personal', 0) or 0)
            else:
                # fallback: area.costo si confirmada
                if (r.estado or '').lower() == 'confirmada':
                    area_cost = float(getattr(r.area, 'costo', 0) or 0)
                    reserva_sum += area_cost
                    pay = {'fallback_area_costo': area_cost}

            out.append({
                'id_reserva': r.id_reserva,
                'fecha': getattr(r, 'fecha', None).isoformat() if getattr(r, 'fecha', None) else None,
                'estado': r.estado,
                'area_id': getattr(r, 'id_area', None),
                'area_costo': float(getattr(r.area, 'costo', 0) or 0),
                'pago': pay
            })
        except Exception:
            current_app.logger.exception('Error procesando reserva para debug %s', getattr(r, 'id_reserva', None))
            continue

    return ({'ok': True, 'window_start': window_start.isoformat() if window_start else None, 'window_end': window_end.isoformat() if window_end else None, 'reservas_count': len(out), 'reservas': out, 'reserva_sum': reserva_sum}, 200)


@pago_mantenimiento_bp.route('/admin/reportes_financieros/reservas_total', methods=['GET'])
@role_required('Administrador')
def admin_reportes_financieros_reservas_total():
    """Devuelve solo el total de reservas (float) para la ventana indicada.
    Parámetros GET: month OR start_date & end_date. Protegido para administradores.
    """
    req_month = request.args.get('month')
    req_start = request.args.get('start_date')
    req_end = request.args.get('end_date')
    import datetime as _dt
    window_start = None
    window_end = None
    if req_month:
        try:
            y, mon = [int(x) for x in req_month.split('-')]
            window_start = _dt.datetime(y, mon, 1)
            if mon == 12:
                window_end = _dt.datetime(y + 1, 1, 1) - _dt.timedelta(seconds=1)
            else:
                window_end = _dt.datetime(y, mon + 1, 1) - _dt.timedelta(seconds=1)
        except Exception:
            window_start = window_end = None
    elif req_start and req_end:
        try:
            s = _dt.datetime.fromisoformat(req_start)
            e = _dt.datetime.fromisoformat(req_end)
            if e < s:
                s, e = e, s
            window_start = _dt.datetime.combine(s.date(), _dt.time.min)
            window_end = _dt.datetime.combine(e.date(), _dt.time.max)
        except Exception:
            window_start = window_end = None
    else:
        today = _dt.date.today()
        m = today.month - 11
        y = today.year
        while m <= 0:
            m += 12
            y -= 1
        window_start = _dt.datetime(y, m, 1)
        window_end = _dt.datetime.combine(today, _dt.time.max)

    # Comportamiento solicitado: sumar estrictamente el costo del área para TODAS las reservas
    # cuyo estado sea 'confirmada' (ignorando recibos y ventanas).
    try:
        try:
            total_q = db.session.query(db.func.coalesce(db.func.sum(AreaComun.costo), 0)).join(Reserva, Reserva.id_area == AreaComun.id_area).filter(db.func.lower(Reserva.estado) == 'confirmada')
            total = float(total_q.scalar() or 0)
        except Exception:
            # fallback iterativo si la consulta directa falla
            total = 0.0
            rq = Reserva.query.options(joinedload(Reserva.area)).filter(Reserva.estado.ilike('confirmada'))
            for r in rq.all():
                try:
                    total += float(getattr(r.area, 'costo', 0) or 0)
                except Exception:
                    continue
    except Exception:
        current_app.logger.exception('Error calculando total de reservas confirmadas')
        return ({'ok': False, 'error': 'no se pudo calcular total'}, 500)

    return ({'ok': True, 'reservas_total': float(total), 'mode': 'confirmed_all'}, 200)
