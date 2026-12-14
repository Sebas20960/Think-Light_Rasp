# =============================================================================
# semaforo_ui.py  -  Piezas del semáforo para el Monitor de tráfico (app.py).
#
# El semáforo con RL corre en la Raspberry (semaforo/principal_pi.py) y su estado llega por
# la conexión de siempre (mensaje 'semaforo', ver nucleo.semaforo()). Aquí está:
#   * interpretar(sem): traduce ese estado a datos simples (qué calles tienen verde, cuánto
#     llevan, cuántos vehículos hay en cada calle, quién decide...).
#   * Cruce: dibujo del cruce visto desde arriba con las luces y los vehículos de cada calle.
#   * FilasCalles: lista compacta de calles (punto de color, nombre, número, estado).
#   * PanelAvanzado: lo técnico (modo avanzado): valores Q del agente, máscara de fases
#     permitidas, decisiones recientes y línea de tiempo de los últimos 15 min.
#
# Se activa o desactiva en la Raspberry: raspberry/rl_zonas.json -> "interfaz": true/false.
# Los colores salen de tema.py (modo claro / oscuro).
# =============================================================================
import datetime
import time

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt

import tema as T

# nombre de cada calle (contrato: N/S = Universitaria, E = Dulanto, O = La Mar)
CALLES = ("N", "S", "E", "O")
NOMBRE_CALLE = {"N": "Norte", "S": "Sur", "E": "Este", "O": "Oeste"}
VIA = {"N": "Av. Universitaria", "S": "Av. Universitaria", "E": "Dulanto", "O": "La Mar"}
CAMARA_POR_DEFECTO = {"N": "Cam1", "S": "Cam2", "E": "Cam3", "O": "Cam4"}
VENTANA_LINEA_S = 15 * 60


def color_control(control):
    return {"agente": T.VERDE, "recuperando": T.AZUL, "respaldo": T.AMBAR}.get(control, T.T3)


# Textos para cualquier persona (modo normal) y técnicos (modo avanzado)
CONTROL_SIMPLE = {
    "agente": ("Se ajusta solo",
               "Un sistema inteligente decide cuánto dura cada luz verde según los vehículos que ven "
               "las cámaras."),
    "recuperando": ("Volviendo a ajustarse solo",
                    "Las cámaras volvieron a enviar datos: en unos segundos el semáforo vuelve a "
                    "ajustarse solo."),
    "respaldo": ("Tiempos fijos",
                 "Por ahora las cámaras no envían datos, así que por seguridad el semáforo usa "
                 "tiempos fijos."),
}
CONTROL_TECNICO = {
    "agente": ("Agente RL", "El modelo DDQN decide qué fase va en verde."),
    "recuperando": ("Recuperando", "Volvieron los conteos: el agente retoma el control en unos segundos."),
    "respaldo": ("Ciclo fijo", "Respaldo: no llegan conteos de YOLO, el semáforo usa su plan fijo."),
}


def nombres_calles(calles):
    """['E', 'O'] -> 'Este y Oeste'."""
    n = [NOMBRE_CALLE.get(c, c) for c in calles]
    if not n:
        return "–"
    return n[0] if len(n) == 1 else ", ".join(n[:-1]) + " y " + n[-1]


def vias_de(calles):
    vias = []
    for c in calles:
        v = VIA.get(c)
        if v and v not in vias:
            vias.append(v)
    return " y ".join(vias)


def _color_fase(fid, ids):
    try:
        return T.COLORES_FASE[ids.index(fid) % len(T.COLORES_FASE)]
    except ValueError:
        return T.T3


def resumen(sem):
    """(texto técnico corto, color, explicación) del estado general. sem = receptor.semaforo()."""
    if sem is None:
        return "Sin datos", T.T3, "Todavía no llega información del semáforo."
    d = sem.get("datos") or {}
    if not sem.get("pi_conectada"):
        return "Sin Raspberry", T.ROJO, "La Raspberry no está conectada: no se sabe qué hace el semáforo."
    if not d.get("conectado"):
        return "Desconectado", T.ROJO, ("El semáforo no está conectado al conteo"
                                        + (f" ({d.get('motivo')})." if d.get("motivo") else "."))
    if sem.get("edad", 0) > 6:
        return "Sin datos", T.ROJO, f"Hace {int(sem['edad'])} s que no llega el estado del semáforo."
    est = d.get("estado")
    if not est:
        return "Conectado", T.T3, "Conectado, pero sin detalle: en la Pi pon enviar_luces = true en semaforo/pi.json."
    texto, expl = CONTROL_TECNICO.get(est.get("control"), (str(est.get("control")), ""))
    return texto, color_control(est.get("control")), expl


def interpretar(sem):
    """Estado del semáforo en datos simples. Siempre devuelve un dict (vacío si no hay datos)."""
    texto, color, expl = resumen(sem)
    d = (sem or {}).get("datos") or {}
    est = d.get("estado") or {}
    fresco = sem is not None and texto not in ("Sin Raspberry", "Desconectado", "Sin datos")
    if not fresco:
        est = {}
    cfg = est.get("config") or (sem or {}).get("config") or {}
    fases = {f["id"]: f for f in cfg.get("fases") or [] if isinstance(f, dict) and "id" in f}
    orden = cfg.get("calles") or list(CALLES)
    luces = dict(d.get("luces") or {}) if fresco else {}
    fase = fases.get(est.get("fase"), {})
    camaras = dict(CAMARA_POR_DEFECTO)
    camaras.update({k: v for k, v in (d.get("calles") or {}).items() if v})
    return {
        "hay": sem is not None,                     # la Pi alguna vez mandó el semáforo
        "fresco": fresco and bool(est),             # hay estado completo y reciente
        "texto": texto, "color": color, "explicacion": expl,
        "control": est.get("control"),
        "luces": luces,
        "verdes": [c for c in CALLES if luces.get(c) == "V"],
        "ambar": [c for c in CALLES if luces.get(c) == "A"],
        "etapa": est.get("etapa"),
        "fase": est.get("fase"),
        "fase_nombre": fase.get("nombre") or (f"Fase {est.get('fase')}" if est.get("fase") else ""),
        "fase_calles": list(fase.get("verde") or []),
        "verde_min": fase.get("verde_min_s"), "verde_max": fase.get("verde_max_s"),
        "t_fase": est.get("t_fase"),
        "prox": est.get("prox_decision_s"),
        "rojo_max": cfg.get("rojo_max_s"),
        "ambar_s": cfg.get("ambar_s", 3),
        "rojo": dict(zip(orden, est.get("rojo") or [])),
        "conteos": dict(zip(orden, est.get("conteos") or [])),
        "edad_conteos": est.get("edad_conteos_s"),
        "atraso_max": est.get("atraso_max_s"),
        "decision": est.get("decision") or {},
        "fases": fases, "ids": list(fases),
        "camaras": camaras,                         # calle -> nombre de la cámara
        "enviando": bool(d.get("enviando")), "conectado": bool(d.get("conectado")),
        "motivo": d.get("motivo"),
        "t": est.get("t"),
    }


def verde_promedio(historia, ventana=VENTANA_LINEA_S):
    """Duración media (s) de los verdes completos de los últimos `ventana` s, o None."""
    ahora = time.time()
    tramos, inicio, previo = [], None, None
    for t, fase, _control, etapa in historia or []:
        clave = (fase, etapa)
        if clave != previo:
            if inicio is not None and previo[1] == "verde" and inicio >= ahora - ventana:
                tramos.append(t - inicio)
            inicio, previo = t, clave
    tramos = [x for x in tramos if x >= 3]
    return sum(tramos) / len(tramos) if tramos else None


def _etiqueta(texto, rol=None):
    lbl = QtWidgets.QLabel(texto)
    if rol:
        lbl.setProperty("rol", rol)
    return lbl


def _tarjeta(titulo):
    f = QtWidgets.QFrame()
    f.setObjectName("tarjeta")
    lay = QtWidgets.QVBoxLayout(f)
    lay.setContentsMargins(16, 14, 16, 16)
    lay.setSpacing(10)
    cab = QtWidgets.QHBoxLayout()
    cab.setSpacing(8)
    cab.addWidget(_etiqueta(titulo, "h2"))
    cab.addStretch(1)
    lay.addLayout(cab)
    f.cabecera = cab
    return f, lay


def _pastilla(p, rect, texto, color, fuente):
    """Pastilla redondeada con fondo suave del color y texto del mismo color."""
    fondo = QtGui.QColor(color)
    fondo.setAlpha(46 if T.oscuro() else 30)
    p.setPen(Qt.NoPen)
    p.setBrush(fondo)
    p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
    p.setFont(fuente)
    p.setPen(QtGui.QColor(color))
    p.drawText(rect, Qt.AlignCenter, texto)


# ----------------------------------------------------------------------------- piezas
class Progreso(QtWidgets.QWidget):
    def __init__(self, alto=8):
        super().__init__()
        self.setFixedHeight(alto)
        self.frac, self.color = 0.0, None

    def set(self, frac, color=None):
        frac = max(0.0, min(1.0, float(frac)))
        if abs(frac - self.frac) > 1e-3 or color != self.color:
            self.frac, self.color = frac, color
            self.update()

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        r = QtCore.QRectF(self.rect())
        rad = r.height() / 2
        p.setBrush(QtGui.QColor(T.S2 if not T.oscuro() else T.BORDE))
        p.drawRoundedRect(r, rad, rad)
        if self.frac > 0:
            p.setBrush(QtGui.QColor(self.color or T.VERDE))
            p.drawRoundedRect(QtCore.QRectF(0, 0, max(r.height(), r.width() * self.frac), r.height()), rad, rad)
        p.end()


class Dato(QtWidgets.QFrame):
    """Tarjeta pequeña: título, valor grande (con punto de color opcional) y detalle."""

    def __init__(self, titulo, con_punto=False, con_barra=False):
        super().__init__()
        self.setObjectName("kpi")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 11)
        lay.setSpacing(2)
        lay.addWidget(_etiqueta(titulo, "sub"))
        fila = QtWidgets.QHBoxLayout()
        fila.setSpacing(8)
        self.punto = None
        if con_punto:
            self.punto = QtWidgets.QLabel()
            self.punto.setFixedSize(10, 10)
            fila.addWidget(self.punto, 0, Qt.AlignVCenter)
        self.val = QtWidgets.QLabel("–")
        self.val.setProperty("rol", "kpi-sem")
        fila.addWidget(self.val)
        fila.addStretch(1)
        lay.addLayout(fila)
        self.barra = Progreso(6) if con_barra else None
        if self.barra:
            lay.addWidget(self.barra)
        self.det = QtWidgets.QLabel("")
        self.det.setProperty("rol", "muted")
        self.det.setWordWrap(True)
        lay.addWidget(self.det)
        lay.addStretch(1)

    def set(self, valor, detalle="", color=None, color_punto=None):
        if self.val.text() != valor:
            self.val.setText(valor)
        estilo = f"color: {color};" if color else ""
        if self.val.styleSheet() != estilo:
            self.val.setStyleSheet(estilo)
        if self.det.text() != detalle:
            self.det.setText(detalle)
        if self.punto is not None:
            e = f"background: {color_punto or T.T3}; border-radius: 5px;"
            if self.punto.styleSheet() != e:
                self.punto.setStyleSheet(e)


class Cruce(QtWidgets.QWidget):
    """Dibujo del cruce visto desde arriba (norte arriba): vías, semáforo de cada calle,
    vehículos en cola y, en cada esquina, nombre de la calle, cuántos vehículos hay y PARE/SIGA."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(520, 420)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        self.luces = {}
        self.info = {}          # calle -> (cámara, vehículos, rojo_s)
        self.aviso = "Esperando datos…"
        self.atenuado = True
        self.avanzado = False

    def set(self, luces, info, aviso, atenuado, avanzado=False):
        nuevo = (dict(luces or {}), dict(info), aviso, atenuado, avanzado)
        if nuevo != (self.luces, self.info, self.aviso, self.atenuado, self.avanzado):
            self.luces, self.info, self.aviso, self.atenuado, self.avanzado = nuevo
            self.update()

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w / 2, h / 2
        a = max(34.0, min(w, h) * 0.11)                 # medio ancho de la vía
        p.fillRect(self.rect(), QtGui.QColor(T.S1))

        # vías
        p.setPen(Qt.NoPen)
        p.setBrush(QtGui.QColor(T.ASFALTO))
        p.drawRect(QtCore.QRectF(0, cy - a, w, 2 * a))
        p.drawRect(QtCore.QRectF(cx - a, 0, 2 * a, h))
        p.setPen(QtGui.QPen(QtGui.QColor(T.VEREDA), 1.2))
        for x0, x1 in ((0, cx - a), (cx + a, w)):
            p.drawLine(QtCore.QPointF(x0, cy - a), QtCore.QPointF(x1, cy - a))
            p.drawLine(QtCore.QPointF(x0, cy + a), QtCore.QPointF(x1, cy + a))
        for y0, y1 in ((0, cy - a), (cy + a, h)):
            p.drawLine(QtCore.QPointF(cx - a, y0), QtCore.QPointF(cx - a, y1))
            p.drawLine(QtCore.QPointF(cx + a, y0), QtCore.QPointF(cx + a, y1))
        pen = QtGui.QPen(QtGui.QColor(T.LINEA_VIA), 1.6)
        pen.setDashPattern([6, 6])
        p.setPen(pen)
        p.drawLine(QtCore.QPointF(0, cy), QtCore.QPointF(cx - a - 16, cy))
        p.drawLine(QtCore.QPointF(cx + a + 16, cy), QtCore.QPointF(w, cy))
        p.drawLine(QtCore.QPointF(cx, 0), QtCore.QPointF(cx, cy - a - 16))
        p.drawLine(QtCore.QPointF(cx, cy + a + 16), QtCore.QPointF(cx, h))
        p.setPen(Qt.NoPen)
        p.setBrush(QtGui.QColor(T.CEBRA))
        n_barras = 7
        paso = 2 * a / n_barras
        for i in range(n_barras):
            t = -a + i * paso + paso * 0.25
            p.drawRect(QtCore.QRectF(cx + t, cy - a - 14, paso * 0.5, 10))
            p.drawRect(QtCore.QRectF(cx + t, cy + a + 4, paso * 0.5, 10))
            p.drawRect(QtCore.QRectF(cx - a - 14, cy + t, 10, paso * 0.5))
            p.drawRect(QtCore.QRectF(cx + a + 4, cy + t, 10, paso * 0.5))

        # carril de entrada de cada calle (circulación por la derecha) y su línea de parada
        entrada = {"N": QtCore.QRectF(cx - a, 0, a, cy - a - 16),
                   "S": QtCore.QRectF(cx, cy + a + 16, a, h - cy - a - 16),
                   "E": QtCore.QRectF(cx + a + 16, cy - a, w - cx - a - 16, a),
                   "O": QtCore.QRectF(0, cy, cx - a - 16, a)}
        parada = {"N": (QtCore.QPointF(cx - a, cy - a - 18), QtCore.QPointF(cx, cy - a - 18)),
                  "S": (QtCore.QPointF(cx, cy + a + 18), QtCore.QPointF(cx + a, cy + a + 18)),
                  "E": (QtCore.QPointF(cx + a + 18, cy - a), QtCore.QPointF(cx + a + 18, cy)),
                  "O": (QtCore.QPointF(cx - a - 18, cy), QtCore.QPointF(cx - a - 18, cy + a))}
        for c in CALLES:
            luz = None if self.atenuado else self.luces.get(c)
            con_paso = luz in ("V", "A")
            if con_paso:
                col = QtGui.QColor(T.VERDE if luz == "V" else T.AMBAR)
                col.setAlpha(40)
                p.setPen(Qt.NoPen)
                p.setBrush(col)
                p.drawRect(entrada[c])
                self._flecha(p, c, entrada[c], T.VERDE if luz == "V" else T.AMBAR)
            self._autos(p, c, entrada[c], a, self.info.get(c, ("", None, None))[1], 56 if con_paso else 8)
            col_parada = {"V": T.VERDE, "A": T.AMBAR, "R": T.ROJO}.get(luz, T.T3)
            p.setPen(QtGui.QPen(QtGui.QColor(col_parada), 3, Qt.SolidLine, Qt.FlatCap))
            p.drawLine(*parada[c])

        # semáforos y rótulos en las cuatro esquinas (junto a la entrada de cada calle)
        m = 16
        esquinas = {"N": QtCore.QRectF(m, m, cx - a - 2 * m, cy - a - 2 * m),
                    "E": QtCore.QRectF(cx + a + m, m, w - cx - a - 2 * m, cy - a - 2 * m),
                    "S": QtCore.QRectF(cx + a + m, cy + a + m, w - cx - a - 2 * m, h - cy - a - 2 * m),
                    "O": QtCore.QRectF(m, cy + a + m, cx - a - 2 * m, h - cy - a - 2 * m)}
        for c in CALLES:
            self._rotulo(p, c, esquinas[c])

        if self.aviso:
            f = QtGui.QFont(self.font())
            f.setPointSizeF(10)
            f.setWeight(QtGui.QFont.DemiBold)
            p.setFont(f)
            fm = QtGui.QFontMetricsF(f)
            ancho = min(w - 40, fm.horizontalAdvance(self.aviso) + 36)
            r = QtCore.QRectF(cx - ancho / 2, cy - 20, ancho, 40)
            p.setPen(QtGui.QPen(QtGui.QColor(T.BORDE), 1))
            fondo = QtGui.QColor(T.S1)
            fondo.setAlpha(240)
            p.setBrush(fondo)
            p.drawRoundedRect(r, 10, 10)
            p.setPen(QtGui.QColor(T.T2))
            p.drawText(r, Qt.AlignCenter, fm.elidedText(self.aviso, Qt.ElideRight, ancho - 24))
        p.end()

    def _autos(self, p, c, r, a, n, desde):
        """Vehículos en cola en el carril de entrada (como mucho los que entran en el dibujo)."""
        if not n:
            return
        largo, ancho, sep = a * 0.62, a * 0.46, a * 0.22
        vertical = c in ("N", "S")
        disponible = (r.height() if vertical else r.width()) - desde - 4
        cabe = int(max(0, disponible) // (largo + sep))
        k_max = min(int(round(n)), cabe)
        col = QtGui.QColor(T.AUTO)
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        for k in range(k_max):
            d = desde + k * (largo + sep)
            if c == "N":
                rr = QtCore.QRectF(r.center().x() - ancho / 2, r.bottom() - d - largo, ancho, largo)
            elif c == "S":
                rr = QtCore.QRectF(r.center().x() - ancho / 2, r.top() + d, ancho, largo)
            elif c == "E":
                rr = QtCore.QRectF(r.left() + d, r.center().y() - ancho / 2, largo, ancho)
            else:
                rr = QtCore.QRectF(r.right() - d - largo, r.center().y() - ancho / 2, largo, ancho)
            p.drawRoundedRect(rr, 4, 4)

    def _flecha(self, p, c, r, color):
        """Flecha en el sentido del tránsito que tiene paso."""
        col = QtGui.QColor(color)
        col.setAlpha(170)
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        L, A = 26.0, 9.0
        if c == "N":
            x, y, d = r.center().x(), r.bottom() - 24, (0, 1)
        elif c == "S":
            x, y, d = r.center().x(), r.top() + 24, (0, -1)
        elif c == "E":
            x, y, d = r.left() + 24, r.center().y(), (-1, 0)
        else:
            x, y, d = r.right() - 24, r.center().y(), (1, 0)
        dx, dy = d
        px, py = -dy, dx
        punta = QtCore.QPointF(x + dx * L / 2, y + dy * L / 2)
        base = QtCore.QPointF(x - dx * L / 2, y - dy * L / 2)
        cuerpo = QtGui.QPolygonF([
            QtCore.QPointF(base.x() + px * 3, base.y() + py * 3),
            QtCore.QPointF(punta.x() - dx * 10 + px * 3, punta.y() - dy * 10 + py * 3),
            QtCore.QPointF(punta.x() - dx * 10 + px * A, punta.y() - dy * 10 + py * A),
            punta,
            QtCore.QPointF(punta.x() - dx * 10 - px * A, punta.y() - dy * 10 - py * A),
            QtCore.QPointF(punta.x() - dx * 10 - px * 3, punta.y() - dy * 10 - py * 3),
            QtCore.QPointF(base.x() - px * 3, base.y() - py * 3)])
        p.drawPolygon(cuerpo)

    def _rotulo(self, p, c, r):
        luz = None if self.atenuado else self.luces.get(c)
        cam, n, rojo = self.info.get(c, ("", None, None))
        # semáforo (3 luces en horizontal) en la esquina del cuadrante junto a la línea de parada;
        # el texto va al lado, hacia afuera
        d = 18.0
        cab = QtCore.QRectF(0, 0, 3 * d + 4 * 7, d + 14)
        derecha = c in ("E", "S")
        arriba = c in ("N", "E")
        cab.moveTo(r.left() if derecha else r.right() - cab.width(),
                   r.bottom() - cab.height() if arriba else r.top())
        p.setPen(QtGui.QPen(QtGui.QColor(T.VEREDA), 1))
        p.setBrush(QtGui.QColor(T.CAJA_LUZ))
        p.drawRoundedRect(cab, 9, 9)
        for j, letra in enumerate("RAV"):
            centro = QtCore.QPointF(cab.left() + 7 + d / 2 + j * (d + 7), cab.center().y())
            if luz == letra:
                base = QtGui.QColor({"R": T.ROJO, "A": T.AMBAR, "V": T.VERDE}[letra])
                halo = QtGui.QRadialGradient(centro, d)
                c1 = QtGui.QColor(base)
                c1.setAlpha(110)
                c2 = QtGui.QColor(base)
                c2.setAlpha(0)
                halo.setColorAt(0, c1)
                halo.setColorAt(1, c2)
                p.setPen(Qt.NoPen)
                p.setBrush(halo)
                p.drawEllipse(centro, d, d)
                p.setBrush(base)
            else:
                p.setPen(Qt.NoPen)
                p.setBrush(QtGui.QColor(T.APAGADO))
            p.drawEllipse(centro, d / 2, d / 2)

        # texto: calle; vía (y cámara en modo avanzado); vehículos; PARE / SIGA
        base_f = QtGui.QFont(self.font())
        f1 = QtGui.QFont(base_f)
        f1.setPointSizeF(12.5)
        f1.setWeight(QtGui.QFont.DemiBold)
        f2 = QtGui.QFont(base_f)
        f2.setPointSizeF(9)
        f3 = QtGui.QFont(base_f)
        f3.setPointSizeF(15)
        f3.setWeight(QtGui.QFont.Bold)
        f4 = QtGui.QFont(base_f)
        f4.setPointSizeF(8.5)
        f4.setWeight(QtGui.QFont.Bold)
        lineas = [(NOMBRE_CALLE[c], f1, T.T1),
                  (VIA[c] + (f"  ·  {cam}" if (cam and self.avanzado) else ""), f2, T.T3)]
        if n is not None:
            n = int(round(n))
            lineas.append((f"{n} vehículo" + ("" if n == 1 else "s"), f3, T.T1))
        badge = None
        if luz == "V":
            badge = ("SIGA", T.VERDE)
        elif luz == "A":
            badge = ("ATENCIÓN", T.AMBAR)
        elif luz == "R":
            badge = (f"PARE · {rojo} s" if rojo else "PARE", T.ROJO)
        alturas = [QtGui.QFontMetricsF(fl).height() for _, fl, _ in lineas]
        alto_badge = 22.0 if badge else 0.0
        alto = sum(alturas) + 3 * (len(lineas) - 1) + (alto_badge + 6 if badge else 0)
        y = r.bottom() - alto if arriba else r.top()
        y = max(r.top(), min(y, r.bottom() - alto)) if alto <= r.height() else r.top()
        sep = 14
        if derecha:
            caja_x, caja_w = cab.right() + sep, r.right() - cab.right() - sep
        else:
            caja_x, caja_w = r.left(), cab.left() - sep - r.left()
        caja_w = max(10.0, caja_w)
        alin = (Qt.AlignLeft if derecha else Qt.AlignRight) | Qt.AlignVCenter
        for (texto, fl, col), hh in zip(lineas, alturas):
            p.setFont(fl)
            p.setPen(QtGui.QColor(col))
            fm = QtGui.QFontMetricsF(fl)
            p.drawText(QtCore.QRectF(caja_x, y, caja_w, hh), alin, fm.elidedText(texto, Qt.ElideRight, caja_w))
            y += hh + 3
        if badge:
            texto, col = badge
            tw = QtGui.QFontMetricsF(f4).horizontalAdvance(texto) + 20
            x = caja_x if derecha else caja_x + caja_w - tw
            _pastilla(p, QtCore.QRectF(x, y + 3, tw, alto_badge), texto, col, f4)
        p.setFont(base_f)


class FilasCalles(QtWidgets.QWidget):
    """Lista compacta: una fila por calle con punto de color, nombre, detalle, número y estado.
    filas = [(color_punto, nombre, detalle, numero_txt, estado_txt, color_estado), ...]"""
    FILA = 46

    def __init__(self, vacio="–"):
        super().__init__()
        self.filas = []
        self.vacio = vacio
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.setFixedHeight(self.FILA)

    def set(self, filas, vacio=None):
        if vacio is not None:
            self.vacio = vacio
        if filas != self.filas or not filas:
            self.filas = list(filas)
            self.setFixedHeight(max(1, len(self.filas)) * self.FILA)
            self.update()

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        w = self.width()
        base = QtGui.QFont(self.font())
        if not self.filas:
            p.setPen(QtGui.QColor(T.T3))
            p.drawText(self.rect(), Qt.AlignVCenter | Qt.AlignLeft, self.vacio)
            p.end()
            return
        f_nom = QtGui.QFont(base)
        f_nom.setWeight(QtGui.QFont.DemiBold)
        f_det = QtGui.QFont(base)
        f_det.setPointSizeF(8.5)
        f_num = QtGui.QFont(base)
        f_num.setPointSizeF(13)
        f_num.setWeight(QtGui.QFont.Bold)
        f_est = QtGui.QFont(base)
        f_est.setPointSizeF(8.5)
        f_est.setWeight(QtGui.QFont.Bold)
        fm_est = QtGui.QFontMetricsF(f_est)
        for i, (col_p, nombre, detalle, num, estado, col_e) in enumerate(self.filas):
            y = i * self.FILA
            if i:
                p.setPen(QtGui.QPen(QtGui.QColor(T.BORDE), 1))
                p.drawLine(QtCore.QPointF(0, y + 0.5), QtCore.QPointF(w, y + 0.5))
            cy = y + self.FILA / 2
            p.setPen(Qt.NoPen)
            p.setBrush(QtGui.QColor(col_p))
            p.drawEllipse(QtCore.QPointF(7, cy), 6, 6)
            ancho_est = (fm_est.horizontalAdvance(estado) + 18) if estado else 0
            x_num_der = w - ancho_est - (10 if estado else 0)
            p.setFont(f_num)
            p.setPen(QtGui.QColor(T.T1))
            ancho_num = QtGui.QFontMetricsF(f_num).horizontalAdvance(num) + 4
            p.drawText(QtCore.QRectF(x_num_der - ancho_num, y, ancho_num, self.FILA), Qt.AlignVCenter | Qt.AlignRight, num)
            texto_w = max(10.0, x_num_der - ancho_num - 24 - 8)
            p.setFont(f_nom)
            p.setPen(QtGui.QColor(T.T1))
            p.drawText(QtCore.QRectF(24, y + 5, texto_w, 20), Qt.AlignVCenter | Qt.AlignLeft,
                       QtGui.QFontMetricsF(f_nom).elidedText(nombre, Qt.ElideRight, texto_w))
            p.setFont(f_det)
            p.setPen(QtGui.QColor(T.T3))
            p.drawText(QtCore.QRectF(24, y + 24, texto_w, 16), Qt.AlignVCenter | Qt.AlignLeft,
                       QtGui.QFontMetricsF(f_det).elidedText(detalle, Qt.ElideRight, texto_w))
            if estado:
                _pastilla(p, QtCore.QRectF(w - ancho_est, cy - 10, ancho_est, 20), estado, col_e, f_est)
        p.setFont(base)
        p.end()


class BarrasQ(QtWidgets.QWidget):
    """Valor Q de cada fase en la última decisión (más alto = el agente la prefiere)."""
    FILA = 26

    def __init__(self):
        super().__init__()
        self.filas = []          # (nombre, q, color, permitida, elegida, pedida_anulada)
        self.vacio = "Aún no hay decisiones"
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.setFixedHeight(6 * self.FILA)

    def set(self, filas):
        if filas != self.filas:
            self.filas = filas
            self.setFixedHeight(max(1, len(filas)) * self.FILA)
            self.update()

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        w = self.width()
        if not self.filas:
            p.setPen(QtGui.QColor(T.T3))
            p.drawText(self.rect(), Qt.AlignCenter, self.vacio)
            p.end()
            return
        qs = [f[1] for f in self.filas]
        lo, hi = min(qs), max(qs)
        col_nom, col_val, col_tag = 112, 58, 118
        x0 = col_nom
        ancho = max(20, w - col_nom - col_val - col_tag - 12)
        base = QtGui.QFont(self.font())
        fm = QtGui.QFontMetricsF(base)
        for i, (nombre, q, color, permitida, elegida, anulada) in enumerate(self.filas):
            y = i * self.FILA
            cy = y + self.FILA / 2
            p.setPen(Qt.NoPen)
            p.setBrush(QtGui.QColor(color))
            p.drawRoundedRect(QtCore.QRectF(0, cy - 5, 4, 10), 2, 2)
            f = QtGui.QFont(base)
            f.setWeight(QtGui.QFont.DemiBold if elegida else QtGui.QFont.Normal)
            p.setFont(f)
            p.setPen(QtGui.QColor(T.T1 if elegida else (T.T2 if permitida else T.T3)))
            p.drawText(QtCore.QRectF(12, y, col_nom - 14, self.FILA), Qt.AlignVCenter | Qt.AlignLeft,
                       fm.elidedText(nombre, Qt.ElideRight, col_nom - 14))
            p.setPen(Qt.NoPen)
            p.setBrush(QtGui.QColor(T.S2 if not T.oscuro() else T.BORDE))
            p.drawRoundedRect(QtCore.QRectF(x0, cy - 4, ancho, 8), 4, 4)
            frac = (q - lo) / (hi - lo) if hi > lo else 1.0
            barra = QtGui.QColor(T.VERDE if elegida else (T.AMBAR if anulada else (T.T3 if permitida else T.BORDE)))
            p.setBrush(barra)
            p.drawRoundedRect(QtCore.QRectF(x0, cy - 4, max(8.0, ancho * frac), 8), 4, 4)
            p.setFont(base)
            p.setPen(QtGui.QColor(T.T1 if elegida else (T.T2 if permitida else T.T3)))
            p.drawText(QtCore.QRectF(x0 + ancho + 4, y, col_val, self.FILA), Qt.AlignVCenter | Qt.AlignRight,
                       f"{q:+.3f}".replace(".", ","))
            tag, col_t = None, None
            if elegida:
                tag, col_t = "elegida", T.VERDE
            elif anulada:
                tag, col_t = "pedida · anulada", T.AMBAR
            elif not permitida:
                tag, col_t = "no permitida", T.T3
            if tag:
                f2 = QtGui.QFont(base)
                f2.setPointSizeF(8.5)
                tw = QtGui.QFontMetricsF(f2).horizontalAdvance(tag) + 14
                _pastilla(p, QtCore.QRectF(w - tw, cy - 10, tw, 20), tag, col_t, f2)
                p.setFont(base)
        p.end()


class LineaTiempo(QtWidgets.QWidget):
    """Fase en verde y modo de control de los últimos 15 min."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(92)
        self.historia, self.fases, self.ids = [], {}, []

    def set(self, historia, fases):
        self.historia, self.fases = historia, fases
        self.ids = list(fases)
        self.update()

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, False)
        w = self.width()
        ahora = time.time()
        t0 = ahora - VENTANA_LINEA_S
        izq, der = 92, 8
        ancho = max(10, w - izq - der)

        def x_de(t):
            return izq + (t - t0) / VENTANA_LINEA_S * ancho

        filas = (("Fase en verde", 6, 28), ("Control", 42, 12))
        f = QtGui.QFont(self.font())
        f.setPointSizeF(8.8)
        p.setFont(f)
        for nombre, y, alto in filas:
            p.setPen(QtGui.QColor(T.T3))
            p.drawText(QtCore.QRectF(0, y, izq - 10, alto), Qt.AlignVCenter | Qt.AlignRight, nombre)
            p.fillRect(QtCore.QRectF(izq, y, ancho, alto), QtGui.QColor(T.S2))
        hist = [h for h in self.historia if h[0] >= t0 - 3]
        for i, (t, fase, control, etapa) in enumerate(hist):
            t_fin = hist[i + 1][0] if i + 1 < len(hist) else ahora
            t_fin = min(t_fin, t + 3)
            xa, xb = max(izq, x_de(t)), min(izq + ancho, x_de(t_fin))
            if xb <= xa:
                continue
            col = QtGui.QColor(_color_fase(fase, self.ids))
            if etapa != "verde":
                col = QtGui.QColor(T.AMBAR)
                col.setAlpha(150)
            p.fillRect(QtCore.QRectF(xa, 6, xb - xa + 0.6, 28), col)
            p.fillRect(QtCore.QRectF(xa, 42, xb - xa + 0.6, 12), QtGui.QColor(color_control(control)))
        p.setPen(QtGui.QColor("#ffffff"))
        inicio = None
        for i in range(len(hist) + 1):
            fin_tramo = i == len(hist) or (inicio is not None and (hist[i][1], hist[i][3]) != (hist[inicio][1], hist[inicio][3]))
            if fin_tramo and inicio is not None:
                ta = hist[inicio][0]
                tb = hist[i][0] if i < len(hist) else ahora
                xa, xb = max(izq, x_de(ta)), min(izq + ancho, x_de(tb))
                if hist[inicio][3] == "verde" and xb - xa > 60:
                    nombre = (self.fases.get(hist[inicio][1]) or {}).get("nombre", "")
                    p.drawText(QtCore.QRectF(xa + 4, 6, xb - xa - 8, 28), Qt.AlignVCenter | Qt.AlignLeft,
                               QtGui.QFontMetricsF(f).elidedText(nombre, Qt.ElideRight, xb - xa - 8))
                inicio = None
            if i < len(hist) and inicio is None:
                inicio = i
        p.setPen(QtGui.QColor(T.T3))
        paso = 5 * 60
        t = (int(t0) // paso + 1) * paso
        while t <= ahora:
            x = x_de(t)
            if x > izq + ancho - 70:
                break
            p.drawLine(QtCore.QPointF(x, 58), QtCore.QPointF(x, 62))
            p.drawText(QtCore.QRectF(x - 30, 62, 60, 16), Qt.AlignCenter,
                       datetime.datetime.fromtimestamp(t).strftime("%H:%M"))
            t += paso
        p.drawText(QtCore.QRectF(izq + ancho - 60, 62, 60, 16), Qt.AlignVCenter | Qt.AlignRight, "ahora")
        if not hist:
            p.drawText(QtCore.QRectF(izq, 6, ancho, 28), Qt.AlignCenter, "Se llena a medida que llegan datos")
        p.end()


class Leyenda(QtWidgets.QWidget):
    """Dos filas: colores de las fases y colores del modo de control."""

    def __init__(self):
        super().__init__()
        self.lay = QtWidgets.QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(4)
        self._clave = None

    @staticmethod
    def _fila(items):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        for col, nombre in items:
            muestra = QtWidgets.QLabel()
            muestra.setFixedSize(10, 10)
            muestra.setStyleSheet(f"background: {col}; border-radius: 2px;")
            lay.addWidget(muestra)
            lay.addWidget(_etiqueta(nombre, "muted"))
            lay.addSpacing(8)
        lay.addStretch(1)
        return w

    def set(self, fases):
        clave = (tuple((fid, f.get("nombre")) for fid, f in fases.items()), T.nombre)
        if clave == self._clave:
            return
        self._clave = clave
        while self.lay.count():
            it = self.lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        ids = list(fases)
        self.lay.addWidget(self._fila([(_color_fase(fid, ids), f.get("nombre", str(fid))) for fid, f in fases.items()]
                                      + [(T.AMBAR, "Cambio (ámbar + despeje)")]))
        self.lay.addWidget(self._fila([(T.VERDE, "Control: agente RL"), (T.AMBAR, "ciclo fijo"),
                                       (T.AZUL, "recuperando")]))


# ----------------------------------------------------------------------------- modo avanzado
class PanelAvanzado(QtWidgets.QWidget):
    """Datos técnicos del semáforo con RL (solo en modo avanzado)."""

    def __init__(self):
        super().__init__()
        raiz = QtWidgets.QVBoxLayout(self)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.setSpacing(12)
        tit = QtWidgets.QHBoxLayout()
        tit.addWidget(_etiqueta("Detalles técnicos del semáforo (agente RL)", "h2"))
        tit.addStretch(1)
        raiz.addLayout(tit)

        fila = QtWidgets.QHBoxLayout()
        fila.setSpacing(12)
        self.d_control = Dato("Quién controla", con_punto=True)
        self.d_fase = Dato("Fase actual")
        self.d_prox = Dato("Próxima decisión", con_barra=True)
        self.d_conteos = Dato("Conteos que ve el agente")
        self.d_reloj = Dato("Reloj del controlador")
        for d in (self.d_control, self.d_fase, self.d_prox, self.d_conteos, self.d_reloj):
            fila.addWidget(d, 1)
        raiz.addLayout(fila)

        medio = QtWidgets.QHBoxLayout()
        medio.setSpacing(12)
        tq, lq = _tarjeta("Última decisión del agente")
        self.lbl_dec = _etiqueta("", "sub")
        tq.cabecera.addWidget(self.lbl_dec)
        self.txt_dec = QtWidgets.QLabel("–")
        self.txt_dec.setWordWrap(True)
        self.txt_dec.setProperty("rol", "valor")
        lq.addWidget(self.txt_dec)
        self.barras = BarrasQ()
        lq.addWidget(self.barras)
        self.lbl_masc = _etiqueta("", "muted")
        lq.addWidget(self.lbl_masc)
        nota = _etiqueta("Valor Q = recompensa futura que el agente espera con cada fase. Elige la más "
                         "alta entre las permitidas por las reglas de seguridad (verde mínimo y máximo, "
                         "rojo máximo por calle).", "muted")
        nota.setWordWrap(True)
        lq.addWidget(nota)
        lq.addStretch(1)
        medio.addWidget(tq, 1)

        th, lh = _tarjeta("Decisiones recientes")
        self.tabla = QtWidgets.QTableWidget(0, 5)
        self.tabla.setHorizontalHeaderLabels(["Hora", "Decidió", "Resultado", "Por", "Q elegida"])
        self.tabla.verticalHeader().setVisible(False)
        self.tabla.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.tabla.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self.tabla.setFocusPolicy(Qt.NoFocus)
        self.tabla.setShowGrid(False)
        self.tabla.setAlternatingRowColors(True)
        # Anchos fijos (no ResizeToContents): recalcularlos al llegar cada decisión trababa la
        # interfaz ~170 ms.
        hh = self.tabla.horizontalHeader()
        for k, ancho in enumerate((86, 90, None, 56, 86)):
            if ancho is None:
                hh.setSectionResizeMode(k, QtWidgets.QHeaderView.Stretch)
            else:
                hh.setSectionResizeMode(k, QtWidgets.QHeaderView.Fixed)
                hh.resizeSection(k, ancho)
        hh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.tabla.verticalHeader().setDefaultSectionSize(26)
        self.tabla.setMinimumHeight(230)
        lh.addWidget(self.tabla, 1)
        medio.addWidget(th, 1)
        raiz.addLayout(medio)

        tl, ll = _tarjeta("Últimos 15 minutos")
        self.linea = LineaTiempo()
        ll.addWidget(self.linea)
        self.leyenda = Leyenda()
        ll.addWidget(self.leyenda)
        raiz.addWidget(tl)
        self._n_dec = None

    def actualizar(self, sem, info):
        fases, ids = info["fases"], info["ids"]
        self.d_control.set(info["texto"], info["explicacion"], color_punto=info["color"])
        if info["fresco"]:
            col_f = _color_fase(info["fase"], ids)
            if info["etapa"] == "verde":
                lim = f"mínimo {info['verde_min']} s" + (f", máximo {info['verde_max']} s" if info["verde_max"] else "")
                self.d_fase.set(f"{info['fase']} · {info['fase_nombre']}", f"en verde hace {info['t_fase']} s · {lim}",
                                color=col_f)
            else:
                self.d_fase.set(f"{info['fase']} · {info['fase_nombre']}",
                                f"transición: ámbar {info['ambar_s']} s + despeje", color=T.AMBAR)
            prox = int(info["prox"] or 0)
            total = max(1, int(info["decision"].get("paso_s") or 10))
            self.d_prox.set(f"en {prox} s", "al cumplir el verde mínimo y luego cada 10 s")
            self.d_prox.barra.set(1 - prox / total, col_f)
            conteos = info["conteos"]
            txt = "  ".join(f"{c} {conteos[c]:g}" for c in CALLES if c in conteos) or "–"
            edad = info["edad_conteos"]
            self.d_conteos.set(txt, (f"de hace {edad} s (YOLO → semáforo)" if edad is not None else "todavía no llegan")
                               + ("" if info["enviando"] else f" · {info['motivo'] or 'no llegan'}"),
                               color=None if info["enviando"] else T.ROJO)
            atraso = info["atraso_max"]
            self.d_reloj.set(f"t = {info['t']} s", f"atraso máximo {atraso:.3f} s".replace(".", ",")
                             if atraso is not None else "")
        else:
            for d in (self.d_fase, self.d_prox, self.d_conteos, self.d_reloj):
                d.set("–", "")
            self.d_prox.barra.set(0)

        dec = info["decision"]
        if dec and fases and info["fresco"]:
            q, masc = dec.get("q") or [], dec.get("mascara") or []
            filas = []
            for i, (fid, v) in enumerate(zip(ids, q)):
                filas.append((fases[fid].get("nombre", str(fid)), float(v), _color_fase(fid, ids),
                              i >= len(masc) or bool(masc[i]), fid == dec.get("ejecutada"),
                              bool(dec.get("anulada")) and fid == dec.get("pedida")))
            self.barras.set(filas)
            hace = max(0, int(info["t"] or 0) - int(dec.get("t") or 0))
            ej = fases.get(dec.get("ejecutada"), {}).get("nombre", "?")
            quien = "El agente" if dec.get("quien") == "agente" else "El ciclo fijo"
            accion = f"cambió a {ej}" if dec.get("cambio") else f"mantuvo {ej}"
            txt = f"{quien} {accion} por {dec.get('paso_s', '?')} s."
            if dec.get("anulada"):
                ped = fases.get(dec.get("pedida"), {}).get("nombre", "?")
                txt += f" Pidió {ped}, pero no estaba permitida (regla de seguridad)."
            if dec.get("quien") != "agente":
                txt += " Los valores Q son solo referencia."
            self.txt_dec.setText(txt)
            self.lbl_dec.setText(f"hace {hace} s")
            self.lbl_masc.setText("Máscara de fases permitidas: " + " ".join(
                f"{fid}{'✓' if (i >= len(masc) or masc[i]) else '✗'}" for i, fid in enumerate(ids)))
        else:
            self.barras.vacio = "Aún no hay decisiones" if info["fresco"] else "Sin datos del semáforo"
            self.barras.set([])
            self.txt_dec.setText("Aún no hay decisiones." if info["fresco"] else "–")
            self.lbl_dec.setText("")
            self.lbl_masc.setText("")

        fases_ult = fases or {f["id"]: f for f in ((sem or {}).get("config") or {}).get("fases") or []}
        decs = (sem or {}).get("decisiones") or []
        clave = (len(decs), decs[-1].get("t") if decs else None, tuple(fases_ult), T.nombre)
        if clave != self._n_dec:
            self._n_dec = clave
            self._llenar_tabla(decs, fases_ult, list(fases_ult))
        self.linea.set((sem or {}).get("historia") or [], fases_ult)
        self.leyenda.set(fases_ult)

    def _llenar_tabla(self, decs, fases, ids):
        filas = list(reversed(decs[-40:]))
        self.tabla.setUpdatesEnabled(False)
        self.tabla.setRowCount(len(filas))
        for r, dd in enumerate(filas):
            hora = datetime.datetime.fromtimestamp(dd.get("hora") or time.time()).strftime("%H:%M:%S")
            quien = "Agente" if dd.get("quien") == "agente" else "Ciclo fijo"
            ej = fases.get(dd.get("ejecutada"), {}).get("nombre", str(dd.get("ejecutada")))
            res = ("→ " + ej) if dd.get("cambio") else ("= " + ej)
            if dd.get("anulada"):
                res += "  (anulada)"
            q = dd.get("q") or []
            try:
                q_el = f"{float(q[ids.index(dd.get('ejecutada'))]):+.3f}".replace(".", ",")
            except (ValueError, IndexError, TypeError):
                q_el = "–"
            celdas = [hora, quien, res, f"{dd.get('paso_s', '?')} s", q_el]
            for c, texto in enumerate(celdas):
                it = self.tabla.item(r, c)          # se reutilizan las celdas (más rápido)
                if it is None:
                    it = QtWidgets.QTableWidgetItem()
                    self.tabla.setItem(r, c, it)
                it.setText(texto)
                if c == 1:
                    it.setForeground(QtGui.QColor(T.VERDE if dd.get("quien") == "agente" else T.AMBAR))
                elif c == 2:
                    it.setForeground(QtGui.QColor(_color_fase(dd.get("ejecutada"), ids) if dd.get("cambio") else T.T2))
                else:
                    it.setForeground(QtGui.QColor(T.T1))
        self.tabla.setUpdatesEnabled(True)
