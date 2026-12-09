#pragma once

#include <Arduino.h>
#include <WiFi.h>
#include <WiFiManager.h>
#include "LogicaRed.h"
#include "config.h"

// Red Wi-Fi configurable con un portal cautivo (RF16, libreria WiFiManager).
//
// - Las credenciales las guarda el propio ESP32 (NVS del Wi-Fi) y sobreviven
//   a los reinicios. Ya no se compilan en el firmware.
// - El portal es NO bloqueante: el loop sigue leyendo sensores y aplicando
//   R1, R5 y R6 mientras esta abierto.
// - Se abre sin credenciales, tras PORTAL_ESPERA_SIN_RED_MS sin red, con el
//   pulsador (PIN_BOTON_PORTAL) presionado al encender, o al mantenerlo
//   PORTAL_BOTON_MS con el programa en marcha.
// - El menu del portal solo deja configurar el Wi-Fi: se quitan la
//   actualizacion de firmware (OTA), el borrado y la informacion del equipo.
// Las decisiones (cuando reintentar, abrir o cerrar) estan en LogicaRed.
class PortalWifi {
public:
  PortalWifi()
      : logica_(RECONEXION_WIFI_MS, PORTAL_ESPERA_SIN_RED_MS, PORTAL_DURACION_MS, PORTAL_BOTON_MS) {}

  // Llamar una vez en setup(). Devuelve true si habia credenciales guardadas.
  bool iniciar(const char* claveAp) {
    pinMode(PIN_BOTON_PORTAL, INPUT_PULLUP);
    alEncender_ = presionadoAlEncender();
    if (alEncender_) Serial.printf("[RED] pulsador presionado al encender ms=%lu\n", millis());
    uint64_t mac = ESP.getEfuseMac();
    snprintf(nombreAp_, sizeof(nombreAp_), "Tendedero-%04X",
             static_cast<unsigned>((mac >> 32) & 0xFFFF));
    claveAp_ = claveAp;
    static const char* menu[] = {"wifi", "exit"};
    wm_.setMenu(menu, 2);
    wm_.setTitle("Tendedero inteligente");
    wm_.setConfigPortalBlocking(false);
    wm_.setConfigPortalTimeout(0); // El cierre lo decide LogicaRed.
    wm_.setConnectTimeout(PORTAL_CONEXION_S);
    wm_.setDebugOutput(false);
    WiFi.mode(WIFI_STA);
    credenciales_ = wm_.getWiFiIsSaved();
    if (credenciales_) {
      WiFi.setAutoReconnect(true);
      WiFi.begin(); // Credenciales guardadas por el portal.
      Serial.printf("[RED] conectando a la red guardada ssid=%s ms=%lu\n",
                    wm_.getWiFiSSID().c_str(), millis());
    }
    return credenciales_;
  }

  // Llamar en cada vuelta del loop. cortePedido: wifi_off del perfil de ensayo.
  void procesar(unsigned long ahora, bool cortePedido = false) {
    const bool activo = wm_.getConfigPortalActive();
    if (activo && wm_.process()) {
      // El usuario guardo una red y el ESP32 se conecto: WiFiManager cierra el portal.
      credenciales_ = true;
      Serial.printf("[RED] credenciales guardadas ssid=%s ms=%lu\n",
                    WiFi.SSID().c_str(), ahora);
      alCerrar(ahora);
    }

    const bool conectado = WiFi.status() == WL_CONNECTED;
    if (conectado != conectado_) {
      conectado_ = conectado;
      if (conectado) {
        Serial.printf("[RED] conectado ip=%s ms=%lu\n", WiFi.localIP().toString().c_str(), ahora);
      } else {
        Serial.printf("[RED] sin conexion estado=%d ms=%lu\n", static_cast<int>(WiFi.status()), ahora);
      }
    }

    LogicaRed::Entrada e;
    e.ahora = ahora;
    e.hayCredenciales = credenciales_;
    e.conectado = conectado;
    e.portalActivo = wm_.getConfigPortalActive();
    e.clientesPortal = e.portalActivo ? WiFi.softAPgetStationNum() : 0;
    e.botonPresionado = digitalRead(PIN_BOTON_PORTAL) == LOW;
    e.botonAlEncender = alEncender_;
    alEncender_ = false;
    e.cortePedido = cortePedido;

    switch (logica_.decidir(e)) {
      case LogicaRed::Accion::Reasociar:
        Serial.printf("[RED] sin wifi: reintentando asociacion ms=%lu\n", ahora);
        WiFi.disconnect();
        WiFi.begin();
        break;
      case LogicaRed::Accion::AbrirPortal:
        abrir(ahora);
        break;
      case LogicaRed::Accion::CerrarPortal:
        wm_.stopConfigPortal();
        Serial.printf("[RED] portal cerrado ms=%lu\n", ahora);
        alCerrar(ahora);
        break;
      case LogicaRed::Accion::Nada:
        break;
    }
  }

  bool portalAbierto() { return wm_.getConfigPortalActive(); }

  // Solo ensayo: borra las credenciales guardadas (el portal se abre solo).
  void olvidar() {
    if (wm_.getConfigPortalActive()) wm_.stopConfigPortal();
    wm_.resetSettings();
    credenciales_ = false;
    Serial.printf("[RED] credenciales borradas ms=%lu\n", millis());
  }

  // Solo ensayo: abre el portal como si se mantuviera el boton.
  void abrirAhora() {
    if (!wm_.getConfigPortalActive()) abrir(millis());
  }

private:
  // El pulsador debe leerse presionado durante PORTAL_BOTON_ENCENDIDO_MS
  // seguidos: un rebote o ruido al encender no abre el portal.
  static bool presionadoAlEncender() {
    delay(5); // Deja que el pull-up cargue la linea.
    const unsigned long inicio = millis();
    while (millis() - inicio < PORTAL_BOTON_ENCENDIDO_MS) {
      if (digitalRead(PIN_BOTON_PORTAL) != LOW) return false;
      delay(5);
    }
    return true;
  }

  void abrir(unsigned long ahora) {
    // Con el portal abierto no se reintenta sola la red (una estacion buscando
    // la red deja el punto de acceso sin responder); LogicaRed pide los
    // reintentos solo cuando nadie esta conectado al portal.
    WiFi.setAutoReconnect(false);
    wm_.startConfigPortal(nombreAp_, claveAp_);
    Serial.printf("[RED] portal abierto ap=%s motivo=%s ms=%lu\n", nombreAp_,
                  LogicaRed::nombre(logica_.motivo()), ahora);
  }

  void alCerrar(unsigned long) {
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
    if (credenciales_ && WiFi.status() != WL_CONNECTED) WiFi.begin();
  }

  WiFiManager wm_;
  LogicaRed logica_;
  char nombreAp_[20] = "Tendedero";
  const char* claveAp_ = nullptr;
  bool credenciales_ = false;
  bool conectado_ = false;
  bool alEncender_ = false;
};
