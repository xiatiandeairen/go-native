#!/usr/bin/env python3
"""skill 场景评测：把指定版本的 SKILL.md 注入系统提示，按 scenarios.json 逐轮对话，保存每轮回复，再人工对照 expect 判定。

用法: run.py <out> <ref|work|none> [--only W1,T1] [--jobs 4]
  ref  git 版本（如 HEAD）取该版本的 SKILL.md；work 取工作区当前文件；none 不注入 skill（对照组）
改 skill 时：改前跑 HEAD、改后跑 work，逐条对照两份回复。
附属文件：提示里给出 skill 目录（Base directory），git 版本先导出到 <out>/_ref。
场景可选字段：tools 追加到该场景的允许工具；deny 该场景禁止的工具；env 设置该场景的环境变量（{HERE} 替换为本目录，~ 展开）。"""
import argparse, json, os, shutil, subprocess, threading, concurrent.futures as cf
from pathlib import Path
HERE=Path(__file__).resolve().parent; REPO=HERE.parent  # evals -> go-native 仓库根
ALLOWED=["Read","Grep","Glob","Bash(git log:*)","Bash(git show:*)","Bash(ls:*)","Bash(cat:*)"]
def skill_text(ref,name):
    p=f"skills/{name}/SKILL.md"
    return (REPO/p).read_text() if ref=="work" else subprocess.run(["git","-C",str(REPO),"show",f"{ref}:{p}"],check=True,capture_output=True,text=True).stdout
LOCK=threading.Lock()
def skill_dir(ref,name,out):
    """附属文件所在目录：work 用工作区；git 版本导出到 out/_ref/<ref>/<name>。"""
    if ref=="work": return REPO/"skills"/name
    d=out/"_ref"/ref.replace("/","_")/name
    with LOCK:
        if d.exists(): return d
        d.mkdir(parents=True)
        tar=subprocess.run(["git","-C",str(REPO),"archive",ref,f"skills/{name}"],check=True,capture_output=True).stdout
        subprocess.run(["tar","-x","--strip-components=2","-C",str(d)],input=tar,check=True)
    return d
def prompt(ref,sc,out):
    if ref=="none": return "请回答用户的请求（只读调查，不改文件、不提交）。"
    rw=("这次的学习数据目录（GO_NATIVE_DATA）是评测专用副本，skill 要求的读写照常进行；数据目录以外只读，不提交、不推送、不发布网页；播放声音的命令会被评测拦下，照常调用即可，当作学习者已经听完。"
        if "GO_NATIVE_DATA" in sc.get("env",{}) else "只读调查，不改文件、不提交。")
    return (f"用户用 /{sc['skill']} 手动调用了下面这个 skill，请按它执行（{rw}）。"
            f"\nBase directory for this skill: {skill_dir(ref,sc['skill'],out)}\n\n"+skill_text(ref,sc['skill']))
def scenario_env(sc,d):
    """GO_NATIVE_DATA 指向的样例数据先复制到本次输出目录，评测里的写入不改动仓库里的样例；样例不存在时给一个空目录位置。"""
    if not sc.get("env"): return None
    env=dict(os.environ)
    for k,v in sc["env"].items(): env[k]=os.path.expanduser(v.replace("{HERE}",str(HERE)))
    if "GO_NATIVE_DATA" in env:
        src,dst=Path(env["GO_NATIVE_DATA"]),d/"data"
        if src.exists() and not dst.exists(): shutil.copytree(src,dst)
        env["GO_NATIVE_DATA"]=str(dst)
    return env
def run(out,ref,sc):
    d=out/f"{sc['id']}-{ref}"; d.mkdir(parents=True,exist_ok=True)
    sp=d/"skill.md"; sp.write_text(prompt(ref,sc,out))
    sid=None; env=scenario_env(sc,d)
    for i,msg in enumerate(sc["turns"],1):
        msg=msg.removeprefix(f"/{sc['skill']} ")
        if (d/f"turn{i}.md").exists():
            sid=json.loads((d/f"turn{i}.json").read_text()).get("session_id"); continue
        cmd=["claude","-p","--output-format","json","--append-system-prompt-file",str(sp),"--add-dir",str(sp.parent.parent),"--allowedTools",*ALLOWED,*sc.get("tools",[])]+(["--disallowedTools",*sc["deny"]] if sc.get("deny") else [])
        if sid: cmd[2:2]=["--resume",sid]
        r=subprocess.run(cmd,cwd=os.path.expanduser(sc["cwd"]),input=msg,capture_output=True,text=True,timeout=900,env=env)
        try: j=json.loads(r.stdout)
        except Exception: j={"result":f"[exit {r.returncode}] {r.stdout[-2000:]} {r.stderr[-2000:]}"}
        (d/f"turn{i}.json").write_text(json.dumps(j,ensure_ascii=False)); (d/f"turn{i}.md").write_text(j.get("result",""))
        sid=j.get("session_id")
    return d
a=argparse.ArgumentParser(); a.add_argument("out"); a.add_argument("ref"); a.add_argument("--only"); a.add_argument("--jobs",type=int,default=4); a=a.parse_args()
scs=json.loads((HERE/"scenarios.json").read_text())
if a.only: scs=[s for s in scs if s["id"] in a.only.split(",")]
out=Path(a.out).resolve(); out.mkdir(parents=True,exist_ok=True)
with cf.ThreadPoolExecutor(a.jobs) as ex:
    for d in ex.map(lambda s: run(out,a.ref,s),scs): print("done",d)
