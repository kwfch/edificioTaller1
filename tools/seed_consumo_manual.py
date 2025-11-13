#!/usr/bin/env python3
"""Script pequeño para insertar filas de Consumo manualmente (útil para pruebas).

Uso:
  python tools/seed_consumo_manual.py --departamento 1 --tipo agua --lectura 0.5 --medido_en "2025-10-12T08:15:00"
  python tools/seed_consumo_manual.py --departamento 2 --tipo luz --lectura 1.2 --medido_en now

El campo medido_en acepta formato ISO (YYYY-MM-DDThh:mm:ss) o la palabra 'now'.
"""
import argparse
import sys
import datetime as dt

from app import create_app
from app.extensions import db
from app.models import Consumo, Departamento


def parse_dt(s: str):
    if not s:
        return None
    s = s.strip()
    if s.lower() in ('now', 'ahora'):
        return dt.datetime.utcnow()
    # Try fromisoformat
    try:
        return dt.datetime.fromisoformat(s)
    except Exception:
        # try common format
        try:
            return dt.datetime.strptime(s, '%Y-%m-%d %H:%M:%S')
        except Exception:
            try:
                return dt.datetime.strptime(s, '%Y-%m-%dT%H:%M:%S')
            except Exception:
                raise ValueError('Formato de fecha inválido: use ISO 8601 (YYYY-MM-DDThh:mm:ss) o "now"')


def main(argv=None):
    p = argparse.ArgumentParser(description='Insertar Consumo manual (pruebas)')
    p.add_argument('--departamento', '-d', type=int, required=True, help='ID del departamento')
    p.add_argument('--tipo', '-t', choices=['agua', 'luz', 'gas'], required=True, help='tipo de consumo')
    p.add_argument('--lectura', '-l', type=float, required=True, help='valor de la lectura (float)')
    p.add_argument('--medido_en', '-m', type=str, default='now', help='Fecha ISO (YYYY-MM-DDThh:mm:ss) o now')
    p.add_argument('--unidad', '-u', type=str, default=None, help='Unidad opcional (ej. m3, kWh)')
    args = p.parse_args(argv)

    mea = parse_dt(args.medido_en)
    if mea is None:
        print('medido_en inválido', file=sys.stderr)
        return 2

    app = create_app()
    with app.app_context():
        dep = Departamento.query.filter_by(id_departamento=args.departamento).first()
        if not dep:
            print(f'Departamento {args.departamento} no existe.', file=sys.stderr)
            return 3

        unidad = args.unidad or ( 'm3' if args.tipo in ('agua','gas') else 'kWh' )
        c = Consumo(id_departamento=args.departamento, tipo=args.tipo, lectura=args.lectura, unidad=unidad, medido_en=mea)
        db.session.add(c)
        try:
            db.session.commit()
            print(f'Insertado Consumo id={c.id_consumo if hasattr(c, "id_consumo") else "?"} departamento={args.departamento} tipo={args.tipo} lectura={args.lectura} medido_en={mea.isoformat()}')
            return 0
        except Exception as e:
            db.session.rollback()
            print('Error al insertar:', e, file=sys.stderr)
            return 4


if __name__ == '__main__':
    raise SystemExit(main())
