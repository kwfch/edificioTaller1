# /edificio-login/diag_import.py
import importlib, traceback
try:
    mod = importlib.import_module('app.services.consumption')
    print('module file:', getattr(mod, '__file__', None))
    print('attrs:', sorted([n for n in dir(mod) if not n.startswith('_')]))
    mf = getattr(mod, '__file__', None)
    if mf:
        print('\nHEAD OF FILE:\n')
        with open(mf, 'r', encoding='utf-8') as fh:
            for i, line in enumerate(fh):
                print(f'{i+1:03d}: {line.rstrip()}')
                if i >= 19:
                    break
except Exception:
    traceback.print_exc()
