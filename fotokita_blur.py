"""
FotoKita Blur — efek kamera "pose & cekrek"

Cara kerja:
  - Kamera nyala normal (mirror / selfie view)
  - Pas kamu DIEM sebentar   -> lagu mulai, background nge-blur,
                                frame foto ngunci ke tiap wajah (gaya patah-patah)
  - Fokus kekunci            -> CEKREK CEKREK CEKREK (flash + suara shutter)
  - Gerak lagi               -> frame ilang, lagu berhenti, balik normal

Sebelum sesi mulai ada layar setup singkat (ENTER buat mulai, ESC buat keluar):
  [g] gesture tangan ON/OFF
  [e] emoji gesture ON/OFF  (gesture tetep jalan, cuma emoji-nya diganti partikel)
  [v] auto rekam ON/OFF     (langsung ngerekam begitu sesi mulai)
  [t] tema bingkai: polaroid / film strip / pastel / minimal / neon /
      tiket bioskop / sketsa pensil
-- lengkap dengan preview bingkai live di sisi kanan menu.

Kamera: pas pertama jalan bakal muncul layar pemilih kamera -- semua kamera
yang nyala ditampilin gambarnya, tinggal pencet angkanya. Pilihan itu diinget
di kamera.json, dan bisa diganti kapan aja lewat [k] di menu setup.

Kontrol pas sesi jalan:
  q / ESC = keluar
  r       = toggle rekam video (hasil rekaman ada di folder rekaman/)

Hasil rekaman = frame yang udah kena efek (blur/bingkai/emoji/flash), TANPA
overlay monitor (REC, debug motion, status gesture). Lagu + suara cekrek ikut
kegabung otomatis kalo ffmpeg ada (RECORD_AUDIO).

Butuh:
  pip install opencv-python numpy
"""

import os
import sys
import json
import time
import wave
import tempfile
import datetime
import threading
import subprocess
from collections import deque

import cv2
import numpy as np

# ================== KONFIGURASI ==================
SONG_PATH = "lagu.mp3"    # <-- path lagu kamu (relatif dari folder script juga bisa)
CAMERA_INDEX = None       # None = pilih sendiri lewat layar pemilih kamera, dan
                          # pilihannya diinget di kamera.json. Isi angka (0/1/2...)
                          # kalau mau maksa index tertentu tanpa ditanya.
CAMERA_PREF_FILE = "kamera.json"   # tempat nyimpen index kamera pilihan terakhir
CAMERA_PROBE_MAX = 5      # index 0..4 dicoba pas milih kamera

STILL_SECONDS = 0.45      # berapa lama harus diem sebelum mulai
FOCUS_SECONDS = 0.6       # durasi blur naik sebelum cekrek
NUM_SHOTS = 3             # berapa kali cekrek
SHOT_INTERVAL = 0.25      # jeda antar cekrek (detik)
COOLDOWN_SECONDS = 1.0    # jeda setelah sesi foto

MOTION_THRESHOLD = 2.3    # % piksel yang gerak; di bawah ini = diem
                          # (kecilin kalau masih kefoto pas gerak, gedein kalau susah ke-trigger)
MOTION_WINDOW = 8         # berapa frame terakhir dipake buat nentuin "diem"
                          # (makin gede = makin toleran ke noise/kedip 1-2 frame,
                          #  tapi makin lambat ngerasain gerakan beneran)
MAX_BLUR = 41             # kekuatan blur maksimal (angka ganjil)

STEP_INTERVAL = 0.14      # jeda "patah" frame ngikutin wajah (detik)
STEP_MIN_MOVE = 10        # minimal geser (px) sebelum frame loncat

FRAME_MARGIN_X = 0.10     # margin frame di kiri-kanan wajah (makin kecil = frame makin ngepas)
FRAME_MARGIN_Y = 0.16     # margin frame di atas-bawah wajah

RECORD_DIR_NAME = "rekaman"   # folder output rekaman, relatif ke folder script
RECORD_FPS = 20.0             # fps file yang ditulis; frame-nya dipas-pasin ke jam
                              # dinding, jadi durasi video = durasi asli walau fps
                              # loop naik-turun
RECORD_AUDIO = True           # gabung lagu + suara cekrek ke hasil rekaman (butuh
                              # ffmpeg; kalo nggak ada, video tetep kesimpen tanpa audio)

# ketebalan bingkai: `side` (satuan dasar semua kartu) = rasio ini x sisi terpendek
# frame. Kecilin kalau mau bingkai makin tipis, gedein kalau mau tebel lagi.
FRAME_SIDE_RATIO = 0.018     # dulu 0.045 -> 0.026 -> segini; semua tema ikut nipis dari sini
FRAME_SIDE_MIN = 7           # batas bawah biar di resolusi kecil nggak ilang

# tema bingkai: tiap tema beda GAYA bingkai (bukan cuma warna) --
#   polaroid  = kartu instax putih krem, caption tulisan tangan
#   filmstrip = strip film 35mm gelap, lubang sprocket + teks amber ala pinggiran film
#   pastel    = kartu stiker bulat pink lembut, hiasan hati & bintang
#   minimal   = cuma garis rambut putih + label kecil, paling tipis
#   neon      = kurung siku ala viewfinder + garis neon tipis, tanpa bidang solid
#   ticket    = tiket bioskop: garis putus-putus + sobekan bulat di sisi, tipis
#   sketch    = sketsa pensil: garis goyang gambar tangan + sudut centang, tipis
# cream = warna dasar kartu, ink = warna teks caption,
# badge_locked/badge_active = warna lingkaran nomor wajah pas lock/masih fokus.
THEMES = [
    {"name": "Polaroid Klasik", "style": "polaroid",
     "cream": (236, 244, 248), "ink": (70, 65, 60),
     "badge_locked": (90, 235, 120), "badge_active": (0, 205, 255)},
    {"name": "Film Strip Retro", "style": "filmstrip",
     "cream": (26, 24, 22), "ink": (60, 190, 250),
     "badge_locked": (90, 235, 120), "badge_active": (60, 190, 250)},
    {"name": "Pink Lucu", "style": "pastel",
     "cream": (215, 195, 255), "ink": (150, 60, 235),
     "badge_locked": (200, 220, 255), "badge_active": (190, 130, 255)},
    {"name": "Minimal Tipis", "style": "minimal",
     "cream": (250, 250, 250), "ink": (245, 245, 245),
     "badge_locked": (90, 235, 120), "badge_active": (230, 230, 230)},
    {"name": "Neon Malam", "style": "neon",
     "cream": (255, 255, 255), "ink": (255, 255, 255),
     "badge_locked": (255, 255, 255), "badge_active": (225, 225, 225)},
    {"name": "Tiket Bioskop", "style": "ticket",
     "cream": (255, 255, 255), "ink": (255, 255, 255),
     "badge_locked": (255, 255, 255), "badge_active": (225, 225, 225)},
    {"name": "Sketsa Pensil", "style": "sketch",
     "cream": (255, 255, 255), "ink": (255, 255, 255),
     "badge_locked": (255, 255, 255), "badge_active": (225, 225, 225)},
]
# =================================================


# ---------- suara cekrek (digenerate sendiri) ----------
def _make_shutter_wav(path):
    sr = 44100
    rng = np.random.default_rng(7)

    def burst(dur, freq, noise_amt):
        n = int(sr * dur)
        t = np.arange(n) / sr
        tone = np.sin(2 * np.pi * freq * t)
        noise = rng.uniform(-1, 1, n)
        sig = (1 - noise_amt) * tone + noise_amt * noise
        return sig * np.exp(-t * 55)

    gap = np.zeros(int(sr * 0.055))
    click = np.concatenate([
        burst(0.030, 2600, 0.75),   # "ce-"
        gap,
        burst(0.050, 1400, 0.85),   # "-krek"
    ])
    click = (click / np.max(np.abs(click)) * 0.85 * 32767).astype(np.int16)

    with wave.open(path, "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(click.tobytes())


class Sound:
    def __init__(self):
        self.shutter = os.path.join(tempfile.gettempdir(), "fotokita_shutter.wav")
        _make_shutter_wav(self.shutter)

    def cekrek(self):
        if sys.platform == "darwin":
            subprocess.Popen(["afplay", self.shutter],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif sys.platform.startswith("linux"):
            subprocess.Popen(["aplay", "-q", self.shutter],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif sys.platform == "win32":
            import winsound
            winsound.PlaySound(self.shutter, winsound.SND_FILENAME | winsound.SND_ASYNC)


class Song:
    """Lagu mulai pas efek mulai, berhenti pas kamu gerak."""

    def __init__(self, path):
        if path and not os.path.isabs(path):
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), path)
        self.path = path if (path and os.path.exists(path)) else None
        if path and not self.path:
            print(f"Lagu nggak ketemu: {path}")
        self._playing = False
        self._proc = None

    def start(self):
        if not self.path or self._playing:
            return
        self._playing = True

        def loop():
            while self._playing:
                if sys.platform == "darwin":
                    cmd = ["afplay", self.path]
                elif sys.platform.startswith("linux"):
                    cmd = ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", self.path]
                else:
                    return
                self._proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                              stderr=subprocess.DEVNULL)
                self._proc.wait()

        threading.Thread(target=loop, daemon=True).start()

    @property
    def playing(self):
        return self._playing

    def stop(self):
        self._playing = False
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()


# ---------- deteksi & tracking banyak wajah ----------
class FaceTracker:
    """Ngedeteksi semua wajah. Frame-nya ngikutin dengan gaya 'patah-patah':
    loncat snap tiap STEP_INTERVAL, bukan geser mulus."""

    FACE_MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/face_detector/"
                      "blaze_face_short_range/float16/1/blaze_face_short_range.tflite")

    def __init__(self):
        self.backend = "haar"
        self.cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        # kalau ada mediapipe, pakai itu: box-nya presisi nempel di wajah
        try:
            import mediapipe as mp
            self._mp = mp
            model = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "blaze_face_short_range.tflite")
            if not os.path.exists(model):
                print("Download model wajah (sekali aja, kecil)...")
                import urllib.request
                urllib.request.urlretrieve(self.FACE_MODEL_URL, model)
            from mediapipe.tasks import python as mp_python
            from mediapipe.tasks.python import vision
            self._detector = vision.FaceDetector.create_from_options(
                vision.FaceDetectorOptions(
                    base_options=mp_python.BaseOptions(model_asset_path=model),
                    min_detection_confidence=0.5))
            self.backend = "mediapipe"
        except Exception:
            pass
        print(f"Deteksi wajah: {self.backend}")
        self.tracks = []   # {'target': box, 'shown': box, 'seen': t, 'step': t}
        self.last_boxes = []
        self._n = 0
        self._force_detect = True   # frame pertama WAJIB deteksi (jangan nunggu
                                    # giliran tiap-3-frame), biar bingkai nggak
                                    # sempet nge-flash pakai kotak fallback segede
                                    # layar sebelum posisi wajah ketemu

    def reset(self):
        self.tracks = []
        self.last_boxes = []
        self._force_detect = True

    def _detect_faces(self, small):
        """Balikin list (x, y, w, h) di koordinat gambar kecil."""
        if self.backend == "mediapipe":
            rgb = np.ascontiguousarray(cv2.cvtColor(small, cv2.COLOR_BGR2RGB))
            mp_img = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
            res = self._detector.detect(mp_img)
            out = []
            for det in res.detections:
                bb = det.bounding_box
                out.append((bb.origin_x, bb.origin_y, bb.width, bb.height))
            return out
        gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
        return list(self.cascade.detectMultiScale(
            gray, scaleFactor=1.08, minNeighbors=4, minSize=(30, 30)))

    @staticmethod
    def _center(b):
        return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)

    def update(self, frame, now):
        self._n += 1
        h, w = frame.shape[:2]

        if self._force_detect or self._n % 3 == 1:  # deteksi tiap 3 frame biar ringan
            self._force_detect = False
            scale = 320.0 / w
            small = cv2.resize(frame, (320, int(h * scale)))
            faces = self._detect_faces(small)

            for (x, y, fw, fh) in faces:
                mx, my = fw * FRAME_MARGIN_X, fh * FRAME_MARGIN_Y
                nb = (int((x - mx) / scale), int((y - my) / scale),
                      int((x + fw + mx) / scale), int((y + fh + my) / scale))
                nb = (max(0, nb[0]), max(0, nb[1]), min(w, nb[2]), min(h, nb[3]))

                # cocokin ke track terdekat
                cx, cy = self._center(nb)
                best, best_d = None, 1e9
                for tr in self.tracks:
                    tx, ty = self._center(tr["target"])
                    d = abs(cx - tx) + abs(cy - ty)
                    if d < best_d:
                        best, best_d = tr, d
                if best is not None and best_d < w * 0.18:
                    best["target"] = nb
                    best["seen"] = now
                else:
                    self.tracks.append({"target": nb, "shown": nb,
                                        "seen": now, "step": now})

        # buang track yang wajahnya udah lama banget ilang
        self.tracks = [t for t in self.tracks if now - t["seen"] < 1.5]

        # gerak patah-patah: snap ke posisi baru tiap STEP_INTERVAL
        for tr in self.tracks:
            if now - tr["step"] >= STEP_INTERVAL:
                diff = max(abs(a - b) for a, b in zip(tr["shown"], tr["target"]))
                if diff >= STEP_MIN_MOVE:
                    tr["shown"] = tr["target"]
                    tr["step"] = now

        boxes = [tr["shown"] for tr in self.tracks]
        if boxes:
            self.last_boxes = boxes
        elif self.last_boxes:
            boxes = self.last_boxes      # deteksi ke-skip sebentar? tahan posisi terakhir
        else:                            # belum pernah ada wajah: area tengah
            mx, my = int(w * 0.16), int(h * 0.16)
            boxes = [(mx, my, w - mx, h - my)]
        return boxes


# ---------- deteksi gesture tangan (peace, love, dll) ----------
class HandGestures:
    """Butuh: pip install mediapipe. Kalau nggak ada, fitur ini otomatis mati."""

    MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
                 "hand_landmarker/float16/1/hand_landmarker.task")

    def __init__(self):
        self.ok = False
        self.backend = None
        try:
            import mediapipe as mp
            self._mp = mp
            mpver = getattr(mp, "__version__", "?")

            # 1) coba API lama (mediapipe <= 0.10.x lama)
            try:
                self._hands = mp.solutions.hands.Hands(
                    max_num_hands=2, model_complexity=0,
                    min_detection_confidence=0.5, min_tracking_confidence=0.4)
                self.backend = "legacy"
            except Exception:
                pass

            # 2) API baru (Tasks) buat mediapipe versi baru / python 3.13+
            if self.backend is None:
                model = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     "hand_landmarker.task")
                if not os.path.exists(model):
                    print("Download model gesture (sekali aja, ~8MB)...")
                    import urllib.request
                    urllib.request.urlretrieve(self.MODEL_URL, model)
                    print("Model tersimpan:", model)
                from mediapipe.tasks import python as mp_python
                from mediapipe.tasks.python import vision
                self._landmarker = vision.HandLandmarker.create_from_options(
                    vision.HandLandmarkerOptions(
                        base_options=mp_python.BaseOptions(model_asset_path=model),
                        num_hands=2,
                        min_hand_detection_confidence=0.5))
                self.backend = "tasks"

            self.ok = True
            self.status = f"GESTURE AKTIF ({self.backend}, mediapipe {mpver})"
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.status = f"GESTURE MATI: {type(e).__name__}"
        print(self.status)
        self._n = 0
        self.found = []       # list of (nama_gesture, (x, y))
        self.hand_seen = False  # ada tangan kedetek (walau gesturenya belum dikenal)

    def _detect(self, rgb):
        """Balikin list landmark per tangan, apapun backend-nya."""
        if self.backend == "legacy":
            res = self._hands.process(rgb)
            return [lm.landmark for lm in (res.multi_hand_landmarks or [])]
        mp_img = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
        res = self._landmarker.detect(mp_img)
        return list(res.hand_landmarks or [])

    def update(self, frame):
        if not self.ok:
            return []
        self._n += 1
        if self._n % 3:                 # proses tiap 3 frame biar ringan
            return self.found
        h, w = frame.shape[:2]
        small = cv2.resize(frame, (400, int(h * 400.0 / w)))
        rgb = np.ascontiguousarray(cv2.cvtColor(small, cv2.COLOR_BGR2RGB))
        all_hands = self._detect(rgb)

        out = []
        self.hand_seen = bool(all_hands)
        for p in all_hands:

            def up(tip, pip):
                return p[tip].y < p[pip].y - 0.01

            idx, mid = up(8, 6), up(12, 10)
            ring, pky = up(16, 14), up(20, 18)
            thumb_up = p[4].y < p[3].y - 0.02

            if idx and mid and not ring and not pky:
                name = "PEACE"
            elif idx and pky and not mid and not ring:
                name = "LOVE"
            elif idx and mid and ring and pky:
                name = "HAI"
            elif thumb_up and not (idx or mid or ring or pky):
                name = "MANTAP"
            else:
                continue
            pos = (int(p[9].x * w), int(p[9].y * h))  # tengah telapak
            out.append((name, pos))
        self.found = out
        return out


class EmojiBank:
    """Render emoji beneran pakai font emoji bawaan Mac (butuh: pip install pillow)."""

    CHARS = ["✌️", "✨", "❤️", "💖", "👋", "🎉", "👍", "⭐"]
    FONT_PATHS = [
        "/System/Library/Fonts/Apple Color Emoji.ttc",                  # macOS
        "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",            # linux
        "C:/Windows/Fonts/seguiemj.ttf",                                # windows
    ]

    def __init__(self):
        self.sprites = {}
        self.ok = False
        try:
            from PIL import Image, ImageDraw, ImageFont
            font = None
            for path in self.FONT_PATHS:
                if os.path.exists(path):
                    for size in (96, 128, 109, 64):  # font emoji cuma punya ukuran tertentu
                        try:
                            font = ImageFont.truetype(path, size)
                            break
                        except Exception:
                            continue
                    if font:
                        break
            if font is None:
                raise FileNotFoundError("font emoji nggak ketemu")
            for ch in self.CHARS:
                img = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
                ImageDraw.Draw(img).text((10, 10), ch, font=font, embedded_color=True)
                arr = np.array(img)
                ys, xs = np.where(arr[..., 3] > 8)
                if len(xs) == 0:
                    continue
                self.sprites[ch] = arr[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
            self.ok = len(self.sprites) > 0
        except Exception as e:
            print(f"Emoji nggak aktif ({e}) -> pakai gambar biasa. Coba: pip install pillow")

    def blit(self, img, ch, x, y, size, opacity=1.0):
        spr = self.sprites.get(ch)
        if spr is None or size < 8 or opacity <= 0.01:
            return
        sh = max(8, int(size * spr.shape[0] / spr.shape[1]))
        s = cv2.resize(spr, (size, sh), interpolation=cv2.INTER_AREA)
        h, w = img.shape[:2]
        x0, y0 = x - size // 2, y - sh // 2
        # clipping ke dalam layar
        sx0, sy0 = max(0, -x0), max(0, -y0)
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(w, x0 + s.shape[1] - sx0), min(h, y0 + s.shape[0] - sy0)
        if x1 <= x0 or y1 <= y0:
            return
        s = s[sy0:sy0 + (y1 - y0), sx0:sx0 + (x1 - x0)]
        alpha = s[..., 3:4].astype(np.float32) / 255.0 * min(1.0, opacity)
        bgr = s[..., [2, 1, 0]].astype(np.float32)
        roi = img[y0:y1, x0:x1].astype(np.float32)
        img[y0:y1, x0:x1] = (alpha * bgr + (1 - alpha) * roi).astype(np.uint8)


def _draw_heart(img, x, y, s, color, thickness=-1):
    r = max(2, s // 2)
    cv2.circle(img, (x - r, y), r, color, thickness, cv2.LINE_AA)
    cv2.circle(img, (x + r, y), r, color, thickness, cv2.LINE_AA)
    pts = np.array([[x - 2 * r, y + r // 3], [x + 2 * r, y + r // 3],
                    [x, y + int(2.3 * r)]], np.int32)
    if thickness < 0:
        cv2.fillPoly(img, [pts], color, cv2.LINE_AA)
    else:
        cv2.polylines(img, [pts], True, color, thickness, cv2.LINE_AA)


class Effects:
    """Efek khusus tiap gesture:
    LOVE   = hujan hati melayang + hati gede pulsing di tangan
    PEACE  = bintang twinkle + percikan kembang api + ring ripple
    HAI    = confetti warna-warni jatuh dari atas layar
    MANTAP = burst bintang emas + layar goyang dikit
    """

    GESTURE_EMOJI = {
        "PEACE":  ["✌️", "✨"],
        "LOVE":   ["❤️", "💖"],
        "HAI":    ["👋", "🎉"],
        "MANTAP": ["👍", "⭐"],
    }

    def __init__(self, emoji=None):
        self.particles = []
        self._last = {}
        self._rng = np.random.default_rng()
        self.auras = {}          # name -> (pos, until)
        self.shake_until = 0.0
        self.emoji = emoji

    def trigger(self, name, pos, now, shape):
        h, w = shape[:2]
        if now - self._last.get(name, 0) < 0.28:
            return
        self._last[name] = now
        R = self._rng
        P = self.particles

        # emoji naik dari bawah layar, makin ke tengah makin pudar
        if self.emoji and self.emoji.ok:
            chars = self.GESTURE_EMOJI[name]
            P.append(dict(kind="emoji",
                          char=chars[int(R.integers(len(chars)))],
                          color=None,
                          x=pos[0] + float(R.uniform(-70, 70)),
                          y=float(h + 15),
                          vx=0.0, vy=float(R.uniform(-190, -130)),
                          size=int(R.integers(28, 46)), born=now, life=6.0,
                          phase=float(R.uniform(0, 6.28)), sway=float(R.uniform(10, 26))))
            return  # emoji aktif = cukup emoji aja, nggak usah partikel tambahan

        if name == "LOVE":
            for _ in range(2):
                P.append(dict(kind="heart",
                              color=(int(R.integers(60, 160)), int(R.integers(60, 130)), 255),
                              x=pos[0] + float(R.uniform(-45, 45)),
                              y=pos[1] + float(R.uniform(-25, 10)),
                              vx=0.0, vy=float(R.uniform(-150, -70)),
                              size=int(R.integers(9, 19)), born=now, life=1.6,
                              phase=float(R.uniform(0, 6.28)), sway=float(R.uniform(10, 24))))

        elif name == "PEACE":
            for _ in range(2):
                P.append(dict(kind="star",
                              color=(int(R.integers(120, 256)), 240, int(R.integers(80, 256))),
                              x=pos[0] + float(R.uniform(-35, 35)),
                              y=pos[1] + float(R.uniform(-25, 15)),
                              vx=float(R.uniform(-40, 40)), vy=float(R.uniform(-110, -40)),
                              size=int(R.integers(6, 11)), born=now, life=1.1,
                              phase=float(R.uniform(0, 6.28)), sway=0.0))

        elif name == "HAI":
            pass  # cukup emoji / label aja, tanpa confetti

        elif name == "MANTAP":
            if now - self._last.get("_burst", 0) > 0.8:
                self._last["_burst"] = now
                for i in range(6):  # burst emas kecil
                    ang = i / 6 * 6.283
                    P.append(dict(kind="star", color=(0, 215, 255),
                                  x=float(pos[0]), y=float(pos[1]),
                                  vx=float(np.cos(ang)) * 130,
                                  vy=float(np.sin(ang)) * 130 - 30,
                                  size=int(R.integers(7, 12)), born=now, life=0.9,
                                  phase=float(R.uniform(0, 6.28)), sway=0.0))

    def draw(self, img, now):
        h, w = img.shape[:2]
        alive = []
        for pt in self.particles:
            age = now - pt["born"]
            if age > pt["life"]:
                continue
            k = 1.0 - age / pt["life"]
            x = int(pt["x"] + pt["vx"] * age + pt["sway"] * np.sin(age * 5 + pt["phase"]))
            y = int(pt["y"] + pt["vy"] * age
                    + (60 if pt["kind"] == "confetti" else
                       0 if pt["kind"] == "emoji" else 25) * age * age)

            if pt["kind"] == "emoji":
                # opacity dari posisi: bawah = jelas, makin ke tengah makin ilang
                op = (y - h * 0.42) / (h * 0.58)
                if op <= 0.01:
                    continue  # udah nyampe tengah -> ilang
                self.emoji.blit(img, pt["char"], x, y, pt["size"], op)
            elif pt["kind"] == "heart":
                _draw_heart(img, x, y, max(3, int(pt["size"] * k)), pt["color"])
            elif pt["kind"] == "star":
                tw = 0.7 + 0.3 * np.sin(age * 14 + pt["phase"])   # kelap-kelip
                s = max(4, int(pt["size"] * k * tw * 2))
                cv2.drawMarker(img, (x, y), pt["color"], cv2.MARKER_STAR, s, 2)
            elif pt["kind"] == "spark":
                nx = int(x + pt["vx"] * 0.035)
                ny = int(y + pt["vy"] * 0.035)
                cv2.line(img, (x, y), (nx, ny), pt["color"], 1, cv2.LINE_AA)
            else:  # confetti: kotak kecil muter-muter
                a = age * 7 + pt["phase"]
                s = pt["size"]
                c, sn = np.cos(a) * s, np.sin(a) * s
                sq = np.array([[x + c, y + sn], [x - sn, y + c],
                               [x - c, y - sn], [x + sn, y - c]], np.int32)
                cv2.fillPoly(img, [sq], pt["color"], cv2.LINE_AA)
            alive.append(pt)
        self.particles = alive
        return img


# ---------- gambar frame foto ----------
def _frame_side(h, w):
    """Satuan tebal bingkai buat frame ukuran h x w. Satu-satunya sumber angka
    ini, biar preview di menu setup persis sama tebalnya kayak pas sesi jalan."""
    return max(FRAME_SIDE_MIN, int(min(h, w) * FRAME_SIDE_RATIO))


def _rounded_rect(img, pt1, pt2, color, radius, thickness=-1):
    """Rectangle sudut membulat (isi penuh kalo thickness=-1, outline kalo > 0)."""
    x1, y1 = pt1
    x2, y2 = pt2
    r = max(0, min(radius, (x2 - x1) // 2, (y2 - y1) // 2))
    if thickness < 0:
        cv2.rectangle(img, (x1 + r, y1), (x2 - r, y2), color, -1, cv2.LINE_AA)
        cv2.rectangle(img, (x1, y1 + r), (x2, y2 - r), color, -1, cv2.LINE_AA)
        for cx, cy in [(x1 + r, y1 + r), (x2 - r, y1 + r),
                       (x1 + r, y2 - r), (x2 - r, y2 - r)]:
            cv2.circle(img, (cx, cy), r, color, -1, cv2.LINE_AA)
    else:
        cv2.line(img, (x1 + r, y1), (x2 - r, y1), color, thickness, cv2.LINE_AA)
        cv2.line(img, (x1 + r, y2), (x2 - r, y2), color, thickness, cv2.LINE_AA)
        cv2.line(img, (x1, y1 + r), (x1, y2 - r), color, thickness, cv2.LINE_AA)
        cv2.line(img, (x2, y1 + r), (x2, y2 - r), color, thickness, cv2.LINE_AA)
        for cx, cy, a1, a2 in [(x1 + r, y1 + r, 180, 270), (x2 - r, y1 + r, 270, 360),
                               (x1 + r, y2 - r, 90, 180), (x2 - r, y2 - r, 0, 90)]:
            cv2.ellipse(img, (cx, cy), (r, r), 0, a1, a2, color, thickness, cv2.LINE_AA)


def _drop_shadow(overlay, ox1, oy1, ox2, oy2, radius, off, alpha):
    """Shadow di bawah-kanan kartu biar keliatan ngambang di atas background."""
    h, w = overlay.shape[:2]
    layer = overlay.copy()
    _rounded_rect(layer, (min(w, ox1 + off), min(h, oy1 + off)),
                  (min(w, ox2 + off), min(h, oy2 + off)), (5, 5, 5), radius)
    cv2.addWeighted(layer, 0.4 * alpha, overlay, 1 - 0.4 * alpha, 0, dst=overlay)


def _develop_photo(overlay, img, x1, y1, x2, y2, ease):
    """'Foto' di dalam kartu berkembang pelan dari putih pudar ke gambar asli."""
    h, w = img.shape[:2]
    ix1, iy1, ix2, iy2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
    if ix2 <= ix1 or iy2 <= iy1:
        return
    photo = img[iy1:iy2, ix1:ix2].astype(np.float32)
    blank = np.full_like(photo, 232.0)
    develop = min(1.0, ease * 1.25)
    overlay[iy1:iy2, ix1:ix2] = (develop * photo + (1 - develop) * blank).astype(np.uint8)


def _face_badge(overlay, bx, by, side, theme, locked, tag):
    """Lingkaran nomor wajah kecil di pojok kartu (buat multi-wajah)."""
    r = max(11, int(side * 0.6))
    cv2.circle(overlay, (bx, by), r,
               theme["badge_locked"] if locked else theme["badge_active"], -1, cv2.LINE_AA)
    sc = max(0.45, r * 0.045)
    (tw2, th2), _ = cv2.getTextSize(tag, cv2.FONT_HERSHEY_DUPLEX, sc, 1)
    cv2.putText(overlay, tag, (bx - tw2 // 2, by + th2 // 2),
                cv2.FONT_HERSHEY_DUPLEX, sc, (15, 15, 15), 1, cv2.LINE_AA)


def _card_polaroid(overlay, img, box, theme, locked, now, side, alpha, ease, i, n_faces):
    """Kartu instax: bingkai krem tebal + strip caption bawah + tulisan tangan."""
    h, w = overlay.shape[:2]
    x1, y1, x2, y2 = box
    bottom = int(side * 2.1)
    ox1, oy1 = max(0, x1 - side), max(0, y1 - side)
    ox2, oy2 = min(w, x2 + side), min(h, y2 + bottom)

    _drop_shadow(overlay, ox1, oy1, ox2, oy2, side, max(6, side // 2), alpha)
    _rounded_rect(overlay, (ox1, oy1), (ox2, oy2), theme["cream"], side)
    _develop_photo(overlay, img, x1, y1, x2, y2, ease)

    # caption tulisan tangan di strip bawah kartu
    cap_scale = max(0.55, min(1.15, side * 0.032))
    cap = "cekrek!" if locked else "diem" + "." * (1 + int(now * 2.5) % 3)
    (ctw, _), _ = cv2.getTextSize(cap, cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, cap_scale, 2)
    cv2.putText(overlay, cap, ((ox1 + ox2) // 2 - ctw // 2, min(h - 6, oy2 - bottom // 3)),
                cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, cap_scale, theme["ink"], 2, cv2.LINE_AA)

    if n_faces > 1:
        badge_r = max(11, int(side * 0.6))
        _face_badge(overlay, ox1 + side + badge_r - 4, oy1 + side + badge_r - 4,
                    side, theme, locked, str(i + 1))


def _card_filmstrip(overlay, img, box, theme, locked, now, side, alpha, ease, i, n_faces):
    """Strip film 35mm: bingkai charcoal gelap, lubang sprocket di strip atas-bawah,
    teks amber ala kode pinggiran rol film. Nomor wajah nyatu di label ('02A')."""
    h, w = overlay.shape[:2]
    x1, y1, x2, y2 = box
    strip = int(side * 1.4)                 # strip sprocket atas & bawah
    edge = max(3, int(side * 0.32))         # sisi kiri/kanan tipis
    ox1, oy1 = max(0, x1 - edge), max(0, y1 - strip)
    ox2, oy2 = min(w, x2 + edge), min(h, y2 + strip)

    _drop_shadow(overlay, ox1, oy1, ox2, oy2, 6, max(6, side // 2), alpha)
    _rounded_rect(overlay, (ox1, oy1), (ox2, oy2), theme["cream"], 6)
    _develop_photo(overlay, img, x1, y1, x2, y2, ease)

    cy_top = (oy1 + y1) // 2                # tengah strip atas
    cy_bot = (y2 + oy2) // 2                # tengah strip bawah

    # teks amber pendek ala kode pinggiran rol film: label kiri-atas, caption
    # tengah-bawah -- sengaja singkat biar lubang sprocket tetep kebagian tempat
    txt_scale = max(0.38, min(0.6, side * 0.019))
    label = f"FK-400  {i + 1:02d}A"
    (lw, lth), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, txt_scale, 1)
    cv2.putText(overlay, label, (ox1 + 8, cy_top + lth // 2),
                cv2.FONT_HERSHEY_SIMPLEX, txt_scale, theme["ink"], 1, cv2.LINE_AA)

    cap = "CEKREK!" if locked else "DIEM" + "." * (1 + int(now * 2.5) % 3)
    (ctw, cth), _ = cv2.getTextSize(cap, cv2.FONT_HERSHEY_SIMPLEX, txt_scale, 1)
    cx = (ox1 + ox2) // 2
    cv2.putText(overlay, cap, (cx - ctw // 2, cy_bot + cth // 2),
                cv2.FONT_HERSHEY_SIMPLEX, txt_scale, theme["ink"], 1, cv2.LINE_AA)

    # lubang sprocket ngisi sisa strip (skip yang nabrak teks)
    hole_w = max(8, int(strip * 0.3))
    hole_h = max(6, int(hole_w * 0.75))
    gap = int(hole_w * 1.9)
    if oy2 - oy1 > hole_h * 3:
        for x0 in range(ox1 + gap // 2, ox2 - hole_w - 4, gap):
            hcx = x0 + hole_w // 2
            for cy, clear_x, clear_w in ((cy_top, ox1 + 8 + lw // 2, lw),
                                         (cy_bot, cx, ctw)):
                if abs(hcx - clear_x) < clear_w // 2 + int(hole_w * 0.8):
                    continue
                _rounded_rect(overlay, (x0, cy - hole_h // 2),
                              (x0 + hole_w, cy + hole_h // 2), (235, 240, 245), 3)


def _card_pastel(overlay, img, box, theme, locked, now, side, alpha, ease, i, n_faces):
    """Kartu stiker pastel: sudut ekstra bulat, garis dalam putih, hiasan hati
    di pojok atas + bintang kelap-kelip & hati nemenin caption di bawah."""
    h, w = overlay.shape[:2]
    x1, y1, x2, y2 = box
    pad = int(side * 0.6)
    bottom = int(side * 1.8)
    r = int(side * 1.6)
    ox1, oy1 = max(0, x1 - pad), max(0, y1 - pad)
    ox2, oy2 = min(w, x2 + pad), min(h, y2 + bottom)

    _drop_shadow(overlay, ox1, oy1, ox2, oy2, r, max(6, side // 2), alpha)
    _rounded_rect(overlay, (ox1, oy1), (ox2, oy2), theme["cream"], r)

    # garis dalam putih tipis biar kaya stiker
    m = max(5, pad // 2)
    _rounded_rect(overlay, (ox1 + m, oy1 + m), (ox2 - m, oy2 - m),
                  (255, 255, 255), max(4, r - m), 2)
    _develop_photo(overlay, img, x1, y1, x2, y2, ease)

    pink = (147, 60, 255)   # hot pink biar hiasannya pop di kartu baby pink
    hs = max(4, side // 3)

    # hati kecil di dua pojok atas
    _draw_heart(overlay, ox1 + pad, oy1 + m, hs, pink)
    _draw_heart(overlay, ox2 - pad, oy1 + m, hs, pink)

    # caption tulisan tangan + hati di kanan & bintang kelap-kelip di kiri
    cap_scale = max(0.55, min(1.1, side * 0.03))
    cap = "cute!" if locked else "diem" + "." * (1 + int(now * 2.5) % 3)
    (ctw, _), _ = cv2.getTextSize(cap, cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, cap_scale, 2)
    cap_cx = (ox1 + ox2) // 2
    cap_y = min(h - 6, oy2 - int(bottom * 0.45))
    cv2.putText(overlay, cap, (cap_cx - ctw // 2, cap_y),
                cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, cap_scale, theme["ink"], 2, cv2.LINE_AA)
    _draw_heart(overlay, cap_cx + ctw // 2 + hs * 2, cap_y - hs, hs, pink)
    tw_ = 0.75 + 0.25 * np.sin(now * 4)
    cv2.drawMarker(overlay, (cap_cx - ctw // 2 - hs * 2, cap_y - hs), (255, 255, 255),
                   cv2.MARKER_STAR, max(8, int(side * 0.7 * tw_)), 2)

    if n_faces > 1:
        badge_r = max(11, int(side * 0.6))
        _face_badge(overlay, ox1 + pad + badge_r - 2, oy1 + pad + badge_r - 2,
                    side, theme, locked, str(i + 1))


def _card_minimal(overlay, img, box, theme, locked, now, side, alpha, ease, i, n_faces):
    """Paling tipis: nggak ada bidang solid sama sekali -- cuma garis rambut
    (1-2 px) ngelilingin wajah + label kecil di bawah garis."""
    h, w = overlay.shape[:2]
    x1, y1, x2, y2 = box
    pad = max(4, int(side * 0.55))
    ox1, oy1 = max(0, x1 - pad), max(0, y1 - pad)
    ox2, oy2 = min(w, x2 + pad), min(h, y2 + pad)

    # fotonya dulu (biar wajah tajem), baru garisnya di atas
    _develop_photo(overlay, img, x1, y1, x2, y2, ease)

    line = 2 if locked else 1
    _rounded_rect(overlay, (ox1, oy1), (ox2, oy2), theme["cream"],
                  max(3, side // 2), line)

    cap = "cekrek" if locked else "diem" + "." * (1 + int(now * 2.5) % 3)
    if n_faces > 1:
        cap = f"{i + 1} - {cap}"
    cap_scale = max(0.34, min(0.52, side * 0.022))
    (ctw, cth), _ = cv2.getTextSize(cap, cv2.FONT_HERSHEY_SIMPLEX, cap_scale, 1)
    cy = min(h - 4, oy2 + cth + 6)
    _put_text_outline(overlay, cap, ((ox1 + ox2) // 2 - ctw // 2, cy),
                      cap_scale, theme["ink"], 1)


def _card_neon(overlay, img, box, theme, locked, now, side, alpha, ease, i, n_faces):
    """Kurung siku ala viewfinder kamera + garis neon tipis. Nggak nutup wajah,
    warnanya kedip pelan pas belum lock dan diem terang pas udah lock."""
    h, w = overlay.shape[:2]
    x1, y1, x2, y2 = box
    pad = max(4, int(side * 0.7))
    ox1, oy1 = max(0, x1 - pad), max(0, y1 - pad)
    ox2, oy2 = min(w, x2 + pad), min(h, y2 + pad)

    _develop_photo(overlay, img, x1, y1, x2, y2, ease)

    col = theme["badge_locked"] if locked else theme["badge_active"]
    pulse = 1.0 if locked else 0.55 + 0.45 * float(np.sin(now * 6.0))
    glow = tuple(int(c * 0.45) for c in col)
    seg = max(8, int(min(ox2 - ox1, oy2 - oy1) * 0.24))   # panjang tiap kaki siku
    line = 2 if locked else 1

    corners = [(ox1, oy1, 1, 1), (ox2, oy1, -1, 1),
               (ox1, oy2, 1, -1), (ox2, oy2, -1, -1)]
    for thick, c in ((line + 2, glow), (line, col)):      # glow dulu, baru garis inti
        for cx, cy, sx, sy in corners:
            cv2.line(overlay, (cx, cy), (cx + sx * seg, cy), c, thick, cv2.LINE_AA)
            cv2.line(overlay, (cx, cy), (cx, cy + sy * seg), c, thick, cv2.LINE_AA)

    # garis scan tipis yang jalan naik-turun di dalam kurung (cuma pas belum lock)
    if not locked and oy2 - oy1 > 8:
        sy = int(oy1 + (oy2 - oy1) * (0.5 + 0.5 * float(np.sin(now * 2.2))))
        cv2.line(overlay, (ox1 + seg // 2, sy), (ox2 - seg // 2, sy),
                 tuple(int(c * pulse) for c in glow), 1, cv2.LINE_AA)

    cap = "LOCKED" if locked else "FOCUS"
    if n_faces > 1:
        cap = f"{cap} {i + 1:02d}"
    cap_scale = max(0.34, min(0.52, side * 0.022))
    (ctw, cth), _ = cv2.getTextSize(cap, cv2.FONT_HERSHEY_SIMPLEX, cap_scale, 1)
    _put_text_outline(overlay, cap, ((ox1 + ox2) // 2 - ctw // 2,
                                     min(h - 4, oy2 + cth + 6)),
                      cap_scale, col, 1)


def _dashed_line(img, p1, p2, color, thick, dash=6, gap=5):
    """Garis putus-putus lurus dari p1 ke p2."""
    (x1, y1), (x2, y2) = p1, p2
    dist = int(np.hypot(x2 - x1, y2 - y1))
    if dist <= 0:
        return
    for s in range(0, dist, dash + gap):
        e = min(dist, s + dash)
        a = (int(x1 + (x2 - x1) * s / dist), int(y1 + (y2 - y1) * s / dist))
        b = (int(x1 + (x2 - x1) * e / dist), int(y1 + (y2 - y1) * e / dist))
        cv2.line(img, a, b, color, thick, cv2.LINE_AA)


def _card_ticket(overlay, img, box, theme, locked, now, side, alpha, ease, i, n_faces):
    """Tiket bioskop: garis putus-putus keliling wajah, sobekan bulat di sisi
    kiri-kanan, sama strip stub tipis di bawah. Nggak ada bidang solid."""
    h, w = overlay.shape[:2]
    x1, y1, x2, y2 = box
    pad = max(4, int(side * 0.7))
    stub = int(side * 1.5)                  # strip bawah buat teks tiket
    ox1, oy1 = max(0, x1 - pad), max(0, y1 - pad)
    ox2, oy2 = min(w, x2 + pad), min(h, y2 + stub)

    _develop_photo(overlay, img, x1, y1, x2, y2, ease)

    col = theme["badge_locked"] if locked else theme["cream"]
    line = 2 if locked else 1
    dash = max(5, int(side * 0.55))

    for a, b in (((ox1, oy1), (ox2, oy1)), ((ox1, oy2), (ox2, oy2)),
                 ((ox1, oy1), (ox1, oy2)), ((ox2, oy1), (ox2, oy2))):
        _dashed_line(overlay, a, b, col, line, dash, max(4, dash - 2))

    # sobekan setengah lingkaran di tengah sisi kiri & kanan (khas tiket)
    notch = max(3, int(side * 0.55))
    cy = (oy1 + y2) // 2
    for cx in (ox1, ox2):
        cv2.circle(overlay, (cx, cy), notch, (18, 16, 14), -1, cv2.LINE_AA)
        cv2.circle(overlay, (cx, cy), notch, col, 1, cv2.LINE_AA)

    # garis pemisah stub + teks tiket
    _dashed_line(overlay, (ox1 + notch, y2 + 2), (ox2 - notch, y2 + 2),
                 col, 1, max(3, dash // 2), 4)

    cap = "ADMIT ONE" if locked else "SIAP" + "." * (1 + int(now * 2.5) % 3)
    if n_faces > 1:
        cap = f"{cap}  No.{i + 1:02d}"
    cap_scale = max(0.32, min(0.5, side * 0.021))
    (ctw, cth), _ = cv2.getTextSize(cap, cv2.FONT_HERSHEY_SIMPLEX, cap_scale, 1)
    _put_text_outline(overlay, cap, ((ox1 + ox2) // 2 - ctw // 2,
                                     min(h - 4, y2 + (stub + cth) // 2 + 2)),
                      cap_scale, theme["ink"], 1)


def _card_sketch(overlay, img, box, theme, locked, now, side, alpha, ease, i, n_faces):
    """Sketsa pensil: dua garis goyang gambar-tangan ngelilingin wajah, goyangnya
    di-refresh ~8x/detik biar kaya animasi coretan. Sudutnya dikasih centang."""
    h, w = overlay.shape[:2]
    x1, y1, x2, y2 = box
    pad = max(4, int(side * 0.6))
    ox1, oy1 = max(0, x1 - pad), max(0, y1 - pad)
    ox2, oy2 = min(w, x2 + pad), min(h, y2 + pad)

    _develop_photo(overlay, img, x1, y1, x2, y2, ease)

    col = theme["badge_locked"] if locked else theme["cream"]
    jitter = max(2, int(side * 0.35))
    # seed dari waktu yang di-quantize -> goyangnya loncat pelan, bukan gemetar tiap frame
    rng = np.random.default_rng(int(now * 8) * 31 + i)

    def wobbly(a, b, thick, segs=5):
        (ax, ay), (bx, by) = a, b
        pts = [(ax, ay)]
        for s in range(1, segs):
            t = s / segs
            px = ax + (bx - ax) * t + rng.integers(-jitter, jitter + 1)
            py = ay + (by - ay) * t + rng.integers(-jitter, jitter + 1)
            pts.append((int(px), int(py)))
        pts.append((bx, by))
        for p, q in zip(pts, pts[1:]):
            cv2.line(overlay, p, q, col, thick, cv2.LINE_AA)

    line = 2 if locked else 1
    for off in (0, max(2, side // 3)):      # dua coretan, kaya digambar 2x
        a1, b1 = (ox1 - off, oy1 - off), (ox2 + off, oy1 - off)
        a2, b2 = (ox1 - off, oy2 + off), (ox2 + off, oy2 + off)
        wobbly(a1, b1, line)
        wobbly(a2, b2, line)
        wobbly((ox1 - off, oy1 - off), (ox1 - off, oy2 + off), line)
        wobbly((ox2 + off, oy1 - off), (ox2 + off, oy2 + off), line)

    # centang kecil di tiap sudut, ala tanda potong di kertas sketsa
    tick = max(4, int(side * 0.8))
    for cx, cy, sx, sy in ((ox1, oy1, 1, 1), (ox2, oy1, -1, 1),
                           (ox1, oy2, 1, -1), (ox2, oy2, -1, -1)):
        cv2.line(overlay, (cx, cy), (cx + sx * tick, cy + sy * tick), col, line, cv2.LINE_AA)

    cap = "sip!" if locked else "diem" + "." * (1 + int(now * 2.5) % 3)
    if n_faces > 1:
        cap = f"{i + 1}. {cap}"
    cap_scale = max(0.42, min(0.72, side * 0.028))
    (ctw, cth), _ = cv2.getTextSize(cap, cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, cap_scale, 1)
    cap_org = ((ox1 + ox2) // 2 - ctw // 2, min(h - 4, oy2 + cth + 8))
    cv2.putText(overlay, cap, cap_org, cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, cap_scale,
                (0, 0, 0), 3, cv2.LINE_AA)
    cv2.putText(overlay, cap, cap_org, cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, cap_scale,
                theme["ink"], 1, cv2.LINE_AA)


def draw_photo_frames(img, progress, boxes, theme):
    """Bingkai foto buat tiap wajah, GAYA-nya ngikutin tema:
    polaroid (kartu instax) / filmstrip (film 35mm) / pastel (kartu stiker).
    Semuanya ngambang dengan shadow di atas background ter-vignette, dan
    'foto'-nya berkembang (develop) pelan dari putih pudar ke gambar tajam.
    progress 0..1. theme = dict dari THEMES."""
    now = time.time()
    ease = progress * progress * (3 - 2 * progress)   # smoothstep
    zoom = 1.0 + 0.35 * (1 - ease)                    # kartu nyempit ngunci ke wajah
    alpha = min(1.0, progress * 1.8)
    locked = progress >= 1.0
    h, w = img.shape[:2]

    # napas halus pas udah lock, biar nggak kaku statis
    breathe = (0.03 * np.sin(now * 3.2)) if locked else 0.0

    # posisi box (area foto, di dalam bingkai) setelah animasi zoom
    zboxes = []
    for (x1, y1, x2, y2) in boxes:
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        hw = (x2 - x1) / 2 * (zoom + breathe)
        hh = (y2 - y1) / 2 * (zoom + breathe)
        zboxes.append((max(0, int(cx - hw)), max(0, int(cy - hh)),
                       min(w, int(cx + hw)), min(h, int(cy + hh))))

    # vignette lembut biar kartunya menonjol dari background
    overlay = (img.astype(np.float32) * (1.0 - 0.45 * ease)).astype(np.uint8)

    side = _frame_side(h, w)
    card = {"filmstrip": _card_filmstrip, "pastel": _card_pastel,
            "minimal": _card_minimal, "neon": _card_neon,
            "ticket": _card_ticket, "sketch": _card_sketch}.get(
        theme.get("style"), _card_polaroid)
    for i, box in enumerate(zboxes):
        card(overlay, img, box, theme, locked, now, side, alpha, ease, i, len(zboxes))

    return cv2.addWeighted(overlay, alpha, img, 1 - alpha, 0)


def apply_blur(frame, progress):
    """Blur seluruh frame (termasuk wajah), makin diem makin blur."""
    k = int(3 + progress * (MAX_BLUR - 3))
    if k % 2 == 0:
        k += 1
    return cv2.GaussianBlur(frame, (k, k), 0)


def put_label(frame, text):
    h, w = frame.shape[:2]
    size = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.8, 2)[0]
    x = (w - size[0]) // 2
    cv2.putText(frame, text, (x, h - 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                (0, 0, 0), 4, cv2.LINE_AA)
    cv2.putText(frame, text, (x, h - 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                (255, 255, 255), 2, cv2.LINE_AA)


def _put_text_outline(img, text, org, scale, color, thick=1):
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0),
                thick + 2, cv2.LINE_AA)
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color,
                thick, cv2.LINE_AA)


# ---------- layar setup sebelum sesi mulai ----------
def pre_start_menu(cap, win, cam_index=None):
    """Live preview kamera sebagai background + PREVIEW BINGKAI LIVE di sisi kanan
    (digambar pakai renderer bingkai asli, jadi yang keliatan di menu = persis
    yang bakal muncul pas sesi). User pilih gesture ON/OFF, emoji ON/OFF, auto
    rekam ON/OFF, dan tema. Balikin (gesture_on, emoji_on, auto_record, theme)
    kalo ENTER dipencet, "REPICK" kalo [k] (ganti kamera), atau None kalo ESC."""
    gesture_on = True
    emoji_on = True
    auto_record = False
    theme_idx = 0
    last_frame = None   # simpen frame terakhir yang berhasil dibaca -- kalo cap.read()
                        # gagal sesaat (buffering awal dll), itu bukan berarti user ESC

    while True:
        ok, frame = cap.read()
        if ok:
            frame = cv2.flip(frame, 1)
            last_frame = frame
        elif last_frame is not None:
            frame = last_frame
        else:
            frame = np.zeros((480, 640, 3), np.uint8)   # belum pernah dapet frame sama sekali
        h, w = frame.shape[:2]

        theme = THEMES[theme_idx]

        # preview bingkai LIVE di sisi kanan, pakai renderer & tema beneran
        # (progress 1.0 = kondisi "locked", lengkap dengan animasi napas/caption)
        side = _frame_side(h, w)
        pv = (int(w * 0.58), int(h * 0.30), int(w * 0.88), int(h * 0.58))
        base = draw_photo_frames(frame, 1.0, [pv], theme)

        # panel gelap di kiri biar teks menunya kebaca
        panel = base.copy()
        cv2.rectangle(panel, (0, 0), (int(w * 0.52), h), (12, 10, 8), -1)
        base = cv2.addWeighted(panel, 0.65, base, 0.35, 0)

        _put_text_outline(base, "preview bingkai (live)",
                          (pv[0], max(14, pv[1] - int(side * 2.3) - 8)),
                          0.45, (200, 200, 200), 1)

        _put_text_outline(base, "FOTOKITA BLUR", (24, int(h * 0.16)),
                          1.0, (255, 255, 255), 2)
        _put_text_outline(base, "-- setup sesi --", (24, int(h * 0.16) + 30),
                          0.55, (200, 200, 200), 1)

        g_color = (120, 255, 120) if gesture_on else (100, 100, 255)
        g_text = f"[g] Gesture Tangan : {'ON' if gesture_on else 'OFF'}"
        _put_text_outline(base, g_text, (24, int(h * 0.42)), 0.6, g_color, 2)

        e_color = ((120, 255, 120) if emoji_on else (100, 100, 255)) if gesture_on \
            else (110, 110, 110)
        e_text = f"[e] Emoji Gesture  : {'ON' if emoji_on else 'OFF'}"
        if not gesture_on:
            e_text += "  (gesture mati)"
        _put_text_outline(base, e_text, (24, int(h * 0.42) + 30), 0.6, e_color, 2)

        r_color = (120, 255, 120) if auto_record else (100, 100, 255)
        r_text = f"[v] Auto Rekam     : {'ON' if auto_record else 'OFF'}"
        _put_text_outline(base, r_text, (24, int(h * 0.42) + 60), 0.6, r_color, 2)

        t_text = f"[t] Tema Bingkai   : {theme['name']}"
        _put_text_outline(base, t_text, (24, int(h * 0.42) + 94), 0.6,
                          (255, 220, 120), 2)
        _put_text_outline(base, f"     ({theme_idx + 1}/{len(THEMES)}) -> liat preview kanan",
                          (24, int(h * 0.42) + 120), 0.45, (190, 190, 190), 1)

        _put_text_outline(base, "[ENTER] mulai sesi   [ESC] keluar",
                          (24, int(h * 0.85)), 0.6, (255, 255, 255), 2)
        cam_txt = "[k] Ganti Kamera" + (f"   (sekarang index {cam_index})"
                                        if cam_index is not None else "")
        _put_text_outline(base, cam_txt, (24, int(h * 0.42) + 146), 0.5,
                          (200, 200, 200), 1)

        _put_text_outline(base, "pas sesi: [r] rekam on/off   [q] keluar",
                          (24, int(h * 0.85) + 24), 0.45, (190, 190, 190), 1)

        cv2.imshow(win, base)
        key = cv2.waitKey(30) & 0xFF
        if key == 27:
            return None
        elif key in (13, 10):   # ENTER (kode CR/LF beda dikit antar platform)
            return gesture_on, emoji_on, auto_record, theme
        elif key == ord("g"):
            gesture_on = not gesture_on
        elif key == ord("e"):
            emoji_on = not emoji_on
        elif key == ord("v"):
            auto_record = not auto_record
        elif key == ord("k"):
            return "REPICK"
        elif key == ord("t"):
            theme_idx = (theme_idx + 1) % len(THEMES)


# ---------- rekam video ----------
def _ffmpeg_bin():
    for p in ("ffmpeg", "/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"):
        try:
            subprocess.run([p, "-version"], capture_output=True, timeout=5)
            return p
        except Exception:
            continue
    return None


def _mux_audio(video_path, events, duration):
    """Tempel lagu + suara cekrek ke file video, masing-masing di offset waktu
    aslinya. Balikin path hasil, atau None kalo ffmpeg nggak ada / gagal --
    video bisu-nya tetep aman, nggak kesentuh."""
    ff = _ffmpeg_bin()
    if ff is None:
        print("ffmpeg nggak ada -> rekaman disimpan tanpa audio (brew install ffmpeg)")
        return None

    cmd = [ff, "-y", "-loglevel", "error", "-i", video_path]
    parts, labels = [], []
    n = 0
    for path, offset, dur, vol in events:
        seg = dur if dur is not None else duration - offset
        if seg <= 0.05 or offset >= duration:
            continue                       # bunyi setelah rekaman kelar -> buang
        seg = min(seg, duration - offset)
        n += 1
        if dur is None:
            cmd += ["-stream_loop", "-1", "-i", path]   # lagu: diulang biar cukup
        else:
            cmd += ["-i", path]                          # klip pendek: sekali bunyi
        ms = int(offset * 1000)
        parts.append(f"[{n}:a]atrim=0:{seg:.3f},asetpts=PTS-STARTPTS,"
                     f"volume={vol:.2f},adelay={ms}|{ms}[a{n}]")
        labels.append(f"[a{n}]")

    if not labels:
        return None

    fc = ";".join(parts) + ";" + "".join(labels) + \
        f"amix=inputs={len(labels)}:normalize=0:dropout_transition=0,apad[aout]"
    tmp_out = video_path[:-4] + "_audio.mp4"
    cmd += ["-filter_complex", fc, "-map", "0:v", "-map", "[aout]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", tmp_out]

    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
        if r.returncode != 0 or not os.path.exists(tmp_out):
            print(f"Gabung audio gagal, video disimpan tanpa suara: "
                  f"{r.stderr.strip()[:300]}")
            if os.path.exists(tmp_out):
                os.remove(tmp_out)
            return None
    except Exception as e:
        print(f"Gabung audio gagal, video disimpan tanpa suara: {e}")
        return None

    os.replace(tmp_out, video_path)        # sisain satu file aja
    return video_path


class Recorder:
    """Rekam frame yang udah diproses (blur/bingkai/efek/flash) ke mp4.

    Nulisnya ngikut JAM DINDING, bukan sekali per iterasi loop: frame diulang
    kalo loop-nya lagi lelet dan dilewat kalo kecepetan. Jadi durasi video =
    durasi asli, nggak kepercepat/kelambat kayak sebelumnya.

    Suara yang bunyi selama rekaman dicatat offset-nya, terus digabung sekali
    di akhir pakai ffmpeg (lihat _mux_audio)."""

    def __init__(self, out_dir, fps=RECORD_FPS):
        self.dir = out_dir
        self.fps = fps
        self.writer = None
        self.path = None
        self.t0 = None
        self.next_t = None
        self.frames = 0
        self.audio = []      # (path, offset_detik, durasi|None kalo sampe abis, volume)

    @property
    def active(self):
        return self.writer is not None

    def start(self, frame, now):
        os.makedirs(self.dir, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(self.dir, f"rekam_{stamp}.mp4")
        h, w = frame.shape[:2]
        writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"),
                                 self.fps, (w, h))
        if not writer.isOpened():
            # codec nggak kedukung di build OpenCV ini -> jangan pura-pura sukses,
            # nanti file-nya 0 byte tapi kita udah ngeprint "Mulai rekam"
            writer.release()
            print(f"Gagal mulai rekam (VideoWriter nggak kebuka): {path}")
            return False
        self.writer, self.path = writer, path
        self.t0 = self.next_t = now
        self.frames = 0
        self.audio = []
        print(f"Mulai rekam: {path}")
        return True

    def mark_audio(self, path, now, dur=None, volume=1.0):
        """Catat suara yang mulai bunyi barusan. dur=None = bunyi sampe rekaman abis."""
        if self.active and path:
            self.audio.append((path, max(0.0, now - self.t0), dur, volume))

    def write(self, frame, now):
        if not self.active:
            return
        if self.next_t < now - 1.0:
            self.next_t = now              # ketinggalan jauh (lag berat) -> reset jam
        written = 0
        while self.next_t <= now and written < 8:
            self.writer.write(frame)
            self.next_t += 1.0 / self.fps
            self.frames += 1
            written += 1

    def elapsed(self, now):
        return 0.0 if self.t0 is None else now - self.t0

    def stop(self):
        if not self.active:
            return None
        dur = self.frames / self.fps
        self.writer.release()
        self.writer = None
        path = self.path
        print(f"Rekaman disimpan: {path}  ({dur:.1f} detik, {self.frames} frame)")
        if RECORD_AUDIO and self.audio and dur > 0.2:
            if _mux_audio(path, self.audio, dur):
                print("Audio (lagu + cekrek) kegabung.")
        self.audio = []
        return path


# ---------- pilih kamera ----------
# Catatan: index kamera OpenCV nggak bisa dipetain ke NAMA device dengan aman.
# Urutan `system_profiler` sama `ffmpeg -list_devices` beda dari urutan yang
# dipake OpenCV, jadi nebak "index 0 = webcam MacBook" itu ngasal dan kebukti
# salah. Makanya: tunjukin gambarnya, biar kamu yang milih -- sekali doang,
# habis itu diinget di kamera.json.


def _pref_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), CAMERA_PREF_FILE)


def _load_cam_pref():
    try:
        with open(_pref_path()) as f:
            idx = json.load(f).get("index")
        return idx if isinstance(idx, int) else None
    except Exception:
        return None


def _save_cam_pref(idx):
    try:
        with open(_pref_path(), "w") as f:
            json.dump({"index": idx}, f)
    except Exception as e:
        print(f"Nggak bisa nyimpen pilihan kamera: {e}")


def _grab(idx, tries=12):
    """Buka satu index, tungguin frame beneran keluar. Continuity Camera (iPhone)
    suka butuh sedetik-duadetik buat bangun, jadi jangan nyerah di percobaan pertama."""
    cap = cv2.VideoCapture(idx)
    if not cap.isOpened():
        cap.release()
        return None, None
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    for _ in range(tries):
        ok, frame = cap.read()
        if ok and frame is not None:
            return cap, frame
        time.sleep(0.12)
    cap.release()
    return None, None


def _probe_cameras(max_idx=CAMERA_PROBE_MAX):
    """Cek index 0..max_idx-1, balikin [(index, frame_contoh)] yang beneran nyala.
    Tiap kamera dibuka bentar terus dilepas lagi, biar nggak nahan device."""
    found = []
    for idx in range(max_idx):
        cap, frame = _grab(idx, tries=8)
        if cap is not None:
            found.append((idx, cv2.flip(frame, 1)))
            cap.release()
    return found


def _pick_camera_ui(win, cams):
    """Tampilin semua kamera yang nyala sebagai grid gambar. User mencet angka
    buat milih. Balikin index pilihan, atau index pertama kalo di-ESC."""
    cols = 2 if len(cams) > 1 else 1
    rows = (len(cams) + cols - 1) // cols
    cw, ch = 360, 270
    sheet = np.full((rows * ch + 74, cols * cw, 3), 16, np.uint8)

    _put_text_outline(sheet, "KAMERA MANA YANG BENER?", (16, 30), 0.8, (255, 255, 255), 2)
    _put_text_outline(sheet, "pencet angkanya  |  [ESC] pakai yang pertama",
                      (16, 56), 0.5, (190, 190, 190), 1)

    for n, (idx, frame) in enumerate(cams):
        r, c = n // cols, n % cols
        y0, x0 = 74 + r * ch, c * cw
        thumb = cv2.resize(frame, (cw - 12, ch - 12))
        sheet[y0 + 6:y0 + ch - 6, x0 + 6:x0 + cw - 6] = thumb
        cv2.rectangle(sheet, (x0 + 6, y0 + 6), (x0 + cw - 6, y0 + ch - 6),
                      (255, 255, 255), 1, cv2.LINE_AA)
        _put_text_outline(sheet, f"[{idx}]", (x0 + 18, y0 + 42), 1.1, (90, 235, 120), 2)

    valid = {idx for idx, _ in cams}
    while True:
        cv2.imshow(win, sheet)
        key = cv2.waitKey(30) & 0xFF
        if key == 27:
            return cams[0][0]
        if 48 <= key <= 57 and (key - 48) in valid:
            return key - 48


def open_camera(win, force_pick=False):
    """Balikin (cap, index). Urutan: CAMERA_INDEX manual -> pilihan tersimpan ->
    layar pemilih. force_pick=True = selalu tanya lagi."""
    if CAMERA_INDEX is not None and not force_pick:
        cap, _ = _grab(CAMERA_INDEX)
        if cap is not None:
            print(f"Kamera dipakai: index {CAMERA_INDEX} (CAMERA_INDEX manual)")
            return cap, CAMERA_INDEX
        print(f"CAMERA_INDEX={CAMERA_INDEX} nggak kebuka -> lanjut ke pemilih kamera.")

    saved = _load_cam_pref()
    if saved is not None and not force_pick:
        cap, _ = _grab(saved)
        if cap is not None:
            print(f"Kamera dipakai: index {saved} (pilihan tersimpan; "
                  f"pencet [k] di menu buat ganti)")
            return cap, saved
        print(f"Kamera tersimpan (index {saved}) nggak kebuka -> pilih ulang.")

    print("Ngecek kamera yang nyala... (iPhone/Continuity bisa agak lama)")
    cams = _probe_cameras()
    if not cams:
        return None, None
    if len(cams) == 1:
        idx = cams[0][0]
    else:
        idx = _pick_camera_ui(win, cams)
    _save_cam_pref(idx)
    cap, _ = _grab(idx)
    if cap is None:
        return None, None
    print(f"Kamera dipakai: index {idx} (disimpen di {CAMERA_PREF_FILE})")
    return cap, idx


# ---------- main ----------
def main():
    # window dibikin duluan: layar pemilih kamera juga numpang di window ini
    win = "FotoKita Blur  (q = keluar)"
    cv2.namedWindow(win, cv2.WINDOW_NORMAL)

    cap, cam_index = open_camera(win)
    if cap is None:
        print("Kamera nggak kebuka. Cek izin kamera di System Settings > "
              "Privacy & Security > Camera.")
        cv2.destroyAllWindows()
        return
    # resolusi rendah = jauh lebih ringan (blur, deteksi, semua lebih cepet)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

    while True:
        setup = pre_start_menu(cap, win, cam_index)
        if setup is None:  # ESC di menu setup -> keluar bersih, jangan lanjut ke sesi
            cap.release()
            cv2.destroyAllWindows()
            return
        if setup != "REPICK":
            break
        cap.release()      # lepas dulu, biar device-nya bisa dibuka ulang pas milih
        cap, cam_index = open_camera(win, force_pick=True)
        if cap is None:
            print("Kamera nggak kebuka.")
            cv2.destroyAllWindows()
            return
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

    gesture_on, emoji_on, auto_record, theme = setup

    sound = Sound()
    song = Song(SONG_PATH)
    start_time = time.time()

    tracker = FaceTracker()
    # gesture dimatiin dari menu -> jangan bikin sama sekali (hemat, nggak usah
    # download/load model mediapipe kalo emang nggak bakal dipake)
    gestures = HandGestures() if gesture_on else None
    # emoji dimatiin dari menu -> jangan load font/sprite sama sekali; efek gesture
    # otomatis balik ke partikel + label biasa (lihat Effects.spawn)
    effects = Effects(EmojiBank() if (gesture_on and emoji_on) else None)
    prev_gray = None
    motion_window = deque(maxlen=MOTION_WINDOW)
    motion_ema = 0.0
    state = "IDLE"            # IDLE -> FOCUSING -> SNAPPING -> COOLDOWN
    still_since = None
    focus_start = None
    cooldown_start = None
    shots_done = 0
    last_shot_time = 0.0
    flash_until = 0.0

    record_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), RECORD_DIR_NAME)
    rec = Recorder(record_dir)
    pending_autorec = auto_record   # nunggu frame pertama biar tau ukurannya

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            frame = cv2.flip(frame, 1)  # mirror
            now = time.time()

            # --- deteksi gerakan ---
            small = cv2.resize(frame, (160, 120))
            gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)
            # ukur % piksel yang beneran berubah (kebal noise kamera,
            # tapi sensitif ke gerakan badan)
            motion = 0.0
            if prev_gray is not None:
                diff = cv2.absdiff(gray, prev_gray)
                motion = float(np.count_nonzero(diff > 14)) * 100.0 / diff.size
            prev_gray = gray

            # nggak lagi nyimpulin "diem" dari 1 frame doang -> dipake median dari
            # beberapa frame terakhir, jadi 1-2 frame noise/kedip (autofocus, exposure,
            # kompresi kamera) nggak langsung ngerusak deteksi diem. Kalo emang beneran
            # gerak terus-terusan, mayoritas frame di window bakal ikut naik juga.
            motion_window.append(motion)
            motion_ema = float(np.median(motion_window))
            is_still = motion_ema < MOTION_THRESHOLD

            # --- gesture tangan: peace/love/dll (skip total kalo dimatiin di menu) ---
            hands = gestures.update(frame) if gesture_on else []
            for name, pos in hands:
                effects.trigger(name, pos, now, frame.shape)

            display = frame

            if state == "IDLE":
                if is_still:
                    if still_since is None:
                        still_since = now
                    elif now - still_since >= STILL_SECONDS:
                        state, focus_start = "FOCUSING", now
                        was_playing = song.playing
                        song.start()          # lagu mulai pas efek mulai
                        if not was_playing:   # baru mulai -> catat buat digabung
                            rec.mark_audio(song.path, now)
                else:
                    still_since = None

            elif state == "FOCUSING":
                if not is_still:              # gerak -> frame ilang (lagu jalan terus)
                    state, still_since = "IDLE", None
                    tracker.reset()
                else:
                    progress = min(1.0, (now - focus_start) / FOCUS_SECONDS)
                    boxes = tracker.update(frame, now)
                    display = apply_blur(frame, progress)          # blur semuanya
                    display = draw_photo_frames(display, progress, boxes, theme)
                    put_label(display, "JANGAN GERAK..." if progress < 1.0 else "POSE!")

            elif state == "SNAPPING":
                if not is_still:              # gerak di tengah sesi -> batal (lagu jalan terus)
                    state, still_since = "IDLE", None
                    tracker.reset()
                else:
                    boxes = tracker.update(frame, now)
                    display = apply_blur(frame, 1.0)
                    display = draw_photo_frames(display, 1.0, boxes, theme)
                    if now - last_shot_time >= SHOT_INTERVAL:
                        sound.cekrek()
                        rec.mark_audio(sound.shutter, now, dur=0.25, volume=0.9)
                        flash_until = now + 0.12
                        last_shot_time = now
                        shots_done += 1
                        if shots_done >= NUM_SHOTS:
                            state, cooldown_start = "COOLDOWN", now
                    put_label(display, "CEKREK! " * shots_done)

            elif state == "COOLDOWN":
                if not is_still:              # gerak -> frame ilang (lagu jalan terus)
                    state, still_since = "IDLE", None
                    tracker.reset()
                else:
                    boxes = tracker.update(frame, now)
                    display = apply_blur(frame, 1.0)
                    display = draw_photo_frames(display, 1.0, boxes, theme)
                    put_label(display, "MANTAP!")
                    if now - cooldown_start >= COOLDOWN_SECONDS:
                        # tetep diem? ulangi sesi cekrek lagi
                        state, focus_start = "FOCUSING", now

            # transisi FOCUSING -> SNAPPING
            if state == "FOCUSING" and focus_start and is_still:
                if now - focus_start >= FOCUS_SECONDS:
                    state, shots_done, last_shot_time = "SNAPPING", 0, 0.0

            # --- efek gesture di atas segalanya ---
            display = effects.draw(display, now)

            # --- flash putih pas cekrek ---
            if now < flash_until:
                white = np.full_like(display, 255)
                fade = (flash_until - now) / 0.12
                display = cv2.addWeighted(white, 0.85 * fade, display, 1 - 0.85 * fade, 0)

            # tulis ke file rekaman SEBELUM overlay monitor (status gesture, debug HUD,
            # indikator REC) digambar, biar hasil video-nya bersih -- cuma berisi
            # "frame yang udah diproses" yang diminta: blur/bingkai/efek/flash
            if pending_autorec:
                pending_autorec = False
                rec.start(display, now)
            rec.write(display, now)

            # status gesture ditampilin 6 detik pertama biar jelas nyala/mati
            # (overlay monitor doang, sengaja digambar SETELAH rec.write
            # biar nggak ikut kebake ke hasil rekaman)
            if now - start_time < 6.0:
                if gesture_on:
                    color = (120, 255, 120) if gestures.ok else (100, 100, 255)
                    status_text = gestures.status
                else:
                    color = (100, 100, 255)
                    status_text = "GESTURE: OFF (dimatiin manual)"
                cv2.putText(display, status_text, (12, display.shape[0] - 60),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 3, cv2.LINE_AA)
                cv2.putText(display, status_text, (12, display.shape[0] - 60),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 1, cv2.LINE_AA)

            # debug: nilai motion real-time, buat liat kenapa "diem" nggak kedetek
            # (kalo motion_ema nggak pernah turun di bawah MOTION_THRESHOLD, state
            # nggak akan pernah pindah dari IDLE -> lagu & frame nggak akan pernah nyala)
            dbg = f"motion: {motion_ema:.2f} / thr {MOTION_THRESHOLD}  |  state: {state}"
            dbg_color = (90, 230, 90) if is_still else (60, 60, 230)
            cv2.putText(display, dbg, (12, display.shape[0] - 32),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(display, dbg, (12, display.shape[0] - 32),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, dbg_color, 1, cv2.LINE_AA)

            if rec.active:
                elapsed = rec.elapsed(now)
                mm, ss = int(elapsed) // 60, int(elapsed) % 60
                cv2.circle(display, (26, 26), 9, (0, 0, 255), -1, cv2.LINE_AA)
                _put_text_outline(display, f"REC {mm:02d}:{ss:02d}", (42, 34), 0.65,
                                  (255, 255, 255), 2)

            cv2.imshow(win, display)
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            elif key == ord("r"):
                if not rec.active:
                    if rec.start(display, now) and song.playing:
                        # lagunya udah nyala duluan -> tetep dicatat dari detik 0
                        rec.mark_audio(song.path, now)
                else:
                    rec.stop()

    finally:
        # jangan sampe file .mp4 kebentuk tapi nggak ke-finalize -- baik keluar
        # lewat q/ESC, kamera yang tiba-tiba berhenti ngasih frame, ataupun
        # exception nggak terduga (mediapipe/cascade error, Ctrl+C) di tengah loop
        rec.stop()

        song.stop()
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
