# # yolo_rtsp_api.py
# import os, time, json, threading
# from collections import deque
# from queue import Queue

# import cv2, numpy as np, requests
# from flask import Flask, Response, request, make_response
# from flask_cors import CORS

# # ---------- CONFIG ----------
# CAMERA_CONFIG = {
#     0: "rtsp://admin:L2A90C32@10.217.154.111:554/cam/realmonitor?channel=1&subtype=0",
#     # add others if you have them, e.g. 1: "rtsp://user:pass@addr/..."
# }
# YOLO_MODEL = "yolov8s-pose.pt"
# IMG_SIZE = 640
# SAVE_DIR = r"D:\Gemastik2025\yolo_action_clips"
# EVENT_LOG = r"D:\Gemastik2025\yolo_events.jsonl"
# FPS_ESTIMATE = 20

# DIST_THRESH = 0.20
# HAND_HEIGHT_ABOVE_HEAD = 0.06
# PROXIMITY_THRESH = 0.35
# IOU_OVERLAP_THRESH = 0.12

# SMOOTH_FRAMES = 3
# SAVE_PRE_FRAMES = 70
# SAVE_POST_FRAMES = 50

# TELEGRAM_BOT_TOKEN = "7988072949:AAGT5ekoXZy-gFRESMu-7uIqmi7QanWWVwI"
# TELEGRAM_CHAT_ID = 5612847542  # <-- SET TO YOUR GROUP CHAT ID (negative)
# TG_COOLDOWN = 10

# os.makedirs(SAVE_DIR, exist_ok=True)
# app = Flask(__name__)
# CORS(app)

# latest_frames = {}
# frame_locks = {}
# sse_queue = Queue()
# _tg_last_send = 0
# _tg_lock = threading.Lock()



# def save_image(frame, cam_idx, label="event"):
#     """
#     Simpan frame sebagai gambar di direktori SAVE_DIR
#     """
#     ts = time.strftime("%Y%m%d_%H%M%S")
#     safe_label = label.replace(" ", "_")
#     path = os.path.join(SAVE_DIR, f"{safe_label}_{ts}_cam{cam_idx}.jpg")
#     cv2.imwrite(path, frame)
#     print(f"[SAVE] image saved: {path}")
#     return path


# def safe_log(ev):
#     try:
#         with open(EVENT_LOG, "a", encoding="utf-8") as f:
#             f.write(json.dumps(ev, default=str, ensure_ascii=False) + "\n")
#     except Exception as e:
#         print("log write error", e)

# def send_telegram(text):
#     global _tg_last_send
#     with _tg_lock:
#         now = time.time()
#         if now - _tg_last_send < TG_COOLDOWN:
#             return False, "local-cooldown"
#         url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
#         payload = {"chat_id": TELEGRAM_CHAT_ID, "text": text}
#         try:
#             r = requests.post(url, data=payload, timeout=8)
#             _tg_last_send = now
#             try:
#                 j = r.json()
#                 if j.get("error_code") == 429:
#                     retry = j.get("parameters",{}).get("retry_after",5)
#                     print("[TG] 429, sleep", retry)
#                     time.sleep(retry)
#                     return False, r.text
#             except Exception:
#                 pass
#             return r.ok, r.text
#         except Exception as e:
#             return False, str(e)

# def event_emit(ev):
#     safe_log(ev)
#     try:
#         sse_queue.put_nowait(ev)
#     except Exception:
#         pass

# @app.route('/status')
# def status():
#     return {"running": True, "cameras": list(CAMERA_CONFIG.keys())}

# @app.route('/snapshot')
# def snapshot():
#     cam = int(request.args.get('cam', 0))
#     if cam not in latest_frames:
#         return "no such camera", 404
#     with frame_locks[cam]:
#         f = latest_frames[cam]
#         if f is None:
#             return "no frame", 503
#         ok, jpg = cv2.imencode('.jpg', f)
#         if not ok:
#             return "encode error", 500
#     resp = make_response(jpg.tobytes())
#     resp.headers.set('Content-Type', 'image/jpeg')
#     return resp

# @app.route('/video_feed')
# def video_feed():
#     cam = int(request.args.get('cam', 0))
#     if cam not in latest_frames:
#         def blank():
#             while True:
#                 h,w = 360,640
#                 blank = 255*np.ones((h,w,3), dtype=np.uint8)
#                 ok, jpg = cv2.imencode('.jpg', blank)
#                 yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + jpg.tobytes() + b'\r\n')
#                 time.sleep(0.2)
#         return Response(blank(), mimetype='multipart/x-mixed-replace; boundary=frame')
#     lock = frame_locks[cam]
#     def gen():
#         while True:
#             with lock:
#                 f = None if latest_frames.get(cam) is None else latest_frames[cam].copy()
#             if f is None:
#                 h,w = 360,640
#                 blank = 255*np.ones((h,w,3), dtype=np.uint8)
#                 ok,jpg = cv2.imencode('.jpg', blank)
#             else:
#                 ok,jpg = cv2.imencode('.jpg', f)
#             if not ok:
#                 time.sleep(0.05); continue
#             yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + jpg.tobytes() + b'\r\n')
#             time.sleep(0.04)
#     return Response(gen(), mimetype='multipart/x-mixed-replace; boundary=frame')

# @app.route('/events/stream')
# def sse_stream():
#     def gen():
#         while True:
#             try:
#                 ev = sse_queue.get(timeout=0.5)
#             except Exception:
#                 ev = None
#             if ev is not None:
#                 yield f"data: {json.dumps(ev, default=str, ensure_ascii=False)}\n\n"
#             else:
#                 yield ": keepalive\n\n"
#             time.sleep(0.01)
#     return Response(gen(), mimetype='text/event-stream')

# # ---- Camera thread with detection logic ----
# class CameraThread(threading.Thread):
#     def __init__(self, cam_idx, rtsp):
#         super().__init__(daemon=True)
#         self.cam = cam_idx
#         self.rtsp = rtsp
#         latest_frames[self.cam] = None
#         frame_locks[self.cam] = threading.Lock()
#         self.frame_ring = deque(maxlen=SAVE_PRE_FRAMES)
#         self.post_record = 0
#         self.recording_frames = []
#         self.last_event_ts = 0

#     def connect(self):
#         cap = cv2.VideoCapture(self.rtsp)
#         if not cap.isOpened():
#             time.sleep(2)
#             return self.connect()
#         print(f"[CAM {self.cam}] RTSP connected")
#         return cap

#     def load_model(self):
#         from ultralytics import YOLO
#         print(f"[CAM {self.cam}] Loading model {YOLO_MODEL}")
#         self.model = YOLO(YOLO_MODEL)

#     def run(self):
#         try:
#             self.load_model()
#         except Exception as e:
#             print("model load failed", e)
#             return
#         cap = self.connect()
#         lapor_cnt = hug_cnt = crowd_cnt = 0
#         while True:
#             ret, frame = cap.read()
#             if not ret:
#                 try: cap.release()
#                 except: pass
#                 cap = self.connect()
#                 continue
#             orig = frame.copy()
#             self.frame_ring.append(orig.copy())
#             try:
#                 results = self.model(orig, imgsz=IMG_SIZE, conf=0.3, verbose=False)[0]
#             except Exception as e:
#                 print("inference error", e)
#                 time.sleep(0.2)
#                 continue

#             # boxes extraction
#             boxes = []
#             try:
#                 if hasattr(results, "boxes") and results.boxes is not None and len(results.boxes)>0:
#                     try:
#                         xyxy = results.boxes.xyxy.cpu().numpy()
#                     except Exception:
#                         xyxy = np.array(results.boxes.xyxy) if results.boxes.xyxy is not None else None
#                     if xyxy is not None:
#                         for b in xyxy:
#                             boxes.append([int(b[0]), int(b[1]), int(b[2]), int(b[3])])
#             except Exception:
#                 boxes = []

#             # keypoints parsing (robust)
#             kpts_list = []
#             kp_obj = getattr(results, "keypoints", None)
#             kdata = None
#             if kp_obj is not None:
#                 try:
#                     if hasattr(kp_obj, "xy"): kdata = kp_obj.xy.cpu().numpy()
#                     elif hasattr(kp_obj, "xyn"): kdata = kp_obj.xyn.cpu().numpy()
#                     elif hasattr(kp_obj, "data"): kdata = kp_obj.data.cpu().numpy()
#                     else:
#                         try: kdata = kp_obj.numpy()
#                         except Exception: kdata = np.array(kp_obj)
#                 except Exception:
#                     kdata = None
#             if kdata is not None:
#                 if isinstance(kdata, np.ndarray) and kdata.size!=0:
#                     if kdata.ndim==3:
#                         for i in range(kdata.shape[0]):
#                             kp = kdata[i]
#                             if kp.shape[1]>=2: kpts_list.append(kp[:,:2].astype(float))
#                             else: kpts_list.append(None)
#                     elif kdata.ndim==2:
#                         if len(boxes)>0 and kdata.shape[0]==len(boxes):
#                             for i in range(kdata.shape[0]):
#                                 row = kdata[i].ravel()
#                                 if row.size%3==0:
#                                     kp = row.reshape(-1,3)[:,:2]; kpts_list.append(kp.astype(float))
#                                 elif row.size%2==0:
#                                     kp = row.reshape(-1,2); kpts_list.append(kp.astype(float))
#                                 else:
#                                     kpts_list.append(None)
#                         else:
#                             kpts_list = [None]*len(boxes)
#                     else:
#                         kpts_list = [None]*len(boxes)
#                 else:
#                     kpts_list = [None]*len(boxes)
#             else:
#                 kpts_list = [None]*len(boxes)

#             if len(kpts_list) < len(boxes):
#                 kpts_list += [None]*(len(boxes)-len(kpts_list))
#             elif len(kpts_list) > len(boxes):
#                 kpts_list = kpts_list[:len(boxes)]

#             n = len(boxes)
#             lapor_detected = [False]*n
#             for i in range(n):
#                 kpts = kpts_list[i]
#                 if kpts is None: continue
#                 try:
#                     kpts = np.array(kpts, dtype=float)
#                     if np.isnan(kpts).any(): continue
#                     if kpts.ndim!=2 or kpts.shape[1]<2 or kpts.shape[0]<11: continue
#                 except Exception:
#                     continue
#                 try:
#                     left_w = kpts[9]; right_w = kpts[10]
#                     head_y = np.mean([kpts[0,1], kpts[1,1], kpts[2,1]])
#                     person_h = np.max(kpts[:,1]) - np.min(kpts[:,1]) + 1e-6
#                     dist = np.linalg.norm(left_w - right_w)
#                     dist_norm = dist / person_h
#                     hands_mean_y = (left_w[1] + right_w[1]) / 2.0
#                     height_ratio = (head_y - hands_mean_y) / person_h
#                     if (height_ratio > HAND_HEIGHT_ABOVE_HEAD) and (dist_norm < DIST_THRESH):
#                         lapor_detected[i] = True
#                 except Exception:
#                     lapor_detected[i] = False

#             # centroids etc.
#             centroids = []
#             for i in range(n):
#                 b = boxes[i] if i < len(boxes) else None
#                 if b:
#                     centroids.append(np.array([(b[0]+b[2])/2.0, (b[1]+b[3])/2.0]))
#                 else:
#                     k = kpts_list[i] if i < len(kpts_list) else None
#                     if k is not None:
#                         centroids.append(np.array([np.mean(k[:,0]), np.mean(k[:,1])]))
#                     else:
#                         centroids.append(np.array([0.0,0.0]))
#             heights = []
#             for k in kpts_list:
#                 if k is not None:
#                     try: heights.append(np.max(k[:,1]) - np.min(k[:,1]))
#                     except: pass
#             avg_h = np.mean(heights) if len(heights)>0 else 1.0

#             close_pairs = []
#             overlap_pairs = []
#             def iou(boxA, boxB):
#                 xA = max(boxA[0], boxB[0]); yA = max(boxA[1], boxB[1])
#                 xB = min(boxA[2], boxB[2]); yB = min(boxA[3], boxB[3])
#                 interW = max(0, xB - xA); interH = max(0, yB - yA)
#                 interA = interW * interH
#                 areaA = max(1, (boxA[2]-boxA[0])) * max(1, (boxA[3]-boxA[1]))
#                 areaB = max(1, (boxB[2]-boxB[0])) * max(1, (boxB[3]-boxB[1]))
#                 return interA / (areaA + areaB - interA + 1e-6)

#             for i in range(n):
#                 for j in range(i+1, n):
#                     if avg_h>0:
#                         dnorm = np.linalg.norm(centroids[i]-centroids[j])/(avg_h+1e-6)
#                     else:
#                         dnorm = 1.0
#                     if dnorm < PROXIMITY_THRESH: close_pairs.append((i,j))
#                     if iou(boxes[i], boxes[j]) > IOU_OVERLAP_THRESH: overlap_pairs.append((i,j))

#             # clusters
#             adj = {i:set() for i in range(n)}
#             for (a,b) in close_pairs:
#                 adj[a].add(b); adj[b].add(a)
#             visited=set(); clusters=[]
#             for i in range(n):
#                 if i in visited: continue
#                 stack=[i]; comp=[]
#                 while stack:
#                     cur = stack.pop()
#                     if cur in visited: continue
#                     visited.add(cur); comp.append(cur)
#                     for nei in adj[cur]:
#                         if nei not in visited: stack.append(nei)
#                 clusters.append(comp)
#             crowd_groups = [c for c in clusters if len(c)>=2]

#             # smoothing counters
#             if any(lapor_detected): lapor_cnt = min(SMOOTH_FRAMES, lapor_cnt+1)
#             else: lapor_cnt = max(0, lapor_cnt-1)
#             if len(overlap_pairs)>0: hug_cnt = min(SMOOTH_FRAMES, hug_cnt+1)
#             else: hug_cnt = max(0, hug_cnt-1)
#             if len(crowd_groups)>0: crowd_cnt = min(SMOOTH_FRAMES, crowd_cnt+1)
#             else: crowd_cnt = max(0, crowd_cnt-1)

#             # events
#             now = time.time()
#             events = []
#             triggered = False
#             if lapor_cnt >= SMOOTH_FRAMES:
#                 triggered=True
#                 events.append({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "event":"LAPOR", "persons":[i for i,v in enumerate(lapor_detected) if v], "n_persons": n})
#             if hug_cnt >= SMOOTH_FRAMES:
#                 triggered=True
#                 events.append({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "event":"IKHTILAT", "pairs":overlap_pairs, "n_persons":n})
#             if crowd_cnt >= SMOOTH_FRAMES:
#                 triggered=True
#                 events.append({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "event":"KHALWAT", "clusters":crowd_groups, "n_persons":n})

#             if triggered and (now - self.last_event_ts > 1.0):
#                 self.last_event_ts = now
#                 self.post_record = SAVE_POST_FRAMES
#                 self.recording_frames = list(self.frame_ring)[:]
#                 for ev in events:
#                     ev_payload = {
#                         "id": f"EV-{int(time.time())}",
#                         "ts": ev.get("ts"),
#                         "event": ev.get("event"),
#                         "n_persons": ev.get("n_persons"),
#                         "details": {k:ev.get(k) for k in ev.keys() if k not in ('ts','event','n_persons')},
#                         "camera": self.cam
#                     }
#                     event_emit(ev_payload)
#                     summary = f"[{ev_payload['event']}] detected at {ev_payload['ts']} cam:{self.cam} persons:{ev_payload['n_persons']}"
#                     ok, resp = send_telegram(summary)
#                     print(f"[CAM {self.cam} TG] {ok} {resp}")

#             # annotate
#             annotated = orig.copy()
#             for b in boxes:
#                 x1,y1,x2,y2 = b
#                 cv2.rectangle(annotated, (x1,y1), (x2,y2), (255,0,255), 2)
#             summary_text = "NORMAL"
#             if lapor_cnt >= SMOOTH_FRAMES: summary_text = "LAPOR"
#             elif hug_cnt >= SMOOTH_FRAMES: summary_text = "IKHTILAT"
#             elif crowd_cnt >= SMOOTH_FRAMES: summary_text = "KHALWAT"
#             cv2.putText(annotated, f"CAM {self.cam} - {summary_text}", (10,30), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0,255,0), 2)

#             # publish latest frame
#             try:
#                 h,w = annotated.shape[:2]
#                 if w > 900:
#                     scale = 900.0 / w
#                     small = cv2.resize(annotated, (int(w*scale), int(h*scale)))
#                 else:
#                     small = annotated
#                 with frame_locks[self.cam]:
#                     latest_frames[self.cam] = small.copy()
#             except Exception:
#                 with frame_locks[self.cam]:
#                     latest_frames[self.cam] = annotated.copy()

#             # post-record handling
#             if self.post_record > 0:
#                 self.recording_frames.append(orig.copy())
#                 self.post_record -= 1
#                 if self.post_record == 0 and self.recording_frames:
#                     # save clip in background
#                     def saver(frames, label):
#                         ts = time.strftime("%Y%m%d_%H%M%S")
#                         path = os.path.join(SAVE_DIR, f"{label}_{ts}.mp4")
#                         h,w = frames[0].shape[:2]
#                         out = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), FPS_ESTIMATE, (w,h))
#                         for f in frames: out.write(f)
#                         out.release()
#                         print("[SAVE] clip saved:", path)
#                     threading.Thread(target=saver, args=(self.recording_frames.copy(), f"cam{self.cam}_event"), daemon=True).start()
#                     self.recording_frames = []

#             time.sleep(0.001)

# # start camera threads
# def start_cam_threads():
#     for cam_idx, url in CAMERA_CONFIG.items():
#         t = CameraThread(cam_idx, url)
#         t.start()


# def send_telegram_image(image_path, caption=""):
#     """Send a photo to Telegram with optional caption."""
#     global _tg_last_send
#     with _tg_lock:
#         now = time.time()
#         if now - _tg_last_send < TG_COOLDOWN:
#             return False, "local-cooldown"
#         url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto"
#         payload = {
#             "chat_id": TELEGRAM_CHAT_ID,
#             "caption": caption
#         }
#         try:
#             # Open image file in binary mode
#             with open(image_path, 'rb') as f:
#                 files = {'photo': f}
#                 response = requests.post(url, data=payload, files=files, timeout=15)
#                 _tg_last_send = now
#                 return response.ok, response.text
#         except Exception as e:
#             return False, str(e)

# if __name__ == "__main__":
#     start_cam_threads()
#     app.run(host="0.0.0.0", port=5000, threaded=True)


# yolo_rtsp_api.py
import os, time, json, threading
from collections import deque
from queue import Queue

import cv2, numpy as np, requests
from flask import Flask, Response, request, make_response
from flask_cors import CORS

# ---------- CONFIG ----------
CAMERA_CONFIG = {
    0: "rtsp://admin:L2A90C32@10.217.154.111:554/cam/realmonitor?channel=1&subtype=0",
    # add others if you have them, e.g. 1: "rtsp://user:pass@addr/..."
}
YOLO_MODEL = "yolov8s-pose.pt"
IMG_SIZE = 640
SAVE_DIR = r"D:\Gemastik2025\yolo_action_clips"
EVENT_LOG = r"D:\Gemastik2025\yolo_events.jsonl"
FPS_ESTIMATE = 20

DIST_THRESH = 0.20
HAND_HEIGHT_ABOVE_HEAD = 0.06
PROXIMITY_THRESH = 0.35
IOU_OVERLAP_THRESH = 0.12

SMOOTH_FRAMES = 3
SAVE_PRE_FRAMES = 70
SAVE_POST_FRAMES = 50

TELEGRAM_BOT_TOKEN = "7988072949:AAGT5ekoXZy-gFRESMu-7uIqmi7QanWWVwI"
TELEGRAM_CHAT_ID = 5612847542  # <-- SET TO YOUR GROUP CHAT ID (negative)
TG_COOLDOWN = 10

os.makedirs(SAVE_DIR, exist_ok=True)
app = Flask(__name__)
CORS(app)

latest_frames = {}
frame_locks = {}
sse_queue = Queue()
_tg_last_send = 0
_tg_lock = threading.Lock()

# ==================== TAMBAHAN FUNGSI UNTUK GAMBAR ====================
def save_image(frame, cam_idx, label="event"):
    """
    Simpan frame sebagai gambar di direktori SAVE_DIR
    """
    ts = time.strftime("%Y%m%d_%H%M%S")
    safe_label = label.replace(" ", "_")
    path = os.path.join(SAVE_DIR, f"{safe_label}_{ts}_cam{cam_idx}.jpg")
    cv2.imwrite(path, frame)
    print(f"[SAVE] image saved: {path}")
    return path

def send_telegram_image(image_path, caption=""):
    """Send a photo to Telegram with optional caption."""
    global _tg_last_send
    with _tg_lock:
        now = time.time()
        if now - _tg_last_send < TG_COOLDOWN:
            return False, "local-cooldown"
        # Perbaikan: Tidak ada spasi di URL
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto"
        payload = {
            "chat_id": TELEGRAM_CHAT_ID,
            "caption": caption
        }
        try:
            # Open image file in binary mode
            with open(image_path, 'rb') as f:
                files = {'photo': f}
                response = requests.post(url, data=payload, files=files, timeout=15)
                _tg_last_send = now
                return response.ok, response.text
        except Exception as e:
            return False, str(e)
# ==================== AKHIR TAMBAHAN FUNGSI UNTUK GAMBAR ====================

def safe_log(ev):
    try:
        with open(EVENT_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, default=str, ensure_ascii=False) + "\n")
    except Exception as e:
        print("log write error", e)

def send_telegram(text):
    global _tg_last_send
    with _tg_lock:
        now = time.time()
        if now - _tg_last_send < TG_COOLDOWN:
            return False, "local-cooldown"
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = {"chat_id": TELEGRAM_CHAT_ID, "text": text}
        try:
            r = requests.post(url, data=payload, timeout=8)
            _tg_last_send = now
            try:
                j = r.json()
                if j.get("error_code") == 429:
                    retry = j.get("parameters",{}).get("retry_after",5)
                    print("[TG] 429, sleep", retry)
                    time.sleep(retry)
                    return False, r.text
            except Exception:
                pass
            return r.ok, r.text
        except Exception as e:
            return False, str(e)

def event_emit(ev):
    safe_log(ev)
    try:
        sse_queue.put_nowait(ev)
    except Exception:
        pass

@app.route('/status')
def status():
    return {"running": True, "cameras": list(CAMERA_CONFIG.keys())}

@app.route('/snapshot')
def snapshot():
    cam = int(request.args.get('cam', 0))
    if cam not in latest_frames:
        return "no such camera", 404
    with frame_locks[cam]:
        f = latest_frames[cam]
        if f is None:
            return "no frame", 503
        ok, jpg = cv2.imencode('.jpg', f)
        if not ok:
            return "encode error", 500
    resp = make_response(jpg.tobytes())
    resp.headers.set('Content-Type', 'image/jpeg')
    return resp

@app.route('/video_feed')
def video_feed():
    cam = int(request.args.get('cam', 0))
    if cam not in latest_frames:
        def blank():
            while True:
                h,w = 360,640
                blank = 255*np.ones((h,w,3), dtype=np.uint8)
                ok, jpg = cv2.imencode('.jpg', blank)
                yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + jpg.tobytes() + b'\r\n')
                time.sleep(0.2)
        return Response(blank(), mimetype='multipart/x-mixed-replace; boundary=frame')
    lock = frame_locks[cam]
    def gen():
        while True:
            with lock:
                f = None if latest_frames.get(cam) is None else latest_frames[cam].copy()
            if f is None:
                h,w = 360,640
                blank = 255*np.ones((h,w,3), dtype=np.uint8)
                ok,jpg = cv2.imencode('.jpg', blank)
            else:
                ok,jpg = cv2.imencode('.jpg', f)
            if not ok:
                time.sleep(0.05); continue
            yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + jpg.tobytes() + b'\r\n')
            time.sleep(0.04)
    return Response(gen(), mimetype='multipart/x-mixed-replace; boundary=frame')

@app.route('/events/stream')
def sse_stream():
    def gen():
        while True:
            try:
                ev = sse_queue.get(timeout=0.5)
            except Exception:
                ev = None
            if ev is not None:
                yield f"data: {json.dumps(ev, default=str, ensure_ascii=False)}\n\n"
            else:
                yield ": keepalive\n\n"
            time.sleep(0.01)
    return Response(gen(), mimetype='text/event-stream')

# ---- Camera thread with detection logic ----
class CameraThread(threading.Thread):
    def __init__(self, cam_idx, rtsp):
        super().__init__(daemon=True)
        self.cam = cam_idx
        self.rtsp = rtsp
        latest_frames[self.cam] = None
        frame_locks[self.cam] = threading.Lock()
        self.frame_ring = deque(maxlen=SAVE_PRE_FRAMES)
        self.post_record = 0
        self.recording_frames = []
        self.last_event_ts = 0

    def connect(self):
        cap = cv2.VideoCapture(self.rtsp)
        if not cap.isOpened():
            time.sleep(2)
            return self.connect()
        print(f"[CAM {self.cam}] RTSP connected")
        return cap

    def load_model(self):
        from ultralytics import YOLO
        print(f"[CAM {self.cam}] Loading model {YOLO_MODEL}")
        self.model = YOLO(YOLO_MODEL)

    def run(self):
        try:
            self.load_model()
        except Exception as e:
            print("model load failed", e)
            return
        cap = self.connect()
        lapor_cnt = hug_cnt = crowd_cnt = 0
        while True:
            ret, frame = cap.read()
            if not ret:
                try: cap.release()
                except: pass
                cap = self.connect()
                continue
            orig = frame.copy()
            self.frame_ring.append(orig.copy())
            try:
                results = self.model(orig, imgsz=IMG_SIZE, conf=0.3, verbose=False)[0]
            except Exception as e:
                print("inference error", e)
                time.sleep(0.2)
                continue

            # boxes extraction
            boxes = []
            try:
                if hasattr(results, "boxes") and results.boxes is not None and len(results.boxes)>0:
                    try:
                        xyxy = results.boxes.xyxy.cpu().numpy()
                    except Exception:
                        xyxy = np.array(results.boxes.xyxy) if results.boxes.xyxy is not None else None
                    if xyxy is not None:
                        for b in xyxy:
                            boxes.append([int(b[0]), int(b[1]), int(b[2]), int(b[3])])
            except Exception:
                boxes = []

            # keypoints parsing (robust)
            kpts_list = []
            kp_obj = getattr(results, "keypoints", None)
            kdata = None
            if kp_obj is not None:
                try:
                    if hasattr(kp_obj, "xy"): kdata = kp_obj.xy.cpu().numpy()
                    elif hasattr(kp_obj, "xyn"): kdata = kp_obj.xyn.cpu().numpy()
                    elif hasattr(kp_obj, "data"): kdata = kp_obj.data.cpu().numpy()
                    else:
                        try: kdata = kp_obj.numpy()
                        except Exception: kdata = np.array(kp_obj)
                except Exception:
                    kdata = None
            if kdata is not None:
                if isinstance(kdata, np.ndarray) and kdata.size!=0:
                    if kdata.ndim==3:
                        for i in range(kdata.shape[0]):
                            kp = kdata[i]
                            if kp.shape[1]>=2: kpts_list.append(kp[:,:2].astype(float))
                            else: kpts_list.append(None)
                    elif kdata.ndim==2:
                        if len(boxes)>0 and kdata.shape[0]==len(boxes):
                            for i in range(kdata.shape[0]):
                                row = kdata[i].ravel()
                                if row.size%3==0:
                                    kp = row.reshape(-1,3)[:,:2]; kpts_list.append(kp.astype(float))
                                elif row.size%2==0:
                                    kp = row.reshape(-1,2); kpts_list.append(kp.astype(float))
                                else:
                                    kpts_list.append(None)
                        else:
                            kpts_list = [None]*len(boxes)
                    else:
                        kpts_list = [None]*len(boxes)
                else:
                    kpts_list = [None]*len(boxes)
            else:
                kpts_list = [None]*len(boxes)

            if len(kpts_list) < len(boxes):
                kpts_list += [None]*(len(boxes)-len(kpts_list))
            elif len(kpts_list) > len(boxes):
                kpts_list = kpts_list[:len(boxes)]

            n = len(boxes)
            lapor_detected = [False]*n
            for i in range(n):
                kpts = kpts_list[i]
                if kpts is None: continue
                try:
                    kpts = np.array(kpts, dtype=float)
                    if np.isnan(kpts).any(): continue
                    if kpts.ndim!=2 or kpts.shape[1]<2 or kpts.shape[0]<11: continue
                except Exception:
                    continue
                try:
                    left_w = kpts[9]; right_w = kpts[10]
                    head_y = np.mean([kpts[0,1], kpts[1,1], kpts[2,1]])
                    person_h = np.max(kpts[:,1]) - np.min(kpts[:,1]) + 1e-6
                    dist = np.linalg.norm(left_w - right_w)
                    dist_norm = dist / person_h
                    hands_mean_y = (left_w[1] + right_w[1]) / 2.0
                    height_ratio = (head_y - hands_mean_y) / person_h
                    if (height_ratio > HAND_HEIGHT_ABOVE_HEAD) and (dist_norm < DIST_THRESH):
                        lapor_detected[i] = True
                except Exception:
                    lapor_detected[i] = False

            # centroids etc.
            centroids = []
            for i in range(n):
                b = boxes[i] if i < len(boxes) else None
                if b:
                    centroids.append(np.array([(b[0]+b[2])/2.0, (b[1]+b[3])/2.0]))
                else:
                    k = kpts_list[i] if i < len(kpts_list) else None
                    if k is not None:
                        centroids.append(np.array([np.mean(k[:,0]), np.mean(k[:,1])]))
                    else:
                        centroids.append(np.array([0.0,0.0]))
            heights = []
            for k in kpts_list:
                if k is not None:
                    try: heights.append(np.max(k[:,1]) - np.min(k[:,1]))
                    except: pass
            avg_h = np.mean(heights) if len(heights)>0 else 1.0

            close_pairs = []
            overlap_pairs = []
            def iou(boxA, boxB):
                xA = max(boxA[0], boxB[0]); yA = max(boxA[1], boxB[1])
                xB = min(boxA[2], boxB[2]); yB = min(boxA[3], boxB[3])
                interW = max(0, xB - xA); interH = max(0, yB - yA)
                interA = interW * interH
                areaA = max(1, (boxA[2]-boxA[0])) * max(1, (boxA[3]-boxA[1]))
                areaB = max(1, (boxB[2]-boxB[0])) * max(1, (boxB[3]-boxB[1]))
                return interA / (areaA + areaB - interA + 1e-6)

            for i in range(n):
                for j in range(i+1, n):
                    if avg_h>0:
                        dnorm = np.linalg.norm(centroids[i]-centroids[j])/(avg_h+1e-6)
                    else:
                        dnorm = 1.0
                    if dnorm < PROXIMITY_THRESH: close_pairs.append((i,j))
                    if iou(boxes[i], boxes[j]) > IOU_OVERLAP_THRESH: overlap_pairs.append((i,j))

            # clusters
            adj = {i:set() for i in range(n)}
            for (a,b) in close_pairs:
                adj[a].add(b); adj[b].add(a)
            visited=set(); clusters=[]
            for i in range(n):
                if i in visited: continue
                stack=[i]; comp=[]
                while stack:
                    cur = stack.pop()
                    if cur in visited: continue
                    visited.add(cur); comp.append(cur)
                    for nei in adj[cur]:
                        if nei not in visited: stack.append(nei)
                clusters.append(comp)
            crowd_groups = [c for c in clusters if len(c)>=2]

            # smoothing counters
            if any(lapor_detected): lapor_cnt = min(SMOOTH_FRAMES, lapor_cnt+1)
            else: lapor_cnt = max(0, lapor_cnt-1)
            if len(overlap_pairs)>0: hug_cnt = min(SMOOTH_FRAMES, hug_cnt+1)
            else: hug_cnt = max(0, hug_cnt-1)
            if len(crowd_groups)>0: crowd_cnt = min(SMOOTH_FRAMES, crowd_cnt+1)
            else: crowd_cnt = max(0, crowd_cnt-1)

            # events
            now = time.time()
            events = []
            triggered = False
            if lapor_cnt >= SMOOTH_FRAMES:
                triggered=True
                events.append({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "event":"LAPOR", "persons":[i for i,v in enumerate(lapor_detected) if v], "n_persons": n})
            if hug_cnt >= SMOOTH_FRAMES:
                triggered=True
                events.append({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "event":"KHALWAT", "pairs":overlap_pairs, "n_persons":n})
            if crowd_cnt >= SMOOTH_FRAMES:
                triggered=True
                events.append({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "event":"IKHTILAT", "clusters":crowd_groups, "n_persons":n})

            if triggered and (now - self.last_event_ts > 1.0):
                self.last_event_ts = now
                self.post_record = SAVE_POST_FRAMES
                self.recording_frames = list(self.frame_ring)[:]
                for ev in events:
                    # Save image of the event frame
                    event_image_path = save_image(orig, self.cam, ev["event"])
                    
                    # Create event payload with image path
                    ev_payload = {
                        "id": f"EV-{int(time.time())}",
                        "ts": ev.get("ts"),
                        "event": ev.get("event"),
                        "n_persons": ev.get("n_persons"),
                        "details": {k:ev.get(k) for k in ev.keys() if k not in ('ts','event','n_persons')},
                        "camera": self.cam,
                        "image_path": event_image_path
                    }
                    event_emit(ev_payload)
                    summary = f"[{ev_payload['event']}] detected at {ev_payload['ts']} cam:{ev_payload['camera']} persons:{ev_payload['n_persons']}"
                    ok, resp = send_telegram_image(ev_payload["image_path"], summary)
                    print(f"[CAM {self.cam} TG] {ok} {resp}")

            # annotate
            annotated = orig.copy()
            for b in boxes:
                x1,y1,x2,y2 = b
                cv2.rectangle(annotated, (x1,y1), (x2,y2), (255,0,255), 2)
            summary_text = "NORMAL"
            if lapor_cnt >= SMOOTH_FRAMES: summary_text = "LAPOR"
            elif hug_cnt >= SMOOTH_FRAMES: summary_text = "IKHTILAT"
            elif crowd_cnt >= SMOOTH_FRAMES: summary_text = "KHALWAT"
            cv2.putText(annotated, f"CAM {self.cam} - {summary_text}", (10,30), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0,255,0), 2)

            # publish latest frame
            try:
                h,w = annotated.shape[:2]
                if w > 900:
                    scale = 900.0 / w
                    small = cv2.resize(annotated, (int(w*scale), int(h*scale)))
                else:
                    small = annotated
                with frame_locks[self.cam]:
                    latest_frames[self.cam] = small.copy()
            except Exception:
                with frame_locks[self.cam]:
                    latest_frames[self.cam] = annotated.copy()

            # post-record handling
            if self.post_record > 0:
                self.recording_frames.append(orig.copy())
                self.post_record -= 1
                if self.post_record == 0 and self.recording_frames:
                    # save clip in background
                    def saver(frames, label):
                        ts = time.strftime("%Y%m%d_%H%M%S")
                        path = os.path.join(SAVE_DIR, f"{label}_{ts}.mp4")
                        h,w = frames[0].shape[:2]
                        out = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), FPS_ESTIMATE, (w,h))
                        for f in frames: out.write(f)
                        out.release()
                        print("[SAVE] clip saved:", path)
                    threading.Thread(target=saver, args=(self.recording_frames.copy(), f"cam{self.cam}_event"), daemon=True).start()
                    self.recording_frames = []

            time.sleep(0.001)

# start camera threads
def start_cam_threads():
    for cam_idx, url in CAMERA_CONFIG.items():
        t = CameraThread(cam_idx, url)
        t.start()

if __name__ == "__main__":
    start_cam_threads()
    app.run(host="0.0.0.0", port=5000, threaded=True)