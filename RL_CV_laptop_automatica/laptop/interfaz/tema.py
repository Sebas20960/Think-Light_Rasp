# =============================================================================
# tema.py  -  Colores del Monitor de tráfico (modo oscuro y modo claro).
#
# Los demás módulos leen los colores como tema.S1, tema.T1, ... en el momento de pintar,
# así que al llamar a usar("claro") / usar("oscuro") y repintar, todo cambia sin reiniciar.
# =============================================================================

OSCURO = {
    "BG": "#111110",          # fondo de la ventana
    "S1": "#1a1a19",          # tarjetas
    "S2": "#232321",          # datos dentro de tarjetas, botones
    "S3": "#2c2c29",          # botón presionado
    "BORDE": "#2e2e2b",
    "GRID": "#2a2a28",        # líneas de referencia de las gráficas (discretas)
    "T1": "#f0efec",          # texto principal
    "T2": "#c3c2b7",          # texto secundario
    "T3": "#8f8e86",          # texto tenue
    "VERDE": "#3fb75e",
    "ROJO": "#f06a6a",
    "AMBAR": "#e0a030",
    "AZUL": "#3987e5",
    "ACENTO": "#3987e5",      # barras de las gráficas (un solo tono)
    "ACENTO_SUAVE": "#2b5d94",  # barra del periodo en curso (aún incompleto)
    "SOBRE_ACENTO": "#ffffff",
    # dibujo del cruce
    "ASFALTO": "#262624",
    "VEREDA": "#3a3a37",
    "LINEA_VIA": "#5a5953",
    "CEBRA": "#3b3b38",
    "AUTO": "#8f8e86",
    "CAJA_LUZ": "#0c0c0b",
    "APAGADO": "#2a2a28",
    # otros
    "AVISO_BG": "#26221a",
    "AVISO_BORDE": "#4a3d22",
    "SCROLL": "#3a3a37",
    "SCROLL_HOVER": "#4a4a46",
    "TABLA_ALT": "#1e1e1d",
    "SELECCION": "#2e3b4e",
    "PRIMARIO": "#1f5a33",
    "PRIMARIO_BORDE": "#2c7a46",
    "PRIMARIO_HOVER": "#246a3c",
    "PRIMARIO_TEXTO": "#f0efec",
    "DESACTIVADO": "#5d5c56",
    "MONO_BG": "#111110",
}

CLARO = {
    "BG": "#f4f3ef",
    "S1": "#ffffff",
    "S2": "#f0eee8",
    "S3": "#e4e2da",
    "BORDE": "#e0ded6",
    "GRID": "#ebe9e3",
    "T1": "#1b1b19",
    "T2": "#45443f",
    "T3": "#6b6a63",
    "VERDE": "#1e8a42",
    "ROJO": "#cc3636",
    "AMBAR": "#a86a0c",
    "AZUL": "#2f6fc4",
    "ACENTO": "#2f6fc4",
    "ACENTO_SUAVE": "#a8c3e6",
    "SOBRE_ACENTO": "#ffffff",
    "ASFALTO": "#55544f",
    "VEREDA": "#c9c7bf",
    "LINEA_VIA": "#c8c6bd",
    "CEBRA": "#8d8b83",
    "AUTO": "#e6e4dc",
    "CAJA_LUZ": "#1d1d1b",
    "APAGADO": "#3a3a37",
    "AVISO_BG": "#fbf3e2",
    "AVISO_BORDE": "#ecd5a4",
    "SCROLL": "#cfcdc5",
    "SCROLL_HOVER": "#b5b3aa",
    "TABLA_ALT": "#f8f7f3",
    "SELECCION": "#dce8f7",
    "PRIMARIO": "#1e8a42",
    "PRIMARIO_BORDE": "#1e8a42",
    "PRIMARIO_HOVER": "#23994b",
    "PRIMARIO_TEXTO": "#ffffff",
    "DESACTIVADO": "#a9a79f",
    "MONO_BG": "#f8f7f3",
}

PALETAS = {"oscuro": OSCURO, "claro": CLARO}

# Un color por fase del semáforo (orden de config.json) y por tipo de vehículo: iguales en los
# dos temas (se leen bien sobre fondo claro y oscuro).
COLORES_FASE = ["#3987e5", "#d95926", "#16a394", "#4fb3d9", "#8e6ad8", "#d1497b"]

nombre = "oscuro"
globals().update(OSCURO)


def usar(n):
    """Cambia la paleta activa ('oscuro' o 'claro')."""
    global nombre
    if n not in PALETAS:
        n = "oscuro"
    nombre = n
    globals().update(PALETAS[n])


def oscuro():
    return nombre == "oscuro"
