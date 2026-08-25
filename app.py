import os
import sys
import json
import queue
import threading
import time
import webbrowser
import winreg
from flask import Flask, jsonify, request, Response, render_template
import yt_dlp

app = Flask(__name__)

# Global state for managing download and progress broadcasting
listeners = []
listeners_lock = threading.Lock()
download_in_progress = False
download_cancelled = False
download_thread = None

class DownloadCancelledException(Exception):
    """Custom exception raised when a download is cancelled by the user."""
    pass

def get_download_path():
    """Get the user's default Downloads directory on Windows, falling back to home dir."""
    try:
        sub_key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub_key) as key:
            # GUID for Downloads folder on Windows
            download_path = winreg.QueryValueEx(key, "{374DE290-123F-4565-9164-39C4925E467B}")[0]
            return download_path
    except Exception:
        return os.path.join(os.path.expanduser('~'), 'Downloads')

def format_bytes(b):
    """Format bytes to human readable string (KB, MB, GB)."""
    if b is None or b == 0:
        return "0 B"
    b = float(b)
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if b < 1024.0:
            return f"{b:.1f} {unit}"
        b /= 1024.0
    return f"{b:.1f} PB"

def format_speed(s):
    """Format speed (bytes/sec) to human readable string."""
    if s is None or s == 0:
        return "0 B/s"
    return f"{format_bytes(s)}/s"

def format_eta(t):
    """Format ETA (seconds) to hh:mm:ss or mm:ss."""
    if t is None:
        return "Unknown"
    t = int(t)
    mins, secs = divmod(t, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"

def broadcast_progress(data):
    """Broadcast progress update to all active SSE client queues."""
    with listeners_lock:
        for q in listeners:
            q.put(data)

def progress_hook(d):
    """Hook called periodically by yt-dlp with download status details."""
    global download_cancelled
    if download_cancelled:
        raise DownloadCancelledException("Download cancelled by user")

    if d['status'] == 'downloading':
        total_bytes = d.get('total_bytes') or d.get('total_bytes_estimate') or 0
        downloaded_bytes = d.get('downloaded_bytes', 0)
        
        percent = 0.0
        if total_bytes > 0:
            percent = (downloaded_bytes / total_bytes) * 100
        
        speed = d.get('speed')
        eta = d.get('eta')
        
        filename = d.get('filename', '')
        # Check if we are downloading video or audio stream
        if ".f" in filename or "video" in filename.lower():
            msg = "Downloading video stream..."
        elif "audio" in filename.lower() or ".m4a" in filename or ".mp3" in filename:
            msg = "Downloading audio stream..."
        else:
            msg = "Downloading..."

        broadcast_progress({
            "status": "downloading",
            "percent": round(percent, 1),
            "speed": format_speed(speed),
            "eta": format_eta(eta),
            "downloaded": format_bytes(downloaded_bytes),
            "total": format_bytes(total_bytes) if total_bytes > 0 else "Unknown",
            "message": msg
        })
    elif d['status'] == 'finished':
        broadcast_progress({
            "status": "downloading",
            "percent": 100.0,
            "message": "Stream download finished. Processing files..."
        })

def postprocessor_hook(d):
    """Hook called by yt-dlp postprocessors (e.g. FFmpeg merger)."""
    global download_cancelled
    if download_cancelled:
        raise DownloadCancelledException("Download cancelled by user")

    pp_name = d.get('postprocessor', '')
    if d['status'] == 'started':
        msg = f"Merging video and audio streams using FFmpeg..." if "Merger" in pp_name else "Converting formats..."
        broadcast_progress({
            "status": "processing",
            "percent": 100.0,
            "message": msg
        })

def run_download(url, format_select, output_dir, is_audio_only):
    """Executes the actual download using yt-dlp in a background thread."""
    global download_in_progress, download_cancelled
    
    # Template for output filenames
    out_tmpl = os.path.join(output_dir, '%(title)s.%(ext)s')
    
    ydl_opts = {
        'progress_hooks': [progress_hook],
        'postprocessor_hooks': [postprocessor_hook],
        'outtmpl': out_tmpl,
        'quiet': True,
        'no_warnings': True,
    }
    
    if is_audio_only:
        ydl_opts.update({
            'format': 'bestaudio/best',
            'postprocessors': [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': '192',
            }],
        })
    else:
        # Format selection for video
        ydl_opts['format'] = format_select
        ydl_opts['merge_output_format'] = 'mp4'

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
            
        broadcast_progress({
            "status": "completed",
            "percent": 100.0,
            "message": "Download completed successfully!"
        })
    except DownloadCancelledException:
        broadcast_progress({
            "status": "cancelled",
            "message": "Download cancelled by user."
        })
    except Exception as e:
        broadcast_progress({
            "status": "error",
            "message": f"Download failed: {str(e)}"
        })
    finally:
        download_in_progress = False
        download_cancelled = False

@app.route('/')
def index():
    """Render index page."""
    return render_template('index.html', default_dir=get_download_path())

@app.route('/api/info', methods=['POST'])
def get_video_info():
    """Fetch video metadata and list of available quality resolutions."""
    data = request.json
    url = data.get('url')
    if not url:
        return jsonify({"error": "No URL provided"}), 400

    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
        'skip_download': True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            
        # Parse titles, channel, duration, thumbnail
        title = info.get('title', 'Unknown Title')
        channel = info.get('uploader', 'Unknown Channel')
        duration_sec = info.get('duration', 0)
        
        # Duration formatting
        if duration_sec:
            mins, secs = divmod(duration_sec, 60)
            hours, mins = divmod(mins, 60)
            duration = f"{hours:02d}:{mins:02d}:{secs:02d}" if hours > 0 else f"{mins:02d}:{secs:02d}"
        else:
            duration = "Unknown"

        # Get highest resolution thumbnail
        thumbnails = info.get('thumbnails', [])
        thumbnail = thumbnails[-1].get('url') if thumbnails else '/static/placeholder.jpg'

        # Detect available heights for video format filtering
        formats = info.get('formats', [])
        heights = set()
        for f in formats:
            h = f.get('height')
            vcodec = f.get('vcodec')
            # Only include real video streams (not audio-only)
            if h and vcodec != 'none':
                heights.add(h)

        sorted_heights = sorted(list(heights), reverse=True)
        
        # Build friendly resolution list
        res_options = []
        for h in sorted_heights:
            if h >= 2160:
                label = f"4K ({h}p)"
            elif h >= 1440:
                label = f"2K ({h}p)"
            elif h >= 1080:
                label = f"Full HD (1080p)"
            elif h >= 720:
                label = f"HD (720p)"
            else:
                label = f"{h}p"
            res_options.append({"height": h, "label": label})

        return jsonify({
            "title": title,
            "channel": channel,
            "duration": duration,
            "thumbnail": thumbnail,
            "resolutions": res_options
        })
    except Exception as e:
        return jsonify({"error": f"Failed to retrieve video info: {str(e)}"}), 500

@app.route('/api/download', methods=['POST'])
def download_video():
    """Start video download thread."""
    global download_in_progress, download_cancelled, download_thread
    
    if download_in_progress:
        return jsonify({"error": "A download is already in progress."}), 400

    data = request.json
    url = data.get('url')
    resolution = data.get('resolution')  # can be 'audio_only', 'highest', or height integer (e.g. 1080)
    output_dir = data.get('download_path') or get_download_path()

    if not url:
        return jsonify({"error": "No URL provided"}), 400

    is_audio_only = (resolution == 'audio_only')
    
    if is_audio_only:
        format_select = 'bestaudio/best'
    elif resolution == 'highest':
        # Default yt-dlp highest quality
        format_select = 'bestvideo+bestaudio/best'
    else:
        try:
            h = int(resolution)
            # bestvideo with height <= selected height, plus best audio, merged.
            format_select = f"bestvideo[height<={h}]+bestaudio/best"
        except ValueError:
            format_select = 'bestvideo+bestaudio/best'

    download_in_progress = True
    download_cancelled = False
    
    download_thread = threading.Thread(
        target=run_download, 
        args=(url, format_select, output_dir, is_audio_only)
    )
    download_thread.daemon = True
    download_thread.start()

    return jsonify({"status": "started"})

@app.route('/api/cancel', methods=['POST'])
def cancel_download():
    """Request active download cancellation."""
    global download_cancelled, download_in_progress
    if not download_in_progress:
        return jsonify({"error": "No active download to cancel"}), 400
        
    download_cancelled = True
    return jsonify({"status": "cancelling"})

@app.route('/api/progress')
def progress_stream():
    """SSE endpoint to stream progress messages to client."""
    q = queue.Queue()
    with listeners_lock:
        listeners.append(q)

    def generate():
        try:
            while True:
                # Blocks until a new progress update is available
                data = q.get()
                yield f"data: {json.dumps(data)}\n\n"
                # Stop streaming connection on terminal states
                if data.get('status') in ['completed', 'error', 'cancelled']:
                    break
        except GeneratorExit:
            pass
        finally:
            with listeners_lock:
                if q in listeners:
                    listeners.remove(q)

    return Response(generate(), mimetype='text/event-stream')

def open_browser():
    """Wait 1 second for the server to spin up, then open browser."""
    time.sleep(1.0)
    webbrowser.open_new("http://127.0.0.1:5000")

if __name__ == '__main__':
    # Start web browser opening thread
    threading.Thread(target=open_browser, daemon=True).start()
    
    # Run the Flask app on localhost
    app.run(host="127.0.0.1", port=5000, debug=False)
