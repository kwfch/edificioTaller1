# /edificio-login/app/pago_personal/routes.py
from flask import render_template, redirect, url_for, request, flash
from . import pago_bp
from ..utils import role_required


@pago_bp.route('/admin/tecnicos', methods=['GET'])
@role_required('Administrador')
def admin_tecnicos_list():
    roles = []
    usuarios = []
    tickets_with_cost = []
    return render_template('pago_personal/admin_tecnicos_list.html', roles=roles, usuarios=usuarios, tickets_with_cost=tickets_with_cost)


@pago_bp.route('/tecnico/pagos', methods=['GET'])
@role_required('Tecnico')
def tecnico_pagos_list():
    pagos = []
    return render_template('pago_personal/tecnico_list.html', pagos=pagos)
