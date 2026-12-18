#!/usr/bin/env python3
"""
商家探店短视频管线 v3（Linux / Windows 便携包共用）
流程：素材(照片/视频) + 行业/店名/价格/地址/一句话需求
  -> 口播文案(大模型优先, 行业模板兜底) -> TTS配音(多音色/语速)
  -> 模板合成(9:16/标题条/价格条/字幕/BGM) -> 成片 + 发布标题

用法：
  python make_promo.py --shop "老王理发" --industry 理发 \
      --need "新店开业,老师傅手艺好" --price "剪发15元" --address "小区门口" \
      --voice huayan --speed 1.0 --bgm light \
      --images ./素材 --out 成片.mp4

大模型文案（可选）：用已配的豆包（方舟）key 和接入点
  （config.json 的 doubao_api_key / doubao_endpoint_id），
  文案失败或没配时自动用行业模板，价格/地址只用商家填的真实信息，不编。

CosyVoice 配音（可选）：把阿里云百炼的 API Key 和业务空间 ID 写进
  同目录 config.json {"dashscope_api_key": "sk-...",
  "dashscope_workspace_id": "xxx"}，或设环境变量 DASHSCOPE_API_KEY /
  DASHSCOPE_WORKSPACE_ID。没配时自动回退 Edge/Piper。克隆音色存在
  web/voices.json（不进仓库）。
"""
import argparse
import base64
import importlib.util
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
import uuid

BASE = os.path.dirname(os.path.abspath(__file__))
W, H = 720, 1280

# ---------- 工具定位（Windows 便携包优先用包内 exe，Linux 用系统命令） ----------
def _bin(name):
    p = os.path.join(BASE, "bin", name + ".exe")
    return p if os.path.exists(p) else name

FFMPEG = _bin("ffmpeg")
FFPROBE = _bin("ffprobe")
PIPER_EXE = os.path.join(BASE, "bin", "piper", "piper.exe")
FONTS_DIR = os.path.join(BASE, "fonts")
FONT_FILE = os.path.join(FONTS_DIR, "NotoSansCJK-Bold.ttc")
# 顶部钩子标题的高级字体：衬线粗体（宋体风格，像“好家不是样板间”那张图）。
# 文件是可选的依赖（约 7MB，见 fonts/NotoSerifCJKsc-Bold.otf），
# 没放进来时自动回退到黑体，不报错。
SERIF_FONT_FILE = os.path.join(FONTS_DIR, "NotoSerifCJKsc-Bold.otf")
# 图上那种圆润活泼的字体：站酷快乐体（ZCOOL KuaiLe，免费可商用，OFL）。
# 文件是可选的依赖（约 1.4MB，见 fonts/ZCOOLKuaiLe-Regular.ttf），
# 没放进来时自动回退到黑体，不报错。
ROUNDED_FONT_FILE = os.path.join(FONTS_DIR, "ZCOOLKuaiLe-Regular.ttf")
# 下面字幕用的另外三款美观字体（都是免费可商用 OFL，可子集化分发）：
# 得意黑（窄斜、潮流短视频风）、站酷庆科黄油体（圆润、黄油感）、
# 霞鹜文楷（书法感、文艺）。文件是可选的依赖，见 fonts/ 下同名文件，
# 没放进来时自动回退到黑体，不报错。
DEYI_FONT_FILE = os.path.join(FONTS_DIR, "SmileySans-Oblique.ttf")
HUANGYOU_FONT_FILE = os.path.join(FONTS_DIR,
                                  "ZCOOLQingKeHuangYou-Regular.ttf")
WENKAI_FONT_FILE = os.path.join(FONTS_DIR, "LXGWWenKai-Regular.ttf")
# 顶部钩子标题专用的另外三款字体（只给钩子用，不进字幕下拉，
# 和字幕字体不重复；都是免费可商用 OFL，可子集化分发）：
# 站酷小薇 LOGO 体（展示风、醒目）、马善政毛笔（毛笔书法感）、
# 志莽行书（行书手写感）。文件是可选的依赖，见 fonts/ 下同名文件，
# 没放进来时自动跳过，不报错。
XIAOWEI_FONT_FILE = os.path.join(FONTS_DIR, "ZCOOLXiaoWei-Regular.ttf")
MASHANZHENG_FONT_FILE = os.path.join(FONTS_DIR, "MaShanZheng-Regular.ttf")
ZHIMANGXING_FONT_FILE = os.path.join(FONTS_DIR, "ZhiMangXing-Regular.ttf")
# 字幕字体选项：key → （字体族名，字体文件）。族名是 libass/fontconfig
# 认的名字，文件要在 FONTS_DIR 里（subtitles 滤镜的 fontsdir 指过去）。
# 文件没装进来时自动回退到黑体，不报错。
SUB_FONTS = {
    "sans": ("Noto Sans CJK SC", FONT_FILE),
    "serif": ("Noto Serif CJK SC", SERIF_FONT_FILE),
    "kuaile": ("ZCOOL KuaiLe", ROUNDED_FONT_FILE),
    "deyi": ("Smiley Sans Oblique", DEYI_FONT_FILE),
    "huangyou": ("ZCOOL QingKe HuangYou", HUANGYOU_FONT_FILE),
    "wenkai": ("LXGW WenKai", WENKAI_FONT_FILE),
}


def resolve_sub_font(key):
    """字幕字体 key → 字体族名；key 非法或文件没装就回退到黑体。"""
    fam, path = SUB_FONTS.get(key or "sans", SUB_FONTS["sans"])
    if key == "sans" or os.path.exists(path):
        return fam
    return SUB_FONTS["sans"][0]


SUB_FONT_LABELS = {
    "sans": "黑体", "serif": "宋体", "kuaile": "快乐体",
    "deyi": "得意黑", "huangyou": "黄油体", "wenkai": "文楷",
}


def resolve_sub_font_key(choice):
    """auto：每次生成随机选一种已装好的字幕字体；指定字体直接用；
    非法值也随机。随机只在文件存在的字体里挑，没装的不参与，
    免得抽中没装的字体又回退黑体、看起来总是一样。"""
    import random
    if choice in SUB_FONTS:
        return choice
    avail = [k for k, (fam, path) in SUB_FONTS.items()
             if k == "sans" or os.path.exists(path)]
    return random.choice(avail)


if not os.path.exists(FONT_FILE):
    FONT_FILE = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
    FONTS_DIR = os.path.dirname(FONT_FILE)


# ---------- espeak-ng 数据定位（Piper 华燕等 espeak 型音色必需） ----------
# 根因：华燕模型的 phoneme_type 是 "espeak"。v3 优先用 Python piper_tts 模块，
# 它自带的 espeak-ng 在 Windows 上不认传进去的路径，只认编译期写死的路径
# （如 D:/a/piper1-gpl/.../espeak-ng-data），导致 phontab 找不到、配音失败。
# v1 只用包内 piper.exe（能找到身边自带的 espeak-ng-data），所以没出问题。
# 只有 ESPEAK_DATA_PATH 环境变量能可靠地把 espeak-ng 指到随包带的数据目录。
def _find_espeak_data():
    cands = []
    env = os.environ.get("ESPEAK_DATA_PATH")
    if env:
        cands.append(env)
    cands.append(os.path.join(BASE, "bin", "piper", "espeak-ng-data"))
    try:
        spec = importlib.util.find_spec("piper_tts")
        if spec and spec.submodule_search_locations:
            cands.append(os.path.join(
                list(spec.submodule_search_locations)[0], "espeak-ng-data"))
    except Exception:
        pass
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "phontab")):
            return os.path.abspath(c)
    return None


ESPEAK_DATA_DIR = _find_espeak_data()
if ESPEAK_DATA_DIR:
    # 根治中文路径：Windows 上 espeak-ng 读不懂含中文的路径，会报
    # "Illegal byte sequence"（华燕失败、自检第 3/4 步挂掉的根因，和 v1
    # 文件夹改英文名才好用是同一个毛病）。路径含非 ASCII 字符时，把整份
    # espeak-ng-data 复制到系统临时目录下的纯英文目录再用；复制失败就
    # 回落到原路径，不让这个优化本身把配音弄坏。
    try:
        ESPEAK_DATA_DIR.encode("ascii")
    except UnicodeEncodeError:
        _ascii_dir = os.path.join(
            tempfile.gettempdir(), "promo-video-espeak-data")
        _src_phontab = os.path.join(ESPEAK_DATA_DIR, "phontab")
        _dst_phontab = os.path.join(_ascii_dir, "phontab")
        _need_copy = True
        try:
            if (os.path.isfile(_dst_phontab)
                    and os.path.getsize(_dst_phontab)
                    == os.path.getsize(_src_phontab)):
                _need_copy = False
        except OSError:
            _need_copy = True
        if _need_copy:
            try:
                shutil.rmtree(_ascii_dir, ignore_errors=True)
                shutil.copytree(ESPEAK_DATA_DIR, _ascii_dir)
            except Exception as e:
                print(f"espeak 数据复制到纯英文目录失败，仍用原路径：{e}",
                      flush=True)
                _ascii_dir = None
        if _ascii_dir and os.path.isfile(_dst_phontab):
            print(f"espeak 数据路径含中文，已复制到纯英文目录：{_ascii_dir}",
                  flush=True)
            ESPEAK_DATA_DIR = _ascii_dir
if ESPEAK_DATA_DIR:
    os.environ["ESPEAK_DATA_PATH"] = ESPEAK_DATA_DIR


def rel(path):
    """转成相对 BASE 的正斜杠路径，避免 ffmpeg 滤镜里的盘符冒号/反斜杠问题。"""
    return os.path.relpath(os.path.abspath(path), BASE).replace("\\", "/")


def run(cmd, cwd=None):
    print("+", " ".join(str(c) for c in cmd[:6]), "...", flush=True)
    r = subprocess.run(cmd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=cwd or BASE)
    if r.returncode != 0:
        print((r.stderr or "")[-3000:], flush=True)
        sys.exit(1)
    return r


# ---------- 行业模板 ----------
# colors: 标题条底色 / 价格条底色 / 字幕颜色（ffmpeg 颜色名或 0xRRGGBB）
INDUSTRIES = {
    "餐饮": {
        "tagline": "探店美食",
        "colors": {"title": "0xD9381E", "price": "0xFF8A3C", "sub": "&HFFFFFF"},
        "points": "菜品都是现点现做，端上桌还冒着热气，分量给得实在，"
                  "店里收拾得干干净净，服务员手脚也麻利。",
        "cta": "附近上班上学的，中午过来吃一顿正合适。想吃口热乎的，赶紧码住！",
        "short_cta": "想吃口热乎的，赶紧码住！",
        "extra": ["招牌菜都是当天备料，现点现做，味道一直很稳。",
                  "店里座位宽敞，带孩子来吃也方便，服务员随叫随到。",
                  "后厨干净透明，食材当天进当天用，吃着放心。"],
        "scene": "中午饭点人多的时候，提前打个电话订位，到了就能直接坐下吃。",
        "titles": ["{shop}，我替你们先探过了", "这家{shop}，吃过一次就惦记",
                   "{shop}探店实拍，不吹不黑"],
    },
    "理发": {
        "tagline": "探店理发",
        "colors": {"title": "0x1F3A5F", "price": "0x2E86AB", "sub": "&HFFFFFF"},
        "points": "店里收拾得干干净净，师傅下手稳当，不推销、不办卡，剪完还给修鬓角。",
        "cta": "附近上班上学的，午休过来一趟就搞定，不用排队等半天。"
               "想换个利落发型的，赶紧码住，别等头发长得没型了才想起来！",
        "short_cta": "想换个利落发型的，赶紧码住！",
        "extra": ["师傅剪之前会先问你想要什么效果，沟通好了再下剪刀。",
                  "店里工具都是一人一换，消毒到位，坐着也安心。",
                  "剪完还会教你平时自己打理，回家也能保持造型。"],
        "scene": "周末人多的时候，可以先约个时间，到了不用排队等。",
        "titles": ["{shop}，剪完直接换了个人", "这家{shop}，不推销不办卡",
                   "{shop}探店实拍，手艺在线"],
    },
    "服装": {
        "tagline": "探店服装",
        "colors": {"title": "0x7A1E5F", "price": "0xC93C8A", "sub": "&HFFFFFF"},
        "points": "款式都是店主亲自挑的，上身效果实拍不修图，面料摸着舒服，"
                  "尺码齐全，店里还能随便试穿。",
        "cta": "想给自己添件新衣服的，路过进来试试，上身好看再买，不买也没人催你！",
        "short_cta": "路过进来试试，上身好看再买！",
        "extra": ["新款上得勤，每次来都能看到不一样的款式。",
                  "店里灯光和镜子都调得很好，试穿效果一看就知道。",
                  "价格标得清清楚楚，不用开口问价，逛着不尴尬。"],
        "scene": "换季上新的时候来逛，最容易挑到合身又划算的款。",
        "titles": ["{shop}上新了，实拍上身图", "这家{shop}，试穿随便试",
                   "{shop}探店，款式都挺能打"],
    },
    "建材": {
        "tagline": "探店建材",
        "colors": {"title": "0x3D3D3D", "price": "0xE8A33D", "sub": "&HFFFFFF"},
        "points": "品类齐全，瓷砖地板卫浴都有现货，价格标得明明白白，"
                  "老板懂行，选材搭配都会给你实在建议。",
        "cta": "家里正装修的，过来一趟把材料一次看齐，省得满城跑。赶紧码住！",
        "short_cta": "过来一趟把材料一次看齐，赶紧码住！",
        "extra": ["大件也能送货上门，师傅还会帮忙核对尺寸。",
                  "店里样品齐全，颜色花纹都能当场对比着挑。",
                  "付款方式灵活，能先付定金，货到齐了再结尾款。"],
        "scene": "拿着户型图过来，老板能直接帮你算出大概要多少料。",
        "titles": ["{shop}，装修材料一次看齐", "这家{shop}，价格标得明明白白",
                   "{shop}探店实拍，装修的来看看"],
    },
    "汽修": {
        "tagline": "探店汽修",
        "colors": {"title": "0x144D2E", "price": "0x3FA34D", "sub": "&HFFFFFF"},
        "points": "师傅经验老道，小毛病当场就能看，维修保养都先报价再动手，"
                  "旧件换下来会给你看，不花冤枉钱。",
        "cta": "车该保养的、开着有异响的，开过来让师傅瞅一眼，心里踏实。赶紧码住！",
        "short_cta": "开过来让师傅瞅一眼，心里踏实！",
        "extra": ["保养换件都有记录，下次来直接能查到。",
                  "工位干净整洁，修车过程全程能看到，不用干等着。",
                  "换下来的旧件都会拿给你看，花了多少钱一目了然。"],
        "scene": "早上送过来，下班前就能取车，不耽误第二天用车。",
        "titles": ["{shop}，先报价再动手", "这家{shop}，修车不花冤枉钱",
                   "{shop}探店实拍，师傅手艺稳"],
    },
    "娱乐": {
        "tagline": "探店娱乐",
        "colors": {"title": "0x6D28D9", "price": "0xEC4899", "sub": "&HFFFFFF"},
        "points": "店里氛围特别好，灯光音响都到位，项目也多，朋友聚会、"
                  "公司团建来这儿都合适，玩一晚上都不重样。",
        "cta": "周末不知道去哪玩的，约上朋友来这儿，快乐直接拉满。"
               "赶紧码住，别等周末没位置了！",
        "short_cta": "约上朋友来这儿，快乐直接拉满！",
        "extra": ["包间宽敞干净，隔音也好，怎么嗨都不怕吵到别人。",
                  "店员服务热情，团建还能帮忙布置，省心又热闹。",
                  "吃的喝的都能点，边玩边吃，不用转场赶下一摊。"],
        "scene": "周末和节假日人多，提前订位，到了就能直接玩。",
        "titles": ["{shop}，快乐直接拉满", "这家{shop}，聚会团建都合适",
                   "{shop}探店实拍，氛围绝了"],
    },
}
DEFAULT_INDUSTRY = "餐饮"

VOICES = {
    "huayan": "女声·华燕",
    "xiao_ya": "女声·小雅",
    "chaowen": "男声·超文",
}

# 在线音色（Edge TTS，需联网；失败自动回退 Piper）
# 注意：晓辰（zh-CN-XiaochenNeural）在 Edge 免费端点上偶发失败
# （同机上晓晓/云扬正常时它也可能失败，属服务端波动/限流，非配置问题），
# 试听与生成都已加重试，失败时自动回退并在页面上明示，不再静默。
EDGE_VOICES = {
    "zh-CN-XiaoxiaoNeural": "女声·晓晓",
    "zh-CN-XiaoyiNeural": "女声·晓伊",
    "zh-CN-XiaochenNeural": "女声·晓辰",
    "zh-CN-YunyangNeural": "男声·云扬",
    "zh-CN-YunjianNeural": "男声·云健",
    "zh-CN-YunxiNeural": "男声·云希",
}
EDGE_VOICE_STYLES = {
    "zh-CN-XiaoxiaoNeural": "温柔亲切",
    "zh-CN-XiaoyiNeural": "活泼开朗",
    "zh-CN-XiaochenNeural": "甜美",
    "zh-CN-YunyangNeural": "沉稳专业",
    "zh-CN-YunjianNeural": "有力干脆",
    "zh-CN-YunxiNeural": "年轻阳光",
}

BGM_STYLES = {
    "auto": "AI 配乐",
    "none": "无 BGM",
    "light": "轻快",
    "calm": "舒缓",
    "lively": "动感",
    "warm": "温馨",
    "grand": "大气",
    "romantic": "浪漫",
}
# 曲库元数据（bgm/bgm.json）：每首曲子的情绪、适配行业。AI 配乐和
# 无 key 兜底都读它；文件缺失时按文件名前缀推断情绪。
BGM_META_FILE = os.path.join(BASE, "bgm", "bgm.json")


def load_bgm_meta():
    """读 bgm.json，返回 {"tracks": [...]}；读不到返回空表。
    bgm 文件夹里手动放的音频（不在 bgm.json 里的）也自动纳入曲库，
    情绪按文件名前缀推断（light_/calm_/lively_/warm_/grand_/
    romantic_），没有前缀的算自定义，AI 配乐时一并考虑。"""
    data = {"tracks": []}
    try:
        with open(BGM_META_FILE, encoding="utf-8") as f:
            loaded = json.load(f)
        if isinstance(loaded, dict) and isinstance(
                loaded.get("tracks"), list):
            data = loaded
    except Exception:
        pass
    known = {t.get("file") for t in data["tracks"]}
    bgm_dir = os.path.join(BASE, "bgm")
    if os.path.isdir(bgm_dir):
        for name in sorted(os.listdir(bgm_dir)):
            if name in known or not name.lower().endswith(
                    (".mp3", ".wav", ".m4a", ".ogg", ".flac")):
                continue
            prefix = name.split("_", 1)[0].lower()
            mood = prefix if prefix in BGM_STYLES else "custom"
            data["tracks"].append({
                "file": name,
                "name": os.path.splitext(name)[0],
                "mood": mood,
                "mood_label": BGM_STYLES.get(mood, "自定义"),
                "industries": [],
            })
    return data


def pick_bgm_auto(industry, need, script, dur, workdir):
    """AI 配乐：豆包根据行业、需求、文案调子，从曲库里挑一首最搭的。
    没配豆包 key 或豆包失败时，按行业→情绪映射表兜底，再随机挑一首。
    返回 (bgm_wav, 选中的曲子文件名)。"""
    meta = load_bgm_meta()
    tracks = [t for t in meta.get("tracks", [])
              if os.path.exists(os.path.join(BASE, "bgm", t.get("file", "")))]
    if not tracks:
        # 曲库元数据缺失：退回按情绪随机
        return pick_bgm("light", dur, workdir), None
    chosen = None
    key, endpoint = load_doubao()
    if key and endpoint:
        listing = "\n".join(
            f"- {t['file']}：{t.get('name', '')}，"
            f"情绪 {t.get('mood_label', t.get('mood', ''))}，"
            f"适合 {','.join(t.get('industries', []))}"
            for t in tracks)
        prompt = (
            "你是一个短视频配乐师，要给一条本地商家探店视频挑一首背景音乐。\n"
            f"行业：{industry or '未知'}。商家需求：{need or '无'}。\n"
            f"口播文案（节选）：{(script or '')[:200]}\n"
            "可选曲目如下（纯音乐，无人声）：\n" + listing +
            "\n只返回一个最搭的曲目文件名（比如 light_1.mp3），不要解释、"
            "不要加别的字。")
        try:
            ans = doubao_chat(key, endpoint, [
                {"role": "user", "content": prompt}], max_tokens=50)
            ans = (ans or "").strip().strip("`\"'，。")
            # 只认曲库里真实存在的文件名，防止模型编造
            hit = [t for t in tracks if t["file"] in ans]
            if hit:
                chosen = hit[0]
        except Exception as e:
            print(f"AI 配乐失败（{e}），改用行业映射兜底", flush=True)
    if chosen is None:
        # 规则兜底：行业→情绪，情绪内随机一首
        mood_map = {"餐饮": "warm", "理发": "lively", "服装": "romantic",
                    "建材": "grand", "汽修": "grand", "娱乐": "lively"}
        mood = mood_map.get((industry or "").split("/")[0], "light")
        pool = [t for t in tracks if t.get("mood") == mood] or tracks
        chosen = random.choice(pool)
    src = os.path.join(BASE, "bgm", chosen["file"])
    out = os.path.join(workdir, "bgm.wav")
    run([FFMPEG, "-y", "-stream_loop", "-1", "-i", rel(src),
         "-t", f"{dur:.2f}",
         "-af", f"afade=t=out:st={max(dur-1.5,0):.2f}:d=1.5,volume=0.5",
         "-ar", "44100", rel(out)])
    return out, chosen["file"]


# ---------- 阿里云 CosyVoice（在线配音，中文自然；失败自动回退） ----------
# 依据：阿里云百炼官方文档——CosyVoice HTTP API（非实时语音合成）、
# CosyVoice 音色列表、音色复刻指南（2026-12-07 核对）。
# 模型 cosyvoice-v3-flash（北京地域，flash 便宜；v3.5 系列无系统音色，
# 所以不用 v3.5-flash）。调用走官方 HTTP API + requests（Windows 包内
# 已带 requests 2.34.2，无需新依赖、无需 DashScope SDK）。
# 接口地址需要业务空间 ID：https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com
# key 和空间 ID 都在 config.json 里配（dashscope_api_key /
# dashscope_workspace_id），或设环境变量 DASHSCOPE_API_KEY /
# DASHSCOPE_WORKSPACE_ID；绝不进仓库。
COSY_MODEL = "cosyvoice-v3-flash"
# 系统音色（官方音色表核对过名字，三个都支持 SSML 和词级时间戳）：
# 活泼女 / 阳光男 / 沉稳男，适合探店口播。
COSY_VOICES = {
    "longanhuan_v3": "女声·龙安欢",
    "longanyang": "男声·龙安洋",
    "longsanshu_v3": "男声·龙三叔",
}
COSY_VOICE_STYLES = {
    "longanhuan_v3": "欢脱元气女",
    "longanyang": "阳光大男孩",
    "longsanshu_v3": "沉稳质感男",
}
VOICES_PATH = os.path.join(BASE, "web", "voices.json")

# 成片时长（秒）→ 口播文案目标字数：中文口播正常语速约 4.5 字/秒。
DURATIONS = (20, 30, 45, 60)
DURATION_WORDS = {20: 90, 30: 135, 45: 200, 60: 270}


def duration_words(duration):
    """目标时长对应的文案字数（4.5 字/秒，非法值回退 30 秒档）。"""
    try:
        d = int(duration)
    except Exception:
        d = 30
    if d not in DURATIONS:
        d = 30
    return DURATION_WORDS[d]


def load_dashscope():
    """阿里云百炼（DashScope）配置：(api_key, workspace_id)。
    config.json 的 dashscope_api_key / dashscope_workspace_id，
    或环境变量 DASHSCOPE_API_KEY / DASHSCOPE_WORKSPACE_ID。
    没配返回 ("", "")，调用方回退，不报错。"""
    cfg = {}
    p = os.path.join(BASE, "config.json")
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
    key = (os.environ.get("DASHSCOPE_API_KEY")
           or cfg.get("dashscope_api_key") or "").strip()
    ws = (os.environ.get("DASHSCOPE_WORKSPACE_ID")
          or cfg.get("dashscope_workspace_id") or "").strip()
    return key, ws


def load_dashscope():
    """阿里云百炼（DashScope）配置：(api_key, workspace_id)。
    config.json 的 dashscope_api_key / dashscope_workspace_id，
    或环境变量 DASHSCOPE_API_KEY / DASHSCOPE_WORKSPACE_ID。
    没配返回 ("", "")，调用方回退，不报错。"""
    cfg = {}
    p = os.path.join(BASE, "config.json")
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
    key = (os.environ.get("DASHSCOPE_API_KEY")
           or cfg.get("dashscope_api_key") or "").strip()
    ws = (os.environ.get("DASHSCOPE_WORKSPACE_ID")
          or cfg.get("dashscope_workspace_id") or "").strip()
    return key, ws


# ---------- 豆包（火山方舟，一键生同款的拆解用） ----------
# 依据：火山方舟官方文档（2026-12-08 核对）——模型 doubao-seed-2-1-pro
# 在推荐模型中同时列于文本生成和视觉理解两类，上下文 1024K，一次塞
# 10–12 张关键帧 + 转写文本 + 元数据更保险；1.6 系列逐步下线不用。
# 调用走方舟 OpenAI 兼容接口，model 字段填推理接入点 ID（ep- 开头）。
# 配置在 config.json 里配（doubao_api_key / doubao_endpoint_id），或设
# 环境变量 DOUBAO_API_KEY / DOUBAO_ENDPOINT_ID；绝不进仓库。
# 注意：拆解没有可回退的模型——没配 key/接入点时入口明确提示，不静默。
DOUBAO_BASE = "https://ark.cn-beijing.volces.com/api/v3"
DOUBAO_TIMEOUT = 180


def load_doubao():
    """豆包（火山方舟）配置：(api_key, endpoint_id)。
    没配返回 ("", "")。"""
    cfg = {}
    p = os.path.join(BASE, "config.json")
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
    key = (os.environ.get("DOUBAO_API_KEY")
           or cfg.get("doubao_api_key") or "").strip()
    ep = (os.environ.get("DOUBAO_ENDPOINT_ID")
          or cfg.get("doubao_endpoint_id") or "").strip()
    return key, ep


def doubao_chat(key, endpoint, messages, max_tokens=4000):
    """调豆包 Chat Completions（OpenAI 兼容），返回 message.content 文本。
    messages 里可含 image_url（base64 data URL）做视觉理解。
    thinking 强制关闭：Seed 2.1 Pro 默认开深度思考，简单问题也要先想
    几十秒（实测约 1500 思考 token、40 秒），写文案/拆解/打标签都不需要；
    关掉后约 2 秒回，思考 token 也不再按输出价计费。
    网络异常（超时/断连）重试一次，仍失败再报错；个别旧版接入点若报
    thinking 不支持，去掉该字段再试一次。"""
    import requests
    import time
    body = {"model": endpoint, "messages": messages,
            "temperature": 0.3, "max_tokens": max_tokens,
            "thinking": {"type": "disabled"}}

    def _post(payload):
        for attempt in (1, 2):
            try:
                return requests.post(
                    DOUBAO_BASE + "/chat/completions",
                    headers={"Content-Type": "application/json",
                             "Authorization": f"Bearer {key}"},
                    json=payload, timeout=DOUBAO_TIMEOUT)
            except Exception as e:
                if attempt == 1:
                    print("豆包调用超时/网络异常，5 秒后重试一次…", flush=True)
                    time.sleep(5)
                    continue
                raise RuntimeError(f"豆包调用失败（网络）：{e}")

    r = _post(body)
    if r.status_code == 400 and "thinking" in r.text.lower():
        body.pop("thinking", None)
        r = _post(body)
    if r.status_code != 200:
        raise RuntimeError(f"豆包调用失败（{r.status_code}）："
                           + r.text[:300])
    try:
        data = r.json()
        return data["choices"][0]["message"]["content"]
    except Exception as e:
        raise RuntimeError(f"豆包返回解析失败：{e}")


def _doubao_json(text):
    """从豆包返回里抠 JSON（允许外面包一层 ```json 围栏或解释文字）。"""
    if not text:
        raise RuntimeError("豆包返回为空")
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)\s*```", t, re.S)
    if m:
        t = m.group(1).strip()
    else:
        i, j = t.find("{"), t.rfind("}")
        if i >= 0 and j > i:
            t = t[i:j + 1]
    return json.loads(t)


# ---------- 动作复刻（Viggle Video Remix） ----------
# 依据：Viggle 官方 API 文档（2026-12-09 核对）——一张人物照片 + 一段
# 动作视频，生成那个人做同样动作的 MP4。接口 POST /v1/renders
#（multipart，image + motion_video），GET /v1/videos/{render_id} 轮询
# 状态（queued/processing/ready/failed/cancelled），成品 GET
# /v1/renders/{render_id}/download（302 跳转），Viggle 只保留 24 小时，
# 拿到就存本地。计费：每角色每成品秒 $0.01（10 秒约 $0.10），余额不足
# 报 402，失败/取消全额退款。配置在 config.json 里配（viggle_api_key），
# 或设环境变量 VIGGLE_API_KEY；绝不进仓库。注意：这是云端生成，本地
# 电脑跑不了；人物照片用全身照效果最好，脸和身体都要拍进去。
VIGGLE_BASE = "https://apis.viggle.ai"
VIGGLE_TIMEOUT = 60


def load_viggle():
    """Viggle 配置：api_key。没配返回 ""。"""
    cfg = {}
    p = os.path.join(BASE, "config.json")
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
    return (os.environ.get("VIGGLE_API_KEY")
            or cfg.get("viggle_api_key") or "").strip()


def viggle_remix_submit(photo_path, motion_path,
                        background_mode="original"):
    """提交一次动作复刻：人物照片 + 动作视频 → render_id（render_ 开头）。
    background_mode：original=保留动作视频的背景（默认）；transparent=
    出透明底（再拿 alpha 视频自己合成背景）。余额不足时 Viggle 报
    402，这里转成中文提示。"""
    import requests
    key = load_viggle()
    if not key:
        raise RuntimeError(
            "还没配 Viggle：去 viggle.ai 注册、创建 API Key，填进 "
            "config.json（viggle_api_key），重启服务就能用")
    headers = {"Authorization": f"Bearer {key}",
               "Idempotency-Key": uuid.uuid4().hex}
    data = {}
    if background_mode and background_mode != "original":
        data["background_mode"] = background_mode
    try:
        with open(photo_path, "rb") as pf, \
                open(motion_path, "rb") as mf:
            files = {"image": (os.path.basename(photo_path), pf,
                               "image/jpeg"),
                     "motion_video": (os.path.basename(motion_path), mf,
                                      "video/mp4")}
            r = requests.post(VIGGLE_BASE + "/v1/renders",
                              headers=headers, files=files, data=data,
                              timeout=VIGGLE_TIMEOUT)
    except Exception as e:
        raise RuntimeError(f"Viggle 提交失败（网络）：{e}")
    if r.status_code == 402:
        raise RuntimeError("Viggle 余额不足：去 viggle.ai 充值后再试，"
                           "失败的这次不扣费")
    if r.status_code == 401:
        raise RuntimeError("Viggle key 不对：检查 config.json 里的 "
                           "viggle_api_key 是否填错")
    if r.status_code != 200:
        raise RuntimeError(f"Viggle 提交失败（{r.status_code}）："
                           + r.text[:200])
    try:
        data = r.json()
    except Exception:
        raise RuntimeError("Viggle 提交返回解析失败")
    rid = data.get("id") or data.get("render_id") or ""
    if not rid:
        raise RuntimeError("Viggle 提交失败：没拿到 render_id")
    return rid


def viggle_status(render_id):
    """查一次渲染状态：返回 (status, progress, stage, video_url,
    alpha_url, error)。status: queued/processing/ready/failed/
    cancelled。alpha_url 只在 transparent 模式就绪时有。"""
    import requests
    key = load_viggle()
    if not key:
        raise RuntimeError("还没配 Viggle key")
    try:
        r = requests.get(VIGGLE_BASE + f"/v1/videos/{render_id}",
                         headers={"Authorization": f"Bearer {key}"},
                         timeout=VIGGLE_TIMEOUT)
    except Exception as e:
        raise RuntimeError(f"Viggle 查询失败（网络）：{e}")
    if r.status_code != 200:
        raise RuntimeError(f"Viggle 查询失败（{r.status_code}）："
                           + r.text[:200])
    d = r.json()
    return (d.get("status") or "", int(d.get("progress") or 0),
            d.get("stage") or "", d.get("video_url") or "",
            d.get("alpha_url") or "", d.get("error") or "")


def viggle_download(render_id, out_path):
    """下载成品 MP4（走 302 跳转）。拿到就存本地，Viggle 只保留 24 小时。"""
    import requests
    key = load_viggle()
    if not key:
        raise RuntimeError("还没配 Viggle key")
    try:
        r = requests.get(VIGGLE_BASE + f"/v1/renders/{render_id}/download",
                         headers={"Authorization": f"Bearer {key}"},
                         timeout=300, stream=True)
    except Exception as e:
        raise RuntimeError(f"Viggle 下载失败（网络）：{e}")
    if r.status_code != 200:
        raise RuntimeError(f"Viggle 下载失败（{r.status_code}）")
    with open(out_path, "wb") as f:
        for chunk in r.iter_content(chunk_size=1 << 20):
            if chunk:
                f.write(chunk)
    return out_path


def viggle_download_url(url, out_path):
    """直接从 Viggle 给的 CDN 链接（video_url / alpha_url）下载文件。
    先不带鉴权试一次，不行再带 key 重试。"""
    import requests
    key = load_viggle()
    last_err = ""
    for headers in ({}, {"Authorization": f"Bearer {key}"}):
        try:
            r = requests.get(url, headers=headers, timeout=300,
                             stream=True)
        except Exception as e:
            last_err = str(e)
            continue
        if r.status_code == 200:
            with open(out_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=1 << 20):
                    if chunk:
                        f.write(chunk)
            return out_path
        last_err = f"HTTP {r.status_code}"
    raise RuntimeError(f"Viggle 文件下载失败：{last_err}")


# ---------- AI 口播（HeyGen 照片数字人，Avatar IV） ----------
# 依据：HeyGen 官方文档 + 帮助中心价目（2026-12-12 核对）——
# POST /v3/avatars 用一张正脸照片建数字人（$1.32/次，建好可复用，
# 照片版没有授权流程，但只能用本人或同意了的照片）；POST /v3/videos
# 生成口播视频，照片版 $2.31/分钟 ≈ ¥0.28/秒，按实际秒数计费，
# 720p/1080p 同价；音频可自备（先 POST /v3/assets 上传，再传
# audio_asset_id），所以能用咱们自己的配音和克隆音色；
# expressiveness 控制动作幅度（默认 low，要活泼传 high），
# motion_prompt 可用自然语言指挥手势。API 是预付钱包按量付费，
# 最低充值 $5、无订阅，余额 12 个月过期；没免费额度。
# 配置在 config.json 里配（heygen_api_key），或设环境变量
# HEYGEN_API_KEY；绝不进仓库。key 在 platform.heygen.com/api-keys 建。
HEYGEN_BASE = "https://api.heygen.com"
HEYGEN_TIMEOUT = 60
# 成本估算（页面提示用）：建数字人 $1.32，生成 $2.31/分钟，汇率按 7.2
HEYGEN_AVATAR_YUAN = 9.5
HEYGEN_PER_SECOND_YUAN = 0.28


def load_heygen():
    """HeyGen 配置：api_key。没配返回 ""。"""
    cfg = {}
    p = os.path.join(BASE, "config.json")
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
    return (os.environ.get("HEYGEN_API_KEY")
            or cfg.get("heygen_api_key") or "").strip()


def _heygen_key():
    key = load_heygen()
    if not key:
        raise RuntimeError(
            "还没配 HeyGen：去 heygen.com 注册、给 API 钱包充值（最低 "
            "$5），在 platform.heygen.com/api-keys 建 API Key，填进 "
            "config.json（heygen_api_key），重启服务就能用")
    return key


def _heygen_data(resp_json):
    """v3 响应一般包一层 data；没包就原样返回。"""
    if isinstance(resp_json, dict) and isinstance(
            resp_json.get("data"), dict):
        return resp_json["data"]
    return resp_json if isinstance(resp_json, dict) else {}


def _heygen_check(r, what):
    """非 2xx 转中文报错，带上原文方便定位。"""
    if r.status_code in (200, 201):
        return
    if r.status_code == 401:
        raise RuntimeError("HeyGen key 不对：检查 config.json 里的 "
                           "heygen_api_key 是否填错")
    if r.status_code in (402, 403):
        raise RuntimeError(f"HeyGen {what}被拒（{r.status_code}，多半是"
                           "钱包余额不足）：去 HeyGen 平台充值后再试。"
                           f"原文：{r.text[:200]}")
    if r.status_code == 429:
        raise RuntimeError("HeyGen 请求太频繁被限流（429），等一会儿再试")
    raise RuntimeError(f"HeyGen {what}失败（{r.status_code}）："
                       + r.text[:300])


def heygen_upload_asset(path):
    """上传文件（照片/音频）到 HeyGen，返回 asset_id。"""
    import requests
    key = _heygen_key()
    ext = os.path.splitext(path)[1].lower()
    mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".png": "image/png", ".webp": "image/webp",
            ".wav": "audio/wav", ".mp3": "audio/mpeg",
            ".m4a": "audio/mp4"}.get(ext, "application/octet-stream")
    try:
        with open(path, "rb") as fh:
            r = requests.post(
                HEYGEN_BASE + "/v3/assets",
                headers={"x-api-key": key},
                files={"file": (os.path.basename(path), fh, mime)},
                timeout=300)
    except Exception as e:
        raise RuntimeError(f"HeyGen 上传文件失败（网络）：{e}")
    _heygen_check(r, "上传文件")
    d = _heygen_data(r.json())
    asset_id = d.get("id") or d.get("asset_id") or ""
    if not asset_id:
        raise RuntimeError("HeyGen 上传文件失败：没拿到 asset_id，原文："
                           + r.text[:200])
    return asset_id


def heygen_create_photo_avatar(asset_id, name):
    """用已上传的照片建数字人，返回 (avatar_id, group_id)。
    建一次 $1.32，avatar_id 存下来以后复用，不重复收费。
    只能用本人或同意了的照片。"""
    import requests
    key = _heygen_key()
    body = {"type": "photo", "name": name or "数字人",
            "file": {"type": "asset_id", "asset_id": asset_id}}
    try:
        r = requests.post(HEYGEN_BASE + "/v3/avatars",
                          headers={"x-api-key": key,
                                   "Content-Type": "application/json"},
                          json=body, timeout=HEYGEN_TIMEOUT)
    except Exception as e:
        raise RuntimeError(f"HeyGen 建数字人失败（网络）：{e}")
    _heygen_check(r, "建数字人")
    d = _heygen_data(r.json())
    item = d.get("avatar_item") or {}
    group = d.get("avatar_group") or {}
    avatar_id = item.get("id") or d.get("avatar_id") or d.get("id") or ""
    if not avatar_id:
        raise RuntimeError("HeyGen 建数字人失败：没拿到 avatar_id，原文："
                           + r.text[:300])
    return avatar_id, group.get("id") or ""


def heygen_avatar_status(look_id):
    """查数字人建好没有：返回 (status, preview_url, error)。
    status: processing/completed/failed。"""
    import requests
    key = _heygen_key()
    try:
        r = requests.get(HEYGEN_BASE + f"/v3/avatars/looks/{look_id}",
                         headers={"x-api-key": key},
                         timeout=HEYGEN_TIMEOUT)
    except Exception as e:
        raise RuntimeError(f"HeyGen 查数字人状态失败（网络）：{e}")
    _heygen_check(r, "查数字人状态")
    d = _heygen_data(r.json())
    err = d.get("error") or {}
    err_text = err.get("message") if isinstance(err, dict) else str(err)
    return (d.get("status") or "", d.get("preview_image_url") or "",
            err_text or "")


def heygen_create_video(avatar_id, audio_asset_id,
                        expressiveness="medium"):
    """提交口播视频：数字人 + 自备音频 → video_id。
    9:16 竖版、720p（1080p 同价，需要再改）。
    expressiveness 控制动作幅度：high 活泼（头手都动得多，首测
    dragon 反馈头晃、嘴张得大）、medium 自然、low 稳重；
    motion_prompt 跟着档位走，低档明确要求头别晃、嘴别张太开。"""
    import requests
    key = _heygen_key()
    if expressiveness not in ("high", "medium", "low"):
        expressiveness = "medium"
    prompts = {
        "high": "Speak naturally and warmly like a shop owner talking "
                "to customers, with lively hand gestures, natural "
                "head movement and friendly facial expressions.",
        "medium": "Speak naturally and warmly like a shop owner "
                  "talking to customers. Keep head movement small "
                  "and steady, use gentle hand gestures, and keep "
                  "mouth movements natural and not exaggerated.",
        "low": "Speak calmly and steadily like a shop owner talking "
               "to customers. Keep the head almost still with only "
               "slight nods, minimal hand gestures, and small, "
               "natural mouth movements.",
    }
    body = {"type": "avatar", "avatar_id": avatar_id,
            "audio_asset_id": audio_asset_id,
            "aspect_ratio": "9:16", "resolution": "720p",
            "expressiveness": expressiveness,
            "motion_prompt": prompts[expressiveness]}
    try:
        r = requests.post(HEYGEN_BASE + "/v3/videos",
                          headers={"x-api-key": key,
                                   "Content-Type": "application/json"},
                          json=body, timeout=HEYGEN_TIMEOUT)
    except Exception as e:
        raise RuntimeError(f"HeyGen 提交口播失败（网络）：{e}")
    _heygen_check(r, "提交口播")
    d = _heygen_data(r.json())
    video_id = d.get("video_id") or d.get("id") or ""
    if not video_id:
        raise RuntimeError("HeyGen 提交口播失败：没拿到 video_id，原文："
                           + r.text[:300])
    return video_id


def heygen_video_status(video_id):
    """查口播视频状态：返回 (status, video_url, error)。
    status: waiting/pending/processing/completed/failed。"""
    import requests
    key = _heygen_key()
    try:
        r = requests.get(HEYGEN_BASE + f"/v3/videos/{video_id}",
                         headers={"x-api-key": key},
                         timeout=HEYGEN_TIMEOUT)
    except Exception as e:
        raise RuntimeError(f"HeyGen 查视频状态失败（网络）：{e}")
    _heygen_check(r, "查视频状态")
    d = _heygen_data(r.json())
    err = d.get("error") or d.get("failure_reason") or ""
    if isinstance(err, dict):
        err = err.get("message") or str(err)
    return (d.get("status") or "", d.get("video_url") or "", err or "")


def heygen_download(url, out_path):
    """下载成品 MP4。链接是临时签名链接，拿到就存本地。"""
    import requests
    try:
        r = requests.get(url, timeout=300, stream=True)
    except Exception as e:
        raise RuntimeError(f"HeyGen 下载视频失败（网络）：{e}")
    if r.status_code != 200:
        raise RuntimeError(f"HeyGen 下载视频失败（{r.status_code}）")
    with open(out_path, "wb") as f:
        for chunk in r.iter_content(chunk_size=1 << 20):
            if chunk:
                f.write(chunk)
    return out_path


# ---------- AI 换装（豆包 Seedream 4.0，走火山方舟图片接口） ----------
# 依据：火山方舟官方图片生成 API（2026-12-09 核对）——POST
# /api/v3/images/generations，model 直接填模型名
# doubao-seedream-4-0-20260415（不用建推理接入点），image 字段传参考图
# （URL 或 base64 data URL，最多 14 张），一次调用同步返回。文生图、
# 参考图生图、多图融合（模特图 + 衣服图 → 换装图）都走这一个接口。
# 注意版本：旧的 doubao-seedream-4-0-250828 在方舟模型列表里已标
# “即将下线”，控制台里 4.0 系列的主线是 20260415——2026-12-09
# 用户明明开了 4.0 却还报“没开通”，就是代码调的 250828 和他开通
# 的版本对不上。认证用方舟 API Key，和豆包对话同一个 key（config.json 里
# doubao_api_key）。response_format 用 b64_json 直接拿图，不依赖 24
# 小时有效的外链；watermark=false 不加“AI 生成”水印。海外版标价约
# $0.03/张，国内以方舟控制台为准。失败不收费（按方舟计费规则）。
SEEDREAM_MODEL = "doubao-seedream-4-0-20260415"
SEEDREAM_TIMEOUT = 180


def load_seedream():
    """Seedream 配置：复用方舟 API Key（和豆包对话同一个 key）。
    没配返回 ""。"""
    key, _ep = load_doubao()
    return key


def _img_data_url(path):
    """本地图片 → base64 data URL（格式名小写，方舟要求）。"""
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    if ext == "jpg":
        ext = "jpeg"
    if ext not in ("jpeg", "png", "webp", "bmp", "gif"):
        ext = "jpeg"
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    return f"data:image/{ext};base64,{b64}"


def seedream_generate(prompt, image_paths=None):
    """调 Seedream 4.0 生成一张图，返回图片 bytes。
    image_paths 为空 = 纯文生图；传图 = 参考图生图/多图融合。
    换装时传 [模特图, 衣服图]，prompt 里写明图 1 是模特、图 2 是衣服。"""
    import requests
    key = load_seedream()
    if not key:
        raise RuntimeError("还没配方舟 key：去火山引擎方舟控制台开通 "
                           "Seedream 4.0 模型，把 API Key 填进电脑上 "
                           "promo-video 文件夹里的 config.json"
                           "（doubao_api_key），重启服务就能用")
    body = {"model": SEEDREAM_MODEL, "prompt": prompt,
            "size": "2K", "response_format": "b64_json",
            "watermark": False}
    if image_paths:
        body["image"] = [_img_data_url(p) for p in image_paths]
    try:
        r = requests.post(DOUBAO_BASE + "/images/generations",
                          headers={"Content-Type": "application/json",
                                   "Authorization": f"Bearer {key}"},
                          json=body, timeout=SEEDREAM_TIMEOUT)
    except Exception as e:
        raise RuntimeError(f"Seedream 调用失败（网络）：{e}")
    if r.status_code == 401:
        raise RuntimeError("方舟 key 不对（401）：检查 config.json 里的 "
                           "doubao_api_key 是否复制完整。方舟原话："
                           + r.text[:200])
    if r.status_code in (403, 404):
        raise RuntimeError("Seedream 模型还没开通或版本对不上"
                           f"（{r.status_code}）：去火山方舟控制台的"
                           "开通管理里确认开的是 Doubao-Seedream-4.0 "
                           "20260415 这个版本（旧的 250828 正在下线），"
                           "再试一次。方舟原话：" + r.text[:200])
    if r.status_code == 429:
        raise RuntimeError("Seedream 免费额度用完了（429）：去火山方舟"
                           "控制台开通管理里开通/充值后再试。方舟原话："
                           + r.text[:200])
    if r.status_code != 200:
        raise RuntimeError(f"Seedream 调用失败（{r.status_code}）："
                           + r.text[:300])
    try:
        data = r.json()
        b64 = data["data"][0]["b64_json"]
        return base64.b64decode(b64)
    except Exception as e:
        raise RuntimeError(f"Seedream 返回解析失败：{e}")


# ---------- 火山方舟 Seedance 图生视频 ----------
# 依据：方舟官方文档《创建视频生成任务》
# （POST /api/v3/contents/generations/tasks，异步任务 + 轮询查询，
# 2026-12-09 核对）。2026-12-09 晚实测：1.0 系列已在方舟下线
# （1.0-pro / 1.0-pro-fast 2026-11-24 下线，控制台还显示也不好使，
# 调 1.0-pro-fast-251015 直接 404），官方指定的替代品是 2.0 Mini。
# 2.0 Mini：只支持 480p/720p（没有 1080p），时长 4–15 秒（5/10 秒都行），
# 720p 5 秒约 ¥2.5、480p 5 秒约 ¥1，10 秒翻倍；2.x 默认带音频，这里
# 关掉（generate_audio=false），音乐以后本地加。模型名如方舟控制台
# 显示的不一样，在 config.json 里填 seedance_model 改，不用改代码。
SEEDANCE_MODEL_DEFAULT = "doubao-seedance-2-0-mini-260615"
SEEDANCE_TIMEOUT = 60


def seedance_resolutions(model=""):
    """这个模型支持的清晰度：2.0-mini / 2.0-fast / 2.5-flash 只有
    480p/720p，其他（2.0、2.5、1.x）还有 1080p。"""
    m = model or load_seedance()[1]
    if any(x in m for x in ("2-0-mini", "2-0-fast", "2-5-flash")):
        return ["720p", "480p"]
    return ["1080p", "720p", "480p"]


def load_seedance():
    """Seedance 配置：(api_key, model)。复用方舟 key（和豆包对话同一个）。
    没配 key 返回 (\"\", 默认模型名)。"""
    key, _ep = load_doubao()
    cfg = {}
    p = os.path.join(BASE, "config.json")
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
    model = (os.environ.get("SEEDANCE_MODEL")
             or cfg.get("seedance_model") or "").strip()
    return key, model or SEEDANCE_MODEL_DEFAULT


VIDEOGEN_MOTIONS = {
    "push": ("缓慢推近", "镜头缓慢向前推近，商品始终保持完整清晰，"
             "背景轻微虚化，画面稳定不抖动"),
    "orbit": ("环绕展示", "摄像机以商品为中心沿弧线缓慢移动，从正面转到侧面，"
              "展示商品不同角度；商品本身外观、颜色、材质不变，只是换角度看它，"
              "不要推近、不要变焦，商品在画面里的大小基本不变，画面稳定流畅"),
    "closeup": ("细节特写", "镜头缓慢推近到商品细节处，展现质感和做工，"
                "画面稳定清晰"),
    "ambient": ("氛围动态", "商品保持不动，周围环境自然生动：食物冒出热气、"
                "衣物轻微飘动、光影缓缓变化，画面真实自然"),
}


def _seedance_err(resp):
    return resp.text[:300]


def seedance_submit(image_path, prompt, duration=5, resolution="720p"):
    """提交图生视频任务，返回 task_id。
    首帧图生视频：content 里 text + image_url（role=first_frame），
    比例固定 9:16（抖音竖版），水印关掉。"""
    import requests
    key, model = load_seedance()
    if not key:
        raise RuntimeError("还没配方舟 key：去火山引擎方舟控制台开通 "
                           "Seedance 模型，把 API Key 填进电脑上 "
                           "promo-video 文件夹里的 config.json"
                           "（doubao_api_key），重启服务就能用")
    body = {"model": model,
            "content": [{"type": "text", "text": prompt},
                        {"type": "image_url",
                         "image_url": {"url": _img_data_url(image_path)},
                         "role": "first_frame"}],
            "resolution": resolution, "ratio": "9:16",
            "duration": duration, "watermark": False}
    if "-2-0-" in model or "-2-5-" in model:
        # 2.x 默认带音频；商品片音乐以后本地加，这里先关掉
        body["generate_audio"] = False
    try:
        r = requests.post(DOUBAO_BASE + "/contents/generations/tasks",
                          headers={"Content-Type": "application/json",
                                   "Authorization": f"Bearer {key}"},
                          json=body, timeout=SEEDANCE_TIMEOUT)
    except Exception as e:
        raise RuntimeError(f"Seedance 提交失败（网络）：{e}")
    if r.status_code == 401:
        raise RuntimeError("方舟 key 不对（401）：检查 config.json 里的 "
                           "doubao_api_key 是否复制完整。方舟原话："
                           + _seedance_err(r))
    if r.status_code in (403, 404):
        raise RuntimeError("Seedance 模型还没开通或模型名对不上"
                           f"（{r.status_code}）：去火山方舟控制台的"
                           "开通管理里确认开的是 Doubao-Seedance-2.0-mini；"
                           "注意 1.0 系列（pro / pro-fast）已经在方舟下线，"
                           "控制台还显示也调不通，别开它。如果控制台显示的"
                           "模型名不一样，把它填进 config.json 的 "
                           "seedance_model 再试。方舟原话："
                           + _seedance_err(r))
    if r.status_code == 429:
        raise RuntimeError("Seedance 额度用完了（429）：去火山方舟控制台"
                           "充值或买资源包后再试。方舟原话："
                           + _seedance_err(r))
    if r.status_code != 200:
        raise RuntimeError(f"Seedance 提交失败（{r.status_code}）："
                           + _seedance_err(r))
    try:
        return r.json()["id"]
    except Exception as e:
        raise RuntimeError(f"Seedance 提交返回解析失败：{e}")


def seedance_status(task_id):
    """查询任务：返回 (status, video_url, error)。
    status: queued/running/succeeded/failed/cancelled/expired；
    成功时 video_url 24 小时有效。"""
    import requests
    key, _model = load_seedance()
    if not key:
        raise RuntimeError("还没配方舟 key")
    try:
        r = requests.get(
            DOUBAO_BASE + f"/contents/generations/tasks/{task_id}",
            headers={"Authorization": f"Bearer {key}"},
            timeout=SEEDANCE_TIMEOUT)
    except Exception as e:
        raise RuntimeError(f"Seedance 查询失败（网络）：{e}")
    if r.status_code != 200:
        raise RuntimeError(f"Seedance 查询失败（{r.status_code}）："
                           + _seedance_err(r))
    try:
        data = r.json()
    except Exception as e:
        raise RuntimeError(f"Seedance 查询返回解析失败：{e}")
    status = str(data.get("status") or "")
    content = data.get("content") or {}
    video_url = content.get("video_url") or ""
    err = data.get("error") or {}
    err_msg = ""
    if isinstance(err, dict):
        err_msg = str(err.get("message") or err.get("code") or "")
    elif err:
        err_msg = str(err)
    return status, video_url, err_msg


def seedance_download(video_url, out_path):
    """video_url 24 小时有效，下载保存到本地。"""
    import requests
    try:
        r = requests.get(video_url, timeout=300, stream=True)
    except Exception as e:
        raise RuntimeError(f"Seedance 视频下载失败（网络）：{e}")
    if r.status_code != 200:
        raise RuntimeError("Seedance 视频下载失败"
                           f"（{r.status_code}），链接可能过期了，重做一次")
    with open(out_path, "wb") as f:
        for chunk in r.iter_content(chunk_size=1 << 20):
            if chunk:
                f.write(chunk)
    return out_path


def videogen_prompt(motion, duration):
    """图生视频提示词：运镜 + 商品保真 + 禁文字水印。
    环绕时商品要换角度看，所以保真只说外观颜色材质不变，
    不说形状保持原样——不然模型不敢转，只能推近。"""
    label, desc = VIDEOGEN_MOTIONS.get(motion,
                                       VIDEOGEN_MOTIONS["push"])
    if motion == "orbit":
        keep = ("商品本身的外观、颜色、材质保持不变，"
                "只是镜头换角度展示它，")
    else:
        keep = "商品外观、颜色、形状保持原样，不要改动商品本身，"
    return (f"根据这张商品照片生成一段{duration}秒竖版短视频：{desc}。"
            f"要求：{keep}"
            "不要出现任何文字、字母、价格和水印，画面真实自然，"
            "适合抖音发布。")


# ---------- 阿里百炼 Wan 图生视频 ----------
# 依据：阿里云 Model Studio 官方文档《Wan 图像生成视频（首帧）》
# （2026-12-09 核对）。异步任务：POST video-synthesis 创建任务 →
# GET /api/v1/tasks/{id} 轮询。首帧图支持 base64 data URL，不用公网地址。
# 默认模型 wan2.2-i2v-flash（720p、固定 5 秒）；config.json 的 wan_model
# 可改。开通百炼送 50 秒视频免费额度，先试不花钱；之后按量付费，
# 失败不计费。Wan 的输出比例跟随原图，所以先把图补成 9:16 竖版
# （模糊背景填充，商品本身不动）。
WAN_MODEL_DEFAULT = "wan2.2-i2v-flash"
WAN_TIMEOUT = 60


def load_wan():
    """Wan 配置：(api_key, workspace_id, model)。
    复用百炼 key（和 CosyVoice 同一组）；没配 key 返回 (\"\", \"\", 默认模型)。"""
    key, ws = load_dashscope()
    cfg = {}
    p = os.path.join(BASE, "config.json")
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
    model = (os.environ.get("WAN_MODEL")
             or cfg.get("wan_model") or "").strip()
    return key, ws, model or WAN_MODEL_DEFAULT


def wan_capabilities(model=""):
    """这个 Wan 模型支持的（清晰度列表，时长列表）。
    wan2.2-i2v-plus 只有 480P/1080P 且固定 5 秒；flash 与 2.5-preview
    有 720P，2.5-preview 还能 10 秒；没见过的模型名按 720P/5 秒算。"""
    m = model or load_wan()[2]
    if "i2v-plus" in m:
        return ["1080P", "480P"], [5]
    if "i2v-preview" in m:
        return ["720P", "480P", "1080P"], [5, 10]
    return ["720P", "480P", "1080P"], [5]


def _wan_base(ws):
    if ws:
        return f"https://{ws}.cn-beijing.maas.aliyuncs.com"
    return "https://dashscope.aliyuncs.com"


def _pad_vertical_9_16(image_path):
    """把图补成 9:16 竖版（720×1280）：已经是 9:16 的原样返回；
    否则用模糊背景填充，商品本身完整不动。失败时返回原图。"""
    try:
        import subprocess
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height",
             "-of", "csv=p=0", image_path],
            capture_output=True, text=True, timeout=30)
        w, h = (int(x) for x in probe.stdout.strip().split(","))
        if abs(w / h - 9 / 16) < 0.02:
            return image_path
        out_path = image_path + ".pad.jpg"
        fc = ("[0:v]scale=720:1280:force_original_aspect_ratio=increase,"
              "crop=720:1280,gblur=sigma=40[bg];"
              "[0:v]scale=720:1280:force_original_aspect_ratio=decrease[fg];"
              "[bg][fg]overlay=(W-w)/2:(H-h)/2")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", image_path,
                        "-filter_complex", fc, "-frames:v", "1",
                        out_path],
                       check=True, timeout=120)
        return out_path
    except Exception:
        return image_path


def _wan_err(resp):
    try:
        data = resp.json()
        return str(data.get("message") or data.get("code") or resp.text)[:300]
    except Exception:
        return resp.text[:300]


def wan_submit(image_path, prompt, duration=5, resolution="720P"):
    """提交 Wan 图生视频任务，返回 task_id。"""
    import requests
    key, ws, model = load_wan()
    if not key:
        raise RuntimeError("还没配百炼 key：去阿里云百炼控制台取 API Key，"
                           "填进电脑上 promo-video 文件夹里的 config.json"
                           "（dashscope_api_key，和 CosyVoice 同一组），"
                           "重启服务就能用")
    image_path = _pad_vertical_9_16(image_path)
    body = {"model": model,
            "input": {"prompt": prompt,
                      "img_url": _img_data_url(image_path)},
            "parameters": {"resolution": resolution,
                           "duration": duration,
                           "prompt_extend": False}}
    try:
        r = requests.post(
            _wan_base(ws) + "/api/v1/services/aigc/video-generation"
                           "/video-synthesis",
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {key}",
                     "X-DashScope-Async": "enable"},
            json=body, timeout=WAN_TIMEOUT)
    except Exception as e:
        raise RuntimeError(f"Wan 提交失败（网络）：{e}")
    if r.status_code == 401:
        raise RuntimeError("百炼 key 不对（401）：检查 config.json 里的 "
                           "dashscope_api_key 是否复制完整。百炼原话："
                           + _wan_err(r))
    if r.status_code in (403, 404):
        raise RuntimeError("Wan 模型还没开通或模型名对不上"
                           f"（{r.status_code}）：去阿里云百炼控制台确认"
                           f"开了 {model}；如果控制台显示的模型名不一样，"
                           "把它填进 config.json 的 wan_model 再试。"
                           "百炼原话：" + _wan_err(r))
    if r.status_code == 429:
        raise RuntimeError("Wan 免费额度用完了或被限流（429）：去百炼控制台"
                           "看剩余额度，充值后再试。百炼原话："
                           + _wan_err(r))
    if r.status_code != 200:
        raise RuntimeError(f"Wan 提交失败（{r.status_code}）："
                           + _wan_err(r))
    try:
        return r.json()["output"]["task_id"]
    except Exception as e:
        raise RuntimeError(f"Wan 提交返回解析失败：{e}")


def wan_status(task_id):
    """查询 Wan 任务：返回 (status, video_url, error)。
    status: running/succeeded/failed/cancelled。"""
    import requests
    key, ws, _model = load_wan()
    if not key:
        raise RuntimeError("还没配百炼 key")
    try:
        r = requests.get(_wan_base(ws) + f"/api/v1/tasks/{task_id}",
                         headers={"Authorization": f"Bearer {key}"},
                         timeout=WAN_TIMEOUT)
    except Exception as e:
        raise RuntimeError(f"Wan 查询失败（网络）：{e}")
    if r.status_code != 200:
        raise RuntimeError(f"Wan 查询失败（{r.status_code}）："
                           + _wan_err(r))
    try:
        data = r.json()
    except Exception as e:
        raise RuntimeError(f"Wan 查询返回解析失败：{e}")
    out = data.get("output") or {}
    raw = str(out.get("task_status") or "").upper()
    status = {"PENDING": "running", "RUNNING": "running",
              "SUCCEEDED": "succeeded", "FAILED": "failed",
              "CANCELED": "cancelled"}.get(raw, raw.lower() or "running")
    video_url = out.get("video_url") or ""
    err = str(out.get("message") or out.get("code") or "")
    if not err and data.get("code"):
        err = str(data.get("message") or data.get("code") or "")
    return status, video_url, err


def wan_download(video_url, out_path):
    """Wan 视频链接 24 小时有效，下载保存到本地。"""
    import requests
    try:
        r = requests.get(video_url, timeout=300, stream=True)
    except Exception as e:
        raise RuntimeError(f"Wan 视频下载失败（网络）：{e}")
    if r.status_code != 200:
        raise RuntimeError("Wan 视频下载失败"
                           f"（{r.status_code}），链接可能过期了，重做一次")
    with open(out_path, "wb") as f:
        for chunk in r.iter_content(chunk_size=1 << 20):
            if chunk:
                f.write(chunk)
    return out_path


def asr_transcribe(wav_path):
    """DashScope Paraformer 实时语音识别：直接传本地 wav 文件识别。
    依据：官方 Python SDK 文档——recognize_file 针对本地文件识别，
    SDK 自动分块发送音频，不需要公网 URL。需要 dashscope SDK
    （dashscope 依赖包合并进 site-packages 后可用）。
    返回 [(begin_sec, end_sec, text)]，按时间排序。"""
    key, ws = load_dashscope()
    if not key or not ws:
        raise RuntimeError(
            "语音转文字需要阿里云 DashScope key（config.json 里已配 CosyVoice 的那组），"
            "请先确认声音库的阿里云音色能用")
    try:
        import dashscope
    except ImportError:
        raise RuntimeError(
            "缺少 dashscope 依赖包：请把 dashscope 依赖包合并进 "
            "python\\Lib\\site-packages 后重启服务")
    sents = []
    try:
        client = dashscope.Client(api_key=key, workspace=ws,
                                  region="cn-beijing")
        events = client.audio.asr.recognize_file(
            wav_path, model="paraformer-realtime-v2", format="wav",
            sample_rate=16000,
            parameters={"language_hints": ["zh", "en"]})
        for ev in events:
            if isinstance(ev, dict):
                payload = ev.get("payload") or {}
            else:
                payload = getattr(ev, "payload", None) or {}
                if not isinstance(payload, dict):
                    try:
                        payload = dict(payload)
                    except Exception:
                        payload = {}
            out = payload.get("output") or {}
            sent = out.get("sentence") or {}
            text = (sent.get("text") or "").strip()
            if not text:
                continue
            if not sent.get("sentence_end"):
                continue
            sents.append((float(sent.get("begin_time", 0)) / 1000.0,
                          float(sent.get("end_time", 0)) / 1000.0, text))
    except Exception as e:
        raise RuntimeError(f"语音转文字失败：{e}")
    sents.sort()
    return sents


def extract_douyin_link(text):
    """从粘贴内容（链接、短链、整段分享口令）里提取抖音视频链接。"""
    if not text:
        return ""
    m = re.search(r"https?://[^\s\"'<>]+douyin\.com[^\s\"'<>]*",
                  text)
    if m:
        return m.group(0).rstrip(".,;!?)]}")
    return ""


def _download_douyin_once(link, workdir, extra_opts):
    """一次 yt-dlp 拉取：返回 info dict。extra_opts 补 cookies 方式。"""
    import yt_dlp
    outtmpl = os.path.join(workdir, "source.%(ext)s")
    opts = {"format": "best[ext=mp4]/best", "outtmpl": outtmpl,
            "quiet": True, "noplaylist": True, "socket_timeout": 30,
            "retries": 2, "no_warnings": True, "nocolor": True}
    opts.update(extra_opts)
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(link, download=True)


def _is_cookie_error(msg):
    m = msg.lower()
    return ("cookie" in m or "login" in m or "log in" in m
            or "fresh" in m or "403" in m or "not available" in m)


def download_douyin(link, workdir):
    """yt-dlp 拉取抖音公开视频：返回 (视频路径, 元数据 dict)。
    带水印也可以——只做分析，不复用原片画面。需要 yt-dlp 依赖包。
    cookies 按顺序试：① promo-video 文件夹里的 cookies.txt（手动导出，
    最稳）；② Firefox 浏览器里登录的抖音 cookies（自动取，Firefox 的
    cookies 文件不走 Chrome 系的应用绑定加密，能读出来）；③ 不带
    cookies。注意：Chrome 127 起和新版 Edge 用了应用绑定加密，yt-dlp
    在 Windows 上解不开它们的 cookies，自动取这条路是死的，别指望；
    手动导出的 cookies.txt 是浏览器自己解密后吐出来的，不受影响。
    三路都拉不下来就直接传视频文件拆解（网页端“一键生同款”里有
    上传入口），不走链接。视频非公开/被删/网络问题时抛错。"""
    try:
        import yt_dlp
    except ImportError:
        raise RuntimeError(
            "缺少 yt-dlp 依赖包：请把 yt-dlp 依赖包合并进 "
            "python\\Lib\\site-packages 后重启服务")
    os.makedirs(workdir, exist_ok=True)
    attempts = []
    cookiefile = os.path.join(BASE, "cookies.txt")
    cookie_state = "没找到 cookies.txt"
    if os.path.exists(cookiefile):
        try:
            with open(cookiefile, encoding="utf-8",
                      errors="ignore") as fh:
                content = fh.read()
            if "douyin" in content:
                # 只查关键 cookie 的名字在不在，不读值
                key_names = ["ttwid", "msToken", "s_v_web_id",
                             "odin_tt", "sessionid"]
                missing = [k for k in key_names if k not in content]
                if missing:
                    cookie_state = (
                        "cookies.txt 在，但缺关键记录："
                        + "、".join(missing)
                        + "（导出前先在 douyin.com 刷一会儿视频，"
                        "让网站把记录写全再导出）")
                else:
                    cookie_state = "cookies.txt 在，关键记录齐全"
            else:
                cookie_state = ("cookies.txt 在，但里面没有抖音记录"
                                "（导出时要在 douyin.com 页面上点导出）")
        except OSError:
            cookie_state = "cookies.txt 在但读不了"
        attempts.append(("cookies.txt", {"cookiefile": cookiefile}))
    attempts.append(("Firefox 自动取",
                     {"cookiesfrombrowser": ("firefox",)}))
    attempts.append(("不带 cookies", {}))
    tried = []
    info = None
    for label, extra in attempts:
        try:
            info = _download_douyin_once(link, workdir, extra)
            break
        except Exception as e:
            tried.append(f"{label}：{str(e)[:120]}")
            if not _is_cookie_error(str(e)):
                raise RuntimeError(
                    f"抖音视频拉取失败：{e}——请检查链接是否能打开、"
                    "视频是否公开；换个链接再试")
            continue
    if not info:
        try:
            ver = yt_dlp.version.__version__
        except Exception:  # noqa
            ver = "未知"
        raise RuntimeError(
            f"抖音链接拉不下来（yt-dlp {ver}；{cookie_state}）。"
            "试过：" + "；".join(tried) + "。"
            "处理办法：① 电脑浏览器打开 douyin.com 登录，用 "
            "“Get cookies.txt LOCALLY” 扩展在抖音页面上导出 "
            "cookies.txt，放到 promo-video 文件夹（和启动.bat 同级），"
            "重启服务再试；② 装 Firefox 并在里面登录抖音再试；"
            "③ 不想折腾就直接传视频文件拆解（一键生同款页面里有"
            "上传入口）")
    path = None
    for f in sorted(os.listdir(workdir)):
        if f.startswith("source.") and f.lower().endswith(
                (".mp4", ".mov", ".webm", ".mkv")):
            path = os.path.join(workdir, f)
            break
    if not path or not os.path.exists(path):
        raise RuntimeError("抖音视频拉取失败：文件没下载下来，换个链接再试")
    meta = {"title": info.get("title") or "",
            "author": info.get("uploader") or "",
            "duration": float(info.get("duration") or 0),
            "like_count": int(info.get("like_count") or 0),
            "view_count": int(info.get("view_count") or 0)}
    return path, meta


DECOMPOSE_PROMPT = (
    "你是一名短视频拆解师。下面是一条抖音探店/种草视频的关键帧（按时间顺序）"
    "和语音转写文本。请只输出一个 JSON 对象，不要解释，不要围栏以外的文字：\n"
    "{\"shots\": [{\"start\": 秒, \"end\": 秒, \"visual\": \"这镜画面里有什么\", "
    "\"narration\": \"这镜说的口播原文\", \"camera\": \"运镜/节奏，如推近、切换快\"}], "
    "\"hook\": \"开头3秒怎么抓人，一句话\", "
    "\"pacing\": \"整体节奏，一句话\", "
    "\"music\": \"音乐氛围，一句话\", "
    "\"copy_style\": \"文案风格，一句话\", "
    "\"adapted_script\": \"按同样结构和钩子套路、为【{shop}】（{industry}）改写的口播文案，"
    "不要照抄原文案，每句15字以内，用句号分隔\"}\n"
    "要求：shots 按关键帧顺序，每镜起止时间对齐转写时间戳；narration 用转写原文，"
    "不要编造没有说过的话；adapted_script 只写口播正文。"
)


def _decompose_video(video, meta, link, shop, industry, workdir):
    """已拿到视频文件后的拆解管线：切镜抽帧 → 转写 → 豆包视觉拆解 →
    同款脚本。返回 (记录 dict, workdir)。workdir 下的 frames/、
    audio.wav、cover.jpg 由调用方安置。"""
    key, endpoint = load_doubao()
    if not key or not endpoint:
        raise RuntimeError(
            "还没配豆包：去火山引擎方舟控制台开通模型、创建推理接入点、"
            "创建 API Key，再填进 config.json（doubao_api_key、"
            "doubao_endpoint_id），重启服务就能用")
    os.makedirs(workdir, exist_ok=True)
    dur = probe_duration(video) or meta.get("duration") or 0
    if dur <= 0:
        raise RuntimeError("拿不到原视频时长，拆解失败")
    # 1) 切镜：场景切换点 → 镜头段；超过 12 镜合并最短的相邻段。
    cuts = detect_scenes(video)
    bounds = [0.0] + [c for c in cuts if 0.5 < c < dur - 0.5] + [dur]
    bounds = sorted(set(round(b, 3) for b in bounds))
    while len(bounds) - 1 > 12:
        gaps = [(bounds[i + 1] - bounds[i], i)
                for i in range(len(bounds) - 1)]
        _, k = min(gaps)
        del bounds[k + 1]
    # 2) 每镜中间抽一帧 480 宽小图；首帧做封面。
    frames_dir = os.path.join(workdir, "frames")
    os.makedirs(frames_dir, exist_ok=True)
    frames = []
    for i in range(len(bounds) - 1):
        mid = (bounds[i] + bounds[i + 1]) / 2
        out = os.path.join(frames_dir, f"shot_{i + 1:02d}.jpg")
        r = subprocess.run(
            [FFMPEG, "-y", "-ss", f"{mid:.3f}", "-i", rel(video),
             "-frames:v", "1", "-vf", "scale=480:-1", "-q:v", "5",
             rel(out)], capture_output=True, text=True, cwd=BASE,
            encoding="utf-8", errors="replace")
        if r.returncode == 0 and os.path.exists(out):
            frames.append(out)
    if not frames:
        raise RuntimeError("抽帧失败，拆解中断")
    shutil.copy(frames[0], os.path.join(workdir, "cover.jpg"))
    # 3) 音频转文字（16kHz 单声道 wav；超过 300 秒只取前 300 秒）。
    wav = os.path.join(workdir, "audio.wav")
    r = subprocess.run(
        [FFMPEG, "-y", "-i", rel(video), "-vn", "-ac", "1", "-ar",
         "16000", "-sample_fmt", "s16", "-t", "300", rel(wav)],
        capture_output=True, text=True, cwd=BASE,
        encoding="utf-8", errors="replace")
    sents = []
    if r.returncode == 0 and os.path.exists(wav):
        try:
            sents = asr_transcribe(wav)
        except Exception as e:
            print(f"拆解：转写失败（{e}），继续只按画面拆解", flush=True)
    transcript = "\n".join(
        f"[{b:.1f}-{e:.1f}s] {t}" for b, e, t in sents)
    # 4) 豆包视觉拆解：关键帧 + 转写 + 元数据，一次出分镜和同款脚本。
    content = [{"type": "text", "text": DECOMPOSE_PROMPT.replace(
        "{shop}", shop or "这家店").replace(
            "{industry}", industry or "餐饮")},
        {"type": "text", "text":
         f"原视频：标题《{meta.get('title') or ''}》作者{meta.get('author') or ''}"
         f"时长{dur:.0f}秒 点赞{meta.get('like_count') or 0}\n"
         f"镜头段（秒）：{bounds}\n语音转写：\n{transcript or '（无转写）'}"}]
    for fp in frames:
        with open(fp, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        content.append({"type": "image_url", "image_url": {
            "url": f"data:image/jpeg;base64,{b64}"}})
    raw = doubao_chat(key, endpoint,
                      [{"role": "user", "content": content}])
    try:
        data = _doubao_json(raw)
    except Exception:
        raw2 = doubao_chat(key, endpoint, [
            {"role": "user", "content": content},
            {"role": "user", "content": "只输出 JSON 对象，不要任何解释文字。"}])
        data = _doubao_json(raw2)
    shots = data.get("shots") or []
    if not shots:
        raise RuntimeError("豆包拆解没有返回分镜，请重试一次")
    norm_shots = []
    for i, s in enumerate(shots):
        norm_shots.append({
            "start": float(s.get("start") or bounds[min(i, len(bounds) - 2)]),
            "end": float(s.get("end") or bounds[min(i + 1, len(bounds) - 1)]),
            "visual": str(s.get("visual") or ""),
            "narration": str(s.get("narration") or ""),
            "camera": str(s.get("camera") or ""),
            "frame": f"shot_{i + 1:02d}.jpg" if i < len(frames) else ""})
    rec = {"link": link,
           "title": meta.get("title") or "",
           "author": meta.get("author") or "",
           "industry": industry or "",
           "duration": round(dur, 1),
           "like_count": meta.get("like_count") or 0,
           "view_count": meta.get("view_count") or 0,
           "cover": "cover.jpg",
           "shots": norm_shots,
           "hook": str(data.get("hook") or ""),
           "pacing": str(data.get("pacing") or ""),
           "music": str(data.get("music") or ""),
           "copy_style": str(data.get("copy_style") or ""),
           "adapted_script": str(data.get("adapted_script") or ""),
           "created": int(time.time())}
    return rec, workdir


def decompose_douyin(link, shop, industry, workdir):
    """一键生同款拆解（链接）：先下载视频，再走 _decompose_video。"""
    os.makedirs(workdir, exist_ok=True)
    video, meta = download_douyin(link, workdir)
    return _decompose_video(video, meta, link, shop, industry, workdir)


def decompose_local_video(video_path, filename, shop, industry, workdir):
    """一键生同款拆解（直接传视频文件）：不走下载、不碰抖音接口，
    元数据从文件取。"""
    os.makedirs(workdir, exist_ok=True)
    dur = probe_duration(video_path) or 0
    meta = {"title": os.path.splitext(filename or "本地视频")[0],
            "author": "", "duration": dur, "like_count": 0,
            "view_count": 0}
    link = "本地文件：" + (filename or "视频")
    return _decompose_video(video_path, meta, link, shop, industry,
                            workdir)


def load_cloned_voices():
    """读 web/voices.json：{"default_voice": id|None,
    "cloned": [{id, name, created, model, source}]}。
    文件缺失/损坏返回空结构，不报错。"""
    data = {"default_voice": None, "cloned": []}
    try:
        with open(VOICES_PATH, encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            if isinstance(raw.get("cloned"), list):
                data["cloned"] = [c for c in raw["cloned"]
                                  if isinstance(c, dict) and c.get("id")]
            if raw.get("default_voice"):
                data["default_voice"] = raw["default_voice"]
    except Exception:
        pass
    return data


def save_cloned_voices(data):
    os.makedirs(os.path.dirname(VOICES_PATH), exist_ok=True)
    tmp = VOICES_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, VOICES_PATH)
    return data


def is_cosy_voice(voice):
    """系统音色或已保存的克隆音色。"""
    if voice in COSY_VOICES:
        return True
    return any(c.get("id") == voice
               for c in load_cloned_voices().get("cloned", []))


def cosy_voice_label(voice):
    if voice in COSY_VOICES:
        return COSY_VOICES[voice].split("·", 1)[-1]
    for c in load_cloned_voices().get("cloned", []):
        if c.get("id") == voice:
            return c.get("name") or voice
    return voice


def split_short_sentences(text, max_chars=15):
    """把文案按标点切成 ≤max_chars 字的短句，供配音断句用。
    长分句无标点时在 max_chars 处硬切，并在切口补一个逗号当停顿。
    只加标点、不改词、不改顺序。所有后端共用，不依赖 SSML 也生效。"""
    out = []
    for part in re.split(r"(?<=[。！？；…])", text or ""):
        part = part.strip()
        if not part:
            continue
        for sub in re.split(r"(?<=[，、；：])", part):
            s = sub.strip()
            if not s:
                continue
            while len(s) > max_chars:
                if len(s) <= max_chars + 2 and s[-1] in "，。！？；：、":
                    break  # 只超一两个字且以标点结尾，整句保留
                cut = max(s.rfind("，", 0, max_chars + 1),
                          s.rfind("、", 0, max_chars + 1))
                if cut <= 0:
                    out.append(s[:max_chars] + "，")
                    s = s[max_chars:].strip()
                else:
                    out.append(s[:cut + 1])
                    s = s[cut + 1:].strip()
            if s:
                out.append(s)
    return out


def build_ssml(text, speed=1.0):
    """文案 → SSML：停顿跟着标点走，不再每句都停 300ms。
    句末（。！？）停 300ms，句中逗号（，、；：…）只停 150ms，
    念出来有轻重缓急，像人说话而不是报数；短句也放宽到 20 字，
    减少生硬的切口。
    只对支持 SSML 的 CosyVoice 音色用；<speak rate> 范围 [0.5, 2]，
    与现有语速 0.7–1.5 对得上。"""
    sents = split_short_sentences(text, max_chars=20)
    esc = lambda s: (s.replace("&", "&amp;").replace("<", "&lt;")
                     .replace(">", "&gt;"))
    parts = []
    for s in sents:
        parts.append(esc(s))
        last = s[-1] if s else ""
        if last in "。！？":
            parts.append('<break time="300ms"/>')
        else:
            parts.append('<break time="150ms"/>')
    if parts:
        parts.pop()  # 末尾不需要停顿
    body = "".join(parts)
    return (f'<speak rate="{min(max(float(speed), 0.5), 2.0):.2f}">'
            f"{body}</speak>")


def template_script(shop, need, industry, price, address, duration=30):
    """行业模板文案，按目标时长分档组装（4.5 字/秒估算）：
    20s：钩子+需求+价格+短收尾；30s：再加核心卖点；
    45s：再加地址+2 句补充卖点+完整收尾；60s：再加第 3 句补充卖点+场景句。
    只用商家给的真实信息，不编价格/优惠/地址。"""
    ind = INDUSTRIES.get(industry, INDUSTRIES[DEFAULT_INDUSTRY])
    try:
        d = int(duration)
    except Exception:
        d = 30
    if d not in DURATIONS:
        d = 30
    hook = f"家人们，这家{shop}，我替你们先探过了。"
    need_s = need.rstrip("。") + "。" if need else ""
    price_s = f"价格给大家说清楚：{price}，明码标价，不玩虚的。" if price else ""
    addr_s = f"位置就在{address}，导航搜店名直接到。" if address else ""
    extras = ind.get("extra", [])
    short_cta = ind.get("short_cta", ind["cta"])
    if d <= 20:
        parts = [hook, need_s, price_s, short_cta]
    elif d <= 30:
        parts = [hook, need_s, ind["points"], price_s, addr_s, short_cta]
    elif d <= 45:
        parts = [hook, need_s, ind["points"], price_s, addr_s,
                 extras[0] if len(extras) > 0 else "",
                 extras[1] if len(extras) > 1 else "", ind["cta"]]
    else:
        parts = [hook, need_s, ind["points"], price_s, addr_s] \
            + list(extras[:3]) + [ind.get("scene", ""),
                                  "认准我们家招牌，路过一眼就能看到。",
                                  ind["cta"]]
    script = "".join(p for p in parts if p)
    target = duration_words(d)
    print(f"模板文案 {len(script)} 字，目标约 {target} 字（{d}s）",
          flush=True)
    return script


def template_titles(shop, industry):
    ind = INDUSTRIES.get(industry, INDUSTRIES[DEFAULT_INDUSTRY])
    return [t.format(shop=shop) for t in ind["titles"]]


def template_hook_title(shop, industry):
    """没配豆包 key 时的顶部钩子：店名 + 行业标签，两行金黑样式。"""
    ind = INDUSTRIES.get(industry, INDUSTRIES[DEFAULT_INDUSTRY])
    return [shop, ind["tagline"]]


COPY_STYLES = {
    "visit": "探店口播",
    "owner": "店主自述",
    "promo": "优惠促销",
    "product": "产品介绍",
}
# 文案风格决定人称和口吻：visit 是第三方探店视角，owner 是店主第一人称
# 讲理念讲产品（像家具视频“好家不是样板间”那样），promo 突出价格和
# 限时优惠，product 专门讲某一款产品的材质、特点和怎么选。
COPY_STYLE_NOTES = {
    "visit": "",
    "owner": ("写成店主自述：第一人称“我/我们”，像店主面对面跟顾客说话。"
              "先讲理念和生活，再讲产品——产品是配角，人的日子是主角。"
              "结尾落在情感上，最后轻轻邀约一句，不要叫卖，"
              "不要像第三方探店那样说“这家店”。"),
    "promo": ("写成优惠促销口播：重点突出价格、优惠、活动和限时感，"
              "让听的人觉得现在来最划算、有便宜可占，最后用明确的行动号召"
              "收尾（比如“这几天来”“先到先得”）。价格和优惠只写商家给出的，"
              "没有给出的不要编。"),
    "product": ("写成专业产品介绍口播：像品牌宣传片那样讲产品，用这个行业"
              "对口的专业词（比如灯具讲光影、眩光、显色、色温，家具讲"
              "材质、工艺、承托，餐饮讲火候、食材、口感），讲清核心卖点、"
              "适合什么场景、和普通产品的区别。专业但不堆术语，每句都要让"
              "顾客听懂好在哪。具体参数数字只写商家给出的，没给的不要编，"
              "用定性说法代替。结尾落在品质感和品牌/店名上，不要叫卖。"),
}


def doubao_script_and_titles(key, endpoint, shop, need, industry, price,
                             address, duration=30, style="store",
                             copy_style="visit", visual_tags=None):
    """调豆包（方舟 doubao-seed-2-1-pro）生成文案+标题，失败返回 None 走模板。
    字数按目标时长动态算（4.5 字/秒）：20s≈90 字、30s≈135 字、
    45s≈200 字、60s≈270 字；短版只保留钩子+核心卖点+行动号召，
    长版多加 1–2 个卖点细节/场景描述。
    style="dialog" 时写成对话体：顾客问一句、店主答一句，来回 2–3 轮，
    不加说话人名字和冒号，只输出对话内容本身（单音色朗读）。
    copy_style 决定文案的人称和口吻：visit 探店、owner 店主自述、
    promo 优惠促销、product 产品介绍。
    visual_tags 是素材里实际有的东西（识图标签）：写文案时优先提到
    画面里有的东西，不要写画面里没有的东西，这样文案才能对上画面。"""
    try:
        d = int(duration)
    except Exception:
        d = 30
    if d not in DURATIONS:
        d = 30
    target = duration_words(d)
    if copy_style == "product" and style != "dialog":
        # 专业产品介绍结构：品类定位→专业卖点→场景适配→品质收尾
        if d <= 20:
            structure = "品类定位一句话→一两个专业卖点→品质收尾"
        elif d <= 30:
            structure = "品类定位→两三个专业卖点排比→场景适配→品质收尾"
        else:
            structure = ("品类定位→专业卖点展开讲清原理和好处→多场景适配"
                         "→和普通产品的区别→品质收尾")
    elif copy_style == "owner" and style != "dialog":
        # 高级感结构：理念/场景优先，价格只在商家给了才轻轻带一句
        if d <= 20:
            structure = "理念钩子→一个生活场景→轻轻邀约"
        elif d <= 30:
            structure = "理念钩子→两三个生活场景排比→情感落点→轻轻邀约"
        else:
            structure = ("理念钩子→生活场景排比展开→讲清用心和细节"
                         "→情感落点→轻轻邀约")
    elif d <= 20:
        structure = "钩子→核心卖点→行动号召，只写最关键的一两个卖点"
    elif d <= 30:
        structure = "钩子→卖点→价格→行动号召"
    elif d <= 45:
        structure = "钩子→卖点→价格→行动号召，再加一个卖点细节或场景描述"
    else:
        structure = "钩子→卖点→价格→行动号召，再加 1–2 个卖点细节和场景描述"
    facts = [f"店名：{shop}", f"行业：{industry}", f"商家需求：{need}"]
    if price:
        facts.append(f"价格/优惠：{price}")
    if address:
        facts.append(f"地址：{address}")
    if style == "dialog":
        style_note = ("写成对话体：顾客问一句，店主答一句，来回 2–3 轮，"
                      "最后店主补一句行动号召。不要加说话人名字和冒号，"
                      "不要出现括号和舞台说明，只输出对话内容本身。")
    else:
        style_note = COPY_STYLE_NOTES.get(copy_style, "")
    visual_note = ""
    if visual_tags:
        visual_note = ("画面里实际有的东西：" + "、".join(visual_tags) +
                       "。这是硬性约束，优先级高于前面的写法要求：文案里"
                       "具体描绘的食物、产品、人物动作和场景，只能写上面"
                       "画面里真实有的；商家需求里提到但画面里没有的东西，"
                       "最多笼统带一句，禁止描绘它的细节、口感、热气、"
                       "特写画面。比如画面里没有粉丝，就不许写粉丝吸满"
                       "汤汁；没有冒泡的锅，就不许写咕嘟冒泡。宁可写得"
                       "朴素，也不能让文案和画面对不上。")
    # 文案调子按行业分：家具家电建材这类大件、长久陪伴的门店，
    # 用克制有内涵的风格；餐饮要烟火气，不用端着；其他行业居中。
    # 只学风格不模仿固定句式，每次句式都要换着写。
    ind1 = (industry or "").split("/")[0]
    if copy_style == "promo":
        quality_note = ""
    elif ind1 in ("建材",) or any(
            k in (industry or "") for k in ("家具", "家电", "家居")):
        quality_note = (
            "写法要有内涵、有高级感，像成熟家居品牌短视频的口播："
            "短句为主，一句一个画面或一个意思，长短错落；克制、留白，"
            "讲生活方式和长久陪伴，先讲人讲日子、再讲产品；"
            "写具体的生活场景和人的感受，不堆形容词，禁止“高端大气上档次”"
            "“品质卓越”“物超所值”这类空话。只学这种风格，不要套固定句式，"
            "每次换着写。不要叫卖腔，不要“快来抢购”“错过后悔”。"
        )
    elif ind1 in ("餐饮",):
        quality_note = (
            "写法要有烟火气、接地气：短句为主，写具体菜品的口感、香气、"
            "热气腾腾的画面和街坊日常，让人听了就饿、就想来吃；"
            "不用故作深沉，不堆形容词，禁止“高端大气上档次”这类空话。"
            "不要过度叫卖，热情实在就行。"
        )
    else:
        quality_note = (
            "写法要有画面感：短句为主，一句一个画面或一个意思，长短错落；"
            "写具体的场景和人的感受，不堆形容词，禁止“高端大气上档次”"
            "“品质卓越”“物超所值”这类空话；先讲人、再讲产品。"
            "不要叫卖腔，不要“快来抢购”“错过后悔”。"
        )
    prompt = (
        "你是一个本地商家短视频口播文案写手。根据下面商家提供的真实信息，"
        f"写一段约{target}字的口播文案（控制在 {target - 15}–{target + 15} 字之间），"
        f"结构：{structure}。"
        + style_note + quality_note + visual_note +
        "硬性要求：只能使用下面给出的信息，禁止编造价格、优惠、地址、"
        "没提到的服务；口语化、适合朗读；不要出现括号和舞台说明。"
        f"店名「{shop}」是完整名称，写进文案时保持它完整出现，不要把它"
        "拆成两半、不要在店名中间断句或加标点。"
        + (f"地址「{address}」也是完整信息，提到时保持完整出现，"
           "不要在地址中间断句或加标点。\n\n" if address else "\n\n")
        + "\n".join(facts)
        + "\n\n另外给出3个发布标题，每个不超过20字。"
          "再给出视频顶部钩子标题，分两行：第一行一句反差或悬念式短句"
          "（不超过12字），第二行一句结论或好处（不超过12字），像"
          "“好家不是样板间 / 住着舒服才值钱”这样，第一行抓眼球，"
          "第二行点出好处。钩子标题两行都不要标点、不要斜杠，只留文字。"
          "只输出 JSON：{\"script\": \"...\", \"titles\": [\"...\", \"...\", \"...\"], "
          "\"hook_title\": [\"...\", \"...\"]}"
    )
    text = doubao_chat(key, endpoint,
                       [{"role": "user", "content": prompt}],
                       max_tokens=2000)
    obj = _doubao_json(text)
    script = obj["script"].strip()
    titles = [t.strip() for t in obj.get("titles", []) if t.strip()][:3]
    hook = [_strip_punct(h).strip()
            for h in obj.get("hook_title", []) if h.strip()][:2]
    hook = [h for h in hook if h]
    if not script:
        raise ValueError("豆包返回空文案")
    # 字数偏差只记日志提示，不强制截断（截断会断句）。
    target = duration_words(d)
    dev = abs(len(script) - target) / target
    print(f"大模型文案 {len(script)} 字，目标约 {target} 字（{d}s）",
          flush=True)
    if dev > 0.25:
        print(f"提示：文案字数与目标时长偏差 {dev:.0%}，"
              "成片时长会比选的档位偏长/偏短", flush=True)
    return script, titles, hook


def doubao_hooks(key, endpoint, shop, need, industry):
    """调豆包写 5 条开篇钩子句，每条一句话、不超过 20 字，
    让人一听就想往下看（反差、悬念、数字、对比都行）。"""
    facts = [f"店名：{shop}", f"行业：{industry}",
             f"卖点/产品：{need}"]
    prompt = ("你是一个本地探店短视频选题写手。根据下面商家信息，"
              "写 5 条开篇钩子句，每条一句话、不超过 20 字，"
              "要让人一听就想往下看（反差、悬念、数字、对比都行）。"
              "只输出 JSON：{\"hooks\": [\"...\", \"...\", \"...\", "
              "\"...\", \"...\"]}\n\n"
              + "\n".join(facts))
    obj = _doubao_json(doubao_chat(
        key, endpoint, [{"role": "user", "content": prompt}],
        max_tokens=1000))
    hooks = [h.strip() for h in obj.get("hooks", []) if h.strip()][:5]
    if not hooks:
        raise ValueError("豆包没返回钩子")
    return hooks


def write_script_and_titles(shop, need, industry, price, address,
                            duration=30, copy_style="visit",
                            visual_tags=None):
    """写口播文案 + 3 个发布标题 + 顶部钩子标题（两行）。
    返回 (script, titles, hook_title)。
    copy_style：visit 探店 / owner 店主自述 / promo 优惠促销 /
    product 产品介绍。visual_tags 是素材里实际有的东西，传给豆包
    让文案对上画面。"""
    key, ep = load_doubao()
    if key and ep:
        try:
            script, titles, hook = doubao_script_and_titles(
                key, ep, shop, need, industry, price, address, duration,
                copy_style=copy_style, visual_tags=visual_tags)
            print("文案来源：大模型（豆包）", flush=True)
            if len(titles) < 3:
                titles = (titles + template_titles(shop, industry))[:3]
            if not hook:
                hook = template_hook_title(shop, industry)
            return script, titles, hook
        except Exception as e:
            print(f"大模型文案失败（{e}），回退行业模板", flush=True)
    else:
        print("文案来源：行业模板（未配豆包 key）", flush=True)
    return (template_script(shop, need, industry, price, address, duration),
            template_titles(shop, industry),
            template_hook_title(shop, industry))


# ---------- 配音 ----------
def _model_phoneme_type(voice):
    """读模型配置，看是 espeak 型还是 pinyin(g2pW) 型。"""
    cfg = os.path.join(BASE, "models", f"zh_CN-{voice}-medium.onnx.json")
    try:
        with open(cfg, encoding="utf-8") as f:
            return json.load(f).get("espeak", {}).get("phoneme_type", "")
    except Exception:
        return ""


def piper_backends(voice):
    """Piper 候选后端（标签，命令），按顺序试。
    espeak 型音色（华燕）优先用包内 piper.exe——v1 已在 Windows 上验证能找到
    身边的 espeak-ng-data；pinyin 型音色（超文/小雅）优先用 Python 模块（g2pW 注音）。"""
    mod = None
    for m in ("piper_tts", "piper"):
        if importlib.util.find_spec(m):
            mod = ("piper_tts 模块", [sys.executable, "-m", m])
            break
    exe = ("piper.exe", [PIPER_EXE]) if os.path.exists(PIPER_EXE) else None
    if _model_phoneme_type(voice) == "espeak":
        order = [c for c in (exe, mod) if c]
    else:
        order = [c for c in (mod, exe) if c]
    if not order:
        order = [("piper_tts 模块", [sys.executable, "-m", "piper"])]
    return order


def wav_has_audio(path):
    """检查配音文件是不是真的有声音：时长 + 音量检测。
    返回 (ok, 说明)。"""
    try:
        dur = probe_duration(path)
    except Exception as e:
        return False, f"读不到音频时长（{e}）"
    if dur <= 0.1:
        return False, f"音频过短（{dur:.2f}s）"
    r = subprocess.run(
        [FFMPEG, "-i", rel(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, cwd=BASE,
        encoding="utf-8", errors="replace")
    m = re.search(r"mean_volume:\s*(\S+)\s*dB", r.stderr or "")
    if not m:
        return False, "测不到音量"
    if m.group(1) == "-inf":
        return False, "音频是静音（mean_volume -inf）"
    return True, f"时长 {dur:.1f}s，mean_volume {m.group(1)} dB"


def probe_duration(path):
    r = subprocess.run(
        [FFPROBE, "-v", "quiet", "-print_format", "json",
         "-show_format", path], capture_output=True, text=True,
        encoding="utf-8", errors="replace")
    return float(json.loads(r.stdout)["format"]["duration"])


def edge_rate(speed):
    """Piper 语速 1.0=正常；Edge 用 +x% / -x% 表示。"""
    return f"{int(round((float(speed) - 1.0) * 100)):+d}%"


def edge_tts(text, voice_id, speed, workdir):
    """Edge TTS 在线配音，返回 (wav, words, dur)。
    words: [{'text': 词, 'start': 秒, 'end': 秒}]（WordBoundary 事件）。"""
    try:
        import edge_tts
    except ImportError as e:
        raise RuntimeError(f"未安装 edge-tts（{e}），请装依赖或用离线音色")
    mp3 = os.path.join(workdir, "edge_voice.mp3")
    wav = os.path.join(workdir, "voice.wav")
    words = []

    async def _run():
        import asyncio  # noqa
        comm = edge_tts.Communicate(text, voice_id, rate=edge_rate(speed))
        with open(mp3, "wb") as f:
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    f.write(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    words.append({
                        "text": chunk["text"],
                        "start": chunk["offset"] / 10_000_000,
                        "end": (chunk["offset"] + chunk["duration"]) / 10_000_000,
                    })

    import asyncio
    asyncio.run(_run())
    if not os.path.exists(mp3) or os.path.getsize(mp3) == 0:
        raise RuntimeError("Edge TTS 未返回音频（可能网络不通）")
    r = subprocess.run([FFMPEG, "-y", "-i", rel(mp3), "-ar", "44100",
                        "-ac", "1", rel(wav)],
                       capture_output=True, text=True, cwd=BASE,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError("Edge 音频转码失败：" + (r.stderr or "")[-500:])
    dur = probe_duration(wav)
    words = [w for w in words if w["start"] < dur]
    if words and not _words_match_text(words, text, dur):
        print("Edge TTS 词级时间戳与文案对不上，音频保留，字幕改用整句",
              flush=True)
        words = []
    if not words:
        # 词级时间戳缺失只降级字幕，不丢音频（之前这里直接报错，
        # 把好好的音频扔掉再回退 Piper，是“没声音”的帮凶之一）。
        print("Edge TTS 未返回词级时间戳，音频保留，字幕改用整句", flush=True)
    ok, why = wav_has_audio(wav)
    if not ok:
        raise RuntimeError(f"Edge TTS 返回的音频不可用（{why}）")
    return wav, words, dur


def _cosy_base(workspace):
    """CosyVoice 接入域名；DASHSCOPE_BASE_URL 仅供测试时指向 mock 服务。"""
    override = os.environ.get("DASHSCOPE_BASE_URL", "").strip()
    if override:
        return override.rstrip("/")
    return f"https://{workspace}.cn-beijing.maas.aliyuncs.com"


def _cosy_err(resp):
    """把 DashScope 报错读成一句中文原因（优先 code/message 字段）。"""
    try:
        obj = resp.json()
        if isinstance(obj, dict):
            code = obj.get("code") or ""
            msg = obj.get("message") or ""
            if code or msg:
                return f"{code} {msg}".strip()[:300]
    except Exception:
        pass
    try:
        return (resp.text or "")[:300] or f"HTTP {resp.status_code}"
    except Exception:
        return f"HTTP {resp.status_code}"


def _dedupe_words(words):
    """CosyVoice SSE 去重：同一句的字会在多个事件里重复发（长句音频
    分多块回传时，每块都带上整句的词），直接 extend 会让同一句在
    words 里出现很多遍，字幕切行后同一句重叠堆成一堵墙。
    只按 (文本, 开始, 结束) 去重：重复投递的同一个字时间戳完全相同；
    正常说话里同一个字两次出现时间一定不同，不会误删。
    注意：不要用 (句编号, 句内位置) 去重——实测发现它会误删整句
    （句编号/位置在不同事件里并不总是一致的）；也不要按时间重排，
    SSE 到达顺序本身就是朗读顺序，重排反而可能把句子搅混。"""
    seen, out = set(), []
    for w in words:
        k = (w.get("text"), w.get("start"), w.get("end"))
        if k in seen:
            continue
        seen.add(k)
        out.append(w)
    return out


def _words_match_text(words, text, dur):
    """词级时间戳是否可信，不可信就别用它写字幕，改用整句字幕。
    校验两点：拼出的文本去掉标点空格后必须等于原文（重复投递去重后
    仍对不上、或漏了词，都会在这里露馅）；时间必须单调递增且落在
    音频时长内（有的后端时间戳按句从零算，排出来句子会搅在一起）。"""
    import re

    def _norm(s):
        return re.sub(r"[\s，。！？；：、…·—\-_()（）《》\"'\"' ]", "", s or "")
    if not words:
        return False
    if _norm("".join(w.get("text", "") for w in words)) != _norm(text):
        return False
    prev_end = 0.0
    for w in words:
        s, e = w.get("start", 0.0), w.get("end", 0.0)
        if e < s or s < prev_end - 0.05 or e > dur + 0.5:
            return False
        if e - s > 1.5:
            # 单个字念 1.5 秒以上基本不可能，是时间戳错位。
            return False
        prev_end = max(prev_end, e)
    return True


def _parse_sse_payload(payload):
    """解析一段 SSE data 内容，返回 (音频字节, 词列表, 是否结束)。
    词：output.sentence.words 里的 {text, begin_time, end_time}（毫秒）。"""
    try:
        obj = json.loads(payload)
    except Exception:
        return b"", [], False
    if isinstance(obj, dict) and obj.get("code"):
        raise RuntimeError(
            f"CosyVoice 报错（{obj.get('code')}）："
            f"{obj.get('message', '')}"[:300])
    out = (obj.get("output") or {}) if isinstance(obj, dict) else {}
    audio = b""
    data = (out.get("audio") or {}).get("data")
    if data:
        try:
            audio = base64.b64decode(data)
        except Exception:
            audio = b""
    words = []
    for w in ((out.get("sentence") or {}).get("words") or []):
        try:
            words.append({"text": w["text"],
                          "start": w["begin_time"] / 1000.0,
                          "end": w["end_time"] / 1000.0})
        except Exception:
            pass
    return audio, words, out.get("finish_reason") == "stop"


def normalize_voice_loudness(wav_path, workdir):
    """把配音响度归一化到 -16 LUFS（短视频常用标准），解决 CosyVoice
    出来声音偏小的问题。单遍 loudnorm，只调增益不改时长，字幕时间戳
    不受影响。失败（比如静音文件）时返回原文件，不报错。"""
    out = os.path.join(workdir, "voice_norm.wav")
    try:
        r = subprocess.run(
            [FFMPEG, "-y", "-v", "error", "-i", rel(wav_path),
             "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", rel(out)],
            capture_output=True, text=True, cwd=BASE,
            encoding="utf-8", errors="replace")
        if r.returncode == 0 and os.path.exists(out) \
                and os.path.getsize(out) > 0:
            return out
    except Exception:
        pass
    return wav_path


def _cosy_sse(key, workspace, voice_id, ssml_text, speed):
    """CosyVoice SSE 流式合成：SSML 断句 + 词级时间戳。
    返回 (音频字节, 词列表)。无音频或 HTTP 报错都抛错。"""
    import requests
    url = (_cosy_base(workspace)
           + "/api/v1/services/audio/tts/SpeechSynthesizer")
    headers = {"Authorization": f"Bearer {key}",
               "Content-Type": "application/json",
               "X-DashScope-SSE": "enable"}
    body = {"model": COSY_MODEL,
            "input": {"text": ssml_text, "voice": voice_id,
                      "format": "wav", "sample_rate": 24000,
                      "rate": float(speed), "enable_ssml": True,
                      "word_timestamp_enabled": True,
                      "language_hints": ["zh"]}}
    r = requests.post(url, headers=headers, json=body, stream=True,
                      timeout=(10, 120))
    if r.status_code != 200:
        raise RuntimeError("CosyVoice 流式合成失败：" + _cosy_err(r))
    audio = bytearray()
    words = []
    data_lines = []
    done = False
    for line in r.iter_lines(decode_unicode=True):
        if line is None:
            continue
        if line.startswith("data:"):
            data_lines.append(line[5:].strip())
        elif line.strip() == "":
            if not data_lines:
                continue
            chunk, ws, done = _parse_sse_payload("".join(data_lines))
            data_lines = []
            audio.extend(chunk)
            words.extend(ws)
            if done:
                break
    if data_lines and not done:
        chunk, ws, done = _parse_sse_payload("".join(data_lines))
        audio.extend(chunk)
        words.extend(ws)
    if not audio:
        raise RuntimeError("CosyVoice 流式合成未返回音频")
    words = _dedupe_words(words)
    return bytes(audio), words


def _cosy_plain(key, workspace, voice_id, plain_text, speed):
    """CosyVoice 非流式合成（普通文本）：返回完整音频字节。
    走 output.audio.url 下载（24 小时有效）；无词级时间戳。"""
    import requests
    url = (_cosy_base(workspace)
           + "/api/v1/services/audio/tts/SpeechSynthesizer")
    headers = {"Authorization": f"Bearer {key}",
               "Content-Type": "application/json"}
    body = {"model": COSY_MODEL,
            "input": {"text": plain_text, "voice": voice_id,
                      "format": "wav", "sample_rate": 24000,
                      "rate": float(speed), "language_hints": ["zh"]}}
    r = requests.post(url, headers=headers, json=body, timeout=90)
    if r.status_code != 200:
        raise RuntimeError("CosyVoice 合成失败：" + _cosy_err(r))
    obj = r.json()
    if isinstance(obj, dict) and obj.get("code"):
        raise RuntimeError(
            f"CosyVoice 报错（{obj.get('code')}）："
            f"{obj.get('message', '')}"[:300])
    audio_url = ((obj.get("output") or {}).get("audio") or {}).get("url")
    if not audio_url:
        raise RuntimeError("CosyVoice 未返回音频地址")
    ar = requests.get(audio_url, timeout=90)
    ar.raise_for_status()
    if not ar.content:
        raise RuntimeError("CosyVoice 音频下载为空")
    return ar.content


def cosyvoice_tts(text, voice_id, speed, workdir):
    """CosyVoice 在线配音，返回 (wav, words, dur)。
    先走 SSE 流式（SSML 断句 + 词级时间戳）；失败则退回普通文本
    非流式（字幕改整句）。任一环节失败都抛错，调用方回退下一后端。"""
    try:
        import requests  # noqa  # Windows 包内已带 requests 2.34.2
    except ImportError as e:
        raise RuntimeError(f"未安装 requests（{e}），请装依赖或用其他音色")
    key, workspace = load_dashscope()
    if not key or not workspace:
        raise RuntimeError(
            "未配阿里云 DashScope key/业务空间 ID（config.json）")
    audio = None
    words = []
    try:
        audio, words = _cosy_sse(key, workspace, voice_id,
                                 build_ssml(text, speed), speed)
    except Exception as e:
        print(f"CosyVoice 流式合成失败（{e}），改用普通文本非流式重试",
              flush=True)
    if audio is None:
        audio = _cosy_plain(key, workspace, voice_id, text, speed)
        words = []
    raw = os.path.join(workdir, "cosy_voice.wav")
    with open(raw, "wb") as f:
        f.write(audio)
    wav = os.path.join(workdir, "voice.wav")
    r = subprocess.run([FFMPEG, "-y", "-i", rel(raw), "-ar", "44100",
                        "-ac", "1", rel(wav)],
                       capture_output=True, text=True, cwd=BASE,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError("CosyVoice 音频转码失败：" + (r.stderr or "")[-500:])
    dur = probe_duration(wav)
    words = [w for w in words if w["start"] < dur]
    if words and not _words_match_text(words, text, dur):
        # 词级时间戳不可信（重复、漏词或时间错位）时别硬用字幕，
        # 否则字幕会缺句、串句；音频保留，字幕改用整句。
        print("CosyVoice 词级时间戳与文案对不上，音频保留，字幕改用整句",
              flush=True)
        words = []
    if not words:
        # 词级时间戳缺失只降级字幕，不丢音频。
        print("CosyVoice 未返回词级时间戳，音频保留，字幕改用整句", flush=True)
    ok, why = wav_has_audio(wav)
    if not ok:
        raise RuntimeError(f"CosyVoice 返回的音频不可用（{why}）")
    return wav, words, dur


def cosyvoice_clone_voice(audio_path, name, workdir):
    """调音色复刻接口创建自定义音色，返回 voice_id。
    audio_path：录音/上传的音频或视频文件。内部用 FFmpeg 抽音轨、
    转 16kHz 单声道 16-bit WAV、取前 20 秒，再以 Base64 Data URI 提交
    ——官方文档明确支持 Base64 Data URI，本地包不需要公网 URL 也能走通。
    音频要求（官方）：WAV 16-bit/MP3/M4A，10–20 秒最佳，≤60 秒，
    ≤10MB，≥16kHz，至少 5 秒连续清晰朗读。"""
    try:
        import requests  # noqa
    except ImportError as e:
        raise RuntimeError(f"未安装 requests（{e}），请装依赖或用其他音色")
    key, workspace = load_dashscope()
    if not key or not workspace:
        raise RuntimeError(
            "未配阿里云 DashScope key/业务空间 ID（config.json）")
    wav = os.path.join(workdir, "clone_ref.wav")
    r = subprocess.run(
        [FFMPEG, "-y", "-i", rel(audio_path), "-vn", "-ac", "1",
         "-ar", "16000", "-sample_fmt", "s16", "-t", "20", rel(wav)],
        capture_output=True, text=True, cwd=BASE,
        encoding="utf-8", errors="replace")
    if r.returncode != 0 or not os.path.exists(wav):
        raise RuntimeError("音频提取失败：" + (r.stderr or "")[-300:])
    dur = probe_duration(wav)
    if dur < 10:
        raise RuntimeError(
            f"参考音频只有 {dur:.1f} 秒，至少需要 10 秒清晰人声")
    if os.path.getsize(wav) > 10 * 1024 * 1024:
        raise RuntimeError("参考音频超过 10MB，请录短一点")
    with open(wav, "rb") as f:
        data_uri = ("data:audio/wav;base64,"
                    + base64.b64encode(f.read()).decode("ascii"))
    base = _cosy_base(workspace)
    headers = {"Authorization": f"Bearer {key}",
               "Content-Type": "application/json"}
    url = base + "/api/v1/services/audio/tts/customization"
    body = {"model": "voice-enrollment",
            "input": {"action": "create_voice",
                      "target_model": COSY_MODEL,
                      # prefix 只能是英文字母和数字，且不超过 10 个字符
                      # （阿里云接口校验），不能用中文名字；显示名存在本地
                      # voices.json 里，不受影响。
                      "prefix": "v" + uuid.uuid4().hex[:8],
                      "audio": data_uri}}
    resp = requests.post(url, headers=headers, json=body, timeout=120)
    if resp.status_code != 200:
        raise RuntimeError("音色复刻失败：" + _cosy_err(resp))
    obj = resp.json()
    voice_id = (obj.get("output") or {}).get("voice_id")
    if not voice_id:
        raise RuntimeError("音色复刻未返回 voice_id：" + str(obj)[:300])
    # 轮询状态直到 OK（官方示例最多 30 次，每次 1 秒；这里放宽到 60 秒）。
    for _ in range(60):
        q = requests.post(
            url, headers=headers, timeout=30,
            json={"model": "voice-enrollment",
                  "input": {"action": "query_voice",
                            "voice_id": voice_id}})
        if q.status_code == 200:
            st = (q.json().get("output") or {}).get("status")
            if st == "OK":
                return voice_id
            if st and st != "DEPLOYING":
                raise RuntimeError(f"音色复刻失败，状态：{st}")
        time.sleep(1)
    raise RuntimeError("音色复刻超时（60 秒未就绪），请稍后在声音库重试")


def cosyvoice_delete_voice(voice_id):
    """尽力删除远端复刻音色；失败不抛错（本地记录照常删）。
    动作名按官方 create_voice/query_voice 的命名规律取 delete_voice，
    未经真接口验证——远端删不掉时音色仍占账号配额，可去百炼控制台手动删。"""
    try:
        key, workspace = load_dashscope()
        if not key or not workspace:
            return False
        import requests
        url = (_cosy_base(workspace)
               + "/api/v1/services/audio/tts/customization")
        r = requests.post(
            url, headers={"Authorization": f"Bearer {key}",
                          "Content-Type": "application/json"},
            json={"model": "voice-enrollment",
                  "input": {"action": "delete_voice",
                            "voice_id": voice_id}},
            timeout=30)
        return r.status_code == 200
    except Exception:
        return False


def fmt_ts(sec):
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def fmt_ass_ts(sec):
    ms = int(round(sec * 100))
    h, ms = divmod(ms, 360000)
    m, ms = divmod(ms, 6000)
    s, ms = divmod(ms, 100)
    return f"{h}:{m:02d}:{s:02d}.{ms:02d}"


def _ass_escape(s):
    return s.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


# 顶部钩子配色（每次随机一种）。淡黄的黄色要深一点、是可爱的浅黄
#（0xFFD966，不用太淡的 0xFFE9A8）；白字是纯白不交叉；黑字是黑和
# 浅黄交叉；灰字是灰和白交叉。底框只用半透明黑/白（0.45 不透明度），
# 不要红底黑底蓝底那种实色底框。l1/b1 是第一行（抓眼球）的字色/
# 底框色，l2/b2 是第二行（点好处）。每行两段色交叉画：第一行前半
# l1、后半 l2，第二行前半 l2、后半 l1；白字两行都是白，就不交叉。
HOOK_SCHEMES = [
    {"label": "淡黄", "l1": "0xFFD966", "b1": "0x000000",
     "l2": "0xFFFFFF", "b2": "0x000000"},
    {"label": "白字", "l1": "0xFFFFFF", "b1": "0x000000",
     "l2": "0xFFFFFF", "b2": "0x000000"},
    {"label": "黑字", "l1": "0x1A1A1A", "b1": "0xFFFFFF",
     "l2": "0xFFD966", "b2": "0x000000"},
    {"label": "灰字", "l1": "0xA8A8A8", "b1": "0x000000",
     "l2": "0xFFFFFF", "b2": "0x000000"},
]


def _strip_punct(text):
    """字幕显示时去掉标点（，。！？；：、·—…等都不显示），只留文字。"""
    import unicodedata
    return "".join(ch for ch in text
                   if not unicodedata.category(ch).startswith("P"))


def _protected_list(shop):
    """把受保护的短语统一成列表：店名、地址这类完整信息，字幕里
    不可拆。传单个字符串、列表都行，空的去掉。"""
    if not shop:
        return []
    if isinstance(shop, (list, tuple)):
        return [s for s in shop if s]
    return [shop]


def _merge_shop_name(words, shop):
    """店名/地址在字幕里不可拆：把词流里它们出现的每处拼成一个词单元。
    CosyVoice/Edge 会把店名、地址拆成多个字/词，直接按字数硬切行时
    容易把它们从中间劈开（比如“俏厨娘”一行、“劈柴院”下一行）。
    先把那几段词合并成一个单元（起止时间取首尾词的时间），断行只在
    词与词之间发生，它们就不会被拆开。没出现就原样返回。
    个别词横跨边界时（词里既有受保护短语又有别的字），整个词并进
    单元，单元会比短语略长一点，但短语本身一定完整。
    shop 可传单个字符串或字符串列表（店名、地址都传进来）。"""
    phrases = _protected_list(shop)
    if not phrases or not words:
        return words
    full = "".join(w["text"] for w in words)
    spans = []
    pos = 0
    for w in words:
        n = len(w["text"])
        spans.append((pos, pos + n))
        pos += n
    in_prot = [False] * len(words)
    for phrase in phrases:
        if phrase not in full:
            continue
        start = 0
        while True:
            j = full.find(phrase, start)
            if j < 0:
                break
            e = j + len(phrase)
            for k, (ws, we) in enumerate(spans):
                if ws < e and we > j:
                    in_prot[k] = True
            start = e
    if not any(in_prot):
        return words
    out = []
    i = 0
    while i < len(words):
        if not in_prot[i]:
            out.append(words[i])
            i += 1
            continue
        j = i
        while j < len(words) and in_prot[j]:
            j += 1
        group = words[i:j]
        out.append({"text": "".join(w["text"] for w in group),
                    "start": group[0]["start"],
                    "end": group[-1]["end"]})
        i = j
    return out


def split_word_lines(words, max_chars=14, gap=0.5, shop=None):
    """按标点/停顿把词切成行，每行是一句/一小句字幕。
    在句末标点（。！？；）和逗号（，、）处断行；冒号、省略号、破折号
    （：…—）也断行——文案句子之间只要有标点就断开；词与词之间停顿超过
    gap 秒（一般是句与句之间的换气）也断行——词里没标点时也靠停顿
    断句，免得两句并成一行一块出；只有当一小句本身超过 max_chars
    且中间没断点时，才按长度硬切（避免单行超宽溢出画面）。
    shop 是店名：先把店名拼成一个不可拆的词单元，硬切不会把它劈开。"""
    words = _merge_shop_name(words, shop)
    lines, cur = [], []
    cur_len = 0
    prev_end = None
    for w in words:
        if prev_end is not None and cur and w["start"] - prev_end > gap:
            lines.append(cur)
            cur, cur_len = [], 0
        # 纯标点词（比如省略号的第二个 …）刚断过行、当前行为空时，
        # 并到上一行末尾，别让它自己单独成一行。
        if not cur and lines and w["text"] and not _strip_punct(w["text"]):
            lines[-1].append(w)
            prev_end = w["end"]
            continue
        cur.append(w)
        cur_len += len(w["text"])
        last = w["text"][-1] if w["text"] else ""
        if last in "。！？；，、：…—":
            lines.append(cur)
            cur, cur_len = [], 0
        elif cur_len >= max_chars:
            lines.append(cur)
            cur, cur_len = [], 0
        prev_end = w["end"]
    if cur:
        lines.append(cur)
    return lines


def write_plain_ass(words, dur, workdir, colors, max_chars=14,
                    margin_v=300, fontname="Noto Sans CJK SC", shop=None):
    """整行字幕（ASS，无卡拉 OK）：每行是一句/一小句，整行同时出现、
    同时消失，不逐词变色——卡拉 OK 一直没生效，干脆不要，字体样式
    本身做舒服（白字、深描边、阴影）就够了。
    字幕放在画面约 3/4 高度处（720x1280，MarginV=300，底部对齐），
    每行不超过 max_chars 个字，保证只显示一行。"""
    ass = os.path.join(workdir, "voice.ass")
    st = SUB_STYLES["classic"]
    header = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 720\nPlayResY: 1280\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{fontname},{st['fontsize']},{st['primary']},{st['secondary']},&H80000000,"
        f"&H00000000,1,0,0,0,100,100,0,0,1,{st['outline']},{st['shadow']},2,10,10,{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n"
    )
    events = []
    spans = []
    for line in split_word_lines(words, max_chars=max_chars, shop=shop):
        start = max(line[0]["start"] - 0.05, 0.0)
        end = min(line[-1]["end"] + 0.15, dur)
        if end <= start:
            continue
        spans.append((start, end, line))
    for i, (start, end, line) in enumerate(spans):
        # 每行的结束钳到下一行的开始：之前行尾 +0.15、行首 -0.05，
        # 连续说话时两行会重叠约 0.2 秒，libass 会把两行一起画出来，
        # 看着就是两句一块出。钳掉后严格单行。
        if i + 1 < len(spans):
            end = min(end, spans[i + 1][0])
        if end <= start:
            continue
        text = _strip_punct("".join(w["text"] for w in line))
        if not text:
            continue
        events.append(
            f"Dialogue: 0,{fmt_ass_ts(start)},{fmt_ass_ts(end)},Default,,0,0,0,,"
            + _ass_escape(text))
    with open(ass, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(events) + "\n")
    return ass


def _safe_cut(c, cut_at, shop):
    """硬切点别落在受保护短语（店名、地址）内部：落在里面就挪到
    短语前（短语在开头就挪到短语后），保证它们不被劈开。
    短语比切点还长时没法挪，原样返回。shop 可传单个字符串或列表。"""
    phrases = _protected_list(shop)
    for phrase in phrases:
        if not phrase or len(phrase) > cut_at:
            continue
        j = c.find(phrase)
        while j >= 0:
            if j < cut_at < j + len(phrase):
                if j > 0:
                    return j
                nxt = j + len(phrase)
                return nxt if nxt < len(c) else cut_at
            j = c.find(phrase, j + 1)
    return cut_at


def _chunk_text(text, max_chars, shop=None):
    """把一段文字切成每段不超过 max_chars 字的块（保证字幕只显示一行）：
    先按标点断句，短句累进拼块；单个分句超长时按字硬切。
    shop 是店名：硬切点落在店名内部时挪开，店名不拆。"""
    if len(text) <= max_chars:
        return [text]
    clauses = re.split(r"(?<=[，。；、！？：…—])", text)
    chunks, cur = [], ""
    for c in clauses:
        if not c:
            continue
        if len(cur) + len(c) <= max_chars:
            cur += c
            continue
        if cur:
            chunks.append(cur)
            cur = ""
        while len(c) > max_chars:
            cut_at = _safe_cut(c, max_chars, shop)
            cut, rest = c[:cut_at], c[cut_at:]
            # 别把标点孤零零留在下一块开头：挪到上一块末尾。
            while rest and rest[0] in "，。；、！？：…—":
                cut += rest[0]
                rest = rest[1:]
            chunks.append(cut)
            c = rest
        cur = c
    if cur:
        chunks.append(cur)
    return chunks or [text]


def write_sentence_srt(text, dur, workdir, max_chars=14, shop=None):
    """整句字幕（SRT）：按句子均分时长，Piper 模式的回退方案。
    超长句子按 max_chars 切成多个事件，每行只显示一行。"""
    srt = os.path.join(workdir, "voice.srt")
    sents = [s.strip() for s in re.split(r"(?<=[。！？])", text) if s.strip()]
    total = sum(len(s) for s in sents) or 1
    t, lines = 0.0, []
    n = 1
    for s in sents:
        seg = dur * len(s) / total
        chunks = _chunk_text(s, max_chars, shop=shop)
        ctotal = sum(len(c) for c in chunks) or 1
        ct = t
        for c in chunks:
            cseg = seg * len(c) / ctotal
            shown = _strip_punct(c)
            if shown:
                lines.append(f"{n}\n{fmt_ts(ct)} --> {fmt_ts(ct + cseg)}\n{shown}\n")
                n += 1
            ct += cseg
        t += seg
    with open(srt, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return srt


def sentence_srt_from_words(words, dur, workdir, max_chars=14, shop=None):
    """Edge 有词级时间戳时，整句字幕也按真实时间切（不用均分）。
    每行结束钳到下一行开始，和逐词 ASS 一样避免两行同时在屏上。"""
    srt = os.path.join(workdir, "voice.srt")
    spans = []
    for line in split_word_lines(words, max_chars=max_chars, shop=shop):
        start = max(line[0]["start"] - 0.05, 0.0)
        end = min(line[-1]["end"] + 0.15, dur)
        if end <= start:
            continue
        text = _strip_punct("".join(w["text"] for w in line))
        if not text:
            continue
        spans.append((start, end, text))
    lines = []
    for i, (start, end, text) in enumerate(spans, 1):
        if i < len(spans):
            end = min(end, spans[i][0])
        if end <= start:
            continue
        lines.append(f"{i}\n{fmt_ts(start)} --> {fmt_ts(end)}\n{text}\n")
    with open(srt, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return srt


# ---------- 字幕样式（4 种，不花哨，只换观感） ----------
# ASS 颜色是 &HAABBGGRR：无卡拉 OK，整行都是白色 &H00FFFFFF，
# 靠深描边 + 阴影从画面上托出来，颜色舒服不刺眼。
# 位置：一律放在画面约 3/4 高度处（720x1280，文字中心约 y=960）：
# 底部对齐 Alignment=2，MarginV 是字底到画面底边的距离，按字号微调。
# 字号按参考图（“好家不是样板间”那张）调大：经典就是参考图那样子——
# 大白字、粗描边、无底框，10 个字占约 2/3 屏宽。实测：字号 72 时 10 字
# 占 69% 屏宽，字号 44 时只占 43%（太小）；经典取 68，约 66%，
# 接近参考图和原来 SRT 回退的字号。max_chars 按字宽算过，
# 保证一行 advance 不超过 700px、不溢出画面。
SUB_STYLES = {
    "classic": {"label": "经典", "fontsize": 68, "margin_v": 285,
                "alignment": 2, "border_style": 1, "outline": 3, "shadow": 1,
                "primary": "&H00FFFFFF", "secondary": "&H00FFFFFF",
                "back": "&H00000000", "max_chars": 10},
    "big": {"label": "大字", "fontsize": 76, "margin_v": 280,
            "alignment": 2, "border_style": 1, "outline": 3, "shadow": 1,
            "primary": "&H00FFFFFF", "secondary": "&H00FFFFFF",
            "back": "&H00000000", "max_chars": 9},
    "quote": {"label": "金句", "fontsize": 80, "margin_v": 280,
              "alignment": 2, "border_style": 1, "outline": 3, "shadow": 1,
              "primary": "&H00FFFFFF", "secondary": "&H00FFFFFF",
              "back": "&H00000000", "max_chars": 8},
    "boxed": {"label": "黑底", "fontsize": 68, "margin_v": 285,
              "alignment": 2, "border_style": 3, "outline": 1, "shadow": 1,
              "primary": "&H00FFFFFF", "secondary": "&H00FFFFFF",
              "back": "&H80000000", "max_chars": 10},
}


def resolve_sub_style(choice):
    """auto：每次生成随机选一种；指定样式直接用；非法值也随机。"""
    import random
    if choice in SUB_STYLES:
        return choice
    return random.choice(list(SUB_STYLES))


def _parse_ass_time(s):
    m = re.match(r"(\d+):(\d\d):(\d\d)\.(\d\d)", s.strip())
    if not m:
        return 0.0
    h, mi, se, cs = (int(x) for x in m.groups())
    return h * 3600 + mi * 60 + se + cs / 100.0


def _parse_sub_events(sub):
    """解析字幕文件，返回 [(start, end, raw_text, plain_text)]。
    .ass 保留逐词 karaoke 标签（raw），.srt 的 raw 就是纯文本。"""
    events = []
    try:
        with open(sub, encoding="utf-8") as f:
            content = f.read()
    except OSError:
        return events
    if sub.lower().endswith(".ass"):
        for line in content.splitlines():
            if not line.startswith("Dialogue:"):
                continue
            parts = line.split(",", 9)
            if len(parts) < 10:
                continue
            start = _parse_ass_time(parts[1])
            end = _parse_ass_time(parts[2])
            raw = parts[9]
            plain = re.sub(r"\{[^}]*\}", "", raw)
            events.append((start, end, raw, plain))
    else:
        def _ts(s):
            h, mi, rest = s.split(":")
            se, ms = rest.split(",")
            return int(h) * 3600 + int(mi) * 60 + int(se) + int(ms) / 1000
        for block in re.split(r"\n\s*\n", content.strip()):
            ls = [x for x in block.splitlines() if x.strip()]
            if len(ls) < 3:
                continue
            m = re.match(r"(\d\d:\d\d:\d\d,\d+)\s*-->\s*"
                         r"(\d\d:\d\d:\d\d,\d+)", ls[1])
            if not m:
                continue
            text = "".join(ls[2:])
            events.append((_ts(m.group(1)), _ts(m.group(2)), text, text))
    return events


def sub_line_times(sub):
    """字幕每行的起止时间 [(start, end, plain_text)]，供自动剪辑对齐句子。"""
    return [(s, e, t) for (s, e, _r, t) in _parse_sub_events(sub)]


_QUOTE_KEYS = ("元", "免费", "送", "新店", "开业", "好吃", "便宜", "手艺",
               "老师傅", "舒服", "值得", "试试", "不排队", "明码", "干净")


def pick_quote(text):
    """从一句文案里规则提取金句短语（不编新词）：
    优先含价格/卖点关键词、长度 4–12 字的分句；没有就取第一分句截到 10 字。"""
    clauses = [c.strip() for c in re.split(r"[，。、；！？]", text)
               if c.strip()]
    if not clauses:
        return text[:10]
    for c in clauses:
        if 4 <= len(c) <= 12 and any(k in c for k in _QUOTE_KEYS):
            return c
    for c in clauses:
        if 4 <= len(c) <= 12:
            return c
    return clauses[0][:10]


def _quote_event(raw, plain, start, end, max_chars):
    """金句样式：把一行字幕换成从原文提取的金句短语（只一行，放在 3/4 处）。
    有逐词 {\\k} 标签时，只保留金句覆盖到的词及其高亮，起止时间跟着
    这些词走；没标签时（整句字幕）直接用金句纯文本、原起止时间。
    提不出金句或匹配不上时，回退原句截到单行长度。"""
    q = pick_quote(plain) or plain[:max_chars]
    q = q[:max_chars]
    segs = re.findall(r"\{\\k(\d+)\}([^{]*)", raw)
    if not segs:
        return start, end, _ass_escape(q)
    idx = plain.find(q)
    if idx < 0:
        return start, end, _ass_escape(plain[:max_chars])
    q_end = idx + len(q)
    pos, t = 0, start
    kept, ks, ke = [], None, None
    for kcs, txt in segs:
        k = int(kcs)
        s0, s1 = pos, pos + len(txt)
        seg_start, seg_end = t, t + k / 100.0
        t = seg_end
        pos = s1
        if txt and s1 > idx and s0 < q_end:
            kept.append((k, txt))
            if ks is None:
                ks = seg_start
            ke = seg_end
    if not kept:
        return start, end, _ass_escape(plain[:max_chars])
    raw_q = "".join("{\\k%d}%s" % (k, _ass_escape(x)) for k, x in kept)
    return ks, min(ke, end), raw_q


def restyle_sub(sub, style, workdir, fontname="Noto Sans CJK SC", shop=None):
    """非经典样式时，把字幕重写成带该样式的 .ass（逐词高亮保留）。
    经典样式直接返回原文件（write_plain_ass 已按经典样式写好位置/行长）。
    金句样式：不再叠加中屏大字层，每行只显示提取出的金句短语一行。"""
    if style == "classic":
        return sub
    st = SUB_STYLES[style]
    max_chars = st["max_chars"]
    events = _parse_sub_events(sub)
    if not events:
        return sub
    header = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 720\nPlayResY: 1280\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{fontname},{st['fontsize']},"
        f"{st['primary']},{st['secondary']},&H80000000,{st['back']},"
        f"1,0,0,0,100,100,0,0,{st['border_style']},{st['outline']},{st['shadow']},"
        f"{st['alignment']},10,10,{st['margin_v']},1\n"
    )
    header += (
        "\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n"
    )
    body = []
    for start, end, raw, plain in events:
        if end <= start:
            continue
        if style == "quote":
            qs, qe, qraw = _quote_event(raw, plain, start, end, max_chars)
            if qe > qs:
                body.append(
                    f"Dialogue: 0,{fmt_ass_ts(qs)},{fmt_ass_ts(qe)},"
                    f"Default,,0,0,0,,{qraw}")
            continue
        if "{" not in raw and len(plain) > max_chars:
            # 整句字幕超长：按字数切块，时间按字数比例分
            chunks = _chunk_text(plain, max_chars, shop=shop)
            ctotal = sum(len(c) for c in chunks) or 1
            ct = start
            for c in chunks:
                cseg = (end - start) * len(c) / ctotal
                body.append(
                    f"Dialogue: 0,{fmt_ass_ts(ct)},"
                    f"{fmt_ass_ts(ct + cseg)},Default,,0,0,0,,"
                    f"{_ass_escape(c)}")
                ct += cseg
            continue
        body.append(
            f"Dialogue: 0,{fmt_ass_ts(start)},{fmt_ass_ts(end)},Default,,"
            f"0,0,0,,{raw}")
    out = os.path.join(workdir, f"voice_{style}.ass")
    with open(out, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(body) + "\n")
    return out


# ---------- 视频自动剪辑 ----------
SCENE_THRESHOLD = 0.2    # 场景检测阈值（ffmpeg select 滤镜；实测同类画面硬切
                          # 分数约 0.2–0.3，0.4 会漏切。阈值只影响“贴合”候选
                          # 点，切点本身由句子边界决定，偏低无害）
MIN_SHOT = 0.8          # 单个镜头不短于 0.8 秒
XFADE_DUR = 0.3         # 镜头间淡入淡出时长（不改变总时长）


def detect_scenes(path):
    """ffmpeg 场景检测：返回源视频内的镜头切换点（秒，相对视频开头）。"""
    cmd = [FFMPEG, "-i", rel(path), "-vf",
           f"select='gt(scene,{SCENE_THRESHOLD})',showinfo",
           "-f", "null", "-"]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=BASE,
                       encoding="utf-8", errors="replace")
    cuts = []
    for line in (r.stderr or "").splitlines():
        if "showinfo" not in line:
            continue
        m = re.search(r"pts_time:([0-9.]+)", line)
        if m:
            t = float(m.group(1))
            if t > 0.5:
                cuts.append(round(t, 3))
    return sorted(set(cuts))


def plan_video_shots(src_dur, slot_dur, scene_cuts, sent_bounds):
    """给一段视频素材规划镜头切点（相对格子内的时间，不含 0 和格子末尾）。
    sent_bounds：落在本格子内的句子边界（相对格子，秒）。
    做法：句子边界就近贴到场景切换点（±1.0s 内），贴不到用句子边界；
    切点不够按句子数均分补齐；过短的镜头合并掉（不短于 0.8 秒）。"""
    cuts = []
    for b in sorted(sent_bounds):
        if b <= MIN_SHOT or b >= slot_dur - MIN_SHOT:
            continue
        near = [c for c in scene_cuts if abs(c - b) <= 1.0]
        cuts.append(min(near, key=lambda c: abs(c - b)) if near else b)
    cuts = sorted(set(round(c, 3) for c in cuts))
    # 去掉会产生过短镜头的切点
    kept = []
    for c in cuts:
        prev = kept[-1] if kept else 0.0
        if c - prev >= MIN_SHOT and slot_dur - c >= MIN_SHOT:
            kept.append(c)
    cuts = kept
    # 目标镜头数 = 本格子内的句子数；不够就从最长一段中间均分补齐
    n_target = max(1, len([b for b in sent_bounds
                           if 0 < b < slot_dur]) + 1)
    while len(cuts) + 1 < n_target:
        pts = [0.0] + cuts + [slot_dur]
        gaps = [(pts[k + 1] - pts[k], k) for k in range(len(pts) - 1)]
        longest, k = max(gaps)
        if longest < 2 * MIN_SHOT:
            break
        mid = round((pts[k] + pts[k + 1]) / 2, 3)
        cuts = sorted(cuts + [mid])
    return cuts


def _video_shot_filter(idx, src_start, enc_dur, direction):
    """一个视频镜头的滤镜：截取源片段 + 缓慢推镜（方向轮换）。
    先放大到 864x1536，再用 crop 窗口缓慢移动/缩放实现运镜。"""
    frames = max(int(round(enc_dur * 30)), 1)
    n = f"n/{frames}"
    if direction == "in":      # 推近：窗口从 792x1408 缩到 720x1280
        crop = (f"w='792-72*{n}':h='1408-128*{n}':"
                "x='(in_w-out_w)/2':y='(in_h-out_h)/2'")
    elif direction == "out":   # 拉远：窗口从 720x1280 放到 792x1408
        crop = (f"w='720+72*{n}':h='1280+128*{n}':"
                "x='(in_w-out_w)/2':y='(in_h-out_h)/2'")
    elif direction == "left":  # 左移
        crop = (f"w=792:h=1408:x='72-72*{n}':y='(in_h-out_h)/2'")
    else:                      # 右移
        crop = (f"w=792:h=1408:x='72*{n}':y='(in_h-out_h)/2'")
    return (f"[{idx}:v]trim=start={src_start:.3f}:"
            f"end={src_start + enc_dur:.3f},setpts=PTS-STARTPTS,"
            f"scale=864:1536:force_original_aspect_ratio=increase,"
            f"crop={crop},scale={W}:{H},fps=30,setsar=1")


# ---------- 画面按文案自动匹配 ----------
# 流程：镜头切好后，每段素材中间抽一帧小图；配了豆包 key 时，
# 用同一个接入点调 doubao-seed-2-1-pro 识图打标签（物品/场所/动作），
# 再按关键词重叠把镜头配给提到它的那句口播；没配 key / 识图失败时，
# 画面保持今天的顺序播，不多一次调用、不报错。
VISION_PROMPT = (
    "请用中文列出这张画面里看得见的具体事物：物品、场所、动作，"
    "每项 2-4 个字，只输出关键词，用顿号分隔，不要解释，最多 8 个。"
)
VISION_TIMEOUT = 30       # 单张识图超时（秒）
VISION_WORKERS = 4        # 并行识图数


def _clean_tag(t):
    return re.sub(r"[\s,，。；、！？：\"'()（）【】\[\]]+", "", t or "")


def _parse_tags(text):
    """把识图返回的关键词切成列表（顿号/逗号/换行分隔，每项 1–8 字）。"""
    if not text:
        return []
    tags = []
    for p in re.split(r"[、，,；;\n\r]+", text):
        t = _clean_tag(p)
        if 1 <= len(t) <= 8 and t not in tags:
            tags.append(t)
    return tags[:8]


def vision_tags_for_image(key, endpoint, jpg_path):
    """调豆包视觉（doubao-seed-2-1-pro，同一接入点）识别一张帧图的关键词。
    失败返回 None：调用方回退顺序，不让识图失败弄坏生成。"""
    try:
        with open(jpg_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
    except OSError as e:
        print(f"识图：读帧图失败（{e}），该镜头不打标签", flush=True)
        return None
    try:
        text = doubao_chat(key, endpoint, [{
            "role": "user",
            "content": [
                {"type": "text", "text": VISION_PROMPT},
                {"type": "image_url", "image_url": {
                    "url": f"data:image/jpeg;base64,{b64}"}},
            ],
        }], max_tokens=120)
    except Exception as e:
        print(f"识图：豆包调用失败（{e}），该镜头不打标签", flush=True)
        return None
    tags = _parse_tags(text)
    if not tags:
        print(f"识图：返回无法解析（{str(text)[:60]}），该镜头不打标签",
              flush=True)
        return None
    return tags


def collect_visual_tags(media, workdir):
    """写文案前先看素材：每段素材抽一张代表帧（照片取原图，视频取
    约 1/3 处），识图打标签，汇总去重后返回（最多 12 个）。
    没配豆包 key 或识图失败时返回 []，文案照常写，不阻塞生成。
    这样文案写的时候就知道画面里有什么，句子能对上画面。"""
    key, endpoint = load_doubao()
    if not key or not endpoint or not media:
        return []
    frames = []
    for i, path in enumerate(media):
        ext = os.path.splitext(path)[1].lower()
        mid = 0.0
        if ext in VIDEO_EXTS:
            try:
                d = probe_duration(path) or 0
                mid = d * 0.3 if d > 0 else 0.0
            except Exception:
                mid = 0.0
        f = extract_shot_frame(path, mid, workdir, f"copy_{i:02d}.jpg")
        if f:
            frames.append(f)
    if not frames:
        return []
    tags = []
    try:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=4) as ex:
            results = list(ex.map(
                lambda f: vision_tags_for_image(key, endpoint, f), frames))
    except Exception as e:
        print(f"识图（文案用）：并行调用失败（{e}），不用画面标签", flush=True)
        return []
    for r in results:
        for t in (r or []):
            if t not in tags:
                tags.append(t)
    return tags[:12]


def extract_shot_frame(media_path, shot_mid, workdir, name):
    """从一段素材的 shot_mid（秒，素材内时间）抽一帧 480 宽小图供识图。
    照片直接取原图；视频先对源时长取余（素材循环播时切点可能超出一轮）。
    失败返回 None。"""
    frames_dir = os.path.join(workdir, "frames")
    os.makedirs(frames_dir, exist_ok=True)
    out = os.path.join(frames_dir, name)
    ext = os.path.splitext(media_path)[1].lower()
    ss = []
    if ext in VIDEO_EXTS:
        try:
            src_dur = probe_duration(media_path) or 0
        except Exception:
            src_dur = 0
        t = shot_mid % src_dur if src_dur > 0 else shot_mid
        if src_dur > 0:
            t = min(max(t, 0.05), src_dur - 0.05)
        ss = ["-ss", f"{t:.3f}"]
    r = subprocess.run(
        [FFMPEG, "-y", *ss, "-i", rel(media_path), "-frames:v", "1",
         "-vf", "scale=480:-1", "-q:v", "5", rel(out)],
        capture_output=True, text=True, cwd=BASE,
        encoding="utf-8", errors="replace")
    if r.returncode != 0 or not os.path.exists(out):
        return None
    return out


def _match_score(tags, text):
    """一句口播与一组标签的重叠分：标签原文出现在句子里算分，
    3 字以上标签算 2 分（更具体，误撞更少）。"""
    score = 0
    for t in tags or []:
        if t and t in text:
            score += 2 if len(t) >= 3 else 1
    return score


def match_shots(segments, sentences, tags_list):
    """按文案重排镜头：每个时间格子（位置、时长不变）只换播哪段素材。
    第一遍先把能配上关键词的格子配好（关键句优先，不被前面的
    无关键词格子把合适的镜头占走）；第二遍剩下的格子按原顺序补
    未用的镜头。保证每个格子都有画面、每个镜头只用一次。
    返回 (新 segments, 配上画面的格子数, 明细)。
    明细：[(格子序号, 句子文本, 标签, 是否配上)]。"""
    n = len(segments)
    if n == 0:
        return segments, 0, []
    # 格子时间区间
    starts, t = [], 0.0
    for (_k, _i, disp, _s, _d) in segments:
        starts.append(t)
        t += disp
    ends = [starts[j] + segments[j][2] for j in range(n)]

    def slot_text(j):
        parts = []
        for (s, e, text) in sentences:
            if s < ends[j] and e > starts[j]:
                parts.append(text)
        return "".join(parts)

    texts = [slot_text(j) for j in range(n)]
    used = [False] * n
    order = [None] * n  # order[j] = 原镜头序号，播在第 j 个格子
    for j in range(n):
        best, best_score = -1, 0
        for i in range(n):
            if used[i]:
                continue
            sc = _match_score(tags_list[i], texts[j])
            if sc > best_score:
                best, best_score = i, sc
        if best >= 0:
            used[best] = True
            order[j] = best
    for j in range(n):
        if order[j] is None:
            order[j] = next(i for i in range(n) if not used[i])
            used[order[j]] = True
    details = [(j, texts[j], list(tags_list[order[j]] or []),
                _match_score(tags_list[order[j]], texts[j]) > 0)
               for j in range(n)]
    matched = sum(1 for (_j, _t, _g, m) in details if m)
    new_segments = []
    for j, i in enumerate(order):
        kind, midx, _disp, src_start, direction = segments[i]
        new_segments.append((kind, midx, segments[j][2], src_start,
                             direction))
    return new_segments, matched, details


def apply_scene_matching(media, segments, sentences, workdir):
    """画面按文案匹配：抽帧 → 识图打标签 → 按关键词重排镜头。
    返回 (match_info, segments)。
    没配 key、没有字幕句子、只有一个镜头时直接顺序，不调用识图。"""
    info = {"mode": "sequential", "tagged": 0, "total": len(segments),
            "matched": 0, "reason": "", "details": []}
    if len(segments) <= 1 or not sentences:
        print("画面匹配：顺序播放（镜头只有一段，无需匹配）", flush=True)
        return info, segments
    key, endpoint = load_doubao()
    if not key or not endpoint:
        info["reason"] = "未配豆包 key"
        print("画面匹配：顺序播放（未配豆包 key）", flush=True)
        return info, segments
    # 抽帧：每段素材中间抽一张小图
    frames = []
    for j, (kind, midx, disp, src_start, _d) in enumerate(segments):
        mid = src_start + disp / 2 if kind == "video" else 0.0
        frames.append(extract_shot_frame(media[midx], mid, workdir,
                                         f"shot_{j:02d}.jpg"))
    if not any(frames):
        info["reason"] = "抽帧失败"
        print("画面匹配：顺序播放（抽帧失败）", flush=True)
        return info, segments
    # 识图：并行调豆包视觉，单张失败只丢该张标签
    from concurrent.futures import ThreadPoolExecutor
    tags_list = [None] * len(segments)
    with ThreadPoolExecutor(max_workers=VISION_WORKERS) as ex:
        futs = {ex.submit(vision_tags_for_image, key, endpoint, f): j
                for j, f in enumerate(frames) if f}
        for fut, j in futs.items():
            try:
                tags_list[j] = fut.result()
            except Exception as e:
                print(f"识图：第 {j + 1} 个镜头失败（{e}）", flush=True)
                tags_list[j] = None
    n_tagged = sum(1 for t in tags_list if t)
    if n_tagged == 0:
        info["reason"] = "识图失败"
        print("画面匹配：顺序播放（识图失败，已回退）", flush=True)
        return info, segments
    new_segments, matched, details = match_shots(segments, sentences,
                                                 tags_list)
    info.update(mode="vision", tagged=n_tagged, matched=matched,
                details=[{"slot": j + 1, "sentence": text[:40],
                          "tags": tags, "matched": m}
                         for (j, text, tags, m) in details])
    print(f"画面匹配：豆包识图（{n_tagged}/{len(segments)} 个镜头"
          f"打上标签，{matched} 句配上画面）", flush=True)
    for (j, text, tags, m) in details:
        if m:
            short = text[:12] + ("…" if len(text) > 12 else "")
            print(f"画面匹配：第 {j + 1} 个镜头 “{short}” → "
                  f"{'、'.join(tags)}", flush=True)
    return info, new_segments


def piper_tts(text, voice, speed, workdir):
    """Piper 离线配音。候选后端按顺序试，全部失败才报错（不静默出无声视频）。
    返回 (wav, 时长)。"""
    wav = os.path.join(workdir, "voice.wav")
    model = os.path.join(BASE, "models", f"zh_CN-{voice}-medium.onnx")
    if not os.path.exists(model):
        model = os.path.join(BASE, "models", "zh_CN-huayan-medium.onnx")
    length_scale = 1.0 / max(float(speed), 0.1)
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    if ESPEAK_DATA_DIR:
        env["ESPEAK_DATA_PATH"] = ESPEAK_DATA_DIR
    hf_home = os.path.join(BASE, ".hf-cache")
    if os.path.isdir(hf_home):
        env["HF_HOME"] = hf_home
    errors = []
    for label, cmd in piper_backends(voice):
        if os.path.exists(wav):
            os.remove(wav)
        p = subprocess.run(
            cmd + ["-m", rel(model), "-f", rel(wav),
                   "--length-scale", f"{length_scale:.3f}"],
            input=text.encode("utf-8"), capture_output=True,
            cwd=BASE, env=env)
        if p.returncode != 0:
            err = p.stderr.decode("utf-8", "replace")[-800:]
            errors.append(f"[{label}] 退出码 {p.returncode}：{err}")
            print(f"Piper 后端 {label} 失败，换下一个试", flush=True)
            continue
        ok, why = wav_has_audio(wav)
        if not ok:
            errors.append(f"[{label}] 配音文件{why}")
            print(f"Piper 后端 {label} 出了无声文件，换下一个试", flush=True)
            continue
        print(f"Piper 配音成功（{label}，{why}）", flush=True)
        return wav, probe_duration(wav)
    hint = ""
    joined = "\n".join(errors)
    if "espeak" in joined.lower() or "phontab" in joined.lower():
        hint = (f"espeak 数据目录已定位：{ESPEAK_DATA_DIR}。"
                if ESPEAK_DATA_DIR else
                "没找到 espeak-ng-data（bin\\piper\\espeak-ng-data 或 "
                "piper_tts 自带数据）。")
        hint += "请确认 bin 文件夹完整，或重装 v3 完整包。"
    else:
        hint = "请把完整报错（run.log / 自检日志.txt）发回来定位。"
    raise RuntimeError(
        "Piper 配音失败（全部后端都试过）：\n" + joined + f"\n{hint}")


def tts(text, voice, speed, workdir, word_subs="auto", max_chars=14,
        sub_font="sans", shop=None, address=None):
    """配音总入口。返回 (wav, 字幕路径, 时长, info)。
    优先级：CosyVoice（已配 key 时）→ Edge → Piper；任一环节失败都
    自动回退下一后端，并在 info['note'] 写明实际用的后端/音色，不静默。
    max_chars：字幕单行最长字数（按字幕样式定），写字幕时就按它切行。
    断句：所有后端共用——文案先拆成 ≤15 字短句再送配音，念出来有停顿。
    shop、address：店名和地址，字幕断行时都不可拆（拼成一个词单元）。"""
    protected = [s for s in (shop, address) if s]
    info = {"backend": "piper", "voice": voice, "note": ""}
    notes = []  # 前面后端失败的原因，成功时一并写进结果页，不静默。
    # 断句优化：长句拆短（只加标点、不改词），所有后端都受益。
    # 短句放宽到 20 字，停顿跟着标点走（build_ssml 里句末 300ms、
    # 句中 150ms），念出来更像人说话，不是一字一顿报数。
    plain = "".join(split_short_sentences(text, max_chars=20))
    if is_cosy_voice(voice):
        try:
            wav, words, dur = cosyvoice_tts(plain, voice, speed, workdir)
            info.update(backend="cosyvoice", voice=voice)
            label = cosy_voice_label(voice)
            if words and word_subs != "off":
                sub = write_plain_ass(words, dur, workdir, None,
                                     max_chars=max_chars,
                                     fontname=resolve_sub_font(sub_font),
                                     shop=protected)
                base = f"CosyVoice 配音（{label}），字幕"
            elif words:
                sub = sentence_srt_from_words(words, dur, workdir,
                                              max_chars=max_chars, shop=protected)
                base = f"CosyVoice 配音（{label}），整句字幕"
            else:
                sub = write_sentence_srt(plain, dur, workdir,
                                         max_chars=max_chars, shop=protected)
                base = (f"CosyVoice 配音（{label}），"
                        "词级时间戳缺失，改用整句字幕")
            info["note"] = "；".join(notes + [base]) if notes else base
            wav = normalize_voice_loudness(wav, workdir)
            return wav, sub, dur, info
        except Exception as e:
            notes.append(f"CosyVoice 配音失败（{e}），已回退 Edge 在线音色")
            info["fallback_reason"] = str(e)
            print(notes[-1], flush=True)
            voice = "zh-CN-XiaoxiaoNeural"  # 备用：Edge 在线音色（失败再回退 Piper）
    if voice in EDGE_VOICES:
        try:
            wav, words, dur = edge_tts(plain, voice, speed, workdir)
            info.update(backend="edge", voice=voice)
            if words and word_subs != "off":
                sub = write_plain_ass(words, dur, workdir, None,
                                     max_chars=max_chars,
                                     fontname=resolve_sub_font(sub_font),
                                     shop=protected)
                base = "Edge 配音，字幕"
            elif words:
                sub = sentence_srt_from_words(words, dur, workdir,
                                              max_chars=max_chars, shop=protected)
                base = "Edge 配音，整句字幕（按词级时间切句）"
            else:
                # 有音频、没词级时间戳：音频照用，字幕改整句，不回退 Piper。
                sub = write_sentence_srt(plain, dur, workdir,
                                         max_chars=max_chars, shop=protected)
                base = "Edge 配音成功，词级时间戳缺失，改用整句字幕"
            info["note"] = "；".join(notes + [base]) if notes else base
            wav = normalize_voice_loudness(wav, workdir)
            return wav, sub, dur, info
        except Exception as e:
            notes.append(f"Edge 配音失败（{e}），已回退 Piper 离线音色")
            info["fallback_reason"] = str(e)
            print(notes[-1], flush=True)
            voice = "huayan"
    # Piper 失败直接抛错：不要出一条无声成片，调用方会把原因写进日志/页面。
    wav, dur = piper_tts(plain, voice, speed, workdir)
    sub = write_sentence_srt(plain, dur, workdir, max_chars=max_chars,
                             shop=protected)
    info.update(backend="piper", voice=voice)
    base = "Piper 离线配音，整句字幕"
    info["note"] = "；".join(notes + [base]) if notes else base
    wav = normalize_voice_loudness(wav, workdir)
    return wav, sub, dur, info


# ---------- BGM ----------
def pick_bgm(style, dur, workdir, industry=None):
    """按情绪挑一首 BGM：同情绪下每次随机换一首，不再总放第一首。
    style 是 auto 时按行业→情绪映射表挑（不调豆包；要豆包挑用
    pick_bgm_auto，素材库主流程就是这么走的）。"""
    if style == "auto":
        mood_map = {"餐饮": "warm", "理发": "lively", "服装": "romantic",
                    "建材": "grand", "汽修": "grand", "娱乐": "lively"}
        style = mood_map.get((industry or "").split("/")[0], "light")
    bgm_dir = os.path.join(BASE, "bgm")
    cands = []
    if os.path.isdir(bgm_dir):
        cands = sorted(f for f in os.listdir(bgm_dir)
                       if f.startswith(style + "_")
                       and f.lower().endswith((".mp3", ".wav", ".m4a")))
    if cands:
        import random
        src = os.path.join(bgm_dir, random.choice(cands))
        out = os.path.join(workdir, "bgm.wav")
        run([FFMPEG, "-y", "-stream_loop", "-1", "-i", rel(src),
             "-t", f"{dur:.2f}",
             "-af", f"afade=t=out:st={max(dur-1.5,0):.2f}:d=1.5,volume=0.5",
             "-ar", "44100", rel(out)])
        return out
    return synth_bgm(style, dur, workdir)


def synth_bgm(style, dur, workdir):
    """无曲库时的合成垫音兜底，按风格换和弦走向/节奏。"""
    progressions = {
        "light": [(261.63, 329.63, 392.00), (196.00, 246.94, 392.00),
                  (220.00, 261.63, 329.63), (174.61, 220.00, 349.23)],
        "calm": [(220.00, 261.63, 329.63), (174.61, 220.00, 349.23),
                 (196.00, 246.94, 392.00), (164.81, 220.00, 329.63)],
        "lively": [(293.66, 369.99, 440.00), (246.94, 293.66, 440.00),
                   (220.00, 277.18, 440.00), (196.00, 246.94, 392.00)],
        "warm": [(261.63, 329.63, 392.00), (220.00, 277.18, 329.63),
                 (196.00, 246.94, 329.63), (220.00, 261.63, 392.00)],
        "grand": [(196.00, 246.94, 293.66), (174.61, 220.00, 261.63),
                  (146.83, 196.00, 246.94), (164.81, 207.65, 246.94)],
        "romantic": [(246.94, 293.66, 369.99), (220.00, 277.18, 329.63),
                     (196.00, 246.94, 293.66), (220.00, 261.63, 329.63)],
    }
    chords = progressions.get(style, progressions["light"])
    bgm = os.path.join(workdir, "bgm.wav")
    inputs, parts = [], []
    for i, ch in enumerate(chords):
        for f in ch:
            inputs += ["-f", "lavfi", "-t", "2", "-i",
                       f"sine=frequency={f}:sample_rate=44100"]
    for c in range(len(chords)):
        idx = "".join(f"[{c*3+j}:a]" for j in range(3))
        parts.append(f"{idx}amix=inputs=3:duration=first:normalize=0[ch{c}]")
    chain = ";".join(parts) + ";" + "".join(
        f"[ch{c}]" for c in range(len(chords))) + \
        f"concat=n={len(chords)}:v=0:a=1,aloop=loop=-1:size=352800," \
        f"atrim=0:{dur},afade=t=out:st={max(dur-1.5,0)}:d=1.5,volume=0.5[bgm]"
    run([FFMPEG, "-y", *inputs, "-filter_complex", chain,
         "-map", "[bgm]", rel(bgm)])
    return bgm


# ---------- 合成 ----------
VIDEO_EXTS = (".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")


def drawtext_filter(text_file, y, fontsize, color, box_color, workdir, name,
                    box=True, box_opacity=0.85, align="center", x_margin=28,
                    borderw=0, bordercolor="0x000000",
                    shadowcolor=None, shadowx=2, shadowy=2,
                    fontfile=None):
    """drawtext：文字写进文件（中文不怕转义）。
    box=True 时画底框（box_opacity 是不透明度，0.45 是半透明毛玻璃感）；
    box=False 时无底框，靠 borderw 描边 + shadow 阴影把字从画面上托出来。
    align="left" 时居左（x=x_margin），默认居中。"""
    tf = os.path.join(workdir, name)
    with open(tf, "w", encoding="utf-8") as f:
        f.write(text_file)
    ff = fontfile or FONT_FILE
    x = "(w-text_w)/2" if align == "center" else str(x_margin)
    s = (f"drawtext=fontfile='{rel(ff)}':textfile='{rel(tf)}':"
         f"fontsize={fontsize}:fontcolor={color}:")
    if box:
        s += f"box=1:boxcolor={box_color}@{box_opacity}:boxborderw=12:"
    if borderw:
        s += f"borderw={borderw}:bordercolor={bordercolor}:"
    if shadowcolor:
        s += (f"shadowcolor={shadowcolor}:shadowx={shadowx}:"
              f"shadowy={shadowy}:")
    s += f"x={x}:y={y}"
    return s


def assemble(media, voice_wav, sub, bgm, dur, out, workdir,
             shop, price, industry, sentences=None, sub_style="classic",
             bgm_volume=0.5, hook_title=None, sub_font="sans",
             address=""):
    """合成画面。
    一段素材就是一个镜头：视频连续播完一个运镜（推近/拉远/左移/
    右移轮换），不按句子切成几段再拼回去；照片保持原有 zoompan 推镜。
    不同素材之间 0.3s 淡入淡出转场；同一段视频里连着的两段才硬切。
    字幕样式：classic 直接用原字幕；其余样式重写成带样式的 .ass。
    bgm_volume 是混音时 BGM 的音量（配音版默认 0.5，页面滑条 0–100%；
    纯音乐版传 1.0，让音乐顶上去）。
    hook_title 是顶部钩子标题（1–2 行）：第一行抓眼球，第二行点好处，
    每行两段颜色交叉——第一行前半主色、后半另一行色，第二行反过来
    （淡黄方案：第一行前半淡黄、后半白，第二行前半白、后半淡黄）；
    字色只留黑/白/淡黄/灰四种、配色每次随机；不传则沿用老样子
    “店名 · 行业标签”单行条。行内两段色用两次 drawtext 实现
    （中文等宽 1em，行宽 = 字数 × 字号，位置算得准），不用 PIL，
    Windows 便携 Python 没装 Pillow 也能跑。
    sub_font 是字幕字体（sans 黑体 / serif 宋体 / kuaile 快乐体），
    字体文件没装时自动回退黑体。
    画面柔和：淡入淡出链后加一层轻调色（降对比、提亮、饱和稍加、
    极轻微柔焦），去手机直出的生硬感；标题和字幕后加，不受影响。"""
    ind = INDUSTRIES.get(industry, INDUSTRIES[DEFAULT_INDUSTRY])
    colors = ind["colors"]
    sub_fontname = resolve_sub_font(sub_font)
    sub = restyle_sub(sub, sub_style, workdir, fontname=sub_fontname,
                      shop=[s for s in (shop, address) if s])
    per = dur / len(media)
    # 句子统一成 (start, end, text)：老调用只传 (start, end) 时文本为空，
    # 匹配不到关键词就按原顺序播，不报错。
    sentences = [(s[0], s[1], s[2] if len(s) > 2 else "")
                 for s in (sentences or [])]
    # ---- 规划镜头：一段素材就是一个镜头，不切。
    # 一个视频按句子切成几段再拼回去，每段运镜方向还不一样（推近/
    # 拉远/左移/右移轮换），切点处画面一跳一跳的，看着就是“中断”、
    # 不连贯。整段连续播、一个运镜到底，才自然丝滑。
    # 不同素材之间用 0.3s 淡入淡出转场（不同画面叠化是正常转场，
    # 不像同一画面叠自己那样出重影）。
    segments = []
    dirs = ["in", "out", "left", "right"]
    di = 0
    for i, path in enumerate(media):
        ext = os.path.splitext(path)[1].lower()
        segments.append((("video" if ext in VIDEO_EXTS else "photo"),
                         i, per, 0.0, dirs[di % 4]))
        di += 1
    print(f"自动剪辑：{len(media)} 段素材 -> {len(segments)} 个镜头 "
          f"（视频 {sum(1 for s in segments if s[0] == 'video')} 个，"
          f"照片 {sum(1 for s in segments if s[0] == 'photo')} 个）",
          flush=True)
    # 画面按文案匹配（有 key 时识图打标签重排镜头；否则顺序不变），
    # 结果写进 workdir/match_info.json 供网页端在结果页明示。
    match_info, segments = apply_scene_matching(
        media, segments, sentences, workdir)
    with open(os.path.join(workdir, "match_info.json"), "w",
              encoding="utf-8") as f:
        json.dump(match_info, f, ensure_ascii=False)
    # ---- 渲染每段（非最后一段多编一点，供淡入淡出重叠用，总时长不变）
    # 过渡方式：不同素材之间用 0.3s 淡入淡出，转场自然丝滑；
    # 只有同一段视频里连着的两段（后段起点 = 前段起点 + 时长）
    # 才用硬切（0.05s），避免同一画面叠自己出重影。现在一段视频
    # 就是一个镜头，同源连着的情况基本不会出现，留作兜底。
    m = len(segments)
    HARD_XFADE = 0.05

    # 转场方式：每次随机换一种，别每条都一个淡入淡出。都是自然耐看的，
    # 不用花哨的：fade 叠化、wipe 左右推、slide 左右滑、smooth 柔和滑、
    # fadeblack 过黑、circleopen 圆圈展开、hblur 横向模糊过渡。
    # fade 出现两次，权重高一点，出现得更常。
    TRANSITIONS = ["fade", "fade", "wipeleft", "wiperight",
                   "slideleft", "slideright", "smoothleft",
                   "smoothright", "fadeblack", "circleopen", "hblur"]

    def _trans(j):
        """第 j 段到第 j+1 段的过渡：(时长, 方式)。
        不同素材之间 0.3s、随机一种转场；同一段视频里连着的两段
        才用硬切（0.05s 叠化），避免同一画面叠自己出重影。"""
        if j + 1 >= m:
            return (0.0, "fade")
        k0, i0, d0, s0, _ = segments[j]
        k1, i1, _d1, s1, _ = segments[j + 1]
        if k0 == "video" and k1 == "video" and i0 == i1:
            if abs(s1 - (s0 + d0)) <= 0.05:
                return (HARD_XFADE, "fade")
        return (XFADE_DUR, random.choice(TRANSITIONS))

    trans = [_trans(j) for j in range(m - 1)]
    if trans:
        print("转场：" + "、".join(
            f"{i + 1}→{i + 2} {name}" for i, (_d, name) in enumerate(trans)),
            flush=True)
    inputs = []
    for path in media:
        ext = os.path.splitext(path)[1].lower()
        if ext in VIDEO_EXTS:
            inputs += ["-stream_loop", "-1", "-i", rel(path)]
        else:
            inputs += ["-i", rel(path)]
    filters = []
    for j, (kind, idx, disp, src_start, _d) in enumerate(segments):
        enc = disp + (trans[j][0] if j < m - 1 else 0.0)
        if kind == "video":
            filters.append(
                _video_shot_filter(idx, src_start, enc, _d) + f"[v{j}]")
        else:
            frames = max(int(round(enc * 30)), 1)
            filters.append(
                f"[{idx}:v]scale={W}:{H}:force_original_aspect_ratio=increase,"
                f"crop={W}:{H},zoompan=z='min(1+0.0012*on,1.12)':d={frames}:"
                f"s={W}x{H}:fps=30,setsar=1[v{j}]")
    # ---- 镜头间过渡（xfade），过渡点 = 前面各段显示时长之和
    parts = list(filters)
    cur = "v0"
    cum = segments[0][2]
    for j in range(1, m):
        nxt = f"x{j}"
        tdur, tname = trans[j - 1]
        parts.append(f"[{cur}][v{j}]xfade=transition={tname}:"
                     f"duration={tdur:.2f}:offset={cum:.3f}[{nxt}]")
        cur = nxt
        cum += segments[j][2]
    vchain = ";".join(parts) + f";[{cur}]"
    # 画面柔和一点：对比稍降、亮度稍提、饱和度稍加，再极轻微柔焦，
    # 去掉手机直出的生硬数码感，看着舒服些；只作用于画面本身，
    # 顶部钩子标题、价格条和字幕都是后加的，不受影响。
    vchain += ("eq=contrast=0.95:brightness=0.02:saturation=1.05,"
               "gblur=sigma=0.6[soft];[soft]")
    cur = "soft"
    # 顶部钩子标题：两行，第一行抓眼球，第二行点好处。字号比原来大一圈，
    # 按行长自适应（行越长字越小，保证不溢出）；对齐（居中/居左）、底框
    # （半透明毛玻璃/无底框描边）和配色（鲜艳色或黑白，不用棕黄）每次
    # 随机换，免得每条都一个样；有衬线字体文件时用衬线（更像参考图的
    # 高级感），没有就用黑体。选中的样式写进 hook_style.json，页面明示。
    if hook_title:
        # 顶部钩子不要标点、不要斜杠：两行都只留文字（“茉莉开花 /
        # 好看更好吃”这种样式），标点和 / 都去掉再画，AI、模板、
        # 自定义三种来源都一样。
        hook_title = [_strip_punct(h).strip() for h in hook_title]
        hook_title = [h for h in hook_title if h]
        if not hook_title:
            hook_title = None
    if hook_title:
        align = random.choice(["center", "left"])
        bg = random.choice(["glass", "naked"])
        scheme = random.choice(HOOK_SCHEMES)
        # 钩子字体每次随机换，只用整齐醒目的：黑体、宋体、小薇、
        # 黄油体、得意黑（5 种）。毛笔/行书做标题太乱，2026-12-13
        # dragon 要求去掉。没装的自动跳过，只用装了的，保证不报错。
        hook_fonts = [(FONT_FILE, "sans")]
        if os.path.exists(SERIF_FONT_FILE):
            hook_fonts.append((SERIF_FONT_FILE, "serif"))
        if os.path.exists(XIAOWEI_FONT_FILE):
            hook_fonts.append((XIAOWEI_FONT_FILE, "xiaowei"))
        if os.path.exists(HUANGYOU_FONT_FILE):
            hook_fonts.append((HUANGYOU_FONT_FILE, "huangyou"))
        if os.path.exists(DEYI_FONT_FILE):
            hook_fonts.append((DEYI_FONT_FILE, "deyi"))
        hook_font, hook_font_label = random.choice(hook_fonts)
        # 行内两段色：每行画两次 drawtext（前半一个色，后半另一个色）。
        # 中文字符等宽 1em，行宽 = 字数 × 字号，位置算得准，不用 PIL
        #（Windows 便携 Python 没装 Pillow，import PIL 会直接报错）。
        # 玻璃底框：先画一个 drawbox 盖住整行，再贴两段字；
        # 无底框：两段字描边+阴影。
        y1 = 48
        fs1 = max(34, min(68, 680 // max(len(hook_title[0]), 1)))
        box_h = 24 if bg == "glass" else 0
        l1, b1 = scheme["l1"], scheme["b1"]
        l2, b2 = scheme["l2"], scheme["b2"]

        def _hook_line(line, y, fs, c_first, c_second, box_color, tag):
            """画一行两段色：前半 c_first，后半 c_second。
            注意 vchain 的接法：vchain 末尾如果是“;[soft]”（没有结尾
            分号），下一个滤镜不写 [cur] 前缀，直接跟在 [soft] 后面；
            如果末尾是“[vt];”（有结尾分号），就要写 [cur] 前缀，
            否则滤镜拿不到输入。按末尾有没有分号来判断，最稳。"""
            nonlocal vchain, cur
            n = len(line)
            half = (n + 1) // 2
            part_a, part_b = line[:half], line[half:]
            total_w = n * fs
            x0 = (W - total_w) // 2 if align == "center" else 28

            def _append(filt):
                nonlocal vchain, cur
                if vchain.endswith(";"):
                    vchain += f"[{cur}]{filt}[vt];"
                else:
                    vchain += f"{filt}[vt];"
                cur = "vt"

            if bg == "glass":
                _append(f"drawbox=x={x0 - 12}:y={y - 12}:"
                        f"w={total_w + 24}:h={fs + 24}:"
                        f"color={box_color}@0.45:t=fill")
            for part, color, xa, suffix in (
                    (part_a, c_first, x0, "a"),
                    (part_b, c_second, x0 + half * fs, "b")):
                if not part:
                    continue
                # 无底框时描边要和字色反色才看得清：黑字配白边，其他配黑边。
                border = ("0xFFFFFF" if color == "0x1A1A1A"
                          else "0x000000")
                kw = dict(box=False, align="left", x_margin=xa,
                          fontfile=hook_font)
                if bg != "glass":
                    kw.update(borderw=4, bordercolor=border,
                              shadowcolor="0x000000")
                _append(drawtext_filter(part, y, fs, color, box_color,
                                        workdir, f"hook_{tag}{suffix}.txt",
                                        **kw))

        _hook_line(hook_title[0], y1, fs1, l1, l2, b1, "1")
        if len(hook_title) > 1:
            y2 = y1 + fs1 + box_h + 16
            fs2 = max(30, min(56, 680 // max(len(hook_title[1]), 1)))
            _hook_line(hook_title[1], y2, fs2, l2, l1, b2, "2")
        with open(os.path.join(workdir, "hook_style.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"align": align, "bg": bg, "scheme": scheme["label"],
                       "font": hook_font_label,
                       "label": ("居左" if align == "left" else "居中")
                                + " · "
                                + ("半透明底" if bg == "glass" else "无底框")
                                + " · " + scheme["label"]},
                      f, ensure_ascii=False)
    else:
        title_text = f"{shop} · {ind['tagline']}"
        vchain += f"{drawtext_filter(title_text, 36, 34, 'white', colors['title'], workdir, 'title.txt')}[vt];"
        cur = "vt"
    if price:
        # 价格条放在字幕下方（字幕底约 y=1000），避免和 3/4 处的字幕重叠。
        vchain += (f"[{cur}]{drawtext_filter(price, 'h-190', 36, 'white', colors['price'], workdir, 'price.txt')}[vp];")
        cur = "vp"
    # 字幕：经典样式沿用原来的 force_style（.ass 卡拉OK / .srt 白色），
    # 位置改到画面约 3/4 高度处。注意 .ass 和 .srt 的坐标空间不一样：
    # .ass 自带 PlayRes 720x1280，MarginV=300 就是画面 3/4 处；
    # .srt 没有 PlayRes，libass 默认按 384x288 算再放大到 1280，
    # MarginV=300 会超出 288 被顶出画面，实测 MarginV=65 时字底约 y=991、
    # 字中心约 y=961，正好是 3/4 处。其余样式已在 .ass 文件里写好，
    # 只强制字体，避免覆盖字号/位置。
    if sub_style == "classic":
        cst = SUB_STYLES["classic"]
        if sub.lower().endswith(".ass"):
            prim, sec = cst["primary"], cst["secondary"]
            mv = cst["margin_v"]
            fs, ol, sh = cst["fontsize"], cst["outline"], cst["shadow"]
        else:
            # .srt 没有 PlayRes，libass 默认按 384x288 算再放大到 1280，
            # 所有尺寸都要除以 1280/288 ≈ 4.44：字号 68/4.44 ≈ 15，
            # 描边 3/4.44 ≈ 1（再小就没了），阴影直接不要。
            prim, sec = colors["sub"], "&HFFFFFF"
            mv = 65  # .srt 坐标空间是 384x288，65 对应画面约 y=960
            fs, ol, sh = 15, 1, 0
        force = (f"force_style='FontName={sub_fontname},FontSize={fs},Bold=1,"
                 f"PrimaryColour={prim},SecondaryColour={sec},"
                 f"OutlineColour=&H80000000,Outline={ol},Shadow={sh},"
                 f"MarginV={mv},Alignment=2'")
    else:
        force = f"force_style='FontName={sub_fontname}'"
    vchain += (
        f"[{cur}]subtitles='{rel(sub)}':fontsdir={rel(FONTS_DIR)}:"
        f"{force}[vout]")
    tmp = os.path.join(workdir, "tmp_video.mp4")
    run([FFMPEG, "-y", *inputs, "-filter_complex", vchain,
         "-map", "[vout]", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-r", "30", rel(tmp)])
    run([FFMPEG, "-y", "-i", rel(tmp), "-i", rel(voice_wav), "-i", rel(bgm),
         "-filter_complex",
         f"[1:a]volume=1.0[vo];[2:a]volume={bgm_volume}[bg];"
         "[vo][bg]amix=inputs=2:duration=first:normalize=0[aout]",
         "-map", "0:v", "-map", "[aout]", "-c:v", "copy",
         "-c:a", "aac", "-shortest", rel(out)])


# ---------- 上新合集 + 海报（一期：纯音乐合集、本地合成海报） ----------
COLLECTION_SLOT = 2.5   # 每件单品 2.5 秒
COLLECTION_MIN_ITEMS = 3
COLLECTION_MAX_ITEMS = 8


def silence_wav(dur, workdir):
    """指定时长的静音 wav（纯音乐合集当配音轨用）。"""
    out = os.path.join(workdir, "silence.wav")
    run([FFMPEG, "-y", "-f", "lavfi", "-i",
         "anullsrc=r=44100:cl=stereo", "-t", f"{dur:.2f}",
         "-ar", "44100", rel(out)])
    return out


def write_collection_srt(items, slot, workdir):
    """合集字幕（SRT）：每件单品一个事件，整段显示“名称 / ¥价格”。
    items: [{"name":..., "price":...}, ...]。"""
    srt = os.path.join(workdir, "collection.srt")
    lines = []
    for i, it in enumerate(items):
        text = (it.get("name") or "").strip()
        price = (it.get("price") or "").strip()
        if price:
            text += f"\n{price}"
        start = i * slot + 0.05
        end = (i + 1) * slot - 0.05
        lines.append(f"{i + 1}\n{fmt_ts(start)} --> {fmt_ts(end)}\n"
                     f"{text}\n")
    with open(srt, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return srt


def make_collection(items, bgm_style, shop, industry, workdir, out):
    """上新合集视频：每件单品 2.5 秒推镜 + 名字价格字幕 + BGM，纯音乐。
    items: [{"image": path, "name":..., "price":...}, ...]，3-8 件。
    复用成片管线 assemble（不传句子 → 顺序播放，不做画面匹配）。"""
    items = [it for it in items if it.get("image")
             and os.path.exists(it["image"])]
    if len(items) < COLLECTION_MIN_ITEMS:
        raise RuntimeError(f"上新合集至少要 {COLLECTION_MIN_ITEMS} 件单品")
    if len(items) > COLLECTION_MAX_ITEMS:
        raise RuntimeError(f"上新合集最多 {COLLECTION_MAX_ITEMS} 件单品")
    slot = COLLECTION_SLOT
    dur = len(items) * slot
    media = [it["image"] for it in items]
    sub = write_collection_srt(items, slot, workdir)
    voice = silence_wav(dur, workdir)
    if bgm_style == "none":
        # 无 BGM：合集本身是纯音乐，选“无”就出一条静音视频，方便用户自己配乐
        bgm = silence_wav(dur, workdir)
    else:
        bgm = pick_bgm(bgm_style, dur, workdir, industry=industry)
    assemble(media, voice, sub, bgm, dur, out, workdir,
             shop, "", industry, sentences=None, sub_style="classic",
             bgm_volume=1.0)
    return out


def burn_subtitles(video_path, sub_path, workdir, out_path, shop=None):
    """把配音字幕烧到现成视频上（口播成片用）：样式和字体随机，
    和素材库成片一个路子。失败抛 RuntimeError，调用方决定要不要
    退回无字幕版（钱已经花了，别因为字幕丢了整条视频）。"""
    style = resolve_sub_style("auto")
    font_key = resolve_sub_font_key("auto")
    fontname = resolve_sub_font(font_key)
    styled = restyle_sub(sub_path, style, workdir, fontname=fontname,
                         shop=[shop] if shop else None)
    if style == "classic":
        cst = SUB_STYLES["classic"]
        if styled.lower().endswith(".ass"):
            prim, sec = cst["primary"], cst["secondary"]
            mv = cst["margin_v"]
            fs, ol, sh = cst["fontsize"], cst["outline"], cst["shadow"]
        else:
            prim, sec = "&HFFFFFF", "&HFFFFFF"
            mv, fs, ol, sh = 65, 15, 1, 0
        force = (f"force_style='FontName={fontname},FontSize={fs},Bold=1,"
                 f"PrimaryColour={prim},SecondaryColour={sec},"
                 f"OutlineColour=&H80000000,Outline={ol},Shadow={sh},"
                 f"MarginV={mv},Alignment=2'")
    else:
        force = f"force_style='FontName={fontname}'"
    vf = f"subtitles='{rel(styled)}':fontsdir={rel(FONTS_DIR)}:{force}"
    r = subprocess.run(
        [FFMPEG, "-y", "-i", rel(video_path), "-vf", vf,
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30",
         "-c:a", "copy", rel(out_path)],
        capture_output=True, text=True, encoding="utf-8",
        errors="replace", cwd=BASE)
    if r.returncode != 0 or not os.path.exists(out_path):
        raise RuntimeError("烧字幕失败：" + (r.stderr or "")[-500:])
    return out_path, style, font_key


# ---------- 口播 + 产品画面：画中画 / 切镜头（本地合成，不花 API 钱） ----------
# dragon 2026-12-12 选定：口播时背景能变、能剪入产品画面。
# 画中画：产品素材全屏轮播，数字人缩小放右下角（白边框，避开字幕区）；
# 切镜头：按配音句子在数字人和产品画面之间切换，声音不断。
# 两种都保留数字人视频的原声，产品素材静音；合成失败调用方退回纯口播。

def _oral_run_ffmpeg(cmd, what):
    r = subprocess.run(cmd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=BASE)
    if r.returncode != 0:
        raise RuntimeError(f"{what}失败：" + (r.stderr or "")[-500:])


def _oral_material_segment(src, dur, workdir, idx):
    """产品素材做成 720x1280 无声片段：照片缓慢推近，视频裁满画幅
    （不够长就循环）。"""
    out = os.path.join(workdir, f"oral_seg_{idx}.mp4")
    ext = os.path.splitext(src)[1].lower()
    if ext in VIDEO_EXTS:
        cmd = [FFMPEG, "-y", "-stream_loop", "-1", "-i", rel(src),
               "-t", f"{dur:.3f}",
               "-vf", "scale=720:1280:force_original_aspect_ratio="
                      "increase,crop=720:1280,fps=30,setsar=1",
               "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
               "-r", "30", rel(out)]
    else:
        frames = max(1, int(round(dur * 30)))
        cmd = [FFMPEG, "-y", "-i", rel(src),
               "-vf", "scale=720:1280:force_original_aspect_ratio="
                      "increase,crop=720:1280,"
                      "zoompan=z='min(1+0.0012*on,1.12)':"
                      f"d={frames}:s=720x1280:fps=30,setsar=1",
               "-frames:v", str(frames),
               "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
               "-r", "30", rel(out)]
    _oral_run_ffmpeg(cmd, "产品素材处理")
    return out


def _oral_concat_segments(seg_paths, audio_src, workdir, out_path):
    """无声片段拼成一条，再配上数字人视频的原声。"""
    list_path = os.path.join(workdir, "oral_concat.txt")
    with open(list_path, "w", encoding="utf-8") as f:
        for p in seg_paths:
            f.write(f"file '{os.path.abspath(p)}'\n")
    silent = os.path.join(workdir, "oral_silent.mp4")
    _oral_run_ffmpeg(
        [FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", rel(list_path),
         "-c", "copy", rel(silent)], "片段拼接")
    _oral_run_ffmpeg(
        [FFMPEG, "-y", "-i", rel(silent), "-i", rel(audio_src),
         "-map", "0:v", "-map", "1:a", "-c:v", "copy",
         "-c:a", "aac", "-shortest", rel(out_path)], "配原声")
    return out_path


def oral_compose_pip(person_video, materials, workdir, out_path):
    """画中画：产品素材全屏轮播打底，数字人缩小放右下角。
    素材平分时长，段间 0.3 秒淡化；数字人带白边框，底边抬到
    字幕区上方，不挡字幕。"""
    dur = probe_duration(person_video)
    if not dur or dur <= 0:
        raise RuntimeError("读不到口播视频时长")
    n = len(materials)
    share = dur / n
    segs = []
    for i, src in enumerate(materials):
        seg_dur = share + (0.3 if i < n - 1 else 0.0)
        segs.append(_oral_material_segment(src, seg_dur, workdir,
                                           f"pip{i}"))
    inputs = []
    for s in segs:
        inputs += ["-i", rel(s)]
    inputs += ["-i", rel(person_video)]
    parts = []
    if n == 1:
        parts.append("[0:v]null[bg]")
    else:
        cur = "0:v"
        cum = share
        for j in range(1, n):
            nxt = f"x{j}"
            parts.append(f"[{cur}][{j}:v]xfade=transition=fade:"
                         f"duration=0.30:offset={cum:.3f}[{nxt}]")
            cur = nxt
            cum += share
        parts.append(f"[{cur}]null[bg]")
    parts.append(f"[{n}:v]scale=270:480,pad=276:486:3:3:white[person]")
    parts.append("[bg][person]overlay=x=W-w-24:y=H-h-340:shortest=1[vout]")
    _oral_run_ffmpeg(
        [FFMPEG, "-y", *inputs, "-filter_complex", ";".join(parts),
         "-map", "[vout]", "-map", f"{n}:a",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30",
         "-c:a", "aac", "-t", f"{dur:.3f}", rel(out_path)], "画中画合成")
    return out_path


def _oral_sub_times(sub_path):
    """从字幕文件读句子时间段 [(start, end), ...]，SRT/ASS 都认。
    读不到返回 []，调用方退回整条数字人。"""
    try:
        text = open(sub_path, encoding="utf-8", errors="replace").read()
    except OSError:
        return []
    times = []

    def _ts(s):
        s = s.strip().replace(",", ".")
        parts = s.split(":")
        try:
            if len(parts) == 3:
                return (int(parts[0]) * 3600 + int(parts[1]) * 60
                        + float(parts[2]))
            if len(parts) == 2:
                return int(parts[0]) * 60 + float(parts[1])
        except ValueError:
            return None
        return None

    for m in re.finditer(
            r"(\d+:\d{2}:\d{2}[.,]\d+)\s*-->\s*(\d+:\d{2}:\d{2}[.,]\d+)",
            text):
        a, b = _ts(m.group(1)), _ts(m.group(2))
        if a is not None and b is not None and b > a:
            times.append((a, b))
    if times:
        return times
    for line in text.splitlines():
        if line.startswith("Dialogue:"):
            fields = line.split(",", 9)
            if len(fields) >= 3:
                a, b = _ts(fields[1]), _ts(fields[2])
                if a is not None and b is not None and b > a:
                    times.append((a, b))
    return times


def oral_compose_cut(person_video, materials, sub_path, workdir,
                     out_path):
    """切镜头：开头数字人出镜 2-4 秒，中间全是产品画面，
    结尾切回数字人，声音不断。切点优先落在句界上。"""
    dur = probe_duration(person_video)
    if not dur or dur <= 0:
        raise RuntimeError("读不到口播视频时长")
    if dur < 4.5:
        raise RuntimeError("视频太短，切不了镜头")
    times = _oral_sub_times(sub_path)
    if times:
        # 开头：第一句，控制在 2-4 秒
        intro_end = min(max(times[0][1], 2.0), 4.0)
        # 结尾：最后一句开始处；只有一句时留最后 3 秒
        outro_start = times[-1][0] if len(times) > 1 else dur - 3.0
    else:
        intro_end = 3.0
        outro_start = dur - 3.0
    # 保证中间产品段至少 1.5 秒、结尾人物段至少 1.5 秒
    outro_start = min(outro_start, dur - 1.5)
    if outro_start - intro_end < 1.5:
        intro_end = max(1.5, outro_start - 1.5)
    if outro_start - intro_end < 0.5:
        raise RuntimeError("句子太少，切不了镜头")
    plan = [("person", 0.0, intro_end)]
    mid = outro_start - intro_end
    per = mid / len(materials)
    for mi, src_mat in enumerate(materials):
        a = intro_end + per * mi
        b = outro_start if mi == len(materials) - 1 else a + per
        plan.append(("product", a, b, src_mat))
    plan.append(("person", outro_start, dur))
    segs = []
    for i, item in enumerate(plan):
        kind, a, b = item[0], item[1], item[2]
        seg_dur = b - a
        if kind == "person":
            seg = os.path.join(workdir, f"oral_seg_cut{i}.mp4")
            _oral_run_ffmpeg(
                [FFMPEG, "-y", "-ss", f"{a:.3f}", "-i", rel(person_video),
                 "-t", f"{seg_dur:.3f}",
                 "-vf", "scale=720:1280,fps=30,setsar=1",
                 "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                 "-r", "30", rel(seg)], "切数字人片段")
            segs.append(seg)
        else:
            segs.append(_oral_material_segment(item[3], seg_dur,
                                               workdir, f"cut{i}"))
    return _oral_concat_segments(segs, person_video, workdir, out_path)

POSTER_SIZES = {"3:4": (1080, 1440), "1:1": (1080, 1080)}
POSTER_PRICE_COLOR = "0xFFE08A"   # 浅金：五种行业底色上都看得清


def _char_w(ch):
    """字符占宽（按 em 计）：中文/全角 1，ASCII 约 0.55。"""
    return 0.55 if ord(ch) < 128 else 1.0


def _wrap_lines(text, max_width_chars):
    """按显示宽度折行，返回行列表。"""
    lines, cur, cur_w = [], "", 0.0
    for ch in text:
        w = _char_w(ch)
        if cur_w + w > max_width_chars and cur:
            lines.append(cur)
            cur, cur_w = ch, w
        else:
            cur += ch
            cur_w += w
    if cur:
        lines.append(cur)
    return lines or [""]


def _poster_drawtext(text, y, fontsize, color, workdir, name):
    """海报用 drawtext：文字写进文件（中文不怕转义），水平居中，无底框。"""
    tf = os.path.join(workdir, name)
    with open(tf, "w", encoding="utf-8") as f:
        f.write(text)
    return (f"drawtext=fontfile='{rel(FONT_FILE)}':textfile='{rel(tf)}':"
            f"fontsize={fontsize}:fontcolor={color}:"
            f"x=(w-text_w)/2:y={y}")


def make_poster(images, title, subtitle, price, shop, address,
                layout, ratio, industry, workdir, out):
    """本地合成海报（零 API 成本，文字不会错）。
    images: 1-4 张图；layout: single=单图主推，grid=拼图；
    ratio: 3:4 / 1:1。底部文字带：标题、卖点、价格、店名位置。"""
    title = (title or "").strip()
    if not title:
        raise RuntimeError("请填海报标题")
    images = [p for p in images if p and os.path.exists(p)][:4]
    if not images:
        raise RuntimeError("海报至少要 1 张图")
    if layout == "grid" and len(images) < 2:
        layout = "single"
    W, H = POSTER_SIZES.get(ratio, POSTER_SIZES["3:4"])
    ind = INDUSTRIES.get(industry, INDUSTRIES[DEFAULT_INDUSTRY])
    band_color = ind["colors"]["title"]
    # 底部文字带：1:1 的带子要更宽才装得下标题+卖点+价格+店名。
    band_h = int(H * (0.42 if ratio == "1:1" else 0.32))
    top_h = H - band_h
    # ---- 顶部图片区：单图整块；拼图按张数分格 ----
    if layout == "single":
        cells = [(0, 0, W, top_h)]
    elif len(images) == 2:
        cells = [(0, 0, W // 2, top_h), (W // 2, 0, W - W // 2, top_h)]
    elif len(images) == 3:
        cw = W // 3
        cells = [(0, 0, cw, top_h), (cw, 0, cw, top_h),
                 (2 * cw, 0, W - 2 * cw, top_h)]
    else:
        cells = [(0, 0, W // 2, top_h // 2),
                 (W // 2, 0, W - W // 2, top_h // 2),
                 (0, top_h // 2, W // 2, top_h - top_h // 2),
                 (W // 2, top_h // 2, W - W // 2, top_h - top_h // 2)]
    inputs = []
    for p in images:
        inputs += ["-i", rel(p)]
    parts = []
    for i, (_x, _y, cw, ch) in enumerate(cells):
        parts.append(
            f"[{i}:v]scale={cw}:{ch}:force_original_aspect_ratio=increase,"
            f"crop={cw}:{ch},setsar=1[cell{i}]")
    if len(cells) == 1:
        parts.append("[cell0]copy[top]")
    else:
        layout_str = "|".join(f"{x}_{y}" for (x, y, _w, _h) in cells)
        ins = "".join(f"[cell{i}]" for i in range(len(cells)))
        parts.append(f"{ins}xstack=inputs={len(cells)}:"
                     f"layout={layout_str}[top]")
    parts.append(
        f"color=c={band_color}:size={W}x{H}[bg];"
        f"[bg][top]overlay=0:0[base]")
    # ---- 底部文字带：标题 / 卖点 / 价格 / 店名位置，整块在带内居中 ----
    # 每行：(文字, 字号, 颜色, 行高系数)
    rows = []
    for line in _wrap_lines(title, (W - 120) / 62)[:2]:
        rows.append((line, 62, "white", 1.35))
    subtitle = (subtitle or "").strip()
    if subtitle:
        for line in _wrap_lines(subtitle, (W - 120) / 38)[:2]:
            rows.append((line, 38, "white", 1.45))
    price = (price or "").strip()
    if price:
        rows.append((price, 76, POSTER_PRICE_COLOR, 1.3))
    shop_line = (shop or "").strip()
    if address and (address or "").strip():
        shop_line = (shop_line + " · " + address.strip()).strip(" ·")
    if shop_line:
        rows.append((shop_line, 30, "white", 1.3))
    block_h = sum(fs * f for (_t, fs, _c, f) in rows)
    y = top_h + max(20, (band_h - block_h) / 2)
    cur = "base"
    for n, (text, fs, color, factor) in enumerate(rows, 1):
        parts.append(f"[{cur}]{_poster_drawtext(text, int(y), fs, color, workdir, f'pt_t{n}.txt')}[t{n}]")
        cur = f"t{n}"
        y += fs * factor
    vchain = ";".join(parts)
    run([FFMPEG, "-y", *inputs, "-filter_complex", vchain,
         "-map", f"[{cur}]", "-frames:v", "1", "-q:v", "2", rel(out)])
    return out


def _probe_image_size(path):
    """ffprobe 读图片宽高。"""
    r = subprocess.run([FFPROBE, "-v", "quiet", "-show_entries",
                        "stream=width,height", "-of", "csv=p=0",
                        rel(path)], capture_output=True, text=True,
                       cwd=BASE)
    w, h = r.stdout.strip().split(",")
    return int(w), int(h)


def ai_poster_generate(images, title, subtitle, price, shop, address,
                       layout, ratio, industry, workdir, out):
    """AI 设计版海报：Seedream 按参考图整张设计（含文字排版）。
    文字可能出错，错了就点“换一张”重出；本地版永远保底。
    返回图统一裁成目标比例和尺寸（3:4 → 1080x1440，1:1 → 1080x1080）。"""
    title = (title or "").strip()
    if not title:
        raise RuntimeError("请填海报标题")
    images = [p for p in images if p and os.path.exists(p)][:4]
    if not images:
        raise RuntimeError("海报至少要 1 张图")
    ratio_cn = "3:4 竖版" if ratio == "3:4" else "1:1 方形"
    layout_cn = ("以第一张图为主体，大图展示商品"
                 if layout == "single" or len(images) == 1
                 else "把几张参考图拼贴展示，每张商品都清晰可见")
    must = [f"标题：{title}"]
    if (subtitle or "").strip():
        must.append(f"卖点：{subtitle.strip()}")
    if (price or "").strip():
        must.append(f"价格：{price.strip()}")
    shop_line = (shop or "").strip()
    if address and (address or "").strip():
        shop_line = (shop_line + " " + address.strip()).strip()
    if shop_line:
        must.append(f"店名：{shop_line}")
    prompt = (
        f"为一家{industry}店设计一张专业宣传海报，比例 {ratio_cn}。"
        f"{layout_cn}。参考图里的商品必须保持原样，不要改动商品本身"
        "的外观、颜色和形状，不要凭空加别的商品。海报上必须准确出现"
        "以下文字，一字不差，字迹清晰工整：\n"
        + "\n".join(must)
        + "\n要求：专业电商海报设计，构图干净，文字排版清晰醒目，"
          "配色和商品风格协调，留白得当，整体有高级感。")
    raw = os.path.join(workdir, "ai_raw.png")
    with open(raw, "wb") as f:
        f.write(seedream_generate(prompt, images))
    W, H = POSTER_SIZES.get(ratio, POSTER_SIZES["3:4"])
    try:
        iw, ih = _probe_image_size(raw)
    except Exception:
        iw, ih = W, H
    # 裁成目标比例再缩放到目标尺寸（居中裁，不拉伸）。
    target = W / H
    src = iw / ih
    if src > target:   # 太宽：裁左右
        cw, ch = int(ih * target), ih
    else:              # 太高：裁上下
        cw, ch = iw, int(iw / target)
    x, y = (iw - cw) // 2, (ih - ch) // 2
    run([FFMPEG, "-y", "-i", rel(raw), "-vf",
         f"crop={cw}:{ch}:{x}:{y},scale={W}:{H}",
         "-q:v", "2", rel(out)])
    return out


def preview_voice(voice, out):
    """生成一段音色试听 mp3（Edge 在线音色 / Piper 离线音色都可）。"""
    text = "家人们，这家店我替你们先探过了，欢迎过来看看。"
    workdir = os.path.join(BASE, ".preview-work")
    os.makedirs(workdir, exist_ok=True)
    out_dir = os.path.dirname(os.path.abspath(out))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    try:
        if voice in EDGE_VOICES:
            wav, _words, _dur = edge_tts(text, voice, 1.0, workdir)
        elif is_cosy_voice(voice):
            wav, _words, _dur = cosyvoice_tts(text, voice, 1.0, workdir)
        else:
            wav, _dur = piper_tts(text, voice, 1.0, workdir)
    except Exception as e:
        # 试听不回退别的音色（会放错声音），直接报清原因。
        sys.exit(f"试听失败（{voice}）：{e}")
    r = subprocess.run([FFMPEG, "-y", "-i", rel(wav), "-codec:a",
                        "libmp3lame", "-q:a", "4", rel(out)],
                       capture_output=True, text=True, cwd=BASE,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        # 转码失败不要留半截文件：否则下次试听会直接播这个坏缓存。
        try:
            os.remove(out)
        except OSError:
            pass
        sys.exit("试听生成失败：" + (r.stderr or "")[-500:])
    print("试听：", out, flush=True)


def expansion_sentences(script, industry, needed_chars, eff_speed=1.0):
    """从行业 extras/scene/cta 里取文案里没用过的句子，补足缺口字数。
    只用已有的通用卖点句，不编价格/优惠/地址。
    取多少句：取总字数最接近缺口的前缀。多补少补都由后面的调速兜底，
    整句粒度下“最接近”比“刚好够”更不容易一次补过头（补多了调速
    不一定拉得回来）。并列时取少补的那边。"""
    ind = INDUSTRIES.get(industry, INDUSTRIES[DEFAULT_INDUSTRY])
    pool = list(ind.get("extra", []))
    if ind.get("scene"):
        pool.append(ind["scene"])
    for extra in (ind.get("points", ""), ind.get("cta", "")):
        if extra:
            pool.append(extra)
    pool = [s for s in pool
            if s and s not in script]
    if not pool:
        return []
    # 前缀和：按顺序取，取到第 k 句的总字数
    sums, total = [], 0
    for s in pool:
        total += len(s)
        sums.append(total)
    best = min(range(len(sums)),
               key=lambda i: (abs(sums[i] - needed_chars),
                              sums[i] - needed_chars))
    return pool[:best + 1]


def insert_before_last(script, sentences):
    """把补的句子插到文案最后一句（收尾号召）之前，保持收尾在最后。"""
    parts = [p for p in re.split(r"(?<=[。！？])", script) if p]
    if len(parts) <= 1:
        return script + "".join(sentences)
    return "".join(parts[:-1] + sentences + parts[-1:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shop", required=True)
    ap.add_argument("--need", required=True)
    ap.add_argument("--industry", default=DEFAULT_INDUSTRY)
    ap.add_argument("--price", default="")
    ap.add_argument("--address", default="")
    ap.add_argument("--voice", default="huayan")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--duration", type=int, default=30,
                    choices=list(DURATIONS),
                    help="目标成片时长（秒）：20/30/45/60，文案字数按 4.5 字/秒算")
    ap.add_argument("--bgm", default="auto",
                    choices=["auto", "none", "light", "calm", "lively",
                             "warm", "grand", "romantic"],
                    help="BGM：auto=AI 配乐（默认，豆包按行业/文案挑）；"
                         "none=无 BGM，方便自己后期配乐")
    ap.add_argument("--bgm-volume", type=float, default=0.5,
                    help="BGM 混音音量 0.0–1.0，默认 0.5（配音版）；"
                         "0 是静音，1.0 最响")
    ap.add_argument("--copy-style", default="visit",
                    choices=["visit", "owner", "promo", "product"],
                    help="文案风格：visit=探店口播（默认）、owner=店主自述、"
                         "promo=优惠促销、product=产品介绍")
    ap.add_argument("--images", required=True)
    ap.add_argument("--out", default="成片.mp4")
    ap.add_argument("--workdir", default=".work")
    ap.add_argument("--word-subs", default="auto",
                    choices=["auto", "on", "off"],
                    help="auto: Edge 用字幕，Piper 用整句字幕")
    ap.add_argument("--sub-style", default="auto",
                    choices=["auto", "classic", "big", "quote", "boxed"],
                    help="字幕样式：auto 每次随机选一种（经典/大字/金句/黑底）")
    ap.add_argument("--sub-font", default="auto",
                    choices=["auto", "sans", "serif", "kuaile", "deyi",
                             "huangyou", "wenkai"],
                    help="字幕字体：auto 每次随机选一种已装好的"
                         "（黑体/宋体/快乐体/得意黑/黄油体/文楷），"
                         "serif/kuaile/deyi/huangyou/wenkai 需装字体依赖包，"
                         "没装的不参与随机")
    ap.add_argument("--preview-voice", default="",
                    help="只生成一段音色试听 mp3，不生成视频")
    ap.add_argument("--preview-out", default="preview.mp3")
    ap.add_argument("--clone-audio", default="",
                    help="音色复刻：参考音频/视频路径，成功打印 voice_id")
    ap.add_argument("--clone-name", default="我的声音",
                    help="音色复刻：给克隆音色起的名字")
    ap.add_argument("--delete-voice", default="",
                    help="删除远端复刻音色（尽力而为，失败不报错）")
    ap.add_argument("--script-file", default="",
                    help="同款脚本：直接用文件里的口播文案，跳过模板/大模型写文案")
    ap.add_argument("--top-title", default="",
                    help="顶部钩子标题：自定义内容，两行用换行分开；"
                         "不填就用 AI 按店铺自动生成")
    ap.add_argument("--decompose", default="",
                    help="一键生同款拆解：抖音视频链接，拆解完打印 JSON 后退出")
    a = ap.parse_args()

    if a.decompose:
        if os.path.isfile(a.decompose):
            rec, _wd = decompose_local_video(
                a.decompose, os.path.basename(a.decompose), a.shop,
                a.industry, a.workdir)
        else:
            rec, _wd = decompose_douyin(a.decompose, a.shop, a.industry,
                                        a.workdir)
        print(json.dumps(rec, ensure_ascii=False), flush=True)
        return

    if a.delete_voice:
        ok = cosyvoice_delete_voice(a.delete_voice)
        print("远端音色删除：", "成功" if ok else "未确认（本地记录已可删除）",
              flush=True)
        return

    if a.clone_audio:
        voice_id = cosyvoice_clone_voice(a.clone_audio, a.clone_name,
                                         a.workdir)
        print(json.dumps({"voice_id": voice_id}, ensure_ascii=False),
              flush=True)
        return

    if a.preview_voice:
        preview_voice(a.preview_voice, a.preview_out)
        return

    os.makedirs(a.workdir, exist_ok=True)
    media = sorted(os.path.join(a.images, f) for f in os.listdir(a.images)
                   if f.lower().endswith(IMAGE_EXTS + VIDEO_EXTS))
    if not media:
        sys.exit("素材文件夹里没有图片或视频")

    if a.script_file:
        with open(a.script_file, encoding="utf-8") as f:
            script = f.read().strip()
        if not script:
            sys.exit("同款脚本文件是空的")
        titles = template_titles(a.shop, a.industry)
        hook_title = template_hook_title(a.shop, a.industry)
        print("文案来源：同款脚本（一键生同款）", flush=True)
    else:
        # 写文案前先看素材：识图打标签，让文案提到画面里有的东西，
        # 这样句子才能对上画面；识图失败就不用标签，文案照常写。
        visual_tags = collect_visual_tags(media, a.workdir)
        if visual_tags:
            print(f"画面标签：{'、'.join(visual_tags)}", flush=True)
        script, titles, hook_title = write_script_and_titles(
            a.shop, a.need, a.industry, a.price, a.address, a.duration,
            copy_style=a.copy_style, visual_tags=visual_tags)
    if a.top_title.strip():
        # 用户自定义顶部标题：两行换行分开，一行也行。
        custom = [l.strip() for l in a.top_title.splitlines()
                  if l.strip()][:2]
        if custom:
            hook_title = custom
            print("顶部钩子标题：自定义", flush=True)
    target = a.duration
    print("口播文案：", script, flush=True)
    print("顶部钩子标题：", " / ".join(hook_title), flush=True)
    print(f"目标时长 {target}s，文案 {len(script)} 字，成片时长按档位保证"
          f"（±2 秒，不够就扩写/调语速重配）", flush=True)
    with open(os.path.join(a.workdir, "titles.json"), "w",
              encoding="utf-8") as f:
        json.dump({"titles": titles, "hook_title": hook_title},
                  f, ensure_ascii=False)
    print("发布标题：", " | ".join(titles), flush=True)

    # 字幕样式和字体先定（默认都随机）：TTS 写字幕时就要按样式限长
    # （单行），不要事后硬截；字体也要先定死，TTS 和合成用同一种，
    # 不能两边各抽一次。
    used_style = resolve_sub_style(a.sub_style)
    used_font = resolve_sub_font_key(a.sub_font)
    st = SUB_STYLES[used_style]
    with open(os.path.join(a.workdir, "sub_style.json"), "w",
              encoding="utf-8") as f:
        json.dump({"requested": a.sub_style, "used": used_style,
                   "label": SUB_STYLES[used_style]["label"],
                   "font": used_font,
                   "font_label": SUB_FONT_LABELS[used_font]},
                  f, ensure_ascii=False)
    print(f"字幕样式：{SUB_STYLES[used_style]['label']}（{used_style}）"
          f" · 字体：{SUB_FONT_LABELS[used_font]}（{used_font}）",
          flush=True)

    def _do_tts(text, speed):
        return tts(text, a.voice, speed, a.workdir,
                   word_subs=a.word_subs, max_chars=st["max_chars"],
                   sub_font=used_font, shop=a.shop, address=a.address)

    try:
        wav, sub, dur, tts_info = _do_tts(script, a.speed)
    except Exception as e:
        # 配音失败不继续合成：宁可明确报错，也不出无声成片。
        sys.exit(f"配音失败，无法生成带声音的成片：{e}")
    # ---- 成片时长强制达标（目标 ±2 秒）：配音实测时长说了算，
    # 文案字数只是估算。重试：扩写一次、调语速最多两轮
    #（先按比例算，再直接推到 0.7/1.5 上下限兜底）。
    eff_speed = a.speed
    dur_note = ""
    expanded = False
    if dur < target - 2:
        # 1) 扩写文案再重配一次：按实测语速算缺口字数，补没用过的卖点句。
        # 不再多加 10 字缓冲：整句粒度下多补一句就可能一次补过头
        # （实测 30s 档补 67 字直接冲到 34.2s），少补的缺口调速能救回来。
        cps = len(script) / dur if dur > 0 else 4.5
        need_chars = int((target - dur) * cps)
        extra = expansion_sentences(script, a.industry, need_chars,
                                    eff_speed)
        if extra:
            expanded = True
            script = insert_before_last(script, extra)
            print(f"配音 {dur:.1f}s 比目标 {target}s 短，扩写文案补"
                  f" {sum(len(s) for s in extra)} 字再配一次", flush=True)
            print("扩写后文案：", script, flush=True)
            try:
                wav, sub, dur, tts_info = _do_tts(script, eff_speed)
            except Exception as e:
                sys.exit(f"配音失败，无法生成带声音的成片：{e}")
    # 2) 调语速重配：最多四轮二分逼近。实测语速缩放不是线性的——句间停顿
    # 不跟着语速变，按比例一步算不准（30s 档 1.14 倍速只从 34.2s 降到
    # 33.1s），所以记下“偏长/偏短”的两个语速边界取中点，几轮贴到目标。
    lo = None  # 试过、还偏长的语速下界（还得再快）
    hi = None  # 试过、还偏短的语速上界（还得再慢）
    if dur > target + 2:
        lo = eff_speed
    elif dur < target - 2:
        hi = eff_speed
    for _round in range(4):
        if abs(dur - target) <= 2:
            break
        if lo is not None and hi is not None:
            ns = round((lo + hi) / 2, 2)
        elif lo is not None:
            ns = min(1.5, round(lo * 1.25, 2))
        elif hi is not None:
            ns = max(0.7, round(hi * 0.8, 2))
        else:
            break
        if abs(ns - eff_speed) < 0.01:
            break
        eff_speed = ns
        print(f"时长 {dur:.1f}s（目标 {target}s），语速调到 "
              f"{eff_speed:.2f} 再配一次", flush=True)
        try:
            wav, sub, dur, tts_info = _do_tts(script, eff_speed)
        except Exception as e:
            sys.exit(f"配音失败，无法生成带声音的成片：{e}")
        if dur > target + 2:
            lo = eff_speed if lo is None else max(lo, eff_speed)
        elif dur < target - 2:
            hi = eff_speed if hi is None else min(hi, eff_speed)
    if abs(dur - target) > 2:
        reasons = []
        if dur < target:
            if eff_speed <= 0.7:
                reasons.append("语速已到 0.7 下限")
            if not expanded:
                reasons.append("文案补无可补")
        else:
            if eff_speed >= 1.5:
                reasons.append("语速已到 1.5 上限")
        dur_note = (f"已尽量贴合目标时长：实际 {dur:.1f} 秒"
                    f"（目标 {target} 秒）"
                    + (f"，{'、'.join(reasons)}" if reasons else ""))
        print("提示：" + dur_note, flush=True)
    # 把“实际用的哪个音色、有没有回退、时长贴合情况”写进 workdir，
    # 供网页端在结果页明示。
    # （只靠日志里的“配音完成”一行，页面轮询是看不到回退的。）
    with open(os.path.join(a.workdir, "tts_info.json"), "w",
              encoding="utf-8") as f:
        json.dump({
            "requested": a.voice,
            "backend": tts_info["backend"],
            "voice": tts_info["voice"],
            "note": tts_info["note"],
            "fallback_reason": tts_info.get("fallback_reason", ""),
            "fallback": (tts_info["backend"] == "piper"
                         and a.voice in EDGE_VOICES),
            "target_duration": target,
            "actual_duration": round(dur, 1),
            "duration_note": dur_note,
            "eff_speed": round(eff_speed, 2),
        }, f, ensure_ascii=False)
    print(f"配音完成，时长 {dur:.1f}s（目标 {target}s，"
          f"{tts_info['note']}）", flush=True)
    # 句子边界（字幕行起止时间 + 文本）：自动剪辑按句子切镜头，
    # 画面匹配按句子文本配镜头。
    sentences = [(s, e, t) for (s, e, t) in sub_line_times(sub)]
    if a.bgm == "none":
        # 无 BGM：用静音轨代替，成片只有配音，方便用户自己后期配乐
        bgm = silence_wav(dur, a.workdir)
    elif a.bgm == "auto":
        bgm, bgm_file = pick_bgm_auto(a.industry, a.need, script, dur,
                                      a.workdir)
        if bgm_file:
            print(f"AI 配乐：{bgm_file}", flush=True)
    else:
        bgm = pick_bgm(a.bgm, dur, a.workdir)
    assemble(media, wav, sub, bgm, dur, a.out, a.workdir,
             a.shop, a.price, a.industry,
             sentences=sentences, sub_style=used_style,
             bgm_volume=min(max(a.bgm_volume, 0.0), 1.0),
             hook_title=hook_title, sub_font=used_font,
             address=a.address)
    # 成片兜底检查：必须有音频轨，否则明确报错。
    r = subprocess.run(
        [FFPROBE, "-v", "error", "-select_streams", "a",
         "-show_entries", "stream=codec_type", "-of", "csv=p=0",
         rel(a.out)], capture_output=True, text=True, cwd=BASE,
        encoding="utf-8", errors="replace")
    if "audio" not in (r.stdout or ""):
        sys.exit("成片没有音频轨，生成失败（配音或混音环节出问题，见上方日志）")
    print("成片：", a.out, flush=True)


if __name__ == "__main__":
    main()
