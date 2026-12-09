"""Arena Recorder, interfaccia grafica (Windows e macOS).

Scegli il sender, controlla l'anteprima, premi REC. Stesso motore della
riga di comando (arena_rec_core.py).
"""

import os
import queue
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import arena_rec_core as core

PREVIEW_W, PREVIEW_H = 480, 270


class App:
    def __init__(self, root):
        self.root = root
        root.title(f"Arena Recorder ({core.PROTOCOL} / NDI)")
        root.resizable(False, False)
        self.rec = None
        self.senders = []
        self.logq = queue.Queue()   # i messaggi arrivano dal thread del recorder
        self._photo = None
        self._was_recording = False
        self._shown_error = ""

        pad = dict(padx=8, pady=4)
        f = ttk.Frame(root, padding=10)
        f.grid()

        ttk.Label(f, text="Sorgente").grid(row=0, column=0, sticky="w", **pad)
        self.sender_var = tk.StringVar()
        self.sender_box = ttk.Combobox(f, textvariable=self.sender_var, state="readonly", width=38)
        self.sender_box.grid(row=0, column=1, sticky="we", **pad)
        self.sender_box.bind("<<ComboboxSelected>>", lambda e: self.connect())
        self.refresh_btn = ttk.Button(f, text="Aggiorna", command=self.refresh)
        self.refresh_btn.grid(row=0, column=2, **pad)

        self.canvas = tk.Canvas(f, width=PREVIEW_W, height=PREVIEW_H, bg="#111",
                                highlightthickness=0)
        self.canvas.grid(row=1, column=0, columnspan=3, **pad)
        self.signal_var = tk.StringVar(value="Nessun segnale")
        ttk.Label(f, textvariable=self.signal_var, wraplength=PREVIEW_W).grid(
            row=2, column=0, columnspan=3, sticky="w", **pad)

        opts = ttk.Frame(f)
        opts.grid(row=3, column=0, columnspan=3, sticky="w")
        ttk.Label(opts, text="Frame rate").grid(row=0, column=0, **pad)
        self.fps_var = tk.StringVar(value="50")
        ttk.Combobox(opts, textvariable=self.fps_var, width=6,
                     values=["25", "30", "50", "60"]).grid(row=0, column=1, **pad)
        ttk.Label(opts, text="Codec").grid(row=0, column=2, **pad)
        self.codec_var = tk.StringVar(value="utvideo")
        cb = ttk.Combobox(opts, textvariable=self.codec_var, state="readonly", width=11,
                          values=list(core.CODECS))
        cb.grid(row=0, column=3, **pad)
        cb.bind("<<ComboboxSelected>>", lambda e: self.codec_changed())
        self.flip_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts, text="Capovolgi", variable=self.flip_var,
                        command=self.flip_changed).grid(row=0, column=4, **pad)
        ttk.Label(opts, text="Countdown (s)").grid(row=0, column=5, **pad)
        self.countdown_var = tk.StringVar(value="5")
        ttk.Spinbox(opts, textvariable=self.countdown_var, from_=0, to=30,
                    width=3).grid(row=0, column=6, **pad)
        self._count_shown = None    # ultimo numero del countdown mostrato
        self._go_until = 0.0        # fino a quando lasciare "VIA" a schermo
        self.codec_desc = tk.StringVar()
        ttk.Label(f, textvariable=self.codec_desc, foreground="#666").grid(
            row=4, column=0, columnspan=3, sticky="w", **pad)

        ttk.Label(f, text="File").grid(row=6, column=0, sticky="w", **pad)
        self.out_var = tk.StringVar(
            value=os.path.join(os.path.expanduser("~"), core.default_filename("utvideo")))
        ttk.Entry(f, textvariable=self.out_var, width=40).grid(row=6, column=1, sticky="we", **pad)
        ttk.Button(f, text="Sfoglia…", command=self.browse).grid(row=6, column=2, **pad)

        # Colonna a parte, a destra, di misura fissa: i consigli cambiano
        # e la finestra non deve saltare.
        box = ttk.LabelFrame(f, text="Suggerimenti", padding=6)
        box.grid(row=0, column=3, rowspan=10, sticky="ns", padx=(12, 4), pady=4)
        self.tips = tk.Text(box, height=34, width=34, wrap="word", relief="flat",
                            state="disabled", font=("Helvetica", 12),
                            background=root.cget("background"), highlightthickness=0)
        self.tips.tag_configure("!", foreground="#d9480f")
        self.tips.tag_configure("i", foreground="#666")
        self.tips.grid()
        self._tips_shown = None
        self._tips_fps = 0.0

        btns = ttk.Frame(f)
        btns.grid(row=7, column=0, columnspan=3, pady=6)
        self.rec_btn = ttk.Button(btns, text="●  REC", command=self.start, width=14)
        self.rec_btn.grid(row=0, column=0, padx=8)
        self.stop_btn = ttk.Button(btns, text="■  STOP", command=self.stop, width=14, state="disabled")
        self.stop_btn.grid(row=0, column=1, padx=8)

        self.stats_var = tk.StringVar(value="Pronto")
        ttk.Label(f, textvariable=self.stats_var, font=("Courier", 12)).grid(
            row=8, column=0, columnspan=3, sticky="w", **pad)

        self.logbox = tk.Text(f, height=7, width=66, state="disabled", font=("Courier", 11))
        self.logbox.grid(row=9, column=0, columnspan=3, **pad)

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.codec_changed()
        if not core.find_tool("ffmpeg"):
            self.log("ATTENZIONE: ffmpeg non trovato (PATH o cartella bin/).")
        self.refresh()
        self.poll()

    # ---- log ----
    def log(self, text):
        self.logq.put(text)

    def _flush_log(self):
        lines = []
        while not self.logq.empty():
            lines.append(self.logq.get())
        if lines:
            self.logbox.configure(state="normal")
            self.logbox.insert("end", "\n".join(lines) + "\n")
            self.logbox.see("end")
            self.logbox.configure(state="disabled")

    # ---- sorgente ----
    def refresh(self):
        self.senders = core.list_senders(include_test=True)
        labels = [s.label for s in self.senders]
        self.sender_box["values"] = labels
        if core.backend_error:
            self.log(core.backend_error)
        if self.sender_var.get() not in labels:
            # Si propone il primo sender vero; il segnale di prova solo se scelto.
            real = [s.label for s in self.senders if s.kind != "test"]
            self.sender_var.set(real[0] if real else "")
            self.connect()

    def connect(self):
        if self.rec is not None:
            self.rec.close()
            self.rec = None
        self.canvas.delete("all")
        sender = core.match_sender(self.senders, self.sender_var.get()) if self.sender_var.get() else None
        if sender is None:
            return
        self._shown_error = ""
        self.rec = core.Recorder(sender, log=self.log)
        self.rec.set_preview_flip(self.flip_var.get())
        self.rec.start()

    # ---- opzioni ----
    def codec_changed(self):
        c = core.CODECS[self.codec_var.get()]
        self.codec_desc.set(c["desc"])
        base, _ = os.path.splitext(self.out_var.get()) if hasattr(self, "out_var") else ("", "")
        if base:
            self.out_var.set(base + c["ext"])

    def flip_changed(self):
        if self.rec:
            self.rec.set_preview_flip(self.flip_var.get())

    def browse(self):
        ext = core.CODECS[self.codec_var.get()]["ext"]
        cur = self.out_var.get()
        path = filedialog.asksaveasfilename(
            initialdir=os.path.dirname(cur) or None,
            initialfile=os.path.basename(cur),
            defaultextension=ext, filetypes=[("Video", "*" + ext)])
        if path:
            self.out_var.set(path)

    # ---- registrazione ----
    def start(self):
        if self.rec is None or not self.rec.stats.connected:
            messagebox.showwarning("Arena Recorder", "Nessun segnale dalla sorgente scelta.")
            return
        out = self.out_var.get().strip()
        ext = core.CODECS[self.codec_var.get()]["ext"]
        if not out.lower().endswith(ext):
            out += ext
            self.out_var.set(out)
        if os.path.exists(out) and not messagebox.askyesno(
                "Arena Recorder", f"{os.path.basename(out)} esiste già.\nSovrascriverlo?"):
            return
        try:
            countdown = float(self.countdown_var.get().replace(",", ".") or 0)
            self.rec.start_recording(out, self.fps_var.get(), self.codec_var.get(),
                                     self.flip_var.get(), countdown)
        except (ValueError, RuntimeError) as e:
            messagebox.showerror("Arena Recorder", str(e))
            return
        self.set_busy(True)

    def stop(self):
        if self.rec:
            self.rec.stop_recording()
        self.stop_btn.configure(state="disabled")

    def set_busy(self, busy):
        self.rec_btn.configure(state="disabled" if busy else "normal")
        self.stop_btn.configure(state="normal" if busy else "disabled")
        self.sender_box.configure(state="disabled" if busy else "readonly")
        self.refresh_btn.configure(state="disabled" if busy else "normal")

    # ---- aggiornamento periodico ----
    def _update_tips(self):
        st = self.rec.stats if self.rec is not None else core.Stats()
        # La misura degli fps oscilla di qualche unità: si aggiorna solo se
        # cambia davvero, altrimenti il testo sfarfalla.
        if abs(st.fps_in - self._tips_fps) > 6:
            self._tips_fps = st.fps_in
        tips = core.suggestions(st.width if st.connected else 0, st.height, self._tips_fps,
                                self.fps_var.get(), self.codec_var.get(), self.out_var.get(),
                                st.has_counter,
                                self.rec.sender.kind if self.rec is not None else "")
        if tips == self._tips_shown:
            return
        self._tips_shown = tips
        self.tips.configure(state="normal")
        self.tips.delete("1.0", "end")
        for level, text in tips:
            self.tips.insert("end", ("⚠ " if level == "!" else "• ") + text + "\n\n", level)
        self.tips.configure(state="disabled")

    def _draw_countdown(self, st):
        """Numero grande sopra l'anteprima, beep a ogni secondo e finestra in
        primo piano: durante il conto si sta guardando Arena, non il recorder."""
        now = time.monotonic()
        left = int(st.countdown) + 1 if st.recording and st.countdown > 0 else None
        if left != self._count_shown:
            if left is not None:
                self.root.attributes("-topmost", True)
                core.beep()
            elif self._count_shown is not None:
                self.root.attributes("-topmost", False)
                if st.recording:            # arrivato a zero, non annullato
                    core.beep(final=True)
                    self._go_until = now + 1.0
            self._count_shown = left
        text = str(left) if left is not None else ("VIA" if now < self._go_until else None)
        if text:
            cx, cy = PREVIEW_W // 2, PREVIEW_H // 2
            for dx, dy in ((-3, 0), (3, 0), (0, -3), (0, 3)):   # bordo scuro: si legge su ogni immagine
                self.canvas.create_text(cx + dx, cy + dy, text=text, fill="#000",
                                        font=("Helvetica", 130, "bold"))
            self.canvas.create_text(cx, cy, text=text, font=("Helvetica", 130, "bold"),
                                    fill="#ff3b30" if left is not None else "#34c759")

    def poll(self):
        self._flush_log()
        self._update_tips()
        rec = self.rec
        if rec is not None:
            st = rec.stats
            if st.connected:
                self.signal_var.set(f"{st.width}x{st.height}   in arrivo {st.fps_in:.0f} fps")
                ppm = rec.preview_ppm(PREVIEW_W)
                if ppm:
                    data, w, h = ppm
                    self._photo = tk.PhotoImage(data=data, format="PPM")
                    self.canvas.delete("all")
                    self.canvas.create_image(PREVIEW_W // 2, PREVIEW_H // 2, image=self._photo)
            else:
                self.signal_var.set("In attesa del segnale… " + st.detail)
            self._draw_countdown(st)
            if st.recording and st.countdown > 0:
                self._was_recording = True
                self.stats_var.set(f"Parte tra {int(st.countdown) + 1}…  al via lancia la composition")
            elif st.recording:
                self._was_recording = True
                mm, ss = divmod(int(st.elapsed), 60)
                self.stats_var.set(
                    f"REC {mm:02d}:{ss:02d}  frame {st.written}  dup {st.duplicated}  "
                    f"scart {st.skipped}  persi {st.lost}  {st.file_mb:.0f} MB")
            elif self._was_recording:
                self._was_recording = False
                self.set_busy(False)
                if st.written == 0 and not st.error:
                    # fermata durante il countdown: niente file, il nome resta buono
                    self.stats_var.set("Annullata prima del via")
                else:
                    clean = not (st.duplicated or st.skipped or st.lost or st.queue_full)
                    self.stats_var.set("Finito: registrazione pulita" if clean and not st.error
                                       else "Finito: controllare i contatori nel log")
                    info = core.probe(st.out_path) if not st.error else None
                    if info:
                        self.log("ffprobe: " + info)
                    # nome nuovo per la prossima, così non si sovrascrive quella appena fatta
                    self.out_var.set(os.path.join(os.path.dirname(st.out_path),
                                                  core.default_filename(self.codec_var.get())))
            if st.error and st.error != self._shown_error:
                self._shown_error = st.error
                self.set_busy(False)
                self.stats_var.set("Errore")
                messagebox.showerror("Arena Recorder", st.error)
        # più fitto durante il countdown, così il numero cambia puntuale
        self.root.after(50 if self._count_shown is not None else 200, self.poll)

    def on_close(self):
        rec = self.rec
        if rec is not None and rec.stats.recording:
            if not messagebox.askyesno("Arena Recorder", "Registrazione in corso: fermarla e uscire?"):
                return
        if rec is not None:
            rec.close()
            rec.join(timeout=130)   # lascia a FFmpeg il tempo di chiudere il file
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
