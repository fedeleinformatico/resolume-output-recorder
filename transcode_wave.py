"""Dal master al file per i player della Wave.

  python transcode_wave.py master.avi uscita.mp4
  python transcode_wave.py master.avi uscita.mp4 --preset wave_player.json --hw nvenc

I parametri del player stanno in wave_player.json: finché il formato dei
player non è confermato, quelli presenti sono solo segnaposto.
È l'unico passaggio con perdita di tutta la catena.
"""

import argparse
import json
import os
import subprocess
import sys

import arena_rec_core as core

# encoder hardware equivalenti, quando il player accetta H.264/HEVC
HW = {
    "nvenc": {"libx264": "h264_nvenc", "libx265": "hevc_nvenc"},
    "videotoolbox": {"libx264": "h264_videotoolbox", "libx265": "hevc_videotoolbox"},
}


def main():
    ap = argparse.ArgumentParser(description="Transcode dal master al formato dei player Wave.")
    ap.add_argument("master")
    ap.add_argument("uscita")
    ap.add_argument("--preset", default=os.path.join(core.HERE, "wave_player.json"))
    ap.add_argument("--hw", choices=["none", "nvenc", "videotoolbox"], default="none",
                    help="encoder hardware (solo H.264/HEVC)")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="stampa il comando senza eseguirlo")
    args = ap.parse_args()

    ffmpeg = core.find_tool("ffmpeg")
    if not ffmpeg:
        print("ffmpeg non trovato (PATH o cartella bin/).", file=sys.stderr)
        return 2
    with open(args.preset, encoding="utf-8") as f:
        p = json.load(f)
    if os.path.exists(args.uscita) and not args.overwrite and not args.dry_run:
        print(f"{args.uscita} esiste già: cambiare nome o aggiungere --overwrite.", file=sys.stderr)
        return 2

    vcodec = p.get("vcodec", "libx264")
    hw = args.hw != "none"
    if hw:
        if vcodec not in HW[args.hw]:
            print(f"--hw {args.hw} vale solo per libx264/libx265, non per {vcodec}.", file=sys.stderr)
            return 2
        vcodec = HW[args.hw][vcodec]

    # I valori null nel preset significano "come il master".
    vf = []
    if p.get("width") and p.get("height"):
        vf.append(f"scale={p['width']}:{p['height']}:flags=lanczos")
    if p.get("fps"):
        vf.append(f"fps={p['fps']}")
    # il master UtVideo è RGB: la matrice va detta, altrimenti parte la BT.601
    vf.append("scale=out_color_matrix=bt709:out_range=tv")
    vf.append(f"format={p.get('pix_fmt', 'yuv420p')}")

    cmd = [ffmpeg, "-hide_banner", "-y", "-i", args.master, "-an",
           "-vf", ",".join(vf), "-c:v", vcodec]
    if p.get("profile"):
        cmd += ["-profile:v", str(p["profile"])]
    if p.get("bitrate"):
        cmd += ["-b:v", str(p["bitrate"]), "-maxrate", str(p["bitrate"]),
                "-bufsize", str(p.get("bufsize") or p["bitrate"])]
    elif p.get("crf") is not None and not hw:
        cmd += ["-crf", str(p["crf"])]
    if p.get("gop"):
        cmd += ["-g", str(p["gop"])]
    cmd += ["-colorspace", "bt709", "-color_primaries", "bt709",
            "-color_trc", "bt709", "-color_range", "tv"]
    cmd += [str(x) for x in p.get("extra_args", [])]
    cmd.append(args.uscita)

    print(" ".join(f'"{c}"' if " " in c else c for c in cmd))
    if args.dry_run:
        return 0
    rc = subprocess.run(cmd).returncode
    if rc == 0:
        info = core.probe(args.uscita)
        if info:
            print("ffprobe: " + info)
    return rc


if __name__ == "__main__":
    sys.exit(main())
