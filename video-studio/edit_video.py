#!/usr/bin/env python3
"""Free local cinematic video editor. Requires FFmpeg and Python 3."""
import argparse
import math
import shutil
import subprocess
import tempfile
import wave
from array import array
from pathlib import Path

def run(*args):
    subprocess.run([str(a) for a in args], check=True)

def duration(path):
    return float(subprocess.check_output([
        "ffprobe","-v","error","-show_entries","format=duration",
        "-of","default=noprint_wrappers=1:nokey=1",str(path)], text=True).strip())

def score(path, seconds):
    # Original synthesized instrumental, no copyrighted samples.
    rate = 44100
    beat = 60/112
    chords = [(110,164.81,220),(87.31,130.81,174.61),(65.41,98,130.81),(98,146.83,196)]
    tau = 2*math.pi
    with wave.open(str(path),"wb") as w:
        w.setparams((2,2,rate,0,"NONE","not compressed"))
        for start in range(0, math.ceil(seconds*rate), rate):
            chunk = array("h")
            for i in range(start,min(start+rate,math.ceil(seconds*rate))):
                t=i/rate
                phase=t%beat
                half=t%(beat/2)
                chord=chords[int(t/(beat*4))%4]
                kick=.26*math.sin(tau*(48*phase+5*(1-math.exp(-32*phase))))*math.exp(-12*phase)
                bass=.14*math.sin(tau*chord[0]*t)*(.5+.5*math.exp(-4*phase))
                pad=.065*sum(math.sin(tau*f*t) for f in chord)/3
                arp=.085*math.sin(tau*chord[int(t/(beat/2))%3]*2*half)*math.exp(-8*half)
                env=min(1,t/.25,max(0,(seconds-t)/.4))
                for side in (-1,1):
                    value=(kick+bass+pad+arp+side*.018*math.sin(tau*chord[1]*1.003*t))*env
                    chunk.append(int(max(-.98,min(.98,value))*32767))
            w.writeframes(chunk.tobytes())

def retouch(source, target):
    # Conservative optional eye-area correction; skip frames without detection.
    import cv2
    import numpy as np
    cap=cv2.VideoCapture(str(source))
    if not cap.isOpened():
        raise ValueError("Cannot open video")
    fps=cap.get(cv2.CAP_PROP_FPS) or 30
    width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    out=cv2.VideoWriter(str(target),cv2.VideoWriter_fourcc(*"mp4v"),fps,(width,height))
    if not out.isOpened():
        cap.release()
        raise RuntimeError("Cannot create retouch intermediate")
    detector=cv2.CascadeClassifier(cv2.data.haarcascades+"haarcascade_frontalface_default.xml")
    previous=None
    while True:
        ok,frame=cap.read()
        if not ok: break
        gray=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
        scale=min(1,640/width)
        small=cv2.resize(gray,None,fx=scale,fy=scale)
        faces=detector.detectMultiScale(small,1.12,5,minSize=(40,40))
        if len(faces):
            f=np.array(max(faces,key=lambda a:a[2]*a[3]),dtype=float)/scale
            previous=f if previous is None else .7*previous+.3*f
            x,y,w,h=previous
            mask=np.zeros((height,width),dtype=np.uint8)
            for rel in (.30,.70):
                cv2.ellipse(mask,(int(x+w*rel),int(y+h*.48)),
                    (max(1,int(w*.13)),max(1,int(h*.045))),0,0,360,255,-1)
            mask=cv2.GaussianBlur(mask,(0,0),max(1,w*.035)).astype(np.float32)/255
            a=mask[:,:,None]*.23
            bright=255*(frame.astype(np.float32)/255)**.72
            frame=np.clip(frame*(1-a)+bright*a,0,255).astype(np.uint8)
        else:
            previous=None
        out.write(frame)
    cap.release()
    out.release()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("input",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--music",type=Path,help="Optional music file you have rights to use")
    p.add_argument("--retouch",action="store_true",help="Optional gentle eye-area retouch (OpenCV)")
    p.add_argument("--preset",choices=["luxury","sport","natural"],default="luxury")
    p.add_argument("--size",choices=["720","1080"],default="1080")
    p.add_argument("--fit",choices=["crop","contain"],default="crop")
    p.add_argument("--start",type=float,default=0)
    p.add_argument("--seconds",type=float)
    a=p.parse_args()
    for tool in ("ffmpeg","ffprobe"):
        if not shutil.which(tool): p.error(tool+" must be installed")
    if a.input.resolve()==a.output.resolve(): p.error("Use a different output path")
    length=duration(a.input)-a.start
    if a.seconds is not None: length=min(length,a.seconds)
    if a.start<0 or not math.isfinite(length) or length<=0: p.error("Invalid clip duration")
    w=int(a.size); h=int(w*16/9)
    looks={"luxury":"eq=contrast=1.09:brightness=-0.015:saturation=0.91,vignette=PI/7",
           "sport":"eq=contrast=1.13:brightness=0.01:saturation=1.12",
           "natural":"eq=contrast=1.035:brightness=0.015:saturation=1.03"}
    framing=(f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
             if a.fit=="crop" else
             f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2")
    fade=min(.25,length/4)
    vf=f"{framing},setsar=1,fps=30,{looks[a.preset]},unsharp=5:5:0.22:5:5:0,fade=t=in:d={fade},fade=t=out:st={length-fade}:d={fade}"
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        source=a.input
        if a.retouch:
            source=tmp/"retouch.mp4"
            retouch(a.input,source)
        music=a.music or tmp/"score.wav"
        if not a.music: score(music,length)
        a.output.parent.mkdir(parents=True,exist_ok=True)
        run("ffmpeg","-hide_banner","-y","-ss",a.start,"-i",source,
            "-stream_loop","-1","-i",music,"-map","0:v:0","-map","1:a:0",
            "-t",length,"-vf",vf,"-af",f"loudnorm=I=-15:TP=-1.5:LRA=7,afade=t=out:st={length-fade}:d={fade}",
            "-c:v","libx264","-preset","fast","-crf","19","-pix_fmt","yuv420p",
            "-c:a","aac","-b:a","192k","-ar","48000","-ac","2","-movflags","+faststart",a.output)
        run("ffprobe","-v","error","-show_entries","stream=codec_type,codec_name,width,height,channels","-of","json",a.output)
    print("Exported:",a.output)

if __name__=="__main__":
    main()
