#pragma once

#include <Preferences.h>
#include "TiposTendedero.h"
#include "config.h"

// Carga de ropa tendida y su secado estimado (regla R6).
//
// No hay un sensor en la ropa: el secado se ESTIMA con una "dosis" de luz.
// Mientras el brazo esta expuesto, sin lluvia y de dia, cada muestra suma su
// duracion ponderada por la luz:
//   tasa = SECADO_TASA_SOMBRA + (1000 - SECADO_TASA_SOMBRA) * nivel / 1000  (por mil)
// Con sol pleno (nivel 1000) un minuto vale un minuto; a la sombra vale menos,
// pero no cero, porque el aire tambien seca. Bajo el techo, con lluvia o de
// noche no suma (estimacion conservadora). La carga esta seca cuando la dosis
// llega a los minutos de su tipo de tela (config.h).
//
// Una lluvia con la ropa afuera la vuelve a mojar: la dosis baja a la mitad.
//
// La carga empieza cuando el usuario le dice a Alexa que tendio ropa
// (desired.carga = {tipo, id}). El id es la hora del pedido en ms: distingue
// dos cargas del mismo tipo y se guarda para no reiniciar una carga ya atendida.
// Tipo, id, dosis y estado se guardan en la memoria no volatil: un reinicio
// no pierde el secado. La dosis se escribe cada punto de progreso (como mucho
// 100 escrituras por carga).
class CargaRopa {
public:
  void iniciar() {
    memoria_.begin("carga", false);
    const uint8_t tipo = memoria_.getUChar("carga_tipo", 0);
    tipo_ = tipo <= static_cast<uint8_t>(TipoCarga::Pesada) ? static_cast<TipoCarga>(tipo)
                                                             : TipoCarga::Ninguna;
    id_ = memoria_.getULong64("carga_id", 0);
    const uint8_t estado = memoria_.getUChar("carga_estado", 0);
    estado_ = estado <= static_cast<uint8_t>(EstadoCarga::Seca) ? static_cast<EstadoCarga>(estado)
                                                                : EstadoCarga::SinCarga;
    if (tipo_ == TipoCarga::Ninguna) estado_ = EstadoCarga::SinCarga;
    if (tipo_ != TipoCarga::Ninguna && estado_ == EstadoCarga::SinCarga) estado_ = EstadoCarga::Secando;
    const int segundos = memoria_.getInt("carga_dosis", 0);
    dosisMs_ = segundos > 0 ? static_cast<uint64_t>(segundos) * 1000ULL : 0;
    if (estado_ == EstadoCarga::Seca) dosisMs_ = objetivoMs();
    progresoGuardado_ = progreso();
  }

  // true si el pedido ya se atendio (mismo id): no se reinicia la carga.
  bool yaAtendida(uint64_t id) const { return id != 0 && id == id_; }

  // Empieza una carga nueva. Devuelve true si se aplico.
  bool empezar(TipoCarga tipo, uint64_t id) {
    if (tipo == TipoCarga::Ninguna || id == 0 || yaAtendida(id)) return false;
    tipo_ = tipo;
    id_ = id;
    estado_ = EstadoCarga::Secando;
    dosisMs_ = 0;
    lloviaAfuera_ = false;
    memoria_.putUChar("carga_tipo", static_cast<uint8_t>(tipo_));
    memoria_.putULong64("carga_id", id_);
    guardarEstado();
    guardarDosis();
    return true;
  }

  // Suma una muestra de duracion dtMs. nivelPermil: luz de 0 a 1000, o -1 sin
  // LDR (cuenta como sol pleno: sin LDR solo se puede medir el tiempo afuera).
  // oscuro: 1 = de noche. Devuelve true solo en la muestra en que la carga
  // pasa a "seca" (R6 decide con eso si resguarda).
  bool acumular(unsigned long dtMs, bool expuesto, int agua, int oscuro, int nivelPermil) {
    if (estado_ != EstadoCarga::Secando) return false;
    const bool lloviendoAfuera = expuesto && agua == 1;
    if (lloviendoAfuera && !lloviaAfuera_) {
      dosisMs_ /= 2; // La lluvia volvio a mojar la ropa.
      guardarDosis();
    }
    lloviaAfuera_ = lloviendoAfuera;
    if (!expuesto || agua == 1 || oscuro == 1) return false;
    dosisMs_ += static_cast<uint64_t>(dtMs) * tasaPermil(nivelPermil) / 1000ULL;
    if (dosisMs_ >= objetivoMs()) {
      dosisMs_ = objetivoMs();
      estado_ = EstadoCarga::Seca;
      guardarEstado();
      guardarDosis();
      return true;
    }
    if (progreso() != progresoGuardado_) guardarDosis();
    return false;
  }

  static unsigned long tasaPermil(int nivelPermil) {
    if (nivelPermil < 0) return 1000; // Sin LDR: solo el tiempo afuera.
    const long nivel = nivelPermil > 1000 ? 1000 : nivelPermil;
    return SECADO_TASA_SOMBRA_PERMIL + (1000 - SECADO_TASA_SOMBRA_PERMIL) * nivel / 1000;
  }

  static int minutosObjetivo(TipoCarga tipo) {
    if (tipo == TipoCarga::Ligera) return SECADO_MINUTOS_LIGERA;
    if (tipo == TipoCarga::Pesada) return SECADO_MINUTOS_PESADA;
    return tipo == TipoCarga::Media ? SECADO_MINUTOS_MEDIA : 0;
  }

  // 0..100. Sin carga devuelve 0.
  int progreso() const {
    const uint64_t objetivo = objetivoMs();
    if (objetivo == 0) return 0;
    return static_cast<int>(dosisMs_ * 100ULL / objetivo);
  }

  TipoCarga tipo() const { return tipo_; }
  EstadoCarga estado() const { return estado_; }
  uint64_t id() const { return id_; }

private:
  uint64_t objetivoMs() const {
    return static_cast<uint64_t>(minutosObjetivo(tipo_)) * 60000ULL;
  }
  void guardarEstado() { memoria_.putUChar("carga_estado", static_cast<uint8_t>(estado_)); }
  void guardarDosis() {
    memoria_.putInt("carga_dosis", static_cast<int>(dosisMs_ / 1000ULL));
    progresoGuardado_ = progreso();
  }

  Preferences memoria_;
  TipoCarga tipo_ = TipoCarga::Ninguna;
  EstadoCarga estado_ = EstadoCarga::SinCarga;
  uint64_t id_ = 0;
  uint64_t dosisMs_ = 0;
  int progresoGuardado_ = 0;
  bool lloviaAfuera_ = false;
};
