# Video Studio Free

Local editor for vertical cinematic videos. No external AI API, subscription, or uploads. Python 3 and FFmpeg are required. Optional facial retouch uses OpenCV and NumPy.

## Setup
- macOS: `brew install ffmpeg`
- Windows: `winget install Gyan.FFmpeg`
- Ubuntu: `sudo apt install ffmpeg python3 python3-venv`

From this directory:
```sh
python3 -m venv .venv
# macOS/Linux:
source .venv/bin/activate
# Windows PowerShell instead: .venv\Scripts\Activate.ps1
python -m pip install opencv-python-headless numpy
python edit_video.py input.mp4 output.mp4 --preset luxury --retouch
```

Without retouch, OpenCV and NumPy are not needed. Use `--music track.mp3` to replace the original synthesized music with a track you have rights to use. The output replaces the original audio, uses H.264/AAC stereo and 1080x1920 by default. Choose `--size 720`, `--fit contain`, `--start 2`, `--seconds 8`, or `--preset sport` as needed.

This is a local command-line editor, not a generative AI model or hosted iPhone application. Face detection and retouch results depend on the footage. Never commit private videos to this public repository. GitHub stores the code only. Test on a short sample before processing personal footage.
