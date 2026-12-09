"""Construye el paquete de despliegue de la Lambda de Alexa.

El ZIP no se versiona: se genera a partir del código fuente y de las versiones
fijadas en lambda/requirements.txt (todas, también las indirectas; por eso se
instala con --no-deps). Los paquetes se descargan para la plataforma de la
Lambda (Linux x86_64, Python 3.11), no para la PC que genera el paquete.

    python tools/empaquetar_lambda.py

Deja el paquete en lambda/build/lambda_deployment.zip e imprime su SHA-256 en
base64, el mismo valor que muestra la consola de Lambda como CodeSha256. Las
pruebas locales usan ese paquete para importar el ASK SDK.
"""

import argparse
import base64
import hashlib
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
FUENTE = RAIZ / "lambda" / "lambda_function.py"
REQUISITOS = RAIZ / "lambda" / "requirements.txt"
SALIDA = RAIZ / "lambda" / "build" / "lambda_deployment.zip"
# Fecha fija para que dos construcciones con las mismas versiones den el mismo ZIP.
FECHA_FIJA = (2026, 1, 1, 0, 0, 0)
# Plataforma de la Lambda (runtime python3.11, x86_64). pip descarga los paquetes para
# ella aunque el script corra en Windows, macOS u otra versión de Python.
PLATAFORMA_LAMBDA = ["--platform", "manylinux2014_x86_64", "--implementation", "cp",
                     "--python-version", "3.11", "--only-binary=:all:"]


def instalar_dependencias(destino):
    """Instala las dependencias fijadas en una carpeta, sin tocar el Python del sistema."""
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
         "--no-compile", "--no-deps", *PLATAFORMA_LAMBDA,
         "--target", str(destino), "-r", str(REQUISITOS)],
        check=True,
    )


def escribir_zip(carpeta, salida):
    """Comprime la carpeta en orden alfabético y con fechas fijas."""
    salida.parent.mkdir(parents=True, exist_ok=True)
    # bin/ trae los lanzadores de consola que crea pip (en Windows, .exe que cambian en
    # cada instalación): la Lambda no los usa y harían que el SHA-256 cambie siempre.
    archivos = sorted(p for p in carpeta.rglob("*") if p.is_file() and "__pycache__" not in p.parts
                      and p.relative_to(carpeta).parts[0] != "bin")
    with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as paquete:
        for ruta in archivos:
            info = zipfile.ZipInfo(ruta.relative_to(carpeta).as_posix(), FECHA_FIJA)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            datos = ruta.read_bytes()
            if ruta.name == "RECORD":
                # Quita del inventario de pip las líneas de los lanzadores excluidos.
                datos = b"".join(l for l in datos.splitlines(keepends=True)
                                 if not l.startswith(b"../../bin/"))
            paquete.writestr(info, datos)


def sha256_base64(ruta):
    return base64.b64encode(hashlib.sha256(ruta.read_bytes()).digest()).decode()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--salida", type=Path, default=SALIDA, help="ruta del ZIP (por defecto %(default)s)")
    a = ap.parse_args(argv)

    with tempfile.TemporaryDirectory() as tmp:
        carpeta = Path(tmp) / "paquete"
        instalar_dependencias(carpeta)
        shutil.copy2(FUENTE, carpeta / FUENTE.name)
        escribir_zip(carpeta, a.salida)

    print(f"Paquete: {a.salida}")
    print(f"CodeSha256: {sha256_base64(a.salida)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
