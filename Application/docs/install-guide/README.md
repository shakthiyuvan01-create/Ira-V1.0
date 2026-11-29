# IRA install guide (static website)

`index.html` is a single self-contained page: no build step, no external files.

## Publish it on Render

1. Push this repository to GitHub (the folder must be in the pushed branch).
2. In the Render dashboard choose **New > Static Site** and connect the repository.
3. Settings:
   - **Root Directory:** `Application/docs/install-guide`
   - **Build Command:** leave empty (or `echo done`)
   - **Publish Directory:** `.`
4. Create the site. Render gives you a `*.onrender.com` link to send to friends.

Before sharing, replace "the download link the IRA owner shared" in step 2 of the page
with your real download link, and make sure that download does not include
`Application/.env`, `Application/core/config/api_keys.json` or anything in `Runtime/`.
