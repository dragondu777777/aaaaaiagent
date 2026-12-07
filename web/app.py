#!/usr/bin/env python3
"""
商家探店短视频 - 网页版演示应用 v3（手机浏览器打开）
复用上级目录 make_promo.py 管线，只套一层网页界面。
只用 Python 标准库，零安装。

启动： ./run.sh   或   python app.py
默认监听 0.0.0.0:8765，手机连同一 Wi-Fi 后打开 http://<电脑IP>:8765
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
JOBS_DIR = os.path.join(BASE, "jobs")
PROFILE_PATH = os.path.join(BASE, "profile.json")
VENV_PY = sys.executable
PIPELINE = os.path.join(ROOT, "make_promo.py")
PORT = int(os.environ.get("PORT", "8765"))
MAX_MEDIA = 8
MIN_MEDIA = 3
MAX_BODY = 200 * 1024 * 1024

INDUSTRIES = ["餐饮", "理发", "服装", "建材", "汽修"]
VOICES = {"huayan": "女声·华燕", "xiao_ya": "女声·小雅", "chaowen": "男声·超文"}
EDGE_VOICES = {}
try:
    sys.path.insert(0, ROOT)
    from make_promo import EDGE_VOICES as _EV, EDGE_VOICE_STYLES as _EVS
    EDGE_VOICES = dict(_EV)
    EDGE_VOICE_STYLES = dict(_EVS)
except Exception:  # noqa
    EDGE_VOICE_STYLES = {}
ALL_VOICES = {**VOICES, **EDGE_VOICES}
BGM_STYLES = {"light": "轻快", "calm": "舒缓", "lively": "动感"}
MEDIA_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp",
              ".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v")

jobs = {}
jobs_lock = threading.Lock()


def set_job(jid, **kw):
    with jobs_lock:
        jobs.setdefault(jid, {}).update(kw)
        snapshot = dict(jobs[jid])
    save_meta(jid, snapshot)


def get_job(jid):
    with jobs_lock:
        if jid in jobs:
            return dict(jobs[jid])
    meta = load_meta(jid)
    return meta or {}


def save_meta(jid, data):
    try:
        d = os.path.join(JOBS_DIR, jid)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass


def load_meta(jid):
    p = os.path.join(JOBS_DIR, jid, "meta.json")
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    return None


def list_history():
    items = []
    if os.path.isdir(JOBS_DIR):
        for jid in os.listdir(JOBS_DIR):
            meta = load_meta(jid)
            out = os.path.join(JOBS_DIR, jid, "out.mp4")
            if meta and meta.get("status") == "done" and os.path.exists(out):
                items.append({
                    "id": jid,
                    "shop": meta.get("shop", ""),
                    "industry": meta.get("industry", ""),
                    "created": meta.get("created", 0),
                    "titles": meta.get("titles", []),
                })
    items.sort(key=lambda x: x["created"], reverse=True)
    return items[:30]


def load_profile():
    if os.path.exists(PROFILE_PATH):
        try:
            with open(PROFILE_PATH, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def _ffprobe():
    """便携包内 ffprobe 优先，否则用系统 PATH 里的。"""
    p = os.path.join(ROOT, "bin", "ffprobe.exe")
    if os.path.exists(p):
        return p
    return shutil.which("ffprobe") or ""


def _preview_ok(path):
    """试听缓存是否有效：大小 > 1KB 且能探到音频时长。
    之前某次合成失败会在 preview/ 下留 0 字节/半截 mp3，路由又只认
    “文件存在就直接返回”，结果就是某一个音色永远没声——先校验再返回。"""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) < 1024:
            return False
        fp = _ffprobe()
        if not fp:
            return True  # 没有 ffprobe 时只能按大小判断
        r = subprocess.run([fp, "-v", "quiet", "-show_entries",
                            "format=duration", "-of", "csv=p=0", path],
                           capture_output=True, text=True, timeout=15)
        return r.returncode == 0 and float((r.stdout or "0").strip() or 0) > 0.5
    except Exception:  # noqa
        return False


def _remove_quiet(path):
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def save_profile(data):
    keep = {k: str(data.get(k, ""))[:120]
            for k in ("shop", "industry", "price", "address", "need")}
    with open(PROFILE_PATH, "w", encoding="utf-8") as f:
        json.dump(keep, f, ensure_ascii=False)
    return keep


# ---------- 极简 multipart 解析（标准库） ----------
def parse_multipart(body, content_type):
    m = re.search(r"boundary=([^;]+)", content_type)
    if not m:
        raise ValueError("缺少 boundary")
    boundary = m.group(1).strip().strip('"').encode()
    fields, files = {}, []
    for part in body.split(b"--" + boundary):
        if part in (b"", b"--", b"--\r\n", b"\r\n"):
            continue
        if part.startswith(b"\r\n"):
            part = part[2:]
        if part.endswith(b"\r\n"):
            part = part[:-2]
        if part.endswith(b"--"):
            part = part[:-2]
        head, sep, data = part.partition(b"\r\n\r\n")
        if not sep:
            continue
        head = head.decode("utf-8", "ignore")
        name_m = re.search(r'name="([^"]+)"', head)
        if not name_m:
            continue
        name = name_m.group(1)
        file_m = re.search(r'filename="([^"]*)"', head)
        if file_m and file_m.group(1):
            files.append((name, file_m.group(1), data))
        else:
            fields[name] = data.decode("utf-8", "ignore")
    return fields, files


# ---------- 生成任务（子进程跑管线） ----------
STAGES = [
    ("口播文案", 15, "正在写口播文案…"),
    ("配音完成", 45, "正在合成画面…"),
    ("成片", 100, "完成"),
]


def run_job(jid, params, img_dir, out_path, workdir):
    set_job(jid, status="running", progress=5, message="正在写口播文案…")
    cmd = [VENV_PY, "-u", PIPELINE,
           "--shop", params["shop"], "--need", params["need"],
           "--industry", params["industry"], "--price", params["price"],
           "--address", params["address"], "--voice", params["voice"],
           "--speed", str(params["speed"]), "--bgm", params["bgm"],
           "--word-subs", params.get("word_subs", "auto"),
           "--images", img_dir, "--out", out_path, "--workdir", workdir]
    log_path = os.path.join(os.path.dirname(out_path), "run.log")
    tail = []
    try:
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        hf_home = os.path.join(ROOT, ".hf-cache")
        if os.path.isdir(hf_home):
            env["HF_HOME"] = hf_home
        with open(log_path, "w", encoding="utf-8") as log:
            log.write("CMD: " + " ".join(cmd) + "\n")
            log.write(f"CWD: {ROOT}\nPYTHON: {VENV_PY}\n\n")
            log.flush()
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True,
                                    encoding="utf-8", errors="replace",
                                    cwd=ROOT, env=env)
            for line in proc.stdout:
                log.write(line)
                log.flush()
                tail.append(line.rstrip())
                tail = tail[-40:]
                for key, pct, msg in STAGES:
                    if key in line:
                        set_job(jid, progress=pct, message=msg)
            proc.wait()
            log.write(f"\n[exit code] {proc.returncode}\n")
        if proc.returncode == 0 and os.path.exists(out_path):
            titles = []
            tp = os.path.join(workdir, "titles.json")
            if os.path.exists(tp):
                try:
                    with open(tp, encoding="utf-8") as f:
                        titles = json.load(f).get("titles", [])
                except Exception:
                    titles = []
            # 回退透明化：Edge 失败回退到华燕时，在结果页明示，
            # 否则用户会以为听到的就是选的那个音色。
            tts_info = {}
            tp2 = os.path.join(workdir, "tts_info.json")
            if os.path.exists(tp2):
                try:
                    with open(tp2, encoding="utf-8") as f:
                        tts_info = json.load(f)
                except Exception:
                    tts_info = {}
            tts_warn = None
            if tts_info.get("fallback"):
                req = tts_info.get("requested", "")
                actual = tts_info.get("voice", "")
                req_name = EDGE_VOICES.get(req, req)
                actual_name = VOICES.get(actual, actual)
                reason = (tts_info.get("fallback_reason") or "").strip()
                tts_warn = (f"你选的{req_name}在线配音失败，"
                            f"已用{actual_name}代替"
                            + (f"（{reason}）" if reason else "。")
                            + "想用原音色可稍后重试，或检查网络。")
            set_job(jid, status="done", progress=100, message="生成完成",
                    titles=titles, tts=tts_info, tts_warn=tts_warn)
        else:
            set_job(jid, status="error", progress=0,
                    message="生成失败，请重试",
                    detail="\n".join(tail[-15:]))
    except Exception as e:  # noqa
        import traceback
        try:
            with open(log_path, "a", encoding="utf-8") as log:
                log.write("\n[exception]\n" + traceback.format_exc())
        except Exception:  # noqa
            pass
        set_job(jid, status="error", progress=0,
                message="生成失败，请重试", detail=str(e))


# ---------- HTTP ----------
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[web] %s\n" % (fmt % args))

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path, ctype, download_name=None):
        size = os.path.getsize(path)
        rng = self.headers.get("Range")
        start, end, code = 0, size - 1, 200
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                if m.group(2):
                    end = min(int(m.group(2)), size - 1)
                code = 206
        length = end - start + 1
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if download_name:
            from urllib.parse import quote
            self.send_header(
                "Content-Disposition",
                "attachment; filename=\"promo.mp4\"; "
                f"filename*=UTF-8''{quote(download_name)}")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            return None
        return self.rfile.read(length)

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self.send_file(os.path.join(BASE, "index.html"),
                                  "text/html; charset=utf-8")
        m = re.match(r"^/preview/([A-Za-z0-9_\-\.]+\.mp3)$", path)
        if m:
            name = m.group(1)
            p = os.path.join(BASE, "preview", name)
            # 缓存先校验：坏缓存（0 字节/半截文件）删掉重合，不要直接返回。
            if os.path.exists(p) and not _preview_ok(p):
                _remove_quiet(p)
            if os.path.exists(p):
                return self.send_file(p, "audio/mpeg")
            # 在线音色没有预录试听：现场合成一段并缓存（需联网）
            voice_id = name[:-4]
            if voice_id in EDGE_VOICES:
                vname = EDGE_VOICES[voice_id]
                last_err = "网络不通"
                for attempt in (1, 2):  # 失败重试 1 次（Edge 免费端点偶发波动）
                    try:
                        r = subprocess.run(
                            [VENV_PY, "-u", PIPELINE, "--shop", "试听",
                             "--need", "试听", "--images", BASE,
                             "--preview-voice", voice_id,
                             "--preview-out", p],
                            capture_output=True, text=True, cwd=ROOT,
                            timeout=90,
                            env=dict(os.environ, PYTHONIOENCODING="utf-8"))
                        if r.returncode == 0 and _preview_ok(p):
                            return self.send_file(p, "audio/mpeg")
                        # 合成失败不要留残留文件，否则下次直接播坏缓存。
                        _remove_quiet(p)
                        tail = ((r.stdout or "") + "\n" + (r.stderr or ""))
                        lines = [x.strip() for x in tail.splitlines()
                                 if x.strip()]
                        # 优先取“试听失败（音色）：原因”那行，去掉前缀只留原因。
                        cand = next(
                            (x for x in reversed(lines) if "试听失败" in x),
                            lines[-1] if lines else "")
                        m2 = re.search(r"试听失败（[^）]*）：(.*)", cand)
                        last_err = (m2.group(1) if m2 else cand)[-200:] \
                            or "网络不通"
                    except subprocess.TimeoutExpired:
                        _remove_quiet(p)
                        last_err = "连接超时（90 秒无响应）"
                    except Exception as e:  # noqa
                        _remove_quiet(p)
                        last_err = str(e) or "未知错误"
                    if attempt == 1:
                        time.sleep(2)
                return self.send_json(
                    {"error": f"{vname}试听失败（{last_err}），"
                              "可先用离线音色，或稍后重试"}, 503)
            return self.send_json({"error": "not found"}, 404)
        if path == "/api/profile":
            return self.send_json(load_profile())
        if path == "/api/history":
            return self.send_json({"items": list_history()})
        if path == "/api/options":
            return self.send_json({"industries": INDUSTRIES,
                                   "voices": VOICES,
                                   "edge_voices": EDGE_VOICES,
                                   "edge_voice_styles": EDGE_VOICE_STYLES,
                                   "bgm_styles": BGM_STYLES})
        m = re.match(r"^/api/status/([0-9a-f]+)$", path)
        if m:
            job = get_job(m.group(1))
            if not job:
                return self.send_json({"error": "任务不存在"}, 404)
            return self.send_json(job)
        m = re.match(r"^/(video|download)/([0-9a-f]+)$", path)
        if m:
            jid = m.group(2)
            job = get_job(jid)
            out = os.path.join(JOBS_DIR, jid, "out.mp4")
            if job.get("status") != "done" or not os.path.exists(out):
                return self.send_json({"error": "视频还没生成好"}, 404)
            if m.group(1) == "download":
                name = (job.get("shop") or "宣传片") + ".mp4"
                return self.send_file(out, "video/mp4", name)
            return self.send_file(out, "video/mp4")
        return self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/profile":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "请求为空"}, 400)
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"error": "数据格式不对"}, 400)
            return self.send_json(save_profile(data))
        if path != "/api/generate":
            return self.send_json({"error": "not found"}, 404)
        body = self.read_body()
        if body is None:
            return self.send_json({"error": "文件太大或为空"}, 413)
        try:
            fields, files = parse_multipart(
                body, self.headers.get("Content-Type", ""))
        except Exception as e:  # noqa
            return self.send_json({"error": f"上传解析失败：{e}"}, 400)

        def f(key, default=""):
            return (fields.get(key) or default).strip()

        params = {
            "shop": f("shop"),
            "need": f("need"),
            "industry": f("industry", "餐饮"),
            "price": f("price"),
            "address": f("address"),
            "voice": f("voice", "huayan"),
            "bgm": f("bgm", "light"),
            "word_subs": "on" if f("word_subs", "on") == "on" else "off",
        }
        try:
            params["speed"] = min(max(float(f("speed", "1.0")), 0.7), 1.5)
        except ValueError:
            params["speed"] = 1.0
        if params["industry"] not in INDUSTRIES:
            params["industry"] = "餐饮"
        if params["voice"] not in ALL_VOICES:
            params["voice"] = "huayan"
        if params["bgm"] not in BGM_STYLES:
            params["bgm"] = "light"
        media = [x for x in files if x[0] in ("images", "media")]
        if not params["shop"]:
            return self.send_json({"error": "请填写店名"}, 400)
        if not params["need"]:
            return self.send_json({"error": "请填写一句话需求"}, 400)
        if not (MIN_MEDIA <= len(media) <= MAX_MEDIA):
            return self.send_json(
                {"error": f"请上传 {MIN_MEDIA}–{MAX_MEDIA} 个素材（照片或视频）"}, 400)

        try:
            save_profile(params)
        except Exception:
            pass

        jid = uuid.uuid4().hex[:12]
        job_dir = os.path.join(JOBS_DIR, jid)
        img_dir = os.path.join(job_dir, "input")
        workdir = os.path.join(job_dir, "work")
        os.makedirs(img_dir, exist_ok=True)
        os.makedirs(workdir, exist_ok=True)
        for i, (_, filename, data) in enumerate(media, 1):
            ext = os.path.splitext(filename)[1].lower()
            if ext not in MEDIA_EXTS:
                ext = ".jpg"
            with open(os.path.join(img_dir, f"{i:02d}{ext}"), "wb") as fh:
                fh.write(data)
        out_path = os.path.join(job_dir, "out.mp4")
        set_job(jid, status="queued", progress=0, message="排队中…",
                created=time.time(), **params)
        threading.Thread(target=run_job,
                         args=(jid, params, img_dir, out_path, workdir),
                         daemon=True).start()
        return self.send_json({"id": jid})


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:  # noqa
        return "127.0.0.1"


if __name__ == "__main__":
    os.makedirs(JOBS_DIR, exist_ok=True)
    print(f"本地打开：  http://127.0.0.1:{PORT}", flush=True)
    print(f"手机打开：  http://{lan_ip()}:{PORT}（手机和电脑连同一个 Wi-Fi）", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
