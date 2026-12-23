# Diseño: bot de listas IPTV

**Fecha:** 2026-12-23
**Estado:** aprobado

## Problema

Las listas IPTV se pudren. Los streams de cable mueren a diario y hay que rehacer el
`.m3u` a mano. Además, la lista pública de iptv-org usa **un solo stream por canal**, y
suele ser justo el que está caído: TVN tiene 6 streams en la API y el `.m3u` publica el
que devuelve 403.

## Objetivo

Una URL fija que la TV lee siempre, regenerada cada día sin intervención humana, con los
canales verificados y el mejor stream disponible de cada uno.

## No-objetivos

- EPG (guía de programación): las URLs de iptv-org devuelven 404.
- Verificar desde la red del usuario: el runner de GitHub está en EE.UU., pero la regla
  de "los chilenos nunca se descartan" hace innecesario verificar desde Chile.
- Interfaz de administración.

## Arquitectura

```
iptv-cl/
├─ build.py                     # el bot completo, solo stdlib
├─ channels.txt                 # lista curada (grupo + id)
├─ tests/test_build.py          # tests de las funciones puras
├─ .github/workflows/update.yml # cron diario
├─ specs/                       # este documento
└─ docs/                        # lo que publica GitHub Pages
   ├─ premium.m3u
   ├─ chile.m3u
   ├─ descubiertos.m3u
   ├─ status.json
   └─ index.html
```

Flujo: `cron → build.py → API iptv-org → selección → verificación en paralelo →
docs/*.m3u → commit → Pages → TV`.

## Fuentes de datos

| API | Uso |
|---|---|
| `channels.json` | id, nombre, país, categorías |
| `streams.json` | urls, calidad, etiquetas, `user_agent`, `referrer` |
| `logos.json` | `tvg-logo` |
| `blocklist.json` | excluir canales con DMCA o NSFW |

## Selección

`channels.txt` tiene grupos (`# Nombre`) y una línea por id de canal. Los canales con
`country == "CL"` entran automáticamente, sin listarlos.

Se descarta todo canal presente en `blocklist.json`.

## Verificación

Por cada canal:

1. Se juntan **todos** sus streams de la API.
2. Se ordenan: sin etiqueta `Not 24/7` primero, mejor calidad primero, `https` antes que `http`.
3. Se prueba en orden hasta que uno responda.
4. Un stream cuenta como vivo solo si responde `200` **y** el cuerpo empieza con `#EXTM3U`.
   Un `200` con página de error HTML no es un canal vivo.
5. Se usan los headers `user_agent` / `referrer` que declare el stream.

Clasificación: `ok`, `geo` (403), `dead` (404, timeout, HTML).

**Regla de oro:** si un canal chileno no tiene ningún stream vivo, igual se publica,
marcado `sin verificar`. El bot nunca descarta TVN por un fallo pasajero.

## Salidas

| Archivo | Contenido |
|---|---|
| `premium.m3u` | Canales curados con al menos un stream vivo |
| `chile.m3u` | Todos los CL: vivos + los sin verificar |
| `descubiertos.m3u` | Canales CL que no están en `channels.txt` y están vivos |
| `status.json` | Estado por canal, para consumo programático |
| `index.html` | Tabla con semáforo y hora de la última revisión |

## Descubrimiento

Los canales CL que no están en `channels.txt` y responden vivo van a `descubiertos.m3u`.
No se agregan solos a `premium.m3u`: el usuario decide.

## Manejo de fallas

- **API caída:** el workflow falla y Pages sigue sirviendo la última lista buena.
- **Cero canales seleccionados:** aborta sin publicar, para no dejar la TV vacía.
- **Timeout individual:** 8 s por stream, 40 verificaciones en paralelo.

## Testing

`pytest` sobre las funciones puras: ordenar streams, clasificar respuesta, armar `.m3u`,
parsear `channels.txt`. Sin red, corren en menos de un segundo.

## Riesgos

- Los streams de cable son re-transmisiones de terceros: pueden morir sin aviso. Por eso
  el bot corre a diario.
- GitHub Actions puede tardar más de lo esperado si muchos hosts dejan colgada la
  conexión; el timeout acota el daño.
