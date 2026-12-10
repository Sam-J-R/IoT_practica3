# Costo mensual estimado

Verifica: Costo con un tendedero, incluida la Lambda de reportes
Comando: -B tools/estimar_costo.py
Fecha: 2026-12-10 12:09 UTC

------------------------------------------------------------

1 tendedero(s), respaldo cada 60 s, 20 eventos/día

Concepto                            Por mes  Capa gratuita     Uso
IoT: mensajes                        88,500        500,000   17.7%
IoT: operaciones de Shadow           53,040        225,000   23.6%
IoT: reglas disparadas              131,400        250,000   52.6%
IoT: acciones                        88,200        250,000   35.3%
Lambda: invocaciones                 97,140              —     ver
DynamoDB: escrituras                 44,430              —     ver
DynamoDB: lecturas                   18,180              —     ver
