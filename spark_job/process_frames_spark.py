import sys, time, json, base64, os, redis, numpy as np, cv2, logging
import mediapipe as mp
from scipy.spatial.transform import Rotation as R
from scipy.spatial import distance as dist
from collections import OrderedDict

# --- Configuración y Constantes ---
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
REDIS_HOST, REDIS_PORT = "redis", 6379
FRAMES_CHANNEL = "frames_channel"
RESULTS_CHANNEL = "attention_results" # Canal de publicación de resultados

# --- Lógica de Detección de Atención (Sin cambios) ---
mp_face_mesh = mp.solutions.face_mesh
mp_drawing = mp.solutions.drawing_utils
mp_drawing_styles = mp.solutions.drawing_styles
LEFT_EYE_IDXS  = [362, 385, 387, 263, 373, 380]
RIGHT_EYE_IDXS = [33, 160, 158, 133, 153, 144]
LEFT_IRIS_IDXS = [474, 475, 476, 477]
RIGHT_IRIS_IDXS = [469, 470, 471, 472]

def get_eye_aspect_ratio(eye_points):
    A = dist.euclidean(eye_points[1], eye_points[5]); B = dist.euclidean(eye_points[2], eye_points[4])
    C = dist.euclidean(eye_points[0], eye_points[3]); return (A + B) / (2.0 * C) if C > 0 else 0.0

def get_gaze_ratio(eye_points, iris_center):
    if iris_center is None or eye_points is None: return 0.0
    eye_center = eye_points.mean(axis=0); gaze_distance = dist.euclidean(iris_center, eye_center)
    eye_width = dist.euclidean(eye_points[0], eye_points[3]); return gaze_distance / eye_width if eye_width > 0 else 0.0

def get_attention_score(face_landmarks, image_shape):
    h, w, _ = image_shape
    face_3d, face_2d = [], []
    for idx, lm in enumerate(face_landmarks.landmark):
        if idx in [33, 263, 1, 61, 291, 199]:
            x, y = int(lm.x * w), int(lm.y * h); face_2d.append([x, y]); face_3d.append([x, y, lm.z])
    if len(face_2d) < 4: return 0.0
    face_2d, face_3d = np.array(face_2d, dtype=np.float64), np.array(face_3d, dtype=np.float64)
    cam_matrix = np.array([[w, 0, w/2], [0, w, h/2], [0, 0, 1]])
    success, rot_vec, _ = cv2.solvePnP(face_3d, face_2d, cam_matrix, np.zeros((4, 1), dtype=np.float64))
    if not success: return 0.0
    rmat, _ = cv2.Rodrigues(rot_vec); angles, _, _, _, _, _ = cv2.RQDecomp3x3(rmat)
    pitch, yaw = angles[0], angles[1]
    pose_score = (max(0, 1 - abs(pitch) / 30.0)) * (max(0, 1 - abs(yaw) / 30.0))
    landmarks_np = np.array([(lm.x * w, lm.y * h) for lm in face_landmarks.landmark])
    avg_ear = (get_eye_aspect_ratio(landmarks_np[LEFT_EYE_IDXS]) + get_eye_aspect_ratio(landmarks_np[RIGHT_EYE_IDXS])) / 2.0
    ear_score = min(1.0, avg_ear / 0.22)
    left_gaze = get_gaze_ratio(landmarks_np[LEFT_EYE_IDXS], landmarks_np[LEFT_IRIS_IDXS].mean(axis=0))
    right_gaze = get_gaze_ratio(landmarks_np[RIGHT_EYE_IDXS], landmarks_np[RIGHT_IRIS_IDXS].mean(axis=0))
    gaze_score = max(0, 1 - (((left_gaze + right_gaze) / 2.0) / 0.20))
    return pose_score * ear_score * gaze_score

class PersonTracker:
    def __init__(self):
        self.next_person_id = 0; self.tracked_persons = OrderedDict()
        self.disappeared_frames = OrderedDict(); self.max_disappeared = 15
    def register(self, centroid):
        self.tracked_persons[self.next_person_id] = centroid
        self.disappeared_frames[self.next_person_id] = 0; self.next_person_id += 1
    def deregister(self, person_id):
        if person_id in self.tracked_persons: del self.tracked_persons[person_id]
        if person_id in self.disappeared_frames: del self.disappeared_frames[person_id]
    def update(self, face_centroids):
        if len(face_centroids) == 0:
            for person_id in list(self.disappeared_frames.keys()):
                self.disappeared_frames[person_id] += 1
                if self.disappeared_frames[person_id] > self.max_disappeared: self.deregister(person_id)
            return self.tracked_persons
        if len(self.tracked_persons) == 0:
            for i in range(len(face_centroids)): self.register(face_centroids[i])
            return self.tracked_persons
        person_ids, person_centroids = list(self.tracked_persons.keys()), list(self.tracked_persons.values())
        D = dist.cdist(np.array(person_centroids), face_centroids)
        if D.size == 0: return self.tracked_persons
        rows = D.min(axis=1).argsort(); cols = D.argmin(axis=1)[rows]
        used_rows, used_cols = set(), set()
        for (row, col) in zip(rows, cols):
            if row in used_rows or col in used_cols: continue
            person_id = person_ids[row]
            self.tracked_persons[person_id], self.disappeared_frames[person_id] = face_centroids[col], 0
            used_rows.add(row); used_cols.add(col)
        unused_rows = set(range(D.shape[0])).difference(used_rows)
        unused_cols = set(range(D.shape[1])).difference(used_cols)
        for row in unused_rows:
            person_id = person_ids[row]
            self.disappeared_frames[person_id] += 1
            if self.disappeared_frames[person_id] > self.max_disappeared: self.deregister(person_id)
        for col in unused_cols: self.register(face_centroids[col])
        return self.tracked_persons

# --- CAMBIO 1: GESTOR DE TRACKERS POR SESIÓN ---
# En lugar de un tracker global, usamos un diccionario para almacenar un tracker para cada session_id.
session_trackers = {}
colors = [(52, 152, 219), (46, 204, 113), (231, 76, 60), (241, 196, 15), (155, 89, 182), (230, 126, 34), (26, 188, 156)]

def process_image(frame_data):
    frame_b64, timestamp, session_id = frame_data['frame'].split(',', 1)[1], frame_data['timestamp'], frame_data['session_id']
    
    # --- CAMBIO 2: OBTENER O CREAR EL TRACKER PARA LA SESIÓN ACTUAL ---
    if session_id not in session_trackers:
        logging.info(f"Nueva sesión detectada: {session_id}. Creando un nuevo tracker.")
        session_trackers[session_id] = PersonTracker()
    tracker = session_trackers[session_id]
    
    image = cv2.imdecode(np.frombuffer(base64.b64decode(frame_b64), np.uint8), cv2.IMREAD_COLOR)

    with mp_face_mesh.FaceMesh(max_num_faces=5, refine_landmarks=True, min_detection_confidence=0.5, min_tracking_confidence=0.5) as face_mesh:
        results = face_mesh.process(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
        centroids, person_results = [], []
        if results.multi_face_landmarks:
            for lm in results.multi_face_landmarks:
                centroids.append((np.mean([p.x for p in lm.landmark]), np.mean([p.y for p in lm.landmark])))
        
        # Usamos el tracker específico de la sesión
        tracked_objects = tracker.update(np.array(centroids))
        
        if results.multi_face_landmarks and tracked_objects:
            unmatched_lms = list(results.multi_face_landmarks)
            for person_id, tracked_centroid in tracked_objects.items():
                if not unmatched_lms: break
                distances = [dist.euclidean((np.mean([p.x for p in lm.landmark]), np.mean([p.y for p in lm.landmark])), tracked_centroid) for lm in unmatched_lms]
                best_match_idx = np.argmin(distances)
                if distances[best_match_idx] < 0.2:
                    associated_landmarks = unmatched_lms.pop(best_match_idx)
                    attention = get_attention_score(associated_landmarks, image.shape)
                    person_results.append({"person_id": person_id, "concentration": attention})
                    lms_np = np.array([(p.x * image.shape[1], p.y * image.shape[0]) for p in associated_landmarks.landmark], dtype=int)
                    x, y, w, h = cv2.boundingRect(lms_np)
                    color = colors[person_id % len(colors)]
                    cv2.rectangle(image, (x, y), (x + w, y + h), color, 2)
                    cv2.putText(image, f"Persona {person_id + 1}", (x, y - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)
        
        _, buffer = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, 90])
        debug_frame = base64.b64encode(buffer).decode('utf-8')
        
        # --- CAMBIO 3: AÑADIR EL CONTADOR DE PERSONAS AL RESULTADO ---
        num_persons_detected = len(tracked_objects)
        
        return {
            "session_id": session_id, 
            "timestamp": timestamp, 
            "results": person_results, 
            "debug_frame": debug_frame,
            "num_persons_detected": num_persons_detected # ¡NUEVO CAMPO!
        }

if __name__ == "__main__":
    redis_client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0)
    pubsub = redis_client.pubsub(ignore_subscribe_messages=True)
    pubsub.subscribe(FRAMES_CHANNEL)
    print(">>> Python Processing Script iniciado y escuchando a Redis... <<<")
    for message in pubsub.listen():
        try:
            frame_data = json.loads(message['data'])
            processed_result = process_image(frame_data)
            if processed_result:
                redis_client.publish(RESULTS_CHANNEL, json.dumps(processed_result))
        except Exception as e:
            logging.error(f"Error procesando mensaje: {e}")