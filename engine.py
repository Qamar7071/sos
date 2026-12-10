from __future__ import annotations

import json
import pickle
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
import torch
import torch.nn as nn

ROOT = Path(__file__).resolve().parent
MODEL_DIR = ROOT / "models"
MODEL_PATH = MODEL_DIR / "final_9_action_motion_bilstm.pth"
FEATURE_PATH = MODEL_DIR / "final_9_action_feature_info.pkl"
CLASS_PATH = MODEL_DIR / "class_names.json"
SEQUENCE_LENGTH = 30
POSE_SIZE = 33 * 4
FACE_SIZE = 478 * 3
HAND_SIZE = 21 * 3
TOTAL_FEATURES = POSE_SIZE + FACE_SIZE + HAND_SIZE + HAND_SIZE

class MotionBiLSTM(nn.Module):
    def __init__(self, input_size, hidden_size, num_layers, num_classes, dropout=0.35):
        super().__init__()
        self.lstm = nn.LSTM(input_size, hidden_size, num_layers, batch_first=True,
                            dropout=dropout, bidirectional=True)
        self.classifier = nn.Sequential(
            nn.Linear(hidden_size * 2, 128), nn.ReLU(), nn.Dropout(dropout),
            nn.Linear(128, 64), nn.ReLU(), nn.Dropout(dropout),
            nn.Linear(64, num_classes)
        )

    def forward(self, x):
        out, _ = self.lstm(x)
        return self.classifier(torch.mean(out, dim=1))

class GestureEngine:
    def __init__(self):
        for path in (MODEL_PATH, FEATURE_PATH, CLASS_PATH):
            if not path.exists():
                raise FileNotFoundError(f"Required model file is missing: {path}")
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        # The checkpoint is a project-provided local file, not downloaded at runtime.
        checkpoint = torch.load(MODEL_PATH, map_location="cpu", weights_only=False)
        with FEATURE_PATH.open("rb") as f:
            info = pickle.load(f)
        # stored as (1, 1, F); flatten so (30, F) - mean stays 2-D and the model gets (1, 30, F)
        self.mean = np.asarray(info["sel_mean"], dtype=np.float32).reshape(-1)
        self.std = np.asarray(info["sel_std"], dtype=np.float32).reshape(-1)
        self.selected_pose = info["selected_pose"]
        self.selected_face = info["selected_face"]
        self.class_names = checkpoint.get("class_names") or json.loads(CLASS_PATH.read_text())
        self.model = MotionBiLSTM(
            checkpoint["input_size"], checkpoint["hidden_size"],
            checkpoint["num_layers"], checkpoint["num_classes"], checkpoint["dropout"]
        ).to(self.device)
        self.model.load_state_dict(checkpoint["model_state_dict"])
        self.model.eval()
        self.validation_accuracy = float(checkpoint.get("best_validation_accuracy", 0.0))
        self.test_accuracy = float(checkpoint.get("test_accuracy", 0.0))

    @staticmethod
    def landmarks_to_vector(results):
        if results.pose_landmarks:
            pose = np.array([[p.x, p.y, p.z, p.visibility]
                             for p in results.pose_landmarks.landmark], dtype=np.float32).flatten()
        else:
            pose = np.zeros(POSE_SIZE, dtype=np.float32)
        if results.face_landmarks:
            face = np.array([[p.x, p.y, p.z] for p in results.face_landmarks.landmark],
                            dtype=np.float32).flatten()
            face = np.pad(face, (0, max(0, FACE_SIZE-len(face))))[:FACE_SIZE]
        else:
            face = np.zeros(FACE_SIZE, dtype=np.float32)
        if results.left_hand_landmarks:
            left = np.array([[p.x, p.y, p.z] for p in results.left_hand_landmarks.landmark],
                            dtype=np.float32).flatten()
        else:
            left = np.zeros(HAND_SIZE, dtype=np.float32)
        if results.right_hand_landmarks:
            right = np.array([[p.x, p.y, p.z] for p in results.right_hand_landmarks.landmark],
                             dtype=np.float32).flatten()
        else:
            right = np.zeros(HAND_SIZE, dtype=np.float32)
        return np.concatenate([pose, face, left, right]).astype(np.float32)[:TOTAL_FEATURES]

    def extract_sequence(self, video_path=None, camera_frame=None):
        mp_holistic = mp.solutions.holistic
        frames = []
        if video_path is not None:
            cap = cv2.VideoCapture(str(video_path))
            if not cap.isOpened():
                raise RuntimeError("Video open nahi ho saki. File format/codec check karein.")
            with mp_holistic.Holistic(static_image_mode=False, model_complexity=1,
                    smooth_landmarks=True, enable_segmentation=False, refine_face_landmarks=True,
                    min_detection_confidence=0.5, min_tracking_confidence=0.5) as holistic:
                while True:
                    ok, frame = cap.read()
                    if not ok: break
                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    frames.append(self.landmarks_to_vector(holistic.process(rgb)))
            cap.release()
        else:
            raise ValueError("A video path is required for sequence extraction")
        if not frames:
            raise RuntimeError("Video mein readable frames nahi mile.")
        if len(frames) >= SEQUENCE_LENGTH:
            ids = np.linspace(0, len(frames)-1, SEQUENCE_LENGTH).astype(int)
            seq = np.asarray(frames, dtype=np.float32)[ids]
        else:
            seq = np.vstack([np.asarray(frames, dtype=np.float32),
                             np.zeros((SEQUENCE_LENGTH-len(frames), TOTAL_FEATURES), dtype=np.float32)])
        return seq

    def prepare(self, raw_sequence):
        pose_offset, face_offset = 0, POSE_SIZE
        left_offset = POSE_SIZE + FACE_SIZE
        right_offset = left_offset + HAND_SIZE
        parts=[]
        for idx in self.selected_pose:
            start=pose_offset+idx*4; parts.append(raw_sequence[:, start:start+4])
        for idx in self.selected_face:
            start=face_offset+idx*3; parts.append(raw_sequence[:, start:start+3])
        parts.append(raw_sequence[:, left_offset:left_offset+HAND_SIZE])
        parts.append(raw_sequence[:, right_offset:right_offset+HAND_SIZE])
        selected=np.concatenate(parts,axis=1)
        delta=np.diff(selected,axis=0,prepend=selected[0:1])
        combined=np.concatenate([selected,delta],axis=1).astype(np.float32)
        normalized=(combined-self.mean)/np.maximum(self.std,1e-6)
        return torch.tensor(normalized,dtype=torch.float32).unsqueeze(0).to(self.device)

    @torch.inference_mode()
    def predict_sequence(self, raw_sequence):
        logits=self.model(self.prepare(raw_sequence))
        probs=torch.softmax(logits,dim=1)[0].cpu().numpy()
        idx=int(np.argmax(probs))
        return self.class_names[idx], float(probs[idx]), sorted(
            [(self.class_names[i],float(probs[i])) for i in range(len(probs))],
            key=lambda x:x[1], reverse=True)

