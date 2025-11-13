# /edificio_login/test_mail.py
import os
from dotenv import load_dotenv
from flask import Flask
from flask_mail import Mail, Message

load_dotenv()
app = Flask(__name__)
app.config.update(
    MAIL_SERVER=os.getenv('MAIL_SERVER'),
    MAIL_PORT=int(os.getenv('MAIL_PORT', '587')),
    MAIL_USE_TLS=bool(int(os.getenv('MAIL_USE_TLS', '1'))),
    MAIL_USE_SSL=bool(int(os.getenv('MAIL_USE_SSL', '0'))),
    MAIL_USERNAME=os.getenv('MAIL_USERNAME'),
    MAIL_PASSWORD=os.getenv('MAIL_PASSWORD'),
    MAIL_DEFAULT_SENDER=os.getenv('MAIL_DEFAULT_SENDER'),
)
mail = Mail(app)

with app.app_context():
    try:
        msg = Message('Prueba SMTP', recipients=[os.getenv('MAIL_USERNAME')], body='Hola!')
        mail.send(msg)
        print('OK: enviado')
    except Exception as e:
        print('ERROR:', e)
