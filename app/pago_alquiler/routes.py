# /edificio-login/app/pago_alquiler/routes.py
import io, os, datetime as dt
from decimal import Decimal

from flask import (
    render_template, request, redirect, url_for, flash, current_app,
    send_file
)
from flask_login import login_required, current_user
from sqlalchemy.orm import joinedload

from ..extensions import db
from ..models import Usuario, Rol, UsuarioRol, Residente, Departamento, PagoAlquiler
from ..utils import role_required

from . import pago_alquiler_bp

# helper: obtener monto desde departamento (campo 'alquiler')
def _get_departamento_alquiler(id_departamento):
    dep = Departamento.query.get(id_departamento)
    if dep and getattr(dep, 'alquiler', None) is not None:
        return Decimal(dep.alquiler)
    return Decimal('0.00')

# Panel admin -> redirige a lista de residentes para cobrar alquiler
@pago_alquiler_bp.route('/admin/gestionar_alquiler', methods=['GET','POST'])
@role_required('Administrador')
def admin_gestion_financiera():
    if request.method == 'POST':
        return redirect(url_for('pago_alquiler.admin_list_residentes'))
    return render_template('admin/gestion_finanziera_dashboard.html')  # reutiliza el dashboard admin

# Listar residentes (admin)
@pago_alquiler_bp.route('/admin/residentes', methods=['GET'])
@role_required('Administrador')
def admin_list_residentes():
    # listar departamentos (arriba como checkboxes) y residentes opcionalmente filtrados
    try:
        departamentos = Departamento.query.options(joinedload(Departamento.edificio)).order_by(Departamento.id_departamento.asc()).all()
    except Exception:
        departamentos = []

    sel_raw = request.args.getlist('departamento') or []
    selected_ids = []
    for s in sel_raw:
        try:
            selected_ids.append(int(s))
        except Exception:
            continue

    q = Residente.query.options(joinedload(Residente.usuario), joinedload(Residente.departamento)).order_by(Residente.id_residente.desc())
    if selected_ids:
        q = q.filter(Residente.id_departamento.in_(selected_ids))
    # filtro por estado de pagos (alquiler)
    estado = (request.args.get('estado') or '').strip()
    if estado:
        q = q.join(PagoAlquiler, PagoAlquiler.id_residente == Residente.id_residente)
        q = q.filter(PagoAlquiler.estado == estado).distinct()
    residentes = q.all()

    alquileres = {}
    try:
        for d in departamentos:
            alquileres[d.id_departamento] = (float(d.alquiler) if getattr(d, 'alquiler', None) is not None else 0.0)
    except Exception:
        alquileres = {}

    return render_template('pago_alquiler_list.html', mode='admin', residentes=residentes, departamentos=departamentos, selected_ids=selected_ids, alquileres=alquileres, selected_estado=estado)


@pago_alquiler_bp.route('/admin/historial_pagos', methods=['GET'])
@role_required('Administrador')
def admin_historial_pagos():
    """Historial completo de pagos de alquiler (ordenado por creado_en desc).
    Soporta filtros GET: estado (string) y departamento (id_departamento).
    """
    try:
        departamentos = Departamento.query.options(joinedload(Departamento.edificio)).order_by(Departamento.id_departamento.asc()).all()
    except Exception:
        departamentos = []

    estado = (request.args.get('estado') or '').strip()
    dep = request.args.get('departamento')
    mes = (request.args.get('mes') or '').strip()
    fecha_inicio = (request.args.get('fecha_inicio') or '').strip()
    fecha_final = (request.args.get('fecha_final') or '').strip()

    q = PagoAlquiler.query.options(joinedload(PagoAlquiler.residente).joinedload(Residente.usuario), joinedload(PagoAlquiler.departamento)).order_by(PagoAlquiler.creado_en.desc())
    if estado:
        q = q.filter(PagoAlquiler.estado == estado)
    if dep:
        try:
            dep_id = int(dep)
            q = q.filter(PagoAlquiler.id_departamento == dep_id)
        except Exception:
            pass

    # filtro por mes
    try:
        if mes:
            ym = dt.datetime.strptime(mes, '%Y-%m')
            start_dt = dt.datetime(ym.year, ym.month, 1)
            if ym.month == 12:
                next_month = dt.datetime(ym.year + 1, 1, 1)
            else:
                next_month = dt.datetime(ym.year, ym.month + 1, 1)
            q = q.filter(PagoAlquiler.creado_en >= start_dt, PagoAlquiler.creado_en < next_month)
    except Exception:
        pass

    # filtro por rango de fechas
    try:
        if fecha_inicio and fecha_final:
            fi = dt.date.fromisoformat(fecha_inicio)
            ff = dt.date.fromisoformat(fecha_final)
            start_dt = dt.datetime.combine(fi, dt.time.min)
            end_dt = dt.datetime.combine(ff, dt.time.max)
            q = q.filter(PagoAlquiler.creado_en >= start_dt, PagoAlquiler.creado_en <= end_dt)
    except Exception:
        pass

    pagos = q.all()
    # generar lista de últimos 12 meses para el select (formato value: YYYY-MM, label: 'Mes Año' en español)
    MONTHS_ES = [None, 'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']
    meses = []
    today = dt.date.today()
    for n in range(0, 12):
        m = today.month - n
        y = today.year
        while m <= 0:
            m += 12
            y -= 1
        val = f"{y}-{m:02d}"
        label = f"{MONTHS_ES[m]} {y}"
        meses.append({'value': val, 'label': label})

    return render_template('pago_alquiler_historial.html', pagos=pagos, departamentos=departamentos, selected_estado=estado, selected_departamento=dep, selected_mes=mes, selected_fecha_inicio=fecha_inicio, selected_fecha_final=fecha_final, meses=meses)

# Ver pagos de un residente (admin)
@pago_alquiler_bp.route('/admin/residente/<int:id_residente>/pagos', methods=['GET'])
@role_required('Administrador')
def admin_residente_pagos(id_residente):
    r = Residente.query.options(joinedload(Residente.usuario), joinedload(Residente.departamento)).get_or_404(id_residente)
    pagos = PagoAlquiler.query.filter_by(id_residente=id_residente).order_by(PagoAlquiler.creado_en.desc()).all()
    return render_template('pago_alquiler_list.html', mode='admin', residente=r, pagos=pagos)

# Crear cobro (admin) desde modal
@pago_alquiler_bp.route('/admin/residente/<int:id_residente>/cobrar', methods=['POST'])
@role_required('Administrador')
def admin_realizar_cobro(id_residente):
    r = Residente.query.get_or_404(id_residente)
    fecha_inicial = request.form.get('fecha_inicial')
    fecha_final   = request.form.get('fecha_final')
    descripcion   = request.form.get('descripcion', '')
    # permitir que el admin indique un monto personalizado en el formulario
    alquiler_val = request.form.get('alquiler')
    try:
        fi = dt.date.fromisoformat(fecha_inicial)
        ff = dt.date.fromisoformat(fecha_final)
    except Exception:
        flash('Fechas inválidas.', 'danger')
        return redirect(url_for('pago_alquiler.admin_list_residentes'))
    # Si el admin envió un monto válido, usarlo; si no, tomarlo del departamento
    from decimal import Decimal, InvalidOperation
    if alquiler_val not in (None, ''):
        try:
            monto = Decimal(alquiler_val)
        except (InvalidOperation, ValueError):
            monto = _get_departamento_alquiler(r.id_departamento)
    else:
        monto = _get_departamento_alquiler(r.id_departamento)
    pago = PagoAlquiler(
        id_residente = r.id_residente,
        id_departamento = r.id_departamento,
        fecha_inicial = fi,
        fecha_final = ff,
        descripcion = descripcion,
        monto_alquiler = monto,
        estado = 'pendiente'
    )
    try:
        db.session.add(pago)
        db.session.commit()
        flash('Cobro de alquiler registrado (pendiente).', 'success')
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error creando pago alquiler')
        flash('No se pudo crear el cobro.', 'danger')

    return redirect(url_for('pago_alquiler.admin_residente_pagos', id_residente=id_residente))


@pago_alquiler_bp.route('/admin/residentes/cobrar-masivo', methods=['POST'])
@role_required('Administrador')
def admin_cobrar_masivo():
    fecha_inicial = request.form.get('fecha_inicial')
    fecha_final = request.form.get('fecha_final')
    descripcion = request.form.get('descripcion', '')
    dep_list = request.form.getlist('departamento') or []
    if not dep_list:
        csv = request.form.get('selected_departamentos', '') or ''
        if csv:
            dep_list = [s for s in csv.split(',') if s.strip()]

    try:
        fi = dt.date.fromisoformat(fecha_inicial)
        ff = dt.date.fromisoformat(fecha_final)
    except Exception:
        flash('Fechas inválidas para cobro masivo.', 'danger')
        return redirect(url_for('pago_alquiler.admin_list_residentes'))

    dep_ids = []
    for s in dep_list:
        try:
            dep_ids.append(int(s))
        except Exception:
            continue

    q = Residente.query
    if dep_ids:
        q = q.filter(Residente.id_departamento.in_(dep_ids))
    residentes = q.all()

    created = 0
    from decimal import Decimal
    try:
        for r in residentes:
            dep = Departamento.query.get(r.id_departamento)
            monto = Decimal(dep.alquiler) if (dep and getattr(dep, 'alquiler', None) is not None) else Decimal('0.00')
            pago = PagoAlquiler(
                id_residente=r.id_residente,
                id_departamento=r.id_departamento,
                fecha_inicial=fi,
                fecha_final=ff,
                descripcion=descripcion,
                monto_alquiler=monto,
                estado='pendiente'
            )
            db.session.add(pago)
            created += 1
        db.session.commit()
        flash(f'Se registraron {created} cobros de alquiler pendientes.', 'success')
    except Exception:
        db.session.rollback()
        current_app.logger.exception('Error creando cobros masivos alquiler')
        flash('Ocurrió un error creando cobros masivos de alquiler.', 'danger')

    return redirect(url_for('pago_alquiler.admin_list_residentes'))

# Declarar moroso / cancelar (admin)
@pago_alquiler_bp.route('/admin/pago/<int:id_pago>/declarar_moroso', methods=['POST'])
@role_required('Administrador')
def admin_declarar_moroso(id_pago):
    p = PagoAlquiler.query.get_or_404(id_pago)
    p.estado = 'moroso'
    try:
        db.session.commit()
        flash('Pago marcado como moroso.', 'success')
    except Exception:
        db.session.rollback()
        flash('Error cambiando estado.', 'danger')
    return redirect(request.referrer or url_for('pago_alquiler.admin_list_residentes'))

@pago_alquiler_bp.route('/admin/pago/<int:id_pago>/cancelar', methods=['POST'])
@role_required('Administrador')
def admin_cancelar_pago(id_pago):
    p = PagoAlquiler.query.get_or_404(id_pago)
    try:
        # Si el pago está moroso O en verificación, al pulsar cancelar lo marcamos como pagado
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
    return redirect(request.referrer or url_for('pago_alquiler.admin_list_residentes'))


@pago_alquiler_bp.route('/admin/pago/<int:id_pago>/confirmar', methods=['POST'])
@role_required('Administrador')
def admin_confirmar_pago(id_pago):
    """Confirmar manualmente un pago de alquiler (marcar como pagado).
    Ruta para botón claro en la UI admin.
    """
    p = PagoAlquiler.query.get_or_404(id_pago)
    try:
        if getattr(p, 'estado', None) in ('verificando', 'pendiente', 'moroso'):
            p.estado = 'pagado'
            p.pagado_en = dt.datetime.utcnow()
            db.session.commit()
            flash('Pago de alquiler confirmado y marcado como pagado.', 'success')
        else:
            flash('El pago no está en un estado confirmable.', 'warning')
    except Exception:
        db.session.rollback()
        flash('Error confirmando el pago.', 'danger')
    return redirect(request.referrer or url_for('pago_alquiler.admin_list_residentes'))

# Descargar recibo (admin o propio residente) sólo si pagado
@pago_alquiler_bp.route('/pago/<int:id_pago>/recibo', methods=['GET'])
@login_required
def download_recibo(id_pago):
    p = PagoAlquiler.query.get_or_404(id_pago)
    if not (current_user.has_role('Administrador') or (getattr(current_user,'id_usuario',None) == getattr(p.residente, 'id_usuario', None))):
        flash('No autorizado', 'danger')
        return redirect(url_for('pago_alquiler.admin_gestion_financiera'))
    if p.estado != 'pagado':
        flash('Recibo disponible sólo para pagos pagados.', 'warning')
        return redirect(request.referrer or url_for('pago_alquiler.admin_gestion_financiera'))

    if p.recibo_pdf and os.path.exists(os.path.join(current_app.root_path, p.recibo_pdf)):
        return send_file(os.path.join(current_app.root_path, p.recibo_pdf), as_attachment=True)
    pdf_bytes = _generate_recibo_pdf_bytes(p)
    fname = f"recibo_alquiler_{p.id_pago}.pdf"
    return send_file(io.BytesIO(pdf_bytes), download_name=fname, as_attachment=True, mimetype='application/pdf')

# Resident: ver mis pagos
@pago_alquiler_bp.route('/resident/pagos', methods=['GET'])
@login_required
def resident_pagos():
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first_or_404()
    pagos = PagoAlquiler.query.filter_by(id_residente=res.id_residente).order_by(PagoAlquiler.creado_en.desc()).all()
    return render_template('pago_alquiler_list.html', mode='resident', pagos=pagos, residente=res)

# Resident: realizar pago (cambia a pagado)
@pago_alquiler_bp.route('/resident/pago/<int:id_pago>/realizar_pago', methods=['POST'])
@login_required
def resident_realizar_pago(id_pago):
    p = PagoAlquiler.query.get_or_404(id_pago)
    res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first_or_404()
    if p.id_residente != res.id_residente:
        flash('Pago no pertenece al residente.', 'danger')
        return redirect(url_for('pago_alquiler.resident_pagos'))
    if p.estado != 'pendiente':
        flash('Sólo pagos pendientes pueden pagarse.', 'warning')
        return redirect(url_for('pago_alquiler.resident_pagos'))

    # Enviar el pago para verificación por parte del admin en lugar de marcarlo directamente como pagado
    p.estado = 'verificando'
    p.enviado_en = dt.datetime.utcnow()
    try:
        db.session.commit()
        flash('Pago enviado para verificación. Una vez confirmado por administración se marcará como pagado.', 'success')
    except Exception:
        db.session.rollback()
        flash('Error enviando pago para verificación.', 'danger')
    return redirect(url_for('pago_alquiler.resident_pagos'))

# Generador de PDF (ReportLab) — adaptado al alquiler
def _generate_recibo_pdf_bytes(pago: PagoAlquiler) -> bytes:
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=A4)
        w, h = A4

        c.setFont("Helvetica-Bold", 14)
        c.drawString(40, h - 60, "Recibo de Pago de Alquiler")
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
        ln("Monto", f"{float(pago.monto_alquiler):.2f}")
        ln("Estado", pago.estado)
        ln("Fecha pago", pago.pagado_en.isoformat() if pago.pagado_en else '-')
        y -= 10

        c.line(40, y, 300, y)
        c.drawString(40, y - 14, "Firma representante")
        c.showPage()
        c.save()
        pdf = buf.getvalue()
        buf.close()
        return pdf
    except Exception:
        current_app.logger.exception("Error generando PDF recibo alquiler")
        return b''


@pago_alquiler_bp.route('/admin/historial_pagos/export_pdf', methods=['GET'])
@role_required('Administrador')
def admin_historial_export_pdf_alquiler():
    estado = (request.args.get('estado') or '').strip()
    dep = request.args.get('departamento')
    mes = (request.args.get('mes') or '').strip()
    fecha_inicio = (request.args.get('fecha_inicio') or '').strip()
    fecha_final = (request.args.get('fecha_final') or '').strip()

    q = PagoAlquiler.query.options(joinedload(PagoAlquiler.residente).joinedload(Residente.usuario), joinedload(PagoAlquiler.departamento)).order_by(PagoAlquiler.creado_en.desc())
    if estado:
        q = q.filter(PagoAlquiler.estado == estado)
    if dep:
        try:
            dep_id = int(dep)
            q = q.filter(PagoAlquiler.id_departamento == dep_id)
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
            q = q.filter(PagoAlquiler.creado_en >= start_dt, PagoAlquiler.creado_en < next_month)
    except Exception:
        pass

    try:
        if fecha_inicio and fecha_final:
            fi = dt.date.fromisoformat(fecha_inicio)
            ff = dt.date.fromisoformat(fecha_final)
            start_dt = dt.datetime.combine(fi, dt.time.min)
            end_dt = dt.datetime.combine(ff, dt.time.max)
            q = q.filter(PagoAlquiler.creado_en >= start_dt, PagoAlquiler.creado_en <= end_dt)
    except Exception:
        pass

    pagos = q.all()
    pdf_bytes = _generate_reporte_pdf_bytes_alquiler(pagos, {'estado': estado, 'departamento': dep, 'mes': mes, 'fecha_inicio': fecha_inicio, 'fecha_final': fecha_final})
    fname = f"reporte_pagos_alquiler_{dt.datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.pdf"
    return send_file(io.BytesIO(pdf_bytes), download_name=fname, as_attachment=True, mimetype='application/pdf')


def _generate_reporte_pdf_bytes_alquiler(pagos, filtros) -> bytes:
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
        title_style.alignment = 1
        small = ParagraphStyle('small', parent=styles['Normal'], fontSize=9)

        elems = []
        elems.append(Paragraph('Reporte de Pagos — Alquiler', title_style))
        gen_info = f"Generado: {dt.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}"
        elems.append(Paragraph(gen_info, small))
        # mostrar usuario que generó el reporte
        try:
            created_by = getattr(current_user, 'username', None) or getattr(current_user, 'email', None) or f"id:{getattr(current_user, 'id_usuario', '-') }"
        except Exception:
            created_by = ''
        if created_by:
            elems.append(Paragraph(f"Generado por: {created_by}", small))
        applied = ', '.join([f"{k}={v}" for k, v in filtros.items() if v]) or 'Sin filtros'
        elems.append(Paragraph(f"Filtros: {applied}", small))
        elems.append(Spacer(1, 6))

        data = [[ 'ID', 'Residente', 'Departamento', 'Periodo', 'Monto', 'Estado', 'Creado en', 'Pagado en' ]]
        for p in pagos:
            residente_nombre = getattr(getattr(p, 'residente', None), 'usuario', None)
            residente_nombre = residente_nombre.username if residente_nombre else '-'
            periodo = f"{p.fecha_inicial.isoformat()} — {p.fecha_final.isoformat()}" if (p.fecha_inicial and p.fecha_final) else '-'
            monto = f"{float(p.monto_alquiler or 0):.2f}"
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
        current_app.logger.exception('Error generando PDF reporte alquiler')
        return b''
