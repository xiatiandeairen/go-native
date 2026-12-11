<div align="center">

# Go Native

**给 Claude Code 和 Codex 用的私人英语教练 skill。**

每天一节 15～20 分钟、取材于你自己工作和生活场景的小课，<br>
批改你在工作里写的英文，考试分数和实际使用两条线的进步都看得见。

[![Claude Code skill](https://img.shields.io/badge/Claude%20Code-skill-d97757)](#安装)
[![Codex skill](https://img.shields.io/badge/Codex-skill-black)](#安装)
[![Python](https://img.shields.io/badge/python-3%20stdlib-3776ab?logo=python&logoColor=white)](skills/go-native/scripts/gn.py)
[![Skill language](https://img.shields.io/badge/skill%20text-Chinese-lightgrey)](skills/go-native/SKILL.md)
[![License](https://img.shields.io/badge/license-MIT%20%2F%20Apache--2.0-blue)](#许可证)

[English](README.md) · 简体中文

[快速开始](#快速开始) · [用法](#用法) · [原理](#原理) · [设计依据](docs/design.md)

</div>

<br>

> **演示还没录。** 下面是按 skill 的上课流程写的示意对话，不是真实会话的截取。

```text
你     /go-native
教练   今天练听力，约 18 分钟。听力 4 天没练了，另有 3 条表达到期。
       热身：用你自己的话说——你想让同事午饭前看一下你的改动。
你     Could you take a look at my PR before lunch?
教练   很自然，记为掌握。
       这段的关键词：offload、on disk。（25 秒慢速片段，本机播放中……）
       你听到了什么？
你     He says the app moves big jobs to the background so the UI is fast.
教练   大意对了。漏了 "offload … to a worker"（连读）。现在用 offload 和 on disk
       给同事写两句，说说这段讲了什么。
你     ……第一版……
教练   你写的 → 母语者的说法 → 一句原因（最多 5 处）。现在不看改写版，再写一遍。
你     ……第二版……
教练   [两版并排，变好的地方，还剩的一处问题]
       笔记已保存。今天能用 offload 描述后台任务了，新增 2 条表达。
```

## 目录

- [为什么需要 Go Native](#为什么需要-go-native)
- [快速开始](#快速开始)
- [安装](#安装)
- [用法](#用法)
- [原理](#原理)
- [它会运行什么](#它会运行什么)
- [参与开发](#参与开发)
- [许可证](#许可证)

## 为什么需要 Go Native

你每天在工作里用英文，但练习 app 教的是通用句子，请老师要约时间，而且你一直看不出自己到底有没有进步。Go Native 把你本来就开着的 agent 变成教练：计划、记录、提醒都由它做，你只在作答时动手。

| 问题 | Go Native 怎么做 |
| --- | --- |
| 练习材料和你的工作无关 | 写和说的题目出自你自己的场景库（谁、什么事、什么渠道）：第一节课问三个问题建起来，之后从你贴来的消息里继续加 |
| 一节课下来说不出学到了什么 | 每节课都是"输入 → 产出 → 重做"：从一段听力或阅读里学 2～4 个说法，在一个场景里用上，再不看改写版重写一遍，两版并排对比 |
| 材料太难或太简单 | 难度跟着水平走；只听懂零星词时，切短片段、先给关键词或换素材，而不是反复重播 |
| 批改含糊 | 每处都是"你写的 → 母语者在这个场景的说法 → 一句原因"，最多 5 处，最重要的在前 |
| 进步看不见 | 两条线：EF SET 分数对照下一档（B2 51、C1 61、C2 71；不同日子两次达线算稳定），以及已经通过的场景 |
| 计划和记录太琐碎 | agent 决定练什么，按 1/3/7/14 天的间隔排表达本复习，写周报，保存所有记录 |

它只评内容和表达，不评发音：文字转写判断不了你的发音。改写只给你本人看，发不发由你决定。

## 快速开始

```bash
git clone https://github.com/xiatiandeairen/go-native.git
mkdir -p ~/.claude/skills
ln -s "$PWD/go-native/skills/go-native" ~/.claude/skills/go-native
```

然后在 Claude Code 里：

```text
/go-native
```

第一次运行时，教练会建好数据目录，问你三个关于在哪里用英文的问题（用中文答就行），据此建 3～6 条场景，然后开始第一节课。

## 安装

### 环境要求

- Python 3 和 git。辅助脚本只用标准库。
- 可选，练听力用：[`yt-dlp`](https://github.com/yt-dlp/yt-dlp) 和 `ffmpeg` 从带英文字幕的 YouTube 视频里截一段，`afplay`（macOS）在本机播放，`agent-reach` 让 agent 搜 YouTube（它自带一份 `yt-dlp`）。缺了这些，当天改练阅读，并告诉你原因。

skill 的指令用中文写。讲解语言跟着水平走：B1～B2 用中文讲解、英文举例，C1 起全英文。

### Claude Code

```bash
ln -s /path/to/go-native/skills/go-native ~/.claude/skills/go-native
```

### Codex

```bash
mkdir -p ~/.agents/skills
ln -s /path/to/go-native/skills/go-native ~/.agents/skills/go-native
```

两边都关掉了隐式调用（`SKILL.md` 里 `disable-model-invocation: true`，`agents/openai.yaml` 里 `allow_implicit_invocation: false`）：只有你主动调用时教练才会运行。

## 用法

| 你说 | 会发生什么 |
| --- | --- |
| `/go-native` | 一节每日小课：先用到期表达热身（约 3 分钟），再在你的一个场景里做"输入 → 产出 → 重做"（约 15 分钟），给笔记，一行收尾 |
| `/go-native long` | 一节听、读、写、说都练到的完整课，每项都有产出和反馈；约 50 分钟，超时也不砍掉某一项 |
| `/go-native fix <英文>` | 给出母语者会写的版本，下面逐条"原句片段 → 自然说法 · 原因"；最多 3 条可复用的表达记进表达本 |
| `/go-native score <成绩>` | 记录 EF SET、Write & Improve 或真人评分；告诉你当前档、离下一档目标线差几分、是否已稳定 |
| `/go-native week` | 周报：考试线和实用线、本周学会的说法、练习节数和分钟、表达本情况、下周重点 |

例子：

```text
/go-native fix Please help to review this PR, I have fixed the crash which happens when user login.
/go-native score EF SET 48
/go-native week
```

每周第一节课收尾时附三行周报；距上次 EF SET 约两周后，教练会提一句可以去考。你也可以直接说想练什么，或者"加个场景：……"。

### 数据放在哪里

全部在本地：`$XDG_DATA_HOME/go-native/`（默认 `~/.local/share/go-native/`，可用 `GO_NATIVE_DATA` 改）。这是一个 git 仓库，每节课在本地提交一次，从不推送。

| 文件 | 存什么 |
| --- | --- |
| `log.jsonl` | 事件：练习、每节课的笔记、EF SET 成绩、评分、表达复习 |
| `scenes.md` | 你的场景库 |
| `phrases.md` | 表达本和复习排期 |
| `profile.md` | 你的目标、备注和当前判断 |
| `index.html` | 保存时生成的回看页面：概览、课程、表达本 |

字幕和音频片段缓存在 `$XDG_CACHE_HOME/go-native/`。

## 原理

```mermaid
flowchart LR
    U["/go-native"] --> M["agent 决定<br/>练什么、出题、<br/>讲解、反馈"]
    M <--> G["gn.py<br/>事实 · 带校验的记录 ·<br/>片段 · 保存"]
    G <--> D[("本地数据目录<br/>git 仓")]
```

- 模型是执行大脑：练什么、多难、用什么语言讲、场景算不算通过，都由它判断。`gn.py` 只提供事实（`status`、`due`）、带校验的写入（`log`、`phrase`、`scene`、`mark`）和媒体（`segment`、`audio`），保证数据一致。
- 当前档、下一档目标、已通过的场景和本周统计每次从记录现算，不另存。
- 在 Claude 里、有 Artifact 工具时，回看页面可以发布成私有 artifact，你在手机上复习表达、口述作答；结果在下一节课开始时合并回数据目录。Codex 里用本地的 `index.html`。

被否决的做法和理由见 [docs/design.md](docs/design.md)。

## 它会运行什么

- `python3 skills/go-native/scripts/gn.py <子命令>`：读写你的数据都经过它（`--help` 列出全部子命令）。
- `git`：只在数据目录里，用来在本地提交每节课。
- 练听力时：`yt-dlp` 从 YouTube 取字幕和音频，`ffmpeg` 截取，`afplay` 播放。脚本自己的网络请求只有这些。
- 生成的页面打开时从 Google Fonts 加载字体。

## 参与开发

```bash
python3 -m unittest discover -s tests     # gn.py 的行为测试，在临时目录里跑
```

[`evals/run.py`](evals/run.py) 检查 skill 的行为：把某个版本的 `SKILL.md` 注入 agent 会话，用 `evals/fixtures/` 里的样例数据逐轮跑 [`evals/scenarios.json`](evals/scenarios.json) 里的场景，保存每轮回复用来对照。改 skill 时，改前跑 `HEAD`、改后跑 `work`，对比两份结果。

## 许可证

可任选 [Apache License, Version 2.0](LICENSE-APACHE) 或 [MIT license](LICENSE-MIT)。
