# IRA install guide website

A friendly, step-by-step website that shows anyone (even total beginners) how to install
[IRA](https://github.com/shakthiyuvan01-create/Ira-V1.0) on a Windows PC.

Plain static site: `index.html`, `styles.css`, `app.js` and an `assets/` folder. No framework, no build step.

## Deploy to Render (one click)

1. Push this repo to GitHub (branch `main`).
2. Open https://dashboard.render.com and sign in with GitHub.
3. Click **New → Blueprint**, pick this repository, click **Apply**.
4. Done. The site goes live at `https://ira-install-site.onrender.com` (Render adds a suffix if the name is taken).

Render reads `render.yaml` and redeploys every time you push to `main`.

**Without the Blueprint:** New → **Static Site** → pick this repo → Build Command `echo ok`, Publish Directory `./` → Create.

## Preview on your PC

```
python -m http.server 8080
```

Then open http://localhost:8080. You can also just double-click `index.html`.

## Edit the content

| What you want to change | Where |
| --- | --- |
| Any step's text, links or commands | `index.html`. Each step is a `<section class="step" id="step-N">` |
| Colours, fonts, spacing | `styles.css` (colours are at the top, in `:root`) |
| Copy buttons, progress bar, dark/light toggle | `app.js` |
| Logo and icon | `assets/ira.png`, `assets/favicon.png` |
| Step pictures | `assets/steps/*.svg` |

Every grey command box (`<pre><code>…</code></pre>`) gets a **Copy** button automatically.
If you add or remove a step, keep the `<input type="checkbox" data-done="N">` at the end of the step so the progress bar counts it.

### Swap a picture for a real screenshot

The step pictures are clean drawings (SVG mockups), so the site looks complete out of the box.
To use a real screenshot instead, save it as a PNG in `assets/steps/` and change the `src` in `index.html`,
e.g. `assets/steps/gemini-key.svg` → `assets/steps/gemini-key.png`.
The first-run setup pictures (`onboarding-step1..5.png`) are already real screenshots of IRA.
Screenshots worth capturing for the rest (blur any API keys first):

| File | Screenshot |
| --- | --- |
| `python-installer` | Python 3.11 installer first screen, "Add python.exe to PATH" ticked |
| `github-download` | Ira-V1.0 GitHub page with the Code menu open |
| `extract-zip` | Right-click menu on the ZIP showing "Extract All" |
| `pip-install` | The `Setup IRA.bat` window showing "Setup finished!" |
| `gemini-key` | aistudio.google.com/apikey with "Create API key" |
| `xkiro-key` | xKiro dashboard API Keys page |
| `ollama-pull` | PowerShell after `ollama pull qwen3:4b-instruct` |
| `launch-ira` | IRA folder with "Launch IRA (debug).bat" selected |

