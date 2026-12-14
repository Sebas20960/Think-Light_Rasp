# =============================================================================
# bytetrack_np.py  -  ByteTrack en numpy puro, SIN torch ni Ultralytics. Lo usa conteo4.py.
#
# Es una copia fiel del BYTETracker de Ultralytics 8.4 (mismo algoritmo, mismos umbrales,
# mismo filtro de Kalman y misma asignación): con las mismas detecciones da los mismos IDs.
# Comprobado contra el de Ultralytics con detecciones reales de los videos de prueba.
#
# Por qué existe: conteo4 solo usaba Ultralytics para ByteTrack, y para eso importaba torch.
# Eso costaba RAM (en la PC, 180 MB) y segundos de arranque (más en la Pi) que no aportan nada
# (YOLO ya corre directo con ncnn). Además ultralytics intenta instalar 'lap' con pip si no
# está, lo que puede colgar el arranque si la Pi no tiene internet.
#
# Diferencia a propósito: cada tracker numera sus IDs por su cuenta (en Ultralytics el contador
# es global y compartido entre las 4 cámaras, y crear o reiniciar un tracker lo ponía a 0 para
# todas). Los IDs solo se usan dentro de cada cámara, así que el conteo no cambia.
#
# Asignación: 'lap' (lo mismo que usa Ultralytics) si está instalado; si no, scipy; si
# tampoco, una asignación voraz por costo (casi idéntica con estos umbrales).
# =============================================================================
import numpy as np

try:
    import lap  # pyright: ignore[reportMissingImports]
    _ASIGNADOR = "lap"
except ImportError:
    try:
        from scipy.optimize import linear_sum_assignment as _lsa
        _ASIGNADOR = "scipy"
    except ImportError:
        _ASIGNADOR = "voraz"

NUEVO, SEGUIDO, PERDIDO, BORRADO = 0, 1, 2, 3

# [OPT dic 2026] Menos trabajo de Python por cuadro (en la Pi, ByteTrack era ~10 % de cada
# análisis en escenas con mucho tráfico y además retiene el GIL): las cajas de cada pista se
# calculan una vez por cuadro (no en cada comparación), el Kalman llama directo a LAPACK y las
# detecciones se preparan todas juntas. Son EXACTAMENTE las mismas operaciones en el mismo orden:
# mismos IDs bit a bit (comprobado con los 4 videos de prueba contra la versión anterior).
try:                                        # la misma rutina que usa np.linalg.solve por dentro
    from numpy.linalg import _umath_linalg as _ul
    _ul.solve(np.eye(4), np.eye(4, 8), signature="dd->d")
    _SOLVE = _ul.solve
except Exception:                           # numpy distinto: la función pública (igual resultado)
    _SOLVE = None
_SIN_CALCULAR = object()


def _resolver(a, b):
    """np.linalg.solve(a, b) para a (4,4) y b (4,8) de float64, sin el envoltorio de Python."""
    if _SOLVE is not None:
        r = _SOLVE(a, b, signature="dd->d")
        if np.isfinite(r).all():
            return r
    return np.linalg.solve(a, b)           # matriz singular (no pasa: alto > 0): el error de antes


# =============================================================================
# Kalman (x, y, aspecto, alto) + velocidades: idéntico a KalmanFilterXYAH de Ultralytics
# =============================================================================
class KalmanXYAH:
    def __init__(self):
        ndim, dt = 4, 1.0
        self._motion_mat = np.eye(2 * ndim, 2 * ndim)
        for i in range(ndim):
            self._motion_mat[i, ndim + i] = dt
        self._update_mat = np.eye(ndim, 2 * ndim)
        self._std_weight_position = 1.0 / 20
        self._std_weight_velocity = 1.0 / 160

    def initiate(self, measurement):
        measurement = np.asarray(measurement, dtype=np.float64)
        mean = np.r_[measurement, np.zeros_like(measurement)]
        p, v, h = self._std_weight_position, self._std_weight_velocity, measurement[3]
        std = [2 * p * h, 2 * p * h, 0.01, 2 * p * h, 10 * v * h, 10 * v * h, 1e-05, 10 * v * h]
        return mean, np.diag(np.square(std))

    def project(self, mean, covariance):
        p = self._std_weight_position
        std = [p * mean[3], p * mean[3], 0.1, p * mean[3]]
        return mean[:4].copy(), covariance[:4, :4] + np.diag(np.square(std))

    def multi_predict(self, mean, covariance):
        p, v = self._std_weight_position, self._std_weight_velocity
        h = mean[:, 3]
        std_pos = [p * h, p * h, 0.01 * np.ones_like(h), p * h]
        std_vel = [v * h, v * h, 1e-05 * np.ones_like(h), v * h]
        sqr = np.square(np.r_[std_pos, std_vel]).T
        motion_cov = np.zeros((sqr.shape[0], 8, 8))
        motion_cov[:, range(8), range(8)] = sqr
        mean = np.dot(mean, self._motion_mat.T)
        left = np.dot(self._motion_mat, covariance).transpose((1, 0, 2))
        covariance = np.dot(left, self._motion_mat.T) + motion_cov
        return mean, covariance

    def update(self, mean, covariance, measurement):
        # Mismas operaciones que project() + np.linalg.solve + multi_dot, sin sus envoltorios:
        # multi_dot((K, S, K.T)) con estas formas elige K·(S·K.T) (los dos órdenes cuestan igual
        # y numpy toma el segundo), así que se escribe tal cual.
        p = self._std_weight_position * mean[3]
        ruido = np.zeros((4, 4))
        ruido.flat[::5] = np.square([p, p, 0.1, p])
        projected_cov = covariance[:4, :4] + ruido
        kalman_gain = _resolver(projected_cov, covariance[:, :4].T).T
        innovation = measurement - mean[:4]
        new_mean = mean + np.dot(innovation, kalman_gain.T)
        new_covariance = covariance - np.dot(kalman_gain, np.dot(projected_cov, kalman_gain.T))
        return new_mean, new_covariance


_KF_COMPARTIDO = KalmanXYAH()


# =============================================================================
# Un vehículo seguido (STrack)
# =============================================================================
class Pista:
    __slots__ = ("track_id", "is_activated", "state", "score", "start_frame", "frame_id",
                 "_tlwh", "kf", "mean", "covariance", "tracklet_len", "cls", "idx",
                 "_xyxy", "_xyxy_de")

    def __init__(self, tlwh32, score, cls, idx):
        """tlwh32: caja (x izq, y arriba, ancho, alto) en float32, ya convertida (ver _cajas_tlwh)."""
        self.track_id = 0
        self.is_activated = False
        self.state = NUEVO
        self.score = score
        self.start_frame = 0
        self.frame_id = 0
        self._tlwh = tlwh32
        self.kf = None
        self.mean = self.covariance = None
        self.tracklet_len = 0
        self.cls = cls
        self.idx = idx
        self._xyxy = None
        self._xyxy_de = _SIN_CALCULAR

    def xyxy_cache(self):
        """Igual que .xyxy, pero calculado UNA vez por estado del Kalman (el 'mean' nunca se
        modifica en su lugar: cada predicción/corrección crea uno nuevo). Solo lectura."""
        if self._xyxy_de is not self.mean:
            self._xyxy = self.xyxy
            self._xyxy_de = self.mean
        return self._xyxy

    @staticmethod
    def tlwh_to_xyah(tlwh):
        ret = np.asarray(tlwh).copy()
        ret[:2] += ret[2:] / 2
        ret[2] /= ret[3]
        return ret

    @property
    def tlwh(self):
        if self.mean is None:
            return self._tlwh.copy()
        ret = self.mean[:4].copy()
        ret[2] *= ret[3]
        ret[:2] -= ret[2:] / 2
        return ret

    @property
    def xyxy(self):
        ret = self.tlwh
        ret[2:] += ret[:2]
        return ret

    def activate(self, kf, frame_id, nuevo_id):
        self.kf = kf
        self.track_id = nuevo_id()
        self.mean, self.covariance = kf.initiate(self.tlwh_to_xyah(self._tlwh))
        self.tracklet_len = 0
        self.state = SEGUIDO
        if frame_id == 1:
            self.is_activated = True
        self.frame_id = frame_id
        self.start_frame = frame_id

    def re_activate(self, det, frame_id):
        self.mean, self.covariance = self.kf.update(self.mean, self.covariance,
                                                    self.tlwh_to_xyah(det.tlwh))
        self.tracklet_len = 0
        self.state = SEGUIDO
        self.is_activated = True
        self.frame_id = frame_id
        self.score, self.cls, self.idx = det.score, det.cls, det.idx

    def update(self, det, frame_id):
        self.frame_id = frame_id
        self.tracklet_len += 1
        self.mean, self.covariance = self.kf.update(self.mean, self.covariance,
                                                    self.tlwh_to_xyah(det.tlwh))
        self.state = SEGUIDO
        self.is_activated = True
        self.score, self.cls, self.idx = det.score, det.cls, det.idx

    @property
    def end_frame(self):
        return self.frame_id


def _multi_predict(pistas):
    if not pistas:
        return
    medias = np.asarray([p.mean for p in pistas])
    covs = np.asarray([p.covariance for p in pistas])
    for i, p in enumerate(pistas):
        if p.state != SEGUIDO:
            medias[i][7] = 0
    medias, covs = _KF_COMPARTIDO.multi_predict(medias, covs)
    for i, p in enumerate(pistas):
        p.mean, p.covariance = medias[i], covs[i]


# =============================================================================
# Distancias y asignación (matching.py de Ultralytics)
# =============================================================================
def _cajas_tlwh(xywh):
    """(N,4) xywh float32 -> (N,4) tlwh float32: la misma cuenta que hacía Pista() fila por
    fila (en float64, como Ultralytics, y luego a float32), pero para todas a la vez."""
    t = xywh[:, :4].astype(np.float64)
    t[:, 0] -= t[:, 2] / 2
    t[:, 1] -= t[:, 3] / 2
    return t.astype(np.float32)


def _iou_distance(a, b):
    """1 - IoU entre dos listas de pistas (o de cajas xyxy)."""
    ious = np.zeros((len(a), len(b)), dtype=np.float32)
    if len(a) and len(b):
        A = np.ascontiguousarray([p.xyxy_cache() for p in a] if not isinstance(a[0], np.ndarray) else a,
                                 dtype=np.float32)
        B = np.ascontiguousarray([p.xyxy_cache() for p in b] if not isinstance(b[0], np.ndarray) else b,
                                 dtype=np.float32)
        b1_x1, b1_y1, b1_x2, b1_y2 = A.T
        b2_x1, b2_y1, b2_x2, b2_y2 = B.T
        inter = ((np.minimum(b1_x2[:, None], b2_x2) - np.maximum(b1_x1[:, None], b2_x1)).clip(0)
                 * (np.minimum(b1_y2[:, None], b2_y2) - np.maximum(b1_y1[:, None], b2_y1)).clip(0))
        area = (b2_x2 - b2_x1) * (b2_y2 - b2_y1)
        area = area + ((b1_x2 - b1_x1) * (b1_y2 - b1_y1))[:, None] - inter
        ious = inter / (area + 1e-07)
    return 1 - ious


def _fuse_score(costo, dets):
    if costo.size == 0:
        return costo
    puntajes = np.array([d.score for d in dets])
    return 1 - (1 - costo) * puntajes[None]


def _asignar(costo, umbral):
    """(pares [[i, j]], filas sin pareja, columnas sin pareja) con costo <= umbral."""
    if costo.size == 0:
        return [], list(range(costo.shape[0])), list(range(costo.shape[1]))
    if _ASIGNADOR == "lap":
        _, x, y = lap.lapjv(costo, extend_cost=True, cost_limit=umbral)
        x, y = x.tolist(), y.tolist()              # [OPT] enteros de Python: recorrerlos es barato
        return ([[i, m] for i, m in enumerate(x) if m >= 0],
                [i for i, m in enumerate(x) if m < 0], [j for j, m in enumerate(y) if m < 0])
    if _ASIGNADOR == "scipy":
        filas, cols = _lsa(costo)
        pares = [[int(i), int(j)] for i, j in zip(filas, cols) if costo[i, j] <= umbral]
    else:                                                    # voraz: el menor costo primero
        pares, usadas_f, usadas_c = [], set(), set()
        for k in np.argsort(costo, axis=None, kind="stable"):
            i, j = divmod(int(k), costo.shape[1])
            if costo[i, j] > umbral:
                break
            if i not in usadas_f and j not in usadas_c:
                pares.append([i, j])
                usadas_f.add(i)
                usadas_c.add(j)
    # mismo orden que Ultralytics (el de un frozenset): de él depende qué ID recibe cada vehículo
    return (pares,
            list(frozenset(range(costo.shape[0])) - frozenset(p[0] for p in pares)),
            list(frozenset(range(costo.shape[1])) - frozenset(p[1] for p in pares)))


def _juntar(a, b):
    ids = {t.track_id for t in a}
    return a + [t for t in b if t.track_id not in ids]


def _restar(a, b):
    ids = {t.track_id for t in b}
    return [t for t in a if t.track_id not in ids]


def _quitar_duplicadas(a, b):
    pdist = _iou_distance(a, b)
    dupa, dupb = set(), set()
    for p, q in zip(*np.where(pdist < 0.15)):
        if a[p].frame_id - a[p].start_frame > b[q].frame_id - b[q].start_frame:
            dupb.add(q)
        else:
            dupa.add(p)
    return ([t for i, t in enumerate(a) if i not in dupa],
            [t for i, t in enumerate(b) if i not in dupb])


# =============================================================================
# El tracker
# =============================================================================
class ByteTrack:
    """
    t = ByteTrack(track_high_thresh=0.4, track_low_thresh=0.15, new_track_thresh=0.4,
                  track_buffer=8, match_thresh=0.9, fuse_score=True)
    filas = t.update(boxes)   # boxes con .xywh, .conf, .cls (numpy), como el de Ultralytics
    filas: (M, 8) float32 = x1, y1, x2, y2, id, score, cls, idx (idx = fila de la detección)
    """

    def __init__(self, track_high_thresh=0.25, track_low_thresh=0.1, new_track_thresh=0.25,
                 track_buffer=30, match_thresh=0.8, fuse_score=True, **_ignorados):
        self.track_high_thresh = float(track_high_thresh)
        self.track_low_thresh = float(track_low_thresh)
        self.new_track_thresh = float(new_track_thresh)
        self.max_frames_lost = int(track_buffer)
        self.match_thresh = float(match_thresh)
        self.fuse = bool(fuse_score)
        self.reset()

    def reset(self):
        self.tracked, self.lost, self.removed = [], [], []
        self.frame_id = 0
        self.kf = KalmanXYAH()
        self._contador = 0

    def _nuevo_id(self):
        self._contador += 1
        return self._contador

    def _dist(self, pistas, dets):
        d = _iou_distance(pistas, dets)
        return _fuse_score(d, dets) if self.fuse else d

    def update(self, results, img=None):
        self.frame_id += 1
        activadas, recuperadas, perdidas, borradas = [], [], [], []

        scores = np.asarray(results.conf)
        xywh = np.asarray(results.xywh)
        cls = np.asarray(results.cls)
        validas = (xywh[:, 2] > 0) & (xywh[:, 3] > 0)            # alto 0 -> Kalman infinito
        m_alta = validas & (scores >= self.track_high_thresh)
        m_baja = validas & (scores > self.track_low_thresh) & (scores < self.track_high_thresh)
        tlwh = _cajas_tlwh(xywh) if len(xywh) else xywh
        dets = [Pista(tlwh[i], scores[i], cls[i], i) for i in np.flatnonzero(m_alta).tolist()]
        dets2 = [Pista(tlwh[i], scores[i], cls[i], i) for i in np.flatnonzero(m_baja).tolist()]

        sin_confirmar = [t for t in self.tracked if not t.is_activated]
        seguidas = [t for t in self.tracked if t.is_activated]
        pool = _juntar(seguidas, self.lost)
        _multi_predict(pool)

        # 1) pistas con detecciones fuertes
        pares, u_pista, u_det = _asignar(self._dist(pool, dets), self.match_thresh)
        for i, j in pares:
            t, d = pool[i], dets[j]
            if t.state == SEGUIDO:
                t.update(d, self.frame_id)
                activadas.append(t)
            else:
                t.re_activate(d, self.frame_id)
                recuperadas.append(t)

        # 2) las que quedaron, con detecciones débiles (solo mantienen vivo un ID)
        restantes = [pool[i] for i in u_pista if pool[i].state == SEGUIDO]
        if restantes and dets2:
            pares, u_pista, _ = _asignar(_iou_distance(restantes, dets2), 0.5)
            for i, j in pares:
                t, d = restantes[i], dets2[j]
                if t.state == SEGUIDO:
                    t.update(d, self.frame_id)
                    activadas.append(t)
                else:
                    t.re_activate(d, self.frame_id)
                    recuperadas.append(t)
        else:
            u_pista = list(range(len(restantes)))
        for i in u_pista:
            t = restantes[i]
            if t.state != PERDIDO:
                t.state = PERDIDO
                perdidas.append(t)

        # 3) pistas sin confirmar (vistas una sola vez) con las detecciones fuertes sobrantes
        dets = [dets[i] for i in u_det]
        if sin_confirmar:
            pares, u_sc, u_det = _asignar(self._dist(sin_confirmar, dets), 0.7)
            for i, j in pares:
                sin_confirmar[i].update(dets[j], self.frame_id)
                activadas.append(sin_confirmar[i])
            for i in u_sc:
                sin_confirmar[i].state = BORRADO
                borradas.append(sin_confirmar[i])
        else:
            u_det = list(range(len(dets)))

        # 4) pistas nuevas
        for j in u_det:
            d = dets[j]
            if d.score < self.new_track_thresh:
                continue
            d.activate(self.kf, self.frame_id, self._nuevo_id)
            activadas.append(d)

        # 5) olvidar las perdidas hace mucho
        for t in self.lost:
            if self.frame_id - t.end_frame > self.max_frames_lost:
                t.state = BORRADO
                borradas.append(t)

        self.tracked = [t for t in self.tracked if t.state == SEGUIDO]
        self.tracked = _juntar(self.tracked, activadas)
        self.tracked = _juntar(self.tracked, recuperadas)
        self.lost = _restar(self.lost, self.tracked)
        self.lost.extend(perdidas)
        self.lost = _restar(self.lost, self.removed)
        self.tracked, self.lost = _quitar_duplicadas(self.tracked, self.lost)
        self.removed.extend(borradas)
        if len(self.removed) > 1000:
            self.removed = self.removed[-1000:]

        filas = [[*t.xyxy_cache().tolist(), t.track_id, t.score, t.cls, t.idx]
                 for t in self.tracked if t.is_activated]
        return np.asarray(filas, dtype=np.float32).reshape(-1, 8)
