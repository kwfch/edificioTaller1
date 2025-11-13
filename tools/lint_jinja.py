from jinja2 import Environment, meta, TemplateSyntaxError
import os
errors = []
env = Environment()
for dirpath, dirs, files in os.walk('app'):
    for f in files:
        if f.endswith('.html'):
            p = os.path.join(dirpath, f)
            try:
                s = open(p, encoding='utf-8').read()
                env.parse(s)
            except TemplateSyntaxError as e:
                errors.append((p, e.lineno, str(e)))
            except Exception as e:
                errors.append((p, None, repr(e)))
if not errors:
    print('No Jinja syntax errors found.')
else:
    for p, lineno, msg in errors:
        print(p, 'line', lineno, '->', msg)
