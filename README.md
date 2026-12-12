# IRA V1.0

> **Version 1.0.0**: a personal AI assistant for Windows that you talk to.

## Contents

1. [What IRA is](#1-what-ira-is)
2. [Download and install IRA](#2-download-and-install-ira)
3. [First-run setup (what you will see)](#3-first-run-setup-what-you-will-see)
4. [How to get a Gemini API key](#4-how-to-get-a-gemini-api-key)
5. [How to get an Xkiro API key](#5-how-to-get-an-xkiro-api-key)
6. [How to install Ollama](#6-how-to-install-ollama)
7. [Connect Instagram and YouTube](#7-connect-instagram-and-youtube)
8. [Troubleshooting](#8-troubleshooting)
9. [Credits](#9-credits)

---

## 1. What IRA is

IRA (Intelligent Responsive Assistant) is an AI assistant that lives on your Windows PC. You talk to it with your voice or type to it, and it answers out loud. It can open apps, search the web, read your screen, manage files, play music, take notes, brief you on the news and weather, and much more. IRA uses online AI services (Gemini and Xkiro) for its brain, and can also use a free AI model that runs on your own computer (Ollama), so it keeps working when the internet doesn't. The first time IRA starts on a new computer, it asks who you are and how you'd like it to talk. After that it calls you by your name.

---

## 2. Download and install IRA

You need a Windows 10 or 11 PC with a microphone and speakers, about **10 GB of free disk space** (more if you install Ollama), and an internet connection for setup.

### Step 1: Install Python 3.11

1. Go to <https://www.python.org/downloads/windows/> and download **Python 3.11, "Windows installer (64-bit)"**.
2. Run it. On the first screen, **tick "Add python.exe to PATH"**, then click **Install Now**.

<!-- TODO: screenshot docs/images/python-installer.png (the "Add python.exe to PATH" box ticked) -->

### Quickest way: one line in PowerShell (recommended, works with Smart App Control)

Open **PowerShell** (Start menu, type `PowerShell`, press Enter; no admin needed), paste this line and press Enter:

```powershell
irm https://raw.githubusercontent.com/shakthiyuvan01-create/Ira-V1.0/main/Install-IRA.ps1 | iex
```

It installs Python 3.11 if you don't have it, downloads IRA to `C:\Users\<you>\IRA`, removes Windows' "downloaded from the internet" mark from the files, runs the setup and puts an **IRA** icon on your Desktop. Then skip to [Step 4](#step-4-start-ira). To install somewhere else, run `$env:IRA_DIR = "D:\IRA"` first.

Prefer to do it by hand? Follow steps 1 to 3 below.

### Step 2: Download IRA

1. Open <https://github.com/shakthiyuvan01-create/Ira-V1.0>.
2. Click the green **Code** button, then **Download ZIP**.
3. **Before extracting:** right-click the downloaded ZIP, choose **Properties**, tick **Unblock** at the bottom, and click **OK**. This stops Smart App Control from blocking `Setup IRA.bat` (see [Troubleshooting](#7-troubleshooting)). If there is no Unblock box, the file is already fine.
4. Right-click the ZIP again, choose **Extract All…**, and extract it somewhere easy, such as `C:\IRA`.

You'll get an IRA folder with three things to double-click, plus the `Application` folder and a few developer files:

| File | What it's for |
|---|---|
| **Setup IRA** | Run once on a new PC. Installs everything and makes the IRA icon. |
| **Launch IRA** | Starts IRA. The IRA icon on your Desktop does the same. |
| **Install Shortcut** | Puts the IRA icon back on your Desktop and Start menu if it's missing or broken. |

After setup, everything else in the folder is hidden so only these three are left in view. Nothing is deleted: tick **View → Show → Hidden items** in File Explorer to see it again. Keep the folder together; don't move files out of it.

<!-- TODO: screenshot docs/images/github-download-zip.png -->

(If you know Git: `git clone https://github.com/shakthiyuvan01-create/Ira-V1.0.git`.)

### Step 3: Run the setup

Double-click **`Setup IRA.bat`**. It:

1. creates a private Python environment for IRA in `Runtime\.venv`,
2. installs everything IRA needs from `Application\requirements.txt`,
3. installs the web browser IRA uses for web tasks,
4. downloads IRA's offline voice (Kokoro, about 330 MB) so IRA can speak from the very first reply,
5. puts an **IRA** shortcut on your Desktop and in the Start menu,
6. tidies the folder so only **Setup IRA**, **Launch IRA** and **Install Shortcut** are left in view.

If Python 3.11 isn't installed, it installs it for you first with `winget` (or opens the download page if it can't). It takes 5 to 15 minutes. If Windows asks "Do you want to allow this app…", click **Yes**.

<details>
<summary>Prefer to type the commands yourself?</summary>

Open **Command Prompt** in the IRA folder and run, one at a time:

```
py -3.11 -m venv Runtime\.venv
Runtime\.venv\Scripts\python.exe -m pip install --upgrade pip
Runtime\.venv\Scripts\python.exe -m pip install -r Application\requirements.txt
Runtime\.venv\Scripts\python.exe -m playwright install chromium
Runtime\.venv\Scripts\python.exe Application\core\kokoro_setup.py
"Install Shortcut.bat"
```
</details>

### Step 4: Start IRA

- Double-click the **IRA** icon on your Desktop or in the Start menu, or **Launch IRA** in the IRA folder. IRA starts quietly, with no black window. Setup also offers to start it for you when it finishes.
- If IRA closes while starting, a message shows the error. To watch everything IRA prints, run `Application\tools\Launch IRA (debug).bat` (it's in the hidden part of the folder).
- Optional: to start IRA automatically when Windows starts, run `Runtime\.venv\Scripts\python.exe Application\startup.py` (undo with `--disable`), or use **Settings → Profile → Auto-start**.

### Staying up to date

IRA updates itself. A few seconds after it starts, and every 3 hours while it is open, it checks GitHub for a newer build and downloads it in the background. A small card then offers **Restart now**; if you pick **Later**, the update installs by itself when you close IRA. Your keys, memory and personal files are never overwritten, and if anything goes wrong the previous version is restored.

- To update right away, or to bring an IRA installed **before December 2026** up to date once, close IRA and double-click **`Update IRA.bat`** (after setup it is in the hidden part of the IRA folder; tick **View → Show → Hidden items** to see it).
- To turn automatic updates off, add `"auto_update": false` to `Application\core\config\ui_settings.json`.
- What happened during the last update is in `Runtime\updates\update.log`.

---

## 3. First-run setup (what you will see)

When IRA starts on a new computer, it first asks to register your face for face unlock (you can use a password instead). Then a **Welcome to IRA** window walks you through five short steps. It takes about 5 minutes and only happens once.

![IRA's first-run window](docs/images/onboarding-first-run.png)

### Step 1: API keys

IRA's brain runs on online AI services. Each service gives you a free **API key**: a long, secret password that lets IRA use the service for you. Paste in:

| Field | What it does | Where to get it |
|---|---|---|
| **Gemini API key** (recommended) | IRA's live voice and main brain | [Section 4](#4-how-to-get-a-gemini-api-key) |
| **Xkiro API key** | Backup brain when Gemini is busy | [Section 5](#5-how-to-get-an-xkiro-api-key) |
| **Another API** (optional) | Pick one: OpenRouter (free models), Groq (fast screen vision), AI/ML API, or Composio (Gmail, Drive and other apps) | The **How to get it?** link beside the field |

Each field has a **How to get it?** link that opens the right page. You can skip any key (IRA warns you once) and add it later in **Settings → Providers**. Keys are saved only on your computer, in `Application\core\config\api_keys.json` and `Application\.env`.

![Step 1: API keys](docs/images/onboarding-step1.png)

### Step 2: Ollama (offline brain)

IRA checks whether Ollama is installed and running and whether the AI model is downloaded. Use the buttons:

- **Open Ollama download page** → install Ollama (see [Section 6](#6-how-to-install-ollama)).
- **I've installed it · Check again** → IRA starts Ollama for you if it isn't running.
- **Download model** → downloads `qwen3:4b-instruct` (about 2.5 GB). Or **Copy command** and paste it into Command Prompt.

This step is optional. IRA works with just the online keys.

![Step 2: Ollama](docs/images/onboarding-step2.png)

### Step 3: About you

- **Your name** (required): IRA will always call you by this name.
- **Where you live** (city, state, country): used for weather, local news and time.
- **Hobbies**: IRA brings these up in conversation.
- **News you want to hear about**: tick topics like Technology, AI, Cricket or Movies, or type your own. IRA focuses news briefings on these.

![Step 3: About you](docs/images/onboarding-step3.png)

### Step 4: Personality

Pick how IRA should talk to you:

- **Smart & concise**: short, factual answers, no small talk.
- **Conversational**: warm and chatty, asks about your day and uses your name often.

![Step 4: Personality](docs/images/onboarding-step4.png)

### Step 5: Check and enter

A summary shows everything you chose. Click **Edit** to change any step, then **Enter IRA**. IRA greets you by name in the personality you picked, and the main screen opens.

![Step 5: Summary](docs/images/onboarding-step5.png)

### Changing your answers later

Open **Settings** (gear icon, top right) → **Profile** → **Reset onboarding** (click it twice to confirm). The welcome window opens again with your current answers filled in. Your old profile is kept as `Application\core\persona\user_profile.backup.json`.

Your profile is saved in `Application\core\persona\user_profile.json`. It is never uploaded to GitHub. `user_profile.example.json` beside it shows the format.

---

## 4. How to get a Gemini API key

Gemini is Google's AI. Its key is free and powers IRA's live voice.

1. Go to **Google AI Studio**: <https://aistudio.google.com/apikey>.
2. Sign in with your Google (Gmail) account.
3. If asked, accept the terms of service.
4. Click **Create API key**. If it asks you to pick a Google Cloud project, choose **Create API key in new project** (or the default project).
5. A long key that starts with **`AIza`** appears. Click **Copy**.
6. Paste it into the **Gemini API key** field in IRA's welcome window (or **Settings → Providers** later).

<!-- TODO: screenshot docs/images/gemini-create-key.png -->

Tips:
- Treat the key like a password. Don't share it or post it online.
- The free tier has a daily limit. If IRA says Gemini is busy or over quota, it switches to Xkiro or Ollama automatically and tries Gemini again later.
- Lost the key? Go back to the same page, where you can see, copy or delete your keys and create a new one.

---

## 5. How to get an Xkiro API key

Xkiro is an AI service that works like OpenAI's API. IRA uses it as a backup brain (the `cohere/command-a` model by default).

1. Go to the Xkiro website: <https://xkiro.com>.
2. **Sign up** for a free account (email or Google sign-in), then sign in.
3. Open your **Dashboard**, then the **API Keys** page.
4. Click **Create new key** (give it a name like `IRA`), then **Copy** the key.
5. Paste it into the **Xkiro API key** field in IRA's welcome window.

<!-- TODO: screenshot docs/images/xkiro-create-key.png; confirm the exact menu names on xkiro.com -->

IRA talks to Xkiro at `https://api.xkiro.com/v1`. To use a different Xkiro model, set `XKIRO_MODEL=` in `Application\.env`.

---

## 6. How to install Ollama

Ollama runs a small AI model on your own computer. It's free, works offline and keeps your conversations private. It is slower than the online services on a PC without a strong graphics card (replies can take 20 to 90 seconds), so IRA uses it as a fallback.

### Download and install

1. Go to <https://ollama.com/download/windows> and click **Download for Windows**.
2. Run `OllamaSetup.exe` and click **Install**. When it finishes, a llama icon appears near the clock. That means Ollama is running.

<!-- TODO: screenshot docs/images/ollama-installer.png -->

### Download the AI model

Open **Command Prompt** (press the Windows key, type `cmd`, press Enter) and run:

```
ollama pull qwen3:4b-instruct
```

This downloads about 2.5 GB. Wait until it says **success**. (You can also click **Download model** in IRA's welcome window.)

If your PC has 16 GB of RAM or more and you want smarter answers, you can also try `ollama pull qwen3:8b` and set `OLLAMA_MODEL=qwen3:8b` in `Application\.env`.

### Check that it works

```
ollama list
```

shows `qwen3:4b-instruct` in the list. Then:

```
ollama run qwen3:4b-instruct "Say hello"
```

should print a reply. You can also open <http://127.0.0.1:11434> in a browser. It should say **Ollama is running**.

### Choosing which brain answers first

`AI_PROVIDER_ORDER` in `Application\.env` lists the AI services from left to right. IRA tries them in order and falls back to the next one if one fails. For example:

```
AI_PROVIDER_ORDER=gemini,xkiro,ollama
```

Put `ollama` first to answer offline by default. See `Application\.env.example` for every setting.

---

## 7. Connect Instagram and YouTube

IRA can work with **your own** YouTube channel and Instagram account: read your stats, comments and DMs out loud, reply to comments, upload videos and post photos or reels. Anything that posts, uploads or replies shows a **CONFIRM / CANCEL** banner on IRA's screen first, and nothing is sent until you press CONFIRM.

Both are set up in **Settings → Social**. Your keys stay on your PC (`Application\core\config\`, never uploaded to GitHub).

### What to say

| You say | IRA does |
|---|---|
| "How many subscribers do I have?" / "YouTube stats" | Reads subscribers, total views and video count |
| "Show my latest YouTube videos" | Lists your last 5 uploads with views, likes, comments |
| "Read my YouTube comments" | Reads the newest comments on your videos, numbered |
| "Reply to comment 2 with thank you so much" | Replies to comment 2 from the list it just read (asks first) |
| "Upload this video to YouTube" | Uploads the file path on your clipboard, or else your newest video in Videos, Desktop or Downloads (asks first) |
| "Upload this video to YouTube as unlisted titled My Vlog" | Same, with a title and visibility |
| "Instagram insights" / "How many followers do I have on Instagram?" | Followers, posts, and the last day's reach and views |
| "Show my Instagram posts" | Your last 5 posts with likes and comments |
| "Read my Instagram comments" | Newest comments on your recent posts, numbered |
| "Reply to Instagram comment 1 saying glad you liked it" | Replies to that comment (asks first) |
| "Read my Instagram DMs" | Your latest DM conversations and their last message |
| "Post https://…/photo.jpg to Instagram with caption sunset vibes" | Posts a photo (asks first) |
| "Post this reel to Instagram" | Posts the video on your clipboard as a reel (asks first) |

You can also ask in your own words; IRA's AI uses the same two tools.

### What you need

| For | You paste in Settings → Social | Where it comes from |
|---|---|---|
| YouTube | The **OAuth client JSON file** (its path, or its text), then press **CONNECT YOUTUBE** and sign in | Google Cloud Console, steps below |
| Instagram | An **Instagram access token** (starts with `IGAA`) | Meta for Developers, steps below |
| Instagram (optional) | Instagram user id | Not needed: IRA finds it itself |
| Instagram, Facebook-Page route only | Facebook Page id | Only if you use an `EAA…` token |

### YouTube: get the OAuth client (about 10 minutes, free)

1. Go to <https://console.cloud.google.com> and sign in with the Google account that owns your YouTube channel.
2. At the top, open the project menu and click **New project**. Name it `IRA` and click **Create**, then make sure it is selected.
3. Open **APIs & Services → Library**, search for **YouTube Data API v3**, open it and click **Enable**.
4. Open **Google Auth Platform** (called **OAuth consent screen** in older menus) and click **Get started**:
   - App name: `IRA`. User support email: your email.
   - Audience: **External**.
   - Contact email: your email. Agree and click **Create**.
5. In **Audience**, under **Test users**, click **Add users** and add your own Google account (the one that owns the channel).
6. In **Clients**, click **Create client**. Application type: **Desktop app**. Name: `IRA`. Click **Create**, then **Download JSON**. You get a file like `client_secret_123….json` in Downloads.
7. In IRA, open **Settings → Social**, paste that file's full path into **YOUTUBE · OAUTH CLIENT** and press **CONNECT YOUTUBE**.
8. Your browser opens. Pick your account. Google says **"Google hasn't verified this app"**: that's expected for your own app. Click **Continue**, allow the YouTube permissions, and close the tab when it says IRA is connected.

Good to know:
- **Weekly sign-in:** while the app is in "Testing", Google ends the sign-in after 7 days and IRA asks you to press CONNECT YOUTUBE again. To stop that, go to **Google Auth Platform → Audience** and click **Publish app**. It stays "unverified" (you'll see the same warning once), which is fine for your own use.
- **Uploads start Private:** Google keeps videos uploaded by a new, unaudited API project private. IRA uploads as Private by default; switch the video to Public in YouTube Studio. To lift this, apply for the free YouTube API audit from the API's page in Google Cloud.
- **Daily limit:** the free quota is 10,000 units a day. Reading is cheap; one upload uses about 1,600, so around 5 uploads a day.

### Instagram: get the access token (about 15 minutes, free)

> **Instagram's API does not work with personal accounts.** You need a **Business** or **Creator** account. Switching is free and keeps your posts and followers: in the Instagram app go to **Settings and activity → Account type and tools → Switch to professional account**, and pick Creator or Business.

1. Go to <https://developers.facebook.com>, sign in with Facebook and click **Get started** to register as a developer if asked.
2. Click **My Apps → Create app**. Name it `IRA`. For the use case choose **Manage messaging & content on Instagram**. Finish creating the app.
3. In the app's dashboard, open **Instagram → API setup with Instagram login**.
4. Under **Generate access tokens**, click **Add account** and log in with your Instagram Business/Creator account. Allow all the permissions it asks for (basic, content publish, comments, messages, insights).
   - If Instagram asks you to accept a tester invite first: open Instagram on the web, go to **Settings → Apps and websites → Tester invites**, and accept the `IRA` invite. Then click **Add account** again.
5. Click **Generate token** next to your account and copy the token. It starts with `IGAA`.
6. In IRA, open **Settings → Social**, paste it into **INSTAGRAM · ACCESS TOKEN**, and click **SAVE CHANGES**.

Good to know:
- The token lasts 60 days. IRA renews it by itself once it is a month old, as long as you use an Instagram feature now and then. If it ever expires, IRA tells you; generate a new one the same way.
- **Photos must be a public web link** (`https://…`). Instagram's API can't take a photo straight from your PC. **Reels** can be posted from a video file on your PC.
- **DMs are read-only** for now.
- While your Meta app is in Development mode it works for your own account. Reading DMs from everyone may need the app to be switched to **Live** in the dashboard.

<details>
<summary><b>Alternative: the Facebook Page route (EAA… token)</b></summary>

Use this only if your Instagram is already managed through a Facebook Page and you prefer Facebook Login.

1. Link Instagram to your Facebook Page (Facebook Page → Settings → Linked accounts → Instagram).
2. In your Meta app add the **Instagram** (Facebook Login) product, then open **Tools → Graph API Explorer**.
3. Pick your app, click **Generate Access Token**, and tick `instagram_basic`, `instagram_content_publish`, `instagram_manage_comments`, `instagram_manage_insights`, `instagram_manage_messages`, `pages_show_list`, `pages_read_engagement` and `pages_manage_metadata`.
4. Open **Tools → Access Token Debugger**, paste the token and click **Extend Access Token** to get a 60-day token.
5. Paste the `EAA…` token in Settings → Social. IRA finds your Instagram user id and Page id through the Page. IRA does not renew this kind of token, so make a new one every 60 days.

</details>

---

## 8. Troubleshooting

<details>
<summary><b>Smart App Control blocks Setup IRA, Launch IRA or the IRA icon</b></summary>

Smart App Control is a Windows 11 feature (**Windows Security → App & browser control → Smart App Control**) that only lets apps run if Microsoft already knows them. Its "Part of this app has been blocked" message has no **Run anyway** button. IRA is a free hobby project without a paid code-signing certificate, so Windows doesn't know it yet. Fix it in this order:

1. **Use the one-line installer** from [Section 2](#quickest-way-one-line-in-powershell-recommended-works-with-smart-app-control). It downloads IRA without the "from the internet" mark that Smart App Control looks for, so `Setup IRA.bat` is allowed to run. It is safe to run it on top of a folder you already extracted: set `$env:IRA_DIR` to that folder first.
2. **Already extracted the ZIP by hand?** Open PowerShell in the IRA folder and run:
   ```powershell
   Get-ChildItem -Recurse -File | Unblock-File
   ```
   Then run `Setup IRA.bat` again. Or start the setup from PowerShell instead of double-clicking it: `cmd /c ".\Setup IRA.bat"`.
3. **The IRA icon on the Desktop is blocked or missing.** Run `Install Shortcut.bat` again (from the same PowerShell, after step 2: `cmd /c ".\Install Shortcut.bat"`). The icon starts IRA through Python's own signed `pythonw.exe`, which Smart App Control allows. Older IRA versions used `Launch IRA.vbs`, which Smart App Control blocks.
4. **Still blocked**, for example the setup or IRA stops with *"An Application Control policy has blocked this file"*. Some downloaded Python packages contain DLLs that aren't signed, and Smart App Control may refuse to load them. The only fix is to turn Smart App Control **off**: Windows Security → App & browser control → **Smart App Control settings** → **Off**. On current Windows 11 (25H2 and later) you can turn it back on later from the same page; on older versions it stays off until Windows is reset, so decide before you switch it.

Only **Off** unblocks IRA. Evaluation mode can't be picked by hand: it is the state a new PC starts in while Windows decides whether to turn Smart App Control on.
</details>

<details>
<summary><b>IRA doesn't open, or closes right away</b></summary>

Run **`Application\tools\Launch IRA (debug).bat`** and read the error in the black window, or open `Runtime\ira_startup.log`. Most often `Runtime\.venv` is missing (run `Setup IRA.bat` again) or the IRA files were moved apart from each other.
</details>

<details>
<summary><b>Face unlock doesn't recognise me / the camera won't start</b></summary>

- Make sure no other app (Zoom, Teams, the Camera app) is using the webcam, and that **Windows Settings → Privacy & security → Camera** allows desktop apps.
- Sit facing a light, not with a window behind you.
- Use the **password** option on the lock screen to get in.
- To turn face lock off, add `IRA_FACE_LOCK=0` to `Application\.env`.
- To register your face again, delete `face.npz` in `%APPDATA%\IRA\face_lock\` (paste that path into File Explorer's address bar), then restart IRA.
</details>

<details>
<summary><b>No sound, or IRA can't hear me</b></summary>

- Check that Windows' default speaker and microphone are the ones you want (**Settings → System → Sound**).
- In IRA, open **Settings → Audio**, then use **Test output** and **Test input**.
- Press **F4** to unmute IRA if the mic button shows muted.
- If the voice is missing but text replies work, run `Runtime\.venv\Scripts\python.exe -m pip install miniaudio edge-tts`.
</details>

<details>
<summary><b>"API key not valid", "quota exceeded" or "429" errors</b></summary>

- Re-copy the key: no spaces before or after it. Gemini keys start with `AIza`.
- Fix keys in **Settings → Providers**, or re-run **Settings → Profile → Reset onboarding**.
- "Quota exceeded" or "429" means the free daily limit was reached. IRA switches to the next provider in `AI_PROVIDER_ORDER`. Add an Xkiro key or install Ollama so it always has a fallback.
</details>

<details>
<summary><b>Ollama: "not running" or "model not found"</b></summary>

- Start Ollama from the Start menu (the llama icon appears near the clock), then click **Check again** in IRA.
- Run `ollama list`. If `qwen3:4b-instruct` is missing, run `ollama pull qwen3:4b-instruct`.
- Replies are slow on a PC without a graphics card. That's normal for local AI.
</details>

<details>
<summary><b>pip fails while installing packages</b></summary>

- Make sure you installed **Python 3.11** (64-bit) and ran `Setup IRA.bat` again.
- If a package needs "Microsoft Visual C++ 14.0", install the free **Build Tools for Visual Studio** from <https://visualstudio.microsoft.com/visual-cpp-build-tools/> and run setup again.
</details>

<details>
<summary><b>"py" or "python" is not recognized</b></summary>

Python isn't on PATH. Re-run the Python installer, choose **Modify**, and tick **Add Python to environment variables**. Or reinstall with **Add python.exe to PATH** ticked.
</details>

### Let IRA do a task on your PC

Give IRA a list of steps and it works through them on screen, one action at a time: it reads the window in front, looks at a screenshot, decides the next click or keystroke with your AI provider (Gemini first), does it, and checks the result.

1. Turn on **COMPUTER CONTROL** (left panel, or Ctrl+Shift+M).
2. Say or type **"Do this task:"** followed by the steps, or paste a numbered list that starts with an action ("1. Open Arduino IDE …").
3. The COMPUTER CONTROL button shows which step IRA is on. Every action is also written to the activity log.

To stop it, **press Esc**, say "stop the task", switch COMPUTER CONTROL off, or throw the cursor into a screen corner.

What it can do: start and switch apps, click buttons and menus, type into fields, press keys and shortcuts, scroll, wait, create folders, find a file in your folders and paste its whole contents (for example a sketch into Arduino IDE). It never clicks IRA's own window, only creates or reads files inside your user folder, and stops after 60 actions. When a step needs you, such as plugging in a board or checking an LED, it stops and asks.

Tips: keep IRA's window to one side so the app you are working in is visible, and give clear numbered steps. Tasks use your vision AI provider, so they need an internet connection and a working Gemini (or other vision) key.

### Searching and opening websites by voice

- "Open Chrome and search for Reddit": IRA shows the Google results in Chrome, then opens reddit.com.
- "Open Edge and search for best laptops": the results, then the top result.
- "Open Chrome and just search for cats": the results only.
- "Search YouTube for lofi beats", "search for lofi music on YouTube": YouTube's own search page.
- "Open Chrome and go to reddit", "open github.com in Chrome".
- Two at once: "Open Chrome and search for YouTube, then open Chrome and search for Reddit".

The top result comes from a web search, so this never moves your mouse and works with mouse control off.

### Mouse control by voice

IRA can move and click your mouse, but only while you allow it. Mouse control is **off every time IRA starts**.

- **Turn it on:** click **COMPUTER CONTROL** in the left panel or press **Ctrl+Shift+M** in IRA's window. For safety it can only be switched on at the PC, because IRA also takes commands from Discord, Slack, Telegram and the web dashboard.
- **Turn it off:** the same button or shortcut, or say "mouse control off".
- **Emergency stop:** throw the cursor into any corner of your main screen. IRA stops and switches mouse control off.
- **Things to say:** "move the mouse to the center", "move the cursor to the top right", "move the mouse to 800 450", "move the mouse left 200", "click", "right click", "double click", "click the center", "scroll down", "scroll up 10", "scroll right", "drag to the center", "drag from top left to 900 500", "start dragging" … "drop", "where is the mouse".
- Named spots ("center", "top left") are on the monitor the cursor is on now. Coordinates span all monitors, so a screen to the left of your main one uses negative x.
- While mouse control is off, IRA's AI also cannot click, move, drag or scroll for you.

### Connected apps (Composio)

IRA can reach Gmail, Google Calendar, Drive, Docs, Sheets, GitHub and other apps connected in your Composio account. Put your Composio key in `Application\.env` as `COMPOSIO_API_KEY` (or choose Composio as the "another API" in the welcome window), then ask IRA, for example, "connect Google Drive". Ask "which apps are connected?" to see what it can use. IRA asks before sending, deleting or publishing anything.

### Updating IRA

Download the new ZIP and copy its files over your IRA folder, or run `git pull` if you cloned it. Your keys (`.env`, `api_keys.json`) and your profile (`user_profile.json`) are not in the download, so they are kept. Then run `Setup IRA.bat` again to pick up new packages.

---

## 9. Credits

- **IRA** was created by **Yuvan** (software and AI developer, Kothagudem, Telangana), who built it as a personal assistant and keeps improving it.
- Voice and AI: Google Gemini, Xkiro, Ollama with Qwen3, and Kokoro text-to-speech.
- Parts of IRA's toolset were adapted from other open projects. See `Application/MARK-LVII-ATTRIBUTION.md`, `Application/MARK-LVII-LICENSE.txt` and `Application/BRAHMA-SOL-ATTRIBUTION.md`.
- A step-by-step install website for non-technical friends lives in `install-site/` (deployable to Render with `render.yaml`).

More technical documentation for developers is in `Application/README.md`.
