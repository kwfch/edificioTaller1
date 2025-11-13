import sys, traceback
from importlib import import_module

sys.path.insert(0, '.')

try:
    from app import create_app
except Exception:
    print('ERROR importing create_app:')
    traceback.print_exc()
    raise

app = create_app()
print('App created.')

print('\n-- Blueprints registered --')
print(sorted(list(app.blueprints.keys())))

print('\n-- All endpoints containing pago_personal --')
eps = [e for e in sorted(app.view_functions.keys()) if e.startswith('pago_personal')]
for e in eps:
    print(e)
if not eps:
    print('(none)')

# inspect the blueprint object
try:
    import app.pago_personal as pp
    print('\nImported app.pago_personal module:', getattr(pp, '__file__', None))
    bp = getattr(pp, 'pago_bp', None)
    print('pago_bp present?:', bp is not None)
    try:
        print('pago_bp.name:', bp.name)
    except Exception:
        pass
    try:
        print('pago_bp.deferred_functions length:', len(getattr(bp, 'deferred_functions', [])))
    except Exception:
        pass
except Exception:
    print('Error importing app.pago_personal:')
    traceback.print_exc()

# try importing routes module explicitly and inspect
try:
    import importlib
    routes_mod = importlib.import_module('app.pago_personal.routes')
    print('\nImported routes module:', getattr(routes_mod, '__file__', None))
    print('routes_mod repr:', repr(routes_mod))
    print('routes_mod type:', type(routes_mod))
    all_dir = dir(routes_mod)
    print('Full dir() of routes_mod (count=%s):' % len(all_dir))
    print(all_dir)
    attrs = [n for n in all_dir if not n.startswith('_')]
    print('Top-level attrs in routes module (sample 50):', attrs[:50])
    has_admin = hasattr(routes_mod, 'admin_tecnicos_list')
    print('routes_mod has admin_tecnicos_list?:', has_admin)
    if has_admin:
        func = getattr(routes_mod, 'admin_tecnicos_list')
        print('admin_tecnicos_list callable?', callable(func))
        try:
            print('admin_tecnicos_list __module__:', func.__module__)
            print('admin_tecnicos_list __name__:', func.__name__)
        except Exception:
            pass
except Exception:
    print('Error importing routes module:')
    traceback.print_exc()

# print route rules for blueprint if present
print('\n-- Rules for pago_personal from app.url_map --')
from werkzeug.routing import Rule
for rule in sorted(app.url_map.iter_rules(), key=lambda r: r.rule):
    if rule.rule.startswith('/pago_personal'):
        print(rule.rule, '->', rule.endpoint, rule.methods)

print('\nsys.modules entries (app.pago_personal*):')
import sys
for k in sorted([k for k in sys.modules.keys() if k.startswith('app.pago_personal')]):
    print(k, '->', type(sys.modules[k]), getattr(sys.modules[k], '__file__', None))

print('\nAttempting forced re-import of app.pago_personal.routes to capture any import-time exception...')
try:
    # Remove cached modules to force re-execution
    if 'app.pago_personal.routes' in sys.modules:
        del sys.modules['app.pago_personal.routes']
    if 'app.pago_personal' in sys.modules:
        del sys.modules['app.pago_personal']
    import importlib
    routes_mod = importlib.import_module('app.pago_personal.routes')
    print('Forced import succeeded; dir length=', len(dir(routes_mod)))
except Exception:
    print('Forced import raised:')
    traceback.print_exc()

print('\nDone.')

print('\nAttempting to exec routes.py in isolated namespace to capture syntax/runtime errors...')
try:
    import pathlib
    p = pathlib.Path('app/pago_personal/routes.py')
    src = p.read_text(encoding='utf-8')
    ns = {}
    exec(compile(src, str(p), 'exec'), ns)
    public = [k for k in ns.keys() if not k.startswith('_')]
    print('exec succeeded; public names count=', len(public))
    print('sample public names:', public[:50])
except Exception:
    print('exec raised:')
    traceback.print_exc()

print('\nAttempting to parse routes.py with ast to list top-level function/class defs...')
try:
    import ast
    import pathlib
    p = pathlib.Path('app/pago_personal/routes.py')
    src = p.read_text(encoding='utf-8')
    mod = ast.parse(src, filename=str(p))
    fns = [n.name for n in mod.body if isinstance(n, ast.FunctionDef)]
    classes = [n.name for n in mod.body if isinstance(n, ast.ClassDef)]
    print('AST top-level functions count:', len(fns))
    print('Sample function names:', fns[:20])
    print('AST top-level classes count:', len(classes))
    print('Sample class names:', classes[:20])
except Exception:
    print('AST parse raised:')
    traceback.print_exc()
