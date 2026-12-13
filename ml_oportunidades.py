#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ml_oportunidades.py
Analisis de oportunidades de venta en Mercado Libre Chile (sitio MLC) con la API oficial.

Requisitos: Python 3.8 o superior, solo libreria estandar (sin pip install).

Configuracion inicial (una vez):
  1. Crea una aplicacion en el DevCenter de Mercado Libre (developers.mercadolibre.cl).
     - Redirect URI: una URL https registrada en la app (p. ej. https://www.google.com).
     - Si la app tiene PKCE activado, desactivalo: este script no lo implementa.
  2. Exporta las credenciales (en la terminal o en ~/.bashrc):
       export ML_CLIENT_ID="tu_app_id"
       export ML_CLIENT_SECRET="tu_secret"
       export ML_REDIRECT_URI="https://www.google.com"
  3. Autoriza la app con tu cuenta de Mercado Libre:
       python3 ml_oportunidades.py auth
     El token queda en ~/.config/ml_oportunidades/token.json (permisos 600) y se renueva solo.

Comandos:
  python3 ml_oportunidades.py categorias [--categoria MLC1234]
  python3 ml_oportunidades.py tendencias [--categoria MLC1234] [--max 50] [--precio-min 8000] [--precio-max 80000]
  python3 ml_oportunidades.py masvendidos [--categoria MLC1234 [--subcategorias]] [--max 20]
  python3 ml_oportunidades.py margen --precio 19990 --costo 6500 [--envio 3000] [--otros 300]
                                     (--categoria MLC1234 | --titulo "termo acero 1 litro") [--sin-iva]

Los CSV usan ';' como separador y coma decimal (abren directo en LibreOffice/Excel en espanol).
"""

import argparse
import collections
import csv
import datetime
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.mercadolibre.com"
URL_AUTORIZACION = "https://auth.mercadolibre.cl/authorization"
SITIO = "MLC"
DIR_CONFIG = os.path.join(os.path.expanduser("~"), ".config", "ml_oportunidades")
ARCHIVO_TOKEN = os.path.join(DIR_CONFIG, "token.json")
PAUSA_SEG = 0.3          # pausa entre llamadas para no gatillar el limite de tasa
TIMEOUT_SEG = 30
FACTOR_IVA = 1.19
MARGEN_OBJETIVO_PCT = 25.0  # criterio sugerido: margen neto minimo sobre el precio de venta


class ErrorApi(Exception):
    def __init__(self, estado, ruta, detalle):
        Exception.__init__(self, "HTTP %s en %s: %s" % (estado, ruta, detalle))
        self.estado = estado
        self.ruta = ruta
        self.detalle = detalle


# --------------------------------------------------------------------------- utilidades

def salir(mensaje, codigo=1):
    sys.stderr.write("ERROR: " + mensaje + "\n")
    sys.exit(codigo)


def fmt_num(valor, decimales=0):
    """Formatea 1234.5 como '1.234,5'."""
    if valor is None:
        return "s/d"
    texto = "{:,.{d}f}".format(valor, d=decimales)
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


def celda(valor):
    """Valor para CSV: sin separador de miles y con coma decimal."""
    if valor is None:
        return ""
    if isinstance(valor, bool):
        return "Si" if valor else "No"
    if isinstance(valor, float):
        if valor.is_integer():
            return str(int(valor))
        return ("%.1f" % valor).replace(".", ",")
    return valor


def porcentaje(parte, total):
    if not total:
        return None
    return 100.0 * parte / total


def cuartiles(valores):
    """Devuelve (p25, mediana, p75) de una lista ordenada o no."""
    if not valores:
        return None, None, None
    if len(valores) == 1:
        return valores[0], valores[0], valores[0]
    q = statistics.quantiles(valores, n=4)
    return q[0], q[1], q[2]


def si_no(valor):
    if valor is None:
        return ""
    return "Si" if valor else "No"


def progreso(indice, total, texto):
    sys.stderr.write("[%d/%d] %s\n" % (indice, total, texto))


def escribir_csv(prefijo, columnas, filas, dir_salida):
    if not os.path.isdir(dir_salida):
        os.makedirs(dir_salida)
    marca = datetime.datetime.now().strftime("%Y%m%d_%H%M")
    ruta = os.path.join(dir_salida, "%s_%s_%s.csv" % (prefijo, SITIO, marca))
    with open(ruta, "w", encoding="utf-8-sig", newline="") as f:
        escritor = csv.writer(f, delimiter=";")
        escritor.writerow(columnas)
        for fila in filas:
            escritor.writerow([celda(fila.get(c)) for c in columnas])
    return ruta


def explicar_error(e):
    if e.estado in (401, 403):
        return ("Mercado Libre rechazo la consulta (HTTP %s en %s). Ejecuta 'auth' o revisa los "
                "permisos de tu app en el DevCenter. Detalle: %s" % (e.estado, e.ruta, e.detalle))
    return str(e)


# --------------------------------------------------------------------------- token OAuth

def leer_token():
    try:
        with open(ARCHIVO_TOKEN, "r", encoding="utf-8") as f:
            return json.load(f)
    except (IOError, OSError, ValueError):
        return None


def guardar_token(datos):
    if not os.path.isdir(DIR_CONFIG):
        os.makedirs(DIR_CONFIG, mode=0o700)
    datos = dict(datos)
    datos["expira_en"] = time.time() + int(datos.get("expires_in", 21600)) - 300
    descriptor = os.open(ARCHIVO_TOKEN, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as f:
        json.dump(datos, f)
    return datos


def credenciales_app():
    client_id = os.environ.get("ML_CLIENT_ID", "").strip()
    secreto = os.environ.get("ML_CLIENT_SECRET", "").strip()
    redirect = os.environ.get("ML_REDIRECT_URI", "").strip()
    if not client_id or not secreto or not redirect:
        salir("Faltan las variables de entorno ML_CLIENT_ID, ML_CLIENT_SECRET y/o ML_REDIRECT_URI.")
    return client_id, secreto, redirect


def leer_cuerpo_error(e):
    try:
        return e.read().decode("utf-8", "replace")[:300]
    except Exception:
        return ""


def solicitar_token(parametros):
    datos = urllib.parse.urlencode(parametros).encode("utf-8")
    req = urllib.request.Request(API + "/oauth/token", data=datos, headers={
        "Accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
    })
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SEG) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise ErrorApi(e.code, "/oauth/token", leer_cuerpo_error(e))


def refrescar_token(token):
    if not token.get("refresh_token"):
        salir("El token guardado no tiene refresh_token. Ejecuta 'auth' de nuevo.")
    client_id, secreto, _ = credenciales_app()
    nuevo = solicitar_token({
        "grant_type": "refresh_token",
        "client_id": client_id,
        "client_secret": secreto,
        "refresh_token": token["refresh_token"],
    })
    return guardar_token(nuevo)


_estado_token = {"datos": None, "cargado": False, "avisado": False}


def token_vigente(forzar_refresco=False):
    if not _estado_token["cargado"]:
        _estado_token["datos"] = leer_token()
        _estado_token["cargado"] = True
    datos = _estado_token["datos"]
    if datos is None:
        if not _estado_token["avisado"]:
            sys.stderr.write("AVISO: no hay token; se consulta sin autenticacion y varios endpoints "
                             "pueden responder 403. Ejecuta 'auth'.\n")
            _estado_token["avisado"] = True
        return None
    if forzar_refresco or time.time() >= datos.get("expira_en", 0):
        datos = refrescar_token(datos)
        _estado_token["datos"] = datos
    return datos.get("access_token")


# --------------------------------------------------------------------------- cliente HTTP

def pedir(ruta, parametros=None, reintentos=4):
    """GET a la API con token, reintentos ante 429/5xx/red y refresco ante 401."""
    url = API + ruta
    if parametros:
        url += "?" + urllib.parse.urlencode(parametros)
    refrescado = False
    espera = 2
    intento = 0
    while True:
        intento += 1
        cabeceras = {"Accept": "application/json", "User-Agent": "ml-oportunidades/1.0"}
        token = token_vigente()
        if token:
            cabeceras["Authorization"] = "Bearer " + token
        req = urllib.request.Request(url, headers=cabeceras)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_SEG) as resp:
                cuerpo = resp.read().decode("utf-8")
            time.sleep(PAUSA_SEG)
            if not cuerpo:
                return None
            try:
                return json.loads(cuerpo)
            except ValueError:
                raise ErrorApi("json", ruta, cuerpo[:200])
        except urllib.error.HTTPError as e:
            detalle = leer_cuerpo_error(e)
            if e.code == 401 and token and not refrescado:
                token_vigente(forzar_refresco=True)
                refrescado = True
                continue
            if (e.code == 429 or e.code >= 500) and intento <= reintentos:
                time.sleep(espera)
                espera *= 2
                continue
            raise ErrorApi(e.code, ruta, detalle)
        except (urllib.error.URLError, OSError) as e:
            if intento <= reintentos:
                time.sleep(espera)
                espera *= 2
                continue
            raise ErrorApi("red", ruta, str(e))


_cache_categorias = {}


def nombre_categoria(categoria_id):
    if not categoria_id:
        return ""
    if categoria_id not in _cache_categorias:
        try:
            _cache_categorias[categoria_id] = (pedir("/categories/" + categoria_id) or {}).get("name", "")
        except ErrorApi:
            _cache_categorias[categoria_id] = ""
    return _cache_categorias[categoria_id]


# --------------------------------------------------------------------------- comando auth

def extraer_code(entrada):
    entrada = (entrada or "").strip()
    if "code=" in entrada:
        consulta = urllib.parse.urlparse(entrada).query or entrada.split("?", 1)[-1]
        valores = urllib.parse.parse_qs(consulta).get("code")
        if valores:
            return valores[0]
    return entrada


def cmd_auth(args):
    client_id, secreto, redirect = credenciales_app()
    url = URL_AUTORIZACION + "?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": redirect})
    print("1. Abre esta URL, inicia sesion en Mercado Libre y autoriza la app:\n")
    print("   " + url + "\n")
    print("2. Te redirigira a %s?code=TG-... Copia esa URL completa (o solo el code)." % redirect)
    code = extraer_code(input("\nPega aqui la URL o el code: "))
    if not code:
        salir("No se recibio ningun code.")
    try:
        datos = solicitar_token({
            "grant_type": "authorization_code",
            "client_id": client_id,
            "client_secret": secreto,
            "code": code,
            "redirect_uri": redirect,
        })
    except ErrorApi as e:
        salir("No se pudo obtener el token: %s" % e)
    guardar_token(datos)
    print("\nOK. Token guardado en %s (usuario ML %s)." % (ARCHIVO_TOKEN, datos.get("user_id")))


# --------------------------------------------------------------------------- comando categorias

def cmd_categorias(args):
    if args.categoria:
        cat = pedir("/categories/" + args.categoria) or {}
        ruta = " > ".join(p.get("name", "") for p in (cat.get("path_from_root") or []))
        print("%s  %s" % (cat.get("id"), ruta or cat.get("name", "")))
        for hija in cat.get("children_categories") or []:
            print("  %-14s %-50s %s publicaciones" % (
                hija.get("id"), hija.get("name"), fmt_num(hija.get("total_items_in_this_category"))))
    else:
        for cat in pedir("/sites/%s/categories" % SITIO) or []:
            print("%-14s %s" % (cat.get("id"), cat.get("name")))


# --------------------------------------------------------------------------- comando tendencias

COLUMNAS_TENDENCIAS = [
    "posicion_tendencia", "busqueda", "publicaciones_total", "precio_min", "precio_p25",
    "precio_mediana", "precio_p75", "precio_max", "pct_envio_gratis", "pct_full", "pct_catalogo",
    "vendedores_top50", "vendidos_top50", "categoria_id", "categoria", "en_rango", "alertas", "url",
]


def analizar_resultados(resultados):
    """Metricas de precio y competencia sobre la primera pagina de busqueda."""
    precios = sorted(float(r["price"]) for r in resultados
                     if isinstance(r.get("price"), (int, float)) and not isinstance(r.get("price"), bool))
    total = len(resultados)
    envio_gratis = sum(1 for r in resultados if (r.get("shipping") or {}).get("free_shipping"))
    full = sum(1 for r in resultados if (r.get("shipping") or {}).get("logistic_type") == "fulfillment")
    catalogo = sum(1 for r in resultados if r.get("catalog_product_id"))
    vendedores = set()
    for r in resultados:
        id_vendedor = (r.get("seller") or {}).get("id") or r.get("seller_id")
        if id_vendedor:
            vendedores.add(id_vendedor)
    vendidos = [r.get("sold_quantity") for r in resultados
                if isinstance(r.get("sold_quantity"), int) and not isinstance(r.get("sold_quantity"), bool)]
    categorias = collections.Counter(r.get("category_id") for r in resultados if r.get("category_id"))
    p25, mediana, p75 = cuartiles(precios)
    return {
        "n": total,
        "precio_min": precios[0] if precios else None,
        "precio_p25": p25,
        "precio_mediana": mediana,
        "precio_p75": p75,
        "precio_max": precios[-1] if precios else None,
        "pct_envio_gratis": porcentaje(envio_gratis, total),
        "pct_full": porcentaje(full, total),
        "pct_catalogo": porcentaje(catalogo, total),
        "vendedores_top50": len(vendedores),
        "vendidos_top50": sum(vendidos) if vendidos else None,
        "categoria_id": categorias.most_common(1)[0][0] if categorias else None,
    }


def alertas_tendencia(metricas, precio_min, precio_max):
    """Senales para descartar rapido. Umbrales heuristicos, no predicciones."""
    lista = []
    mediana = metricas.get("precio_mediana")
    if mediana is None:
        return ["sin precios"]
    if mediana < precio_min:
        lista.append("precio bajo")
    if mediana > precio_max:
        lista.append("precio alto")
    if (metricas.get("pct_full") or 0) >= 60:
        lista.append("dominado por Full")
    if (metricas.get("pct_catalogo") or 0) >= 60:
        lista.append("catalogo/buy box")
    return lista


def cmd_tendencias(args):
    ruta = "/trends/%s" % SITIO + ("/" + args.categoria if args.categoria else "")
    try:
        tendencias = pedir(ruta) or []
    except ErrorApi as e:
        salir(explicar_error(e))
    tendencias = tendencias[:args.max]
    if not tendencias:
        salir("La API no devolvio tendencias.")

    filas = []
    for i, tendencia in enumerate(tendencias, 1):
        busqueda = tendencia.get("keyword") or ""
        progreso(i, len(tendencias), busqueda)
        fila = {"posicion_tendencia": i, "busqueda": busqueda, "url": tendencia.get("url") or ""}
        try:
            respuesta = pedir("/sites/%s/search" % SITIO, {"q": busqueda, "limit": 50}) or {}
        except ErrorApi as e:
            if i == 1 and e.estado in (401, 403):
                salir(explicar_error(e))
            fila["alertas"] = "error HTTP %s" % e.estado
            fila["_orden"] = (2, 0, 0)
            filas.append(fila)
            continue
        metricas = analizar_resultados(respuesta.get("results") or [])
        fila.update(metricas)
        fila["publicaciones_total"] = (respuesta.get("paging") or {}).get("total")
        fila["categoria"] = nombre_categoria(metricas.get("categoria_id"))
        alertas = alertas_tendencia(metricas, args.precio_min, args.precio_max)
        en_rango = metricas.get("precio_mediana") is not None and \
            args.precio_min <= metricas["precio_mediana"] <= args.precio_max
        fila["en_rango"] = en_rango
        fila["alertas"] = ", ".join(alertas)
        # Orden: primero en rango de precio, luego menos alertas, luego menos publicaciones (menos competencia)
        total_pub = fila["publicaciones_total"] if isinstance(fila["publicaciones_total"], int) else 10 ** 9
        fila["_orden"] = (0 if en_rango else 1, len(alertas), total_pub)
        filas.append(fila)

    filas.sort(key=lambda f: f["_orden"])
    ruta_csv = escribir_csv("tendencias", COLUMNAS_TENDENCIAS, filas, args.salida)

    print("\n%-4s %-34s %13s %10s %6s %6s  %s" % ("#", "busqueda", "publicaciones", "mediana", "%Full", "%Cat", "alertas"))
    for fila in filas[:25]:
        print("%-4s %-34s %13s %10s %6s %6s  %s" % (
            fila.get("posicion_tendencia"), (fila.get("busqueda") or "")[:34],
            fmt_num(fila.get("publicaciones_total")), fmt_num(fila.get("precio_mediana")),
            fmt_num(fila.get("pct_full")), fmt_num(fila.get("pct_catalogo")), fila.get("alertas") or ""))
    print("\nCSV: %s" % ruta_csv)


# --------------------------------------------------------------------------- comando masvendidos

COLUMNAS_MASVENDIDOS = [
    "categoria_id", "categoria", "posicion", "tipo", "id", "titulo", "precio", "competidores",
    "precio_min_competencia", "logistica", "envio_gratis", "vendidos", "url",
]


def datos_vacios():
    return {"titulo": "", "precio": None, "competidores": None, "precio_min_competencia": None,
            "logistica": "", "envio_gratis": "", "vendidos": None, "url": ""}


def obtener_items(ids):
    """Multiget de publicaciones (maximo 20 por llamada). Devuelve {id: cuerpo}."""
    resultado = {}
    for inicio in range(0, len(ids), 20):
        bloque = ids[inicio:inicio + 20]
        try:
            respuesta = pedir("/items", {"ids": ",".join(bloque)}) or []
        except ErrorApi as e:
            sys.stderr.write("  no se pudieron leer publicaciones (%s)\n" % e.estado)
            continue
        for elemento in respuesta:
            cuerpo = elemento.get("body") or {}
            if elemento.get("code") == 200 and cuerpo.get("id"):
                resultado[cuerpo["id"]] = cuerpo
    return resultado


def datos_item(cuerpo):
    datos = datos_vacios()
    if not cuerpo:
        datos["titulo"] = "sin datos"
        return datos
    envio = cuerpo.get("shipping") or {}
    datos["titulo"] = cuerpo.get("title") or ""
    datos["precio"] = cuerpo.get("price")
    datos["logistica"] = envio.get("logistic_type") or ""
    datos["envio_gratis"] = si_no(envio.get("free_shipping"))
    if isinstance(cuerpo.get("sold_quantity"), int):
        datos["vendidos"] = cuerpo["sold_quantity"]
    datos["url"] = cuerpo.get("permalink") or ""
    return datos


def datos_producto(id_producto):
    """Producto de catalogo: ganador del buy box y cantidad de publicaciones que compiten."""
    datos = datos_vacios()
    try:
        producto = pedir("/products/" + id_producto) or {}
    except ErrorApi as e:
        datos["titulo"] = "error HTTP %s" % e.estado
        return datos
    ganador = producto.get("buy_box_winner") or {}
    envio = ganador.get("shipping") or {}
    datos["titulo"] = producto.get("name") or ""
    datos["url"] = producto.get("permalink") or ""
    datos["precio"] = ganador.get("price")
    datos["logistica"] = envio.get("logistic_type") or ""
    datos["envio_gratis"] = si_no(envio.get("free_shipping"))
    try:
        competencia = pedir("/products/%s/items" % id_producto) or {}
    except ErrorApi:
        return datos
    resultados = competencia.get("results") or []
    total = (competencia.get("paging") or {}).get("total")
    datos["competidores"] = total if isinstance(total, int) else len(resultados)
    precios = [r["price"] for r in resultados if isinstance(r.get("price"), (int, float))]
    if precios:
        datos["precio_min_competencia"] = min(precios)
    return datos


def cmd_masvendidos(args):
    try:
        if args.categoria:
            raiz = pedir("/categories/" + args.categoria) or {}
            if args.subcategorias:
                categorias = [{"id": h.get("id"), "name": h.get("name")}
                              for h in raiz.get("children_categories") or []]
            else:
                categorias = [{"id": raiz.get("id"), "name": raiz.get("name")}]
        else:
            categorias = pedir("/sites/%s/categories" % SITIO) or []
    except ErrorApi as e:
        salir(explicar_error(e))
    if not categorias:
        salir("No hay categorias para consultar.")

    filas = []
    for i, cat in enumerate(categorias, 1):
        progreso(i, len(categorias), cat.get("name") or cat.get("id"))
        try:
            ranking = pedir("/highlights/%s/category/%s" % (SITIO, cat.get("id"))) or {}
        except ErrorApi as e:
            if i == 1 and e.estado in (401, 403):
                salir(explicar_error(e))
            sys.stderr.write("  sin ranking para %s (HTTP %s)\n" % (cat.get("id"), e.estado))
            continue
        contenido = (ranking.get("content") or [])[:args.max]
        ids_items = [c.get("id") for c in contenido if c.get("type") == "ITEM" and c.get("id")]
        items = obtener_items(ids_items)
        for elemento in contenido:
            tipo = elemento.get("type") or ""
            if tipo == "PRODUCT":
                datos = datos_producto(elemento.get("id"))
            elif tipo == "ITEM":
                datos = datos_item(items.get(elemento.get("id")))
            else:
                datos = datos_vacios()
            fila = {"categoria_id": cat.get("id"), "categoria": cat.get("name"),
                    "posicion": elemento.get("position"), "tipo": tipo, "id": elemento.get("id")}
            fila.update(datos)
            filas.append(fila)

    ruta_csv = escribir_csv("masvendidos", COLUMNAS_MASVENDIDOS, filas, args.salida)
    print("\n%-22s %-4s %-46s %10s %11s %s" % ("categoria", "pos", "titulo", "precio", "competidores", "logistica"))
    for fila in filas[:40]:
        print("%-22s %-4s %-46s %10s %11s %s" % (
            (fila.get("categoria") or "")[:22], fila.get("posicion") or "", (fila.get("titulo") or "")[:46],
            fmt_num(fila.get("precio")), fmt_num(fila.get("competidores")), fila.get("logistica") or ""))
    print("\n%d filas. CSV: %s" % (len(filas), ruta_csv))


# --------------------------------------------------------------------------- comando margen

def calcular_margen(precio, costo, envio, otros, comision, con_iva):
    """
    Supuestos: todos los montos incluyen IVA y el IVA de costo, comision, envio y otros es
    recuperable (compras con factura). IVA a pagar = (precio - costos) * 19/119, por lo que
    margen neto = margen bruto / 1,19. No incluye impuesto a la renta.
    """
    bruto = precio - comision - envio - otros - costo
    neto = bruto / FACTOR_IVA if con_iva else bruto
    return {
        "bruto": bruto,
        "neto": neto,
        "pct_precio": porcentaje(neto, precio),
        "roi": porcentaje(neto, costo),
    }


def cmd_margen(args):
    categoria = args.categoria
    if not categoria:
        if not args.titulo:
            salir("Indica --categoria o --titulo.")
        try:
            prediccion = pedir("/sites/%s/domain_discovery/search" % SITIO, {"q": args.titulo, "limit": 1}) or []
        except ErrorApi as e:
            salir(explicar_error(e))
        if not prediccion:
            salir("No se pudo estimar la categoria; usa --categoria.")
        categoria = prediccion[0].get("category_id")
        print("Categoria estimada: %s (%s)" % (prediccion[0].get("category_name"), categoria))
    try:
        tarifas = pedir("/sites/%s/listing_prices" % SITIO,
                        {"price": int(round(args.precio)), "category_id": categoria}) or []
    except ErrorApi as e:
        salir(explicar_error(e))
    if isinstance(tarifas, dict):
        tarifas = [tarifas]

    con_iva = not args.sin_iva
    print("\nPrecio %s | costo %s | envio %s | otros %s | IVA %s" % (
        fmt_num(args.precio), fmt_num(args.costo), fmt_num(args.envio), fmt_num(args.otros),
        "recuperable (margen / 1,19)" if con_iva else "no aplica"))
    print("%-22s %9s %8s %12s %12s %9s %8s  %s" % (
        "tipo publicacion", "comision", "% com.", "margen bruto", "margen neto", "% precio", "ROI %", "evaluacion"))
    for tarifa in tarifas:
        if tarifa.get("sale_fee_amount") is None:
            continue
        comision = float(tarifa.get("sale_fee_amount") or 0)
        detalle = tarifa.get("sale_fee_details") or {}
        resultado = calcular_margen(args.precio, args.costo, args.envio, args.otros, comision, con_iva)
        evaluacion = "OK" if (resultado["pct_precio"] or 0) >= MARGEN_OBJETIVO_PCT else "bajo"
        nombre = tarifa.get("listing_type_name") or tarifa.get("listing_type_id") or ""
        print("%-22s %9s %8s %12s %12s %9s %8s  %s" % (
            nombre[:22], fmt_num(comision), fmt_num(detalle.get("percentage_fee"), 1),
            fmt_num(resultado["bruto"]), fmt_num(resultado["neto"]),
            fmt_num(resultado["pct_precio"], 1), fmt_num(resultado["roi"], 1), evaluacion))
        cargo = tarifa.get("listing_fee_amount")
        if isinstance(cargo, (int, float)) and cargo > 0:
            print("%-22s cargo por publicar: %s (por publicacion, no por unidad)" % ("", fmt_num(cargo)))
    print("\nEvaluacion: OK si el margen neto es >= %s%% del precio (criterio sugerido, ajustalo)." %
          fmt_num(MARGEN_OBJETIVO_PCT))
    print("No incluye impuesto a la renta, devoluciones ni publicidad pagada.")


# --------------------------------------------------------------------------- main

def construir_parser():
    parser = argparse.ArgumentParser(description="Oportunidades de venta en Mercado Libre Chile (MLC)")
    sub = parser.add_subparsers(dest="comando")
    sub.required = True

    s = sub.add_parser("auth", help="Autoriza la app y guarda el token")
    s.set_defaults(func=cmd_auth)

    s = sub.add_parser("categorias", help="Lista categorias raiz o las hijas de --categoria")
    s.add_argument("--categoria")
    s.set_defaults(func=cmd_categorias)

    s = sub.add_parser("tendencias", help="Busquedas en tendencia con metricas de precio y competencia")
    s.add_argument("--categoria", help="Tendencias de una categoria (por defecto, todo el sitio)")
    s.add_argument("--max", type=int, default=50, help="Cantidad de tendencias a analizar (defecto 50)")
    s.add_argument("--precio-min", type=int, default=8000, help="Precio mediano minimo objetivo en CLP")
    s.add_argument("--precio-max", type=int, default=80000, help="Precio mediano maximo objetivo en CLP")
    s.add_argument("--salida", default=".", help="Carpeta del CSV")
    s.set_defaults(func=cmd_tendencias)

    s = sub.add_parser("masvendidos", help="Mas vendidos por categoria")
    s.add_argument("--categoria", help="Categoria a consultar (por defecto, todas las raiz)")
    s.add_argument("--subcategorias", action="store_true", help="Consultar las hijas de --categoria")
    s.add_argument("--max", type=int, default=20, help="Posiciones por categoria (defecto 20)")
    s.add_argument("--salida", default=".", help="Carpeta del CSV")
    s.set_defaults(func=cmd_masvendidos)

    s = sub.add_parser("margen", help="Comision real de ML y margen neto de un producto")
    s.add_argument("--precio", type=float, required=True, help="Precio de venta en CLP (con IVA)")
    s.add_argument("--costo", type=float, required=True, help="Costo unitario puesto en tu bodega (con IVA)")
    s.add_argument("--envio", type=float, default=0.0, help="Costo de envio que asumes por unidad")
    s.add_argument("--otros", type=float, default=0.0, help="Embalaje, etiquetas, etc. por unidad")
    s.add_argument("--categoria", help="ID de categoria (p. ej. MLC1234)")
    s.add_argument("--titulo", help="Titulo del producto para estimar la categoria")
    s.add_argument("--sin-iva", action="store_true", help="No descontar IVA (si no eres contribuyente de IVA)")
    s.set_defaults(func=cmd_margen)
    return parser


def main(argv=None):
    args = construir_parser().parse_args(argv)
    try:
        args.func(args)
    except ErrorApi as e:
        salir(explicar_error(e))
    except KeyboardInterrupt:
        salir("Cancelado.", 130)


if __name__ == "__main__":
    main()
