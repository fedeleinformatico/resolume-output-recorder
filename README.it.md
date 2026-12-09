# Arena Recorder

🇬🇧 [English README](README.md)

Registra su file lo **screen dell'Advanced Output** di Resolume Arena 7.16,
già mappato e deformato (slice, mask, output transformation), cosa che il
Record interno della 7.16 non fa. Arena non viene modificato né aggiornato.

- Windows: riceve via **Spout** · macOS: riceve via **Syphon** · su entrambi anche via **NDI**
- GUI (`arena_rec_gui.py`) e riga di comando (`arena_rec.py`), stesso motore
- Master senza perdita, poi un solo transcode per i player (`transcode_wave.py`)

![Arena Recorder che riceve l'uscita di Arena via NDI](docs/screenshot.png)

## Stato delle prove

| Cosa | Stato |
|---|---|
| Motore, pipe FFmpeg, CFR, tutti i codec, GUI | provati su Mac con il segnale TEST |
| UtVideo identico bit per bit al segnale | verificato (differenza 0) |
| Ricezione Syphon da Arena 7.16 (Mac) | provata: 1920x1080, immagine dritta, colori corretti |
| Exe Windows (creati sul Dell): riga di comando, codec e transcode | provati con il segnale TEST |
| GUI dell'exe Windows a schermo | **da provare** |
| Ricezione Spout da Arena (Windows) | provata |
| Ricezione NDI da Arena (Windows) | provata; 50 fps puliti anche con un sender di prova su Mac e Windows |

## Installazione

**Windows** (Python 3.11 o successivo da python.org):
1. doppio clic su `install_win.bat`
2. FFmpeg: `winget install Gyan.FFmpeg`, oppure copiare `ffmpeg.exe` e
   `ffprobe.exe` nella cartella `bin\` accanto agli script.

**Windows senza Python (exe)**: su un PC con Python lanciare `build_win.bat`.
Crea `dist\ArenaRecorder\` con `ArenaRecorder.exe` (GUI), `arena_rec.exe` e
`transcode_wave.exe`: la cartella si copia così com'è sul PC dello show.
`ffmpeg.exe` e `ffprobe.exe` vanno in `dist\ArenaRecorder\bin\` oppure nel PATH.

**macOS** (12 o successivo): doppio clic su `install_mac.command`; FFmpeg con
`brew install ffmpeg`.

## Setup in Resolume

1. **Frame rate**: impostare Arena allo stesso frame rate del file (25 o 50).
   Se Arena va più veloce il recorder scarta i frame in più (contatore
   "scartati") e il movimento può risultare meno fluido. Nella prova su Mac
   Arena mandava circa 110 fps: il valore si legge in "in arrivo".
2. Output → Advanced: **duplicare** lo screen della Wave, così il mapping
   resta identico.
3. Sul duplicato scegliere come uscita **Spout** (Windows) o **Syphon** (Mac),
   stessa risoluzione dello screen originale.
4. Il sender compare come "Screen 1" (o il nome dato allo screen)
   dell'applicazione Arena.

### Spout/Syphon o NDI?

| | Spout / Syphon | NDI |
|---|---|---|
| Qualità | identica al segnale | compressa (SpeedHQ, 4:2:2, 8 bit): nella prova differenza massima 3 livelli su 255, bordi netti |
| Dipende dalla scheda video | sì: Arena e recorder sulla stessa GPU | no |
| Carico su Arena | minimo | maggiore (comprime ogni frame) |
| Master senza perdita | sì | no: usare `prores` o `h264` |

Per NDI: in Advanced Output scegliere **NDI** come uscita dello screen
duplicato. Nell'elenco del recorder compare come "NDI - NOMEPC (nome screen)".
La libreria NDI è inclusa (pacchetto `cyndilib`, gratuita ma non open source):
non serve installare NDI Tools.

## Uso

**GUI**: `ArenaRecorder.bat` / `ArenaRecorder.command`. Scegliere la
sorgente, controllare nell'anteprima che ci sia il mapping (e che non sia
capovolta: in caso spuntare *Capovolgi*), scegliere frame rate, codec e file,
poi REC e STOP.

**Riga di comando** (Windows: `.venv\Scripts\python`, Mac: `.venv/bin/python`):

```
python arena_rec.py --list
python arena_rec.py --sender "Screen 1" --fps 50 --codec utvideo --out D:\rec\wave.avi
python arena_rec.py --sender TEST --fps 50 --codec prores --duration 60 --out prova.mov
```

**Countdown**: nella GUI il campo *Countdown (s)* (default 5) fa partire la
registrazione dopo un conto alla rovescia, con numero grande sull'anteprima,
finestra in primo piano e un beep a ogni secondo (più acuto al via): serve a
lanciare a mano la composition in Arena nel momento in cui parte il file.
FFmpeg viene avviato durante il conto, quindi allo zero la registrazione parte
subito. STOP durante il conto annulla senza scrivere file. Da riga di comando:
`--countdown 5`.

`Ctrl+C` ferma e chiude il file. Opzioni: `--flip`, `--duration N`,
`--overwrite` (senza, un file esistente non viene toccato).

### Codec

| Nome | File | Note |
|---|---|---|
| `utvideo` (default) | .avi | RGB identico bit per bit: il vero master senza perdita. File grandi. |
| `lossless` | .mkv | x264 qp 0 4:4:4. Più piccolo, ma la conversione RGB→YUV arrotonda di 1-2 livelli. |
| `prores` | .mov | ProRes 422 HQ. Quasi trasparente, leggero da montare. |
| `prores4444` | .mov | ProRes 4444, senza alfa. |
| `h264` | .mp4 | H.264 High, qualità alta ma **con perdita**: non è un master. File già leggibile dai player Wave (fino a 1080p60 / 4K30), senza transcode. Larghezza e altezza devono essere pari. |

L'audio non viene registrato.

La GUI spiega a cosa serve ogni codec e i suggerimenti cambiano di conseguenza:

<p>
  <img src="docs/codec-prores.png" alt="ProRes 422 HQ" width="49%">
  <img src="docs/codec-h264.png" alt="H.264" width="49%">
</p>

### Contatori

- **dup**: frame ripetuti perché Arena non ne ha mandato uno nuovo in tempo
- **scartati**: Arena va più veloce del file (frame rate diversi)
- **persi**: frame saltati prima di arrivare al recorder (solo Spout; Syphon
  non ha un contatore, quindi su Mac resta a 0)
- **coda piena**: FFmpeg o il disco non tengono il passo

Una registrazione pulita ha tutti e quattro a zero.

## Transcode per i player

```
python transcode_wave.py master.avi wave.mp4
python transcode_wave.py master.avi wave.mp4 --hw nvenc      (GPU NVIDIA)
python transcode_wave.py master.avi wave.mp4 --dry-run       (mostra solo il comando)
```

Formato dei player **Waves System ID-AL VP320 / VP330** (dal datasheet):

- contenitori video: `.mp4`, `.mkv`, `.mov`
- H.264 High@L5.1 fino a 1080p60 e 4K a 30 fps → preset `wave_player.json` (default)
- H.265 Main10@L5.1 (e VP9) fino a 4K a 60 fps → `--preset wave_player_hevc.json`,
  obbligatorio se lo screen supera 1080p60 o 4K30
- uscita HDMI 1080p a 24/50/60 Hz, 4K a 24/25/30/50/60 Hz
- ProRes e UtVideo **non** sono tra i codec supportati: il master va sempre convertito
- bitrate massimo **non indicato**: i preset usano qualità costante (crf 16);
  se il player scatta, mettere un `bitrate` nel preset (es. `"40M"`) e riprovare
- EVP380: stessi codec secondo fonti non ufficiali, **da verificare** sul suo datasheet

Per la riproduzione sincronizzata di più player il manuale VP330 (cap. 9)
usa il tag `[SYNCHRO]` nel nome del file.

## Problemi

- **Sender non trovato**: Arena aperto? Lo screen duplicato ha davvero uscita
  Spout/Syphon? Premere *Aggiorna* o rilanciare `--list`. Su Windows Arena e
  il recorder devono girare sulla stessa GPU.
- **Risoluzione sbagliata**: il file prende la risoluzione del sender, cioè
  quella dello screen duplicato in Advanced Output: correggerla lì. Se cambia
  durante la registrazione, il recorder si ferma con errore.
- **Disco lento** ("coda piena" o "dup" che salgono): registrare su SSD NVMe,
  non sul disco di sistema pieno né su USB lenta. All'avvio viene stampata la
  stima di MB/s e i minuti disponibili. In alternativa usare `prores`.
- **"in arrivo" diverso dal frame rate scelto**: sistemare il frame rate di
  Arena (vedi Setup, punto 1).
- **Immagine capovolta**: opzione *Capovolgi* / `--flip`. Su Mac il recorder
  raddrizza già da solo la texture Syphon; su Windows è da verificare alla prima prova.

## Domande aperte

- Quale modello esatto (VP320, VP330, EVP380) e bitrate che regge senza scatti.
- Risoluzione e fps dello screen in Arena.
- GPU del PC dello show (per `--hw nvenc`).
