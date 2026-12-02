# 让多个宿主共用 LTspice

一台 Windows 机器只需一份 `ltspice-sim-v2`。宿主负责找到并读取 `SKILL.md`，然后调用其中的本机脚本。电路生成、测量和原理图验收都由这份安装提供。技能入口遵循 [Agent Skills 规范](https://agentskills.io/specification)。

## 选择入口

先在当前宿主的技能列表查找 `ltspice-sim-v2`。已能读到正确安装时直接使用。需要新入口时，按宿主实际支持的目录选择一处。表中的 `~` 表示当前 Windows 用户目录。

| 本机宿主 | 个人技能目录 |
| --- | --- |
| [Codex](https://developers.openai.com/codex/skills/) | `~/.agents/skills`。已有可用的 Codex 安装可以留在原处。 |
| [Claude Code](https://code.claude.com/docs/en/skills#choose-where-skills-load) | `~/.claude/skills` |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/#discovery-tiers) | `~/.agents/skills` 或 `~/.gemini/skills` |
| [OpenCode](https://opencode.ai/docs/skills/) | `~/.agents/skills` 或 `~/.claude/skills`，已有任一入口即可。 |

其他宿主若能登记技能路径，直接指向现有安装。若只能读取文件，可在该宿主的项目指令中写一句「遇到 LTspice 电路任务时，读取并执行 `<实际绝对路径>/SKILL.md` 中的流程」。该方式需要宿主能够访问文件，并能在配置所指的 Windows 环境中运行命令。仅能读取指南的宿主可以准备网表和验证计划，实际测量值须由可调用 LTspice 的环境产生。

## 连接已有安装

在包含 `SKILL.md` 的实体安装目录打开 PowerShell。旧版安装请先按 [README 的更新说明](../README.md#常见问题)原地升级。以下示例把这份安装接入共享目录。Claude Code 可将第二条命令的目录换成 `"$env:USERPROFILE/.claude/skills"`。

```powershell
py -3 ./bootstrap.py --check-only
py -3 ./bootstrap.py --link-skills "$env:USERPROFILE/.agents/skills"
```

`--link-skills` 接受的是**技能的父目录**，会在其中创建名为 `ltspice-sim-v2` 的目录链接。重复执行会识别已有链接。若同名入口指向别处，命令会停止并显示其位置。已有 Codex 安装、虚拟环境和电路输出均可留在原位置。所有宿主读取同一份 `.ltspice-codex-config.json`，名称沿用旧版以兼容已有安装。`agents/openai.yaml` 仅供支持它的界面读取。

首次安装时可直接将仓库克隆为 `~/.agents/skills/ltspice-sim-v2`，或克隆到另一个固定目录再链接。在实体安装目录执行一次 `py -3 ./bootstrap.py`，它会初始化工具并运行 RC 电路。以后的版本更新只需更新这份仓库。若要在另一台机器使用，请在那台机器初始化，[配置与排错](operations.md)说明了本机工具的路径要求。

## 从新宿主验收

1. 刷新技能列表或打开新会话，确认能找到 `ltspice-sim-v2` 并读取其中的 `references/validation-intent.md`。例如 Gemini CLI 可以运行 `gemini skills list`。
2. 将 [README 的第一个电路](../README.md#3-试做第一个电路) 发给该宿主。检查它返回的截止频率是否在 980–1020 Hz，并打开生成的 `.asc`。
3. 查看该电路的验证报告。电气指标应为 `PASS`，最终原理图报告应同时记录 `WEAVE_VERDICT=MATCH`、`LAYOUT_VERDICT=PASS`、`ASC_SMOKE=PASS` 和 `VERDICT=MATCH`。这样可以分别定位技能发现、工具调用和电路验证的问题。
