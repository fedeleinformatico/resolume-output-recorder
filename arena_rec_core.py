"""Motore comune di Arena Recorder: texture condivisa (Spout su Windows,
Syphon su macOS) -> pipe FFmpeg -> file master a frame rate costante.

Lo usano sia la riga di comando (arena_rec.py) sia la GUI (arena_rec_gui.py).
"""

import datetime
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass
from fractions import Fraction

import numpy as np

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
PROTOCOL = "Spout" if IS_WIN else "Syphon"
# Nell'exe creato con PyInstaller __file__ punta dentro il pacchetto: bin/ e i
# preset stanno invece accanto all'eseguibile, dove l'utente può metterci mano.
HERE = os.path.dirname(os.path.abspath(
    sys.executable if getattr(sys, "frozen", False) else __file__))
TEST_LABEL = "TEST (barra in movimento, 1280x720)"


# --------------------------------------------------------------------------
# Codec del master
# --------------------------------------------------------------------------
# bpp = bit per pixel per frame, solo per la stima di MB/s all'avvio.
# I lossless dipendono dal contenuto: il valore è una media prudente.
CODECS = {
    "lossless": {
        "ext": ".mkv",
        "desc": "x264 qp0 4:4:4 (file piccoli; RGB->YUV arrotonda di 1 livello)",
        "args": ["-c:v", "libx264", "-qp", "0", "-preset", "ultrafast"],
        "pix_fmt": "yuv444p", "yuv": True, "bpp": 8.0,
    },
    "utvideo": {
        "ext": ".avi",
        "desc": "UtVideo RGB (identico bit per bit al segnale, file grandi)",
        "args": ["-c:v", "utvideo"],
        "pix_fmt": "gbrp", "yuv": False, "bpp": 12.0,
    },
    "prores": {
        "ext": ".mov",
        "desc": "ProRes 422 HQ",
        "args": ["-c:v", "prores_ks", "-profile:v", "3", "-vendor", "apl0"],
        "pix_fmt": "yuv422p10le", "yuv": True, "bpp": 3.6,
    },
    "prores4444": {
        "ext": ".mov",
        "desc": "ProRes 4444 (senza alfa)",
        "args": ["-c:v", "prores_ks", "-profile:v", "4", "-vendor", "apl0"],
        "pix_fmt": "yuv444p10le", "yuv": True, "bpp": 5.4,
    },
    # Non è un master: è già compresso con perdita, nel formato che i player
    # ID-AL leggono direttamente. veryfast perché deve codificare in tempo reale.
    "h264": {
        "ext": ".mp4",
        "desc": "H.264 High 4:2:0 (con perdita; pronto per i player Wave fino a 1080p60 / 4K30)",
        "args": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                 "-profile:v", "high", "-level", "5.1", "-movflags", "+faststart"],
        "pix_fmt": "yuv420p", "yuv": True, "bpp": 0.6,
    },
}


def beep(final=False):
    """Segnale acustico del countdown: breve a ogni secondo, più acuto e
    lungo al via. Non deve mai bloccare né far fallire la registrazione."""
    try:
        if IS_WIN:
            import winsound
            args = (1760, 450) if final else (880, 120)
            threading.Thread(target=winsound.Beep, args=args, daemon=True).start()
        elif IS_MAC:
            sound = "/System/Library/Sounds/%s.aiff" % ("Glass" if final else "Tink")
            subprocess.Popen(["afplay", sound], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    except Exception:
        pass


def find_tool(name):
    """Cerca ffmpeg/ffprobe: prima nella cartella bin/ accanto agli script
    (così sul PC dello show non serve toccare il PATH), poi nel PATH."""
    exe = name + (".exe" if IS_WIN else "")
    local = os.path.join(HERE, "bin", exe)
    if os.path.isfile(local):
        return local
    return shutil.which(name)


def parse_fps(text):
    """Accetta 25, 50, 59.94, 60000/1001. Restituisce (stringa per ffmpeg, float)."""
    text = str(text).strip().replace(",", ".")
    value = float(Fraction(text))
    if not 1 <= value <= 240:
        raise ValueError(f"fps fuori intervallo: {text}")
    return text, value


def estimate_mb_per_s(width, height, fps, codec):
    raw = width * height * 4 * fps / 1e6
    out = width * height * fps * CODECS[codec]["bpp"] / 8 / 1e6
    return raw, out


def default_filename(codec):
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"Arena_{stamp}{CODECS[codec]['ext']}"


def build_ffmpeg_cmd(ffmpeg, width, height, in_pix_fmt, fps_text, codec, out_path, flip):
    c = CODECS[codec]
    vf = []
    if flip:
        vf.append("vflip")
    if c["yuv"]:
        # Senza indicazione swscale converte con la matrice BT.601: su materiale
        # HD i colori risulterebbero leggermente spostati nei player.
        vf.append("scale=out_color_matrix=bt709:out_range=tv")
    # format= scarta anche il canale alfa: quello che arriva da Arena non è
    # un alfa significativo e certi player mostrerebbero il video trasparente.
    vf.append(f"format={c['pix_fmt']}")
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "warning", "-y",
        "-f", "rawvideo", "-pix_fmt", in_pix_fmt,
        "-s", f"{width}x{height}", "-r", fps_text, "-i", "-",
        "-an", "-vf", ",".join(vf),
    ]
    cmd += c["args"]
    if c["yuv"]:
        cmd += ["-colorspace", "bt709", "-color_primaries", "bt709",
                "-color_trc", "bt709", "-color_range", "tv"]
    cmd += ["-r", fps_text, out_path]
    return cmd


# Uscite HDMI dei player ID-AL VP320/VP330 (datasheet) più le VESA comuni:
# fuori da queste il player riscala e il mapping non arriva pixel per pixel.
PLAYER_OUTPUTS = {(3840, 2160), (1920, 1080), (1280, 720), (720, 576), (720, 480),
                  (2560, 1600), (2560, 1440), (1920, 1200), (1680, 1050),
                  (1600, 1200), (1366, 768), (1280, 1024), (1280, 800), (1024, 768)}


def h264_ok_for_player(width, height, fps):
    """Il datasheet dà H.264 fino a 1080p60 e 4K30: si confronta il carico
    di decodifica (macroblocchi al secondo) con il maggiore dei due."""
    mbs = -(-width // 16) * -(-height // 16)
    return mbs <= 32400 and mbs * fps <= 32400 * 30 * 1.01


def suggestions(width, height, fps_in, fps_text, codec, out_path, has_counter=True,
                kind=""):
    """Consigli per la GUI, dal segnale ricevuto e dalle scelte fatte.
    Ogni voce è (livello, testo), livello "!" = da sistemare, "i" = nota."""
    tips = []
    try:
        fps = parse_fps(fps_text)[1]
    except (ValueError, ZeroDivisionError):
        return [("!", "Frame rate non valido: usare ad esempio 25 o 50.")]
    if not width:
        return [("i", "Scegliere la sorgente: in Arena lo screen duplicato deve "
                      f"avere uscita {PROTOCOL} oppure NDI.")]
    # arrotondato a 5: la misura oscilla e il testo non deve cambiare di continuo
    near = int(round(fps_in / 5.0) * 5)
    if fps_in > fps * 1.15:
        tips.append(("!", f"Arena manda circa {near} fps ma il file è a {fps_text}: i frame in più "
                          f"vengono scartati e il movimento può scattare. Limitare Arena a {fps_text} fps."))
    elif 0 < fps_in < fps * 0.85:
        tips.append(("!", f"Arena manda solo circa {near} fps: a {fps_text} il file avrà frame "
                          "duplicati. Abbassare il frame rate del file o alleggerire Arena."))
    if kind == "ndi":
        tips.append(("i", "NDI è un segnale già compresso (4:2:2, 8 bit): va bene per i file dei "
                          "player, ma non è un master identico. Per quello serve "
                          f"{PROTOCOL}."))
        if codec in ("utvideo", "lossless", "prores4444"):
            tips.append(("i", "Con NDI un codec senza perdita non recupera qualità: "
                              "bastano prores o h264."))
    if not has_counter:
        tips.append(("i", "Questo sender Spout non ha il contatore di frame: i frame nuovi si "
                          "riconoscono dal contenuto. 'dup' sale anche quando l'immagine è ferma "
                          "(è normale) e 'persi' non è disponibile."))
    c = CODECS[codec]
    if codec in ("h264", "prores") and (width % 2 or height % 2):
        tips.append(("!", f"{width}x{height} ha un lato dispari: {codec} vuole misure pari. "
                          "Usare utvideo o correggere lo screen."))
    h264_ok = h264_ok_for_player(width, height, fps)
    if codec == "h264":
        if h264_ok:
            tips.append(("i", "H.264: file già leggibile dai player Wave, ma con perdita. "
                              "Per un master usare utvideo o prores."))
        else:
            tips.append(("!", f"{width}x{height} a {fps_text} fps supera l'H.264 dei player Wave "
                              "(1080p60 / 4K30): registrare un master prores e convertire con "
                              "transcode_wave.py --preset wave_player_hevc.json."))
    else:
        preset = "wave_player.json" if h264_ok else "wave_player_hevc.json (H.265)"
        tips.append(("i", f"Master: per i player Wave convertire poi con transcode_wave.py, preset {preset}."))
    if codec == "utvideo" and width * height * fps > 3840 * 2160 * 30:
        tips.append(("!", "UtVideo a questa risoluzione e frame rate è al limite: "
                          "se salgono 'dup' o 'coda piena' passare a prores."))
    if (width, height) not in PLAYER_OUTPUTS:
        tips.append(("i", f"{width}x{height} non è un'uscita standard del player: verificare in che "
                          "risoluzione esce, altrimenti riscala il mapping."))
    try:
        folder = os.path.dirname(os.path.abspath(out_path)) or "."
        while not os.path.isdir(folder):
            folder = os.path.dirname(folder)
        free = shutil.disk_usage(folder).free
        _, est = estimate_mb_per_s(width, height, fps, codec)
        minutes = free / 1e6 / est / 60
        level = "!" if minutes < 10 else "i"
        extra = " Scegliere un disco esterno veloce." if minutes < 10 else ""
        tips.append((level, f"Disco: {free / 1e9:.0f} GB liberi, circa {minutes:.0f} minuti "
                            f"a ~{est:.0f} MB/s (stima).{extra}"))
    except OSError:
        pass
    return tips


# --------------------------------------------------------------------------
# Sorgenti
# --------------------------------------------------------------------------
@dataclass
class Sender:
    label: str            # nome mostrato all'utente
    kind: str             # "spout" | "syphon" | "test"
    handle: object = None  # nome Spout o descrizione Syphon


class SourceLost(Exception):
    pass


class SpoutSource:
    """Ricevitore Spout (Windows). Va creato e usato nello stesso thread:
    il contesto OpenGL di Spout è legato al thread."""

    def __init__(self, name):
        self.name = name
        self.pix_fmt = "bgra"
        self.lost = 0
        self.period = 1 / 50
        self._buf = None
        self._last_count = None
        self._got_new = False
        self._prev = None
        self.has_counter = True
        self.diag = ""

    def open(self):
        import SpoutGL
        self._bgra = SpoutGL.enums.GL_BGRA_EXT
        self._rx = SpoutGL.SpoutReceiver()
        self._gl = "ok"
        try:
            # receiveImage legge la texture via OpenGL: da script non c'è
            # una finestra, quindi il contesto lo facciamo creare a Spout.
            if self._rx.createOpenGL() is False:
                self._gl = "non creato"
        except Exception as e:
            self._gl = f"errore ({e})"
        # Spout passa solo tra programmi sulla stessa scheda video: su un PC
        # con due schede è la prima cosa da guardare se non arriva segnale.
        try:
            import ctypes
            gl = ctypes.windll.opengl32
            gl.glGetString.restype = ctypes.c_char_p
            self.gpu = (gl.glGetString(0x1F01) or b"sconosciuta").decode(errors="replace")
        except Exception:
            self.gpu = "sconosciuta"
        self._rx.setReceiverName(self.name)
        self._use_count = True      # ci si fida del contatore di frame Spout
        self._t_ok = None           # da quando arrivano letture valide
        self.diag = "ricevitore aperto"

    def poll(self):
        rx = self._rx
        self._got_new = False
        ok = rx.receiveImage(self._buf, self._bgra, False, 0)
        if rx.isUpdated():
            # Sender appena agganciato o risoluzione cambiata: nuovo buffer,
            # il frame arriva alla prossima chiamata.
            w, h = rx.getSenderWidth(), rx.getSenderHeight()
            self._buf = np.zeros((h, w, 4), np.uint8) if w and h else None
            self._last_count = None
            self._t_ok = None
            self.diag = f"agganciato a {w}x{h} su {self.gpu}, in attesa del primo frame"
            return None
        if not ok or self._buf is None:
            self.diag = (f"nessuna lettura dal sender (OpenGL: {self._gl}, "
                         f"collegato: {'sì' if rx.isConnected() else 'no'}, "
                         f"scheda video del recorder: {self.gpu})")
            return None
        now = time.perf_counter()
        if self._t_ok is None:
            self._t_ok = now
        if self._use_count and rx.isFrameCountEnabled():
            if not rx.isFrameNew():
                # I sender con Spout vecchio (prima della 2.007) non hanno il
                # contatore: isFrameNew resterebbe falso per sempre. Se in
                # mezzo secondo di letture valide non segnala mai un frame
                # nuovo, si passa al campionamento a orologio.
                if self._last_count is None and now - self._t_ok > 0.5:
                    self._use_count = False
                return None
            count = rx.getSenderFrame()
            if self._last_count is not None and count > self._last_count + 1:
                self.lost += count - self._last_count - 1
            self._last_count = count
            self.has_counter = True
        else:
            # Senza contatore Spout ogni lettura sembra nuova. Si riconosce
            # un frame nuovo dal contenuto: se l'immagine (una riga su due)
            # è identica alla precedente, è lo stesso frame riletto.
            self.has_counter = False
            self.diag = "sender senza contatore di frame: frame nuovi riconosciuti dal contenuto"
            sub = self._buf[::2]
            if self._prev is not None and self._prev.shape == sub.shape \
                    and np.array_equal(sub, self._prev):
                return None
            self._prev = sub.copy()
        self._got_new = True
        return self._buf.copy()

    def wait(self):
        # Ogni receiveImage copia l'intera texture dalla GPU: dopo un frame
        # nuovo si aspetta buona parte del periodo invece di rileggere a vuoto.
        time.sleep(self.period * 0.6 if self._got_new else 0.001)

    def close(self):
        try:
            self._rx.releaseReceiver()
            self._rx.closeOpenGL()
        except Exception:
            pass


class SyphonSource:
    """Client Syphon (macOS, Metal). Syphon non espone un contatore di frame:
    i frame persi a monte non si possono contare, solo i duplicati."""

    # Verificato con Arena 7.16 su macOS: la texture Syphon arriva con la
    # prima riga in basso, quindi va capovolta per avere l'immagine dritta.
    bottom_up = True

    def __init__(self, description):
        self._desc = description
        self.pix_fmt = "bgra"
        self.lost = 0
        self.period = 1 / 50

    def open(self):
        import syphon
        from syphon.utils.raw import copy_mtl_texture_to_bytes
        self._copy = copy_mtl_texture_to_bytes
        self._client = syphon.SyphonMetalClient(self._desc)

    def poll(self):
        c = self._client
        if not c.is_valid:
            raise SourceLost("il server Syphon si è chiuso")
        if not c.has_new_frame:
            return None
        tex = c.new_frame_image
        if tex is None:
            return None
        w, h = tex.width(), tex.height()
        # 70 = MTLPixelFormatRGBA8Unorm, 80 = BGRA8Unorm
        self.pix_fmt = "rgba" if tex.pixelFormat() == 70 else "bgra"
        return np.frombuffer(self._copy(tex), np.uint8).reshape(h, w, 4)

    def wait(self):
        time.sleep(0.001)

    def close(self):
        try:
            self._client.stop()
        except Exception:
            pass


class NdiSource:
    """Ricevitore NDI (Windows e macOS). Il segnale NDI è sempre compresso
    (SpeedHQ, 4:2:2): non è identico al segnale come Spout/Syphon, ma non
    dipende dalla scheda video ed è il ripiego quando Spout non si collega."""

    def __init__(self, source):
        self._src = source
        self.pix_fmt = "bgra"
        self.lost = 0
        self.period = 1 / 50
        self._last_ts = None
        self._got_new = False
        self.diag = ""

    def open(self):
        from cyndilib import Receiver, VideoFrameSync
        from cyndilib.wrapper.ndi_recv import RecvBandwidth, RecvColorFormat
        self._rx = Receiver(color_format=RecvColorFormat.BGRX_BGRA,
                            bandwidth=RecvBandwidth.highest)
        # FrameSync e non receive(): con receive() la libreria consegna a
        # Python circa un frame su due (misurato: 24 fps da un sender a 50).
        self._vf = VideoFrameSync()
        self._rx.frame_sync.set_video_frame(self._vf)
        self._rx.set_source(self._src)
        self.diag = "collegamento a NDI in corso"

    def poll(self):
        self._got_new = False
        vf = self._vf
        self._rx.frame_sync.capture_video()
        if vf.get_data_size() <= 0:
            self.diag = ("nessun frame NDI (collegato: "
                         f"{'sì' if self._rx.is_connected() else 'no'})")
            return None
        # FrameSync ripete l'ultimo frame finché non ne arriva uno nuovo:
        # il frame nuovo si riconosce dal timestamp del sender.
        ts = vf.get_timestamp_posix()
        if ts == self._last_ts:
            return None
        if self._last_ts is not None:
            rate = float(vf.get_frame_rate() or 0)
            gap = ts - self._last_ts
            if rate and gap > 1.5 / rate:
                self.lost += int(round(gap * rate)) - 1
        self._last_ts = ts
        w, h = vf.get_resolution()
        stride = vf.get_line_stride() or w * 4
        frame = np.array(vf.get_array(), dtype=np.uint8, copy=True)
        frame = frame.reshape(-1)[: h * stride].reshape(h, stride // 4, 4)[:, :w]
        self._got_new = True
        return np.ascontiguousarray(frame)

    def wait(self):
        # ogni capture_video copia il frame intero: dopo uno nuovo si aspetta
        # buona parte del periodo invece di rileggere a vuoto
        time.sleep(self.period * 0.6 if self._got_new else 0.002)

    def close(self):
        try:
            self._rx.disconnect()
        except Exception:
            pass


class TestSource:
    """Segnale finto per provare catena e disco senza Arena."""

    def __init__(self, fps=50.0, width=1280, height=720):
        self.pix_fmt = "bgra"
        self.lost = 0
        self.period = 1 / fps
        self._fps = fps
        self._w, self._h = width, height

    def open(self):
        x = np.linspace(0, 255, self._w, dtype=np.uint8)
        base = np.zeros((self._h, self._w, 4), np.uint8)
        base[..., 0] = x                       # B
        base[..., 1] = x[::-1]                 # G
        base[: self._h // 2, :, 2] = 200       # R nella metà alta: mostra il verso
        base[..., 3] = 255
        self._base = base
        self._t0 = time.perf_counter()
        self._n = 0

    def poll(self):
        due = int((time.perf_counter() - self._t0) * self._fps)
        if due < self._n:
            return None
        if due - self._n > 2:
            # Come un sender vero: se nessuno legge, i frame vecchi non si
            # accumulano per poi arrivare tutti insieme.
            self._n = due
        frame = self._base.copy()
        x = (self._n * 8) % (self._w - 16)
        frame[:, x:x + 16, :3] = 255
        self._n += 1
        return frame

    def wait(self):
        time.sleep(0.001)

    def close(self):
        pass


def list_senders(include_test=False):
    """Elenco dei sender attivi. Su macOS va chiamata dal thread principale:
    gli annunci Syphon arrivano sul suo run loop."""
    global backend_error
    out = []
    errors = []
    try:
        out = _list_real_senders()
    except ImportError:
        # Libreria non installata: restano usabili NDI e il segnale di prova.
        lib = "SpoutGL" if IS_WIN else "syphon-python"
        errors.append(f"Libreria {lib} non installata: lanciare lo script di installazione.")
    try:
        out += _list_ndi_senders()
    except ImportError:
        errors.append("Libreria cyndilib non installata: NDI non disponibile.")
    except Exception as e:
        errors.append(f"NDI non disponibile: {e}")
    backend_error = " ".join(errors)
    if include_test:
        out.append(Sender(TEST_LABEL, "test"))
    return out


backend_error = ""
_ndi_finder = None      # resta aperto: le sorgenti di rete compaiono col tempo


def _list_ndi_senders():
    global _ndi_finder
    from cyndilib import Finder
    first = _ndi_finder is None
    if first:
        _ndi_finder = Finder()
        _ndi_finder.open()
    # La prima ricerca aspetta un po' di più: le sorgenti locali arrivano
    # subito, quelle in rete possono metterci un secondo o due.
    deadline = time.monotonic() + (1.5 if first else 0.4)
    while time.monotonic() < deadline:
        _ndi_finder.wait_for_sources(0.2)
    return [Sender("NDI - " + src.name, "ndi", src) for src in _ndi_finder]


def _list_real_senders():
    out = []
    if IS_WIN:
        import SpoutGL
        with SpoutGL.SpoutReceiver() as rx:
            try:
                names = list(rx.getSenderList())
            except Exception:
                active = rx.getActiveSender()
                names = [active] if active else []
        out = [Sender(n, "spout", n) for n in names]
    elif IS_MAC:
        import syphon
        directory = syphon.SyphonServerDirectory()
        directory.run_loop_interval = 0.05
        servers = []
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            servers = directory.servers
            if servers:
                # un altro giro: i server si annunciano uno alla volta
                servers = directory.servers
                break
        for s in servers:
            label = f"{s.app_name} - {s.name}" if s.name else s.app_name
            out.append(Sender(label, "syphon", s))
    return out


def match_sender(senders, text):
    """Nome esatto, altrimenti l'unico che lo contiene (senza maiuscole)."""
    for s in senders:
        if s.label == text:
            return s
    hits = [s for s in senders if text.lower() in s.label.lower()]
    return hits[0] if len(hits) == 1 else None


def make_source(sender, fps_hint=50.0):
    if sender.kind == "spout":
        return SpoutSource(sender.handle)
    if sender.kind == "syphon":
        return SyphonSource(sender.handle)
    if sender.kind == "ndi":
        return NdiSource(sender.handle)
    return TestSource(fps=fps_hint)


# --------------------------------------------------------------------------
# Registratore
# --------------------------------------------------------------------------
@dataclass
class Stats:
    connected: bool = False
    recording: bool = False
    width: int = 0
    height: int = 0
    fps_in: float = 0.0      # fps misurati in arrivo dal sender
    written: int = 0         # frame scritti nel file
    duplicated: int = 0      # ripetuti perché il sender non ha aggiornato
    skipped: int = 0         # scartati perché il sender va più veloce del file
    lost: int = 0            # saltati a monte (contatore Spout)
    queue_full: int = 0      # volte in cui FFmpeg/disco non tenevano il passo
    elapsed: float = 0.0
    file_mb: float = 0.0
    out_path: str = ""
    error: str = ""
    detail: str = ""         # cosa sta facendo il ricevitore (diagnostica)
    has_counter: bool = True  # il sender Spout fornisce il contatore di frame
    countdown: float = 0.0   # secondi che mancano al primo frame registrato


class Recorder(threading.Thread):
    """Un thread per sender: riceve i frame (anteprima) e, quando richiesto,
    li scrive a frame rate costante sulla pipe di FFmpeg."""

    def __init__(self, sender, log=print):
        super().__init__(daemon=True)
        self.sender = sender
        self.log = log
        self.stats = Stats()
        self.finished = threading.Event()   # registrazione chiusa (bene o male)
        self._quit = False
        self._req = None        # parametri della registrazione richiesta
        self._stop_req = False
        self._last = None       # ultimo frame ricevuto
        self._rec = None        # stato della registrazione in corso
        self._arrivals = deque(maxlen=400)

    # ---- comandi (da qualsiasi thread) ----
    def start_recording(self, out_path, fps, codec, flip=False, countdown=0.0):
        """countdown: secondi di attesa prima del primo frame scritto. FFmpeg
        viene avviato subito, così allo zero è già pronto e la registrazione
        parte davvero in quell'istante (a freddo ci mette anche 0,3 s)."""
        fps_text, fps_val = parse_fps(fps)
        if codec not in CODECS:
            raise ValueError(f"codec sconosciuto: {codec}")
        if not find_tool("ffmpeg"):
            raise RuntimeError("ffmpeg non trovato (PATH o cartella bin/)")
        self.finished.clear()
        self.stats.error = ""
        self._stop_req = False
        self._req = dict(out=out_path, fps_text=fps_text, fps=fps_val,
                         codec=codec, flip=flip,
                         start_at=time.perf_counter() + max(0.0, float(countdown)))
        self.stats.countdown = max(0.0, float(countdown))

    def stop_recording(self):
        self._req = None
        self._stop_req = True

    def close(self):
        self.stop_recording()
        self._quit = True

    def preview_ppm(self, max_width=480):
        """Miniatura PPM dell'ultimo frame, da mostrare nella GUI."""
        frame = self._last
        if frame is None:
            return None
        h, w = frame.shape[:2]
        step = max(1, -(-w // max_width))
        small = frame[::step, ::step]
        rgb = small[..., :3] if self._pix_fmt == "rgba" else small[..., 2::-1]
        if self._flip_preview != self._bottom_up:
            rgb = rgb[::-1]
        sh, sw = rgb.shape[:2]
        return b"P6 %d %d 255\n" % (sw, sh) + np.ascontiguousarray(rgb).tobytes(), sw, sh

    _pix_fmt = "bgra"
    _flip_preview = False
    _bottom_up = False      # la sorgente consegna l'immagine capovolta

    def set_preview_flip(self, flip):
        self._flip_preview = bool(flip)

    # ---- thread ----
    def run(self):
        st = self.stats
        src = make_source(self.sender)
        self._bottom_up = getattr(src, "bottom_up", False)
        try:
            src.open()
            while not self._quit:
                frame = src.poll()
                now = time.perf_counter()
                st.detail = getattr(src, "diag", "")
                st.has_counter = getattr(src, "has_counter", True)
                if frame is not None:
                    self._last = frame
                    self._pix_fmt = src.pix_fmt
                    st.connected = True
                    st.height, st.width = frame.shape[:2]
                    self._arrivals.append(now)
                self._update_fps_in(now)

                if self._rec is None and self._req and self._last is not None:
                    req, self._req = self._req, None
                    src.period = 1 / req["fps"]
                    src.lost = 0
                    self._begin(req, src.pix_fmt, now)
                    # Avviare FFmpeg può richiedere decimi di secondo (a freddo,
                    # su Windows, anche 0,3 s): il frame letto prima è ormai
                    # vecchio. Si riparte dal prossimo, altrimenti quel tempo
                    # finirebbe nel file come frame duplicati in testa.
                    frame = None
                if self._rec is not None:
                    self._tick(frame, now, src)
                    if self._stop_req or st.error:
                        self._end()
                elif self._stop_req:
                    self._stop_req = False
                    self.finished.set()
                src.wait()
        except SourceLost as e:
            st.error = f"Sorgente persa: {e}"
        except Exception as e:  # il thread non deve morire in silenzio
            st.error = f"{type(e).__name__}: {e}"
        finally:
            if self._rec is not None:
                self._end()
            src.close()
            st.connected = False
            if st.error:
                self.log("ERRORE: " + st.error)
            self.finished.set()

    def _update_fps_in(self, now):
        a = self._arrivals
        while a and now - a[0] > 1.0:
            a.popleft()
        self.stats.fps_in = float(len(a))

    def _begin(self, req, pix_fmt, now):
        st = self.stats
        h, w = self._last.shape[:2]
        os.makedirs(os.path.dirname(os.path.abspath(req["out"])), exist_ok=True)
        cmd = build_ffmpeg_cmd(find_tool("ffmpeg"), w, h, pix_fmt,
                               req["fps_text"], req["codec"], req["out"],
                               req["flip"] != self._bottom_up)
        # stderr su file: una pipe non letta si riempie e blocca FFmpeg.
        errlog = tempfile.NamedTemporaryFile(
            prefix="arena_rec_ffmpeg_", suffix=".log", delete=False)
        # Gruppo di processi separato: Ctrl+C deve arrivare solo a noi, che
        # chiudiamo la pipe con ordine; se arrivasse anche a FFmpeg, questo
        # uscirebbe prima di aver ricevuto gli ultimi frame in coda.
        extra = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if IS_WIN
                 else {"start_new_session": True})
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=errlog,
                                stderr=errlog, **extra)
        frame_bytes = w * h * 4
        # Coda fino a ~1 GB: assorbe i singhiozzi del disco senza far saltare frame.
        q = queue.Queue(maxsize=max(4, min(500, int(1e9 // frame_bytes))))
        rec = dict(req=req, proc=proc, q=q, errlog=errlog, size=(w, h),
                   pix_fmt=pix_fmt, t0=None, writer_error=None, full=False)
        rec["writer"] = threading.Thread(target=self._writer, args=(rec,), daemon=True)
        rec["writer"].start()
        self._rec = rec
        st.written = st.duplicated = st.skipped = st.lost = st.queue_full = 0
        st.elapsed = st.file_mb = 0.0
        st.out_path = req["out"]
        st.recording = True
        raw, est = estimate_mb_per_s(w, h, req["fps"], req["codec"])
        self.log(f"REC {w}x{h} a {req['fps_text']} fps, codec {req['codec']} -> {req['out']}")
        self.log(f"Stima: {est:.0f} MB/s su disco (pipe non compressa {raw:.0f} MB/s)")
        try:
            free = shutil.disk_usage(os.path.dirname(os.path.abspath(req["out"]))).free
            self.log(f"Spazio libero: {free / 1e9:.0f} GB, circa {free / 1e6 / est / 60:.0f} minuti")
        except OSError:
            pass

    def _writer(self, rec):
        proc, q = rec["proc"], rec["q"]
        try:
            while True:
                frame = q.get()
                if frame is None:
                    break
                proc.stdin.write(memoryview(frame))
        except (BrokenPipeError, OSError) as e:
            rec["writer_error"] = str(e)
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass

    def _put(self, rec, frame):
        q = rec["q"]
        while True:
            try:
                q.put(frame, timeout=0.05)
                rec["full"] = False
                return True
            except queue.Full:
                if not rec["full"]:
                    rec["full"] = True
                    self.stats.queue_full += 1
                if rec["writer_error"] or rec["proc"].poll() is not None or self._quit:
                    return False

    def _tick(self, frame, now, src):
        st, rec = self.stats, self._rec
        req = rec["req"]
        if rec["proc"].poll() is not None or rec["writer_error"]:
            st.error = "FFmpeg si è fermato: " + self._ffmpeg_tail(rec)
            return
        if frame is not None and (frame.shape[1], frame.shape[0]) != rec["size"] \
                or src.pix_fmt != rec["pix_fmt"]:
            st.error = (f"Risoluzione cambiata durante la registrazione "
                        f"({rec['size'][0]}x{rec['size'][1]} -> {st.width}x{st.height})")
            return
        if rec["t0"] is None:
            st.countdown = max(0.0, req["start_at"] - now)
            if frame is None or st.countdown > 0:
                return          # si parte dal primo frame nuovo, non da uno vecchio
            # Mezzo frame di anticipo: il primo frame può essere arrivato in
            # un punto qualsiasi del periodo del sender, e così resta almeno
            # mezzo periodo di margine prima di scartare o duplicare.
            rec["t0"] = now - 0.5 / req["fps"]
            # I frame saltati durante il countdown e l'avvio di FFmpeg non
            # riguardano il file: il conteggio riparte da qui.
            src.lost = 0
        expected = (now - rec["t0"]) * req["fps"]
        # Il file segue l'orologio con un frame di tolleranza per parte: a
        # frequenze uguali ogni frame del sender finisce nel file una volta
        # sola, senza i doppi/salti periodici di un campionamento a orologio.
        if frame is not None:
            if st.written <= expected + 1:
                if self._put(rec, frame):
                    st.written += 1
            else:
                st.skipped += 1
        while st.written < expected - 1 and not self._quit:
            if not self._put(rec, self._last):
                break
            st.written += 1
            st.duplicated += 1
        st.lost = src.lost
        st.elapsed = now - rec["t0"]
        # La dimensione serve solo per il display: due letture al secondo
        # bastano, inutile interrogare il disco a ogni giro del ciclo.
        if now - rec.get("t_size", 0) > 0.5:
            rec["t_size"] = now
            try:
                st.file_mb = os.path.getsize(req["out"]) / 1e6
            except OSError:
                pass

    def _ffmpeg_tail(self, rec):
        try:
            with open(rec["errlog"].name, "r", errors="replace") as f:
                lines = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
            return " | ".join(lines[-4:]) or "nessun messaggio"
        except OSError:
            return "log non leggibile"

    def _end(self):
        st, rec = self.stats, self._rec
        self._rec = None
        self._stop_req = False
        proc = rec["proc"]
        # Il segnale di fine va in coda dietro ai frame ancora da scrivere:
        # si aspetta che ci sia posto, a meno che FFmpeg non sia già morto.
        while True:
            try:
                rec["q"].put(None, timeout=0.1)
                break
            except queue.Full:
                if rec["writer_error"] or proc.poll() is not None:
                    break
        rec["writer"].join(timeout=120)
        try:
            proc.wait(timeout=120)
        except subprocess.TimeoutExpired:
            proc.kill()
            st.error = st.error or "FFmpeg non ha chiuso il file in tempo"
        cancelled = st.written == 0 and not st.error
        if proc.returncode not in (0, None) and not st.error and not cancelled:
            st.error = "FFmpeg ha chiuso con errore: " + self._ffmpeg_tail(rec)
        rec["errlog"].close()
        if not st.error:
            try:
                os.unlink(rec["errlog"].name)
            except OSError:
                pass
        try:
            st.file_mb = os.path.getsize(rec["req"]["out"]) / 1e6
        except OSError:
            pass
        st.recording = False
        st.countdown = 0.0
        if cancelled:
            # Fermata prima del via: il file senza frame non serve a nessuno.
            try:
                os.unlink(rec["req"]["out"])
            except OSError:
                pass
            self.log("Annullata prima del via: nessun file scritto.")
            self.finished.set()
            return
        self.log(f"STOP: {st.written} frame ({st.written / rec['req']['fps']:.1f} s), "
                 f"duplicati {st.duplicated}, scartati {st.skipped}, persi {st.lost}, "
                 f"{st.file_mb:.0f} MB")
        self.finished.set()


def probe(path):
    """Risoluzione, fps e durata del file scritto, letti con ffprobe."""
    ffprobe = find_tool("ffprobe")
    if not ffprobe:
        return None
    r = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=codec_name,pix_fmt,width,height,r_frame_rate,avg_frame_rate:format=duration",
         "-of", "default=noprint_wrappers=1", path],
        capture_output=True, text=True)
    return " ".join(r.stdout.split()) if r.returncode == 0 else None
