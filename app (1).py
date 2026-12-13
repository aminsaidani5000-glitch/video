import shutil
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlparse

import imageio_ffmpeg
import yt_dlp
from flask import Flask, jsonify, request, send_file

app = Flask(__name__)
SLOTS = threading.Semaphore(2)  # 2 téléchargements en même temps au maximum
SITES = ("youtube.com", "youtu.be", "tiktok.com", "instagram.com", "facebook.com",
         "fb.watch", "x.com", "twitter.com", "reddit.com", "pinterest.com", "pin.it",
         "vimeo.com", "dailymotion.com", "soundcloud.com", "twitch.tv", "vk.com")


def allowed(url):
    host = (urlparse(url).hostname or "").lower()
    return any(host == s or host.endswith("." + s) for s in SITES)


PROGRESS = {}  # id du téléchargement -> état
BASE = Path(__file__).parent
TMP = BASE / "tmp"
shutil.rmtree(TMP, ignore_errors=True)  # supprime les anciens fichiers
TMP.mkdir(exist_ok=True)


@app.get("/")
def home():
    return send_file(BASE / "index.html")


@app.get("/progress/<job>")
def progress(job):
    return jsonify(PROGRESS.get(job, {"percent": 0, "text": "Préparation…"}))


@app.post("/download")
def download():
    data = request.get_json(silent=True) or {}
    url = str(data.get("url", "")).strip()
    quality = data.get("quality", "720")

    if not url.startswith(("http://", "https://")):
        return jsonify(error="Le lien doit commencer par http ou https."), 400

    if not allowed(url):
        return jsonify(error="Ce site n’est pas pris en charge."), 400

    job = str(data.get("job", ""))[:40]

    def hook(d):
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        done = d.get("downloaded_bytes", 0)
        if not total and d.get("fragment_count"):  # vidéo découpée en morceaux
            done, total = d.get("fragment_index", 0), d["fragment_count"]
        if d["status"] == "downloading" and total:
            percent = min(100, int(done * 100 / total))
            part = "Audio" if d.get("info_dict", {}).get("vcodec") == "none" else "Vidéo"
            PROGRESS[job] = {"percent": percent, "text": f"{part} : {percent} %"}
        elif d["status"] == "finished":
            PROGRESS[job] = {"percent": 100, "text": "Finalisation…"}

    folder = Path(tempfile.mkdtemp(dir=TMP))
    options = {
        "outtmpl": str(folder / "%(title).80s.%(ext)s"),
        "noplaylist": True,
        "max_filesize": 300 * 1024 * 1024,  # 300 Mo
        "match_filter": yt_dlp.utils.match_filter_func("!is_live & duration <=? 1200"),
        "concurrent_fragment_downloads": 1,
        "socket_timeout": 20,
        "progress_hooks": [hook],
        "ffmpeg_location": imageio_ffmpeg.get_ffmpeg_exe(),
        "windowsfilenames": True,
    }

    if quality == "mp3":
        options["format"] = "bestaudio/best"
        options["postprocessors"] = [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}
        ]
    else:
        height = quality if quality in ("360", "720", "1080") else "720"
        options["format"] = "bv*+ba/b"
        options["format_sort"] = [f"res:{height}", "vcodec:h264", "acodec:aac"]
        options["merge_output_format"] = "mp4"

    if not SLOTS.acquire(blocking=False):
        shutil.rmtree(folder, ignore_errors=True)
        return jsonify(error="Serveur occupé, réessayez dans un instant."), 429

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            ydl.download([url])
        file = max(folder.iterdir(), key=lambda f: f.stat().st_size)
    except Exception as e:
        print(e)
        shutil.rmtree(folder, ignore_errors=True)
        return jsonify(error="Impossible de télécharger. Vérifiez le lien "
                             "(20 minutes et 300 Mo maximum)."), 400
    finally:
        SLOTS.release()
        PROGRESS.pop(job, None)

    response = send_file(file, as_attachment=True, download_name=file.name)
    response.call_on_close(lambda: shutil.rmtree(folder, ignore_errors=True))
    return response


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
