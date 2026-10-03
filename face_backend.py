"""CPU YuNet/SFace backend compatible with Astra's existing face interface.

Models: OpenCV Zoo face_detection_yunet_2023mar and face_recognition_sface_2021dec.
The local similarity threshold is deliberately configurable and still needs
calibration on consenting participants. A match is not authentication.
"""
from __future__ import annotations

import os
from pathlib import Path
import threading

import cv2
import numpy as np


class OpenCVFaces:
    def __init__(self, model_dir=None):
        root = Path(model_dir or Path(__file__).parent / 'models/face-recognition')
        self.detector = cv2.FaceDetectorYN.create(
            str(root / 'face_detection_yunet_2023mar.onnx'), '', (320, 320), 0.9, 0.3, 5000)
        self.recognizer = cv2.FaceRecognizerSF.create(
            str(root / 'face_recognition_sface_2021dec.onnx'), '')
        self.lock = threading.RLock()

    def _detect(self, rgb):
        bgr = cv2.cvtColor(np.ascontiguousarray(rgb, dtype=np.uint8), cv2.COLOR_RGB2BGR)
        with self.lock:
            self.detector.setInputSize((bgr.shape[1], bgr.shape[0]))
            _, rows = self.detector.detect(bgr)
        return bgr, [] if rows is None else rows

    def face_locations(self, rgb):
        _, rows = self._detect(rgb)
        return [(int(r[1]), int(r[0]+r[2]), int(r[1]+r[3]), int(r[0])) for r in rows]

    def face_encodings(self, rgb, known_face_locations=None):
        bgr, rows = self._detect(rgb)
        features = []
        with self.lock:
            for row in rows:
                aligned = self.recognizer.alignCrop(bgr, row)
                feature = self.recognizer.feature(aligned).reshape(-1).copy()
                norm = np.linalg.norm(feature)
                if norm > 1e-9 and np.isfinite(feature).all():
                    features.append(feature / norm)
        return features

    def face_landmarks(self, rgb):
        _, rows = self._detect(rgb)
        result = []
        for row in rows:
            eye1, eye2, nose = tuple(row[4:6]), tuple(row[6:8]), tuple(row[8:10])
            left, right = sorted((eye1, eye2), key=lambda p: p[0])
            result.append({'left_eye': [left]*4, 'right_eye': [right]*4, 'nose_tip': [nose]})
        return result

    def compare_faces(self, known, candidate, tolerance=0.6):
        # SFace cosine is not dlib Euclidean distance. Do not reuse tolerance.
        scores = [float(np.dot(np.asarray(v).reshape(-1), candidate)) for v in known]
        matches = [False] * len(scores)
        if not scores or not np.isfinite(scores).all():
            return matches
        ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        best = ranked[0]
        runner = scores[ranked[1]] if len(ranked) > 1 else -1.0
        threshold = float(os.environ.get('ASTRA_FACE_COSINE_MIN', '0.45'))
        margin = float(os.environ.get('ASTRA_FACE_COSINE_MARGIN', '0.08'))
        if scores[best] >= threshold and scores[best] - runner >= margin:
            matches[best] = True
        return matches

    @staticmethod
    def load_image_file(path):
        from PIL import Image
        return np.asarray(Image.open(path).convert('RGB'))
