# edificio-login/app/assistant/routes.py
from flask import Blueprint, request, jsonify, current_app
from flask import render_template
from flask_login import login_required, current_user
from ..extensions import db
from ..models import AssistantConversation, AssistantMessage
from sqlalchemy.exc import ProgrammingError
import os
import json
from pathlib import Path
import unicodedata
import re
import difflib

assistant_bp = Blueprint('assistant', __name__, template_folder='templates')


@assistant_bp.route('/', methods=['GET'])
@login_required
def assistant_index():
    # simple page that can show conversation history later (placeholder)
    return render_template('assistant/index.html')


@assistant_bp.route('/message', methods=['POST'])
@login_required
def assistant_message():
    """Recibe JSON {message, conversation_id?} y devuelve {ok, reply, conversation_id} en JSON."""
    data = request.get_json(force=True) or {}
    msg = (data.get('message') or '').strip()
    conv_id = data.get('conversation_id')

    if not msg:
        return jsonify({'ok': False, 'error': 'message required'}), 400

    # find or create conversation and persist user message
    try:
        conv = None
        if conv_id:
            conv = AssistantConversation.query.get(conv_id)
        if not conv:
            conv = AssistantConversation(id_usuario=getattr(current_user, 'id_usuario', None))
            db.session.add(conv)
            db.session.flush()

        # persist user message
        um = AssistantMessage(id_conversation=conv.id_conversation, id_usuario=getattr(current_user, 'id_usuario', None), role='user', content=msg)
        db.session.add(um)
        db.session.commit()
    except ProgrammingError as pe:
        # Tabla(s) faltante(s) en la BD: dar mensaje útil en lugar de 500
        current_app.logger.exception('Tabla del asistente no existe en la BD: %s', pe)
        db.session.rollback()
        return jsonify({'ok': False, 'error': 'La base de datos no tiene las tablas del asistente. Ejecuta scripts/create_assistant_tables.py y reinicia la aplicación.'}), 500
    except Exception:
        current_app.logger.exception('Error persistiendo conversación del asistente')
        db.session.rollback()
        return jsonify({'ok': False, 'error': 'Error interno al guardar la conversación.'}), 500

    # Prepare assistant reply.
    reply_text = None
    # Prefer local FAQ assistant if faq.json exists; otherwise respect USE_LOCAL_ASSISTANT env
    faq_path = Path(__file__).parent / 'faq.json'
    use_local_env = os.getenv('USE_LOCAL_ASSISTANT', '1') == '1'
    use_local = faq_path.exists() or use_local_env

    # Local FAQ-based assistant (free, fast). Load FAQ once from file if present.
    if use_local:
        try:
            faq_path = Path(__file__).parent / 'faq.json'
            if faq_path.exists():
                with faq_path.open('r', encoding='utf-8') as fh:
                    faq_items = json.load(fh)
            else:
                faq_items = []

            # simple matching: normalize (remove tildes/punctuation) and match by containment
            def normalize(s: str) -> str:
                s = (s or '').lower()
                # remove accents
                s = unicodedata.normalize('NFD', s)
                s = ''.join(ch for ch in s if not unicodedata.combining(ch))
                # remove punctuation: keep only word chars and whitespace
                # note: Python's `re` doesn't support Unicode \p{P} properties; use a safe fallback
                s = re.sub(r"[^\w\s]", ' ', s)
                s = re.sub(r"\s+", ' ', s).strip()
                return s

            ql = normalize(msg)
            # use INFO so it appears in default logs
            current_app.logger.info('Assistant FAQ: normalized user query: %s', ql)
            best_answer = None
            # first pass: direct normalized containment or exact equality
            general_match = None
            role_match = None
            for item in faq_items:
                q = item.get('q', '')
                nq = normalize(q)
                current_app.logger.info('Assistant FAQ: checking question normalized: %s', nq)
                if not nq:
                    continue
                # token overlap requirement to avoid unrelated fuzzy/direct containment matches
                def tokens(s):
                    return set([t for t in (s or '').split() if t])
                ql_toks = tokens(ql)
                nq_toks = tokens(nq)
                if nq == ql or (nq in ql or ql in nq) and (len(ql_toks.intersection(nq_toks)) > 0):
                    # check role preference
                    roles = item.get('roles') or []
                    if roles and any(getattr(current_user, 'has_role', lambda r: False)(r) for r in roles):
                        current_app.logger.info('Assistant FAQ: direct role-specific match found for %s (roles=%s)', nq, roles)
                        role_match = item.get('a')
                        break
                    if general_match is None:
                        general_match = item.get('a')

            if role_match:
                best_answer = role_match
            elif general_match:
                best_answer = general_match

            # second pass: token-coverage matching (e.g., most words of FAQ present in query)
            if not best_answer and faq_items:
                q_tokens = lambda s: [t for t in s.split() if t]
                ql_tokens = q_tokens(ql)
                general_match = None
                role_match = None
                for item in faq_items:
                    nq = normalize(item.get('q', ''))
                    nq_tokens = q_tokens(nq)
                    if not nq_tokens:
                        continue
                    inter = set(nq_tokens).intersection(set(ql_tokens))
                    cov = len(inter) / max(1, len(nq_tokens))
                    current_app.logger.info('Assistant FAQ: token cover for %s -> %s (cov=%.2f)', nq, inter, cov)
                    # if >=70% of FAQ words are present in the query, consider it a match
                    if cov >= 0.7:
                        roles = item.get('roles') or []
                        if roles and any(getattr(current_user, 'has_role', lambda r: False)(r) for r in roles):
                            role_match = item.get('a')
                            current_app.logger.info('Assistant FAQ: token-coverage role match for %s (cov=%.2f) roles=%s', nq, cov, roles)
                            break
                        if general_match is None:
                            general_match = item.get('a')

                if role_match:
                    best_answer = role_match
                elif general_match:
                    best_answer = general_match

            # third pass: fuzzy match using difflib on normalized questions (fallback)
            if not best_answer and faq_items:
                normalized_questions = [normalize(it.get('q', '')) for it in faq_items]
                current_app.logger.info('Assistant FAQ: normalized questions list: %s', normalized_questions)
                # get best match (more permissive cutoff)
                match = difflib.get_close_matches(ql, normalized_questions, n=1, cutoff=0.45)
                if match:
                    current_app.logger.info('Assistant FAQ: fuzzy match found: %s', match[0])
                    # ensure there's at least one token overlap between query and candidate question
                    candidate = match[0]
                    idx = normalized_questions.index(candidate)
                    cand_q = normalize(faq_items[idx].get('q', ''))
                    cand_toks = set([t for t in cand_q.split() if t])
                    if len(cand_toks.intersection(set(ql.split()))) == 0:
                        current_app.logger.info('Assistant FAQ: fuzzy candidate has no token overlap, ignoring')
                    else:
                        # try to prefer a role-specific fuzzy match
                        roles = faq_items[idx].get('roles') or []
                        if roles and any(getattr(current_user, 'has_role', lambda r: False)(r) for r in roles):
                            best_answer = faq_items[idx].get('a')
                        else:
                            # attempt fuzzy only against role-matching subset
                            normalized_questions_role = [normalize(it.get('q', '')) for it in faq_items if (it.get('roles') and any(getattr(current_user, 'has_role', lambda r: False)(r) for r in it.get('roles')))]
                            if normalized_questions_role:
                                match_role = difflib.get_close_matches(ql, normalized_questions_role, n=1, cutoff=0.45)
                                if match_role:
                                    mr = match_role[0]
                                    ridx = normalized_questions.index(mr)
                                    best_answer = faq_items[ridx].get('a')
                                else:
                                    best_answer = faq_items[idx].get('a')
                            else:
                                best_answer = faq_items[idx].get('a')
            # additional heuristic: keyword-based rules for common short queries
            if not best_answer:
                # if query mentions 'ticket' or 'incidenc' etc, try to find a FAQ with that keyword
                ql_words = set(ql.split())
                for item in faq_items:
                    nq = normalize(item.get('q', ''))
                    if not nq:
                        continue
                    if any(k in nq for k in ('ticket', 'incidenc', 'incidencia')) and any(k in ql for k in ('ticket', 'tickets', 'incidenc', 'incidencia', 'ver', 'donde')):
                        current_app.logger.info('Assistant FAQ: keyword heuristic matched FAQ %s for query %s', nq, ql)
                        best_answer = item.get('a')
                        break

            if best_answer:
                reply_text = best_answer
            else:
                # fallback local reply when no FAQ match
                reply_text = (
                    "Puedo ayudar con preguntas sobre el sistema (tickets, anuncios, permisos). "
                    "Prueba con preguntas como: '¿dónde veo los tickets?' o '¿cómo asigno un técnico?'. "
                    "Si necesitas una respuesta más amplia, habilita un servicio LLM configurando `OPENAI_API_KEY` en el servidor."
                )
        except Exception:
            current_app.logger.exception('Error cargando FAQ local del asistente')
            reply_text = "Lo siento, hubo un error interno cargando las respuestas locales del asistente."
    else:
        openai_key = os.getenv('OPENAI_API_KEY')
        if openai_key:
            try:
                import openai
                system_prompt = (
                    "Eres un asistente que ayuda a usar la aplicación Edificio App. "
                    "Responde de forma breve y, si citas archivos, indica la ruta."
                )
                # Build a compact conversation for the model (last few messages)
                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": msg}
                ]
                # Support both pre-1.0 and 1.x openai python clients
                # try to import RateLimitError class for targeted handling
                try:
                    from openai.error import RateLimitError as _RateLimitError
                except Exception:
                    _RateLimitError = getattr(openai, 'RateLimitError', None)

                if hasattr(openai, 'OpenAI'):
                    # openai>=1.0.0
                    client = openai.OpenAI(api_key=openai_key)
                    try:
                        resp = client.chat.completions.create(model=os.getenv('OPENAI_MODEL', 'gpt-3.5-turbo'), messages=messages, max_tokens=int(os.getenv('OPENAI_MAX_TOKENS', '500')))
                        # response structure: resp.choices[0].message.content
                        try:
                            reply_text = resp.choices[0].message.content.strip()
                        except Exception:
                            # fallback: try to stringify first choice
                            reply_text = getattr(resp.choices[0].message, 'content', str(resp.choices[0]))
                    except Exception as _e:
                        # check if it's a rate limit / quota error
                        if _RateLimitError and isinstance(_e, _RateLimitError):
                            current_app.logger.warning('OpenAI rate limit / quota exceeded: %s', _e)
                            return jsonify({'ok': False, 'error': 'Se ha excedido la cuota de OpenAI. Revisa tu plan/billing en platform.openai.com o usa un modelo más económico.'}), 429
                        raise
                else:
                    # legacy openai (pre-1.0)
                    openai.api_key = openai_key
                    try:
                        resp = openai.ChatCompletion.create(model=os.getenv('OPENAI_MODEL', 'gpt-3.5-turbo'), messages=messages, max_tokens=int(os.getenv('OPENAI_MAX_TOKENS', '500')))
                        reply_text = resp.choices[0].message.content.strip()
                    except Exception as _e:
                        if _RateLimitError and isinstance(_e, _RateLimitError):
                            current_app.logger.warning('OpenAI rate limit / quota exceeded (legacy client): %s', _e)
                            return jsonify({'ok': False, 'error': 'Se ha excedido la cuota de OpenAI. Revisa tu plan/billing en platform.openai.com o usa un modelo más económico.'}), 429
                        raise
            except Exception as e:
                current_app.logger.exception('Error calling OpenAI')
                reply_text = "Lo siento, ocurrió un error consultando el servicio de IA. Revisa la configuración de la API key."
        else:
            # fallback canned response suitable for offline/local assistant
            reply_text = (
                "Puedo ayudarte con la aplicación: puedes pedirme cosas como \"¿Cómo asigno un técnico?\" o \"¿Dónde veo los tickets?\". "
                "(Para respuestas más detalladas o basadas en LLM configura OPENAI_API_KEY en las variables de entorno)."
            )

    # persist assistant reply
    am = AssistantMessage(id_conversation=conv.id_conversation, role='assistant', content=reply_text)
    db.session.add(am)
    db.session.commit()

    return jsonify({'ok': True, 'reply': reply_text, 'conversation_id': conv.id_conversation})
