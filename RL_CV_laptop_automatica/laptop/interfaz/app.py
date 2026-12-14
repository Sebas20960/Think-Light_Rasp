# =============================================================================
# app.py  -  Programa de escritorio "Monitor de tráfico" (laptop).
#
# Muestra lo que manda la Raspberry Pi por WebSocket. La Pi corre YOLO (conteo4_laptop.py) y
# el semáforo con RL (semaforo/principal_pi.py); esta ventana solo muestra sus datos.
#
# Pestañas (pensadas para cualquier persona):
#   * Semáforo : el cruce ahora (qué calles tienen verde, cuántos vehículos hay, quién espera).
#   * Cámaras  : las 4 cámaras en vivo con cajas simples ("Auto", "Bus"...) y el semáforo al lado.
#   * Historial: cuántos vehículos pasaron hoy, ayer, esta semana o este mes (por hora, calle y tipo).
# Modo avanzado (interruptor arriba a la derecha): agrega los datos técnicos: confianza de YOLO
# (0 a 1) e ID de seguimiento en cada caja, valores Q y decisiones del agente RL, temperatura y
# rendimiento de la Raspberry, y las pestañas "Raspberry", "Sistema" y "Conexión".
#   * Raspberry: CONTROL de la Pi con su agente (raspberry/agente.py): iniciar, detener o reiniciar
#     el conteo y el semáforo, elegir sus modos (opciones de conteo4_laptop.py y principal_pi.py),
#     probar el semáforo, reiniciar o apagar la Pi y ver sus mensajes en vivo.
# Tema claro u oscuro con el botón de arriba. Ambas opciones se recuerdan al cerrar.
#
# Toda la parte de red/datos está en nucleo.py; esta ventana solo consulta su API con
# temporizadores (QTimer) y solo pinta lo que se está viendo.
#
# Uso:
#     python app.py                         # escucha en el puerto 8000, token "cambia-esto"
#     python app.py --puerto 8000 --token mi-token
#     python app.py --falso                 # datos sintéticos (sin Raspberry), para probar
#     python app.py --tema claro --avanzado # forzar tema / modo avanzado al abrir
# =============================================================================
import argparse
import collections
import datetime
import math
import os
import sys
import threading
import time

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tema as T                         # noqa: E402  (colores: modo claro / oscuro)
import semaforo_ui as S                  # noqa: E402  (cruce, agente RL)

CATS = ["carro", "moto", "bus", "pesado", "especial"]
CAT_PLURAL = {"carro": "Autos", "moto": "Motos", "bus": "Buses", "pesado": "Camiones", "especial": "Especiales"}
CAT_SINGULAR = {"carro": "Auto", "moto": "Moto", "bus": "Bus", "pesado": "Camión", "especial": "Especial"}
DIAS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
DIAS_LARGO = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
# Ajustes guardados (videos del simulador, tema, modo avanzado...) en el registro de Windows.
AJUSTES_ORG, AJUSTES_APP = "MonitorTrafico", "InterfazLaptopV"
CARPETAS_VIDEOS = [os.path.join(RAIZ, "videos"),
                   os.path.join(os.path.dirname(os.path.dirname(RAIZ)), "laptop", "videos")]


def ajustes():
    return QtCore.QSettings(AJUSTES_ORG, AJUSTES_APP)


def _bool(v, defecto=False):
    if v is None:
        return defecto
    return str(v).lower() in ("true", "1", "yes")


nucleo = None            # módulo nucleo (real o falso); se asigna en main()


# ----------------------------------------------------------------------------- utilidades
def fmt_n(n, decimales=1):
    """Número con formato español: 1.234 y 2,5."""
    if n is None:
        return "–"
    if isinstance(n, float) and not n.is_integer():
        return f"{n:,.{decimales}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{int(round(n)):,}".replace(",", ".")


def hace(seg):
    if seg < 2:
        return "ahora"
    if seg < 60:
        return f"hace {int(seg)} s"
    if seg < 3600:
        return f"hace {int(seg // 60)} min"
    return f"hace {int(seg // 3600)} h"


def _h12(h):
    h %= 24
    return (h % 12 or 12), ("a. m." if h < 12 else "p. m.")


def hora_txt(h):
    """7 -> '7 a 8 a. m.' ; 11 -> '11 a. m. a 12 p. m.'"""
    a, sa = _h12(h)
    b, sb = _h12(h + 1)
    return f"{a} a {b} {sb}" if sa == sb else f"{a} {sa} a {b} {sb}"


def fecha_txt(d, largo=False):
    if largo:
        return f"{DIAS_LARGO[d.weekday()]} {d.day} de {MESES[d.month - 1]}"
    return f"{DIAS[d.weekday()]} {d.day} {MESES[d.month - 1]}"


def medianoche(d=None):
    d = d or datetime.date.today()
    return datetime.datetime.combine(d, datetime.time()).timestamp()


def color_texto_sobre(hex_color):
    c = QtGui.QColor(hex_color)
    lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    return QtGui.QColor("#111111") if lum > 140 else QtGui.QColor("#ffffff")


def etiqueta(texto, rol=None, parent=None):
    lbl = QtWidgets.QLabel(texto, parent)
    if rol:
        lbl.setProperty("rol", rol)
    return lbl


def tarjeta(titulo=None, sub=None):
    """Recuadro con fondo de superficie. Devuelve (frame, layout_vertical, label_sub)."""
    f = QtWidgets.QFrame()
    f.setObjectName("tarjeta")
    lay = QtWidgets.QVBoxLayout(f)
    lay.setContentsMargins(16, 14, 16, 16)
    lay.setSpacing(10)
    lbl_sub = None
    f.titulo = None
    if titulo:
        cab = QtWidgets.QHBoxLayout()
        cab.setSpacing(8)
        f.titulo = etiqueta(titulo, "h2")
        cab.addWidget(f.titulo)
        if sub is not None:
            lbl_sub = etiqueta(sub, "muted")
            cab.addWidget(lbl_sub, 0, Qt.AlignBottom)
        cab.addStretch(1)
        lay.addLayout(cab)
        f.cabecera = cab
    return f, lay, lbl_sub


def poner_texto(lbl, texto):
    if lbl.text() != texto:
        lbl.setText(texto)


def poner_color(lbl, color):
    estilo = f"color: {color};" if color else ""
    if lbl.styleSheet() != estilo:
        lbl.setStyleSheet(estilo)


class _Puente(QtCore.QObject):
    """Lleva al hilo de Qt el resultado de trabajos hechos en otro hilo."""
    listo = QtCore.Signal(object, object, object)

    def __init__(self):
        super().__init__()
        self.listo.connect(self._entregar, Qt.QueuedConnection)

    @QtCore.Slot(object, object, object)
    def _entregar(self, callback, resultado, error):
        try:
            callback(resultado, error)
        except Exception as e:           # un error al pintar no debe cerrar la ventana
            print("Error en callback:", repr(e), file=sys.stderr)


_puente = None


def en_fondo(fn, callback, *args):
    """Ejecuta fn(*args) en un hilo aparte y luego callback(resultado, error) en el hilo de Qt."""
    def correr():
        try:
            r, err = fn(*args), None
        except Exception as e:
            r, err = None, e
        _puente.listo.emit(callback, r, err)
    threading.Thread(target=correr, daemon=True).start()


# ----------------------------------------------------------------------------- widgets básicos
class Punto(QtWidgets.QWidget):
    def __init__(self, color=None, d=8):
        super().__init__()
        self._color = QtGui.QColor(color or T.T3)
        self.setFixedSize(d, d)

    def set_color(self, color):
        c = QtGui.QColor(color)
        if c != self._color:
            self._color = c
            self.update()

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(self._color)
        p.drawEllipse(self.rect())


class Chip(QtWidgets.QFrame):
    """Pastilla con punto de estado opcional y texto enriquecido."""

    def __init__(self, texto="", con_punto=False):
        super().__init__()
        self.setObjectName("chip")
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(11, 5, 12, 5)
        lay.setSpacing(7)
        self.punto = Punto() if con_punto else None
        if self.punto:
            lay.addWidget(self.punto, 0, Qt.AlignVCenter)
        self.lbl = QtWidgets.QLabel(texto)
        self.lbl.setProperty("rol", "chip")
        lay.addWidget(self.lbl)

    def set(self, html, color_punto=None):
        poner_texto(self.lbl, html)
        if self.punto and color_punto:
            self.punto.set_color(color_punto)


class Kpi(QtWidgets.QFrame):
    """Dato grande: título, valor y una línea de detalle."""

    def __init__(self, titulo, detalle=""):
        super().__init__()
        self.setObjectName("kpi")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 12)
        lay.setSpacing(1)
        self.tit = etiqueta(titulo, "sub")
        lay.addWidget(self.tit)
        self.val = QtWidgets.QLabel("–")
        self.val.setProperty("rol", "kpi")
        lay.addWidget(self.val)
        self.det = etiqueta(detalle, "muted")
        self.det.setWordWrap(True)
        lay.addWidget(self.det)
        lay.addStretch(1)

    def set(self, valor, detalle=None, color=None, titulo=None):
        poner_texto(self.val, valor if isinstance(valor, str) else fmt_n(valor))
        poner_color(self.val, color)
        if detalle is not None:
            poner_texto(self.det, detalle)
        if titulo is not None:
            poner_texto(self.tit, titulo)


class MiniDato(QtWidgets.QFrame):
    """Dato pequeño: etiqueta tenue arriba y valor abajo."""

    def __init__(self, titulo):
        super().__init__()
        self.setObjectName("kpi")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(10, 7, 10, 8)
        lay.setSpacing(1)
        lay.addWidget(etiqueta(titulo, "muted"))
        self.val = QtWidgets.QLabel("–")
        self.val.setProperty("rol", "mini")
        lay.addWidget(self.val)

    def set(self, texto, color=None):
        poner_texto(self.val, texto)
        poner_color(self.val, color)


class FilaDato(QtWidgets.QWidget):
    """'Clave ........ valor' para los paneles de estado."""

    def __init__(self, clave, con_punto=False):
        super().__init__()
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(etiqueta(clave, "sub"))
        lay.addStretch(1)
        self.punto = Punto() if con_punto else None
        if self.punto:
            lay.addWidget(self.punto, 0, Qt.AlignVCenter)
        self.val = QtWidgets.QLabel("–")
        self.val.setProperty("rol", "valor")
        self.val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(self.val)

    def set(self, texto, color=None, color_punto=None):
        poner_texto(self.val, texto)
        poner_color(self.val, color)
        if self.punto and color_punto:
            self.punto.set_color(color_punto)


class Interruptor(QtWidgets.QAbstractButton):
    """Interruptor deslizante con texto (para 'Modo avanzado')."""

    def __init__(self, texto):
        super().__init__()
        self.setCheckable(True)
        self.setText(texto)
        self.setCursor(Qt.PointingHandCursor)

    def sizeHint(self):
        fm = self.fontMetrics()
        return QtCore.QSize(38 + 8 + fm.horizontalAdvance(self.text()) + 4, max(26, fm.height() + 8))

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        h, w = 20.0, 38.0
        y = (self.height() - h) / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QtGui.QColor(T.ACENTO if self.isChecked() else (T.BORDE if T.oscuro() else T.S3)))
        p.drawRoundedRect(QtCore.QRectF(0, y, w, h), h / 2, h / 2)
        x = w - h + 2 if self.isChecked() else 2
        p.setBrush(QtGui.QColor("#ffffff"))
        p.drawEllipse(QtCore.QRectF(x, y + 2, h - 4, h - 4))
        f = QtGui.QFont(self.font())
        f.setWeight(QtGui.QFont.DemiBold)
        p.setFont(f)
        p.setPen(QtGui.QColor(T.T1 if (self.isChecked() or self.underMouse()) else T.T2))
        p.drawText(QtCore.QRectF(w + 8, 0, self.width() - w - 8, self.height()), Qt.AlignVCenter | Qt.AlignLeft,
                   self.text())
        p.end()

    def enterEvent(self, ev):
        self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        self.update()
        super().leaveEvent(ev)


class BarrasH(QtWidgets.QWidget):
    """Barras horizontales de un solo tono: nombre, barra y número (pasa el cursor para el detalle).
    filas = [(nombre, valor, texto_valor, detalle_tooltip), ...]"""
    FILA = 30

    def __init__(self, vacio="Sin datos"):
        super().__init__()
        self.filas = []
        self.vacio = vacio
        self.hover = None
        self.setMouseTracking(True)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.setFixedHeight(self.FILA)

    def set(self, filas):
        filas = list(filas)
        if filas != self.filas:
            self.filas = filas
            self.setFixedHeight(max(1, len(filas)) * self.FILA)
            self.update()

    def _fila_en(self, pos):
        i = int(pos.y() // self.FILA)
        return i if 0 <= i < len(self.filas) else None

    def mouseMoveEvent(self, ev):
        i = self._fila_en(ev.position())
        if i != self.hover:
            self.hover = i
            self.update()
        if i is not None:
            nombre, _v, txt, det = self.filas[i]
            QtWidgets.QToolTip.showText(ev.globalPosition().toPoint(), f"<b>{nombre}</b>: {txt}" + (f"<br>{det}" if det else ""), self)
        else:
            QtWidgets.QToolTip.hideText()

    def leaveEvent(self, ev):
        self.hover = None
        self.update()
        super().leaveEvent(ev)

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        w = self.width()
        if not self.filas:
            p.setPen(QtGui.QColor(T.T3))
            p.drawText(self.rect(), Qt.AlignVCenter | Qt.AlignLeft, self.vacio)
            p.end()
            return
        fm = QtGui.QFontMetricsF(self.font())
        fnum = QtGui.QFont(self.font())
        fnum.setWeight(QtGui.QFont.DemiBold)
        fmn = QtGui.QFontMetricsF(fnum)
        col_nom = max(fm.horizontalAdvance(f[0]) for f in self.filas) + 14
        col_num = max(fmn.horizontalAdvance(f[2]) for f in self.filas) + 12
        ancho = max(10.0, w - col_nom - col_num)
        maximo = max([f[1] or 0 for f in self.filas] + [1])
        for i, (nombre, v, txt, _det) in enumerate(self.filas):
            y = i * self.FILA
            cy = y + self.FILA / 2
            p.setPen(QtGui.QColor(T.T1))
            p.setFont(self.font())
            p.drawText(QtCore.QRectF(0, y, col_nom, self.FILA), Qt.AlignVCenter | Qt.AlignLeft, nombre)
            if v:
                p.setPen(Qt.NoPen)
                p.setBrush(QtGui.QColor(T.ACENTO))
                if self.hover is not None and self.hover != i:
                    c = QtGui.QColor(T.ACENTO)
                    c.setAlpha(150)
                    p.setBrush(c)
                p.drawRoundedRect(QtCore.QRectF(col_nom, cy - 6, max(4.0, ancho * v / maximo), 12), 4, 4)
            p.setFont(fnum)
            p.setPen(QtGui.QColor(T.T1))
            p.drawText(QtCore.QRectF(w - col_num, y, col_num, self.FILA), Qt.AlignVCenter | Qt.AlignRight, txt)
        p.end()


def _paso_bonito(maximo, n=4):
    """Paso 'redondo' (1, 2, 2.5, 5 x 10^k) para unas n líneas de referencia."""
    if maximo <= 0:
        return 1
    bruto = maximo / n
    e = 10 ** math.floor(math.log10(bruto))
    for m in (1, 2, 2.5, 5, 10):
        if bruto <= m * e:
            return m * e
    return 10 * e


class GraficoBarras(QtWidgets.QWidget):
    """Gráfico de barras verticales de un solo tono, con líneas de referencia discretas y
    detalle al pasar el cursor. barras = [(valor|None, texto_tooltip)], etiquetas = eje X."""

    def __init__(self):
        super().__init__()
        self.barras, self.etiquetas, self.actual = [], [], None
        self.hover = None
        self.vacio = "Todavía no hay datos en este periodo."
        self.setMouseTracking(True)
        self.setMinimumHeight(240)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)

    def set(self, barras, etiquetas, actual=None):
        self.barras, self.etiquetas, self.actual = list(barras), list(etiquetas), actual
        self.hover = None
        self.update()

    def _area(self):
        return QtCore.QRectF(48, 10, max(10, self.width() - 56), max(10, self.height() - 10 - 30))

    def _indice(self, x):
        a = self._area()
        n = len(self.barras)
        if not n or x < a.left() or x > a.right():
            return None
        return min(n - 1, int((x - a.left()) / (a.width() / n)))

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        i = self._indice(pos.x())
        if i != self.hover:
            self.hover = i
            self.update()
        if i is not None:
            v, txt = self.barras[i]
            QtWidgets.QToolTip.showText(ev.globalPosition().toPoint(),
                                        f"<b>{txt}</b><br>" + ("sin datos" if v is None else f"{fmt_n(v)} vehículos"), self)
        else:
            QtWidgets.QToolTip.hideText()

    def leaveEvent(self, ev):
        self.hover = None
        self.update()
        super().leaveEvent(ev)

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        a = self._area()
        vals = [v for v, _ in self.barras if v is not None]
        f = QtGui.QFont(self.font())
        f.setPointSizeF(8.5)
        p.setFont(f)
        fm = QtGui.QFontMetricsF(f)
        if not vals or max(vals) <= 0:
            p.setPen(QtGui.QColor(T.T3))
            p.drawText(self.rect(), Qt.AlignCenter, self.vacio)
            p.end()
            return
        paso = _paso_bonito(max(vals))
        tope = paso * math.ceil(max(vals) / paso)
        # líneas de referencia (discretas) y números del eje Y
        k = 0
        while k * paso <= tope + 1e-9:
            y = a.bottom() - a.height() * (k * paso / tope)
            p.setPen(QtGui.QPen(QtGui.QColor(T.GRID if k else T.BORDE), 1))
            p.drawLine(QtCore.QPointF(a.left(), y), QtCore.QPointF(a.right(), y))
            p.setPen(QtGui.QColor(T.T3))
            p.drawText(QtCore.QRectF(0, y - 9, a.left() - 8, 18), Qt.AlignVCenter | Qt.AlignRight, fmt_n(k * paso))
            k += 1
        n = len(self.barras)
        ranura = a.width() / n
        ancho = max(2.0, min(ranura - 2, ranura * 0.72, 46))
        for i, (v, _t) in enumerate(self.barras):
            if v is None or v <= 0:
                continue
            x = a.left() + i * ranura + (ranura - ancho) / 2
            alto = a.height() * v / tope
            col = QtGui.QColor(T.ACENTO_SUAVE if i == self.actual else T.ACENTO)
            if self.hover is not None and self.hover != i:
                col.setAlpha(140)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            # esquinas de arriba redondeadas (4 px) y base recta, apoyada en la línea del cero
            r = min(4.0, ancho / 2, alto)
            y0, y1 = a.bottom() - alto, a.bottom()
            camino = QtGui.QPainterPath()
            camino.moveTo(x, y1)
            camino.lineTo(x, y0 + r)
            camino.quadTo(x, y0, x + r, y0)
            camino.lineTo(x + ancho - r, y0)
            camino.quadTo(x + ancho, y0, x + ancho, y0 + r)
            camino.lineTo(x + ancho, y1)
            camino.closeSubpath()
            p.drawPath(camino)
        # eje X: se saltan etiquetas si no caben
        if self.etiquetas:
            ancho_txt = max(fm.horizontalAdvance(e) for e in self.etiquetas) + 8
            cada = max(1, math.ceil(ancho_txt / ranura))
            p.setPen(QtGui.QColor(T.T3))
            for i, e in enumerate(self.etiquetas):
                if i % cada:
                    continue
                cx = a.left() + (i + 0.5) * ranura
                p.drawText(QtCore.QRectF(cx - ancho_txt / 2, a.bottom() + 6, ancho_txt, 18), Qt.AlignCenter, e)
        p.end()


# ----------------------------------------------------------------------------- video
_ESTILOS_CAT = {}
_PLUMA_SOMBRA = None
LUZ_VIDEO = {"V": ("SIGA", "#2e9e4f"), "A": ("ATENCIÓN", "#e0a030"), "R": ("PARE", "#d64545")}


def _estilo_cat(cat):
    """(QColor, QPen de 2 px, color del texto) por categoría, creados UNA vez."""
    global _PLUMA_SOMBRA
    e = _ESTILOS_CAT.get(cat)
    if e is None:
        if _PLUMA_SOMBRA is None:
            _PLUMA_SOMBRA = QtGui.QPen(QtGui.QColor(0, 0, 0, 120), 4)
        hexa = nucleo.COLORES.get(cat, "#9d9c95")
        color = QtGui.QColor(hexa)
        e = _ESTILOS_CAT[cat] = (color, QtGui.QPen(color, 2), color_texto_sobre(hexa))
    return e


def texto_caja(c, avanzado):
    """Etiqueta de una caja: 'Auto' (normal) o '#12 Auto 0,87' (avanzado: ID y confianza)."""
    cat = c.get("cat")
    nombre = CAT_SINGULAR.get(cat, cat or "")
    if not avanzado:
        return nombre
    conf = c.get("conf")
    txt = nombre if conf is None else f"{nombre} {conf:.2f}".replace(".", ",")
    return f"#{c['num']} {txt}" if c.get("num") else txt


class Recuadro(QtWidgets.QWidget):
    """Un recuadro de video: JPEG escalado + cajas de YOLO + cabecera. Se pinta en paintEvent."""
    doble_clic = QtCore.Signal(int)

    def __init__(self, cam):
        super().__init__()
        self.cam = cam
        self.nombre = f"Cam{cam + 1}"
        self.calle = None
        self.n_imagen = None
        self.luz = None
        self.fps = None
        self.avanzado = False
        self.seq = None
        self.img = None
        self.cajas = []
        self._pix = None
        self._clave_pix = None
        self.aviso = "Esperando a la Raspberry…"
        self.ampliado = False
        self.setMinimumSize(220, 140)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        self.setToolTip("Doble clic para ver esta cámara en grande")
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)     # se pinta entero: Qt no borra antes
        self._esquinas = None
        self._fuente_cajas = None
        self._anchos_texto = {}

    # ---- datos
    def actualizar(self, receptor):
        r = receptor.cuadro(self.cam)
        if r is None:
            if self.img is not None or self.cajas:
                self.img, self.seq, self.cajas, self._pix = None, None, [], None
                self.update()
            return
        seq, jpeg, cajas = r
        cambio = False
        if seq != self.seq:
            img = QtGui.QImage.fromData(jpeg)
            if not img.isNull():
                self.img = img
                self._pix = None
            self.seq = seq
            cambio = True
        if cajas != self.cajas:
            self.cajas = cajas
            cambio = True
        if cambio:
            self.update()

    def limpiar(self, aviso):
        self.img, self.seq, self.cajas, self._pix = None, None, [], None
        self.set_aviso(aviso)
        self.update()

    def set_aviso(self, aviso):
        if aviso != self.aviso:
            self.aviso = aviso
            if self.img is None:
                self.update()

    def set_info(self, nombre, calle, n_imagen, luz, fps, avanzado):
        nuevo = (nombre, calle, n_imagen, luz, fps, avanzado)
        if nuevo != (self.nombre, self.calle, self.n_imagen, self.luz, self.fps, self.avanzado):
            self.nombre, self.calle, self.n_imagen, self.luz, self.fps, self.avanzado = nuevo
            self.update()

    # ---- pintado
    def _rect_imagen(self):
        r = self.rect()
        if self.img is None:
            return QtCore.QRect(r)
        tam = self.img.size().scaled(r.size(), Qt.KeepAspectRatio)
        return QtCore.QRect(r.x() + (r.width() - tam.width()) // 2, r.y() + (r.height() - tam.height()) // 2,
                            tam.width(), tam.height())

    def _path_esquinas(self):
        tam = (self.width(), self.height())
        if self._esquinas is None or self._esquinas[0] != tam:
            r = QtCore.QRectF(self.rect())
            fuera = QtGui.QPainterPath()
            fuera.addRect(r)
            dentro = QtGui.QPainterPath()
            dentro.addRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
            self._esquinas = (tam, fuera.subtracted(dentro), dentro)
        return self._esquinas[1], self._esquinas[2]

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        r = QtCore.QRectF(self.rect())
        esquinas, marco = self._path_esquinas()
        p.fillRect(self.rect(), QtGui.QColor("#000000"))
        p.setClipRect(self.rect())
        if self.img is not None:
            ri = self._rect_imagen()
            clave = (self.seq, ri.size().width(), ri.size().height())
            if self._pix is None or self._clave_pix != clave:
                self._pix = QtGui.QPixmap.fromImage(
                    self.img.scaled(ri.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
                self._clave_pix = clave
            p.drawPixmap(ri.topLeft(), self._pix)
            p.setRenderHint(QtGui.QPainter.Antialiasing)
            self._pintar_cajas(p, QtCore.QRectF(ri))
        else:
            p.setPen(QtGui.QColor("#8f8e86"))
            f = QtGui.QFont(self.font())
            f.setPointSizeF(f.pointSizeF() + 1)
            p.setFont(f)
            p.drawText(r, Qt.AlignCenter, self.aviso)
            p.setFont(self.font())
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        self._pintar_cabecera(p, r)
        p.setClipping(False)
        p.fillPath(esquinas, QtGui.QColor(T.S1))           # esquinas redondeadas (fondo de la tarjeta)
        p.setPen(QtGui.QPen(QtGui.QColor(T.BORDE), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(marco)
        p.end()

    def _pintar_cajas(self, p, ri):
        if not self.cajas:
            return
        tam = round(max(7.5, min(9.0, ri.width() / 80)) * 4) / 4
        if self._fuente_cajas is None or self._fuente_cajas[0] != tam:
            f = QtGui.QFont(self.font())
            f.setPointSizeF(tam)
            f.setBold(True)
            self._fuente_cajas = (tam, f, QtGui.QFontMetricsF(f))
        _, f, fm = self._fuente_cajas
        p.setFont(f)
        # Rectángulos: todos juntos y SIN antialiasing (son rectos: se ven igual y cuestan
        # mucho menos); primero la sombra, luego uno por color. Solo las pastillas con texto
        # (redondeadas) usan antialiasing.
        ox, oy, w, h = ri.x(), ri.y(), ri.width(), ri.height()
        rects, por_color, pastillas = [], {}, []
        th = fm.height() + 4
        anchos = self._anchos_texto
        avanzado = self.avanzado
        for c in self.cajas:
            x1 = int(ox + c["x1"] * w)
            y1 = int(oy + c["y1"] * h)
            x2 = int(ox + c["x2"] * w)
            y2 = int(oy + c["y2"] * h)
            caja = QtCore.QRect(x1, y1, max(1, x2 - x1), max(1, y2 - y1))
            rects.append(caja)
            cat = c.get("cat")
            por_color.setdefault(cat, []).append(caja)
            texto = texto_caja(c, avanzado)
            if texto:
                tw = anchos.get(texto)
                if tw is None:
                    if len(anchos) > 500:
                        anchos.clear()
                    tw = anchos[texto] = fm.horizontalAdvance(texto) + 12
                px = min(max(ri.left(), x1 - 1), ri.right() - tw)
                py = y1 - th - 2
                if py < ri.top():
                    py = y1 + 2
                pastillas.append((cat, QtCore.QRectF(px, py, tw, th), texto))
        p.setRenderHint(QtGui.QPainter.Antialiasing, False)
        p.setBrush(Qt.NoBrush)
        _estilo_cat(None)
        p.setPen(_PLUMA_SOMBRA)
        p.drawRects(rects)
        for cat, lista in por_color.items():
            p.setPen(_estilo_cat(cat)[1])
            p.drawRects(lista)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        r = th / 2
        for cat, pastilla, texto in pastillas:
            color, _pluma, color_txt = _estilo_cat(cat)
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(pastilla, r, r)
            p.setPen(color_txt)
            p.drawText(pastilla, Qt.AlignCenter, texto)
        p.setFont(self.font())

    def _pintar_cabecera(self, p, r):
        f = QtGui.QFont(self.font())
        f.setBold(True)
        fm = QtGui.QFontMetricsF(f)
        f2 = QtGui.QFont(self.font())
        fm2 = QtGui.QFontMetricsF(f2)
        if self.calle:
            titulo = f"{S.NOMBRE_CALLE[self.calle]} · {S.VIA[self.calle]}"
        else:
            titulo = self.nombre
        partes = []
        n = self.n_imagen if self.n_imagen is not None else (len(self.cajas) if self.img is not None else None)
        if n is not None:
            partes.append(f"{n} vehículo" + ("" if n == 1 else "s"))
        if self.avanzado:
            if self.calle:
                partes.append(self.nombre)
            if self.fps is not None:
                partes.append(f"{fmt_n(float(self.fps))} análisis/s")
        if self.ampliado:
            partes.append("doble clic para volver")
        detalle = ("  ·  " + "  ·  ".join(partes)) if partes else ""
        # insignia PARE / SIGA a la derecha
        badge = LUZ_VIDEO.get(self.luz)
        fb = QtGui.QFont(self.font())
        fb.setBold(True)
        fb.setPointSizeF(max(7.5, fb.pointSizeF() - 0.5))
        bw = (QtGui.QFontMetricsF(fb).horizontalAdvance(badge[0]) + 22) if badge else 0
        h = fm.height() + 10
        disponible = r.width() - 16 - (bw + 8 if badge else 0)
        w = fm.horizontalAdvance(titulo) + fm2.horizontalAdvance(detalle) + 24
        caja = QtCore.QRectF(r.x() + 8, r.y() + 8, max(40.0, min(w, disponible)), h)
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 40), 1))
        p.setBrush(QtGui.QColor(18, 18, 17, 205))
        p.drawRoundedRect(caja, h / 2, h / 2)
        p.setFont(f)
        p.setPen(QtGui.QColor("#ffffff"))
        x = caja.x() + 12
        ancho_tit = min(fm.horizontalAdvance(titulo), caja.width() - 24)
        p.drawText(QtCore.QRectF(x, caja.y(), ancho_tit, h), Qt.AlignVCenter | Qt.AlignLeft,
                   fm.elidedText(titulo, Qt.ElideRight, ancho_tit))
        x += ancho_tit
        resto = max(0.0, caja.right() - x - 10)
        if resto > 10:
            p.setFont(f2)
            p.setPen(QtGui.QColor("#d8d7d0"))
            p.drawText(QtCore.QRectF(x, caja.y(), resto, h), Qt.AlignVCenter | Qt.AlignLeft,
                       fm2.elidedText(detalle, Qt.ElideRight, resto))
        if badge:
            texto, col = badge
            rb = QtCore.QRectF(r.right() - 8 - bw, r.y() + 8, bw, h)
            p.setPen(Qt.NoPen)
            p.setBrush(QtGui.QColor(col))
            p.drawRoundedRect(rb, h / 2, h / 2)
            p.setFont(fb)
            p.setPen(color_texto_sobre(col))
            p.drawText(rb, Qt.AlignCenter, texto)
        p.setFont(self.font())

    def mouseDoubleClickEvent(self, ev):
        self.doble_clic.emit(self.cam)
        super().mouseDoubleClickEvent(ev)


class Mosaico(QtWidgets.QWidget):
    """Cuadrícula de recuadros: 1x1, 2x1 o 2x2 según el número de cámaras; doble clic amplía uno."""

    def __init__(self):
        super().__init__()
        self.grid = QtWidgets.QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        self.recuadros = [Recuadro(i) for i in range(4)]
        for rc in self.recuadros:
            rc.doble_clic.connect(self._alternar_foco)
        self.n = 4
        self.foco = None
        self._acomodar()

    def set_n(self, n):
        n = max(1, min(4, n))
        if n != self.n:
            self.n = n
            if self.foco is not None and self.foco >= n:
                self.foco = None
            self._acomodar()

    def _alternar_foco(self, cam):
        self.foco = None if self.foco is not None else cam
        self._acomodar()

    def _acomodar(self):
        for rc in self.recuadros:
            self.grid.removeWidget(rc)
            rc.hide()
            rc.ampliado = False
        for i in range(2):
            self.grid.setRowStretch(i, 0)
            self.grid.setColumnStretch(i, 0)
        if self.foco is not None:
            rc = self.recuadros[self.foco]
            rc.ampliado = True
            self.grid.addWidget(rc, 0, 0)
            rc.show()
            self.grid.setRowStretch(0, 1)
            self.grid.setColumnStretch(0, 1)
            return
        pos = [(0, 0)] if self.n == 1 else ([(0, 0), (0, 1)] if self.n == 2 else [(0, 0), (0, 1), (1, 0), (1, 1)])
        for i in range(self.n):
            self.grid.addWidget(self.recuadros[i], *pos[i])
            self.recuadros[i].show()
        for i in range(1 if self.n <= 2 else 2):
            self.grid.setRowStretch(i, 1)
        for i in range(1 if self.n == 1 else 2):
            self.grid.setColumnStretch(i, 1)

    def visibles(self):
        return [rc for rc in self.recuadros if rc.isVisible()]


def _scroll(widget, ancho=None):
    sc = QtWidgets.QScrollArea()
    sc.setWidgetResizable(True)
    sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    sc.setFrameShape(QtWidgets.QFrame.NoFrame)
    if ancho:
        sc.setFixedWidth(ancho)
    sc.setWidget(widget)
    return sc


def _contenedor():
    w = QtWidgets.QWidget()
    w.setObjectName("transparente")
    return w


# ----------------------------------------------------------------------------- pestaña Semáforo
class PestanaSemaforo(QtWidgets.QWidget):
    """El cruce ahora: dibujo con luces y vehículos, quién tiene verde, quién espera."""

    def __init__(self, ventana):
        super().__init__()
        self.v = ventana
        ext = QtWidgets.QVBoxLayout(self)
        ext.setContentsMargins(0, 14, 0, 0)
        cont = _contenedor()
        ext.addWidget(_scroll(cont))
        raiz = QtWidgets.QVBoxLayout(cont)
        raiz.setContentsMargins(0, 0, 8, 4)
        raiz.setSpacing(14)

        arriba = QtWidgets.QWidget()
        arriba.setObjectName("transparente")
        arriba.setMinimumHeight(470)
        la = QtWidgets.QHBoxLayout(arriba)
        la.setContentsMargins(0, 0, 0, 0)
        la.setSpacing(14)
        tc, lc, self.lbl_cruce = tarjeta("El cruce ahora", "Norte arriba · la flecha marca quién avanza")
        self.cruce = S.Cruce()
        lc.addWidget(self.cruce, 1)
        la.addWidget(tc, 1)

        der = QtWidgets.QWidget()
        der.setObjectName("transparente")
        der.setFixedWidth(370)
        ld = QtWidgets.QVBoxLayout(der)
        ld.setContentsMargins(0, 0, 0, 0)
        ld.setSpacing(14)
        self.t_verde, lv, _ = tarjeta("Ahora tienen luz verde")
        self.lbl_verde = etiqueta("–", "grande")
        self.lbl_verde.setWordWrap(True)
        lv.addWidget(self.lbl_verde)
        self.lbl_via = etiqueta("", "sub")
        self.lbl_via.setWordWrap(True)
        lv.addWidget(self.lbl_via)
        self.barra = S.Progreso(8)
        lv.addWidget(self.barra)
        self.lbl_tiempo = etiqueta("", "valor")
        self.lbl_tiempo.setWordWrap(True)
        lv.addWidget(self.lbl_tiempo)
        self.lbl_revisa = etiqueta("", "muted")
        self.lbl_revisa.setWordWrap(True)
        lv.addWidget(self.lbl_revisa)
        sep = QtWidgets.QFrame()
        sep.setObjectName("separador")
        sep.setFixedHeight(1)
        lv.addWidget(sep)
        # quién decide las luces (agente RL / tiempos fijos), en palabras simples
        fila = QtWidgets.QHBoxLayout()
        fila.setSpacing(8)
        self.punto_decide = Punto(T.T3, 10)
        fila.addWidget(self.punto_decide, 0, Qt.AlignVCenter)
        self.lbl_decide = etiqueta("–", "valor-grande")
        fila.addWidget(self.lbl_decide, 1)
        lv.addLayout(fila)
        self.lbl_decide_txt = etiqueta("", "muted")
        self.lbl_decide_txt.setWordWrap(True)
        lv.addWidget(self.lbl_decide_txt)
        ld.addWidget(self.t_verde)

        tr, lr, _ = tarjeta("Esperando en rojo")
        self.filas_rojo = S.FilasCalles("Ninguna calle está en rojo ahora.")
        lr.addWidget(self.filas_rojo)
        self.lbl_rojo_max = etiqueta("", "muted")
        self.lbl_rojo_max.setWordWrap(True)
        lr.addWidget(self.lbl_rojo_max)
        ld.addWidget(tr)
        ld.addStretch(1)
        la.addWidget(der)
        raiz.addWidget(arriba, 1)

        # datos del día
        fk = QtWidgets.QHBoxLayout()
        fk.setSpacing(14)
        self.k_hoy = Kpi("Pasaron hoy", "vehículos desde las 00:00")
        self.k_hora = Kpi("En la última hora", "vehículos")
        self.k_ahora = Kpi("En las calles ahora", "vehículos que ven las 4 cámaras")
        self.k_verde = Kpi("Duración media del verde", "últimos 15 minutos")
        for k in (self.k_hoy, self.k_hora, self.k_ahora, self.k_verde):
            fk.addWidget(k, 1)
        raiz.addLayout(fk)
        ft = QtWidgets.QFrame()
        ft.setObjectName("kpi")
        lt = QtWidgets.QHBoxLayout(ft)
        lt.setContentsMargins(14, 10, 14, 10)
        lt.setSpacing(18)
        lt.addWidget(etiqueta("Hoy por tipo de vehículo", "sub"))
        self.lbl_tipos = []
        for c in CATS:
            lbl = QtWidgets.QLabel()
            lbl.setTextFormat(Qt.RichText)
            lt.addWidget(lbl)
            self.lbl_tipos.append((c, lbl))
        lt.addStretch(1)
        raiz.addWidget(ft)

        # modo avanzado
        self.panel_avanzado = S.PanelAvanzado()
        self.panel_avanzado.hide()
        raiz.addWidget(self.panel_avanzado)

    def set_avanzado(self, on):
        self.panel_avanzado.setVisible(on)
        poner_texto(self.lbl_cruce, "Norte arriba · la flecha marca quién avanza · junto a cada calle, su cámara"
                    if on else "Norte arriba · la flecha marca quién avanza")

    def actualizar(self, sem, info, calles, avanzado):
        """calles: calle -> {"cam", "n", "conectada"} (vehículos en cada calle ahora)."""
        # dibujo
        info_cruce = {c: (calles[c]["cam"], calles[c]["n"], info["rojo"].get(c)) for c in S.CALLES}
        if info["fresco"] and info["luces"]:
            aviso, atenuado = "", False
        elif not info["hay"]:
            aviso, atenuado = "El semáforo no está enviando sus luces", True
        else:
            aviso, atenuado = info["texto"], True
        if not self.v.pi_ok:
            aviso = "Sin conexión con la Raspberry"
        self.cruce.set(info["luces"], info_cruce, aviso, atenuado, avanzado)

        # tarjeta de verde
        tv = self.t_verde.titulo
        if not info["fresco"]:
            poner_texto(tv, "Semáforo")
            poner_texto(self.lbl_verde, "Sin datos" if self.v.pi_ok else "Sin conexión")
            poner_color(self.lbl_verde, T.T3)
            poner_texto(self.lbl_via, ("La Raspberry no está enviando el estado del semáforo." if not info["hay"]
                                       else info["explicacion"]) if self.v.pi_ok else
                        "No llegan datos de la Raspberry. Revisa que esté encendida y en la misma red.")
            self.barra.setVisible(False)
            poner_texto(self.lbl_tiempo, "")
            poner_texto(self.lbl_revisa, "")
        elif info["etapa"] != "verde":
            self.barra.setVisible(True)
            poner_texto(tv, "Cambiando de luz")
            poner_texto(self.lbl_verde, "Pasa a: " + S.nombres_calles(info["fase_calles"]))
            poner_color(self.lbl_verde, T.AMBAR)
            poner_texto(self.lbl_via, S.vias_de(info["fase_calles"]))
            self.barra.set(1.0, T.AMBAR)
            poner_texto(self.lbl_tiempo, "Ámbar y unos segundos de despeje")
            poner_texto(self.lbl_revisa, "Luego tendrán luz verde.")
        else:
            self.barra.setVisible(True)
            verdes = info["verdes"] or info["fase_calles"]
            poner_texto(tv, "Ahora tienen luz verde")
            poner_texto(self.lbl_verde, S.nombres_calles(verdes))
            poner_color(self.lbl_verde, T.VERDE)
            poner_texto(self.lbl_via, S.vias_de(verdes))
            prox = int(info["prox"] or 0)
            paso = max(1, int(info["decision"].get("paso_s") or 10))
            self.barra.set(1 - prox / paso, T.VERDE)
            poner_texto(self.lbl_tiempo, f"Verde desde hace {info['t_fase']} s")
            extra = ""
            if info["verde_max"] and info["t_fase"] is not None:
                extra = f" Como máximo {max(0, info['verde_max'] - info['t_fase'])} s más."
            poner_texto(self.lbl_revisa, f"En {prox} s el semáforo decide si cambia." + extra)

        # calles en rojo
        filas = []
        if info["fresco"]:
            for c in S.CALLES:
                if info["luces"].get(c) == "R":
                    n = calles[c]["n"]
                    rojo = info["rojo"].get(c)
                    filas.append((T.ROJO, S.NOMBRE_CALLE[c],
                                  S.VIA[c] + (f" · en rojo hace {rojo} s" if rojo else ""),
                                  "–" if n is None else f"{int(round(n))} veh.", None, None))
        self.filas_rojo.set(filas, "Ninguna calle está en rojo ahora." if info["fresco"] else "Sin datos del semáforo.")
        poner_texto(self.lbl_rojo_max, f"Regla de seguridad: rojo máximo de {info['rojo_max']} s por calle."
                    if (info["fresco"] and info["rojo_max"]) else "")

        # quién decide
        if info["fresco"]:
            tit, txt = S.CONTROL_SIMPLE.get(info["control"], (info["texto"], info["explicacion"]))
            self.punto_decide.set_color(info["color"])
            poner_texto(self.lbl_decide, tit)
            poner_texto(self.lbl_decide_txt, txt)
        else:
            self.punto_decide.set_color(T.T3)
            poner_texto(self.lbl_decide, "Sin datos")
            poner_texto(self.lbl_decide_txt, "Cuando llegue el estado del semáforo verás aquí si se está "
                                             "ajustando solo o usa tiempos fijos.")

        # en las calles ahora y verde medio
        ns = [calles[c]["n"] for c in S.CALLES if calles[c]["n"] is not None]
        self.k_ahora.set(sum(ns) if ns else None)
        vm = S.verde_promedio((sem or {}).get("historia"))
        self.k_verde.set(f"{int(round(vm))} s" if vm else "–")

        if avanzado:
            self.panel_avanzado.actualizar(sem, info)

    def set_kpis(self, hoy, hora, cats):
        self.k_hoy.set(hoy)
        self.k_hora.set(hora)
        for c, lbl in self.lbl_tipos:
            v = (cats or {}).get(c)
            html = (f"<span style='color:{nucleo.COLORES.get(c, T.T3)}; font-size:12pt'>■</span> "
                    f"<span style='color:{T.T2}'>{CAT_PLURAL[c]}</span> <b>{fmt_n(v)}</b>")
            poner_texto(lbl, html)


# ----------------------------------------------------------------------------- pestaña Cámaras
class PestanaCamaras(QtWidgets.QWidget):
    def __init__(self, ventana):
        super().__init__()
        self.v = ventana
        raiz = QtWidgets.QHBoxLayout(self)
        raiz.setContentsMargins(0, 14, 0, 0)
        raiz.setSpacing(14)

        tv, lv, self.lbl_sub = tarjeta("Cámaras en vivo", "doble clic en una cámara para verla en grande")
        self.mosaico = Mosaico()
        lv.addWidget(self.mosaico, 1)
        raiz.addWidget(tv, 1)

        panel = _contenedor()
        lp = QtWidgets.QVBoxLayout(panel)
        lp.setContentsMargins(0, 0, 8, 0)
        lp.setSpacing(14)

        ts, ls, _ = tarjeta("Semáforo ahora")
        self.lbl_pasan = etiqueta("–", "grande-2")
        self.lbl_pasan.setWordWrap(True)
        ls.addWidget(self.lbl_pasan)
        self.barra = S.Progreso(6)
        ls.addWidget(self.barra)
        self.lbl_revisa = etiqueta("", "muted")
        self.lbl_revisa.setWordWrap(True)
        ls.addWidget(self.lbl_revisa)
        self.filas = S.FilasCalles()
        ls.addWidget(self.filas)
        lp.addWidget(ts)

        # modo avanzado
        self.t_av, la, _ = tarjeta("Video y YOLO")
        rej2 = QtWidgets.QGridLayout()
        rej2.setSpacing(10)
        self.m_yolo = MiniDato("YOLO (total)")
        self.m_cps = MiniDato("Cuadros de video")
        self.m_kbps = MiniDato("Video recibido")
        self.m_ret = MiniDato("Retraso del video")
        for k, m in enumerate((self.m_yolo, self.m_cps, self.m_kbps, self.m_ret)):
            rej2.addWidget(m, k // 2, k % 2)
        la.addLayout(rej2)
        self.btn_video = QtWidgets.QPushButton("Pausar video")
        self.btn_video.setCheckable(True)
        self.btn_video.toggled.connect(self.v.alternar_video)
        la.addWidget(self.btn_video)
        nota = etiqueta("En cada caja: <b>#N</b> = ID del seguimiento (ByteTrack) y el número final = "
                        "<b>confianza de YOLO</b> (0 a 1). Sin #N: vehículo aún sin confirmar. "
                        "El video se muestra con un pequeño retraso para mover las cajas con suavidad.", "muted")
        nota.setWordWrap(True)
        la.addWidget(nota)
        self.t_av.hide()
        lp.addWidget(self.t_av)

        th, lh, self.lbl_hoy = tarjeta("Pasaron hoy por calle", "")
        self.barras_hoy = BarrasH("Todavía no hay datos de hoy.")
        lh.addWidget(self.barras_hoy)
        lp.addWidget(th)

        tl, ll, _ = tarjeta("Colores de las cajas")
        rej = QtWidgets.QGridLayout()
        rej.setHorizontalSpacing(16)
        rej.setVerticalSpacing(6)
        for i, c in enumerate(CATS):
            lbl = QtWidgets.QLabel(f"<span style='color:{nucleo.COLORES.get(c)}; font-size:13pt'>■</span>&nbsp; "
                                   f"{CAT_SINGULAR[c]}")
            lbl.setTextFormat(Qt.RichText)
            rej.addWidget(lbl, i // 2, i % 2)
        ll.addLayout(rej)
        self.lbl_leyenda = etiqueta("Cada caja es un vehículo que la cámara detectó.", "muted")
        self.lbl_leyenda.setWordWrap(True)
        ll.addWidget(self.lbl_leyenda)
        lp.addWidget(tl)

        lp.addStretch(1)
        raiz.addWidget(_scroll(panel, 340))

    def set_avanzado(self, on):
        self.t_av.setVisible(on)
        poner_texto(self.lbl_leyenda, "Cada caja es un vehículo que la cámara detectó." if not on else
                    "Modo avanzado: las cajas muestran el ID y la confianza de YOLO (0 a 1).")
        for rc in self.mosaico.recuadros:
            rc.avanzado = on
            rc.update()

    def actualizar_semaforo(self, info, calles):
        self.barra.setVisible(info["fresco"])
        if info["fresco"] and info["etapa"] == "verde":
            poner_texto(self.lbl_pasan, "Pasan: " + S.nombres_calles(info["verdes"] or info["fase_calles"]))
            poner_color(self.lbl_pasan, T.VERDE)
            prox = int(info["prox"] or 0)
            paso = max(1, int(info["decision"].get("paso_s") or 10))
            self.barra.set(1 - prox / paso, T.VERDE)
            poner_texto(self.lbl_revisa, f"Verde desde hace {info['t_fase']} s · en {prox} s decide si cambia")
        elif info["fresco"]:
            poner_texto(self.lbl_pasan, "Cambiando a: " + S.nombres_calles(info["fase_calles"]))
            poner_color(self.lbl_pasan, T.AMBAR)
            self.barra.set(1.0, T.AMBAR)
            poner_texto(self.lbl_revisa, "Ámbar y despeje; luego verde")
        else:
            poner_texto(self.lbl_pasan, "Sin datos del semáforo")
            poner_color(self.lbl_pasan, T.T3)
            self.barra.setVisible(False)
            poner_texto(self.lbl_revisa, "Se muestran los vehículos que ven las cámaras.")
        filas = []
        for c in S.CALLES:
            luz = info["luces"].get(c) if info["fresco"] else None
            estado, col = {"V": ("SIGA", T.VERDE), "A": ("ATENCIÓN", T.AMBAR), "R": ("PARE", T.ROJO)}.get(luz, (None, T.T3))
            n = calles[c]["n"]
            det = S.VIA[c] if calles[c]["conectada"] else "cámara sin señal"
            filas.append((col, S.NOMBRE_CALLE[c], det, "–" if n is None else str(int(round(n))), estado, col))
        self.filas.set(filas)

    def set_hoy(self, por_calle, total):
        filas = []
        for c in S.CALLES:
            v = por_calle.get(c)
            if v is None:
                continue
            pct = f"{100 * v / total:.0f} % del total" if total else ""
            filas.append((S.NOMBRE_CALLE[c], v, fmt_n(v), f"{S.VIA[c]} · {pct}"))
        self.barras_hoy.set(filas)
        poner_texto(self.lbl_hoy, f"{fmt_n(total)} en total" if total else "")


# ----------------------------------------------------------------------------- pestaña Historial
RANGOS_HIST = [("hoy", "Hoy"), ("ayer", "Ayer"), ("semana", "Esta semana"), ("mes", "Este mes")]


def _calcular_historial(rec, clave, calle_de):
    """(En otro hilo) Pide el historial del periodo y lo resume para la pestaña."""
    ahora = time.time()
    hoy = datetime.date.today()
    hoy0 = medianoche(hoy)
    if clave == "hoy":
        desde, hasta, por = hoy0, None, "hora"
    elif clave == "ayer":
        desde, hasta, por = medianoche(hoy - datetime.timedelta(days=1)), hoy0, "hora"
    elif clave == "semana":
        desde, hasta, por = medianoche(hoy - datetime.timedelta(days=hoy.weekday())), None, "dia"
    else:
        desde, hasta, por = medianoche(hoy.replace(day=1)), None, "dia"
    if hasta is None:
        fin = (int(ahora) // 3600 + 1) * 3600
        h = rec.historial((fin - desde) / 3600, 3600)
        hasta_real = ahora
    else:
        try:
            h = rec.historial((hasta - desde) / 3600, 3600, hasta=hasta)
        except TypeError:                     # núcleo viejo sin 'hasta': se filtra a mano
            h = rec.historial((int(ahora) // 3600 + 1 - desde // 3600), 3600)
        hasta_real = hasta
    ts = h.get("ts") or []
    camaras = h.get("camaras") or {}
    nombres = list(camaras)
    calles_cam = [calle_de(n, i) for i, n in enumerate(nombres)]
    idx = [i for i, t in enumerate(ts) if desde <= t < hasta_real]

    # serie por hora: total de todas las cámaras (None = sin datos)
    por_hora = []
    for i in idx:
        vals = [camaras[n]["flujo"][i] for n in nombres if i < len(camaras[n].get("flujo") or [])]
        vals = [v for v in vals if v is not None]
        por_hora.append((ts[i], sum(vals) if vals else None,
                         [camaras[n]["flujo"][i] if i < len(camaras[n].get("flujo") or []) else None for n in nombres]))
    total = sum(v for _, v, _ in por_hora if v)

    if por == "hora":
        barras, etiquetas, actual = [], [], None
        dia = datetime.date.fromtimestamp(desde)
        mapa = {datetime.datetime.fromtimestamp(t).hour: v for t, v, _ in por_hora}
        for hh in range(24):
            barras.append((mapa.get(hh), f"{fecha_txt(dia)} · {hora_txt(hh)}"))
            etiquetas.append(str(hh))
        if clave == "hoy":
            actual = datetime.datetime.now().hour
        completos = [(hh, v) for hh, (v, _) in enumerate(barras) if v is not None and hh != actual]
        pico = max(completos + ([(actual, barras[actual][0])] if actual is not None and barras[actual][0] else []),
                   key=lambda x: x[1], default=None)
        valle = min(completos, key=lambda x: x[1], default=None)
        pico_txt = ("Hora más cargada", hora_txt(pico[0]), f"{fmt_n(pico[1])} vehículos") if pico else \
            ("Hora más cargada", "–", "")
        valle_txt = ("Hora más tranquila", hora_txt(valle[0]), f"{fmt_n(valle[1])} vehículos") if valle else \
            ("Hora más tranquila", "–", "")
    else:
        dias = {}
        for t, v, _ in por_hora:
            d = datetime.date.fromtimestamp(t)
            if v is not None:
                dias[d] = (dias.get(d) or 0) + v
            else:
                dias.setdefault(d, None)
        d0 = datetime.date.fromtimestamp(desde)
        lista = [d0 + datetime.timedelta(days=k) for k in range((hoy - d0).days + 1)]
        barras = [(dias.get(d), fecha_txt(d, largo=True) + (" (hasta ahora)" if d == hoy else "")) for d in lista]
        etiquetas = [f"{DIAS[d.weekday()]} {d.day}" if clave == "semana" else str(d.day) for d in lista]
        actual = len(lista) - 1
        completos = [(lista[k], v) for k, (v, _) in enumerate(barras) if v is not None and lista[k] != hoy]
        pico = max(completos + ([(hoy, barras[-1][0])] if barras and barras[-1][0] else []),
                   key=lambda x: x[1], default=None)
        valle = min(completos, key=lambda x: x[1], default=None)
        pico_txt = ("Día más cargado", fecha_txt(pico[0]), f"{fmt_n(pico[1])} vehículos") if pico else \
            ("Día más cargado", "–", "")
        valle_txt = ("Día más tranquilo", fecha_txt(valle[0]), f"{fmt_n(valle[1])} vehículos") if valle else \
            ("Día más tranquilo", "–", "Aparece cuando haya al menos un día completo")

    # por calle y por tipo (exactos para el periodo)
    por_calle = {}
    for n, c in zip(nombres, calles_cam):
        v = sum(camaras[n]["flujo"][i] or 0 for i in idx if i < len(camaras[n].get("flujo") or []))
        clave_c = c or n
        por_calle[clave_c] = por_calle.get(clave_c, 0) + v
    cats = dict.fromkeys(CATS, 0)
    for n in nombres:
        for c, v in (camaras[n].get("por_categoria") or {}).items():
            if c in cats:
                cats[c] += v or 0

    # tabla / CSV: una fila por hora
    tabla = []
    for t, v, vals in por_hora:
        d = datetime.datetime.fromtimestamp(t)
        tabla.append([d.strftime("%Y-%m-%d"), f"{d.hour:02d}:00–{(d.hour + 1) % 24:02d}:00"] + vals + [v])
    columnas = ["Fecha", "Hora"] + [(S.NOMBRE_CALLE[c] if c else n) for n, c in zip(nombres, calles_cam)] + ["Total"]
    return {"clave": clave, "por": por, "desde": desde, "barras": barras, "etiquetas": etiquetas,
            "actual": actual, "total": total, "pico": pico_txt, "valle": valle_txt, "por_calle": por_calle,
            "cats": cats, "tabla": tabla, "columnas": columnas, "hay_datos": any(v for v, _ in barras)}


class PestanaHistorial(QtWidgets.QWidget):
    def __init__(self, ventana):
        super().__init__()
        self.v = ventana
        self.clave = "hoy"
        self.datos = None
        self._pedido = 0
        self.t_hist = 0.0

        ext = QtWidgets.QVBoxLayout(self)
        ext.setContentsMargins(0, 14, 0, 0)
        ext.setSpacing(14)

        ctr = QtWidgets.QHBoxLayout()
        ctr.setSpacing(6)
        self.grupo = QtWidgets.QButtonGroup(self)
        self.botones = {}
        for clave, txt in RANGOS_HIST:
            b = QtWidgets.QPushButton(txt)
            b.setCheckable(True)
            b.setChecked(clave == "hoy")
            b.setProperty("rol", "segmento")
            b.clicked.connect(lambda _=False, k=clave: self.cambiar_rango(k))
            self.grupo.addButton(b)
            self.botones[clave] = b
            ctr.addWidget(b)
        ctr.addStretch(1)
        self.lbl_act = etiqueta("", "muted")
        ctr.addWidget(self.lbl_act)
        ctr.addSpacing(8)
        self.btn_tabla = QtWidgets.QPushButton("Ver tabla por hora")
        self.btn_tabla.setCheckable(True)
        self.btn_tabla.toggled.connect(self.alternar_tabla)
        self.btn_tabla.hide()
        ctr.addWidget(self.btn_tabla)
        self.btn_crudo = QtWidgets.QPushButton("CSV por minuto…")
        self.btn_crudo.setToolTip("Datos crudos por minuto y cámara (flujo, ocupación, máximo)")
        self.btn_crudo.clicked.connect(self.exportar_crudo)
        self.btn_crudo.hide()
        ctr.addWidget(self.btn_crudo)
        self.btn_excel = QtWidgets.QPushButton("Descargar para Excel")
        self.btn_excel.setProperty("rol", "primario")
        self.btn_excel.setToolTip("Guarda una tabla con los vehículos por hora y por calle (se abre en Excel)")
        self.btn_excel.clicked.connect(self.exportar_excel)
        ctr.addWidget(self.btn_excel)
        ext.addLayout(ctr)
        cuerpo = _contenedor()
        ext.addWidget(_scroll(cuerpo), 1)
        ext = QtWidgets.QVBoxLayout(cuerpo)          # el resto va dentro del área desplazable
        ext.setContentsMargins(0, 0, 8, 4)
        ext.setSpacing(14)

        fk = QtWidgets.QHBoxLayout()
        fk.setSpacing(14)
        self.k_total = Kpi("Vehículos en total", "")
        self.k_pico = Kpi("Hora más cargada", "")
        self.k_calle = Kpi("Calle con más tráfico", "")
        self.k_valle = Kpi("Hora más tranquila", "")
        for k in (self.k_total, self.k_pico, self.k_calle, self.k_valle):
            fk.addWidget(k, 1)
        ext.addLayout(fk)

        zona = _contenedor()
        zona.setMinimumHeight(470)
        medio = QtWidgets.QHBoxLayout(zona)
        medio.setContentsMargins(0, 0, 0, 0)
        medio.setSpacing(14)
        self.t_graf, lg, self.lbl_graf_sub = tarjeta("Vehículos por hora", "")
        tg = self.t_graf
        self.grafico = GraficoBarras()
        lg.addWidget(self.grafico, 1)
        self.lbl_nota = etiqueta("Pasa el cursor sobre una barra para ver el número exacto.", "muted")
        lg.addWidget(self.lbl_nota)
        medio.addWidget(tg, 1)

        der = _contenedor()
        der.setFixedWidth(380)
        ld = QtWidgets.QVBoxLayout(der)
        ld.setContentsMargins(0, 0, 0, 0)
        ld.setSpacing(14)
        tc, lc, _ = tarjeta("Por calle")
        self.barras_calle = BarrasH()
        lc.addWidget(self.barras_calle)
        ld.addWidget(tc)
        tt, lt, _ = tarjeta("Por tipo de vehículo")
        self.barras_tipo = BarrasH()
        lt.addWidget(self.barras_tipo)
        ld.addWidget(tt)
        nota = etiqueta("Cada vehículo se cuenta una vez, cuando la cámara lo detecta y lo sigue.", "muted")
        nota.setWordWrap(True)
        ld.addWidget(nota)
        ld.addStretch(1)
        medio.addWidget(der)
        ext.addWidget(zona, 1)

        self.t_tabla, ltb, _ = tarjeta("Vehículos por hora")
        self.tabla = QtWidgets.QTableWidget()
        self.tabla.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.tabla.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.tabla.verticalHeader().hide()
        self.tabla.setAlternatingRowColors(True)
        self.tabla.setShowGrid(False)
        self.tabla.setMinimumHeight(320)
        ltb.addWidget(self.tabla)
        self.t_tabla.hide()
        ext.addWidget(self.t_tabla, 1)

    def set_avanzado(self, on):
        self.btn_tabla.setVisible(on)
        self.btn_crudo.setVisible(on)
        if not on and self.btn_tabla.isChecked():
            self.btn_tabla.setChecked(False)

    def cambiar_rango(self, clave):
        self.clave = clave
        self.botones[clave].setChecked(True)
        self.pedir()

    def alternar_tabla(self, visible):
        self.t_tabla.setVisible(visible)
        self.btn_tabla.setText("Ocultar tabla" if visible else "Ver tabla por hora")
        if visible and self.datos:
            self._llenar_tabla()

    def pedir(self):
        rec = self.v.receptor
        if rec is None:
            return
        self._pedido += 1
        n = self._pedido
        self.lbl_act.setText("Cargando…")
        en_fondo(_calcular_historial, lambda r, e: self._recibido(n, r, e), rec, self.clave, self.v.calle_de)

    def _recibido(self, n, r, err):
        if n != self._pedido:
            return                           # llegó tarde: ya se pidió otro rango
        if err is not None:
            self.lbl_act.setText("No se pudo leer el historial")
            print("historial:", repr(err), file=sys.stderr)
            return
        self.datos = r
        self.t_hist = time.time()
        self.lbl_act.setText("Actualizado " + time.strftime("%H:%M"))
        self.pintar()

    def pintar(self):
        d = self.datos
        if not d:
            return
        hoy = datetime.date.today()
        desde = datetime.date.fromtimestamp(d["desde"])
        detalle = {"hoy": f"hoy hasta las {time.strftime('%H:%M')}", "ayer": f"el {fecha_txt(desde, True)}",
                   "semana": f"desde el {fecha_txt(desde, True)}",
                   "mes": f"desde el 1 de {MESES[desde.month - 1]}"}[d["clave"]]
        self.k_total.set(d["total"] if d["hay_datos"] else "–", "vehículos " + detalle)
        tit, val, det = d["pico"]
        self.k_pico.set(val, det, titulo=tit)
        tit, val, det = d["valle"]
        self.k_valle.set(val, det, titulo=tit)
        pc = d["por_calle"]
        tot = sum(pc.values())
        if tot:
            top = max(pc, key=pc.get)
            nombre = S.NOMBRE_CALLE.get(top, top)
            self.k_calle.set(nombre, f"{100 * pc[top] / tot:.0f} % del total · {S.VIA.get(top, '')}".rstrip(" ·"))
        else:
            self.k_calle.set("–", "")
        poner_texto(self.t_graf.titulo, "Vehículos por hora" if d["por"] == "hora" else "Vehículos por día")
        poner_texto(self.lbl_graf_sub, {"hoy": f"hoy, {fecha_txt(hoy, True)}", "ayer": fecha_txt(desde, True),
                                        "semana": f"desde el {fecha_txt(desde)}",
                                        "mes": f"{MESES[desde.month - 1]} {desde.year}"}[d["clave"]])
        self.grafico.set(d["barras"], d["etiquetas"], d["actual"])
        poner_texto(self.lbl_nota, "Pasa el cursor sobre una barra para ver el número exacto."
                    + (" La barra más clara es el periodo en curso (todavía suma)." if d["clave"] != "ayer" else ""))
        filas = []
        for c in list(S.CALLES) + [k for k in pc if k not in S.CALLES]:
            if c in pc:
                pct = f"{100 * pc[c] / tot:.0f} %" if tot else ""
                filas.append((S.NOMBRE_CALLE.get(c, c), pc[c], fmt_n(pc[c]), f"{S.VIA.get(c, '')} · {pct}"))
        self.barras_calle.set(filas)
        tc = sum(d["cats"].values())
        self.barras_tipo.set([(CAT_PLURAL[c], d["cats"][c], fmt_n(d["cats"][c]),
                               f"{100 * d['cats'][c] / tc:.0f} % del total" if tc else "") for c in CATS])
        if self.btn_tabla.isChecked():
            self._llenar_tabla()

    def _llenar_tabla(self):
        d = self.datos
        self.tabla.setUpdatesEnabled(False)
        self.tabla.clear()
        self.tabla.setColumnCount(len(d["columnas"]))
        self.tabla.setHorizontalHeaderLabels(d["columnas"])
        filas = list(reversed(d["tabla"]))
        self.tabla.setRowCount(len(filas))
        for r, fila in enumerate(filas):
            for c, v in enumerate(fila):
                it = QtWidgets.QTableWidgetItem(v if isinstance(v, str) else ("–" if v is None else fmt_n(v)))
                if c >= 2:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.tabla.setItem(r, c, it)
        cab = self.tabla.horizontalHeader()
        for j in range(len(d["columnas"])):
            cab.setSectionResizeMode(j, QtWidgets.QHeaderView.ResizeToContents if j < 2 else QtWidgets.QHeaderView.Stretch)
        self.tabla.setUpdatesEnabled(True)

    def exportar_excel(self):
        d = self.datos
        if not d or not d["tabla"]:
            QtWidgets.QMessageBox.information(self, "Descargar", "Todavía no hay datos en este periodo.")
            return
        nombre = f"trafico_{d['clave']}_{time.strftime('%Y%m%d_%H%M')}.csv"
        docs = QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.DocumentsLocation) or AQUI
        ruta, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Guardar tabla para Excel",
                                                        os.path.join(docs, nombre), "CSV para Excel (*.csv)")
        if not ruta:
            return
        try:
            # ';' y BOM: Excel en español lo abre directo con las columnas separadas y tildes bien
            with open(ruta, "w", encoding="utf-8-sig", newline="") as f:
                f.write(";".join(d["columnas"]) + "\r\n")
                for fila in d["tabla"]:
                    f.write(";".join("" if v is None else str(v) for v in fila) + "\r\n")
                tot = ["TOTAL", ""] + [sum((fila[k] or 0) for fila in d["tabla"]) for k in range(2, len(d["columnas"]))]
                f.write(";".join(str(v) for v in tot) + "\r\n")
        except OSError as e:
            QtWidgets.QMessageBox.warning(self, "Descargar", f"No se pudo guardar:\n{e}")
            return
        self.v.statusBar().showMessage(f"Se guardaron {fmt_n(len(d['tabla']))} horas en {ruta}", 8000)

    def exportar_crudo(self):
        rec = self.v.receptor
        if rec is None:
            return
        horas = {"hoy": 24, "ayer": 48, "semana": 24 * 7, "mes": 24 * 31}[self.clave]
        nombre = f"historial_minuto_{time.strftime('%Y%m%d_%H%M')}.csv"
        docs = QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.DocumentsLocation) or AQUI
        ruta, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Exportar historial por minuto",
                                                        os.path.join(docs, nombre), "CSV (*.csv)")
        if not ruta:
            return
        self.btn_crudo.setEnabled(False)

        def listo(filas, err):
            self.btn_crudo.setEnabled(True)
            if err is not None:
                QtWidgets.QMessageBox.warning(self, "Exportar CSV", f"No se pudo exportar:\n{err}")
            else:
                self.v.statusBar().showMessage(f"Se exportaron {fmt_n(filas)} filas a {ruta}", 8000)
        en_fondo(rec.exportar_csv, listo, ruta, float(horas))


# ----------------------------------------------------------------------------- pestaña Sistema (avanzado)
class PestanaSistema(QtWidgets.QWidget):
    """Datos técnicos de la Raspberry, las cámaras y el enlace YOLO -> semáforo."""

    def __init__(self, ventana):
        super().__init__()
        self.v = ventana
        ext = QtWidgets.QVBoxLayout(self)
        ext.setContentsMargins(0, 14, 0, 0)
        cont = _contenedor()
        ext.addWidget(_scroll(cont))
        raiz = QtWidgets.QVBoxLayout(cont)
        raiz.setContentsMargins(0, 0, 8, 0)
        raiz.setSpacing(14)

        fila = QtWidgets.QHBoxLayout()
        fila.setSpacing(14)
        te, le, _ = tarjeta("Raspberry Pi")
        self.f_estado = FilaDato("Estado", con_punto=True)
        self.f_ip = FilaDato("Dirección IP")
        self.f_ultimo = FilaDato("Último dato")
        for f in (self.f_estado, self.f_ip, self.f_ultimo):
            le.addWidget(f)
        rej = QtWidgets.QGridLayout()
        rej.setSpacing(10)
        self.m_temp = MiniDato("Temperatura CPU")
        self.m_yolo = MiniDato("YOLO (todas las cámaras)")
        self.m_kbps = MiniDato("Video recibido")
        self.m_cps = MiniDato("Cuadros de video")
        self.m_ret = MiniDato("Retraso del video")
        self.m_total = MiniDato("Vehículos en imagen")
        for k, m in enumerate((self.m_temp, self.m_yolo, self.m_kbps, self.m_cps, self.m_ret, self.m_total)):
            rej.addWidget(m, k // 3, k % 3)
        le.addLayout(rej)
        nota = etiqueta("Sobre 80 °C la Raspberry baja su velocidad (throttling): usa disipador o ventilador. "
                        "Al arrancar, conteo4.py imprime en la Pi una línea [PI] con avisos (Python de 32 bits, "
                        "escritorio abierto, poca RAM, alimentación).", "muted")
        nota.setWordWrap(True)
        le.addWidget(nota)
        fila.addWidget(te, 1)

        ts, ls, _ = tarjeta("Enlace YOLO → semáforo")
        self.f_sem = FilaDato("Semáforo", con_punto=True)
        self.f_enlace = FilaDato("Conteos al semáforo", con_punto=True)
        self.f_edad = FilaDato("Edad de los conteos")
        self.f_control = FilaDato("Control")
        self.f_atraso = FilaDato("Atraso máximo del reloj")
        for f in (self.f_sem, self.f_enlace, self.f_edad, self.f_control, self.f_atraso):
            ls.addWidget(f)
        self.lbl_motivo = etiqueta("", "muted")
        self.lbl_motivo.setWordWrap(True)
        ls.addWidget(self.lbl_motivo)
        n2 = etiqueta("Se activa en la Pi con <code>rl_zonas.json → \"interfaz\": true</code> y "
                      "<code>semaforo/pi.json → enviar_luces: true</code>. Si no llegan conteos por 15 s, "
                      "el semáforo pasa solo a su ciclo fijo de respaldo.", "muted")
        n2.setWordWrap(True)
        ls.addWidget(n2)
        ls.addStretch(1)
        fila.addWidget(ts, 1)
        raiz.addLayout(fila)

        tc, lc, _ = tarjeta("Cámaras")
        self.tabla = QtWidgets.QTableWidget(0, 7)
        self.tabla.setHorizontalHeaderLabels(["Cámara", "Calle", "Señal", "Análisis/s", "En imagen",
                                              "Por tipo", "Hoy"])
        self.tabla.verticalHeader().hide()
        self.tabla.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.tabla.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self.tabla.setFocusPolicy(Qt.NoFocus)
        self.tabla.setShowGrid(False)
        self.tabla.setAlternatingRowColors(True)
        hh = self.tabla.horizontalHeader()
        hh.setMinimumSectionSize(90)
        for k in range(7):
            hh.setSectionResizeMode(k, QtWidgets.QHeaderView.Stretch if k == 5 else QtWidgets.QHeaderView.ResizeToContents)
        self.tabla.verticalHeader().setDefaultSectionSize(28)
        self.tabla.setMinimumHeight(170)
        lc.addWidget(self.tabla)
        raiz.addWidget(tc)
        raiz.addStretch(1)

    def actualizar(self, est, info):
        v = self.v
        ahora = time.time()
        ultimo = (est or {}).get("ultimo") or {}
        if v.receptor is None:
            self.f_estado.set("receptor reiniciando…", color_punto=T.AMBAR)
        elif v.pi_ok:
            self.f_estado.set("en línea", T.VERDE, T.VERDE)
        else:
            self.f_estado.set("desconectada", T.ROJO, T.ROJO)
        self.f_ip.set((est or {}).get("ip_pi") or "–")
        t_ult = (est or {}).get("t_ultimo") or 0
        self.f_ultimo.set(hace(ahora - t_ult) if t_ult else "–")
        temp = ultimo.get("temp")
        if temp is not None:
            self.m_temp.set(f"{fmt_n(float(temp))} °C" + ("  ¡alta!" if temp >= 80 else ""),
                            T.ROJO if temp >= 80 else (T.AMBAR if temp >= 75 else None))
        else:
            self.m_temp.set("–")
        fps = ultimo.get("fps")
        self.m_yolo.set(f"{fmt_n(float(fps))} análisis/s" if fps is not None else "–")
        kbps = float((est or {}).get("video_kbps") or 0)
        cps = float((est or {}).get("cuadros_por_s") or 0)
        self.m_kbps.set(f"{fmt_n(kbps, 0) if kbps >= 100 else fmt_n(kbps)} kbps" if v.video_activo else "en pausa")
        self.m_cps.set(f"{fmt_n(cps)} /s" if v.video_activo else "en pausa")
        ret = (est or {}).get("retraso")
        self.m_ret.set(f"{fmt_n(float(ret))} s" if ret else "–")
        self.m_total.set(fmt_n(ultimo.get("total")) if v.pi_ok else "–")

        # semáforo
        if not info["hay"]:
            self.f_sem.set("no envía su estado", T.T3, T.T3)
        else:
            self.f_sem.set(info["texto"], info["color"], info["color"])
        if info["hay"] and info["conectado"]:
            self.f_enlace.set("enviando" if info["enviando"] else "detenido", T.VERDE if info["enviando"] else T.ROJO,
                              T.VERDE if info["enviando"] else T.ROJO)
        else:
            self.f_enlace.set("–", None, T.T3)
        self.f_edad.set(f"{info['edad_conteos']} s" if info["edad_conteos"] is not None else "–")
        self.f_control.set(S.CONTROL_TECNICO.get(info["control"], ("–", ""))[0])
        self.f_atraso.set(f"{info['atraso_max']:.3f} s".replace(".", ",") if info["atraso_max"] is not None else "–")
        poner_texto(self.lbl_motivo, f"Motivo: {info['motivo']}" if info["motivo"] else "")

        # cámaras
        cams = ultimo.get("camaras") or []
        nombres = v.nombres_cam or [c.get("nombre", f"Cam{i + 1}") for i, c in enumerate(cams)]
        por_nombre = {c.get("nombre"): c for c in cams}
        self.tabla.setRowCount(len(nombres))
        for r, nom in enumerate(nombres):
            c = por_nombre.get(nom) or {}
            calle = v.calle_de(nom, r)
            conectada = c.get("conectada", True) if c else False
            por = c.get("por_categoria") or {}
            tipos = " · ".join(f"{CAT_SINGULAR.get(k, k)} {n}" for k, n in por.items() if n) or "–"
            hoy = (v.hoy_por_cam or {}).get(nom)
            celdas = [(nom, None), (f"{S.NOMBRE_CALLE[calle]} ({S.VIA[calle]})" if calle else "–", None),
                      ("con señal" if conectada and v.pi_ok else "sin señal", T.VERDE if conectada and v.pi_ok else T.ROJO),
                      (fmt_n(float(c.get("fps") or 0)) if c else "–", None), (fmt_n(c.get("total")) if c else "–", None),
                      (tipos, None), (fmt_n(hoy) if hoy is not None else "–", None)]
            for k, (txt, col) in enumerate(celdas):
                it = self.tabla.item(r, k)
                if it is None:
                    it = QtWidgets.QTableWidgetItem()
                    self.tabla.setItem(r, k, it)
                if it.text() != txt:
                    it.setText(txt)
                it.setForeground(QtGui.QColor(col or T.T1))
                if k in (2, 3, 4, 6):
                    it.setTextAlignment(Qt.AlignCenter)


# ----------------------------------------------------------------------------- pestaña Raspberry (avanzado)
NOMBRE_PROG = {"conteo": "Conteo de vehículos (YOLO)", "semaforo": "Semáforo (agente RL)"}
ARCHIVO_PROG = {"conteo": "conteo4_laptop.py", "semaforo": "semaforo/principal_pi.py"}
COLOR_LOG = {"conteo": "AZUL", "semaforo": "VERDE", "agente": "T3", "prueba": "AMBAR", "sistema": "T3"}
ETIQUETA_LOG = {"conteo": "CONTEO", "semaforo": "SEMÁFORO", "agente": "AGENTE", "prueba": "PRUEBA",
                "sistema": "SISTEMA"}
FILTROS_LOG = [("todos", "Todos"), ("conteo", "Conteo"), ("semaforo", "Semáforo"), ("agente", "Agente"),
               ("prueba", "Pruebas")]
MAX_LINEAS_LOG = 4000
# Opciones normales (las mismas de DEFECTO en raspberry/opciones_pi.py): se muestran mientras el
# agente no está conectado; con él conectado, el formulario muestra las que tiene la Pi.
OPCIONES_NORMALES = {
    "conteo": {"laptop": "auto", "fps_video": 10, "pantalla": False, "camaras": []},
    "semaforo": {"modo": "tiempo_real", "velocidad": 1.0, "sin_hardware": False, "mostrar": False,
                 "duracion": 0, "host": "", "puerto": 0},
}


def estado_programa(e):
    """(texto, color, detalle) del estado de un servicio, en palabras simples."""
    if not e:
        return "Sin datos", T.T3, ""
    if not e.get("instalado"):
        return "No instalado", T.T3, "Ejecuta bash instalar_rl.sh en la Raspberry."
    a, sub = e.get("activo"), e.get("sub") or ""
    if a == "active":
        desde = e.get("desde")
        det = f"desde las {datetime.datetime.fromtimestamp(desde):%H:%M} ({hace(time.time() - desde)})" if desde else ""
        return "Funcionando", T.VERDE, det
    if a == "activating" and sub == "auto-restart":
        return "Se cayó: reiniciándose", T.AMBAR, "systemd lo vuelve a arrancar cada 5 s. Mira los mensajes."
    if a == "activating":
        return "Arrancando…", T.AMBAR, ""
    if a == "deactivating":
        return "Deteniéndose…", T.AMBAR, ""
    if a == "failed":
        return "Falló", T.ROJO, f"Terminó con código {e.get('codigo')}. Mira los mensajes."
    if a == "inactive":
        if e.get("habilitado") and e.get("resultado") == "success":
            return "Terminó", T.T2, "Terminó solo (por ejemplo, la opción «Detener a los N s»)."
        return "Detenido", T.T3, "No arranca solo al encender la Pi." if not e.get("habilitado") else ""
    return a or "?", T.T3, ""


def texto_throttled(v):
    try:
        x = int(str(v), 16)
    except (TypeError, ValueError):
        return "–", None
    if x == 0:
        return "bien", T.VERDE
    if x & 0x1:
        return "¡bajo voltaje ahora! (usa la fuente oficial)", T.ROJO
    if x & 0x4 or x & 0x8:
        return "frenada ahora por temperatura", T.ROJO
    if x & 0x10000:
        return "hubo bajo voltaje desde que encendió", T.AMBAR
    if x & 0xE0000:
        return "se frenó por temperatura desde que encendió", T.AMBAR
    return f"código {v}", T.AMBAR


class ResaltadorLog(QtGui.QSyntaxHighlighter):
    """Colores de los mensajes: hora tenue, programa con su color, errores en rojo y avisos en ámbar.
    Texto plano + resaltador: 4000 líneas se dibujan en ~40 ms (con HTML línea por línea, ~900 ms)."""

    def __init__(self, doc):
        super().__init__(doc)
        self._tema = None
        self._f = {}

    def _formatos(self):
        if self._tema != T.nombre:
            self._tema = T.nombre

            def fmt(color):
                f = QtGui.QTextCharFormat()
                f.setForeground(QtGui.QColor(color))
                return f
            self._f = {"hora": fmt(T.T3), "error": fmt(T.ROJO), "aviso": fmt(T.AMBAR)}
            for p, etq in ETIQUETA_LOG.items():
                self._f[etq] = fmt(getattr(T, COLOR_LOG.get(p, "T3")))
        return self._f

    def highlightBlock(self, texto):
        f = self._formatos()
        self.setFormat(0, 8, f["hora"])
        etq = f.get(texto[9:17].rstrip())
        if etq is not None:
            self.setFormat(9, 8, etq)
        u = texto[18:].upper()
        if "ERROR" in u or "TRACEBACK" in u or "FALL" in u:
            self.setFormat(18, len(texto) - 18, f["error"])
        elif "AVISO" in u or "WARN" in u:
            self.setFormat(18, len(texto) - 18, f["aviso"])


class TarjetaPrograma(QtWidgets.QFrame):
    """Estado, botones y opciones (modos) de un programa de la Pi."""

    def __init__(self, pestana, prog):
        super().__init__()
        self.p, self.prog = pestana, prog
        self.setObjectName("tarjeta")
        self._cargando = False
        self.sucio = False
        self.opc_pi = None                 # opciones que tiene la Pi ahora
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 16)
        lay.setSpacing(10)

        cab = QtWidgets.QHBoxLayout()
        cab.addWidget(etiqueta(NOMBRE_PROG[prog], "h2"))
        cab.addWidget(etiqueta(ARCHIVO_PROG[prog], "muted"), 0, Qt.AlignBottom)
        cab.addStretch(1)
        lay.addLayout(cab)

        fila = QtWidgets.QHBoxLayout()
        fila.setSpacing(8)
        self.punto = Punto(T.T3, 10)
        fila.addWidget(self.punto, 0, Qt.AlignVCenter)
        self.lbl_estado = etiqueta("–", "valor-grande")
        fila.addWidget(self.lbl_estado)
        self.lbl_desde = etiqueta("", "sub")
        fila.addWidget(self.lbl_desde, 0, Qt.AlignVCenter)
        fila.addStretch(1)
        lay.addLayout(fila)
        self.lbl_detalle = etiqueta("", "muted")
        self.lbl_detalle.setWordWrap(True)
        lay.addWidget(self.lbl_detalle)
        self.f_auto = FilaDato("Arranca solo al encender la Pi")
        self.f_rein = FilaDato("Reinicios automáticos (se cayó)")
        lay.addWidget(self.f_auto)
        lay.addWidget(self.f_rein)

        botones = QtWidgets.QHBoxLayout()
        botones.setSpacing(8)
        self.b_iniciar = QtWidgets.QPushButton("Iniciar")
        self.b_iniciar.setProperty("rol", "primario")
        self.b_detener = QtWidgets.QPushButton("Detener")
        self.b_reiniciar = QtWidgets.QPushButton("Reiniciar")
        for b, acc in ((self.b_iniciar, "iniciar"), (self.b_detener, "detener"), (self.b_reiniciar, "reiniciar")):
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, a=acc: self.p.orden_servicio(self.prog, a))
            botones.addWidget(b)
        botones.addStretch(1)
        if prog == "semaforo":
            self.b_probar = QtWidgets.QPushButton("Probar (--probar)")
            self.b_probar.setToolTip("Ejecuta las pruebas internas de principal_pi.py (sin pines ni conteos). "
                                     "No interrumpe al semáforo que está funcionando.")
            self.b_probar.clicked.connect(self.p.probar_semaforo)
            botones.addWidget(self.b_probar)
        lay.addLayout(botones)

        sep = QtWidgets.QFrame()
        sep.setObjectName("separador")
        sep.setFixedHeight(1)
        lay.addWidget(sep)
        lay.addWidget(etiqueta("Modo y opciones", "h2"))

        form = QtWidgets.QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(9)
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        self.form = form
        if prog == "conteo":
            self._form_conteo(form)
        else:
            self._form_semaforo(form)
        self.caja_form = QtWidgets.QWidget()
        self.caja_form.setObjectName("transparente")
        form.setContentsMargins(0, 0, 0, 0)
        self.caja_form.setLayout(form)
        lay.addWidget(self.caja_form)

        self.lbl_cmd = QtWidgets.QLabel("")
        self.lbl_cmd.setObjectName("comando")
        self.lbl_cmd.setWordWrap(True)
        self.lbl_cmd.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.lbl_cmd)
        self.lbl_resp = etiqueta("", "sub")
        self.lbl_resp.setWordWrap(True)
        self.lbl_resp.hide()
        lay.addWidget(self.lbl_resp)

        acc = QtWidgets.QHBoxLayout()
        acc.setSpacing(8)
        self.b_normales = QtWidgets.QPushButton("Opciones normales")
        self.b_normales.setToolTip("Pone en el formulario las opciones de uso normal (no guarda hasta que pulses "
                                   "«Guardar y reiniciar»)")
        self.b_normales.clicked.connect(self.poner_normales)
        self.b_deshacer = QtWidgets.QPushButton("Deshacer cambios")
        self.b_deshacer.clicked.connect(self.deshacer)
        self.b_guardar = QtWidgets.QPushButton("Guardar y reiniciar")
        self.b_guardar.setProperty("rol", "primario")
        self.b_guardar.clicked.connect(lambda: self.p.guardar_opciones(self.prog))
        acc.addWidget(self.b_normales)
        acc.addStretch(1)
        acc.addWidget(self.b_deshacer)
        acc.addWidget(self.b_guardar)
        lay.addLayout(acc)
        lay.addStretch(1)
        self.cargar(OPCIONES_NORMALES[prog])
        self._marcar_sucio(False)

    # ---- formularios
    def _cambio(self, *_):
        if not self._cargando:
            self._marcar_sucio(True)
        self._habilitar_campos()

    def _form_conteo(self, form):
        self.c_laptop = QtWidgets.QComboBox()
        self.c_laptop.addItem("Automático: la Pi encuentra esta laptop", "auto")
        self.c_laptop.addItem("Dirección fija (IP o IP:puerto)", "ip")
        self.c_laptop.addItem("No enviar: solo contar", "no")
        self.e_laptop = QtWidgets.QLineEdit()
        self.e_laptop.setPlaceholderText("192.168.1.33:8000")
        fila = QtWidgets.QHBoxLayout()
        fila.setSpacing(8)
        fila.addWidget(self.c_laptop, 3)
        fila.addWidget(self.e_laptop, 2)
        form.addRow(etiqueta("Enviar datos a", "sub"), fila)
        self.s_fps = QtWidgets.QSpinBox()
        self.s_fps.setRange(1, 30)
        self.s_fps.setSuffix(" cuadros/s por cámara")
        self.s_fps.setToolTip("--fps-video: tope de video que la Pi manda a la laptop. Bájalo a 5-6 si el Wi-Fi va justo.")
        form.addRow(etiqueta("Video a la laptop", "sub"), self.s_fps)
        self.k_pantalla = QtWidgets.QCheckBox("Mostrar el video en la pantalla de la Pi (--pantalla)")
        self.k_pantalla.setToolTip("Solo funciona con el escritorio de la Pi abierto (no por SSH). Gasta CPU.")
        form.addRow(etiqueta("Ventana en la Pi", "sub"), self.k_pantalla)
        self.c_cams = QtWidgets.QComboBox()
        self.c_cams.addItem("Automáticas: las 4 cámaras simuladas de esta laptop", "auto")
        self.c_cams.addItem("Escribirlas (cámaras reales, otra PC, videos…)", "lista")
        form.addRow(etiqueta("Cámaras", "sub"), self.c_cams)
        self.e_cams = []
        ejemplos = ["Cam1=192.168.1.40:8080", "Cam2=rtsp://usuario:clave@192.168.1.41:554/stream2",
                    "Cam3=../videos/prueba_3.mp4", "Cam4=192.168.1.43:8080"]
        for i in range(4):
            e = QtWidgets.QLineEdit()
            e.setPlaceholderText(f"(vacía)   p. ej. {ejemplos[i]}")
            e.textEdited.connect(self._cambio)
            self.e_cams.append(e)
            form.addRow(etiqueta(f"   Cámara {i + 1}", "muted"), e)
        nota = etiqueta("Formato: <code>Nombre=dirección</code> o solo la dirección. Sirve IP:puerto (MJPEG), "
                        "<code>http://…</code>, <code>rtsp://…</code> o un archivo de video en la Pi.", "muted")
        nota.setWordWrap(True)
        form.addRow(nota)
        self.c_laptop.currentIndexChanged.connect(self._cambio_laptop)
        self.e_laptop.textEdited.connect(self._cambio)
        self.s_fps.valueChanged.connect(self._cambio)
        self.k_pantalla.toggled.connect(self._cambio)
        self.c_cams.currentIndexChanged.connect(self._cambio)

    def _cambio_laptop(self, *_):
        if not self._cargando and self.c_laptop.currentData() == "ip" and not self.e_laptop.text().strip():
            self.e_laptop.setText(f"{nucleo.ip_local()}:{self.p.v.puerto}")
        self._cambio()

    def _form_semaforo(self, form):
        self.r_real = QtWidgets.QRadioButton("Tiempo real: el uso normal con YOLO (reloj de 1 s)")
        self.r_lock = QtWidgets.QRadioButton("Lockstep: solo para validar contra SUMO en la PC")
        self.r_lock.setToolTip("La Pi espera cada respuesta de la fuente para reproducir el entrenamiento. "
                               "Con YOLO no funciona: se detiene con error a los 30 s.")
        grupo = QtWidgets.QButtonGroup(self)
        grupo.addButton(self.r_real)
        grupo.addButton(self.r_lock)
        caja = QtWidgets.QVBoxLayout()
        caja.setSpacing(4)
        caja.addWidget(self.r_real)
        caja.addWidget(self.r_lock)
        form.addRow(etiqueta("Modo (--modo)", "sub"), caja)
        self.s_vel = QtWidgets.QDoubleSpinBox()
        self.s_vel.setRange(0.0, 100.0)
        self.s_vel.setDecimals(2)
        self.s_vel.setSingleStep(0.5)
        self.s_vel.setToolTip("--velocidad: segundos del semáforo por segundo real. 1 = reloj real (lo normal). "
                              "0 = sin pausas (solo en lockstep).")
        form.addRow(etiqueta("Velocidad", "sub"), self.s_vel)
        self.k_hw = QtWidgets.QCheckBox("Sin hardware: no mover los LEDs (pines simulados)")
        self.k_mostrar = QtWidgets.QCheckBox("Escribir la luz de cada calle cada segundo (--mostrar)")
        form.addRow(etiqueta("Pines", "sub"), self.k_hw)
        form.addRow(etiqueta("Mensajes", "sub"), self.k_mostrar)
        self.s_dur = QtWidgets.QSpinBox()
        self.s_dur.setRange(0, 7 * 24 * 3600)
        self.s_dur.setSingleStep(60)
        self.s_dur.setSpecialValueText("sin límite")
        self.s_dur.setSuffix(" s")
        self.s_dur.setToolTip("--duracion: el semáforo se detiene solo a los N segundos y NO se reinicia. "
                              "Para pruebas.")
        form.addRow(etiqueta("Detener a los", "sub"), self.s_dur)
        self.e_host = QtWidgets.QLineEdit()
        self.e_host.setPlaceholderText("127.0.0.1 (el de pi.json)")
        self.s_puerto = QtWidgets.QSpinBox()
        self.s_puerto.setRange(0, 65535)
        self.s_puerto.setSpecialValueText("5050 (pi.json)")
        fila = QtWidgets.QHBoxLayout()
        fila.setSpacing(8)
        fila.addWidget(self.e_host, 3)
        fila.addWidget(self.s_puerto, 2)
        form.addRow(etiqueta("Fuente de conteos", "sub"), fila)
        nota = etiqueta("La fuente normal es el conteo de esta misma Pi (127.0.0.1:5050). Cámbiala solo para "
                        "validar con SUMO desde la PC (<code>--host IP_DE_LA_PC</code>).", "muted")
        nota.setWordWrap(True)
        form.addRow(nota)
        for w in (self.r_real, self.r_lock, self.k_hw, self.k_mostrar):
            w.toggled.connect(self._cambio)
        self.s_vel.valueChanged.connect(self._cambio)
        self.s_dur.valueChanged.connect(self._cambio)
        self.e_host.textEdited.connect(self._cambio)
        self.s_puerto.valueChanged.connect(self._cambio)

    def _habilitar_campos(self):
        if self.prog == "conteo":
            self.e_laptop.setEnabled(self.c_laptop.currentData() == "ip")
            lista = self.c_cams.currentData() == "lista"
            for e in self.e_cams:
                e.setEnabled(lista)

    # ---- leer / escribir el formulario
    def cargar(self, opc):
        self._cargando = True
        try:
            if self.prog == "conteo":
                lap = str(opc.get("laptop", "auto"))
                modo = lap if lap in ("auto", "no") else "ip"
                self.c_laptop.setCurrentIndex(self.c_laptop.findData(modo))
                self.e_laptop.setText("" if modo != "ip" else lap)
                self.s_fps.setValue(int(opc.get("fps_video", 10)))
                self.k_pantalla.setChecked(bool(opc.get("pantalla")))
                cams = list(opc.get("camaras") or [])
                self.c_cams.setCurrentIndex(self.c_cams.findData("lista" if cams else "auto"))
                for i, e in enumerate(self.e_cams):
                    e.setText(cams[i] if i < len(cams) else "")
            else:
                (self.r_lock if opc.get("modo") == "lockstep" else self.r_real).setChecked(True)
                self.s_vel.setValue(float(opc.get("velocidad", 1)))
                self.k_hw.setChecked(bool(opc.get("sin_hardware")))
                self.k_mostrar.setChecked(bool(opc.get("mostrar")))
                self.s_dur.setValue(int(opc.get("duracion") or 0))
                self.e_host.setText(str(opc.get("host") or ""))
                self.s_puerto.setValue(int(opc.get("puerto") or 0))
        finally:
            self._cargando = False
        self._habilitar_campos()

    def leer(self):
        if self.prog == "conteo":
            modo = self.c_laptop.currentData()
            lap = self.e_laptop.text().strip() if modo == "ip" else modo
            cams = [e.text().strip() for e in self.e_cams if e.text().strip()] \
                if self.c_cams.currentData() == "lista" else []
            return {"laptop": lap, "fps_video": self.s_fps.value(), "pantalla": self.k_pantalla.isChecked(),
                    "camaras": cams}
        return {"modo": "lockstep" if self.r_lock.isChecked() else "tiempo_real",
                "velocidad": round(self.s_vel.value(), 2), "sin_hardware": self.k_hw.isChecked(),
                "mostrar": self.k_mostrar.isChecked(), "duracion": self.s_dur.value(),
                "host": self.e_host.text().strip(), "puerto": self.s_puerto.value()}

    def _marcar_sucio(self, s):
        self.sucio = s
        self.b_deshacer.setEnabled(s)
        poner_texto(self.b_guardar, "Guardar y reiniciar" + (" •" if s else ""))

    def deshacer(self):
        if self.opc_pi is not None:
            self.cargar(self.opc_pi)
        self._marcar_sucio(False)

    def poner_normales(self):
        defecto = (self.p.ag_estado or {}).get("defecto", {}).get(self.prog) or OPCIONES_NORMALES[self.prog]
        if defecto:
            self.cargar(defecto)
            self._marcar_sucio(defecto != self.opc_pi)

    def mostrar_respuesta(self, ok, msg):
        self.lbl_resp.show()
        poner_texto(self.lbl_resp, ("✓ " if ok else "✕ ") + msg)
        poner_color(self.lbl_resp, T.VERDE if ok else T.ROJO)

    # ---- estado de la Pi
    def actualizar(self, e, conectado, ocupado, pantalla):
        txt, col, det = estado_programa(e) if conectado else ("Sin agente", T.T3, "")
        poner_texto(self.lbl_estado, txt)
        poner_color(self.lbl_estado, col)
        self.punto.set_color(col)
        desde = det if txt == "Funcionando" else ""
        poner_texto(self.lbl_desde, desde)
        poner_texto(self.lbl_detalle, "" if txt == "Funcionando" else det)
        self.lbl_detalle.setVisible(bool(self.lbl_detalle.text()))
        if conectado and e:
            self.f_auto.set("sí" if e.get("habilitado") else "no", None if e.get("habilitado") else T.AMBAR)
            n = int(e.get("reinicios") or 0)
            self.f_rein.set(str(n), T.AMBAR if n else None)
            opc = e.get("opciones")
            if isinstance(opc, dict):
                self.opc_pi = opc
                if not self.sucio:
                    self.cargar(opc)
            cmd = e.get("comando") or ""
            poner_texto(self.lbl_cmd, f"<span style='color:{T.T3}'>Ahora en la Pi:</span> <code>{cmd}</code>")
        else:
            self.f_auto.set("–")
            self.f_rein.set("–")
            poner_texto(self.lbl_cmd, "")
        activo = bool(e and e.get("activo") in ("active", "activating"))
        listo = conectado and bool(e and e.get("instalado")) and not ocupado
        self.b_iniciar.setEnabled(listo and not (e.get("activo") == "active"))
        self.b_detener.setEnabled(listo and (activo or bool(e and e.get("habilitado"))))
        self.b_reiniciar.setEnabled(listo)
        self.b_guardar.setEnabled(listo)
        self.b_normales.setEnabled(conectado)
        self.caja_form.setEnabled(conectado)
        if not conectado and not self.sucio:
            self.opc_pi = None
            self.cargar(OPCIONES_NORMALES[self.prog])
        if self.prog == "semaforo":
            self.b_probar.setEnabled(conectado and not ocupado)
        else:
            txt = "Mostrar el video en la pantalla de la Pi (--pantalla)" + (
                "" if (pantalla or not conectado) else "  · ahora no hay escritorio abierto")
            if self.k_pantalla.text() != txt:
                self.k_pantalla.setText(txt)


class PestanaRaspberry(QtWidgets.QWidget):
    """Control de la Raspberry con su agente (agente.py): iniciar/detener/reiniciar el conteo y el
    semáforo, elegir sus modos (opciones de la consola), probar el semáforo, reiniciar o apagar la Pi
    y ver los mensajes de los dos programas en vivo."""

    def __init__(self, ventana):
        super().__init__()
        self.v = ventana
        self.ag_estado = None
        self.conectado = False
        self._gen, self._total = -1, 0
        self._lineas = collections.deque(maxlen=MAX_LINEAS_LOG)
        self.filtro = "todos"
        self._pendientes = {}              # id -> (prog, accion, t)
        mono = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        mono.setPointSizeF(9)

        ext = QtWidgets.QVBoxLayout(self)
        ext.setContentsMargins(0, 14, 0, 0)
        cont = _contenedor()
        ext.addWidget(_scroll(cont))
        raiz = QtWidgets.QVBoxLayout(cont)
        raiz.setContentsMargins(0, 0, 8, 0)
        raiz.setSpacing(14)

        self.aviso = QtWidgets.QLabel()
        self.aviso.setObjectName("aviso")
        self.aviso.setWordWrap(True)
        self.aviso.setTextFormat(Qt.RichText)
        raiz.addWidget(self.aviso)

        # --- la Raspberry
        tr, lr, _ = tarjeta("Raspberry Pi")
        self.lbl_pi = etiqueta("", "sub")
        tr.cabecera.insertWidget(1, self.lbl_pi, 0, Qt.AlignBottom)
        fila = QtWidgets.QHBoxLayout()
        fila.setSpacing(10)
        self.m_agente = MiniDato("Agente")
        self.m_temp = MiniDato("Temperatura CPU")
        self.m_ram = MiniDato("RAM libre")
        self.m_carga = MiniDato("Carga (1 min)")
        self.m_enc = MiniDato("Encendida")
        self.m_energia = MiniDato("Alimentación y calor")
        for m in (self.m_agente, self.m_temp, self.m_ram, self.m_carga, self.m_enc):
            fila.addWidget(m, 1)
        fila.addWidget(self.m_energia, 2)
        lr.addLayout(fila)
        bot = QtWidgets.QHBoxLayout()
        bot.setSpacing(8)
        self.b_todo_ini = QtWidgets.QPushButton("Iniciar los dos")
        self.b_todo_ini.setProperty("rol", "primario")
        self.b_todo_rei = QtWidgets.QPushButton("Reiniciar los dos")
        self.b_todo_det = QtWidgets.QPushButton("Detener los dos")
        self.b_todo_ini.clicked.connect(lambda: self.orden_servicio("todo", "iniciar"))
        self.b_todo_rei.clicked.connect(lambda: self.orden_servicio("todo", "reiniciar"))
        self.b_todo_det.clicked.connect(lambda: self.orden_servicio("todo", "detener"))
        self.b_reboot = QtWidgets.QPushButton("Reiniciar la Pi")
        self.b_apagar = QtWidgets.QPushButton("Apagar la Pi")
        self.b_reboot.clicked.connect(lambda: self.apagar_pi("reiniciar_pi"))
        self.b_apagar.clicked.connect(lambda: self.apagar_pi("apagar_pi"))
        for b in (self.b_todo_ini, self.b_todo_rei, self.b_todo_det):
            bot.addWidget(b)
        self.lbl_ocupado = etiqueta("", "sub")
        bot.addWidget(self.lbl_ocupado, 1)
        bot.addWidget(self.b_reboot)
        bot.addWidget(self.b_apagar)
        lr.addLayout(bot)
        raiz.addWidget(tr)

        # --- los dos programas
        fila2 = QtWidgets.QHBoxLayout()
        fila2.setSpacing(14)
        self.tarjetas = {p: TarjetaPrograma(self, p) for p in ("conteo", "semaforo")}
        for t in self.tarjetas.values():
            fila2.addWidget(t, 1)
        raiz.addLayout(fila2)

        # --- mensajes
        tm, lm, _ = tarjeta("Mensajes de la Raspberry", "en vivo, los mismos que bash modo.sh logs")
        barra = QtWidgets.QHBoxLayout()
        barra.setSpacing(6)
        self.grupo = QtWidgets.QButtonGroup(self)
        for clave, txt in FILTROS_LOG:
            b = QtWidgets.QPushButton(txt)
            b.setCheckable(True)
            b.setChecked(clave == "todos")
            b.setProperty("rol", "segmento")
            b.clicked.connect(lambda _=False, k=clave: self.set_filtro(k))
            self.grupo.addButton(b)
            barra.addWidget(b)
        barra.addStretch(1)
        self.k_errores = QtWidgets.QCheckBox("Solo errores y avisos")
        self.k_errores.toggled.connect(lambda _: self._redibujar_log())
        barra.addWidget(self.k_errores)
        b_copiar = QtWidgets.QPushButton("Copiar")
        b_copiar.clicked.connect(self.copiar_log)
        barra.addWidget(b_copiar)
        b_pedir = QtWidgets.QPushButton("Recargar")
        b_pedir.setToolTip("Pide a la Pi todos los mensajes que guarda (los últimos 1500)")
        b_pedir.clicked.connect(lambda: self._orden("log"))
        barra.addWidget(b_pedir)
        lm.addLayout(barra)
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFont(mono)
        self.log.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)
        self.log.setMaximumBlockCount(MAX_LINEAS_LOG)
        self.log.setMinimumHeight(340)
        self.resaltador = ResaltadorLog(self.log.document())
        lm.addWidget(self.log)
        raiz.addWidget(tm)
        raiz.addStretch(1)
        self.actualizar()

    # ---- órdenes
    def _orden(self, accion, prog=None, **datos):
        rec = self.v.receptor
        if rec is None or not hasattr(rec, "agente_orden"):
            return None
        if prog is not None:
            datos["programa"] = prog
        ident = rec.agente_orden(accion, **datos)
        if ident is None:
            self.v.statusBar().showMessage("El agente de la Raspberry no está conectado", 5000)
            return None
        self._pendientes[ident] = (prog, accion, time.time())
        return ident

    def _confirmar(self, titulo, texto, si):
        caja = QtWidgets.QMessageBox(self)
        caja.setIcon(QtWidgets.QMessageBox.Warning)
        caja.setWindowTitle(titulo)
        caja.setText(texto)
        b_si = caja.addButton(si, QtWidgets.QMessageBox.AcceptRole)
        caja.addButton("Cancelar", QtWidgets.QMessageBox.RejectRole)
        caja.setDefaultButton(caja.buttons()[-1])
        caja.exec()
        return caja.clickedButton() is b_si

    def orden_servicio(self, prog, accion):
        if accion == "detener":
            if prog in ("semaforo", "todo") and not self._confirmar(
                    "Detener el semáforo",
                    "<b>Al detener el semáforo, todas las luces quedan en ROJO</b> y no cambian hasta que lo "
                    "vuelvas a iniciar.<br><br>Además queda apagado también al encender la Pi.", "Detener"):
                return
            if prog == "conteo" and not self._confirmar(
                    "Detener el conteo",
                    "Sin el conteo no se cuentan vehículos, no llega video y <b>el semáforo pasa a tiempos "
                    "fijos</b> a los 15 s.<br><br>Queda apagado también al encender la Pi.", "Detener"):
                return
        if accion == "reiniciar" and prog in ("semaforo", "todo") and not self._confirmar(
                "Reiniciar el semáforo", "Mientras el semáforo se reinicia (unos segundos) las luces quedan "
                                         "en <b>ROJO</b>.", "Reiniciar"):
            return
        self._orden(accion, prog)
        self.actualizar()

    def guardar_opciones(self, prog):
        t = self.tarjetas[prog]
        opc = t.leer()
        if prog == "semaforo":
            extra = []
            if opc["modo"] == "lockstep":
                extra.append("<b>Lockstep</b> solo funciona con SUMO en la PC: con YOLO el semáforo se detiene "
                             "con error y se reinicia cada pocos segundos (luces en rojo).")
            if opc["sin_hardware"]:
                extra.append("<b>Sin hardware</b>: los LEDs NO se mueven; el cruce queda sin semáforo.")
            if opc["duracion"]:
                extra.append(f"Se detendrá solo a los <b>{opc['duracion']} s</b> y quedará en rojo.")
            texto = ("El semáforo se reinicia con estas opciones: unos segundos en <b>ROJO</b>." +
                     ("<br><br>" + "<br>".join(extra) if extra else ""))
            if not self._confirmar("Guardar y reiniciar el semáforo", texto, "Guardar y reiniciar"):
                return
        elif not self._confirmar("Guardar y reiniciar el conteo",
                                 "El conteo se reinicia con estas opciones (tarda unos 10-20 s en volver; "
                                 "mientras tanto el semáforo sigue con los últimos conteos).", "Guardar y reiniciar"):
            return
        if self._orden("opciones", prog, opciones=opc, reiniciar=True) is not None:
            t._marcar_sucio(False)
            t.mostrar_respuesta(True, "Enviando a la Pi…")
            poner_color(t.lbl_resp, T.T2)

    def probar_semaforo(self):
        if self._orden("probar_semaforo", "semaforo") is not None:
            self.set_filtro("prueba")
            self.tarjetas["semaforo"].mostrar_respuesta(True, "Probando… (mira los mensajes abajo)")
            poner_color(self.tarjetas["semaforo"].lbl_resp, T.T2)

    def apagar_pi(self, accion):
        if accion == "apagar_pi":
            ok = self._confirmar("Apagar la Raspberry",
                                 "Se detienen el conteo y el semáforo (luces en <b>ROJO</b>) y la Pi se apaga.<br><br>"
                                 "Para volver a encenderla hay que <b>desenchufarla y enchufarla</b>. "
                                 "Espera ~20 s a que la luz verde de la Pi deje de parpadear.", "Apagar")
        else:
            ok = self._confirmar("Reiniciar la Raspberry",
                                 "La Pi se reinicia: ~1 minuto sin conteo y con el semáforo en <b>ROJO</b> hasta "
                                 "que vuelva. Todo arranca solo.", "Reiniciar")
        if ok:
            self._orden(accion)

    # ---- mensajes
    def set_filtro(self, clave):
        self.filtro = clave
        for b in self.grupo.buttons():
            b.setChecked(b.text() == dict(FILTROS_LOG)[clave])
        self._redibujar_log()

    def _pasa(self, l):
        if self.filtro != "todos" and l[1] != self.filtro:
            return False
        if self.k_errores.isChecked():
            t = l[2].upper()
            return any(x in t for x in ("ERROR", "AVISO", "TRACEBACK", "FALL", "WARN", "EXCEPTION"))
        return True

    @staticmethod
    def _texto(l):
        try:
            hora = datetime.datetime.fromtimestamp(float(l[0])).strftime("%H:%M:%S")
        except (TypeError, ValueError, OSError):
            hora = "--:--:--"
        p = str(l[1])
        return f"{hora} {ETIQUETA_LOG.get(p, p.upper())[:8]:<8} {l[2]}"

    def _agregar(self, lineas):
        lineas = [l for l in lineas if self._pasa(l)][-MAX_LINEAS_LOG:]
        if not lineas:
            return
        barra = self.log.verticalScrollBar()
        al_final = barra.value() >= barra.maximum() - 4
        self.log.appendPlainText("\n".join(self._texto(l) for l in lineas))
        if al_final:
            barra.setValue(barra.maximum())

    def _redibujar_log(self):
        lineas = [l for l in self._lineas if self._pasa(l)]
        self.log.setPlainText("\n".join(self._texto(l) for l in lineas))
        self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())

    def copiar_log(self):
        QtWidgets.QApplication.clipboard().setText(self.log.toPlainText())
        self.v.statusBar().showMessage("Mensajes copiados al portapapeles", 3000)

    def _leer_log(self, rec):
        gen, total, lineas, recargar = rec.agente_log(self._gen, self._total)
        self._gen, self._total = gen, total
        if recargar:
            self._lineas.clear()
            self._lineas.extend(lineas)
            self._redibujar_log()
        elif lineas:
            self._lineas.extend(lineas)
            self._agregar(lineas)

    # ---- respuestas (se revisan siempre, aunque la pestaña no se vea)
    def revisar_respuestas(self):
        rec = self.v.receptor
        if rec is None or not hasattr(rec, "agente_respuestas"):
            return
        for r in rec.agente_respuestas():
            ident = r.get("id")
            prog, accion, _ = self._pendientes.pop(ident, (r.get("programa"), r.get("accion"), 0))
            ok, msg = bool(r.get("ok")), str(r.get("msg") or "")
            self.v.statusBar().showMessage(("Raspberry: " if ok else "Raspberry (error): ") + msg, 8000)
            destinos = [self.tarjetas[prog]] if prog in self.tarjetas else (
                list(self.tarjetas.values()) if prog == "todo" else [])
            for t in destinos:
                t.mostrar_respuesta(ok, msg)
            if not ok and accion == "opciones" and prog in self.tarjetas:
                self.tarjetas[prog]._marcar_sucio(True)       # no se guardó: el formulario sigue con cambios
        ahora = time.time()
        for ident, (prog, accion, t) in list(self._pendientes.items()):
            if ahora - t > 90:
                self._pendientes.pop(ident)
                self.v.statusBar().showMessage(f"La Raspberry no respondió a «{accion}»", 8000)

    # ---- estado
    def actualizar(self):
        rec = self.v.receptor
        ag = None
        if rec is not None and hasattr(rec, "agente"):
            try:
                ag = rec.agente()
            except Exception as e:
                print("agente:", repr(e), file=sys.stderr)
        est = (ag or {}).get("estado")
        edad = (ag or {}).get("edad")
        self.conectado = bool(ag and ag.get("conectado") and est and edad is not None and edad < 15)
        self.ag_estado = est if self.conectado else self.ag_estado
        sis = (est or {}).get("sistema") or {}
        ocupado = (est or {}).get("ocupado") if self.conectado else None

        # aviso de arriba
        avisos = []
        if rec is None:
            avisos.append("El receptor se está reiniciando…")
        elif not self.conectado:
            avisos.append(
                "<b>El agente de la Raspberry no está conectado.</b> Sin él no se puede manejar la Pi desde aquí "
                "(el conteo y el semáforo siguen funcionando solos). Revisa:<br>"
                "&nbsp;• que la Pi esté encendida y en la misma red que esta laptop;<br>"
                "&nbsp;• que hayas ejecutado una vez <code>bash instalar_rl.sh</code> en "
                "<code>~/RL_CV_laptop_automatica/raspberry</code> (crea el servicio <code>agente-rl</code>);<br>"
                "&nbsp;• que el token sea el mismo aquí (Conexión) y en <code>conteo4_laptop.py</code>.")
        else:
            if est.get("simulado"):
                avisos.append("Agente <b>simulado</b> (pruebas en la PC): los botones no tocan ninguna Raspberry.")
            if est.get("sudo") is False:
                avisos.append("<b>Sin permiso</b> para manejar los servicios: vuelve a ejecutar "
                              "<code>bash instalar_rl.sh</code> en la Pi (agrega el permiso sin clave).")
            if est.get("journal") is False:
                avisos.append("Sin permiso para leer los mensajes de los programas: vuelve a ejecutar "
                              "<code>bash instalar_rl.sh</code> en la Pi.")
            if est.get("aviso_opciones"):
                avisos.append(f"opciones_pi.json: {est['aviso_opciones']}")
        poner_texto(self.aviso, "<br>".join(avisos))
        self.aviso.setVisible(bool(avisos))

        # la Pi
        if self.conectado:
            poner_texto(self.lbl_pi, f"{sis.get('host') or '?'} · {ag.get('ip') or '?'}")
            self.m_agente.set("conectado", T.VERDE)
            temp = sis.get("temp")
            self.m_temp.set(f"{fmt_n(float(temp))} °C" if temp is not None else "–",
                            T.ROJO if (temp or 0) >= 80 else (T.AMBAR if (temp or 0) >= 75 else None))
            lib, tot = sis.get("ram_libre_mb"), sis.get("ram_total_mb")
            self.m_ram.set(f"{fmt_n(lib)} de {fmt_n(tot)} MB" if lib is not None and tot else "–",
                           T.AMBAR if lib is not None and lib < 400 else None)
            carga = sis.get("carga")
            self.m_carga.set(fmt_n(float(carga[0])) if carga else "–")
            enc = sis.get("encendida_s")
            self.m_enc.set(hace(enc).replace("hace ", "") if enc else "–")
            txt, col = texto_throttled(sis.get("throttled"))
            self.m_energia.set(txt, col)
        else:
            poner_texto(self.lbl_pi, "")
            self.m_agente.set("desconectado", T.ROJO if rec is not None else T.T3)
            for m in (self.m_temp, self.m_ram, self.m_carga, self.m_enc, self.m_energia):
                m.set("–")
        poner_texto(self.lbl_ocupado, f"⏳ {ocupado}" if ocupado and ocupado != "…" else "")
        listo = self.conectado and not ocupado
        for b in (self.b_todo_ini, self.b_todo_rei, self.b_todo_det, self.b_reboot, self.b_apagar):
            b.setEnabled(listo)

        progs = (est or {}).get("programas") or {}
        for p, t in self.tarjetas.items():
            t.actualizar(progs.get(p), self.conectado, ocupado, bool((est or {}).get("pantalla")))

        if rec is not None and hasattr(rec, "agente_log"):
            try:
                self._leer_log(rec)
            except Exception as e:
                print("agente (log):", repr(e), file=sys.stderr)

    def resumen(self):
        """Para la cabecera: (texto, color, explicación) si algo de la Pi está detenido, o None."""
        rec = self.v.receptor
        if rec is None or not hasattr(rec, "agente"):
            return None
        try:
            ag = rec.agente()
        except Exception:
            return None
        est = ag.get("estado") if ag else None
        if not (ag and ag.get("conectado") and est) or (ag.get("edad") or 99) > 15:
            return None
        progs = est.get("programas") or {}
        sem, con = progs.get("semaforo") or {}, progs.get("conteo") or {}
        if sem.get("instalado") and sem.get("activo") in ("inactive", "failed"):
            return ("Semáforo detenido (luces en rojo)", T.ROJO,
                    "El programa del semáforo no está corriendo en la Raspberry. Inícialo en "
                    "Modo avanzado → Raspberry.")
        if con.get("instalado") and con.get("activo") in ("inactive", "failed"):
            return ("Conteo detenido en la Raspberry", T.AMBAR,
                    "El conteo de vehículos no está corriendo. Inícialo en Modo avanzado → Raspberry.")
        return None


# ----------------------------------------------------------------------------- pestaña Conexión (avanzado)
class PestanaConexion(QtWidgets.QWidget):
    def __init__(self, ventana):
        super().__init__()
        self.v = ventana
        self.ip = nucleo.ip_local()
        mono = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        mono.setPointSizeF(10)

        scroll = QtWidgets.QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        cont = _contenedor()
        scroll.setWidget(cont)
        ext = QtWidgets.QVBoxLayout(self)
        ext.setContentsMargins(0, 14, 0, 0)
        ext.addWidget(scroll)

        raiz = QtWidgets.QHBoxLayout(cont)
        raiz.setContentsMargins(0, 0, 8, 0)
        raiz.setSpacing(16)
        izq = QtWidgets.QVBoxLayout()
        izq.setSpacing(16)
        der = QtWidgets.QVBoxLayout()
        der.setSpacing(16)
        raiz.addLayout(izq, 1)
        raiz.addLayout(der, 1)

        # --- comando para la Pi
        t1, l1, _ = tarjeta("Conectar la Raspberry")
        txt = etiqueta("<b>Automático:</b> la Raspberry encuentra sola esta laptop en la red (el mismo Wi-Fi "
                       "o cable): <b>no hay que escribir ninguna IP</b>. Si instalaste los servicios "
                       "(<code>bash instalar_rl.sh</code>), la Pi arranca sola al encenderla. Si no, en "
                       "<code>~/RL_CV_laptop_automatica/raspberry</code> ejecuta:", "sub")
        txt.setWordWrap(True)
        l1.addWidget(txt)
        fila = QtWidgets.QHBoxLayout()
        self.cmd = QtWidgets.QLineEdit()
        self.cmd.setReadOnly(True)
        self.cmd.setFont(mono)
        fila.addWidget(self.cmd, 1)
        b = QtWidgets.QPushButton("Copiar")
        b.clicked.connect(lambda: self._copiar(self.cmd.text(), b))
        fila.addWidget(b)
        l1.addLayout(fila)
        l1.addWidget(etiqueta("Si tu red bloquea el anuncio automático (algunas redes de universidad o "
                              "empresa), usa la IP fija:", "muted"))
        fila_m = QtWidgets.QHBoxLayout()
        self.cmd_manual = QtWidgets.QLineEdit()
        self.cmd_manual.setReadOnly(True)
        self.cmd_manual.setFont(mono)
        fila_m.addWidget(self.cmd_manual, 1)
        bm = QtWidgets.QPushButton("Copiar")
        bm.clicked.connect(lambda: self._copiar(self.cmd_manual.text(), bm))
        fila_m.addWidget(bm)
        l1.addLayout(fila_m)
        self.lbl_datos = etiqueta("", "sub")
        self.lbl_datos.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_datos.setWordWrap(True)
        l1.addWidget(self.lbl_datos)
        self.f_receptor = FilaDato("Receptor", con_punto=True)
        self.f_pi = FilaDato("Raspberry", con_punto=True)
        self.f_faro = FilaDato("Anuncio en la red", con_punto=True)
        l1.addWidget(self.f_receptor)
        l1.addWidget(self.f_faro)
        l1.addWidget(self.f_pi)
        aviso = QtWidgets.QLabel(
            "<b>Firewall de Windows:</b> la primera vez que abras el programa, Windows pregunta si Python "
            "puede usar la red. Marca <b>«Redes privadas»</b> y pulsa <b>Permitir</b>. Si lo negaste, ve a "
            "<i>Firewall de Windows Defender → Permitir una aplicación</i> y habilita Python en redes privadas. "
            "Si la laptop tiene varias redes, confirma la IP con <code>ipconfig</code>.")
        aviso.setObjectName("aviso")
        aviso.setWordWrap(True)
        l1.addWidget(aviso)
        izq.addWidget(t1)

        # --- ajustes del receptor
        t2, l2, _ = tarjeta("Ajustes del receptor")
        form = QtWidgets.QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.sp_puerto = QtWidgets.QSpinBox()
        self.sp_puerto.setRange(1024, 65535)
        self.sp_puerto.setValue(self.v.puerto)
        self.ed_token = QtWidgets.QLineEdit(self.v.token)
        self.sp_retraso = QtWidgets.QDoubleSpinBox()
        self.sp_retraso.setRange(0.3, 3.0)
        self.sp_retraso.setSingleStep(0.1)
        self.sp_retraso.setDecimals(1)
        self.sp_retraso.setSuffix(" s")
        self.sp_retraso.setValue(self.v.retraso)
        for w in (self.sp_puerto, self.ed_token, self.sp_retraso):
            w.setMinimumWidth(200)
            w.setMaximumWidth(320)
        form.addRow(etiqueta("Puerto", "sub"), self.sp_puerto)
        form.addRow(etiqueta("Token", "sub"), self.ed_token)
        form.addRow(etiqueta("Retraso de visualización", "sub"), self.sp_retraso)
        l2.addLayout(form)
        n2 = etiqueta("Cambiar el puerto o el token reinicia el receptor (la Raspberry se reconecta sola; "
                      "recuerda usar los mismos valores en su comando). El retraso se aplica al instante: "
                      "más retraso = cajas más suaves, menos retraso = video más inmediato. Es el MÍNIMO: si "
                      "YOLO analiza más lento, sube solo lo necesario (hasta 2,5 s) para que las cajas no salten.", "muted")
        n2.setWordWrap(True)
        l2.addWidget(n2)
        fb = QtWidgets.QHBoxLayout()
        fb.addStretch(1)
        self.btn_aplicar = QtWidgets.QPushButton("Aplicar")
        self.btn_aplicar.setProperty("rol", "primario")
        self.btn_aplicar.clicked.connect(self.aplicar)
        fb.addWidget(self.btn_aplicar)
        l2.addLayout(fb)
        izq.addWidget(t2)
        izq.addStretch(1)

        # --- simulador
        t3, l3, _ = tarjeta("Cámaras simuladas")
        n3 = etiqueta("Convierte esta laptop en 4 cámaras IP falsas (MJPEG) a partir de videos, con "
                      "<code>camfalsa4.py</code>. La Raspberry las lee como si fueran cámaras reales.", "sub")
        n3.setWordWrap(True)
        l3.addWidget(n3)
        self.ed_videos = []
        rejilla = QtWidgets.QGridLayout()
        rejilla.setHorizontalSpacing(8)
        rejilla.setVerticalSpacing(8)
        cfg = ajustes()
        guardados = cfg.value("videos", None)
        if not guardados:
            for carpeta in CARPETAS_VIDEOS:
                guardados = [os.path.normpath(os.path.join(carpeta, f"prueba_{i}.mp4")) for i in range(1, 5)
                             if os.path.exists(os.path.join(carpeta, f"prueba_{i}.mp4"))]
                if guardados:
                    break
        if isinstance(guardados, str):
            guardados = [guardados]
        for i in range(4):
            rejilla.addWidget(etiqueta(f"Cámara {i + 1}", "sub"), i, 0)
            ed = QtWidgets.QLineEdit(guardados[i] if i < len(guardados) else "")
            ed.setPlaceholderText("Sin video")
            ed.setToolTip(ed.text())
            ed.textChanged.connect(lambda t, e=ed: e.setToolTip(t))
            rejilla.addWidget(ed, i, 1)
            be = QtWidgets.QPushButton("Elegir…")
            be.clicked.connect(lambda _=False, e=ed: self._elegir_video(e))
            rejilla.addWidget(be, i, 2)
            bq = QtWidgets.QPushButton("Quitar")
            bq.clicked.connect(lambda _=False, e=ed: e.clear())
            rejilla.addWidget(bq, i, 3)
            self.ed_videos.append(ed)
        rejilla.setColumnStretch(1, 1)
        l3.addLayout(rejilla)

        opc = QtWidgets.QHBoxLayout()
        opc.setSpacing(8)
        self.sp_sim_puerto = self._spin(1024, 65000, int(cfg.value("sim_puerto", 8080)))
        self.sp_ancho = self._spin(160, 1920, int(cfg.value("sim_ancho", 640)), paso=32)
        self.sp_fps = self._spin(1, 30, int(cfg.value("sim_fps", 10)))
        self.sp_calidad = self._spin(20, 95, int(cfg.value("sim_calidad", 75)), paso=5)
        for txt_, w in (("Puerto inicial", self.sp_sim_puerto), ("Ancho", self.sp_ancho),
                        ("Cuadros/s", self.sp_fps), ("Calidad JPEG", self.sp_calidad)):
            col = QtWidgets.QVBoxLayout()
            col.setSpacing(4)
            col.addWidget(etiqueta(txt_, "muted"))
            col.addWidget(w)
            opc.addLayout(col)
        opc.addStretch(1)
        l3.addLayout(opc)

        self.chk_auto = QtWidgets.QCheckBox("Iniciar las cámaras al abrir el programa")
        self.chk_auto.setChecked(_bool(cfg.value("sim_auto", "true"), True))
        self.chk_auto.toggled.connect(lambda v: ajustes().setValue("sim_auto", bool(v)))
        l3.addWidget(self.chk_auto)
        fb3 = QtWidgets.QHBoxLayout()
        self.chip_sim = Chip("Detenido", con_punto=True)
        fb3.addWidget(self.chip_sim)
        fb3.addStretch(1)
        self.btn_sim_ini = QtWidgets.QPushButton("Iniciar cámaras")
        self.btn_sim_ini.setProperty("rol", "primario")
        self.btn_sim_ini.clicked.connect(self.iniciar_sim)
        self.btn_sim_det = QtWidgets.QPushButton("Detener")
        self.btn_sim_det.clicked.connect(self.detener_sim)
        fb3.addWidget(self.btn_sim_ini)
        fb3.addWidget(self.btn_sim_det)
        l3.addLayout(fb3)

        l3.addWidget(etiqueta("La Raspberry ya las usa sola (<code>auto:8080</code>… en <code>CAMARAS</code>). "
                              "Solo si pusiste IPs fijas en la Pi, usa esto:", "sub"))
        fu = QtWidgets.QHBoxLayout()
        self.ed_urls = QtWidgets.QLineEdit()
        self.ed_urls.setReadOnly(True)
        self.ed_urls.setFont(mono)
        self.ed_urls.setPlaceholderText("Inicia las cámaras para ver las direcciones")
        fu.addWidget(self.ed_urls, 1)
        bu = QtWidgets.QPushButton("Copiar")
        bu.clicked.connect(lambda: self._copiar(self.ed_urls.text(), bu))
        fu.addWidget(bu)
        l3.addLayout(fu)
        l3.addWidget(etiqueta("Registro del simulador", "sub"))
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFont(mono)
        self.log.setMinimumHeight(140)
        self.log.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)
        self.log.setPlaceholderText("Aquí aparece la salida de camfalsa4.py")
        l3.addWidget(self.log, 1)
        der.addWidget(t3, 1)

        self._ultimo_log = None
        self._urls_cmd = []
        self.actualizar_comando()

    @staticmethod
    def _spin(a, b, v, paso=1):
        s = QtWidgets.QSpinBox()
        s.setRange(a, b)
        s.setSingleStep(paso)
        s.setValue(v)
        s.setMinimumWidth(92)
        return s

    def _copiar(self, texto, boton):
        if not texto:
            return
        QtWidgets.QApplication.clipboard().setText(texto)
        boton.setText("Copiado ✓")
        QtCore.QTimer.singleShot(1500, lambda: boton.setText("Copiar"))

    def _elegir_video(self, ed):
        inicio = os.path.dirname(ed.text()) if ed.text() else os.path.join(RAIZ, "videos")
        rutas, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, "Elegir video(s) para las cámaras simuladas", inicio,
            "Videos (*.mp4 *.avi *.mkv *.mov *.m4v);;Todos los archivos (*)")
        if not rutas:
            return
        i = self.ed_videos.index(ed)
        for k, r in enumerate(rutas[:4 - i]):
            self.ed_videos[i + k].setText(os.path.normpath(r))

    def actualizar_comando(self):
        self.ip = nucleo.ip_local()
        token = "" if self.v.token == "cambia-esto" else f" --token-laptop {self.v.token}"
        auto = f"python conteo4_laptop.py{token}"
        cmd = f"python conteo4_laptop.py --laptop {self.ip}:{self.v.puerto} --token-laptop {self.v.token}"
        if self._urls_cmd:
            cmd += " " + " ".join(self._urls_cmd)
        for ed, t in ((self.cmd, auto), (self.cmd_manual, cmd)):
            ed.setText(t)
            ed.setToolTip(t)
            ed.setCursorPosition(0)
        self.lbl_datos.setText(f"IP de esta laptop: <b>{self.ip}</b>  ·  Puerto: <b>{self.v.puerto}</b>  ·  "
                               f"Token: <b>{self.v.token}</b>")

    def aplicar(self):
        puerto, token = self.sp_puerto.value(), self.ed_token.text().strip() or "cambia-esto"
        self.ed_token.setText(token)
        self.v.aplicar_ajustes(puerto, token, self.sp_retraso.value())

    def iniciar_sim(self, silencioso=False):
        """silencioso = al abrir el programa: si falta algo solo se avisa en la barra de estado."""
        videos = [e.text().strip() for e in self.ed_videos if e.text().strip()]
        faltan = [v for v in videos if not os.path.exists(v)]
        if not videos or faltan:
            txt = ("Elige al menos un video." if not videos else "No existe el archivo:\n" + "\n".join(faltan))
            if silencioso:
                self.v.statusBar().showMessage("Cámaras simuladas sin iniciar: " + txt.replace("\n", " "), 15000)
            else:
                QtWidgets.QMessageBox.information(self, "Cámaras simuladas", txt)
            return
        cfg = ajustes()
        cfg.setValue("videos", [e.text().strip() for e in self.ed_videos])
        cfg.setValue("sim_puerto", self.sp_sim_puerto.value())
        cfg.setValue("sim_ancho", self.sp_ancho.value())
        cfg.setValue("sim_fps", self.sp_fps.value())
        cfg.setValue("sim_calidad", self.sp_calidad.value())
        try:
            self.v.simulador.iniciar(videos, puerto=self.sp_sim_puerto.value(), ancho=self.sp_ancho.value(),
                                     fps=self.sp_fps.value(), calidad=self.sp_calidad.value())
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, "Cámaras simuladas", f"No se pudo iniciar el simulador:\n{e}")
        self.refrescar_sim()

    def detener_sim(self):
        self.btn_sim_det.setEnabled(False)
        en_fondo(self.v.simulador.detener, lambda r, e: self.refrescar_sim())

    def refrescar_sim(self):
        sim = self.v.simulador
        try:
            activo = sim.activo
            urls = sim.urls() if activo else []
            log = sim.log()
        except Exception as e:
            activo, urls, log = False, [], [f"Error: {e}"]
        self.chip_sim.set(f"Activo · {len(urls)} cámara{'s' if len(urls) != 1 else ''}" if activo else "Detenido",
                          T.VERDE if activo else T.T3)
        self.btn_sim_ini.setEnabled(not activo)
        self.btn_sim_det.setEnabled(activo)
        for w in (self.sp_sim_puerto, self.sp_ancho, self.sp_fps, self.sp_calidad, *self.ed_videos):
            w.setEnabled(not activo)
        texto = ("CAMARAS = [" + ", ".join(f'("Cam{k + 1}", "{u}")' for k, u in enumerate(urls)) + "]") if urls else ""
        if urls != self._urls_cmd:
            self._urls_cmd = list(urls)
            self.actualizar_comando()
        if self.ed_urls.text() != texto:
            self.ed_urls.setText(texto)
            self.ed_urls.setCursorPosition(0)
        if log != self._ultimo_log:
            self._ultimo_log = list(log)
            barra = self.log.verticalScrollBar()
            al_final = barra.value() >= barra.maximum() - 4
            self.log.setPlainText("\n".join(log))
            if al_final:
                barra.setValue(barra.maximum())

    def refrescar_estado(self, est, receptor_ok):
        self.f_receptor.set(f"escuchando en el puerto {self.v.puerto}" if receptor_ok else "reiniciando…",
                            color_punto=T.VERDE if receptor_ok else T.AMBAR)
        faro = getattr(self.v, "faro", None)
        ips = faro.ips if faro is not None else []
        self.f_faro.set(("cada 1 s por " + ", ".join(ips)) if ips else
                        ("apagado (datos de prueba)" if faro is None else "sin red"),
                        color_punto=T.VERDE if ips else T.T3)
        if est and est.get("pi_conectada"):
            self.f_pi.set(f"conectada desde {est.get('ip_pi') or '?'}", color_punto=T.VERDE)
        else:
            self.f_pi.set("esperando conexión…", color_punto=T.ROJO)


# ----------------------------------------------------------------------------- ventana
class Ventana(QtWidgets.QMainWindow):
    def __init__(self, puerto=8000, token="cambia-esto", retraso=1.0, falso=False, db=None, avanzado=False):
        super().__init__()
        self.db = db
        self.puerto, self.token, self.retraso, self.falso = puerto, token, retraso, falso
        self.receptor = None
        self.simulador = nucleo.Simulador()
        self.video_activo = True
        self.avanzado = avanzado
        self.est = None
        self.sem = None
        self.info = S.interpretar(None)
        self.pi_ok = False
        self.nombres_cam = []
        self.hoy_por_cam = None
        self.hoy_total = None
        self.hora_total = None
        self.hoy_cats = None

        self.setWindowTitle("Monitor de tráfico" + ("  (datos de prueba)" if falso else ""))
        self.resize(1440, 900)
        self.setMinimumSize(1120, 700)

        central = QtWidgets.QWidget()
        central.setObjectName("raiz")
        self.setCentralWidget(central)
        raiz = QtWidgets.QVBoxLayout(central)
        raiz.setContentsMargins(20, 14, 20, 8)
        raiz.setSpacing(4)

        # --- cabecera
        cab = QtWidgets.QHBoxLayout()
        cab.setSpacing(10)
        tit = QtWidgets.QVBoxLayout()
        tit.setSpacing(0)
        tit.addWidget(etiqueta("Tráfico en el cruce", "h1"))
        tit.addWidget(etiqueta("Av. Universitaria con Dulanto y La Mar" +
                               (" · datos de prueba" if falso else ""), "sub"))
        cab.addLayout(tit)
        cab.addSpacing(10)
        self.chip_estado = Chip("Iniciando…", con_punto=True)
        self.chip_estado.setObjectName("chip-estado")
        cab.addWidget(self.chip_estado, 0, Qt.AlignVCenter)
        cab.addStretch(1)
        self.chip_act = Chip("Actualizado <b>–</b>")
        self.chip_cpu = Chip("CPU <b>–</b>")
        self.chip_yolo = Chip("YOLO <b>–</b>")
        self.chips_tecnicos = (self.chip_act, self.chip_cpu, self.chip_yolo)
        for c in self.chips_tecnicos:
            cab.addWidget(c, 0, Qt.AlignVCenter)
        self.lbl_reloj = etiqueta("", "reloj")
        cab.addWidget(self.lbl_reloj, 0, Qt.AlignVCenter)
        cab.addSpacing(6)
        self.btn_tema = QtWidgets.QPushButton()
        self.btn_tema.setCursor(Qt.PointingHandCursor)
        self.btn_tema.clicked.connect(self.alternar_tema)
        cab.addWidget(self.btn_tema, 0, Qt.AlignVCenter)
        self.sw_avanzado = Interruptor("Modo avanzado")
        self.sw_avanzado.setToolTip("Muestra los datos técnicos: confianza de YOLO, valores Q del agente, "
                                    "control de la Raspberry (iniciar, detener, modos), su temperatura y la "
                                    "configuración de conexión")
        cab.addWidget(self.sw_avanzado, 0, Qt.AlignVCenter)
        raiz.addLayout(cab)

        # --- pestañas
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setDocumentMode(True)
        self.pest_sem = PestanaSemaforo(self)
        self.pest_cams = PestanaCamaras(self)
        self.historial = PestanaHistorial(self)
        self.raspberry = PestanaRaspberry(self)
        self.sistema = PestanaSistema(self)
        self.conexion = PestanaConexion(self)
        self.tabs.addTab(self.pest_sem, "Semáforo")
        self.tabs.addTab(self.pest_cams, "Cámaras")
        self.tabs.addTab(self.historial, "Historial")
        self.tabs.addTab(self.raspberry, "Raspberry")
        self.tabs.addTab(self.sistema, "Sistema")
        self.tabs.addTab(self.conexion, "Conexión")
        self.tabs.currentChanged.connect(self._cambio_pestana)
        raiz.addWidget(self.tabs, 1)
        self.statusBar().setSizeGripEnabled(False)

        self.sw_avanzado.setChecked(avanzado)
        self.sw_avanzado.toggled.connect(self.set_avanzado)
        self.set_avanzado(avanzado, guardar=False)
        self._texto_boton_tema()

        self._crear_receptor()

        # [AUTO] anuncio en la red: la Raspberry encuentra esta laptop sola (sin escribir la IP)
        self.faro = None
        if not falso and hasattr(nucleo, "Faro"):
            self.faro = nucleo.Faro(lambda: (self.puerto, self.token))
            self.faro.iniciar()
        # [AUTO] cámaras simuladas al abrir el programa (casilla en Conexión)
        if not falso and self.conexion.chk_auto.isChecked():
            QtCore.QTimer.singleShot(500, lambda: self.conexion.iniciar_sim(silencioso=True))

        # --- temporizadores (solo se actualiza lo que se ve)
        self.t_video = QtCore.QTimer(self)
        self.t_video.setTimerType(Qt.PreciseTimer)
        self.t_video.timeout.connect(self._tic_video)
        self.t_video.start(33)
        self.t_estado = QtCore.QTimer(self)
        self.t_estado.timeout.connect(self._tic_estado)
        self.t_estado.start(1000)
        self.t_sem = QtCore.QTimer(self)
        self.t_sem.timeout.connect(self._tic_semaforo)
        self.t_sem.start(500)
        self.t_kpi = QtCore.QTimer(self)
        self.t_kpi.timeout.connect(self._tic_kpi)
        self.t_kpi.start(30000)
        self.t_hist = QtCore.QTimer(self)
        self.t_hist.timeout.connect(self._tic_historial)
        self.t_hist.start(60000)
        QtCore.QTimer.singleShot(300, self._tic_estado)
        QtCore.QTimer.singleShot(400, self._tic_semaforo)
        QtCore.QTimer.singleShot(800, self._tic_kpi)
        QtCore.QTimer.singleShot(1000, self.historial.pedir)

    # ---- opciones
    def _texto_boton_tema(self):
        self.btn_tema.setText("☀  Tema claro" if T.oscuro() else "☾  Tema oscuro")
        self.btn_tema.setToolTip("Cambiar a tema claro" if T.oscuro() else "Cambiar a tema oscuro")

    def alternar_tema(self):
        nuevo = "claro" if T.oscuro() else "oscuro"
        aplicar_tema(QtWidgets.QApplication.instance(), nuevo)
        ajustes().setValue("tema", nuevo)
        self._texto_boton_tema()
        self.raspberry.resaltador.rehighlight()
        for w in QtWidgets.QApplication.allWidgets():
            w.update()
        self._tic_estado()
        self._tic_semaforo(forzar=True)
        self._pintar_kpis()
        self.historial.pintar()

    def set_avanzado(self, on, guardar=True):
        self.avanzado = bool(on)
        if guardar:
            ajustes().setValue("avanzado", self.avanzado)
        for c in self.chips_tecnicos:
            c.setVisible(self.avanzado)
        for w in (self.raspberry, self.sistema, self.conexion):
            self.tabs.setTabVisible(self.tabs.indexOf(w), self.avanzado)
        if not self.avanzado and self.tabs.currentWidget() in (self.raspberry, self.sistema, self.conexion):
            self.tabs.setCurrentWidget(self.pest_sem)
        self.pest_sem.set_avanzado(self.avanzado)
        self.pest_cams.set_avanzado(self.avanzado)
        self.historial.set_avanzado(self.avanzado)
        if guardar:
            self._tic_estado()
            self._tic_semaforo(forzar=True)
            self.statusBar().showMessage("Modo avanzado activado: se muestran los datos técnicos" if self.avanzado
                                         else "Modo avanzado desactivado", 4000)

    # ---- receptor
    def _crear_receptor(self):
        try:
            extra = {"db_ruta": self.db} if self.db else {}
            rec = nucleo.Receptor(puerto=self.puerto, token=self.token, retraso=self.retraso, **extra)
            rec.iniciar()
            if not self.video_activo:
                rec.set_video(False)
            self.receptor = rec
        except Exception as e:
            self.receptor = None
            QtWidgets.QMessageBox.critical(
                self, "Receptor", f"No se pudo abrir el puerto {self.puerto}:\n{e}\n\n"
                                  "¿Hay otro programa usando ese puerto? Cámbialo en Modo avanzado → Conexión.")
        self.conexion.actualizar_comando()

    def aplicar_ajustes(self, puerto, token, retraso):
        self.retraso = retraso
        if puerto == self.puerto and token == self.token and self.receptor is not None:
            self.receptor.set_retraso(retraso)
            self.statusBar().showMessage(f"Retraso de visualización: {fmt_n(retraso)} s", 5000)
            return
        viejo = self.receptor
        self.receptor = None
        self.puerto, self.token = puerto, token
        for rc in self.pest_cams.mosaico.recuadros:
            rc.limpiar("Reiniciando el receptor…")
        self.conexion.btn_aplicar.setEnabled(False)

        def listo(_r, _e):
            self._crear_receptor()
            self.conexion.btn_aplicar.setEnabled(True)
            self.statusBar().showMessage(f"Receptor reiniciado en el puerto {puerto}", 5000)
            self.historial.pedir()
            self._tic_kpi()
        if viejo is not None:
            en_fondo(viejo.detener, listo)
        else:
            listo(None, None)

    def alternar_video(self, pausado):
        self.video_activo = not pausado
        self.pest_cams.btn_video.setText("Reanudar video" if pausado else "Pausar video")
        if self.receptor is not None:
            try:
                self.receptor.set_video(self.video_activo)
            except Exception as e:
                print("set_video:", repr(e), file=sys.stderr)
        for rc in self.pest_cams.mosaico.recuadros:
            if pausado:
                rc.limpiar("Video pausado · la Raspberry deja de enviarlo")
            else:
                rc.set_aviso("Esperando video…")

    # ---- cámara <-> calle
    def calle_de(self, nombre, i=None):
        """Calle (N/S/E/O) que mira la cámara `nombre` (según el semáforo; si no, Cam1..4 = N,S,E,O)."""
        for c, cam in self.info["camaras"].items():
            if cam == nombre:
                return c
        if i is not None and 0 <= i < len(S.CALLES) and not any(
                cam in self.nombres_cam for cam in self.info["camaras"].values()):
            return S.CALLES[i]
        return None

    def calles_ahora(self):
        """calle -> {'cam', 'n' (vehículos ahora), 'conectada'}. Usa los conteos del agente si
        hay semáforo (son los de la zona de cada calle) y si no, los vehículos en imagen."""
        ultimo = (self.est or {}).get("ultimo") or {}
        cams = {c.get("nombre"): c for c in ultimo.get("camaras") or []}
        res = {}
        for c in S.CALLES:
            nom = self.info["camaras"].get(c)
            cam = cams.get(nom) or {}
            n = None
            if self.info["fresco"] and c in self.info["conteos"]:
                n = self.info["conteos"][c]
            elif self.pi_ok and cam:
                n = cam.get("total")
            res[c] = {"cam": nom or "", "n": n, "conectada": bool(cam.get("conectada", True)) if cam else self.pi_ok}
        return res

    # ---- temporizadores
    def _cambio_pestana(self, _i):
        w = self.tabs.currentWidget()
        if w is self.historial and time.time() - self.historial.t_hist > 60:
            self.historial.pedir()
        if w is self.conexion:
            self.conexion.refrescar_sim()
        if w is self.sistema:
            self.sistema.actualizar(self.est, self.info)
        if w is self.raspberry:
            self.raspberry.actualizar()
        if w in (self.pest_sem, self.pest_cams):
            self._tic_semaforo(forzar=True)

    def _tic_video(self):
        rec = self.receptor
        if (rec is None or not self.video_activo or self.tabs.currentWidget() is not self.pest_cams
                or self.isMinimized()):
            return
        for rc in self.pest_cams.mosaico.visibles():
            try:
                rc.actualizar(rec)
            except Exception as e:
                print("cuadro:", repr(e), file=sys.stderr)

    def _tic_semaforo(self, forzar=False):
        rec = self.receptor
        sem = None
        if rec is not None and hasattr(rec, "semaforo"):
            try:
                sem = rec.semaforo()
            except Exception as e:
                print("semaforo:", repr(e), file=sys.stderr)
        self.sem = sem
        self.info = S.interpretar(sem)
        if self.isMinimized():
            return
        w = self.tabs.currentWidget()
        try:
            calles = self.calles_ahora()
            if w is self.pest_sem:
                self.pest_sem.actualizar(sem, self.info, calles, self.avanzado)
            elif w is self.pest_cams:
                self.pest_cams.actualizar_semaforo(self.info, calles)
                self._info_recuadros()
        except Exception as e:
            print("semaforo (pestaña):", repr(e), file=sys.stderr)
        if forzar:
            self._estado_general()

    def _info_recuadros(self):
        ultimo = (self.est or {}).get("ultimo") or {}
        cams = ultimo.get("camaras") or []
        por_nombre = {c.get("nombre"): c for c in cams}
        nombres = self.nombres_cam
        for i, rc in enumerate(self.pest_cams.mosaico.recuadros):
            nom = nombres[i] if i < len(nombres) else f"Cam{i + 1}"
            cam = por_nombre.get(nom) or (cams[i] if i < len(cams) else None)
            calle = self.calle_de(nom, i)
            luz = self.info["luces"].get(calle) if (calle and self.info["fresco"]) else None
            ok = bool(cam and self.pi_ok and cam.get("conectada", True))
            rc.set_info(nom, calle, cam.get("total") if ok else None, luz,
                        cam.get("fps") if ok else None, self.avanzado)

    def _estado_general(self):
        """Pastilla de estado de la cabecera, en palabras simples."""
        rec, est, info = self.receptor, self.est, self.info
        ultimo = (est or {}).get("ultimo") or {}
        sin_senal = [c.get("nombre") for c in ultimo.get("camaras") or [] if not c.get("conectada", True)]
        detenido = self.raspberry.resumen() if rec is not None else None
        if rec is None:
            txt, col, tip = "Reiniciando…", T.AMBAR, "El receptor de datos se está reiniciando."
        elif detenido:
            txt, col, tip = detenido
        elif not self.pi_ok:
            txt, col, tip = "Sin conexión con la Raspberry", T.ROJO, \
                "La Raspberry no está enviando datos. Revisa que esté encendida y en la misma red."
        elif info["hay"] and info["fresco"] and info["control"] == "respaldo":
            txt, col, tip = "Semáforo en tiempos fijos", T.AMBAR, S.CONTROL_SIMPLE["respaldo"][1]
        elif info["hay"] and not info["fresco"]:
            txt, col, tip = "Semáforo sin datos", T.AMBAR, info["explicacion"]
        elif sin_senal:
            calles = [S.NOMBRE_CALLE.get(self.calle_de(n)) or n for n in sin_senal]
            txt, col, tip = ("Cámara " + calles[0] + " sin señal") if len(calles) == 1 else \
                f"{len(calles)} cámaras sin señal", T.AMBAR, "Esas cámaras no están enviando imagen."
        else:
            txt, col, tip = "Todo funciona bien", T.VERDE, "Raspberry, cámaras y semáforo funcionando."
        self.chip_estado.set(f"<b>{txt}</b>", col)
        self.chip_estado.setToolTip(tip)

    def _tic_estado(self):
        rec = self.receptor
        try:
            est = rec.estado() if rec is not None else None
        except Exception as e:
            print("estado:", repr(e), file=sys.stderr)
            est = None
        self.est = est
        ahora = time.time()
        antes = self.pi_ok
        self.pi_ok = bool(est and est.get("pi_conectada"))
        if self.pi_ok and not antes:             # recién conectada: totales del día pronto
            QtCore.QTimer.singleShot(3000, self._tic_kpi)
        ultimo = (est or {}).get("ultimo") or None
        nombres = list((est or {}).get("camaras") or [])
        if not nombres and ultimo:
            nombres = [c.get("nombre", f"Cam{i + 1}") for i, c in enumerate(ultimo.get("camaras", []))]
        if nombres:
            self.nombres_cam = nombres

        self.raspberry.revisar_respuestas()
        d = datetime.datetime.now()
        poner_texto(self.lbl_reloj, f"{DIAS[d.weekday()]} {d.day} {MESES[d.month - 1]} · {d:%H:%M}")
        self._estado_general()

        if self.avanzado:
            t_ult = (est or {}).get("t_ultimo") or 0
            self.chip_act.set(f"Actualizado <b>{hace(ahora - t_ult) if t_ult else '–'}</b>")
            temp = ultimo.get("temp") if ultimo else None
            fps = ultimo.get("fps") if ultimo else None
            if temp is not None:
                col = T.ROJO if temp >= 80 else T.T1
                self.chip_cpu.set(f"CPU <b style='color:{col}'>{fmt_n(float(temp))} °C</b>")
            else:
                self.chip_cpu.set("CPU <b>–</b>")
            self.chip_yolo.set(f"YOLO <b>{fmt_n(float(fps))} análisis/s</b>" if fps is not None else "YOLO <b>–</b>")

        w = self.tabs.currentWidget()
        if w is self.pest_cams:
            self._tic_estado_camaras(est, rec)
        elif w is self.sistema:
            self.sistema.actualizar(est, self.info)
        elif w is self.raspberry:
            self.raspberry.actualizar()
        elif w is self.conexion:
            self.conexion.refrescar_estado(est, rec is not None)
            self.conexion.refrescar_sim()

    def _tic_estado_camaras(self, est, rec):
        v = self.pest_cams
        nombres = self.nombres_cam
        ultimo = (est or {}).get("ultimo") or {}
        cams = ultimo.get("camaras") or []
        por_nombre = {c.get("nombre"): c for c in cams}
        v.mosaico.set_n(len(nombres) if nombres else 4)
        self._info_recuadros()
        for i, rc in enumerate(v.mosaico.recuadros):
            nom = nombres[i] if i < len(nombres) else f"Cam{i + 1}"
            cam = por_nombre.get(nom) or (cams[i] if i < len(cams) else None)
            if not self.video_activo:
                continue
            if rec is None:
                rc.set_aviso("Reiniciando el receptor…")
            elif not self.pi_ok:
                rc.set_aviso("Esperando a la Raspberry…")
            elif cam is not None and not cam.get("conectada", True):
                rc.set_aviso("Sin señal de la cámara")
            else:
                rc.set_aviso("Esperando video…")
        if self.avanzado:
            fps = ultimo.get("fps")
            v.m_yolo.set(f"{fmt_n(float(fps))} /s" if fps is not None else "–")
            kbps = float((est or {}).get("video_kbps") or 0)
            cps = float((est or {}).get("cuadros_por_s") or 0)
            if self.video_activo:
                v.m_kbps.set(f"{fmt_n(kbps, 0) if kbps >= 100 else fmt_n(kbps)} kbps")
                v.m_cps.set(f"{fmt_n(cps)} /s")
            else:
                v.m_kbps.set("en pausa", T.T3)
                v.m_cps.set("en pausa", T.T3)
            ret = (est or {}).get("retraso")
            v.m_ret.set(f"{fmt_n(float(ret))} s" if ret else "–")

    def _tic_kpi(self):
        rec = self.receptor
        if rec is None:
            return

        def trabajo():
            h1 = rec.historial(1, 60)
            hoy0 = medianoche()
            fin = (int(time.time()) // 900 + 1) * 900
            hoy = rec.historial((fin - hoy0) / 3600, 900)
            por_cam = {}
            for n, c in (hoy.get("camaras") or {}).items():
                por_cam[n] = sum(v or 0 for t, v in zip(hoy.get("ts") or [], c.get("flujo") or []) if t >= hoy0)
            return h1.get("flujo_total"), por_cam, hoy.get("categorias") or {}

        def listo(r, err):
            if err is not None:
                print("KPIs:", repr(err), file=sys.stderr)
                return
            self.hora_total, self.hoy_por_cam, self.hoy_cats = r
            self.hoy_total = sum(self.hoy_por_cam.values())
            self._pintar_kpis()
        en_fondo(trabajo, listo)

    def _pintar_kpis(self):
        self.pest_sem.set_kpis(self.hoy_total, self.hora_total, self.hoy_cats)
        por_calle = {}
        for i, (n, v) in enumerate((self.hoy_por_cam or {}).items()):
            c = self.calle_de(n, self.nombres_cam.index(n) if n in self.nombres_cam else i)
            if c:
                por_calle[c] = por_calle.get(c, 0) + v
        self.pest_cams.set_hoy(por_calle, self.hoy_total or 0)

    def _tic_historial(self):
        if self.tabs.currentWidget() is self.historial and self.historial.clave != "ayer":
            self.historial.pedir()

    def closeEvent(self, ev):
        for t in (self.t_video, self.t_estado, self.t_sem, self.t_kpi, self.t_hist):
            t.stop()
        self.statusBar().showMessage("Cerrando…")
        QtWidgets.QApplication.processEvents()
        for obj in (self.receptor, self.simulador, getattr(self, "faro", None)):
            if obj is None:
                continue
            try:
                obj.detener()
            except Exception as e:
                print("al cerrar:", repr(e), file=sys.stderr)
        super().closeEvent(ev)


# ----------------------------------------------------------------------------- estilo
def _flechas():
    """Crea las flechitas SVG de los QSpinBox (una por tema) en %TEMP% y devuelve sus rutas."""
    import tempfile
    carpeta = os.path.join(tempfile.gettempdir(), "monitor_trafico_ui")
    os.makedirs(carpeta, exist_ok=True)
    rutas = {}
    for nombre, puntos in (("arriba", "1,7 5,3 9,7"), ("abajo", "1,3 5,7 9,3")):
        ruta = os.path.join(carpeta, f"{nombre}_{T.nombre}.svg")
        if not os.path.exists(ruta):
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(f'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" viewBox="0 0 10 10">'
                        f'<polyline points="{puntos}" fill="none" stroke="{T.T2}" stroke-width="1.6" '
                        f'stroke-linecap="round" stroke-linejoin="round"/></svg>')
        rutas[nombre] = ruta.replace("\\", "/")
    ruta = os.path.join(carpeta, "visto.svg")            # la marca de las casillas (blanca, sobre el acento)
    if not os.path.exists(ruta):
        with open(ruta, "w", encoding="utf-8") as f:
            f.write('<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
                    '<polyline points="2.2,6.3 4.9,8.9 9.8,3.2" fill="none" stroke="#ffffff" stroke-width="1.9" '
                    'stroke-linecap="round" stroke-linejoin="round"/></svg>')
    rutas["visto"] = ruta.replace("\\", "/")
    return rutas


def estilo_qss():
    fl = _flechas()
    return f"""
    QWidget {{ color: {T.T1}; }}
    QMainWindow, QWidget#raiz {{ background: {T.BG}; }}
    QWidget#transparente {{ background: transparent; }}
    QScrollArea {{ background: transparent; border: none; }}
    QScrollArea > QWidget > QWidget#transparente {{ background: transparent; }}
    QLabel {{ background: transparent; }}
    QLabel[rol="h1"] {{ font-size: 16pt; font-weight: 700; }}
    QLabel[rol="h2"] {{ font-size: 11pt; font-weight: 650; }}
    QLabel[rol="sub"] {{ color: {T.T2}; }}
    QLabel[rol="muted"] {{ color: {T.T3}; font-size: 9pt; }}
    QLabel[rol="reloj"] {{ color: {T.T2}; font-size: 10pt; font-weight: 600; }}
    QLabel[rol="valor"] {{ font-weight: 600; }}
    QLabel[rol="valor-grande"] {{ font-size: 13pt; font-weight: 700; }}
    QLabel[rol="chip"] {{ color: {T.T2}; font-size: 9pt; }}
    QLabel[rol="kpi"] {{ font-size: 19pt; font-weight: 700; }}
    QLabel[rol="kpi-sem"] {{ font-size: 15pt; font-weight: 700; }}
    QLabel[rol="grande"] {{ font-size: 22pt; font-weight: 750; }}
    QLabel[rol="grande-2"] {{ font-size: 15pt; font-weight: 700; }}
    QLabel[rol="mini"] {{ font-size: 12pt; font-weight: 650; }}
    QLabel#aviso {{ color: {T.T2}; background: {T.AVISO_BG}; border: 1px solid {T.AVISO_BORDE}; border-radius: 8px;
                    padding: 9px 11px; }}
    QFrame#tarjeta {{ background: {T.S1}; border: 1px solid {T.BORDE}; border-radius: 14px; }}
    QFrame#separador {{ background: {T.BORDE}; border: none; }}
    QFrame#kpi {{ background: {T.S2 if T.oscuro() else T.S1}; border: {'none' if T.oscuro() else f'1px solid {T.BORDE}'};
                  border-radius: 12px; }}
    QFrame#chip {{ background: {T.S1}; border: 1px solid {T.BORDE}; border-radius: 14px; }}
    QFrame#chip-estado {{ background: {T.S1}; border: 1px solid {T.BORDE}; border-radius: 15px; }}
    QFrame#chip-estado QLabel {{ color: {T.T1}; font-size: 10pt; }}
    QTabWidget::pane {{ border: none; border-top: 1px solid {T.BORDE}; }}
    QTabBar {{ background: transparent; }}
    QTabBar::tab {{ background: transparent; color: {T.T3}; padding: 9px 20px 10px 20px; border: none;
                    border-bottom: 3px solid transparent; font-weight: 650; font-size: 11pt; }}
    QTabBar::tab:selected {{ color: {T.T1}; border-bottom: 3px solid {T.ACENTO}; }}
    QTabBar::tab:hover:!selected {{ color: {T.T2}; }}
    QPushButton {{ background: {T.S2 if T.oscuro() else T.S1}; color: {T.T1}; border: 1px solid {T.BORDE};
                   border-radius: 8px; padding: 6px 12px; }}
    QPushButton:hover {{ border-color: {T.T3}; }}
    QPushButton:pressed {{ background: {T.S3}; }}
    QPushButton:checked {{ background: {T.T1}; color: {T.S1}; border-color: {T.T1}; }}
    QPushButton:disabled {{ color: {T.DESACTIVADO}; border-color: {T.BORDE}; }}
    QPushButton[rol="segmento"] {{ padding: 7px 16px; font-weight: 600; }}
    QPushButton[rol="primario"] {{ background: {T.PRIMARIO}; border-color: {T.PRIMARIO_BORDE};
                                   color: {T.PRIMARIO_TEXTO}; font-weight: 600; }}
    QPushButton[rol="primario"]:hover {{ background: {T.PRIMARIO_HOVER}; border-color: {T.VERDE}; }}
    QPushButton[rol="primario"]:disabled {{ background: {T.S2}; border-color: {T.BORDE}; color: {T.DESACTIVADO}; }}
    QCheckBox, QRadioButton {{ color: {T.T2}; spacing: 8px; }}
    QCheckBox:disabled, QRadioButton:disabled {{ color: {T.T3}; }}
    QCheckBox::indicator, QRadioButton::indicator {{ width: 15px; height: 15px; border: 1px solid {T.T3};
                   background: {T.MONO_BG}; }}
    QCheckBox::indicator {{ border-radius: 4px; }}
    QRadioButton::indicator {{ border-radius: 8px; }}
    QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {T.T2}; }}
    QCheckBox::indicator:checked {{ background: {T.ACENTO}; border-color: {T.ACENTO}; image: url("{fl['visto']}"); }}
    QRadioButton::indicator:checked {{ background: #ffffff; border: 5px solid {T.ACENTO}; width: 7px; height: 7px; }}
    QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{ border-color: {T.BORDE}; background: {T.S2}; }}
    QCheckBox::indicator:checked:disabled {{ background: {T.T3}; border-color: {T.T3}; }}
    QRadioButton::indicator:checked:disabled {{ background: {T.S2}; border: 5px solid {T.T3}; width: 7px; height: 7px; }}
    QComboBox {{ background: {T.MONO_BG}; color: {T.T1}; border: 1px solid {T.BORDE}; border-radius: 6px;
                 padding: 5px 8px; }}
    QComboBox:hover {{ border-color: {T.T3}; }}
    QComboBox:disabled {{ color: {T.T3}; }}
    QComboBox::drop-down {{ border: none; width: 24px; }}
    QComboBox::down-arrow {{ image: url("{fl['abajo']}"); width: 9px; height: 9px; }}
    QComboBox QAbstractItemView {{ background: {T.S1}; color: {T.T1}; border: 1px solid {T.BORDE};
                 selection-background-color: {T.SELECCION}; selection-color: {T.T1}; outline: none; }}
    QLabel#comando {{ color: {T.T2}; background: {T.MONO_BG}; border: 1px solid {T.BORDE}; border-radius: 6px;
                      padding: 7px 9px; font-family: Consolas, "Cascadia Mono", monospace; font-size: 9pt; }}
    QLineEdit, QAbstractSpinBox, QPlainTextEdit {{ background: {T.MONO_BG}; color: {T.T1}; border: 1px solid {T.BORDE};
                   border-radius: 6px; padding: 5px 8px; selection-background-color: {T.ACENTO}; }}
    QAbstractSpinBox {{ padding-right: 24px; }}
    QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ subcontrol-origin: border; width: 20px;
                   background: {T.S2}; border: none; border-left: 1px solid {T.BORDE}; }}
    QAbstractSpinBox::up-button {{ subcontrol-position: top right; border-top-right-radius: 6px; }}
    QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; border-bottom-right-radius: 6px;
                   border-top: 1px solid {T.BORDE}; }}
    QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: {T.S3}; }}
    QAbstractSpinBox::up-arrow {{ image: url("{fl['arriba']}"); width: 9px; height: 9px; }}
    QAbstractSpinBox::down-arrow {{ image: url("{fl['abajo']}"); width: 9px; height: 9px; }}
    QAbstractSpinBox::up-arrow:disabled, QAbstractSpinBox::down-arrow:disabled {{ image: none; }}
    QLineEdit:focus, QAbstractSpinBox:focus, QPlainTextEdit:focus {{ border-color: {T.T3}; }}
    QLineEdit:disabled, QAbstractSpinBox:disabled {{ color: {T.T3}; }}
    QLineEdit:read-only {{ color: {T.T2}; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {T.SCROLL}; border-radius: 3px; min-height: 30px; }}
    QScrollBar::handle:vertical:hover {{ background: {T.SCROLL_HOVER}; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
    QScrollBar::handle:horizontal {{ background: {T.SCROLL}; border-radius: 3px; min-width: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QTableWidget {{ background: {T.S1}; alternate-background-color: {T.TABLA_ALT}; border: none;
                    gridline-color: {T.BORDE}; selection-background-color: {T.SELECCION}; selection-color: {T.T1}; }}
    QHeaderView::section {{ background: {T.S1}; color: {T.T2}; border: none; border-bottom: 1px solid {T.BORDE};
                            padding: 5px 10px; font-weight: 600; }}
    QTableCornerButton::section {{ background: {T.S1}; border: none; }}
    QToolTip {{ background: {T.S1}; color: {T.T1}; border: 1px solid {T.BORDE}; padding: 6px 8px; }}
    QStatusBar {{ color: {T.T2}; background: {T.BG}; }}
    QStatusBar::item {{ border: none; }}
    QMessageBox, QDialog {{ background: {T.S1}; }}
    """


def aplicar_tema(app, nombre=None):
    if nombre:
        T.usar(nombre)
    app.setStyle("Fusion")
    pal = QtGui.QPalette()
    for rol, col in ((QtGui.QPalette.Window, T.BG), (QtGui.QPalette.WindowText, T.T1), (QtGui.QPalette.Base, T.S1),
                     (QtGui.QPalette.AlternateBase, T.TABLA_ALT), (QtGui.QPalette.Text, T.T1),
                     (QtGui.QPalette.Button, T.S2), (QtGui.QPalette.ButtonText, T.T1),
                     (QtGui.QPalette.ToolTipBase, T.S1), (QtGui.QPalette.ToolTipText, T.T1),
                     (QtGui.QPalette.Highlight, T.ACENTO), (QtGui.QPalette.HighlightedText, "#ffffff"),
                     (QtGui.QPalette.PlaceholderText, T.T3), (QtGui.QPalette.Link, T.AZUL)):
        pal.setColor(rol, QtGui.QColor(col))
    pal.setColor(QtGui.QPalette.Disabled, QtGui.QPalette.Text, QtGui.QColor(T.T3))
    pal.setColor(QtGui.QPalette.Disabled, QtGui.QPalette.ButtonText, QtGui.QColor(T.T3))
    app.setPalette(pal)
    f = app.font()
    f.setPointSizeF(10)
    app.setFont(f)
    app.setStyleSheet(estilo_qss())


def cargar_nucleo(falso):
    global nucleo
    if AQUI not in sys.path:
        sys.path.insert(0, AQUI)
    if falso:
        import _nucleo_falso as mod
    else:
        import nucleo as mod
    nucleo = mod
    return mod


def argumentos(argv=None):
    ap = argparse.ArgumentParser(description="Monitor de tráfico (programa de escritorio de la laptop)")
    ap.add_argument("--puerto", type=int, default=8000, help="puerto donde se conecta la Raspberry (8000)")
    ap.add_argument("--token", default="cambia-esto", help="token que debe usar la Raspberry")
    ap.add_argument("--retraso", type=float, default=1.0, help="retraso de visualización del video en s (1.0)")
    ap.add_argument("--falso", action="store_true", help="usar datos sintéticos (sin Raspberry)")
    ap.add_argument("--db", default=None, help="ruta de la base SQLite del historial (por defecto, la del núcleo)")
    ap.add_argument("--tema", choices=["claro", "oscuro"], default=None,
                    help="tema al abrir (por defecto, el último que usaste)")
    ap.add_argument("--avanzado", action="store_true", help="abrir con el modo avanzado activado")
    return ap.parse_args(argv)


def crear_app(argv=None):
    """Crea QApplication y la ventana (también lo usan los scripts de prueba)."""
    global _puente
    args = argumentos(argv)
    cargar_nucleo(args.falso)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    app.setApplicationName("Monitor de tráfico")
    cfg = ajustes()
    tema = args.tema or str(cfg.value("tema", "oscuro"))
    avanzado = args.avanzado or _bool(cfg.value("avanzado", False))
    aplicar_tema(app, tema)
    _puente = _Puente()
    ventana = Ventana(puerto=args.puerto, token=args.token, retraso=args.retraso, falso=args.falso, db=args.db,
                      avanzado=avanzado)
    return app, ventana


def main():
    app, ventana = crear_app()
    ventana.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
