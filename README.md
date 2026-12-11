<div align="center">

# Go Native

**A personal English coach skill for Claude Code and Codex.**

A 15–20 minute daily lesson built from your own work and life scenes,<br>
fixes for the English you write at work, and progress you can see on two lines: test score and real use.

[![Claude Code skill](https://img.shields.io/badge/Claude%20Code-skill-d97757)](#install)
[![Codex skill](https://img.shields.io/badge/Codex-skill-black)](#install)
[![Python](https://img.shields.io/badge/python-3%20stdlib-3776ab?logo=python&logoColor=white)](skills/go-native/scripts/gn.py)
[![Skill language](https://img.shields.io/badge/skill%20text-Chinese-lightgrey)](skills/go-native/SKILL.md)
[![License](https://img.shields.io/badge/license-MIT%20%2F%20Apache--2.0-blue)](#license)

English · [简体中文](README.zh-CN.md)

[Quick start](#quick-start) · [Usage](#usage) · [How it works](#how-it-works) · [Design notes](docs/design.md)

</div>

<br>

> **Demo not recorded yet.** Below is an illustrative exchange written from the skill's lesson flow, not a captured session.

```text
you    /go-native
coach  Today: listening, ~18 min. You haven't practised it for 4 days, and 3 phrases are due.
       Warm-up — say it in your own sentence: you want a teammate to look at your change before lunch.
you    Could you take a look at my PR before lunch?
coach  Natural. Marked as known.
       Keywords for the clip: offload, on disk. (25 s, slow speech, playing locally…)
       What did you hear?
you    He says the app moves big jobs to the background so the UI is fast.
coach  Main idea right. You missed "offload … to a worker" (linked sounds). Now use offload and
       on disk in two sentences to a teammate about this clip.
you    ...first version...
coach  you wrote → natural version → why (up to 5 points). Now write it again without looking.
you    ...second version...
coach  [both versions side by side, what improved, one issue left]
       Notes saved. Today you learned to describe background work with "offload"; 2 new phrases.
```

## Contents

- [Why Go Native](#why-go-native)
- [Quick start](#quick-start)
- [Install](#install)
- [Usage](#usage)
- [How it works](#how-it-works)
- [What it runs](#what-it-runs)
- [Development](#development)
- [License](#license)

## Why Go Native

You use English at work every day, but practice apps teach generic sentences, a tutor needs a schedule, and you never see whether you are actually getting better. Go Native turns the agent you already have open into a coach that plans, records and reminds, so you only act when you answer.

| Problem | What Go Native does |
| --- | --- |
| Practice material has nothing to do with your job | Writing and speaking tasks come from your own scene library (who, what, which channel), built from three questions on the first lesson and grown from messages you paste |
| A lesson ends and you can't tell what you learned | Every lesson is input → output → redo: you learn 2–4 phrases from a clip or text, use them in a scene, then rewrite without looking and see both versions side by side |
| Material is too hard or too easy | Difficulty follows your level; if you only catch a few words it shortens the clip, gives keywords first or switches material instead of replaying |
| Corrections are vague | Each point is "you wrote → what a native speaker says here → one-line reason", at most 5, most important first |
| Progress is invisible | Two lines: EF SET score toward the next band (B2 51, C1 61, C2 71; two passes on different days count as stable) and scenes you have passed |
| Planning and record keeping are a chore | The agent picks what to practise, keeps the phrase book on a 1/3/7/14-day review schedule, writes the weekly report and saves everything |

It grades content and expression only, not pronunciation: a text transcript can't judge how you sound. Rewrites are only shown to you; you decide whether to send anything.

## Quick start

```bash
git clone https://github.com/xiatiandeairen/go-native.git
mkdir -p ~/.claude/skills
ln -s "$PWD/go-native/skills/go-native" ~/.claude/skills/go-native
```

Then in Claude Code:

```text
/go-native
```

On the first run the coach creates your data directory, asks three questions about where you use English (answer in Chinese if you like), builds 3–6 scenes from your answers and starts the first lesson.

## Install

### Requirements

- Python 3 and git. The helper script uses only the standard library.
- Optional, for listening practice: [`yt-dlp`](https://github.com/yt-dlp/yt-dlp) and `ffmpeg` to cut a clip from a YouTube video with English subtitles, `afplay` (macOS) to play it, and `agent-reach` for the agent to search YouTube (it also ships a copy of `yt-dlp`). Without them the lesson switches to reading and says why.

The skill instructions are written in Chinese. Explanations follow your level: Chinese explanations with English examples at B1–B2, all English from C1.

### Claude Code

```bash
ln -s /path/to/go-native/skills/go-native ~/.claude/skills/go-native
```

### Codex

```bash
mkdir -p ~/.agents/skills
ln -s /path/to/go-native/skills/go-native ~/.agents/skills/go-native
```

Implicit invocation is turned off in both (`disable-model-invocation: true` in `SKILL.md`, `allow_implicit_invocation: false` in `agents/openai.yaml`): the coach runs only when you call it.

## Usage

| You say | What happens |
| --- | --- |
| `/go-native` | A daily lesson: warm-up on due phrases (~3 min), then input → output → redo in one of your scenes (~15 min), notes, a one-line wrap-up |
| `/go-native long` | A full lesson that covers listening, reading, writing and speaking, each with output and feedback; about 50 minutes, nothing is cut if it runs over |
| `/go-native fix <English>` | A version a native speaker would write, then "original fragment → natural wording · reason" for each point; up to 3 reusable phrases go into the phrase book |
| `/go-native score <result>` | Records an EF SET, Write & Improve or human rating; tells you your band, the gap to the next band line and whether it is stable |
| `/go-native week` | Weekly report: test line and practical line, phrases learned this week, sessions and minutes, phrase book status, next week's focus |

Examples:

```text
/go-native fix Please help to review this PR, I have fixed the crash which happens when user login.
/go-native score EF SET 48
/go-native week
```

The first lesson of each week ends with a three-line weekly summary, and about two weeks after your last EF SET the coach suggests taking it again. You can also say what you want to practise, or "add a scene: …".

### Where your data lives

Everything is local, in `$XDG_DATA_HOME/go-native/` (default `~/.local/share/go-native/`, override with `GO_NATIVE_DATA`). It is a git repository; each lesson is committed locally and never pushed.

| File | Holds |
| --- | --- |
| `log.jsonl` | Events: practice, lesson notes, EF SET results, assessments, phrase reviews |
| `scenes.md` | Your scene library |
| `phrases.md` | Phrase book with review schedule |
| `profile.md` | Your goals, notes and the current assessment |
| `index.html` | Review page generated on save: overview, lessons, phrase book |

Subtitles and audio clips are cached in `$XDG_CACHE_HOME/go-native/`.

## How it works

```mermaid
flowchart LR
    U["/go-native"] --> M["Agent decides<br/>what to practise, tasks,<br/>explanations, feedback"]
    M <--> G["gn.py<br/>facts · validated records ·<br/>clips · save"]
    G <--> D[("local data dir<br/>git repo")]
```

- The model is the brain: it decides what to practise, how hard, which language to explain in, and whether a scene is passed. `gn.py` only supplies facts (`status`, `due`), validated writes (`log`, `phrase`, `scene`, `mark`) and media (`segment`, `audio`), so the data stays consistent.
- Current band, next target, passed scenes and weekly stats are computed from the log each time, not stored separately.
- In Claude, where the Artifact tool is available, the review page can be published as a private artifact so you can review phrases and dictate answers on your phone; results are merged into the data directory at the start of the next lesson. Codex uses the local `index.html` instead.

Rejected alternatives and the reasons are in [docs/design.md](docs/design.md) (Chinese).

## What it runs

- `python3 skills/go-native/scripts/gn.py <subcommand>` for every read and write of your data (`--help` lists them).
- `git` inside the data directory only, to commit each lesson locally.
- For listening: `yt-dlp` to fetch subtitles and an audio clip from YouTube, `ffmpeg` to cut it, `afplay` to play it. These are the only network requests the script makes.
- The generated page loads its fonts from Google Fonts when you open it.

## Development

```bash
python3 -m unittest discover -s tests     # gn.py behaviour, runs in a temp directory
```

[`evals/run.py`](evals/run.py) checks the skill's behaviour: it injects a version of `SKILL.md` into an agent session, plays the scenarios in [`evals/scenarios.json`](evals/scenarios.json) against sample data in `evals/fixtures/`, and saves each reply for comparison. When changing the skill, run it on `HEAD` before and on `work` after, and compare the two.

## License

Licensed under either of [Apache License, Version 2.0](LICENSE-APACHE) or [MIT license](LICENSE-MIT) at your option.
