"""Progressioni per movimento del basso in Do maggiore (cap. 15 triadi, cap. 30 settime): fondamentali e derivate."""
from ..armonia.chords import diat
from ..armonia.solver import solve2
from .progressioni import DO, specs_da, lista_rn, sistemi

INV = (0, 2, 4, 6)   # rivolto -> gradi fra fondamentale e basso
T, S = (0, False), (0, True)          # triade / settima in stato fondamentale
T6, S65, S43, S2 = (1, False), (1, True), (2, True), (3, True)

def accordi(passi, figure, n, inizio=0, primo=None):
    """basso: grado iniziale (0 = Do) e ciclo di passi diatonici con segno (-2 terza sotto, +5 sesta sopra, 0 nota
    ripetuta); figure: ciclo di (rivolto, settima). -> [(radice, qualita', rivolto)], versi del basso"""
    b, out, versi = inizio, [], []
    for i in range(n):
        if i:
            p = passi[(i - 1) % len(passi)]; b += p; versi.append((p > 0) - (p < 0))
        inv, sev = primo if i == 0 and primo else figure[i % len(figure)]
        out.append(diat(DO, (b - INV[inv]) % 7, sev) + (inv,))
    return out, versi

V7_I = [('G', '7', 0), ('C', 'M', 0)]
V_I, IV_V_I, I = [('G', 'M', 0), ('C', 'M', 0)], [('F', 'M', 0), ('G', 'M', 0), ('C', 'M', 0)], [('C', 'M', 0)]

# id: (passi del basso, figure, accordi della progressione, coda, grado iniziale del basso, stanghette, primo accordo)
# stanghette: 0 nessuna, 2 ogni due accordi, 1 ogni due accordi dopo il primo (basso legato oltre la stanghetta)
PROGRESSIONI = {
    # --- triadi (cap. 15)
    'es_cap15_quinte_asc': ((+4, -3), (T,), 5, IV_V_I, 0, 0, None),
    'es_cap15_terze_asc': ((+2,), (T,), 6, V_I, 0, 0, None),
    'es_cap15_seste_disc': ((-1,), (T6,), 7, V_I, 2, 0, None),
    'es_cap15_seste_asc': ((+1,), (T6,), 5, I, 2, 0, None),
    'es_cap15_d3s4': ((-2, +3), (T,), 6, IV_V_I, 0, 2, None),
    'es_cap15_s6d5': ((+5, -4), (T, T6), 5, IV_V_I, 0, 2, None),
    'es_cap15_d3s2': ((-2, +1), (T,), 6, V_I, 0, 2, None),
    'es_cap15_s2d3': ((+1, -2), (T6, T), 7, I, 2, 2, None),
    'es_cap15_s3d2': ((+2, -1), (T,), 6, I, 0, 2, None),
    'es_cap15_d2s3': ((-1, +2), (T, T6), 6, V_I, 0, 2, None),
    'es_cap15_d4s2': ((-3, +1), (T,), 6, V_I, 0, 2, None),
    'es_cap15_disc56': ((-1,), (T, T6), 6, V_I, 0, 2, None),
    'es_cap15_asc56': ((0, +1), (T, T6), 6, IV_V_I, 0, 2, None),
    'es_cap15_sinc': ((0, -1), (T6, T), 7, I, 2, 1, None),
    # --- settime (cap. 30)
    'es_cap30_terze_disc': ((-2,), (T, S), 4, V7_I, 0, 0, None),
    'es_cap30_d3s4': ((-2, +3), (T, S), 6, IV_V_I, 0, 2, None),
    'es_cap30_s6d5': ((+5, -4), (T, S65), 5, IV_V_I, 0, 2, None),
    'es_cap30_d3s2': ((-2, +1), (T, S), 6, V_I, 0, 2, None),
    'es_cap30_s2d3': ((+1, -2), (S65, T), 7, I, 2, 2, T6),
    'es_cap30_s3d2': ((+2, -1), (T, S43), 6, IV_V_I, 0, 2, None),
    'es_cap30_asc56': ((0, +1), (T, S65), 6, IV_V_I, 0, 2, None),
    'es_cap30_sinc': ((0, -1), (T6, S2), 7, I, 2, 1, None),
}

def costruisci(eid):
    passi, figure, n, coda, inizio, _, primo = PROGRESSIONI[eid]
    lista, versi = accordi(passi, figure, n, inizio, primo)
    lista += coda
    for tonale in (True, False):     # in una sequenza si tollera il raddoppio della sensibile (cap. 16)
        for complete in (True, False):
            sp = specs_da(lista, lt_finale=True, tonale=tonale, complete=complete)
            if len(passi) > 1:          # un solo passo (progressione fondamentale): verso del basso libero
                for s, d in zip(sp[1:], versi): s["bd"] = d
            v = solve2(sp)
            if v: return lista, sp, v
    return lista, sp, None

def genera():
    for eid in PROGRESSIONI:
        lista, sp, v = costruisci(eid)
        n, stanghette = PROGRESSIONI[eid][2], PROGRESSIONI[eid][5]
        bars = {i for i in range(n) if stanghette and i % 2 == (stanghette == 2)}
        if v: sistemi(eid, sp, v, lista_rn(lista, sp), bars=bars, cs=9, dx=64)
