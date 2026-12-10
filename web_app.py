"""Silent Signal — web dashboard.

Run:  python web_app.py   then open http://127.0.0.1:5000
Phone: RUN_PHONE.bat (PHONE=1) also serves a key-protected HTTPS address on the Wi-Fi.

* Live webcam with MediaPipe hand / body tracking (streamed to the browser)
* SOS detection two ways:
    1. The "Signal for Help" hand sign (palm -> tuck thumb -> fold fingers)
    2. The trained BiLSTM model predicting "help" / "danger"
* When SOS is detected the alert goes AUTOMATICALLY (after a short cancel
  countdown) to every emergency contact by WhatsApp, SMS and Email.
* Contacts and settings are managed from the dashboard.
"""
from __future__ import annotations

import os
import secrets
import socket
import threading
import time
import traceback
import uuid
import webbrowser
from collections import deque

from flask import Flask, Response, jsonify, redirect, render_template, request

import alerts
import storage
from sos_signal import HelpSignalDetector

app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False

# Phone mode: the dashboard is also reachable from phones on the same Wi-Fi, but only
# with the secret key (the camera feed and contacts must not be open to everyone).
PHONE_MODE = os.environ.get("PHONE") == "1"
PHONE_KEY = storage.phone_access_key() if PHONE_MODE else ""
PHONE_URL = ""   # filled in at start-up
LOCAL_ADDRS = ("127.0.0.1", "::1")


@app.before_request
def phone_access_guard():
    if not PHONE_MODE or request.remote_addr in LOCAL_ADDRS:
        return None
    if secrets.compare_digest(request.cookies.get("ss_key", "").encode(), PHONE_KEY.encode()):
        return None
    if secrets.compare_digest(request.args.get("key", "").encode(), PHONE_KEY.encode()):
        resp = redirect(request.path)   # remember the phone, drop the key from the address bar
        resp.set_cookie("ss_key", PHONE_KEY, max_age=365 * 24 * 3600, httponly=True,
                        samesite="Lax", secure=request.is_secure)
        return resp
    return Response("Locked. Open the phone link shown on the computer running Silent Signal.",
                    403, mimetype="text/plain")


# =================================================================== SOS manager
class SOSManager:
    """idle -> countdown -> sending -> sent/failed (cooldown) -> idle"""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = "idle"
        self.reason = ""
        self.deadline = 0.0
        self.last_sent = 0.0
        self.last_results: list[dict] = []
        self.alert_id = ""
        self.last_message = ""
        self.fallback: list[dict] = []   # click-to-send WhatsApp/Gmail links when auto-send fails
        self.location: dict | None = None
        self.snapshot: bytes | None = None
        self._timer: threading.Timer | None = None

    def trigger(self, reason: str, snapshot: bytes | None = None,
                manual: bool = False, immediate: bool = False) -> str:
        """Automatic detections respect cooldown / auto_send; the dashboard button does not."""
        settings = storage.load_settings()
        with self.lock:
            if self.state == "countdown" and immediate:
                if self._timer:
                    self._timer.cancel()
                self.deadline = time.time()
                threading.Thread(target=self._send, daemon=True).start()
                return "sending"
            if self.state in ("countdown", "sending"):
                return "already_active"
            if not manual and time.time() - self.last_sent < settings["cooldown_seconds"]:
                return "cooldown"
            if not manual and not settings["auto_send"]:
                self.state, self.reason = "detected", reason
                threading.Timer(30, self._back_to_idle).start()
                return "detected_only"
            self.reason, self.snapshot = reason, snapshot
            delay = 0 if immediate else settings["countdown_seconds"]
            self.state = "countdown"
            self.deadline = time.time() + delay
            self._timer = threading.Timer(delay, self._send)
            self._timer.daemon = True
            self._timer.start()
            return "countdown"

    def cancel(self) -> bool:
        with self.lock:
            if self.state in ("countdown", "detected"):
                if self._timer:
                    self._timer.cancel()
                self.state = "idle"
                storage.append_log({"id": uuid.uuid4().hex[:8], "time": time.time(),
                                    "reason": self.reason, "status": "cancelled", "results": []})
                return True
        return False

    def _send(self):
        with self.lock:
            if self.state != "countdown":
                return
            self.state = "sending"
        settings = storage.load_settings()
        contacts = [c for c in storage.load_contacts() if c.get("active", True)]
        location = self.location if settings.get("share_location") else None
        body = alerts.build_message(settings, self.reason, location)
        try:
            results = alerts.dispatch(settings, contacts, body, self.snapshot)
        except Exception as e:
            results = [{"contact": "-", "channel": "-", "ok": False, "detail": str(e)}]
        if not contacts:
            results = [{"contact": "-", "channel": "-", "ok": False,
                        "detail": "No active emergency contacts. Add contacts on the dashboard."}]
        ok = any(r["ok"] for r in results)
        fallback = alerts.fallback_links(settings, contacts, body, results)
        alert_id = uuid.uuid4().hex[:8]
        with self.lock:
            self.last_results = results
            self.last_sent = time.time()
            self.state = "sent" if ok else "failed"
            self.alert_id, self.last_message, self.fallback = alert_id, body, fallback
        storage.append_log({"id": alert_id, "time": time.time(), "reason": self.reason,
                            "status": "sent" if ok else "failed", "message": body, "results": results})
        # go back to idle after a while so the banner clears
        threading.Timer(15, self._back_to_idle).start()

    def _back_to_idle(self):
        with self.lock:
            if self.state in ("sent", "failed", "detected"):
                self.state = "idle"

    def status(self) -> dict:
        with self.lock:
            settings = storage.load_settings()
            cooldown_left = max(0, settings["cooldown_seconds"] - (time.time() - self.last_sent))
            return {
                "state": self.state,
                "reason": self.reason,
                "seconds_left": max(0, round(self.deadline - time.time(), 1)) if self.state == "countdown" else 0,
                "cooldown_left": round(cooldown_left) if self.last_sent else 0,
                "last_results": self.last_results,
                "alert_id": self.alert_id,
                "message": self.last_message,
                "fallback": self.fallback,
                "location": self.location,
            }


sos = SOSManager()


# =================================================================== camera worker
class CameraWorker:
    def __init__(self):
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.stop_event = threading.Event()
        self.frame_jpeg: bytes | None = None
        self.frame_id = 0
        self.engine = None
        self.model_status = "loading"
        self.model_error = ""
        self.info = {"prediction": None, "confidence": 0.0, "top": [], "hand_pose": "no_hand",
                     "signal_stage": 0, "fps": 0.0, "error": ""}
        threading.Thread(target=self._load_model, daemon=True).start()

    # ---------------------------------------------------------- model
    def _load_model(self):
        try:
            from engine import GestureEngine
            self.engine = GestureEngine()
            self.model_status = "ready"
        except Exception as e:  # dashboard + hand-signal still work without the model
            self.model_status = "unavailable"
            self.model_error = str(e)
            print("[model] could not load:", e)

    # ---------------------------------------------------------- control
    @property
    def running(self):
        return bool(self.thread and self.thread.is_alive())

    def start(self, index: int = 0):
        if self.running:
            return
        self.stop_event.clear()
        self.info["error"] = ""
        self.thread = threading.Thread(target=self._loop, args=(index,), daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()

    # ---------------------------------------------------------- main loop
    def _loop(self, index: int):
        try:
            import cv2
            import mediapipe as mp
            import numpy as np
        except Exception as e:
            self.info["error"] = f"OpenCV/MediaPipe not installed: {e}"
            return
        cap = cv2.VideoCapture(index)
        if not cap.isOpened():
            self.info["error"] = "Webcam could not be opened. Close other camera apps and allow camera access."
            return
        mp_holistic = mp.solutions.holistic
        draw = mp.solutions.drawing_utils
        styles = mp.solutions.drawing_styles
        detector = HelpSignalDetector()
        seq: deque = deque(maxlen=30)
        streak_label, streak = None, 0
        frame_count, t0 = 0, time.time()
        try:
            with mp_holistic.Holistic(model_complexity=1, smooth_landmarks=True,
                                      refine_face_landmarks=True,
                                      min_detection_confidence=0.5,
                                      min_tracking_confidence=0.5) as holistic:
                while not self.stop_event.is_set():
                    ok, frame = cap.read()
                    if not ok:
                        self.info["error"] = "Camera stopped sending frames."
                        break
                    frame = cv2.flip(frame, 1)
                    results = holistic.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                    frame_count += 1
                    settings = storage.load_settings() if frame_count % 15 == 1 else settings

                    # ---- 1) Signal-for-Help hand sign
                    hand = results.right_hand_landmarks or results.left_hand_landmarks
                    points = [(p.x, p.y) for p in hand.landmark] if hand else None
                    fired = detector.update(points)
                    self.info["hand_pose"] = detector.last_pose
                    self.info["signal_stage"] = detector.stage
                    for h in (results.left_hand_landmarks, results.right_hand_landmarks):
                        if h:
                            draw.draw_landmarks(frame, h, mp_holistic.HAND_CONNECTIONS,
                                                styles.get_default_hand_landmarks_style(),
                                                styles.get_default_hand_connections_style())
                    if fired and settings["trigger_hand_signal"]:
                        self._trigger("Signal for Help hand sign", frame, cv2)

                    # ---- 2) trained BiLSTM model
                    if self.engine is not None:
                        seq.append(self.engine.landmarks_to_vector(results))
                        if len(seq) == 30 and frame_count % 5 == 0:
                            label, conf, top = self.engine.predict_sequence(np.asarray(seq, dtype=np.float32))
                            self.info.update(prediction=label, confidence=conf, top=top[:4])
                            if label in settings["trigger_labels"] and conf >= settings["model_confidence"]:
                                streak = streak + 1 if label == streak_label else 1
                                streak_label = label
                            else:
                                streak_label, streak = None, 0
                            if settings["trigger_model"] and streak >= settings["model_consecutive"]:
                                streak = 0
                                self._trigger(f"Gesture '{label}' ({conf:.0%} confidence)", frame, cv2)

                    # ---- overlay + encode
                    self._overlay(frame, cv2)
                    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                    if ok:
                        with self.lock:
                            self.frame_jpeg = buf.tobytes()
                            self.frame_id += 1
                    if frame_count % 15 == 0:
                        now = time.time()
                        self.info["fps"] = round(15 / max(now - t0, 1e-6), 1)
                        t0 = now
        except Exception as e:
            traceback.print_exc()
            self.info["error"] = str(e)
        finally:
            cap.release()
            with self.lock:
                self.frame_jpeg = None

    def _trigger(self, reason, frame, cv2):
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
        sos.trigger(reason, buf.tobytes() if ok else None)

    def _overlay(self, frame, cv2):
        h, w = frame.shape[:2]
        st = sos.status()["state"]
        if st in ("countdown", "sending"):
            cv2.rectangle(frame, (0, 0), (w - 1, h - 1), (40, 40, 230), 12)
            cv2.putText(frame, "SOS DETECTED", (20, h - 24), cv2.FONT_HERSHEY_DUPLEX, 1.1, (40, 40, 230), 3)
        pred = self.info.get("prediction")
        if pred:
            cv2.putText(frame, f"{pred.replace('_', ' ').title()} {self.info['confidence']:.0%}",
                        (16, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 220, 255), 2)

    def mjpeg(self):
        last = -1
        while True:
            with self.lock:
                fid, jpg = self.frame_id, self.frame_jpeg
            if jpg is None and not self.running:
                break
            if jpg is not None and fid != last:
                last = fid
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n"
            time.sleep(0.03)


camera = CameraWorker()


# =================================================================== routes
@app.get("/")
def index():
    return render_template("index.html")


@app.get("/video_feed")
def video_feed():
    return Response(camera.mjpeg(), mimetype="multipart/x-mixed-replace; boundary=frame",
                    headers={"Cache-Control": "no-store"})


@app.post("/api/camera/start")
def camera_start():
    camera.start(int((request.get_json(silent=True) or {}).get("index", 0)))
    return jsonify(ok=True)


@app.post("/api/camera/stop")
def camera_stop():
    camera.stop()
    return jsonify(ok=True)


@app.get("/api/status")
def status():
    return jsonify(camera={"running": camera.running, **camera.info},
                   model={"status": camera.model_status, "error": camera.model_error,
                          "classes": camera.engine.class_names if camera.engine else []},
                   sos=sos.status(),
                   contacts=len([c for c in storage.load_contacts() if c.get("active", True)]),
                   phone_url=PHONE_URL if request.remote_addr in LOCAL_ADDRS else "")


@app.post("/api/sos/trigger")
def sos_trigger():
    data = request.get_json(silent=True) or {}
    result = sos.trigger(data.get("reason") or "SOS button pressed on dashboard",
                         camera.frame_jpeg, manual=True, immediate=bool(data.get("now")))
    return jsonify(result=result)


@app.post("/api/sos/cancel")
def sos_cancel():
    return jsonify(cancelled=sos.cancel())


@app.post("/api/location")
def set_location():
    d = request.get_json(silent=True) or {}
    try:
        new = {"lat": float(d["lat"]), "lng": float(d["lng"]),
               "accuracy": float(d.get("accuracy") or 0), "time": time.time()}
    except (KeyError, TypeError, ValueError):
        return jsonify(error="lat/lng required"), 400
    # Phone GPS (~10 m) and the computer's Wi-Fi guess (~1 km) may both be sending:
    # keep a recent, much more accurate fix instead of overwriting it with a rough one.
    old = sos.location
    if (old and time.time() - old["time"] < 120 and old["accuracy"] and new["accuracy"]
            and new["accuracy"] > old["accuracy"] * 2):
        return jsonify(ok=True, kept="more accurate recent location")
    sos.location = new
    return jsonify(ok=True)


@app.get("/api/contacts")
def contacts_list():
    return jsonify(storage.load_contacts())


@app.post("/api/contacts")
def contacts_add():
    try:
        return jsonify(storage.add_contact(request.get_json(force=True))), 201
    except ValueError as e:
        return jsonify(error=str(e)), 400


@app.put("/api/contacts/<cid>")
def contacts_update(cid):
    try:
        return jsonify(storage.update_contact(cid, request.get_json(force=True)))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    except KeyError:
        return jsonify(error="Contact not found"), 404


@app.delete("/api/contacts/<cid>")
def contacts_delete(cid):
    return jsonify(deleted=storage.delete_contact(cid))


@app.post("/api/contacts/<cid>/test")
def contacts_test(cid):
    contact = next((c for c in storage.load_contacts() if c["id"] == cid), None)
    if not contact:
        return jsonify(error="Contact not found"), 404
    settings = storage.load_settings()
    body = ("✅ Silent Signal TEST message.\n"
            f"{settings['user_name']} added you as an emergency contact. "
            "If a real SOS is detected you will get an alert like this.")
    results = alerts.dispatch(settings, [{**contact, "active": True}], body)
    return jsonify(results=results, message=body,
                   fallback=alerts.fallback_links(settings, [contact], body, results))


@app.get("/api/settings")
def settings_get():
    return jsonify(storage.public_settings())


@app.post("/api/settings")
def settings_save():
    try:
        return jsonify(storage.save_settings(request.get_json(force=True)))
    except (ValueError, TypeError) as e:
        return jsonify(error=str(e)), 400


@app.get("/api/alerts")
def alerts_log():
    return jsonify(storage.load_log())


def _port_busy(port: int) -> bool:
    # Windows lets two servers share one port silently, so check before binding.
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _free_port(port: int) -> int:
    while _port_busy(port):
        port += 1
    return port


def _lan_ip() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))   # no packet is sent; just picks the Wi-Fi address
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


if __name__ == "__main__":
    port = _free_port(int(os.environ.get("PORT") or 5000))
    url = f"http://127.0.0.1:{port}"
    print(f"\n  Silent Signal dashboard running at {url}")
    if PHONE_MODE:
        from werkzeug.serving import make_server
        phone_port = _free_port(int(os.environ.get("PHONE_PORT") or port + 1))
        phone_server = make_server("0.0.0.0", phone_port, app, threaded=True,
                                   ssl_context=storage.phone_cert())
        threading.Thread(target=phone_server.serve_forever, daemon=True).start()
        PHONE_URL = f"https://{_lan_ip()}:{phone_port}/?key={PHONE_KEY}"
        print(f"  PHONE (same Wi-Fi): {PHONE_URL}")
        print("  First time on the phone: tap 'Advanced' -> 'Proceed' (private certificate).")
        print("  If Windows Firewall asks, allow 'Private networks'.")
    print("  Press CTRL+C to stop.\n")
    threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    # This computer only; phone mode adds the key-protected HTTPS address above.
    app.run(host="127.0.0.1", port=port, threaded=True, debug=False)
