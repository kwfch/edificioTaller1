# /edificio-login/app/__init__.py
import os, time, atexit
from flask import Flask, redirect, url_for, flash, request, session
from dotenv import load_dotenv

from apscheduler.schedulers.background import BackgroundScheduler  # <- scheduler

from .extensions import db, login_manager, csrf, mail
from .models import Usuario

# Referencia global para evitar duplicar scheduler
scheduler = None



def create_app():
    
    load_dotenv()
    app = Flask(__name__, template_folder='templates', static_folder='static')
    app.config['CAPTCHA_ENABLED'] = os.getenv('CAPTCHA_ENABLED', '1') == '1'


    # --- Archivos estáticos / uploads ---
    app.config.update(
        UPLOAD_FOLDER=os.path.join(app.root_path, 'static', 'uploads'),
        MAX_CONTENT_LENGTH=10 * 1024 * 1024,  # 10 MB
    )
    # crea subcarpetas al iniciar
    os.makedirs(os.path.join(app.config['UPLOAD_FOLDER'], 'controles'), exist_ok=True)

    # --- Config base ---
    app.config['DEBUG_IMPERSONATE'] = os.getenv('DEBUG_IMPERSONATE', '0') == '1'

    app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'dev-secret')
    app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv('DATABASE_URL')
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

    # UI polling (ms) for consumption current endpoint
    try:
        ui_poll_env = os.getenv('CONSUMPTION_UI_POLL_MS', None)
        if ui_poll_env is not None and ui_poll_env != '':
            app.config['CONSUMPTION_UI_POLL_MS'] = int(ui_poll_env)
        else:
            # Si no está definido, derivar del intervalo de generación (segundos -> ms)
            try:
                gen_s = int(os.getenv('CONSUMPTION_GENERATE_SECONDS', '60'))
            except Exception:
                gen_s = 60
            # mínimo 250ms para evitar polling excesivo
            app.config['CONSUMPTION_UI_POLL_MS'] = max(250, gen_s * 1000)
    except Exception:
        app.config['CONSUMPTION_UI_POLL_MS'] = 5000
    try:
        app.logger.info('CONSUMPTION_UI_POLL_MS=%s ms (CONSUMPTION_GENERATE_SECONDS=%s)',
                        app.config.get('CONSUMPTION_UI_POLL_MS'), os.getenv('CONSUMPTION_GENERATE_SECONDS', ''))
    except Exception:
        pass

    # Filtros Jinja (ya existentes en tu utils)
    from .utils import to_local, format_dt, utcnow
    app.jinja_env.filters['localtime'] = to_local   # devuelve datetime en hora local
    app.jinja_env.filters['format_dt'] = format_dt  # devuelve string formateado

    # --- Config de correo desde .env ---
    app.config.update(
        MAIL_SERVER=os.getenv('MAIL_SERVER', 'localhost'),
        MAIL_PORT=int(os.getenv('MAIL_PORT', '25')),
        MAIL_USE_TLS=bool(int(os.getenv('MAIL_USE_TLS', '0'))),
        MAIL_USE_SSL=bool(int(os.getenv('MAIL_USE_SSL', '0'))),
        MAIL_USERNAME=os.getenv('MAIL_USERNAME'),
        MAIL_PASSWORD=os.getenv('MAIL_PASSWORD'),
        MAIL_DEFAULT_SENDER=os.getenv('MAIL_DEFAULT_SENDER'),
    )

    # Cookies más seguras (ajusta SESSION_COOKIE_SECURE=True si usas HTTPS)
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        REMEMBER_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=False,
    )

    # Inicialización de extensiones
    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    mail.init_app(app)

    # Config LoginManager
    login_manager.login_view = 'auth.login'
    login_manager.login_message_category = 'warning'

    @login_manager.user_loader
    def load_user(user_id):
        return Usuario.query.get(int(user_id))

    # Blueprints
    from .auth.routes import auth_bp
    from .admin.routes import admin_bp
    from .resident.routes import resident_bp
    from .chat.routes import chat_bp
    from .assistant.routes import assistant_bp
    app.register_blueprint(auth_bp, url_prefix='/auth')
    app.register_blueprint(admin_bp, url_prefix='/admin')
    app.register_blueprint(resident_bp, url_prefix='/resident')
    app.register_blueprint(chat_bp, url_prefix='/chat')
    app.register_blueprint(assistant_bp, url_prefix='/assistant')
    
    #=====PAGO MANTENIMIENTO BLUEPRINT =====    
    # dentro de create_app() en app/__init__.py, junto a otros blueprints
    from .pago_mantenimiento import pago_mantenimiento_bp
    app.register_blueprint(pago_mantenimiento_bp, url_prefix='/pago_mantenimiento')
    
    # ===== PAGO ALQUILER BLUEPRINT =====
    from .pago_alquiler import pago_alquiler_bp
    app.register_blueprint(pago_alquiler_bp, url_prefix='/pago_alquiler')
    
    #======== TECNICO =============
    from .tecnico import tecnico_bp
    app.register_blueprint(tecnico_bp, url_prefix='/tecnico')
    
    # ===== PAGO PERSONAL BLUEPRINT =====
    # dentro de create_app() en app/__init__.py, después de importar blueprints existentes:
    from .pago_personal import pago_bp as pago_personal_bp
    app.register_blueprint(pago_personal_bp, url_prefix='/pago_personal')
    # Fallback: si por alguna razón las rutas del blueprint no quedaron registradas
    # (p. ej. import/carga parcial), asegurar que el endpoint administrativo
    # `pago_personal.admin_tecnicos_list` exista para que templates con
    # url_for(...) no rompan con BuildError.
    try:
        existing_eps = {r.endpoint for r in app.url_map.iter_rules()}
        if 'pago_personal.admin_tecnicos_list' not in existing_eps:
            # importar el módulo donde se definió la vista y registrar la regla
            try:
                from . import pago_personal as _pp_mod
                view_func = getattr(_pp_mod.routes, 'admin_tecnicos_list', None)
            except Exception:
                view_func = None

            if view_func:
                app.add_url_rule('/pago_personal/admin/tecnicos', endpoint='pago_personal.admin_tecnicos_list', view_func=view_func, methods=['GET'])
                try:
                    app.logger.info('Fallback: registered pago_personal.admin_tecnicos_list manually')
                except Exception:
                    pass
    except Exception:
        try:
            app.logger.exception('Error comprobando/registrando fallback para pago_personal.admin_tecnicos_list')
        except Exception:
            pass


    # --- Expiración por inactividad ---
    # Cambia el tiempo desde .env si quieres: IDLE_TIMEOUT_MINUTES=15
    IDLE_TIMEOUT_MINUTES = int(os.getenv('IDLE_TIMEOUT_MINUTES', '15'))
    # Cookie "deslizante": se refresca en cada request
    app.config.setdefault('SESSION_REFRESH_EACH_REQUEST', True)

    @app.before_request
    def enforce_idle_timeout():
        # Ignora archivos estáticos
        if request.endpoint == 'static':
            return

        now = time.time()
        last = session.get('last_activity')

        from flask_login import current_user, logout_user

        if current_user.is_authenticated:
            if last is not None and (now - float(last)) > IDLE_TIMEOUT_MINUTES * 60:
                # Expiró por inactividad
                logout_user()
                session.pop('last_activity', None)
                flash(f'Tu sesión expiró por inactividad (>{IDLE_TIMEOUT_MINUTES} min).', 'warning')
                return redirect(url_for('auth.login'))
            # Actualiza timestamp de última actividad
            session['last_activity'] = now
        else:
            # Usuario anónimo: limpia el marcador si existiera
            session.pop('last_activity', None)

    # Ruta raíz
    @app.route('/')
    def index():
        from flask_login import current_user
        if not current_user.is_authenticated:
            return redirect(url_for('auth.login'))
        if current_user.has_role('Administrador'):
            return redirect(url_for('admin.dashboard'))
        elif current_user.has_role('Residente'):
            return redirect(url_for('resident.dashboard'))
        elif current_user.has_role('Tecnico'):
            return redirect(url_for('tecnico.dashboard'))  # o a otro dashboard si aplica
        else:
            return redirect(url_for('auth.login'))

    # --- Iniciar scheduler de recordatorios ---
    if os.getenv('REMINDERS_ENABLED', '0') == '1':
        start_reminder_scheduler(app)

    @app.context_processor
    def inject_app_objects():
        from flask import current_app
        return {
            "current_app": current_app,
            "config": current_app.config,
        }
    
    # --- Archivos PWA ---
    from flask import send_from_directory

    # -------------------------------
    # RUTAS PWA (manifest + service worker)
    # -------------------------------

    @app.route('/manifest.json')
    def manifest():
        return send_from_directory(app.static_folder, 'manifest.json', mimetype='application/json')

    # --- SERVICE WORKER ---
    @app.route('/service-worker.js')
    def service_worker():
        return send_from_directory(app.static_folder, 'service-worker.js')

    # --- EVITAR PANTALLA DE NGROK ---
    @app.after_request
    def skip_ngrok_warning(response):
        # Evita que ngrok muestre la pantalla de advertencia
        response.headers['ngrok-skip-browser-warning'] = 'true'
        return response

    return app



def start_reminder_scheduler(app: Flask):
    global scheduler
    if getattr(app, "_reminder_scheduler_started", False):
        return  # ya iniciado en este proceso

    # Evitar doble arranque con reloader de Flask
    if app.debug and os.getenv('WERKZEUG_RUN_MAIN') != 'true':
        return

    poll = int(os.getenv('REMINDERS_POLL_SECONDS', '60'))
    sch = BackgroundScheduler(daemon=True)

    def job():
        with app.app_context():
            from .services.reminders import run_reminders
            run_reminders()

    # Evita duplicar el job si el scheduler se reusa
    existing = [j.id for j in sch.get_jobs()]
    if 'reminders' not in existing:
        sch.add_job(job, 'interval', seconds=poll, id='reminders',
                    coalesce=True, max_instances=1, replace_existing=True)

    sch.start()
    scheduler = sch
    app._reminder_scheduler_started = True


def start_consumption_scheduler(app: Flask):
    global scheduler
    if getattr(app, "_consumption_scheduler_started", False):
        return

    # Evitar doble arranque con reloader
    if app.debug and os.getenv('WERKZEUG_RUN_MAIN') != 'true':
        return

    # Import dinámico y resiliente: usar importlib para obtener más información en caso de fallo
    try:
        import importlib, io
        # Use the stable implementation module to avoid relying on potentially-truncated
        # editor files. consumption_impl.py is committed and should be stable.
        mod = importlib.import_module('app.services.consumption_impl')
        # Log the module file path
        try:
            app.logger.info('app.services.consumption_impl __file__=%s', getattr(mod, '__file__', None))
        except Exception:
            pass
        # If possible, dump the head of the source file to logs for diagnosis
        try:
            mf = getattr(mod, '__file__', None)
            if mf:
                with open(mf, 'r', encoding='utf-8') as fh:
                    head = ''.join([next(fh) for _ in range(20)])
                app.logger.info('head of %s:\n%s', mf, head)
        except StopIteration:
            pass
        except Exception:
            try:
                app.logger.exception('No se pudo leer el archivo del módulo app.services.consumption_impl')
            except Exception:
                pass

        run_consumption_tick = getattr(mod, 'run_consumption_tick', None)
        if run_consumption_tick is None:
            try:
                available = sorted([n for n in dir(mod) if not n.startswith('_')])
                app.logger.error('app.services.consumption_impl cargado pero no tiene run_consumption_tick; atributos: %s', available)
            except Exception:
                app.logger.error('app.services.consumption_impl cargado pero no tiene run_consumption_tick (no se pudo listar atributos)')
            return
    except Exception:
        try:
            app.logger.exception('No se pudo importar app.services.consumption_impl')
        except Exception:
            pass
        return
    poll = int(os.getenv('CONSUMPTION_PERSIST_SECONDS', '300'))

    sch = BackgroundScheduler(daemon=True)

    def job():
        with app.app_context():
            run_consumption_tick(app)

    existing = [j.id for j in sch.get_jobs()]
    if 'consumption' not in existing:
        sch.add_job(job, 'interval', seconds=poll, id='consumption',
                    coalesce=True, max_instances=1, replace_existing=True)

    # Además programamos un job más frecuente que genera valores instantáneos
    try:
        gen_poll = int(os.getenv('CONSUMPTION_GENERATE_SECONDS', '60'))
    except Exception:
        gen_poll = 60

    def gen_job():
        with app.app_context():
            try:
                gen_mod = importlib.import_module('app.services.consumption_impl')
                gen_func = getattr(gen_mod, 'generate_once', None)
                if gen_func:
                    gen_func(app)
            except Exception:
                try:
                    app.logger.exception('Error running generate_once')
                except Exception:
                    pass

    existing = [j.id for j in sch.get_jobs()]
    if 'consumption_generate' not in existing:
        sch.add_job(gen_job, 'interval', seconds=gen_poll, id='consumption_generate',
                    coalesce=True, max_instances=1, replace_existing=True)
        try:
            app.logger.info('Scheduled consumption_generate every %s seconds', gen_poll)
        except Exception:
            pass

    sch.start()
    scheduler = sch
    app._consumption_scheduler_started = True
    # Registrar el momento de inicio del módulo de consumo para que la UI solo muestre lecturas desde aquí
    try:
        import datetime as _dt
        try:
            tz_offset = int(os.getenv('CONSUMPTION_TZ_OFFSET_HOURS', '-4'))
        except Exception:
            tz_offset = -4
        app.config['CONSUMPTION_STARTED_AT'] = _dt.datetime.utcnow() + _dt.timedelta(hours=tz_offset)
    except Exception:
        pass
    

