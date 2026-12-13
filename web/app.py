#!/usr/bin/env python3
"""
商家探店短视频 - 网页版演示应用 v3（手机浏览器打开）
复用上级目录 make_promo.py 管线，只套一层网页界面。
只用 Python 标准库，零安装。

启动： ./run.sh   或   python app.py
默认监听 0.0.0.0:8765，手机连同一 Wi-Fi 后打开 http://<电脑IP>:8765
"""
import hashlib
import json
import os
import re
import shutil
import socket
import ssl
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
PROFILES_PATH = os.path.join(BASE, "profiles.json")
VENV_PY = sys.executable
PIPELINE = os.path.join(ROOT, "make_promo.py")
PORT = int(os.environ.get("PORT", "8765"))
HTTPS_PORT = int(os.environ.get("HTTPS_PORT", "8443"))
CERT_PATH = os.path.join(BASE, "cert.pem")
KEY_PATH = os.path.join(BASE, "key.pem")
CERT_IP_PATH = os.path.join(BASE, "cert_ip.txt")
MAX_MEDIA = 8
MIN_MEDIA = 3
MAX_BODY = 200 * 1024 * 1024

INDUSTRIES = ["餐饮", "理发", "服装", "建材", "汽修", "娱乐"]
VOICES = {"huayan": "女声·华燕", "xiao_ya": "女声·小雅", "chaowen": "男声·超文"}
EDGE_VOICES = {}
COSY_VOICES = {}
COSY_VOICE_STYLES = {}
try:
    sys.path.insert(0, ROOT)
    from make_promo import EDGE_VOICES as _EV, EDGE_VOICE_STYLES as _EVS
    from make_promo import COSY_VOICES as _CV, COSY_VOICE_STYLES as _CVS
    from make_promo import load_cloned_voices, save_cloned_voices
    from make_promo import load_dashscope, cosyvoice_clone_voice
    from make_promo import cosyvoice_delete_voice
    from make_promo import load_doubao, decompose_douyin, extract_douyin_link
    from make_promo import decompose_local_video
    from make_promo import doubao_script_and_titles, doubao_hooks
    from make_promo import load_viggle, viggle_remix_submit
    from make_promo import viggle_status, viggle_download
    from make_promo import viggle_download_url
    from make_promo import load_seedream, seedream_generate
    from make_promo import make_collection, make_poster
    from make_promo import ai_poster_generate
    from make_promo import load_seedance, seedance_submit
    from make_promo import seedance_status, seedance_download
    from make_promo import videogen_prompt, VIDEOGEN_MOTIONS
    from make_promo import seedance_resolutions
    from make_promo import load_wan, wan_capabilities
    from make_promo import wan_submit, wan_status, wan_download
    from make_promo import load_heygen, heygen_upload_asset
    from make_promo import heygen_create_photo_avatar
    from make_promo import heygen_avatar_status, heygen_create_video
    from make_promo import heygen_video_status, heygen_download
    from make_promo import tts as promo_tts, burn_subtitles
    from make_promo import oral_compose_pip, oral_compose_cut
    EDGE_VOICES = dict(_EV)
    EDGE_VOICE_STYLES = dict(_EVS)
    COSY_VOICES = dict(_CV)
    COSY_VOICE_STYLES = dict(_CVS)
except Exception:  # noqa
    EDGE_VOICE_STYLES = {}

    def load_cloned_voices():  # noqa
        return {"default_voice": None, "cloned": []}

    def save_cloned_voices(data):  # noqa
        return data

    def load_dashscope():  # noqa
        return "", ""

    def cosyvoice_clone_voice(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法克隆音色")

    def cosyvoice_delete_voice(*a, **k):  # noqa
        return False

    def load_doubao():  # noqa
        return "", ""

    def decompose_douyin(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法拆解")

    def decompose_local_video(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法拆解")

    def doubao_script_and_titles(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法写文案")

    def doubao_hooks(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法写钩子")

    def extract_douyin_link(text):  # noqa
        return ""

    def load_viggle():  # noqa
        return ""

    def viggle_remix_submit(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法复刻动作")

    def viggle_status(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法查询复刻")

    def viggle_download(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法下载复刻")

    def viggle_download_url(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法下载复刻")

    def load_seedream():  # noqa
        return ""

    def seedream_generate(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法生成图片")

    def make_collection(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法做上新合集")

    def make_poster(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法做海报")

    def ai_poster_generate(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法做 AI 海报")

    def load_seedance():  # noqa
        return "", "doubao-seedance-1-0-pro-250528"

    def seedance_submit(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法做图生视频")

    def seedance_status(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法查询图生视频")

    def seedance_download(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法下载图生视频")

    def videogen_prompt(motion, duration):  # noqa
        return ""

    def seedance_resolutions(model=""):  # noqa
        return ["720p", "480p"]

    def load_wan():  # noqa
        return "", "", "wan2.2-i2v-flash"

    def wan_capabilities(model=""):  # noqa
        return ["720P", "480P", "1080P"], [5]

    def wan_submit(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法做图生视频")

    def wan_status(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法查询图生视频")

    def wan_download(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法下载图生视频")

    def load_heygen():  # noqa
        return ""

    def heygen_upload_asset(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法做口播")

    def heygen_create_photo_avatar(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法做口播")

    def heygen_avatar_status(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法做口播")

    def heygen_create_video(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法做口播")

    def heygen_video_status(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法做口播")

    def heygen_download(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法做口播")

    def promo_tts(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法配音")

    def burn_subtitles(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法烧字幕")

    def oral_compose_pip(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法做画中画")

    def oral_compose_cut(*a, **k):  # noqa
        raise RuntimeError("管线模块加载失败，无法切镜头")

    VIDEOGEN_MOTIONS = {}
ALL_VOICES = {**VOICES, **EDGE_VOICES}


def all_voice_ids():
    """全部可用音色 ID：离线 + Edge + CosyVoice 系统 + 已克隆。
    克隆音色存在 web/voices.json，运行时读，每次都重新取（克隆/删除后即生效）。"""
    ids = set(ALL_VOICES) | set(COSY_VOICES)
    try:
        ids |= {c["id"] for c in load_cloned_voices().get("cloned", [])}
    except Exception:
        pass
    return ids


def voice_label(vid):
    """音色 ID → 显示名（生成/试听报错时用）。"""
    if vid in ALL_VOICES:
        return ALL_VOICES[vid]
    if vid in COSY_VOICES:
        return COSY_VOICES[vid]
    try:
        for c in load_cloned_voices().get("cloned", []):
            if c.get("id") == vid:
                return c.get("name") or vid
    except Exception:
        pass
    return vid
BGM_STYLES = {"auto": "AI 配乐", "none": "无 BGM", "light": "轻快",
              "calm": "舒缓", "lively": "动感", "warm": "温馨",
              "grand": "大气", "romantic": "浪漫"}
MEDIA_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp",
              ".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v")

jobs = {}
jobs_lock = threading.Lock()

# ---------- 一键生同款：拆解任务与拆解记录 ----------
TONGKUAN_DIR = os.path.join(BASE, "tongkuan")
TONGKUAN_STORE = os.path.join(BASE, "tongkuan.json")
tk_jobs = {}
tk_jobs_lock = threading.Lock()


def set_tk_job(tid, **kw):
    with tk_jobs_lock:
        tk_jobs.setdefault(tid, {}).update(kw)
        return dict(tk_jobs[tid])


def get_tk_job(tid):
    with tk_jobs_lock:
        return dict(tk_jobs[tid]) if tid in tk_jobs else None


def load_tongkuan_store():
    try:
        with open(TONGKUAN_STORE, encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("items") if isinstance(data, dict) else None
        return items if isinstance(items, list) else []
    except Exception:
        return []


def save_tongkuan_store(items):
    _atomic_write_json(TONGKUAN_STORE, {"items": items})


def run_tk_job(tid, link, shop, industry):
    """拆解在后台线程跑：下载→切镜抽帧→转写→豆包拆解→存记录。"""
    set_tk_job(tid, status="running", progress=5,
               message="正在下载原视频…")
    workdir = os.path.join(TONGKUAN_DIR, tid, "work")
    try:
        rec, _wd = decompose_douyin(link, shop, industry, workdir)
    except Exception as e:
        log_traceback("tongkuan")
        set_tk_job(tid, status="error", progress=0,
                   message=f"拆解失败：{e}")
        return
    _finish_tk_job(tid, rec, workdir)


def run_tk_file_job(tid, video_path, filename, shop, industry):
    """直接传视频文件拆解：不下载、不碰抖音接口。"""
    set_tk_job(tid, status="running", progress=5, message="正在拆解视频…")
    workdir = os.path.join(TONGKUAN_DIR, tid, "work")
    try:
        rec, _wd = decompose_local_video(video_path, filename, shop,
                                         industry, workdir)
    except Exception as e:
        log_traceback("tongkuan")
        set_tk_job(tid, status="error", progress=0,
                   message=f"拆解失败：{e}")
        return
    _finish_tk_job(tid, rec, workdir)


def _finish_tk_job(tid, rec, workdir):
    """拆解成功后统一收尾：封面/分镜图归档、存记录、清临时目录。"""
    rid = uuid.uuid4().hex[:12]
    rec["id"] = rid
    rec_dir = os.path.join(TONGKUAN_DIR, rid)
    os.makedirs(rec_dir, exist_ok=True)
    for name in ["cover.jpg"] + [s.get("frame", "")
                                 for s in rec.get("shots", [])]:
        if not name:
            continue
        src = os.path.join(workdir, "frames", name) \
            if name != "cover.jpg" else os.path.join(workdir, "cover.jpg")
        if os.path.exists(src):
            shutil.copy(src, os.path.join(rec_dir, name))
    shutil.rmtree(os.path.join(TONGKUAN_DIR, tid), ignore_errors=True)
    items = load_tongkuan_store()
    items.insert(0, rec)
    save_tongkuan_store(items[:50])
    set_tk_job(tid, status="done", progress=100, message="拆解完成",
               record_id=rid)


# ---------- 动作复刻：Viggle 渲染任务与成品记录 ----------
REMIX_DIR = os.path.join(BASE, "remix")
REMIX_STORE = os.path.join(BASE, "remix.json")
rm_jobs = {}
rm_jobs_lock = threading.Lock()
REMIX_POLL_SECONDS = 5
REMIX_TIMEOUT_SECONDS = 12 * 60


def set_rm_job(jid, **kw):
    with rm_jobs_lock:
        rm_jobs.setdefault(jid, {}).update(kw)
        return dict(rm_jobs[jid])


def get_rm_job(jid):
    with rm_jobs_lock:
        return dict(rm_jobs[jid]) if jid in rm_jobs else None


def load_remix_store():
    try:
        with open(REMIX_STORE, encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("items") if isinstance(data, dict) else None
        return items if isinstance(items, list) else []
    except Exception:
        return []


def save_remix_store(items):
    _atomic_write_json(REMIX_STORE, {"items": items})


def _composite_on_photo(photo_path, char_path, alpha_path, out_path):
    """把透明底复刻视频合成到模特照片背景上：照片当静态背景循环，
    人物视频用 alpha 视频做透明通道叠上去。返回 True/False。"""
    try:
        ff = _ffmpeg()
        if not ff:
            return False
        r = subprocess.run(
            [ff, "-y", "-v", "error", "-loop", "1", "-i", photo_path,
             "-i", char_path, "-i", alpha_path, "-filter_complex",
             "[0:v][1:v]scale2ref[bg][fg0];"
             "[fg0][2:v]alphamerge[fg];"
             "[bg][fg]overlay=0:0:shortest=1",
             "-c:v", "libx264", "-pix_fmt", "yuv420p",
             "-movflags", "+faststart", out_path],
            capture_output=True, timeout=300)
        return (r.returncode == 0 and os.path.exists(out_path)
                and os.path.getsize(out_path) > 0)
    except Exception:  # noqa
        return False


def run_remix_job(jid, photo_path, motion_path, duration, cost_usd,
                  background="original"):
    """动作复刻在后台线程跑：提交 Viggle → 轮询 → 下载成品 → 存记录。
    Viggle 成品只保留 24 小时，下载到本地才算完；上传的原图/原视频
    用完即删，只留成品。background=model 时用 transparent 模式提交，
    再把人物合成到模特照片的背景上。"""
    set_rm_job(jid, status="running", progress=5,
               message="正在提交给 Viggle…")
    try:
        mode = "transparent" if background == "model" else "original"
        render_id = viggle_remix_submit(photo_path, motion_path, mode)
    except Exception as e:
        log_traceback("remix")
        set_rm_job(jid, status="error", progress=0,
                   message=f"复刻失败：{e}")
        return
    set_rm_job(jid, status="running", progress=10,
               message="已提交，正在生成（云端渲染，约 1-3 分钟）…",
               render_id=render_id)
    deadline = time.time() + REMIX_TIMEOUT_SECONDS
    video_url = ""
    alpha_url = ""
    try:
        while True:
            status, progress, stage, video_url, alpha_url, err = \
                viggle_status(render_id)
            if status == "ready":
                break
            if status in ("failed", "cancelled"):
                raise RuntimeError(err or "Viggle 渲染失败，已退款")
            if time.time() > deadline:
                raise RuntimeError("生成超时（超过 12 分钟），请重试一次")
            stage_cn = {"analyzing": "正在分析动作",
                        "rendering": "正在生成",
                        "finishing": "正在收尾"}.get(stage, "正在生成")
            set_rm_job(jid, status="running",
                       progress=10 + int(progress * 0.85),
                       message=f"{stage_cn}…{progress}%")
            time.sleep(REMIX_POLL_SECONDS)
    except Exception as e:
        log_traceback("remix")
        set_rm_job(jid, status="error", progress=0,
                   message=f"复刻失败：{e}")
        return
    rid = uuid.uuid4().hex[:12]
    rec_dir = os.path.join(REMIX_DIR, rid)
    os.makedirs(rec_dir, exist_ok=True)
    out_path = os.path.join(rec_dir, "video.mp4")
    used_background = background
    try:
        if background == "model" and alpha_url:
            set_rm_job(jid, status="running", progress=95,
                       message="正在合成模特背景…")
            char_path = os.path.join(rec_dir, "char.mp4")
            alpha_path = os.path.join(rec_dir, "alpha.mp4")
            viggle_download(render_id, char_path)
            viggle_download_url(alpha_url, alpha_path)
            if not _composite_on_photo(photo_path, char_path,
                                       alpha_path, out_path):
                raise RuntimeError("背景合成失败，请重试一次")
            os.remove(char_path)
            os.remove(alpha_path)
        else:
            if background == "model":
                # 没拿到透明底视频，退回原背景成片，别让用户白等
                used_background = "original"
                set_rm_job(jid, status="running", progress=95,
                           message="没拿到透明底视频，改用原背景…")
            viggle_download(render_id, out_path)
    except Exception as e:
        log_traceback("remix")
        shutil.rmtree(rec_dir, ignore_errors=True)
        set_rm_job(jid, status="error", progress=0,
                   message=f"复刻失败：{e}")
        return
    shutil.rmtree(os.path.join(REMIX_DIR, jid), ignore_errors=True)
    rec = {"id": rid, "render_id": render_id, "video": "video.mp4",
           "duration": round(duration, 1), "cost_usd": cost_usd,
           "background": used_background, "created": int(time.time())}
    items = load_remix_store()
    items.insert(0, rec)
    save_remix_store(items[:50])
    set_rm_job(jid, status="done", progress=100, message="复刻完成",
               record_id=rid)


# ---------- 上新合集：多单品照片 → 纯音乐视频 ----------
COLLECTION_DIR = os.path.join(BASE, "collection")
COLLECTION_STORE = os.path.join(BASE, "collection.json")
COLLECTION_MIN_ITEMS = 3
COLLECTION_MAX_ITEMS = 8
col_jobs = {}
col_jobs_lock = threading.Lock()


def set_col_job(jid, **kw):
    with col_jobs_lock:
        col_jobs.setdefault(jid, {}).update(kw)
        return dict(col_jobs[jid])


def get_col_job(jid):
    with col_jobs_lock:
        return dict(col_jobs[jid]) if jid in col_jobs else None


def load_collection_store():
    try:
        with open(COLLECTION_STORE, encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("items") if isinstance(data, dict) else None
        return items if isinstance(items, list) else []
    except Exception:
        return []


def save_collection_store(items):
    _atomic_write_json(COLLECTION_STORE, {"items": items})


def run_collection_job(jid, items, bgm_style, shop, industry):
    """上新合集在后台线程跑：复用成片管线做纯音乐视频。"""
    set_col_job(jid, status="running", progress=10,
                message="正在合成上新合集…")
    rid = uuid.uuid4().hex[:12]
    rec_dir = os.path.join(COLLECTION_DIR, rid)
    os.makedirs(rec_dir, exist_ok=True)
    workdir = os.path.join(COLLECTION_DIR, jid, "work")
    os.makedirs(workdir, exist_ok=True)
    out_path = os.path.join(rec_dir, "video.mp4")
    try:
        make_collection(items, bgm_style, shop, industry, workdir,
                        out_path)
    except Exception as e:
        log_traceback("collection")
        shutil.rmtree(rec_dir, ignore_errors=True)
        shutil.rmtree(os.path.join(COLLECTION_DIR, jid),
                      ignore_errors=True)
        set_col_job(jid, status="error", progress=0,
                    message=f"合集失败：{e}")
        return
    shutil.rmtree(os.path.join(COLLECTION_DIR, jid), ignore_errors=True)
    dur = _probe_seconds(out_path) or len(items) * 2.5
    rec = {"id": rid, "video": "video.mp4",
           "duration": round(dur, 1), "count": len(items),
           "created": int(time.time())}
    saved = load_collection_store()
    saved.insert(0, rec)
    save_collection_store(saved[:50])
    set_col_job(jid, status="done", progress=100, message="合集完成",
                record_id=rid)


# ---------- 海报：本地合成 ----------
POSTER_DIR = os.path.join(BASE, "poster")
POSTER_STORE = os.path.join(BASE, "poster.json")


def load_poster_store():
    try:
        with open(POSTER_STORE, encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("items") if isinstance(data, dict) else None
        return items if isinstance(items, list) else []
    except Exception:
        return []


def save_poster_store(items):
    _atomic_write_json(POSTER_STORE, {"items": items})


# ---------- 图生视频：Seedance 首帧图生视频 ----------
VIDEOGEN_DIR = os.path.join(BASE, "videogen")
VIDEOGEN_STORE = os.path.join(BASE, "videogen.json")
VIDEOGEN_POLL_SECONDS = 10
VIDEOGEN_TIMEOUT_SECONDS = 15 * 60
vg_jobs = {}
vg_jobs_lock = threading.Lock()


def set_vg_job(jid, **kw):
    with vg_jobs_lock:
        vg_jobs.setdefault(jid, {}).update(kw)
        return dict(vg_jobs[jid])


def get_vg_job(jid):
    with vg_jobs_lock:
        return dict(vg_jobs[jid]) if jid in vg_jobs else None


def load_videogen_store():
    try:
        with open(VIDEOGEN_STORE, encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("items") if isinstance(data, dict) else None
        return items if isinstance(items, list) else []
    except Exception:
        return []


def save_videogen_store(items):
    _atomic_write_json(VIDEOGEN_STORE, {"items": items})


def run_vg_job(jid, image_path, motion, duration, resolution,
               provider="wan"):
    """图生视频在后台线程跑：提交任务 → 轮询 → 下载保存。
    provider: wan（通义万相）或 seedance。"""
    label = "通义万相" if provider == "wan" else "Seedance"
    set_vg_job(jid, status="running", progress=5,
               message=f"正在提交给{label}…")
    rid = uuid.uuid4().hex[:12]
    rec_dir = os.path.join(VIDEOGEN_DIR, rid)
    os.makedirs(rec_dir, exist_ok=True)
    out_path = os.path.join(rec_dir, "video.mp4")
    try:
        prompt = videogen_prompt(motion, duration)
        if provider == "wan":
            task_id = wan_submit(image_path, prompt, duration,
                                 resolution)
        else:
            task_id = seedance_submit(image_path, prompt, duration,
                                      resolution)
    except Exception as e:
        log_traceback("videogen")
        shutil.rmtree(rec_dir, ignore_errors=True)
        set_vg_job(jid, status="error", progress=0,
                   message=f"提交失败：{e}")
        return
    set_vg_job(jid, progress=15, message=f"{label}正在生成…")
    deadline = time.time() + VIDEOGEN_TIMEOUT_SECONDS
    try:
        while True:
            if time.time() > deadline:
                raise RuntimeError("生成超时（15 分钟没出结果），重做一次")
            if provider == "wan":
                status, video_url, err = wan_status(task_id)
            else:
                status, video_url, err = seedance_status(task_id)
            if status == "succeeded" and video_url:
                break
            if status in ("failed", "cancelled", "expired"):
                raise RuntimeError(f"{label}生成失败：{err or status}")
            if status not in ("queued", "running", ""):
                raise RuntimeError(f"{label}状态异常：{status} {err}")
            time.sleep(VIDEOGEN_POLL_SECONDS)
        set_vg_job(jid, progress=85, message="正在下载视频…")
        if provider == "wan":
            wan_download(video_url, out_path)
        else:
            seedance_download(video_url, out_path)
    except Exception as e:
        log_traceback("videogen")
        shutil.rmtree(rec_dir, ignore_errors=True)
        set_vg_job(jid, status="error", progress=0,
                   message=f"图生视频失败：{e}")
        return
    dur = _probe_seconds(out_path) or float(duration)
    rec = {"id": rid, "video": "video.mp4",
           "duration": round(dur, 1), "motion": motion,
           "resolution": resolution, "provider": provider,
           "created": int(time.time())}
    saved = load_videogen_store()
    saved.insert(0, rec)
    save_videogen_store(saved[:50])
    set_vg_job(jid, status="done", progress=100, message="生成完成",
               record_id=rid)


# ---------- AI 口播：HeyGen 照片数字人 ----------
# 商家传一张正脸照片建数字人（$1.32/次，存下来复用），文案走
# 咱们自己的配音（CosyVoice/克隆音色），音频传给 HeyGen 对口型
# （$2.31/分钟 ≈ ¥0.28/秒）。只能用本人或同意了的照片。
ORAL_DIR = os.path.join(BASE, "oral")
ORAL_STORE = os.path.join(BASE, "oral.json")
ORAL_AVATARS_STORE = os.path.join(BASE, "oral_avatars.json")
ORAL_POLL_SECONDS = 8
ORAL_TIMEOUT_SECONDS = 15 * 60
oral_jobs = {}
oral_jobs_lock = threading.Lock()


def set_oral_job(jid, **kw):
    with oral_jobs_lock:
        oral_jobs.setdefault(jid, {}).update(kw)
        return dict(oral_jobs[jid])


def get_oral_job(jid):
    with oral_jobs_lock:
        return dict(oral_jobs[jid]) if jid in oral_jobs else None


def load_oral_store():
    try:
        with open(ORAL_STORE, encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("items") if isinstance(data, dict) else None
        return items if isinstance(items, list) else []
    except Exception:
        return []


def save_oral_store(items):
    _atomic_write_json(ORAL_STORE, {"items": items})


def load_oral_avatars():
    try:
        with open(ORAL_AVATARS_STORE, encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("items") if isinstance(data, dict) else None
        return items if isinstance(items, list) else []
    except Exception:
        return []


def save_oral_avatars(items):
    _atomic_write_json(ORAL_AVATARS_STORE, {"items": items})


def run_oral_job(jid, photo_path, avatar_rec, avatar_name, script,
                 voice, burn_subs, expressiveness="medium",
                 materials=None, compose_mode="none"):
    """口播在后台线程跑：配音 → （建数字人）→ 提交 → 轮询 → 下载
    → 烧字幕。avatar_rec 有值就复用已建好的数字人，不重复收费；
    新照片先按内容哈希找已建的，找不到才新建并存下来。"""
    set_oral_job(jid, status="running", progress=5,
                 message="正在配音…")
    rid = jid  # 与上传目录同 id，产品素材天然留在记录里供换剪法用
    rec_dir = os.path.join(ORAL_DIR, rid)
    workdir = os.path.join(rec_dir, "work")
    os.makedirs(workdir, exist_ok=True)
    out_path = os.path.join(rec_dir, "video.mp4")
    try:
        wav, sub, dur, tts_info = promo_tts(
            script, voice, 1.0, workdir, word_subs="auto",
            max_chars=10)
        set_oral_job(jid, progress=15, message="正在上传配音…")
        audio_asset = heygen_upload_asset(wav)
        if avatar_rec:
            avatar_id = avatar_rec["avatar_id"]
            shown_name = avatar_rec.get("name") or "数字人"
        else:
            with open(photo_path, "rb") as fh:
                photo_hash = hashlib.sha256(fh.read()).hexdigest()
            saved = load_oral_avatars()
            hit = next((a for a in saved
                        if a.get("photo_hash") == photo_hash), None)
            if hit:
                avatar_id = hit["avatar_id"]
                shown_name = hit.get("name") or "数字人"
                set_oral_job(jid, progress=25,
                             message="这张照片建过数字人，直接复用…")
            else:
                set_oral_job(jid, progress=25,
                             message="正在建数字人（首次约 ¥9.5）…")
                photo_asset = heygen_upload_asset(photo_path)
                avatar_id, group_id = heygen_create_photo_avatar(
                    photo_asset, avatar_name or "数字人")
                deadline = time.time() + 5 * 60
                while True:
                    if time.time() > deadline:
                        raise RuntimeError(
                            "数字人建了 5 分钟还没好，重做一次试试")
                    status, _preview, err = heygen_avatar_status(
                        avatar_id)
                    if status == "completed":
                        break
                    if status == "failed":
                        raise RuntimeError(
                            "数字人没建起来："
                            + (err or "照片审核没过，"
                               "换一张正脸清楚的照片试试"))
                    time.sleep(ORAL_POLL_SECONDS)
                aid = uuid.uuid4().hex[:12]
                photo_file = f"avatar_{aid}.jpg"
                os.makedirs(ORAL_DIR, exist_ok=True)
                shutil.copyfile(photo_path,
                                os.path.join(ORAL_DIR, photo_file))
                shown_name = avatar_name or "数字人"
                saved.insert(0, {
                    "id": aid, "avatar_id": avatar_id,
                    "group_id": group_id, "name": shown_name,
                    "photo": photo_file, "photo_hash": photo_hash,
                    "created": int(time.time())})
                save_oral_avatars(saved[:20])
        set_oral_job(jid, progress=40,
                     message="数字人正在说话生成中…")
        video_id = heygen_create_video(avatar_id, audio_asset,
                                       expressiveness)
        deadline = time.time() + ORAL_TIMEOUT_SECONDS
        while True:
            if time.time() > deadline:
                raise RuntimeError("生成超时（15 分钟没出结果），重做一次")
            status, video_url, err = heygen_video_status(video_id)
            if status == "completed" and video_url:
                break
            if status == "failed":
                raise RuntimeError(f"口播生成失败：{err or status}")
            time.sleep(ORAL_POLL_SECONDS)
        set_oral_job(jid, progress=85, message="正在下载视频…")
        raw_path = os.path.join(workdir, "raw.mp4")
        heygen_download(video_url, raw_path)
        # 原始口播、字幕、产品素材留一份在记录目录里，
        # 之后「换个剪法」本地重剪，不再调 HeyGen、不花钱
        for src_f, dst_f in (
                (raw_path, os.path.join(rec_dir, "raw.mp4")),
                (sub, os.path.join(
                    rec_dir, "sub" + os.path.splitext(sub)[1]))):
            try:
                shutil.copyfile(src_f, dst_f)
            except OSError:
                pass
        if materials:
            mat_dir = os.path.join(rec_dir, "materials")
            os.makedirs(mat_dir, exist_ok=True)
            for mi, m in enumerate(materials):
                try:
                    shutil.copyfile(m, os.path.join(
                        mat_dir,
                        f"material_{mi}{os.path.splitext(m)[1]}"))
                except OSError:
                    pass
        note = ""
        # 产品画面：画中画/切镜头本地合成，失败退回纯口播不丢视频
        composed_path = raw_path
        if compose_mode in ("pip", "cut") and materials:
            label = "画中画" if compose_mode == "pip" else "切镜头"
            set_oral_job(jid, progress=90,
                         message=f"正在合成{label}…")
            try:
                cand = os.path.join(workdir, "composed.mp4")
                if compose_mode == "pip":
                    oral_compose_pip(raw_path, materials, workdir,
                                     cand)
                else:
                    oral_compose_cut(raw_path, materials, sub,
                                     workdir, cand)
                composed_path = cand
            except BaseException as e:  # noqa
                note = f"{label}没合成上，先给纯口播版（{e}）"
        if burn_subs:
            set_oral_job(jid, progress=95, message="正在烧字幕…")
            try:
                burn_subtitles(composed_path, sub, workdir, out_path)
            except BaseException as e:  # noqa
                # 字幕烧不上也不能丢视频：钱已经花了，先给无字幕版
                shutil.copyfile(composed_path, out_path)
                note = (note + "；" if note else "") + \
                    f"字幕没烧上，先给无字幕版（{e}）"
        else:
            shutil.copyfile(composed_path, out_path)
    except BaseException as e:  # noqa
        log_traceback("oral")
        shutil.rmtree(rec_dir, ignore_errors=True)
        set_oral_job(jid, status="error", progress=0,
                     message=f"口播失败：{e}")
        return
    real_dur = _probe_seconds(out_path) or float(dur)
    rec = {"id": rid, "video": "video.mp4",
           "duration": round(real_dur, 1),
           "script": script[:60], "voice": voice,
           "avatar_name": shown_name, "note": note,
           "compose": compose_mode if materials else "none",
           "has_raw": True,
           "created": int(time.time())}
    saved = load_oral_store()
    saved.insert(0, rec)
    save_oral_store(saved[:50])
    set_oral_job(jid, status="done", progress=100,
                 message="生成完成", record_id=rid)


def _oral_record_sources(rid):
    """找一条口播记录留下的原始口播/字幕/产品素材。
    新记录在记录目录根下，老记录在 work/ 里，都认。"""
    rec_dir = os.path.join(ORAL_DIR, rid)
    raw = os.path.join(rec_dir, "raw.mp4")
    if not os.path.exists(raw):
        raw = os.path.join(rec_dir, "work", "raw.mp4")
    if not os.path.exists(raw):
        return None, None, []
    sub = None
    for cand_dir in (rec_dir, os.path.join(rec_dir, "work")):
        if os.path.isdir(cand_dir):
            for name in sorted(os.listdir(cand_dir)):
                if name.startswith("sub.") or name.endswith(
                        (".srt", ".ass")):
                    sub = os.path.join(cand_dir, name)
                    break
        if sub:
            break
    materials = []
    mat_dir = os.path.join(rec_dir, "materials")
    if os.path.isdir(mat_dir):
        materials = [os.path.join(mat_dir, n)
                     for n in sorted(os.listdir(mat_dir))]
    if not materials:
        work = os.path.join(rec_dir, "work")
        if os.path.isdir(work):
            materials = [os.path.join(work, n)
                         for n in sorted(os.listdir(work))
                         if n.startswith(("material_",
                                          "new_material_"))]
    return raw, sub, materials


def run_oral_recompose_job(jid, source_rec, compose_mode, burn_subs,
                           new_materials):
    """换个剪法：拿已生成的原始口播本地重剪（画中画/切镜头/纯口播），
    不调 HeyGen、不花钱。结果存成一条新记录，旧版保留。"""
    label = {"pip": "画中画", "cut": "切镜头"}.get(compose_mode,
                                                   "纯口播")
    set_oral_job(jid, status="running", progress=10,
                 message=f"正在重剪成{label}…")
    rid = jid
    rec_dir = os.path.join(ORAL_DIR, rid)
    workdir = os.path.join(rec_dir, "work")
    os.makedirs(workdir, exist_ok=True)
    out_path = os.path.join(rec_dir, "video.mp4")
    try:
        raw, sub, materials = _oral_record_sources(source_rec["id"])
        if not raw:
            raise RuntimeError(
                "这条没有留原始口播，没法换剪法，重新生成一条吧")
        if new_materials:
            materials = new_materials
        if compose_mode in ("pip", "cut") and not materials:
            raise RuntimeError(
                "没有产品素材：传几个产品照片/视频，或者选纯口播")
        if compose_mode == "cut" and not sub:
            raise RuntimeError("这条没有留字幕时间，切不了镜头")
        # 原始口播/字幕/素材复制到新记录，删旧版不影响新版
        shutil.copyfile(raw, os.path.join(rec_dir, "raw.mp4"))
        if sub:
            shutil.copyfile(sub, os.path.join(
                rec_dir, "sub" + os.path.splitext(sub)[1]))
        if materials:
            mat_dir = os.path.join(rec_dir, "materials")
            os.makedirs(mat_dir, exist_ok=True)
            copied = []
            for mi, m in enumerate(materials):
                dst = os.path.join(
                    mat_dir, f"material_{mi}{os.path.splitext(m)[1]}")
                shutil.copyfile(m, dst)
                copied.append(dst)
            materials = copied
        raw_local = os.path.join(rec_dir, "raw.mp4")
        composed_path = raw_local
        note = ""
        if compose_mode in ("pip", "cut"):
            cand = os.path.join(workdir, "composed.mp4")
            if compose_mode == "pip":
                oral_compose_pip(raw_local, materials, workdir, cand)
            else:
                oral_compose_cut(raw_local, materials, sub, workdir,
                                 cand)
            composed_path = cand
        if burn_subs and sub:
            set_oral_job(jid, progress=80, message="正在烧字幕…")
            try:
                burn_subtitles(composed_path, sub, workdir, out_path)
            except BaseException as e:  # noqa
                shutil.copyfile(composed_path, out_path)
                note = f"字幕没烧上，先给无字幕版（{e}）"
        else:
            shutil.copyfile(composed_path, out_path)
    except BaseException as e:  # noqa
        log_traceback("oral-recompose")
        shutil.rmtree(rec_dir, ignore_errors=True)
        shutil.rmtree(os.path.join(ORAL_DIR, jid), ignore_errors=True)
        set_oral_job(jid, status="error", progress=0,
                     message=f"换剪法失败：{e}")
        return
    dur = _probe_seconds(out_path) or source_rec.get("duration") or 0
    rec = {"id": rid, "video": "video.mp4",
           "duration": round(float(dur), 1),
           "script": source_rec.get("script") or "",
           "voice": source_rec.get("voice") or "",
           "avatar_name": source_rec.get("avatar_name") or "数字人",
           "note": note, "compose": compose_mode, "has_raw": True,
           "created": int(time.time())}
    saved = load_oral_store()
    saved.insert(0, rec)
    save_oral_store(saved[:50])
    shutil.rmtree(os.path.join(ORAL_DIR, jid), ignore_errors=True)
    set_oral_job(jid, status="done", progress=100,
                 message="重剪完成", record_id=rid)


# ---------- AI 换装：Seedream 模特生成与试穿任务 ----------
TRYON_DIR = os.path.join(BASE, "tryon")
TRYON_STORE = os.path.join(BASE, "tryon.json")
ty_jobs = {}
ty_jobs_lock = threading.Lock()

MODEL_DEFAULT_PROMPT = ("一位年轻女性服装模特，全身照，正面站姿，自然微笑，"
                        "纯色浅灰背景，专业电商摄影棚灯光，高清写实")


def set_ty_job(jid, **kw):
    with ty_jobs_lock:
        ty_jobs.setdefault(jid, {}).update(kw)
        return dict(ty_jobs[jid])


def get_ty_job(jid):
    with ty_jobs_lock:
        return dict(ty_jobs[jid]) if jid in ty_jobs else None


def load_tryon_store():
    try:
        with open(TRYON_STORE, encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("items") if isinstance(data, dict) else None
        return items if isinstance(items, list) else []
    except Exception:
        return []


def save_tryon_store(items):
    _atomic_write_json(TRYON_STORE, {"items": items})


def run_ty_model_job(jid, photo_path, prompt):
    """生成模特图：有照片 = 以照片人物为准，让 Seedream 重新生成一张
    新的棚拍全身照（不是原图直出）；没照片 = 按描述从零生成。
    成品存 web/tryon/<rid>/model.jpg。"""
    set_ty_job(jid, status="running", progress=10, message="正在准备模特…")
    rid = uuid.uuid4().hex[:12]
    rec_dir = os.path.join(TRYON_DIR, rid)
    os.makedirs(rec_dir, exist_ok=True)
    out_path = os.path.join(rec_dir, "model.jpg")
    try:
        p = prompt or MODEL_DEFAULT_PROMPT
        if photo_path:
            p = ("参考图 1 的人物，生成一张新的模特全身照："
                 + p + "，保持人物的脸和身材不变，竖版全身照，"
                   "纯色浅灰背景，专业电商摄影棚灯光")
            img_bytes = seedream_generate(p, [photo_path])
        else:
            img_bytes = seedream_generate(p + "，竖版全身照")
        with open(out_path, "wb") as f:
            f.write(img_bytes)
    except Exception as e:
        log_traceback("tryon")
        shutil.rmtree(rec_dir, ignore_errors=True)
        shutil.rmtree(os.path.join(TRYON_DIR, jid), ignore_errors=True)
        set_ty_job(jid, status="error", progress=0,
                   message=f"模特生成失败：{e}")
        return
    rec = {"id": rid, "kind": "model", "image": "model.jpg",
           "created": int(time.time())}
    items = load_tryon_store()
    items.insert(0, rec)
    save_tryon_store(items[:50])
    shutil.rmtree(os.path.join(TRYON_DIR, jid), ignore_errors=True)
    set_ty_job(jid, status="done", progress=100, message="模特已就绪",
               record_id=rid)


def _tryon_prompt(n_garments, has_background, extra_prompt):
    """换装提示词：图 1 模特，图 2..N 衣服，最后一张（有背景时）是
    背景环境。单件衣服且不换背景时保持原来的写法。"""
    g_end = 1 + n_garments
    if n_garments == 1 and not has_background:
        p = ("图 1 是模特，图 2 是一件衣服。让图 1 的模特穿上图 2 的衣服，"
             "保持模特的脸、身材、姿势和背景完全不变，衣服按原样合身穿好，"
             "真实自然，专业电商摄影棚质感")
    elif has_background:
        if n_garments == 1:
            p = ("图 1 是模特，图 2 是一件衣服，图 3 是背景环境。让图 1 "
                 "的模特穿上图 2 的衣服，保持模特的脸、身材、姿势不变，"
                 "背景和环境换成图 3 的场景，人物和背景光影协调，"
                 "真实自然")
        else:
            p = (f"图 1 是模特，图 2 至图 {g_end} 是衣服单品，"
                 f"图 {g_end + 1} 是背景环境。让图 1 的模特穿上图 2 至图 "
                 f"{g_end} 的衣服（按图中内容穿戴），保持模特的脸、身材、"
                 f"姿势不变，背景和环境换成图 {g_end + 1} 的场景，人物和"
                 "背景光影协调，真实自然")
    else:
        p = (f"图 1 是模特，图 2 至图 {g_end} 是衣服单品。让图 1 的"
             f"模特穿上图 2 至图 {g_end} 的衣服（按图中内容穿戴），"
             "保持模特的脸、身材、姿势和背景完全不变，衣服按原样"
             "合身穿好，真实自然，专业电商摄影棚质感")
    if extra_prompt:
        p += "。" + extra_prompt
    return p


def run_ty_tryon_job(jid, model_path, garment_paths, background_path,
                     extra_prompt):
    """换装：Seedream 多图融合，图 1 模特 + 衣服单品（可多张）+ 可选的
    背景环境图 → 穿上身的图。"""
    set_ty_job(jid, status="running", progress=10, message="正在换装…")
    rid = uuid.uuid4().hex[:12]
    rec_dir = os.path.join(TRYON_DIR, rid)
    os.makedirs(rec_dir, exist_ok=True)
    try:
        shutil.copyfile(model_path, os.path.join(rec_dir, "model.jpg"))
        for i, gp in enumerate(garment_paths, 1):
            shutil.copyfile(gp, os.path.join(
                rec_dir, f"garment_{i}.jpg"))
        refs = [model_path] + list(garment_paths)
        if background_path:
            shutil.copyfile(background_path,
                            os.path.join(rec_dir, "background.jpg"))
            refs.append(background_path)
        p = _tryon_prompt(len(garment_paths), bool(background_path),
                          extra_prompt)
        img_bytes = seedream_generate(p, refs)
        with open(os.path.join(rec_dir, "result.jpg"), "wb") as f:
            f.write(img_bytes)
    except Exception as e:
        log_traceback("tryon")
        shutil.rmtree(rec_dir, ignore_errors=True)
        shutil.rmtree(os.path.join(TRYON_DIR, jid), ignore_errors=True)
        set_ty_job(jid, status="error", progress=0,
                   message=f"换装失败：{e}")
        return
    rec = {"id": rid, "kind": "tryon", "image": "result.jpg",
           "created": int(time.time())}
    items = load_tryon_store()
    items.insert(0, rec)
    save_tryon_store(items[:50])
    shutil.rmtree(os.path.join(TRYON_DIR, jid), ignore_errors=True)
    set_ty_job(jid, status="done", progress=100, message="换装完成",
               record_id=rid)

RUN_LOG = os.path.join(BASE, "run.log")


def log_traceback(tag):
    """把异常堆栈写进 run.log（黑窗口关掉后还能查），绝不抛错。"""
    try:
        import traceback
        with open(RUN_LOG, "a", encoding="utf-8") as f:
            f.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')} {tag}]\n")
            f.write(traceback.format_exc())
    except Exception:
        pass


def _atomic_write_json(path, data):
    """原子写 JSON：先写临时文件再替换，避免中途断电/杀进程导致文件截断损坏。"""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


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
                    "sub_style": meta.get("sub_style", {}),
                    "match_info": meta.get("match_info", {}),
                })
    items.sort(key=lambda x: x["created"], reverse=True)
    return items[:30]


def load_profiles():
    """多档案：{"profiles": [...], "default_id": "..."|None}。
    每条档案只有 4 个字段：id / industry（一级）/ sub（二级，手填）/
    shop（店名）/ location（位置）。价格和需求不进档案。
    迁移：本地只有旧版单档案 profile.json 时，自动转成一条档案并设为
    默认（价格/需求字段直接丢弃，不报错），不删除旧文件。"""
    data = {"profiles": [], "default_id": None}
    existed = os.path.exists(PROFILES_PATH)
    if existed:
        try:
            with open(PROFILES_PATH, encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                data["profiles"] = [p for p in raw.get("profiles", [])
                                    if isinstance(p, dict)]
                data["default_id"] = raw.get("default_id")
        except Exception:
            # 文件损坏：先备份再重建，不要直接丢弃、也不要抛错导致
            # 前端收到空响应/HTML 错误页。
            try:
                bak = PROFILES_PATH + ".bak"
                if os.path.exists(bak):
                    bak = PROFILES_PATH + ".bak2"
                shutil.copyfile(PROFILES_PATH, bak)
            except Exception:
                pass
            data = {"profiles": [], "default_id": None}
    # 迁移只跑一次：profiles.json 从未存在过、且有旧版单档案时才转；
    # 否则用户删光档案后旧 profile.json 会每次加载都把档案复活。
    if not existed and os.path.exists(PROFILE_PATH):
        try:
            with open(PROFILE_PATH, encoding="utf-8") as f:
                old = json.load(f)
            if isinstance(old, dict) and str(old.get("shop") or "").strip():
                prof = {
                    "id": uuid.uuid4().hex[:8],
                    "industry": old.get("industry") or "餐饮",
                    "sub": str(old.get("sub") or "").strip(),
                    "shop": str(old.get("shop") or "").strip(),
                    "location": str(old.get("address")
                                    or old.get("location") or "").strip(),
                }
                if prof["industry"] not in INDUSTRIES:
                    prof["industry"] = "餐饮"
                data = {"profiles": [prof], "default_id": prof["id"]}
                save_profiles(data)
        except Exception:
            pass
    # 兜底：默认 id 必须指向一条真实存在的档案
    ids = {p.get("id") for p in data["profiles"]}
    if data["default_id"] not in ids:
        data["default_id"] = data["profiles"][0]["id"] \
            if data["profiles"] else None
    return data


def save_profiles(data):
    data = {"profiles": data.get("profiles", []),
            "default_id": data.get("default_id")}
    _atomic_write_json(PROFILES_PATH, data)
    return data


def default_profile():
    """默认档案（没有时返回 None）。"""
    data = load_profiles()
    for p in data["profiles"]:
        if p.get("id") == data["default_id"]:
            return p
    return None


def load_profile():
    """兼容老接口：返回默认档案的老字段形状
    {shop, industry, sub, address(=location), location, price:"", need:""}。"""
    p = default_profile()
    if not p:
        return {}
    return {"shop": p.get("shop", ""), "industry": p.get("industry", ""),
            "sub": p.get("sub", ""), "address": p.get("location", ""),
            "location": p.get("location", ""), "price": "", "need": ""}


def _clean_profile_fields(data):
    return {
        "industry": str(data.get("industry") or "餐饮").strip(),
        "sub": str(data.get("sub") or "").strip()[:60],
        "shop": str(data.get("shop") or "").strip()[:60],
        "location": str(data.get("location")
                         or data.get("address") or "").strip()[:120],
    }


def save_profile(data):
    """兼容老接口：把传来的单档案写成默认档案（价格/需求直接丢弃）。
    shop 为空表示删除默认档案。"""
    store = load_profiles()
    fields = _clean_profile_fields(data if isinstance(data, dict) else {})
    if not fields["shop"]:
        if store["default_id"]:
            store["profiles"] = [p for p in store["profiles"]
                                 if p.get("id") != store["default_id"]]
            store["default_id"] = (store["profiles"][0]["id"]
                                   if store["profiles"] else None)
            save_profiles(store)
        return {}
    if fields["industry"] not in INDUSTRIES:
        fields["industry"] = "餐饮"
    # 注意：要在 store 里找当前默认档案并直接改它（不能用 default_profile()，
    # 它是另一次 load 出来的副本，改了也存不回去）。
    cur = next((p for p in store["profiles"]
                if p.get("id") == store["default_id"]), None)
    if cur:
        cur.update(fields)
    else:
        cur = {"id": uuid.uuid4().hex[:8], **fields}
        store["profiles"].append(cur)
    store["default_id"] = cur["id"]
    save_profiles(store)
    return load_profile()


def _ffprobe():
    """便携包内 ffprobe 优先，否则用系统 PATH 里的。"""
    p = os.path.join(ROOT, "bin", "ffprobe.exe")
    if os.path.exists(p):
        return p
    return shutil.which("ffprobe") or ""


def _probe_seconds(path):
    """探视频时长（秒），失败返回 0。"""
    try:
        fp = _ffprobe()
        if not fp:
            return 0.0
        r = subprocess.run([fp, "-v", "quiet", "-show_entries",
                            "format=duration", "-of", "csv=p=0", path],
                           capture_output=True, text=True, timeout=15)
        return float((r.stdout or "0").strip() or 0)
    except Exception:  # noqa
        return 0.0


def _ffmpeg():
    """便携包内 ffmpeg 优先，否则用系统 PATH 里的。"""
    p = os.path.join(ROOT, "bin", "ffmpeg.exe")
    if os.path.exists(p):
        return p
    return shutil.which("ffmpeg") or ""


def _downscale_image(path, max_dim=2048):
    """图片太大时缩到最长边 2048px、转 JPEG，返回最终路径。
    Seedream 单张上限 30MB，2K 输出也不需要更大原图；8MB 以下
    不动。缩完没变小或失败返回原路径。"""
    try:
        if os.path.getsize(path) <= 8 * 1024 * 1024:
            return path
        ff = _ffmpeg()
        if not ff:
            return path
        out = os.path.splitext(path)[0] + ".small.jpg"
        r = subprocess.run(
            [ff, "-y", "-v", "error", "-i", path, "-vf",
             f"scale='if(gt(iw,ih),min({max_dim},iw),-2)':"
             f"'if(gt(iw,ih),-2,min({max_dim},ih))'",
             "-q:v", "3", out],
            capture_output=True, timeout=120)
        if r.returncode != 0 or not os.path.exists(out):
            return path
        if os.path.getsize(out) >= os.path.getsize(path):
            os.remove(out)
            return path
        os.remove(path)
        return out
    except Exception:  # noqa
        return path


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
           "--bgm-volume", str(params.get("bgm_volume", 50) / 100.0),
           "--copy-style", params.get("copy_style", "visit"),
           "--duration", str(params.get("duration", 30)),
           "--word-subs", params.get("word_subs", "auto"),
           "--sub-style", params.get("sub_style", "auto"),
           "--sub-font", params.get("sub_font", "auto"),
           "--top-title", params.get("top_title", ""),
           "--images", img_dir, "--out", out_path, "--workdir", workdir]
    if params.get("script_file"):
        cmd += ["--script-file", params["script_file"]]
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
            hook_title = []
            tp = os.path.join(workdir, "titles.json")
            if os.path.exists(tp):
                try:
                    with open(tp, encoding="utf-8") as f:
                        _tj = json.load(f)
                        titles = _tj.get("titles", [])
                        hook_title = _tj.get("hook_title", [])
                except Exception:
                    titles = []
                    hook_title = []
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
            # 实际成片时长（ffprobe 探出片，失败则不写，前端只显示目标时长）。
            actual_dur = None
            try:
                fp = _ffprobe()
                if fp:
                    r = subprocess.run(
                        [fp, "-v", "quiet", "-show_entries",
                         "format=duration", "-of", "csv=p=0", out_path],
                        capture_output=True, text=True, timeout=15)
                    actual_dur = round(float((r.stdout or "0").strip() or 0), 1)
            except Exception:  # noqa
                actual_dur = None
            # 实际用的字幕样式（auto 随机选的也写清楚，记入结果/历史）。
            sub_style = {}
            tp3 = os.path.join(workdir, "sub_style.json")
            if os.path.exists(tp3):
                try:
                    with open(tp3, encoding="utf-8") as f:
                        sub_style = json.load(f)
                except Exception:
                    sub_style = {}
            # 顶部钩子样式（对齐/底框也是每次随机，记入结果/历史）。
            hook_style = {}
            tp5 = os.path.join(workdir, "hook_style.json")
            if os.path.exists(tp5):
                try:
                    with open(tp5, encoding="utf-8") as f:
                        hook_style = json.load(f)
                except Exception:
                    hook_style = {}
            # 时长贴合不上的说明（扩写+调语速都兜不住时管线会写明原因）。
            dur_note = tts_info.get("duration_note", "")
            # 画面匹配情况（识图匹配 / 顺序播放），结果页与历史都明示。
            match_info = {}
            tp4 = os.path.join(workdir, "match_info.json")
            if os.path.exists(tp4):
                try:
                    with open(tp4, encoding="utf-8") as f:
                        match_info = json.load(f)
                except Exception:
                    match_info = {}
            set_job(jid, status="done", progress=100, message="生成完成",
                    titles=titles, hook_title=hook_title,
                    hook_style=hook_style,
                    tts=tts_info, tts_warn=tts_warn,
                    actual_duration=actual_dur, sub_style=sub_style,
                    duration_note=dur_note, match_info=match_info)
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
        self._responded = True
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        # 接口数据不许浏览器缓存：不然拉了更新页面还是旧数据
        # （2026-12-12 dragon 拉更新后页面没变，疑似手机浏览器缓存）
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json_error(self, err, where):
        """兜底：任何未捕获异常都记进 run.log 并返回 JSON 500，
        绝不让前端收到 HTML 错误页或空响应。"""
        log_traceback(where)
        self.close_connection = True
        if getattr(self, "_responded", False):
            return  # 已经开始回响应了，再写一个 JSON 只会把连接搞乱
        try:
            self.send_json({"error": f"服务端出错（{where}）：{err}，"
                                     "详情见 run.log"}, 500)
        except Exception:
            pass

    def do_GET(self):
        self._responded = False
        try:
            self._do_GET()
        except Exception as e:  # noqa
            self._json_error(e, "GET " + urlparse(self.path).path)

    def do_POST(self):
        self._responded = False
        try:
            self._do_POST()
        except Exception as e:  # noqa
            self._json_error(e, "POST " + urlparse(self.path).path)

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
        self._responded = True
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if ctype.startswith("text/html"):
            # 页面本身不许缓存：拉完更新刷新就得是新版，
            # 不然手机浏览器会一直拿着旧页面（2026-12-12 踩过）
            self.send_header("Cache-Control", "no-store")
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

    def _do_GET(self):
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
            if voice_id in all_voice_ids():
                vname = voice_label(voice_id)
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
        if path == "/api/ping":
            # 探针：前端用它确认自己连的是本应用的服务（而不是别的
            # 静态文件服务器/旧版服务，后者会返回 HTML 或 404）。
            return self.send_json({"ok": True, "app": "promo-video",
                                   "version": "v3"})
        if path == "/api/profiles":
            return self.send_json(load_profiles())
        if path == "/api/profile":
            return self.send_json(load_profile())
        if path == "/api/history":
            return self.send_json({"items": list_history()})
        if path == "/api/options":
            key, ws = load_dashscope()
            dk, dep = load_doubao()
            return self.send_json({"industries": INDUSTRIES,
                                   "voices": VOICES,
                                   "edge_voices": EDGE_VOICES,
                                   "edge_voice_styles": EDGE_VOICE_STYLES,
                                   "cosy_voices": COSY_VOICES,
                                   "cosy_voice_styles": COSY_VOICE_STYLES,
                                   "cosy_configured": bool(key and ws),
                                   "doubao_configured": bool(dk and dep),
                                   "viggle_configured": bool(load_viggle()),
                                   "seedream_configured": bool(load_seedream()),
                                   "seedance_configured":
                                       bool(load_seedance()[0]),
                                   "heygen_configured":
                                       bool(load_heygen()),
                                   "videogen_motions":
                                       {k: v[0] for k, v
                                        in VIDEOGEN_MOTIONS.items()},
                                   "videogen_providers": {
                                       "wan": {
                                           "label": "通义万相",
                                           "configured":
                                               bool(load_wan()[0]),
                                           "resolutions":
                                               wan_capabilities()[0],
                                           "durations":
                                               wan_capabilities()[1],
                                           "note": "免费额度 50 秒 · 之后按量付费"},
                                       "seedance": {
                                           "label": "Seedance",
                                           "configured":
                                               bool(load_seedance()[0]),
                                           "resolutions":
                                               seedance_resolutions(),
                                           "durations": [5, 10],
                                           "note": "需账户余额 200 元开通 · "
                                                   "720p 约 ¥2.5/5 秒"}},
                                   "bgm_styles": BGM_STYLES,
                                   "copy_styles": {"visit": "探店口播",
                                                   "owner": "店主自述",
                                                   "promo": "优惠促销",
                                                   "product": "产品介绍"}})
        if path == "/api/tongkuan/list":
            return self.send_json({"items": load_tongkuan_store()})
        if path == "/api/remix/list":
            return self.send_json({"items": load_remix_store()})
        m = re.match(r"^/api/remix/status/([0-9a-f]+)$", path)
        if m:
            job = get_rm_job(m.group(1))
            if not job:
                return self.send_json({"error": "任务不存在"}, 404)
            return self.send_json(job)
        m = re.match(r"^/api/remix/file/([0-9a-f]+)/video\.mp4$", path)
        if m:
            p = os.path.join(REMIX_DIR, m.group(1), "video.mp4")
            if os.path.exists(p):
                return self.send_file(p, "video/mp4")
        if path == "/api/tryon/list":
            return self.send_json({"items": load_tryon_store()})
        m = re.match(r"^/api/tryon/status/([0-9a-f]+)$", path)
        if m:
            job = get_ty_job(m.group(1))
            if not job:
                return self.send_json({"error": "任务不存在"}, 404)
            return self.send_json(job)
        m = re.match(r"^/api/tryon/file/([0-9a-f]+)/"
                     r"(model|garment(?:_\d+)?|background|result)\.jpg$",
                     path)
        if m:
            p = os.path.join(TRYON_DIR, m.group(1), m.group(2) + ".jpg")
            if os.path.exists(p):
                return self.send_file(p, "image/jpeg")
        if path == "/api/collection/list":
            return self.send_json({"items": load_collection_store()})
        m = re.match(r"^/api/collection/status/([0-9a-f]+)$", path)
        if m:
            job = get_col_job(m.group(1))
            if not job:
                return self.send_json({"error": "任务不存在"}, 404)
            return self.send_json(job)
        m = re.match(r"^/api/collection/file/([0-9a-f]+)/video\.mp4$",
                     path)
        if m:
            p = os.path.join(COLLECTION_DIR, m.group(1), "video.mp4")
            if os.path.exists(p):
                return self.send_file(p, "video/mp4")
        if path == "/api/poster/list":
            return self.send_json({"items": load_poster_store()})
        m = re.match(r"^/api/poster/file/([0-9a-f]+)/poster\.jpg$", path)
        if m:
            p = os.path.join(POSTER_DIR, m.group(1), "poster.jpg")
            if os.path.exists(p):
                return self.send_file(p, "image/jpeg")
        if path == "/api/videogen/list":
            return self.send_json({"items": load_videogen_store()})
        if path == "/api/oral/list":
            return self.send_json({"items": load_oral_store()})
        if path == "/api/oral/avatars":
            return self.send_json({"items": [
                {"id": a.get("id"), "name": a.get("name"),
                 "created": a.get("created")}
                for a in load_oral_avatars()]})
        m = re.match(r"^/api/oral/status/([0-9a-f]+)$", path)
        if m:
            job = get_oral_job(m.group(1))
            if not job:
                return self.send_json({"error": "任务不存在"}, 404)
            return self.send_json(job)
        m = re.match(r"^/api/oral/file/([0-9a-f]+)/video\.mp4$", path)
        if m:
            p = os.path.join(ORAL_DIR, m.group(1), "video.mp4")
            if os.path.exists(p):
                return self.send_file(p, "video/mp4")
        m = re.match(r"^/api/oral/avatar-photo/([0-9a-f]+)\.jpg$", path)
        if m:
            p = os.path.join(ORAL_DIR, f"avatar_{m.group(1)}.jpg")
            if os.path.exists(p):
                return self.send_file(p, "image/jpeg")
        m = re.match(r"^/api/videogen/status/([0-9a-f]+)$", path)
        if m:
            job = get_vg_job(m.group(1))
            if not job:
                return self.send_json({"error": "任务不存在"}, 404)
            return self.send_json(job)
        m = re.match(r"^/api/videogen/file/([0-9a-f]+)/video\.mp4$",
                     path)
        if m:
            p = os.path.join(VIDEOGEN_DIR, m.group(1), "video.mp4")
            if os.path.exists(p):
                return self.send_file(p, "video/mp4")
        m = re.match(r"^/api/tongkuan/status/([0-9a-f]+)$", path)
        if m:
            job = get_tk_job(m.group(1))
            if not job:
                return self.send_json({"error": "任务不存在"}, 404)
            return self.send_json(job)
        m = re.match(r"^/api/tongkuan/file/([0-9a-f]+)/"
                     r"(cover\.jpg|shot_\d+\.jpg)$", path)
        if m:
            p = os.path.join(TONGKUAN_DIR, m.group(1), m.group(2))
            if os.path.exists(p):
                return self.send_file(p, "image/jpeg")
            return self.send_json({"error": "not found"}, 404)
        if path == "/api/voices":
            # 声音库用：CosyVoice 系统音色 + 已克隆音色 + 默认音色。
            # cosy_configured 只告诉前端有没有配 key，key 本身绝不返回。
            key, ws = load_dashscope()
            store = load_cloned_voices()
            return self.send_json({"cosy_configured": bool(key and ws),
                                   "cosy_voices": COSY_VOICES,
                                   "cosy_voice_styles": COSY_VOICE_STYLES,
                                   "cloned": store.get("cloned", []),
                                   "default_voice":
                                       store.get("default_voice")})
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

    def _do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/profiles":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "请求为空"}, 400)
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"error": "数据格式不对"}, 400)
            action = str(data.get("action") or "").strip()
            store = load_profiles()
            profiles = store["profiles"]
            if action == "create":
                fields = _clean_profile_fields(data)
                if not fields["shop"]:
                    return self.send_json({"error": "请填写店名"}, 400)
                if fields["industry"] not in INDUSTRIES:
                    return self.send_json({"error": "行业不对"}, 400)
                prof = {"id": uuid.uuid4().hex[:8], **fields}
                profiles.append(prof)
                store["default_id"] = prof["id"]  # 新建即设为默认
                return self.send_json(save_profiles(store))
            if action in ("update", "delete", "set_default"):
                pid = str(data.get("id") or "")
                target = next((p for p in profiles
                               if p.get("id") == pid), None)
                if not target:
                    return self.send_json({"error": "档案不存在"}, 404)
                if action == "update":
                    fields = _clean_profile_fields(data)
                    if not fields["shop"]:
                        return self.send_json({"error": "请填写店名"}, 400)
                    if fields["industry"] not in INDUSTRIES:
                        return self.send_json({"error": "行业不对"}, 400)
                    target.update(fields)
                elif action == "delete":
                    profiles[:] = [p for p in profiles
                                   if p.get("id") != pid]
                    if store["default_id"] == pid:
                        store["default_id"] = (profiles[0]["id"]
                                               if profiles else None)
                else:  # set_default：同一时间只有一个默认
                    store["default_id"] = pid
                return self.send_json(save_profiles(store))
            return self.send_json({"error": "未知操作"}, 400)
        if path == "/api/profile":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "请求为空"}, 400)
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"error": "数据格式不对"}, 400)
            return self.send_json(save_profile(data))
        if path == "/api/history/delete":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "请求为空"}, 400)
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"error": "数据格式不对"}, 400)
            jid = str(data.get("id") or "")
            if not re.fullmatch(r"[0-9a-f]+", jid):
                return self.send_json({"error": "任务不存在"}, 404)
            # 防路径穿越：解析后的目录必须直接位于 jobs 目录之下，
            # 绝不能删 jobs 目录本身或别的路径。
            jobs_root = os.path.realpath(JOBS_DIR)
            job_dir = os.path.realpath(os.path.join(JOBS_DIR, jid))
            if os.path.dirname(job_dir) != jobs_root:
                return self.send_json({"error": "任务不存在"}, 404)
            job = get_job(jid)
            if not job and not os.path.isdir(job_dir):
                return self.send_json({"error": "任务不存在"}, 404)
            if job.get("status") in ("queued", "running"):
                return self.send_json(
                    {"error": "正在生成，稍后再删"}, 400)
            try:
                with jobs_lock:
                    jobs.pop(jid, None)
                if os.path.isdir(job_dir):
                    shutil.rmtree(job_dir)
            except Exception as e:  # noqa
                return self.send_json({"error": f"删除失败：{e}"}, 500)
            return self.send_json({"ok": True})
        if path == "/api/voices/clone":
            # 克隆音色：录音（MediaRecorder）或上传的音频/视频。
            # 复刻走阿里云音色复刻接口（Base64 Data URI 提交，本地包无需公网 URL）。
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "文件太大或为空"}, 413)
            try:
                fields, files = parse_multipart(
                    body, self.headers.get("Content-Type", ""))
            except Exception as e:  # noqa
                return self.send_json({"error": f"上传解析失败：{e}"}, 400)
            name = (fields.get("name") or "我的声音").strip()[:20] or "我的声音"
            ups = [x for x in files if x[0] == "audio"]
            if not ups:
                return self.send_json({"error": "请先录音或上传一段音频/视频"},
                                      400)
            _fn, filename, data = ups[0]
            ext = os.path.splitext(filename)[1].lower() or ".webm"
            if ext not in (".wav", ".mp3", ".m4a", ".webm", ".mp4",
                           ".mov", ".ogg", ".aac", ".flac"):
                return self.send_json({"error": "不支持的音频/视频格式"}, 400)
            workdir = os.path.join(BASE, "clone_tmp", uuid.uuid4().hex[:12])
            os.makedirs(workdir, exist_ok=True)
            src = os.path.join(workdir, "ref" + ext)
            try:
                with open(src, "wb") as fh:
                    fh.write(data)
                voice_id = cosyvoice_clone_voice(src, name, workdir)
            except Exception as e:  # noqa
                log_traceback("clone_voice")
                return self.send_json({"error": f"克隆失败：{e}"}, 500)
            finally:
                shutil.rmtree(workdir, ignore_errors=True)
            store = load_cloned_voices()
            entry = {"id": voice_id, "name": name,
                     "created": int(time.time()),
                     "model": "cosyvoice-v3-flash", "source": "clone"}
            store["cloned"].append(entry)
            if not store.get("default_voice"):
                store["default_voice"] = voice_id
            save_cloned_voices(store)
            return self.send_json({"ok": True, "voice": entry})
        if path == "/api/voices/delete":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "请求为空"}, 400)
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"error": "数据格式不对"}, 400)
            vid = str(data.get("id") or "")
            if not re.fullmatch(r"[A-Za-z0-9_\-]+", vid):
                return self.send_json({"error": "音色不存在"}, 404)
            store = load_cloned_voices()
            if not any(c.get("id") == vid for c in store["cloned"]):
                return self.send_json({"error": "音色不存在"}, 404)
            cosyvoice_delete_voice(vid)  # 尽力删远端，失败也不拦本地删除
            store["cloned"] = [c for c in store["cloned"]
                               if c.get("id") != vid]
            if store.get("default_voice") == vid:
                store["default_voice"] = (store["cloned"][0]["id"]
                                          if store["cloned"] else None)
            save_cloned_voices(store)
            _remove_quiet(os.path.join(BASE, "preview", vid + ".mp3"))
            return self.send_json({"ok": True})
        if path == "/api/voices/default":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "请求为空"}, 400)
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"error": "数据格式不对"}, 400)
            vid = str(data.get("id") or "")
            if vid not in all_voice_ids():
                return self.send_json({"error": "音色不存在"}, 404)
            store = load_cloned_voices()
            store["default_voice"] = vid
            save_cloned_voices(store)
            return self.send_json({"ok": True})
        if path == "/api/tongkuan/decompose":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "请求为空"}, 400)
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"error": "数据格式不对"}, 400)
            raw = str(data.get("link") or "")
            link = extract_douyin_link(raw) or raw.strip()
            if "douyin.com" not in link:
                return self.send_json(
                    {"error": "请粘贴抖音视频链接（也可以直接粘贴整段分享口令）"},
                    400)
            dk, dep = load_doubao()
            if not dk or not dep:
                return self.send_json(
                    {"error": "还没配豆包：去火山引擎方舟控制台开通模型、"
                              "创建推理接入点、创建 API Key，再填进电脑上 "
                              "promo-video 文件夹里的 config.json"
                              "（doubao_api_key、doubao_endpoint_id），"
                              "重启服务就能用"}, 400)
            prof = default_profile()
            tid = uuid.uuid4().hex[:12]
            set_tk_job(tid, status="queued", progress=0,
                       message="排队中…", created=time.time())
            threading.Thread(target=run_tk_job,
                             args=(tid, link, (prof or {}).get("shop", ""),
                                   (prof or {}).get("industry", "餐饮")),
                             daemon=True).start()
            return self.send_json({"id": tid})
        if path == "/api/tongkuan/delete":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "请求为空"}, 400)
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"error": "数据格式不对"}, 400)
            rid = str(data.get("id") or "")
            items = [x for x in load_tongkuan_store()
                     if str(x.get("id")) != rid]
            save_tongkuan_store(items)
            shutil.rmtree(os.path.join(TONGKUAN_DIR, rid),
                          ignore_errors=True)
            return self.send_json({"ok": True})
        if path == "/api/tongkuan/decompose-file":
            dk, dep = load_doubao()
            if not dk or not dep:
                return self.send_json(
                    {"error": "还没配豆包：去火山引擎方舟控制台开通模型、"
                              "创建推理接入点、创建 API Key，再填进电脑上 "
                              "promo-video 文件夹里的 config.json"
                              "（doubao_api_key、doubao_endpoint_id），"
                              "重启服务就能用"}, 400)
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "文件太大或为空"}, 413)
            try:
                fields, files = parse_multipart(
                    body, self.headers.get("Content-Type", ""))
            except Exception as e:  # noqa
                return self.send_json({"error": f"上传解析失败：{e}"}, 400)
            vid = next((x for x in files if x[0] == "video"), None)
            if not vid:
                return self.send_json({"error": "请先选择一个视频文件"},
                                      400)
            _, filename, data = vid
            ext = os.path.splitext(filename)[1].lower()
            if ext not in (".mp4", ".mov", ".webm", ".mkv", ".avi",
                           ".m4v"):
                return self.send_json(
                    {"error": "只支持 mp4/mov/webm/mkv/avi 视频文件"}, 400)
            prof = default_profile()
            tid = uuid.uuid4().hex[:12]
            workdir = os.path.join(TONGKUAN_DIR, tid, "work")
            os.makedirs(workdir, exist_ok=True)
            video_path = os.path.join(workdir, "source" + ext)
            with open(video_path, "wb") as fh:
                fh.write(data)
            set_tk_job(tid, status="queued", progress=0,
                       message="排队中…", created=time.time())
            threading.Thread(target=run_tk_file_job,
                             args=(tid, video_path, filename,
                                   (prof or {}).get("shop", ""),
                                   (prof or {}).get("industry", "餐饮")),
                             daemon=True).start()
            return self.send_json({"id": tid})
        if path == "/api/remix/generate":
            if not load_viggle():
                return self.send_json(
                    {"error": "还没配 Viggle：去 viggle.ai 注册、创建 API "
                              "Key，再填进电脑上 promo-video 文件夹里的 "
                              "config.json（viggle_api_key），重启服务就能用"},
                    400)
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "文件太大或为空"}, 413)
            try:
                fields, files = parse_multipart(
                    body, self.headers.get("Content-Type", ""))
            except Exception as e:  # noqa
                return self.send_json({"error": f"上传解析失败：{e}"}, 400)
            photo = next((x for x in files if x[0] == "photo"), None)
            motion = next((x for x in files if x[0] == "motion"), None)
            background = (fields.get("background") or "original").strip()
            if background not in ("original", "model"):
                background = "original"
            if not photo:
                return self.send_json(
                    {"error": "请先上传人物照片（模特穿着衣服的全身照）"},
                    400)
            if not motion:
                return self.send_json({"error": "请先上传动作视频"}, 400)
            _, photo_name, photo_data = photo
            _, motion_name, motion_data = motion
            photo_ext = os.path.splitext(photo_name)[1].lower()
            motion_ext = os.path.splitext(motion_name)[1].lower()
            if photo_ext not in (".jpg", ".jpeg", ".png", ".webp"):
                return self.send_json(
                    {"error": "人物照片只支持 jpg/png/webp"}, 400)
            if motion_ext not in (".mp4", ".mov", ".webm", ".mkv", ".avi"):
                return self.send_json(
                    {"error": "动作视频只支持 mp4/mov/webm/mkv/avi"}, 400)
            if len(photo_data) > 20 * 1024 * 1024:
                return self.send_json({"error": "人物照片超过 20MB"}, 400)
            if len(motion_data) > 100 * 1024 * 1024:
                return self.send_json({"error": "动作视频超过 100MB"}, 400)
            jid = uuid.uuid4().hex[:12]
            workdir = os.path.join(REMIX_DIR, jid, "work")
            os.makedirs(workdir, exist_ok=True)
            photo_path = os.path.join(workdir, "photo" + photo_ext)
            motion_path = os.path.join(workdir, "motion" + motion_ext)
            with open(photo_path, "wb") as fh:
                fh.write(photo_data)
            with open(motion_path, "wb") as fh:
                fh.write(motion_data)
            duration = _probe_seconds(motion_path)
            cost_usd = round(max(duration, 0.5) * 0.01, 2)
            set_rm_job(jid, status="queued", progress=0,
                       message="排队中…", created=time.time())
            threading.Thread(target=run_remix_job,
                             args=(jid, photo_path, motion_path,
                                   duration, cost_usd, background),
                             daemon=True).start()
            return self.send_json({"id": jid, "estimated_usd": cost_usd,
                                   "duration": round(duration, 1)})
        if path == "/api/remix/delete":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "请求为空"}, 400)
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"error": "数据格式不对"}, 400)
            rid = str(data.get("id") or "")
            items = [x for x in load_remix_store()
                     if str(x.get("id")) != rid]
            save_remix_store(items)
            shutil.rmtree(os.path.join(REMIX_DIR, rid),
                          ignore_errors=True)
            return self.send_json({"ok": True})
        if path == "/api/tryon/model":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "文件太大或为空"}, 413)
            try:
                fields, files = parse_multipart(
                    body, self.headers.get("Content-Type", ""))
            except Exception as e:  # noqa
                return self.send_json({"error": f"上传解析失败：{e}"}, 400)
            prompt = (fields.get("prompt") or "").strip()
            photo = next((x for x in files if x[0] == "photo"), None)
            if not photo and not prompt:
                return self.send_json(
                    {"error": "传一张模特照片，或写一句模特描述"}, 400)
            # 生成模特都要调 Seedream（有照片时以照片人物为准重新生成），
            # 所以先验 key。
            if not load_seedream():
                return self.send_json(
                    {"error": "还没配方舟 key：去火山引擎方舟控制台开通 "
                              "Seedream 4.0 模型，把 API Key 填进电脑上 "
                              "promo-video 文件夹里的 config.json"
                              "（doubao_api_key），重启服务就能用"},
                    400)
            photo_path = None
            if photo:
                _, photo_name, photo_data = photo
                photo_ext = os.path.splitext(photo_name)[1].lower()
                if photo_ext not in (".jpg", ".jpeg", ".png", ".webp"):
                    return self.send_json(
                        {"error": "模特照片只支持 jpg/png/webp"}, 400)
            jid = uuid.uuid4().hex[:12]
            workdir = os.path.join(TRYON_DIR, jid, "work")
            os.makedirs(workdir, exist_ok=True)
            if photo:
                photo_path = os.path.join(workdir,
                                          "photo" + photo_ext)
                with open(photo_path, "wb") as fh:
                    fh.write(photo_data)
                photo_path = _downscale_image(photo_path)
                if os.path.getsize(photo_path) > 30 * 1024 * 1024:
                    return self.send_json(
                        {"error": "模特照片超过 30MB（Seedream 单张上限），"
                                  "换张小一点的图再试"}, 400)
            set_ty_job(jid, status="queued", progress=0,
                       message="排队中…", created=time.time())
            threading.Thread(target=run_ty_model_job,
                             args=(jid, photo_path, prompt),
                             daemon=True).start()
            return self.send_json({"id": jid})
        if path == "/api/tryon/generate":
            if not load_seedream():
                return self.send_json(
                    {"error": "还没配方舟 key：去火山引擎方舟控制台开通 "
                              "Seedream 4.0 模型，把 API Key 填进电脑上 "
                              "promo-video 文件夹里的 config.json"
                              "（doubao_api_key），重启服务就能用"},
                    400)
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "文件太大或为空"}, 413)
            try:
                fields, files = parse_multipart(
                    body, self.headers.get("Content-Type", ""))
            except Exception as e:  # noqa
                return self.send_json({"error": f"上传解析失败：{e}"}, 400)
            model_id = (fields.get("model_id") or "").strip()
            extra = (fields.get("prompt") or "").strip()
            background_last = (fields.get("background_last")
                               or "1").strip() not in ("0", "false", "")
            garments = [x for x in files if x[0] == "garment"]
            if not model_id:
                return self.send_json({"error": "请先准备好模特图"}, 400)
            if not garments:
                return self.send_json({"error": "请先上传衣服图片"}, 400)
            if background_last and len(garments) < 2:
                return self.send_json(
                    {"error": "要换背景请至少传 2 张图：前面是衣服，"
                              "最后 1 张是背景；只传衣服就把“最后一张"
                              "是背景”关掉"}, 400)
            # Seedream 单次最多 14 张参考图：1 张模特 + 衣服 + 1 张背景。
            max_garments = 12 if background_last else 13
            if len(garments) > max_garments + (1 if background_last else 0):
                return self.send_json(
                    {"error": f"一次最多传 {max_garments} 件衣服"
                              "（加 1 张背景）"}, 400)
            model_path = os.path.join(TRYON_DIR, model_id, "model.jpg")
            if not os.path.exists(model_path):
                return self.send_json({"error": "模特图找不到了，重新生成一次"},
                                      400)
            jid = uuid.uuid4().hex[:12]
            workdir = os.path.join(TRYON_DIR, jid, "work")
            os.makedirs(workdir, exist_ok=True)
            garment_paths = []
            background_path = None
            items = list(garments)
            if background_last:
                background_path = items.pop()
            for i, (_, g_name, g_data) in enumerate(items, 1):
                g_ext = os.path.splitext(g_name)[1].lower()
                if g_ext not in (".jpg", ".jpeg", ".png", ".webp"):
                    return self.send_json(
                        {"error": "衣服图片只支持 jpg/png/webp"}, 400)
                gp = os.path.join(workdir, f"garment_{i}" + g_ext)
                with open(gp, "wb") as fh:
                    fh.write(g_data)
                gp = _downscale_image(gp)
                if os.path.getsize(gp) > 30 * 1024 * 1024:
                    return self.send_json(
                        {"error": f"第 {i} 张衣服图片超过 30MB（Seedream "
                                  "单张上限），换张小一点的图再试"}, 400)
                garment_paths.append(gp)
            if background_path:
                _, bg_name, bg_data = background_path
                bg_ext = os.path.splitext(bg_name)[1].lower()
                if bg_ext not in (".jpg", ".jpeg", ".png", ".webp"):
                    return self.send_json(
                        {"error": "背景图片只支持 jpg/png/webp"}, 400)
                bp = os.path.join(workdir, "background" + bg_ext)
                with open(bp, "wb") as fh:
                    fh.write(bg_data)
                bp = _downscale_image(bp)
                if os.path.getsize(bp) > 30 * 1024 * 1024:
                    return self.send_json(
                        {"error": "背景图片超过 30MB（Seedream 单张上限），"
                                  "换张小一点的图再试"}, 400)
                background_path = bp
            set_ty_job(jid, status="queued", progress=0,
                       message="排队中…", created=time.time())
            threading.Thread(target=run_ty_tryon_job,
                             args=(jid, model_path, garment_paths,
                                   background_path, extra),
                             daemon=True).start()
            return self.send_json({"id": jid})
        if path == "/api/tryon/delete":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "请求为空"}, 400)
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"error": "数据格式不对"}, 400)
            rid = str(data.get("id") or "")
            items = [x for x in load_tryon_store()
                     if str(x.get("id")) != rid]
            save_tryon_store(items)
            shutil.rmtree(os.path.join(TRYON_DIR, rid),
                          ignore_errors=True)
            return self.send_json({"ok": True})
        if path == "/api/collection/generate":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "文件太大或为空"}, 413)
            try:
                fields, files = parse_multipart(
                    body, self.headers.get("Content-Type", ""))
            except Exception as e:  # noqa
                return self.send_json({"error": f"上传解析失败：{e}"}, 400)
            bgm_style = (fields.get("bgm") or "auto").strip()
            if bgm_style not in BGM_STYLES:
                bgm_style = "auto"
            prof = default_profile() or {}
            shop = (fields.get("shop") or "").strip() or prof.get("shop", "")
            industry = ((fields.get("industry") or "").strip()
                        or prof.get("industry", "") or "餐饮")
            if industry not in INDUSTRIES:
                industry = "餐饮"
            try:
                meta = json.loads(fields.get("items") or "[]")
            except Exception:
                return self.send_json({"error": "单品信息格式不对"}, 400)
            imgs = [x for x in files if x[0] == "item"]
            if len(imgs) < COLLECTION_MIN_ITEMS:
                return self.send_json(
                    {"error": f"上新合集至少要 {COLLECTION_MIN_ITEMS} 张图"},
                    400)
            if len(imgs) > COLLECTION_MAX_ITEMS:
                return self.send_json(
                    {"error": f"上新合集最多 {COLLECTION_MAX_ITEMS} 张图"},
                    400)
            if not isinstance(meta, list) or len(meta) != len(imgs):
                return self.send_json({"error": "单品信息和图片对不上"}, 400)
            jid = uuid.uuid4().hex[:12]
            workdir = os.path.join(COLLECTION_DIR, jid, "work")
            os.makedirs(workdir, exist_ok=True)
            items = []
            for i, ((_, name, data), m) in enumerate(zip(imgs, meta), 1):
                ext = os.path.splitext(name)[1].lower()
                if ext not in (".jpg", ".jpeg", ".png", ".webp"):
                    return self.send_json(
                        {"error": f"第 {i} 张只支持 jpg/png/webp"}, 400)
                item_name = str((m or {}).get("name") or "").strip()
                if not item_name:
                    return self.send_json(
                        {"error": f"第 {i} 张没填单品名称"}, 400)
                p = os.path.join(workdir, f"item_{i}" + ext)
                with open(p, "wb") as fh:
                    fh.write(data)
                p = _downscale_image(p)
                items.append({"image": p, "name": item_name,
                              "price": str((m or {}).get("price") or "")
                                     .strip()})
            set_col_job(jid, status="queued", progress=0,
                        message="排队中…", created=time.time())
            threading.Thread(target=run_collection_job,
                             args=(jid, items, bgm_style, shop, industry),
                             daemon=True).start()
            return self.send_json({"id": jid})
        if path == "/api/collection/delete":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "请求为空"}, 400)
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"error": "数据格式不对"}, 400)
            rid = str(data.get("id") or "")
            items = [x for x in load_collection_store()
                     if str(x.get("id")) != rid]
            save_collection_store(items)
            shutil.rmtree(os.path.join(COLLECTION_DIR, rid),
                          ignore_errors=True)
            return self.send_json({"ok": True})
        if path == "/api/poster/generate":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "文件太大或为空"}, 413)
            try:
                fields, files = parse_multipart(
                    body, self.headers.get("Content-Type", ""))
            except Exception as e:  # noqa
                return self.send_json({"error": f"上传解析失败：{e}"}, 400)
            title = (fields.get("title") or "").strip()
            subtitle = (fields.get("subtitle") or "").strip()
            price = (fields.get("price") or "").strip()
            prof = default_profile() or {}
            shop = (fields.get("shop") or "").strip() or prof.get("shop", "")
            address = ((fields.get("address") or "").strip()
                       or prof.get("location", ""))
            industry = ((fields.get("industry") or "").strip()
                        or prof.get("industry", "") or "餐饮")
            if industry not in INDUSTRIES:
                industry = "餐饮"
            layout = (fields.get("layout") or "single").strip()
            if layout not in ("single", "grid"):
                layout = "single"
            ratio = (fields.get("ratio") or "3:4").strip()
            if ratio not in ("3:4", "1:1"):
                ratio = "3:4"
            # 设计版：local=本地合成（免费、字永远不错）；ai=Seedream
            # 整张设计（含文字排版，约 ¥0.2–0.3 一张，文字偶尔会错，
            # 错了点“换一张”重出）。
            mode = (fields.get("mode") or "local").strip()
            if mode not in ("local", "ai"):
                mode = "local"
            if not title:
                return self.send_json({"error": "请填海报标题"}, 400)
            imgs = [x for x in files if x[0] == "image"]
            if not imgs:
                return self.send_json({"error": "请先上传图片"}, 400)
            if len(imgs) > 4:
                return self.send_json({"error": "海报最多 4 张图"}, 400)
            rid = uuid.uuid4().hex[:12]
            rec_dir = os.path.join(POSTER_DIR, rid)
            os.makedirs(rec_dir, exist_ok=True)
            workdir = os.path.join(POSTER_DIR, rid, "work")
            os.makedirs(workdir, exist_ok=True)
            paths = []
            for i, (_, name, data) in enumerate(imgs, 1):
                ext = os.path.splitext(name)[1].lower()
                if ext not in (".jpg", ".jpeg", ".png", ".webp"):
                    return self.send_json(
                        {"error": f"第 {i} 张只支持 jpg/png/webp"}, 400)
                p = os.path.join(workdir, f"img_{i}" + ext)
                with open(p, "wb") as fh:
                    fh.write(data)
                paths.append(_downscale_image(p))
            out_path = os.path.join(rec_dir, "poster.jpg")
            try:
                if mode == "ai":
                    ai_poster_generate(paths, title, subtitle, price,
                                       shop, address, layout, ratio,
                                       industry, workdir, out_path)
                else:
                    make_poster(paths, title, subtitle, price, shop,
                                address, layout, ratio, industry, workdir,
                                out_path)
            except BaseException as e:
                # run() 失败会 sys.exit：请求线程里只会断掉本次请求，
                # 不能让它把异常吞成断连，要回一个能看懂的错。
                log_traceback("poster")
                shutil.rmtree(rec_dir, ignore_errors=True)
                return self.send_json({"error": f"海报失败：{e}"}, 400)
            shutil.rmtree(workdir, ignore_errors=True)
            rec = {"id": rid, "image": "poster.jpg", "title": title,
                   "layout": layout, "ratio": ratio, "mode": mode,
                   "created": int(time.time())}
            saved = load_poster_store()
            saved.insert(0, rec)
            save_poster_store(saved[:50])
            return self.send_json({"id": rid, "mode": mode, "image":
                                   f"/api/poster/file/{rid}/poster.jpg"})
        if path == "/api/poster/delete":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "请求为空"}, 400)
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"error": "数据格式不对"}, 400)
            rid = str(data.get("id") or "")
            items = [x for x in load_poster_store()
                     if str(x.get("id")) != rid]
            save_poster_store(items)
            shutil.rmtree(os.path.join(POSTER_DIR, rid),
                          ignore_errors=True)
            return self.send_json({"ok": True})
        if path == "/api/copy/generate":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "请求为空"}, 400)
            try:
                fields, files = parse_multipart(
                    body, self.headers.get("Content-Type", ""))
            except Exception as e:  # noqa
                return self.send_json({"error": f"提交解析失败：{e}"}, 400)
            style = (fields.get("style") or "store").strip()
            if style not in ("store", "dialog", "hook"):
                return self.send_json({"error": "未知的文案类型"}, 400)
            shop = (fields.get("shop") or "").strip()
            industry = (fields.get("industry") or "").strip()
            sub = (fields.get("sub") or "").strip()
            if sub:
                industry = f"{industry}/{sub}" if industry else sub
            address = (fields.get("address") or "").strip()
            price = (fields.get("price") or "").strip()
            selling = (fields.get("selling") or "").strip()
            question = (fields.get("question") or "").strip()
            answer = (fields.get("answer") or "").strip()
            try:
                duration = int((fields.get("duration") or "30").strip())
            except ValueError:
                duration = 30
            if duration not in (20, 30, 45, 60):
                duration = 30
            if not shop:
                return self.send_json(
                    {"error": "请先去档案库设一个默认档案"}, 400)
            if style == "hook":
                if not selling:
                    return self.send_json(
                        {"error": "请先填一句卖点或产品"}, 400)
                need = selling
            elif style == "dialog":
                if not question or not answer:
                    return self.send_json(
                        {"error": "请把顾客常问的和店主的回答要点都填上"},
                        400)
                need = f"顾客常问：{question}；店主回答要点：{answer}"
            else:
                if not selling:
                    return self.send_json(
                        {"error": "请先填一句卖点或特色"}, 400)
                need = selling
            key, ep = load_doubao()
            if not key or not ep:
                return self.send_json(
                    {"error": "还没配豆包：去火山引擎方舟控制台开通模型、"
                              "创建推理接入点、创建 API Key，再填进电脑上 "
                              "promo-video 文件夹里的 config.json"
                              "（doubao_api_key、doubao_endpoint_id），"
                              "重启服务就能用"}, 400)
            try:
                if style == "hook":
                    hooks = doubao_hooks(key, ep, shop, need, industry)
                    return self.send_json({"hooks": hooks})
                script, titles, _hook = doubao_script_and_titles(
                    key, ep, shop, need, industry, price, address,
                    duration, style=style)
                return self.send_json({"script": script, "titles": titles})
            except Exception as e:  # noqa
                log_traceback("copy")
                return self.send_json({"error": f"豆包文案失败：{e}"}, 500)
        if path == "/api/videogen/generate":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "文件太大或为空"}, 413)
            try:
                fields, files = parse_multipart(
                    body, self.headers.get("Content-Type", ""))
            except Exception as e:  # noqa
                return self.send_json({"error": f"上传解析失败：{e}"}, 400)
            provider = (fields.get("provider") or "wan").strip()
            if provider not in ("wan", "seedance"):
                provider = "wan"
            if provider == "wan":
                allowed_res, allowed_dur = wan_capabilities()
            else:
                allowed_res = seedance_resolutions()
                allowed_dur = [5, 10]
            motion = (fields.get("motion") or "push").strip()
            if motion not in VIDEOGEN_MOTIONS:
                motion = "push"
            try:
                duration = int((fields.get("duration")
                                or str(allowed_dur[0])).strip())
            except ValueError:
                duration = allowed_dur[0]
            if duration not in allowed_dur:
                return self.send_json(
                    {"error": f"这个模型不支持 {duration} 秒，"
                              "可选 "
                              + "、".join(str(x) for x in allowed_dur)
                              + " 秒"}, 400)
            resolution = (fields.get("resolution")
                          or allowed_res[0]).strip()
            if resolution not in allowed_res:
                return self.send_json(
                    {"error": f"这个模型不支持 {resolution}，可选 "
                              + "、".join(allowed_res)}, 400)
            imgs = [x for x in files if x[0] == "image"]
            if not imgs:
                return self.send_json({"error": "请先上传商品图"}, 400)
            _, img_name, img_data = imgs[0]
            ext = os.path.splitext(img_name)[1].lower()
            if ext not in (".jpg", ".jpeg", ".png", ".webp"):
                return self.send_json(
                    {"error": "商品图只支持 jpg/png/webp"}, 400)
            jid = uuid.uuid4().hex[:12]
            workdir = os.path.join(VIDEOGEN_DIR, jid, "work")
            os.makedirs(workdir, exist_ok=True)
            img_path = os.path.join(workdir, "image" + ext)
            with open(img_path, "wb") as fh:
                fh.write(img_data)
            img_path = _downscale_image(img_path)
            set_vg_job(jid, status="queued", progress=0,
                       message="排队中…", created=time.time())
            threading.Thread(target=run_vg_job,
                             args=(jid, img_path, motion, duration,
                                   resolution, provider),
                             daemon=True).start()
            return self.send_json({"id": jid})
        if path == "/api/videogen/delete":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "请求为空"}, 400)
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"error": "数据格式不对"}, 400)
            rid = str(data.get("id") or "")
            items = [x for x in load_videogen_store()
                     if str(x.get("id")) != rid]
            save_videogen_store(items)
            shutil.rmtree(os.path.join(VIDEOGEN_DIR, rid),
                          ignore_errors=True)
            return self.send_json({"ok": True})
        if path == "/api/oral/generate":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "文件太大或为空"}, 413)
            try:
                fields, files = parse_multipart(
                    body, self.headers.get("Content-Type", ""))
            except Exception as e:  # noqa
                return self.send_json({"error": f"上传解析失败：{e}"}, 400)
            if not load_heygen():
                return self.send_json(
                    {"error": "还没配 HeyGen：去 heygen.com 注册、给 API "
                              "钱包充值（最低 $5），在 "
                              "platform.heygen.com/api-keys 建 API Key，"
                              "填进 config.json（heygen_api_key），"
                              "重启服务就能用"}, 400)
            script = (fields.get("script") or "").strip()
            if not script:
                return self.send_json({"error": "请填写口播文案"}, 400)
            if len(script) > 300:
                return self.send_json(
                    {"error": "文案太长了，控制在 300 字以内"
                              "（约 60 秒）"}, 400)
            voice = (fields.get("voice") or "").strip()
            if voice not in all_voice_ids():
                voice = "huayan"
            burn_subs = (fields.get("burn_subs") or "1").strip() != "0"
            expressiveness = (fields.get("expressiveness")
                              or "medium").strip()
            if expressiveness not in ("high", "medium", "low"):
                expressiveness = "medium"
            avatar_name = (fields.get("avatar_name") or "").strip()[:20]
            avatar_rec = None
            avatar_local_id = (fields.get("avatar_id") or "").strip()
            if avatar_local_id:
                avatar_rec = next(
                    (a for a in load_oral_avatars()
                     if str(a.get("id")) == avatar_local_id), None)
                if not avatar_rec:
                    return self.send_json(
                        {"error": "选的数字人不存在了，重新传照片吧"}, 400)
            jid = uuid.uuid4().hex[:12]
            workdir = os.path.join(ORAL_DIR, jid, "work")
            os.makedirs(workdir, exist_ok=True)
            photo_path = None
            if not avatar_rec:
                imgs = [x for x in files if x[0] == "photo"]
                if not imgs:
                    return self.send_json(
                        {"error": "请先上传一张正脸照片，或者选一个"
                                  "已建好的数字人"}, 400)
                _, img_name, img_data = imgs[0]
                ext = os.path.splitext(img_name)[1].lower()
                if ext not in (".jpg", ".jpeg", ".png", ".webp"):
                    return self.send_json(
                        {"error": "照片只支持 jpg/png/webp"}, 400)
                photo_path = os.path.join(workdir, "photo" + ext)
                with open(photo_path, "wb") as fh:
                    fh.write(img_data)
                photo_path = _downscale_image(photo_path)
            # 产品素材（可选）：画中画/切镜头用，最多 6 个
            compose_mode = (fields.get("compose_mode")
                            or "none").strip()
            if compose_mode not in ("none", "pip", "cut"):
                compose_mode = "none"
            materials = []
            mat_files = [x for x in files if x[0] == "materials"][:6]
            for mi, (_, m_name, m_data) in enumerate(mat_files):
                m_ext = os.path.splitext(m_name)[1].lower()
                if m_ext not in (".jpg", ".jpeg", ".png", ".webp",
                                 ".mp4", ".mov", ".webm", ".m4v"):
                    return self.send_json(
                        {"error": "产品素材只支持图片（jpg/png/webp）"
                                  "和视频（mp4/mov/webm）"}, 400)
                m_path = os.path.join(workdir, f"material_{mi}{m_ext}")
                with open(m_path, "wb") as fh:
                    fh.write(m_data)
                if m_ext in (".jpg", ".jpeg", ".png", ".webp"):
                    m_path = _downscale_image(m_path)
                materials.append(m_path)
            if compose_mode != "none" and not materials:
                compose_mode = "none"
            set_oral_job(jid, status="queued", progress=0,
                         message="排队中…", created=time.time())
            threading.Thread(
                target=run_oral_job,
                args=(jid, photo_path, avatar_rec, avatar_name,
                      script, voice, burn_subs, expressiveness,
                      materials, compose_mode),
                daemon=True).start()
            return self.send_json({"id": jid})
        if path == "/api/oral/delete":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "请求为空"}, 400)
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"error": "数据格式不对"}, 400)
            rid = str(data.get("id") or "")
            items = [x for x in load_oral_store()
                     if str(x.get("id")) != rid]
            save_oral_store(items)
            shutil.rmtree(os.path.join(ORAL_DIR, rid),
                          ignore_errors=True)
            return self.send_json({"ok": True})
        if path == "/api/oral/recompose":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "文件太大或为空"}, 413)
            try:
                fields, files = parse_multipart(
                    body, self.headers.get("Content-Type", ""))
            except Exception as e:  # noqa
                return self.send_json({"error": f"上传解析失败：{e}"}, 400)
            source_id = (fields.get("record_id") or "").strip()
            source_rec = next(
                (x for x in load_oral_store()
                 if str(x.get("id")) == source_id), None)
            if not source_rec:
                return self.send_json({"error": "这条口播不存在了"}, 400)
            compose_mode = (fields.get("compose_mode")
                            or "pip").strip()
            if compose_mode not in ("none", "pip", "cut"):
                compose_mode = "pip"
            burn_subs = (fields.get("burn_subs") or "1").strip() != "0"
            jid = uuid.uuid4().hex[:12]
            workdir = os.path.join(ORAL_DIR, jid, "work")
            os.makedirs(workdir, exist_ok=True)
            new_materials = []
            mat_files = [x for x in files if x[0] == "materials"][:6]
            for mi, (_, m_name, m_data) in enumerate(mat_files):
                m_ext = os.path.splitext(m_name)[1].lower()
                if m_ext not in (".jpg", ".jpeg", ".png", ".webp",
                                 ".mp4", ".mov", ".webm", ".m4v"):
                    return self.send_json(
                        {"error": "产品素材只支持图片（jpg/png/webp）"
                                  "和视频（mp4/mov/webm）"}, 400)
                m_path = os.path.join(workdir, f"new_material_{mi}{m_ext}")
                with open(m_path, "wb") as fh:
                    fh.write(m_data)
                if m_ext in (".jpg", ".jpeg", ".png", ".webp"):
                    m_path = _downscale_image(m_path)
                new_materials.append(m_path)
            set_oral_job(jid, status="queued", progress=0,
                         message="排队中…", created=time.time())
            threading.Thread(
                target=run_oral_recompose_job,
                args=(jid, source_rec, compose_mode, burn_subs,
                      new_materials),
                daemon=True).start()
            return self.send_json({"id": jid})
        if path == "/api/oral/avatars/delete":
            body = self.read_body()
            if body is None:
                return self.send_json({"error": "请求为空"}, 400)
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"error": "数据格式不对"}, 400)
            aid = str(data.get("id") or "")
            items = load_oral_avatars()
            target = next((a for a in items
                           if str(a.get("id")) == aid), None)
            save_oral_avatars([a for a in items
                               if str(a.get("id")) != aid])
            if target and target.get("photo"):
                try:
                    os.remove(os.path.join(ORAL_DIR, target["photo"]))
                except OSError:
                    pass
            return self.send_json({"ok": True})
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

        # 生成用默认档案：店名/行业/位置自动带入；二级行业拼进需求，
        # 让文案里体现具体品类（如“主营火锅”）；一级行业决定用哪个模板。
        prof = default_profile()
        sub = f("sub") or (prof or {}).get("sub", "")
        params = {
            "shop": f("shop") or (prof or {}).get("shop", ""),
            "need": f("need"),
            "industry": (prof or {}).get("industry")
                        or f("industry", "餐饮"),
            "price": f("price"),
            "address": (prof or {}).get("location", "") or f("address"),
            "voice": f("voice", "huayan"),
            "bgm": f("bgm", "auto"),
            "copy_style": f("copy_style", "visit"),
            "word_subs": "on" if f("word_subs", "on") == "on" else "off",
            "sub_style": f("sub_style", "auto"),
            "sub_font": f("sub_font", "auto"),
            "custom_script": f("custom_script"),
            "top_title": f("top_title"),
        }
        if params["sub_style"] not in ("auto", "classic", "big",
                                       "quote", "boxed"):
            params["sub_style"] = "auto"
        if params["sub_font"] not in ("auto", "sans", "serif", "kuaile",
                                      "deyi", "huangyou", "wenkai"):
            params["sub_font"] = "auto"
        if sub and sub not in params["need"]:
            params["need"] = f"主营{sub}。" + params["need"]
        try:
            params["speed"] = min(max(float(f("speed", "1.0")), 0.7), 1.5)
        except ValueError:
            params["speed"] = 1.0
        # 音乐音量：页面滑条 0–100%，默认 50%，夹到 0–100 再换算成 0.0–1.0
        try:
            params["bgm_volume"] = min(max(int(f("bgm_volume", "50")), 0), 100)
        except ValueError:
            params["bgm_volume"] = 50
        # 成片时长：只接受 20/30/45/60 四档，非法值回退 30 秒。
        try:
            params["duration"] = int(f("duration", "30"))
        except ValueError:
            params["duration"] = 30
        if params["duration"] not in (20, 30, 45, 60):
            params["duration"] = 30
        if params["industry"] not in INDUSTRIES:
            params["industry"] = "餐饮"
        if params["voice"] not in all_voice_ids():
            params["voice"] = "huayan"
        if params["bgm"] not in BGM_STYLES:
            params["bgm"] = "auto"
        if params["copy_style"] not in ("visit", "owner", "promo", "product"):
            params["copy_style"] = "visit"
        media = [x for x in files if x[0] in ("images", "media")]
        if not params["shop"]:
            return self.send_json(
                {"error": "还没有默认档案，请先去档案库新增并设为默认"}, 400)
        if not params["need"] and not params["custom_script"]:
            return self.send_json({"error": "请填写一句话需求"}, 400)
        if not params["need"]:
            params["need"] = "同款脚本"
        if not (MIN_MEDIA <= len(media) <= MAX_MEDIA):
            return self.send_json(
                {"error": f"请上传 {MIN_MEDIA}–{MAX_MEDIA} 个素材（照片或视频）"}, 400)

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
        script_file = ""
        if params.get("custom_script"):
            script_file = os.path.join(job_dir, "custom_script.txt")
            with open(script_file, "w", encoding="utf-8") as fh:
                fh.write(params["custom_script"])
            params["script_file"] = script_file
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


# ---------- HTTPS 自签证书（手机直接录音用） ----------
# 浏览器只在安全上下文里放行 getUserMedia/MediaRecorder。局域网 IP
# 的 http 不算安全上下文，唯一的办法是 https + 自签证书：手机第一
# 次打开会弹“连接不是私密连接”，点“高级→继续前往”一次即可。
# 证书只在启动时按需生成，IP 变了自动重生成；证书/私钥不进 Git。
def _cert_sans_ok(cert_path, ip):
    """证书是否可用：存在、未过期、SAN 里含当前局域网 IP 和 127.0.0.1。
    有 cryptography 时验 SAN，没有时只看 cert_ip.txt 的记录。"""
    if not (os.path.exists(cert_path) and os.path.exists(KEY_PATH)):
        return False
    try:
        from cryptography import x509
        with open(cert_path, "rb") as f:
            cert = x509.load_pem_x509_certificate(f.read())
        import datetime
        now = datetime.datetime.now(datetime.timezone.utc)
        if cert.not_valid_after_utc < now:
            return False
        try:
            san = cert.extensions.get_extension_for_class(
                x509.SubjectAlternativeName).value
            ips = {str(v) for v in san.get_values_for_type(x509.IPAddress)}
            return ip in ips and "127.0.0.1" in ips
        except x509.ExtensionNotFound:
            return False
    except ImportError:
        try:
            with open(CERT_IP_PATH, encoding="utf-8") as f:
                return f.read().strip() == ip
        except OSError:
            return False
    except Exception:  # noqa
        return False


def _gen_cert_cryptography(ip):
    """cryptography 库生成自签证书（RSA 2048，SAN 含局域网 IP /
    127.0.0.1 / localhost，有效期 1 年）。"""
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    import datetime
    import ipaddress
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, ip)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(subject).issuer_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName([
                x509.IPAddress(ipaddress.ip_address(ip)),
                x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                x509.DNSName("localhost")]), critical=False)
            .sign(key, hashes.SHA256()))
    with open(KEY_PATH, "wb") as f:
        f.write(key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption()))
    with open(CERT_PATH, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(CERT_IP_PATH, "w", encoding="utf-8") as f:
        f.write(ip)
    return True


def _gen_cert_openssl(ip):
    """备用：系统 openssl 命令行生成自签证书（要求 openssl 1.1.1+）。"""
    openssl = shutil.which("openssl")
    if not openssl:
        return False
    san = f"subjectAltName=IP:{ip},IP:127.0.0.1,DNS:localhost"
    r = subprocess.run(
        [openssl, "req", "-x509", "-newkey", "rsa:2048",
         "-keyout", KEY_PATH, "-out", CERT_PATH, "-days", "365",
         "-nodes", "-subj", f"/CN={ip}", "-addext", san],
        capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        return False
    with open(CERT_IP_PATH, "w", encoding="utf-8") as f:
        f.write(ip)
    return True


def ensure_https_cert(ip):
    """启动时确保自签证书就绪：已存在且 SAN 含当前 IP 就复用，
    否则重新生成。返回 (ok, 方式说明)。"""
    if _cert_sans_ok(CERT_PATH, ip):
        return True, "复用已有证书"
    for name, gen in (("cryptography", _gen_cert_cryptography),
                      ("openssl", _gen_cert_openssl)):
        try:
            if gen(ip):
                return True, f"已生成自签证书（{name}）"
        except Exception:  # noqa
            continue
    return False, ("没有 cryptography 也没有 openssl，无法生成自签证书："
                   "请把 cryptography 依赖包合并进 python\\Lib\\"
                   "site-packages 后重启")


def serve_https(ip):
    """HTTPS 服务跑在独立线程，与 HTTP 共用同一个 Handler。"""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(CERT_PATH, KEY_PATH)
    httpd = ThreadingHTTPServer(("0.0.0.0", HTTPS_PORT), Handler)
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    try:
        httpd.serve_forever()
    except OSError as e:
        print(f"HTTPS 启动失败：{HTTPS_PORT} 端口已被占用（{e}），"
              "http 照常用，手机直接录音暂不可用。", flush=True)


if __name__ == "__main__":
    os.makedirs(JOBS_DIR, exist_ok=True)
    ip = lan_ip()
    print(f"本地打开：  http://127.0.0.1:{PORT}", flush=True)
    print(f"手机打开：  http://{ip}:{PORT}（手机和电脑连同一个 Wi-Fi）",
          flush=True)
    cert_ok, cert_msg = ensure_https_cert(ip)
    if cert_ok:
        print(f"手机录音：  https://{ip}:{HTTPS_PORT}（{cert_msg}）",
              flush=True)
        print("  手机录音请用上面这个 https 地址打开；第一次会提示"
              "“连接不是私密连接”，点“高级→继续前往”即可。",
              flush=True)
        threading.Thread(target=serve_https, args=(ip,),
                         daemon=True).start()
    else:
        print(f"HTTPS 未启动：{cert_msg}", flush=True)
        print("  不影响 http 正常用；录音请继续用“手机录音机录一段”上传。",
              flush=True)
    try:
        ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
    except OSError as e:
        print(f"启动失败：{PORT} 端口已被占用（{e}）——"
              "可能已有旧的黑窗口在跑，或者别的程序占了这个端口。",
              flush=True)
        print("请先关掉所有黑窗口再重开 启动.bat；如果还不行，"
              "换个端口启动：set PORT=8766 再运行。", flush=True)
        sys.exit(1)
