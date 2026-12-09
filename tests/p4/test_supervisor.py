"""Reglas programadas: R3 (sin reporte) y R2 (volver a exponer)."""

import unittest
from datetime import datetime, timedelta, timezone

from tests.p4.fake_aws import ROOT, FakeAws

RUTA = ROOT / "lambda" / "supervisor" / "lambda_function.py"
HIST = "tendedero_historico"
DISP = "tendedero_dispositivos"


def hace(minutos):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutos)).isoformat()


@unittest.skipUnless(RUTA.exists(), f"todavia no existe {RUTA.relative_to(ROOT)}")
class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.aws = FakeAws()
        self.handler = self.aws.cargar(
            RUTA, {"DDB_HISTORY_TABLE": HIST, "DDB_DEVICES_TABLE": DISP})["lambda_handler"]
        self.hist = self.aws.table(HIST)
        self.aws.table(DISP).scan_items = [{"thingName": "tendedero-uno", "codigoVinculacion": "111111"}]

    def shadow(self, **reported):
        base = {"modo": "automatico", "posicion": "expuesto", "agua_detectada": False,
                "minutos_reexponer": 30, "origen": "voz"}
        base.update(reported)
        self.aws.shadows["tendedero-uno"] = {"desired": {}, "reported": base}

    def test_r3_tolera_una_caida_breve_de_mqtt(self):
        # Se midio un hueco de 134 s por una caida de MQTT que se recupero sola.
        self.shadow()
        self.hist.query_items = [{"thingName": "tendedero-uno", "sk": "lectura#" + hace(4), "tipo": "lectura"}]
        self.handler({}, None)
        self.assertEqual([i for i in self.hist.items if i["sk"].startswith("alerta#")], [])

    def test_r3_alerta_si_no_reporta_en_5_min(self):
        self.shadow()
        self.hist.query_items = [{"thingName": "tendedero-uno", "sk": "lectura#" + hace(10), "tipo": "lectura"}]
        self.handler({}, None)
        alertas = [i for i in self.hist.items if i["sk"].startswith("alerta#")]
        self.assertEqual(len(alertas), 1, "debe registrar la alerta sin_reporte")

    def test_r3_sin_alerta_si_reporta(self):
        self.shadow()
        self.hist.query_items = [{"thingName": "tendedero-uno", "sk": "lectura#" + hace(1), "tipo": "lectura"}]
        self.handler({}, None)
        self.assertEqual([i for i in self.hist.items if i["sk"].startswith("alerta#")], [])

    def test_r2_reexpone_tras_la_espera(self):
        self.shadow(posicion="resguardado", origen="edge", agua_detectada=False)
        self.hist.query_items = [
            {"thingName": "tendedero-uno", "sk": "lectura#" + hace(1), "tipo": "lectura"},
            {"thingName": "tendedero-uno", "sk": "evento#" + hace(45), "tipo": "evento",
             "cambio": "agua", "agua_detectada": False},
        ]
        self.handler({}, None)
        deseados = [d["state"]["desired"] for _, d in self.aws.shadow_updates]
        self.assertIn({"posicion": "expuesto", "origen": "nube"},
                      [{k: v for k, v in d.items() if k in ("posicion", "origen")} for d in deseados])

    def test_r2_no_reexpone_si_lo_resguardo_el_usuario(self):
        self.shadow(posicion="resguardado", origen="voz", agua_detectada=False)
        self.hist.query_items = [
            {"thingName": "tendedero-uno", "sk": "lectura#" + hace(1), "tipo": "lectura"},
            {"thingName": "tendedero-uno", "sk": "evento#" + hace(45), "tipo": "evento",
             "cambio": "agua", "agua_detectada": False},
        ]
        self.handler({}, None)
        self.assertFalse([d for _, d in self.aws.shadow_updates
                          if d["state"]["desired"].get("posicion") == "expuesto"])

    def exposiciones(self):
        return [d for _, d in self.aws.shadow_updates if d["state"]["desired"].get("posicion") == "expuesto"]

    def test_r2_no_reexpone_la_ropa_ya_seca(self):
        # R6 la guardo porque ya estaba seca: sacarla otra vez solo la destine.
        carga = {"tipo": "media", "id": 1, "estado": "seca", "progreso": 100}
        self.shadow(posicion="resguardado", origen="edge", agua_detectada=False, oscuro=False, carga=carga)
        self.hist.query_items = [{"thingName": "tendedero-uno", "sk": "lectura#" + hace(1), "tipo": "lectura"}]
        self.handler({}, None)
        self.assertEqual(self.exposiciones(), [])
        # Con una carga nueva secandose, R2 vuelve a exponer como siempre.
        self.aws.shadows["tendedero-uno"]["reported"]["carga"] = {**carga, "id": 2, "estado": "secando",
                                                                  "progreso": 0}
        self.handler({}, None)
        self.assertEqual(len(self.exposiciones()), 1)

    def test_r2_no_expone_de_noche(self):
        self.shadow(posicion="resguardado", origen="edge", agua_detectada=False, oscuro=True)
        self.hist.query_items = [
            {"thingName": "tendedero-uno", "sk": "lectura#" + hace(1), "tipo": "lectura"},
            {"thingName": "tendedero-uno", "sk": "evento#" + hace(300), "tipo": "evento",
             "cambio": "agua", "agua_detectada": False},
        ]
        self.handler({}, None)
        self.assertEqual(self.exposiciones(), [])

    def test_r2_expone_a_la_manana_tras_una_noche_seca(self):
        # R5 resguardo de noche y no llovio: no hay eventos de agua recientes.
        self.shadow(posicion="resguardado", origen="edge", agua_detectada=False, oscuro=False)
        self.hist.query_items = [
            {"thingName": "tendedero-uno", "sk": "lectura#" + hace(1), "tipo": "lectura"},
            {"thingName": "tendedero-uno", "sk": "evento#" + hace(20), "tipo": "evento",
             "cambio": "luz", "oscuro": False},
        ]
        self.handler({}, None)
        self.assertEqual(len(self.exposiciones()), 1)

    def test_r2_no_expone_si_el_ultimo_evento_de_agua_es_lluvia(self):
        self.shadow(posicion="resguardado", origen="edge", agua_detectada=False, oscuro=False)
        self.hist.query_items = [
            {"thingName": "tendedero-uno", "sk": "lectura#" + hace(1), "tipo": "lectura"},
            {"thingName": "tendedero-uno", "sk": "evento#" + hace(60), "tipo": "evento",
             "cambio": "agua", "agua_detectada": True},
        ]
        self.handler({}, None)
        self.assertEqual(self.exposiciones(), [])

    def test_r2_no_actua_en_manual_ni_con_agua(self):
        for reported in ({"modo": "manual"}, {"agua_detectada": True}):
            self.aws.shadow_updates.clear()
            self.shadow(posicion="resguardado", origen="edge", **reported)
            self.handler({}, None)
            self.assertFalse([d for _, d in self.aws.shadow_updates
                              if d["state"]["desired"].get("posicion") == "expuesto"], reported)
