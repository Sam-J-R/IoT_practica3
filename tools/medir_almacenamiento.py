#!/usr/bin/env python3
"""RNF de la P4: integridad y latencia del almacenamiento en DynamoDB.

Integridad = reportes aceptados por AWS que tienen su lectura en DynamoDB / reportes
aceptados en la ventana. Los reportes aceptados salen del log de grabar_rnf.py (línea
"[SHADOW] reported aceptado"); las lecturas, de DynamoDB o de un archivo exportado.

Cada reporte se cruza uno a uno con una lectura:
- Por identificador (firmware del proyecto final): el log dice "reported aceptado seq=N"
  y "[SISTEMA] arranque=M"; cada lectura guarda seq y arranque. Se buscan los mismos
  pares (arranque, seq) y se listan los perdidos, los duplicados y las lecturas de más,
  con su causa.
- Por hora (logs anteriores, sin seq): la hora del log (reloj de la PC) con ts_iot (hora
  en que la regla recibió el mensaje), en orden y con una tolerancia.
En los dos casos una lectura de más no compensa un reporte perdido.

Latencia = ts_guardado - ts_dispositivo (si el ESP32 lo envía) o - ts_iot (hora en
que la regla recibió el mensaje). El script indica cuál usó.

Ejemplos:
  # 0) Sin CLI: en la consola de DynamoDB, Explore items -> consulta por thingName y
  #    sk que empiece con "lectura#" -> Actions -> Download results to CSV
  python tools/medir_almacenamiento.py --log resultados_p4/<carpeta>/log.csv --items lecturas.csv

  # 1) Exportar los ítems con la CLI de AWS y analizarlos
  aws dynamodb query --table-name tendedero_historico \\
      --key-condition-expression "thingName = :t AND begins_with(sk, :p)" \\
      --expression-attribute-values '{":t":{"S":"tendedero-inteligente"},":p":{"S":"lectura#"}}' \\
      > items.json
  python tools/medir_almacenamiento.py --log resultados/log-p4-integridad.csv --items items.json

  # 2) Consultar DynamoDB directamente (requiere boto3 y aws configure)
  python tools/medir_almacenamiento.py --log log.csv --dynamo --thing tendedero-inteligente
"""
import argparse
import csv
import json
import re
import statistics
import sys
from datetime import datetime, timezone

ACEPTADO = "[SHADOW] reported aceptado"
ACEPTADO_SEQ = re.compile(r"\[SHADOW\] reported aceptado seq=(\d+)")
ARRANQUE = re.compile(r"\[SISTEMA\] arranque=(\d+)")


def leer_log(ruta):
    """Devuelve (epoch, dato) de cada línea del CSV de grabar_rnf.py."""
    with open(ruta, newline="", encoding="utf-8") as f:
        return [(float(fila[1]), fila[3]) for fila in csv.reader(f) if len(fila) >= 4]


def _valor(v):
    """Convierte un atributo en formato DynamoDB JSON ({"N": "1"}) a Python."""
    if not isinstance(v, dict) or len(v) != 1:
        return v
    tipo, dato = next(iter(v.items()))
    return {"S": str, "N": float, "BOOL": bool}.get(tipo, lambda x: x)(dato)


def leer_items_json(ruta):
    with open(ruta, encoding="utf-8") as f:
        datos = json.load(f)
    items = datos.get("Items", datos) if isinstance(datos, dict) else datos
    return [{k: _valor(v) for k, v in i.items()} for i in items]


def leer_items_csv(ruta):
    """CSV que descarga la consola de DynamoDB (Download results to CSV).

    Cada columna es un atributo. Las celdas vacías (atributo ausente) se omiten;
    los números quedan como texto y se convierten donde se usan.
    """
    with open(ruta, newline="", encoding="utf-8-sig") as f:
        return [{k.strip(): v.strip() for k, v in fila.items() if k and v and v.strip()}
                for fila in csv.DictReader(f)]


def leer_items(ruta):
    return leer_items_csv(ruta) if str(ruta).lower().endswith(".csv") else leer_items_json(ruta)


def leer_items_dynamo(tabla, thing, desde, hasta):
    import boto3  # solo si se usa --dynamo
    from boto3.dynamodb.conditions import Key
    t = boto3.resource("dynamodb").Table(tabla)
    cond = Key("thingName").eq(thing) & Key("sk").between("lectura#" + desde, "lectura#" + hasta)
    items, kwargs = [], {"KeyConditionExpression": cond}
    while True:
        r = t.query(**kwargs)
        items += r["Items"]
        if "LastEvaluatedKey" not in r:
            return items
        kwargs["ExclusiveStartKey"] = r["LastEvaluatedKey"]


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="milliseconds")


def epoch_de_sk(sk):
    return datetime.fromisoformat(sk.split("#")[1].replace("Z", "+00:00")).timestamp()


def hora_lectura(item):
    """Hora de la lectura en AWS: ts_iot si existe; si no, la fecha de la sk."""
    if item.get("ts_iot") not in (None, ""):
        return float(item["ts_iot"]) / 1000
    return epoch_de_sk(item["sk"])


def emparejar(aceptados, horas, tolerancia):
    """Cruza en orden cada reporte aceptado con la lectura más próxima.

    Devuelve (pares, reportes_sin_lectura, lecturas_sin_reporte). Los pares guardan
    la diferencia hora_log - hora_lectura en segundos.
    """
    rep, lec = sorted(aceptados), sorted(horas)
    i = j = 0
    pares, sin_lectura, sin_reporte = [], [], []
    while i < len(rep) and j < len(lec):
        d = rep[i] - lec[j]
        if abs(d) <= tolerancia:
            pares.append(d)
            i += 1
            j += 1
        elif d > 0:
            sin_reporte.append(lec[j])
            j += 1
        else:
            sin_lectura.append(rep[i])
            i += 1
    return pares, sin_lectura + rep[i:], sin_reporte + lec[j:]


def aceptados_con_id(log, t0, t1):
    """(arranque, seq) de cada "reported aceptado seq=N" de la ventana.

    El arranque sale de la última línea "[SISTEMA] arranque=M" anterior; si el log
    empezó con el ESP32 ya encendido, queda en None.
    """
    arranque, ids = None, []
    for t, dato in log:
        m = ARRANQUE.search(dato)
        if m:
            arranque = int(m.group(1))
            continue
        m = ACEPTADO_SEQ.search(dato)
        if m and t0 <= t <= t1:
            ids.append((arranque, int(m.group(1))))
    return ids


def _id(item):
    try:
        return int(float(item["arranque"])), int(float(item["seq"]))
    except (KeyError, ValueError):
        return None


def integridad_por_id(aceptados, lecturas):
    """Cruza los reportes aceptados con las lecturas por (arranque, seq).

    Devuelve un dict con los conjuntos y avisos, o None si no se puede (sin arranque
    en el log y lecturas de más de un arranque).
    """
    avisos = []
    ids_lecturas = [i for i in map(_id, lecturas) if i]
    arranques = {a for a, _ in ids_lecturas}
    if any(a is None for a, _ in aceptados):
        if len(arranques) != 1:
            return None
        unico = next(iter(arranques))
        avisos.append(f"El log no tiene la línea de arranque: se usa el arranque {unico} de las lecturas.")
        aceptados = [(unico if a is None else a, s) for a, s in aceptados]
    sin_seq = len(lecturas) - len(ids_lecturas)
    if sin_seq:
        avisos.append(f"{sin_seq} lecturas sin seq en la ventana (firmware anterior): no se cruzan.")
    conteo = {}
    for i in ids_lecturas:
        conteo[i] = conteo.get(i, 0) + 1
    esperados = set(aceptados)
    guardados = set(conteo)
    rango = {}
    for a, s in esperados:
        lo, hi = rango.get(a, (s, s))
        rango[a] = (min(lo, s), max(hi, s))
    de_mas = []
    for a, s in sorted(guardados - esperados):
        lo, hi = rango.get(a, (None, None))
        if lo is None or s < lo or s > hi:
            causa = "fuera de la ventana del log"
        else:
            causa = "AWS lo guardó pero el log no tiene su 'reported aceptado'"
        de_mas.append(((a, s), causa))
    return {"emparejados": esperados & guardados, "sin_lectura": sorted(esperados - guardados),
            "duplicados": sorted(i for i, n in conteo.items() if n > 1), "de_mas": de_mas,
            "avisos": avisos, "aceptados": len(esperados)}


def resumen(valores):
    v = sorted(valores)
    p95 = v[min(len(v) - 1, int(round(0.95 * (len(v) - 1))))]
    return f"n={len(v)} min={v[0]:.0f} media={statistics.mean(v):.0f} p95={p95:.0f} max={v[-1]:.0f} ms"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", required=True, help="CSV de grabar_rnf.py")
    fuente = ap.add_mutually_exclusive_group(required=True)
    fuente.add_argument("--items", help="ítems de DynamoDB: JSON exportado (query o scan) o CSV de la consola")
    fuente.add_argument("--dynamo", action="store_true", help="consultar DynamoDB con boto3")
    ap.add_argument("--thing", help="thingName (con --dynamo)")
    ap.add_argument("--tabla", default="tendedero_historico")
    ap.add_argument("--desde", help="ISO-8601 UTC; por defecto, la primera línea del log")
    ap.add_argument("--hasta", help="ISO-8601 UTC; por defecto, la última línea del log")
    ap.add_argument("--margen", type=float, default=10.0,
                    help="segundos extra al final de la ventana para lecturas en tránsito")
    ap.add_argument("--tolerancia", type=float, default=3.0,
                    help="segundos máximos entre la línea del log y ts_iot para emparejar")
    ap.add_argument("--objetivo-integridad", type=float, default=99.0)
    ap.add_argument("--objetivo-latencia-ms", type=float, default=5000.0)
    a = ap.parse_args(argv)

    log = leer_log(a.log)
    if not log:
        sys.exit("El log está vacío")
    t0 = datetime.fromisoformat(a.desde).timestamp() if a.desde else log[0][0]
    t1 = datetime.fromisoformat(a.hasta).timestamp() if a.hasta else log[-1][0]
    aceptados = [t for t, dato in log if ACEPTADO in dato and t0 <= t <= t1]

    if a.dynamo:
        if not a.thing:
            sys.exit("--dynamo necesita --thing")
        items = leer_items_dynamo(a.tabla, a.thing, iso(t0), iso(t1 + a.margen))
    else:
        items = leer_items(a.items)
    lecturas = [i for i in items if str(i.get("sk", "")).startswith("lectura#")
                and t0 - 2 <= epoch_de_sk(i["sk"]) <= t1 + a.margen]

    print(f"Ventana: {iso(t0)} -> {iso(t1)} ({(t1 - t0) / 60:.1f} min)")
    print(f"Reportes aceptados por AWS (log): {len(aceptados)}")
    print(f"Lecturas en DynamoDB:             {len(lecturas)}")
    ok = True
    con_id = aceptados_con_id(log, t0, t1)
    cruce = integridad_por_id(con_id, lecturas) if con_id else None
    if con_id and cruce is None:
        print("AVISO: el log no tiene la línea [SISTEMA] arranque y hay lecturas de varios "
              "arranques; se cruza por hora.")
    if cruce:
        n = cruce["aceptados"]
        print(f"Emparejados por (arranque, seq):  {len(cruce['emparejados'])} de {n} reportes")
        integridad = 100.0 * len(cruce["emparejados"]) / n
        cumple = integridad >= a.objetivo_integridad
        ok &= cumple
        print(f"Integridad: {integridad:.2f} % (objetivo >= {a.objetivo_integridad} %) -> "
              f"{'CUMPLE' if cumple else 'NO CUMPLE'}")
        for arranque, seq in cruce["sin_lectura"]:
            print(f"  Reporte sin lectura: arranque={arranque} seq={seq}")
        for arranque, seq in cruce["duplicados"]:
            print(f"  AVISO: lectura duplicada: arranque={arranque} seq={seq}")
        for (arranque, seq), causa in cruce["de_mas"]:
            print(f"  Lectura sin reporte en el log: arranque={arranque} seq={seq} ({causa})")
        for aviso in cruce["avisos"]:
            print(f"  AVISO: {aviso}")
    elif aceptados:
        pares, sin_lectura, sin_reporte = emparejar(aceptados, [hora_lectura(i) for i in lecturas],
                                                    a.tolerancia)
        print(f"Emparejados uno a uno:            {len(pares)} de {len(aceptados)} reportes "
              f"(tolerancia {a.tolerancia:.0f} s)")
        integridad = 100.0 * len(pares) / len(aceptados)
        cumple = integridad >= a.objetivo_integridad
        ok &= cumple
        print(f"Integridad: {integridad:.2f} % (objetivo >= {a.objetivo_integridad} %) -> "
              f"{'CUMPLE' if cumple else 'NO CUMPLE'}")
        for t in sin_lectura:
            print(f"  Reporte sin lectura: {iso(t)}")
        fin_log, ini_log = log[-1][0], log[0][0]
        for t in sin_reporte:
            causa = ("después de cerrar el log" if t > fin_log else
                     "antes de abrir el log" if t < ini_log else "sin línea 'reported aceptado' en el log")
            print(f"  Lectura sin reporte en el log: {iso(t)} ({causa})")

    origen = "ts_dispositivo" if any("ts_dispositivo" in i for i in lecturas) else "ts_iot"
    lat = [float(i["ts_guardado"]) - float(i[origen]) for i in lecturas
           if "ts_guardado" in i and origen in i]
    if lat:
        cumple = max(lat) <= a.objetivo_latencia_ms
        ok &= cumple
        print(f"Latencia (ts_guardado - {origen}): {resumen(lat)} "
              f"(objetivo <= {a.objetivo_latencia_ms:.0f} ms) -> {'CUMPLE' if cumple else 'NO CUMPLE'}")
        if origen == "ts_iot":
            print("  Nota: sin ts_dispositivo no se mide el tramo ESP32 -> AWS IoT.")
    else:
        print("Latencia: los ítems no tienen ts_guardado; revisen la Lambda de almacenamiento.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
