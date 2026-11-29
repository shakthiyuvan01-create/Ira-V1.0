# IRA install guide site

A single static page (`index.html`, `styles.css`, `app.js`, `assets/`) that walks friends through
installing IRA on Windows. No framework and no build step.

## Preview locally

From the repo root:

```
python -m http.server 8080 --directory install-site
```

Then open http://localhost:8080. (You can also just double-click `install-site/index.html`.)

## Deploy on Render

The repo root has a `render.yaml` Blueprint that publishes only this folder.

**Option A: Blueprint (fewest clicks)**
1. Push this folder and `render.yaml` to the `main` branch on GitHub.
2. Go to https://dashboard.render.com and sign in with GitHub.
3. Click **New → Blueprint**, pick the `IRA` repository, and click **Apply**.
4. When it finishes, the site is at `https://ira-install-guide.onrender.com` (Render adds a suffix if that name is taken).

**Option B: Static Site by hand**
1. https://dashboard.render.com → **New → Static Site** → pick the `IRA` repository.
2. Name: `ira-install-guide`. Branch: `main`.
3. Root Directory: `install-site`
4. Build Command: `echo "Static site, nothing to build"`
5. Publish Directory: `./`
6. Click **Create Static Site**.

Render redeploys automatically when anything under `install-site/` changes on `main`.
