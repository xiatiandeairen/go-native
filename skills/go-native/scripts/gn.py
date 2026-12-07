#!/usr/bin/env python3
"""go-native 数据脚本：记录、表达本排期、选课、状态、收件箱合并、字幕片段、生成页面、备份。

数据目录默认 $XDG_DATA_HOME/go-native（未设时 ~/.local/share/go-native），可用环境变量 GO_NATIVE_DATA 改。
字幕缓存在 $XDG_CACHE_HOME/go-native/subs。只用 Python 标准库。
每个子命令成功时打印一个 JSON 对象、退出码 0；输入不合法时打印 {"ok": false, "error": ...}、退出码 1。

子命令:
  init [--remote URL]        建目录、模板文件和 git 仓；--remote 设置 origin
  log JSON                   追加一条记录，自动补 id 和 date；类型与字段见下
  phrase add --orig --better --why [--source]   表达本追加一行，明天第一次复习
  due [--limit 5]            到期表达，最旧的在前
  mark ID ok|fail [--answer TEXT] [--via lesson|page]   记一次复习并重排下次日期
  next                       今天主练哪一项及原因；missing 列出还没有基线的项（不挡选课）
  status                     四项水平、EF SET 稳定性、本周练习、校准偏差、表达本统计
  merge FILE                 合并收件箱导出（JSON 数组），返回已合并和待判的收件箱 id
  segment URL START END      取 YouTube 英文字幕在 START～END（秒或 mm:ss）的片段
  build                      生成 index.html（本地打开）和 .publish.html（发布用）
  backup [-m MESSAGE]        git 提交全部改动并推送；推送失败时本地提交保留

log 的类型（JSON 字段）:
  practice  skill(listening|reading|writing|speaking) minutes title
            [source{url,label,start,end}] [task] [answer] [feedback[{said,better,why}]] [result] [input(typed|dictation)]
  efset     overall [reading] [listening]               （0～100）
  assess    skill(writing|speaking) cefr(A2|B1|B2|C1|C2) by(claude|write-and-improve|human) [note]
  scene     goal(G2|G3|G4|G5) check result(pass|fail) [note]
  review    phrase ok(true|false|null) [answer] [via]  （通常由 mark/merge 写入）
"""
import argparse, datetime as dt, json, os, re, shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE.parent / "assets" / "template.html"
XDG_DATA = os.environ.get("XDG_DATA_HOME") or "~/.local/share"
XDG_CACHE = os.environ.get("XDG_CACHE_HOME") or "~/.cache"
DATA = Path(os.path.expanduser(os.environ.get("GO_NATIVE_DATA") or f"{XDG_DATA}/go-native"))
CACHE = Path(os.path.expanduser(f"{XDG_CACHE}/go-native/subs"))

SKILLS = ["listening", "reading", "writing", "speaking"]
CEFR_EF = {"A2": 35, "B1": 45, "B2": 55, "C1": 65, "C2": 75}  # EF SET 分档取中值；摸底后在 profile.md 复核
C1_LINE, C2_LINE = 61, 71
INTERVALS = [1, 3, 7, 14]  # 档 0 新加 → 1 天后；档 k 答对 → 档 k+1，隔 INTERVALS[k+1] 天；档 4 = 掌握
MASTERED = 4
STALE_DAYS = 7
EFSET_EVERY = 14
PHRASE_COLS = ["id", "原句", "自然说法", "原因", "来源", "下次", "档"]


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
checkpoint_c1: 2027-01-31
target_c2: 2027-09-30
daily_minutes: 60
artifact_url:
---
# English profile

目标：一月底 EF SET 稳定 C1（不同日子两次都 ≥61）；约 2027 Q3 稳定 C2（≥71）；长期四项达到母语者水平。
每天 1～2 小时（含工作中用 fix）。进度落后时只报差距，要不要加快由本人决定。

## 当前判断

（有基线后填写：四项基线、弱点类型、时间线和 CEFR→EF 换算是否需要校准）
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
    need(t in {"practice", "efset", "assess", "scene", "review"}, f"type 不支持：{t!r}")
    if t == "practice":
        need(e.get("skill") in SKILLS, f"practice.skill 只能是 {SKILLS}")
        need(isinstance(e.get("minutes"), int) and e["minutes"] > 0, "practice.minutes 应为正整数")
        need(e.get("title"), "practice.title 缺失")
        for f in e.get("feedback", []):
            need(isinstance(f, dict) and f.get("better"), "practice.feedback 每项要有 better")
        need(e.get("input", "typed") in {"typed", "dictation"}, "practice.input 只能是 typed|dictation")
    elif t == "efset":
        for k in ("overall", "reading", "listening"):
            if k in e or k == "overall":
                need(isinstance(e.get(k), int) and 0 <= e[k] <= 100, f"efset.{k} 应为 0～100 的整数")
    elif t == "assess":
        need(e.get("skill") in {"writing", "speaking"}, "assess.skill 只能是 writing|speaking")
        need(e.get("cefr") in CEFR_EF, f"assess.cefr 只能是 {list(CEFR_EF)}")
        need(e.get("by") in {"claude", "write-and-improve", "human"}, "assess.by 只能是 claude|write-and-improve|human")
    elif t == "scene":
        need(e.get("goal") in {"G2", "G3", "G4", "G5"}, "scene.goal 只能是 G2～G5")
        need(e.get("check"), "scene.check 缺失")
        need(e.get("result") in {"pass", "fail"}, "scene.result 只能是 pass|fail")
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
    esc = lambda s: str(s).replace("|", "\\|").replace("\n", " ")
    lines = ["# 表达本", "", "| " + " | ".join(PHRASE_COLS) + " |", "| " + " | ".join("---" for _ in PHRASE_COLS) + " |"]
    lines += ["| " + " | ".join(esc(r[k]) for k in PHRASE_COLS) + " |" for r in rows]
    (DATA / "phrases.md").write_text("\n".join(lines) + "\n")


def add_phrase(orig, better, why, source):
    need(better.strip(), "--better 不能为空")
    rows = read_phrases()
    n = max([int(r["id"][1:]) for r in rows if r["id"][1:].isdigit()] or [0]) + 1
    r = {"id": f"p{n:03d}", "原句": orig, "自然说法": better, "原因": why, "来源": source or f"fix {today()}",
         "下次": (today() + dt.timedelta(days=INTERVALS[0])).isoformat(), "档": 0}
    # 只追加一行：并发写入时不改动已有行
    p = DATA / "phrases.md"
    if not p.exists():
        write_phrases([])
    esc = lambda s: str(s).replace("|", "\\|").replace("\n", " ")
    with open(p, "a") as f:
        f.write("| " + " | ".join(esc(r[k]) for k in PHRASE_COLS) + " |\n")
    return r


def due_phrases(limit=5, on=None):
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
    return "C2" if x >= 71 else "C1" if x >= 61 else "B2" if x >= 51 else "B1" if x >= 41 else "A2" if x >= 31 else "A1"


def last_practice(log):
    d = {}
    for e in log:
        if e.get("type") == "practice":
            d[e["skill"]] = max(d.get(e["skill"], ""), e["date"])
    return d


def pick_next(log, on=None):
    on = on or today()
    lv = levels(log)
    missing = [s for s in SKILLS if s not in lv]  # 没测过的项不挡选课，按最低水平对待
    lp = last_practice(log)
    age = {s: (on - dt.date.fromisoformat(lp[s])).days if s in lp else 10**6 for s in SKILLS}
    stale = [s for s in SKILLS if age[s] >= STALE_DAYS]
    pool = stale or SKILLS
    s = min(pool, key=lambda s: (lv[s]["ef"] if s in lv else -1, -age[s]))
    if stale:
        why = f"{s} 已 {'从未练过' if age[s] >= 10**6 else str(age[s]) + ' 天没练'}（超过 {STALE_DAYS} 天优先）"
    elif s in missing:
        why = f"{s} 还没有基线，先练它"
    else:
        why = f"{s} 当前最低（约 EF {lv[s]['ef']}，{lv[s]['label']}）"
    return {"skill": s, "reason": why, "missing": missing, "levels": {k: v["ef"] for k, v in lv.items()}}


def stability(efs, line):
    by_day = {}
    for e in sorted(efs, key=lambda e: (e["date"], e["id"])):
        by_day[e["date"]] = e  # 同一天多次取最后一次
    last2 = sorted(by_day.values(), key=lambda e: e["date"])[-2:]
    ok = len(last2) == 2 and all(e["overall"] >= line for e in last2)
    return {"stable": ok, "last_two": [{"date": e["date"], "overall": e["overall"]} for e in last2], "line": line}


def status(on=None):
    on = on or today()
    meta = read_profile()
    log, bad = read_log()
    efs = [e for e in log if e.get("type") == "efset"]
    week_from = (on - dt.timedelta(days=6)).isoformat()
    wk = [e for e in log if e.get("type") == "practice" and e["date"] >= week_from]
    minutes = {s: sum(e["minutes"] for e in wk if e["skill"] == s) for s in SKILLS}
    last_ef = max((e["date"] for e in efs), default=None)
    ph = read_phrases()
    c1, c2 = stability(efs, C1_LINE), stability(efs, C2_LINE)
    return {
        "data": str(DATA),
        "date": on.isoformat(),
        "checkpoint_c1": meta.get("checkpoint_c1"), "target_c2": meta.get("target_c2"),
        "levels": levels(log),
        "c1": c1, "c2": c2,
        "gap_to_c1": None if not c1["last_two"] else max(0, C1_LINE - min(e["overall"] for e in c1["last_two"])),
        "efset": [{"date": e["date"], "overall": e["overall"], "reading": e.get("reading"), "listening": e.get("listening")}
                  for e in sorted(efs, key=lambda e: e["date"])],
        "days_since_efset": None if not last_ef else (on - dt.date.fromisoformat(last_ef)).days,
        "efset_due": last_ef is None or (on - dt.date.fromisoformat(last_ef)).days >= EFSET_EVERY,
        "week": {"minutes": minutes, "total_minutes": sum(minutes.values()), "lessons": len(wk)},
        "scenes": [e for e in log if e.get("type") == "scene"][-10:],
        "phrases": {"total": len(ph), "due_today": len(due_phrases(0, on)), "mastered": sum(r["档"] >= MASTERED for r in ph)},
        "bad_log_lines": bad,
        "next": pick_next(log, on),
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


# ---------- build ----------

def build():
    st = status()
    log, _ = read_log()
    lessons = sorted([e for e in log if e.get("type") == "practice"], key=lambda e: (e["date"], e["id"]), reverse=True)
    data = {"status": st, "lessons": lessons, "phrases": read_phrases(),
            "reviews": [e for e in log if e.get("type") == "review"][-200:],
            "assess": [e for e in log if e.get("type") == "assess"], "built": dt.datetime.now().isoformat(timespec="minutes")}
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    page = TEMPLATE.read_text().replace("/*__DATA__*/null", blob)
    (DATA / ".publish.html").write_text(page)
    full = ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"></head><body>'
            + page + "</body></html>")
    (DATA / "index.html").write_text(full)
    return {"index": str(DATA / "index.html"), "publish": str(DATA / ".publish.html"),
            "artifact_url": read_profile().get("artifact_url") or None, "bytes": len(full)}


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
            body.append(f"- {e['date']} {e['skill']} lesson: {e.get('title', '')} ({e.get('minutes')} min)")
        elif t == "efset":
            body.append(f"- {e['date']} EF SET {e['overall']}")
        elif t == "assess":
            body.append(f"- {e['date']} {e['skill']} assessed {e['cefr']} by {e['by']}")
        elif t == "scene":
            body.append(f"- {e['date']} scene check {e['goal']}: {e['result']}")
    skills = sorted({e["skill"] for e in entries if e.get("type") == "practice"})
    if skills:
        parts.append(" and ".join(skills) + " lesson" + ("s" if len(skills) > 1 else ""))
    for e in entries:
        if e.get("type") == "efset":
            parts.append(f"EF SET {e['overall']}")
    reviews = sum(1 for e in entries if e.get("type") == "review")
    if reviews:
        parts.append(f"{reviews} phrase review" + ("s" if reviews > 1 else ""))
    if new_phrases:
        parts.append(f"{new_phrases} new phrase" + ("s" if new_phrases > 1 else ""))
        body.append(f"- {parts[-1]} added to phrases.md")
    if reviews:
        body.append(f"- {reviews} phrase review{'s' if reviews > 1 else ''} rescheduled")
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
        res["note"] = "本地提交已保留，下次 backup 会一起推送"
    return res


# ---------- cli ----------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("init"); p.add_argument("--remote")
    p = sp.add_parser("log"); p.add_argument("json")
    p = sp.add_parser("phrase"); p.add_argument("action", choices=["add"]); p.add_argument("--orig", default="")
    p.add_argument("--better", required=True); p.add_argument("--why", default=""); p.add_argument("--source")
    p = sp.add_parser("due"); p.add_argument("--limit", type=int, default=5)
    p = sp.add_parser("mark"); p.add_argument("id"); p.add_argument("result", choices=["ok", "fail"])
    p.add_argument("--answer"); p.add_argument("--via", default="lesson")
    sp.add_parser("next"); sp.add_parser("status")
    p = sp.add_parser("merge"); p.add_argument("file")
    p = sp.add_parser("segment"); p.add_argument("url"); p.add_argument("start"); p.add_argument("end")
    sp.add_parser("build")
    p = sp.add_parser("backup"); p.add_argument("-m", "--message")
    a = ap.parse_args()
    try:
        if a.cmd == "init":
            out({"ok": True, **init(a.remote)})
        read_profile()  # 其余子命令都要求已 init
        if a.cmd == "log":
            out({"ok": True, "entry": append_log(json.loads(a.json))})
        if a.cmd == "phrase":
            out({"ok": True, "phrase": add_phrase(a.orig, a.better, a.why, a.source)})
        if a.cmd == "due":
            out({"ok": True, "due": due_phrases(a.limit)})
        if a.cmd == "mark":
            out({"ok": True, "phrase": mark_phrase(a.id, a.result == "ok", a.answer, a.via)})
        if a.cmd == "next":
            log, bad = read_log()
            out({"ok": True, "data": str(DATA), **pick_next(log), "bad_log_lines": bad})
        if a.cmd == "status":
            out({"ok": True, **status()})
        if a.cmd == "merge":
            out({"ok": True, **merge(a.file)})
        if a.cmd == "segment":
            out({"ok": True, **segment(a.url, a.start, a.end)})
        if a.cmd == "build":
            out({"ok": True, **build()})
        if a.cmd == "backup":
            out({"ok": True, **backup(a.message)})
    except (Bad, ValueError, json.JSONDecodeError) as e:
        out({"ok": False, "error": str(e)}, 1)


if __name__ == "__main__":
    main()
