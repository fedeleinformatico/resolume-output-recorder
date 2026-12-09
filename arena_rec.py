"""Arena Recorder da riga di comando.

  python arena_rec.py --list
  python arena_rec.py --sender "Screen 1" --fps 50 --codec utvideo --out D:\\rec\\wave.avi

Ctrl+C ferma la registrazione e chiude il file correttamente.
"""

import argparse
import os
import sys
import time

import arena_rec_core as core


def main():
    ap = argparse.ArgumentParser(
        description=f"Registra un sender {core.PROTOCOL} (Advanced Output di Resolume Arena) su file.")
    ap.add_argument("--list", action="store_true", help="elenca i sender attivi ed esce")
    ap.add_argument("--sender", help="nome (o parte del nome) del sender; TEST per il segnale di prova")
    ap.add_argument("--fps", default="50", help="frame rate del file: 25, 50, 59.94... (default 50)")
    ap.add_argument("--codec", default="utvideo", choices=list(core.CODECS),
                    help="codec del master (default utvideo)")
    ap.add_argument("--out", help="file di uscita; se manca, nome con data nella cartella corrente")
    ap.add_argument("--flip", action="store_true", help="capovolge in verticale")
    ap.add_argument("--duration", type=float, help="si ferma da solo dopo N secondi")
    ap.add_argument("--countdown", type=float, default=0,
                    help="conto alla rovescia in secondi prima di iniziare a registrare")
    ap.add_argument("--overwrite", action="store_true", help="sovrascrive il file se esiste")
    args = ap.parse_args()

    senders = core.list_senders(include_test=True)
    if args.list or not args.sender:
        print(f"Sender {core.PROTOCOL} e NDI attivi:")
        real = [s for s in senders if s.kind != "test"]
        for s in real:
            print("  " + s.label)
        if core.backend_error:
            print("  " + core.backend_error)
        elif not real:
            print("  (nessuno: in Arena lo screen deve avere come uscita "
                  f"{core.PROTOCOL} o NDI e Arena deve essere aperto)")
        if not args.list:
            print("\nIndicare --sender. Codec disponibili:")
            for name, c in core.CODECS.items():
                print(f"  {name:11s} {c['ext']}  {c['desc']}")
        return 0 if args.list else 2

    sender = core.match_sender(senders, args.sender)
    if sender is None:
        print(f"Sender '{args.sender}' non trovato o ambiguo. Attivi:", file=sys.stderr)
        for s in senders:
            print("  " + s.label, file=sys.stderr)
        return 2

    out = args.out or core.default_filename(args.codec)
    ext = core.CODECS[args.codec]["ext"]
    if not out.lower().endswith(ext):
        print(f"Il codec {args.codec} vuole un file {ext}: {out}", file=sys.stderr)
        return 2
    if os.path.exists(out) and not args.overwrite:
        print(f"{out} esiste già: cambiare nome o aggiungere --overwrite.", file=sys.stderr)
        return 2

    rec = core.Recorder(sender)
    try:
        rec.start_recording(out, args.fps, args.codec, args.flip, args.countdown)
    except (ValueError, RuntimeError) as e:
        print(e, file=sys.stderr)
        return 2
    rec.start()
    print(f"Sender: {sender.label}. Ctrl+C per fermare.")

    st = rec.stats
    waited = 0
    ticks = 0
    shown = None
    try:
        while rec.is_alive() and not rec.finished.is_set():
            time.sleep(0.1)
            if args.duration and st.recording and st.elapsed >= args.duration:
                break
            if st.recording and st.countdown > 0:
                left = int(st.countdown) + 1
                if left != shown:
                    shown = left
                    print(f"  parte tra {left}...", flush=True)
                    core.beep()
                continue
            if shown:
                shown = None
                print("  VIA", flush=True)
                core.beep(final=True)
            ticks += 1
            if ticks % 10:
                continue
            if st.recording:
                print(f"  {st.elapsed:7.1f} s  scritti {st.written}  in arrivo {st.fps_in:.0f} fps  "
                      f"dup {st.duplicated}  scartati {st.skipped}  persi {st.lost}  "
                      f"coda piena {st.queue_full}  {st.file_mb:.0f} MB", flush=True)
            else:
                waited += 1
                if waited % 5 == 0:
                    print(f"  in attesa del primo frame dal sender... {st.detail}", flush=True)
    except KeyboardInterrupt:
        print("\nStop richiesto, chiudo il file...")
    rec.close()
    rec.join()

    if st.error:
        return 1
    info = core.probe(out)
    if info:
        print("ffprobe: " + info)
    if st.duplicated or st.skipped or st.lost or st.queue_full:
        print("ATTENZIONE: la registrazione non è pulita (vedi contatori sopra).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
