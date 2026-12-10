# Práctica 3 — Tendedero inteligente con Alexa y AWS IoT Core

**SIS-234 · Grupo 6 · Entrega: 10/11/2026, 17:45 (Bolivia)**

Un ESP32 captura un sensor analógico MH y controla un servomotor. La Skill consulta y solicita posiciones a través de Lambda, DynamoDB y el Device Shadow del Thing vinculado. No hay cierre automático local ni LED como actuador.

> **Práctica 4:** el informe técnico está en [docs/INFORME_P4.md](docs/INFORME_P4.md); la documentación de apoyo, en [docs/practica4/](docs/practica4/CAMBIOS.md); las evidencias, en [docs/evidencias/p4/](docs/evidencias/p4) y [resultados_p4/](resultados_p4). El resto de este README describe la práctica 3, cuya entrega se conserva en la etiqueta de git `practica3-entrega`.

## Informe y evidencias

El **[informe técnico completo](docs/INFORME.md)** concentra los requerimientos, arquitectura, circuito, clases, secuencias, contrato Shadow, configuraciones, pruebas, resultados y anexos exigidos. Se conservan también los registros específicos de cada área para mantener la trazabilidad de los aportes y sus evidencias.

- [Enunciado de la práctica](referencias/Práctica_3.md).
- [Documentación de configuración y pruebas de Alexa](docs/ALEXA.md).
- [Documentación original de evidencias AWS](docs/EVIDENCIAS_AWS.md).
- [Matriz de pruebas y registro del backend](docs/PRUEBAS.md).
- [Capturas de Alexa](docs/evidencias/alexa/README.md).
- [Paneles AWS y CSV](docs/evidencias/aws/README.md).
- [Videos de integración y recuperación](docs/evidencias/integracion/README.md).
- [Resultados de los ensayos RNF](docs/RESULTADOS_RNF.md) y [datos crudos](resultados/INDICE.md).

Se demostraron operaciones por texto y actuación de servo de banco; la entrada textual corresponde a la limitación de micrófono del entorno. Los requisitos no funcionales se midieron el 10/11/2026 sobre el montaje de banco (informe §5.5).

## Firmware

Abrir `firmware/` en PlatformIO. Placa `esp32doit-devkit-v1`, serie 115200. Los pines del contrato son GPIO34 para sensor y GPIO26 para PWM.

| Perfil | Uso |
|---|---|
| `sensor_test` | Diagnóstico ADC sin red ni servo. |
| `servo_test` | Diagnóstico del servo por comandos serie `A`/`C`. |
| `sensor_shadow_test` | MQTT TLS y reporte ADC sin mover servo. |
| `tendedero_shadow` | Programa final, perfil predeterminado. |
| `tendedero_ensayo` | Programa final + comandos serie de ensayo (`exponer`, `resguardar`, `estado`, `wifi_off`, `wifi_on`, `portal`, `olvidar_wifi`, entre otros) para medir RNF. |

Antes de la integración, copiar y completar localmente `firmware/include/secrets.example.h` como `secrets.h` (endpoint, Thing y certificados) y `calibracion.example.h` como `calibracion_local.h`. Los valores de calibración deben provenir del montaje. Sin credenciales y parámetros válidos, el programa final solo lee ADC.

### Configurar el Wi-Fi (portal cautivo, RF16)

El Wi-Fi ya no se compila en el firmware: se configura con un portal cautivo (WiFiManager) y el ESP32 lo guarda en su memoria.

1. Si el tendedero no tiene una red guardada, o la red guardada no responde durante 60 s, abre un punto de acceso `Tendedero-XXXX` y el LED parpadea. Para abrirlo a propósito: **mantener presionado el pulsador «Configurar Wi-Fi» (GPIO 33) al encender**, o mantenerlo 3 s con el tendedero ya en marcha. Conexión del pulsador: [hardware/CONEXIONES_FINAL.md](hardware/CONEXIONES_FINAL.md).
2. Conectarse desde el celular a `Tendedero-XXXX` con la clave de la etiqueta (`PORTAL_AP_CLAVE` en `secrets.h`; si no se define, `tendedero`). El celular abre el portal solo; si no, ir a `http://192.168.4.1`.
3. Elegir **Configure WiFi**, la red y su contraseña, y guardar. El ESP32 se conecta y cierra el portal; en el monitor serie aparece `[RED] credenciales guardadas`.

Mientras el portal está abierto, las reglas R1, R5 y R6 siguen funcionando. Si nadie se conecta en 3 minutos, el portal se cierra y se vuelve a probar la red guardada. El menú solo permite configurar el Wi-Fi (sin actualización de firmware por el portal).

Desde la raíz, con PlatformIO instalado:

```powershell
pio run -d firmware -e tendedero_shadow
pio run -d firmware -e tendedero_shadow -t upload
pio device monitor -d firmware -b 115200
```

**Armado completo, con el diagrama del circuito final: [hardware/GUIA_ENSAMBLE.md](hardware/GUIA_ENSAMBLE.md).** Conexiones y procedimiento reproducible: [hardware/CONEXIONES.md](hardware/CONEXIONES.md), [CONEXIONES_P4.md](hardware/CONEXIONES_P4.md) (LDR y LED), [CONEXIONES_FINAL.md](hardware/CONEXIONES_FINAL.md) (pulsador del portal) y [hardware/ENSAYO_BANCO.md](hardware/ENSAYO_BANCO.md). [Esquema del circuito](hardware/circuito.svg) y [foto del montaje](referencias/montaje.jpg). El servo se alimenta desde VIN (5 V del USB) con GND común; no desde un GPIO ni desde 3V3.

## Backend y Skill

- [Manual de aprovisionamiento AWS](docs/GUIA_AWS.md).
- [Contrato operativo de atributos e intents](docs/CONTRATO.md).
- [Paquete y ejecución Lambda](lambda/README.md).
- [Modelo de interacción Alexa](alexa/README.md).

IoT Core, Lambda y DynamoDB utilizan `us-east-2`. El dispositivo físico es `tendedero-inteligente`; el de prueba es `tendedero-prueba2`. El modelo y las políticas se entregan como JSON sin credenciales en `alexa/` y `aws/`.

## Reportes (RF17, RF18)

[reportes/index.html](reportes/index.html) muestra los cuatro reportes (secado, mejor momento para tender, protección y estado del equipo con la salud de los sensores) con datos reales, filtrados por tendedero y rango de fechas. Los calcula la Lambda de solo lectura [lambda/reportes](lambda/reportes/lambda_function.py), que se configura según el paso 12 de [GUIA_AWS.md](docs/practica4/GUIA_AWS.md). La URL y el token se escriben en la página y quedan guardados solo en el navegador.

Para probarla sin AWS, con una semana simulada:

```powershell
py tools/reportes_local.py
```

Luego se abre `http://localhost:8765/` y se usa la URL `http://localhost:8765/api` con el token `local`.

## Ensayos de requisitos no funcionales

Práctica 4: con el perfil `tendedero_ensayo` cargado y el monitor serie cerrado, `tools/probar_esp32.py` ejecuta las pruebas en el ESP32 y deja informes en `resultados_p4/`. Las mediciones de almacenamiento y costo están en `tools/`. Detalle en [tools/README.md](tools/README.md).

```powershell
pip install pyserial
python tools/probar_esp32.py --puerto COM3 todo
```

`tools/grabar_rnf.py` graba el monitor serie y marcas manuales para ensayos libres.

Los scripts de ensayo de la práctica 3 (`ensayo_rnf.py`, `orden_offline.py`, `analizar_rnf.py`) se movieron a [tools/practica3/](tools/practica3/README.md). Usan la cubierta de la P3 y no funcionan con el firmware actual. Sus procedimientos están en [ENSAYOS_RNF_SIN_CONSOLA.md](docs/ENSAYOS_RNF_SIN_CONSOLA.md) y [GUIA_MEDICIONES_RNF.md](docs/GUIA_MEDICIONES_RNF.md).

## Pruebas locales

Con Python 3.11 o superior instalado:

```powershell
py -B -m unittest discover -s tests -v
```

Las pruebas de la Lambda de Alexa necesitan el ASK SDK. Se obtiene generando el paquete de despliegue, que no se versiona:

```powershell
python tools/empaquetar_lambda.py
```

El paquete queda en `lambda/build/lambda_deployment.zip`. Sin él, esas pruebas se omiten. Cualquier cambio en el fuente exige volver a generarlo antes de desplegar.

No publicar `secrets.h`, `.env`, certificados, claves privadas, tokens de Skill I/O ni compilaciones con datos Wi-Fi. `.gitignore` no protege un archivo ya versionado o un ZIP construido manualmente.
