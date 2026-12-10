#pragma once

#include "TiposTendedero.h"

constexpr int PIN_AGUA_ANALOGICO = 34;
constexpr int PIN_SERVO_PWM = 26;
// P4: LDR en divisor de tension (detecta la noche, regla R5) y LED con resistencia
// de 220 ohm (luz para recoger la ropa, solo por voz).
constexpr int PIN_LDR_ANALOGICO = 32; // ADC1, solo entrada: funciona con Wi-Fi activo.
constexpr int PIN_LED = 27;
constexpr unsigned long INTERVALO_SENSOR_MS = 500;
// Respaldo periodico. Los cambios de agua o posicion se reportan de inmediato.
constexpr unsigned long INTERVALO_REPORTE_MS = 60000;

// Calibracion del sensor a pedido (desired.calibracion_solicitada).
// Los umbrales se ubican a un porcentaje del recorrido entre la referencia
// en seco y la referencia con agua; dos porcentajes distintos dan histeresis.
constexpr int MUESTRAS_CALIBRACION = 20;
constexpr unsigned long PAUSA_MUESTRA_CALIBRACION_MS = 10;
constexpr int PORCENTAJE_UMBRAL_SECO = 10;
constexpr int PORCENTAJE_UMBRAL_AGUA = 30;
// Si seco y agua quedan mas cerca que esto, la calibracion se rechaza.
constexpr int SEPARACION_MINIMA_REFERENCIAS = 500;
// Un pedido mas antiguo que esto no se ejecuta: si el equipo estuvo apagado,
// ya no se sabe si el sensor sigue en la condicion que indico el usuario.
constexpr unsigned long VIGENCIA_PEDIDO_CALIBRACION_MS = 120000;

// Logica automatica (P4). Modo con el que arranca un ESP32 sin nada guardado.
constexpr Modo MODO_INICIAL = Modo::Automatico;
// Espera sin agua antes de que la Nube (regla R2) vuelva a exponer la ropa.
// El ESP32 solo la guarda y la reporta; la decision se toma en la Lambda.
constexpr int MINUTOS_REEXPONER_INICIAL = 30;
constexpr int MINUTOS_REEXPONER_MIN = 15;  // Menos: la ropa sale con la superficie aun mojada.
constexpr int MINUTOS_REEXPONER_MAX = 240;

// Deteccion de la noche (regla R5). La lectura del LDR se lleva a una escala de
// 0 (oscuro) a 1000 (claro) con las referencias de luz_local.h.
// Histeresis: se considera noche por debajo de 350 y dia por encima de 650.
constexpr int LUZ_PERMIL_OSCURO = 350;
constexpr int LUZ_PERMIL_CLARO = 650;
// El cambio debe mantenerse 5 min: una nube o una sombra que pasa no es la noche.
constexpr unsigned long LUZ_CONFIRMACION_MS = 300000;
// Luz para recoger la ropa: se enciende por voz y se apaga sola pasado este
// tiempo, por si el usuario se olvida de apagarla.
constexpr unsigned long LED_APAGADO_AUTOMATICO_MS = 600000;
// Si el punto de acceso desaparece, WiFi.setAutoReconnect no siempre vuelve a
// asociarse: la estacion queda en WL_IDLE_STATUS. Tras este tiempo sin conexion
// se pide la asociacion otra vez.
constexpr unsigned long RECONEXION_WIFI_MS = 20000;
// Portal cautivo para configurar el Wi-Fi (RF16, PortalWifi.h y LogicaRed.h).
// Pulsador externo de 2 patas entre GPIO 33 y GND, con el pull-up interno
// (sin resistencia). GPIO 33 no interviene en el arranque del ESP32.
// Presionado al encender abre el portal; mantenido 3 s con el programa en
// marcha, tambien.
constexpr int PIN_BOTON_PORTAL = 33;
constexpr unsigned long PORTAL_BOTON_MS = 3000;            // Mantenerlo 3 s abre el portal.
constexpr unsigned long PORTAL_BOTON_ENCENDIDO_MS = 50;    // Presionado al encender: antirrebote.
// Con red guardada pero sin conexion, el portal se abre tras este tiempo. Un
// corte breve del router (reconexion medida en la P4: 6-7 s) no lo abre.
constexpr unsigned long PORTAL_ESPERA_SIN_RED_MS = 60000;
// Abierto sin nadie conectado, el portal se cierra solo y se vuelve a probar
// la red guardada. Sin credenciales queda abierto.
constexpr unsigned long PORTAL_DURACION_MS = 180000;
constexpr unsigned long PORTAL_CONEXION_S = 15;  // Prueba de la red que se guarda en el portal.
constexpr unsigned long PORTAL_PARPADEO_MS = 500; // El LED parpadea con el portal abierto.

// Diferencia minima entre las referencias de claro y oscuro para aceptarlas.
constexpr int SEPARACION_MINIMA_LUZ = 200;

// Secado estimado (regla R6, CargaRopa.h). Minutos de sol pleno que necesita
// cada tipo de tela. Son estimaciones iniciales: ajustarlas con pruebas reales.
// La Lambda de Alexa usa los mismos valores para decir cuanto falta.
constexpr int SECADO_MINUTOS_LIGERA = 90;
constexpr int SECADO_MINUTOS_MEDIA = 180;
constexpr int SECADO_MINUTOS_PESADA = 300;
// A la sombra (nivel de luz 0 de dia) la ropa igual seca con el aire, mas lento:
// un minuto vale 300/1000 de un minuto de sol pleno.
constexpr unsigned long SECADO_TASA_SOMBRA_PERMIL = 300;
