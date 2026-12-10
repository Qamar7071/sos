from __future__ import annotations

import threading
from collections import deque
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import cv2
import mediapipe as mp
import numpy as np

from engine import GestureEngine, ROOT, SEQUENCE_LENGTH

class App:
    def __init__(self, root):
        self.root=root
        root.title("Silent Signal | Gesture Recognition")
        root.geometry("760x570")
        root.minsize(680,500)
        self.engine=None
        self.camera_thread=None
        self.stop_event=threading.Event()
        self.last_prediction="No prediction yet"
        self._build()
        self.root.after(100,self._load_model)

    def _build(self):
        pad=14
        tk.Label(self.root,text="SILENT SIGNAL",font=("Segoe UI",22,"bold")).pack(pady=(18,2))
        tk.Label(self.root,text="MediaPipe + Motion BiLSTM | 9 gesture classes",font=("Segoe UI",10)).pack()
        self.status=tk.Label(self.root,text="Loading trained model...",fg="#555",font=("Segoe UI",10))
        self.status.pack(pady=10)
        self.pred=tk.Label(self.root,text="Waiting for model",font=("Segoe UI",22,"bold"),fg="#174a7e")
        self.pred.pack(pady=(14,3))
        self.conf=tk.Label(self.root,text="Confidence: --",font=("Segoe UI",12))
        self.conf.pack()
        self.top=tk.Label(self.root,text="Top predictions will appear here.",font=("Segoe UI",10),justify="center")
        self.top.pack(pady=10)
        btn=tk.Frame(self.root); btn.pack(pady=12)
        self.webcam_btn=tk.Button(btn,text="Start Webcam",width=18,height=2,command=self.start_webcam,state="disabled")
        self.webcam_btn.grid(row=0,column=0,padx=6,pady=6)
        tk.Button(btn,text="Test Demo / Video",width=18,height=2,command=self.test_video).grid(row=0,column=1,padx=6,pady=6)
        self.stop_btn=tk.Button(btn,text="Stop Webcam",width=18,height=2,command=self.stop_webcam,state="disabled")
        self.stop_btn.grid(row=1,column=0,padx=6,pady=6)
        tk.Button(btn,text="Simulate SOS (Test Only)",width=18,height=2,command=self.simulate_sos).grid(row=1,column=1,padx=6,pady=6)
        tk.Label(self.root,text="Safety: This is a student prototype. Predictions can be wrong. SOS is simulated only;\nno message, call, or location is sent. Always use real emergency services when needed.",
                 fg="#8a3b20",font=("Segoe UI",9),justify="center").pack(pady=(12,4))
        tk.Button(self.root,text="Exit",command=self.close,width=12).pack(pady=8)

    def _load_model(self):
        try:
            self.engine=GestureEngine()
            self.status.config(text=f"Model loaded on {self.engine.device} | validation: {self.engine.validation_accuracy:.1%} | test: {self.engine.test_accuracy:.1%}",fg="green")
            self.webcam_btn.config(state="normal")
        except Exception as e:
            self.status.config(text="Model could not be loaded",fg="red")
            messagebox.showerror("Model loading error",str(e))

    def show_prediction(self, label, confidence, top):
        self.pred.config(text=label.replace('_',' ').title())
        self.conf.config(text=f"Confidence: {confidence:.1%}")
        self.top.config(text="Top predictions:  " + "   |   ".join(f"{n.replace('_',' ')} {p:.0%}" for n,p in top[:3]))
        self.last_prediction=f"{label.replace('_',' ').title()} ({confidence:.1%})"

    def test_video(self):
        if not self.engine: return
        path=filedialog.askopenfilename(title="Choose a demo video",initialdir=str(ROOT/"demo"),
             filetypes=[("Video files","*.webm *.mp4 *.mov *.avi"),("All files","*.*")])
        if not path: return
        self.status.config(text=f"Analyzing {Path(path).name} ...",fg="#555")
        def worker():
            try:
                seq=self.engine.extract_sequence(video_path=path)
                result=self.engine.predict_sequence(seq)
                self.root.after(0,lambda:self.show_prediction(*result))
                self.root.after(0,lambda:self.status.config(text=f"Video analyzed: {Path(path).name}",fg="green"))
            except Exception as e:
                err=str(e)
                self.root.after(0,lambda msg=err:messagebox.showerror("Video test failed",msg))
                self.root.after(0,lambda:self.status.config(text="Video analysis failed",fg="red"))
        threading.Thread(target=worker,daemon=True).start()

    def start_webcam(self):
        if self.camera_thread and self.camera_thread.is_alive(): return
        self.stop_event.clear()
        self.camera_thread=threading.Thread(target=self._camera_loop,daemon=True)
        self.camera_thread.start()
        self.webcam_btn.config(state="disabled"); self.stop_btn.config(state="normal")
        self.status.config(text="Webcam active. Press Q in camera window or Stop Webcam.",fg="green")

    def _camera_loop(self):
        cap=cv2.VideoCapture(0)
        if not cap.isOpened():
            self.root.after(0,lambda:messagebox.showerror("Camera error","Webcam open nahi hui. Camera permission aur doosri apps check karein."))
            self.root.after(0,lambda:self._camera_stopped("Camera unavailable")); return
        seq=deque(maxlen=SEQUENCE_LENGTH); frame_count=0
        mp_holistic=mp.solutions.holistic
        try:
            with mp_holistic.Holistic(static_image_mode=False,model_complexity=1,smooth_landmarks=True,
                    enable_segmentation=False,refine_face_landmarks=True,min_detection_confidence=0.5,
                    min_tracking_confidence=0.5) as holistic:
                while not self.stop_event.is_set():
                    ok,frame=cap.read()
                    if not ok: break
                    frame=cv2.flip(frame,1)
                    rgb=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)
                    results=holistic.process(rgb)
                    seq.append(self.engine.landmarks_to_vector(results)); frame_count+=1
                    cv2.putText(frame,"Silent Signal - Q to quit",(12,28),cv2.FONT_HERSHEY_SIMPLEX,0.7,(40,220,80),2)
                    if len(seq)==SEQUENCE_LENGTH and frame_count%5==0:
                        label,conf,top=self.engine.predict_sequence(np.asarray(seq,dtype=np.float32))
                        cv2.putText(frame,f"{label.replace('_',' ').title()}  {conf:.0%}",(12,62),cv2.FONT_HERSHEY_SIMPLEX,0.8,(0,220,255),2)
                        self.root.after(0,lambda a=label,b=conf,c=top:self.show_prediction(a,b,c))
                    cv2.imshow("Silent Signal - Webcam",frame)
                    if cv2.waitKey(1)&0xFF==ord('q'): break
        except Exception as e:
            err=str(e)
            self.root.after(0,lambda msg=err:messagebox.showerror("Webcam error",msg))
        finally:
            cap.release(); cv2.destroyAllWindows()
            self.root.after(0,lambda:self._camera_stopped("Webcam stopped"))

    def _camera_stopped(self,msg):
        self.webcam_btn.config(state="normal" if self.engine else "disabled")
        self.stop_btn.config(state="disabled")
        self.status.config(text=msg,fg="#555")

    def stop_webcam(self):
        self.stop_event.set()

    def simulate_sos(self):
        messagebox.showinfo("SOS test simulation",
            "This is only a local demonstration. No WhatsApp message, phone call, or GPS location was sent.\n\nDetected/current result: " + self.last_prediction)

    def close(self):
        self.stop_event.set()
        self.root.destroy()

if __name__ == "__main__":
    window=tk.Tk()
    App(window)
    window.mainloop()
