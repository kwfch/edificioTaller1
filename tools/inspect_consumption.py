import os
import sys
import importlib
import importlib.util


def print_sep():
    print('\n' + '-' * 60 + '\n')


def read_head(path, n=500):
    try:
        with open(path, 'rb') as f:
            data = f.read(n)
            return data
    except Exception as e:
        return f'ERROR reading file: {e}'


def try_import_module(mod_name):
    try:
        mod = importlib.import_module(mod_name)
        attrs = sorted([a for a in dir(mod) if not a.startswith('_')])
        return (getattr(mod, '__file__', None), attrs)
    except Exception as e:
        return (f'IMPORT ERROR: {e}', [])


def import_from_path(path, name):
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        attrs = sorted([a for a in dir(mod) if not a.startswith('_')])
        return (getattr(mod, '__file__', None), attrs)
    except Exception as e:
        return (f'IMPORT FROM PATH ERROR: {e}', [])


def write_test_copy(dest_path, content_bytes):
    try:
        with open(dest_path, 'wb') as f:
            f.write(content_bytes)
        return True, None
    except Exception as e:
        return False, str(e)


def main():
    base = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
    target = os.path.join(base, 'app', 'services', 'consumption.py')

    print('target path:', target)
    print('exists:', os.path.exists(target))
    try:
        print('stat.st_size:', os.stat(target).st_size)
    except Exception as e:
        print('stat error:', e)

    print_sep()
    head = read_head(target, 2000)
    if isinstance(head, bytes):
        print('HEAD OF FILE (bytes):')
        try:
            print(head.decode('utf-8', errors='replace'))
        except Exception:
            print(repr(head))
    else:
        print(head)

    print_sep()
    print('Attempting regular import: import app.services.consumption')
    mfile, attrs = try_import_module('app.services.consumption')
    print('module file:', mfile)
    print('attrs:', attrs)

    print_sep()
    print('Attempting import from path via importlib')
    mfile2, attrs2 = import_from_path(target, 'consumption_by_path')
    print('module file:', mfile2)
    print('attrs:', attrs2)

    print_sep()
    # Write a copy test file to see if file writes work
    copy_path = os.path.join(base, 'app', 'services', 'consumption_injected.py')
    content = b"""
import os
def run_consumption_tick(app):
    print('injected run_consumption_tick called')
"""
    ok, err = write_test_copy(copy_path, content)
    print('wrote test copy:', copy_path, 'ok=', ok, 'err=', err)
    try:
        print('stat copy size:', os.stat(copy_path).st_size)
    except Exception as e:
        print('stat copy error:', e)

    print_sep()
    print('Attempting import of injected file by path')
    mfile3, attrs3 = import_from_path(copy_path, 'consumption_injected')
    print('module file:', mfile3)
    print('attrs:', attrs3)


if __name__ == '__main__':
    main()
