"""Lambda de reportes del tendedero (RF17, RF18). Solo lectura.

La invoca la pagina reportes/index.html por una Function URL:

    GET <url>?reporte=tendederos                       -> lista de tendederos
    GET <url>?thing=<thingName>&desde=AAAA-MM-DD&hasta=AAAA-MM-DD
                                                       -> los cuatro reportes del periodo

Las fechas son dias locales (ZONA_HORARIA_MIN, Bolivia = -240). Sin fechas: los
ultimos 7 dias. Rango maximo: 31 dias (las lecturas se guardan 30).

Cada pedido lleva la cabecera x-token con el valor de REPORTES_TOKEN. El token no
se versiona: se escribe en la pagina, que lo guarda en el navegador.

Los datos se leen al momento (frecuencia de actualizacion: a pedido). Los calculos
se hacen aqui y no en el navegador, para no mandarle miles de lecturas. Cada
reporte termina en una recomendacion y dice con cuantos datos se calculo:

A. Secado: carga actual (Shadow) y hora estimada (con la luz tipica de cada
   hora de los ultimos 7 dias; salta la noche como el ESP32), horas afuera y de luz por dia,
   linea del ultimo dia, cargas secadas con su duracion y sol evitado por R6.
B. Mejor momento para tender: dias con lluvia y luz promedio por hora, mejor
   franja de 4 h y hora limite para tender cada tipo de ropa.
C. Proteccion: veces que protegieron R1, R5 y R6, movimientos por origen,
   re-exposiciones seguidas de lluvia (sugerencia de espera) y ajustes de R4.
D. Estado del equipo: tiempo conectado, desconexiones, movimientos por dia y
   salud de los sensores (avisa antes de que R1 o R5 dejen de funcionar).

Permisos (aws/iam/tendedero-reportes-lambda-policy.json): dynamodb:Scan sobre
tendedero_dispositivos, dynamodb:Query sobre tendedero_historico e
iot:GetThingShadow sobre los Things del tendedero. Ninguna escritura.
"""

import hmac
import json
import logging
import os
import statistics
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key

logger = logging.getLogger()
logger.setLevel(logging.INFO)

HISTORICO = os.environ.get("DDB_HISTORY_TABLE", "tendedero_historico")
DISPOSITIVOS = os.environ.get("DDB_DEVICES_TABLE", "tendedero_dispositivos")
# Token de solo lectura que manda la pagina en la cabecera x-token. Sin token
# configurado, la Lambda no entrega datos.
TOKEN = os.environ.get("REPORTES_TOKEN", "")
ZONA = timezone(timedelta(minutes=int(os.environ.get("ZONA_HORARIA_MIN", "-240"))))
MAX_DIAS = 31
DIAS_POR_DEFECTO = 7
# Un hueco entre lecturas mayor que esto es una desconexion (reporte cada 60 s;
# mismo criterio que R3).
MINUTOS_HUECO = int(os.environ.get("MINUTOS_SIN_REPORTE", "5"))
# Mismos valores que firmware/include/config.h (SECADO_*).
MINUTOS_SECADO = {"ligera": 90, "media": 180, "pesada": 300}
TASA_SOMBRA = 0.3
# Horario de luz de respaldo para estimar el secado cuando todavia no hay
# lecturas de luz de esa hora (en minutos desde la medianoche, hora local).
def _minutos(texto):
    horas, minutos = texto.split(":")
    return int(horas) * 60 + int(minutos)


AMANECER_MIN = _minutos(os.environ.get("AMANECER_LOCAL", "06:30"))
ANOCHECER_MIN = _minutos(os.environ.get("ANOCHECER_LOCAL", "18:45"))
DIAS_PERFIL_LUZ = 7          # Dias de lecturas para la luz tipica de cada hora.
HORAS_MAX_ESTIMACION = 72    # Mas alla de 3 dias no se da hora.
PASO_ESTIMACION_MIN = 5
LUZ_RESPALDO = 70            # Luz (%) supuesta de dia cuando no hay ninguna lectura de dia.
NOMBRE_CARGA = {"ligera": "ropa ligera", "media": "ropa media", "pesada": "ropa pesada"}

_db = boto3.resource("dynamodb")
_historico = _db.Table(HISTORICO)
_dispositivos = _db.Table(DISPOSITIVOS)
_shadow = boto3.client("iot-data", region_name=os.environ.get("AWS_REGION"),
                       endpoint_url="https://" + os.environ["IOT_ENDPOINT"])


class PedidoInvalido(ValueError):
    """Parametros fuera del contrato: responde 400."""


# ================================================================ utilidades

def num(valor, defecto=None):
    """DynamoDB devuelve Decimal; el CSV de pruebas, texto."""
    if valor is None or isinstance(valor, bool):
        return defecto
    try:
        return float(valor)
    except (TypeError, ValueError):
        return defecto


def fecha_sk(sk):
    try:
        return datetime.fromisoformat(sk.split("#")[1])
    except (IndexError, ValueError):
        return None


def iso_utc(momento):
    return momento.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def local(momento):
    return momento.astimezone(ZONA)


def hhmm(momento):
    return local(momento).strftime("%H:%M")


def duracion(minutos):
    minutos = int(round(minutos))
    horas, resto = divmod(minutos, 60)
    if not horas:
        return f"{resto} min"
    return f"{horas} h {resto:02d} min" if resto else f"{horas} h"


def dias_del_periodo(inicio, fin):
    """Dias locales [(fecha, desde, hasta)] que cubren el periodo."""
    dias, dia = [], local(inicio).replace(hour=0, minute=0, second=0, microsecond=0)
    while dia < fin:
        siguiente = dia + timedelta(days=1)
        dias.append((dia.date().isoformat(), max(dia, inicio), min(siguiente, fin)))
        dia = siguiente
    return dias


def solape(a0, a1, b0, b1):
    return max(0.0, (min(a1, b1) - max(a0, b0)).total_seconds())


def tasa_secado(nivel_pct):
    """Fraccion de minuto de sol pleno que vale un minuto afuera (CargaRopa.h)."""
    return TASA_SOMBRA + (1 - TASA_SOMBRA) * max(0.0, min(100.0, nivel_pct)) / 100


# ================================================================ entrada

def periodo(parametros, ahora):
    """(inicio, fin) en UTC a partir de desde/hasta locales. fin no pasa de ahora."""
    hoy = local(ahora).date()
    try:
        hasta = datetime.fromisoformat(parametros["hasta"]).date() if parametros.get("hasta") else hoy
        desde = (datetime.fromisoformat(parametros["desde"]).date() if parametros.get("desde")
                 else hasta - timedelta(days=DIAS_POR_DEFECTO - 1))
    except ValueError:
        raise PedidoInvalido("Las fechas van como AAAA-MM-DD") from None
    if desde > hasta:
        raise PedidoInvalido("desde es posterior a hasta")
    if (hasta - desde).days + 1 > MAX_DIAS:
        raise PedidoInvalido(f"El rango maximo es de {MAX_DIAS} dias")
    inicio = datetime.combine(desde, datetime.min.time(), ZONA)
    fin = min(datetime.combine(hasta + timedelta(days=1), datetime.min.time(), ZONA), ahora)
    if fin <= inicio:
        raise PedidoInvalido("El periodo empieza en el futuro")
    return inicio, fin


# ================================================================ acceso a datos

def tendederos():
    """[{thingName, fechaAlta}] de la tabla de dispositivos (Scan; tabla pequena)."""
    lista, inicio = [], None
    while True:
        args = {"ProjectionExpression": "thingName, fechaAlta"}
        if inicio:
            args["ExclusiveStartKey"] = inicio
        respuesta = _dispositivos.scan(**args)
        lista += [{"thingName": i["thingName"], "fechaAlta": i.get("fechaAlta")}
                  for i in respuesta.get("Items", []) if i.get("thingName")]
        inicio = respuesta.get("LastEvaluatedKey")
        if not inicio:
            return sorted(lista, key=lambda d: d["thingName"])


def consultar(thing, prefijo, inicio, fin):
    """Items de un tipo (lectura, evento, alerta) en el periodo, en orden."""
    cond = Key("thingName").eq(thing) & Key("sk").between(f"{prefijo}#{iso_utc(inicio)}",
                                                          f"{prefijo}#{iso_utc(fin)}")
    items, args = [], {"KeyConditionExpression": cond}
    while True:
        respuesta = _historico.query(**args)
        items += respuesta.get("Items", [])
        if "LastEvaluatedKey" not in respuesta:
            return items
        args["ExclusiveStartKey"] = respuesta["LastEvaluatedKey"]


def eventos_previos(thing, inicio, limite=200):
    """Ultimos eventos antes del periodo: dan el estado con el que empieza."""
    cond = Key("thingName").eq(thing) & Key("sk").between("evento#", f"evento#{iso_utc(inicio)}")
    respuesta = _historico.query(KeyConditionExpression=cond, ScanIndexForward=False, Limit=limite)
    return respuesta.get("Items", [])


def leer_shadow(thing):
    try:
        documento = json.loads(_shadow.get_thing_shadow(thingName=thing)["payload"].read())
        return documento.get("state", {})
    except Exception:  # noqa: BLE001 - sin Shadow el reporte sigue con el historico
        logger.exception("No se pudo leer el Shadow de %s", thing)
        return {}


# ================================================================ linea de tiempo

def con_fecha(items):
    resultado = [(fecha_sk(i.get("sk", "")), i) for i in items]
    return sorted([(f, i) for f, i in resultado if f], key=lambda par: par[0])


def tramos(eventos, cambio, campo, inicio, fin, previos):
    """[(desde, hasta, valor, item)] de un campo a lo largo del periodo.

    El valor inicial sale del ultimo evento previo de ese cambio; si no hay, None.
    """
    valor, item = None, None
    for _, previo in con_fecha(previos)[::-1]:
        if previo.get("cambio") == cambio:
            valor, item = previo.get(campo), previo
            break
    resultado, desde = [], inicio
    for momento, evento in eventos:
        if evento.get("cambio") != cambio or not inicio <= momento <= fin:
            continue
        if momento > desde:
            resultado.append((desde, momento, valor, item))
        desde, valor, item = momento, evento.get(campo), evento
    if fin > desde:
        resultado.append((desde, fin, valor, item))
    return resultado


def sin_huecos(tramos_, huecos):
    """Los mismos tramos, pero con valor None donde no hubo lecturas.

    Sirve para la luz: sin lecturas no se sabe si fue de dia o de noche, aunque el
    ultimo evento dijera "claro". La posicion no se corta: el brazo no se mueve solo.
    """
    resultado = []
    for a, b, valor, item in tramos_:
        cortes = sorted((max(h0, a), min(h1, b)) for h0, h1 in huecos if h0 < b and h1 > a)
        desde = a
        for h0, h1 in cortes:
            if h0 > desde:
                resultado.append((desde, h0, valor, item))
            resultado.append((max(desde, h0), h1, None, None))
            desde = max(desde, h1)
        if b > desde:
            resultado.append((desde, b, valor, item))
    return resultado


def horas_con(tramos_, valor, desde, hasta):
    return sum(solape(a, b, desde, hasta) for a, b, v, _ in tramos_ if v == valor) / 3600


# ================================================================ A. secado

def cargas_secadas(eventos, posiciones, lluvias):
    """Pares secando -> seca. Dice si la guardo R6 y si llovio mientras secaba."""
    cargas, abierta = [], None
    for momento, evento in eventos:
        if evento.get("cambio") != "carga":
            continue
        estado = evento.get("estado_carga")
        if estado == "secando":
            abierta = (momento, evento)
        elif estado == "seca" and abierta and (
                evento.get("id_carga") is None or evento.get("id_carga") == abierta[1].get("id_carga")):
            inicio, tendida = abierta
            guardada = any(v == "resguardado" and item and item.get("origen") == "edge"
                           and 0 <= (a - momento).total_seconds() <= 120
                           for a, _, v, item in posiciones)
            llovio = any(v is True and solape(a, b, inicio, momento) > 0 for a, b, v, _ in lluvias)
            cargas.append({"tipo": tendida.get("tipo_carga"), "inicio": inicio, "fin": momento,
                           "minutos": (momento - inicio).total_seconds() / 60,
                           "guardadaPorR6": guardada, "conLluvia": llovio})
            abierta = None
    return cargas


def perfil_luz(lecturas):
    """Luz promedio (0-100) y si es de dia, para cada hora local, con las lecturas dadas."""
    suma, cuenta, oscuras = [0.0] * 24, [0] * 24, [0] * 24
    dias = set()
    for momento, lectura in con_fecha(lecturas):
        nivel = num(lectura.get("nivel_luz"))
        if nivel is None or lectura.get("luz_simulada") is True:
            continue
        h = local(momento).hour
        suma[h] += nivel
        cuenta[h] += 1
        oscuras[h] += lectura.get("oscuro") is True
        dias.add(local(momento).date())
    luz_hora = [round(suma[h] / cuenta[h], 1) if cuenta[h] else None for h in range(24)]
    de_dia = [cuenta[h] > 0 and oscuras[h] / cuenta[h] < 0.5 for h in range(24)]
    return {"luz": luz_hora, "deDia": de_dia, "conDatos": [c > 0 for c in cuenta], "dias": len(dias),
            "lecturas": sum(cuenta)}


def completar_perfil(perfil, nivel_actual, oscuro_ahora):
    """Luz de cada hora para estimar, rellenando las horas sin lecturas.

    Devuelve (luz, de_dia, aproximado). En una hora sin lecturas, si es de dia lo
    decide el horario de respaldo (AMANECER/ANOCHECER, al minuto) y la luz es el
    promedio de las horas de dia conocidas; si no hay ninguna, la luz de ahora (o
    LUZ_RESPALDO si ahora es de noche). de_dia[h] = None marca esas horas.
    """
    luz, de_dia = list(perfil["luz"]), list(perfil["deDia"])
    conocidas = [v for v, d in zip(luz, de_dia) if d and v is not None]
    relleno = (statistics.mean(conocidas) if conocidas
               else LUZ_RESPALDO if oscuro_ahora else nivel_actual)
    faltan = 0
    for h in range(24):
        if not perfil["conDatos"][h]:
            faltan += 1
            de_dia[h], luz[h] = None, relleno
    return luz, de_dia, faltan > 0


def estimar_fin_secado(ahora, minutos_sol, nivel_actual, oscuro_ahora, luz, de_dia):
    """Momento en que la carga completa `minutos_sol` de sol pleno, igual que el ESP32.

    Avanza de a PASO_ESTIMACION_MIN y solo suma de dia, con la luz tipica de cada
    hora (la de ahora para la hora en curso). De noche no suma: si hoy no alcanza,
    sigue manana. No preve la lluvia. None si pasa de HORAS_MAX_ESTIMACION.
    """
    if minutos_sol <= 0:
        return ahora
    dosis, momento = 0.0, ahora
    hora_actual = local(ahora).replace(minute=0, second=0, microsecond=0)
    while momento - ahora < timedelta(hours=HORAS_MAX_ESTIMACION):
        h = local(momento).hour
        en_hora_actual = local(momento).replace(minute=0, second=0, microsecond=0) == hora_actual
        if en_hora_actual:
            tasa = 0 if oscuro_ahora else tasa_secado(nivel_actual)
        else:
            es_de_dia = de_dia[h]
            if es_de_dia is None:  # Hora sin lecturas: horario de respaldo.
                minuto = local(momento).hour * 60 + local(momento).minute
                es_de_dia = AMANECER_MIN <= minuto < ANOCHECER_MIN
            tasa = tasa_secado(luz[h]) if es_de_dia else 0
        if tasa:
            falta = (minutos_sol - dosis) / tasa
            if falta <= PASO_ESTIMACION_MIN:
                return momento + timedelta(minutes=falta)
            dosis += PASO_ESTIMACION_MIN * tasa
        momento += timedelta(minutes=PASO_ESTIMACION_MIN)
    return None


def dia_relativo(momento, ahora):
    dias = (local(momento).date() - local(ahora).date()).days
    return {0: "hoy", 1: "mañana"}.get(dias, local(momento).date().isoformat())


def carga_actual(reported, eventos, ahora, perfil=None):
    """Estado de la carga segun el Shadow y la hora estimada en que estara seca.

    La hora sale de la luz tipica de cada hora (perfil de las lecturas) y salta la
    noche, como el ESP32, que solo suma secado afuera, sin lluvia y de dia.
    """
    carga = reported.get("carga")
    if not isinstance(carga, dict) or carga.get("tipo") not in MINUTOS_SECADO:
        return None
    # El Shadow acepta cualquier valor: se acota como lo hace el almacenamiento.
    progreso = min(100, max(0, num(carga.get("progreso"), 0)))
    tipo = carga["tipo"]
    tendida = None
    for momento, evento in eventos:
        if evento.get("cambio") == "carga" and evento.get("estado_carga") == "secando" and (
                evento.get("id_carga") in (None, carga.get("id"))):
            tendida = momento
    resultado = {"tipo": tipo, "estado": carga.get("estado"), "progreso": int(progreso),
                 "objetivoMinutos": MINUTOS_SECADO[tipo], "tendida": hhmm(tendida) if tendida else None,
                 "posicion": reported.get("posicion"), "avanza": False, "motivo": None,
                 "minutosDeSol": None, "horaEstimada": None, "diaEstimado": None,
                 "minutosRestantes": None, "estimacionAproximada": None}
    if carga.get("estado") == "seca":
        return resultado
    oscuro = reported.get("oscuro") is True
    motivo = None
    if reported.get("agua_detectada") is True:
        motivo = "está lloviendo"
    elif oscuro:
        motivo = "es de noche"
    elif reported.get("posicion") != "expuesto":
        motivo = "está bajo el techo"
    resultado["motivo"] = motivo
    minutos_sol = (100 - progreso) / 100 * MINUTOS_SECADO[tipo]
    resultado["minutosDeSol"] = round(minutos_sol)
    # Con lluvia o bajo el techo de dia no se sabe cuando vuelve a salir: sin hora.
    # De noche si: en automatico R2 la saca a la manana y en manual sigue afuera.
    if motivo and not (oscuro and reported.get("agua_detectada") is not True):
        return resultado
    nivel = num(reported.get("nivel_luz"), 100)
    luz, de_dia, aproximado = completar_perfil(perfil or perfil_luz([]), nivel, oscuro)
    fin = estimar_fin_secado(ahora, minutos_sol, nivel, oscuro, luz, de_dia)
    resultado.update({"avanza": not motivo, "estimacionAproximada": aproximado})
    if fin:
        resultado.update({"horaEstimada": hhmm(fin), "diaEstimado": dia_relativo(fin, ahora),
                          "minutosRestantes": round((fin - ahora).total_seconds() / 60)})
    return resultado


def reporte_secado(eventos, previos, shadow, inicio, fin, ahora, perfil=None, lecturas=None):
    reported = shadow.get("reported", {})
    posiciones = tramos(eventos, "posicion", "posicion", inicio, fin, previos)
    luz = tramos(eventos, "luz", "oscuro", inicio, fin, previos)
    if lecturas is not None:
        # Las horas con luz solo cuentan mientras hubo lecturas que lo confirmen.
        luz = sin_huecos(luz, desconexiones([f for f, _ in con_fecha(lecturas)], inicio, fin))
    lluvias = tramos(eventos, "agua", "agua_detectada", inicio, fin, previos)
    hay_luz = any(v is not None for _, _, v, _ in luz)

    dias = [{"fecha": fecha, "horasAfuera": round(horas_con(posiciones, "expuesto", a, b), 2),
             "horasLuz": round(horas_con(luz, False, a, b), 2) if hay_luz else None}
            for fecha, a, b in dias_del_periodo(inicio, fin)]

    # Linea del ultimo dia del periodo, en horas desde la medianoche local.
    _, dia0, dia1 = dias_del_periodo(inicio, fin)[-1]
    medianoche = local(dia0).replace(hour=0, minute=0, second=0, microsecond=0)

    def tramo(a, b):
        a, b = max(a, dia0), min(b, dia1)
        return {"desde": hhmm(a), "hasta": hhmm(b),
                "desdeH": round((a - medianoche).total_seconds() / 3600, 3),
                "hastaH": round((b - medianoche).total_seconds() / 3600, 3)}

    linea = [{**tramo(a, b), "posicion": valor, "motivo": motivo_posicion(item, eventos)}
             for a, b, valor, item in posiciones if valor is not None and solape(a, b, dia0, dia1) > 0]
    lluvia_dia = [tramo(a, b) for a, b, v, _ in lluvias if v is True and solape(a, b, dia0, dia1) > 0]

    cargas = cargas_secadas(eventos, posiciones, lluvias)
    por_tipo = {}
    for c in cargas:
        por_tipo.setdefault(c["tipo"], []).append(c["minutos"])
    promedios = {t: {"n": len(v), "promedioMin": round(statistics.mean(v))} for t, v in por_tipo.items()}
    # Sol evitado por R6: desde que se guardo seca hasta el anochecer siguiente
    # (despues R5 la habria guardado igual).
    sol_evitado = sum(minutos_de_sol_hasta_la_noche(luz, c["fin"], fin)
                      for c in cargas if c["guardadaPorR6"]) if hay_luz else 0

    actual = carga_actual(reported, eventos, ahora, perfil)
    return {"cargaActual": actual, "dias": dias, "linea": linea, "lluvias": lluvia_dia,
            "fechaLinea": local(dia0).date().isoformat(),
            "cargas": [{**c, "inicio": local(c["inicio"]).isoformat(timespec="minutes"),
                        "fin": local(c["fin"]).isoformat(timespec="minutes"),
                        "minutos": round(c["minutos"])} for c in cargas][::-1],
            "promediosPorTipo": promedios, "solEvitadoMin": round(sol_evitado),
            "recomendacion": recomendacion_secado(actual, promedios, sol_evitado)}


def minutos_de_sol_hasta_la_noche(luz, desde, fin):
    total = 0.0
    for a, b, valor, _ in luz:
        if b <= desde:
            continue
        if valor is True:  # Anochecio: desde aqui no cuenta.
            break
        if valor is False:
            total += solape(a, b, desde, fin)
    return total / 60


def motivo_posicion(item, eventos):
    if not item:
        return ""
    origen, posicion = item.get("origen"), item.get("posicion")
    if posicion == "expuesto":
        return {"nube": "salió sola: sin lluvia y con luz (R2)", "voz": "la pediste por voz"}.get(origen, "")
    if origen == "voz":
        return "la pediste por voz"
    if origen == "edge":
        if item.get("agua_detectada") is True:
            return "lluvia (R1)"
        if item.get("oscuro") is True:
            return "noche (R5)"
        momento = fecha_sk(item.get("sk", ""))
        if momento and any(e.get("cambio") == "carga" and e.get("estado_carga") == "seca"
                           and abs((f - momento).total_seconds()) <= 120 for f, e in eventos):
            return "ropa seca (R6)"
        return "decisión del tendedero"
    return ""


def cuando(actual):
    """'hoy cerca de las 15:40', 'mañana cerca de las 09:30' o 'el 2026-12-12 cerca de las 10:00'."""
    dia = actual["diaEstimado"]
    dia = dia if dia in ("hoy", "mañana") else f"el {dia[8:10]}/{dia[5:7]}"
    return f"{dia} cerca de las {actual['horaEstimada']}"


def frase_carga(actual):
    nombre, progreso = NOMBRE_CARGA[actual["tipo"]], actual["progreso"]
    base = f"La {nombre} va al {progreso} %"
    nota = " (aproximado: todavía hay pocas lecturas de luz)" if actual.get("estimacionAproximada") else ""
    if actual["horaEstimada"] is None:
        if actual["motivo"]:
            return f"{base} y no avanza porque {actual['motivo']}."
        return f"{base}: le faltan {duracion(actual['minutosDeSol'])} de sol pleno, más de lo que dan los próximos 3 días."
    if actual["motivo"]:  # De noche.
        return (f"{base} y no avanza porque {actual['motivo']}. Con la luz de costumbre, estará seca "
                f"{cuando(actual)}{nota}.")
    if actual["diaEstimado"] == "hoy":
        return f"{base}: con la luz de costumbre, estará seca hoy cerca de las {actual['horaEstimada']}{nota}."
    return (f"{base} y hoy ya no alcanza a secarse: le faltan {duracion(actual['minutosDeSol'])} de sol pleno. "
            f"Estará seca {cuando(actual)}{nota}.")


def recomendacion_secado(actual, promedios, sol_evitado):
    partes = []
    if actual is None:
        partes.append("No hay ropa tendida. Di «Alexa, tendí toallas» (o camisas, o ropa deportiva) "
                      "para que el tendedero estime cuándo estará seca.")
    elif actual["estado"] == "seca":
        partes.append(f"La {NOMBRE_CARGA[actual['tipo']]} ya está seca: puedes recogerla.")
    else:
        partes.append(frase_carga(actual))
    for tipo, dato in sorted(promedios.items()):
        cargas = "carga" if dato["n"] == 1 else "cargas"
        partes.append(f"La {NOMBRE_CARGA.get(tipo, tipo)} tardó {duracion(dato['promedioMin'])} en promedio "
                      f"({dato['n']} {cargas}).")
    if sol_evitado >= 30:
        partes.append(f"Al guardarla seca, el tendedero le evitó {duracion(sol_evitado)} de sol innecesario.")
    return " ".join(partes)


# ================================================================ B. mejor momento

def reporte_momento(lecturas, eventos, previos, inicio, fin):
    lluvias = tramos(eventos, "agua", "agua_detectada", inicio, fin, previos)
    dias = dias_del_periodo(inicio, fin)
    lluvia_hora = [0] * 24
    for _, d0, d1 in dias:
        base = local(d0).replace(hour=0, minute=0, second=0, microsecond=0)
        for h in range(24):
            h0, h1 = base + timedelta(hours=h), base + timedelta(hours=h + 1)
            if any(v is True and solape(a, b, h0, h1) > 0 for a, b, v, _ in lluvias):
                lluvia_hora[h] += 1

    perfil = perfil_luz(lecturas)
    luz_hora, de_dia = perfil["luz"], perfil["deDia"]

    franja = mejor_franja(lluvia_hora, luz_hora, de_dia)
    limites = {tipo: hora_limite(minutos, luz_hora, de_dia) for tipo, minutos in MINUTOS_SECADO.items()}
    return {"lluviaPorHora": lluvia_hora, "luzPorHora": luz_hora, "dias": len(dias),
            "diasConLecturas": perfil["dias"], "lecturas": perfil["lecturas"],
            "mejorFranja": franja, "horaLimite": limites,
            "recomendacion": recomendacion_momento(franja, limites, len(dias), perfil["dias"])}


def mejor_franja(lluvia_hora, luz_hora, de_dia, ancho=4):
    """Franja de `ancho` horas de dia con menos dias de lluvia y, a igualdad, mas luz."""
    mejor = None
    for h in range(24 - ancho + 1):
        horas = range(h, h + ancho)
        if not all(de_dia[x] for x in horas):
            continue
        lluvia = max(lluvia_hora[x] for x in horas)
        luz = statistics.mean(luz_hora[x] for x in horas)
        clave = (lluvia, -luz)
        if mejor is None or clave < mejor[0]:
            mejor = (clave, {"desde": h, "hasta": h + ancho, "diasLluvia": lluvia, "luz": round(luz)})
    return mejor[1] if mejor else None


def hora_limite(minutos_objetivo, luz_hora, de_dia):
    """Ultima hora en punto en que, con la luz tipica, la ropa se seca antes de anochecer."""
    ultima = None
    for inicio in range(24):
        if not de_dia[inicio]:
            continue
        dosis, h = 0.0, inicio
        while h < 24 and de_dia[h]:
            dosis += 60 * tasa_secado(luz_hora[h])
            h += 1
        if dosis >= minutos_objetivo:
            ultima = inicio
    return f"{ultima:02d}:00" if ultima is not None else None


def recomendacion_momento(franja, limites, dias, dias_con_lecturas):
    if not dias_con_lecturas:
        return "Todavía no hay lecturas de luz en este período: deja el tendedero encendido unos días."
    partes = []
    if franja:
        partes.append(f"Mejor franja: de {franja['desde']:02d}:00 a {franja['hasta']:02d}:00 "
                      f"(llovió en ella {franja['diasLluvia']} de {dias} días; luz promedio {franja['luz']} %).")
    pesada, media = limites.get("pesada"), limites.get("media")
    if pesada:
        partes.append(f"Para que las toallas o jeans se sequen antes de anochecer, tiéndelos antes de las {pesada}.")
    elif media:
        partes.append(f"La ropa pesada no alcanza a secarse en un día con esta luz; la ropa media, "
                      f"si se tiende antes de las {media}.")
    else:
        partes.append("Con la luz de estos días ninguna carga alcanza a secarse antes de anochecer.")
    partes.append(f"Calculado con {dias_con_lecturas} {'día' if dias_con_lecturas == 1 else 'días'} de lecturas.")
    return " ".join(partes)


# ================================================================ C. proteccion

def reporte_proteccion(eventos, alertas, reported):
    posiciones = [(f, e) for f, e in eventos if e.get("cambio") == "posicion"]
    aguas = [(f, e) for f, e in eventos if e.get("cambio") == "agua" and e.get("agua_detectada") is True]
    conteo = {"R1": 0, "R5": 0, "R6": 0}
    por_origen = {"edge": 0, "nube": 0, "voz": 0}
    for _, e in posiciones:
        if e.get("origen") in por_origen:
            por_origen[e["origen"]] += 1
        if e.get("posicion") == "resguardado" and e.get("origen") == "edge":
            motivo = motivo_posicion(e, eventos)
            for regla in conteo:
                if f"({regla})" in motivo:
                    conteo[regla] += 1
    reexpuestas = [(f, e) for f, e in posiciones if e.get("posicion") == "expuesto" and e.get("origen") == "nube"]
    con_lluvia = sum(1 for f, _ in reexpuestas
                     if any(0 < (fa - f).total_seconds() <= 1800 for fa, _ in aguas))
    espera = int(num(reported.get("minutos_reexponer"), 30))
    sugerida = None
    if len(reexpuestas) >= 3 and con_lluvia * 3 >= len(reexpuestas):
        sugerida = min(240, espera * 2)
    ajustes = [{"fecha": local(f).isoformat(timespec="minutes"), "movimientos": int(num(a.get("movimientos"), 0)),
                "antes": int(num(a.get("minutos_antes"), 0)), "despues": int(num(a.get("minutos_despues"), 0))}
               for f, a in con_fecha(alertas) if a.get("alerta") == "exceso_movimientos"]
    return {"protecciones": conteo, "porOrigen": por_origen, "reexposiciones": len(reexpuestas),
            "reexposicionesConLluvia": con_lluvia, "minutosReexponer": espera, "esperaSugerida": sugerida,
            "ajustes": ajustes[::-1],
            "recomendacion": recomendacion_proteccion(conteo, len(reexpuestas), con_lluvia, espera, sugerida)}


def recomendacion_proteccion(conteo, reexpuestas, con_lluvia, espera, sugerida):
    total = sum(conteo.values())
    partes = [f"El tendedero guardó la ropa {total} {'vez' if total == 1 else 'veces'} por su cuenta: "
              f"{conteo['R1']} por lluvia, {conteo['R5']} al anochecer y {conteo['R6']} al secarse."]
    if sugerida:
        partes.append(f"En {con_lluvia} de las {reexpuestas} veces que la ropa volvió a salir sola, llovió otra "
                      f"vez en menos de 30 minutos. Sube la espera a {sugerida} minutos: "
                      f"«Alexa, espera {sugerida} minutos para volver a exponer».")
    elif reexpuestas:
        cuantas = "ninguna" if not con_lluvia else f"solo {con_lluvia}"
        partes.append(f"La espera de {espera} minutos funciona: {cuantas} de las {reexpuestas} veces que la "
                      "ropa volvió a salir sola tuvo lluvia enseguida.")
    return " ".join(partes)


# ================================================================ D. estado del equipo

def reporte_equipo(lecturas, eventos, alertas, inicio, fin, fecha_alta, reported, ahora):
    desde = inicio
    alta = None
    if fecha_alta:
        try:
            alta = datetime.fromisoformat(str(fecha_alta).replace("Z", "+00:00"))
            desde = max(inicio, alta)
        except ValueError:
            pass
    momentos = [f for f, _ in con_fecha(lecturas)]
    huecos = desconexiones(momentos, desde, fin)
    alertas_r3 = [f for f, a in con_fecha(alertas) if a.get("alerta") == "sin_reporte"]
    total = max(1.0, (fin - desde).total_seconds())
    sin_conexion = sum((b - a).total_seconds() for a, b in huecos)
    por_dia = []
    for fecha, d0, d1 in dias_del_periodo(inicio, fin):
        d0 = max(d0, desde)
        if d1 <= d0:
            por_dia.append({"fecha": fecha, "conectadoPct": None})
            continue
        perdido = sum(solape(a, b, d0, d1) for a, b in huecos)
        por_dia.append({"fecha": fecha, "conectadoPct": round(100 * (1 - perdido / (d1 - d0).total_seconds()), 1)})
    movimientos = {fecha: 0 for fecha, _, _ in dias_del_periodo(inicio, fin)}
    for f, e in eventos:
        if e.get("cambio") == "posicion":
            fecha = local(f).date().isoformat()
            if fecha in movimientos:
                movimientos[fecha] += 1
    lista = sorted(huecos, key=lambda h: h[1] - h[0], reverse=True)[:10]
    salud = salud_sensores(lecturas, eventos, reported.get("calibracion") or {}, fin)
    conectado = round(100 * (1 - sin_conexion / total), 1)
    return {"enUsoDesde": local(alta).date().isoformat() if alta else None,
            "conectadoPct": conectado if momentos else 0.0, "lecturas": len(momentos),
            "desconexiones": [{"inicio": local(a).isoformat(timespec="minutes"),
                               "fin": local(b).isoformat(timespec="minutes"),
                               "minutos": round((b - a).total_seconds() / 60),
                               "alertaR3": any(a <= f <= b for f in alertas_r3)} for a, b in lista],
            "cantidadDesconexiones": len(huecos), "conexionPorDia": por_dia,
            "movimientosPorDia": [{"fecha": k, "movimientos": v} for k, v in movimientos.items()],
            "salud": salud,
            "recomendacion": recomendacion_equipo(salud, conectado if momentos else 0.0, len(huecos),
                                                  max(movimientos.values(), default=0))}


def desconexiones(momentos, desde, fin):
    """Huecos sin lecturas de mas de MINUTOS_HUECO (incluye el principio y el final)."""
    limite = timedelta(minutes=MINUTOS_HUECO)
    puntos = [desde] + [m for m in momentos if desde <= m <= fin] + [fin]
    return [(a, b) for a, b in zip(puntos, puntos[1:]) if b - a > limite]


# ---------------------------------------------------------------- salud de los sensores

ORDEN_ESTADO = {"bien": 0, "insuficiente": 1, "revisar": 2, "recalibrar": 3}


def _chequeo(chequeos, id_, estado, mensaje, accion=None):
    chequeos.append({"id": id_, "estado": estado, "mensaje": mensaje, "accion": accion})


def salud_sensores(lecturas, eventos, calibracion, fin):
    """Semaforo del sensor de agua y del LDR con los datos del periodo.

    Detecta, antes de que falle la logica automatica: lecturas en seco que se
    acercan al umbral (R1 resguardaria sin lluvia), lecturas con agua que apenas
    lo pasan (R1 no detectaria la lluvia), vaivenes del agua, agua que no termina,
    calibracion de fabrica o fallida, y un LDR que no ve el dia y la noche (R5 y
    R2 dejarian de funcionar). Con pocos datos dice "insuficiente".
    """
    agua, luz = [], []
    umbral = num(calibracion.get("umbral_agua"))
    fechadas = con_fecha(lecturas)
    secos = [(f, num(l.get("lectura_adc"))) for f, l in fechadas
             if l.get("agua_detectada") is False and num(l.get("lectura_adc")) is not None]
    mojados = [num(l.get("lectura_adc")) for _, l in fechadas
               if l.get("agua_detectada") is True and num(l.get("lectura_adc")) is not None]

    estado_cal = calibracion.get("estado")
    if estado_cal in ("fabrica", "rechazada", "caducada"):
        texto = {"fabrica": "usa los valores de fábrica",
                 "rechazada": "la última calibración fue rechazada",
                 "caducada": "el último pedido de calibración caducó"}[estado_cal]
        _chequeo(agua, "calibracion", "recalibrar", f"El sensor de agua {texto}.",
                 "Con el sensor seco, di «Alexa, calibra el sensor seco»; después mójalo y di «calibra el sensor mojado».")

    if umbral is None:
        _chequeo(agua, "umbrales", "insuficiente", "El tendedero no reportó sus umbrales de agua.")
    elif len(secos) < 30:
        _chequeo(agua, "margen_seco", "insuficiente",
                 f"Hay {len(secos)} lecturas en seco; hacen falta al menos 30 para evaluar el sensor.")
    else:
        valores = sorted(v for _, v in secos)
        p95 = valores[min(len(valores) - 1, int(0.95 * (len(valores) - 1)))]
        proporcion = p95 / umbral if umbral else 0
        if proporcion > 0.8:
            _chequeo(agua, "margen_seco", "recalibrar",
                     f"En seco, el sensor marca hasta {p95:.0f}, muy cerca del umbral de agua ({umbral:.0f}): "
                     "podría guardar la ropa sin que llueva.",
                     "Limpia el sensor, sécalo y di «Alexa, calibra el sensor seco».")
        elif proporcion > 0.6:
            _chequeo(agua, "margen_seco", "revisar",
                     f"En seco, el sensor marca hasta {p95:.0f} ({proporcion:.0%} del umbral de agua). "
                     "Puede tener suciedad o humedad.", "Limpia y seca el sensor.")
        else:
            _chequeo(agua, "margen_seco", "bien",
                     f"En seco marca hasta {p95:.0f}, lejos del umbral de agua ({umbral:.0f}).")
        tendencia_seca(agua, secos, umbral)

    if umbral is not None and len(mojados) >= 5:
        mediana = statistics.median(mojados)
        if mediana < 1.2 * umbral:
            _chequeo(agua, "margen_agua", "recalibrar",
                     f"Con agua, el sensor marca {mediana:.0f}, apenas sobre el umbral ({umbral:.0f}): "
                     "con lluvia fina podría no detectarla.",
                     "Moja el sensor y di «Alexa, calibra el sensor mojado».")
        else:
            _chequeo(agua, "margen_agua", "bien", f"Con agua marca {mediana:.0f}, bien sobre el umbral.")

    vaiven(agua, eventos)
    agua_sin_fin(agua, eventos, fin)
    ldr(luz, fechadas)
    return {"agua": {"estado": peor(agua), "chequeos": agua, "lecturasSeco": len(secos),
                     "lecturasAgua": len(mojados)},
            "luz": {"estado": peor(luz), "chequeos": luz}}


def tendencia_seca(chequeos, secos, umbral):
    por_dia = {}
    for f, v in secos:
        por_dia.setdefault(local(f).date(), []).append(v)
    dias = [statistics.median(v) for _, v in sorted(por_dia.items()) if len(v) >= 10]
    if len(dias) < 3 or not umbral:
        return
    subida = (dias[-1] - dias[0]) / umbral
    if subida > 0.3:
        _chequeo(chequeos, "tendencia_seco", "revisar",
                 f"Las lecturas en seco subieron de {dias[0]:.0f} a {dias[-1]:.0f} en {len(dias)} días: "
                 "el sensor se está ensuciando u oxidando.", "Limpia el sensor y vuelve a calibrarlo en seco.")


def vaiven(chequeos, eventos):
    cambios = [f for f, e in eventos if e.get("cambio") == "agua"]
    for i in range(len(cambios) - 3):
        if (cambios[i + 3] - cambios[i]).total_seconds() <= 1800:
            _chequeo(chequeos, "vaiven", "revisar",
                     f"El agua cambió 4 veces en menos de 30 minutos el {local(cambios[i]).strftime('%d/%m a las %H:%M')}: "
                     "la lectura está pegada al umbral y el brazo se mueve de más.",
                     "Vuelve a calibrar el sensor o sube la espera para volver a exponer.")
            return


def agua_sin_fin(chequeos, eventos, fin):
    ultimo = None
    for f, e in eventos:
        if e.get("cambio") == "agua":
            ultimo = (f, e.get("agua_detectada"))
    if ultimo and ultimo[1] is True and (fin - ultimo[0]).total_seconds() > 12 * 3600:
        horas = (fin - ultimo[0]).total_seconds() / 3600
        _chequeo(chequeos, "agua_sin_fin", "revisar",
                 f"El sensor marca agua hace {horas:.0f} horas seguidas: puede tener agua acumulada o estar tapado, "
                 "y la ropa sigue guardada.", "Seca el sensor y revisa que no quede agua encima.")


def ldr(chequeos, fechadas):
    niveles = [(f, num(l.get("nivel_luz"))) for f, l in fechadas
               if num(l.get("nivel_luz")) is not None and l.get("luz_simulada") is not True]
    if len(niveles) < 60:
        _chequeo(chequeos, "ldr", "insuficiente",
                 f"Hay {len(niveles)} lecturas de luz; hacen falta al menos 60 para evaluar el sensor de luz.")
        return
    ultimo = niveles[-1][0]
    recientes = [v for f, v in niveles if (ultimo - f).total_seconds() <= 24 * 3600]
    horas = (ultimo - niveles[0][0]).total_seconds() / 3600
    if horas >= 20 and max(recientes) - min(recientes) < 10:
        _chequeo(chequeos, "ldr", "revisar",
                 f"El nivel de luz casi no cambió en {min(horas, 24):.0f} horas (entre {min(recientes):.0f} % y "
                 f"{max(recientes):.0f} %): el LDR puede estar desconectado o tapado, y sin él no se detecta la noche.",
                 "Revisa la conexión del LDR (GPIO 35) y que nada le haga sombra.")
    else:
        _chequeo(chequeos, "ldr", "bien",
                 f"El nivel de luz varió entre {min(recientes):.0f} % y {max(recientes):.0f} %.")


def peor(chequeos):
    if not chequeos:
        return "insuficiente"
    return max((c["estado"] for c in chequeos), key=ORDEN_ESTADO.get)


def recomendacion_equipo(salud, conectado, huecos, max_movimientos):
    partes = []
    for nombre, sensor in (("sensor de agua", salud["agua"]), ("sensor de luz", salud["luz"])):
        problema = next((c for c in sensor["chequeos"] if c["estado"] in ("recalibrar", "revisar")), None)
        if problema:
            partes.append(f"{nombre.capitalize()}: {problema['mensaje']} {problema.get('accion') or ''}".strip())
    if conectado < 95:
        partes.append(f"Estuvo conectado el {conectado:.1f} % del tiempo ({huecos} desconexiones): "
                      "revisa el Wi-Fi o la alimentación.")
    if max_movimientos > 12:
        partes.append(f"Un día el brazo se movió {max_movimientos} veces: revisa la espera para volver a exponer.")
    if not partes:
        partes.append("Todo en orden: los sensores y la conexión funcionan bien.")
    return " ".join(partes)


# ================================================================ armado

def reportes(thing, fecha_alta, inicio, fin, ahora):
    eventos_items = consultar(thing, "evento", inicio, fin)
    lecturas = consultar(thing, "lectura", inicio, fin)
    alertas = consultar(thing, "alerta", inicio, fin)
    previos = eventos_previos(thing, inicio)
    shadow = leer_shadow(thing)
    eventos = con_fecha(eventos_items)
    reported = shadow.get("reported", {})
    # La hora estimada de secado usa la luz tipica de los ultimos 7 dias, aunque
    # el filtro sea de otro periodo. Si el periodo ya los cubre, no se consulta de nuevo.
    desde_perfil = ahora - timedelta(days=DIAS_PERFIL_LUZ)
    if inicio <= desde_perfil and fin >= ahora - timedelta(minutes=10):
        lecturas_perfil = [l for f, l in con_fecha(lecturas) if f >= desde_perfil]
    else:
        lecturas_perfil = consultar(thing, "lectura", desde_perfil, ahora)
    perfil = perfil_luz(lecturas_perfil)
    return {
        "thing": thing,
        "desde": local(inicio).date().isoformat(),
        "hasta": local(fin - timedelta(seconds=1)).date().isoformat(),
        "generado": local(ahora).isoformat(timespec="seconds"),
        "datos": {"eventos": len(eventos_items), "lecturas": len(lecturas), "alertas": len(alertas)},
        "secado": reporte_secado(eventos, previos, shadow, inicio, fin, ahora, perfil, lecturas),
        "momento": reporte_momento(lecturas, eventos, previos, inicio, fin),
        "proteccion": reporte_proteccion(eventos, alertas, reported),
        "equipo": reporte_equipo(lecturas, eventos, alertas, inicio, fin, fecha_alta, reported, ahora),
    }


def _json(valor):
    if isinstance(valor, Decimal):
        return int(valor) if valor == valor.to_integral_value() else float(valor)
    if isinstance(valor, datetime):
        return local(valor).isoformat(timespec="minutes")
    raise TypeError(f"No se puede serializar {type(valor).__name__}")


def respuesta(codigo, cuerpo):
    # CORS lo agrega la Function URL (configurada en la consola), no el codigo.
    return {"statusCode": codigo, "headers": {"Content-Type": "application/json; charset=utf-8",
                                              "Cache-Control": "no-store"},
            "body": json.dumps(cuerpo, default=_json, ensure_ascii=False)}


def autorizado(evento):
    esperado = TOKEN
    cabeceras = {k.lower(): v for k, v in (evento.get("headers") or {}).items()}
    recibido = cabeceras.get("x-token", "")
    return bool(esperado) and hmac.compare_digest(recibido.encode(), esperado.encode())


def lambda_handler(event, context):
    metodo = (event.get("requestContext") or {}).get("http", {}).get("method", "GET")
    if metodo != "GET":
        return respuesta(405, {"error": "Solo lectura: use GET"})
    if not TOKEN:
        return respuesta(503, {"error": "Falta configurar REPORTES_TOKEN en la Lambda"})
    if not autorizado(event):
        return respuesta(401, {"error": "Token incorrecto"})
    parametros = event.get("queryStringParameters") or {}
    try:
        lista = tendederos()
        if parametros.get("reporte") == "tendederos":
            return respuesta(200, {"tendederos": lista})
        thing = parametros.get("thing")
        dispositivo = next((d for d in lista if d["thingName"] == thing), None)
        if not dispositivo:
            return respuesta(404, {"error": f"No existe el tendedero {thing!r}"})
        ahora = datetime.now(timezone.utc)
        inicio, fin = periodo(parametros, ahora)
        return respuesta(200, reportes(thing, dispositivo.get("fechaAlta"), inicio, fin, ahora))
    except PedidoInvalido as error:
        return respuesta(400, {"error": str(error)})
