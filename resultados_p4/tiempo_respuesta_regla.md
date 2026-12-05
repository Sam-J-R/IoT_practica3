| Métrica | Resultado | Observaciones |
| :--- | :--- | :--- |
| **Tiempo de respuesta de una regla de la Nube que mueva el actuador (R2)** | **Medido: ~51 s (0,85 min)** de respuesta neta tras cumplirse el tiempo de espera configurado (`minutos_reexponer = 15`), completando el ciclo total en **15 min 51 s** desde `agua = 0` hasta el accionamiento del servo (`origen = nube`). | **Una sola corrida (n = 1)**: no es una media. Cumple el valor declarado (≤ 5 min, el período del supervisor en la Nube). Evidencia: monitor serie del ESP32 y Device Shadow en AWS IoT. |

### Detalle de la corrida de prueba (Regla R2)

* **Condiciones iniciales:** Modo automático (`modo = automatico`), ambiente iluminado (`oscuro = 0`), brazo expuesto (`posicion = expuesto`) y tiempo de espera ajustado al mínimo operativo (`minutos_reexponer = 15`).
* **Resguardo local previo (R1):** Al detectar agua (`agua = 1`), el Edge resguardó el brazo localmente (`destino = resguardado`, `origen = edge`).
* **Retardo de seguridad:** Transcurrieron los **15 min** configurados con el sensor seco (`agua = 0`) y condiciones diurnas (`oscuro = 0`).
* **Respuesta de la Nube (R2):** Una vez cumplido el tiempo de espera, la regla R2 evaluó el estado en la Nube, actualizó `desired.posicion = "expuesto"` (`origen = nube`) en el Device Shadow y el ESP32 accionó el servo y confirmó el estado en `reported` en **~51 s**.

### Alcance de esta medición

- Es **una sola corrida**. El valor esperado está entre 0 y 5 min, según cuándo cae la siguiente ejecución del supervisor (EventBridge cada 5 min), más 1–3 s de la Nube al servo. Para dar media y máximo hacen falta 5–10 corridas.
- R2 también actuó en otras dos sesiones (`sesion-bloques-4.csv`, 01:38:24, y `sesion-ap-apagado-2.csv`, 15:28:23; línea `[SERVO] destino=expuesto origen=nube`). No sirven para medir el tiempo de respuesta: en las dos el ESP32 estuvo sin conexión entre el fin de la lluvia y la actuación, así que no se sabe cuándo se cumplió la condición en la Nube.
