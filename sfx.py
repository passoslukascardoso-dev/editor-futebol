"""Efeitos sonoros sintetizados (sem copyright). Coloque mais .wav ou .mp3 na pasta sfx e eles aparecem no editor."""
import os, wave, shutil
import numpy as np
SR = 48000
rng = np.random.default_rng(11)

def salvar(p, x):
    x = np.asarray(x, float); x = x / (np.abs(x).max() + 1e-9) * .92
    with wave.open(p, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes((x * 32767).astype("<i2").tobytes())

def t_(s): return np.arange(int(SR * s)) / SR
def ruido(s): return rng.standard_normal(int(SR * s))
def passa_baixa(x, k): return np.convolve(x, np.ones(k) / k, "same")
def eco(x, ds=((.09, .4), (.19, .25), (.31, .14))):
    y = x.copy()
    for d, g in ds: k = int(d * SR); y[k:] += g * x[:-k]
    return y
def fase(f): return 2 * np.pi * np.cumsum(f) / SR

def boom():   # estilo "vine boom": grave que desce, com saturacao
    t = t_(1.6); f = 48 + 70 * np.exp(-t / .05)
    x = np.sin(fase(f)) * np.exp(-t / .45) + .5 * np.sin(2 * fase(f)) * np.exp(-t / .2)
    return eco(np.tanh(x * 3) + .3 * passa_baixa(ruido(1.6), 40) * np.exp(-t / .05))
def whoosh():
    t = t_(.7); x = ruido(.7); env = np.sin(np.pi * t / .7) ** 2
    return passa_baixa(x, 6) * env - passa_baixa(x, 40) * env
def ding():
    t = t_(1.5); return sum(a * np.sin(2 * np.pi * f * t) for f, a in ((1568, 1), (3136, .4), (4704, .15))) * np.exp(-t / .35)
def apito():   # apito de juiz: 2 curtos + 1 longo
    out = []
    for d in (.18, .18, .75):
        t = t_(d); f = 2900 + 120 * np.sin(2 * np.pi * 38 * t)
        x = np.sin(fase(f)) * (1 + .35 * np.sin(2 * np.pi * 38 * t)) + .15 * ruido(d)
        out += [x * np.minimum(1, np.minimum(t / .02, (d - t) / .03)), np.zeros(int(SR * .09))]
    return np.concatenate(out)
def torcida():   # estadio explodindo
    d = 4.0; t = t_(d); x = np.zeros_like(t)
    for f in (350, 600, 900, 1300, 2100):
        b = passa_baixa(ruido(d), max(2, int(SR / f / 2))) - passa_baixa(ruido(d), int(SR / f))
        x += b * (1 + .4 * np.sin(2 * np.pi * rng.uniform(2, 6) * t + rng.uniform(0, 6)))
    return x * np.minimum(1, t / .5) * np.minimum(1, (d - t) / 1.2)
def fracasso():   # trombone triste "wah wah wah waaah"
    out = []
    for nota, d in ((293.7, .45), (277.2, .45), (261.6, .45), (246.9, 1.3)):
        t = t_(d); vib = 1 + (.03 * np.sin(2 * np.pi * 6 * t) if d > 1 else 0)
        ph = fase(nota * vib * np.ones_like(t)); x = sum(np.sin(k * ph) / k for k in range(1, 9))
        out.append(passa_baixa(x, 5) * np.minimum(1, np.minimum(t / .04, (d - t) / .12)))
    return np.concatenate(out)
def boing():
    t = t_(.9); f = 160 + 260 * (1 - np.exp(-t / .1)) + 60 * np.sin(2 * np.pi * 14 * t) * np.exp(-t / .3)
    return np.sin(fase(f)) * np.exp(-t / .35)
def coracao():   # batida de suspense
    out = []
    for _ in range(4):
        for g in (1, .7):
            t = t_(.16); out.append(g * np.sin(fase(60 * np.ones_like(t) - 25 * t)) * np.exp(-t / .05)); out.append(np.zeros(int(SR * .12)))
        out.append(np.zeros(int(SR * .38)))
    return np.concatenate(out)
def disco():   # disco arranhando
    t = t_(.55); f = 700 + 600 * np.sin(2 * np.pi * 7 * t)
    return passa_baixa(ruido(.55), 3) * np.sin(fase(f)) * np.exp(-t / .3) + .4 * np.sin(fase(f / 3)) * np.exp(-t / .2)
def pop():
    t = t_(.15); return np.sin(fase(900 - 3000 * t)) * np.exp(-t / .02)
def erro():   # buzzer de erro
    t = t_(.7); return np.sign(np.sin(2 * np.pi * 110 * t)) * .6 * np.minimum(1, (.7 - t) / .05)
def tiro():
    n = 2.2; t = t_(n); x = ruido(n)
    y = x * np.exp(-t / .018) + 1.6 * passa_baixa(x, 12) * np.exp(-t / .12) + 1.4 * np.sin(fase(55 + 90 * np.exp(-t / .03))) * np.exp(-t / .16)
    return np.tanh(eco(y, ((.23, .35), (.51, .18))) * 1.5)

SONS = {"boom": boom, "whoosh": whoosh, "ding": ding, "apito": apito, "torcida": torcida, "fracasso": fracasso,
        "boing": boing, "coracao": coracao, "disco": disco, "pop": pop, "erro": erro, "tiro": tiro}

def gerar(pasta):
    os.makedirs(pasta, exist_ok=True)
    for n, f in SONS.items():
        p = os.path.join(pasta, n + ".wav")
        if not os.path.exists(p): salvar(p, f())
    triste = os.path.join(pasta, "triste.wav"); amigo = os.path.join(os.path.dirname(__file__), "..", "edicao-amigo2", "src", "sad.wav")
    if not os.path.exists(triste) and os.path.exists(amigo): shutil.copy(amigo, triste)

if __name__ == "__main__": gerar(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sfx")); print("ok")
