# Guía de ensamble del tendedero inteligente (proyecto final)

Esta guía lleva desde las piezas sueltas hasta el tendedero armado y probado. Reúne en un solo lugar las conexiones de [CONEXIONES.md](CONEXIONES.md) (sensor de lluvia y servo), [CONEXIONES_P4.md](CONEXIONES_P4.md) (LDR y LED) y [CONEXIONES_FINAL.md](CONEXIONES_FINAL.md) (pulsador del portal Wi-Fi).

Todo funciona con el USB del ESP32: no hay fuentes externas ni cargas de más de 5 V.

## 1. Diagrama del circuito

![Circuito completo del tendedero inteligente](circuito_final.svg)

Cómo leer el diagrama:

- Cada símbolo de tierra (⏚) va al **riel −** de la protoboard, unido al pin GND del ESP32.
- Cada etiqueta **3V3** va al **riel +** de la protoboard, unido al pin 3V3 del ESP32.
- El servo es la excepción: su cable rojo va a **VIN** (5 V), no al riel 3V3.

Resumen de conexiones:

| Pin del ESP32 | Va a | Cable sugerido |
|---|---|---|
| `3V3` | Riel + de la protoboard | Rojo |
| `GND` | Riel − de la protoboard | Negro o azul |
| `D34` / GPIO34 | `S` del sensor de lluvia | Verde azulado |
| `D35` / GPIO35 | Unión del LDR con la resistencia de 10 kΩ | Azul |
| `D27` / GPIO27 | Resistencia de 220 Ω → LED | Verde |
| `D33` / GPIO33 | Una pata del pulsador | Morado |
| `D26` / GPIO26 | Señal del servo (cable naranja) | Naranja |
| `VIN` | `+` del servo (cable rojo) | Rojo |
| `GND` (cualquiera) | `−` del servo (cable marrón) | Marrón o negro |

## 2. Materiales

| Cantidad | Pieza | Nota |
|---:|---|---|
| 1 | ESP32 DevKit V1 de 30 pines | Los pines están rotulados en la placa (`D34`, `VIN`, …) |
| 1 | Cable USB-C de **datos** | Un cable solo de carga no deja cargar el programa |
| 1 | Protoboard (830 puntos o media) | Con rieles + y − a los costados |
| 1 | Sensor de lluvia MH (3 pines `S + −`) | La placa roja con pistas |
| 1 | LDR (fotorresistencia de 2 patas) | |
| 1 | Resistencia de 10 kΩ (marrón, negro, naranja) | Para el LDR. Sirve cualquiera entre 4,7 kΩ y 47 kΩ |
| 1 | LED de 5 mm | Rojo, amarillo o verde |
| 1 | Resistencia de 220 Ω (rojo, rojo, marrón) | Para el LED |
| 1 | Pulsador de 2 patas | Para abrir el portal Wi-Fi |
| 1 | Servomotor MG90S | Mueve el brazo del tendedero |
| ~15 | Cables dupont macho-macho y macho-hembra | Mejor cortos |
| 1 | Maqueta: base, techo, brazo y cordel | Ver la sección 5 |
| Opcional | Condensador electrolítico de 470–1000 µF, 10 V o más | Solo si el ESP32 se reinicia al mover el servo (sección 6) |

Herramientas: multímetro (para la revisión de la sección 4), cinta o precintos y una etiqueta adhesiva.

## 3. Armado paso a paso

> **Con el USB desconectado.** Conectar y desconectar cables siempre sin alimentación.

### Paso 1: ESP32 y rieles de alimentación

1. Colocar el ESP32 en la protoboard cruzando la canaleta central, para que cada fila de pines quede en su propia mitad. Si la placa no deja huecos libres al costado, dejarla fuera de la protoboard y conectar con cables macho-hembra directo a sus pines.
2. Un cable del pin **`3V3`** al **riel +** (línea roja).
3. Un cable de un pin **`GND`** al **riel −** (línea azul).
4. Si la protoboard tiene rieles a los dos lados, o rieles cortados a la mitad, unirlos con puentes: + con + y − con −.

### Paso 2: sensor de lluvia (GPIO34)

| Pin del sensor | Conexión |
|---|---|
| `S` | `D34` |
| `+` | Riel + (3V3) |
| `−` | Riel − (GND) |

No conectar `+` a 5 V: la señal `S` llega directo al ESP32, que solo admite hasta 3,3 V.

### Paso 3: LDR con su resistencia (GPIO35)

El LDR y la resistencia de 10 kΩ forman un divisor de tensión. El punto donde se unen es el que lee el ESP32.

1. Una pata del LDR al riel + (3V3).
2. La otra pata del LDR a una fila libre de la protoboard: esa fila es la **unión**.
3. Un extremo de la resistencia de 10 kΩ en la misma fila de la unión y el otro extremo al riel − (GND).
4. Un cable desde la fila de la unión a `D35`.

El LDR y las resistencias no tienen polaridad. Con este cableado, más luz da una lectura más alta.

### Paso 4: LED con su resistencia (GPIO27)

1. Un cable de `D27` a una fila libre.
2. La resistencia de 220 Ω desde esa fila a otra fila libre.
3. La **pata larga** del LED (ánodo) en la fila de la resistencia y la **pata corta** (cátodo, lado plano) al riel − (GND).

Si el LED se pone al revés no se daña, pero no enciende.

### Paso 5: pulsador del portal Wi-Fi (GPIO33)

1. Una pata del pulsador a `D33`.
2. La otra pata al riel − (GND).

No lleva resistencia: el firmware activa la resistencia interna del pin. Da igual qué pata va a cada lado. Más detalle en [CONEXIONES_FINAL.md](CONEXIONES_FINAL.md).

### Paso 6: servo (GPIO26), al final

El servo se conecta último, cuando todo lo demás ya está revisado.

| Cable del servo | Conexión |
|---|---|
| Naranja (señal) | `D26` |
| Rojo (+) | **`VIN`** (5 V del USB) |
| Marrón (−) | Un pin `GND` o el riel − |

**Nunca conectar el rojo a 3V3 ni a un pin GPIO:** el servo necesita 5 V y su corriente de arranque haría reiniciar el ESP32.

Antes de fijar el brazo, probar el servo solo, sin carga (sección 4).

## 4. Revisión antes de encender

Con el USB todavía desconectado:

- [ ] Con el multímetro en continuidad, entre riel + y riel − **no debe pitar** (no hay cortocircuito entre 3V3 y GND).
- [ ] Entre `VIN` y `GND` tampoco debe pitar.
- [ ] El rojo del servo está en `VIN`, no en el riel +.
- [ ] Ningún cable va a `D0`, `D2`, `D12` ni `D15`: intervienen en el arranque del ESP32.
- [ ] La pata larga del LED está del lado de la resistencia.
- [ ] Cada fila de la protoboard tiene solo lo que debe tener: dos componentes en la misma fila quedan unidos.

## 5. Primer encendido y prueba por partes

Cada parte se prueba con su perfil de firmware y el monitor serie a 115200 baudios. Detalle de cada prueba en [ENSAYO_BANCO.md](ENSAYO_BANCO.md) y [CONEXIONES_P4.md](CONEXIONES_P4.md).

```powershell
pio run -d firmware -e sensor_test -t upload
```

```powershell
pio device monitor -d firmware -b 115200
```

| Qué se prueba | Perfil | Qué debe verse |
|---|---|---|
| Sensor de lluvia | `sensor_test` | `[SENSOR] raw=…` baja y estable en seco; cambia al mojar las pistas con un dedo húmedo |
| LDR | `sensor_test` | `[LDR] raw=…` sube con luz y baja al taparlo con la mano. Anotar los dos valores: son `REFERENCIA_LUZ_CLARO` y `REFERENCIA_LUZ_OSCURO` en `luz_local.h` |
| Servo | `servo_test` | El brazo va de una posición a la otra sin zumbar contra un tope. Necesita `calibracion_local.h` con los pulsos medidos |
| Todo junto | `tendedero_shadow` | `[SISTEMA] arranque=…`, `[RED] …` y, con la red configurada, `[SHADOW] reported aceptado seq=…` |
| Pulsador | `tendedero_shadow` | Mantenerlo 3 s: `[RED] portal abierto … motivo=boton` y el LED parpadea |
| LED | `tendedero_shadow` | Dentro de la skill, «enciende la luz del tendedero» lo enciende |

Antes de cargar `tendedero_shadow` hacen falta, en `firmware/include/` y sin subir al repositorio:

- `secrets.h` (copiado de `secrets.example.h`): endpoint, Thing y certificados;
- `calibracion_local.h` (de `calibracion.example.h`): umbrales del sensor y pulsos del servo;
- `luz_local.h` (de `luz.example.h`): referencias del LDR y `LED_INSTALADO = true`.

El Wi-Fi no va en ningún archivo: se configura con el portal ([README](../README.md#configurar-el-wi-fi-portal-cautivo-rf16)).

## 6. Montaje en la maqueta

1. **Base firme.** Pegar la protoboard y el ESP32 a la base (cinta doble faz o precintos) para que nada se suelte al mover el brazo.
2. **Electrónica bajo el techo.** La protoboard, el ESP32 y los cables deben quedar protegidos del agua. Solo el sensor de lluvia queda expuesto.
3. **Sensor de lluvia donde cae el agua**, inclinado unos 15° para que el agua escurra y no quede acumulada. Una gota que queda encima hace que el sensor marque agua sin estar lloviendo.
4. **LDR mirando al cielo**, sin sombra del techo ni del brazo en ninguna de sus dos posiciones. Si el brazo le hace sombra, la luz cambia cuando el tendedero se mueve.
5. **Servo fijo a la estructura**, con el brazo atornillado al eje. Comprobar que en las dos posiciones el brazo no choca con nada: un servo bloqueado zumba, se calienta y consume mucha corriente.
6. **Cables cortos y ordenados**, amarrados con precintos. Ningún cable debe cruzarse con el recorrido del brazo.
7. **Accesibles y rotulados:** el pulsador («Configurar Wi-Fi»), el botón `EN` (reinicio) y el LED.
8. **Etiqueta con el código de vinculación** del tendedero, como la tendría un producto real.
9. **Cable USB** con holgura, para que no tire de la placa.

**Si el ESP32 se reinicia al mover el servo**, la corriente de arranque del servo hace caer la tensión. Soluciones, en orden:

- usar un cable USB corto y un cargador de al menos 1 A en lugar del puerto de la PC;
- poner un condensador de 470–1000 µF entre `VIN` y `GND`, lo más cerca posible del servo, con la pata **−** (la marcada con la franja) en GND.

## 7. Problemas comunes

| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| No aparece ninguna línea en el monitor serie | Cable solo de carga, puerto COM equivocado o monitor a otra velocidad | Probar otro cable, revisar el COM en el Administrador de dispositivos y usar 115200. Pulsar `EN` |
| La carga se queda en `Connecting...` | El ESP32 no entra en modo de descarga solo | Mantener **BOOT** de la placa hasta que empiece a escribir |
| `[LDR] raw` no cambia al taparlo | Falta la resistencia de 10 kΩ o la unión no va a `D35` | Revisar el paso 3: el LDR y la resistencia deben compartir una fila con el cable a `D35` |
| `[SENSOR] raw` marca agua estando seco | Sensor mojado, sucio o con agua acumulada | Secarlo y limpiarlo. Si sigue, recalibrar por voz («calibra el sensor seco») |
| El LED no enciende | Al revés o sin la resistencia en serie | Pata larga hacia la resistencia, pata corta a GND |
| El portal se abre solo apenas arranca | El pulsador está conectado como si estuviera siempre presionado (por ejemplo, las dos patas en la misma fila) | Cada pata en una fila distinta |
| El ESP32 se reinicia al mover el servo | Caída de tensión en VIN | Ver el final de la sección 6 |
| El servo zumba y no llega a la posición | El brazo choca o los pulsos no son los medidos | Liberar el recorrido y revisar `SERVO_EXPUESTO_US` y `SERVO_RESGUARDADO_US` en `calibracion_local.h` |

## 8. Seguridad

- Conectar y desconectar siempre con el USB desconectado.
- El agua solo va sobre el sensor de lluvia, nunca cerca de la protoboard ni del ESP32. Para probar, mojar el sensor con un paño húmedo o unas gotas, lejos de la electrónica.
- No usar fuentes de más de 5 V ni cargas de 220 V.
- Si el servo se atasca o se calienta, desconectar el USB.
