# Informe técnico — Práctica 4: Tendedero inteligente con procesamiento, almacenamiento y lógica Edge / Nube

**Asignatura:** SIS-234 · Ingeniería de Sistemas · Grupo 6

**Integrantes:** Samuel Jarro Rodriguez ([Sam-J-R](https://github.com/Sam-J-R)) — hardware, firmware y ensayos del ESP32 · María Jesús Lozada Peralta ([mjlozada](https://github.com/mjlozada)) — AWS IoT Core, reglas, Lambdas de la Nube y DynamoDB · Katherine Montaño Mejia ([KathM00](https://github.com/KathM00)) — Skill de Alexa, evidencias de la Skill e informe

**Fecha:** 24 de noviembre de 2026 · **Repositorio:** [github.com/Sam-J-R/IoT_practica3](https://github.com/Sam-J-R/IoT_practica3) (rama `practica_4`) · Informe de la práctica 3: [INFORME.md](INFORME.md)

## Resumen

El tendedero de la práctica 3 (ESP32, sensor de agua y servo controlados por Alexa a través del Device Shadow) se amplió a un sistema distribuido. El ESP32 incorpora un LDR y un LED, y ejecuta la lógica urgente (R1: resguardar con lluvia; R5: resguardar de noche) aunque no tenga Internet. En la Nube, tres reglas de AWS IoT y tres Lambdas guardan el histórico en DynamoDB y ejecutan la lógica que necesita datos históricos o que el objeto no puede detectar por sí mismo (R2: volver a exponer; R3: equipo sin reportar; R4: exceso de movimientos). La Skill permite consultar y cambiar por voz el modo y la espera de la lógica automática, calibrar el sensor y manejar varios tendederos por usuario.

Resultados principales: los 38 reportes de la ventana de prueba quedaron guardados en DynamoDB, cruzados uno a uno (**100 %**), con latencia máxima de **2,0 s**; R1 resguarda en **1,03 s de media y 1,09 s como máximo (10 actuaciones)**; R5 en **301 s** (300 s son la confirmación de noche, por diseño); R2 actuó **51 s** después de cumplirse su condición (una corrida); reconexión en **6–7 s**; costo estimado de **USD 0,21–1,37 al mes** por tendedero. La §4.9 indica qué mediciones tienen pocas repeticiones y cuántas harían falta.

---

## 1. Caso de uso y requerimientos

### 1.1 Caso de uso y ampliación respecto a la práctica 3

**Problema.** Quien tiende ropa al aire libre la pierde de vista: un chubasco la moja de nuevo, y si queda afuera de noche el sereno la vuelve a humedecer. En la práctica 3 el usuario podía resguardarla por voz, pero solo si se enteraba a tiempo.

**Solución ampliada.** Un brazo con servomotor gira el tendedero hasta dejarlo bajo un techo fijo. Ahora el tendedero se protege solo (lluvia y noche), vuelve a sacar la ropa cuando pasó la lluvia y hay luz, avisa si el equipo deja de reportar y guarda un histórico con el que el usuario decide cuándo y dónde tender. Los cambios respecto a la práctica 3 y su motivo están en [CAMBIOS.md](practica4/CAMBIOS.md).

### 1.2 Sensores y actuadores elegidos

| Componente | Tipo | Pin | Justificación |
|---|---|---|---|
| Sensor de lluvia (módulo MH, salida analógica) | Sensor | GPIO34 (ADC1) | Detecta el inicio y el fin de la lluvia sobre la superficie expuesta; es la variable que decide R1 y R2. Se calibra desde Alexa (seco / mojado). |
| LDR | Sensor | GPIO35 (ADC1) | Detecta la noche (R5) y si hay luz para volver a exponer (R2). Mide la luz real en lugar de usar la hora, que cambia con la estación y no sabe si el día está oscuro. |
| Servomotor | Actuador principal (no LED) | GPIO26 (PWM) | Mueve el tendedero entre `expuesto` y `resguardado`. Alimentado a 5 V. |
| LED | Actuador secundario | GPIO27 | Luz para recoger la ropa de noche, encendida por voz y apagada sola a los 10 min. En un producto sería una tira LED de 12 V. |

Todos los componentes funcionan a 3,3–5 V (≤ 12 V DC). No se usa sensor ultrasónico: el caso de uso no mide distancias ni niveles. La arquitectura admite agregar sensores (p. ej. humedad ambiente o viento) como atributos nuevos del Shadow y columnas del histórico, sin rediseño.

### 1.3 Requerimientos funcionales

| RF | Descripción | Implementación | Verificación |
|---|---|---|---|
| RF1 | Capturar agua y luz | `SensorAgua`, `SensorLuz` | ESP32 sensor 19/20; [§4.3](#43-objeto-inteligente-esp32) |
| RF2 | Reportar sensores y actuadores en `reported` (evento + respaldo cada 60 s) | `ClienteShadow` | Frecuencia máx. 61,7 s |
| RF3 | Aplicar el `delta` y confirmar en `reported` | `ClienteShadow`, `ServoTendedero`, `LuzLed` | 10/10 órdenes |
| RF4–RF6 | Consultar sensor, ordenar y consultar actuadores por voz | Lambda de Alexa | Alexa 16–19, 25, 30–32 |
| RF7–RF9 | Vincular por código, resolver por `userId`, validar, cambiar y eliminar; varios tendederos por usuario | Lambda de Alexa + `tendedero_vinculaciones` + `tendedero_dispositivos` | Alexa 11–15, 33–39 |
| RF10 | Reglas de AWS IoT que invocan Lambdas | `tendedero_lecturas`, `tendedero_cambios`, `tendedero_movimientos` | AWS 18–20 |
| RF11 | Validar, descartar inválidos, enriquecer con `thingName` y hora, y guardar lecturas | Lambda `tendedero_almacenamiento` | AWS 13, 15, 18, 20 |
| RF12 | Registrar eventos de actuadores con su origen (`voz`, `edge`, `nube`) | Lambda `tendedero_almacenamiento` | AWS 14, 19 |
| RF13 | Lógica automática Edge (R1, R5) y Nube (R2, R3, R4), actuando solo por `desired` | `LogicaEdge`, Lambdas `tendedero_supervisor` y `tendedero_logica` | [§4.4](#44-lógica-automática) |
| RF14 | Modo y parámetros en `reported`, consultables y modificables por voz | `modo`, `minutos_reexponer` | Alexa 20–23 |
| RF15 | Mockups de reportes construidos desde DynamoDB | [MOCKUPS.md](practica4/MOCKUPS.md) | [§2.12](#212-diseño-de-reportes-mockups) |

### 1.4 Requerimientos no funcionales

| RNF | Valor declarado | Resultado medido | Estado |
|---|---|---|---|
| Estabilidad | ≥ 10 min continuos sin reinicios | 10,6 min con el firmware de producción; 16 min en el bloque 1 | Cumple |
| Exactitud del sensor | Error de clasificación agua / seco ≤ 5 % | 5,0 % (19/20); intervalo de confianza del 95 %: 0,9–23,6 % | En el límite: con 20 observaciones no se puede asegurar (§4.9) |
| Tiempo de respuesta a una orden | Orden en el Shadow → servo en posición ≤ 6 s (≤ 3 s del enunciado como referencia) | n = 29 en 3 corridas: media 1,77 s, máx. 2,81 s | Cumple |
| Frecuencia de reporte | Por evento + respaldo cada 60 s; intervalo máximo ≤ 65 s con conexión | Máx. 61,7 s, 0 rechazados (n = 15) | Cumple |
| Reconexión y sincronización | Reconectar solo y aplicar el `desired` pendiente; ≤ 30 s | 5,9 / 7,1 / 6,5 s; con el hotspot apagado de verdad, ver §4.7 | Cumple |
| Integridad del almacenamiento | ≥ 99 % de los reportes en DynamoDB, cruzados uno a uno; inválidos descartados | 38 de 38 reportes con su lectura (16,3 min); la lectura 39 es de un reporte posterior al cierre del log; `lectura_adc = 9999` descartada | Cumple; muestra pequeña (§4.5) |
| Latencia de almacenamiento | ≤ 5 s | Media 0,9 s, p95 1,4 s, máx. 2,0 s | Cumple |
| Respuesta de la lógica — Edge | R1 ≤ 2,5 s; R5 ≤ 310 s (incluye 5 min de confirmación de noche) | R1: n = 10, media 1,03 s, máx. 1,09 s; R5: n = 1, 301,1 s | Cumple (R5 con una sola actuación válida) |
| Respuesta de la lógica — Nube | R2 ≤ 5 min tras cumplirse la condición; R3 alerta ≤ 11 min | R2: n = 1, 51 s; R3: n = 1 válida, 5,1 min | Cumple en una corrida; faltan repeticiones (§4.9) |
| Operación sin conexión | R1 y R5 siguen operando; al volver la red, el Edge publica su decisión; las lecturas sin red no se acumulan | R1 actuó sin red (`wifi_off` y hotspot apagado) | Cumple |
| Costo | Dentro de la capa gratuita con 1 tendedero | 53 % del límite de reglas (lo más alto); USD 0,21–1,37/mes | Cumple |

**Justificación de la frecuencia de reporte.** La lluvia y la noche son eventos discretos: se reportan de inmediato. El respaldo periódico de 60 s basta para una variable que cambia en minutos y deja 88 500 mensajes al mes, el 17,7 % de la capa gratuita; con 5 s (práctica 3) serían más de 500 000.

---

## 2. Análisis y diseño

### 2.1 Diagrama de bloques del objeto inteligente

```mermaid
flowchart LR
    subgraph ESP32["ESP32 DevKit v1"]
        SA[SensorAgua<br/>ADC GPIO34]
        SL[SensorLuz<br/>ADC GPIO35]
        CAL[CalibracionSensor<br/>NVS]
        LE[LogicaEdge<br/>R1 · R5]
        CO[ConfiguracionOperacion<br/>modo · espera · NVS]
        SV[ServoTendedero<br/>PWM GPIO26]
        LED[LuzLed<br/>GPIO27]
        CS[ClienteShadow<br/>MQTT TLS]
    end
    AGUA[(Sensor de lluvia)] --> SA
    LDR[(LDR)] --> SL
    SA --> CAL --> LE
    SL --> LE
    CO --> LE
    LE --> SV
    CS <--> |reported / delta| AWS[(AWS IoT Core<br/>Device Shadow)]
    CS --> SV
    CS --> LED
    CS <--> CO
    SV --> BRAZO[[Brazo del tendedero]]
    LED --> LUZ[[Luz]]
    USB[5 V USB] --> ESP32
    USB --> BRAZO
```

### 2.2 Diagrama de arquitectura del sistema

```mermaid
flowchart LR
    U([Usuario]) -- voz / texto --> AX[Skill Alexa<br/>simulador]
    AX -- intent + slots + userId --> LA[Lambda<br/>tendedero-inteligente-alexa]
    LA -- Query / PutItem / DeleteItem --> DV[(tendedero_vinculaciones<br/>userId + thingName)]
    LA -- Query índice código --> DD[(tendedero_dispositivos<br/>thingName)]
    LA -- Get / UpdateThingShadow --> SH
    subgraph IOT[AWS IoT Core]
        SH[(Device Shadow)]
        RL{{tendedero_lecturas<br/>update/accepted}}
        RC{{tendedero_cambios<br/>update/documents}}
        RM{{tendedero_movimientos<br/>update/documents<br/>cambio de posición}}
    end
    OI[ESP32<br/>R1 · R5 Edge] -- reported --> SH
    SH -- delta --> OI
    SH --> RL & RC & RM
    RL --> LS[Lambda<br/>tendedero_almacenamiento]
    RC --> LS
    LS -- PutItem --> DH[(tendedero_historico<br/>thingName + sk · TTL)]
    RM --> LG[Lambda tendedero_logica<br/>R4]
    LG -- Query --> DH
    LG -- UpdateThingShadow desired --> SH
    EB[EventBridge<br/>rate 5 min] --> SP[Lambda tendedero_supervisor<br/>R2 · R3]
    SP -- Scan --> DD
    SP -- Query / PutItem --> DH
    SP -- Get / UpdateThingShadow --> SH
```

Alexa y la lógica de la Nube nunca hablan con el ESP32: toda orden pasa por `desired` del Shadow.

**Separación en reglas y funciones.** Almacenamiento y lógica de negocio van en Lambdas distintas por responsabilidad única, frecuencia de invocación y permisos:

| Función | Responsabilidad | Disparador | Frecuencia | Permisos mínimos |
|---|---|---|---|---|
| `tendedero-inteligente-alexa` | Backend de la Skill | Alexa | Por orden de voz | `iot:GetThingShadow`, `iot:UpdateThingShadow` sobre `thing/tendedero-*`; `dynamodb:Query/PutItem/DeleteItem` en vinculaciones; `Query` en el índice de dispositivos |
| `tendedero_almacenamiento` | Validar y guardar lecturas y eventos (RF11, RF12) | Reglas `tendedero_lecturas` y `tendedero_cambios` | Cada reporte (~2 por minuto) | `dynamodb:PutItem` en el histórico |
| `tendedero_logica` | R4 | Regla `tendedero_movimientos` (solo cambios de posición en automático) | Pocas veces al día | `dynamodb:Query` y `PutItem` en el histórico; `iot:UpdateThingShadow` |
| `tendedero_supervisor` | R2 y R3 | EventBridge `rate(5 minutes)` | 288 al día | `dynamodb:Scan` en dispositivos; `Query`/`PutItem` en el histórico; `iot:Get/UpdateThingShadow` |

Separarlas evita que la función que más se invoca (almacenamiento) tenga permiso para mover el actuador, y permite que R4 solo se invoque cuando hay un movimiento, lo que baja el costo. Políticas en [aws/iam/](../aws/iam).

**Límite de escala del supervisor.** Para saber qué tendederos revisar, el supervisor lee toda la tabla de dispositivos con un `Scan` paginado ([`things()`](../lambda/supervisor/lambda_function.py#L60-L71)). Con pocos tendederos es lo más simple: la tabla tiene una fila por equipo y solo se proyecta `thingName`. El costo y la duración crecen con el número de tendederos, y una sola invocación cada 5 minutos tendría que revisarlos todos. Con miles de equipos convendría repartir el trabajo: un evento por tendedero (por ejemplo, reglas programadas de EventBridge Scheduler) o un índice de los equipos activos, para no leer los que están dados de baja.

### 2.3 Diagrama de circuito

![Circuito de la práctica 4](../hardware/diagrama.svg)

Conexiones detalladas en [CONEXIONES.md](../hardware/CONEXIONES.md) (sensor de agua y servo, sin cambios desde la P3) y [CONEXIONES_P4.md](../hardware/CONEXIONES_P4.md) (LDR en GPIO35 con divisor y LED en GPIO27 con resistencia). El servo se alimenta desde VIN (5 V del USB) con GND común. Foto del montaje: [montajeP4.jpeg](../referencias/montajeP4.jpeg).

### 2.4 Diagrama de clases del objeto inteligente

```mermaid
classDiagram
    class SensorAgua { +iniciar() +leerRaw() int +detectar() bool }
    class SensorLuz { +iniciar() +instalado() bool +leerRaw() int +nivel() long +actualizar() int +estado() int }
    class CalibracionSensor { +iniciar() +aplicar() bool +caducar() +umbralSeco() int +umbralAgua() int +estado() EstadoCalibracion }
    class ConfiguracionOperacion { +iniciar() +modo() Modo +minutosReexponer() int +aplicarModo() bool +aplicarMinutos() bool }
    class LogicaEdge { +evaluarR1()$ Posicion +evaluarR5()$ Posicion +aceptarOrden()$ bool +resolverOrigen()$ Origen }
    class ServoTendedero { +iniciar() bool +solicitar(Posicion) +destino() Posicion +estimada() Posicion }
    class LuzLed { +iniciar() +aplicar(Luz) bool +estado() Luz }
    class ClienteShadow { +iniciar() bool +atender() +tomarOrden() bool +tomarConfiguracion() bool +tomarOrdenLuz() bool +tomarPedidoCalibracion() bool +reportar() +publicarDecisionEdge() +publicarDecisionLuz() }
    LogicaEdge --> ConfiguracionOperacion
    LogicaEdge --> ServoTendedero
    CalibracionSensor --> SensorAgua
    ClienteShadow --> ServoTendedero
    ClienteShadow --> LuzLed
    ClienteShadow --> ConfiguracionOperacion
    ClienteShadow --> CalibracionSensor
```

Código: [firmware/include/](../firmware/include) y [firmware/src/Tendedero.cpp](../firmware/src/Tendedero.cpp).

### 2.5 Diagrama de clases (módulos) de las Lambdas

```mermaid
classDiagram
    class LambdaAlexa {
      <<lambda_function.py>>
      +LaunchRequestHandler
      +VincularThingIntentHandler
      +ListarTendederosIntentHandler
      +ConsultarAgua / Posicion / Modo / Luz / Calibracion
      +Exponer / Resguardar / CambiarModo / ConfigurarEspera / Luz / Calibrar
      +RepositorioVinculaciones
      +ClienteShadow
    }
    class Almacenamiento {
      <<almacenamiento/lambda_function.py>>
      +lambda_handler(event)
      +validar_reported(reported)
      +validar_base(event)
      +item_lectura(thing, reported, ts)
      +items_eventos(anterior, actual)
    }
    class Logica {
      <<logica/lambda_function.py>>
      +lambda_handler(event)
      +movimientos_previos(thing, ts)
      +duplicar_espera(thing)
    }
    class Supervisor {
      <<supervisor/lambda_function.py>>
      +lambda_handler(event)
      +things()
      +ultimos(thing, prefijo, n)
      +guardar_alerta(thing, tipo)
      +revisar_r3(thing, ahora)
      +revisar_r2(thing, reported, ahora)
    }
```

Cada Lambda es un módulo funcional con `lambda_handler(event, context)` y funciones puras para validar y decidir, separadas del acceso a AWS. Código: [lambda/](../lambda).

### 2.6 Secuencia: consulta del sensor

```mermaid
sequenceDiagram
    actor U as Usuario
    participant A as Alexa
    participant L as Lambda Alexa
    participant V as DynamoDB vinculaciones
    participant S as Shadow
    U->>A: "hay agua en el sensor"
    A->>L: ConsultarAguaIntent + userId
    L->>V: Query userId
    V-->>L: tendedero-inteligente (terraza)
    L->>S: GetThingShadow
    S-->>L: reported.agua_detectada = false
    L-->>A: "El sensor no detecta agua."
    A-->>U: respuesta
```

### 2.7 Secuencia: comando sobre el actuador

```mermaid
sequenceDiagram
    actor U as Usuario
    participant A as Alexa
    participant L as Lambda Alexa
    participant S as Shadow
    participant E as ESP32
    U->>A: "expón el tendedero"
    A->>L: ExponerTendederoIntent
    L->>S: GetThingShadow (modo, agua, oscuro)
    alt automático y con agua o de noche
        L-->>A: rechazo explicado
    else permitido
        L->>S: desired {posicion: expuesto, origen: voz}
        L-->>A: "He solicitado que el tendedero quede expuesto"
        S->>E: delta posicion = expuesto
        E->>E: servo a expuesto (≈1,9 s)
        E->>S: reported {posicion: expuesto, origen: voz}
    end
```

### 2.8 Secuencia: almacenamiento de un dato

```mermaid
sequenceDiagram
    participant E as ESP32
    participant S as Shadow
    participant R1 as Regla tendedero_lecturas
    participant R2 as Regla tendedero_cambios
    participant L as Lambda almacenamiento
    participant H as tendedero_historico
    E->>S: update reported
    S->>R1: update/accepted
    S->>R2: update/documents (anterior, actual)
    R1->>L: {reported, thingName, ts}
    L->>L: validar rangos y tipos
    alt inválido
        L-->>L: descartar y registrar en CloudWatch
    else válido
        L->>H: PutItem lectura#fecha (+ ts_iot, ts_guardado, ttl)
    end
    R2->>L: {anterior, actual, thingName, ts}
    L->>H: PutItem evento#fecha#campo por cada cambio (con origen)
```

### 2.9 Secuencias de las reglas automáticas

**R1 y R5 (Edge), con y sin conexión:**

```mermaid
sequenceDiagram
    participant Sen as Sensores
    participant E as ESP32 LogicaEdge
    participant Sv as Servo
    participant S as Shadow
    Sen->>E: agua = 1 (R1) o noche confirmada 5 min (R5)
    E->>E: modo automático y expuesto
    E->>Sv: resguardar (≈1,0 s)
    alt con conexión
        E->>S: desired {resguardado, edge} + reported
    else sin conexión
        E->>E: guarda la decisión pendiente
        Note over E,S: al reconectar, descarta el desired viejo<br/>y publica primero su decisión
    end
```

**R2 y R3 (Nube, programadas):**

```mermaid
sequenceDiagram
    participant EB as EventBridge (5 min)
    participant SP as Lambda supervisor
    participant H as tendedero_historico
    participant S as Shadow
    participant E as ESP32
    EB->>SP: invocación
    SP->>H: Query última lectura
    alt sin lectura hace ≥ 5 min (R3)
        SP->>H: PutItem alerta#fecha#sin_reporte
    end
    SP->>S: GetThingShadow
    SP->>H: Query último evento de agua
    alt automático, resguardado por edge, sin agua ≥ espera y con luz (R2)
        SP->>S: desired {posicion: expuesto, origen: nube}
        S->>E: delta
        E->>S: reported expuesto, origen nube
    end
```

**R4 (Nube, por evento):**

```mermaid
sequenceDiagram
    participant S as Shadow
    participant R as Regla tendedero_movimientos
    participant L as Lambda lógica
    participant H as tendedero_historico
    S->>R: cambio de posición en automático
    R->>L: {anterior, actual, thingName, ts}
    L->>H: Query eventos de posición de la última hora
    alt más de 6 movimientos
        L->>S: desired.minutos_reexponer × 2 (tope 240)
        L->>H: PutItem alerta#fecha#exceso_movimientos
    end
```

### 2.10 Lógica de control: estados y ubicación de cada regla

```mermaid
stateDiagram-v2
    [*] --> Automatico
    Automatico --> Manual: voz "modo manual"
    Manual --> Automatico: voz "modo automático"
    state Automatico {
        [*] --> Expuesto_A
        Expuesto_A --> Resguardado_A: R1 agua (Edge) / R5 noche (Edge) / voz
        Resguardado_A --> Expuesto_A: R2 sin agua ≥ espera y con luz (Nube) / voz si seco y de día
    }
    state Manual {
        [*] --> Expuesto_M
        Expuesto_M --> Resguardado_M: voz
        Resguardado_M --> Expuesto_M: voz
    }
```

| Regla | Ubicación | Condición → acción | Justificación |
|---|---|---|---|
| R1 | Edge | Automático + agua → resguardar | Urgente (1,03 s de media), datos locales, debe funcionar sin Internet |
| R5 | Edge | Automático + noche confirmada 5 min → resguardar | Datos locales y funciona sin Internet; la confirmación evita que una nube cuente como noche |
| R2 | Nube | Automático + resguardado por el Edge + sin agua durante `minutos_reexponer` + luz → exponer | Usa el histórico de lluvia aunque el ESP32 se reinicie; no es urgente; la condición puede cambiar (p. ej. pronóstico) sin reprogramar el objeto |
| R3 | Nube | Sin reporte 5 min → alerta `sin_reporte` | El objeto no puede reportar su propia desconexión |
| R4 | Nube | > 6 movimientos en 1 h → duplica la espera y registra alerta | Necesita el histórico de movimientos |

**Convivencia de la voz con la lógica automática.** En modo `manual` la voz siempre manda y ninguna regla mueve el brazo. En modo `automatico`, «resguardar» siempre se cumple; «exponer» se rechaza con una explicación si hay agua o es de noche (Alexa 19 y 24), y si una orden llegara igual, el ESP32 la rechaza y reescribe su decisión con origen `edge`. R2 no deshace un resguardo pedido por voz (solo actúa si `origen = edge`). La luz no tiene regla automática, así que no hay conflicto. Detalle: [CONTRATO.md](practica4/CONTRATO.md#convivencia-de-la-voz-con-la-lógica-automática).

### 2.11 Especificación del documento Shadow

| Atributo | Tipo | Valores | Escribe | Uso |
|---|---|---|---|---|
| `desired.posicion` / `reported.posicion` | string | `expuesto`, `resguardado` | Alexa, supervisor (R2), ESP32 (R1, R5) / ESP32 | Orden y estado del brazo |
| `desired.origen` / `reported.origen` | string | `voz`, `nube`, `edge` | Quien escribe la posición / ESP32 | Origen del movimiento (RF12) |
| `desired.modo` / `reported.modo` | string | `manual`, `automatico` | Alexa / ESP32 (persistido en NVS) | Modo de operación (RF14) |
| `desired.minutos_reexponer` / `reported...` | entero | 15–240 (inicial 30) | Alexa, R4 / ESP32 | Parámetro de R2 (RF14) |
| `desired.led` / `reported.led` | string | `encendido`, `apagado` | Alexa / ESP32 | Luz para recoger la ropa |
| `reported.origen_led` | string | `voz`, `edge` | ESP32 | `edge` = apagado automático a los 10 min |
| `desired.calibracion_solicitada` | objeto | `{condicion: seco|mojado, id}` | Alexa | Pedido de calibración |
| `reported.calibracion` | objeto | `{umbral_seco, umbral_agua, estado}` | ESP32 | Resultado: `fabrica`, `aplicada`, `rechazada`, `caducada` |
| `reported.agua_detectada` | booleano | `true`, `false` | ESP32 | Consulta de Alexa, R1, R2 |
| `reported.lectura_adc` | entero | 0–4095 | ESP32 | Lectura cruda del sensor de agua |
| `reported.nivel_luz` | entero | 0–100 % | ESP32 | Luz ambiente normalizada (reporte B) |
| `reported.oscuro` | booleano | `true`, `false` | ESP32 | Noche confirmada (R5, R2) |

Uso de las secciones: `desired` lo escriben Alexa y la Nube (y el ESP32 para fijar las decisiones del Edge, de modo que un `desired` viejo no las deshaga); `reported` solo el ESP32; el `delta` lo aplica el ESP32 al conectar (GET) y en cada cambio. Especificación completa y reglas del `delta`: [CONTRATO.md](practica4/CONTRATO.md#documento-shadow).

### 2.12 Modelo de datos de DynamoDB

| Tabla | Clave de partición | Clave de ordenamiento | Índices | TTL | Capacidad |
|---|---|---|---|---|---|
| `tendedero_vinculaciones` | `userId` (S) | `thingName` (S) | — | — | Bajo demanda |
| `tendedero_dispositivos` | `thingName` (S) | — | GSI `codigoVinculacion-index` (`codigoVinculacion`) | — | Bajo demanda |
| `tendedero_historico` | `thingName` (S) | `sk` (S) | — | `ttl` (N, epoch s) | Aprovisionada 2/2 |

Ítems del histórico:

| Tipo | `sk` | Atributos | TTL |
|---|---|---|---|
| Lectura | `lectura#<ISO-8601 UTC>` | `lectura_adc` (N), `agua_detectada` (BOOL), `nivel_luz` (N), `oscuro` (BOOL), `ts_dispositivo`, `ts_iot`, `ts_guardado` (N, ms) | 30 días |
| Evento | `evento#<fecha>#<cambio>` (`posicion`, `agua`, `luz`, `modo`, `led`) | Nuevo valor, `origen`; los de posición guardan además `agua_detectada` y `oscuro` | 365 días |
| Alerta | `alerta#<fecha>#sin_reporte` o `#exceso_movimientos` | Detalle (`ultima_lectura`, `movimientos`) | 365 días |

| Patrón de acceso | Operación |
|---|---|
| Lecturas de un tendedero en un rango de fechas | `Query thingName = X AND sk BETWEEN lectura#desde AND lectura#hasta` |
| Eventos de un tendedero en un rango | `Query sk BETWEEN evento#desde AND evento#hasta` |
| Movimientos de la última hora (R4) | `Query sk > evento#<hace 1 h>` filtrando `cambio = posicion` |
| Último evento de agua (R2) y última lectura (R3) | `Query` descendente con `Limit` |
| Alertas de un tendedero | `Query sk BEGINS_WITH alerta#` |
| Tendederos de un usuario | `Query tendedero_vinculaciones userId = U` |
| Tendedero por código de la etiqueta | `Query` en `codigoVinculacion-index` |

No hacen falta índices en el histórico porque todos los reportes son de un tendedero en un rango de fechas. Definiciones: [aws/tendedero-historico.table.json](../aws/tendedero-historico.table.json), [aws/dynamodb-table.template.json](../aws/dynamodb-table.template.json), [aws/dynamodb-dispositivos.template.json](../aws/dynamodb-dispositivos.template.json).

### 2.13 Reglas de AWS IoT

| Regla | SQL | Acción |
|---|---|---|
| `tendedero_lecturas` | `SELECT state.reported AS reported, topic(3) AS thingName, timestamp() AS ts FROM '$aws/things/+/shadow/update/accepted' WHERE NOT isUndefined(state.reported)` | Lambda `tendedero_almacenamiento` (lectura) |
| `tendedero_cambios` | `SELECT current.state.reported AS actual, previous.state.reported AS anterior, topic(3) AS thingName, timestamp() AS ts FROM '$aws/things/+/shadow/update/documents' WHERE NOT isUndefined(current.state.reported)` | Lambda `tendedero_almacenamiento` (eventos) |
| `tendedero_movimientos` | `SELECT current.state.reported AS actual, previous.state.reported AS anterior, topic(3) AS thingName, timestamp() AS ts FROM '$aws/things/+/shadow/update/documents' WHERE previous.state.reported.posicion <> current.state.reported.posicion AND current.state.reported.modo = 'automatico'` | Lambda `tendedero_logica` (R4) |

`tendedero_cambios` no filtra en el SQL: la Lambda compara los documentos, porque comparar en el SQL perdía el primer valor de un campo ausente en el documento anterior. Definiciones: [aws/reglas/](../aws/reglas). Cada regla invoca su Lambda mediante un permiso basado en recursos (`lambda:InvokeFunction` para `iot.amazonaws.com`), sin rol propio.

### 2.14 Diseño de la Skill de Alexa

- **Invocación:** `tendedero inteligente` · idioma `es-MX` · endpoint: Lambda `tendedero-inteligente-alexa` (`us-east-2`).
- **Tipos propios:** `NombreTendedero` (patio, terraza, azotea…), `CondicionSensor` (seco / mojado), `Modo` (manual / automático).

| Intent | Slots | Frases de ejemplo |
|---|---|---|
| `VincularThingIntent` | `codigo` (AMAZON.NUMBER, con confirmación), `nombre` | «vincula mi tendedero con el código {codigo}» |
| `DesvincularThingIntent` | `nombre` | «desvincula mi tendedero» |
| `ListarTendederosIntent` | — | «qué tendederos tengo» |
| `ConsultarAguaIntent` | `nombre` | «hay agua en el sensor», «está lloviendo» |
| `ExponerTendederoIntent` / `ResguardarTendederoIntent` | `nombre` | «expón la ropa», «resguarda el tendedero del patio» |
| `ConsultarPosicionIntent` | `nombre` | «cómo está el tendedero» (con el motivo) |
| `CambiarModoIntent` | `modo`, `nombre` | «activa el modo automático» |
| `ConsultarModoIntent` | `nombre` | «en qué modo está» (modo y espera) |
| `ConfigurarEsperaIntent` | `minutos` (AMAZON.NUMBER), `nombre` | «espera {minutos} minutos para volver a exponer» |
| `CalibrarSensorIntent` / `ConsultarCalibracionIntent` | `condicion`, `nombre` | «calibra el sensor seco», «cómo está la calibración» |
| `EncenderLuzIntent` / `ApagarLuzIntent` / `ConsultarLuzIntent` | `nombre` | «enciende la luz», «cómo está la luz» |
| Integrados | — | Ayuda, cancelar, parar, fallback |

Con varios tendederos y sin nombre en la frase, la Lambda responde `Dialog.ElicitSlot` («¿En cuál tendedero?») y cumple la orden sin repetirla. Modelo: [alexa/interaction-model-es-MX.json](../alexa/interaction-model-es-MX.json); guía: [ALEXA.md](practica4/ALEXA.md).

### 2.15 Diseño de reportes (mockups)

Cuatro reportes para decisiones del usuario, con la consulta de DynamoDB de cada elemento en [MOCKUPS.md](practica4/MOCKUPS.md) ([HTML interactivo](practica4/mockups/reportes.html)):

| Reporte | Decisión que apoya | Datos y consulta |
|---|---|---|
| [A. Secado de la semana](practica4/mockups/reporte-a.png) | ¿La ropa recibió suficiente sol? | Eventos de posición y de luz de 7 días (`sk BETWEEN evento#…`); horas = diferencia entre eventos |
| [B. Mejor momento para tender](practica4/mockups/reporte-b.png) | ¿A qué hora tender? | Eventos de agua y `nivel_luz` de las lecturas de 30 días, agrupados por hora |
| [C. Protección](practica4/mockups/reporte-c.png) | ¿Puedo confiar en el modo automático? | Eventos de posición con `origen`, `agua_detectada` y `oscuro` |
| [D. Estado del equipo](practica4/mockups/reporte-d.png) | ¿Hay que revisar el Wi-Fi o la espera? | Alertas `sin_reporte` y `exceso_movimientos`, movimientos por día, deriva de `lectura_adc` |

---

## 3. Desarrollo e implementación

### 3.1 Estructura del código

| Módulo | Contenido |
|---|---|
| [firmware/src/Tendedero.cpp](../firmware/src/Tendedero.cpp) | Programa principal no bloqueante: lee sensores, evalúa R1/R5, aplica el `delta`, publica reportes por evento y cada 60 s, apaga el LED a los 10 min y reintenta la asociación Wi-Fi si el punto de acceso desaparece |
| [firmware/include/LogicaEdge.h](../firmware/include/LogicaEdge.h) | Reglas R1 y R5 como funciones puras (probadas en el host: [tests/firmware_host/](../tests/firmware_host)) |
| [firmware/include/CalibracionSensor.h](../firmware/include/CalibracionSensor.h) | Referencias seco / mojado en NVS, cálculo y validación de umbrales |
| [firmware/src/ClienteShadow.cpp](../firmware/src/ClienteShadow.cpp) | MQTT TLS, GET del Shadow al conectar, `delta`, publicación de `reported` y de las decisiones del Edge |
| [lambda/lambda_function.py](../lambda/lambda_function.py) | Backend de la Skill (ASK SDK): vinculación por código, varios tendederos, órdenes con validación de conflictos |
| [lambda/almacenamiento/](../lambda/almacenamiento/lambda_function.py) | Validación de rangos y tipos, descarte, lecturas y eventos con origen |
| [lambda/logica/](../lambda/logica/lambda_function.py) | R4 |
| [lambda/supervisor/](../lambda/supervisor/lambda_function.py) | R2 y R3 |

**Fragmentos clave.**
- *Reglas del Edge como funciones puras.* [`LogicaEdge::evaluarR1`, `evaluarR5` y `aceptarOrden`](../firmware/include/LogicaEdge.h#L25-L37) reciben el modo, el agua, la noche y la posición, y devuelven la decisión, sin leer pines ni red. Por eso se prueban en la PC ([tests/firmware_host/test_logica_edge.cpp](../tests/firmware_host/test_logica_edge.cpp)). El programa principal las evalúa tras cada lectura en [`aplicarReglasEdge`](../firmware/src/Tendedero.cpp#L170-L175).
- *Decisión del Edge escrita en `desired`.* Cuando R1 o R5 mueven el brazo, [`resguardarPorRegla`](../firmware/src/Tendedero.cpp#L162-L167) publica `desired = {resguardado, edge}`. Sin eso, el `desired` anterior (por ejemplo, «expuesto» por voz) generaría un `delta` que deshace la protección.
- *Decisión tomada sin conexión.* Si no hay red, [`publicarDecisionEdge`](../firmware/src/ClienteShadow.cpp#L325-L329) la guarda como pendiente. Al reconectar, el GET del Shadow se aplica y la decisión pendiente se envía antes de aceptar órdenes nuevas ([ClienteShadow.cpp, caso `Get`](../firmware/src/ClienteShadow.cpp#L423-L437)); así una orden vieja no saca la ropa mojada (verificado en §4.7).
- *Orden rechazada en el objeto.* Si llega «exponer» en automático con agua o de noche, [`atenderOrden`](../firmware/src/Tendedero.cpp#L178-L189) no la cumple y vuelve a escribir su decisión con origen `edge`. La Lambda de Alexa ya la rechaza antes con una explicación ([lambda_function.py](../lambda/lambda_function.py#L505-L510)); el ESP32 es la segunda barrera.
- *Reasociación Wi-Fi.* En la prueba con el hotspot apagado de verdad, el ESP32 quedaba en `WL_IDLE_STATUS` y no volvía solo. Se agregó un reintento cada [`RECONEXION_WIFI_MS = 20 s`](../firmware/include/config.h#L49) en el [paso 1b del `loop`](../firmware/src/Tendedero.cpp#L363-L389).
- *Validación en almacenamiento.* [`validar_reported`](../lambda/almacenamiento/lambda_function.py#L100-L105) conserva solo los campos conocidos y valida cada uno; un valor fuera de rango (por ejemplo, `lectura_adc` fuera de 0..4095) lanza `MensajeInvalido`, y el [`lambda_handler`](../lambda/almacenamiento/lambda_function.py#L168-L184) lo descarta con un aviso en CloudWatch sin guardar nada.
- *R4 sin carrera.* [`movimientos_previos`](../lambda/logica/lambda_function.py#L57-L63) cuenta los movimientos guardados en la hora previa y el [`lambda_handler`](../lambda/logica/lambda_function.py#L86-L90) suma el que trae el mensaje (`+ 1`), porque la Lambda de almacenamiento lo guarda en paralelo y puede no haber terminado. Solo actúa al cruzar el límite (`cantidad == LIMITE + 1`), así no duplica la espera dos veces en la misma hora.
- *R2 respeta la voz.* [`revisar_r2`](../lambda/supervisor/lambda_function.py#L112-L131) solo expone si el resguardo lo pidió el Edge (`origen = edge`), en automático, sin agua durante `minutos_reexponer` y con luz.
- *¿En cuál tendedero?* Con varios tendederos y sin nombre en la frase, la Lambda responde con [`ElicitSlotDirective`](../lambda/lambda_function.py#L334-L344) y conserva el intent con sus demás slots.

### 3.2 Configuraciones en AWS

| Recurso | Configuración | Archivo |
|---|---|---|
| Things | `tendedero-inteligente` (físico, código 483920) y `tendedero-prueba2` (prueba, 715204), certificado X.509 por Thing, región `us-east-2` | [GUIA_AWS.md](practica4/GUIA_AWS.md) |
| Política de AWS IoT | `iot:Connect` con `clientId = ${iot:Connection.Thing.ThingName}`; `Publish`/`Subscribe`/`Receive` solo sobre `$aws/things/${iot:Connection.Thing.ThingName}/shadow/*` | [aws/iot-certificate-policy.template.json](../aws/iot-certificate-policy.template.json) |
| Reglas | 3 reglas de §2.13 | [aws/reglas/](../aws/reglas) |
| Lambdas | 4 funciones, Python 3, un rol por función. El paquete de la Lambda de Alexa no se versiona: lo genera [tools/empaquetar_lambda.py](../tools/empaquetar_lambda.py) con las versiones fijadas en [requirements.txt](../lambda/requirements.txt) | [lambda/](../lambda), [aws/cloudformation/tendedero-p4.yaml](../aws/cloudformation/tendedero-p4.yaml) |
| EventBridge | `rate(5 minutes)` → supervisor | Evidencia [09-eventbridge.jpg](evidencias/p4/aws/09-eventbridge.jpg) |
| DynamoDB | 3 tablas de §2.12, TTL en el histórico | [aws/](../aws) |
| IAM | Un rol por Lambda con permisos sobre recursos concretos | [aws/iam/](../aws/iam), [aws/lambda-iam-policy.template.json](../aws/lambda-iam-policy.template.json) |
| Facturación | Presupuesto *Zero-Spend* con aviso por correo | [13-facturacion.jpg](evidencias/p4/aws/13-facturacion.jpg) |

**Permisos asignados y mínimos.** Las políticas del repositorio ya aplican el mínimo privilegio: cada rol solo tiene las acciones de la tabla de §2.2, sobre ARN concretos de tablas y sobre `thing/tendedero-*`, más `logs:CreateLogStream/PutLogEvents`. La única ampliación es el comodín `tendedero-*` en los Things, que permite agregar tendederos sin editar políticas; en producción se mantendría, porque el prefijo ya limita el alcance. Las reglas no tienen rol: invocan su Lambda con un permiso basado en recursos limitado al ARN de la regla. Ninguna función ni el firmware contienen *access keys*: las Lambdas usan su rol y el ESP32 su certificado.

**Secretos.** `secrets.h`, `calibracion_local.h`, `luz_local.h`, certificados y claves están en `.gitignore`, con plantillas `*.example.h` sin valores reales. Las capturas tienen tapados el número de cuenta y el Skill ID.

### 3.3 Configuraciones en Alexa

Modelo de interacción importado en el JSON Editor y compilado sin errores el 24/11/2026; endpoint de tipo AWS Lambda ARN apuntando a `tendedero-inteligente-alexa`, con disparador Alexa Skills Kit restringido al Skill ID. Evidencias de configuración: capturas 01 a 08 de [evidencias/p4/alexa/](evidencias/p4/alexa/README.md).

---

## 4. Pruebas y validaciones

### 4.1 Plan y método

| Nivel | Qué verifica | Herramienta | Evidencia |
|---|---|---|---|
| Pruebas locales | Lambdas con AWS simulado, lógica Edge en el host, contrato, herramientas | `py -B -m unittest discover -s tests` (151 pruebas) | [tests/](../tests) |
| Skill en el simulador | RF4–RF9, RF14, convivencia voz / automático, varios tendederos | Alexa Developer Console (Development, es-MX) | [evidencias/p4/alexa/](evidencias/p4/alexa/README.md) |
| AWS desde la consola | Lambdas, reglas y almacenamiento de punta a punta | Pestaña Test de Lambda y MQTT test client | [pruebas-aws-consola.md](../resultados_p4/pruebas-aws-consola.md), [evidencias/p4/aws/](evidencias/p4/aws/README.md) |
| ESP32 | Arranque, órdenes, persistencia, frecuencia, calibración, sensor, Edge, luz, reconexión, sin conexión, R3 | `tools/probar_esp32.py`, `tools/grabar_rnf.py` | [resultados_p4/](../resultados_p4) |
| RNF de la Nube | Integridad, latencia, R2, costo | `tools/medir_almacenamiento.py`, `tools/estimar_costo.py` | [07-20-almacenamiento.txt](../resultados_p4/07-20-almacenamiento.txt), [tiempo_respuesta_regla.md](../resultados_p4/tiempo_respuesta_regla.md), [costo.md](../resultados_p4/costo.md) |
| Demostración | Integración completa | Video | [evidencias/p4/demo/](evidencias/p4/demo) |

### 4.2 Skill de Alexa (simulador)

30 de 30 pruebas pasan. Detalle por frase en [evidencias/p4/alexa/README.md](evidencias/p4/alexa/README.md).

| Requisito | Pruebas | Resultado |
|---|---|---|
| RF4 consulta del sensor | 16, 24, 36 | PASA |
| RF5 órdenes (servo y LED) | 18, 25, 30, 31, 35 | PASA |
| RF6 estado de actuadores | 17, 32 | PASA |
| RF7 vinculación por código y persistencia | 12, 13, 15, 33 | PASA |
| RF8 usuario sin vínculo | 11 | PASA |
| RF9 validación y eliminación | 13, 14, 37, 38, 39 | PASA |
| RF14 modo y espera por voz | 20, 21, 22, 23 | PASA |
| Convivencia voz / automático | 19 (noche), 24 (lluvia), 25 (manual) | PASA |
| Calibración | 26–29 | PASA |

### 4.3 Objeto inteligente (ESP32)

| Prueba | Corrida | Resultado |
|---|---|---|
| Arranque, 10 órdenes, persistencia, frecuencia 15 min | [20261124-141828](../resultados_p4/20261124-141828/resumen.md) | 10/10 ciclos; servo media 1857 ms, máx. 2814 ms; frecuencia máx. 61,7 s (n = 15); umbrales conservados tras reinicio |
| Órdenes, otras corridas | [20261121-144455](../resultados_p4/20261121-144455/resumen.md), [20261123-194732](../resultados_p4/20261123-194732/resumen.md) | 10/10 (media 1640 ms, máx. 2495 ms) y 9/10 (media 1829 ms, máx. 2328 ms; una orden sin `delta` por una caída de MQTT). Con las tres corridas: n = 29, media 1,77 s, máx. 2,81 s |
| Calibración seco / mojado / repetición | [20261124-001738](../resultados_p4/20261124-001738/resumen.md) | 4/4 PASA |
| Exactitud del sensor | [20261124-101706](../resultados_p4/20261124-101706/resumen.md) | 19/20 (5,0 %): 10/10 en seco y 9/10 con agua, sin falsos positivos. El único error (observación 14) tuvo `raw = 0`: el agua no llegó a las pistas del sensor, no fue un umbral mal puesto. Las lecturas con agua estuvieron entre 1893 y 2096, muy por encima del umbral de 648 |
| Estabilidad con firmware de producción | [estabilidad-produccion.csv](../resultados_p4/estabilidad-produccion.csv) | 10,6 min sin reinicios |

### 4.4 Lógica automática

| Regla | Corrida | Resultado |
|---|---|---|
| R1 y conflicto con la voz | [20261124-004618](../resultados_p4/20261124-004618/resumen.md) | 7/7: resguarda, escribe `desired` con origen `edge`, rechaza «exponer» en automático, la cumple en manual |
| R1, tiempo de respuesta | Todas las actuaciones de R1 en los logs de [resultados_p4/](../resultados_p4) que empiezan con el sensor seco (10, de 9 sesiones, 3 de ellas sin red) | n = 10: media 1026 ms, mín. 978 ms, máx. 1089 ms, desviación 35 ms (desde la primera lectura con agua hasta el brazo en posición). La decisión se toma en la misma lectura; el resto es el tiempo de asentamiento del servo. Se excluyen 7 actuaciones al arrancar con el sensor ya mojado, que no tienen un instante de inicio |
| R5 | [20261124-104413](../resultados_p4/20261124-104413/resumen.md) | 8/8: resguarda con origen `edge`. Tiempo corregido: **301,1 s** desde que el nivel de luz quedó por debajo del umbral (10:45:25) hasta el brazo en posición; 300,1 s son la confirmación de noche y 1,0 s el movimiento. El resumen del script decía 228,6 s porque contó desde que se presionó Enter, no desde que se tapó el LDR (ver §4.8). Es la única actuación de R5 que empieza de día: las demás ocurrieron al arrancar |
| LED apagado automático | [sesion-bloques-4.csv](../resultados_p4/sesion-bloques-4.csv) | Encendido 01:21:14, apagado `origen=edge` 01:31:14 (10 min exactos) |
| R2 | [tiempo_respuesta_regla.md](../resultados_p4/tiempo_respuesta_regla.md) | Una corrida: expone con origen `nube` 51 s después de cumplir 15 min sin agua. R2 actuó en otras dos sesiones (01:38 y 15:28), pero el ESP32 estuvo sin red entre el fin de la lluvia y la actuación, así que no sirven para medir el tiempo |
| R3 | [20261124-133852](../resultados_p4/20261124-133852/resumen.md) | Alerta `sin_reporte` a los 5,1 min; vuelve a reportar al recuperar la red. Hubo otras dos corridas que no sirven como medición: la de 12:28 vio una alerta de una desconexión anterior (3,5 min), y la de 13:24 tomó la hora del Enter manual (13,7 min) |
| R4, caso negativo | AWS prueba 16 (consola) | Cuenta los movimientos de la última hora sin errores de permisos; con 3 movimientos no actúa |
| R4, caso positivo | [tests/p4/test_logica.py](../tests/p4/test_logica.py) | Solo con pruebas locales: duplica la espera al 7.º movimiento, cuenta el movimiento que trae el mensaje, no vuelve a duplicar en la misma hora, respeta el tope de 240 y no actúa en manual (8 pruebas). **No se verificó en la cuenta de AWS ni con el ESP32**: el bloque de 10 órdenes del 24/11 corrió en modo manual (el log muestra `modo=manual minutos_reexponer=45`) y la regla `tendedero_movimientos` solo se dispara en automático |

### 4.5 Almacenamiento (RF10–RF12)

| Prueba | Resultado |
|---|---|
| Regla de lecturas por MQTT (AWS 18) | 1 lectura sin posición ni modo |
| Regla de cambios (AWS 19) | Lectura + evento de agua + evento de posición con `origen = edge`; también disparó R4 |
| Mensaje inválido (AWS 15 y 20) | `lectura_adc = 9999` descartado, registrado en CloudWatch |
| Integridad y latencia, 16,3 min con el ESP32 ([07-21-almacenamiento-uno-a-uno.txt](../resultados_p4/07-21-almacenamiento-uno-a-uno.txt), [lecturas.csv](../resultados_p4/lecturas-almacenamiento.csv)) | 38 de 38 reportes con su lectura; latencia media 0,9 s, máx. 2,0 s |

**Integridad: el aviso de 38 reportes y 39 lecturas.** La primera medición ([07-20-almacenamiento.txt](../resultados_p4/07-20-almacenamiento.txt)) comparaba totales y avisó: «hay más lecturas que reportes aceptados». Ese aviso no se discutió en la entrega. Para resolverlo se cruzó cada reporte con su lectura:

- Cada línea `[SHADOW] reported aceptado` del log tiene la hora de la PC; cada lectura tiene `ts_iot`, la hora en que la regla recibió el mensaje. Se emparejaron en orden con una tolerancia de 3 s.
- Los **38 reportes tienen su lectura** (diferencia media de 1,3 s, máxima de 2,5 s).
- La **lectura 39** (`lectura#2026-11-24T18:34:52.323`) llegó 8,6 s después de que se cerró el log, a las 14:34:43 (hora de Bolivia). El script incluye 10 s de margen al final de la ventana para las lecturas en tránsito, y ese reporte cayó dentro.
- Como control, el reloj del ESP32 da el mismo emparejamiento: dentro de cada arranque, `ts_dispositivo` menos el `ms` de cada línea «aceptado» varía menos de 1,4 s.

La integridad es del 100 % y ahora está contada uno a uno: `tools/medir_almacenamiento.py` cruza cada reporte con su lectura, no compara totales, y lista las lecturas sin reporte con su causa ([07-21-almacenamiento-uno-a-uno.txt](../resultados_p4/07-21-almacenamiento-uno-a-uno.txt)). Así una lectura de más ya no puede tapar un reporte perdido (prueba nueva en [tests/test_tools.py](../tests/test_tools.py)). **Límite:** la ventana es de 16,3 min y 38 reportes. Con esa muestra, un reporte perdido bajaría la integridad al 97,4 %, por debajo del objetivo; para afirmar ≥ 99 % con margen hace falta una ventana de al menos 2 horas (más de 120 reportes).

### 4.6 Costo

`tools/estimar_costo.py` con 1 tendedero, respaldo cada 60 s, 20 eventos y 10 órdenes por día: 88 500 mensajes (17,7 % de la capa gratuita), 131 400 reglas disparadas (52,6 %), 97 140 invocaciones de Lambda (9,7 %). Detalle en [costo.md](../resultados_p4/costo.md).

### 4.7 Reconexión y operación sin conexión

| Prueba | Evidencia | Resultado |
|---|---|---|
| Reconexión con orden pendiente (`wifi_off`) | [20261124-015854](../resultados_p4/20261124-015854/resumen.md) | Reconecta en 5,9 / 7,1 / 6,5 s. El intento 3 aplica la orden pendiente. El 1 se hizo en automático con el sensor mojado: R1 prevaleció sobre la orden, como está diseñado |
| R1 sin red (`wifi_off`) | [20261124-020713/log.csv](../resultados_p4/20261124-020713/log.csv) | `wifi_off` 02:07:47 → `[EDGE] R1 … resguardando` 02:07:51 y servo `origen=edge` sin red; al volver publica la decisión pendiente (7,6 s) y el `desired` viejo no saca la ropa |
| Hotspot apagado de verdad | [sesion-ap-apagado-2.csv](../resultados_p4/sesion-ap-apagado-2.csv) | `ap_off` 15:07:16 → R1 resguarda sin red 15:08:00. Al encender el hotspot el ESP32 no se reasociaba (defecto); corregido con la reasociación cada 20 s: Wi-Fi 15:17:19, Shadow recuperado 15:17:54 y decisión del Edge publicada |

### 4.8 Errores encontrados y análisis

| Problema | Causa | Tratamiento |
|---|---|---|
| Reconexión real fallaba con el hotspot apagado | `setAutoReconnect` deja la estación en `WL_IDLE_STATUS` | Reasociación explícita cada 20 s en el firmware |
| R5 fallaba en algunas corridas (01:53, 10:34) | El ESP32 arrancó con poca luz y la primera lectura lo clasificó como noche | Las pruebas arrancan con luz sobre el LDR; mejora recomendada en §7 |
| 1 de 10 órdenes sin `delta` (23/11) | Caída breve de MQTT en ese instante | Repetido el 24/11: 10/10 |
| Intervalo de 134,5 s (21/11) | Caída de MQTT con reconexión en 11 s | La prueba separa los intervalos con caída; R3 tolera 5 min |
| Sensor 10 % de error (00:16) | Umbrales previos a la calibración | Tras recalibrar: 5,0 % |
| R3 a 13,7 min en una corrida | La hora se tomó al Enter manual, no al ver la alerta | Repetido: 5,1 min |
| Reconexión intento 2: `delta` sin posición | La orden pendiente no quedó en `desired.posicion` antes del corte | Intento 3 con la orden confirmada en el Shadow: PASA |
| R5 informado como 228,6 s en la entrega | El script empieza a contar desde la primera lectura oscura **después del Enter**; el LDR se tapó unos 70 s antes | Recalculado desde el log: 301,1 s (§4.4). `probar_esp32.py luz` ahora cuenta desde la primera lectura oscura después del aviso |
| La integridad comparaba totales (38 frente a 39) | `medir_almacenamiento.py` contaba filas; una lectura posterior al cierre del log quedó dentro del margen | Cruce uno a uno: 38/38; el script ahora empareja y explica las lecturas de más (§4.5) |
| R4 no se disparó con el ESP32 | El bloque de 10 órdenes corrió en modo manual y con espera de 45 min; la regla `tendedero_movimientos` filtra `modo = automatico` | Caso positivo verificado solo con pruebas locales; queda pendiente en el equipo (§4.9) |
| Observación 14 del sensor clasificada como seco | `raw = 0`: el agua no tocó las pistas del sensor | Se informa como error (19/20); no se descarta la observación |

### 4.9 Alcance estadístico de las mediciones

Varias reglas se midieron pocas veces. La tabla dice cuántas veces y si eso alcanza para afirmar el valor declarado. «Media» solo se usa donde hay más de una medición.

| Medición | n | Resultado | ¿Alcanza? | Para confirmarlo |
|---|---|---|---|---|
| R1 (agua → brazo resguardado) | 10 | Media 1026 ms, máx. 1089 ms, desv. 35 ms | Sí: la variación es pequeña y el máximo está lejos de 2,5 s | — |
| Orden → servo | 29 | Media 1,77 s, máx. 2,81 s | Sí | — |
| R5 (noche → brazo resguardado) | 1 | 301,1 s | No: es una sola actuación | 5 corridas con `probar_esp32.py luz` (ya corregido: cuenta desde que se tapa el LDR) |
| R2 (condición → brazo expuesto) | 1 | 51 s | No: el valor esperado va de 0 a 5 min según la fase del supervisor | 5–10 corridas; anotar la hora del evento de agua en DynamoDB y la línea `origen=nube` del log |
| R3 (sin reporte → alerta) | 1 válida | 5,1 min | No | 5 corridas con `probar_esp32.py r3 --thing`, que busca la alerta en DynamoDB y descarta las viejas |
| R4 (7.º movimiento → espera × 2) | 0 en el equipo | Solo pruebas locales | No | En automático, con espera de 15 min, 7 órdenes en una hora; ver `alerta#…#exceso_movimientos` |
| Exactitud del sensor | 20 | 1 error (5,0 %); IC 95 %: 0,9–23,6 % | No: con 20 observaciones el error real podría ser mayor al 5 % | Al menos 100 observaciones, mitad secas y mitad mojadas |
| Integridad | 38 | 38/38 | En el límite: un reporte perdido daría 97,4 % | Ventana de ≥ 2 h y contador `seq` en cada reporte |

Las reglas con una sola medición cumplen el valor declarado en esa corrida, y su diseño acota el resultado (R5: confirmación fija de 300 s; R2 y R3: período de 5 min del supervisor). Pero una corrida no muestra la variación, así que el informe no las presenta como medias.

---

## 5. Resultados

| Indicador | Valor |
|---|---|
| Pruebas locales | 151 (todas pasan; 15 se omiten en esta PC porque falta `pyyaml` o `g++`) |
| Skill en el simulador | 30/30 |
| AWS desde la consola | 25/25 |
| Integridad / latencia del almacenamiento | 38/38 reportes cruzados uno a uno / máx. 2,0 s (media 0,9 s) |
| Respuesta Edge (R1 / R5) | R1: media 1,03 s, máx. 1,09 s (n = 10) / R5: 301,1 s (n = 1) |
| Respuesta Nube (R2 / R3) | 51 s (n = 1) / 5,1 min (n = 1) |
| Orden → servo | Media 1,77 s, máx. 2,81 s (n = 29) |
| Frecuencia de reporte | Máx. 61,7 s |
| Reconexión | 5,9–7,1 s (con `wifi_off`); ~35 s Wi-Fi → Shadow tras el corte real |
| Costo | USD 0,21–1,37 / mes; 53 % del límite gratuito de reglas |

**Datos almacenados en DynamoDB.** En la ventana de 16,3 min se guardaron 39 lecturas de `tendedero-inteligente` (38 de la ventana y 1 en tránsito al cerrarla) ([lecturas.csv](../resultados_p4/lecturas-almacenamiento.csv)); el histórico contiene además eventos de agua y posición con su origen (`edge`, `voz`, `nube`) y alertas `sin_reporte` de R3 ([03](evidencias/p4/aws/03-historico-lecturas.jpg), [04](evidencias/p4/aws/04-historico-eventos.jpg), [05](evidencias/p4/aws/05-historico-alertas.jpg), [25](evidencias/p4/aws/25-historico-lectura-y-eventos.jpg)).

**Análisis Edge / Nube.** Las reglas que protegen la ropa (R1, R5) quedaron en el Edge. R1 respondió en 1,03 s de media en 10 actuaciones, 3 de ellas sin red; si R1 dependiera de la Nube, la respuesta sumaría la regla, la Lambda y el `delta` (≈2–3 s) y no funcionaría sin Internet. R2 en la Nube tarda hasta 5 min por el período del supervisor (51 s medidos), lo que es aceptable porque exponer la ropa un poco tarde no la daña, y a cambio usa el histórico y se puede cambiar sin reprogramar. R3 solo puede estar en la Nube. El precio de la Nube es costo de invocaciones, y la mayor parte del consumo son las reglas de almacenamiento, no la lógica.

**Discusión de los resultados.**

- *Lo que está bien medido.* R1 y las órdenes de voz tienen suficientes repeticiones: su variación es pequeña (desviación de 35 ms en R1) y sus máximos quedan lejos de los límites declarados. La latencia de almacenamiento (máximo 2,0 s frente a 5 s) también deja margen.
- *Lo que cumple, pero con poca evidencia.* R2, R3 y R5 se midieron una vez. Sus valores son coherentes con el diseño, porque el tiempo lo fija una espera conocida (300 s de confirmación de noche, 5 min del supervisor), pero no muestran la variación. La exactitud del sensor y la integridad están justo en el límite y con muestras chicas: un solo error más las dejaría fuera del objetivo.
- *Lo que no se verificó en el equipo.* R4 solo se probó en positivo con pruebas locales. La corrida que debía dispararla usó modo manual, y la regla de AWS IoT, correctamente, no se ejecutó.
- *Lo que se corrigió al revisar.* El tiempo de R5 (228,6 → 301,1 s) y la integridad (de comparar totales a cruzar uno a uno). Las dos correcciones salieron de leer los logs completos y las advertencias de las propias herramientas, no solo los resúmenes.

---

## 6. Conclusiones

- El sistema cumple RF1–RF15: el tendedero se protege solo de la lluvia y de la noche, vuelve a exponer la ropa cuando corresponde, guarda un histórico consultable por tendedero y se controla por voz con modo y parámetros ajustables.
- Repartir la lógica según la urgencia funcionó: lo que protege la ropa está en el Edge y sigue operando sin Internet; lo que necesita histórico o no puede detectar el objeto está en la Nube.
- Separar almacenamiento y lógica en reglas y Lambdas distintas dio permisos mínimos por función y redujo invocaciones: R4 solo se ejecuta con cambios de posición.
- Modelar el histórico a partir de los reportes (y no de los mensajes) permitió resolver todos los patrones de acceso con una sola tabla, sin índices secundarios y con TTL para limitar el volumen.
- Las pruebas con el equipo real encontraron defectos que la simulación no mostraba (reasociación Wi-Fi tras un corte real, arranque en modo noche); el primero ya está corregido.
- R1 y las órdenes de voz están medidas con suficientes repeticiones. R2, R3 y R5 cumplen en la única corrida, R4 solo se verificó con pruebas locales, y la exactitud del sensor y la integridad están en el límite con muestras chicas. Afirmar esos valores con confianza exige repetir las mediciones (§4.9).
- Las herramientas de medición deben leerse completas: el aviso de 38 frente a 39 y el inicio del cronómetro de R5 cambiaban la lectura de los resultados.
- Con un tendedero, el consumo queda dentro de la capa gratuita y el costo estimado es menor a USD 1,40 al mes.

## 7. Recomendaciones

- **Arranque del LDR:** no decidir día / noche con la primera lectura; esperar unos segundos de lecturas estables, como ya se hace para confirmar la noche.
- **R2 más rápida:** reducir el período del supervisor (p. ej. 1 min) o disparar R2 con el evento de agua = `false` y un temporizador, si el usuario necesita una respuesta menor a 5 min.
- **Datos sin conexión:** guardar en el ESP32 los cambios de estado mientras no hay red y enviarlos al reconectar, para no perder eventos del histórico.
- **Aprovisionamiento:** usar Fleet Provisioning para dar de alta tendederos sin crear certificados a mano, y un botón físico para habilitar la vinculación unos minutos (prueba de posesión).
- **Hacia un uso real:** tira LED de 12 V, servo o motor con más torque y caja estanca; pronóstico del clima como dato externo de R2; notificaciones de Alexa cuando R3 detecta una desconexión; implementar los reportes de los mockups como panel web.
- **Escala:** con muchos tendederos, pasar el histórico a capacidad bajo demanda, agregar un proceso de agregación diaria para los reportes globales y reemplazar el `Scan` del supervisor por un evento programado por tendedero o un índice de equipos activos (§2.2).
- **Repetir las mediciones de las reglas:** R1, R2, R3 y R5 al menos 5–10 veces cada una, informando media y máximo; R4 en el equipo, en modo automático. El plan está en la §4.9.
- **Contar la integridad por identificador:** agregar un contador `seq` a cada reporte del ESP32 y guardarlo en la lectura, para cruzar reportes y lecturas sin depender de los relojes; y medir en una ventana de al menos 2 horas.
- **Exactitud del sensor:** al menos 100 observaciones, y revisar en cada observación con agua que la gota cubra las pistas (el único error tuvo `raw = 0`).
- **Herramientas de prueba:** tratar los avisos de los scripts como fallas hasta explicarlos. Ya se corrigieron dos: `probar_esp32.py luz` cuenta desde que se tapa el LDR, y `medir_almacenamiento.py` cruza reportes y lecturas uno a uno.
- **Repositorio:** no versionar binarios. El ZIP de la Lambda se quitó y se genera con `tools/empaquetar_lambda.py`; `*.zip` está en `.gitignore`. Los cambios grandes deben unirse con anticipación, no minutos antes de la entrega.

## 8. Anexos

| Anexo | Contenido |
|---|---|
| [CAMBIOS.md](practica4/CAMBIOS.md) | Cambios respecto a la práctica 3 y su justificación |
| [CONTRATO.md](practica4/CONTRATO.md) | Contrato completo: Shadow, lógica, tablas, intents |
| [GUIA_AWS.md](practica4/GUIA_AWS.md) · [PRUEBAS_AWS.md](practica4/PRUEBAS_AWS.md) | Configuración y pruebas de AWS paso a paso |
| [ALEXA.md](practica4/ALEXA.md) · [alexa/interaction-model-es-MX.json](../alexa/interaction-model-es-MX.json) | Skill y modelo exportado |
| [MOCKUPS.md](practica4/MOCKUPS.md) | Mockups de reportes y sus consultas |
| [aws/](../aws) | Política de IoT, reglas, roles IAM, tablas, CloudFormation, eventos de prueba |
| [hardware/](../hardware) · [montajeP4.jpeg](../referencias/montajeP4.jpeg) | Circuito, conexiones y foto del montaje |
| [evidencias/p4/alexa/](evidencias/p4/alexa/README.md) | 40 capturas de la Skill |
| [evidencias/p4/aws/](evidencias/p4/aws/README.md) | Capturas de AWS y muestras de DynamoDB |
| [evidencias/p4/demo/](evidencias/p4/demo) | Videos de la demostración (servo y luces) |
| [evidencias/p4/pruebas/](evidencias/p4/pruebas) | Capturas tomadas durante los ensayos con el ESP32 (Shadow, simulador, DynamoDB) |
| [resultados_p4/](../resultados_p4) | Resúmenes y logs del ESP32, almacenamiento, R2, costo |
| [tools/](../tools/README.md) | Scripts de prueba y medición; [empaquetar_lambda.py](../tools/empaquetar_lambda.py) genera el paquete de la Lambda |
| [07-21-almacenamiento-uno-a-uno.txt](../resultados_p4/07-21-almacenamiento-uno-a-uno.txt) | Integridad cruzada reporte por reporte |
