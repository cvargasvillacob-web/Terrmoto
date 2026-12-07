#!/usr/bin/env python3
"""Arma la tabla de propiedades publicadas en el grupo de WhatsApp «Pacífica Inmobiliaria».

Uso:
    python3 locales/grupo_pacifica.py RUTA_DEL_CHAT_EXPORTADO [--desde AAAA-MM-DD]

RUTA puede ser el .zip que genera WhatsApp («Exportar chat» > «Incluir archivos») o la
carpeta ya descomprimida, o el .txt suelto. Lee formatos de Android y de iPhone.

Escribe en locales/privado/ (carpeta fuera de git, porque trae teléfonos de personas):
- «Propiedades grupo Pacífica AAAA-MM-DD.xlsx», con tres hojas:
  · Propiedades: una fila por publicación (los mensajes seguidos de una misma persona se
    juntan): operación, tipo, área, precio, ubicación, corregimiento, enlaces, teléfonos,
    señal de propietario o corredor, fotos y texto.
  · Contactos: una fila por persona o número, con cuántas publicaciones hizo y si parece
    propietario o corredor.
  · Fotos: cada imagen adjunta con la publicación a la que pertenece, para revisarlas.
- carpeta «fotos grupo Pacífica» con las imágenes, si vinieron en el .zip.

No envía nada ni contacta a nadie: solo ordena lo que ya está en el chat.
"""
import argparse
import datetime as dt
import json
import re
import shutil
import sys
import unicodedata
import zipfile
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

AQUI = Path(__file__).resolve().parent
PRIVADO = AQUI / "privado"
CORREGIMIENTOS = AQUI / "mapa" / "publicar" / "datos" / "corregimientos.json"

# Inicio de mensaje. Android: «7/12/26, 9:15 a. m. - Nombre: texto». iPhone: «[7/12/26, 9:15:02] Nombre: texto».
RE_INICIO = re.compile(
    r"^‎?\[?(?P<fecha>\d{1,2}/\d{1,2}/\d{2,4}),?\s+(?P<hora>\d{1,2}:\d{2}(?::\d{2})?)\s*"
    r"(?P<ampm>[ap]\.?\s?m\.?)?\]?\s*(?:-\s*)?(?P<autor>[^:]{1,60}?):\s(?P<texto>.*)$",
    re.IGNORECASE,
)
RE_URL = re.compile(r"https?://\S+")
RE_MAPA = re.compile(r"(?:maps\.google\.[a-z.]+/\?q=|google\.[a-z.]+/maps[^\s]*?[@=/])(-?\d{1,2}\.\d+),\s*(-?\d{1,3}\.\d+)")
RE_TEL = re.compile(r"(?<!\d)(?:\+?507[\s-]?)?((?:6\d{3}|[2-9]\d{2})[\s.-]?\d{4})(?!\d)")
RE_M2 = re.compile(r"(\d{1,3}(?:[.,]\d{3})*(?:[.,]\d+)?)\s*(?:m2|m²|mts2|mt2|mts|metros\s*cuadrados|metros|mt)\b", re.IGNORECASE)
RE_PRECIO = re.compile(r"(?:US\$|USD|B/\.?|\$)\s*(\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{2})?|\d+(?:[.,]\d+)?)(\s*(?:k|mil|millones?))?", re.IGNORECASE)
RE_ADJUNTO = re.compile(r"([\w\-]+\.(?:jpe?g|png|webp|heic|mp4|pdf|opus|vcf))", re.IGNORECASE)

TIPOS = [
    ("local", r"\blocal(?:es)?\b|\bcomercial\b"), ("galera", r"\bgaleras?\b|\bbodegas?\b"),
    ("terreno", r"\bterrenos?\b|\blotes?\b|\bfincas?\b"), ("casa", r"\bcasas?\b|\bchalet\b"),
    ("apartamento", r"\bapartamentos?\b|\bapto\b|\bph\b"), ("oficina", r"\boficinas?\b"),
    ("edificio", r"\bedificios?\b"), ("plaza", r"\bplaza comercial\b"),
]
# Barrios, distritos y lugares que no son corregimientos pero la gente usa al anunciar.
ZONAS_EXTRA = {
    "Villa Zaita", "Milla 8", "Ciudad Bolívar", "Villa Lucre", "Brisas del Golf", "Los Andes", "Pan de Azúcar",
    "Cerro Viento", "Ciudad del Lago", "Nuevo Tocumen", "Altos de Tocumen", "La Doña", "Felipillo", "Las Mañanitas",
    "Costa Verde", "Vista Alegre", "Nuevo Arraiján", "Burunga", "Cerro Silvestre", "Vacamonte", "Nuevo Chorrillo",
    "Nuevo Emperador", "Panamá Pacífico", "Westland", "La Chorrera", "Arraiján", "San Miguelito", "Tocumen",
    "Pacora", "Juan Díaz", "Pedregal", "Costa del Este", "Condado del Rey", "Betania", "El Dorado", "Transístmica",
    "Coronado", "Chame", "San Carlos", "Penonomé", "Colón", "Sabanitas", "David", "Santiago", "Chitré", "Boquete",
}
SENAL_PROPIETARIO =r"due[ñn]o|propietari|trato directo|sin intermediari|no corredor|directo con el due|particular"
SENAL_CORREDOR = r"corredor|inmobiliaria|comisi[oó]n|licencia|bienes ra[ií]ces|realty|real estate|asesor|agente|\bpj-?\d"


def sin_tildes(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower()


def numero(s):
    s = s.strip()
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", s):  # 1,500 / 1.500
        return float(re.sub(r"[.,]", "", s))
    return float(s.replace(",", ".")) if s.count(",") == 1 and "." not in s else float(s.replace(",", ""))


def fecha_hora(fecha, hora, ampm):
    d, m, a = (int(x) for x in fecha.split("/"))
    if a < 100:
        a += 2000
    if m > 12 and d <= 12:  # formato mes/día
        d, m = m, d
    partes = [int(x) for x in hora.split(":")]
    h, mi = partes[0], partes[1]
    if ampm:
        pm = ampm.lower().startswith("p")
        h = (h % 12) + (12 if pm else 0)
    return dt.datetime(a, m, d, h, mi)


def telefono_normal(t):
    dig = re.sub(r"\D", "", t)
    if dig.startswith("507") and len(dig) > 8:
        dig = dig[3:]
    if len(dig) == 8:
        return f"{dig[:4]}-{dig[4:]}"
    if len(dig) == 7:
        return f"{dig[:3]}-{dig[3:]}"
    return t.strip()


def leer_mensajes(txt):
    mensajes = []
    for linea in txt.splitlines():
        linea = linea.replace(" ", " ").replace(" ", " ")
        m = RE_INICIO.match(linea)
        if m:
            try:
                cuando = fecha_hora(m["fecha"], m["hora"], m["ampm"])
            except ValueError:
                cuando = None
            mensajes.append({"cuando": cuando, "autor": m["autor"].strip().lstrip("‎~ "), "texto": m["texto"]})
        elif mensajes:
            mensajes[-1]["texto"] += "\n" + linea
    return mensajes


def agrupar(mensajes, minutos=20):
    """Junta mensajes seguidos de la misma persona (fotos + texto) en una publicación."""
    pubs = []
    for msg in mensajes:
        if "cifrados de extremo a extremo" in msg["texto"] or "end-to-end encrypted" in msg["texto"]:
            continue
        ult = pubs[-1] if pubs else None
        if (ult and ult["autor"] == msg["autor"] and msg["cuando"] and ult["fin"]
                and (msg["cuando"] - ult["fin"]).total_seconds() <= minutos * 60):
            ult["textos"].append(msg["texto"])
            ult["fin"] = msg["cuando"]
        else:
            pubs.append({"autor": msg["autor"], "inicio": msg["cuando"], "fin": msg["cuando"], "textos": [msg["texto"]]})
    return pubs


def cargar_corregimientos():
    if not CORREGIMIENTOS.exists():
        return []
    datos = json.loads(CORREGIMIENTOS.read_text(encoding="utf-8"))
    return [(f["properties"]["nombre"], f["geometry"]) for f in datos["features"]]


def dentro(lon, lat, anillo):
    adentro = False
    j = len(anillo) - 1
    for i in range(len(anillo)):
        xi, yi = anillo[i][0], anillo[i][1]
        xj, yj = anillo[j][0], anillo[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            adentro = not adentro
        j = i
    return adentro


def corregimiento(lat, lon, polis):
    for nombre, geom in polis:
        poligonos = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        for pol in poligonos:
            if dentro(lon, lat, pol[0]) and not any(dentro(lon, lat, h) for h in pol[1:]):
                return nombre
    return ""


def analizar(pub, polis, nombres_zona):
    texto = "\n".join(pub["textos"])
    limpio = re.sub(r"‎", "", texto)
    plano = sin_tildes(limpio)
    sin_urls = RE_URL.sub(" ", limpio)

    operacion = []
    if re.search(r"\bventa\b|\bvendo\b|se vende|\bvende\b|for sale", plano):
        operacion.append("Venta")
    if re.search(r"alquil|\brenta\b|arriendo|for rent|se alquila", plano):
        operacion.append("Alquiler")
    tipos = [t for t, rx in TIPOS if re.search(rx, plano)]
    areas = [numero(a) for a in RE_M2.findall(sin_urls)]
    areas = [a for a in areas if 10 <= a <= 200000]
    precios = []
    for monto, escala in RE_PRECIO.findall(sin_urls):
        try:
            v = numero(monto)
        except ValueError:
            continue
        escala = (escala or "").strip().lower()
        if escala in ("k", "mil"):
            v *= 1000
        elif escala.startswith("millon"):
            v *= 1_000_000
        precios.append(v)
    urls = [u.rstrip(").,") for u in RE_URL.findall(limpio)]
    coords = [(float(a), float(b)) for a, b in RE_MAPA.findall(limpio)]
    tels = {telefono_normal(t) for t in RE_TEL.findall(sin_urls)}
    autor_tel = telefono_normal(pub["autor"]) if re.fullmatch(r"[+\d\s()-]{8,}", pub["autor"]) else ""
    adjuntos = sorted(set(RE_ADJUNTO.findall(limpio)))
    zona = next((z for z in nombres_zona if re.search(rf"\b{re.escape(sin_tildes(z))}\b", plano)), "")
    correg = corregimiento(coords[0][0], coords[0][1], polis) if coords else ""
    if re.search(SENAL_PROPIETARIO, plano):
        quien = "Propietario (lo dice el mensaje)"
    elif re.search(SENAL_CORREDOR, plano):
        quien = "Corredor o inmobiliaria"
    else:
        quien = "Sin indicar"
    return {
        "fecha": pub["inicio"], "autor": pub["autor"], "autor_tel": autor_tel,
        "operacion": " / ".join(operacion), "tipo": ", ".join(tipos),
        "area": max(areas) if areas else None, "precio": max(precios) if precios else None,
        "zona": zona, "corregimiento": correg,
        "mapa": f"https://maps.google.com/?q={coords[0][0]},{coords[0][1]}" if coords else "",
        "enlaces": [u for u in urls if not RE_MAPA.search(u)], "telefonos": sorted(tels - {autor_tel}),
        "quien": quien, "adjuntos": adjuntos, "texto": limpio.strip(),
    }


def es_publicacion(p):
    return bool(p["operacion"] or p["tipo"] or p["area"] or p["mapa"] or p["enlaces"] or p["adjuntos"])


def abrir_export(ruta, destino_fotos):
    ruta = Path(ruta)
    fotos = {}
    if ruta.suffix.lower() == ".zip":
        with zipfile.ZipFile(ruta) as z:
            txts = [n for n in z.namelist() if n.lower().endswith(".txt")]
            if not txts:
                sys.exit("El .zip no trae el .txt del chat.")
            txt = z.read(txts[0]).decode("utf-8", errors="replace")
            destino_fotos.mkdir(parents=True, exist_ok=True)
            for n in z.namelist():
                if re.search(r"\.(jpe?g|png|webp|heic)$", n, re.I):
                    salida = destino_fotos / Path(n).name
                    with z.open(n) as src, open(salida, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    fotos[Path(n).name] = salida
        return txt, fotos
    if ruta.is_dir():
        txts = sorted(ruta.glob("*.txt"))
        if not txts:
            sys.exit("La carpeta no trae el .txt del chat.")
        destino_fotos.mkdir(parents=True, exist_ok=True)
        for f in ruta.iterdir():
            if re.search(r"\.(jpe?g|png|webp|heic)$", f.name, re.I):
                shutil.copy2(f, destino_fotos / f.name)
                fotos[f.name] = destino_fotos / f.name
        return txts[0].read_text(encoding="utf-8", errors="replace"), fotos
    return ruta.read_text(encoding="utf-8", errors="replace"), fotos


def excel(props, contactos, fotos, ruta, titulo):
    wb = Workbook()
    azul = PatternFill("solid", fgColor="203E98")
    enlace = Font(color="2C56C8", underline="single")

    def hoja(ws, cab, anchos):
        ws.append([titulo])
        ws["A1"].font = Font(bold=True, size=13)
        ws.append([])
        ws.append(cab)
        for i in range(1, len(cab) + 1):
            c = ws.cell(row=3, column=i)
            c.font, c.fill = Font(bold=True, color="FFFFFF"), azul
            c.alignment = Alignment(vertical="center", wrap_text=True)
        for i, w in enumerate(anchos, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "C4"

    ws = wb.active
    ws.title = "Propiedades"
    cab = ["#", "Fecha", "Publicó", "Teléfono de quien publica", "Propietario o corredor", "Operación", "Tipo",
           "Área (m²)", "Precio (US$)", "Zona mencionada", "Corregimiento (por el pin)", "Ubicación (mapa)",
           "Enlaces", "Otros teléfonos en el mensaje", "Fotos", "Texto"]
    hoja(ws, cab, [5, 16, 22, 16, 22, 14, 16, 10, 12, 18, 20, 16, 40, 22, 30, 80])
    for n, p in enumerate(props, 1):
        ws.append([n, p["fecha"].strftime("%Y-%m-%d %H:%M") if p["fecha"] else "", p["autor"], p["autor_tel"],
                   p["quien"], p["operacion"], p["tipo"], p["area"], p["precio"], p["zona"], p["corregimiento"],
                   "Abrir mapa" if p["mapa"] else "", "\n".join(p["enlaces"]), ", ".join(p["telefonos"]),
                   "\n".join(p["adjuntos"]), p["texto"][:1500]])
        r = ws.max_row
        if p["mapa"]:
            ws.cell(row=r, column=12).hyperlink = p["mapa"]
            ws.cell(row=r, column=12).font = enlace
        if len(p["enlaces"]) == 1:
            ws.cell(row=r, column=13).hyperlink = p["enlaces"][0]
            ws.cell(row=r, column=13).font = enlace
        for col in range(1, len(cab) + 1):
            ws.cell(row=r, column=col).alignment = Alignment(vertical="top", wrap_text=col in (3, 5, 13, 14, 15, 16))
        ws.cell(row=r, column=8).number_format = "#,##0"
        ws.cell(row=r, column=9).number_format = "#,##0"
    ws.auto_filter.ref = f"A3:{get_column_letter(len(cab))}{ws.max_row}"

    wc = wb.create_sheet("Contactos")
    cabc = ["#", "Nombre o número", "Teléfono", "Publicaciones", "Propietario o corredor", "Operaciones", "Zonas",
            "Primera", "Última"]
    hoja(wc, cabc, [5, 26, 14, 12, 26, 18, 30, 16, 16])
    for n, c in enumerate(contactos, 1):
        wc.append([n, c["autor"], c["tel"], c["n"], c["quien"], ", ".join(sorted(c["ops"])), ", ".join(sorted(c["zonas"])),
                   c["primera"], c["ultima"]])
    wc.auto_filter.ref = f"A3:{get_column_letter(len(cabc))}{wc.max_row}"

    wf = wb.create_sheet("Fotos")
    hoja(wf, ["#", "Archivo", "Publicación #", "Publicó", "Fecha", "Qué se ve (llenar al revisar)"], [5, 36, 12, 24, 16, 60])
    n = 0
    for i, p in enumerate(props, 1):
        for a in p["adjuntos"]:
            if re.search(r"\.(jpe?g|png|webp|heic)$", a, re.I):
                n += 1
                wf.append([n, a, i, p["autor"], p["fecha"].strftime("%Y-%m-%d %H:%M") if p["fecha"] else "", ""])
                if a in fotos:
                    wf.cell(row=wf.max_row, column=2).hyperlink = f"fotos grupo Pacífica/{a}"
                    wf.cell(row=wf.max_row, column=2).font = enlace
    wb.save(ruta)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("chat", help=".zip, carpeta o .txt exportado de WhatsApp")
    ap.add_argument("--desde", help="solo mensajes desde esta fecha (AAAA-MM-DD)")
    args = ap.parse_args()

    PRIVADO.mkdir(exist_ok=True)
    txt, fotos = abrir_export(args.chat, PRIVADO / "fotos grupo Pacífica")
    mensajes = leer_mensajes(txt)
    if args.desde:
        desde = dt.datetime.fromisoformat(args.desde)
        mensajes = [m for m in mensajes if m["cuando"] and m["cuando"] >= desde]
    polis = cargar_corregimientos()
    nombres = sorted({n for n, _ in polis} | ZONAS_EXTRA, key=len, reverse=True)
    props = [p for p in (analizar(pub, polis, nombres) for pub in agrupar(mensajes)) if es_publicacion(p)]

    contactos = {}
    for p in props:
        c = contactos.setdefault(p["autor"], {"autor": p["autor"], "tel": p["autor_tel"], "n": 0, "quien": set(),
                                              "ops": set(), "zonas": set(), "primera": "", "ultima": ""})
        c["n"] += 1
        c["quien"].add(p["quien"])
        c["ops"].update(o for o in p["operacion"].split(" / ") if o)
        c["zonas"].update(z for z in (p["zona"], p["corregimiento"]) if z)
        f = p["fecha"].strftime("%Y-%m-%d") if p["fecha"] else ""
        c["primera"] = c["primera"] or f
        c["ultima"] = f or c["ultima"]
    lista = []
    for c in contactos.values():
        q = c["quien"]
        c["quien"] = ("Propietario (lo dice el mensaje)" if "Propietario (lo dice el mensaje)" in q
                      else "Corredor o inmobiliaria" if "Corredor o inmobiliaria" in q else "Sin indicar")
        lista.append(c)
    orden = {"Propietario (lo dice el mensaje)": 0, "Sin indicar": 1, "Corredor o inmobiliaria": 2}
    lista.sort(key=lambda c: (orden[c["quien"]], -c["n"]))

    hoy = dt.date.today().isoformat()
    salida = PRIVADO / f"Propiedades grupo Pacífica {hoy}.xlsx"
    excel(props, lista, fotos, salida, f"Propiedades publicadas en el grupo Pacífica Inmobiliaria · {hoy}")
    prop = sum(1 for p in props if p["quien"].startswith("Propietario"))
    print(f"{len(mensajes)} mensajes · {len(props)} publicaciones · {len(lista)} contactos · "
          f"{prop} dicen ser del propietario · {len(fotos)} fotos")
    print(salida)


if __name__ == "__main__":
    main()
