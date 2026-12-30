"""Game Lock backend: local HTTP + Server-Sent Events on 127.0.0.1 only.

Started elevated by launch.py (needed for PresentMon's ETW session, NVMe
health and changing priority of other processes). Every /api call needs the
per-session token, and the Host header must be localhost, so web pages in
your browser cannot drive it.
"""
import argparse
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import winsound
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: F401
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import applock  # noqa: E402
import bench  # noqa: E402
import disks  # noqa: E402
import flow  # noqa: E402
import gamelock  # noqa: E402
import insights  # noqa: E402
import memory  # noqa: E402
import netmon  # noqa: E402
import recorder  # noqa: E402
import sensors  # noqa: E402
import tuning  # noqa: E402
import win  # noqa: E402
from inputmon import InputMonitor  # noqa: E402
from paths import DATA, VERSION, WEB, self_cmd  # noqa: E402
from presentmon import PresentMon  # noqa: E402
from telemetry import Telemetry  # noqa: E402

SETTINGS_FILE = os.path.join(DATA, "settings.json")
SESSION_FILE = os.path.join(DATA, "session.json")
PORT = 8870
EXPLORER = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "explorer.exe")
DEFAULT_SETTINGS = {"interval_ms": 500, "overlay": False, "overlay_corner": "top-left", "overlay_scale": 1.0,
                    "auto_detect": True, "opts": dict(gamelock.DEFAULT_OPTS), "limit": {},
                    "bench": {"duration": 60, "warmup": 10, "rounds": 2, "scene": ""}, "frame_window_s": 10,
                    "applock": {"enabled": False, "dry_run": False, "allow": None}, "hours_per_day": 8,
                    "record": True}
CTYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
          ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".json": "application/json",
          ".png": "image/png", ".ico": "image/x-icon"}


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64    # the default of 5 refuses part of the page's files while the backend is still starting

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return  # window closed mid-request: normal
        super().handle_error(request, client_address)


class App:
    def __init__(self, port):
        self.port = port
        self.token = secrets.token_urlsafe(24)
        os.makedirs(DATA, exist_ok=True)
        self.settings = self._load_settings()
        self.recovery = gamelock.recover_if_needed()   # crash recovery from a previous run
        self.tm = Telemetry(self.settings["interval_ms"])
        self.pm = PresentMon()
        self.inp = InputMonitor()
        self.lock = gamelock.GameLock(self.tm, on_change=self._lock_changed)
        self.bench = bench.Benchmark(self.pm, self.lock.lock, self.lock.unlock, lambda: self.lock.locked,
                                     restore_fn=lambda pid, limit, opts: self.do_lock(pid, limit, opts))
        self.target = None          # {"pid", "name", "path", "auto"}
        self.clients = 0
        self.last_client = time.time()
        self.last_hb = 0.0          # heartbeat from a minimised window (Chromium may throttle it to once a minute)
        self.overlay_proc = None
        self.watchdog = None
        self.started = time.time()
        self.stop_evt = threading.Event()
        self.toast = None
        self.atk = sensors.laptop()
        self.batt = sensors.Battery()
        self.applock = applock.AppLock()
        self.net = netmon.NetMon(self._traffic)
        if not self.settings["applock"].get("allow"):
            self.settings["applock"]["allow"] = applock.default_allow()
        self.sens = {}
        self._modules = None
        self.energy = {"wh_cpu": 0.0, "wh_gpu": 0.0, "since": time.time()}
        self.nv_limits = {}
        self.write_hist = []        # (t, write MB/s) for the NVMe "right now" tip
        self.rec = recorder.Recorder(os.path.join(DATA, "sessions"), enabled=lambda: self.settings.get("record", True))
        self.pm.on_frame = self.rec.on_frame   # whole-session frame-time histogram
        self.insight = {"t": 0, "v": None}
        self.pre = {"t": 0, "v": None}

    # ------------------------------------------------------------ sensors
    def _sensor_loop(self):
        """Temps/fans every second, battery every 5 s, energy integration, GPU limits every 5 s."""
        n, last = 0, time.time()
        while not self.stop_evt.wait(1.0):
            try:
                now = time.time()
                dt, last = now - last, now
                atk = self.atk.read()
                if n % 5 == 0:
                    self.sens["battery"] = self.batt.read()
                    if self.tm.nv.available:
                        self.nv_limits = self.tm.nv.limits(0)
                snap_cpu = self.tm.data.get("fast", {}).get("power", {})
                cpu_w = next((v / 1000 for k, v in snap_cpu.items() if k.endswith("PKG")), None)
                gpu_w = self.tm.data.get("nv", {}).get("power_w")
                self.energy["wh_cpu"] += (cpu_w or 0) * dt / 3600
                self.energy["wh_gpu"] += (gpu_w or 0) * dt / 3600
                self.sens.update({"atk": atk, "power": sensors.power_summary(cpu_w, gpu_w, self.sens.get("battery", {}))})
                disks_now = self.tm.snapshot().get("disks", [])
                self.write_hist.append((now, sum(d["write_mbps"] for d in disks_now)))
                self.write_hist = [x for x in self.write_hist if now - x[0] < 120]
                self._rec_tick(now)
                n += 1
            except Exception as e:
                self.sens["error"] = repr(e)

    def _traffic(self):
        """This PC's own network use in Mbit/s (down, up), to explain lag spikes."""
        n = self.tm.snapshot().get("net") or {}
        return tuple(round((n.get(k) or 0) * 8.388608, 1) for k in ("rx_mbps", "tx_mbps"))   # MiB/s -> Mbit/s

    def _rec_tick(self, now):
        """One black-box sample per second while the selected game is drawing frames."""
        try:
            presenting = bool(self.target and self.pm.status == "running" and self.pm.last_frame_t
                              and now - self.pm.last_frame_t < 2)
            game = (self.target or {}).get("name")
            if not presenting and not self.rec.cur:
                return
            self.net.keep_alive()               # one ping a second for the timeline
            st = self.pm.live(1.0, graph_n=1).get("stats", {}) if presenting else {}
            snap = self.tm.snapshot()
            sens = self.sensor_frame()
            hist = list(self.net.net_hist)
            ping = None if not hist else (-1 if hist[-1] is None else hist[-1])
            batt = sens.get("battery") or {}
            on_batt = bool(batt.get("present") and not batt.get("ac"))
            g = self._dgpu(snap)
            lim = insights.limiter(st, self.pm.live_has(), (self.game_display() or self.primary_display() or {}).get("hz"),
                                   self.pm.meta.get("sync"), self.nv_limits.get("throttle"), sens.get("cpu_temp"),
                                   g.get("util"), on_batt) if presenting else {"code": None}
            sample = recorder.make_sample(st, snap, sens, lim.get("code"), ping, self.lock.locked,
                                          self.nv_limits.get("throttle"), on_batt)
            self.rec.tick(sample, presenting, game, now)
        except Exception as e:
            self.sens["rec_error"] = repr(e)

    @staticmethod
    def _dgpu(snap):
        gpus = snap.get("gpus", [])
        return (next((x for x in gpus if x.get("nv")), None) or next((x for x in gpus if x.get("kind") == "discrete"), None)
                or (gpus[0] if gpus else {}))

    def primary_display(self):
        return next((d for d in self.tm.displays if d.get("primary")), None) or (self.tm.displays[0] if self.tm.displays else None)

    def top_background(self, rows=None):
        """Busiest process that is not the game, Game Lock, the system idle/kernel or a protected system task."""
        rows = rows if rows is not None else self.tm.process_table()
        tree = set()
        if self.target:
            try:
                tree = self.lock.game_tree(self.target["pid"], rows)
            except Exception:
                tree = {self.target["pid"]}
        skip = {"system", "idle", "system idle process", "registry", "memory compression", "secure system", "dwm.exe",
                "csrss.exe", "audiodg.exe", "gamelock.exe", "pythonw.exe", "python.exe", "presentmon-2.6.0-x64.exe"}
        best = None
        for r in rows:
            if r["pid"] in tree or r["pid"] == os.getpid() or r["name"].lower() in skip:
                continue
            if best is None or r["cpu"] > best["cpu"]:
                best = r
        return {"name": best["name"], "cpu": best["cpu"]} if best else None

    def insight_now(self, frames, snap, rows):
        """Limiter verdict for the stream, at most twice a second."""
        if time.time() - self.insight["t"] < 0.45 and self.insight["v"] is not None:
            return self.insight["v"]
        sens = self.sensor_frame()
        batt = sens.get("battery") or {}
        d = self.game_display() or self.primary_display() or {}
        v = insights.limiter(frames.get("stats"), frames.get("has"), d.get("hz"), (frames.get("meta") or {}).get("sync"),
                             self.nv_limits.get("throttle"), sens.get("cpu_temp"), self._dgpu(snap).get("util"),
                             bool(batt.get("present") and not batt.get("ac")), self.top_background(rows))
        self.insight = {"t": time.time(), "v": v}
        return v

    def preflight(self):
        if time.time() - self.pre["t"] < 4 and self.pre["v"] is not None:
            return self.pre["v"]
        snap = self.tm.snapshot()
        sens = self.sensor_frame()
        rows = self.tm.process_table()
        try:
            groups = self.lock.competitors((self.target or {}).get("pid"))
            bg = [{"name": g["name"], "cpu": g["cpu"]} for g in groups if not g["protected"]]
            bg.sort(key=lambda x: -x["cpu"])
        except Exception:
            bg = None
        try:
            mn = tuning.read_cpu()["values"].get("min_state", {}).get("v")
        except Exception:
            mn = None
        try:
            gh = tuning.ghelper()
        except Exception:
            gh = {}
        mice = [m for m in self.inp.snapshot().get("mice", []) if m.get("hz")]
        scheme = next((x["name"] for x in win.list_schemes() if x["guid"] == win.active_scheme()), "")
        in_game = bool(self.target and self.pm.status == "running")
        ctx = {"battery": sens.get("battery"), "display": self.game_display() or self.primary_display(),
               "scheme": scheme, "lock_sets_plan": bool(self.settings["opts"].get("power_plan")),
               "flags": insights.system_flags(), "mem": snap.get("mem"), "bg": bg[:6] if bg is not None else None,
               "disk_busy": max((d["busy"] for d in snap.get("disks", [])), default=None),
               "cpu_temp": sens.get("cpu_temp"), "in_game": in_game, "min_state": mn, "ghelper": gh,
               "nvml": bool(self.tm.nv.available), "gpu": self._dgpu(snap),
               "nvidia": any(a["vendor"] == 0x10DE for a in self.tm.adapters),
               "mouse_hz": max((m["hz"] for m in mice), default=None),
               "ping": self.net.mini().get("ping")}
        v = insights.preflight(ctx)
        self.pre = {"t": time.time(), "v": v}
        return v

    def open_uri(self, key):
        uri = insights.OPEN_URIS.get(key)
        if not uri:
            return {"ok": False, "error": "not allowed"}
        try:   # explorer opens it in the user's own (non-elevated) session
            subprocess.Popen([EXPLORER, uri], close_fds=True)
            return {"ok": True}
        except OSError as e:
            return {"ok": False, "error": str(e)}

    def sensor_frame(self):
        nv = self.tm.data.get("nv", {})
        atk = self.sens.get("atk", {})
        disk_t = {num: (h or {}).get("temp_c") for num, h in self.tm.nvme_health.items()}
        return {"cpu_temp": atk.get("cpu_temp"), "fans": atk.get("fans", {}), "atk_ok": atk.get("ok", False),
                "atk_err": atk.get("error"), "gpu_temp": nv.get("temp"), "disk_temps": disk_t,
                "battery": self.sens.get("battery", {}), "power": self.sens.get("power", {}),
                "energy": self.energy, "gpu_limits": self.nv_limits}

    # ------------------------------------------------------------ settings
    def _load_settings(self):
        s = json.loads(json.dumps(DEFAULT_SETTINGS))
        try:
            with open(SETTINGS_FILE, encoding="utf-8") as f:
                saved = json.load(f)
            for k, v in saved.items():
                if isinstance(v, dict) and isinstance(s.get(k), dict):
                    s[k].update(v)
                else:
                    s[k] = v
        except (OSError, ValueError):
            pass
        return s

    def save_settings(self):
        tmp = SETTINGS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.settings, f, indent=1)
        os.replace(tmp, SETTINGS_FILE)

    # ------------------------------------------------------------ lifecycle
    def start(self):
        self.tm.start()
        self.inp.on_hotkey(1, lambda: self.hk_unlock())
        self.inp.on_hotkey(2, lambda: self.hk_lock())
        self.inp.on_hotkey(3, lambda: self.toggle_overlay())
        self.inp.on_hotkey(4, lambda: self.hk_bench())
        self.inp.start()
        self.net.start()
        self._start_watchdog()
        with open(SESSION_FILE, "w", encoding="utf-8") as f:
            json.dump({"port": self.port, "token": self.token, "pid": os.getpid()}, f)
        threading.Thread(target=self._housekeeping, daemon=True, name="housekeeping").start()
        threading.Thread(target=self._sensor_loop, daemon=True, name="sensors").start()
        if self.settings.get("overlay"):
            self.set_overlay(True)

    def _start_watchdog(self):
        try:
            self.watchdog = subprocess.Popen(
                self_cmd("watchdog") + [str(os.getpid())],
                creationflags=0x00000008 | 0x08000000, close_fds=True)  # DETACHED | NO_WINDOW
        except OSError:
            self.watchdog = None

    def shutdown(self, reason="quit"):
        try:
            self.rec.finish()
        except Exception:
            pass
        self.applock.stop()
        if self.lock.locked:
            self.lock.unlock(reason)
        self.net.stop()
        self.bench.stop()
        self.pm.stop()
        self.set_overlay(False, save=False)
        self.inp.stop()
        self.tm.stop()
        try:
            os.remove(SESSION_FILE)
        except OSError:
            pass
        if self.watchdog and self.watchdog.poll() is None:
            self.watchdog.terminate()
        self.stop_evt.set()

    def _housekeeping(self):
        """Target tracking, auto-detect, idle shutdown."""
        while not self.stop_evt.wait(1.0):
            try:
                if self.target and win.create_time(self.target["pid"]) != self.target.get("ctime"):
                    self.pm.stop()
                    self.target = None
                if not self.target and self.settings.get("auto_detect"):
                    c = self.tm.game_candidates()
                    if c and c[0]["score"] >= 60:
                        self.select_target(c[0]["pid"], auto=True)
                if self.target and self.pm.status == "idle" and not self.pm.target:
                    self.pm.start(self.target["pid"], self.target["name"])
                idle = time.time() - self.last_client
                if (self.clients == 0 and idle > 45 and time.time() - self.last_hb > 180
                        and time.time() - self.started > 60 and not self.lock.locked
                        and not self.bench.running and not self.rec.cur
                        and not (self.overlay_proc and self.overlay_proc.poll() is None)):
                    self.shutdown("window closed")
                    os._exit(0)
            except Exception:
                pass

    # ------------------------------------------------------------ target / lock
    def select_target(self, pid, auto=False):
        rows = self.tm.process_table()
        r = next((x for x in rows if x["pid"] == pid), None) or win.proc_info(pid)
        if not r or not win.is_alive(pid):
            return {"ok": False, "error": "process %s is not running" % pid}
        if not r.get("ctime"):
            r["ctime"] = win.create_time(pid)
        self.target = {"pid": pid, "name": r["name"], "path": r.get("path", ""), "ctime": r.get("ctime"),
                       "auto": auto, "title": r.get("window", "")}
        self.pm.start(pid, r["name"])
        return {"ok": True, "target": self.target}

    def _live_pid(self, pid):
        """pid if it is still running; otherwise the running process with the same exe
        name (the game was restarted and got a new PID)."""
        if pid and win.is_alive(pid):
            return pid
        name = (self.target or {}).get("name", "").lower()
        if not name:
            rows = self.tm.process_table()
            old = next((r for r in rows if r["pid"] == pid), None)
            name = old["name"].lower() if old else ""
        if name:
            for p in win.list_processes():
                if p["name"].lower() == name and win.is_alive(p["pid"]):
                    return p["pid"]
        return None

    def do_lock(self, pid=None, limit=None, opts=None, close_running=False):
        r = self._do_lock(pid, limit, opts)
        al = self.settings.get("applock", {})
        if r.get("ok") and al.get("enabled") and self.target:
            self.applock.start(self.target["pid"], self.target.get("path", ""),
                               {"allow": al.get("allow") or applock.default_allow(), "dry_run": al.get("dry_run")},
                               close_running=close_running)
        return r

    def applock_plan(self):
        al = self.settings.get("applock", {})
        if not self.target:
            return {"ok": False, "error": "pick the game first"}
        plan = self.applock.plan_close(self.target["pid"], self.target.get("path", ""),
                                       {"allow": al.get("allow") or applock.default_allow()})
        return {"ok": True, "apps": plan}

    def _do_lock(self, pid=None, limit=None, opts=None):
        pid = pid or (self.target or {}).get("pid")
        if not pid:
            return {"ok": False, "error": "no game selected"}
        live = self._live_pid(pid)
        if not live:
            self.pm.stop()
            self.target = None
            return {"ok": False, "error": "the game is no longer running - start it and press Lock again"}
        pid = live
        if not self.target or self.target["pid"] != pid:
            r = self.select_target(pid)
            if not r.get("ok"):
                return r
        name = (self.target or {}).get("name", "").lower()
        if limit is None:
            limit = self.settings["limit"].get(name, [])
        if opts is None:
            opts = self.settings["opts"]
        self.settings["limit"][name] = list(limit)
        self.settings["opts"] = dict(gamelock.DEFAULT_OPTS, **opts)
        self.save_settings()
        return self.lock.lock(pid, limit, opts)

    def _lock_changed(self, locked):
        self.toast = {"t": time.time(), "msg": "Game Lock ON" if locked else "Game Lock OFF"}
        if not locked:   # unlock, auto-unlock (game closed) or quit: apps may start again
            self.applock.stop()

    # ------------------------------------------------------------ analysis pages
    def nvme_report(self):
        vols = disks.volumes()
        st = disks.system_storage_settings()
        recent = [w for t, w in self.write_hist]
        avg_w = sum(recent) / len(recent) if recent else None
        out = []
        for d in self.tm.disks:
            h = self.tm.nvme_health.get(d["number"])
            out.append({"disk": d, "health": h, "volumes": [v for v in vols if v["disk"] == d["number"]],
                        "analysis": disks.analyse(d, h, vols, st, avg_w if d["number"] == 0 else None,
                                                  self.settings.get("hours_per_day", 8))})
        return {"disks": out, "settings": st}

    def memory_modules(self):
        """RAM sticks from the firmware tables; they cannot change while Windows runs, so read them once."""
        if self._modules is None:
            try:
                self._modules = memory.modules()
            except Exception:
                self._modules = []
        return self._modules

    def ram_report(self):
        snap = self.tm.snapshot()
        groups = self.lock.competitors((self.target or {}).get("pid"))
        top = sorted(groups, key=lambda g: -g["mem"])[:12]
        mods = self.memory_modules()
        return {"modules": mods, "top": top, "advice": memory.advice(snap.get("mem"), top, mods)}

    def ram_clean(self, action):
        protect = set()
        if self.target:
            protect = self.lock.game_tree(self.target["pid"], self.tm.process_table())
        res = []
        if action in ("trim", "both"):
            res.append(memory.trim(protect, names_skip={"dwm.exe", "audiodg.exe", "gamelock.exe", "pythonw.exe", "presentmon-2.6.0-x64.exe"}))
        if action in ("purge", "both"):
            res.append(memory.purge_standby())
        return {"ok": all(r.get("ok") for r in res), "results": res}

    def tuning_report(self):
        cpu = tuning.read_cpu()
        gh = tuning.ghelper()
        notes = []
        mn = cpu["values"].get("min_state", {}).get("v")
        if mn is not None and mn >= 90:
            notes.append("Minimum processor state is %d%%: the CPU never slows down at idle, so it runs hotter and "
                         "the fans stay loud. 5%% is normal and does not cost game FPS." % mn)
        if gh.get("found") and gh.get("boost_mode"):
            notes.append("G-Helper sets the boost mode for '%s' (%s), so it is shown read-only here."
                         % (gh["mode_name"], gh["boost_mode"]))
        return {"cpu": cpu, "ghelper": gh, "gpu": self.nv_limits, "presets": tuning.PRESETS, "notes": notes}

    def hk_unlock(self):
        if self.lock.locked:
            self.lock.unlock("hotkey")
            winsound.MessageBeep(0x40)

    def hk_lock(self):
        r = self.do_lock()
        winsound.MessageBeep(0x40 if r.get("ok") else 0x10)

    def hk_bench(self):
        if self.bench.running:
            self.bench.stop()
            return
        if not self.target:
            return
        name = self.target["name"].lower()
        cfg = dict(self.settings["bench"], game_pid=self.target["pid"], game_name=self.target["name"],
                   limit=self.settings["limit"].get(name, []), opts=self.settings["opts"])
        self.bench.start(cfg)

    # ------------------------------------------------------------ overlay
    def set_overlay(self, on, save=True):
        running = self.overlay_proc and self.overlay_proc.poll() is None
        if on and not running:
            try:
                self.overlay_proc = subprocess.Popen(
                    self_cmd("overlay") + ["--port", str(self.port)], creationflags=0x08000000)
            except OSError:
                self.overlay_proc = None
        elif not on and running:
            self.overlay_proc.terminate()
            self.overlay_proc = None
        if save:
            self.settings["overlay"] = bool(on)
            self.save_settings()

    def toggle_overlay(self):
        self.set_overlay(not (self.overlay_proc and self.overlay_proc.poll() is None))

    # ------------------------------------------------------------ views
    def game_display(self):
        if not self.target:
            return None
        rows = self.tm.process_table()
        r = next((x for x in rows if x["pid"] == self.target["pid"]), None)
        if not r or not r.get("hwnd"):
            return None
        dev, rect = win.monitor_of_window(r["hwnd"])
        d = next((x for x in self.tm.displays if x["device"] == dev), None)
        if d is None and dev:
            self.tm.refresh_displays()
            d = next((x for x in self.tm.displays if x["device"] == dev), None)
        return d

    def frame(self):
        snap = self.tm.snapshot()
        rows = self.tm.process_table()
        fl = flow.build(snap, rows)
        snap.pop("_nv_raw", None)
        frames = self.pm.live(self.settings.get("frame_window_s", 10))
        insight = self.insight_now(frames, snap, rows)
        toast = self.toast if self.toast and time.time() - self.toast["t"] < 3 else None
        return {"snap": snap, "flow": fl, "frames": frames, "input": self.inp.snapshot(),
                "lock": self.lock.public_state(), "target": self.target, "bench": self.bench.status,
                "display": self.game_display(), "overlay": bool(self.overlay_proc and self.overlay_proc.poll() is None),
                "toast": toast, "sensors": self.sensor_frame(), "applock": self.applock.public(),
                "applock_cfg": self.settings.get("applock"), "insight": insight,
                "rec": self.rec.status()}

    def overlay_data(self):
        fr = self.pm.live(5, graph_n=120)
        snap = self.tm.snapshot()
        ins = self.insight_now(fr, snap, self.tm.process_table()) if fr["status"] == "running" else {}   # window may be minimised
        g = self._dgpu(snap)
        st = fr.get("stats", {})
        d = self.game_display()
        return {"mon": [d["x"], d["y"], d["width"], d["height"]] if d else None,"fps": st.get("avg_fps"), "low1": st.get("low1_fps"), "ft": fr["graph"]["ft"],
                "cpu_ms": st.get("cpu_ms"), "gpu_ms": st.get("gpu_ms"), "lat": st.get("disp_lat_ms"),
                "input": st.get("input_ms"), "cpu": snap.get("cpu", {}).get("total"), "gpu": g.get("util"),
                "gpu_temp": (g.get("nv") or {}).get("temp"), "locked": self.lock.locked,
                "game": (self.target or {}).get("name"), "pm": fr["status"], "hz": (d or self.primary_display() or {}).get("hz"),
                "lim": ins.get("label"), "lim_code": ins.get("code"), "flags": [f["k"] for f in (ins.get("flags") or [])],
                "rec": bool(self.rec.cur),
                "corner": self.settings.get("overlay_corner", "top-left"),
                "scale": self.settings.get("overlay_scale", 1.0)}


def make_handler(app):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _host_ok(self):
            host = (self.headers.get("Host") or "").lower()
            return host in ("127.0.0.1:%d" % app.port, "localhost:%d" % app.port)

        def _token_ok(self, q):
            tok = self.headers.get("X-Token") or (q.get("t") or [""])[0]
            return secrets.compare_digest(tok, app.token)

        def _send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if not n:
                return {}
            try:
                return json.loads(self.rfile.read(n))
            except ValueError:
                return {}

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {"error": "bad host"})
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path == "/api/ping":
                return self._send(200, {"ok": True, "app": "gamelock", "pid": os.getpid()})
            if u.path.startswith("/api/"):
                if not self._token_ok(q):
                    return self._send(401, {"error": "bad token"})
                return self._api_get(u.path, q)
            path = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            full = os.path.normpath(os.path.join(WEB, path))
            if not full.startswith(WEB + os.sep) or not os.path.isfile(full):
                return self._send(404, {"error": "not found"})
            with open(full, "rb") as f:
                self._send(200, f.read(), CTYPES.get(os.path.splitext(full)[1], "application/octet-stream"))

        def _api_get(self, path, q):
            if path == "/api/stream":
                return self._stream()
            if path == "/api/info":
                info = app.tm.static_info()
                info.update({"settings": app.settings, "recovery": app.recovery, "port": app.port,
                             "presentmon": app.pm.exe and os.path.basename(app.pm.exe),
                             "hotkeys": app.inp.snapshot()["hotkeys"], "power_schemes": win.list_schemes(),
                             "active_scheme": win.active_scheme(), "default_opts": gamelock.DEFAULT_OPTS,
                             "version": VERSION, "modules": app.memory_modules()})
                return self._send(200, info)
            if path == "/api/processes":
                gp = int((q.get("game") or ["0"])[0] or 0) or (app.target or {}).get("pid")
                return self._send(200, {"candidates": app.tm.game_candidates(),
                                        "competitors": app.lock.competitors(gp),
                                        "windows": [{"pid": r["pid"], "name": r["name"], "title": r["window"]}
                                                    for r in app.tm.process_table() if r.get("win_area")]})
            if path == "/api/overlay":
                return self._send(200, app.overlay_data())
            if path == "/api/bench/list":
                return self._send(200, bench.list_results())
            if path == "/api/nvme":
                return self._send(200, app.nvme_report())
            if path == "/api/ram":
                return self._send(200, app.ram_report())
            if path == "/api/net":
                return self._send(200, app.net.snapshot())
            if path == "/api/net/mini":
                return self._send(200, app.net.mini())
            if path == "/api/net/nic":
                return self._send(200, netmon.nic_read())
            if path == "/api/tuning":
                return self._send(200, app.tuning_report())
            if path == "/api/applock/plan":
                return self._send(200, app.applock_plan())
            if path == "/api/hb":      # the window is open but hidden (minimised): keep the backend alive
                app.last_hb = time.time()
                return self._send(200, {"ok": True})
            if path == "/api/preflight":
                return self._send(200, app.preflight())
            if path == "/api/sessions":
                return self._send(200, {"sessions": app.rec.list(), "rec": app.rec.status()})
            if path == "/api/session":
                sid = (q.get("id") or [""])[0]
                s = app.rec.snapshot() if sid == "live" else app.rec.load(sid)
                return self._send(200 if s else 404, s or {"error": "not found"})
            return self._send(404, {"error": "unknown"})

        def _stream(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            app.clients += 1
            try:
                while not app.stop_evt.is_set():
                    t0 = time.perf_counter()
                    data = json.dumps(app.frame(), default=str)
                    self.wfile.write(("data: %s\n\n" % data).encode())
                    self.wfile.flush()
                    app.last_client = time.time()
                    wait = app.tm.interval_ms / 1000 - (time.perf_counter() - t0)
                    time.sleep(max(0.05, wait))
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                app.clients -= 1
                app.last_client = time.time()

        def do_POST(self):
            if not self._host_ok():
                return self._send(403, {"error": "bad host"})
            u = urlparse(self.path)
            if not self._token_ok(parse_qs(u.query)):
                return self._send(401, {"error": "bad token"})
            b = self._body()
            p = u.path
            if p == "/api/target":
                return self._send(200, app.select_target(int(b["pid"])) if b.get("pid") else
                                  (app.pm.stop() or setattr(app, "target", None) or {"ok": True}))
            if p == "/api/lock":
                return self._send(200, app.do_lock(int(b.get("pid") or 0) or None, b.get("limit"), b.get("opts"),
                                                   close_running=bool(b.get("close_running"))))
            if p == "/api/unlock":
                return self._send(200, app.lock.unlock("user"))
            if p == "/api/settings":
                for k in ("interval_ms", "auto_detect", "overlay_corner", "overlay_scale", "frame_window_s", "record"):
                    if k in b:
                        app.settings[k] = b[k]
                if "bench" in b:
                    app.settings["bench"].update(b["bench"])
                app.tm.set_interval(app.settings["interval_ms"])
                app.settings["interval_ms"] = app.tm.interval_ms
                if "overlay" in b:
                    app.set_overlay(bool(b["overlay"]))
                app.save_settings()
                return self._send(200, {"ok": True, "settings": app.settings})
            if p == "/api/bench/start":
                name = (b.get("game_name") or (app.target or {}).get("name") or "").lower()
                cfg = dict(app.settings["bench"], **{k: b[k] for k in ("duration", "warmup", "rounds", "scene") if k in b})
                app.settings["bench"].update({k: cfg[k] for k in ("duration", "warmup", "rounds", "scene")})
                app.save_settings()
                if not app.target:
                    return self._send(200, {"ok": False, "error": "pick the game first"})
                cfg.update(game_pid=app.target["pid"], game_name=app.target["name"],
                           limit=b.get("limit", app.settings["limit"].get(name, [])),
                           opts=b.get("opts", app.settings["opts"]))
                return self._send(200, app.bench.start(cfg))
            if p == "/api/bench/stop":
                app.bench.stop()
                return self._send(200, {"ok": True})
            if p == "/api/net/nic":
                if app.lock.locked:
                    return self._send(200, {"ok": False, "error": "unlock first: this restarts the network adapter and would drop the game"})
                return self._send(200, netmon.nic_restore() if b.get("restore") else netmon.nic_apply())
            if p == "/api/ram/clean":
                return self._send(200, app.ram_clean(b.get("action", "both")))
            if p == "/api/tuning/cpu":
                vals = tuning.PRESETS.get(b.get("preset")) if b.get("preset") else b.get("values", {})
                return self._send(200, tuning.write_cpu(vals or {}))
            if p == "/api/tuning/restore":
                return self._send(200, tuning.restore_cpu())
            if p == "/api/applock/settings":
                al = app.settings["applock"]
                for k in ("enabled", "dry_run"):
                    if k in b:
                        al[k] = bool(b[k])
                if isinstance(b.get("allow"), list):
                    al["allow"] = b["allow"]
                if b.get("reset_allow"):
                    al["allow"] = applock.default_allow()
                app.save_settings()
                return self._send(200, {"ok": True, "applock": al})
            if p == "/api/settings/hours":
                app.settings["hours_per_day"] = max(1, min(24, int(b.get("hours", 8))))
                app.save_settings()
                return self._send(200, {"ok": True})
            if p == "/api/session/delete":
                return self._send(200, {"ok": app.rec.delete(str(b.get("id") or ""))})
            if p == "/api/open":
                return self._send(200, app.open_uri(str(b.get("key") or "")))
            if p == "/api/displays/refresh":
                app.tm.refresh_displays()
                return self._send(200, {"ok": True, "displays": app.tm.displays})
            if p == "/api/quit":
                self._send(200, {"ok": True})
                threading.Thread(target=lambda: (time.sleep(0.3), app.shutdown("quit"), os._exit(0)), daemon=True).start()
                return
            return self._send(404, {"error": "unknown"})

    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=PORT)
    args = ap.parse_args()
    try:  # physical pixels, so window and monitor rectangles agree on scaled displays
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    app = App(args.port)
    srv = QuietServer(("127.0.0.1", app.port), make_handler(app))
    app.start()
    try:
        srv.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        app.shutdown("server stopped")


if __name__ == "__main__":
    main()
