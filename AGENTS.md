# go-native

给 Claude Code 和 Codex 用的英语教练 skill（`skills/go-native/`）：模型决定练什么、出题和反馈，`scripts/gn.py` 提供事实、带校验的记录、媒体片段和保存。

## 职责范围

帮学习者本人练英语、看见进步的归这里；替学习者对外发内容、判断文字看不出来的能力不归。

- 负责：
  - 每日小课和长课：选题、出题、反馈、笔记
  - 批改学习者贴来的英文
  - 记录练习、表达、场景和考试成绩，给出进度和周报
  - 回看页面
- 不负责：
  - 把改写发出去：归学习者，只把改写和建议交给他
  - 发音和语调：告诉学习者不评，文字转写判断不了
  - 正式水平认定：归 EF SET 等外部考试，这里只记成绩、提醒去考
  - 从工作仓库的 git 提交取材：场景由学习者给，或来自他贴的材料
  - 搜视频、下载和播放音频的工具本身：归 agent-reach、yt-dlp、afplay，缺了就改练阅读并告诉学习者
  - 备份学习数据：归学习者，这里只在本地提交

## 完成标准

`python3 -m unittest discover -s tests` 全绿才算完成。

## 硬约束

- `gn.py` 只做"做错会坏数据、顺序错了就出错"的事（事实、带校验的记录、媒体、保存）；选课、出题、讲解语言、判场景通过交给模型，写进 SKILL.md（`test_help_lists_only_tool_commands` 兜住已删的 `next`、`build`、`backup` 不回来；其余无检查）。
- 当前档、下一档目标、场景是否通过、本周统计由 `gn.py status` 从记录现算，不另存；每类信息只存在一个文件里（场景通过由 `test_scene_pass_is_derived_from_practice` 兜底；其余无检查）。
- 数据目录只在本地提交，不推送（由 `test_save_builds_page_then_commits` 兜底）。
- `gn.py` 每个子命令打印一个 JSON 对象：成功退出码 0，输入不合法时 `{"ok": false, "error": ...}`、退出码 1；SKILL.md「出错时」依赖它（`ok: false` 由 `test_practice_rejects_unknown_scene_and_pass_without_scene` 兜底；退出码无检查）。
- `gn.py` 只用 Python 标准库（无检查）。
- 隐式调用两处都关：SKILL.md 的 `disable-model-invocation: true`、`agents/openai.yaml` 的 `allow_implicit_invocation: false`（无检查）。

## 先问人

- 改 `skills/go-native/` 的文字：改前跑 `python3 evals/run.py <新输出目录> HEAD --only <场景id,...>`，改后跑同样的命令把 `HEAD` 换成 `work`，至少挑相关的场景，按 `evals/scenarios.json` 每条的 `expect` 对照两份回复，对照结果交用户确认。
- 改数据格式：`log.jsonl` 的类型和字段、`phrases.md` 和 `scenes.md` 的列、`profile.md` 的结构、数据目录布局。`init` 只建缺的文件，已有数据目录要手动迁移。

## 做什么读什么

| 任务 | 读 |
| --- | --- |
| 改上课流程、入口、护栏 | `skills/go-native/SKILL.md` |
| 改出题、反馈、评分、笔记的标准 | `skills/go-native/references/lessons.md` |
| 改 `gn.py` 子命令或记录字段 | `python3 skills/go-native/scripts/gn.py --help`、`tests/test_gn.py` |
| 改回看页面 | `skills/go-native/assets/template.html`（由 `gn.py save` 填数据） |
| 加或改评测场景 | `evals/run.py` 开头的说明、`evals/scenarios.json`、`evals/fixtures/` |

## 坑

- 评测复用同一个输出目录：`run.py` 见到已有的 `turn<N>.md` 就跳过那一轮，改过的 skill 不会重跑；每次跑用新的输出目录。
