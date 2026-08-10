import cv2
import base64
import time

class AstraEyes:
    def __init__(self, camera_index=0):
        self.camera_index = camera_index

    def snap_photo(self):
        print("[EYES]: Initializing optic sensor...")
        cap = cv2.VideoCapture(self.camera_index)
        
        if not cap.isOpened():
            print("[EYES ERROR]: Cannot access webcam.")
            return None

        try:
            # Let the camera auto-focus and adjust white balance for a second
            time.sleep(1) 
            ret, frame = cap.read()
            
            if not ret:
                print("[EYES ERROR]: Failed to capture frame.")
                return None

            # Convert the raw image to JPEG, then to Base64
            _, buffer = cv2.imencode('.jpg', frame)
            base64_image = base64.b64encode(buffer).decode('utf-8')
            
            print("[EYES]: Snapshot captured and encoded.")
            return base64_image
            
        finally:
            # THIS IS CRITICAL. Always release the hardware.
            cap.release()
    
    def record_video(self, output_path, duration=5):
        """Records a physical video clip to the specified path."""
        print(f"[EYES]: Initializing temporal optic capture for {duration} seconds...")
        cap = cv2.VideoCapture(self.camera_index)
        
        if not cap.isOpened():
            print("[EYES ERROR]: Cannot access webcam for video.")
            return False

        # Setup MP4 codec and video writer
        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        fps = 20.0
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        out = cv2.VideoWriter(output_path, fourcc, fps, (width, height))

        start_time = time.time()
        while int(time.time() - start_time) < duration:
            ret, frame = cap.read()
            if ret:
                out.write(frame)
            else:
                break
                
        cap.release()
        out.release()
        print("[EYES]: Video capture complete.")
        return True