r"""
Editor de Futebol - camera da galera em cima, 1 ou 2 jogos embaixo, legenda automatica e IA local (Ollama) que edita.
  py -3.12 servidor.py      (ou INICIAR.bat)  ->  http://localhost:8767
Tudo local e gratis: FFmpeg, faster-whisper e Ollama (qwen2.5:3b).
"""
import json, os, re, subprocess, sys, threading, time, uuid, shutil, urllib.request, traceback, mimetypes
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import numpy as np
import sfx

AQUI = os.path.dirname(os.path.abspath(__file__))
TRAB = os.path.join(AQUI, "trabalho"); SONS = os.path.join(AQUI, "sfx")
_CLIPPER = os.path.join(AQUI, "..", "live-clipper", "PRONTOS PARA POSTAR")   # no PC do Lukas junta com os outros cortes
SAIDA = os.path.abspath(os.path.join(_CLIPPER, "FUTEBOL") if os.path.isdir(_CLIPPER) else os.path.join(AQUI, "PRONTOS"))
PORTA = 8767; W, H = 1080, 1920; FPS = 30; NOWIN = 0x08000000
MODELO_IA = "qwen2.5:3b"
JOBS = {}; _whisper = [None]


class Erro(Exception): pass


def rodar(args, **k):
    return subprocess.run(args, capture_output=True, text=True, errors="replace", creationflags=NOWIN, **k)
def ler(p):
    with open(p, encoding="utf-8") as f: return json.load(f)
def salvar(p, o):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(o, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)
def par(x): return int(round(x / 2)) * 2
def lim(x, a, b): return max(a, min(b, x))
def num(x, d=0.0):
    try: return float(str(x).replace(",", "."))
    except (TypeError, ValueError): return d
def curto(): return uuid.uuid4().hex[:6]


# ------------------------------------------------------------------ projeto
def pasta(pid):
    if not re.fullmatch(r"[a-z0-9-]{4,40}", pid or ""): raise Erro("projeto invalido")
    return os.path.join(TRAB, pid)
def carregar(pid):
    f = os.path.join(pasta(pid), "projeto.json")
    if not os.path.exists(f): raise Erro("projeto nao existe")
    return ler(f)
def gravar(p): salvar(os.path.join(pasta(p["id"]), "projeto.json"), p)

def novo_projeto():
    pid = time.strftime("%m%d-%H%M%S").lower() + "-" + curto()[:3]
    os.makedirs(pasta(pid), exist_ok=True)
    p = {"id": pid, "criado": time.time(), "nome": "", "modo": "separado", "dois_jogos": False, "fontes": {}, "ini": 0, "fim": 0, "divisao": .40,
         "paineis": {"cam": {"rect": [0, 0, 1, 1], "encaixe": "preencher"},
                     "jogo1": {"rect": [0, 0, 1, 1], "encaixe": "inteiro", "rotulo": ""},
                     "jogo2": {"rect": [0, 0, 1, 1], "encaixe": "inteiro", "rotulo": ""}},
         "fala": "cam", "idioma": "pt", "palavras": [], "titulo": "",
         "legenda": {"ligada": True, "cor": "#FFD800", "tamanho": 76, "censurar": True, "y": None},
         "edicoes": [], "chat": [], "segs": None}
    gravar(p); return p

def fonte_de(p, painel): return "unico" if p["modo"] == "unico" else painel
def paineis_ativos(p): return ["cam", "jogo1"] + (["jogo2"] if p.get("dois_jogos") else [])
def fontes_usadas(p):
    o = []
    for pn in paineis_ativos(p):
        k = fonte_de(p, pn)
        if k not in o: o.append(k)
    return o
def mestre(p): return "unico" if p["modo"] == "unico" else "cam"
def dur_mestre(p):
    """a camera manda no tempo; jogo mais curto congela no primeiro/ultimo quadro"""
    f = p["fontes"].get(mestre(p))
    return max(0.0, f["dur"] - max(0, f.get("corte", 0))) if f else 0.0
def faixa(p):
    dm = dur_mestre(p); ini = lim(num(p.get("ini")), 0, max(0, dm - 1)); fim = num(p.get("fim"))
    if fim <= ini + .5 or fim > dm: fim = dm
    return ini, fim
def faltando(p):
    return [k for k in fontes_usadas(p) if k not in p["fontes"]]
def alturas(p):
    hc = par(H * lim(num(p.get("divisao"), .4), .2, .65)); resto = H - hc
    if p.get("dois_jogos"):
        h1 = par(resto / 2); return [("cam", hc), ("jogo1", h1), ("jogo2", resto - h1)]
    return [("cam", hc), ("jogo1", resto)]


# ------------------------------------------------------------------ midia
def sonda(f):
    r = rodar(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration", "-of", "json", f])
    j = json.loads(r.stdout or "{}"); st = j.get("streams", [])
    v = next((s for s in st if s.get("codec_type") == "video"), None)
    if not v: raise Erro("esse arquivo nao tem video")
    return {"dur": num(j.get("format", {}).get("duration")), "w": v.get("width"), "h": v.get("height"), "audio": any(s.get("codec_type") == "audio" for s in st)}

def quadro(p, k, t):
    f = p["fontes"][k]; out = os.path.join(pasta(p["id"]), k + ".jpg")
    tt = lim(f.get("corte", 0) + t, 0, max(0, f["dur"] - .2))
    rodar(["ffmpeg", "-v", "error", "-y", "-ss", f"{tt:.2f}", "-i", os.path.join(pasta(p["id"]), f["arq"]), "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4", out])
    return os.path.exists(out)

def audio_np(arq, ss, dur, sr):
    a = ["ffmpeg", "-v", "error", "-ss", f"{max(0, ss):.3f}"] + (["-t", f"{dur:.3f}"] if dur else []) + ["-i", arq, "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"]
    r = subprocess.run(a, capture_output=True, creationflags=NOWIN)
    return np.frombuffer(r.stdout, "<i2").astype(np.float32) / 32768

def volume_db(x, sr, passo=.1, janela=1.0):
    m = int(len(x) / (sr * passo))
    if m < 3: return np.zeros(1)
    k = int(sr * passo); r = 20 * np.log10(np.sqrt((x[:m * k].reshape(m, k) ** 2).mean(1)) + 1e-6)
    j = max(1, int(janela / passo)); return np.convolve(r, np.ones(j) / j, "same")

REACAO = 0.4   # segundos entre o lance na TV e o grito da galera
def inicio_grito(x, sr):
    """comeco do grito mais longo/alto (o 'GOOOL'): acha o pico com janela de 1,5 s e volta ate o som cair 8 dB"""
    larga, fina = volume_db(x, sr, janela=1.5), volume_db(x, sr, janela=.3)
    i = int(np.argmax(larga)); topo = fina[max(0, i - 15):i + 15].max(); j = i
    while j > 0 and fina[j - 1] > topo - 8: j -= 1
    return j * .1
def sincronizar(p, k, metodo="auto"):
    """Acha quanto o jogo k precisa andar para casar com a camera.
    som: o microfone da camera pegou o som da TV (correlacao GCC-PHAT, bem preciso)
    grito: o maior grito da galera casa com o maior grito do narrador (para clipes baixados de outro lugar)"""
    wd = pasta(p["id"]); cam, jg = p["fontes"].get("cam"), p["fontes"].get(k)
    if not cam or not jg: raise Erro("mande a camera e o " + k + " primeiro")
    if not cam["audio"] or not jg["audio"]: raise Erro("os dois arquivos precisam ter som para sincronizar sozinho. Use o modo manual.")
    sr = 4000; a = audio_np(os.path.join(wd, cam["arq"]), 0, 1200, sr); b = audio_np(os.path.join(wd, jg["arq"]), 0, 1200, sr)
    if len(a) < sr * 2 or len(b) < sr * 2: raise Erro("audio curto demais")
    lag = conf = None; usado = metodo
    if metodo in ("auto", "som"):
        n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
        A = np.fft.rfft(a - a.mean(), n); B = np.fft.rfft(b - b.mean(), n); X = A * np.conj(B); X /= np.abs(X) + 1e-9
        c = np.fft.irfft(X, n); c = np.concatenate([c[-(len(b) - 1):], c[:len(a)]])   # atrasos -(len b-1) .. len a-1
        k0 = int(np.argmax(c)); conf = float(c[k0] / (np.sort(np.abs(c))[-200:-20].mean() + 1e-9))
        if conf >= 4 or metodo == "som": lag = (k0 - (len(b) - 1)) / sr; usado = "som"
    if lag is None:   # pelo grito
        ta, tb = inicio_grito(a, sr), inicio_grito(b, sr)
        lag = ta - REACAO - tb; usado = "grito"
        p.setdefault("sync_info", {})[k] = {"grito_cam": round(ta, 1), "grito_jogo": round(tb, 1)}
    # mesmo instante:  corte_cam + t = tempo na camera  e  corte_k + t = tempo no jogo  ->  corte_k = corte_cam - atraso
    jg["corte"] = round(cam.get("corte", 0) - lag, 2)
    return {"metodo": usado, "atraso": round(lag, 2), "confianca": round(conf, 1) if conf is not None else None, "corte": jg["corte"]}

def lista_sons():
    os.makedirs(SONS, exist_ok=True)
    return sorted(os.path.splitext(f)[0] for f in os.listdir(SONS) if f.lower().endswith((".wav", ".mp3", ".ogg", ".m4a")))
def arq_som(nome):
    for f in os.listdir(SONS):
        if os.path.splitext(f)[0] == nome: return os.path.join(SONS, f)
    return None

def emoji_png(wd, e):
    from PIL import Image, ImageDraw, ImageFont
    out = os.path.join(wd, "emoji_" + "-".join("%x" % ord(c) for c in e) + ".png")
    if not os.path.exists(out):
        im = Image.new("RGBA", (300, 300)); f = ImageFont.truetype(r"C:\Windows\Fonts\seguiemj.ttf", 109)
        ImageDraw.Draw(im).text((150, 150), e, font=f, embedded_color=True, anchor="mm")
        bb = im.getbbox() or (0, 0, 300, 300); im = im.crop(bb); s = 250 / max(im.size)
        im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS).save(out)
    return out


# ------------------------------------------------------------------ legenda
def whisper():
    if _whisper[0] is None:
        from faster_whisper import WhisperModel
        _whisper[0] = WhisperModel("small", device="cpu", compute_type="int8")
    return _whisper[0]

def legendar(p, job):
    wd = pasta(p["id"]); ini, fim = faixa(p); D = fim - ini
    k = "unico" if p["modo"] == "unico" else (p.get("fala") or "cam")
    if k not in p["fontes"]: raise Erro("falta o arquivo de " + k)
    f = p["fontes"][k]; wav = os.path.join(wd, "fala.wav")
    if not f["audio"]: raise Erro("o video de " + k + " nao tem som")
    job["etapa"] = "Extraindo o audio..."
    rodar(["ffmpeg", "-v", "error", "-y", "-ss", f"{f.get('corte', 0) + ini:.3f}", "-t", f"{D:.3f}", "-i", os.path.join(wd, f["arq"]), "-vn", "-ac", "1", "-ar", "16000", wav])
    job["etapa"] = "Carregando o Whisper..."
    seg, info = whisper().transcribe(wav, word_timestamps=True, vad_filter=True, language=p.get("idioma") or None, condition_on_previous_text=False, beam_size=5)
    ws = []
    for g in seg:
        job["etapa"] = f"Transcrevendo... {min(100, int(g.end / max(D, 1) * 100))}%"
        if g.no_speech_prob > .8: continue
        ws += [[w.word.strip(), round(w.start + ini, 2), round(w.end + ini, 2)] for w in (g.words or []) if w.word.strip()]
    p = carregar(p["id"]); p["palavras"] = ws; gravar(p)
    return {"palavras": len(ws)}

RUIM = re.compile(r"(?i)^(porra|caralh\w*|merd\w*|put[ao]s?|fod\w*|fdp|cu|buceta|viad\w*|arromb\w*|desgra\w*|fuck\w*|shit\w*|bitch\w*|nigg\w*)$")
def censura(w):
    nu = re.sub(r"[^\wÀ-ÿ]", "", w)
    if RUIM.match(nu) and len(nu) > 1: i = w.find(nu) + 1; return w[:i] + "*" + w[i + 1:]
    return w

def picos(p, n=4):
    """momentos de reacao: volume da camera + palavras de emocao"""
    ini, fim = faixa(p); D = fim - ini; k = "unico" if p["modo"] == "unico" else "cam"
    f = p["fontes"].get(k)
    if not f or not f["audio"]: return [round(D * .5, 1)]
    a = audio_np(os.path.join(pasta(p["id"]), f["arq"]), f.get("corte", 0) + ini, D, 8000)
    m = len(a) // 800
    if m < 5: return [round(D * .5, 1)]
    r = np.sqrt((a[:m * 800].reshape(m, 800) ** 2).mean(1) + 1e-9); r = 20 * np.log10(r)
    s = np.convolve(r, np.ones(5) / 5, "same"); s = (s - np.median(s)) / (s.std() + 1e-6)
    emo = re.compile(r"(?i)^(go+l+|kk+|(ha){2,}|caralh\w*|porra|n[aã]o|absurdo|chora|toma|uau|ihh+|aa+h|uhh+|chupa|vergonha)\W*$")
    for w, a0, b0 in p.get("palavras", []):
        if emo.search(w):
            i = int((a0 - ini) * 10)
            if 0 <= i < m: s[i:i + 12] += .5
    s[:5] = -9; o = []
    while len(o) < n and s.max() > .6:
        i = int(s.argmax()); j = i; r3 = np.convolve(r, np.ones(3) / 3, "same"); topo = r3[max(0, i - 10):i + 10].max()
        while j > 0 and i - j < 25 and r3[j - 1] > topo - 8: j -= 1   # volta ate o comeco do grito
        o.append(round(j / 10 + .1, 1)); s[max(0, i - 30):i + 30] = -9
    return o or [round(D * .5, 1)]   # do mais forte pro mais fraco


# ------------------------------------------------------------------ edicoes
PADRAO = {"zoom": 1.2, "tremer": .5, "pb": 2.5, "saturar": 1.5, "flash": .15, "vinheta": 2.5, "lento": 2.0, "replay": 3.0, "congelar": 1.2, "texto": 2.0, "emoji": 1.5, "som": 0}
SINONIMO = {"camera lenta": "lento", "slow": "lento", "slowmo": "lento", "camera_lenta": "lento", "preto e branco": "pb", "preto_e_branco": "pb", "freeze": "congelar", "pausa": "congelar",
            "shake": "tremer", "tremida": "tremer", "texto_meme": "texto", "legenda": "texto", "som_efeito": "som", "efeito_sonoro": "som", "sfx": "som", "cor": "saturar", "repeticao": "replay"}
POS = ("cima", "meio", "baixo")

def norm_ed(e, D, sons):
    if not isinstance(e, dict): return None
    tipo = str(e.get("tipo", "")).lower().strip(); tipo = SINONIMO.get(tipo, tipo)
    if tipo not in PADRAO: return None
    t = lim(num(e.get("t")), 0, max(0, D - .1)); dur = lim(num(e.get("dur"), PADRAO[tipo]) or PADRAO[tipo], .1, 8)
    o = {"id": e.get("id") or curto(), "tipo": tipo, "t": round(t, 2), "dur": round(dur, 2)}
    if e.get("grupo"): o["grupo"] = e["grupo"]
    if e.get("origem"): o["origem"] = str(e["origem"])[:40]
    if tipo == "zoom":
        al = str(e.get("alvo") or "cam").lower(); al = "jogo1" if al == "jogo" else al
        o["alvo"] = al if al in ("cam", "jogo1", "jogo2") else "cam"
        o["forca"] = round(lim(num(e.get("forca"), 1.3) or 1.3, 1.05, 1.8), 2)
        o["cx"] = round(lim(num(e.get("cx"), .5), 0, 1), 3); o["cy"] = round(lim(num(e.get("cy"), .5), 0, 1), 3)
    elif tipo in ("lento", "replay"):
        o["fator"] = round(lim(num(e.get("fator"), .5) or .5, .25, .9), 2); o["dur"] = round(min(o["dur"], D - t), 2)
        if o["dur"] < .3: return None
        if tipo == "replay": o["depois"] = round(lim(num(e.get("depois"), 2.0), 0, 6), 2)   # replay entra depois da reacao
    elif tipo == "texto":
        tx = re.sub(r"[{}\\]", "", str(e.get("texto") or "")).strip()[:70]
        if not tx: return None
        o["texto"] = tx; o["pos"] = e.get("pos") if e.get("pos") in POS else "cima"
    elif tipo == "emoji":
        em = str(e.get("emoji") or "😂").strip()[:8] or "😂"
        if re.fullmatch(r"[\w\s.,!?-]*", em): em = "😂"   # veio texto no lugar de emoji
        o["emoji"] = em; o["pos"] = e.get("pos") if e.get("pos") in POS else "cima"
    elif tipo == "som":
        s = str(e.get("som") or "").lower().strip()
        if s not in sons: s = next((x for x in sons if s and (x.startswith(s[:4]) or s.startswith(x[:4]))), "boom" if "boom" in sons else (sons[0] if sons else ""))
        if not s: return None
        o["som"] = s; o["vol"] = round(lim(num(e.get("vol"), 1) or 1, .1, 2), 2)
    return o

def receita(nome, t, D):
    g = nome + "-" + curto()[:4]; E = []
    def a(**k): k["grupo"] = g; k["origem"] = "receita " + nome; E.append(k)
    if nome == "engracada":
        a(tipo="zoom", t=t - .05, dur=1.1, alvo="cam", forca=1.45); a(tipo="som", t=t, som="boom"); a(tipo="tremer", t=t, dur=.35)
        a(tipo="emoji", t=t + .1, dur=1.4, emoji="😂", pos="cima"); a(tipo="saturar", t=t, dur=1.1)
    elif nome == "vergonha":
        a(tipo="pb", t=t - .02, dur=.3); a(tipo="congelar", t=t, dur=1.4); a(tipo="som", t=t, som="fracasso")
        a(tipo="emoji", t=t, dur=1.6, emoji="💀", pos="cima"); a(tipo="zoom", t=t - .6, dur=.7, alvo="cam", forca=1.5)
    elif nome == "dramatica":
        s = max(0, t - .6); a(tipo="lento", t=s, dur=1.8, fator=.5); a(tipo="pb", t=s, dur=2.4); a(tipo="vinheta", t=s, dur=2.6)
        a(tipo="som", t=s, som="coracao"); a(tipo="zoom", t=s, dur=2.2, alvo="cam", forca=1.25)
    elif nome == "hype":
        a(tipo="flash", t=t, dur=.15); a(tipo="tremer", t=t, dur=.5); a(tipo="zoom", t=t, dur=.9, alvo="jogo1", forca=1.2)
        a(tipo="saturar", t=t, dur=1.5); a(tipo="som", t=t, som="torcida", vol=.8); a(tipo="emoji", t=t + .1, dur=1.5, emoji="🔥", pos="cima")
    elif nome == "gol":
        a(tipo="flash", t=t, dur=.15); a(tipo="tremer", t=t, dur=.6); a(tipo="som", t=t, som="torcida"); a(tipo="texto", t=t, dur=2.2, texto="GOOOOOL!", pos="meio")
        a(tipo="zoom", t=t + .2, dur=1.6, alvo="cam", forca=1.3); a(tipo="emoji", t=t + .3, dur=1.6, emoji="⚽", pos="cima")
        if t > 1.5: a(tipo="replay", t=max(0, t - 3), dur=min(3.5, t + .5), fator=.5, depois=2.0)
    elif nome == "triste":
        a(tipo="pb", t=t, dur=3); a(tipo="lento", t=t, dur=1.5, fator=.6); a(tipo="som", t=t, som="triste", vol=.6)
        a(tipo="emoji", t=t + .3, dur=2, emoji="😢", pos="cima"); a(tipo="vinheta", t=t, dur=3)
    elif nome == "susto":
        a(tipo="zoom", t=t, dur=.6, alvo="cam", forca=1.6); a(tipo="som", t=t, som="disco"); a(tipo="congelar", t=t + .1, dur=1.0)
        a(tipo="emoji", t=t + .1, dur=1.3, emoji="😱", pos="cima")
    else:
        return []
    for e in E: e["t"] = round(lim(e["t"], 0, max(0, D - .1)), 2)
    return E

RECEITAS = ("engracada", "vergonha", "dramatica", "hype", "gol", "triste", "susto")
PALAVRA_RECEITA = [(r"vergonha|mico|fail|fracass|humilh|chacota|pagou|passou vergonha", "vergonha"), (r"engra|zoeira|zoar|meme|rir|risad|comedi|palha[cç]", "engracada"),
                   (r"dram|suspense|tens", "dramatica"), (r"susto|assust|choque|surpres", "susto"), (r"trist|chor|derrot|eliminad|rebaix|luto", "triste"),
                   (r"\bgol|golaço|golaco", "gol"), (r"hype|empolg|explo|insan|brab|[eé]pic|vibra", "hype")]


# ------------------------------------------------------------------ linha do tempo (camera lenta, congelar, replay)
def seglen(s): return s["dur"] if s["tipo"] == "congelar" else (s["b"] - s["a"]) / s["f"]

def linha_do_tempo(eds, D):
    segs, cur = [], 0.0
    for e in sorted((e for e in eds if e["tipo"] == "lento"), key=lambda e: e["t"]):
        a, b = max(cur, e["t"]), min(D, e["t"] + e["dur"])
        if b - a < .15: continue
        if a > cur + .02: segs.append({"tipo": "n", "a": cur, "b": a, "f": 1})
        segs.append({"tipo": "lento", "a": a, "b": b, "f": e["fator"]}); cur = b
    if cur < D - .02: segs.append({"tipo": "n", "a": cur, "b": D, "f": 1})
    if not segs: segs = [{"tipo": "n", "a": 0, "b": D, "f": 1}]

    def corta(x):   # divide o trecho que contem x; devolve o indice onde inserir algo em x
        for i, s in enumerate(segs):
            if s["tipo"] in ("n", "lento") and s["a"] - .001 <= x <= s["b"] + .001:
                if x - s["a"] < .03: return i
                if s["b"] - x < .03: return i + 1
                segs[i:i + 1] = [dict(s, b=x), dict(s, a=x)]; return i + 1
        return len(segs)
    for e in sorted((e for e in eds if e["tipo"] == "congelar"), key=lambda e: e["t"]):
        segs.insert(corta(e["t"]), {"tipo": "congelar", "a": min(e["t"], D - .1), "b": min(e["t"], D - .1), "f": 1, "dur": e["dur"]})
    for e in sorted((e for e in eds if e["tipo"] == "replay"), key=lambda e: e["t"]):
        a, b = e["t"], min(D, e["t"] + e["dur"])
        segs.insert(corta(min(D, b + e.get("depois", 2.0))), {"tipo": "replay", "a": a, "b": b, "f": e["fator"]})
    return segs

def mapa(segs, x):
    o = 0.0
    for s in segs:
        if s["tipo"] in ("n", "lento") and s["a"] - .001 <= x <= s["b"] + .001: return o + (lim(x, s["a"], s["b"]) - s["a"]) / s["f"]
        o += seglen(s)
    return o


# ------------------------------------------------------------------ legenda ASS
def ts(t): t = max(0, t); return "%d:%02d:%05.2f" % (t // 3600, t % 3600 // 60, t % 60)
def cor_ass(h):
    h = (h or "#FFD800").lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h): h = "FFD800"
    return "&H00%s%s%s&" % (h[4:6], h[2:4], h[0:2])
def limpa(s): return re.sub(r"[{}\\]", "", str(s)).replace("\n", r"\N")

def montar_ass(p, eds, segs, D, ini, hs):
    hc = hs[0][1]; leg = p.get("legenda") or {}; tam = int(lim(num(leg.get("tamanho"), 76), 40, 130))
    yc = int(H * lim(num(leg.get("y")), .05, .95)) if leg.get("y") not in (None, "") else hc + 120
    s = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\nScaledBorderAndShadow: yes\n[V4+ Styles]\n"
         "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n"
         f"Style: Cap,Arial Black,{tam},&H00FFFFFF,&H0,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,7,3,5,40,40,0,1\n"
         "Style: Hook,Arial Black,62,&H00101010,&H0,&H00FFFFFF,&H00FFFFFF,0,0,0,0,100,100,0,0,3,18,0,5,80,80,0,1\n"
         "Style: Meme,Impact,124,&H00FFFFFF,&H0,&H00000000,&H90000000,0,0,0,0,100,100,1,0,1,9,4,5,40,40,0,1\n"
         "Style: Tag,Arial Black,34,&H00FFFFFF,&H0,&H99000000,&H99000000,0,0,0,0,100,100,0,0,3,12,0,7,0,0,0,1\n"
         "Style: Replay,Arial Black,40,&H00FFFFFF,&H0,&H002020E0,&H002020E0,0,0,0,0,100,100,2,0,3,14,0,9,0,0,0,1\n"
         "[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n")
    TOT = sum(seglen(x) for x in segs); ev = []
    if p.get("titulo", "").strip():
        ev.append(f"Dialogue: 5,{ts(0)},{ts(TOT)},Hook,,0,0,0,,{{\\pos(540,150)\\fad(0,120)\\t(0,140,\\fscx107\\fscy107)\\t(140,260,\\fscx100\\fscy100)}}{limpa(p['titulo'].strip())}")
    y = hc
    for pn, h in hs[1:]:
        r = (p["paineis"].get(pn) or {}).get("rotulo", "").strip()
        if r: ev.append(f"Dialogue: 4,{ts(0)},{ts(TOT)},Tag,,0,0,0,,{{\\pos(24,{y + 18})}}{limpa(r.upper())}")
        y += h
    o = 0.0
    for sg in segs:
        if sg["tipo"] == "replay": ev.append(f"Dialogue: 6,{ts(o)},{ts(o + seglen(sg))},Replay,,0,0,0,,{{\\pos(1050,{hc + 24})}}REPLAY")
        o += seglen(sg)
    if leg.get("ligada", True):
        ws = [w for w in p.get("palavras", []) if ini - .05 <= w[1] and w[2] <= ini + D + .2]
        grupos, cur = [], []
        for w in ws:
            if cur and (len(cur) == 3 or w[1] - cur[-1][2] > .6 or re.search(r"[.!?]$", cur[-1][0])): grupos.append(cur); cur = []
            cur.append(w)
        if cur: grupos.append(cur)
        cen = leg.get("censurar", True); destaque = cor_ass(leg.get("cor"))
        fmt = lambda w: limpa((censura(w) if cen else w).upper().strip(".,;:"))
        for k, g in enumerate(grupos):
            prox = grupos[k + 1][0][1] if k + 1 < len(grupos) else g[-1][2] + .4
            for i, w in enumerate(g):
                a = mapa(segs, w[1] - ini); b = mapa(segs, (g[i + 1][1] if i + 1 < len(g) else min(prox, w[2] + .35)) - ini)
                if b - a > .03:
                    ev.append(f"Dialogue: 1,{ts(a)},{ts(b)},Cap,,0,0,0,,{{\\pos(540,{yc})}}" + " ".join(("{\\c" + destaque + "}" if x is w else "{\\c&HFFFFFF&}") + fmt(x[0]) for x in g))
    ypos = {"cima": int(hc * .55), "meio": hc, "baixo": H - 320}
    for e in eds:
        if e["tipo"] == "texto":
            a = mapa(segs, e["t"]); ev.append(f"Dialogue: 3,{ts(a)},{ts(a + e['dur'])},Meme,,0,0,0,,{{\\pos(540,{ypos[e['pos']]})\\fscx40\\fscy40\\t(0,130,\\fscx118\\fscy118)\\t(130,230,\\fscx100\\fscy100)}}{limpa(e['texto'].upper())}")
    return s + "\n".join(ev) + "\n"


# ------------------------------------------------------------------ render
def env(T, a, b, sobe=.12, desce=.15):
    return f"between({T},{a:.3f},{b:.3f})*min(1,({T}-{a:.3f})/{sobe})*min(1,({b:.3f}-{T})/{desce})"

def painel(src, out, rect, wp, hp, encaixe, zooms):
    x, y, w, h = [lim(num(v), 0, 1) for v in rect]; w = max(.05, min(w, 1 - x)); h = max(.05, min(h, 1 - y))
    f = f"[{src}]crop=trunc(iw*{w:.4f}/2)*2:trunc(ih*{h:.4f}/2)*2:trunc(iw*{x:.4f}):trunc(ih*{y:.4f})"
    if encaixe == "inteiro":
        f += (f",split[{out}x][{out}y];[{out}x]scale={wp // 4}:{hp // 4}:force_original_aspect_ratio=increase,crop={wp // 4}:{hp // 4},boxblur=8:2,eq=brightness=-.18,scale={wp}:{hp}[{out}g];"
              f"[{out}y]scale={wp}:{hp}:force_original_aspect_ratio=decrease:flags=lanczos[{out}f];[{out}g][{out}f]overlay=(W-w)/2:(H-h)/2")
    else:
        f += f",scale={wp}:{hp}:force_original_aspect_ratio=increase:flags=lanczos,crop={wp}:{hp}"
    f += ",setsar=1"
    if zooms:
        T = "on/30"; z = "+".join(f"{e['forca'] - 1:.3f}*{env(T, e['t'], e['t'] + e['dur'])}" for e in zooms)
        cx, cy = ".5", ".5"
        for e in reversed(zooms):
            cx = f"if(between({T},{e['t']:.3f},{e['t'] + e['dur']:.3f}),{e['cx']},{cx})"; cy = f"if(between({T},{e['t']:.3f},{e['t'] + e['dur']:.3f}),{e['cy']},{cy})"
        f += (f",zoompan=z='min(1.8,1+{z})':x='max(0,min(iw-iw/zoom,iw*{cx}-iw/zoom/2))':y='max(0,min(ih-ih/zoom,ih*{cy}-ih/zoom/2))'"
              f":d=1:s={wp}x{hp}:fps=30")
    return f + f"[{out}]"

def quando(eds, tipo):
    xs = [e for e in eds if e["tipo"] == tipo]
    return "+".join(f"between(t,{e['t']:.3f},{e['t'] + e['dur']:.3f})" for e in xs)

def atempo(f):
    o = []
    while f < .5: o.append("atempo=0.5"); f /= .5
    o.append(f"atempo={f:.4f}"); return ",".join(o)

def renderizar(p, previa, job):
    wd = pasta(p["id"]); fal = faltando(p)
    if fal: raise Erro("Falta mandar o video: " + ", ".join(fal))
    ini, fim = faixa(p); D = fim - ini
    if D < 1: raise Erro("O corte precisa ter pelo menos 1 segundo")
    sons = lista_sons(); eds = [x for x in (norm_ed(e, D, sons) for e in p.get("edicoes", [])) if x]
    ativos = paineis_ativos(p); eds = [e for e in eds if e["tipo"] != "zoom" or e["alvo"] in ativos]
    segs = linha_do_tempo(eds, D); TOT = sum(seglen(s) for s in segs); hs = alturas(p)
    with open(os.path.join(wd, "leg.ass"), "w", encoding="utf-8") as q: q.write(montar_ass(p, eds, segs, D, ini, hs))

    args = ["ffmpeg", "-v", "error", "-y", "-nostats", "-progress", "pipe:1"]; idx = {}; n = 0
    atraso = {}   # jogo que comeca depois da camera: segura o 1o quadro e o som entra atrasado
    for k in fontes_usadas(p):
        f = p["fontes"][k]; s0 = f.get("corte", 0) + ini; atraso[k] = max(0.0, -s0)
        if atraso[k] >= D: raise Erro(f"O {k} só começa depois do fim do corte. Ajuste a sincronização.")
        args += ["-ss", f"{max(0, s0):.3f}", "-t", f"{D + .6:.3f}", "-i", os.path.join(wd, f["arq"])]; idx[k] = n; n += 1
    emos = [e for e in eds if e["tipo"] == "emoji"]
    for e in emos: args += ["-loop", "1", "-framerate", "30", "-t", f"{TOT + .2:.2f}", "-i", emoji_png(wd, e["emoji"])]; e["_i"] = n; n += 1
    sfxs = [e for e in eds if e["tipo"] == "som" and arq_som(e["som"])]
    for e in sfxs: args += ["-i", arq_som(e["som"])]; e["_i"] = n; n += 1

    fl = []
    for k in idx:
        pns = [pn for pn in ativos if fonte_de(p, pn) == k]
        pad = f",tpad=start_mode=clone:start_duration={atraso[k]:.3f}:stop_mode=clone:stop_duration={D + 1:.3f}" if k != mestre(p) else ""
        fl.append(f"[{idx[k]}:v]fps=30,setpts=PTS-STARTPTS{pad}" + (f",split={len(pns)}" if len(pns) > 1 else "") + "".join(f"[s_{x}]" for x in pns))
    for pn, hp in hs:
        pc = p["paineis"][pn]; fl.append(painel("s_" + pn, "p_" + pn, pc.get("rect", [0, 0, 1, 1]), W, hp, pc.get("encaixe", "preencher"), [e for e in eds if e["tipo"] == "zoom" and e["alvo"] == pn]))
    fl.append("".join(f"[p_{pn}]" for pn, _ in hs) + f"vstack=inputs={len(hs)}[base0]")
    ch = []
    if quando(eds, "saturar"): ch.append(f"eq=saturation=2.1:contrast=1.2:enable='{quando(eds, 'saturar')}'")
    if quando(eds, "pb"): ch.append(f"hue=s=0:enable='{quando(eds, 'pb')}'")
    if quando(eds, "vinheta"): ch.append(f"vignette=angle=PI/3.3:enable='{quando(eds, 'vinheta')}'")
    if quando(eds, "flash"): ch.append(f"drawbox=x=0:y=0:w=iw:h=ih:color=white@0.75:t=fill:enable='{quando(eds, 'flash')}'")
    if quando(eds, "tremer"):
        E = quando(eds, "tremer"); ch.append(f"scale={par(W * 1.06)}:{par(H * 1.06)},crop={W}:{H}:x='(iw-ow)/2+min(1,{E})*(iw-ow)/2*sin(t*67)':y='(ih-oh)/2+min(1,{E})*(ih-oh)/2*cos(t*53)'")
    ch.append("format=yuv420p"); fl.append("[base0]" + ",".join(ch) + "[base]")

    # audio base (camera + jogos)
    aud = []
    for k in idx:
        f = p["fontes"][k]; vol = lim(num(f.get("vol"), 1), 0, 3)
        if f.get("audio") and vol > 0:
            ad = f",adelay={int(atraso[k] * 1000)}:all=1" if atraso[k] > 0 else ""
            fl.append(f"[{idx[k]}:a]aresample=48000,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,asetpts=PTS-STARTPTS{ad},volume={vol:.2f}[a_{k}]"); aud.append(f"[a_{k}]")
    if not aud: fl.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={D:.3f}[am]")
    elif len(aud) == 1: fl.append(f"{aud[0]}apad,atrim=duration={D:.3f}[am]")
    else: fl.append("".join(aud) + f"amix=inputs={len(aud)}:normalize=0:duration=longest,apad,atrim=duration={D:.3f}[am]")

    na = sum(1 for s in segs if s["tipo"] != "congelar")
    fl.append(f"[base]split={len(segs)}" + "".join(f"[b{i}]" for i in range(len(segs))))
    fl.append(f"[am]asplit={na}" + "".join(f"[ax{j}]" for j in range(na)) if na > 1 else f"[am]anull[ax0]")
    j = 0; par_ = []
    for i, s in enumerate(segs):
        if s["tipo"] == "congelar":
            fl.append(f"[b{i}]trim=start={s['a']:.3f}:duration=0.05,setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={s['dur']:.3f},trim=duration={s['dur']:.3f},fps=30[v{i}]")
            fl.append(f"aevalsrc=0|0:c=stereo:s=48000:d={s['dur']:.3f},aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[a{i}]")
        else:
            lento = s["f"] < .999
            fl.append(f"[b{i}]trim=start={s['a']:.3f}:end={s['b']:.3f},setpts=(PTS-STARTPTS)/{s['f']:.4f}" + (",fps=30" if lento else "") + f"[v{i}]")
            fl.append(f"[ax{j}]atrim=start={s['a']:.3f}:end={s['b']:.3f},asetpts=PTS-STARTPTS" + ("," + atempo(s["f"]) if lento else "") + (",volume=0.7" if s["tipo"] == "replay" else "") + f"[a{i}]")
            j += 1
        par_.append(f"[v{i}][a{i}]")
    fl.append("".join(par_) + f"concat=n={len(segs)}:v=1:a=1[vc][ac]")

    fl.append("[vc]ass=leg.ass[vx0]"); hc = hs[0][1]; cur = "vx0"
    posx = {"cima": (W - 290, int(hc * .55) - 125), "meio": (W // 2 - 125, hc - 125), "baixo": (W // 2 - 125, H - 440)}
    for k, e in enumerate(emos):
        a = mapa(segs, e["t"]); b = a + e["dur"]; x, y = posx[e["pos"]]
        fl.append(f"[{e['_i']}:v]format=rgba[em{k}];[{cur}][em{k}]overlay=x={x}:y='{y}-60*abs(sin((t-{a:.3f})*7))*exp(-(t-{a:.3f})*3)':enable='between(t,{a:.3f},{b:.3f})'[vx{k + 1}]"); cur = f"vx{k + 1}"
    fl.append(f"[{cur}]" + ("scale=540:960," if previa else "") + "format=yuv420p[vo]")
    mix = ["[ac]"]
    for k, e in enumerate(sfxs):
        ms = int(mapa(segs, e["t"]) * 1000)
        fl.append(f"[{e['_i']}:a]aresample=48000,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,volume={e['vol']:.2f},adelay={ms}:all=1[sf{k}]"); mix.append(f"[sf{k}]")
    fl.append("".join(mix) + (f"amix=inputs={len(mix)}:normalize=0:duration=first," if len(mix) > 1 else "") + "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[ao]")
    with open(os.path.join(wd, "filtro.txt"), "w", encoding="utf-8") as q: q.write(";\n".join(fl))

    out = os.path.join(wd, "previa.mp4" if previa else "final.mp4")
    args += ["-/filter_complex", "filtro.txt", "-map", "[vo]", "-map", "[ao]", "-r", "30", "-c:v", "libx264", "-preset", "ultrafast" if previa else "medium",
             "-crf", "26" if previa else "19", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-t", f"{TOT:.3f}", out]
    job["etapa"] = "Renderizando 0%"
    with open(os.path.join(wd, "ffmpeg.log"), "w", encoding="utf-8") as lg:
        pr = subprocess.Popen(args, cwd=wd, stdout=subprocess.PIPE, stderr=lg, text=True, creationflags=NOWIN)
        for linha in pr.stdout:
            if linha.startswith("out_time_us="):
                us = num(linha.split("=")[1]); job["etapa"] = f"Renderizando {int(lim(us / 1e6 / TOT * 100, 0, 99))}%"
        pr.wait()
    if pr.returncode:
        with open(os.path.join(wd, "ffmpeg.log"), encoding="utf-8", errors="replace") as q: raise Erro("FFmpeg falhou: " + q.read()[-600:])
    p = carregar(p["id"]); p["segs"] = segs; p["dur_saida"] = round(TOT, 2); res = {"arquivo": os.path.basename(out), "dur": round(TOT, 2), "segs": segs}
    if not previa:
        os.makedirs(SAIDA, exist_ok=True)
        nome = re.sub(r"[^\w-]+", "-", (p.get("titulo") or p.get("nome") or "futebol").lower(), flags=re.U).strip("-")[:40] or "futebol"
        alvo = os.path.join(SAIDA, f"{time.strftime('%Y%m%d-%H%M')}_{nome}.mp4"); shutil.copy(out, alvo)
        with open(alvo[:-4] + ".txt", "w", encoding="utf-8") as q:
            q.write((p.get("titulo") or "") + "\n\n#futebol #gremio #internacional #grenal #futebolbrasileiro #fyp")
        res["salvo"] = alvo; p["ultimo_final"] = alvo
    gravar(p); return res


# ------------------------------------------------------------------ IA (Ollama local)
def liga_ollama():
    for k in range(25):
        try: urllib.request.urlopen("http://localhost:11434/api/tags", timeout=3).read(); return
        except OSError:
            if k == 0: subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NOWIN)
            time.sleep(1)
    raise Erro("O Ollama nao ligou")

def ollama(prompt, schema):
    b = {"model": MODELO_IA, "prompt": prompt, "format": schema, "stream": False, "keep_alive": "15m", "options": {"temperature": .4, "num_predict": 900, "num_ctx": 8192}}
    r = urllib.request.Request("http://localhost:11434/api/generate", json.dumps(b).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=300) as f: return json.loads(json.load(f)["response"])

TIPO_PALAVRA = {"zoom": r"zoom|aproxim|\bclose\b", "tremer": r"trem[ae]|tremid|shake|balan", "pb": r"preto e branco|p&b|\bpb\b|sem cor", "saturar": r"satur|cores? fort|colorid", "flash": r"flash|clar[aã]o",
                "vinheta": r"vinhet", "lento": r"c[aâ]mera lenta|\blent[oa]|slow", "replay": r"replay|repet", "congelar": r"congel|freeze|pausa", "texto": r"texto|escrit|frase",
                "emoji": r"emoji", "som": r"\bsom\b|\bsons\b|efeito sonoro|barulho"}

def frases_txt(p, ini, D):
    o, cur = [], []
    for w in p.get("palavras", []):
        if not (ini <= w[1] <= ini + D): continue
        if cur and (w[1] - cur[-1][2] > .7 or len(cur) >= 12): o.append(cur); cur = []
        cur.append(w)
    if cur: o.append(cur)
    return "\n".join(f"[{c[0][1] - ini:.1f}s] {' '.join(x[0] for x in c)}" for c in o[:70]) or "(sem legenda ainda)"

SOM_PALAVRA = {"boom": r"boom|vine|bum\b|grave", "whoosh": r"whoosh|vupt|vento|transi", "ding": r"ding|sino|plim", "apito": r"apito|juiz|[aá]rbitro",
               "torcida": r"torcida|est[aá]dio|multid", "fracasso": r"fracass|trombone|fail|wah", "boing": r"boing|mola", "coracao": r"cora[cç][aã]o|batida|suspense",
               "disco": r"disco|arranh|scratch", "pop": r"\bpop\b", "erro": r"\berro\b|buzina|errado", "tiro": r"tiro|bala|disparo", "triste": r"triste|sad|violino|choro"}
EMOJI_RX = re.compile(r"[\U0001F300-\U0001FAFF☀-➿]️?")
ALVO_RX = [("jogo2", r"jogo ?2|segundo jogo|outro jogo|de baixo"), ("jogo1", r"jogo ?1|no jogo|primeiro jogo|\blance\b|na partida"), ("cam", r"c[aâ]mera|galera|cara|rea[cç][aã]o|na gente|rosto")]

def pedir_ia(p, pedido, t_player, job):
    ini, fim = faixa(p); D = fim - ini; sons = lista_sons(); txt = pedido.lower()
    p["chat"].append({"quem": "voce", "txt": pedido})
    def fim_(msg): p["chat"].append({"quem": "ia", "txt": msg}); return p, msg
    # 1) remover (por regra)
    if re.search(r"\b(tir[ae]|remov|apag|limp|sem)\w*", txt) and not re.search(r"\bcoloc|\bp[oõ]e\b|adicion|bota", txt):
        if re.search(r"\btud|todas|todos|geral\b", txt): n0 = len(p["edicoes"]); p["edicoes"] = []; return fim_(f"Removi todas as {n0} edições.")
        tipos = [t for t, rx in TIPO_PALAVRA.items() if re.search(rx, txt)]
        if not tipos: return fim_("Não entendi o que remover. Ex.: 'tira os zooms' ou 'tira tudo'.")
        n0 = len(p["edicoes"]); p["edicoes"] = [e for e in p["edicoes"] if e.get("tipo") not in tipos]
        return fim_(f"Removi {n0 - len(p['edicoes'])} edição(ões) de {', '.join(tipos)}.")
    job["etapa"] = "Achando os momentos de reação..."; pk = picos(p)
    # 2) quando: "no segundo 9", "aos 12s", "aqui" (tempo do player); "no gol" = maior grito
    tm = re.findall(r"(\d+(?:[.,]\d+)?)\s*(?:s\b|seg|segundo)", txt) or re.findall(r"\b(?:no|aos|em|segundo)\s+(\d+(?:[.,]\d+)?)\b", txt)
    alvo_t = lim(num(tm[0]), 0, D - .1) if tm else (t_player if t_player is not None and re.search(r"\baqui\b|nesse|neste|agora|esse momento", txt) else None)
    if alvo_t is None and re.search(r"\b(n|d)[oa] gol\b|hora do gol|grito|na rea[cç]", txt) and pk: alvo_t = pk[0]
    t0 = alvo_t if alvo_t is not None else (t_player if t_player is not None else (pk[0] if pk else D / 2))
    # 3) pedidos especificos por regra (a IA de 3B erra isso)
    novos, feito = [], []
    citado = re.findall(r"[\"'“”‘’]([^\"'“”‘’]{1,70})[\"'“”‘’]", pedido)
    pos = "baixo" if re.search(r"embaixo|em baixo|\bbaixo", txt) else ("meio" if re.search(r"\bmeio|centro", txt) else "cima")
    alvo = next((a for a, rx in ALVO_RX if re.search(rx, txt)), "cam")
    for tx in citado: novos.append({"tipo": "texto", "t": t0, "texto": tx, "pos": pos, "origem": "pedido"}); feito.append(f"texto “{tx}”")
    for s, rx in SOM_PALAVRA.items():
        if s in sons and re.search(rx, txt) and not (s == "triste" and not re.search(r"\bsom|m[uú]sica|violino", txt)):
            novos.append({"tipo": "som", "t": t0, "som": s, "origem": "pedido"}); feito.append("som " + s)
    for s in sons:   # sons que voces colocaram na pasta sfx (ex.: risada.mp3)
        if s not in SOM_PALAVRA and s.lower() in txt: novos.append({"tipo": "som", "t": t0, "som": s, "origem": "pedido"}); feito.append("som " + s)
    for em in EMOJI_RX.findall(pedido): novos.append({"tipo": "emoji", "t": t0, "emoji": em, "pos": pos, "origem": "pedido"}); feito.append(em)
    durs = re.findall(r"(?:por|durante)\s+(\d+(?:[.,]\d+)?)\s*(?:s\b|seg)", txt); dur = num(durs[0]) if durs else None
    for tipo, rx in TIPO_PALAVRA.items():
        if tipo in ("texto", "emoji", "som") or not re.search(rx, txt): continue
        e = {"tipo": tipo, "t": t0, "origem": "pedido"}
        if dur: e["dur"] = dur
        if tipo == "zoom": e.update(alvo=alvo, forca=1.5 if re.search(r"fort|bem|muito|grande", txt) else 1.3)
        if tipo in ("lento", "replay") and re.search(r"bem lent|muito lent", txt): e["fator"] = .3
        if tipo == "replay": e["t"] = max(0, t0 - 3); e.setdefault("dur", min(3.5, t0 + .5) or 2)
        novos.append(e); feito.append(tipo + (" na " + alvo if tipo == "zoom" else ""))
    if any(e['tipo'] == 'replay' for e in novos): novos = [e for e in novos if e['tipo'] != 'lento']; feito = [x for x in feito if x != 'lento']
    especifico = bool(novos)
    receitas = [r for rx, r in PALAVRA_RECEITA if re.search(rx, txt)]
    if especifico and not re.search(r"edi[cç]|estilo|clima|vibe", txt): receitas = []
    for nome in receitas[:2]:
        ts_ = [t0] if alvo_t is not None else (pk[:3] if nome in ("engracada", "hype", "vergonha") else pk[:1])
        for t in ts_: novos += receita(nome, t, D)
        feito.append(f"receita {nome} em " + ", ".join(f"{t:.1f}s" for t in ts_))
    # 4) IA local: pedido livre inteiro, ou textos meme para as receitas
    explic = ""
    if not especifico:
        try:
            job["etapa"] = "Ligando a IA local..."; liga_ollama(); job["etapa"] = "A IA está pensando..."
            base = f"""Vídeo vertical de futebol para TikTok: em cima a câmera com a galera de amigos (gremistas e colorados) reagindo ao jogo, embaixo o jogo.
Duração: {D:.1f} s. O QUE A GALERA FALA (segundo do corte):
{frases_txt(p, ini, D)}
MOMENTOS DE MAIOR GRITO: {', '.join(f'{x}s' for x in pk)}
PEDIDO DO USUÁRIO: "{pedido}"
"""
            if not novos:
                props = {"tipo": {"type": "string", "enum": ["receita"] + list(PADRAO)}, "t": {"type": "number"}, "dur": {"type": "number"}, "nome": {"type": "string", "enum": list(RECEITAS)},
                         "alvo": {"type": "string", "enum": ["cam", "jogo1", "jogo2"]}, "forca": {"type": "number"}, "fator": {"type": "number"}, "texto": {"type": "string"},
                         "emoji": {"type": "string"}, "pos": {"type": "string", "enum": list(POS)}, "som": {"type": "string", "enum": sons}}
                r = ollama(base + f"""Responda com as edições que cumprem o pedido. Tipos: receita (pacote pronto: {', '.join(RECEITAS)}), zoom (alvo cam/jogo1/jogo2, forca 1.1-1.6), tremer, pb, saturar, flash, vinheta, lento (fator 0.3-0.8), replay, congelar, texto (curto, português), emoji, som.
t entre 0 e {D:.1f}, no momento certo da fala ou do grito. "explicacao": 1 frase curta em português.""",
                           {"type": "object", "properties": {"explicacao": {"type": "string"}, "edicoes": {"type": "array", "items": {"type": "object", "properties": props, "required": ["tipo", "t"]}}}, "required": ["explicacao", "edicoes"]})
                for e in r.get("edicoes", [])[:15]:
                    if not isinstance(e, dict): continue
                    if alvo_t is not None and abs(num(e.get("t")) - alvo_t) > 2: e["t"] = alvo_t
                    if e.get("tipo") == "receita": novos += receita(e.get("nome") or "engracada", num(e.get("t")), D)
                    else: e["origem"] = "IA"; novos.append(e)
                explic = str(r.get("explicacao", ""))[:250]
            elif p.get("palavras"):
                r = ollama(base + "Crie de 1 a 2 textos MEME curtos (máx 5 palavras, português, zoeira de torcedor, sem palavrão pesado) que combinem com o que a galera fala, e o segundo onde aparecem.",
                           {"type": "object", "properties": {"textos": {"type": "array", "items": {"type": "object", "properties": {"texto": {"type": "string"}, "t": {"type": "number"}}, "required": ["texto", "t"]}}}, "required": ["textos"]})
                for x in r.get("textos", [])[:2]:
                    tx = str(x.get("texto", "")).strip().strip('"')
                    if 0 < len(tx.split()) <= 7: novos.append({"tipo": "texto", "t": num(x.get("t")), "dur": 1.8, "texto": tx, "pos": "meio", "origem": "IA"}); feito.append(f"texto da IA “{tx}”")
        except Exception as ex:
            explic = f"(IA local indisponível: {type(ex).__name__})"
    novos = [x for x in (norm_ed(e, D, sons) for e in novos) if x]
    if not novos:   # reserva
        for t in pk[:2]: novos += [x for x in (norm_ed(e, D, sons) for e in receita("engracada", t, D)) if x]
        feito.append("receita engracada nos gritos (não entendi o pedido direito)")
    p["edicoes"] += novos
    return fim_(((explic + " ") if explic else "") + ("Fiz: " + "; ".join(feito) + "." if feito else "") + f" (+{len(novos)} efeitos)")


# ------------------------------------------------------------------ tarefas em segundo plano
def tarefa(pid, tipo, fn):
    j = JOBS.get(pid)
    if j and j["estado"] == "rodando": raise Erro("Espere terminar: " + j["tipo"])
    job = {"estado": "rodando", "tipo": tipo, "etapa": "Começando...", "inicio": time.time()}; JOBS[pid] = job
    def run():
        try: job["resultado"] = fn(job); job["estado"] = "pronto"; job["etapa"] = "Pronto"
        except Exception as e:
            traceback.print_exc(); job["estado"] = "erro"; job["erro"] = str(e) or type(e).__name__; job["etapa"] = "ERRO: " + job["erro"]
    threading.Thread(target=run, daemon=True).start(); return job


# ------------------------------------------------------------------ HTTP
class H_(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def manda(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode(); self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8"); self.send_header("Content-Length", str(len(b))); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(b)
    def corpo(self):
        n = int(self.headers.get("Content-Length") or 0); return json.loads(self.rfile.read(n) or b"{}") if n else {}
    def arquivo(self, f, tipo=None):
        if not os.path.isfile(f): return self.manda({"erro": "arquivo nao existe"}, 404)
        tam = os.path.getsize(f); tipo = tipo or mimetypes.guess_type(f)[0] or "application/octet-stream"; rg = self.headers.get("Range"); a, b = 0, tam - 1
        m = re.match(r"bytes=(\d*)-(\d*)", rg or "")
        if m:
            if m.group(1): a = int(m.group(1)); b = int(m.group(2)) if m.group(2) else tam - 1
            else: a = max(0, tam - int(m.group(2)))
            b = min(b, tam - 1); self.send_response(206); self.send_header("Content-Range", f"bytes {a}-{b}/{tam}")
        else: self.send_response(200)
        self.send_header("Content-Type", tipo); self.send_header("Accept-Ranges", "bytes"); self.send_header("Content-Length", str(b - a + 1)); self.send_header("Cache-Control", "no-store"); self.end_headers()
        with open(f, "rb") as q:
            q.seek(a); r = b - a + 1
            try:
                while r > 0:
                    c = q.read(min(1 << 20, r))
                    if not c: break
                    self.wfile.write(c); r -= len(c)
            except (ConnectionError, OSError): pass

    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}; c = u.path
        try:
            if c in ("/", "/index.html"): return self.arquivo(os.path.join(AQUI, "index.html"), "text/html; charset=utf-8")
            if c == "/projetos":
                os.makedirs(TRAB, exist_ok=True); o = []
                for d in sorted(os.listdir(TRAB), reverse=True)[:40]:
                    try: p = carregar(d); o.append({"id": d, "nome": p.get("nome") or p.get("titulo") or d, "criado": p.get("criado")})
                    except Exception: pass
                return self.manda(o)
            if c == "/projeto": return self.manda(carregar(q.get("id")))
            if c == "/job": return self.manda(JOBS.get(q.get("id")) or {"estado": "nenhum"})
            if c == "/sons": return self.manda(lista_sons())
            if c == "/som": f = arq_som(q.get("n", "")); return self.arquivo(f) if f else self.manda({"erro": "?"}, 404)
            if c == "/picos": return self.manda(picos(carregar(q.get("id"))))
            if c == "/arquivo":
                n = os.path.basename(q.get("f", "")); return self.arquivo(os.path.join(pasta(q.get("id")), n))
            return self.manda({"erro": "rota?"}, 404)
        except Erro as e: return self.manda({"erro": str(e)}, 400)
        except Exception as e: traceback.print_exc(); return self.manda({"erro": f"{type(e).__name__}: {e}"}, 500)

    def do_POST(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}; c = u.path; pid = q.get("id")
        try:
            if c == "/novo": return self.manda(novo_projeto())
            if c == "/upload":
                p = carregar(pid); campo = q.get("campo")
                if campo not in ("cam", "jogo1", "jogo2", "unico"): raise Erro("campo?")
                nome = os.path.basename(q.get("nome") or "video.mp4"); ext = os.path.splitext(nome)[1].lower()[:6] or ".mp4"
                n = int(self.headers.get("Content-Length") or 0); wd = pasta(pid)
                for f in os.listdir(wd):
                    if os.path.splitext(f)[0] == campo and f.endswith(ext) is False and not f.endswith(".jpg"): os.remove(os.path.join(wd, f))
                dst = os.path.join(wd, campo + ext)
                with open(dst, "wb") as f:
                    while n > 0:
                        b = self.rfile.read(min(1 << 20, n))
                        if not b: break
                        f.write(b); n -= len(b)
                info = sonda(dst); velho = p["fontes"].get(campo, {})
                p = carregar(pid)
                p["fontes"][campo] = dict(info, arq=campo + ext, nome=nome, corte=velho.get("corte", 0), vol=velho.get("vol", 1.0 if campo in ("cam", "unico") else .7))
                if campo == "unico": p["modo"] = "unico"
                elif campo in ("cam", "jogo1", "jogo2"): p["modo"] = "separado"
                if campo == "jogo2": p["dois_jogos"] = True
                if not p.get("nome"): p["nome"] = os.path.splitext(nome)[0][:40]
                quadro(p, campo, min(5.0, info["dur"] / 3)); gravar(p); return self.manda(p)
            if c == "/salvar":
                b = self.corpo(); p = carregar(pid)
                for k in ("nome", "modo", "dois_jogos", "ini", "fim", "divisao", "paineis", "fala", "idioma", "palavras", "titulo", "legenda", "edicoes"):
                    if k in b: p[k] = b[k]
                for k, v in (b.get("fontes") or {}).items():
                    if k in p["fontes"]:
                        for x in ("corte", "vol"):
                            if x in v: p["fontes"][k][x] = num(v[x])
                gravar(p); return self.manda(p)
            if c == "/quadros":
                p = carregar(pid); t = num(q.get("t"), 0)
                for k in p["fontes"]: quadro(p, k, t)
                return self.manda({"ok": True})
            if c == "/sincronizar":
                p = carregar(pid); r = sincronizar(p, q.get("campo", "jogo1"), q.get("metodo", "auto")); gravar(p); quadro(p, "cam", 5)
                for k in ("jogo1", "jogo2"):
                    if k in p["fontes"]: quadro(p, k, 5)
                r["projeto"] = p; return self.manda(r)
            if c == "/legendar": return self.manda(tarefa(pid, "legenda", lambda job: legendar(carregar(pid), job)))
            if c == "/render":
                prev = q.get("previa") == "1"; return self.manda(tarefa(pid, "prévia" if prev else "render final", lambda job: renderizar(carregar(pid), prev, job)))
            if c == "/ia":
                b = self.corpo(); pedido = str(b.get("pedido", "")).strip()[:500]
                if not pedido: raise Erro("escreva o pedido")
                tp = b.get("t_player"); tp = num(tp) if tp is not None else None
                def fn(job):
                    p, msg = pedir_ia(carregar(pid), pedido, tp, job); atual = carregar(pid); atual["edicoes"], atual["chat"] = p["edicoes"], p["chat"][-60:]; gravar(atual); return {"msg": msg}
                return self.manda(tarefa(pid, "IA", fn))
            if c == "/receita":
                b = self.corpo(); p = carregar(pid); ini, fim = faixa(p); D = fim - ini; nome = b.get("nome")
                if nome not in RECEITAS: raise Erro("receita?")
                ts_ = [num(b["t"])] if b.get("t") is not None else (picos(p)[:3] if nome in ("engracada", "hype", "vergonha") else picos(p)[:1])
                sons = lista_sons(); add = []
                for t in ts_: add += [x for x in (norm_ed(e, D, sons) for e in receita(nome, t, D)) if x]
                p["edicoes"] += add; p["chat"].append({"quem": "ia", "txt": f"Receita '{nome}' em {', '.join(f'{t:.1f}s' for t in ts_)} (+{len(add)} efeitos)"}); gravar(p); return self.manda(p)
            if c == "/abrir":
                try: alvo = carregar(pid).get("ultimo_final")
                except Erro: alvo = None
                if alvo and os.path.exists(alvo): subprocess.Popen(["explorer", "/select,", alvo])
                else: os.makedirs(SAIDA, exist_ok=True); os.startfile(SAIDA)
                return self.manda({"ok": True})
            return self.manda({"erro": "rota?"}, 404)
        except Erro as e: return self.manda({"erro": str(e)}, 400)
        except Exception as e: traceback.print_exc(); return self.manda({"erro": f"{type(e).__name__}: {e}"}, 500)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace"); os.environ["HF_HUB_DISABLE_XET"] = "1"
    os.makedirs(TRAB, exist_ok=True); sfx.gerar(SONS)
    print(f"Editor de Futebol rodando em http://localhost:{PORTA}  (feche esta janela para desligar)")
    ThreadingHTTPServer(("127.0.0.1", PORTA), H_).serve_forever()
