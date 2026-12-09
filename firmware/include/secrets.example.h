#pragma once

// Copiar a secrets.h local. El endpoint ATS se escribe sin protocolo.
// El Wi-Fi ya no va aqui: se configura con el portal cautivo (RF16).
#define AWS_IOT_ENDPOINT ""
#define AWS_IOT_THING_NAME ""
// Clave del punto de acceso del portal (8 caracteres o mas). Va en la etiqueta
// del producto, junto al codigo de vinculacion. Sin definirla se usa la de config.
// #define PORTAL_AP_CLAVE ""

constexpr char AWS_CA_PEM[] = "";
constexpr char AWS_CLIENT_CERT_PEM[] = "";
constexpr char AWS_CLIENT_KEY_PEM[] = "";
