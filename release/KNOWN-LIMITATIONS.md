# Agent Relay 2.0.0 — known limitations / 已知限制

## Acceptance status / 验收状态

- The user's real-use acceptance on Windows passed. The full real-machine checklist T01–T18
  (`docs/RC15-RELIABILITY-REPORT.md`, section 5) and the V2 checklist
  (`docs/ACCEPTANCE-V2.md`) have **not** been signed off item by item.
  用户实际使用验收通过；完整 T01–T18 及 ACCEPTANCE-V2 清单尚未逐项签核。
- Automated tests ran against real Chrome + the real MCP server on synthetic local test
  pages only. They are development aids, not evidence for the real sites.
  自动化测试只针对本地模拟页面，不等于真实网站验证。
- Windows was tested only on the user's own computer. A clean-machine install has not been
  verified independently.

## Platforms / 平台

- Only ChatGPT and Muse were used in the user's real acceptance. Gemini's selectors come from
  a patch and are not verified; Claude and Grok are reserved and unverified. Platforms added via
  "Add a compatible new platform page" are unverified by definition.
- A meeting has exactly two AIs.
- Web chat pages change without notice. A site update can break detection of the message box,
  send button, replies or attachments; Agent Relay then stops that AI with a reason instead of
  guessing, and a fix needs a new version.
- The ChatGPT model is only read, never switched. If it is not Instant, a warning is shown.

## Browser / 浏览器

- Chrome shows its own "Allow" prompt for remote debugging, possibly for each new connection.
  This is by design and is not bypassed.
- While connected, the MCP server could in principle control every tab of that Chrome.
  Agent Relay only works in the chats it opened for the meeting.
- Behaviour with a minimised or fully covered Chrome window has not been verified on
  Windows (`docs/ACCEPTANCE-V2.md`, section C).
- An earlier report of tab/focus changes during meetings was never traced to a proven root
  cause on Windows. Agent Relay itself uses no OS input, window raising or tab selection.

## Attachments / 附件

- Only PNG has real-site evidence (ChatGPT and Muse). JPG, WebP, GIF, AVIF conversion,
  PDF, TXT, MD, DOCX, CSV and XLSX follow the capability table but are not verified on the real
  sites (T07–T16). DOCX, CSV and XLSX are rejected for Muse until verified.
- HEIC/HEIF conversion needs `pip install pillow pillow-heif`; otherwise these files are
  rejected with a message.
- Limit: 20 MB per file (or the platform's lower limit).

## Package / 安装包

- Requires Python 3.11+, Node.js 20.19+ and Chrome 144+, installed separately.
- A ZIP install has no `.git` folder, so the console shows the version sha as "unknown".
  `VERSION.txt` in the package names the version and source commit.
  ZIP 安装没有 `.git`，界面版本号显示 “unknown”，以 `VERSION.txt` 为准。
- No installer, auto-update or code signing. Windows SmartScreen or antivirus software may
  warn about `start.bat`.
- `relay_data\` holds your meetings and attachments in plain files on disk. Protect and back
  it up yourself; do not share it.

## Support / 维护

2.0.0 is in maintenance mode: only bug fixes. New features are planned for 2.1.
2.0.0 进入维护阶段，仅修复缺陷；新功能放到 2.1。
