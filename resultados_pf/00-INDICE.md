# Resultados del proyecto final

Carpeta nueva, separada de `resultados_p4/`, para que se vea de un vistazo qué se midió
con el objeto terminado. Las 33 carpetas de `resultados_p4/` son de noviembre.

Generado el 2026-12-10 a las 04:36 UTC.

## Cómo correr todo

`tools/pruebas_pf.py` encadena lo que se puede automatizar y deja cada archivo con el
nombre que espera su planilla. Cuatro fases:

```powershell
py tools\pruebas_pf.py --fase locales
py tools\pruebas_pf.py --fase desatendidas --puerto COM3 --thing tendedero-inteligente
py tools\pruebas_pf.py --fase larga --puerto COM3 --minutos 130
py tools\pruebas_pf.py --fase analisis --thing tendedero-inteligente
```

Con `--solo-mostrar` imprime los comandos sin correr nada, por si quieren ver qué hace
antes de largarlo. `--fase larga` y `--fase desatendidas` necesitan el ESP32 conectado;
las otras dos no.

El resto hay que hacerlo a mano porque implica mojar el sensor, apretar el botón o mirar
la página: son las planillas P01, P02, P06, P07, P08, P11 y P12.

## Parte A — Pruebas automatizadas: hechas

Corren sin hardware y sin AWS. Ya están ejecutadas y su salida completa está guardada.

| Archivo | Qué verifica | Resultado |
|---|---|---|
| [01-firmware-host.txt](pruebas-locales/01-firmware-host.txt) | Lógica del firmware compilada con `g++` y ejecutada en la PC: calibración, ClienteShadow, LogicaEdge (R1 y R5) y LogicaRed (el portal) | 5 pruebas, **OK** |
| [02-lambdas.txt](pruebas-locales/02-lambdas.txt) | Las cuatro Lambdas con DynamoDB simulado: almacenamiento con `seq`/`arranque`, lógica R4, supervisor R2/R3 y reportes | 72 pruebas, **OK** |
| [03-alexa-shadow.txt](pruebas-locales/03-alexa-shadow.txt) | Skill de Alexa, vinculación y el ciclo desired/reported/delta | **Pendiente**: falta el SDK de Alexa en esta máquina. El archivo dice el comando para rehacerlo |
| [04-herramientas.txt](pruebas-locales/04-herramientas.txt) | `probar_esp32.py` contra un ESP32 simulado, `medir_almacenamiento.py` y las herramientas de nube | 47 pruebas, **OK** (4 omitidas por entorno) |
| [05-contrato-entregables.txt](pruebas-locales/05-contrato-entregables.txt) | Coherencia entre firmware, documentación, reglas IoT, políticas IAM y la plantilla de CloudFormation | 47 pruebas, **OK** (2 omitidas) |
| [06-suite-completa.txt](pruebas-locales/06-suite-completa.txt) | Todo junto, el número que va en el informe | **180 pruebas, OK** (15 omitidas por entorno) |

Las omitidas no son fallas: son pruebas que necesitan el SDK de Alexa, `pyyaml` o una
etiqueta de git que no están en la máquina donde se generó el archivo. Conviene rehacer
la corrida completa en una máquina del equipo con todo instalado y reemplazar estos
archivos: así la evidencia dice 195 y no 180.

## Parte B — Mediciones con el objeto y con AWS: por hacer

Una planilla por medición. Cada una trae qué mide, el criterio, los pasos, la tabla para
los valores y dónde va la evidencia.

| Planilla | Qué mide | Repeticiones | Corre sola |
|---|---|:---:|:---:|
| [P01](planillas/P01.md) | Portal cautivo, los ocho casos (RF16) | 8 casos | no |
| [P02](planillas/P02.md) | Reportes con datos reales (RF17 y RF18) | 6 casos | no |
| [P03](planillas/P03.md) | R1: agua → brazo resguardado | 10 | sí |
| [P04](planillas/P04.md) | R5: noche confirmada → resguardado | 10 | sí |
| [P05](planillas/P05.md) | R3: sin reporte → alerta | 10 | sí |
| [P06](planillas/P06.md) | R2: condición → brazo expuesto | 10 | no |
| [P07](planillas/P07.md) | R4: séptimo movimiento → espera ×2 | 1 | no |
| [P08](planillas/P08.md) | Exactitud del sensor de agua | 100 | no |
| [P09](planillas/P09.md) | Integridad del almacenamiento por `seq` | 1 ventana ≥ 2 h | sí |
| [P10](planillas/P10.md) | Estabilidad prolongada | 1 corrida ≥ 30 min | sí |
| [P11](planillas/P11.md) | Configuración de red por el portal | 10 | no |
| [P12](planillas/P12.md) | Actualidad de los reportes | 10 | no |
| [P13](planillas/P13.md) | Costo ampliado | 1 | sí |

## Por dónde empezar

Las cuatro que corren solas son P03, P04, P05 y P09. Arrancarlas primero deja las manos
libres para las demás, y P09 y P10 se solapan: la misma ventana larga sirve para las dos.

P06 es la que no se puede apurar: la espera mínima configurable son 15 minutos, así que
diez repeticiones son unas tres horas y media. Si no alcanzan, se declara «No verificado»
con el número de repeticiones que sí se hicieron. Eso se defiende.
