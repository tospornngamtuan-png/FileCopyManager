
import os
import json
import time
import queue
import shutil
import hashlib
import threading
import tkinter as tk
import sys
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from datetime import datetime, timedelta

try:
    from PIL import Image, ImageTk, ImageOps, ImageDraw
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

APP_NAME = "File Copy Manager V2"
CONFIG_FILE = Path.home() / ".file_copy_manager_v2.json"


def resource_path(name):
    """Locate bundled resources both in Python and PyInstaller EXE."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


class CopyEngine:
    def __init__(self, source, destination, mode="skip", verify_hash=False,
                 on_scan=None, on_progress=None, on_log=None, on_done=None):
        self.source = Path(source)
        self.destination = Path(destination)
        self.mode = mode
        self.verify_hash = verify_hash
        self.on_scan = on_scan or (lambda *a: None)
        self.on_progress = on_progress or (lambda *a: None)
        self.on_log = on_log or (lambda *a: None)
        self.on_done = on_done or (lambda *a: None)
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.pause_event.set()

    def stop(self):
        self.stop_event.set()

    def pause(self):
        self.pause_event.clear()

    def resume(self):
        self.pause_event.set()

    @staticmethod
    def human_size(n):
        units = ["B", "KB", "MB", "GB", "TB"]
        x = float(max(0, n))
        for u in units:
            if x < 1024 or u == units[-1]:
                return f"{x:.1f} {u}" if u != "B" else f"{int(x)} B"
            x /= 1024

    @staticmethod
    def sha256(path, chunk=1024 * 1024):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while True:
                b = f.read(chunk)
                if not b:
                    break
                h.update(b)
        return h.hexdigest()

    def validate(self):
        if not self.source.exists() or not self.source.is_dir():
            raise RuntimeError("ไม่พบโฟลเดอร์ต้นทาง")
        self.destination.mkdir(parents=True, exist_ok=True)
        s = self.source.resolve()
        d = self.destination.resolve()
        if s == d:
            raise RuntimeError("ต้นทางและปลายทางเป็นโฟลเดอร์เดียวกัน")
        try:
            d.relative_to(s)
            raise RuntimeError("ปลายทางอยู่ภายในต้นทาง ซึ่งอาจทำให้เกิดการ Copy วนซ้ำ")
        except ValueError:
            pass

        free = shutil.disk_usage(d).free
        return free

    def scan(self):
        free = self.validate()
        files, total_size = [], 0
        total = existing = new_files = different = 0

        for p in self.source.rglob("*"):
            if self.stop_event.is_set():
                break
            if not p.is_file():
                continue

            rel = p.relative_to(self.source)
            dst = self.destination / rel
            size = p.stat().st_size
            total += 1
            total_size += size
            action = "copy"

            if dst.exists() and dst.is_file():
                same = False
                try:
                    if dst.stat().st_size == size:
                        if self.verify_hash:
                            same = self.sha256(p) == self.sha256(dst)
                        else:
                            # Fast mode: same size + destination mtime >= source mtime
                            same = int(dst.stat().st_mtime) >= int(p.stat().st_mtime)
                except Exception:
                    same = False

                if same and self.mode == "skip":
                    action = "skip"
                    existing += 1
                else:
                    action = "overwrite"
                    different += 1
            else:
                new_files += 1

            files.append((p, dst, action, size))
            self.on_scan(total, existing, new_files, different, total_size)

        copy_items = [x for x in files if x[2] in ("copy", "overwrite")]
        needed = sum(x[3] for x in copy_items)
        return files, {
            "total": total,
            "existing": existing,
            "new": new_files,
            "different": different,
            "size": total_size,
            "needed": needed,
            "free": free,
            "enough_space": free >= needed,
        }

    def run_copy(self, items):
        to_copy = [x for x in items if x[2] in ("copy", "overwrite")]
        total_bytes = sum(x[3] for x in to_copy)
        copied_bytes = copied = skipped = failed = 0
        started = time.time()

        for index, (src, dst, action, size) in enumerate(to_copy, 1):
            if self.stop_event.is_set():
                self.on_log("⏹ หยุดการ Copy")
                break
            self.pause_event.wait()
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                self.on_log(f"📋 {src.relative_to(self.source)}")
                shutil.copy2(src, dst)
                copied += 1
                copied_bytes += size

                elapsed = max(time.time() - started, 0.001)
                speed = copied_bytes / elapsed
                percent = copied_bytes / total_bytes * 100 if total_bytes else 100
                remain = (total_bytes - copied_bytes) / speed if speed else 0

                self.on_progress(percent, index, len(to_copy), copied_bytes,
                                 total_bytes, speed, remain, copied, skipped,
                                 failed, src.relative_to(self.source))
                self.on_log(f"✅ {src.relative_to(self.source)}")
            except Exception as e:
                failed += 1
                self.on_log(f"❌ {src.relative_to(self.source)} | {e}")

        status = "success" if failed == 0 and not self.stop_event.is_set() else "failed"
        self.on_done(status, copied, skipped, failed)


class App:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_NAME + " • Smart Backup")
        self.root.geometry("1180x850")
        self.root.minsize(980, 720)

        self.source_var = tk.StringVar()
        self.dest_var = tk.StringVar()
        self.mode_var = tk.StringVar(value="skip")
        self.verify_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value="พร้อมใช้งาน")
        self.dest_status_var = tk.StringVar(value="ยังไม่ได้ตรวจสอบ")
        self.scan_status = tk.StringVar(value="ยังไม่ได้ตรวจสอบ")
        self.summary_var = tk.StringVar(value="ยังไม่มีผลตรวจ")
        self.space_var = tk.StringVar(value="พื้นที่ปลายทาง: -")
        self.progress_var = tk.DoubleVar()
        self.current_file_var = tk.StringVar(value="-")
        self.speed_var = tk.StringVar(value="-")
        self.remain_var = tk.StringVar(value="-")

        # Scheduler
        self.scheduler_enabled = tk.BooleanVar(value=False)
        self.schedule_time = tk.StringVar(value="18:00")
        self.schedule_mode = tk.StringVar(value="daily")
        self.next_run_var = tk.StringVar(value="ยังไม่ได้ตั้งเวลา")

        self.profile_var = tk.StringVar()
        self.profiles = {}

        self.engine = None
        self.scan_items = []
        self.scan_stats = {}
        self.q = queue.Queue()
        self.scheduler_stop = threading.Event()
        self.logo_image = None

        self.load_config()
        self.build_ui()
        self.root.after(150, self.process_queue)
        threading.Thread(target=self.scheduler_loop, daemon=True).start()
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    # ---------- Config / Profile ----------
    def load_config(self):
        try:
            if CONFIG_FILE.exists():
                d = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                self.profiles = d.get("profiles", {})
                self.source_var.set(d.get("source", ""))
                self.dest_var.set(d.get("destination", ""))
                self.mode_var.set(d.get("mode", "skip"))
                self.verify_var.set(d.get("verify_hash", False))
                self.scheduler_enabled.set(d.get("scheduler_enabled", False))
                self.schedule_time.set(d.get("schedule_time", "18:00"))
                self.schedule_mode.set(d.get("schedule_mode", "daily"))
        except Exception:
            self.profiles = {}

    def save_config(self):
        d = {
            "profiles": self.profiles,
            "source": self.source_var.get(),
            "destination": self.dest_var.get(),
            "mode": self.mode_var.get(),
            "verify_hash": self.verify_var.get(),
            "scheduler_enabled": self.scheduler_enabled.get(),
            "schedule_time": self.schedule_time.get(),
            "schedule_mode": self.schedule_mode.get(),
        }
        CONFIG_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")

    def save_profile(self):
        name = self.profile_var.get().strip()
        if not name:
            messagebox.showwarning("Profile", "กรุณาใส่ชื่อ Profile")
            return
        self.profiles[name] = {
            "source": self.source_var.get(),
            "destination": self.dest_var.get(),
            "mode": self.mode_var.get(),
            "verify_hash": self.verify_var.get(),
            "schedule_time": self.schedule_time.get(),
            "schedule_mode": self.schedule_mode.get(),
        }
        self.save_config()
        self.refresh_profiles()
        messagebox.showinfo("Profile", f"บันทึก Profile '{name}' แล้ว")

    def load_profile(self, event=None):
        name = self.profile_var.get()
        d = self.profiles.get(name)
        if not d:
            return
        self.source_var.set(d.get("source", ""))
        self.dest_var.set(d.get("destination", ""))
        self.mode_var.set(d.get("mode", "skip"))
        self.verify_var.set(d.get("verify_hash", False))
        self.schedule_time.set(d.get("schedule_time", "18:00"))
        self.schedule_mode.set(d.get("schedule_mode", "daily"))
        self.save_config()
        self.log(f"📂 โหลด Profile: {name}")

    def delete_profile(self):
        name = self.profile_var.get()
        if name in self.profiles and messagebox.askyesno("ลบ Profile", f"ลบ '{name}' หรือไม่?"):
            del self.profiles[name]
            self.profile_var.set("")
            self.save_config()
            self.refresh_profiles()

    def refresh_profiles(self):
        self.profile_combo["values"] = sorted(self.profiles.keys())

    # ---------- UI ----------
    def build_ui(self):
        style = ttk.Style()
        try: style.theme_use("vista")
        except Exception: pass

        outer = ttk.Frame(self.root, padding=12)
        outer.pack(fill="both", expand=True)

        # ---------- Header / Logo ----------
        header = tk.Frame(outer, bg="#1f4e78", height=92)
        header.pack(fill="x", pady=(0, 10))
        header.pack_propagate(False)

        logo_box = tk.Frame(header, bg="#1f4e78", width=82, height=82)
        logo_box.pack(side="left", padx=(10, 8), pady=5)
        logo_box.pack_propagate(False)

        if PIL_AVAILABLE and resource_path("bg.jpeg").exists():
            try:
                img = Image.open(resource_path("bg.jpeg")).convert("RGB")
                img = ImageOps.fit(img, (72, 72), method=Image.Resampling.LANCZOS, centering=(0.5, 0.42))
                mask = Image.new("L", (72, 72), 0)
                ImageDraw.Draw(mask).rounded_rectangle((0, 0, 71, 71), radius=14, fill=255)
                img.putalpha(mask)
                self.logo_image = ImageTk.PhotoImage(img)
                tk.Label(logo_box, image=self.logo_image, bg="#1f4e78", bd=0).pack(expand=True)
            except Exception:
                tk.Label(logo_box, text="FCM", fg="white", bg="#1f4e78",
                         font=("Segoe UI", 18, "bold")).pack(expand=True)
        else:
            tk.Label(logo_box, text="FCM", fg="white", bg="#1f4e78",
                     font=("Segoe UI", 18, "bold")).pack(expand=True)

        title_box = tk.Frame(header, bg="#1f4e78")
        title_box.pack(side="left", fill="both", expand=True, pady=10)
        tk.Label(title_box, text="FILE COPY MANAGER V2", fg="white", bg="#1f4e78",
                 font=("Segoe UI", 20, "bold"), anchor="w").pack(anchor="w")
        tk.Label(title_box, text="Smart File Copy • Preview • Scheduler • Profile • ตรวจพื้นที่ปลายทาง",
                 fg="#dbeafe", bg="#1f4e78", font=("Segoe UI", 10), anchor="w").pack(anchor="w", pady=(2, 0))
        tk.Label(title_box, text="Copy เฉพาะไฟล์ที่จำเป็น • รองรับโฟลเดอร์และ Network Drive",
                 fg="#bfdbfe", bg="#1f4e78", font=("Segoe UI", 9), anchor="w").pack(anchor="w", pady=(2, 0))

        # Accent line
        tk.Frame(outer, bg="#3b82f6", height=3).pack(fill="x", pady=(0, 8))

        # Profile
        pf = ttk.LabelFrame(outer, text="Profile", padding=8)
        pf.pack(fill="x", pady=(0, 8))
        ttk.Label(pf, text="ชื่อ:").pack(side="left")
        self.profile_combo = ttk.Combobox(pf, textvariable=self.profile_var, width=28, state="normal")
        self.profile_combo.pack(side="left", padx=7)
        self.profile_combo.bind("<<ComboboxSelected>>", self.load_profile)
        ttk.Button(pf, text="💾 บันทึก", command=self.save_profile).pack(side="left")
        ttk.Button(pf, text="🗑 ลบ", command=self.delete_profile).pack(side="left", padx=5)

        paths = ttk.LabelFrame(outer, text="1. ต้นทาง / ปลายทาง", padding=10)
        paths.pack(fill="x")
        ttk.Label(paths, text="📁 ต้นทาง").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(paths, textvariable=self.source_var).grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Button(paths, text="เลือก...", command=self.choose_source).grid(row=0, column=2)

        ttk.Label(paths, text="💻 ปลายทาง").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(paths, textvariable=self.dest_var).grid(row=1, column=1, sticky="ew", padx=8)
        ttk.Button(paths, text="เลือก...", command=self.choose_destination).grid(row=1, column=2)
        paths.columnconfigure(1, weight=1)

        options = ttk.LabelFrame(outer, text="2. วิธีจัดการไฟล์ซ้ำ", padding=10)
        options.pack(fill="x", pady=8)
        ttk.Radiobutton(options, text="⏭ ข้ามไฟล์ที่เหมือนกัน", variable=self.mode_var, value="skip").pack(side="left")
        ttk.Radiobutton(options, text="🔄 วางทับไฟล์ที่มีอยู่", variable=self.mode_var, value="overwrite").pack(side="left", padx=18)
        ttk.Checkbutton(options, text="🔐 ตรวจ SHA-256", variable=self.verify_var).pack(side="left")

        action = ttk.Frame(outer)
        action.pack(fill="x", pady=2)
        ttk.Button(action, text="🔍 ตรวจสอบ + Preview", command=self.start_scan).pack(side="left")
        ttk.Button(action, text="▶ เริ่ม Copy", command=self.start_copy).pack(side="left", padx=7)
        ttk.Button(action, text="⏸ พัก", command=self.pause).pack(side="left")
        ttk.Button(action, text="▶ ต่อ", command=self.resume).pack(side="left", padx=4)
        ttk.Button(action, text="⏹ หยุด", command=self.stop).pack(side="left")

        status = ttk.LabelFrame(outer, text="3. สถานะและพื้นที่ปลายทาง", padding=9)
        status.pack(fill="x", pady=8)
        ttk.Label(status, text="ปลายทาง:").grid(row=0, column=0, sticky="w")
        ttk.Label(status, textvariable=self.dest_status_var).grid(row=0, column=1, sticky="w", padx=8)
        ttk.Label(status, text="ระบบ:").grid(row=0, column=2, sticky="w", padx=(25, 0))
        ttk.Label(status, textvariable=self.status_var).grid(row=0, column=3, sticky="w", padx=8)
        ttk.Label(status, textvariable=self.space_var).grid(row=1, column=0, columnspan=4, sticky="w", pady=(6, 0))
        ttk.Label(status, textvariable=self.scan_status).grid(row=2, column=0, columnspan=4, sticky="w", pady=(4, 0))
        ttk.Label(status, textvariable=self.summary_var).grid(row=3, column=0, columnspan=4, sticky="w", pady=(4, 0))

        # Preview
        preview = ttk.LabelFrame(outer, text="4. รายการไฟล์ที่จะ Copy", padding=7)
        preview.pack(fill="both", expand=True, pady=8)
        columns = ("action", "path", "size")
        self.tree = ttk.Treeview(preview, columns=columns, show="headings", height=10)
        self.tree.heading("action", text="สถานะ")
        self.tree.heading("path", text="ไฟล์")
        self.tree.heading("size", text="ขนาด")
        self.tree.column("action", width=120, anchor="center")
        self.tree.column("path", width=700)
        self.tree.column("size", width=120, anchor="e")
        self.tree.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(preview, orient="vertical", command=self.tree.yview)
        sb.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=sb.set)

        # Progress
        prog = ttk.LabelFrame(outer, text="5. ความคืบหน้า", padding=8)
        prog.pack(fill="x", pady=2)
        ttk.Progressbar(prog, variable=self.progress_var, maximum=100).pack(fill="x")
        ttk.Label(prog, textvariable=self.current_file_var).pack(anchor="w", pady=(5, 0))
        inf = ttk.Frame(prog); inf.pack(fill="x")
        ttk.Label(inf, text="ความเร็ว:").pack(side="left")
        ttk.Label(inf, textvariable=self.speed_var).pack(side="left", padx=(4, 25))
        ttk.Label(inf, text="เหลือ:").pack(side="left")
        ttk.Label(inf, textvariable=self.remain_var).pack(side="left", padx=4)

        # Scheduler
        sched = ttk.LabelFrame(outer, text="6. Copy อัตโนมัติ (Scheduler)", padding=8)
        sched.pack(fill="x", pady=8)
        ttk.Checkbutton(sched, text="เปิดใช้งาน", variable=self.scheduler_enabled,
                        command=self.scheduler_changed).pack(side="left")
        ttk.Label(sched, text="เวลา:").pack(side="left", padx=(20, 4))
        ttk.Entry(sched, textvariable=self.schedule_time, width=8).pack(side="left")
        ttk.Label(sched, text="รูปแบบ:").pack(side="left", padx=(15, 4))
        ttk.Combobox(sched, textvariable=self.schedule_mode,
                     values=["daily", "hourly", "30min"], state="readonly", width=10).pack(side="left")
        ttk.Label(sched, textvariable=self.next_run_var).pack(side="left", padx=20)

        logf = ttk.LabelFrame(outer, text="7. Log", padding=6)
        logf.pack(fill="both", expand=True)
        self.log_text = tk.Text(logf, height=7, state="disabled", font=("Consolas", 9))
        self.log_text.pack(side="left", fill="both", expand=True)
        scr = ttk.Scrollbar(logf, command=self.log_text.yview)
        scr.pack(side="right", fill="y")
        self.log_text.configure(yscrollcommand=scr.set)

        footer = tk.Frame(outer, bg="#f3f4f6", height=24)
        footer.pack(fill="x", pady=(8, 0))
        footer.pack_propagate(False)
        tk.Label(footer, text="File Copy Manager V2  •  Network Backup Utility",
                 bg="#f3f4f6", fg="#64748b", font=("Segoe UI", 8)).pack(side="left", padx=8)
        tk.Label(footer, text="พร้อมใช้งาน",
                 bg="#f3f4f6", fg="#64748b", font=("Segoe UI", 8)).pack(side="right", padx=8)

        self.refresh_profiles()

    # ---------- Scan / Copy ----------
    def choose_source(self):
        p = filedialog.askdirectory(title="เลือกโฟลเดอร์ต้นทาง")
        if p: self.source_var.set(p); self.save_config()

    def choose_destination(self):
        p = filedialog.askdirectory(title="เลือกโฟลเดอร์ปลายทาง")
        if p: self.dest_var.set(p); self.save_config()

    def log(self, msg):
        self.q.put(("log", f"[{datetime.now():%H:%M:%S}] {msg}"))

    def start_scan(self, silent=False):
        if not self.source_var.get() or not self.dest_var.get():
            if not silent: messagebox.showwarning("ข้อมูลไม่ครบ", "กรุณาเลือกต้นทางและปลายทาง")
            return False
        self.save_config()
        self.status_var.set("กำลังตรวจสอบ...")
        self.dest_status_var.set("🟡 กำลังตรวจสอบ")
        self.scan_status.set("กำลังอ่านไฟล์และสร้าง Preview...")
        self.scan_items = []
        threading.Thread(target=self.scan_worker, args=(silent,), daemon=True).start()
        return True

    def scan_worker(self, silent):
        try:
            self.engine = CopyEngine(
                self.source_var.get(), self.dest_var.get(), self.mode_var.get(),
                self.verify_var.get(),
                on_scan=lambda *a: self.q.put(("scan", a)),
                on_log=self.log
            )
            self.scan_items, self.scan_stats = self.engine.scan()
            self.q.put(("scan_done", silent))
        except Exception as e:
            self.q.put(("error", str(e)))

    def start_copy(self):
        if not self.scan_items:
            messagebox.showinfo("ยังไม่ได้ตรวจสอบ", "กรุณากด “ตรวจสอบ + Preview” ก่อน")
            return
        s = self.scan_stats
        if not s.get("enough_space", False):
            messagebox.showerror("พื้นที่ไม่พอ",
                f"ต้องใช้ประมาณ {CopyEngine.human_size(s['needed'])}\n"
                f"พื้นที่ว่าง {CopyEngine.human_size(s['free'])}")
            return
        if not messagebox.askyesno("ยืนยัน Copy",
                f"จะ Copy {sum(1 for x in self.scan_items if x[2] in ('copy','overwrite')):,} ไฟล์\n"
                f"ใช้พื้นที่ประมาณ {CopyEngine.human_size(s['needed'])}\n\nดำเนินการต่อหรือไม่?"):
            return
        self.run_copy()

    def run_copy(self):
        self.status_var.set("กำลัง Copy...")
        self.progress_var.set(0)
        self.engine.stop_event.clear()
        self.engine.pause_event.set()
        threading.Thread(target=lambda: self.engine.run_copy(self.scan_items), daemon=True).start()

    def pause(self):
        if self.engine: self.engine.pause(); self.status_var.set("⏸ พักการ Copy")

    def resume(self):
        if self.engine: self.engine.resume(); self.status_var.set("กำลัง Copy...")

    def stop(self):
        if self.engine: self.engine.stop(); self.status_var.set("กำลังหยุด...")

    # ---------- Scheduler ----------
    def scheduler_changed(self):
        self.save_config()
        if self.scheduler_enabled.get():
            self.next_run_var.set("🟢 Scheduler เปิดอยู่")
            self.log("⏰ เปิด Scheduler")
        else:
            self.next_run_var.set("🔴 Scheduler ปิดอยู่")
            self.log("⏰ ปิด Scheduler")

    def scheduler_loop(self):
        last_key = None
        while not self.scheduler_stop.is_set():
            try:
                if self.scheduler_enabled.get():
                    now = datetime.now()
                    mode = self.schedule_mode.get()
                    target = self.schedule_time.get().strip()

                    should_run = False
                    key = None

                    if mode == "daily":
                        try:
                            hh, mm = map(int, target.split(":"))
                            should_run = now.hour == hh and now.minute == mm
                            key = f"d-{now:%Y%m%d}-{hh:02d}:{mm:02d}"
                        except Exception:
                            pass
                    elif mode == "hourly":
                        should_run = now.minute == 0
                        key = f"h-{now:%Y%m%d%H}"
                    elif mode == "30min":
                        should_run = now.minute in (0, 30)
                        key = f"m-{now:%Y%m%d%H%M}"

                    if should_run and key != last_key:
                        last_key = key
                        self.q.put(("scheduled_run", None))

                    self.q.put(("next_tick", None))
                time.sleep(20)
            except Exception:
                time.sleep(20)

    def scheduled_run(self):
        if self.engine and self.status_var.get() == "กำลัง Copy...":
            self.log("⏰ ข้าม Scheduler รอบนี้ เพราะกำลัง Copy อยู่")
            return
        self.log("⏰ ถึงเวลาตาม Scheduler → ตรวจสอบไฟล์")
        self.start_scan(silent=True)

    # ---------- Queue/UI ----------
    def process_queue(self):
        try:
            while True:
                kind, data = self.q.get_nowait()
                if kind == "log":
                    self.log_text.configure(state="normal")
                    self.log_text.insert("end", data + "\n")
                    self.log_text.see("end")
                    self.log_text.configure(state="disabled")

                elif kind == "scan":
                    total, existing, new, different, size = data
                    self.scan_status.set(f"กำลังตรวจสอบ... {total:,} ไฟล์")
                    self.summary_var.set(
                        f"ทั้งหมด {total:,} | เหมือนแล้ว {existing:,} | ใหม่ {new:,} | แตกต่าง {different:,}"
                    )

                elif kind == "scan_done":
                    silent = data
                    s = self.scan_stats
                    self.dest_status_var.set("🟢 เชื่อมต่อสำเร็จ")
                    free = s["free"]; need = s["needed"]
                    self.space_var.set(
                        f"พื้นที่ปลายทาง: ว่าง {CopyEngine.human_size(free)} | "
                        f"ต้องใช้ {CopyEngine.human_size(need)} | "
                        f"{'🟢 เพียงพอ' if s['enough_space'] else '🔴 ไม่เพียงพอ'}"
                    )
                    self.status_var.set("ตรวจสอบเสร็จแล้ว")
                    self.scan_status.set("✅ ตรวจสอบเสร็จแล้ว")
                    self.summary_var.set(
                        f"ทั้งหมด {s['total']:,} | เหมือนแล้ว {s['existing']:,} | "
                        f"ใหม่ {s['new']:,} | แตกต่าง {s['different']:,} | "
                        f"จะ Copy {s['new']+s['different']:,}"
                    )
                    self.populate_preview()
                    self.log(f"🔎 ตรวจสอบเสร็จ: {s['total']:,} ไฟล์ / จะ Copy {s['new']+s['different']:,}")
                    if silent and s["enough_space"]:
                        self.run_copy()
                    elif silent:
                        self.log("❌ Scheduler ไม่เริ่ม Copy เพราะพื้นที่ปลายทางไม่พอ")

                elif kind == "progress":
                    vals = data
                    percent, idx, total, cb, tb, speed, remain, copied, skipped, failed, current = vals
                    self.progress_var.set(percent)
                    self.current_file_var.set(f"📋 {current} ({idx}/{total})")
                    self.speed_var.set(CopyEngine.human_size(speed) + "/s")
                    self.remain_var.set(self.format_time(remain))

                elif kind == "done":
                    status, copied, skipped, failed = data
                    if status == "success":
                        self.progress_var.set(100)
                        self.status_var.set("✅ Copy เสร็จสมบูรณ์")
                        self.log(f"🏁 เสร็จ: สำเร็จ {copied:,} | ผิดพลาด {failed:,}")
                    else:
                        self.status_var.set("❌ Copy ไม่สมบูรณ์")
                        self.log(f"🏁 จบไม่สมบูรณ์: สำเร็จ {copied:,} | ผิดพลาด {failed:,}")

                elif kind == "scheduled_run":
                    self.scheduled_run()

                elif kind == "next_tick":
                    self.update_next_run()

                elif kind == "error":
                    self.status_var.set("❌ เกิดข้อผิดพลาด")
                    self.dest_status_var.set("🔴 ไม่สำเร็จ")
                    self.log("❌ " + data)
                    messagebox.showerror("เกิดข้อผิดพลาด", data)

        except queue.Empty:
            pass
        self.root.after(150, self.process_queue)

    def populate_preview(self):
        for item in self.tree.get_children():
            self.tree.delete(item)
        limit = 10000
        for i, (src, dst, action, size) in enumerate(self.scan_items[:limit]):
            if action == "skip":
                label = "⏭ ข้าม"
            elif action == "overwrite":
                label = "🔄 วางทับ"
            else:
                label = "📋 Copy"
            self.tree.insert("", "end", values=(label, str(src.relative_to(self.source_var.get())), CopyEngine.human_size(size)))
        if len(self.scan_items) > limit:
            self.log(f"ℹ️ Preview แสดง 10,000 รายการแรก จาก {len(self.scan_items):,} รายการ")

    def update_next_run(self):
        if not self.scheduler_enabled.get():
            self.next_run_var.set("🔴 Scheduler ปิดอยู่")
            return
        now = datetime.now()
        mode = self.schedule_mode.get()
        target = self.schedule_time.get()
        try:
            if mode == "daily":
                hh, mm = map(int, target.split(":"))
                n = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if n <= now: n += timedelta(days=1)
            elif mode == "hourly":
                n = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
            else:
                minute = 30 if now.minute < 30 else 60
                base = now.replace(second=0, microsecond=0, minute=0) + timedelta(minutes=minute)
                n = base
            self.next_run_var.set("🟢 ครั้งถัดไป: " + n.strftime("%d/%m/%Y %H:%M"))
        except Exception:
            self.next_run_var.set("⚠ เวลาไม่ถูกต้อง (ใช้ HH:MM)")

    def format_time(self, sec):
        sec = max(0, int(sec))
        h, sec = divmod(sec, 3600)
        m, s = divmod(sec, 60)
        return f"{h:02d}:{m:02d}:{s:02d}"

    def close(self):
        self.scheduler_stop.set()
        if self.engine: self.engine.stop()
        self.save_config()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
