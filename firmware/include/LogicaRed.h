#pragma once

// Decide cuando reintentar la red guardada y cuando abrir o cerrar el portal
// cautivo (RF16). No usa WiFi ni WiFiManager: recibe el estado y devuelve una
// accion, asi se prueba en la PC igual que LogicaEdge.
//
// - Sin credenciales guardadas: abre el portal y lo deja abierto.
// - Con credenciales y sin conexion: reintenta la asociacion cada
//   reintentoMs (correccion de WL_IDLE_STATUS de la P4). Si sigue sin red
//   tras esperaPortalMs, abre el portal y sigue reintentando mientras nadie
//   este conectado al portal (no cortar al usuario que esta configurando).
// - Pulsador externo (GPIO 33): presionado al encender, abre el portal en
//   cuanto arranca; mantenido botonMs con el programa en marcha, tambien.
//   Abre el portal aunque haya conexion.
// - El portal se cierra solo tras duracionPortalMs sin nadie conectado, o
//   cuando la red guardada vuelve (si se abrio por falta de red).
// - Corte pedido en un ensayo (wifi_off): no reintenta ni abre el portal.
class LogicaRed {
public:
  enum class Accion { Nada, Reasociar, AbrirPortal, CerrarPortal };
  enum class Motivo { Ninguno, SinCredenciales, RedNoDisponible, Boton, BotonAlEncender };

  struct Entrada {
    unsigned long ahora = 0;
    bool hayCredenciales = false;
    bool conectado = false;
    bool portalActivo = false;
    int clientesPortal = 0;   // Dispositivos conectados al punto de acceso del portal.
    bool botonPresionado = false;
    bool botonAlEncender = false; // Estaba presionado al encender (se pasa una sola vez).
    bool cortePedido = false; // Solo perfil de ensayo (wifi_off).
  };

  LogicaRed(unsigned long reintentoMs, unsigned long esperaPortalMs,
            unsigned long duracionPortalMs, unsigned long botonMs)
      : reintentoMs_(reintentoMs), esperaPortalMs_(esperaPortalMs),
        duracionPortalMs_(duracionPortalMs), botonMs_(botonMs) {}

  Accion decidir(const Entrada& e) {
    if (!e.portalActivo) motivo_ = Motivo::Ninguno;

    if (e.botonAlEncender && !e.portalActivo) {
      // La misma pulsacion no vuelve a contar como "mantenido 3 s".
      botonActivo_ = botonUsado_ = true;
      return abrir(e, Motivo::BotonAlEncender);
    }
    if (botonMantenido(e) && !e.portalActivo) return abrir(e, Motivo::Boton);

    const bool vencido = e.portalActivo && motivo_ != Motivo::SinCredenciales &&
                         e.clientesPortal == 0 && e.ahora - portalDesde_ >= duracionPortalMs_;

    if (e.conectado) {
      sinConexion_ = false;
      if (e.portalActivo && e.clientesPortal == 0 &&
          (motivo_ == Motivo::RedNoDisponible || vencido)) {
        return Accion::CerrarPortal;
      }
      return Accion::Nada;
    }

    if (e.cortePedido) {
      sinConexion_ = false;
      return Accion::Nada;
    }

    if (!e.hayCredenciales) {
      return e.portalActivo ? Accion::Nada : abrir(e, Motivo::SinCredenciales);
    }

    if (!sinConexion_) {
      sinConexion_ = true;
      sinConexionDesde_ = e.ahora;
      ultimoIntento_ = e.ahora;
      return Accion::Nada;
    }

    if (vencido) {
      // Se cierra el portal y se vuelve a esperar antes de reabrirlo.
      sinConexionDesde_ = e.ahora;
      return Accion::CerrarPortal;
    }
    if (!e.portalActivo && e.ahora - sinConexionDesde_ >= esperaPortalMs_) {
      return abrir(e, Motivo::RedNoDisponible);
    }
    if (e.clientesPortal == 0 && e.ahora - ultimoIntento_ >= reintentoMs_) {
      ultimoIntento_ = e.ahora;
      return Accion::Reasociar;
    }
    return Accion::Nada;
  }

  Motivo motivo() const { return motivo_; }

  static const char* nombre(Motivo motivo) {
    switch (motivo) {
      case Motivo::SinCredenciales: return "sin_credenciales";
      case Motivo::RedNoDisponible: return "red_no_disponible";
      case Motivo::Boton: return "boton";
      case Motivo::BotonAlEncender: return "boton_al_encender";
      default: return "ninguno";
    }
  }

private:
  // true una sola vez por pulsacion, al cumplir botonMs.
  bool botonMantenido(const Entrada& e) {
    if (!e.botonPresionado) {
      botonActivo_ = false;
      botonUsado_ = false;
      return false;
    }
    if (!botonActivo_) {
      botonActivo_ = true;
      botonDesde_ = e.ahora;
    }
    if (botonUsado_ || e.ahora - botonDesde_ < botonMs_) return false;
    botonUsado_ = true;
    return true;
  }

  Accion abrir(const Entrada& e, Motivo motivo) {
    motivo_ = motivo;
    portalDesde_ = e.ahora;
    return Accion::AbrirPortal;
  }

  unsigned long reintentoMs_;
  unsigned long esperaPortalMs_;
  unsigned long duracionPortalMs_;
  unsigned long botonMs_;
  Motivo motivo_ = Motivo::Ninguno;
  unsigned long portalDesde_ = 0;
  bool sinConexion_ = false;
  unsigned long sinConexionDesde_ = 0;
  unsigned long ultimoIntento_ = 0;
  bool botonActivo_ = false;
  bool botonUsado_ = false;
  unsigned long botonDesde_ = 0;
};
