"""Ubica el ASK SDK para las pruebas de la Lambda de Alexa.

El paquete de despliegue ya no se versiona. Las pruebas usan, en este orden:
1. el ASK SDK instalado en el Python que corre las pruebas
   (pip install -r lambda/requirements.txt), o
2. el paquete que genera tools/empaquetar_lambda.py en lambda/build/.

Si no hay ninguno, las pruebas que lo necesitan se omiten con un mensaje que dice
cómo obtenerlo.
"""

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAQUETE = ROOT / "lambda" / "build" / "lambda_deployment.zip"
COMO_OBTENERLO = ("falta el ASK SDK: corran `python tools/empaquetar_lambda.py` "
                  "o `pip install -r lambda/requirements.txt`")


def ruta_sdk():
    """Ruta que hay que agregar a sys.path, o None si el SDK ya está instalado."""
    if importlib.util.find_spec("ask_sdk_core") is not None:
        return None
    if PAQUETE.exists():
        return str(PAQUETE)
    raise unittest.SkipTest(COMO_OBTENERLO)


def preparar_sdk():
    """Agrega el SDK a sys.path (si hace falta) y devuelve la ruta agregada o None."""
    ruta = ruta_sdk()
    if ruta and ruta not in sys.path:
        sys.path.append(ruta)
    return ruta
