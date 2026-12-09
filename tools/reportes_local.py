"""Prueba la pagina de reportes sin AWS: la Lambda real con una semana simulada.

    py tools/reportes_local.py            -> http://localhost:8765/
    En la pagina: URL = http://localhost:8765/api   token = local

Carga lambda/reportes/lambda_function.py con el AWS en memoria de las pruebas
(tests/p4/fake_aws.py) y le da 7 dias de lecturas y eventos parecidos a los
reales: dias con sol, una lluvia por la tarde, cargas de ropa que se secan y
un sensor de agua que se va ensuciando (para ver el semaforo de salud en
"Revisar"). Sirve tambien reportes/index.html. Solo escucha en localhost.
"""

import argparse
import json
import random
import sys
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.p4.fake_aws import FakeAws  # noqa: E402

BO = timezone(timedelta(hours=-4))
THING = "tendedero-demo"
TOKEN = "local"


def iso(m):
    return m.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def semana(hoy, dias=7, semilla=7):
    """Lecturas cada 5 min y eventos de `dias` dias que terminan ahora."""
    azar = random.Random(semilla)
    items, ahora = [], datetime.now(BO)

    def evento(m, cambio, **campos):
        items.append({"thingName": THING, "sk": f"evento#{iso(m)}#{cambio}", "tipo": "evento",
                      "cambio": cambio, **campos})

    def pos(m, posicion, origen, agua=False, oscuro=False):
        evento(m, "posicion", posicion=posicion, origen=origen, agua_detectada=agua, oscuro=oscuro)

    inicio = datetime.combine(hoy - timedelta(days=dias - 1), datetime.min.time(), BO)
    evento(inicio - timedelta(hours=5), "luz", oscuro=True)
    pos(inicio - timedelta(hours=5), "resguardado", "edge", oscuro=True)
    for d in range(dias):
        base = inicio + timedelta(days=d)
        h = lambda hora, minuto=0: base + timedelta(hours=hora, minutes=minuto)  # noqa: E731
        llueve = (h(15), h(16, 10)) if d in (1, 4, 5) else None
        if d == 5:
            llueve = (h(10, 30), h(11, 40))
        for minuto in range(0, 24 * 60, 5):
            m = base + timedelta(minutes=minuto)
            if m > ahora:
                break
            if d == 3 and h(2) <= m < h(2, 40):  # corte de Wi-Fi de madrugada
                continue
            hora = minuto / 60
            oscuro = not 6.5 <= hora < 18.75
            nubes = 25 if llueve and llueve[0] - timedelta(hours=1) <= m < llueve[1] else 0
            nivel = 3 if oscuro else max(5, round(92 - abs(hora - 12.5) * 11 - nubes + azar.uniform(-4, 4)))
            mojado = bool(llueve and llueve[0] <= m < llueve[1])
            seco = 70 + d * 35 + azar.uniform(-15, 15)  # el sensor se ensucia dia a dia
            items.append({"thingName": THING, "sk": f"lectura#{iso(m)}", "tipo": "lectura",
                          "lectura_adc": round(1900 + azar.uniform(-80, 80) if mojado else seco),
                          "agua_detectada": mojado, "nivel_luz": nivel, "oscuro": oscuro})
        eventos = [(h(6, 30), lambda m: evento(m, "luz", oscuro=False)),
                   (h(6, 35), lambda m: pos(m, "expuesto", "nube"))]
        tipo = ["media", "pesada", "ligera", "media", "pesada", "media", "ligera"][d]
        tendida = h(8, 15)
        eventos.append((tendida, lambda m, tipo=tipo, d=d: evento(
            m, "carga", tipo_carga=tipo, estado_carga="secando", progreso=0, id_carga=1000 + d)))
        if llueve:
            eventos += [(llueve[0], lambda m: evento(m, "agua", agua_detectada=True)),
                        (llueve[0], lambda m: pos(m, "resguardado", "edge", agua=True)),
                        (llueve[1], lambda m: evento(m, "agua", agua_detectada=False)),
                        (llueve[1] + timedelta(minutes=30), lambda m: pos(m, "expuesto", "nube"))]
        secado = {"ligera": 100, "media": 200, "pesada": 330}[tipo] + (80 if llueve else 0)
        fin = tendida + timedelta(minutes=secado)
        if fin < h(18, 45):
            eventos += [(fin, lambda m, tipo=tipo, d=d: evento(
                            m, "carga", tipo_carga=tipo, estado_carga="seca", progreso=100, id_carga=1000 + d)),
                        (fin + timedelta(seconds=20), lambda m: pos(m, "resguardado", "edge"))]
        if d == 2:
            eventos += [(h(17), lambda m: pos(m, "expuesto", "voz")), (h(17, 20), lambda m: pos(m, "resguardado", "voz"))]
        eventos += [(h(18, 45), lambda m: evento(m, "luz", oscuro=True)),
                    (h(18, 45), lambda m: pos(m, "resguardado", "edge", oscuro=True))]
        for m, crear in sorted(eventos, key=lambda par: par[0]):
            if m <= ahora:
                crear(m)
        if d == 4:
            items.append({"thingName": THING, "sk": f"alerta#{iso(h(16, 30))}#exceso_movimientos",
                          "tipo": "alerta", "alerta": "exceso_movimientos", "movimientos": 7,
                          "minutos_antes": 30, "minutos_despues": 60})
        if d == 3:
            items.append({"thingName": THING, "sk": f"alerta#{iso(h(2, 6))}#sin_reporte", "tipo": "alerta",
                          "alerta": "sin_reporte", "ultima_lectura": iso(h(1, 55))})
    return items


def preparar():
    aws = FakeAws()
    lambda_ = aws.cargar(ROOT / "lambda" / "reportes" / "lambda_function.py",
                         {"REPORTES_TOKEN": TOKEN, "ZONA_HORARIA_MIN": "-240"})
    hoy = datetime.now(BO).date()
    aws.table("tendedero_dispositivos").scan_items = [
        {"thingName": THING, "fechaAlta": (datetime.now(timezone.utc) - timedelta(days=20)).isoformat()},
        {"thingName": "tendedero-sin-datos"}]
    aws.table("tendedero_historico").query_items = semana(hoy)
    aws.shadows[THING] = {"desired": {}, "reported": {
        "posicion": "expuesto", "agua_detectada": False, "oscuro": False, "nivel_luz": 78,
        "minutos_reexponer": 30,
        "calibracion": {"umbral_seco": 250, "umbral_agua": 700, "estado": "aplicada"},
        "carga": {"tipo": "ligera", "id": 1006, "estado": "secando", "progreso": 64}}}
    return lambda_["lambda_handler"]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--puerto", type=int, default=8765)
    args = parser.parse_args()
    handler = preparar()
    pagina = ROOT / "reportes" / "index.html"

    class Servidor(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            partes = urlsplit(self.path)
            if partes.path in ("/", "/index.html"):
                return self._enviar(200, pagina.read_bytes(), "text/html; charset=utf-8")
            if partes.path == "/api":
                consulta = {k: v[0] for k, v in parse_qs(partes.query).items()}
                r = handler({"headers": dict(self.headers), "queryStringParameters": consulta,
                             "requestContext": {"http": {"method": "GET"}}}, None)
                return self._enviar(r["statusCode"], r["body"].encode(), "application/json; charset=utf-8")
            self._enviar(404, b"{}", "application/json")

        def _enviar(self, codigo, cuerpo, tipo):
            self.send_response(codigo)
            self.send_header("Content-Type", tipo)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, formato, *a):
            print("[reportes]", formato % a)

    print(f"Pagina: http://localhost:{args.puerto}/  ·  URL: http://localhost:{args.puerto}/api  ·  token: {TOKEN}")
    ThreadingHTTPServer(("127.0.0.1", args.puerto), Servidor).serve_forever()


if __name__ == "__main__":
    main()
