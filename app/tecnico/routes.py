# edificio-login/app/tecnico/routes.py
from flask import render_template, current_app
from flask_login import current_user
from ..utils import role_required
from ..models import TicketIncidencia, PersonalTecnico

from . import tecnico_bp


@tecnico_bp.route('/dashboard', methods=['GET'])
@role_required('Tecnico')
def dashboard():
    """Panel principal del técnico"""
    try:
        pt = PersonalTecnico.query.filter_by(id_usuario=current_user.id_usuario).first()
        assigned_tickets = TicketIncidencia.query.filter_by(asignado_a=pt.id_tecnico).all() if pt else []
    except Exception as e:
        current_app.logger.exception("Error cargando dashboard de técnico")
        assigned_tickets = []

    return render_template('tecnico/gestion_financiera_dashboard.html', tickets=assigned_tickets)


@tecnico_bp.route('/comunicados', methods=['GET'])
@role_required('Tecnico')
def comunicados():
    """Lista comunicados dirigidos al técnico"""
    from ..models import Anuncio
    anuncios = Anuncio.query.filter(Anuncio.dirigido_a.like('%Tecnico%')).order_by(Anuncio.publicado_en.desc()).all()
    return render_template('tecnico/comunicados.html', anuncios=anuncios)
