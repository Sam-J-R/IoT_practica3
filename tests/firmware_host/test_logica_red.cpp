// Pruebas de LogicaRed: cuando reintentar la red guardada y cuando abrir o
// cerrar el portal cautivo (RF16). Las corre tests/test_firmware_host.py.
#include <cstdio>
#include "LogicaRed.h"

static int fallas = 0, total = 0;
#define CHECK(c, msg) do { ++total; if (c) std::printf("PASA  %s\n", msg); \
  else { ++fallas; std::printf("FALLA %s\n", msg); } } while (0)

using A = LogicaRed::Accion;
using M = LogicaRed::Motivo;

// Mismos valores que config.h: reintento 20 s, portal tras 60 s sin red,
// portal abierto 180 s, boton 3 s.
static LogicaRed nueva() { return LogicaRed(20000, 60000, 180000, 3000); }

static LogicaRed::Entrada en(unsigned long ahora, bool credenciales, bool conectado,
                             bool portal = false, int clientes = 0, bool boton = false,
                             bool corte = false) {
  LogicaRed::Entrada e;
  e.ahora = ahora;
  e.hayCredenciales = credenciales;
  e.conectado = conectado;
  e.portalActivo = portal;
  e.clientesPortal = clientes;
  e.botonPresionado = boton;
  e.cortePedido = corte;
  return e;
}

static void sin_credenciales() {
  LogicaRed r = nueva();
  CHECK(r.decidir(en(100, false, false)) == A::AbrirPortal, "sin credenciales: abre el portal al arrancar");
  CHECK(r.motivo() == M::SinCredenciales, "motivo sin_credenciales");
  CHECK(r.decidir(en(1000000, false, false, true)) == A::Nada,
        "sin credenciales: el portal no vence (no hay otra red que probar)");
  CHECK(r.decidir(en(1000500, false, false, true)) != A::Reasociar, "sin credenciales: no reasocia");
}

static void red_no_disponible() {
  LogicaRed r = nueva();
  CHECK(r.decidir(en(0, true, false)) == A::Nada, "con credenciales: primero espera la conexion");
  CHECK(r.decidir(en(19999, true, false)) == A::Nada, "no reasocia antes de 20 s");
  CHECK(r.decidir(en(20000, true, false)) == A::Reasociar, "reasocia a los 20 s (WL_IDLE_STATUS)");
  CHECK(r.decidir(en(40000, true, false)) == A::Reasociar, "y cada 20 s");
  CHECK(r.decidir(en(59999, true, false)) == A::Nada, "no abre el portal antes de 60 s");
  CHECK(r.decidir(en(60000, true, false)) == A::AbrirPortal, "60 s sin red: abre el portal");
  CHECK(r.motivo() == M::RedNoDisponible, "motivo red_no_disponible");
  CHECK(r.decidir(en(80000, true, false, true)) == A::Reasociar,
        "con el portal abierto y nadie conectado, sigue reintentando la red guardada");
  CHECK(r.decidir(en(100000, true, false, true, 1)) == A::Nada,
        "con alguien en el portal no reasocia (no cortarle la configuracion)");
  CHECK(r.decidir(en(100500, true, true, true)) == A::CerrarPortal,
        "la red guardada volvio y nadie esta en el portal: lo cierra");
}

static void la_red_vuelve_con_alguien_en_el_portal() {
  LogicaRed r = nueva();
  r.decidir(en(0, true, false));
  r.decidir(en(60000, true, false));
  CHECK(r.decidir(en(61000, true, true, true, 1)) == A::Nada,
        "la red volvio pero hay alguien configurando: el portal sigue abierto");
  CHECK(r.decidir(en(62000, true, true, true, 0)) == A::CerrarPortal, "cuando se va, lo cierra");
}

static void portal_vence() {
  LogicaRed r = nueva();
  r.decidir(en(0, true, false));
  CHECK(r.decidir(en(60000, true, false)) == A::AbrirPortal, "abre a los 60 s");
  CHECK(r.decidir(en(239999, true, false, true, 1)) != A::CerrarPortal, "no vence antes de 180 s");
  CHECK(r.decidir(en(240000, true, false, true, 1)) != A::CerrarPortal,
        "con alguien conectado no vence");
  CHECK(r.decidir(en(240000, true, false, true, 0)) == A::CerrarPortal, "180 s sin nadie: lo cierra");
  CHECK(r.decidir(en(241000, true, false)) != A::AbrirPortal, "no lo reabre de inmediato");
  CHECK(r.decidir(en(300000, true, false)) == A::AbrirPortal, "lo reabre tras otros 60 s sin red");
}

static void boton() {
  LogicaRed r = nueva();
  CHECK(r.decidir(en(2500, true, true, false, 0, true)) == A::Nada, "boton recien presionado");
  CHECK(r.decidir(en(5000, true, true, false, 0, true)) == A::Nada, "2,5 s: todavia no");
  CHECK(r.decidir(en(5500, true, true, false, 0, true)) == A::AbrirPortal,
        "boton mantenido 3 s con conexion: abre el portal");
  CHECK(r.motivo() == M::Boton, "motivo boton");
  CHECK(r.decidir(en(9000, true, true, true, 0, true)) == A::Nada, "seguir presionando no repite");
  CHECK(r.decidir(en(9500, true, true, true, 0, false)) == A::Nada,
        "abierto por boton con conexion: no se cierra solo por estar conectado");
  CHECK(r.decidir(en(185499, true, true, true)) == A::Nada, "antes de 180 s sigue abierto");
  CHECK(r.decidir(en(185500, true, true, true)) == A::CerrarPortal, "abierto por boton: vence a los 180 s");

  LogicaRed corto = nueva();
  corto.decidir(en(3000, true, true, false, 0, true));
  CHECK(corto.decidir(en(5000, true, true, false, 0, true)) == A::Nada, "2 s presionado");
  CHECK(corto.decidir(en(5100, true, true, false, 0, false)) == A::Nada, "soltado antes de 3 s");
  CHECK(corto.decidir(en(6200, true, true, false, 0, true)) == A::Nada,
        "volver a presionar reinicia la cuenta");
}

static void boton_al_encender() {
  LogicaRed r = nueva();
  LogicaRed::Entrada e = en(300, true, false, false, 0, true);
  e.botonAlEncender = true;
  CHECK(r.decidir(e) == A::AbrirPortal, "presionado al encender: abre el portal enseguida");
  CHECK(r.motivo() == M::BotonAlEncender, "motivo boton_al_encender");
  CHECK(LogicaRed::nombre(M::BotonAlEncender)[0] == 'b', "nombre del motivo para el log");
  CHECK(r.decidir(en(3500, true, false, true, 0, true)) == A::Nada,
        "seguir presionandolo 3 s no lo cuenta otra vez");
  CHECK(r.decidir(en(4000, true, true, true, 0, false)) == A::Nada,
        "abierto por el pulsador: no se cierra porque la red responda");
  CHECK(r.decidir(en(180300, true, true, true)) == A::CerrarPortal, "vence a los 180 s sin nadie");

  LogicaRed sin_red = nueva();
  LogicaRed::Entrada s = en(300, false, false, false, 0, true);
  s.botonAlEncender = true;
  CHECK(sin_red.decidir(s) == A::AbrirPortal, "sin credenciales y pulsador al encender: abre");
  CHECK(sin_red.motivo() == M::BotonAlEncender, "el motivo es el pulsador");
}

static void corte_de_ensayo() {
  LogicaRed r = nueva();
  for (unsigned long t = 0; t <= 600000; t += 10000) {
    if (r.decidir(en(t, true, false, false, 0, false, true)) != A::Nada) {
      CHECK(false, "wifi_off: no debe reasociar ni abrir el portal");
      return;
    }
  }
  CHECK(true, "wifi_off de 10 min: ni reasocia ni abre el portal (prueba de R3)");
  CHECK(r.decidir(en(610000, true, false)) == A::Nada, "wifi_on: la espera empieza de nuevo");
  CHECK(r.decidir(en(630000, true, false)) == A::Reasociar, "y reasocia a los 20 s");
}

int main() {
  sin_credenciales();
  red_no_disponible();
  la_red_vuelve_con_alguien_en_el_portal();
  portal_vence();
  boton();
  boton_al_encender();
  corte_de_ensayo();
  std::printf("%d/%d pasan\n", total - fallas, total);
  return fallas ? 1 : 0;
}
