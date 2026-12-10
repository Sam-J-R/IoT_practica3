"""Corre y registra las pruebas del proyecto final, por fases.

Cada fase deja sus archivos en resultados_pf/ con el nombre que espera la planilla
correspondiente (resultados_pf/planillas/). Nada se guarda a mano.

Uso:
  py tools\\pruebas_pf.py --fase locales
  py tools\\pruebas_pf.py --fase desatendidas --puerto COM3 --thing tendedero-inteligente
  py tools\\pruebas_pf.py --fase larga --puerto COM3 --minutos 130
  py tools\\pruebas_pf.py --fase analisis --thing tendedero-inteligente

Fases:
  locales       Toda la suite automatica, partida por area. Sin hardware ni AWS.
                Deja 6 archivos en resultados_pf/pruebas-locales/. (P.A del indice)
  desatendidas  R1, R5 y R3 con --ciclos repeticiones cada una, en una sola corrida.
                Son casi toda espera: se deja andando y se vuelve despues. (P03, P04, P05)
  larga         Graba el monitor serie durante N minutos para la ventana de integridad
                y de estabilidad. (P09 y P10, se solapan)
  analisis      Cruza el log de la fase larga con DynamoDB y estima el costo. (P09, P13)

Lo que NO se puede automatizar, y por que:
  P01 portal       hay que apretar el boton y apagar el router
  P02 reportes     hay que mirar la pagina en el navegador
  P06 R2           hay que mojar y secar el sensor en cada repeticion
  P07 R4           hay que dar siete ordenes
  P08 sensor       hay que mojar y secar 100 veces
  P11 red          hay que configurar el portal a mano
  P12 actualidad   hay que recargar la pagina y cronometrar
Sus pasos estan en resultados_pf/planillas/.
"""

import argparse
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SALIDA = RAIZ / "resultados_pf"

# (archivo, titulo, que verifica, modulos de unittest)
GRUPOS = [
    ("01-firmware-host.txt", "Logica del firmware en la PC",
     "Calibracion, ClienteShadow, LogicaEdge (R1/R5) y LogicaRed (portal), compilados "
     "con g++ y ejecutados sin ESP32",
     ["tests.test_firmware_host"]),
    ("02-lambdas.txt", "Lambdas con AWS simulado",
     "Almacenamiento con seq/arranque, logica R4, supervisor R2/R3 y la Lambda de reportes",
     ["tests.p4.test_almacenamiento", "tests.p4.test_logica", "tests.p4.test_supervisor",
      "tests.p4.test_lambdas_extra", "tests.p4.test_reportes"]),
    ("03-alexa-shadow.txt", "Skill de Alexa y Device Shadow",
     "Intents, vinculacion y el ciclo desired/reported/delta",
     ["tests.test_lambda_integration", "tests.test_shadow_delta", "tests.test_lambda_import"]),
    ("04-herramientas.txt", "Herramientas de medicion",
     "probar_esp32 contra un ESP32 simulado, medir_almacenamiento y las herramientas de nube",
     ["tests.test_tools", "tests.test_probar_esp32", "tests.test_herramientas_nube"]),
    ("05-contrato-entregables.txt", "Contrato, plantilla y entregables",
     "Coherencia entre firmware, documentacion, reglas IoT, politicas IAM y CloudFormation",
     ["tests.test_static_contract", "tests.p4.test_entregables", "tests.p4.test_plantilla",
      "tests.test_desplegar_cuenta_propia"]),
    ("06-suite-completa.txt", "Suite completa",
     "Todas las pruebas automatizadas del proyecto. Este es el numero que va al informe",
     None),  # None = discover
]

SEPARADOR = "-" * 60


def ahora():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def sello():
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def cabecera(titulo, verifica, comando):
    return (f"# {titulo}\n\nVerifica: {verifica}\nComando: {comando}\n"
            f"Fecha: {ahora()}\n\n{SEPARADOR}\n\n")


def correr(cmd, destino=None, entrada=None, mostrar=False):
    """Corre un comando. Con destino, guarda salida y error en ese archivo."""
    print("  $ " + " ".join(["py"] + cmd[1:] if cmd[:1] == [sys.executable] else cmd))
    if mostrar:
        return 0
    if destino is None:
        return subprocess.run(cmd, cwd=RAIZ).returncode
    with destino.open("a", encoding="utf-8") as f:
        return subprocess.run(cmd, cwd=RAIZ, stdout=f, stderr=subprocess.STDOUT,
                              stdin=entrada).returncode


# --------------------------------------------------------------------- fases

def fase_locales(a):
    destino = SALIDA / "pruebas-locales"
    destino.mkdir(parents=True, exist_ok=True)
    fallos = []
    for archivo, titulo, verifica, modulos in GRUPOS:
        args = modulos if modulos else ["discover", "-s", "tests"]
        cmd = [sys.executable, "-B", "-m", "unittest", *args]
        print(f"\n[{archivo}] {titulo}")
        ruta = destino / archivo
        if not a.solo_mostrar:
            ruta.write_text(cabecera(titulo, verifica,
                                     "py -B -m unittest " + " ".join(args)), encoding="utf-8")
        if correr(cmd, ruta, mostrar=a.solo_mostrar) != 0:
            fallos.append(archivo)
            # Si faltan dependencias, el archivo queda con un traceback que parece
            # una falla del proyecto. Se le agrega la explicacion arriba del todo
            # para que quien lo abra sepa que las pruebas no llegaron a correr.
            if not a.solo_mostrar and "ASK SDK" in ruta.read_text(encoding="utf-8"):
                texto = ruta.read_text(encoding="utf-8")
                aviso = ("AVISO: estas pruebas necesitan el SDK de Alexa, que no esta "
                         "instalado\nen esta maquina. No es una falla del codigo: las "
                         "pruebas no llegaron\na correr. Para obtener la evidencia:\n\n"
                         "    pip install -r lambda/requirements.txt\n"
                         "    py tools\\pruebas_pf.py --fase locales\n\n")
                ruta.write_text(texto.replace(SEPARADOR, aviso + SEPARADOR, 1),
                                encoding="utf-8")
    if a.solo_mostrar:
        print("\nSolo se mostraron los comandos: no corrio nada.")
        return 0
    if fallos:
        print("\nRevisen estos archivos, la corrida no termino en OK:")
        for f in fallos:
            print(f"  resultados_pf/pruebas-locales/{f}")
        print("Si el unico es 03, falta el SDK de Alexa: pip install -r lambda/requirements.txt")
    else:
        print("\nTodas las areas en OK. La evidencia quedo en resultados_pf/pruebas-locales/")
    return 1 if fallos else 0


def fase_desatendidas(a):
    if not a.puerto:
        sys.exit("Falta --puerto (por ejemplo COM3)")
    print(f"\nR1, R5 y R3 con {a.ciclos} repeticiones cada una.")
    print("Antes de empezar: el sensor SECO y el LDR con luz. Despues se puede dejar sola.")
    if not a.solo_mostrar:
        input("Enter para arrancar, Ctrl+C para cancelar... ")
    cmd = [sys.executable, "-B", "tools/probar_esp32.py", "--puerto", a.puerto,
           "--sin-eco", "--ciclos", str(a.ciclos), "--salida", "resultados_pf"]
    if a.thing:
        cmd += ["--thing", a.thing]
    pruebas = ["arranque", "edge", "luz"] + (["r3"] if a.thing else [])
    if not a.thing:
        print("Sin --thing no se puede verificar la alerta de R3 en DynamoDB: se omite P05.")
    codigo = correr(cmd + pruebas, mostrar=a.solo_mostrar)
    print("\nLos resultados quedaron en resultados_pf/<fecha-hora>/resumen.md")
    print("Copiar media y maximo a las planillas P03 (edge), P04 (luz) y P05 (r3).")
    return codigo


def fase_larga(a):
    if not a.puerto:
        sys.exit("Falta --puerto (por ejemplo COM3)")
    destino = SALIDA / f"estabilidad-{sello()}.csv"
    print(f"\nGrabando el monitor serie {a.minutos} min en {destino.name}")
    print("Sirve a la vez para P09 (integridad, pide 2 h) y P10 (estabilidad, pide 30 min).")
    cmd = [sys.executable, "-B", "tools/grabar_rnf.py", "--puerto", a.puerto,
           "--salida", str(destino)]
    print("  $ " + " ".join(["py"] + cmd[1:]))
    if a.solo_mostrar:
        return 0
    # grabar_rnf lee comandos de la consola y cierra el archivo al llegar el fin de
    # entrada. Se le mantiene la tuberia abierta el tiempo pedido y despues se cierra:
    # asi termina solo y por el camino limpio, sin matar el proceso.
    proceso = subprocess.Popen(cmd, cwd=RAIZ, stdin=subprocess.PIPE)
    fin = time.time() + a.minutos * 60
    try:
        while time.time() < fin and proceso.poll() is None:
            restante = int((fin - time.time()) / 60)
            print(f"\r  faltan {restante} min   ", end="", flush=True)
            time.sleep(10)
    except KeyboardInterrupt:
        print("\n  cortado a mano")
    finally:
        if proceso.poll() is None:
            proceso.stdin.close()
            try:
                proceso.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proceso.terminate()
    lineas = sum(1 for _ in destino.open(encoding="utf-8")) if destino.exists() else 0
    print(f"\n{destino} con {lineas} lineas")
    if lineas < 10:
        print("Son muy pocas lineas: revisen que el ESP32 este reportando.")
        return 1
    print("Ahora: py tools\\pruebas_pf.py --fase analisis --thing <nombre> --log "
          + destino.name)
    return 0


def fase_analisis(a):
    logs = sorted(SALIDA.glob("estabilidad-*.csv"))
    ruta_log = (SALIDA / a.log) if a.log else (logs[-1] if logs else None)
    if ruta_log is None or not ruta_log.exists():
        if not a.solo_mostrar:
            sys.exit("No encuentro el log de la fase larga. Pasalo con --log <archivo.csv>")
        ruta_log = SALIDA / "estabilidad-<fecha>.csv"
    print(f"\nAnalizando {ruta_log.name}")

    destino = SALIDA / f"integridad-{sello()}.txt"
    cmd = [sys.executable, "-B", "tools/medir_almacenamiento.py", "--log", str(ruta_log)]
    if a.thing:
        cmd += ["--dynamo", "--thing", a.thing]
    else:
        print("Sin --thing hay que exportar los items de DynamoDB y pasarlos con --items.")
    if not a.solo_mostrar:
        destino.write_text(cabecera(
            "Integridad del almacenamiento por identificador",
            "Que cada reporte publicado tenga su lectura en DynamoDB, cruzados por seq",
            " ".join(cmd[1:])), encoding="utf-8")
    codigo = correr(cmd, destino, mostrar=a.solo_mostrar)
    if not a.solo_mostrar:
        texto = destino.read_text(encoding="utf-8")
        if "Cruce: por identificador" in texto:
            print("  OK: el cruce fue por identificador (seq y arranque)")
        elif "Cruce: por hora" in texto:
            print("  CUIDADO: cruzo por hora. Ese log es de un firmware viejo y no "
                  "sirve para el RNF de integridad.")
            codigo = 1

    costo = SALIDA / "costo-pf.md"
    cmd_costo = [sys.executable, "-B", "tools/estimar_costo.py"]
    if not a.solo_mostrar:
        costo.write_text(cabecera("Costo mensual estimado",
                                  "Costo con un tendedero, incluida la Lambda de reportes",
                                  " ".join(cmd_costo[1:])), encoding="utf-8")
    correr(cmd_costo, costo, mostrar=a.solo_mostrar)
    print(f"\n{destino.name} -> planilla P09")
    print(f"{costo.name} -> planilla P13")
    return codigo


FASES = {"locales": fase_locales, "desatendidas": fase_desatendidas,
         "larga": fase_larga, "analisis": fase_analisis}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fase", required=True, choices=list(FASES))
    ap.add_argument("--puerto", help="puerto serie del ESP32, por ejemplo COM3")
    ap.add_argument("--thing", help="nombre del Thing en AWS")
    ap.add_argument("--ciclos", type=int, default=10,
                    help="repeticiones por medicion (el enunciado pide 10)")
    ap.add_argument("--minutos", type=float, default=130,
                    help="duracion de la fase larga; 130 cubre las 2 h de integridad")
    ap.add_argument("--log", help="archivo de la fase larga, para --fase analisis")
    ap.add_argument("--solo-mostrar", action="store_true",
                    help="imprime los comandos sin correr nada")
    a = ap.parse_args(argv)
    SALIDA.mkdir(exist_ok=True)
    return FASES[a.fase](a)


if __name__ == "__main__":
    sys.exit(main())
