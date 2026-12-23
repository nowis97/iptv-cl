"""Tests de la lógica pura de build.py. Sin red."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from build import (  # noqa: E402
    Channel,
    Stream,
    build_m3u,
    classify,
    is_discovery_candidate,
    order_streams,
    parse_curated,
    quality_score,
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
