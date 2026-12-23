"""Tests de la lógica pura de build.py. Sin red."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from build import (  # noqa: E402
    Channel,
    Stream,
    build_m3u,
    classify,
    days_between,
    is_discovery_candidate,
    is_stable,
    order_streams,
    parse_curated,
    quality_score,
    record_status,
    uptime,
)


def test_quality_score():
    assert quality_score("1080p") > quality_score("720p")
    assert quality_score("720p") > quality_score("480p")
    assert quality_score("") == 0
    assert quality_score("basura") == 0


def test_order_prefiere_24_7_sobre_calidad():
    streams = [
        Stream(url="http://a", quality="1080p", labels=["Not 24/7"]),
        Stream(url="http://b", quality="720p", labels=[]),
    ]
    assert order_streams(streams)[0].url == "http://b"


def test_order_prefiere_mejor_calidad():
    streams = [
        Stream(url="http://a", quality="480p"),
        Stream(url="http://b", quality="1080p"),
        Stream(url="http://c", quality="720p"),
    ]
    assert [s.url for s in order_streams(streams)] == ["http://b", "http://c", "http://a"]


def test_order_prefiere_https():
    streams = [
        Stream(url="http://a", quality="720p"),
        Stream(url="https://b", quality="720p"),
    ]
    assert order_streams(streams)[0].url == "https://b"


def test_classify_vivo():
    assert classify(200, b"#EXTM3U\n#EXTINF:-1,canal") == "ok"


def test_classify_200_con_html_no_es_vivo():
    assert classify(200, b"<!doctype html><html>error</html>") == "dead"


def test_classify_403_es_geo():
    assert classify(403, b"") == "geo"


def test_classify_404_es_dead():
    assert classify(404, b"") == "dead"


def test_parse_curated_grupos():
    text = "# Deportes\nESPN.us\n\n# Peliculas\nHBO.us\n"
    assert parse_curated(text) == [
        ("Deportes", "ESPN.us"),
        ("Peliculas", "HBO.us"),
    ]


def test_parse_curated_ignora_vacias():
    assert parse_curated("\n\n# Grupo\n\n") == []


def test_build_m3u_formato():
    ch = Channel(id="TVN.cl", name="TVN", group="Chile", url="https://x/y.m3u8")
    out = build_m3u([ch])
    assert out.startswith("#EXTM3U\n")
    assert 'tvg-id="TVN.cl"' in out
    assert 'group-title="Chile"' in out
    assert out.rstrip().endswith("https://x/y.m3u8")


def test_build_m3u_omite_canales_sin_url():
    ch = Channel(id="X", name="X", group="G", url=None)
    assert build_m3u([ch]).strip() == "#EXTM3U"


def test_build_m3u_incluye_logo():
    ch = Channel(id="X", name="X", group="G", url="http://a", logo="http://l.png")
    assert 'tvg-logo="http://l.png"' in build_m3u([ch])


def test_discovery_acepta_latam_de_categoria_util():
    info = {"id": "HBO.ar", "country": "AR", "categories": ["movies"]}
    assert is_discovery_candidate(info, set(), set())


def test_discovery_rechaza_chile():
    info = {"id": "TVN.cl", "country": "CL", "categories": ["general"]}
    assert not is_discovery_candidate(info, set(), set())


def test_discovery_rechaza_ya_conocido():
    info = {"id": "HBO.ar", "country": "AR", "categories": ["movies"]}
    assert not is_discovery_candidate(info, {"HBO.ar"}, set())


def test_discovery_rechaza_bloqueado():
    info = {"id": "HBO.ar", "country": "AR", "categories": ["movies"]}
    assert not is_discovery_candidate(info, set(), {"HBO.ar"})


def test_discovery_rechaza_categoria_irrelevante():
    info = {"id": "X.ar", "country": "AR", "categories": ["religion"]}
    assert not is_discovery_candidate(info, set(), set())


def test_discovery_rechaza_pais_fuera_de_latam():
    info = {"id": "X.us", "country": "US", "categories": ["movies"]}
    assert not is_discovery_candidate(info, set(), set())


# --------------------------------------------------------------- uptime


def test_uptime_todo_vivo():
    assert uptime("ooooo") == 1.0


def test_uptime_mitad():
    assert uptime("ooxx") == 0.5


def test_uptime_ignora_dias_sin_dato():
    assert uptime("oo--") == 1.0


def test_uptime_sin_datos_es_none():
    assert uptime("---") is None
    assert uptime("") is None


def test_estable_sin_historial_pasa():
    assert is_stable("")


def test_estable_con_pocas_muestras_pasa():
    assert is_stable("xo")  # 2 muestras < 3


def test_estable_apto():
    assert is_stable("ooox")


def test_inestable_se_descarta():
    assert not is_stable("xxox")


def test_record_agrega_al_final():
    history = {"A": "oo"}
    record_status(history, "A", "ok")
    assert history["A"] == "ooo"


def test_record_rellena_huecos():
    history = {"A": "oo"}
    record_status(history, "A", "ok", gap_days=3)
    assert history["A"] == "oo--o"


def test_record_recorta_a_la_ventana():
    history = {"A": "o" * 30}
    record_status(history, "A", "dead", length=30)
    assert len(history["A"]) == 30
    assert history["A"].endswith("x")


def test_record_mapea_estados():
    history = {}
    for status, expected in [
        ("ok", "o"),
        ("geo", "x"),
        ("dead", "x"),
        ("unverified", "x"),
        ("unknown", "-"),
    ]:
        history.clear()
        record_status(history, "C", status)
        assert history["C"] == expected


def test_record_canal_nuevo():
    history = {}
    record_status(history, "NUEVO", "ok")
    assert history["NUEVO"] == "o"


def test_record_estado_desconocido_es_guion():
    history = {}
    record_status(history, "X", "unknown")
    assert history["X"] == "-"


def test_days_between():
    assert days_between("2026-12-20", "2026-12-23") == 3
    assert days_between("2026-12-23", "2026-12-23") == 0
    assert days_between("basura", "2026-12-23") == 0
