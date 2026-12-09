"""Checks that run offline with the standard library; NOT AWS/ESP32 tests."""

import ast
import json
import subprocess
import zipfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def _versionado(ruta):
    """True si git sigue el archivo (sin git, se supone que no)."""
    try:
        r = subprocess.run(["git", "ls-files", "--error-unmatch", ruta], cwd=ROOT,
                           capture_output=True)
    except OSError:
        return False
    return r.returncode == 0


class StaticContract(unittest.TestCase):
    def test_lambda_python_syntax(self):
        source = (ROOT / "lambda" / "lambda_function.py").read_text(encoding="utf-8")
        ast.parse(source)

    def test_intents_exist(self):
        model = json.loads((ROOT / "alexa" / "interaction-model-es-MX.json").read_text(encoding="utf-8"))
        intents = {i["name"] for i in model["interactionModel"]["languageModel"]["intents"]}
        required = {
            "VincularThingIntent", "ListarTendederosIntent", "DesvincularThingIntent",
            "ConsultarAguaIntent", "ExponerTendederoIntent", "ResguardarTendederoIntent",
            "ConsultarPosicionIntent", "CalibrarSensorIntent", "ConsultarCalibracionIntent",
            "TenderRopaIntent", "ConsultarSecadoIntent",
        }
        self.assertTrue(required <= intents)
        # Cada intent propio del modelo tiene su handler en la Lambda.
        source = (ROOT / "lambda" / "lambda_function.py").read_text(encoding="utf-8")
        for name in intents:
            if not name.startswith("AMAZON."):
                self.assertIn('"{}"'.format(name), source, name)

    def test_tipos_de_ropa_coinciden_con_la_lambda(self):
        model = json.loads((ROOT / "alexa" / "interaction-model-es-MX.json").read_text(encoding="utf-8"))
        tipos = {t["name"]: t for t in model["interactionModel"]["languageModel"]["types"]}
        ids = {v["id"] for v in tipos["TipoRopa"]["values"]}
        self.assertEqual(ids, {"ligera", "media", "pesada"})
        intents = {i["name"]: i for i in model["interactionModel"]["languageModel"]["intents"]}
        slots = {s["name"]: s["type"] for s in intents["TenderRopaIntent"]["slots"]}
        self.assertEqual(slots, {"tipo": "TipoRopa", "nombre": "NombreTendedero"})
        self.assertFalse(any("led" in name.casefold() for name in intents))

    def test_aws_policies_parse(self):
        for name in ("lambda-iam-policy.template.json", "iot-certificate-policy.template.json"):
            data = json.loads((ROOT / "aws" / name).read_text(encoding="utf-8"))
            self.assertEqual(data["Version"], "2012-10-17")

    def test_iot_policy_serves_any_thing(self):
        # Una sola politica para todos los tendederos: sin nombres de Things fijos.
        policy = (ROOT / "aws" / "iot-certificate-policy.template.json").read_text(encoding="utf-8")
        self.assertIn("${iot:Connection.Thing.ThingName}", policy)
        self.assertNotIn("tendedero-inteligente", policy)

    def test_binding_uses_numeric_code_without_thing_names(self):
        model = json.loads((ROOT / "alexa" / "interaction-model-es-MX.json").read_text(encoding="utf-8"))
        intents = {i["name"]: i for i in model["interactionModel"]["languageModel"]["intents"]}
        slots = {s["name"]: s["type"] for s in intents["VincularThingIntent"]["slots"]}
        self.assertEqual(slots, {"codigo": "AMAZON.NUMBER", "nombre": "NombreTendedero"})
        self.assertNotIn("CambiarThingIntent", intents)
        source = (ROOT / "lambda" / "lambda_function.py").read_text(encoding="utf-8")
        self.assertNotIn("THING_ALIASES_JSON", source)
        self.assertNotIn("tendedero-inteligente", source)
        self.assertNotIn("tendedero-prueba2", source)
        table = json.loads((ROOT / "aws" / "dynamodb-dispositivos.template.json").read_text(encoding="utf-8"))
        self.assertEqual(table["KeySchema"], [{"AttributeName": "thingName", "KeyType": "HASH"}])
        self.assertEqual(table["GlobalSecondaryIndexes"][0]["IndexName"], "codigoVinculacion-index")

    def test_shadow_attributes_are_spanish_and_shared(self):
        shadow = (ROOT / "firmware" / "src" / "ClienteShadow.cpp").read_text(encoding="utf-8")
        source = (ROOT / "lambda" / "lambda_function.py").read_text(encoding="utf-8")
        for text in (shadow, source):
            self.assertNotIn("sensor_raw", text)
            self.assertNotIn("cubierta", text.casefold())
            for key in ("posicion", "expuesto", "resguardado", "calibracion_solicitada", "condicion"):
                self.assertIn(key, text)
        for key in ("lectura_adc", "agua_detectada", "umbral_seco", "umbral_agua"):
            self.assertIn(key, shadow)

    def test_calibration_is_stored_on_device_not_compiled(self):
        calibracion = (ROOT / "firmware" / "include" / "CalibracionSensor.h").read_text(encoding="utf-8")
        principal = (ROOT / "firmware" / "src" / "Tendedero.cpp").read_text(encoding="utf-8")
        self.assertIn("#include <Preferences.h>", calibracion)
        self.assertIn("calibracion.umbralSeco()", principal)
        self.assertNotIn("UMBRAL_SECO", principal)

    def test_bindings_table_allows_several_tendederos_per_user(self):
        # P4: clave userId + thingName en la plantilla JSON y en CloudFormation.
        table = json.loads((ROOT / "aws" / "dynamodb-table.template.json").read_text(encoding="utf-8"))
        self.assertEqual(table["KeySchema"], [{"AttributeName": "userId", "KeyType": "HASH"},
                                              {"AttributeName": "thingName", "KeyType": "RANGE"}])
        base = (ROOT / "aws" / "cloudformation" / "tendedero-base.yaml").read_text(encoding="utf-8")
        self.assertIn("{AttributeName: thingName, KeyType: RANGE}", base)
        policy = (ROOT / "aws" / "lambda-iam-policy.template.json").read_text(encoding="utf-8")
        self.assertNotIn("dynamodb:GetItem", policy)
        self.assertIn("dynamodb:Query", policy)
        self.assertIn("dynamodb:Query", base)
        # Sin tendedero "activo" no hay nada que actualizar: solo crear, leer y borrar.
        self.assertNotIn("dynamodb:UpdateItem", policy)

    def test_every_device_intent_can_name_the_tendedero(self):
        # Con varios tendederos, la Lambda pregunta cual (ElicitSlot): el slot debe existir.
        model = json.loads((ROOT / "alexa" / "interaction-model-es-MX.json").read_text(encoding="utf-8"))
        intents = {i["name"]: i for i in model["interactionModel"]["languageModel"]["intents"]}
        sin_nombre = {"ListarTendederosIntent", "VincularThingIntent"}
        for name, intent in intents.items():
            if name.startswith("AMAZON.") or name in sin_nombre:
                continue
            with self.subTest(intent=name):
                self.assertIn("nombre", {s["name"] for s in intent.get("slots", [])})
        self.assertNotIn("SeleccionarTendederoIntent", intents)

    def test_change_rule_lets_the_lambda_compare(self):
        # Comparar en el SQL pierde el primer valor de un campo (anterior indefinido) y,
        # si falta un campo en los dos documentos, la condicion queda indefinida.
        regla = json.loads((ROOT / "aws" / "reglas" / "tendedero_cambios.json").read_text(encoding="utf-8"))
        self.assertTrue(regla["sql"].endswith("WHERE NOT isUndefined(current.state.reported)"), regla["sql"])
        plantilla = (ROOT / "aws" / "cloudformation" / "tendedero-p4.yaml").read_text(encoding="utf-8")
        self.assertIn("WHERE NOT isUndefined(current.state.reported)", plantilla)

    def test_deployment_zip_matches_source(self):
        # El paquete no se versiona: se genera con tools/empaquetar_lambda.py.
        paquete = ROOT / "lambda" / "build" / "lambda_deployment.zip"
        if not paquete.exists():
            self.skipTest("sin paquete: corran python tools/empaquetar_lambda.py")
        # splitlines() ignora la diferencia entre finales de linea CRLF y LF.
        source = (ROOT / "lambda" / "lambda_function.py").read_bytes().splitlines()
        with zipfile.ZipFile(paquete) as package:
            packaged = package.read("lambda_function.py").splitlines()
        self.assertEqual(source, packaged)

    def test_zip_de_despliegue_no_se_versiona(self):
        ignorados = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("*.zip", ignorados)
        self.assertFalse((ROOT / "lambda" / "lambda_deployment_p3.zip").exists()
                         and _versionado("lambda/lambda_deployment_p3.zip"))
        self.assertNotIn("!lambda/lambda_deployment_p3.zip", ignorados)

    def test_paquete_reproducible_para_la_lambda(self):
        # Todas las dependencias fijadas con == y descargadas para Linux/Python 3.11,
        # para que el ZIP no dependa del día ni de la PC en que se genera.
        lineas = [l.strip() for l in (ROOT / "lambda" / "requirements.txt").read_text(encoding="utf-8").splitlines()
                  if l.strip() and not l.lstrip().startswith("#")]
        self.assertTrue(all("==" in l for l in lineas), lineas)
        nombres = {l.split("==")[0].lower().replace("_", "-") for l in lineas}
        for indirecta in ("ask-sdk-runtime", "python-dateutil", "requests", "urllib3", "certifi"):
            self.assertIn(indirecta, nombres)
        script = (ROOT / "tools" / "empaquetar_lambda.py").read_text(encoding="utf-8")
        for opcion in ('"--no-deps"', '"manylinux2014_x86_64"', '"3.11"', '"--only-binary=:all:"'):
            self.assertIn(opcion, script)

    def test_binding_ops_present(self):
        source = (ROOT / "lambda" / "lambda_function.py").read_text(encoding="utf-8")
        for key in ("describe_thing", "put_item", "delete_item", "query", "get_thing_shadow", "update_thing_shadow"):
            self.assertIn(key, source)

    def test_sensor_is_analog(self):
        source = (ROOT / "firmware" / "src" / "SensorTest.cpp").read_text(encoding="utf-8")
        sensor = (ROOT / "firmware" / "include" / "SensorAgua.h").read_text(encoding="utf-8")
        config = (ROOT / "firmware" / "include" / "config.h").read_text(encoding="utf-8")
        self.assertIn("analogRead(PIN_AGUA_ANALOGICO)", sensor)
        self.assertIn('#include "SensorAgua.h"', source)
        # P4: el LED de luz automatica esta permitido, pero no como unico
        # actuador (consigna §2): el servo sigue siendo el actuador principal.
        self.assertIn("PIN_SERVO_PWM", config)
        if "PIN_LED" in config:
            self.assertIn("PIN_LDR_ANALOGICO", config)
            self.assertNotIn("ledcAttachPin(PIN_LED", (ROOT / "firmware" / "include" / "LuzLed.h").read_text(encoding="utf-8"))

    def test_production_is_default_and_diagnostics_are_isolated(self):
        config = (ROOT / "firmware" / "platformio.ini").read_text(encoding="utf-8")
        self.assertIn("default_envs = tendedero_shadow", config)
        self.assertIn("[env:sensor_test]\nbuild_src_filter = +<SensorTest.cpp>", config)
        self.assertIn("build_src_filter = +<Tendedero.cpp> +<ClienteShadow.cpp>", config)
        source = (ROOT / "firmware" / "src" / "SensorTest.cpp").read_text(encoding="utf-8")
        self.assertIn("sensor.leerRaw()", source)
        self.assertNotIn("ClienteShadow", source)

    def test_shadow_send_and_subscription_failures_are_logged(self):
        shadow = (ROOT / "firmware" / "src" / "ClienteShadow.cpp").read_text(encoding="utf-8")
        self.assertIn("esp_mqtt_client_subscribe(cliente_, tema->c_str(), 1) < 0", shadow)
        self.assertIn("esp_mqtt_client_enqueue(cliente_, update_.c_str(), payload, 0, 0, 0, true) < 0", shadow)
        self.assertIn("suscribir();", shadow)

    def test_servo_diagnostic_guards_calibration(self):
        config = (ROOT / "firmware" / "platformio.ini").read_text(encoding="utf-8")
        source = (ROOT / "firmware" / "src" / "ServoTest.cpp").read_text(encoding="utf-8")
        self.assertIn("[env:servo_test]", config)
        self.assertIn("parametrosValidos()", source)
        self.assertIn("if (!parametrosValidos())", source)
        self.assertIn("servo.solicitar(Posicion::Expuesto", source)
        self.assertIn("servo.solicitar(Posicion::Resguardado", source)
        self.assertNotIn("WiFi.begin", source)

    def test_sensor_shadow_diagnostic_never_controls_servo(self):
        config = (ROOT / "firmware" / "platformio.ini").read_text(encoding="utf-8")
        source = (ROOT / "firmware" / "src" / "SensorShadowTest.cpp").read_text(encoding="utf-8")
        shadow = (ROOT / "firmware" / "src" / "ClienteShadow.cpp").read_text(encoding="utf-8")
        self.assertIn("[env:sensor_shadow_test]", config)
        self.assertIn("+<SensorShadowTest.cpp> +<ClienteShadow.cpp>", config)
        self.assertIn("shadow.atender(ahora, static_cast<ServoTendedero*>(nullptr))", source)
        self.assertIn("shadow.reportarSensor(ahora, raw)", source)
        self.assertIn('\\\"lectura_adc\\\":%d', shadow)
        self.assertNotIn("servo.solicitar", source)


if __name__ == "__main__":
    unittest.main()

