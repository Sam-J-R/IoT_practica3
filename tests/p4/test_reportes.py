"""RF17 y RF18: Lambda de reportes (solo lectura) con un dia simulado.

Dia 1-dic-2026 (hora de Bolivia, UTC-4):
  30-nov 19:00 anochece y R5 guarda la ropa (evento previo al periodo).
  06:00-20:00 lecturas cada minuto; de noche hasta las 07:00 y desde las 19:00.
  07:30 sale la ropa (R2), 08:00 se tienden camisas (media).
  11:00-11:45 llueve: R1 la guarda. 12:20 vuelve a salir (R2).
  12:50 las camisas quedan secas y R6 las guarda.
"""

import json
import unittest
from datetime import datetime, timedelta, timezone

from tests.p4.fake_aws import ROOT, FakeAws

RUTA = ROOT / "lambda" / "reportes" / "lambda_function.py"
HIST, DISP = "tendedero_historico", "tendedero_dispositivos"
BO = timezone(timedelta(hours=-4))
THING = "tendedero-uno"
TOKEN = "token-de-prueba"
NOCHE_ANTERIOR = datetime(2026, 11, 30, 19, 0, tzinfo=BO)


def t(hora, minuto=0, dia=1):
    return datetime(2026, 12, dia, hora, minuto, tzinfo=BO)


def iso(momento):
    return momento.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def evento(momento, cambio, **campos):
    return {"thingName": THING, "sk": f"evento#{iso(momento)}#{cambio}", "tipo": "evento",
            "cambio": cambio, **campos}


def lectura(momento, **campos):
    return {"thingName": THING, "sk": f"lectura#{iso(momento)}", "tipo": "lectura", **campos}


def dia_simulado():
    items = []
    m = t(6)
    while m < t(20):
        h = m.hour + m.minute / 60
        llueve = t(11) <= m < t(11, 45)
        oscuro = h < 7 or h >= 19
        nivel = 0 if oscuro else round(90 - abs(h - 13) * 12)
        items.append(lectura(m, lectura_adc=1800 if llueve else 60, agua_detectada=llueve,
                             nivel_luz=max(nivel, 5), oscuro=oscuro))
        m += timedelta(minutes=1)
    items += [
        # Noche anterior: da el estado con el que empieza el dia.
        evento(NOCHE_ANTERIOR, "luz", oscuro=True),
        evento(NOCHE_ANTERIOR, "posicion", posicion="resguardado", origen="edge", agua_detectada=False,
               oscuro=True),
        evento(t(7), "luz", oscuro=False),
        evento(t(7, 30), "posicion", posicion="expuesto", origen="nube", agua_detectada=False, oscuro=False),
        evento(t(8), "carga", tipo_carga="media", estado_carga="secando", progreso=0, id_carga=1),
        evento(t(11), "agua", agua_detectada=True),
        evento(t(11), "posicion", posicion="resguardado", origen="edge", agua_detectada=True, oscuro=False),
        evento(t(11, 45), "agua", agua_detectada=False),
        evento(t(12, 20), "posicion", posicion="expuesto", origen="nube", agua_detectada=False, oscuro=False),
        evento(t(12, 50), "carga", tipo_carga="media", estado_carga="seca", progreso=100, id_carga=1),
        evento(t(12, 50) + timedelta(seconds=20), "posicion", posicion="resguardado", origen="edge",
               agua_detectada=False, oscuro=False),
        evento(t(19), "luz", oscuro=True),
        {"thingName": THING, "sk": f"alerta#{iso(t(15))}#exceso_movimientos", "tipo": "alerta",
         "alerta": "exceso_movimientos", "movimientos": 7, "minutos_antes": 30, "minutos_despues": 60},
    ]
    return items


class ReportesTests(unittest.TestCase):
    def setUp(self):
        self.aws = FakeAws()
        self.m = self.aws.cargar(RUTA, {"DDB_HISTORY_TABLE": HIST, "DDB_DEVICES_TABLE": DISP,
                                        "REPORTES_TOKEN": TOKEN, "ZONA_HORARIA_MIN": "-240"})
        self.aws.table(DISP).scan_items = [
            {"thingName": THING, "codigoVinculacion": "111111", "fechaAlta": "2026-11-14T00:00:00Z"},
            {"thingName": "tendedero-dos", "codigoVinculacion": "222222"}]
        self.aws.table(HIST).query_items = dia_simulado()
        self.aws.shadows[THING] = {"desired": {}, "reported": {
            "posicion": "resguardado", "modo": "automatico", "minutos_reexponer": 30, "nivel_luz": 70,
            "oscuro": False, "agua_detectada": False,
            "calibracion": {"umbral_seco": 200, "umbral_agua": 600, "estado": "aplicada"},
            "carga": {"tipo": "media", "id": 1, "estado": "seca", "progreso": 100}}}

    def pedir(self, token=TOKEN, metodo="GET", **parametros):
        evento = {"headers": {"X-Token": token} if token is not None else {},
                  "queryStringParameters": parametros, "requestContext": {"http": {"method": metodo}}}
        r = self.m["lambda_handler"](evento, None)
        return r["statusCode"], json.loads(r["body"])

    def dia(self):
        codigo, cuerpo = self.pedir(thing=THING, desde="2026-12-01", hasta="2026-12-01")
        self.assertEqual(codigo, 200, cuerpo)
        return cuerpo

    # ------------------------------------------------------------ acceso

    def test_token_obligatorio(self):
        self.assertEqual(self.pedir(token=None)[0], 401)
        self.assertEqual(self.pedir(token="otro")[0], 401)

    def test_sin_token_configurado_no_responde_datos(self):
        aws = FakeAws()
        m = aws.cargar(RUTA, {"DDB_HISTORY_TABLE": HIST, "DDB_DEVICES_TABLE": DISP, "REPORTES_TOKEN": ""})
        r = m["lambda_handler"]({"headers": {"x-token": ""}, "queryStringParameters": {}}, None)
        self.assertEqual(r["statusCode"], 503)

    def test_solo_lectura(self):
        self.assertEqual(self.pedir(metodo="POST")[0], 405)
        self.dia()
        self.assertEqual(self.aws.table(HIST).items, [], "no escribe en el historico")
        self.aws.data.update_thing_shadow.assert_not_called()

    def test_lista_de_tendederos(self):
        codigo, cuerpo = self.pedir(reporte="tendederos")
        self.assertEqual(codigo, 200)
        self.assertEqual([d["thingName"] for d in cuerpo["tendederos"]], ["tendedero-dos", THING])

    def test_filtros_invalidos(self):
        self.assertEqual(self.pedir(thing="no-existe")[0], 404)
        self.assertEqual(self.pedir(thing=THING, desde="2026-12-05", hasta="2026-12-01")[0], 400)
        self.assertEqual(self.pedir(thing=THING, desde="2026-10-01", hasta="2026-12-01")[0], 400)
        self.assertEqual(self.pedir(thing=THING, desde="ayer")[0], 400)

    def test_filtra_por_fecha(self):
        codigo, cuerpo = self.pedir(thing=THING, desde="2026-12-02", hasta="2026-12-02")
        self.assertEqual(codigo, 200)
        self.assertEqual(cuerpo["datos"]["lecturas"], 0)
        self.assertEqual(self.dia()["datos"]["lecturas"], 14 * 60)

    # ------------------------------------------------------------ A. secado

    def test_secado(self):
        a = self.dia()["secado"]
        dia, = a["dias"]
        # Afuera 07:30-11:00 y 12:20-12:50 = 4 h; luz 07:00-19:00 = 12 h.
        self.assertAlmostEqual(dia["horasAfuera"], 4.0, places=1)
        self.assertAlmostEqual(dia["horasLuz"], 12.0, places=2)
        carga, = a["cargas"]
        self.assertEqual((carga["tipo"], carga["minutos"], carga["guardadaPorR6"], carga["conLluvia"]),
                         ("media", 290, True, True))
        # Sol evitado: 12:50 -> 19:00.
        self.assertEqual(a["solEvitadoMin"], 370)
        self.assertEqual(a["cargaActual"]["estado"], "seca")
        self.assertIn("ya está seca", a["recomendacion"])
        self.assertIn("4 h 50 min en promedio (1 carga)", a["recomendacion"])
        self.assertIn("6 h 10 min de sol innecesario", a["recomendacion"])
        motivos = {tramo["desde"]: tramo["motivo"] for tramo in a["linea"]}
        self.assertEqual(motivos["11:00"], "lluvia (R1)")
        self.assertEqual(motivos["12:50"], "ropa seca (R6)")
        self.assertEqual(motivos["00:00"], "noche (R5)", "el estado inicial sale del evento previo")
        lluvia, = a["lluvias"]
        self.assertEqual((lluvia["desde"], lluvia["hasta"]), ("11:00", "11:45"))

    def test_sin_lecturas_no_cuenta_horas_de_luz(self):
        # El ultimo evento previo dice "claro", pero el dia 2 no tiene ninguna lectura.
        self.aws.table(HIST).query_items = [evento(t(7), "luz", oscuro=False)]
        codigo, cuerpo = self.pedir(thing=THING, desde="2026-12-02", hasta="2026-12-02")
        self.assertEqual(codigo, 200, cuerpo)
        dia, = cuerpo["secado"]["dias"]
        self.assertFalse(dia["horasLuz"], "sin lecturas no se sabe si hubo luz")

    def test_horas_de_luz_solo_con_lecturas(self):
        items = [evento(t(7), "luz", oscuro=False)]
        items += [lectura(t(8) + timedelta(minutes=i), nivel_luz=80, oscuro=False) for i in range(120)]
        self.aws.table(HIST).query_items = items
        codigo, cuerpo = self.pedir(thing=THING, desde="2026-12-01", hasta="2026-12-01")
        dia, = cuerpo["secado"]["dias"]
        # Solo 08:00-09:59 tiene lecturas: unas 2 h, no las 17 h desde el evento.
        self.assertAlmostEqual(dia["horasLuz"], 2.0, places=1)

    def test_progreso_fuera_de_rango_se_acota(self):
        reported = {"posicion": "expuesto", "agua_detectada": False, "oscuro": False, "nivel_luz": 100,
                    "carga": {"tipo": "ligera", "id": 1001, "estado": "seca", "progreso": 150}}
        self.assertEqual(self.m["carga_actual"](reported, [], t(10))["progreso"], 100)
        reported["carga"]["progreso"] = -5
        self.assertEqual(self.m["carga_actual"](reported, [], t(10))["progreso"], 0)

    def test_carga_en_curso_estima_la_hora(self):
        ahora = t(10)
        reported = {"posicion": "expuesto", "agua_detectada": False, "oscuro": False, "nivel_luz": 100,
                    "carga": {"tipo": "pesada", "id": 9, "estado": "secando", "progreso": 50}}
        actual = self.m["carga_actual"](reported, [], ahora)
        self.assertEqual((actual["minutosRestantes"], actual["horaEstimada"]), (150, "12:30"))
        reported["nivel_luz"] = 0  # A la sombra seca al 30 %.
        self.assertEqual(self.m["carga_actual"](reported, [], ahora)["minutosRestantes"], 500)
        reported["posicion"] = "resguardado"
        actual = self.m["carga_actual"](reported, [], ahora)
        self.assertFalse(actual["avanza"])
        self.assertIn("bajo el techo", self.m["recomendacion_secado"](actual, {}, 0))
        self.assertIn("tendí toallas", self.m["recomendacion_secado"](None, {}, 0))

    def test_estimacion_salta_la_noche(self):
        # Sin lecturas: horario de respaldo 06:30-18:45 con la luz de ahora.
        reported = {"posicion": "expuesto", "agua_detectada": False, "oscuro": False, "nivel_luz": 100,
                    "carga": {"tipo": "pesada", "id": 9, "estado": "secando", "progreso": 20}}
        actual = self.m["carga_actual"](reported, [], t(16))
        # Faltan 240 min de sol pleno; hoy quedan 165 (16:00-18:45) -> 75 min manana desde las 06:30.
        self.assertEqual((actual["diaEstimado"], actual["horaEstimada"]), ("mañana", "07:45"))
        self.assertTrue(actual["estimacionAproximada"])
        frase = self.m["frase_carga"](actual)
        self.assertIn("hoy ya no alcanza", frase)
        self.assertIn("mañana cerca de las 07:45", frase)
        self.assertIn("4 h de sol pleno", frase)

    def test_de_noche_estima_desde_la_manana(self):
        reported = {"posicion": "resguardado", "agua_detectada": False, "oscuro": True, "nivel_luz": 2,
                    "carga": {"tipo": "ligera", "id": 9, "estado": "secando", "progreso": 50}}
        actual = self.m["carga_actual"](reported, [], t(22))
        self.assertFalse(actual["avanza"])
        self.assertEqual(actual["motivo"], "es de noche")
        # 45 min de sol pleno con la luz de respaldo (70 %, tasa 0,79) = 57 min desde las 06:30.
        self.assertEqual((actual["diaEstimado"], actual["horaEstimada"]), ("mañana", "07:26"))
        self.assertIn("no avanza porque es de noche", self.m["frase_carga"](actual))
        # Con lluvia no se sabe cuando vuelve a salir: sin hora.
        reported.update(agua_detectada=True, oscuro=False, posicion="resguardado")
        self.assertIsNone(self.m["carga_actual"](reported, [], t(12))["horaEstimada"])

    def test_estimacion_con_la_luz_tipica(self):
        # Perfil del dia simulado: a la tarde la luz baja, asi que tarda mas que con la luz de ahora.
        perfil = self.m["perfil_luz"](dia_simulado())
        reported = {"posicion": "expuesto", "agua_detectada": False, "oscuro": False, "nivel_luz": 90,
                    "carga": {"tipo": "media", "id": 9, "estado": "secando", "progreso": 50}}
        actual = self.m["carga_actual"](reported, [], t(13), perfil)
        self.assertEqual(actual["diaEstimado"], "hoy")
        self.assertGreater(actual["horaEstimada"], "14:40", "90 min a la luz de ahora darian 14:40")
        self.assertLess(actual["horaEstimada"], "19:00")
        # Las horas sin lecturas (antes de las 6) se completan con el horario de respaldo.
        self.assertTrue(actual["estimacionAproximada"])

    def test_reporte_usa_7_dias_de_luz_aunque_el_filtro_sea_otro(self):
        consultas = self.aws.table(HIST).queries
        self.dia()
        lecturas = [q for q in consultas if "lectura#" in str(q["KeyConditionExpression"].partes[1].valores)]
        self.assertEqual(len(lecturas), 2, "el periodo pedido y los ultimos 7 dias para la luz tipica")

    # ------------------------------------------------------------ B. mejor momento

    def test_mejor_momento(self):
        b = self.dia()["momento"]
        self.assertEqual(b["lluviaPorHora"][11], 1)
        self.assertEqual(sum(b["lluviaPorHora"]), 1)
        self.assertIsNone(b["luzPorHora"][3], "sin lecturas a las 3")
        self.assertAlmostEqual(b["luzPorHora"][13], 84, delta=1)
        franja = b["mejorFranja"]
        self.assertEqual(franja["diasLluvia"], 0)
        self.assertFalse(franja["desde"] <= 11 < franja["hasta"], "la franja evita la hora de lluvia")
        # Pesada: 300 min de sol pleno antes de las 19:00.
        self.assertEqual(b["horaLimite"]["ligera"], "16:00")
        self.assertIsNotNone(b["horaLimite"]["pesada"])
        self.assertLess(b["horaLimite"]["pesada"], b["horaLimite"]["ligera"])
        self.assertIn("antes de las " + b["horaLimite"]["pesada"], b["recomendacion"])
        self.assertIn("1 día de lecturas", b["recomendacion"])

    def test_hora_limite_con_poca_luz(self):
        luz = [None] * 7 + [10] * 6 + [None] * 11
        de_dia = [v is not None for v in luz]
        self.assertIsNone(self.m["hora_limite"](300, luz, de_dia), "6 h a la sombra no secan ropa pesada")
        self.assertEqual(self.m["hora_limite"](90, luz, de_dia), "08:00")

    # ------------------------------------------------------------ C. proteccion

    def test_proteccion(self):
        c = self.dia()["proteccion"]
        self.assertEqual(c["protecciones"], {"R1": 1, "R5": 0, "R6": 1})
        self.assertEqual(c["porOrigen"], {"edge": 2, "nube": 2, "voz": 0})
        self.assertEqual((c["reexposiciones"], c["reexposicionesConLluvia"]), (2, 0))
        self.assertIsNone(c["esperaSugerida"])
        ajuste, = c["ajustes"]
        self.assertEqual((ajuste["antes"], ajuste["despues"]), (30, 60))
        self.assertIn("1 por lluvia, 0 al anochecer y 1 al secarse", c["recomendacion"])

    def test_sugiere_subir_la_espera(self):
        eventos = []
        for h in (9, 12, 15):
            eventos += [evento(t(h), "posicion", posicion="expuesto", origen="nube"),
                        evento(t(h, 10), "agua", agua_detectada=True)]
        c = self.m["reporte_proteccion"](self.m["con_fecha"](eventos), [], {"minutos_reexponer": 30})
        self.assertEqual((c["reexposicionesConLluvia"], c["esperaSugerida"]), (3, 60))
        self.assertIn("espera 60 minutos para volver a exponer", c["recomendacion"])

    # ------------------------------------------------------------ D. equipo

    def test_equipo(self):
        d = self.dia()["equipo"]
        # Lecturas de 06:00 a 19:59: sin conexion de 00:00 a 06:00 y de 19:59 a 24:00.
        self.assertEqual(d["cantidadDesconexiones"], 2)
        self.assertAlmostEqual(d["conectadoPct"], 100 * 14 / 24, delta=0.2)
        self.assertEqual(d["movimientosPorDia"], [{"fecha": "2026-12-01", "movimientos": 4}])
        self.assertEqual(d["enUsoDesde"], "2026-11-13", "fechaAlta en hora local")
        self.assertIn("conectado el 58", d["recomendacion"])

    # ------------------------------------------------------------ salud de los sensores

    def salud(self, lecturas, eventos=(), calibracion=None):
        cal = calibracion or {"umbral_seco": 200, "umbral_agua": 600, "estado": "aplicada"}
        return self.m["salud_sensores"](lecturas, self.m["con_fecha"](list(eventos)), cal, t(23, dia=5))

    def serie(self, dias=1, seco=60, deriva=0, luz=True, agua=0):
        items = []
        for d in range(dias):
            for minuto in range(0, 24 * 60, 10):
                m = t(0, dia=1 + d) + timedelta(minutes=minuto)
                h = minuto / 60
                items.append(lectura(m, lectura_adc=seco + deriva * d, agua_detectada=False,
                                     nivel_luz=(90 if 7 <= h < 19 else 2) if luz else 40, oscuro=not 7 <= h < 19))
        for i in range(agua):
            items.append(lectura(t(12, i, dia=1), lectura_adc=1800, agua_detectada=True, nivel_luz=50))
        return items

    def estados(self, salud, sensor):
        return {c["id"]: c["estado"] for c in salud[sensor]["chequeos"]}

    def test_sensores_sanos(self):
        s = self.salud(self.serie(dias=2, agua=6))
        self.assertEqual(s["agua"]["estado"], "bien")
        self.assertEqual(s["luz"]["estado"], "bien")

    def test_pocos_datos_no_dan_veredicto(self):
        s = self.salud(self.serie()[:10])
        self.assertEqual(s["agua"]["estado"], "insuficiente")
        self.assertEqual(s["luz"]["estado"], "insuficiente")

    def test_seco_cerca_del_umbral(self):
        self.assertEqual(self.estados(self.salud(self.serie(seco=420)), "agua")["margen_seco"], "revisar")
        s = self.salud(self.serie(seco=520))
        self.assertEqual(self.estados(s, "agua")["margen_seco"], "recalibrar")
        self.assertIn("calibra el sensor seco", s["agua"]["chequeos"][0]["accion"])

    def test_deriva_en_seco(self):
        s = self.salud(self.serie(dias=4, seco=40, deriva=80))
        self.assertEqual(self.estados(s, "agua")["tendencia_seco"], "revisar")

    def test_agua_apenas_sobre_el_umbral(self):
        lecturas = self.serie() + [lectura(t(12, i, dia=2), lectura_adc=650, agua_detectada=True)
                                   for i in range(6)]
        self.assertEqual(self.estados(self.salud(lecturas), "agua")["margen_agua"], "recalibrar")

    def test_vaiven_y_agua_sin_fin(self):
        vaiven = [evento(t(10, m, dia=2), "agua", agua_detectada=m % 2 == 0) for m in (0, 5, 10, 15)]
        s = self.salud(self.serie(), vaiven)
        self.assertEqual(self.estados(s, "agua")["vaiven"], "revisar")
        sin_fin = [evento(t(8, dia=5) - timedelta(hours=20), "agua", agua_detectada=True)]
        self.assertEqual(self.estados(self.salud(self.serie(), sin_fin), "agua")["agua_sin_fin"], "revisar")

    def test_calibracion_de_fabrica(self):
        s = self.salud(self.serie(), calibracion={"umbral_seco": 200, "umbral_agua": 600, "estado": "fabrica"})
        self.assertEqual(self.estados(s, "agua")["calibracion"], "recalibrar")

    def test_ldr_sin_ciclo_de_dia_y_noche(self):
        s = self.salud(self.serie(luz=False))
        self.assertEqual(self.estados(s, "luz")["ldr"], "revisar")
        self.assertIn("LDR", self.m["recomendacion_equipo"](s, 100, 0, 2))


if __name__ == "__main__":
    unittest.main()
