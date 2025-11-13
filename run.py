# /edificio_login/run.py
from app import create_app

app = create_app()

# Determina modo debug/production a partir de FLASK_DEBUG (por defecto ON en dev)
import os
debug_flag = os.getenv('FLASK_DEBUG', '1') in ('1', 'true', 'True')

# Iniciar scheduler de consumo solo en el proceso correcto:
# - en modo debug: iniciar únicamente en el reloader child (WERKZEUG_RUN_MAIN=='true')
# - en modo no-debug: iniciar siempre (proceso único)
if __name__ == '__main__':
    if os.getenv('CONSUMPTION_ENABLED', '0') == '1':
        if (not debug_flag) or (os.getenv('WERKZEUG_RUN_MAIN') == 'true'):
            from app.__init__ import start_consumption_scheduler
            start_consumption_scheduler(app)

    # Escucha en todas las interfaces
    app.run(host='0.0.0.0', port=5000, debug=debug_flag)
