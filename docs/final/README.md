# Evidencias del proyecto final

Capturas de las pruebas de AWS y de los reportes del 10/12/2026, hechas en la cuenta del equipo (región `us-east-2`).

Datos ocultos en las capturas: la URL de la Function URL, el token de reportes y el endpoint de AWS IoT. Ninguna muestra el número de cuenta.

## AWS ([aws/](aws/))

| Captura | Prueba | Resultado |
|---|---|---|
| [01-reportes-function-url-cors.jpg](aws/01-reportes-function-url-cors.jpg) | Function URL de `tendedero_reportes` | Auth `NONE` (el acceso lo controla el token); CORS con origen `*`, cabecera `x-token`, método `GET`, *max age* 300, sin credenciales |
| [02-reportes-variables-entorno.jpg](aws/02-reportes-variables-entorno.jpg) | Variables de entorno de `tendedero_reportes` | Las 5 variables: tablas, endpoint, token y `ZONA_HORARIA_MIN = -240` |
| [03-historico-eventos-carga.jpg](aws/03-historico-eventos-carga.jpg) | Eventos de carga (R6) publicados por MQTT en `tendedero-prueba2` | Dos eventos `carga` de la carga `1001`: `secando` y `seca`, además de los eventos de agua y posición |
| [04-almacenamiento-descarte-carga-invalida.jpg](aws/04-almacenamiento-descarte-carga-invalida.jpg) | Lectura válida y carga con `progreso = 150` | La lectura con `seq` y `arranque` se guarda (`Guardados 1 items`). La carga inválida se descarta: `carga.progreso=150 fuera de rango 0..100` |
| [05-reportes-cloudwatch-duracion.jpg](aws/05-reportes-cloudwatch-duracion.jpg) | Pedidos a `tendedero_reportes` en CloudWatch | Cada pedido queda registrado con su duración. Las respuestas visibles tardan entre 1,5 y 15 ms, con 256 MB |
| [06-iam-reportes-solo-lectura.jpg](aws/06-iam-reportes-solo-lectura.jpg) | Mínimo privilegio: Lambda temporal con el rol `tendedero-reportes-lambda-role` | `Query` permitido; `PutItem` y `DeleteItem` rechazados con `AccessDeniedException`. La Lambda de prueba se borró después |
| [07-presupuesto-alerta.jpg](aws/07-presupuesto-alerta.jpg) | Alerta de facturación | Presupuesto de USD 1,00: usado USD 0,00 y pronóstico de USD 0,03 para el mes |
| [08-cost-explorer-mes.jpg](aws/08-cost-explorer-mes.jpg) | Costo real del último mes (10/11 al 10/12) | USD 0,00 en 8 servicios |

El simulador de políticas de IAM no sirvió para la prueba 06: la cuenta pertenece a una organización de AWS y sus SCP mezclan sus propias restricciones con el resultado. Por eso se probó con una Lambda real que usa el mismo rol.

## Reportes ([reportes/](reportes/))

Página [reportes/index.html](../../reportes/index.html) conectada a la Lambda `tendedero_reportes`, con datos reales del prototipo `tendedero-inteligente` del 04/12 al 10/12, generados el 10/12 entre la 01:12 y las 02:26.

| Captura | Reporte o prueba | Qué muestra |
|---|---|---|
| [01-secado.jpg](reportes/01-secado.jpg) | A. Secado | Ropa ligera tendida a las 18:56, al 0 %. No avanza porque está lloviendo; le falta 1 h 30 min de sol pleno. Las horas afuera y con luz solo se cuentan el 09/12 y el 10/12, los días con lecturas |
| [02-mejor-momento.jpg](reportes/02-mejor-momento.jpg) | B. Mejor momento para tender | Última hora para tender ropa ligera: 18:00. Lluvia por hora y luz promedio, calculadas con 1 día de lecturas |
| [03-proteccion.jpg](reportes/03-proteccion.jpg) | C. Protección | 2 resguardos por lluvia (R1), 1 al anochecer (R5) y 0 al secarse (R6). El tendedero se movió 6 veces solo, 0 por la nube y 17 por voz. La espera no tuvo que ajustarse (R4) |
| [04-estado-del-equipo.jpg](reportes/04-estado-del-equipo.jpg) | D. Estado del equipo | Sensor de agua en «Revisar»: cambió 4 veces en menos de 30 min el 09/12 a las 18:13. En seco marca 110, lejos del umbral de 648, y con agua 4095. LDR en «Bien». Conectado el 2,5 % del período, con 4 desconexiones de más de 5 min y 23 movimientos del brazo el 09/12 |
| [05-filtro-hoy-sin-datos.jpg](reportes/05-filtro-hoy-sin-datos.jpg) | Filtro de fechas «Hoy» sin lecturas | La página avisa «No hay datos de este tendedero en el período elegido» y los reportes piden más datos en lugar de mostrar valores falsos |
| [06-filtro-tendedero-prueba2.jpg](reportes/06-filtro-tendedero-prueba2.jpg) | Filtro de tendedero: `tendedero-prueba2` | Los reportes cambian a los datos de las pruebas por MQTT: 6 lecturas, 2 eventos y 3 alertas R3. La carga de prueba `1001` aparece seca al 100 % |
| [07-url-sin-token.jpg](reportes/07-url-sin-token.jpg) | La URL abierta sin token | `{"error": "Token incorrecto"}`, con respuesta 401 |
| [08-token-incorrecto.jpg](reportes/08-token-incorrecto.jpg) | Token equivocado en la página | «Token incorrecto: revísalo en «Conexión con AWS»» |
