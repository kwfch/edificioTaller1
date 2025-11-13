# /edificio-login/app/models.py
from .extensions import db
from flask_login import UserMixin
import datetime as dt


#login con huella
# --- PASSKEYS / WEBAUTHN ---
class WebAuthnCredential(db.Model):
    __tablename__ = 'webauthn_credential'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer,
                        db.ForeignKey('usuario.id_usuario', ondelete='CASCADE'),
                        nullable=False)
    # IDs y claves en base64url para simplicidad
    credential_id = db.Column(db.String(255), unique=True, nullable=False)  # b64url
    public_key = db.Column(db.LargeBinary, nullable=False)                  # bytes COSE
    sign_count = db.Column(db.Integer, default=0, nullable=False)
    transports = db.Column(db.String(120))
    backup_eligible = db.Column(db.Boolean, default=False)
    backup_state = db.Column(db.Boolean, default=False)
    name = db.Column(db.String(120))
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)
    last_used_at = db.Column(db.DateTime)

    user = db.relationship('Usuario', backref=db.backref('passkeys', lazy='dynamic'))

#-------------------


class Rol(db.Model):
    __tablename__ = 'rol'
    id_rol = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(50), unique=True, nullable=False)
    descripcion = db.Column(db.String(255))
    # Costo opcional asociado al rol (nullable: puede no tener costo)
    costo = db.Column(db.Numeric(10,2), nullable=True)

class UsuarioRol(db.Model):
    __tablename__ = 'usuario_rol'
    id_usuario = db.Column(db.Integer, db.ForeignKey('usuario.id_usuario'), primary_key=True)
    id_rol = db.Column(db.Integer, db.ForeignKey('rol.id_rol'), primary_key=True)

class Usuario(db.Model, UserMixin):
    __tablename__ = 'usuario'
    id_usuario = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(60), unique=True, nullable=False)
    correo = db.Column(db.String(120), unique=True, nullable=False)
    hash_password = db.Column(db.String(255), nullable=False)
    telefono = db.Column(db.String(30))
    # Datos bancarios opcionales para pagos al personal
    numero_cuenta = db.Column(db.String(64), nullable=True)
    tipo_cuenta = db.Column(db.String(30), nullable=True)  # valores esperados: 'corriente' | 'caja_ahorros'
    estado = db.Column(db.String(20))
    intentos_fallidos = db.Column(db.Integer, nullable=False, default=0, server_default='0')
    bloqueado_hasta   = db.Column(db.DateTime, nullable=True)

    roles = db.relationship('Rol', secondary='usuario_rol',
                            primaryjoin=(UsuarioRol.id_usuario == id_usuario),
                            secondaryjoin=(UsuarioRol.id_rol == Rol.id_rol),
                            backref='usuarios')

    def get_id(self):
        return str(self.id_usuario)

    def has_role(self, nombre_rol: str) -> bool:
        return any(r.nombre.lower() == nombre_rol.lower() for r in self.roles)


class Departamento(db.Model):
    __tablename__ = 'departamento'
    id_departamento = db.Column(db.Integer, primary_key=True)
    id_edificio = db.Column(db.Integer, db.ForeignKey('edificio.id_edificio'), nullable=False)
    numero = db.Column(db.String(20), nullable=False)
    # columnas adicionales que existen en la tabla DB pero faltaban en el modelo
    piso = db.Column(db.Integer, nullable=True)
    metros2 = db.Column(db.Numeric(10,2), nullable=True)
    propietario_id = db.Column(db.Integer, db.ForeignKey('usuario.id_usuario'), nullable=True)
    
    # nuevos campos
    alquiler = db.Column(db.Numeric(10, 2), nullable=True)
    mantenimiento = db.Column(db.Numeric(10, 2), nullable=True)
    
    estado = db.Column(db.Enum('ocupado','desocupado','mantenimiento', name='departamento_estado'), nullable=False, server_default='desocupado')
    # relaciones
    edificio = db.relationship('Edificio', backref=db.backref('departamentos', lazy='dynamic'), lazy='joined')
    propietario = db.relationship('Usuario', backref=db.backref('propiedades', lazy='dynamic'), foreign_keys=[propietario_id], lazy='joined')





#añadir seguridad
from .extensions import db
from flask_login import UserMixin

# ... (tus modelos existentes)

class TwoFactorCode(db.Model):
    __tablename__ = 'two_factor_code'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('usuario.id_usuario'), nullable=False)
    code = db.Column(db.String(10), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    used = db.Column(db.Boolean, default=False)


# app/models.py (añade estas clases si no existen)
from .extensions import db

class Edificio(db.Model):
    __tablename__ = 'edificio'
    id_edificio = db.Column(db.Integer, primary_key=True)
    nombre      = db.Column(db.String(120), nullable=False)
    direccion   = db.Column(db.String(200))

    def __repr__(self):
        return f"<Edificio {self.id_edificio} {self.nombre!r}>"

class Activo(db.Model):
    __tablename__ = 'activo'
    id_activo   = db.Column(db.Integer, primary_key=True)
    # AHORA enlazado a edificio y NO nulo (coincide con tu schema)
    id_edificio = db.Column(db.Integer, db.ForeignKey('edificio.id_edificio'), nullable=False)
    nombre      = db.Column(db.String(120), nullable=False)
    categoria   = db.Column(db.String(80))
    estado      = db.Column(db.String(40))
    ubicacion   = db.Column(db.String(200))

    edificio    = db.relationship('Edificio', backref='activos', lazy='joined')

    def __repr__(self):
        return f"<Activo {self.id_activo} {self.nombre!r}>"

class TicketIncidencia(db.Model):
    __tablename__ = 'ticket_incidencia'
    id_ticket    = db.Column(db.Integer, primary_key=True)

    id_residente = db.Column(db.Integer, db.ForeignKey('residente.id_residente'), nullable=False)
    id_admin     = db.Column(db.Integer, db.ForeignKey('administrador.id_admin'), nullable=True)  # puede ser NULL
    id_activo    = db.Column(db.Integer, db.ForeignKey('activo.id_activo'), nullable=False)

    titulo       = db.Column(db.String(120), nullable=False)
    descripcion  = db.Column(db.Text, nullable=False)
    prioridad    = db.Column(db.String(20), nullable=False, default='Media', server_default='Media')
    estado       = db.Column(db.String(20), nullable=False, default='Abierto', server_default='Abierto')
    creado_en    = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())

    # OJO: en tu BD, 'asignado_a' referencia personal_tecnico.id_tecnico
    asignado_a   = db.Column(db.Integer, db.ForeignKey('personal_tecnico.id_tecnico'), nullable=True)

    # Programación: fecha y hora en que se solicita atención (opcional)
    scheduled_fecha = db.Column(db.Date, nullable=True)
    scheduled_hora  = db.Column(db.Time, nullable=True)
    fotos = db.Column(db.Text, nullable=True)  # Guarda rutas en JSON o texto
    # Costo asociado por el trabajo del técnico. Null hasta que se asigne.
    costo = db.Column(db.Numeric(10,2), nullable=True)
    costo_guardado_en = db.Column(db.DateTime, nullable=True)

    # Relaciones (por nombre de clase, sin imports internos)
    residente        = db.relationship('Residente',     backref='tickets',        lazy='joined')
    admin            = db.relationship('Administrador',  backref='tickets',       lazy='joined')
    activo           = db.relationship('Activo',         backref='tickets',       lazy='joined')
    tecnico_asignado = db.relationship('PersonalTecnico', foreign_keys=[asignado_a], lazy='joined')

    def __repr__(self):
        return f"<Ticket #{self.id_ticket} {self.titulo!r}>"

from .extensions import db

class Administrador(db.Model):
    __tablename__ = 'administrador'
    id_admin   = db.Column(db.Integer, primary_key=True)
    id_usuario = db.Column(db.Integer, db.ForeignKey('usuario.id_usuario'), nullable=False)

    usuario = db.relationship('Usuario', backref='administrador', lazy='joined')



# app/models.py
from .extensions import db

class PersonalTecnico(db.Model):
    __tablename__ = 'personal_tecnico'
    id_tecnico = db.Column(db.Integer, primary_key=True)
    id_usuario = db.Column(db.Integer, db.ForeignKey('usuario.id_usuario'), nullable=False)
    # columnas extra si las tienes (especialidad, etc.)
    usuario = db.relationship('Usuario', lazy='joined')


class Residente(db.Model):
    __tablename__ = 'residente'
    id_residente = db.Column(db.Integer, primary_key=True)
    id_usuario   = db.Column(db.Integer, db.ForeignKey('usuario.id_usuario'), nullable=False, unique=True)
    id_departamento = db.Column(db.Integer, db.ForeignKey('departamento.id_departamento'), nullable=False)
    tipo = db.Column(db.String(20))

    # relación al Usuario (one-to-one)
    usuario = db.relationship(
        'Usuario',
        backref=db.backref('residente', uselist=False),
        primaryjoin='Residente.id_usuario == Usuario.id_usuario',
        lazy='joined'
    )

    # ✅ relación hacia Departamento (faltaba)
    departamento = db.relationship(
        'Departamento',
        backref=db.backref('residentes', lazy='dynamic'),
        primaryjoin='Residente.id_departamento == Departamento.id_departamento',
        lazy='joined'
    )



class AreaComun(db.Model):
    __tablename__ = 'area_comun'
    id_area     = db.Column(db.Integer, primary_key=True)
    id_edificio = db.Column(db.Integer, db.ForeignKey('edificio.id_edificio'), nullable=False)
    tipo = db.Column(db.String(80), nullable=False)
    nombre      = db.Column(db.String(80),  nullable=False)   # ej: Gimnasio Torre A
    capacidad   = db.Column(db.Integer)                       # opcional
    horario     = db.Column(db.String(50))                    # ej: 08:00-20:00
    estado      = db.Column(db.String(20), nullable=False, default='disponible')  # nuevo
    costo       = db.Column(db.Numeric(10,2), nullable=True)

    edificio = db.relationship('Edificio', backref=db.backref('areas', lazy='dynamic'))



class Reserva(db.Model):
    __tablename__ = 'reserva'
    id_reserva   = db.Column(db.Integer, primary_key=True)
    id_area      = db.Column(db.Integer, db.ForeignKey('area_comun.id_area'), nullable=False)
    id_residente = db.Column(db.Integer, db.ForeignKey('residente.id_residente'), nullable=False)
    fecha        = db.Column(db.Date, nullable=False)
    hora_inicio  = db.Column(db.Time, nullable=False)
    hora_fin     = db.Column(db.Time, nullable=False)
    estado       = db.Column(db.String(20), nullable=False, default='pendiente')  # pendiente, confirmada, cancelada, usada

    area       = db.relationship('AreaComun', backref=db.backref('reservas', lazy='dynamic'))
    residente  = db.relationship('Residente', backref=db.backref('reservas', lazy='dynamic'))
    checkin_reminder_before_sent_at  = db.Column(db.DateTime, nullable=True)
    checkin_reminder_after_sent_at   = db.Column(db.DateTime, nullable=True)
    checkout_reminder_before_sent_at = db.Column(db.DateTime, nullable=True)
    checkout_reminder_after_sent_at  = db.Column(db.DateTime, nullable=True)






#verificar estado de area comun, check
# --- al inicio del archivo ---
import datetime as dt
from sqlalchemy.dialects.mysql import LONGTEXT

# ...tus modelos previos...

class ControlEntrega(db.Model):
    __tablename__ = 'control_entrega'

    id_control   = db.Column(db.Integer, primary_key=True)
    id_reserva   = db.Column(db.Integer, db.ForeignKey('reserva.id_reserva', ondelete='CASCADE'), nullable=False)
    tipo         = db.Column(db.String(20), nullable=False)  # 'check_in' | 'check_out'
    checklist    = db.Column(LONGTEXT, nullable=True)        # JSON: {'items': [{'label':..., 'ok':true/false}, ...]}
    comentarios  = db.Column(db.Text, nullable=True)
    fotos        = db.Column(LONGTEXT, nullable=True)        # JSON: ['static/uploads/controles/....png', ...]
    firma_nombre = db.Column(db.String(120), nullable=True)
    created_at   = db.Column(db.DateTime, nullable=False, default=dt.datetime.utcnow)
    created_by   = db.Column(db.Integer, db.ForeignKey('usuario.id_usuario'), nullable=False)

    reserva = db.relationship('Reserva', backref=db.backref('controles', cascade='all, delete-orphan'))
    usuario = db.relationship('Usuario', foreign_keys=[created_by])
# app/models.py (dentro de class ControlEntrega)
    __table_args__ = (
        db.UniqueConstraint('id_reserva', 'tipo', name='uq_control_reserva_tipo'),
    )


class Anuncio(db.Model):
    __tablename__ = 'anuncio'
    id_anuncio = db.Column(db.Integer, primary_key=True)
    id_admin = db.Column(db.Integer, db.ForeignKey('administrador.id_admin'), nullable=True)
    titulo = db.Column(db.String(200), nullable=False)
    contenido = db.Column(db.Text, nullable=True)
    dirigido_a = db.Column(db.String(255), nullable=True)  # comma-separated role names
    # opcional: vincular anuncio a un ticket para mostrar detalles estructurados
    id_ticket = db.Column(db.Integer, db.ForeignKey('ticket_incidencia.id_ticket'), nullable=True)
    publicado_en = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())

    administrador = db.relationship('Administrador', backref=db.backref('anuncios', lazy='dynamic'))
    ticket = db.relationship('TicketIncidencia', foreign_keys=[id_ticket], lazy='joined')


class Buzon(db.Model):
    __tablename__ = 'buzon'
    id_buzon = db.Column(db.Integer, primary_key=True)
    id_residente = db.Column(db.Integer, db.ForeignKey('residente.id_residente'), nullable=True)
    id_usuario = db.Column(db.Integer, db.ForeignKey('usuario.id_usuario'), nullable=True)
    titulo = db.Column(db.String(200), nullable=False)
    contenido = db.Column(db.Text, nullable=True)
    dirigido_rol = db.Column(db.Integer, db.ForeignKey('rol.id_rol'), nullable=True)
    creado_en = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())

    residente = db.relationship('Residente', backref=db.backref('buzon_entries', lazy='dynamic'))
    usuario = db.relationship('Usuario', backref=db.backref('buzon_entries', lazy='dynamic'))
    rol = db.relationship('Rol', backref=db.backref('buzon_entries', lazy='dynamic'))


# ---------- Votaciones ----------
class Votacion(db.Model):
    __tablename__ = 'votacion'
    id_votacion = db.Column(db.Integer, primary_key=True)
    id_edificio = db.Column(db.Integer, db.ForeignKey('edificio.id_edificio'), nullable=True)
    titulo = db.Column(db.String(200), nullable=False)
    descripcion = db.Column(db.Text, nullable=True)
    fecha_inicio = db.Column(db.DateTime, nullable=True)
    fecha_fin = db.Column(db.DateTime, nullable=True)
    estado = db.Column(db.Enum('abierta','cerrada','anulada', name='votacion_estado'), nullable=False, server_default='abierta')

    preguntas = db.relationship('VotacionPregunta', backref='votacion', cascade='all, delete-orphan')


class VotacionPregunta(db.Model):
    __tablename__ = 'votacion_pregunta'
    id_pregunta = db.Column(db.Integer, primary_key=True)
    id_votacion = db.Column(db.Integer, db.ForeignKey('votacion.id_votacion'), nullable=False)
    texto = db.Column(db.Text, nullable=False)

    opciones = db.relationship('VotacionOpcion', backref='pregunta', cascade='all, delete-orphan')


class VotacionOpcion(db.Model):
    __tablename__ = 'votacion_opcion'
    id_opcion = db.Column(db.Integer, primary_key=True)
    id_pregunta = db.Column(db.Integer, db.ForeignKey('votacion_pregunta.id_pregunta'), nullable=False)
    texto = db.Column(db.String(200), nullable=False)


class Voto(db.Model):
    __tablename__ = 'voto'
    id_voto = db.Column(db.Integer, primary_key=True)
    id_votacion = db.Column(db.Integer, db.ForeignKey('votacion.id_votacion'), nullable=False)
    id_residente = db.Column(db.Integer, db.ForeignKey('residente.id_residente'), nullable=False)
    id_pregunta = db.Column(db.Integer, db.ForeignKey('votacion_pregunta.id_pregunta'), nullable=False)
    id_opcion = db.Column(db.Integer, db.ForeignKey('votacion_opcion.id_opcion'), nullable=False)
    emitido_en = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())

    residente = db.relationship('Residente')
    votacion = db.relationship('Votacion')
    pregunta = db.relationship('VotacionPregunta')
    opcion = db.relationship('VotacionOpcion')


class Consumo(db.Model):
    __tablename__ = 'consumo'
    id_consumo = db.Column(db.Integer, primary_key=True)
    id_departamento = db.Column(db.Integer, db.ForeignKey('departamento.id_departamento'), nullable=False)
    tipo = db.Column(db.String(30), nullable=False)   # 'agua'|'luz'|'gas'
    lectura = db.Column(db.Float, nullable=False)
    unidad = db.Column(db.String(30), nullable=False)
    medido_en = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())

    departamento = db.relationship('Departamento', backref=db.backref('consumos', lazy='dynamic'))


class ReporteConsumo(db.Model):
    __tablename__ = 'reporte_consumo'
    id_reporte = db.Column(db.Integer, primary_key=True)
    id_edificio = db.Column(db.Integer, db.ForeignKey('edificio.id_edificio'), nullable=False)
    periodo = db.Column(db.String(50), nullable=False)    # ej: '2025-09' o '2025-Q3'
    generado_en = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())
    resumen = db.Column(db.Text, nullable=True)           # JSON o HTML resumen

    edificio = db.relationship('Edificio', backref=db.backref('reportes_consumo', lazy='dynamic'))


class ChatMessage(db.Model):
    __tablename__ = 'chat_comunitario'
    id_mensaje = db.Column(db.Integer, primary_key=True)
    id_usuario = db.Column(db.Integer, db.ForeignKey('usuario.id_usuario'), nullable=False)
    id_edificio = db.Column(db.Integer, db.ForeignKey('edificio.id_edificio'), nullable=True)
    mensaje = db.Column(db.Text, nullable=False)
    enviado_en = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())

    usuario = db.relationship('Usuario', lazy='joined')


class AssistantConversation(db.Model):
    __tablename__ = 'assistant_conversation'
    id_conversation = db.Column(db.Integer, primary_key=True)
    id_usuario = db.Column(db.Integer, db.ForeignKey('usuario.id_usuario'), nullable=True)
    titulo = db.Column(db.String(200), nullable=True)
    creado_en = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())

    usuario = db.relationship('Usuario', lazy='joined')


class AssistantMessage(db.Model):
    __tablename__ = 'assistant_message'
    id_message = db.Column(db.Integer, primary_key=True)
    id_conversation = db.Column(db.Integer, db.ForeignKey('assistant_conversation.id_conversation'), nullable=False)
    id_usuario = db.Column(db.Integer, db.ForeignKey('usuario.id_usuario'), nullable=True)
    role = db.Column(db.String(20), nullable=False)  # 'user' | 'assistant' | 'system'
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())

    conversation = db.relationship('AssistantConversation', backref=db.backref('messages', lazy='dynamic', cascade='all, delete-orphan'))
    usuario = db.relationship('Usuario', lazy='joined')


#======PAGO MANTENIMIENTO ======

# app/models.py  (añadir en el archivo de modelos)
import datetime as dt
from .extensions import db

class PagoMantenimiento(db.Model):
    __tablename__ = 'pago_mantenimiento'

    id_pago = db.Column(db.Integer, primary_key=True)
    id_residente = db.Column(db.Integer, db.ForeignKey('residente.id_residente'), nullable=False)
    id_departamento = db.Column(db.Integer, db.ForeignKey('departamento.id_departamento'), nullable=True)

    fecha_inicial = db.Column(db.Date, nullable=False)
    fecha_final   = db.Column(db.Date, nullable=False)

    descripcion = db.Column(db.Text, nullable=True)
    monto_mantenimiento = db.Column(db.Numeric(10,2), nullable=False)

    # estados: pendiente, verificando, pagado, moroso, cancelado
    estado = db.Column(db.Enum('pendiente','verificando','pagado','moroso','cancelado', name='pago_mantenimiento_estado'),
                       nullable=False, server_default='pendiente')

    enviado_en = db.Column(db.DateTime, nullable=True)    # momento en que se envió aviso
    pagado_en  = db.Column(db.DateTime, nullable=True)    # momento en que se marcó pagado

    recibo_pdf = db.Column(db.String(255), nullable=True) # ruta/archivo del pdf guardado si aplicable

    creado_en = db.Column(db.DateTime, nullable=False, default=dt.datetime.utcnow)

    # relaciones convenientes
    residente = db.relationship('Residente', lazy='joined')
    departamento = db.relationship('Departamento', lazy='joined')

    def mark_pagado(self):
        self.estado = 'pagado'
        self.pagado_en = dt.datetime.utcnow()

#======PAGO AlQUILER ======
import datetime as dt
from .extensions import db

class PagoAlquiler(db.Model):
    __tablename__ = 'pago_alquiler'

    id_pago = db.Column(db.Integer, primary_key=True)
    id_residente = db.Column(db.Integer, db.ForeignKey('residente.id_residente'), nullable=False)
    id_departamento = db.Column(db.Integer, db.ForeignKey('departamento.id_departamento'), nullable=True)

    fecha_inicial = db.Column(db.Date, nullable=False)
    fecha_final   = db.Column(db.Date, nullable=False)

    descripcion = db.Column(db.Text, nullable=True)
    monto_alquiler = db.Column(db.Numeric(10,2), nullable=False)

    estado = db.Column(db.Enum('pendiente','verificando','pagado','moroso','cancelado', name='pago_alquiler_estado'),
                       nullable=False, server_default='pendiente')

    enviado_en = db.Column(db.DateTime, nullable=True)
    pagado_en  = db.Column(db.DateTime, nullable=True)

    recibo_pdf = db.Column(db.String(255), nullable=True)

    creado_en = db.Column(db.DateTime, nullable=False, default=dt.datetime.utcnow)

    residente = db.relationship('Residente', lazy='joined')
    departamento = db.relationship('Departamento', lazy='joined')

    def mark_pagado(self):
        self.estado = 'pagado'
        self.pagado_en = dt.datetime.utcnow()

# ======PAGO PERSONAL ======
# app/models.py
import datetime as dt
from .extensions import db

class PagoPersonal(db.Model):
    __tablename__ = 'pago_personal'
    id_pago = db.Column(db.Integer, primary_key=True)
    id_usuario = db.Column(db.Integer, db.ForeignKey('usuario.id_usuario', ondelete='CASCADE'), nullable=False)
    monto_personal = db.Column(db.Numeric(12, 2), nullable=False)
    fecha_inicial = db.Column(db.Date)
    fecha_final = db.Column(db.Date)
    concepto = db.Column(db.Text)
    especialidad = db.Column(db.String(50), nullable=False)
    estado = db.Column(db.String(20), nullable=False, default='pendiente')
    enviado_en = db.Column(db.DateTime)
    pagado_en = db.Column(db.DateTime)
    recibo_pdf = db.Column(db.String(255))
    creado_en = db.Column(db.DateTime, default=dt.datetime.utcnow)
    actualizado_en = db.Column(db.DateTime, default=dt.datetime.utcnow, onupdate=dt.datetime.utcnow)

    usuario = db.relationship('Usuario', backref=db.backref('pagos_personal', lazy='dynamic'))


