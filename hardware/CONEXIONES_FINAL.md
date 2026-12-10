# Conexiones del proyecto final: pulsador del portal Wi-Fi (RF16)

Amplía [CONEXIONES.md](CONEXIONES.md) (sensor de agua en GPIO34 y servo en GPIO26) y [CONEXIONES_P4.md](CONEXIONES_P4.md) (LED en GPIO27), que no cambian. **El LDR se movio de GPIO35 a GPIO32** (ver al final). Se agrega un pulsador que abre el portal cautivo para configurar el Wi-Fi sin reprogramar el ESP32. El armado completo y el diagrama del circuito están en [GUIA_ENSAMBLE.md](GUIA_ENSAMBLE.md).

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

## Cambio de pin del LDR: GPIO35 -> GPIO32

En la practica 4 el LDR estaba en GPIO35. En la maqueta del proyecto final esta en
**GPIO32**, para dejar libres los pines del borde superior al sensor de agua y al
servo. El valor vigente es el de `firmware/include/config.h`
(`PIN_LDR_ANALOGICO`); lo que diga CONEXIONES_P4.md corresponde a esa practica y
no se modifica.

| Desde | Hasta |
|---|---|
| una pata del LDR | `3V3` |
| la otra pata del LDR | `D32` / GPIO32 **y** un extremo de la resistencia de 10 kOhm |
| el otro extremo de la resistencia | `GND` |

El punto medio del divisor (LDR arriba, resistencia abajo) es el que va al GPIO.
Con mas luz la resistencia del LDR baja y la lectura sube.

**Por que GPIO32 y no cualquier pin.** Tiene que ser de ADC1: GPIO 32, 33, 34, 35,
36 o 39. Los pines de ADC2 (GPIO 0, 2, 4, 12 a 15, 25, 26, 27) no se pueden leer
mientras el Wi-Fi esta encendido, porque el radio usa ese convertidor. GPIO33 ya
lo ocupa el pulsador del portal, y GPIO34 el sensor de agua.

**Comprobar el cableado.** Con el monitor serie abierto, `[LUZ] raw=` debe variar
al tapar y destapar el LDR. Si queda clavado en `raw=0`, el 3V3 no llega al punto
medio: revisar que las dos patas esten en la misma columna numerada de la
protoboard y que ningun caiman este mordiendo la resistencia por el lado
equivocado. Si queda clavado en `raw=4095`, el punto medio esta unido al 3V3:
falta la resistencia a GND.

**Despues de cambiar el pin** hay que volver a medir las referencias de luz
(`REFERENCIA_LUZ_CLARO` y `REFERENCIA_LUZ_OSCURO`): el divisor nuevo no da los
mismos valores crudos que el anterior.
