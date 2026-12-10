# Conexiones del proyecto final: pulsador del portal Wi-Fi (RF16)

Amplía [CONEXIONES.md](CONEXIONES.md) (sensor de agua en GPIO34 y servo en GPIO26) y [CONEXIONES_P4.md](CONEXIONES_P4.md) (LDR en GPIO35 y LED en GPIO27), que no cambian. Se agrega un pulsador que abre el portal cautivo para configurar el Wi-Fi sin reprogramar el ESP32. El armado completo y el diagrama del circuito están en [GUIA_ENSAMBLE.md](GUIA_ENSAMBLE.md).

## Pulsador en GPIO33

El pulsador va entre GPIO33 y GND. No lleva resistencia: el firmware activa el pull-up interno del pin (`INPUT_PULLUP`). Suelto, el pin lee 3,3 V (`HIGH`). Presionado, lo une a GND (`LOW`).

Se eligió GPIO33 porque no interviene en el arranque del ESP32. GPIO0, 2, 5, 12 y 15 sí intervienen: con uno de ellos presionado al encender, el ESP32 puede entrar en modo de descarga o no arrancar. Por eso el pulsador se puede mantener presionado al encender.

| Desde | Hasta |
|---|---|
| una pata del pulsador | `D33` / GPIO33 |
| la otra pata | `GND` |

Da igual cuál pata va a cada lado.

## Uso

- **Presionado al encender** (o al pulsar `EN`): el portal se abre en cuanto el programa arranca. El monitor serie muestra `[RED] pulsador presionado al encender` y `[RED] portal abierto … motivo=boton_al_encender`.
- **Mantenido 3 s con el programa en marcha**: el portal también se abre, con `motivo=boton`.

Con el portal abierto, el LED parpadea. Rotular el pulsador en la maqueta: «Configurar Wi-Fi».

## Comprobar el cableado

1. Cargar `tendedero_shadow` y abrir el monitor serie (115200 baudios).
2. Mantener el pulsador 3 s: debe aparecer `[RED] portal abierto … motivo=boton`.
3. Pulsar `EN` con el pulsador presionado y soltarlo después de 1 s: debe aparecer `motivo=boton_al_encender`.
