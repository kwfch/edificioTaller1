# /edificio-login/migrate_passwords.py
import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from werkzeug.security import generate_password_hash

load_dotenv()
engine = create_engine(os.getenv('DATABASE_URL'))

with engine.begin() as conn:
    # Detecta filas que NO tienen hash (ni scrypt ni pbkdf2)
    rows = conn.execute(text("""
        SELECT id_usuario, hash_password
        FROM usuario
        WHERE hash_password IS NOT NULL
          AND hash_password NOT LIKE 'scrypt:%'
          AND hash_password NOT LIKE 'pbkdf2:%'
    """)).fetchall()

    for uid, plain in rows:
        if plain is None or plain.strip() == '':
            continue
        new_hash = generate_password_hash(plain)  # scrypt por defecto
        conn.execute(text("""
            UPDATE usuario SET hash_password=:h WHERE id_usuario=:u
        """), {"h": new_hash, "u": uid})

print("Listo: contraseñas legacy migradas a hash.")
