"""Backend P4: Alexa -> DynamoDB (dispositivos y vinculaciones) -> IoT Thing Shadow.

P4: la voz convive con la logica automatica del ESP32 (R1 lluvia, R5 noche):
- Toda orden de posicion se escribe con origen "voz" (RF12). Las del LED no
  llevan origen: solo la voz las da, y el ESP32 reporta origen_led.
- En modo automatico, "exponer" se rechaza con una explicacion si hay agua o
  es de noche, porque R1 o R5 la deshacerian. En manual, la voz manda siempre.
- El LED es la luz para recoger la ropa: solo lo controla la voz y el ESP32
  lo apaga solo a los 10 minutos.
- "Como esta el tendedero" responde la posicion y el motivo (lluvia, noche,
  orden de voz o modo manual), con los datos de los dos sensores.
- La voz cambia el modo (manual / automatico) y los minutos de espera de la
  regla R2 (minutos_reexponer), como pide RF14.

El usuario vincula cada tendedero con el codigo numerico de la etiqueta y le
da un nombre ("patio", "terraza"). El codigo se busca en la tabla de
dispositivos para obtener el Thing; no hay nombres de Things en variables de
entorno ni en el codigo.

Un usuario puede tener varios tendederos (clave userId + thingName en la tabla
de vinculaciones). Cada orden se dirige asi:
1. Con un solo tendedero, a ese; no hace falta decir el nombre.
2. Con varios, al que se nombra en la frase ("resguarda el tendedero del
   patio"). Si la frase no nombra ninguno, Alexa pregunta cual (Dialog.ElicitSlot
   sobre el slot nombre) y retoma la misma orden con la respuesta.
No hay un tendedero "activo" guardado: nunca se actua sobre uno que el usuario
no eligio en esa orden. Con varios, la respuesta empieza con el nombre del
tendedero para confirmar sobre cual se actuo.

Secado estimado (R6): el usuario dice que tendio ropa y de que tipo ("tendi
toallas"); la Lambda escribe desired.carga = {tipo, id}. El ESP32 estima el
secado con la luz recibida afuera, lo publica en reported.carga y, en modo
automatico, guarda la ropa cuando esta seca. "Ya esta seca mi ropa?" lee ese
progreso. Es una estimacion: la respuesta lo dice. Ademas dice si hoy alcanza a
secarse antes de anochecer (ANOCHECER_LOCAL, hora de Bolivia): de noche el ESP32
no suma secado, asi que si no alcanza termina al dia siguiente.

Limite de intentos de vinculacion: despues de MAX_INTENTOS codigos que no
existen en una hora, el usuario no puede vincular durante MINUTOS_BLOQUEO.
Asi no se puede probar codigos al azar hasta dar con el tendedero de otro.
"""

import json
import logging
import os
import re
import math
import time
import unicodedata
from datetime import datetime, timedelta, timezone

import boto3
from botocore.exceptions import ClientError
import ask_sdk_core.utils as ask_utils
from ask_sdk_core.dispatch_components import AbstractExceptionHandler, AbstractRequestHandler
from ask_sdk_core.skill_builder import SkillBuilder
from ask_sdk_model.dialog import ElicitSlotDirective


LOG = logging.getLogger(__name__)
LOG.setLevel(logging.INFO)

REGION = os.getenv("AWS_REGION", "us-east-2")
IOT_ENDPOINT = os.getenv("IOT_ENDPOINT", "")
BINDINGS_TABLE = os.getenv("DDB_BINDINGS_TABLE", "tendedero_vinculaciones")
DEVICES_TABLE = os.getenv("DDB_DEVICES_TABLE", "tendedero_dispositivos")
DEVICES_CODE_INDEX = os.getenv("DDB_DEVICES_CODE_INDEX", "codigoVinculacion-index")

POSICIONES = ("expuesto", "resguardado")
MODOS = ("manual", "automatico")
ESTADOS_LED = ("encendido", "apagado")
# Rango de minutos_reexponer aceptado por el ESP32 (config.h). Menos de 15 minutos
# expone la ropa con la superficie aun mojada y con probabilidad de otro chubasco.
MINUTOS_MIN, MINUTOS_MAX = 15, 240
# Minutos tras los que el ESP32 apaga solo la luz (LED_APAGADO_AUTOMATICO_MS en config.h).
MINUTOS_LUZ = 10
# Palabras que puede decir el usuario -> modo que entiende el ESP32.
MODOS_HABLADOS = {
    "manual": "manual", "a mano": "manual", "modo manual": "manual",
    "automatico": "automatico", "automático": "automatico", "auto": "automatico",
    "modo automatico": "automatico", "modo automático": "automatico",
}
# Palabras que puede decir el usuario -> condicion que entiende el ESP32.
CONDICIONES = {
    "seco": "seco", "seca": "seco", "sin agua": "seco", "en seco": "seco",
    "mojado": "mojado", "mojada": "mojado", "humedo": "mojado", "húmedo": "mojado",
    "con agua": "mojado", "agua": "mojado",
}


# Tipos de carga de ropa (R6) y minutos de sol pleno que necesita cada uno.
# Deben coincidir con SECADO_MINUTOS_* de firmware/include/config.h.
MINUTOS_SECADO = {"ligera": 90, "media": 180, "pesada": 300}
# Horario aproximado de luz (hora local) para saber si la ropa alcanza a secarse
# hoy. La Lambda de Alexa no lee el historico; el reporte A usa la luz real.
ZONA_LOCAL = timezone(timedelta(minutes=int(os.environ.get("ZONA_HORARIA_MIN", "-240"))))
ANOCHECER_LOCAL = os.environ.get("ANOCHECER_LOCAL", "18:45")
AMANECER_LOCAL = os.environ.get("AMANECER_LOCAL", "06:30")
# Si lo que falta (con buen sol) ocupa mas de esta parte de la luz que queda,
# se avisa que puede no alcanzar: con nubes la ropa seca mas lento.
MARGEN_SOL = 0.7
# Como se nombra cada tipo en las respuestas.
DESCRIPCION_CARGA = {
    "ligera": "ropa ligera, como camisetas o ropa deportiva",
    "media": "ropa de algodón, como camisas o sábanas",
    "pesada": "ropa pesada, como toallas o jeans",
}
# Palabras que puede decir el usuario -> tipo de carga (si Alexa no resolvio el sinonimo).
ROPA_HABLADA = {
    "ligera": "ligera", "ropa ligera": "ligera", "camisetas": "ligera", "poleras": "ligera",
    "ropa deportiva": "ligera", "ropa interior": "ligera", "sinteticos": "ligera", "sintéticos": "ligera",
    "media": "media", "ropa normal": "media", "algodon": "media", "algodón": "media",
    "camisas": "media", "sabanas": "media", "sábanas": "media", "ropa": "media", "la ropa": "media",
    "pesada": "pesada", "ropa pesada": "pesada", "toallas": "pesada", "jeans": "pesada",
    "frazadas": "pesada", "cobijas": "pesada", "chompas": "pesada", "sudaderas": "pesada",
}

# Limite de codigos de vinculacion equivocados por usuario.
MAX_INTENTOS = int(os.getenv("MAX_INTENTOS_VINCULACION", "5"))
MINUTOS_VENTANA_INTENTOS = int(os.getenv("MINUTOS_VENTANA_INTENTOS", "60"))
MINUTOS_BLOQUEO = int(os.getenv("MINUTOS_BLOQUEO_VINCULACION", "60"))
# Item de control en la tabla de vinculaciones. Un nombre de Thing de AWS no
# puede llevar "#", asi que nunca choca con un tendedero real.
CLAVE_INTENTOS = "#intentos"

# Tope de tendederos por usuario: acota la Query de cada solicitud y la lista
# que Alexa lee al preguntar en cual actuar.
MAX_TENDEDEROS = 10
# Nombre que recibe el primer tendedero si el usuario no dijo ninguno.
NOMBRE_POR_DEFECTO = "principal"
# Palabras que Alexa puede incluir en el slot y que no forman parte del nombre.
_RELLENO_NOMBRE = re.compile(r"^(?:(?:mi|el|la|los|las|del|de|al|en|tendedero|tendederos)\s+)+")


def _ahora():
    return datetime.now(timezone.utc).isoformat()


class BindingRepository:
    """Vinculaciones usuario de Alexa -> sus tendederos.

    Clave de particion userId y de ordenamiento thingName: un usuario tiene
    varios tendederos y no puede vincular dos veces el mismo. Cada item guarda
    el nombre que le dio el usuario, para distinguirlos por voz.
    """

    def __init__(self):
        self._table = boto3.resource("dynamodb", region_name=REGION).Table(BINDINGS_TABLE)

    def list(self, user_id):
        """Todos los tendederos del usuario (una Query por particion).

        Excluye el item de control de intentos ("#intentos"), que no es un tendedero.
        """
        items = self._table.query(
            KeyConditionExpression="userId = :u",
            ExpressionAttributeValues={":u": user_id},
            ConsistentRead=True,
        ).get("Items", [])
        return [i for i in items if not str(i.get("thingName", "")).startswith("#")]

    def intentos(self, user_id):
        """Item de control de codigos equivocados del usuario, o {} si no hay."""
        items = self._table.query(
            KeyConditionExpression="userId = :u AND thingName = :t",
            ExpressionAttributeValues={":u": user_id, ":t": CLAVE_INTENTOS},
            ConsistentRead=True,
        ).get("Items", [])
        return items[0] if items else {}

    def guardar_intentos(self, user_id, registro):
        self._table.put_item(Item={"userId": user_id, "thingName": CLAVE_INTENTOS, **registro})

    def borrar_intentos(self, user_id):
        self._table.delete_item(Key={"userId": user_id, "thingName": CLAVE_INTENTOS})

    def bind(self, user_id, thing_name, nombre, fecha_vinculacion=None):
        """Crea la vinculacion o, si ya existia, le cambia el nombre."""
        self._table.put_item(Item={
            "userId": user_id,
            "thingName": thing_name,
            "nombre": nombre,
            "fechaVinculacion": fecha_vinculacion or _ahora(),
        })

    def unbind(self, user_id, thing_name):
        self._table.delete_item(Key={"userId": user_id, "thingName": thing_name})


def minutos_bloqueo_restantes(registro, ahora):
    """Minutos (redondeados hacia arriba) que faltan para poder vincular; 0 si no hay bloqueo."""
    hasta = int(registro.get("bloqueadoHasta") or 0)
    return math.ceil((hasta - ahora) / 60) if hasta > ahora else 0


def registrar_fallo(registro, ahora):
    """Nuevo registro tras un codigo que no existe.

    Cuenta los fallos dentro de una ventana de MINUTOS_VENTANA_INTENTOS. Al llegar a
    MAX_INTENTOS bloquea MINUTOS_BLOQUEO y reinicia la cuenta. Devuelve
    (registro, intentos_restantes); 0 restantes significa que quedo bloqueado.
    """
    desde = int(registro.get("desde") or 0)
    fallos = int(registro.get("fallos") or 0)
    if not desde or ahora - desde >= MINUTOS_VENTANA_INTENTOS * 60:
        desde, fallos = ahora, 0
    fallos += 1
    if fallos >= MAX_INTENTOS:
        return {"fallos": 0, "desde": ahora, "bloqueadoHasta": ahora + MINUTOS_BLOQUEO * 60}, 0
    return {"fallos": fallos, "desde": desde, "bloqueadoHasta": 0}, MAX_INTENTOS - fallos


def clave_nombre(nombre):
    """Forma de comparar nombres: sin tildes, mayusculas ni espacios de mas."""
    sin_tildes = unicodedata.normalize("NFKD", nombre or "")
    sin_tildes = "".join(c for c in sin_tildes if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", sin_tildes).strip().casefold()


def limpiar_nombre(texto):
    """'el tendedero del Patio' -> 'patio'. Conserva las tildes para que Alexa lo pronuncie bien."""
    nombre = re.sub(r"\s+", " ", texto or "").strip().casefold()
    return _RELLENO_NOMBRE.sub("", nombre).strip()


def buscar_por_nombre(vinculos, nombre):
    clave = clave_nombre(nombre)
    return next((v for v in vinculos if clave_nombre(v.get("nombre")) == clave), None)


def lista_hablada(vinculos, conjuncion="y"):
    """['patio', 'terraza', 'azotea'] -> 'patio, terraza y azotea' (o '... o azotea')."""
    nombres = sorted(v.get("nombre") or v["thingName"] for v in vinculos)
    if len(nombres) == 1:
        return nombres[0]
    return ", ".join(nombres[:-1]) + " " + conjuncion + " " + nombres[-1]


def tus_tendederos(vinculos):
    if len(vinculos) == 1:
        return "Tu tendedero se llama {}.".format(lista_hablada(vinculos))
    return "Tus tendederos son: {}.".format(lista_hablada(vinculos))


class DeviceRepository:
    """Ficha de cada tendedero: thingName (clave) y su codigo de vinculacion."""

    def __init__(self):
        self._table = boto3.resource("dynamodb", region_name=REGION).Table(DEVICES_TABLE)

    def find_thing(self, codigo):
        """Devuelve el Thing que tiene ese codigo, o None si no existe."""
        items = self._table.query(
            IndexName=DEVICES_CODE_INDEX,
            KeyConditionExpression="codigoVinculacion = :codigo",
            ExpressionAttributeValues={":codigo": codigo},
        ).get("Items", [])
        if not items:
            return None
        if len(items) > 1:
            # Error de alta: dos tendederos no pueden compartir codigo.
            raise ValueError("Código de vinculación duplicado")
        return items[0]["thingName"]


class ShadowService:
    def __init__(self):
        if not IOT_ENDPOINT:
            raise RuntimeError("Falta la variable IOT_ENDPOINT")
        self._control = boto3.client("iot", region_name=REGION)
        self._data = boto3.client("iot-data", region_name=REGION, endpoint_url="https://" + IOT_ENDPOINT)

    def assert_thing_exists(self, thing_name):
        # Lanza ClientError si no existe o el rol carece de DescribeThing.
        self._control.describe_thing(thingName=thing_name)

    def read(self, thing_name):
        try:
            response = self._data.get_thing_shadow(thingName=thing_name)
            doc = json.loads(response["payload"].read())
            return doc.get("state", {})
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            if code in ("ResourceNotFoundException", "ResourceNotFound"):
                return {}
            raise

    def request_position(self, thing_name, position):
        if position not in POSICIONES:
            raise ValueError("Posición del tendedero no válida")
        # El origen distingue en el historico las ordenes de voz (RF12).
        self._update_desired(thing_name, {"posicion": position, "origen": "voz"})

    def request_mode(self, thing_name, modo):
        if modo not in MODOS:
            raise ValueError("Modo de operación no válido")
        self._update_desired(thing_name, {"modo": modo})

    def request_wait(self, thing_name, minutos):
        if not MINUTOS_MIN <= minutos <= MINUTOS_MAX:
            raise ValueError("Minutos de espera fuera de rango")
        self._update_desired(thing_name, {"minutos_reexponer": minutos})

    def request_led(self, thing_name, estado):
        if estado not in ESTADOS_LED:
            raise ValueError("Estado de la luz no válido")
        self._update_desired(thing_name, {"led": estado})

    def request_load(self, thing_name, tipo):
        """Avisa al ESP32 que se tendio una carga de ropa nueva de ese tipo.

        El id (hora en milisegundos) distingue dos cargas del mismo tipo, igual
        que en la calibracion.
        """
        if tipo not in MINUTOS_SECADO:
            raise ValueError("Tipo de carga no válido")
        self._update_desired(thing_name, {"carga": {"tipo": tipo, "id": int(time.time() * 1000)}})

    def request_calibration(self, thing_name, condicion):
        """Pide al ESP32 medir el sensor en la condicion indicada.

        El id (hora en milisegundos) distingue cada pedido: sin el, repetir la
        misma condicion no cambiaria desired y el dispositivo no recibiria delta.
        """
        if condicion not in ("seco", "mojado"):
            raise ValueError("Condición de calibración no válida")
        pedido = {"condicion": condicion, "id": int(time.time() * 1000)}
        self._update_desired(thing_name, {"calibracion_solicitada": pedido})

    def _update_desired(self, thing_name, desired):
        payload = {"state": {"desired": desired}}
        self._data.update_thing_shadow(
            thingName=thing_name,
            payload=json.dumps(payload).encode("utf-8"),
        )


def _user_id(handler_input):
    envelope = handler_input.request_envelope
    context = getattr(envelope, "context", None)
    system = getattr(context, "system", None)
    user = getattr(system, "user", None)
    if user is None:
        session = getattr(envelope, "session", None)
        user = getattr(session, "user", None)
    value = getattr(user, "user_id", None)
    if not value:
        raise ValueError("No se recibió userId de Alexa")
    return value


def _slot_object(handler_input, slot_name):
    request = handler_input.request_envelope.request
    intent = getattr(request, "intent", None)
    slots = getattr(intent, "slots", {}) or {}
    return slots.get(slot_name)


def _slot(handler_input, slot_name):
    value = getattr(_slot_object(handler_input, slot_name), "value", None)
    return value.strip() if isinstance(value, str) else ""


def _codigo(handler_input):
    """Codigo de vinculacion de 6 digitos, o cadena vacia si no es valido."""
    digits = re.sub(r"\D", "", _slot(handler_input, "codigo"))
    return digits if re.fullmatch(r"[1-9][0-9]{5}", digits) else ""


def _condicion(handler_input):
    """Normaliza el slot a "seco" o "mojado"; cadena vacia si no se entiende."""
    slot = _slot_object(handler_input, "condicion")
    try:
        # Si Alexa resolvio un sinonimo, entrega el id del valor del tipo.
        for authority in slot.resolutions.resolutions_per_authority:
            if authority.values:
                resolved = authority.values[0].value.id
                if resolved in ("seco", "mojado"):
                    return resolved
    except (AttributeError, TypeError):
        pass
    phrase = re.sub(r"\s+", " ", _slot(handler_input, "condicion")).casefold()
    return CONDICIONES.get(phrase, "")


def _modo(handler_input):
    """Normaliza el slot a "manual" o "automatico"; cadena vacia si no se entiende."""
    slot = _slot_object(handler_input, "modo")
    try:
        for authority in slot.resolutions.resolutions_per_authority:
            if authority.values:
                resolved = authority.values[0].value.id
                if resolved in MODOS:
                    return resolved
    except (AttributeError, TypeError):
        pass
    phrase = re.sub(r"\s+", " ", _slot(handler_input, "modo")).casefold()
    return MODOS_HABLADOS.get(phrase, "")


def _tipo_carga(handler_input):
    """Normaliza el slot tipo a "ligera", "media" o "pesada"; cadena vacia si no se entiende."""
    slot = _slot_object(handler_input, "tipo")
    try:
        for authority in slot.resolutions.resolutions_per_authority:
            if authority.values:
                resolved = authority.values[0].value.id
                if resolved in MINUTOS_SECADO:
                    return resolved
    except (AttributeError, TypeError):
        pass
    phrase = re.sub(r"\s+", " ", _slot(handler_input, "tipo")).casefold()
    return ROPA_HABLADA.get(phrase, "")


def _minutos(handler_input):
    """Entero del slot minutos, o None si no es un numero."""
    digits = re.sub(r"\D", "", _slot(handler_input, "minutos"))
    return int(digits) if digits else None


def _nombre(handler_input):
    """Nombre del tendedero dicho en la frase, limpio; cadena vacia si no hay."""
    return limpiar_nombre(_slot(handler_input, "nombre"))


def _answer(handler_input, message, keep_open=True):
    # Con varios tendederos, _destino deja el nombre para encabezar la respuesta.
    prefijo = handler_input.attributes_manager.request_attributes.get("prefijo", "")
    builder = handler_input.response_builder.speak(prefijo + message)
    if keep_open:
        builder.ask("¿Quieres hacer algo más?")
    return builder.response


class SinDestino(Exception):
    """No se puede actuar: el mensaje explica por que."""


class PedirNombre(Exception):
    """Hay varios tendederos y la frase no dice cual: Alexa debe preguntarlo."""

    def __init__(self, vinculos, pregunta="¿En cuál tendedero? Tienes {}."):
        super().__init__(pregunta)
        self.vinculos = vinculos
        self.pregunta = pregunta


def _preguntar_nombre(handler_input, vinculos, pregunta):
    """Pide el slot nombre y conserva el intent con sus demas slots.

    Alexa hace la pregunta, el usuario responde ("el del patio") y la Lambda
    recibe de nuevo el mismo intent, ahora con el nombre completado.
    """
    texto = pregunta.format(lista_hablada(vinculos, "o"))
    intent = handler_input.request_envelope.request.intent
    return (handler_input.response_builder.speak(texto).ask(texto)
            .add_directive(ElicitSlotDirective(slot_to_elicit="nombre", updated_intent=intent))
            .response)


def _preguntar_slot(handler_input, slot, pregunta):
    """Pide un slot y conserva el intent con los que ya tiene (como _preguntar_nombre)."""
    intent = handler_input.request_envelope.request.intent
    prefijo = handler_input.attributes_manager.request_attributes.get("prefijo", "")
    return (handler_input.response_builder.speak(prefijo + pregunta).ask(pregunta)
            .add_directive(ElicitSlotDirective(slot_to_elicit=slot, updated_intent=intent))
            .response)


def _destino(handler_input):
    """Thing sobre el que actua la solicitud.

    Un solo tendedero: ese. Varios: el nombrado en la frase; si no nombra
    ninguno, se pregunta (PedirNombre).
    """
    vinculos = BindingRepository().list(_user_id(handler_input))
    if not vinculos:
        raise SinDestino(SIN_VINCULO)
    nombre = _nombre(handler_input)
    if nombre:
        vinculo = buscar_por_nombre(vinculos, nombre)
        if not vinculo:
            raise SinDestino("No tienes un tendedero llamado {}. {}".format(nombre, tus_tendederos(vinculos)))
    elif len(vinculos) == 1:
        vinculo = vinculos[0]
    else:
        raise PedirNombre(vinculos)
    if len(vinculos) > 1:
        handler_input.attributes_manager.request_attributes["prefijo"] = "Tendedero {}: ".format(
            vinculo.get("nombre") or vinculo["thingName"])
    return vinculo["thingName"]


def _run_safe(handler_input, operation):
    try:
        return operation()
    except SinDestino as exc:
        return _answer(handler_input, str(exc))
    except PedirNombre as exc:
        return _preguntar_nombre(handler_input, exc.vinculos, exc.pregunta)
    except (ClientError, ValueError, RuntimeError, json.JSONDecodeError):
        LOG.exception("Falló la operación del tendedero")
        return _answer(handler_input, "No pude completar la solicitud. Revisa el código, la conexión y los permisos de AWS.")


SIN_VINCULO = "No tienes un tendedero vinculado. Di: vincula mi tendedero con el código, seguido de los seis dígitos de la etiqueta."


class LaunchHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_request_type("LaunchRequest")(handler_input)

    def handle(self, handler_input):
        return _answer(handler_input, "Bienvenido al tendedero inteligente. Puedes preguntar cómo está el tendedero, exponer o resguardar la ropa, cambiar el modo o encender la luz para recoger la ropa. Di ayuda para conocer todas las órdenes.")


class VincularHandler(AbstractRequestHandler):
    """Agrega un tendedero al usuario, o renombra uno que ya tenia."""

    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("VincularThingIntent")(handler_input)

    def handle(self, handler_input):
        def work():
            repo = BindingRepository()
            user_id = _user_id(handler_input)
            ahora = int(time.time())
            registro = repo.intentos(user_id)
            espera = minutos_bloqueo_restantes(registro, ahora)
            if espera:
                return _answer(handler_input, "Por seguridad, la vinculación está en pausa porque se dijeron varios códigos incorrectos. Inténtalo de nuevo en {} {}.".format(
                    espera, "minuto" if espera == 1 else "minutos"))
            codigo = _codigo(handler_input)
            if not codigo:
                return _answer(handler_input, "Dime el código de seis dígitos que está en la etiqueta de tu tendedero.")
            thing_name = DeviceRepository().find_thing(codigo)
            if not thing_name:
                # Solo cuenta un codigo bien formado que no existe: es lo que haria
                # alguien que prueba numeros al azar.
                nuevo, restantes = registrar_fallo(registro, ahora)
                repo.guardar_intentos(user_id, nuevo)
                if restantes == 0:
                    return _answer(handler_input, "No encontré un tendedero con ese código. Por seguridad, después de {} códigos incorrectos pauso la vinculación durante {} minutos.".format(
                        MAX_INTENTOS, MINUTOS_BLOQUEO))
                aviso = ""
                if restantes <= 2:
                    aviso = " Te {} {} {} antes de una pausa de {} minutos.".format(
                        "queda" if restantes == 1 else "quedan", restantes,
                        "intento" if restantes == 1 else "intentos", MINUTOS_BLOQUEO)
                return _answer(handler_input, "No encontré un tendedero con ese código. Revisa la etiqueta e inténtalo de nuevo." + aviso)
            if registro:
                repo.borrar_intentos(user_id)
            try:
                ShadowService().assert_thing_exists(thing_name)
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") != "ResourceNotFoundException":
                    raise
                return _answer(handler_input, "Ese código corresponde a un tendedero que ya no está registrado.")

            vinculos = repo.list(user_id)
            existente = next((v for v in vinculos if v["thingName"] == thing_name), None)
            nombre = _nombre(handler_input)
            if not nombre:
                if existente:
                    nombre = existente.get("nombre") or NOMBRE_POR_DEFECTO
                elif not vinculos:
                    nombre = NOMBRE_POR_DEFECTO
                else:
                    return _answer(handler_input, "Ya tienes un tendedero vinculado, así que este necesita un nombre. Di, por ejemplo: vincula mi tendedero de la terraza con el código, y los seis dígitos.")
            otro = buscar_por_nombre(vinculos, nombre)
            if otro and otro["thingName"] != thing_name:
                return _answer(handler_input, "Ya tienes un tendedero llamado {}. Elige otro nombre, por ejemplo terraza o azotea.".format(nombre))
            if not existente and len(vinculos) >= MAX_TENDEDEROS:
                return _answer(handler_input, "Ya tienes {} tendederos vinculados, que es el máximo. Desvincula uno antes de agregar otro.".format(MAX_TENDEDEROS))

            repo.bind(user_id, thing_name, nombre, existente.get("fechaVinculacion") if existente else None)
            if existente:
                if clave_nombre(existente.get("nombre")) == clave_nombre(nombre):
                    return _answer(handler_input, "Ese tendedero ya estaba vinculado con el nombre {}.".format(nombre))
                return _answer(handler_input, "Ese tendedero ya estaba vinculado. Ahora se llama {}.".format(nombre))
            if not vinculos:
                return _answer(handler_input, "He vinculado tu tendedero {}. Ahora puedes consultar el agua, moverlo o calibrar el sensor.".format(nombre))
            return _answer(handler_input, "He vinculado tu tendedero {}. Ahora tienes {} tendederos: {}. En cada orden di en cuál, por ejemplo: resguarda el tendedero del patio. Si no lo dices, te preguntaré.".format(
                nombre, len(vinculos) + 1, lista_hablada(vinculos + [{"thingName": thing_name, "nombre": nombre}])))
        return _run_safe(handler_input, work)


class ListarTendederosHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("ListarTendederosIntent")(handler_input)

    def handle(self, handler_input):
        def work():
            vinculos = BindingRepository().list(_user_id(handler_input))
            if not vinculos:
                return _answer(handler_input, SIN_VINCULO)
            if len(vinculos) == 1:
                return _answer(handler_input, "Tienes un tendedero vinculado: {}.".format(vinculos[0].get("nombre")))
            return _answer(handler_input, "Tienes {} tendederos: {}. En cada orden di en cuál, por ejemplo: resguarda el tendedero del patio.".format(
                len(vinculos), lista_hablada(vinculos)))
        return _run_safe(handler_input, work)


class DesvincularHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("DesvincularThingIntent")(handler_input)

    def handle(self, handler_input):
        def work():
            repo = BindingRepository()
            user_id = _user_id(handler_input)
            vinculos = repo.list(user_id)
            if not vinculos:
                return _answer(handler_input, "No tienes ningún tendedero vinculado.")
            nombre = _nombre(handler_input)
            if nombre:
                vinculo = buscar_por_nombre(vinculos, nombre)
                if not vinculo:
                    return _answer(handler_input, "No tienes un tendedero llamado {}. {}".format(nombre, tus_tendederos(vinculos)))
            elif len(vinculos) == 1:
                vinculo = vinculos[0]
            else:
                # Con varios, no se adivina: desvincular el equivocado deja al usuario sin control.
                return _preguntar_nombre(handler_input, vinculos, "¿Cuál quieres desvincular? Tienes {}.")
            repo.unbind(user_id, vinculo["thingName"])
            restantes = [v for v in vinculos if v["thingName"] != vinculo["thingName"]]
            if not restantes:
                return _answer(handler_input, "He eliminado la vinculación de tu tendedero.")
            return _answer(handler_input, "He desvinculado el tendedero {}. {}".format(
                vinculo.get("nombre"), tus_tendederos(restantes)))
        return _run_safe(handler_input, work)


class ComandoPosicionHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return (ask_utils.is_intent_name("ExponerTendederoIntent")(handler_input)
                or ask_utils.is_intent_name("ResguardarTendederoIntent")(handler_input))

    def handle(self, handler_input):
        def work():
            thing_name = _destino(handler_input)
            name = handler_input.request_envelope.request.intent.name
            position = "expuesto" if name == "ExponerTendederoIntent" else "resguardado"
            shadow = ShadowService()
            state = shadow.read(thing_name)
            reported = state.get("reported", {})
            desired = state.get("desired", {})
            # Convivencia con R1 y R5: en automatico, la ropa no sale con lluvia ni de noche.
            if position == "expuesto" and reported.get("modo") == "automatico":
                if reported.get("agua_detectada") is True:
                    return _answer(handler_input, "El sensor detecta agua y el tendedero está en modo automático, así que la ropa se queda resguardada. Si quieres exponerla igual, primero di: cambia a modo manual.")
                if reported.get("oscuro") is True:
                    return _answer(handler_input, "Ya es de noche y el tendedero está en modo automático, así que la ropa se queda resguardada hasta que vuelva la luz. Si quieres exponerla igual, primero di: cambia a modo manual.")
            # Ya esta ahi y no hay otra orden pendiente: no se escribe nada.
            if reported.get("posicion") == position and desired.get("posicion") in (None, position):
                return _answer(handler_input, "El tendedero ya está {}.".format(position))
            shadow.request_position(thing_name, position)
            return _answer(handler_input, "He solicitado que el tendedero quede {}. Espera la confirmación del dispositivo.".format(position))
        return _run_safe(handler_input, work)


class ConsultarAguaHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("ConsultarAguaIntent")(handler_input)

    def handle(self, handler_input):
        def work():
            thing_name = _destino(handler_input)
            reported = ShadowService().read(thing_name).get("reported", {})
            detectada = reported.get("agua_detectada")
            if not isinstance(detectada, bool):
                return _answer(handler_input, "Todavía no hay una clasificación de agua disponible en AWS.")
            return _answer(handler_input, "El sensor detecta agua." if detectada else "El sensor no detecta agua.")
        return _run_safe(handler_input, work)


def motivo_posicion(reported, desired):
    """Posicion del tendedero y por que esta asi, con los datos de los dos sensores."""
    posicion = reported.get("posicion")
    if posicion not in POSICIONES:
        return "El tendedero todavía no ha reportado su posición."
    automatico = reported.get("modo") == "automatico"
    manual = reported.get("modo") == "manual"
    lluvia = reported.get("agua_detectada") is True
    noche = reported.get("oscuro") is True
    origen = reported.get("origen")
    carga = reported.get("carga") or {}
    seca = carga.get("estado") == "seca"

    if posicion == "resguardado":
        if origen == "voz":
            frase = "el tendedero está resguardado porque se lo pediste."
            if automatico:
                frase += " No volverá a salir solo: pídelo cuando quieras."
        elif lluvia:
            frase = "el tendedero está resguardado porque está lloviendo."
        elif noche:
            frase = "el tendedero está resguardado porque ya oscureció."
        elif seca and origen == "edge":
            frase = "el tendedero está resguardado porque la ropa ya está seca, para que el sol no la destiña."
        else:
            frase = "el tendedero está resguardado por la protección automática, porque llovió o anocheció."
        if seca and origen == "edge" and not lluvia and not noche:
            frase += " No volverá a salir sola: cuando tiendas otra carga, avísame."
        elif origen != "voz" and automatico:
            minutos = reported.get("minutos_reexponer")
            espera = " pasen {} minutos sin agua".format(minutos) if isinstance(minutos, int) else " pare la lluvia"
            frase += " Volverá a salir cuando{} y haya luz.".format(espera)
        elif manual:
            frase += " Está en modo manual, así que solo saldrá cuando lo pidas."
    else:
        frase = "el tendedero está expuesto"
        frase += " y recibiendo luz." if reported.get("oscuro") is False else "."
        if manual:
            frase += " Está en modo manual: si llueve o anochece, no se resguardará solo."
        elif automatico:
            frase += " Se resguardará solo si llueve o anochece"
            frase += ", o cuando la ropa esté seca." if carga.get("estado") == "secando" else "."

    texto = "Según el último reporte, " + frase
    pedida = desired.get("posicion")
    if pedida in POSICIONES and pedida != posicion:
        texto += " Existe una orden pendiente para dejarlo {}.".format(pedida)
    return texto


def _duracion_hablada(minutos):
    """Duracion aproximada para decirla: 45 -> 'unos 45 minutos', 90 -> 'una hora y media'."""
    if minutos < 50:
        return "unos {} minutos".format(max(5, int(round(minutos / 5.0)) * 5))
    horas, media = divmod(int(round(minutos / 30.0)), 2)
    base = "una hora" if horas == 1 else "unas {} horas".format(horas)
    return base + (" y media" if media else "")


def estado_secado(reported, desired, ahora=None):
    """Respuesta a "ya esta seca mi ropa?" con el secado estimado por el ESP32.

    Dice cuanto sol falta y si alcanza hoy: de noche el ESP32 no suma secado,
    asi que lo que no alcanza antes de anochecer termina al dia siguiente.
    """
    pedida = desired.get("carga") or {}
    carga = reported.get("carga") or {}
    if pedida.get("id") and pedida.get("id") != carga.get("id"):
        return "Todavía no recibo la carga que me dijiste. Verifica que el tendedero esté encendido y conectado."
    tipo = carga.get("tipo")
    if tipo not in MINUTOS_SECADO or carga.get("estado") not in ("secando", "seca"):
        return "No sé qué ropa tendiste. Cuando tiendas, dímelo, por ejemplo: tendí toallas, o tendí ropa de algodón. Así calculo cuándo estará seca."
    descripcion = DESCRIPCION_CARGA[tipo].split(",")[0]
    if carga["estado"] == "seca":
        texto = "Sí, es probable que ya esté seca: tu {} recibió el sol que suele necesitar.".format(descripcion)
        if reported.get("posicion") == "resguardado" and reported.get("origen") == "edge":
            texto += " La guardé bajo el techo para que el sol no la destiña."
        elif reported.get("posicion") == "expuesto":
            texto += " Sigue afuera, así que te conviene recogerla."
        return texto + " Es una estimación con la luz que recibió, no una medición de la ropa."
    progreso = carga.get("progreso") if isinstance(carga.get("progreso"), int) else 0
    falta = MINUTOS_SECADO[tipo] * (100 - progreso) / 100.0
    texto = "Todavía no. Tu {} lleva {} por ciento del secado estimado.".format(descripcion, progreso)
    le_falta = _le_falta(falta)  # "le falta una hora y media de buen sol"
    automatico = reported.get("modo") == "automatico"
    afuera = reported.get("posicion") == "expuesto"
    if reported.get("agua_detectada") is True:
        return texto + " Ahora está lloviendo, así que no avanza. Cuando pare, {}.".format(_le_falta(falta, True))
    quedan = _minutos_de_luz_hoy(ahora or datetime.now(timezone.utc))
    if reported.get("oscuro") is True or quedan == 0:
        texto += " De noche no se seca, así que seguirá mañana: {}.".format(_le_falta(falta, True))
        if automatico and not afuera:
            texto += " En la mañana la vuelvo a sacar si no llueve."
        elif not automatico and afuera:
            texto += " Como está en modo manual, sigue afuera; si quieres, pídeme que la guarde."
        return texto
    if not afuera:
        return texto + (" Ahora está bajo el techo, así que no avanza. Cuando vuelva a salir, {}."
                         .format(_le_falta(falta, True)))
    if falta <= quedan * MARGEN_SOL:
        return texto + " Con buen sol {}, así que debería estar seca antes de que anochezca.".format(
            le_falta.replace(" de buen sol", ""))
    if falta <= quedan:
        return texto + " Con buen sol {}: si no se nubla, alcanza a secarse justo antes de que anochezca.".format(
            le_falta.replace(" de buen sol", ""))
    texto += " {} y hoy ya no alcanza, así que terminará de secarse mañana.".format(le_falta.capitalize())
    if automatico:
        texto += " Al anochecer la guardo y en la mañana la vuelvo a sacar si no llueve."
    else:
        texto += " Como está en modo manual, recuerda guardarla al anochecer."
    return texto


def _le_falta(minutos, futuro=False):
    """'le falta una hora de buen sol' / 'le faltarán unas 3 horas de buen sol'."""
    duracion = _duracion_hablada(minutos)
    singular = duracion.startswith("una ")
    if futuro:
        verbo = "le faltará" if singular else "le faltarán"
    else:
        verbo = "le falta" if singular else "le faltan"
    return "{} {} de buen sol".format(verbo, duracion)


def _minutos_de_luz_hoy(ahora):
    """Minutos desde ahora hasta el anochecer aproximado; 0 si ya es de noche."""
    local = ahora.astimezone(ZONA_LOCAL)
    minuto = local.hour * 60 + local.minute
    amanecer = _hora_en_minutos(AMANECER_LOCAL)
    anochecer = _hora_en_minutos(ANOCHECER_LOCAL)
    if minuto < amanecer or minuto >= anochecer:
        return 0
    return anochecer - minuto


def _hora_en_minutos(texto):
    horas, minutos = texto.split(":")
    return int(horas) * 60 + int(minutos)


class TenderRopaHandler(AbstractRequestHandler):
    """El usuario tendio ropa: empieza a contar su secado (R6)."""

    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("TenderRopaIntent")(handler_input)

    def handle(self, handler_input):
        def work():
            thing_name = _destino(handler_input)
            tipo = _tipo_carga(handler_input)
            if not tipo:
                return _preguntar_slot(handler_input, "tipo", "¿Qué tendiste? Puedes decir: toallas, jeans, camisetas o ropa de algodón.")
            shadow = ShadowService()
            reported = shadow.read(thing_name).get("reported", {})
            shadow.request_load(thing_name, tipo)
            texto = "Listo, cuento el secado de tu {}. Con buen sol suele tardar {}.".format(
                DESCRIPCION_CARGA[tipo], _duracion_hablada(MINUTOS_SECADO[tipo]))
            if reported.get("modo") == "manual":
                texto += " Estás en modo manual: no la guardaré sola, pero puedes preguntarme si ya está seca."
            else:
                texto += " Cuando esté seca la guardaré bajo el techo para que el sol no la destiña."
            if reported.get("posicion") == "resguardado":
                texto += " Ahora está bajo el techo; el secado avanza cuando esté expuesta."
            return _answer(handler_input, texto)
        return _run_safe(handler_input, work)


class ConsultarSecadoHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("ConsultarSecadoIntent")(handler_input)

    def handle(self, handler_input):
        def work():
            state = ShadowService().read(_destino(handler_input))
            return _answer(handler_input, estado_secado(state.get("reported", {}), state.get("desired", {})))
        return _run_safe(handler_input, work)


class ConsultarPosicionHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("ConsultarPosicionIntent")(handler_input)

    def handle(self, handler_input):
        def work():
            state = ShadowService().read(_destino(handler_input))
            return _answer(handler_input, motivo_posicion(state.get("reported", {}), state.get("desired", {})))
        return _run_safe(handler_input, work)


class CalibrarSensorHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("CalibrarSensorIntent")(handler_input)

    def handle(self, handler_input):
        def work():
            thing_name = _destino(handler_input)
            condicion = _condicion(handler_input)
            if not condicion:
                return _answer(handler_input, "Dime en qué condición está el sensor. Puedes decir: calibra el sensor seco, o calibra el sensor mojado.")
            ShadowService().request_calibration(thing_name, condicion)
            # No se espera al dispositivo: la respuesta guia el paso siguiente.
            if condicion == "seco":
                return _answer(handler_input, "He solicitado la calibración en seco. Mantén el sensor seco unos segundos. Después moja la superficie del sensor y di: calibra el sensor mojado.")
            return _answer(handler_input, "He solicitado la calibración con agua. Mantén el sensor mojado unos segundos. Para saber el resultado, pregunta: cómo está la calibración.")
        return _run_safe(handler_input, work)


class ConsultarCalibracionHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("ConsultarCalibracionIntent")(handler_input)

    def handle(self, handler_input):
        def work():
            thing_name = _destino(handler_input)
            state = ShadowService().read(thing_name)
            reported = state.get("reported", {})
            pedido = state.get("desired", {}).get("calibracion_solicitada") or {}
            atendido = reported.get("calibracion_solicitada") or {}
            # El ESP32 repite en reported el pedido que ya atendio.
            if pedido.get("id") and pedido.get("id") != atendido.get("id"):
                return _answer(handler_input, "La calibración en {} todavía está pendiente. Verifica que el tendedero esté encendido y conectado.".format(pedido.get("condicion", "curso")))
            estado = (reported.get("calibracion") or {}).get("estado")
            condicion = atendido.get("condicion", "")
            if estado == "aplicada":
                return _answer(handler_input, "La última calibración, con el sensor {}, se aplicó correctamente.".format(condicion))
            if estado == "rechazada":
                return _answer(handler_input, "La última calibración, con el sensor {}, fue rechazada porque las lecturas en seco y con agua quedaron demasiado parecidas. Se conservan los valores anteriores. Revisa la condición del sensor y repítela.".format(condicion))
            if estado == "caducada":
                return _answer(handler_input, "La última calibración llegó tarde al tendedero y no se aplicó. Repítela con el tendedero encendido y conectado.")
            if estado == "fabrica":
                return _answer(handler_input, "El sensor usa la calibración de fábrica. Puedes decir: calibra el sensor seco.")
            return _answer(handler_input, "El tendedero todavía no ha reportado su calibración.")
        return _run_safe(handler_input, work)


class CambiarModoHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("CambiarModoIntent")(handler_input)

    def handle(self, handler_input):
        def work():
            thing_name = _destino(handler_input)
            modo = _modo(handler_input)
            if not modo:
                return _answer(handler_input, "¿Qué modo quieres? Puedes decir: modo automático, o modo manual.")
            ShadowService().request_mode(thing_name, modo)
            if modo == "automatico":
                return _answer(handler_input, "He activado el modo automático. El tendedero resguardará la ropa si llueve o anochece, y la volverá a exponer cuando haya luz y no llueva.")
            return _answer(handler_input, "He activado el modo manual. El tendedero solo se moverá con tus órdenes, aunque llueva o anochezca.")
        return _run_safe(handler_input, work)


class ConsultarModoHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("ConsultarModoIntent")(handler_input)

    def handle(self, handler_input):
        def work():
            thing_name = _destino(handler_input)
            state = ShadowService().read(thing_name)
            reported = state.get("reported", {})
            modo = reported.get("modo")
            if modo not in MODOS:
                return _answer(handler_input, "El tendedero todavía no ha reportado su modo de operación.")
            phrase = "El tendedero está en modo {}.".format("automático" if modo == "automatico" else "manual")
            minutos = reported.get("minutos_reexponer")
            if modo == "automatico" and isinstance(minutos, int):
                phrase += " Resguarda la ropa si llueve o anochece, y la vuelve a exponer después de {} minutos sin agua, cuando hay luz.".format(minutos)
            pedido = state.get("desired", {}).get("modo")
            if pedido in MODOS and pedido != modo:
                phrase += " Hay un cambio pendiente a modo {}.".format("automático" if pedido == "automatico" else "manual")
            return _answer(handler_input, phrase)
        return _run_safe(handler_input, work)


class ConfigurarEsperaHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("ConfigurarEsperaIntent")(handler_input)

    def handle(self, handler_input):
        def work():
            thing_name = _destino(handler_input)
            minutos = _minutos(handler_input)
            if minutos is None or not MINUTOS_MIN <= minutos <= MINUTOS_MAX:
                return _answer(handler_input, "Dime un tiempo entre {} y {} minutos. Por ejemplo: espera treinta minutos para volver a exponer.".format(MINUTOS_MIN, MINUTOS_MAX))
            ShadowService().request_wait(thing_name, minutos)
            return _answer(handler_input, "Listo. En modo automático, la ropa volverá a exponerse después de {} minutos sin agua, cuando haya luz.".format(minutos))
        return _run_safe(handler_input, work)


class ComandoLuzHandler(AbstractRequestHandler):
    """Luz para recoger la ropa. Solo la controla la voz; el ESP32 la apaga sola."""

    def can_handle(self, handler_input):
        return (ask_utils.is_intent_name("EncenderLuzIntent")(handler_input)
                or ask_utils.is_intent_name("ApagarLuzIntent")(handler_input))

    def handle(self, handler_input):
        def work():
            thing_name = _destino(handler_input)
            name = handler_input.request_envelope.request.intent.name
            estado = "encendido" if name == "EncenderLuzIntent" else "apagado"
            shadow = ShadowService()
            reported = shadow.read(thing_name).get("reported", {})
            if reported.get("led") not in ESTADOS_LED:
                return _answer(handler_input, "Tu tendedero no tiene la luz instalada o todavía no ha reportado su estado.")
            if reported["led"] == estado:
                return _answer(handler_input, "La luz del tendedero ya está {}.".format("encendida" if estado == "encendido" else "apagada"))
            shadow.request_led(thing_name, estado)
            if estado == "encendido":
                return _answer(handler_input, "He pedido encender la luz del tendedero. Se apagará sola en {} minutos.".format(MINUTOS_LUZ))
            return _answer(handler_input, "He pedido apagar la luz del tendedero.")
        return _run_safe(handler_input, work)


class ConsultarLuzHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("ConsultarLuzIntent")(handler_input)

    def handle(self, handler_input):
        def work():
            reported = ShadowService().read(_destino(handler_input)).get("reported", {})
            if reported.get("led") not in ESTADOS_LED:
                return _answer(handler_input, "Tu tendedero no tiene la luz instalada o todavía no ha reportado su estado.")
            if reported["led"] == "encendido":
                return _answer(handler_input, "La luz del tendedero está encendida. Se apaga sola a los {} minutos de encenderla.".format(MINUTOS_LUZ))
            return _answer(handler_input, "La luz del tendedero está apagada.")
        return _run_safe(handler_input, work)


class HelpHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("AMAZON.HelpIntent")(handler_input)

    def handle(self, handler_input):
        return _answer(handler_input, "Puedes vincular tus tendederos con su código y un nombre, preguntar qué tendederos tienes, preguntar por el agua, exponer o resguardar la ropa, preguntar cómo está el tendedero y por qué, decir qué ropa tendiste y preguntar si ya está seca, calibrar el sensor, cambiar a modo automático o manual, decir cuántos minutos esperar para volver a exponer, y encender o apagar la luz para recoger la ropa.")


class StopHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return (ask_utils.is_intent_name("AMAZON.StopIntent")(handler_input)
                or ask_utils.is_intent_name("AMAZON.CancelIntent")(handler_input))

    def handle(self, handler_input):
        return _answer(handler_input, "Hasta luego.", keep_open=False)


class FallbackHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("AMAZON.FallbackIntent")(handler_input)

    def handle(self, handler_input):
        return _answer(handler_input, "No entendí. Di ayuda para conocer las órdenes disponibles.")


class ErrorHandler(AbstractExceptionHandler):
    def can_handle(self, handler_input, exception):
        return True

    def handle(self, handler_input, exception):
        LOG.error("Error inesperado: %s", exception, exc_info=True)
        return _answer(handler_input, "Ocurrió un problema con la Skill. Inténtalo de nuevo.")


builder = SkillBuilder()
builder.add_request_handler(LaunchHandler())
builder.add_request_handler(VincularHandler())
builder.add_request_handler(DesvincularHandler())
builder.add_request_handler(ListarTendederosHandler())
builder.add_request_handler(ComandoPosicionHandler())
builder.add_request_handler(ConsultarAguaHandler())
builder.add_request_handler(ConsultarPosicionHandler())
builder.add_request_handler(TenderRopaHandler())
builder.add_request_handler(ConsultarSecadoHandler())
builder.add_request_handler(CalibrarSensorHandler())
builder.add_request_handler(ConsultarCalibracionHandler())
builder.add_request_handler(CambiarModoHandler())
builder.add_request_handler(ConsultarModoHandler())
builder.add_request_handler(ConfigurarEsperaHandler())
builder.add_request_handler(ComandoLuzHandler())
builder.add_request_handler(ConsultarLuzHandler())
builder.add_request_handler(HelpHandler())
builder.add_request_handler(StopHandler())
builder.add_request_handler(FallbackHandler())
builder.add_exception_handler(ErrorHandler())

lambda_handler = builder.lambda_handler()
