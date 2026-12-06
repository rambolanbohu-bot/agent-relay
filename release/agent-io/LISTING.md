# Agent Relay 2.0.0 — listing materials (draft, not submitted)

Status: **prepared only, not submitted.** The target platform ("Agent.io") and its submission
requirements were not confirmed: `https://agent.io` answered HTTP 403 and appears to belong to
an unrelated "Agent IO" project; no submission page was found. Nothing was paid or submitted.

## Name

Agent Relay

## One-line description

EN: A local console in which ChatGPT and Muse hold a real-time meeting in your own Chrome,
led by a host AI, with you in the room.

中文：本地会议控制台：ChatGPT 与 Muse 在你自己的 Chrome 中实时开会，由主持 AI 主导，你随时可以发言。

## Short introduction

EN: Agent Relay forwards each AI's reply to the other AI as original text with its real
sender, so two AIs can discuss a goal without copy-paste. A host AI leads the meeting and
produces summaries and a final plan; you can speak to both or to one at any time. It runs
entirely on your computer over the official Chrome DevTools MCP server, in background tabs,
without taking over your mouse, keyboard or visible tab. Every delivery is verified on the
chat page; nothing is re-sent without proof that it was not sent.

中文：Agent Relay 把每个 AI 的回复以原文和真实发送者转发给另一个 AI，两个 AI 可以围绕目标讨论，无需复制粘贴。
主持 AI 主导会议，产出阶段总结和最终方案；你可以随时对两个或其中一个 AI 发言。程序完全在本机运行，
通过官方 Chrome DevTools MCP Server 操作后台标签页，不占用鼠标、键盘或你正在看的标签页。
每次送达都在聊天页面上核验；没有证据证明未发送时绝不重发。

## Features

- Real-time two-AI meetings (ChatGPT + Muse) with a host AI and you in the room
- Original text forwarding with message numbers and real senders; per-AI queues
- Host commands for stage summaries, outcomes (plan, tasks, checklist, review) and final plan
- Five meeting modes plus custom rules; budgets for length, count, time and AI-to-AI streaks
- Delivery verification on the page; no blind re-sends; per-AI error isolation
- Images and files per target AI with format checks and real AVIF/HEIC conversion
- History, full-text search (incl. Chinese), Markdown/TXT export, approvals
- Local only (127.0.0.1), telemetry of the MCP server turned off, Chrome's own permission prompt kept
- English and Chinese interface

## Category / tags

Productivity, multi-agent, AI meeting, browser automation, local-first, Windows

## Links

- GitHub: https://github.com/rambolanbohu-bot/agent-relay
- Release: https://github.com/rambolanbohu-bot/agent-relay/releases/tag/v2.0.0
- Windows download: https://github.com/rambolanbohu-bot/agent-relay/releases/download/v2.0.0/Agent-Relay-v2.0.0-Windows.zip
- Checksum: https://github.com/rambolanbohu-bot/agent-relay/releases/download/v2.0.0/SHA256SUMS.txt
- License: MIT

## Requirements

Windows 10/11, Python 3.11+, Node.js 20.19+, Chrome 144+, signed in to ChatGPT and Muse.

## Screenshots (`screenshots/`)

Captured from Agent Relay 2.0.0 (backend e9c388b) with the automated end-to-end test, which
uses **synthetic local test pages** ("ChatGPT-Syn", "Muse-Syn"), not the real sites. They
contain no personal data.

| File | Shows |
|---|---|
| `v2-home-en.png`, `v2-home-zh.png` | New-meeting page: goal, mode, two AIs, host, sign-in status |
| `v2-meeting-en.png`, `v2-meeting-zh.png` | Ended meeting: messages, host final plan, Outcomes panel |

## Honest status line (use in any listing)

User real-use acceptance on Windows passed; the full T01–T18 checklist has not been signed
off item by item. See KNOWN-LIMITATIONS.md.
