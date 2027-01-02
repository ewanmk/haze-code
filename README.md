# Haze Code

A coding agent for Windows that works with your own models: ones that run on your PC, or ones you reach with an
API key. It reads and edits files, runs commands, searches the web, looks at images and tests pages in a built-in browser.

## [Download Haze Code for Windows](https://github.com/ewanmk/haze-code/releases/latest/download/Haze.Code.Setup.exe)

Open the file you downloaded (9 MB). It needs no administrator. You can tick two recommended local models to download as
well: they are 44 GB together and off by default. The installer isn't signed, so Windows may warn you about it: choose
**More info**, then **Run anyway**.

**Without installing:** unzip `Haze Code.zip`, keep the folder together, and open `Haze Code.exe` in it.

**Give it a model** in Settings > Models. It comes with none:

- **An API key** for OpenAI, Claude, Gemini, OpenRouter and others, or the address of any OpenAI-style server
  (Ollama, LM Studio, your own). Keys are encrypted by Windows for your account and only sent to that service.
- **Your Claude plan** (Pro, Max and up), with a token instead of an API key. It needs
  [Claude Code](https://claude.com/claude-code) installed: Haze Code runs it in the background and lends it its own tools, so
  permissions and undo work as always. On another PC of yours, install Claude Code (the terminal version, not only the
  desktop app) and paste the same token: you don't have to sign in there. Use your own token and don't share it.
- **A download** from Hugging Face. It shows which sizes fit on your graphics card.
- **A .gguf file** you already have.

Models on your PC run on [llama.cpp](https://github.com/ggml-org/llama.cpp), which Haze Code offers to download once. With an
RTX 50 card, Settings > Models also offers Qwen4 35B on [Basalt](https://github.com/jesdga95/basalt), an engine made for those
cards. It is the same model in another file (34 GB). On an RTX 5070 it writes 2 to 4 times as fast and reads almost 4 times as fast. Loading takes longer,
because it is read from the disk each time: a minute from a SATA SSD.

## Your messages

Point at a message you sent to **edit** it and send it again, **rewind** to just before it (with or without putting the
files back), or **branch** off into a new session. Changes made by commands can't be put back, only file edits.

## Modes

| Mode | What runs without asking |
|---|---|
| Plan | Reading and web only. It can't edit files. |
| Ask | Reading and web. It asks before edits and commands. |
| Auto-edit | Edits too. It still asks before commands. |
| Bypass | Everything. Applies to the current session only, never to new ones. |

`Shift+Tab` cycles modes, `Alt+Up/Down` changes effort, `Ctrl+K` searches sessions and commands, `Ctrl+,` opens settings, `` Ctrl+` `` opens the side panel, `Esc` stops, `/` lists commands,
`@` mentions a file, and `!dir` runs a command yourself. Type while it works and the message goes out next.

## Effort

Low, Medium, High and Max set how long the model may think (400, 1,500 and 5,000 tokens, then no limit), how long
a reply can be, and how carefully it is told to check its work. Qwen4 learned levels of thinking of its own, so it gets those instead.
At High and Max, a local model also looks at a bigger change a second time when it's done, with only your request and the new code in
view, and fixes what it finds. More effort is slower, not always better.

## Appearance

Settings > Appearance has four themes (dark, light, and a high contrast version of each without gradients), the font, the
size (`Ctrl` and `+`, `-` or `0`) and the agent's personality: default, extra professional, playful or witty. A personality only
changes how it talks to you, never the code.

The glows drift while a model works. That is held to 12 pictures a second and stops completely when it's done, so the graphics
card stays free for the model.

## How it keeps the model focused

- Every tool result is capped, and says so when something was left out.
- References and web pages open one small piece at a time.
- A local model keeps the end of each thought, where it decides, so it doesn't work out the same thing twice.
- Old tool output is cleared at 60% of the context, and the chat is summarised at 80%.
- Broad research goes to a sub-agent that returns only a short report.
- A `HAZE.md` file in your project (rules, commands, notes) is read at the start of each session.

## More tools

- **Browser pane:** open what you're building next to the chat. The model can click, type, scroll, point at things, pick
  options, upload a file of the project, try phone and desktop sizes, and look at the console, the requests and
  screenshots. It has its own cookies, apart from your normal browser.
- **Questions:** when a choice is yours, the model shows a card with its options. Click one, type your own answer in the message
  box, or skip it and let the model decide.
- **Background jobs:** servers and watchers the model starts keep running between messages and stop when you close Haze Code.
- **Hooks:** commands of yours that run by themselves, set up in Settings: check a file after each edit, keep files or commands
  off limits, or run the tests at the end and let the model fix what fails. A hook never asks first. Hooks are kept in Haze
  Code's own folder and are never read from a project. Blocking a command by its words catches mistakes, it isn't a lock.
- **MCP servers:** paste the JSON from a server's instructions in Settings.
- **Skills:** instructions for one kind of job, in a folder with a `SKILL.md`. Type `/` and the name to use one yourself.
- **Diff:** the model can check everything it changed in a session, and it is told when you change a file it has read.
- **System prompt:** edit all of it in Settings > Instructions, or add your own rules on top.

## Web search

Searches cover the whole web and need no account. Haze Code asks Parallel and You.com together and puts pages both
found first, then tries DuckDuckGo. If all of them refuse, it uses Stack Overflow, MDN, GitHub and Wikipedia and tells the
model that it did. Your search words go to those services; your files and chats don't.

## Speed

Your models and their settings are in `%USERPROFILE%\Haze Code\models.json`. The rule that matters most is to never fill the GPU: Windows
quietly moves the overflow into normal RAM and the model gets 5 to 50 times slower. Each time a model loads,
Haze Code measures what your other apps are using and fits the model around them. So if you open a game after loading a model and it turns slow, unload the model and
load it again. With fewer apps open, the models get more of the GPU and run faster.

To measure a change: `python scripts/bench.py qwen4-35b-a3b "" "--some-flag"`

## If Windows Defender complains

The app isn't signed with a paid certificate, and Defender sometimes guesses wrong about small unsigned programs. It's
packaged as a plain folder, with nothing unpacking itself, to make that rare. If it happens, you can report it as a
mistake at <https://www.microsoft.com/wdsi/filesubmission>.

## Font

[OpenDyslexic](https://opendyslexic.org) by Abbie Gonzalez, under the SIL Open Font License (`ui/fonts/OFL.txt`).
`HazeDigits` is a copy of its digits with even room around them, under the same license.

## Working on it

- `haze/` the agent: `agent.py` (loop, modes, context), `tools.py`, `library.py` (models), `llm.py` (APIs), `engine.py`
  (runs llama.cpp), `basalt.py` (the engine for RTX 50 cards), `browser.py`, `mcp.py`, `skills.py`, `server.py`
- `ui/` the window: `art.js` paints the glows and the fire, `controls.js` is the menus, effort and search, `settings.js`, `browser.js`
- `scripts/window.cs` is the app window itself: a frameless window around WebView2, which is part of Windows 11
- `python launch.pyw` runs it from this folder, `python scripts/build_exe.py` builds `dist/` (both need Python 3.12; the installer also needs Inno Setup 6)
- `python tests/run.py` runs the tests (no model or internet needed)
- `bench/` measures how well the agent works, with about 100 tasks that hidden tests score. It runs on a rented machine, not on your PC
- `%USERPROFILE%\Haze Code` has your models, sessions, logs and settings
