p = 'app/pago_personal/routes.py'
with open(p, 'rb') as fh:
    b = fh.read()
print('bytes len=', len(b))
print(b[:1000])
