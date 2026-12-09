# Skill de Alexa — práctica 4

Pasos para actualizar la Skill que ya funciona con la práctica 3, y la lista de frases para probarla. La [documentación de Alexa de la práctica 3](../ALEXA.md) se conserva sin cambios, con sus capturas y resultados.

No cambian el nombre de invocación (`tendedero inteligente`), el idioma (`es-MX`), el endpoint ni el Skill ID.

## 1. Actualizar el modelo de interacción

1. Abrir la Skill en la **Alexa Developer Console → Build**.
2. En el menú izquierdo, abrir **Interaction Model → JSON Editor**.
3. Reemplazar todo el contenido por [interaction-model-es-MX.json](../../alexa/interaction-model-es-MX.json).
4. Elegir **Save** y después **Build skill**. Esperar a que la compilación termine sin errores.

Hacerlo **después** de que la Lambda nueva esté desplegada ([GUIA_AWS.md](GUIA_AWS.md), paso 5). Con el modelo nuevo y la Lambda antigua, los intents nuevos no tendrían quién los atienda.

## 2. Qué cambió en el modelo

| Intent | Cambio |
|---|---|
| `VincularThingIntent`, `CambiarThingIntent` | El slot `thing_name` (`AMAZON.SearchQuery`) pasa a ser `codigo` (`AMAZON.NUMBER`). Alexa pide el código si falta y lo confirma antes de enviarlo. |
| `AbrirCubiertaIntent` | Se reemplaza por `ExponerTendederoIntent`. |
| `CerrarCubiertaIntent` | Se reemplaza por `ResguardarTendederoIntent`. |
| `ConsultarCubiertaIntent` | Se reemplaza por `ConsultarPosicionIntent`. |
| `CalibrarSensorIntent` | **Nuevo.** Slot `condicion` del tipo propio `CondicionSensor` (`seco` / `mojado`, con sinónimos). |
| `ConsultarCalibracionIntent` | **Nuevo.** |
| `DesvincularThingIntent`, `ConsultarAguaIntent` | Solo cambian algunas frases ("objeto" pasa a "tendedero"). |
| `TenderRopaIntent` | **Nuevo (después de la entrega).** «Tendí toallas»: slot `tipo` del tipo propio `TipoRopa` (`ligera`, `media`, `pesada`, con sinónimos de prendas y telas) y `nombre`. Empieza el conteo de secado (R6). |
| `ConsultarSecadoIntent` | **Nuevo (después de la entrega).** «¿Ya está seca mi ropa?». |

### Varios tendederos por usuario

| Intent | Cambio |
|---|---|
| `VincularThingIntent` | Nuevo slot `nombre` (tipo propio `NombreTendedero`). Después de confirmar el código, Alexa pregunta: «¿Qué nombre le pones a este tendedero?». |
| `CambiarThingIntent` | **Se elimina.** Para agregar otro tendedero se usa `VincularThingIntent`. |
| `ListarTendederosIntent` | **Nuevo.** «qué tendederos tengo». |
| Todos los que actúan sobre un tendedero (agua, posición, calibración, modo, espera, luz y desvincular) | Slot `nombre` opcional, para nombrarlo en la frase: «resguarda el tendedero del patio». |

Con un solo tendedero no hace falta nombrarlo. Con varios y sin nombre en la frase, la Lambda pide el slot con `Dialog.ElicitSlot`: Alexa pregunta «¿En cuál tendedero? Tienes patio o terraza», el usuario responde «el del patio» y la orden se cumple sin repetirla.

`NombreTendedero` trae valores de ejemplo (patio, terraza, azotea, balcón…), pero Alexa también reconoce otros nombres.

### Confirmación del código

El modelo incluye una sección `dialog` con delegación automática. Para vincular y cambiar, Alexa se encarga de dos cosas antes de llamar a la Lambda:

- Si el usuario no dice el código, lo pide: «Dime el código de seis dígitos que está en la etiqueta de tu tendedero».
- Cuando lo tiene, lo repite dígito por dígito y pregunta si es correcto. Si el usuario dice que no, lo vuelve a pedir.

Así se evita vincular un tendedero equivocado por un error de reconocimiento. La Lambda valida igualmente el formato y la existencia del código.

## 3. Frases para probar

Usar **Test → Development**, en español (MX). Los códigos son los de ejemplo de la [guía de AWS](GUIA_AWS.md): `483920` para el tendedero físico y `715204` para el de prueba.

| # | Frase | Respuesta esperada |
|---|---|---|
| 1 | abre tendedero inteligente | Bienvenida con las operaciones disponibles. |
| 2 | hay agua en el sensor *(sin vínculo)* | «No tienes un tendedero vinculado…» |
| 3 | vincula mi tendedero con el código 715204 | Alexa confirma el código; al responder «sí», pregunta el nombre; al responder «terraza»: «He vinculado tu tendedero terraza…» |
| 4 | vincula mi tendedero | Alexa pide el código. |
| 5 | vincula mi tendedero con el código 999999 | «No encontré un tendedero con ese código…» |
| 6 | hay agua en el sensor | «El sensor detecta agua» o «El sensor no detecta agua». |
| 7 | cómo está el tendedero | «Según el último reporte, el tendedero está…» y el motivo: lluvia, noche, orden de voz o modo manual. |
| 8 | resguarda la ropa | «He solicitado que el tendedero quede resguardado…» |
| 9 | expón el tendedero | «He solicitado que el tendedero quede expuesto…» |
| 10 | vincula el tendedero del patio con el código 483920 | Confirma el código y agrega el tendedero físico: «Ahora tienes 2 tendederos: patio y terraza…» |
| 10a | qué tendederos tengo | «Tienes 2 tendederos: patio y terraza…» |
| 10b | hay agua en el tendedero de la terraza | «Tendedero terraza: el sensor…» |
| 10c | resguarda la ropa | «¿En cuál tendedero? Tienes patio o terraza». Responder «el del patio»: «Tendedero patio: he solicitado…» |
| 10d | resguarda el tendedero de la azotea | «No tienes un tendedero llamado azotea…» |
| 11 | calibra el sensor seco en el patio | «He solicitado la calibración en seco… di: calibra el sensor mojado». |
| 12 | calibra el sensor mojado en el patio | «He solicitado la calibración con agua…» |
| 13 | calibra el sensor | Alexa pregunta en qué condición está el sensor. |
| 14 | cómo está la calibración | Aplicada, rechazada, caducada, pendiente o de fábrica. |
| 15 | desvincula mi tendedero | Con dos tendederos: «¿Cuál quieres desvincular? Tienes patio o terraza». |
| 15a | la terraza | «He desvinculado el tendedero terraza. Tu tendedero se llama patio». |
| 15b | desvincula mi tendedero | Con uno solo: «He eliminado la vinculación de tu tendedero». |
| 16 | ayuda | Lista de operaciones. |
| 17 | ya está seca mi ropa *(sin carga)* | «No sé qué ropa tendiste…» y cómo decirlo. |
| 18 | tendí toallas en el patio | «…ropa pesada… necesita unas 5 horas de sol…» y si se guardará sola (automático) o no (manual). |
| 19 | tendí ropa *(sin tipo)* | Alexa pregunta qué se tendió. Responder «camisas»: ropa media, unas 3 horas. |
| 20 | ya está seca mi ropa | Antes de que el ESP32 confirme: «Todavía no recibo la carga…». Después: el porcentaje y cuánto falta con buena luz, o que es probable que ya esté seca. |
| 21 | vincula mi tendedero con el código 999999 *(5 veces)* | Del tercer intento en adelante avisa cuántos quedan; al quinto, la vinculación queda en pausa una hora. Usar un usuario de prueba: la pausa también bloquea el código correcto. |

Notas para la prueba:

- Con dos tendederos, las frases sin nombre (13 y 14) hacen que Alexa pregunte cuál: responder «el del patio».
- Las frases 11 a 14 necesitan el tendedero físico vinculado (frase 10), encendido y conectado. Con el Thing de prueba, la calibración queda siempre «pendiente», porque no hay un ESP32 que la atienda.
- Para la frase 11 el sensor debe estar seco; para la 12, mojado. Si se pide «seco» con el sensor mojado, la calibración se rechaza y se conservan los valores anteriores.
- Cerrar la conversación no elimina el vínculo.
- Las frases 18 a 20 con el Thing de prueba quedan en «Todavía no recibo la carga», porque no hay un ESP32 que la confirme. Para ver el progreso sin esperar horas, en el perfil `tendedero_ensayo` se puede tender por el monitor serie (`tender_ligera`, `tender_media`, `tender_pesada`) y editar `reported.carga` a mano en el Shadow de `tendedero-prueba2`.

## 4. Límites conocidos

- El modelo no se pudo compilar ni probar en la consola de Alexa desde el repositorio. La primera compilación es la verificación real del JSON, en particular de la sección `dialog` y de la confirmación del código con SSML.
- Si la confirmación del código diera problemas en la consola, se puede poner `"confirmationRequired": false` en el slot `codigo` y quitar el *prompt* `Confirm.Slot…`. La Lambda funciona igual con o sin confirmación.
- La pregunta «¿En cuál tendedero?» usa `Dialog.ElicitSlot` desde la Lambda en intents sin diálogo propio, con la delegación automática activada. La primera prueba en la consola confirma que Alexa devuelve la respuesta al mismo intent.
- Si Alexa entiende el nombre con el artículo («del patio»), la Lambda lo quita igual. Si confunde un nombre poco común, conviene agregarlo como valor de `NombreTendedero`.
- La Lambda responde a la calibración sin esperar al dispositivo. El resultado se consulta después con «cómo está la calibración».
