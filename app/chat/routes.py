# /edificio-login/app/chat/routes.py
import time
import json
from flask import Blueprint, render_template, request, jsonify, Response, stream_with_context, url_for
from flask_login import login_required, current_user
from ..extensions import db
from ..models import ChatMessage, Usuario, Residente, Departamento

chat_bp = Blueprint('chat', __name__, template_folder='templates')


@chat_bp.route('/')
@login_required
def index():
    # back button depends on role
    if current_user.has_role('Administrador'):
        back = url_for('admin.dashboard')
    else:
        back = url_for('resident.dashboard')
    return render_template('chat/chat.html', back_url=back)


@chat_bp.route('/recent', methods=['GET'])
@login_required
def recent():
    limit = int(request.args.get('limit', 100))
    msgs = (ChatMessage.query.order_by(ChatMessage.id_mensaje.asc()).limit(limit).all())
    out = []
    for m in msgs:
        out.append({'id': m.id_mensaje, 'user_id': m.id_usuario, 'username': getattr(m.usuario, 'username', 'Anon'), 'texto': m.mensaje, 'creado_en': str(m.enviado_en)})
    return jsonify(out)


def _generate_sse(last_id: int):
    # polling simple: leer DB cada 1s y enviar nuevos mensajes
    from sqlalchemy import text
    lid = int(last_id or 0)
    while True:
        try:
            # asegurar que la sesión no cachea objetos antiguos
            try:
                db.session.expire_all()
            except Exception:
                pass

            rows = ChatMessage.query.filter(ChatMessage.id_mensaje > lid).order_by(ChatMessage.id_mensaje.asc()).all()
            for r in rows:
                data = {'id': r.id_mensaje, 'user_id': r.id_usuario, 'username': getattr(r.usuario, 'username', 'Anon'), 'texto': r.mensaje, 'creado_en': str(r.enviado_en)}
                # enviar id para que el EventSource pueda sincronizar (lastEventId)
                payload = json.dumps(data, ensure_ascii=False)
                yield f"id: {r.id_mensaje}\n"
                yield f"data: {payload}\n\n"
                lid = r.id_mensaje
            try:
                # limpiar la sesión para evitar caching a largo plazo
                db.session.remove()
            except Exception:
                pass
        except Exception:
            # si hay un error, esperar y reintentar
            pass
        time.sleep(1)


@chat_bp.route('/stream')
@login_required
def stream():
    last = request.args.get('last_id', '0')
    headers = {'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'}
    return Response(stream_with_context(_generate_sse(last)), headers=headers)


@chat_bp.route('/send', methods=['POST'])
@login_required
def send():
    texto = (request.form.get('texto') or '').strip()
    if not texto:
        return jsonify({'ok': False, 'error': 'Texto vacío'}), 400
    # intentar inferir id_edificio desde Residente -> Departamento
    id_ed = None
    try:
        res = Residente.query.filter_by(id_usuario=current_user.id_usuario).first()
        if res:
            dept = Departamento.query.get(res.id_departamento)
            if dept:
                id_ed = dept.id_edificio
    except Exception:
        id_ed = None

    m = ChatMessage(id_usuario=current_user.id_usuario, id_edificio=id_ed, mensaje=texto)
    db.session.add(m)
    db.session.commit()
    return jsonify({'ok': True, 'id': m.id_mensaje})
