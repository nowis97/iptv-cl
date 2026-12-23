# iptv-cl

Bot que genera listas IPTV verificadas para tu tele, todos los días, sin que toques nada.

Toma la API de [iptv-org](https://github.com/iptv-org/iptv), se queda con los canales que
te interesan, prueba **todos** los streams de cada uno y publica el `.m3u` con el que sí
responde.

## Por qué

La lista pública de iptv-org trae un solo stream por canal, y suele ser el caído. TVN
tiene 6 streams en la API; el `.m3u` publica el que devuelve 403. Este bot prueba los 6 y
usa el que funciona.

## Uso

```bash
python build.py                    # corrida completa
python build.py --no-probe         # sin verificar (rápido)
python build.py --limit 20         # tope por lista
python build.py --search hbo       # buscar ids para channels.txt
```

Solo stdlib, sin dependencias. Los tests usan pytest.

## Configurar

Edita `channels.txt`: un grupo por línea con `# Nombre`, y debajo un id de canal por
línea. Los canales chilenos entran solos, no hay que listarlos.

```
# Deportes
ESPN2LatinAmerica.us
TyCSports.ar
```

Para encontrar ids: `python build.py --search espn`.

## Salidas

| Archivo | Contenido |
|---|---|
| `docs/premium.m3u` | Tus canales curados, solo los vivos |
| `docs/chile.m3u` | Todos los chilenos (los sin verificar van igual) |
| `docs/descubiertos.m3u` | Canales LatAm (fuera de Chile) vivos que no tienes en `channels.txt` |
| `docs/status.json` | Estado por canal, con uptime |
| `docs/history.json` | Historial de 30 días (un carácter por día) |
| `docs/index.html` | Tabla con semáforo y uptime |

## En la tele

1. Instala **SS IPTV** desde el Smart Hub de Samsung.
2. Abre la app y anota el código de conexión.
3. En `ss-iptv.com` → Playlist Editor → pega el código y la URL de tu lista.
4. Reinicia la app.

La URL es `https://nowis97.github.io/iptv-cl/premium.m3u`. Se actualiza sola cada
día a las 3 AM; la tele la relee cuando abres la app.

| Lista | URL |
|---|---|
| Premium (curada) | `https://nowis97.github.io/iptv-cl/premium.m3u` |
| Chile (todos) | `https://nowis97.github.io/iptv-cl/chile.m3u` |
| Descubiertos | `https://nowis97.github.io/iptv-cl/descubiertos.m3u` |
| Estado | `https://nowis97.github.io/iptv-cl/` |

## Descubrimiento

Los canales de LatAm (fuera de Chile) de las categorías películas, series, deportes,
infantil, documentales, noticias y música que estén vivos y no tengas en `channels.txt`
van a `docs/descubiertos.m3u`. No se agregan solos a `premium.m3u`: tú decides.

Los chilenos no aparecen ahí porque ya van completos en `chile.m3u`.

## Historial de uptime

Cada corrida anota el estado del canal en `docs/history.json`: un carácter por día
(`o` vivo, `x` falló, `-` sin dato), ventana de 30 días. Son ~12 KB para 550 canales.

Con eso el bot calcula el uptime real y **deja fuera de `premium.m3u` los canales que
funcionan menos del 75% de los días**. La regla tiene dos escapes:

- Canal sin historial suficiente (menos de 3 días) → pasa igual.
- Canal chileno → siempre pasa, por la regla de oro.

El efecto es que la lista se limpia sola con el tiempo: los streams que parpadean
desaparecen, los estables se quedan.

## Regla de oro

Si un canal chileno no responde, **igual se publica** marcado `sin verificar`. Un fallo
de red pasajero nunca te saca TVN de la lista.

## Licencia

El código es tuyo. Los streams son de terceros: los canales de cable son
re-transmisiones que alguien más está regalando por internet.
