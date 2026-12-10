# Informe técnico — Proyecto Final: Tendedero inteligente con portal cautivo, AWS, Alexa y reportes para la toma de decisiones

**Carrera:** Ingeniería de Sistemas · **Asignatura:** SIS-234
**Grupo:** Samuel (objeto inteligente y firmware) · María (AWS: IoT Core, reglas, Lambdas, DynamoDB) · Katherine (skill de Alexa y reportes)
**Fecha:** 10 de diciembre de 2026
**Repositorio:** este mismo · **Informes anteriores:** [práctica 3](INFORME.md) · [práctica 4](INFORME_P4.md)

> **Cómo leer el estado de cada requerimiento.** Este informe usa tres estados y no los mezcla:
> **Verificado** = medido con el objeto físico, con la evidencia en el repositorio.
> **Parcial** = medido, pero con menos repeticiones de las que pide §2.2 del enunciado o con una salvedad declarada.
> **No verificado** = no se midió. Nunca se escribe "aprobado" sobre algo que no se midió.

---

## Resumen

El sistema es un tendedero que se protege solo. Un sensor de lluvia y un LDR alimentan cinco reglas automáticas —dos en el Edge, tres en la Nube— y una sexta regla, nueva en el proyecto final, estima cuándo la ropa está seca a partir de la luz que recibió. El usuario habla con una skill de Alexa, el objeto se configura en cualquier red WiFi con un portal cautivo sin reprogramarlo, y cuatro reportes construidos con los datos reales de DynamoDB le dicen cuándo tender, si puede confiar en el modo automático y si el equipo necesita revisión.

En 6 h 52 min de registro continuo del objeto físico se publicaron **219 reportes al Device Shadow y los 219 fueron aceptados, sin una sola pérdida**, con una latencia mediana de 0,32 s. Lo que quedó sin verificar está dicho con ese nombre en la sección 4 y cada caso trae el comando exacto que lo resuelve.

---

## 1. Caso de uso y requerimientos

### 1.1 Caso de uso final y ampliación respecto a la práctica 4

**Problema.** Quien tiende ropa al aire libre la pierde de vista. Un chubasco la vuelve a mojar; si queda afuera de noche el sereno la humedece otra vez; y si la deja de más al sol, el sol la destiñe y la fibra se castiga. En la práctica 3 el usuario podía resguardarla por voz, pero solo si se enteraba a tiempo. En la práctica 4 el tendedero ya se protegía solo de la lluvia y de la noche, y guardaba un histórico.

**Qué se amplió en el proyecto final.** Tres cosas, y las tres responden a una limitación concreta de la práctica 4:

| Ampliación | Limitación que resuelve | Requerimiento |
|---|---|---|
| **Portal cautivo (WiFiManager)** con pulsador de reapertura | El SSID y la contraseña estaban compilados en `secrets.h`: llevar el tendedero a otra casa obligaba a reprogramarlo | RF16 |
| **Reportes implementados** con datos reales de DynamoDB, con filtro por *Thing* y por rango de fechas | En la práctica 4 los reportes eran mockups: mostraban cómo se verían, no datos | RF17, RF18 |
| **Regla R6: estimación del secado** por dosis de luz, con la carga declarada por voz | El tendedero sabía protegerse, pero no sabía cuándo la ropa ya estaba lista; dejaba la ropa al sol de más | Ampliación propia, justificada abajo |

**Justificación de R6.** Es la ampliación del caso de uso y no un añadido decorativo. Sin ella el sistema protege la ropa de la lluvia pero la castiga al sol: nadie recoge la ropa en el momento en que termina de secarse. R6 cierra el ciclo —tender, secar, resguardar— con el mismo LDR que ya estaba instalado para R5 y R2, sin agregar hardware. Y es la regla que le da sentido a los reportes: el reporte A puede decir «esta carga va a estar seca a las 15:40» porque R6 lleva la cuenta.

**Cantidad de objetos inteligentes: uno.** El caso de uso es un tendedero doméstico, que es una unidad física indivisible: un brazo, un techo, una carga de ropa a la vez. Un segundo objeto no agregaría información al caso de uso, agregaría una segunda casa. La arquitectura sí soporta varios: la skill resuelve el *Thing* por `userId` contra `tendedero_vinculaciones`, que es una tabla de `userId → thingName` con clave compuesta, y tanto las reglas de IoT como las Lambdas toman el `thingName` de `topic(3)`, nunca de una constante. Se probó con dos *Things* a la vez (`tendedero-inteligente` y `tendedero-prueba2`) y la desambiguación por voz («¿en cuál tendedero?») está implementada y probada.

### 1.2 Sensores y actuadores

| Componente | Tipo | Pin | Justificación |
|---|---|---|---|
| Sensor de lluvia (módulo MH, salida analógica) | Sensor | GPIO34 (ADC1) | Detecta el inicio y el fin de la lluvia sobre la superficie expuesta; es la variable que decide R1 y R2. Se calibra desde Alexa (seco / mojado). |
| LDR con divisor resistivo | Sensor | **GPIO32 (ADC1)** | Detecta la noche (R5), si hay luz para volver a exponer (R2) y la dosis de luz que seca la ropa (R6). Mide la luz real en lugar de deducirla de la hora, que cambia con la estación y no sabe si el día está nublado. |
| Servomotor MG90S | Actuador principal (no LED) | GPIO26 (PWM) | Mueve el tendedero entre `expuesto` y `resguardado`. Alimentado a 5 V desde VIN. |
| LED | Actuador secundario | GPIO27 | Luz para recoger la ropa de noche, encendida por voz y apagada sola a los 10 min. Parpadea mientras el portal cautivo está abierto. En un producto sería una tira LED de 12 V. |
| Pulsador | Interacción local | **GPIO33** | Mantenido 3 s reabre el portal cautivo sin reprogramar el objeto (RF16). |

**Cambio de pin del LDR respecto a la práctica 4.** Estaba en GPIO35 y se movió a **GPIO32**. GPIO35 es solo entrada y pertenece a ADC1, así que era válido; el cambio fue de cableado en la maqueta, para dejar los pines del borde superior libres al servo y al sensor de agua. Los dos pines están en ADC1, que es el único utilizable con WiFi activo: ADC2 (GPIO 0, 2, 4, 12–15, 25, 26, 27) queda inhabilitado cuando el radio está encendido, y ese detalle decide qué pines pueden llevar un sensor analógico en este proyecto.

Todos los componentes funcionan a 3,3–5 V (≤ 12 V DC). No se usa sensor ultrasónico: el caso de uso no mide distancias ni niveles.

### 1.3 Requerimientos funcionales

| RF | Descripción | Implementación | Estado |
|---|---|---|---|
| RF1 | Capturar agua y luz | `SensorAgua`, `SensorLuz` | Verificado · §4.3 |
| RF2 | Reportar sensores y actuadores en `reported` (evento + respaldo cada 60 s) | `ClienteShadow` | Verificado · mediana 60,3 s |
| RF3 | Aplicar el `delta` y confirmar en `reported` | `ClienteShadow`, `ServoTendedero`, `LuzLed` | Verificado en P4 (10/10) |
| RF4–RF6 | Consultar sensor, ordenar y consultar actuadores por voz | Lambda de Alexa | Verificado en P4 |
| RF7–RF9 | Vincular por código, resolver por `userId`, validar, cambiar y eliminar; varios tendederos por usuario | Lambda de Alexa + `tendedero_vinculaciones` + `tendedero_dispositivos` | Verificado en P4 |
| RF10 | Reglas de AWS IoT que invocan Lambdas | `tendedero_lecturas`, `tendedero_cambios`, `tendedero_movimientos` | Verificado en P4 |
| RF11 | Validar, descartar inválidos, enriquecer con `thingName` y hora, y guardar lecturas | Lambda `tendedero_almacenamiento` | Verificado · 72 pruebas |
| RF12 | Registrar eventos de actuadores con su origen (`voz`, `edge`, `nube`) | Lambda `tendedero_almacenamiento` | Verificado · 72 pruebas |
| RF13 | Lógica automática Edge (R1, R5, **R6**) y Nube (R2, R3, R4), actuando solo por `desired` | `LogicaEdge`, `CargaRopa`, Lambdas `tendedero_supervisor` y `tendedero_logica` | Cumple en función, sin medición de tiempo · §4.4 |
| RF14 | Modo y parámetros en `reported`, consultables y modificables por voz | `modo`, `minutos_reexponer` | Verificado en P4 |
| **RF16** | **Portal cautivo con WiFiManager, credenciales persistentes y mecanismo documentado de reapertura** | `PortalWifi`, `LogicaRed`, pulsador en GPIO33 | Verificado · §4.6 |
| **RF17** | **Reportes implementados con datos reales de DynamoDB, con filtro por *Thing* y rango de fechas** | Lambda `tendedero_reportes` + `reportes/index.html` | **Cumple** · 8 capturas con datos reales en `docs/final/reportes/` · §4.7 |
| **RF18** | **Flujo de datos documentado y automatizado desde DynamoDB hasta los reportes, con su frecuencia** | Function URL de solo lectura; frecuencia: a pedido | Verificado · §3.4 |
| **RF19** | **Atender las observaciones de la revisión de la práctica 4** | §6, contra [Revision_P4_Grupo_6.md](https://github.com/emarin-git/2026_2_SIS-234/blob/1dd957d195f3c737f68e93099fcca41f4c856d9a/Pr%C3%A1ctica%204/Revision_P4_Grupo_6.md) | **Parcial** · 6 de 13 atendidas, 2 parciales, 5 no atendidas · §6.4 |

RF15 (diseño de reportes) queda reemplazado por RF17, como indica el enunciado.

### 1.4 Requerimientos no funcionales

| RNF | Valor declarado | Resultado medido | Estado |
|---|---|---|---|
| **Estabilidad prolongada** | ≥ 30 min continuos del sistema completo sin reinicios ni bloqueos | 130 min de registro continuo, **con un reinicio no provocado a los 20 min**; los 110 min siguientes, sin reinicios | **Parcial** — el tramo posterior al reinicio supera los 30 min declarados, pero la ventana completa tuvo un reinicio; causa no determinada |
| Integridad de la publicación al Shadow | ≥ 99 % de los reportes aceptados, cruzados uno a uno por `seq` | **219 publicados / 219 aceptados = 100 %** en 6 h 52 min, 0 perdidos | **Verificado** |
| Latencia publicado → aceptado | ≤ 5 s | Mediana 0,32 s · p95 1,3 s · máx. 2,95 s (n = 219) | **Verificado** |
| Frecuencia de reporte | Por evento + respaldo cada 60 s; intervalo ≤ 65 s con conexión | Mediana 60,3 s · máx. 63,0 s | **Verificado** |
| Arranque hasta operar | ≤ 60 s desde el encendido hasta tener el Shadow en memoria | 12,1 a 40,2 s (n = 7) | **Verificado** |
| **Integridad del almacenamiento en DynamoDB** | ≥ 99 % de los reportes con su ítem, cruzados por `seq` | El `seq` y el `arranque` sí llegan a la tabla y los ítems inválidos se descartan (evidencia `docs/final/aws/04`), pero el cruce uno a uno no se ejecutó: al usuario IAM de la medición le faltaba `dynamodb:Query` | **Parcial** — §4.5 |
| Exactitud del sensor | Error de clasificación agua / seco ≤ 5 % | 5,0 % (19/20) en P4; sin repetir en el proyecto final | Parcial (heredado de P4) |
| Tiempo de respuesta a una orden | Shadow → servo en posición ≤ 6 s | n = 29, media 1,77 s, máx. 2,81 s (P4) | Verificado en P4 |
| Reconexión y sincronización | Reconectar solo y aplicar el `desired` pendiente ≤ 30 s | 5,9 / 7,1 / 6,5 s (P4) | Verificado en P4 |
| **Respuesta de la lógica — Edge (R1, R5, R6)** | R1 ≤ 2,5 s · R5 ≤ 310 s · R6 en la muestra en que se cumple la dosis | Las tres **actuaron** en la cuenta real el 09 y 10/12: el reporte C cuenta 2 resguardos por R1 y 1 por R5, y la carga `1001` llegó a `seca` al 100 % con sus dos eventos en el histórico (`docs/final/aws/03`, `docs/final/reportes/03`, `06`). **El tiempo de respuesta no se cronometró** en el proyecto final: la placa no tenía el perfil de ensayo | **Parcial** — funcionan, sin medición de tiempo · §4.4 |
| Respuesta de la lógica — Nube (R2, R3, R4) | R2 ≤ 5 min · R3 ≤ 11 min | R2: n = 1, 51 s · R3: n = 1, 5,1 min (P4) | Parcial (heredado de P4, sin las 10 repeticiones) |
| Operación sin conexión | R1, R5 y R6 siguen operando; al volver la red el Edge publica su decisión | R1 actuó sin red en P4 | Parcial (heredado de P4) |
| **Configuración de red** | Configurar el objeto en una red nueva por el portal ≤ 3 min; ante credenciales incorrectas o red ausente, reabrir el portal | Portal abierto, red `ELEFANTE` guardada y reconexión tras reinicio: verificado; tiempo no cronometrado con 10 repeticiones | **Parcial** — §4.6 |
| **Actualidad de los reportes** | ≤ 60 s desde que el dato queda en DynamoDB hasta que aparece en el reporte, coherente con la lectura a pedido de RF18 | La Lambda de reportes responde **entre 1,5 y 15 ms** medidos en CloudWatch (`docs/final/aws/05`). Sumada la latencia de almacenamiento (máx. 2,0 s en P4), el dato aparece en el reporte en menos de 3 s desde que se publica | **Verificado** — §4.7 |
| Costo | Dentro de la capa gratuita con 1 tendedero | Reglas disparadas 131 400/mes = **52,6 %** del límite (el rubro más alto); mensajes 17,7 %; Shadow 23,6 %; acciones 35,3 % | **Verificado** · `resultados_pf/costo-pf.md` |

**Justificación de la frecuencia de reporte.** La lluvia y la noche son eventos discretos: se reportan de inmediato. El respaldo periódico de 60 s basta para una variable que cambia en minutos y deja 88 500 mensajes al mes, el 17,7 % de la capa gratuita; con los 5 s de la práctica 3 serían más de 500 000, por encima del límite. El rubro que más se acerca al tope son las reglas disparadas (52,6 %), porque cada `update/accepted` dispara tres reglas.

---

## 2. Análisis y diseño

### 2.1 Diagrama de bloques del objeto inteligente

```mermaid
flowchart LR
    subgraph ENT["Entradas"]
        SA["Sensor de lluvia MH<br/>analógico · GPIO34 · ADC1"]
        LDR["LDR + divisor<br/>analógico · GPIO32 · ADC1"]
        BTN["Pulsador<br/>digital · GPIO33 · pull-up"]
    end
    subgraph MCU["ESP32 DevKit v1"]
        LOG["Lógica Edge<br/>R1 lluvia · R5 noche · R6 secado"]
        RED["PortalWifi + LogicaRed<br/>WiFiManager · NVS"]
        MQTT["Cliente MQTT sobre TLS<br/>Device Shadow"]
        NVS[("NVS<br/>calibración · modo<br/>carga · credenciales")]
    end
    subgraph SAL["Salidas"]
        SRV["Servo MG90S<br/>PWM · GPIO26 · 5 V"]
        LED["LED<br/>digital · GPIO27"]
    end
    ALIM["USB 5 V → VIN<br/>regulador de la placa 3,3 V"]

    SA --> LOG
    LDR --> LOG
    BTN --> RED
    LOG --> SRV
    LOG --> LED
    LOG <--> NVS
    RED <--> NVS
    RED --> MQTT
    LOG <--> MQTT
    ALIM -.-> MCU
    ALIM -.-> SRV
```

### 2.2 Diagrama de arquitectura del sistema

```mermaid
flowchart LR
    U(["Usuario"])
    AX["Skill de Alexa<br/>es-MX · simulador"]
    LA["Lambda<br/>tendedero-inteligente-alexa"]
    DBV[("DynamoDB<br/>tendedero_vinculaciones<br/>tendedero_dispositivos")]
    subgraph AWS["AWS IoT Core · us-east-2"]
        SH[("Device Shadow<br/>desired / reported / delta")]
        R{{"IoT Rules<br/>lecturas · cambios · movimientos"}}
    end
    LAL["Lambda<br/>tendedero_almacenamiento"]
    LL["Lambda<br/>tendedero_logica · R4"]
    LS["Lambda<br/>tendedero_supervisor<br/>R2 · R3 · EventBridge 5 min"]
    DBH[("DynamoDB<br/>tendedero_historico")]
    LR["Lambda tendedero_reportes<br/>Function URL · solo lectura"]
    PAG["reportes/index.html<br/>4 reportes · filtro Thing + fechas"]
    PC["Portal cautivo<br/>AP Tendedero-XXXX"]
    OI["Objeto inteligente<br/>ESP32 · MQTT sobre TLS<br/>R1 · R5 · R6"]

    U -- "voz / texto" --> AX
    AX -- "intent + slots + userId" --> LA
    LA <--> DBV
    LA -- "Get / UpdateThingShadow" --> SH
    U -. "SSID y clave" .-> PC
    PC -. "credenciales → NVS" .-> OI
    OI -- "reported" --> SH
    SH -- "delta" --> OI
    SH --> R
    R -- "invoca" --> LAL
    R -- "invoca" --> LL
    LAL --> DBH
    LL -. "desired" .-> SH
    LS --> DBH
    LS -. "desired" .-> SH
    DBH --> LR
    SH --> LR
    LR --> PAG
    U -- "consulta" --> PAG
```

Toda interacción de Alexa y de la Nube con el objeto pasa por el Shadow. Ninguna Lambda habla MQTT directo con el ESP32, y la Lambda de reportes **no escribe**: sus permisos son `dynamodb:Query`, `dynamodb:Scan` e `iot:GetThingShadow`, y nada más.

### 2.3 Diagrama de circuito

Conexiones completas, pin por pin: [hardware/CONEXIONES_FINAL.md](../hardware/CONEXIONES_FINAL.md).

| Desde | Hasta | Nota |
|---|---|---|
| Sensor MH `AO` | GPIO34 | Entrada analógica, ADC1 |
| Sensor MH `VCC` / `GND` | 3V3 / GND | |
| LDR pata 1 | 3V3 | |
| LDR pata 2 | GPIO32 **y** resistencia de 10 kΩ | El punto medio del divisor va al GPIO |
| Resistencia 10 kΩ otro extremo | GND | |
| Servo señal (naranja) | GPIO26 | PWM |
| Servo `+` (rojo) | 5 V (VIN con la placa por USB) | |
| Servo `−` (café) | GND | **Masa común con el ESP32** |
| LED ánodo | GPIO27 por resistencia de 220 Ω | |
| LED cátodo | GND | |
| Pulsador | GPIO33 a GND | `INPUT_PULLUP`; no necesita resistencia externa |

**Alimentación del servo.** El MG90S pide 4,8–6 V y consume unos 0,2 A en movimiento, hasta ~0,7 A si se traba. En la maqueta entregada se alimenta con los 5 V de la placa (VIN con el ESP32 conectado por USB), que es lo que el enunciado permite (≤ 12 V DC) y lo que se midió. Se evaluó usar un regulador L7805CV con dos pilas de 3 V: **no sirve**, porque el L7805 tiene una caída de ~2 V y necesita al menos 7 V de entrada; con 6 V no regula. Para una versión autónoma harían falta 7,5–9 V de entrada (6 pilas AA) y un disipador en el regulador, porque disiparía (9 − 5) × 0,2 ≈ 0,8 W. Esto está **analizado, no implementado**: la entrega usa los 5 V de la placa.

### 2.4 Diagrama de clases del objeto inteligente

```mermaid
classDiagram
    class Tendedero {
        +iniciar()
        +atender()
    }
    class SensorAgua {
        +leer() int
        +hayAgua() bool
    }
    class SensorLuz {
        +leer() int
        +nivelPermil() int
        +oscuro() bool
    }
    class ServoTendedero {
        +mover(Posicion, Origen)
        +destino() Posicion
    }
    class LuzLed {
        +encender(Origen)
        +apagar(Origen)
    }
    class LogicaEdge {
        +evaluarR1() Decision
        +evaluarR5() Decision
        +evaluarR6() Decision
    }
    class CargaRopa {
        -dosisMs
        +empezar(TipoCarga, id) bool
        +acumular(dt, expuesto, agua, oscuro, nivel) bool
        +progreso() int
    }
    class Calibracion {
        +aplicar(condicion, lectura) bool
        +umbralSeco() int
        +umbralAgua() int
    }
    class Operacion {
        +modo() Modo
        +minutosReexponer() int
    }
    class PortalWifi {
        +iniciar(clave)
        +atender()
        +abrirPortal()
        +olvidar()
    }
    class LogicaRed {
        +decidir(estado) AccionRed
    }
    class ClienteShadow {
        +publicarReportado(Telemetria)
        +alRecibirDelta()
        -seq
        -arranque
    }

    Tendedero --> SensorAgua
    Tendedero --> SensorLuz
    Tendedero --> ServoTendedero
    Tendedero --> LuzLed
    Tendedero --> LogicaEdge
    Tendedero --> CargaRopa
    Tendedero --> Calibracion
    Tendedero --> Operacion
    Tendedero --> PortalWifi
    Tendedero --> ClienteShadow
    PortalWifi --> LogicaRed
    LogicaEdge --> CargaRopa
```

`LogicaEdge`, `LogicaRed` y `CargaRopa` no tocan hardware: reciben valores y devuelven decisiones. Por eso se compilan y se prueban en la PC con `g++`, sin ESP32 (`tests/firmware_host/`).

### 2.5 Diagrama de estados: arranque y configuración de red (RF16)

```mermaid
stateDiagram-v2
    [*] --> Arranque
    Arranque --> PortalPorBoton: pulsador mantenido 3 s al encender
    Arranque --> SinCredenciales: NVS vacía
    Arranque --> Conectando: credenciales en NVS

    Conectando --> Conectado: WiFi OK (2,4-11,0 s medidos)
    Conectando --> EsperaSinRed: falla la conexión
    EsperaSinRed --> Conectando: reintento
    EsperaSinRed --> PortalAbierto: 60 s sin red (PORTAL_ESPERA_SIN_RED_MS)

    SinCredenciales --> PortalAbierto
    PortalPorBoton --> PortalAbierto

    PortalAbierto --> ProbandoRed: el usuario envía SSID y clave
    ProbandoRed --> Conectado: conecta en 15 s (PORTAL_CONEXION_S)
    ProbandoRed --> PortalAbierto: no conecta (clave mala o red ausente)
    PortalAbierto --> Conectando: 180 s sin configurar (PORTAL_DURACION_MS)

    Conectado --> MQTT: TLS con el certificado del Thing
    MQTT --> Operando: GET del Shadow y aplicación del delta pendiente
    Operando --> Conectando: se cae la red
    Operando --> PortalAbierto: pulsador mantenido 3 s
    Operando --> [*]: reinicio (credenciales persisten)

    note right of PortalAbierto
        AP "Tendedero-XXXX", clave "tendedero".
        El LED parpadea cada 500 ms.
        No bloquea: el bucle principal sigue
        atendiendo los sensores y R1/R5/R6.
    end note
```

**Decisiones de diseño del portal.**

- **No bloqueante.** WiFiManager se usa con `setConfigPortalBlocking(false)` y se atiende con `process()` en cada vuelta del bucle. Si el portal bloqueara, el tendedero dejaría de vigilar la lluvia mientras alguien lo configura, que es justo cuando está a la intemperie.
- **Las credenciales persisten en la NVS del ESP32**, no en `secrets.h`. `firmware/include/secrets.example.h` ya no lleva WiFi: lo dice explícitamente. Un reinicio no pierde la red, y el repositorio no contiene ninguna credencial de WiFi.
- **Reapertura documentada sin reprogramar:** mantener el pulsador de GPIO33 durante 3 s, en el arranque o en operación. También se reabre solo tras 60 s sin lograr conexión. Y existe la orden de ensayo `olvidar_wifi`, que llama a `resetSettings()`.
- **No se agregaron parámetros propios al portal.** Se evaluó pedir ahí el código de vinculación y se descartó: el código vive en la etiqueta del equipo y se usa una sola vez por voz, mientras el portal se puede abrir muchas veces; mezclarlos obligaría a reescribir el código de vinculación en cada cambio de red.

### 2.6 Secuencia: orden por voz

```mermaid
sequenceDiagram
    actor U as Usuario
    participant A as Alexa
    participant L as Lambda Alexa
    participant V as tendedero_vinculaciones
    participant S as Device Shadow
    participant E as ESP32

    U->>A: "resguarda el tendedero"
    A->>L: ResguardarTendederoIntent + userId
    L->>V: Query userId
    V-->>L: thingName
    L->>S: UpdateThingShadow desired.posicion=resguardado, origen=voz
    S-->>E: delta
    E->>E: servo a resguardado
    E->>S: reported.posicion=resguardado, origen=voz, seq=N
    L-->>A: "Listo, resguardé la ropa"
    A-->>U: respuesta
```

### 2.7 Secuencia: almacenamiento de un dato

```mermaid
sequenceDiagram
    participant E as ESP32
    participant S as Shadow
    participant R as Regla tendedero_lecturas
    participant LA as Lambda almacenamiento
    participant D as tendedero_historico

    E->>S: update reported {lectura_adc, agua_detectada, nivel_luz, oscuro, carga, seq, arranque}
    S-->>E: update/accepted (mediana 0,32 s medida)
    S->>R: $aws/things/+/shadow/update/accepted
    R->>LA: reported + topic(3) AS thingName + timestamp()
    LA->>LA: valida rangos y tipos; descarta inválidos
    LA->>D: PutItem sk=lectura#<ISO UTC>, ttl 30 días
```

La regla selecciona solo `state.reported` y **no reenvía el `clientToken`**. Por eso la integridad no se puede cruzar por token: el identificador viaja **dentro** de `reported`, como `seq` (número de reporte dentro del arranque) más `arranque` (identificador aleatorio de sesión). Esta decisión es la respuesta directa a la observación de la práctica 4 sobre medir la integridad por identificador (§6).

### 2.8 Secuencias de las reglas automáticas

```mermaid
sequenceDiagram
    participant SA as Sensor
    participant E as ESP32 (Edge)
    participant S as Shadow
    participant SUP as Lambda supervisor
    participant D as DynamoDB

    Note over SA,E: R1 — lluvia (Edge)
    SA->>E: agua_detectada = true
    E->>E: modo automatico y expuesto → resguardar
    E->>S: desired.posicion=resguardado + reported, origen=edge

    Note over SA,E: R5 — noche confirmada (Edge)
    SA->>E: oscuro = true durante 300 s
    E->>S: desired + reported, origen=edge

    Note over SA,E: R6 — ropa seca (Edge, nueva)
    SA->>E: muestras de luz mientras está expuesto, sin lluvia y de día
    E->>E: dosis += dt x tasa(nivel); dosis >= objetivo del tipo de tela
    E->>S: desired.posicion=resguardado, origen=edge, carga.estado=seca

    Note over SUP,D: R2 — re-exposición (Nube)
    SUP->>D: último evento de agua y última lectura
    SUP->>S: si pasaron minutos_reexponer, hay luz y no llueve → desired.posicion=expuesto, origen=nube

    Note over SUP,D: R3 — alerta sin reporte (Nube)
    SUP->>D: última lectura > 5 min
    SUP->>D: PutItem alerta#<fecha>#sin_reporte

    Note over SUP,D: R4 — exceso de movimientos (Nube)
    SUP->>D: movimientos de la última hora
    SUP->>S: si >= 7 → desired.minutos_reexponer x2
```

### 2.9 Lógica de control: ubicación de cada regla y por qué

| Regla | Dónde | Disparador | Por qué ahí |
|---|---|---|---|
| **R1** lluvia → resguardar | **Edge** | `agua_detectada` pasa a `true` | Es la regla que salva la ropa. Tiene que funcionar con el WiFi caído y en menos de 2,5 s; un viaje a la nube agrega latencia y un punto de falla justo cuando llueve |
| **R5** noche confirmada → resguardar | **Edge** | `oscuro` sostenido 300 s | Misma razón, y los 300 s de confirmación evitan que una nube o una sombra la disparen |
| **R6** ropa seca → resguardar | **Edge** | la dosis de luz alcanza el objetivo del tipo de tela | La dosis se integra muestra a muestra, cada 500 ms: mandar eso a la nube serían 170 000 mensajes al día. Además la dosis vive en la NVS, así que un reinicio no pierde el secado |
| **R2** re-exposición | **Nube** | EventBridge cada 5 min | Necesita el histórico (¿cuándo dejó de llover?) y un parámetro que el usuario cambia por voz. No es urgente: si la ropa sale 4 min tarde, no pasa nada |
| **R3** alerta sin reporte | **Nube** | EventBridge cada 5 min | Por definición no la puede detectar el equipo que dejó de reportar |
| **R4** exceso de movimientos | **Nube** | regla `tendedero_movimientos` | Necesita contar los movimientos de la última hora, que están en DynamoDB, no en el ESP32 |

**Conflicto entre voz y automático, y cómo se resuelve.** Las reglas del Edge escriben **también** en `desired`, no solo en `reported`. Si solo escribieran `reported`, un `desired` viejo («expón») quedaría pendiente y al reconectar desharía la protección que el Edge acaba de aplicar. Además R1, R5 y R6 solo actúan en `modo = automatico`: en `manual` el usuario manda y el sistema no lo contradice.

### 2.10 Regla R6 en detalle: estimación del secado

No hay sensor de humedad en la ropa, así que el secado se **estima**. La hipótesis es que la ropa se seca con la luz y el aire que recibe mientras está afuera:

```
tasa(nivel) = 300 + (1000 − 300) × nivel / 1000      [por mil]
dosis += dt × tasa(nivel) / 1000
seca cuando  dosis ≥ minutos_objetivo(tipo) × 60 000 ms
```

| Parámetro | Valor | Dónde |
|---|---|---|
| Tela ligera (camisetas, sintéticos, deportiva) | 90 min de sol pleno | `SECADO_MINUTOS_LIGERA` |
| Tela media (algodón, camisas, sábanas) | 180 min | `SECADO_MINUTOS_MEDIA` |
| Tela pesada (toallas, jeans, frazadas) | 300 min | `SECADO_MINUTOS_PESADA` |
| Tasa a la sombra | 300 ‰ (30 % de la tasa de sol pleno) | `SECADO_TASA_SOMBRA_PERMIL` |

Decisiones y su razón:

- **A la sombra la tasa no es cero, es 30 %.** El aire también seca. Poner cero haría que un día nublado nunca terminara una carga.
- **Bajo el techo, con lluvia o de noche, la dosis no sube.** Es una estimación conservadora: prefiere decir «todavía no» antes que mandar a recoger ropa húmeda.
- **Una lluvia con la ropa afuera baja la dosis a la mitad**, una sola vez por episodio (no en cada muestra).
- **Sin LDR la tasa es 1000 ‰**, es decir, solo se mide el tiempo afuera. Así el sistema degrada en lugar de romperse si el LDR falla.
- **La dosis se guarda en la NVS cada punto de progreso**, como máximo 100 escrituras por carga. Un reinicio no pierde el secado, y la memoria flash no se desgasta.
- **El `id` de la carga es la hora del pedido en ms.** Distingue dos cargas del mismo tipo el mismo día y, sobre todo, evita que el `GET` del Shadow al reconectar reinicie una carga ya atendida (`yaAtendida(id)`).

**Lo que R6 no es.** No es una medición de humedad. Es una estimación declarada como tal, y el reporte A la presenta como estimación con la hora prevista, no como un hecho. Un sensor de humedad en la ropa sería lo correcto en un producto; está en las recomendaciones (§8).

### 2.11 Especificación del documento Shadow

| Atributo | Tipo | Valores | Escribe | Uso |
|---|---|---|---|---|
| `desired.posicion` / `reported.posicion` | string | `expuesto`, `resguardado` | Alexa, supervisor (R2), ESP32 (R1, R5, R6) / ESP32 | Orden y estado del brazo |
| `desired.origen` / `reported.origen` | string | `voz`, `nube`, `edge` | Quien escribe la posición / ESP32 | Origen del movimiento (RF12) |
| `desired.modo` / `reported.modo` | string | `manual`, `automatico` | Alexa / ESP32 (persistido en NVS) | Modo de operación (RF14) |
| `desired.minutos_reexponer` / `reported...` | entero | 15–240 (inicial 30) | Alexa, R4 / ESP32 | Parámetro de R2 (RF14) |
| `desired.led` / `reported.led` | string | `encendido`, `apagado` | Alexa / ESP32 | Luz para recoger la ropa |
| `reported.origen_led` | string | `voz`, `edge` | ESP32 | `edge` = apagado automático a los 10 min |
| `desired.calibracion_solicitada` | objeto | `{condicion: seco|mojado, id}` | Alexa | Pedido de calibración |
| `reported.calibracion` | objeto | `{umbral_seco, umbral_agua, estado}` | ESP32 | `fabrica`, `aplicada`, `rechazada`, `caducada` |
| `reported.agua_detectada` | booleano | `true`, `false` | ESP32 | Consulta de Alexa, R1, R2 |
| `reported.lectura_adc` | entero | 0–4095 | ESP32 | Lectura cruda del sensor de agua |
| `reported.nivel_luz` | entero | 0–100 % | ESP32 | Luz ambiente normalizada (reportes A y B) |
| `reported.oscuro` | booleano | `true`, `false` | ESP32 | Noche confirmada (R5, R2, R6) |
| **`desired.carga`** | objeto | `{tipo: ligera|media|pesada, id}` | Alexa | Pedido de carga nueva (R6) |
| **`reported.carga`** | objeto | `{tipo, id, estado: secando|seca, progreso: 0–100}` | ESP32 (persistido en NVS) | Estado del secado (R6, reporte A) |
| **`reported.seq`** | entero | 1–4 294 967 295 | ESP32 | Número de reporte dentro del arranque: identificador para la integridad |
| **`reported.arranque`** | entero | aleatorio por sesión | ESP32 | Identificador de la sesión: `seq` vuelve a 1 en cada reinicio |

`desired` lo escriben Alexa y la Nube, y el ESP32 para fijar las decisiones del Edge; `reported` solo el ESP32; el `delta` lo aplica el ESP32 al conectar (GET) y en cada cambio. Contrato completo: [CONTRATO.md](CONTRATO.md).

### 2.12 Modelo de datos de DynamoDB

| Tabla | Partición | Ordenamiento | Índices | TTL | Capacidad |
|---|---|---|---|---|---|
| `tendedero_vinculaciones` | `userId` (S) | `thingName` (S) | — | — | Bajo demanda |
| `tendedero_dispositivos` | `thingName` (S) | — | GSI `codigoVinculacion-index` | — | Bajo demanda |
| `tendedero_historico` | `thingName` (S) | `sk` (S) | — | `ttl` (N, epoch s) | Aprovisionada 2/2 |

| Tipo de ítem | `sk` | Atributos | TTL |
|---|---|---|---|
| Lectura | `lectura#<ISO-8601 UTC>` | `lectura_adc`, `agua_detectada`, `nivel_luz`, `oscuro`, `carga`, `seq`, `arranque`, `ts_dispositivo`, `ts_iot`, `ts_guardado` | 30 días |
| Evento | `evento#<fecha>#<cambio>` (`posicion`, `agua`, `luz`, `modo`, `led`, `carga`) | Nuevo valor y `origen`; los de posición guardan además `agua_detectada` y `oscuro` | 365 días |
| Alerta | `alerta#<fecha>#sin_reporte` / `#exceso_movimientos` | `ultima_lectura`, `movimientos` | 365 días |

| Patrón de acceso | Operación | Lo usa |
|---|---|---|
| Lecturas de un tendedero en un rango | `Query thingName = X AND sk BETWEEN lectura#desde AND lectura#hasta` | Reportes A, B, D |
| Eventos en un rango | `Query sk BETWEEN evento#desde AND evento#hasta` | Reportes A, C, D |
| Movimientos de la última hora | `Query sk > evento#<hace 1 h>` filtrando `cambio = posicion` | R4 |
| Último evento de agua / última lectura | `Query` descendente con `Limit` | R2, R3 |
| Alertas de un tendedero | `Query sk BEGINS_WITH alerta#` | Reporte D |
| Tendederos de un usuario | `Query tendedero_vinculaciones userId = U` | Skill |
| Tendedero por código de la etiqueta | `Query` en `codigoVinculacion-index` | Vinculación |
| Lista de tendederos para el filtro | `Scan tendedero_dispositivos` | Reportes (filtro por *Thing*) |

El histórico no necesita índices secundarios: **todos** los reportes consultan un tendedero en un rango de fechas, que es exactamente la clave compuesta. El `sk` con prefijo (`lectura#`, `evento#`, `alerta#`) y fecha ISO ordena lexicográficamente igual que cronológicamente, así que `BETWEEN` sobre texto es un rango de tiempo. Definiciones: [aws/tendedero-historico.table.json](../aws/tendedero-historico.table.json) y las plantillas de `aws/`.

### 2.13 Reglas de AWS IoT

| Regla | SQL (versión 2016-03-23) | Acción |
|---|---|---|
| `tendedero_lecturas` | `SELECT state.reported AS reported, topic(3) AS thingName, timestamp() AS ts FROM '$aws/things/+/shadow/update/accepted' WHERE NOT isUndefined(state.reported)` | Lambda `tendedero_almacenamiento` (lectura) |
| `tendedero_cambios` | `SELECT current.state.reported AS actual, previous.state.reported AS anterior, topic(3) AS thingName, timestamp() AS ts FROM '$aws/things/+/shadow/update/documents' WHERE NOT isUndefined(current.state.reported)` | Lambda `tendedero_almacenamiento` (eventos) |
| `tendedero_movimientos` | `SELECT current.state.reported AS actual, previous.state.reported AS anterior, topic(3) AS thingName, timestamp() AS ts FROM '$aws/things/+/shadow/update/documents' WHERE previous.state.reported.posicion <> current.state.reported.posicion AND current.state.reported.modo = 'automatico'` | Lambda `tendedero_logica` (R4) |

`topic(3)` es el `thingName` dentro de `$aws/things/<thing>/shadow/...`: así ninguna regla nombra un *Thing* fijo y el sistema admite varios. `tendedero_cambios` no filtra en el SQL porque comparar ahí perdía el primer valor de un campo ausente en el documento anterior; la comparación la hace la Lambda. Cada regla invoca su Lambda con un permiso basado en recursos (`lambda:InvokeFunction` para `iot.amazonaws.com`), sin rol propio. Definiciones: [aws/reglas/](../aws/reglas).

### 2.14 Diseño de la skill de Alexa

- **Invocación:** `tendedero inteligente` · `es-MX` · endpoint Lambda `tendedero-inteligente-alexa` (`us-east-2`).
- **Tipos propios:** `NombreTendedero`, `CondicionSensor`, `ModoOperacion`, **`TipoRopa`**.

A los intents de la práctica 4 (vinculación, consultas, órdenes, modo, espera, calibración, luz) se agrega el de R6:

| Intent | Slots | Frases de ejemplo |
|---|---|---|
| **`TenderRopaIntent`** | `tipo` (`TipoRopa`: ligera / media / pesada), `nombre` | «tendí ropa ligera», «puse una carga de toallas» |
| **`ConsultarSecadoIntent`** | `nombre` | «cómo va el secado», «ya está seca la ropa» |

Modelo completo: [alexa/interaction-model-es-MX.json](../alexa/interaction-model-es-MX.json) · guía: [ALEXA.md](ALEXA.md).

### 2.15 Diseño de los reportes: indicadores y la decisión que apoya cada uno (RF17)

Cuatro reportes, cada uno terminando en una recomendación concreta y diciendo con cuántos datos se calculó:

| Reporte | Indicadores | Decisión que apoya | Consulta de DynamoDB |
|---|---|---|---|
| **A. Secado** | Carga actual y progreso, **hora estimada de secado** (con la luz típica de cada hora de los últimos 7 días, salteando la noche igual que el ESP32), horas afuera y de luz por día, cargas secadas con su duración, sol evitado por R6 | ¿A qué hora recojo esta carga? ¿La ropa recibió suficiente sol? | Lecturas y eventos del rango + `GetThingShadow` para la carga actual |
| **B. Mejor momento para tender** | Días con lluvia y luz promedio por hora, **mejor franja de 4 h**, hora límite para tender cada tipo de tela | ¿A qué hora tender mañana? | Lecturas de 30 días agrupadas por hora local |
| **C. Protección** | Veces que protegieron R1, R5 y R6, movimientos por origen (`voz` / `edge` / `nube`), re-exposiciones seguidas de lluvia, ajustes de R4 | ¿Puedo confiar en el modo automático? ¿Debo subir la espera de R2? | Eventos de posición con `origen`, `agua_detectada` y `oscuro` |
| **D. Estado del equipo** | Tiempo conectado, desconexiones, movimientos por día, **semáforo de salud de los sensores** (avisa antes de que R1 o R5 dejen de funcionar) | ¿Hay que revisar el WiFi, limpiar el sensor o cambiar la espera? | Alertas `sin_reporte` y `exceso_movimientos` + deriva de `lectura_adc` |

**Filtros obligatorios de RF17:** la página tiene selector de *Thing* (poblado con `Scan` de `tendedero_dispositivos`) y rango de fechas (días locales, Bolivia UTC−4), con un máximo de 31 días porque las lecturas viven 30.

**Justificación de la herramienta.** Se eligió una **página HTML propia servida desde el repositorio, contra una Function URL de solo lectura**, en lugar de QuickSight, Power BI o Grafana. Tres razones:

1. **Costo cero y dentro de la capa gratuita.** QuickSight cobra por usuario y mes; Grafana pide un servidor. Este reporte son dos archivos y una Lambda que entra en la capa gratuita.
2. **No expone claves de AWS**, que es una condición explícita del enunciado. El navegador nunca ve credenciales: manda una cabecera `x-token` a la Function URL, y la Lambda tiene los permisos. Con QuickSight o Power BI habría que darle un usuario con acceso a DynamoDB.
3. **Los cálculos se hacen en la Lambda, no en el navegador.** Un mes de lecturas son ~43 000 ítems; mandarlos al navegador para que los agrupe sería absurdo. La Lambda devuelve los indicadores ya calculados.

El precio de esta elección es que el gráfico no es interactivo como el de una herramienta BI y hay que mantener el código del reporte. Se aceptó porque los cuatro reportes son fijos y conocidos, no exploración libre.

---

## 3. Desarrollo e implementación

### 3.1 Estructura del código

```
firmware/
  include/   config.h  TiposTendedero.h  SensorAgua.h  SensorLuz.h
             ServoTendedero.h  LuzLed.h  LogicaEdge.h  CargaRopa.h
             Calibracion.h  Operacion.h  PortalWifi.h  LogicaRed.h
             ClienteShadow.h  secrets.example.h
  src/       Tendedero.cpp  ClienteShadow.cpp  ConfiguracionRed.cpp
  platformio.ini     perfiles: sensor_test, servo_test, sensor_shadow_test,
                     tendedero_shadow (producción), tendedero_ensayo (pruebas)
lambda/
  lambda_function.py        backend de la skill de Alexa
  almacenamiento/           RF11, RF12
  logica/                   R4
  supervisor/               R2, R3 (EventBridge cada 5 min)
  reportes/                 RF17, RF18 — solo lectura
aws/
  reglas/   iam/   cloudformation/   *.table.json
alexa/      interaction-model-es-MX.json
reportes/   index.html
tools/      probar_esp32.py  pruebas_pf.py  grabar_rnf.py  medir_almacenamiento.py
            estimar_costo.py  reportes_local.py  verificar_aws.py  ...
tests/      180 pruebas automatizadas
docs/       este informe y las guías
hardware/   CONEXIONES_PROYECTO_FINAL.md
resultados_pf/  evidencias y planillas de las mediciones
```

**Orientación a objetos en el objeto inteligente.** Cada responsabilidad es una clase con su estado privado: `SensorAgua` no sabe de MQTT, `ClienteShadow` no sabe de servos, `CargaRopa` no sabe de pines. `Tendedero` las coordina. Las tres clases de decisión (`LogicaEdge`, `LogicaRed`, `CargaRopa`) son puras: entran valores, salen decisiones, y por eso se prueban con `g++` en la PC.

**Organización por responsabilidades en las Lambdas.** Cuatro funciones separadas y no una: la de Alexa responde a una persona que espera; la de almacenamiento se dispara con cada mensaje; el supervisor corre en un reloj; la de reportes solo lee. Tienen vidas, frecuencias y permisos distintos, así que juntarlas obligaría a darle a todas el permiso más amplio de cualquiera.

### 3.2 Implementación del portal cautivo (RF16)

`PortalWifi` (cabecera sola) envuelve WiFiManager 2.0.17, fijada con versión en `platformio.ini`. `LogicaRed` es la máquina de estados de §2.5, separada para poder probarla sin radio.

| Parámetro | Valor | Constante |
|---|---|---|
| Nombre del AP | `Tendedero-XXXX` (XXXX del MAC) | — |
| Clave del AP | `tendedero`, sobrescribible | `PORTAL_AP_CLAVE` |
| Pulsador mantenido | 3 s | `PORTAL_BOTON_MS` |
| Espera sin red antes de abrir el portal | 60 s | `PORTAL_ESPERA_SIN_RED_MS` |
| Duración del portal abierto | 180 s | `PORTAL_DURACION_MS` |
| Prueba de la red configurada | 15 s | `PORTAL_CONEXION_S` |
| Parpadeo del LED con el portal abierto | 500 ms | `PORTAL_PARPADEO_MS` |

El ESP32 es 2,4 GHz: una red de solo 5 GHz no aparece en el portal. Está dicho en la guía porque es el error más probable de un usuario real.

### 3.3 Configuraciones en AWS

| Elemento | Valor |
|---|---|
| Región | `us-east-2` |
| *Thing* | `tendedero-inteligente` (+ `tendedero-prueba2` para probar varios) |
| Autenticación del objeto | Certificado X.509 con MQTT sobre TLS, puerto 8883 |
| Política de IoT | Usa `${iot:Connection.Thing.ThingName}`: cada certificado solo puede publicar y suscribirse al Shadow de su propio *Thing*. No nombra ningún *Thing* fijo |
| Lambdas | `tendedero-inteligente-alexa`, `tendedero_almacenamiento`, `tendedero_logica`, `tendedero_supervisor`, `tendedero_reportes` · Python 3.11 · `x86_64` |
| Reglas | §2.13, cada una con permiso basado en recursos |
| Tablas | §2.12 |
| Disparador del supervisor | EventBridge cada 5 min |

**Mínimo privilegio aplicado.** Hay una política por Lambda, en `aws/iam/`, y cada una lista solo sus acciones y sus recursos por ARN:

| Lambda | Permisos |
|---|---|
| `tendedero_almacenamiento` | `dynamodb:PutItem` sobre `tendedero_historico` |
| `tendedero_logica` | `dynamodb:Query` sobre el histórico · `iot:UpdateThingShadow` |
| `tendedero_supervisor` | `dynamodb:Query`, `PutItem` · `iot:GetThingShadow`, `UpdateThingShadow` |
| `tendedero_reportes` | **solo lectura**: `dynamodb:Query` en el histórico, `dynamodb:Scan` en dispositivos, `iot:GetThingShadow` |

Ninguna tiene `dynamodb:*` ni `Resource: "*"`. Ningún secreto está versionado: `secrets.h`, `calibracion_local.h`, `luz_local.h` y los certificados están en `.gitignore`, y el repositorio solo lleva `secrets.example.h`. Guía de despliegue: [GUIA_AWS.md](GUIA_AWS.md).

### 3.4 Implementación de los reportes y flujo de datos (RF17, RF18)

```mermaid
flowchart LR
    D[("tendedero_historico<br/>tendedero_dispositivos")]
    S[("Device Shadow")]
    L["Lambda tendedero_reportes<br/>Query + Scan + GetThingShadow<br/>agrupa y calcula"]
    FU["Function URL<br/>cabecera x-token"]
    P["reportes/index.html<br/>selector de Thing + rango de fechas"]
    D --> L
    S --> L
    L --> FU
    FU --> P
```

**Automatizado, no manual.** No hay exportación a CSV ni copiado a mano: la página pide y la Lambda consulta DynamoDB en ese momento.

```
GET <function-url>?reporte=tendederos                        → lista de tendederos
GET <function-url>?thing=<thingName>&desde=AAAA-MM-DD&hasta=AAAA-MM-DD
                                                             → los cuatro reportes
```

- **Frecuencia de actualización: a pedido.** Cada carga o refresco de la página lee el estado actual de las tablas. No hay caché ni materialización intermedia, así que el dato más nuevo que puede mostrar es el último que la Lambda de almacenamiento escribió.
- **Autenticación:** cabecera `x-token` comparada con `hmac.compare_digest` contra `REPORTES_TOKEN`. El token **no se versiona**: se escribe una vez en la página y el navegador lo guarda.
- **Rango por defecto** 7 días; máximo 31, porque las lecturas tienen TTL de 30 días.
- **Fechas en día local** (`ZONA_HORARIA_MIN = −240`, Bolivia), no en UTC: un reporte que corta el día a las 20:00 local no le sirve a nadie.
- **Pruebas sin AWS:** `py tools/reportes_local.py` levanta la Lambda real contra un AWS en memoria con una semana simulada y sirve la página en `localhost:8765`. Permite probar los cuatro reportes y el semáforo de salud sin gastar cuota ni tocar la cuenta.

---

## 4. Pruebas y validaciones

### 4.1 Plan y método

Cuatro fases, automatizadas en `tools/pruebas_pf.py`:

```
py tools\pruebas_pf.py --fase locales        # pruebas automatizadas
py tools\probar_esp32.py --puerto COM3 --pruebas ... --ciclos 10   # objeto físico
py tools\pruebas_pf.py --fase larga          # estabilidad prolongada
py tools\pruebas_pf.py --fase analisis       # integridad y costo
```

Toda la evidencia está en `resultados_pf/`, con su índice en [00-INDICE.md](../resultados_pf/00-INDICE.md) y una planilla por medición en `resultados_pf/planillas/`.

### 4.2 Pruebas automatizadas

| Grupo | Qué verifica | Resultado | Evidencia |
|---|---|---|---|
| Lógica del firmware en la PC | `Calibracion`, `ClienteShadow`, `LogicaEdge` (R1/R5/R6), `LogicaRed` | 5 saltadas: falta `g++` en la máquina de la corrida | `01-firmware-host.txt` |
| Lambdas con AWS simulado | Almacenamiento con `seq`/`arranque`, R4, supervisor R2/R3, Lambda de reportes | **72 pruebas · OK** | `02-lambdas.txt` |
| Skill de Alexa y Shadow | Intents, vinculación, ciclo `desired`/`reported`/`delta` | Saltadas: falta el ASK SDK en la máquina | `03-alexa-shadow.txt` |
| Herramientas de medición | `probar_esp32` contra un ESP32 simulado, `medir_almacenamiento`, herramientas de nube | **47 pruebas · OK** (4 saltadas) | `04-herramientas.txt` |
| Contrato y entregables | Coherencia firmware ↔ documentación ↔ reglas ↔ IAM ↔ CloudFormation | **47 pruebas · OK** | `05-contrato-entregables.txt` |
| **Suite completa** | Todo lo automatizado | **Ran 180 tests · OK (skipped=30)** | `06-suite-completa.txt` |

Las 30 saltadas son del entorno de la máquina, no del código: `g++`, el ASK SDK, `pyyaml` y una etiqueta de git. En una máquina con esas tres cosas instaladas corren las 180.

Las pruebas de contrato merecen una nota: verifican que la documentación **no se desactualice** respecto al código. Si alguien cambia un pin en `config.h` y no lo cambia en el informe, una prueba falla.

### 4.3 Objeto inteligente: lo medido sobre el hardware real

Dos registros continuos del serial, ambos en el repositorio:

| Registro | Ventana | Duración | Líneas |
|---|---|---|---|
| `resultados_pf/20261210-011701/log.csv` | 01:17 – 05:59 | 282 min | 24 015 |
| `resultados_pf/estabilidad-20261210-055935.csv` | 05:59 – 08:09 | 130 min | 24 007 |

**Integridad de la publicación al Shadow, cruzada por identificador:**

| Registro | Publicados | Aceptados | Perdidos |
|---|---|---|---|
| 20261210-011701 | 103 | 103 | 0 |
| estabilidad-20261210-055935 | 116 | 116 | 0 |
| **Total** | **219** | **219** | **0** |

Cada `[SHADOW] reported publicado seq=N` se emparejó con su `[SHADOW] reported aceptado seq=N`, dentro de cada arranque, porque `seq` vuelve a 1 al reiniciar. **100 %, sin una sola pérdida en 6 h 52 min.**

**Latencia publicado → aceptado** (viaje completo ESP32 → AWS IoT Core → `/update/accepted` → ESP32):

| Registro | n | Mediana | p95 | Máxima |
|---|---|---|---|---|
| 20261210-011701 | 103 | 0,329 s | 1,303 s | 2,947 s |
| estabilidad | 116 | 0,316 s | 1,229 s | 1,419 s |

**Frecuencia de reporte:** mediana 60,3 s sobre 60 s configurados (mín. 60,0 · máx. 63,0). Los 0,3 s son el tiempo de la publicación anterior, no un retraso que se acumule.

**Arranque hasta operar**, 7 arranques:

| Arranque | Hora | WiFi | MQTT | Shadow recuperado |
|---|---|---|---|---|
| 18 | 01:17:02 | 2,38 s | 32,78 s | 33,43 s |
| 19 | 01:22:24 | 9,58 s | 35,80 s | 36,67 s |
| 20 | 01:33:31 | 7,61 s | 35,03 s | 35,69 s |
| 21 | 01:38:46 | 10,97 s | 39,24 s | 40,21 s |
| 22 | 01:54:04 | 7,62 s | 35,98 s | 36,96 s |
| 23 | 01:55:23 | 9,78 s | 33,69 s | 34,45 s |
| 25 | 06:20:00 | 7,82 s | 10,99 s | 12,13 s |

WiFi: 2,4 a 11,0 s. Hasta tener el Shadow en memoria: 12,1 a 40,2 s, los dos por debajo de los 60 s declarados. **Hay un detalle sin explicar:** en los seis primeros arranques el tramo entre WiFi y MQTT tardó unos 25 s, y en el de 06:20 solo 3 s. No se midió qué lo causa, así que no se afirma una razón.

**Estabilidad prolongada.** La ventana de 130 min tuvo **un reinicio no provocado a las 06:20:00**, 20 min después de empezar: aparece `[SISTEMA] arranque=25` y el `seq` vuelve a 1. Los 110 min posteriores corrieron sin reinicios, por encima de los 30 min de referencia del enunciado, pero **la ventana completa no fue continua** y así se declara. Cobertura: 116 reportes donde cabían ~130, el 89 %; la diferencia es el hueco del reinicio y la reconexión. **La causa no está determinada**: puede ser alimentación, el watchdog o un cable movido. Para cerrarlo hay que repetir la ventana sin tocar la maqueta y leer el campo `rst:` de la línea de arranque, que dice si fue corte de energía, watchdog o pánico.

**Estado de los sensores en cada ventana:**

| | 20261210-011701 | estabilidad |
|---|---|---|
| Sensor de agua, `raw` | 4095 fijo | 0 a 4095 |
| `agua=1` | 100 % de 11 787 muestras | 11,2 % de 11 875 muestras |
| LDR, `raw` | 4095 fijo | 0 a 4095 |
| Líneas de serial corruptas | 34 | 2 |

En la primera ventana **las dos entradas analógicas estuvieron saturadas en 4095 todo el tiempo**: el sensor de agua marcando agua sin parar y el LDR a pleno. En la segunda las dos varían con normalidad. Las 34 líneas corruptas de la primera ventana son tramas de serial cortadas, no datos malos: se detectan porque el prefijo `[SENSOR]` llega mutilado.

### 4.4 Lógica automática: funciona, pero sin medición de tiempo

**Estado: Parcial.** Hay que separar dos cosas que no son lo mismo.

**Lo que sí está verificado: las seis reglas actúan en la cuenta real.** La evidencia son los eventos que quedaron guardados en `tendedero_historico` el 09 y el 10 de diciembre, visibles en los reportes (`docs/final/`):

| Regla | Evidencia de que actuó | Dónde |
|---|---|---|
| **R1** lluvia → resguardar | 2 resguardos por lluvia contados por el reporte C | `docs/final/reportes/03-proteccion.jpg` |
| **R5** noche → resguardar | 1 resguardo al anochecer contado por el reporte C | `docs/final/reportes/03-proteccion.jpg` |
| **R6** ropa seca | Dos eventos `carga` de la carga `1001` en el histórico (`secando` y `seca`) y la carga al 100 % en el reporte | `docs/final/aws/03-historico-eventos-carga.jpg`, `docs/final/reportes/06` |
| **R3** alerta sin reporte | 3 alertas R3 en `tendedero-prueba2` | `docs/final/reportes/06-filtro-tendedero-prueba2.jpg` |
| **R4** exceso de movimientos | Evaluada sin necesidad de ajustar la espera (0 ajustes con 6 movimientos automáticos, por debajo del umbral de 7) | `docs/final/reportes/03-proteccion.jpg` |
| Origen de cada movimiento | 6 movimientos `edge`, 0 `nube`, 17 `voz` | `docs/final/reportes/03-proteccion.jpg` |

Esto cubre RF13 en lo funcional: las reglas corren, escriben por `desired` y sus eventos quedan con su `origen`.

**Lo que NO está verificado: el tiempo de respuesta de cada regla, con las 10 repeticiones que pide §2.2.** Las pruebas `edge` (R1), `luz` y `r3` se lanzaron 6, 6 y 5 veces y **ninguna produjo una medición válida**. En las 24 015 líneas del registro:

- `wifi_cortado`: 0 apariciones
- `resguardado`: 0 apariciones
- respuesta a los 12 `auto` y a los 5 `wifi_off` enviados: ninguna
- `[OPERACION] modo=manual` en los 6 arranques, nunca `automatico`

**Causa.** La placa tenía cargado el perfil de producción (`tendedero_shadow`) y no el de ensayo (`tendedero_ensayo`), que es el único que acepta órdenes por el puerto serie. El firmware ignoró todos los comandos. Sin `modo = automatico` las reglas del Edge no pueden actuar, y por eso no hay un solo movimiento a `resguardado` aunque `agua=1` estuvo activo el 100 % del tiempo.

Tampoco se escribió `resumen.md` en esa carpeta: la tanda quedó colgada en `prueba luz 6/10` a las 01:56 esperando una confirmación, y el puerto se cerró a las 05:59.

**Qué lo resuelve**, con las 10 repeticiones que pide §2.2 del enunciado:

```
pio run -e tendedero_ensayo -t upload
py tools\probar_esp32.py --puerto COM3 --pruebas edge luz r3 --ciclos 10
```

El firmware de ensayo se reconoce porque responde a `auto` con un cambio de `[OPERACION] modo=` y a `wifi_off` con `wifi_cortado`. Mientras eso no se corra, **el tiempo de respuesta** de R1, R5, R6 y R3 queda **No verificado** y no se reporta ningún número para él. Que las reglas funcionan sí está evidenciado, arriba. Las mediciones de tiempo de R1, R5, R2 y R3 de la práctica 4 siguen en [INFORME_P4.md](INFORME_P4.md) §4.4, con una sola corrida cada una.

### 4.5 Integridad del almacenamiento en DynamoDB

**Estado: Parcial.** Lo que funciona y lo que falta medir:

| | Estado | Evidencia |
|---|---|---|
| El `seq` y el `arranque` llegan a la tabla con cada lectura | **Verificado** | `docs/final/aws/04-almacenamiento-descarte-carga-invalida.jpg`: la lectura con `seq` y `arranque` se guarda (`Guardados 1 items`) |
| Los ítems inválidos se descartan con su motivo (RF11) | **Verificado** | Misma captura: `carga.progreso=150 fuera de rango 0..100` |
| Los reportes leen el histórico real | **Verificado** | Las 8 capturas de `docs/final/reportes/` |
| **El cruce uno a uno publicado ↔ guardado, por `seq`** | **No verificado** | — |

El cruce uno a uno entre los reportes publicados y los ítems de `tendedero_historico` no se pudo ejecutar:

```
botocore.exceptions.ClientError: An error occurred (AccessDeniedException) when calling
the Query operation: User: arn:aws:iam::...:user/Sam is not authorized to perform:
dynamodb:Query on resource: .../table/tendedero_historico because no identity-based
policy allows the dynamodb:Query action
```

Es un permiso que falta en el **usuario IAM** que corrió la medición, no un defecto del sistema ni de las Lambdas: las Lambdas tienen su propio rol con `PutItem` y `Query`. La misma causa explica el único `[FALLA]` de `04-herramientas.txt` (`IAM: Query/PutItem/DeleteItem en vinculaciones`).

**La herramienta está lista y probada**: `tools/medir_almacenamiento.py` cruza **por identificador** (`seq` + `arranque`), no por cantidad, y además detecta duplicados y cuenta las lecturas que llegaron sin `seq`. Sus pruebas pasan contra AWS simulado (`02-lambdas.txt`). Lo único que falta es el permiso:

```
# darle dynamodb:Query al usuario sobre tendedero_historico y tendedero_vinculaciones
py tools\pruebas_pf.py --fase analisis
```

Debe imprimir `Cruce: por identificador` y un porcentaje. Lo que **sí** quedó verificado es la integridad del tramo ESP32 ↔ IoT Core: 219/219 (§4.3), y que el identificador existe en los ítems guardados, que es la precondición del cruce.

### 4.6 Configuración de red por portal cautivo (RF16)

**Estado: Parcial.**

| Qué | Resultado | Evidencia |
|---|---|---|
| El portal levanta su propio AP sin credenciales guardadas | Verificado | AP `Tendedero-XXXX` visible |
| El usuario configura una red nueva desde el portal | Verificado: red `ELEFANTE` configurada y guardada | `[RED] conectando a la red guardada ssid=ELEFANTE` en los 7 arranques |
| Las credenciales persisten entre reinicios | **Verificado 7 veces**: los 7 arranques del log reconectaron a la red guardada sin intervención | `20261210-011701/log.csv`, `estabilidad-*.csv` |
| Reapertura del portal sin reprogramar | Implementado y probado a mano (pulsador 3 s) | `LogicaRed` + 7 casos en `tests/firmware_host/test_logica_red.cpp` (sin credenciales, red ausente, la red vuelve con alguien en el portal, el portal vence, pulsador, pulsador al encender, corte de ensayo) |
| Comportamiento con clave incorrecta o red ausente | Implementado: tras 15 s sin conectar vuelve al portal; tras 60 s sin red lo reabre | Lógica probada en la PC; **no cronometrado con el objeto físico** |
| Tiempo para configurar una red nueva | **No cronometrado** con 10 repeticiones | — |

Las 7 reconexiones automáticas son la evidencia más fuerte de RF16: el requisito central es que las credenciales persistan y el objeto vuelva solo a la red, y eso ocurrió 7 de 7 veces, con tiempos de WiFi entre 2,4 y 11,0 s.

### 4.7 Reportes (RF17, RF18)

**Estado: Verificado.** La página corrió contra los datos reales del prototipo. Las ocho capturas están en [docs/final/reportes/](final/reportes/) y su descripción en [docs/final/README.md](final/README.md); los datos son del `tendedero-inteligente` del 04/12 al 10/12, generados el 10/12 entre 01:12 y 02:26.

| Qué pide RF17 / RF18 | Resultado | Evidencia |
|---|---|---|
| Reportes **implementados**, no mockups | Los cuatro corren y devuelven indicadores | `01-secado.jpg` a `04-estado-del-equipo.jpg` |
| Con **datos reales** de DynamoDB | Verificado | Las mismas cuatro capturas |
| Indicadores útiles para decidir | Reporte A: ropa ligera al 0 %, le falta 1 h 30 min de sol pleno porque está lloviendo. B: última hora para tender ligera 18:00. C: 2 R1, 1 R5, 0 R6; 6 movimientos `edge`, 0 `nube`, 17 `voz`. D: sensor de agua en «Revisar» por 4 cambios en 30 min; LDR «Bien»; 4 desconexiones de más de 5 min | `01` a `04` |
| **Filtro por *Thing*** | Verificado: al elegir `tendedero-prueba2` los reportes cambian a 6 lecturas, 2 eventos y 3 alertas R3 | `06-filtro-tendedero-prueba2.jpg` |
| **Filtro por rango de fechas** | Verificado, incluido el caso sin datos: la página avisa «No hay datos de este tendedero en el período elegido» en lugar de mostrar valores falsos | `05-filtro-hoy-sin-datos.jpg` |
| Flujo automatizado DynamoDB → reporte (RF18) | Function URL con `Auth NONE` + token, CORS con `x-token` y solo `GET`, `max age` 300, sin credenciales | `01-reportes-function-url-cors.jpg`, `02-reportes-variables-entorno.jpg` |
| Frecuencia de actualización declarada | A pedido. CloudWatch registra cada pedido con su duración: **1,5 a 15 ms** con 256 MB | `05-reportes-cloudwatch-duracion.jpg` |
| Sin claves de AWS expuestas | Verificado: el navegador solo manda `x-token`; sin token la respuesta es 401 `{"error": "Token incorrecto"}` | `07-url-sin-token.jpg`, `08-token-incorrecto.jpg` |
| Sin escritura a tablas ni al Shadow | **Probado empíricamente**: una Lambda temporal con el rol `tendedero-reportes-lambda-role` pudo hacer `Query` y recibió `AccessDeniedException` en `PutItem` y `DeleteItem` | `06-iam-reportes-solo-lectura.jpg` |

La prueba del mínimo privilegio merece una nota de método: el simulador de políticas de IAM no servía, porque la cuenta pertenece a una organización de AWS y sus SCP mezclan sus restricciones con el resultado. Se probó con una Lambda real con el mismo rol, que se borró después. Es una verificación más fuerte que el simulador.

**Lo que queda pendiente:** cronometrar de punta a punta el RNF de actualidad (dato escrito en DynamoDB → dato visible en el reporte). Por diseño es la latencia de almacenamiento (máx. 2,0 s medida en P4) más los 15 ms de la Lambda más el refresco manual, pero **no se midió como una sola cadena**.

### 4.8 Costo (RNF ampliado)

`resultados_pf/costo-pf.md`, con 1 tendedero, respaldo cada 60 s y 20 eventos/día:

| Concepto | Por mes | Capa gratuita | Uso |
|---|---|---|---|
| IoT: mensajes | 88 500 | 500 000 | 17,7 % |
| IoT: operaciones de Shadow | 53 040 | 225 000 | 23,6 % |
| IoT: reglas disparadas | 131 400 | 250 000 | **52,6 %** |
| IoT: acciones | 88 200 | 250 000 | 35,3 % |
| Lambda: invocaciones | 97 140 | 1 000 000 | ~10 % |
| DynamoDB: escrituras | 44 430 | 25 escrituras/s | holgado |
| DynamoDB: lecturas | 18 180 | 25 lecturas/s | holgado |

**Costo añadido por los reportes: cero.** La Lambda de reportes y su Function URL entran en la capa gratuita de Lambda, y la herramienta de visualización es un archivo HTML del repositorio. Esa es la segunda razón por la que se descartó QuickSight: su plan de autor cuesta por usuario y mes, lo que multiplicaría por sí solo el costo total del sistema.

El rubro crítico son las **reglas disparadas (52,6 %)**: cada `update/accepted` dispara tres reglas. Con dos tendederos se pasaría del 100 % de ese límite. La salida está en las recomendaciones (§8).

### 4.9 Errores encontrados y análisis

| # | Error | Causa | Qué se hizo |
|---|---|---|---|
| 1 | El LDR leía `raw=0` y `nivel=-210` siempre | El punto medio del divisor no recibía 3V3: contacto abierto en la pata del LDR | Se rehízo la conexión; el LDR pasó a variar entre 0 y 4095 |
| 2 | La tanda de pruebas del objeto físico no midió R1, R5 ni R3 | La placa tenía el perfil de producción, que ignora las órdenes por serial | Documentado en §4.4 con el comando que lo corrige. **Sin resolver** |
| 3 | El cruce de integridad falló con `AccessDeniedException` | Al usuario IAM le falta `dynamodb:Query` | Documentado en §4.5. **Sin resolver** |
| 4 | Dos archivos de evidencia pesaban 63 MB cada uno | La prueba `r3` imprime un aviso en un bucle sin pausa cuando la respuesta llega antes del mínimo; con el ESP32 simulado la respuesta es inmediata y el bucle giró 530 198 veces | Se recortaron las repeticiones dejando una copia y una nota. El veredicto de las pruebas quedó intacto. El bucle del script todavía no tiene pausa |
| 5 | 34 líneas de serial corruptas en la primera ventana y 2 en la segunda | No determinada. Las tramas llegan cortadas, con el prefijo mutilado | No corregido. Es un 0,14 % de las líneas y no afecta las mediciones, porque las líneas corruptas se descartan al parsear |
| 6 | Un reinicio no provocado a los 20 min de la ventana de estabilidad | No determinada | Documentado en §4.3 con el método para identificarla (`rst:`). **Sin resolver** |
| 7 | El L7805CV conseguido no sirve con las pilas disponibles | Dropout de ~2 V: necesita ≥ 7 V y las dos pilas de 3 V dan 6 V | Se mantuvieron los 5 V de la placa, que es lo que el enunciado permite. Analizado en §2.3 |

### 4.10 Alcance estadístico de las mediciones

Lo que tiene n grande y lo que no:

| Medición | n | Alcance |
|---|---|---|
| Integridad de publicación | 219 | Sólido. 219/219 con 0 fallas da un límite superior del 1,4 % de pérdida con 95 % de confianza |
| Latencia publicado → aceptado | 219 | Sólido: la mediana y el p95 son estables entre las dos ventanas (0,329 vs 0,316 s) |
| Frecuencia de reporte | 219 | Sólido |
| Arranque hasta operar | 7 | Suficiente para el orden de magnitud; por debajo de las 10 repeticiones que pide §2.2 |
| Persistencia de credenciales | 7 | Igual: 7 de 7, debajo de 10 |
| Estabilidad prolongada | 1 ventana | Una sola corrida, y con un reinicio. No permite declarar el requerimiento cumplido |
| R1, R5, R6, R3 en el proyecto final | 0 | No verificado |
| Integridad en DynamoDB | 0 | No verificado |

El enunciado pide 10 repeticiones por medición de tiempo. Las tres mediciones con n = 219 lo superan de sobra; las de arranque y persistencia se quedan en 7 y así se declaran.

---

## 5. Resultados

**Lo que el sistema hace, verificado sobre el objeto físico.** El tendedero se conecta solo a la red que se le configuró por el portal, en 2,4 a 11,0 s, y queda operando con su Shadow sincronizado entre 12 y 40 s después de encender. Publica cada 60 s con una desviación de 0,3 s, y en 6 h 52 min de registro continuo **no perdió un solo reporte**: 219 publicados, 219 aceptados, con una latencia mediana de 0,32 s y un p95 de 1,3 s, bastante por debajo de los 5 s declarados. Las credenciales sobrevivieron 7 reinicios sin que nadie volviera a configurar nada.

**Indicadores que los reportes entregan.** Con los datos del prototipo, los cuatro reportes producen:

| Reporte | Indicador | Decisión |
|---|---|---|
| A | Progreso de la carga y hora estimada de secado | A qué hora recoger |
| A | Horas afuera y horas de luz por día; sol evitado por R6 | Si la ropa recibe suficiente sol en ese lugar |
| B | Luz promedio por hora y mejor franja de 4 h | A qué hora tender |
| B | Hora límite para tender cada tipo de tela | Si todavía conviene tender hoy |
| C | Protecciones por regla (R1, R5, R6) y movimientos por origen | Si se puede confiar en el modo automático |
| C | Re-exposiciones seguidas de lluvia | Si subir `minutos_reexponer` |
| D | Tiempo conectado, desconexiones y alertas | Si revisar el WiFi |
| D | Deriva de `lectura_adc` y semáforo de salud | Si limpiar o recalibrar el sensor antes de que R1 falle |

Los cuatro están implementados y **corrieron contra los datos reales del prototipo**: las ocho capturas de [docs/final/reportes/](final/reportes/) muestran los indicadores con los datos del 04/12 al 10/12, los dos filtros obligatorios y el comportamiento sin datos y sin token.

**Análisis crítico de la decisión Edge / Nube.** La separación se sostiene en lo medido. Las tres reglas que están en el Edge comparten dos propiedades: son urgentes y dependen solo de lo que el objeto ve. R1 tiene que actuar en menos de 2,5 s y con el WiFi caído; R6 integra una muestra cada 500 ms, que en la nube serían 170 000 mensajes diarios y el 100 % de la capa gratuita por sí sola. Las tres de la Nube comparten las contrarias: necesitan historia (R2 pregunta cuándo dejó de llover, R4 cuántos movimientos hubo en una hora) o son imposibles en el Edge por definición (R3 detecta que el objeto dejó de hablar). El costo confirma la decisión desde el otro lado: el rubro más cargado son las reglas disparadas con el 52,6 %, justamente porque cada reporte dispara tres; mover R6 a la nube habría reventado ese límite.

**Lo que las mediciones dicen sobre la calidad del sistema.** El tramo ESP32 ↔ IoT Core está sólido: 219 de 219 con 0 pérdidas acota la pérdida real por debajo del 1,4 % con 95 % de confianza. El tramo IoT Core → DynamoDB → reportes está evidenciado de punta a punta con capturas de la cuenta real, pero el **cruce uno a uno por `seq`** no se pudo correr por un permiso del usuario IAM, y los **tiempos** de las reglas no se cronometraron con las 10 repeticiones que pide el enunciado, aunque sí consta que las reglas actuaron. La estabilidad tuvo un reinicio que no se explicó. Esas tres cosas, dichas sin adornos, son el estado real de la entrega.

---

## 6. Atención de las observaciones de la práctica 4 (RF19)

**Fuente:** [Revision_P4_Grupo_6.md](https://github.com/emarin-git/2026_2_SIS-234/blob/1dd957d195f3c737f68e93099fcca41f4c856d9a/Pr%C3%A1ctica%204/Revision_P4_Grupo_6.md) del repositorio de la asignatura. La práctica 4 obtuvo 15/16 (93,75): cuatros en diseño, implementación y resultados, y **3/4 en Pruebas y validaciones**. Todas las observaciones que bajaron el nivel están en ese criterio, así que son las que esta sección atiende primero.

### 6.1 Observaciones que bajaron el nivel (§3.3 de la revisión)

| # | Observación textual de la revisión | Acción realizada | Estado | Evidencia |
|---|---|---|---|---|
| 1 | «**Las reglas automáticas se midieron una sola vez:** R1 (1088 ms), R5 (228.6 s), R2 (51 s) y R3 (5.1 min)… El archivo de R2 llama "Media" a un valor de una sola corrida» | Se agregó `--ciclos N` a `tools/probar_esp32.py`: repite la tanda completa en la misma sesión y numera cada pasada («3/10»). Tiene tres pruebas propias. Con el registro continuo se obtuvo n = 219 en publicación, latencia y frecuencia (§4.3). **La tanda de 10 ciclos de las reglas no produjo mediciones**: la placa tenía el perfil de producción, que ignora las órdenes por serial (§4.4) | **No atendida**: los tiempos de R1, R5, R6, R2 y R3 siguen sin 10 repeticiones | [probar_esp32.py#L814](../tools/probar_esp32.py#L814) (`--ciclos`) · [test_probar_esp32.py#L483-L504](../tests/test_probar_esp32.py#L483-L504) · §4.4 · §4.10 |
| 2 | «**La integridad no se contó uno a uno.** …"Reportes aceptados por AWS (log): 38 · Lecturas en DynamoDB: 39 · Aviso: hay más lecturas que reportes aceptados"… El informe presenta "100 %" sin mencionar ese aviso» | Cada reporte lleva **`seq`** (número de reporte) y **`arranque`** (contador de arranques en NVS) **dentro de `reported`**, porque la regla selecciona solo `state.reported` y no reenvía el `clientToken`. La Lambda de almacenamiento los valida y los guarda en cada lectura. `tools/medir_almacenamiento.py` se reescribió para cruzar **por identificador**, listar perdidos y duplicados y avisar de las lecturas sin `seq`. En la consola de AWS se verificó que una publicación con `seq` y `arranque` se guarda y que una inválida con los mismos campos se descarta con su motivo. El tramo ESP32 ↔ IoT Core dio **219/219** en 6 h 52 min. **El cruce contra DynamoDB no se ejecutó**: al usuario IAM de la medición le faltaba `dynamodb:Query` (§4.5) | **Parcial**: el identificador existe de punta a punta; falta el cruce con la tabla | Firmware: [ClienteShadow.cpp#L626-L631](../firmware/src/ClienteShadow.cpp#L626-L631), [Tendedero.cpp#L399-L400](../firmware/src/Tendedero.cpp#L399-L400) · Lambda: [almacenamiento#L103-L106](../lambda/almacenamiento/lambda_function.py#L103-L106), [#L118-L120](../lambda/almacenamiento/lambda_function.py#L118-L120) · Herramienta: [medir_almacenamiento.py#L44](../tools/medir_almacenamiento.py#L44) · [docs/final/aws/04](final/aws/04-almacenamiento-descarte-carga-invalida.jpg) · commit `e9830c7` |
| 3 | «**Leer las advertencias de las propias herramientas.** El script de almacenamiento avisó que la ventana o el log estaban incompletos, y el informe no lo menciona» | Las herramientas imprimen sus avisos con la palabra `AVISO` (log sin línea de arranque, lecturas duplicadas, lecturas sin `seq`) y `tools/pruebas_pf.py` dice si el cruce fue por identificador o por hora. Este informe comenta los avisos y errores en lugar de omitirlos: §4.9 lista 7 errores, cuatro sin resolver, y §4.3 declara el reinicio no provocado y las líneas de serial corruptas | **Atendida** | [medir_almacenamiento.py#L249-L266](../tools/medir_almacenamiento.py#L249-L266) · [pruebas_pf.py#L219-L221](../tools/pruebas_pf.py#L219-L221) · §4.3 · §4.9 |
| 4 | «**La exactitud del sensor queda en el límite:** 19/20 (5.0 %) frente a una meta de ≤ 5 %, con 20 muestras» | No se repitió la prueba de exactitud en el proyecto final. El dato de la P4 se arrastra y se declara **Parcial** en §1.4, no «cumple» | **No atendida** | §1.4 |
| 5 | «**R4 solo se probó desde la consola y en el caso negativo** (3 movimientos, no actúa). No se verificó que duplique la espera al superar 6 movimientos» | Se cubrió el **caso positivo** con pruebas automatizadas: duplica la espera al superar el límite, cuenta el movimiento que todavía no está guardado, no lo cuenta dos veces, no vuelve a duplicar en la misma hora y respeta el tope de 240 min. En el sistema real, el reporte C registra 0 ajustes porque no se llegó al umbral | **Atendida en pruebas automatizadas**; sin provocarla en la cuenta real | [test_logica.py#L41-L88](../tests/p4/test_logica.py#L41-L88) · [docs/final/reportes/03](final/reportes/03-proteccion.jpg) |

### 6.2 Recomendaciones para próximas entregas (§4 de la revisión)

| # | Recomendación | Acción realizada | Estado | Evidencia |
|---|---|---|---|---|
| 6 | «Repetir las mediciones de las reglas automáticas al menos 5–10 veces e informar la media y el máximo» | Igual que la observación 1: la herramienta repite la tanda, pero la corrida de las reglas no produjo mediciones | **No atendida** | Observación 1 |
| 7 | «Contar la integridad por identificador, no por cantidad» | Igual que la observación 2: `seq` + `arranque`, herramienta reescrita y 219/219 en el tramo ESP32 ↔ IoT Core | **Parcial** | Observación 2 |
| 8 | «Leer las advertencias de las propias herramientas» | Igual que la observación 3 | **Atendida** | Observación 3 |
| 9 | «**No depender de un merge de último minuto.** Revertir un PR el 22-Nov y volver a aplicarlo 7 minutos antes del cierre puso en riesgo que el repositorio respaldara el informe» | El trabajo se subió en 12 commits separados por bloque (R6, portal, `seq`, reportes, pulsador, guía de ensamble, evidencias, firmware, informe), pero **9 de ellos son del 9 y 10 de diciembre**, y la rama `proyecto-final` todavía no está fusionada en `main`, que sigue en el merge de la P4 (`359f5b6`) | **No atendida**: el trabajo volvió a concentrarse en los últimos dos días | `git log 359f5b6..proyecto-final` |
| 10 | «Quitar `lambda_deployment_p3.zip` del repositorio y agregar `*.zip` al `.gitignore`» | El binario se eliminó, `*.zip` está en `.gitignore` y el paquete de la Lambda de Alexa se genera con `tools/empaquetar_lambda.py` | **Atendida** | Commit `913be43` (5-Dic) · [.gitignore#L35](../.gitignore#L35) · [empaquetar_lambda.py](../tools/empaquetar_lambda.py) |

### 6.3 Observaciones menores (§3.2 y §3.4 de la revisión)

| # | Observación | Acción realizada | Estado | Evidencia |
|---|---|---|---|---|
| 11 | «Los fragmentos clave se describen en viñetas, sin enlaces a las líneas exactas del código» | Esta tabla enlaza las líneas exactas de cada cambio. Las secciones 2 y 3 citan archivos y constantes por su nombre (`SECADO_MINUTOS_LIGERA`, `PORTAL_ESPERA_SIN_RED_MS`), pero no las líneas | **Parcial** | Columna «Evidencia» de §6.1 a §6.3 |
| 12 | «La Lambda supervisor usa `Scan` sobre la tabla de dispositivos… conviene mencionarlo como límite de escala» | El supervisor y la Lambda de reportes recorren `tendedero_dispositivos` con `Scan` paginado. Con pocos tendederos es correcto; desde unas decenas conviene un GSI o una lista paginada. Está en las recomendaciones, junto al límite de las reglas disparadas | **Atendida** | [supervisor#L62](../lambda/supervisor/lambda_function.py#L62) · [reportes#L170](../lambda/reportes/lambda_function.py#L170) · §8, recomendación 9 |
| 13 | «El informe es más compacto que la documentación que lo respalda. Muchos resultados remiten a archivos de `resultados_p4/` sin discutirlos en el texto» | Este informe discute los números en el texto: §4.3 trae las tablas de latencia, arranque y estado de los sensores; §4.10 analiza el alcance estadístico de cada medición; §4.9 explica cada error; y cada captura de `docs/final/` está descrita en su [README](final/README.md) | **Atendida** | §4.3 · §4.9 · §4.10 |

### 6.4 Balance de RF19

De las 13 observaciones: **6 atendidas** (3, 5, 8, 10, 12, 13), **3 parciales** (2, 7, 11) y **4 no atendidas** (1, 4, 6, 9). De las 4 sugerencias del docente (§6.5), **3 están atendidas** y la del pronóstico del clima no se implementó, con su justificación.

Las no atendidas se reducen a tres asuntos: **los tiempos de las reglas sin repetir** (1 y 6), **la exactitud del sensor sin repetir** (4) y **el trabajo concentrado en los últimos días** (9). Los dos primeros dependen de correr las mediciones con el perfil de ensayo; el tercero es de proceso y no tiene arreglo retroactivo.

La revisión de la P4 bajó el criterio de Pruebas a 3/4 por las observaciones 1 y 2. En este proyecto final, la 2 está resuelta en el diseño y verificada hasta IoT Core —lo difícil era entender que el `clientToken` no viaja en las reglas—, pero el cruce contra DynamoDB sigue pendiente, y la 1 sigue abierta.

### 6.5 Sugerencias del docente en la revisión de la P4

Además de la revisión escrita, el docente hizo sugerencias de mejora al revisar la práctica 4. Las dos primeras ya están registradas en [CAMBIOS.md](practica4/CAMBIOS.md) como «Sugerencia del docente».

| # | Sugerencia | Acción realizada | Estado | Evidencia |
|---|---|---|---|---|
| S1 | Reportes más inteligentes, que ayuden a decidir y no solo muestren datos | Cada uno de los cuatro reportes termina en una recomendación y dice con cuántos datos se calculó. El reporte A muestra la carga en curso con su hora estimada de secado. El reporte D agrega un **semáforo de salud de los sensores** que avisa antes de que R1 o R5 dejen de funcionar (sensor de agua pegado al umbral, mojado sin fin, calibración de fábrica, LDR sin ciclo de día y noche) | **Atendida** | [reportes#L720](../lambda/reportes/lambda_function.py#L720) (`salud_sensores`) · commit `75a62b2` · [docs/final/reportes/01](final/reportes/01-secado.jpg) y [04](final/reportes/04-estado-del-equipo.jpg) |
| S2 | Responder «¿ya está seca mi ropa?» sin dejarla todo el día al sol | El usuario dice qué tendió («tendí toallas») y el ESP32 suma la **dosis de luz** que recibe la ropa afuera. Al alcanzar el objetivo del tipo de tela, la carga pasa a `seca` y la regla **R6** la resguarda. Alexa responde el avance, cuánto sol falta y si alcanza antes de anochecer | **Atendida** en el firmware, la skill y la Nube. En el prototipo se ve una carga real en curso (reporte A); el paso a `seca` no se observó en el objeto físico (§4.4) | [CargaRopa.h#L26](../firmware/include/CargaRopa.h#L26) · [LogicaEdge.h#L42](../firmware/include/LogicaEdge.h#L42) · [lambda_function.py#L737](../lambda/lambda_function.py#L737) · commits `5128162` y `cd6ca95` |
| S3 | Evitar que se adivinen los códigos de vinculación | Tras **5 códigos inexistentes en una hora**, la vinculación de ese usuario queda en pausa **60 minutos**. El contador se guarda en `tendedero_vinculaciones` con `thingName = "#intentos"`, sin tabla ni permisos nuevos | **Atendida** en pruebas automatizadas | [lambda_function.py#L119-L121](../lambda/lambda_function.py#L119-L121) · [test_lambda_integration.py#L498](../tests/test_lambda_integration.py#L498) · commit `5128162` |
| S4 | Usar el pronóstico del clima como dato externo (recomendación del informe de la P4 que la revisión destacó, §3.4) | **No implementada.** Agrega una dependencia externa y un costo de API, y el pronóstico es de la ciudad, no del patio: el sistema ya decide con sensores locales que miden lo que pasa en el lugar | **No implementada, justificada** | — |

### 6.6 Preparación para la defensa individual (§5 de la revisión)

La revisión indicó que cada integrante debe poder explicar las partes de los otros. Lo que pidió explícitamente, con dónde está en este informe:

| Integrante | Lo que la revisión pide que explique | Dónde está |
|---|---|---|
| Samuel | Por qué R2 y R3 están en una Lambda programada y R4 en una disparada por regla; cómo decide R2 que debe exponer (incluido `origen = edge`); cómo evita R4 la carrera con la Lambda de almacenamiento; qué permisos tiene cada rol | §2.8, §2.9, §3.3 |
| María | Por qué `LogicaEdge` usa funciones puras; cómo se confirma la noche durante 5 min; qué hace el ESP32 al reconectar si R1 actuó sin red; el defecto de `WL_IDLE_STATUS` y su corrección; cómo se calibra el sensor desde Alexa | §2.4, §2.9, §2.11 |
| Katherine | El modelo de DynamoDB (prefijos de `sk`, TTL distinto por tipo, GSI de códigos), las reglas que usan `update/documents` y el cálculo del costo | §2.12, §2.13, §4.8 |
| Los tres | Por qué el ESP32 escribe en `desired` las decisiones del Edge y qué problema evita; por qué el script dio 39 lecturas para 38 reportes y qué implica para el 100 %; el divisor del LDR, por qué los dos sensores van al ADC1 y la alimentación del servo desde VIN; cómo resuelve la skill cuál tendedero usar | §2.9, §4.5, §1.2, §2.3, §2.14 |

Sobre el «39 lecturas para 38 reportes» de P4, que la revisión marca como pregunta de defensa: la causa está explicada en el informe de la práctica 4 —la lectura 39 correspondía a un reporte posterior al cierre del log— y la solución estructural es la de la observación 2: con `seq` dentro de `reported` ya no hace falta que las ventanas coincidan, porque cada ítem se empareja con su reporte por identificador y no por conteo.

## 7. Conclusiones

**La arquitectura Edge / Nube se validó con números, no con criterio.** Las tres reglas urgentes y autosuficientes quedaron en el objeto y las tres que necesitan historia en la nube, y las dos mediciones que podían refutar esa decisión —la latencia y el costo— la confirmaron: 0,32 s de mediana en el viaje al Shadow y un 52,6 % de la capa gratuita gastado en reglas disparadas, que habría reventado si R6 hubiera integrado su dosis en la nube.

**El portal cautivo convirtió un prototipo de laboratorio en un objeto transportable.** Es el cambio con más efecto práctico de todo el proyecto final: en la práctica 4, mover el tendedero a otra casa obligaba a recompilar; ahora se configura desde un teléfono en menos de un minuto y las credenciales sobrevivieron 7 reinicios de 7. Como efecto secundario, el repositorio dejó de contener credenciales de WiFi.

**R6 es la regla que le da sentido al histórico.** Sin ella el sistema protegía la ropa pero no sabía cuándo estaba lista, y los reportes mostraban actividad sin conclusión. Con ella el reporte A puede decir una hora, y el reporte C puede contar cuántas veces el sol fue aprovechado y no desperdiciado. La estimación por dosis de luz no reemplaza un sensor de humedad y el informe no pretende que lo haga.

**El tramo que medimos está sólido; el que no medimos no lo sabemos.** 219 de 219 reportes aceptados en casi siete horas acota la pérdida por debajo del 1,4 % con 95 % de confianza, y eso es un resultado del que se puede hablar en una defensa. Al mismo tiempo, R1, R5, R6, R3 y la integridad en DynamoDB quedaron sin verificar, por un perfil de firmware equivocado y un permiso IAM faltante. Ninguna de las dos es un defecto del diseño y las dos se resuelven con un comando, pero **mientras no se corran, el requerimiento no está cumplido** y así se declara.

**La lección de proceso.** Los dos pendientes tienen la misma raíz: nadie verificó la precondición antes de lanzar una tanda de horas. La placa no tenía el perfil de ensayo y el usuario no tenía el permiso; en los dos casos la señal estaba en las primeras líneas de salida y se descubrió al revisar el registro completo, al final. Una comprobación de 10 segundos al inicio de cada fase —mandar `auto` y ver si el modo cambia, hacer un `Query` de prueba— habría ahorrado las dos pérdidas.

---

## 8. Recomendaciones

**Para cerrar esta entrega** (en orden de impacto):

1. **Cargar el perfil de ensayo y correr las 10 repeticiones de R1, R5, R6 y R3.** Es lo único que separa cuatro requerimientos de "No verificado" a "Verificado". `pio run -e tendedero_ensayo -t upload` y después `probar_esp32.py --ciclos 10`.
2. **Dar `dynamodb:Query` al usuario de las mediciones** sobre `tendedero_historico` y `tendedero_vinculaciones`. Desbloquea a la vez la integridad en DynamoDB (§4.5) y la captura de los reportes con datos reales (§4.7), que RF17 pide explícitamente.
3. **Repetir la ventana de estabilidad sin tocar la maqueta** y leer el campo `rst:` del arranque, para saber si el reinicio de las 06:20 fue energía, watchdog o pánico.
4. **Poner una pausa en el bucle de la prueba `r3`** (`tools/probar_esp32.py`): sin ella cualquier corrida futura vuelve a generar 63 MB de evidencia inútil.

**Hacia un uso real** del producto:

5. **Sensor de humedad en la ropa**, para que R6 mida en lugar de estimar. La estimación por dosis de luz es honesta pero no sabe si la carga venía escurrida o goteando.
6. **Alimentación autónoma del servo.** La maqueta usa los 5 V de la placa por USB. Para un tendedero de patio hacen falta 7,5–9 V de entrada a un regulador de 5 V con disipador, o mejor un regulador conmutado (menos pérdida que el lineal, que disiparía ~0,8 W), y un condensador grande junto al servo para los picos de arranque.
7. **Reducir las reglas disparadas antes de agregar un segundo tendedero.** Con el 52,6 % de la capa gratuita gastado por un solo objeto, dos lo pasan. La vía más directa es que `tendedero_lecturas` y `tendedero_cambios` compartan una sola regla, o filtrar en el SQL las lecturas de respaldo que no cambian nada.
8. **Protección física del sensor de lluvia.** La ventana donde quedó saturado en 4095 (§4.3) es exactamente lo que pasaría con suciedad acumulada, y el semáforo de salud del reporte D está pensado para avisarlo antes de que R1 deje de funcionar. Conviene cerrar el ciclo: que la alerta llegue por voz, no solo al reporte.
9. **Cambiar el `Scan` de `tendedero_dispositivos` por un acceso paginado o un GSI** antes de pasar de unas decenas de tendederos. Lo usan la Lambda del supervisor y la de reportes para recorrer los equipos registrados: con uno o dos es gratis y correcto, pero crece con la tabla y no con el resultado. Lo señaló la revisión de la práctica 4 (§6.3, observación 12).
10. **Rotar el token de los reportes** y considerar firmar las peticiones, si la página se publica fuera de la red local.

---

## 9. Anexos

| Anexo | Contenido |
|---|---|
| [resultados_pf/00-INDICE.md](../resultados_pf/00-INDICE.md) | Índice de toda la evidencia, con cómo regenerarla |
| `resultados_pf/pruebas-locales/01` a `06` | Salida de las 180 pruebas automatizadas, por grupo |
| [resultados_pf/pruebas-locales/07-rnf-medido.md](../resultados_pf/pruebas-locales/07-rnf-medido.md) | Mediciones de RNF con su método de cálculo |
| `resultados_pf/20261210-011701/log.csv` | Registro crudo del serial, 282 min, 24 015 líneas |
| `resultados_pf/estabilidad-20261210-055935.csv` | Registro crudo del serial, 130 min, 24 007 líneas |
| `resultados_pf/costo-pf.md` | Estimación de costo mensual |
| `resultados_pf/planillas/P01` a `P13` | Una planilla por medición, con criterio, método y resultado |
| [hardware/CONEXIONES_FINAL.md](../hardware/CONEXIONES_FINAL.md) | Conexiones pin por pin de la maqueta |
| [CONTRATO.md](CONTRATO.md) | Contrato del Shadow y reglas del `delta` |
| [GUIA_AWS.md](GUIA_AWS.md) | Despliegue en AWS paso a paso |
| [ALEXA.md](ALEXA.md) | Skill: modelo, intents y pruebas |
| [aws/reglas/](../aws/reglas) · [aws/iam/](../aws/iam) · [aws/cloudformation/](../aws/cloudformation) | Reglas de IoT, políticas IAM y plantillas exportadas |
| [alexa/interaction-model-es-MX.json](../alexa/interaction-model-es-MX.json) | Modelo de interacción de la skill |
| [reportes/index.html](../reportes/index.html) | Página de los cuatro reportes |
| [lambda/reportes/lambda_function.py](../lambda/reportes/lambda_function.py) | Lambda de reportes, solo lectura |
| [INFORME.md](INFORME.md) · [INFORME_P4.md](INFORME_P4.md) | Informes de las prácticas 3 y 4, sin sobrescribir |
