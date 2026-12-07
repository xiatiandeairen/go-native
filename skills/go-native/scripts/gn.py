#!/usr/bin/env python3
"""go-native 工具：给模型提供事实、带校验的记录、媒体片段和保存；选课、出题、讲解都由模型决定。

数据目录默认 $XDG_DATA_HOME/go-native（未设时 ~/.local/share/go-native），可用环境变量 GO_NATIVE_DATA 改。
缓存（字幕、音频）在 $XDG_CACHE_HOME/go-native。只用 Python 标准库；segment、audio 需要 yt-dlp（audio 还要 ffmpeg）。
每个子命令成功时打印一个 JSON 对象、退出码 0；输入不合法时打印 {"ok": false, "error": ...}、退出码 1。
GO_NATIVE_TODAY=YYYY-MM-DD 可固定"今天"（测试和评测用）。

子命令:
  init [--remote URL]        建目录、模板文件和 git 仓；--remote 设置 origin
  status                     事实：四项水平、当前档与下一档目标、各项多久没练、本周统计、EF SET、表达本、场景库
  due [--limit 3]            到期表达，最旧的在前
  mark ID ok|fail [--answer TEXT] [--via lesson|page]   记一次复习并重排下次日期
  phrase add --better [--orig] [--why] [--source]      表达本追加一行，明天第一次复习
  scene add --kind work|life --text TEXT [--who] [--channel] [--source]   场景库追加一条
  scene list [--kind work|life]   场景及练过几次、上次日期、是否通过（从练习记录算出）
  log JSON                   追加一条记录，自动补 id 和 date；类型与字段见下
  merge FILE                 合并网页练习区导出（JSON 数组），返回已合并和待判的条目
  segment URL START END      取 YouTube 英文字幕在 START～END（秒或 mm:ss）的片段
  audio URL START END        截取这一段的音频到缓存，返回本机路径和播放命令
  save [-m MESSAGE]          生成页面（index.html、.publish.html），再 git 提交并推送；推送失败时本地提交保留

log 的类型（JSON 字段）:
  practice  skill(listening|reading|writing|speaking) minutes title
            [scene(场景 id)] [pass(true|false)] [source{url,label,start,end}] [task] [answer]
            [feedback[{said,better,why}]] [result] [input(typed|dictation)]
  efset     overall [reading] [listening]               （0～100）
  assess    skill(writing|speaking) cefr(A2|B1|B2|C1|C2) by(claude|write-and-improve|human) [note]
  review    phrase ok(true|false|null) [answer] [via]  （通常由 mark/merge 写入）
  notes     title items[{kind(word|collocation|expression|habit) term [meaning] [example] [scene] [avoid] [count]}]
            一节课的笔记：生词、搭配、按场景的地道表达、学习者的中式说法
"""
import argparse, datetime as dt, json, os, re, shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE.parent / "assets" / "template.html"
XDG_DATA = os.environ.get("XDG_DATA_HOME") or "~/.local/share"
XDG_CACHE = os.environ.get("XDG_CACHE_HOME") or "~/.cache"
DATA = Path(os.path.expanduser(os.environ.get("GO_NATIVE_DATA") or f"{XDG_DATA}/go-native"))
CACHE = Path(os.path.expanduser(f"{XDG_CACHE}/go-native/subs"))
AUDIO = Path(os.path.expanduser(f"{XDG_CACHE}/go-native/audio"))

SKILLS = ["listening", "reading", "writing", "speaking"]
CEFR_EF = {"A2": 35, "B1": 45, "B2": 55, "C1": 65, "C2": 75}  # CEFR 评分换算成 EF SET 分：取各档中值
BAND_LINES = [("A1", 0), ("A2", 31), ("B1", 41), ("B2", 51), ("C1", 61), ("C2", 71)]  # EF SET 官方分档下限
DUE_LIMIT = 3
INTERVALS = [1, 3, 7, 14]  # 档 0 新加 → 1 天后；档 k 答对 → 档 k+1，隔 INTERVALS[k+1] 天；档 4 = 掌握
MASTERED = 4
PHRASE_COLS = ["id", "原句", "自然说法", "原因", "来源", "下次", "档", "加入"]
SCENE_COLS = ["id", "类别", "场景", "对象", "渠道", "来源", "加入"]
SCENE_KINDS = ["work", "life"]
NOTE_KINDS = ["word", "collocation", "expression", "habit"]


class Bad(Exception):
    pass


def out(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False, indent=1))
    sys.exit(code)


def today():
    return dt.date.fromisoformat(os.environ["GO_NATIVE_TODAY"]) if os.environ.get("GO_NATIVE_TODAY") else dt.date.today()


def need(cond, msg):
    if not cond:
        raise Bad(msg)


# ---------- profile ----------

def read_profile():
    p = DATA / "profile.md"
    need(p.exists(), f"{p} 不存在：先运行 init")
    meta, lines = {}, p.read_text().splitlines()
    if lines and lines[0].strip() == "---":
        for ln in lines[1:]:
            if ln.strip() == "---":
                break
            if ":" in ln:
                k, v = ln.split(":", 1)
                meta[k.strip()] = v.strip()
    return meta


PROFILE_TEMPLATE = """---
artifact_url:
---
# English profile

学习者自己的目标、偏好和当前判断写在这里；skill 读它，gn.py 只读 artifact_url。

## 目标

工作和生活英语稳步提高；EF SET 以下一档为目标（status 的 target）。

## 当前判断

（弱点类型、讲解偏好、最近反复出现的错误）
"""


# ---------- log ----------

def read_log():
    p = DATA / "log.jsonl"
    rows, bad = [], []
    if p.exists():
        for i, ln in enumerate(p.read_text().splitlines(), 1):
            if not ln.strip():
                continue
            try:
                rows.append(json.loads(ln))
            except json.JSONDecodeError:
                bad.append(i)
    return rows, bad


def validate(e):
    t = e.get("type")
    need(t in {"practice", "efset", "assess", "review", "notes"}, f"type 不支持：{t!r}")
    if t == "practice":
        need(e.get("skill") in SKILLS, f"practice.skill 只能是 {SKILLS}")
        need(isinstance(e.get("minutes"), int) and e["minutes"] > 0, "practice.minutes 应为正整数")
        need(e.get("title"), "practice.title 缺失")
        for f in e.get("feedback", []):
            need(isinstance(f, dict) and f.get("better"), "practice.feedback 每项要有 better")
        need(e.get("input", "typed") in {"typed", "dictation"}, "practice.input 只能是 typed|dictation")
        if e.get("scene") is not None:
            need(e["scene"] in {r["id"] for r in read_scenes()}, f"场景库里没有 {e['scene']}：先 scene add")
        need(e.get("pass") in (None, True, False), "practice.pass 只能是 true|false")
        need(e.get("pass") is None or e.get("scene"), "practice.pass 要和 scene 一起写")
    elif t == "efset":
        for k in ("overall", "reading", "listening"):
            if k in e or k == "overall":
                need(isinstance(e.get(k), int) and 0 <= e[k] <= 100, f"efset.{k} 应为 0～100 的整数")
    elif t == "assess":
        need(e.get("skill") in {"writing", "speaking"}, "assess.skill 只能是 writing|speaking")
        need(e.get("cefr") in CEFR_EF, f"assess.cefr 只能是 {list(CEFR_EF)}")
        need(e.get("by") in {"claude", "write-and-improve", "human"}, "assess.by 只能是 claude|write-and-improve|human")
    elif t == "notes":
        need(e.get("title"), "notes.title 缺失")
        need(isinstance(e.get("items"), list) and e["items"], "notes.items 应为非空数组")
        for it in e["items"]:
            need(isinstance(it, dict) and it.get("kind") in NOTE_KINDS, f"notes.items 每项的 kind 只能是 {NOTE_KINDS}")
            need(it.get("term"), "notes.items 每项要有 term")
    elif t == "review":
        need(e.get("phrase"), "review.phrase 缺失")
        need(e.get("ok") in (True, False, None), "review.ok 只能是 true|false|null")
    if "date" in e:
        dt.date.fromisoformat(e["date"])


def append_log(e):
    validate(e)
    rows, _ = read_log()
    e.setdefault("date", today().isoformat())
    if not e.get("id"):
        n = sum(1 for r in rows if r.get("type") == e["type"] and r.get("date") == e["date"]) + 1
        e["id"] = f"{e['type']}-{e['date']}-{n}"
    with open(DATA / "log.jsonl", "a") as f:
        f.write(json.dumps(e, ensure_ascii=False) + "\n")
    return e


# ---------- phrases ----------

def split_row(ln):
    cells = re.split(r"(?<!\\)\|", ln.strip().strip("|"))
    return [c.strip().replace("\\|", "|") for c in cells]


def esc(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


def read_phrases():
    p = DATA / "phrases.md"
    rows = []
    if not p.exists():
        return rows
    for ln in p.read_text().splitlines():
        if not ln.startswith("|") or ln.startswith("| id") or ln.startswith("| ---"):
            continue
        c = split_row(ln)
        if len(c) < len(PHRASE_COLS):
            continue
        r = dict(zip(PHRASE_COLS, c))
        r["档"] = int(r["档"]) if r["档"].isdigit() else 0
        rows.append(r)
    return rows


def write_phrases(rows):
    lines = ["# 表达本", "", "| " + " | ".join(PHRASE_COLS) + " |", "| " + " | ".join("---" for _ in PHRASE_COLS) + " |"]
    lines += ["| " + " | ".join(esc(r[k]) for k in PHRASE_COLS) + " |" for r in rows]
    (DATA / "phrases.md").write_text("\n".join(lines) + "\n")


def add_phrase(orig, better, why, source):
    need(better.strip(), "--better 不能为空")
    rows = read_phrases()
    n = max([int(r["id"][1:]) for r in rows if r["id"][1:].isdigit()] or [0]) + 1
    r = {"id": f"p{n:03d}", "原句": orig, "自然说法": better, "原因": why, "来源": source or f"fix {today()}",
         "下次": (today() + dt.timedelta(days=INTERVALS[0])).isoformat(), "档": 0, "加入": today().isoformat()}
    # 只追加一行：并发写入时不改动已有行
    p = DATA / "phrases.md"
    if not p.exists():
        write_phrases([])
    with open(p, "a") as f:
        f.write("| " + " | ".join(esc(r[k]) for k in PHRASE_COLS) + " |\n")
    return r


# ---------- scenes ----------

def read_scenes():
    p = DATA / "scenes.md"
    rows = []
    if not p.exists():
        return rows
    for ln in p.read_text().splitlines():
        if not ln.startswith("| s"):
            continue
        c = split_row(ln)
        if len(c) >= len(SCENE_COLS):
            rows.append(dict(zip(SCENE_COLS, c)))
    return rows


def write_scenes_header():
    (DATA / "scenes.md").write_text("# 场景库\n\n| " + " | ".join(SCENE_COLS) + " |\n| "
                                    + " | ".join("---" for _ in SCENE_COLS) + " |\n")


def add_scene(kind, text, who, channel, source):
    need(kind in SCENE_KINDS, f"--kind 只能是 {SCENE_KINDS}")
    need(text.strip(), "--text 不能为空")
    rows = read_scenes()
    n = max([int(r["id"][1:]) for r in rows if r["id"][1:].isdigit()] or [0]) + 1
    r = {"id": f"s{n:03d}", "类别": kind, "场景": text, "对象": who or "", "渠道": channel or "",
         "来源": source or "", "加入": today().isoformat()}
    if not (DATA / "scenes.md").exists():
        write_scenes_header()
    with open(DATA / "scenes.md", "a") as f:  # 只追加一行
        f.write("| " + " | ".join(esc(r[k]) for k in SCENE_COLS) + " |\n")
    return r


def scene_stats(log, rows=None):
    """每个场景练过几次、上次日期、首次通过日期，都从 practice 记录算出。"""
    out_ = []
    for r in (rows if rows is not None else read_scenes()):
        hits = sorted((e for e in log if e.get("type") == "practice" and e.get("scene") == r["id"]), key=lambda e: e["date"])
        passed = next((e["date"] for e in hits if e.get("pass") is True), None)
        out_.append({**r, "practiced": len(hits), "last": hits[-1]["date"] if hits else None, "passed": passed})
    return out_


def due_phrases(limit=DUE_LIMIT, on=None):
    on = on or today()
    rows = [r for r in read_phrases() if r["档"] < MASTERED and r["下次"] and r["下次"] <= on.isoformat()]
    rows.sort(key=lambda r: (r["下次"], r["id"]))
    return rows[:limit] if limit else rows


def mark_phrase(pid, ok, answer=None, via="lesson", inbox_id=None):
    rows = read_phrases()
    hit = [r for r in rows if r["id"] == pid]
    need(hit, f"表达本里没有 {pid}")
    r = hit[0]
    if ok is True:
        r["档"] = min(r["档"] + 1, MASTERED)
        r["下次"] = "—" if r["档"] >= MASTERED else (today() + dt.timedelta(days=INTERVALS[r["档"]])).isoformat()
    elif ok is False:
        r["档"] = 0
        r["下次"] = (today() + dt.timedelta(days=INTERVALS[0])).isoformat()
    write_phrases(rows)
    e = {"type": "review", "phrase": pid, "ok": ok, "via": via}
    if answer:
        e["answer"] = answer
    if inbox_id:
        e["inbox_id"] = inbox_id
    append_log(e)
    return r


# ---------- levels & status ----------

def levels(log):
    lv = {}
    efs = [e for e in log if e.get("type") == "efset"]
    for sk in ("reading", "listening"):
        hits = [e for e in efs if isinstance(e.get(sk), int)]
        if hits:
            e = max(hits, key=lambda e: e["date"])
            lv[sk] = {"ef": e[sk], "label": ef_band(e[sk]), "source": "EF SET", "date": e["date"]}
    for sk in ("writing", "speaking"):
        hits = [e for e in log if e.get("type") == "assess" and e.get("skill") == sk]
        if not hits:
            continue
        latest = max(hits, key=lambda e: e["date"])
        ext = [e for e in hits if e["by"] != "claude"]
        mine = [e for e in hits if e["by"] == "claude"]
        pick, gap = latest, None
        if ext and mine:
            le, lm = max(ext, key=lambda e: e["date"]), max(mine, key=lambda e: e["date"])
            gap = CEFR_EF[lm["cefr"]] - CEFR_EF[le["cefr"]]
            if abs(gap) >= 10:
                pick = le  # 模型评分和外部校准差一级以上：以外部为准
        lv[sk] = {"ef": CEFR_EF[pick["cefr"]], "label": pick["cefr"], "source": pick["by"], "date": pick["date"],
                  "model_minus_external": gap}
    return lv


def ef_band(x):
    return [b for b, lo in BAND_LINES if x >= lo][-1]


def next_band(band):
    names = [b for b, _ in BAND_LINES]
    k = names.index(band) + 1
    return BAND_LINES[k] if k < len(BAND_LINES) else None


def last_two_days(efs):
    by_day = {}
    for e in sorted(efs, key=lambda e: (e["date"], e["id"])):
        by_day[e["date"]] = e  # 同一天多次取最后一次
    return sorted(by_day.values(), key=lambda e: e["date"])[-2:]


def current_level(log, lv):
    """当前档：EF SET 不同日子两次的稳定档 → 已测各项最低 → 最近一次 EF SET → 无。"""
    efs = [e for e in log if e.get("type") == "efset"]
    two = last_two_days(efs)
    if len(two) == 2:
        x = min(e["overall"] for e in two)
        return {"label": ef_band(x), "ef": x, "source": "EF SET 两次稳定"}
    if lv:
        s = min(lv, key=lambda k: lv[k]["ef"])
        return {"label": lv[s]["label"], "ef": lv[s]["ef"], "source": f"已测最低项 {s}"}
    if two:
        return {"label": ef_band(two[0]["overall"]), "ef": two[0]["overall"], "source": "EF SET 一次"}
    return None


def target(log, level):
    """下一档目标线、离线差距、是否已稳定达线（不同日子两次 ≥ 线）。"""
    if not level:
        return None
    nb = next_band(level["label"])
    if not nb:
        return {"band": None, "line": None, "note": "已在最高档"}
    two = last_two_days([e for e in log if e.get("type") == "efset"])
    scores = [e["overall"] for e in two]
    return {"band": nb[0], "line": nb[1], "last_two": [{"date": e["date"], "overall": e["overall"]} for e in two],
            "gap": max(0, nb[1] - min(scores)) if scores else None,
            "stable": len(scores) == 2 and min(scores) >= nb[1]}


def status(on=None):
    on = on or today()
    log, bad = read_log()
    lv = levels(log)
    level = current_level(log, lv)
    prac = [e for e in log if e.get("type") == "practice"]
    week_from = (on - dt.timedelta(days=on.weekday())).isoformat()  # 本周一
    wk = [e for e in prac if week_from <= e["date"] <= on.isoformat()]
    minutes = {s: sum(e["minutes"] for e in wk if e["skill"] == s) for s in SKILLS}
    last = {s: max((e["date"] for e in prac if e["skill"] == s), default=None) for s in SKILLS}
    efs = sorted((e for e in log if e.get("type") == "efset"), key=lambda e: e["date"])
    sc = scene_stats(log)
    ph = read_phrases()
    return {
        "data": str(DATA),
        "date": on.isoformat(),
        "levels": lv,
        "level": level,
        "target": target(log, level),
        "practice": {s: {"last": last[s], "days": (on - dt.date.fromisoformat(last[s])).days if last[s] else None}
                     for s in SKILLS},
        "week": {"from": week_from, "lessons": len(wk), "minutes": minutes, "total_minutes": sum(minutes.values()),
                 "first_lesson": not wk, "new_passed_scenes": [r["id"] for r in sc if r["passed"] and r["passed"] >= week_from],
                 "new_phrases": [r["自然说法"] for r in ph if week_from <= r["加入"] <= on.isoformat()]},
        "efset": [{"date": e["date"], "overall": e["overall"], "reading": e.get("reading"), "listening": e.get("listening")}
                  for e in efs],
        "days_since_efset": (on - dt.date.fromisoformat(efs[-1]["date"])).days if efs else None,
        "phrases": {"total": len(ph), "due_today": len(due_phrases(0, on)), "mastered": sum(r["档"] >= MASTERED for r in ph)},
        "scenes": {"total": len(sc), "passed": sum(1 for r in sc if r["passed"]),
                   "never_practiced": sum(1 for r in sc if not r["practiced"])},
        "bad_log_lines": bad,
    }


# ---------- merge ----------

def merge(path):
    items = json.loads(Path(path).read_text())
    need(isinstance(items, list), "收件箱导出应为 JSON 数组")
    log, _ = read_log()
    seen = {e.get("inbox_id") for e in log if e.get("inbox_id")}
    merged, skipped, pending = [], [], []
    for it in items:
        iid = it.get("id")
        d = it.get("data", it)
        need(iid, "收件箱条目缺 id")
        if iid in seen:
            skipped.append(iid)
            continue
        kind = d.get("kind")
        if kind == "review":
            ok = d.get("ok")
            if ok is None:
                pending.append({"inbox_id": iid, "phrase": d.get("phrase"), "answer": d.get("answer")})
            try:
                mark_phrase(d["phrase"], ok, d.get("answer"), "page", iid)
            except Bad:
                append_log({"type": "review", "phrase": d.get("phrase") or "?", "ok": ok, "answer": d.get("answer"),
                            "via": "page", "inbox_id": iid, "note": "表达本里已无此条"})
        elif kind == "speaking":
            fb = d.get("feedback") or {}
            if not fb:
                pending.append({"inbox_id": iid, "prompt": d.get("prompt"), "transcript": d.get("transcript")})
            append_log({"type": "practice", "skill": "speaking", "minutes": int(d.get("minutes") or 5),
                        "title": d.get("prompt") or "Speaking (page)", "task": d.get("prompt"),
                        "answer": d.get("transcript"), "feedback": fb.get("issues", []),
                        "result": fb.get("natural_version") or "", "input": "dictation" if d.get("dictated") else "typed",
                        "inbox_id": iid, **({"date": d["at"][:10]} if d.get("at") else {})})
        else:
            raise Bad(f"收件箱条目 {iid} 的 kind 不支持：{kind!r}")
        merged.append(iid)
    return {"merged": merged, "already_merged": skipped, "pending_judgement": pending,
            "delete_from_inbox": merged + skipped}


# ---------- subtitles ----------

def to_sec(s):
    s = str(s)
    if ":" in s:
        parts = [float(x) for x in s.split(":")]
        return sum(v * 60 ** i for i, v in enumerate(reversed(parts)))
    return float(s)


def video_id(url):
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([\w-]{11})", url)
    return m.group(1) if m else (url if re.fullmatch(r"[\w-]{11}", url) else None)


def ytdlp():
    p = shutil.which("yt-dlp")
    alt = Path(os.path.expanduser("~/.local/share/uv/tools/agent-reach/bin/yt-dlp"))
    return p or (str(alt) if alt.exists() else None)


def segment(url, start, end):
    vid = video_id(url)
    need(vid, f"认不出 YouTube 视频 id：{url}")
    CACHE.mkdir(parents=True, exist_ok=True)
    vtt = CACHE / f"{vid}.en.vtt"
    if not vtt.exists():
        y = ytdlp()
        need(y, "找不到 yt-dlp（agent-reach 自带一份；或 brew install yt-dlp）")
        subprocess.run([y, "--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", "en.*,en",
                        "--sub-format", "vtt", "-o", str(CACHE / "%(id)s"), vid], capture_output=True, text=True, timeout=180)
        cands = sorted(CACHE.glob(f"{vid}.en*.vtt"))
        need(cands, f"{vid} 没有英文字幕：换一个有字幕的视频")
        if cands[0] != vtt:
            cands[0].rename(vtt)
    s0, s1 = to_sec(start), to_sec(end)
    cues, cur, last = [], None, None
    for ln in vtt.read_text().splitlines():
        m = re.match(r"(\d+):(\d+):(\d+)\.\d+ --> ", ln) or re.match(r"(\d+):(\d+)\.\d+ --> ", ln)
        if m:
            g = [int(x) for x in m.groups()]
            cur = g[0] * 3600 + g[1] * 60 + g[2] if len(g) == 3 else g[0] * 60 + g[1]
            continue
        txt = re.sub(r"<[^>]+>", "", ln).strip()
        if cur is None or not txt or ln.startswith(("WEBVTT", "Kind:", "Language:")):
            continue
        if s0 <= cur <= s1 and txt != last:
            cues.append(f"[{cur // 60:02d}:{cur % 60:02d}] {txt}")
            last = txt
    need(cues, f"{start}～{end} 之间没有字幕")
    return {"video": vid, "url": f"https://www.youtube.com/watch?v={vid}&t={int(s0)}s", "start": int(s0), "end": int(s1),
            "lines": cues, "text": " ".join(c.split("] ", 1)[1] for c in cues)}


def audio(url, start, end):
    vid = video_id(url)
    need(vid, f"认不出 YouTube 视频 id：{url}")
    s0, s1 = int(to_sec(start)), int(to_sec(end))
    need(0 <= s0 < s1, "START 要小于 END")
    AUDIO.mkdir(parents=True, exist_ok=True)
    path = AUDIO / f"{vid}-{s0}-{s1}.m4a"
    cached = path.exists() and path.stat().st_size > 0
    if not cached:
        y = ytdlp()
        need(y, "找不到 yt-dlp（agent-reach 自带一份；或 brew install yt-dlp）")
        need(shutil.which("ffmpeg"), "找不到 ffmpeg：brew install ffmpeg")
        try:
            r = subprocess.run([y, "-q", "--no-warnings", "-x", "--audio-format", "m4a", "--download-sections", f"*{s0}-{s1}",
                                "--force-keyframes-at-cuts", "-o", str(path.with_suffix(".%(ext)s")), vid],
                               capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired:
            raise Bad("音频下载超时（5 分钟）")
        need(path.exists() and path.stat().st_size > 0, "音频下载失败：" + (r.stderr or r.stdout)[-300:])
    player = shutil.which("afplay")
    return {"path": str(path), "seconds": s1 - s0, "cached": cached,
            "url": f"https://www.youtube.com/watch?v={vid}&t={s0}s",
            "play": f"afplay '{path}'" if player else None}


# ---------- save ----------

def build():
    st = status()
    log, _ = read_log()
    lessons = sorted([e for e in log if e.get("type") == "practice"], key=lambda e: (e["date"], e["id"]), reverse=True)
    data = {"status": st, "lessons": lessons, "phrases": read_phrases(), "scenes": scene_stats(log),
            "reviews": [e for e in log if e.get("type") == "review"][-200:],
            "notes": sorted([e for e in log if e.get("type") == "notes"], key=lambda e: (e["date"], e["id"]), reverse=True),
            "assess": [e for e in log if e.get("type") == "assess"], "built": dt.datetime.now().isoformat(timespec="minutes")}
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    page = TEMPLATE.read_text().replace("/*__DATA__*/null", blob)
    (DATA / ".publish.html").write_text(page)
    full = ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"></head><body>'
            + page + "</body></html>")
    (DATA / "index.html").write_text(full)
    return {"index": str(DATA / "index.html"), "publish": str(DATA / ".publish.html"),
            "artifact_url": read_profile().get("artifact_url") or None}


# ---------- git ----------

def git(*a, timeout=60):
    return subprocess.run(["git", "-C", str(DATA), *a], capture_output=True, text=True, timeout=timeout)


def init(remote):
    DATA.mkdir(parents=True, exist_ok=True)
    made = []
    for name, body in [("profile.md", PROFILE_TEMPLATE), ("log.jsonl", ""),
                       (".gitignore", "index.html\n.publish.html\n.inbox.json\n")]:
        if not (DATA / name).exists():
            (DATA / name).write_text(body)
            made.append(name)
    if not (DATA / "phrases.md").exists():
        write_phrases([])
        made.append("phrases.md")
    if not (DATA / "scenes.md").exists():
        write_scenes_header()
        made.append("scenes.md")
    if not (DATA / ".git").exists():
        need(git("init", "-b", "main").returncode == 0, "git init 失败")
        made.append(".git")
    if remote:
        git("remote", "remove", "origin")
        need(git("remote", "add", "origin", remote).returncode == 0, "设置 origin 失败")
    return {"data": str(DATA), "created": made, "remote": git("remote", "get-url", "origin").stdout.strip() or None}


def describe_staged():
    """按暂存的改动写提交信息：subject 列出这次记了什么，body 逐条列出。全局 commit-msg hook 拦空泛的 subject。"""
    added = [ln[1:] for ln in git("diff", "--cached", "-U0", "--", "log.jsonl").stdout.splitlines()
             if ln.startswith("+{")]
    entries = []
    for ln in added:
        try:
            entries.append(json.loads(ln))
        except json.JSONDecodeError:
            pass
    ph = git("diff", "--cached", "-U0", "--", "phrases.md").stdout.splitlines()
    new_ids = {ln.split("|")[1].strip() for ln in ph if ln.startswith("+| p")}
    old_ids = {ln.split("|")[1].strip() for ln in ph if ln.startswith("-| p")}
    new_phrases = len(new_ids - old_ids)
    parts, body = [], []
    for e in entries:
        t = e.get("type")
        if t == "practice":
            sc = f" [{e['scene']}{' passed' if e.get('pass') else ''}]" if e.get("scene") else ""
            body.append(f"- {e['date']} {e['skill']} lesson: {e.get('title', '')} ({e.get('minutes')} min){sc}")
        elif t == "efset":
            body.append(f"- {e['date']} EF SET {e['overall']}")
        elif t == "assess":
            body.append(f"- {e['date']} {e['skill']} assessed {e['cefr']} by {e['by']}")
        elif t == "notes":
            body.append(f"- {e['date']} lesson notes: {e.get('title', '')} ({len(e.get('items', []))} items)")
    skills = sorted({e["skill"] for e in entries if e.get("type") == "practice"})
    if skills:
        parts.append(" and ".join(skills) + " lesson" + ("s" if len(skills) > 1 else ""))
    for e in entries:
        if e.get("type") == "efset":
            parts.append(f"EF SET {e['overall']}")
    if any(e.get("type") == "notes" for e in entries):
        parts.append("lesson notes")
    reviews = sum(1 for e in entries if e.get("type") == "review")
    if reviews:
        parts.append(f"{reviews} phrase review" + ("s" if reviews > 1 else ""))
    if new_phrases:
        parts.append(f"{new_phrases} new phrase" + ("s" if new_phrases > 1 else ""))
        body.append(f"- {parts[-1]} added to phrases.md")
    if reviews:
        body.append(f"- {reviews} phrase review{'s' if reviews > 1 else ''} rescheduled")
    sc = git("diff", "--cached", "-U0", "--", "scenes.md").stdout.splitlines()
    new_scenes = sum(1 for ln in sc if ln.startswith("+| s"))
    if new_scenes:
        parts.append(f"{new_scenes} new scene" + ("s" if new_scenes > 1 else ""))
        body.append(f"- {parts[-1]} added to scenes.md")
    if not parts:
        parts.append("profile and phrase schedule edits")
    subject = f"chore: log {today()} " + ", ".join(parts)
    if len(subject) > 72:
        subject = subject[:69].rstrip(" ,") + "..."
    return subject + ("\n\n" + "\n".join(body) if body else "")


def backup(msg):
    need((DATA / ".git").exists(), "数据目录还不是 git 仓：先运行 init")
    git("add", "-A")
    committed = git("diff", "--cached", "--quiet").returncode != 0
    if committed:
        r = git("commit", "-m", msg or describe_staged())
        need(r.returncode == 0, "提交失败：" + (r.stderr or r.stdout)[-300:])
    if not git("remote", "get-url", "origin").stdout.strip():
        return {"committed": committed, "push": "no-remote"}
    try:
        r = git("push", "-u", "origin", "HEAD", timeout=90)
        push = "pushed" if r.returncode == 0 else "failed"
        err = None if r.returncode == 0 else (r.stderr or r.stdout)[-300:]
    except subprocess.TimeoutExpired:
        push, err = "failed", "push 超时"
    res = {"committed": committed, "push": push, "head": git("rev-parse", "--short", "HEAD").stdout.strip()}
    if err:
        res["error"] = err
        res["note"] = "本地提交已保留，下次 save 会一起推送"
    return res


def save(msg):
    page = build()  # 先生成页面再提交：页面不入库，但要和这次记录同步
    return {**page, **backup(msg)}


# ---------- cli ----------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("init"); p.add_argument("--remote")
    sp.add_parser("status")
    p = sp.add_parser("due"); p.add_argument("--limit", type=int, default=DUE_LIMIT)
    p = sp.add_parser("mark"); p.add_argument("id"); p.add_argument("result", choices=["ok", "fail"])
    p.add_argument("--answer"); p.add_argument("--via", default="lesson", choices=["lesson", "page"])
    p = sp.add_parser("phrase"); p.add_argument("action", choices=["add"]); p.add_argument("--orig", default="")
    p.add_argument("--better", required=True); p.add_argument("--why", default=""); p.add_argument("--source")
    p = sp.add_parser("scene"); p.add_argument("action", choices=["add", "list"])
    p.add_argument("--kind", choices=SCENE_KINDS); p.add_argument("--text", default="")
    p.add_argument("--who"); p.add_argument("--channel"); p.add_argument("--source")
    p = sp.add_parser("log"); p.add_argument("json")
    p = sp.add_parser("merge"); p.add_argument("file")
    for name in ("segment", "audio"):
        p = sp.add_parser(name); p.add_argument("url"); p.add_argument("start"); p.add_argument("end")
    p = sp.add_parser("save"); p.add_argument("-m", "--message")
    a = ap.parse_args()
    try:
        if a.cmd == "init":
            out({"ok": True, **init(a.remote)})
        read_profile()  # 其余子命令都要求已 init
        if a.cmd == "status":
            out({"ok": True, **status()})
        if a.cmd == "due":
            out({"ok": True, "due": due_phrases(a.limit)})
        if a.cmd == "mark":
            out({"ok": True, "phrase": mark_phrase(a.id, a.result == "ok", a.answer, a.via)})
        if a.cmd == "phrase":
            out({"ok": True, "phrase": add_phrase(a.orig, a.better, a.why, a.source)})
        if a.cmd == "scene" and a.action == "add":
            out({"ok": True, "scene": add_scene(a.kind, a.text, a.who, a.channel, a.source)})
        if a.cmd == "scene":
            log, _ = read_log()
            rows = [r for r in read_scenes() if not a.kind or r["类别"] == a.kind]
            out({"ok": True, "scenes": scene_stats(log, rows)})
        if a.cmd == "log":
            out({"ok": True, "entry": append_log(json.loads(a.json))})
        if a.cmd == "merge":
            out({"ok": True, **merge(a.file)})
        if a.cmd == "segment":
            out({"ok": True, **segment(a.url, a.start, a.end)})
        if a.cmd == "audio":
            out({"ok": True, **audio(a.url, a.start, a.end)})
        if a.cmd == "save":
            out({"ok": True, **save(a.message)})
    except (Bad, ValueError, json.JSONDecodeError) as e:
        out({"ok": False, "error": str(e)}, 1)


if __name__ == "__main__":
    main()
