# RNF medidos sobre el hardware real

Verifica: Latencia de publicacion, cadencia de reportes, perdida de reportes y tiempo de
arranque, calculados a partir de los dos registros de serial de esta madrugada.

Fuentes (crudas, en el repositorio):

- `resultados_pf/20261210-011701/log.csv` — 01:17 a 05:59 (282 min), 24 015 lineas
- `resultados_pf/estabilidad-20261210-055935.csv` — 05:59 a 08:09 (130 min), 24 007 lineas

Fecha del analisis: 2026-12-10

Estado: **Verificado** — todo lo de esta pagina sale de los dos CSV de arriba.
Nada esta estimado ni supuesto.

------------------------------------------------------------

## 1. Integridad de la publicacion al Shadow

| Registro | Publicados | Aceptados | Perdidos |
|---|---|---|---|
| 20261210-011701 | 103 | 103 | 0 |
| estabilidad-20261210-055935 | 116 | 116 | 0 |
| **Total** | **219** | **219** | **0** |

Criterio: cada `[SHADOW] reported publicado seq=N` debe tener su
`[SHADOW] reported aceptado seq=N`. Se cruzan por `seq` dentro de cada arranque,
porque `seq` vuelve a 1 cuando el ESP32 reinicia.

**Resultado: 219/219 = 100 %, sin un solo reporte perdido en 6 h 52 min de registro.**

## 2. Latencia publicado -> aceptado

| Registro | n | Mediana | p95 | Maxima |
|---|---|---|---|---|
| 20261210-011701 | 103 | 0,329 s | 1,303 s | 2,947 s |
| estabilidad-20261210-055935 | 116 | 0,316 s | 1,229 s | 1,419 s |

Es el viaje completo ESP32 -> AWS IoT Core -> `/update/accepted` -> ESP32.

## 3. Cadencia de reportes

Configurada en 60 s. Medida: **mediana 60,3 s** en los dos registros
(minimo 60,0 s, maximo 63,0 s). La desviacion de 0,3 s es el tiempo de la
publicacion anterior, no un retraso acumulado.

## 4. Arranque: encendido hasta operar

| Arranque | Hora | WiFi | MQTT | Shadow recuperado |
|---|---|---|---|---|
| 18 | 01:17:02 | 2,38 s | 32,78 s | 33,43 s |
| 19 | 01:22:24 | 9,58 s | 35,80 s | 36,67 s |
| 20 | 01:33:31 | 7,61 s | 35,03 s | 35,69 s |
| 21 | 01:38:46 | 10,97 s | 39,24 s | 40,21 s |
| 22 | 01:54:04 | 7,62 s | 35,98 s | 36,96 s |
| 23 | 01:55:23 | 9,78 s | 33,69 s | 34,45 s |
| 25 | 06:20:00 | 7,82 s | 10,99 s | 12,13 s |

WiFi: 2,4 a 11,0 s. Hasta tener el Shadow en memoria: 12,1 a 40,2 s.
En los seis primeros arranques el tramo lento esta entre WiFi y MQTT (unos 25 s);
en el de 06:20 ese tramo fue de 3 s. Ese detalle **no esta explicado** con los
datos que hay: no se midio que lo causa.

## 5. Reinicio no provocado durante la prueba de estabilidad

El registro `estabilidad-20261210-055935.csv` empieza 05:59:35 y a **06:20:00**
aparece `[SISTEMA] arranque=25` con `seq` volviendo a 1. Es un reinicio a los
20 min de una ventana de 130 min.

Cobertura de la ventana: 116 reportes donde cabian unos 130, o sea 89 %.
La diferencia es el hueco del reinicio mas la reconexion MQTT.

**No verificado:** la causa. Puede ser alimentacion, el watchdog o alguien que
toco el cable. Si hace falta el dato, hay que repetir la ventana de 2 h sin
tocar la maqueta y mirar `rst:` de la linea de arranque.

## 6. Estado de los sensores en cada ventana

| | 20261210-011701 | estabilidad-20261210-055935 |
|---|---|---|
| Sensor de agua, `raw` | **4095 fijo** | 0 a 4095 |
| `agua=1` | **100 % de 11 787 muestras** | 11,2 % de 11 875 muestras |
| LDR, `raw` | **4095 fijo** | 0 a 4095 |
| Lineas de serial corruptas | 34 | 2 |

En la ventana de las 01:17 las dos entradas analogicas estuvieron **saturadas en
4095 todo el tiempo**: el sensor de agua no bajo nunca y el LDR tampoco. En la
ventana de las 05:59 las dos varian con normalidad.

## 7. Lo que esta ventana NO midio

Las pruebas `edge`, `luz` y `r3` de `tools/probar_esp32.py` se lanzaron 6, 6 y 5
veces, y **ninguna produjo medicion valida**. En las 24 015 lineas del registro:

- `wifi_cortado`: 0 apariciones
- `resguardado`: 0 apariciones
- respuesta a los 12 `envio auto` y 5 `envio wifi_off`: ninguna
- `[OPERACION] modo=manual` en los 6 arranques, nunca `automatico`

El firmware cargado en la placa **no era el perfil `tendedero_ensayo`**, asi que
ignoro las ordenes por serial. Sin `automatico` la regla R1 de borde no puede
actuar, y por eso no hay un solo movimiento a `resguardado` aunque `agua=1`
estuvo activo el 100 % del tiempo.

Por eso tampoco se escribio `resumen.md` en esa carpeta: la tanda quedo colgada
en `prueba luz 6/10` a las 01:56 esperando un Enter, y el puerto se cerro a las
05:59 al empezar la fase larga.

**Para obtener R1, R5 y R3 hay que cargar el perfil de ensayo primero:**

    pio run -e tendedero_ensayo -t upload
    py tools\probar_esp32.py --puerto COM3 --pruebas edge luz r3 --ciclos 3

El firmware de ensayo se reconoce porque responde a `auto` con un cambio de
`[OPERACION] modo=` y a `wifi_off` con `wifi_cortado`.
