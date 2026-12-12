# Deploying Flow to Cloud Run

The lead's checklist, in order. Only the lead deploys: nothing in this repo deploys on its own, and
every command below that creates, changes or deletes a cloud resource is run by hand.

Flow is two Cloud Run services in one GCP project (ARCHITECTURE.md Section 8):

- **The API** (`docker/api.Dockerfile`): FastAPI on uvicorn, one process, non-root. It streams
  server-sent events and reaches Atlas, Voyage, OpenRouter and Shopify.
- **The web UI** (`docker/web.Dockerfile`, `docker/nginx.conf`): the Vite build, served by nginx,
  non-root. The API's URL is baked in at build time, so the API always deploys first. Its image
  also carries Flow's one-minute film at `/film/` (step 4.4a).

`docker/deploy.py` does the work, through `make deploy-check`, `make deploy-api` and
`make deploy-web`:

- It builds each image with Cloud Build from `git archive HEAD`, so the image is exactly that commit.
- It tags the image with the commit and deploys it.
- Its values come from the git-ignored `deploy.env` (template: `deploy.env.example`), and it never
  prints one.
- It runs every gcloud command with gcloud's file logging off and its output quiet.
- `DRY_RUN=1` prints the gcloud commands without running any.

Commands below use the suggested names from `deploy.env.example` (`flow-api`, `flow-web`,
repository `flow`). Write your own project ID where they say `PROJECT`.

**Before your first Flow deploy:** gcloud's file log records each command's arguments, and it logs
`--env-vars-file` with the values the file holds. That is why `deploy.py` turns gcloud's file
logging off. Deploys run earlier on this machine by other tools may already have left secrets in
gcloud's logs: those are yours to clean up.

## 0. Before the first deploy

- [ ] **The real retriever is wired on `main`** (F44: the `RETRIEVER` setting). Without it, the API
      would answer from the fixture catalogs, so `make deploy-check` refuses such a checkout.
- [ ] **The project catalog's index is built** on cluster A (`adsp32027_project`). With
      `RETRIEVER=atlas` the API refuses to start without it.
  - The extended range's index (cluster B, `adsp32027_extended`) is optional. Without it, the API
    starts, logs a warning, and its searches say the range is unavailable (F44).
  - Each index is read only when the API starts: a build finished later needs a new revision.
- [ ] **`main` is clean, equal to `origin/main`, and green in CI.** A deploy fetches, then refuses
      anything else, each with its remedy:
  - a detached HEAD or another branch (`git switch main`);
  - behind (`git pull --ff-only`), ahead (`git push origin main`), or diverged;
  - changed or untracked files.
- [ ] **`gcloud` is signed in to the account that owns the project** (`gcloud auth list`). Every
      deploy command passes `--project` explicitly, whatever the active configuration says.

## 1. GCP project and region

The region is `us-central1` (Iowa), next to Atlas clusters A and B (F10). Everything below goes
there: both services, the image repository, the builds' images.

- [ ] **A project with billing on:** a new one for Flow, or an existing one. Note its ID (not its
      number or display name).
- [ ] **The three APIs a deploy uses:**
      `gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com --project=PROJECT`
- [ ] **The image repository:**
      `gcloud artifacts repositories create flow --repository-format=docker --location=us-central1 --project=PROJECT`
- [ ] **Recommended: a runtime service account with no roles.** The services call nothing in Google
      Cloud, so they need no permissions. Cloud Run's default account usually carries broad ones.
  - Create it: `gcloud iam service-accounts create flow-run --display-name="Flow runtime, no roles" --project=PROJECT`
  - Then set `RUN_SERVICE_ACCOUNT=flow-run@PROJECT.iam.gserviceaccount.com` in `deploy.env`.
  - Your own account needs permission to act as it (`roles/iam.serviceAccountUser`). A project
    owner has it already.
- [ ] **Recommended: a billing budget with an alert** on the project, in the Cloud console (Billing >
      Budgets & alerts). This sits outside the app's own spend caps (step 5).

Two things to check against current Google Cloud documentation:

- **The build's service account.** If the first build stops on a permission error (on the source
  bucket, the logs or Artifact Registry), that account is missing a role. Cloud Build's
  documentation on its default service account says which roles; Google changed that default for
  new projects in 2024, so check rather than guess.
- **Public access.** `--allow-unauthenticated` makes both services public. An organization policy
  that restricts IAM members to your domain blocks it. In that case, Cloud Run's
  `--no-invoker-iam-check` makes a service public without an IAM binding. The installed gcloud
  has that flag, but `docker/deploy.py` doesn't pass it today.

## 2. deploy.env: the values (names only here)

- [ ] **Create it:** `cp deploy.env.example deploy.env && chmod 600 deploy.env`. It is git-ignored;
      never commit it or print it.
- [ ] **Where it deploys:** `GCP_PROJECT`, `GCP_REGION` (keep `us-central1`), `API_SERVICE`,
      `WEB_SERVICE`, `ARTIFACT_REPO`, and optionally `RUN_SERVICE_ACCOUNT` (step 1). `deploy.py`
      reads these and never sends them to Cloud Run.
- [ ] **The secrets.** Each reaches the API's service as an environment variable, through a private
      temporary file:

| Name | What it is |
| --- | --- |
| `MONGO_URI_PROJECT` | Cluster A as its API user `adsp-api-project` (ARCHITECTURE.md Section 6: reads the catalog, read-write on `adsp32027_live`). Never an admin user |
| `MONGO_URI_EXTENDED` | Cluster B as its API user `adsp-api`. Optional: blank leaves the extended range out |
| `VOYAGE_API_KEY` | Query embeddings for store search |
| `OPENROUTER_API_KEY` | The chat model, the comparables judge and the partner subagent (F8, F32) |
| `STATE_SECRET` | Signs the conversation state the browser carries. At least 32 random characters, made for this deploy, not the one in `.env`. Changing it ends every open conversation |

- [ ] **Generate `STATE_SECRET` without showing it:**
      `sed -i '' "s/^STATE_SECRET=.*/STATE_SECRET=$(openssl rand -hex 32)/" deploy.env`
      (macOS sed; on Linux, drop the `''`).
- [ ] **Keep `RETRIEVER=atlas`** (F44). `make deploy-check` refuses any other value.
- [ ] **Optional:**
  - `PARTNER_PROFILE_URL` turns partner search on (step 4.6).
  - `CORS_ORIGINS` lists browser origins the API accepts besides the web service's own URLs, such
    as a custom domain. `make deploy-api` always applies it. A web deploy applies it only when the
    web service's addresses changed (step 4.4), so after editing it, run `make deploy-api`, or
    `make deploy-web CORS=1` when only the web side is deploying.
  - Any other setting in `nackshop.config` may be added to override its default. `deploy-check`
    lists overrides; leave the spend caps (step 5) at their defaults unless you mean to change them.
- [ ] **`make deploy-check`.** It checks names, that the values it needs are present, placeholders,
      and the shape of each value. It names problems, never values.
  - It refuses: an unknown name (a typo would otherwise do nothing), Local Intelligence's
    `LI_API_KEY` and `LI_BASE_URL`, and a local Mongo URI.
  - It also catches anything `Settings` itself would refuse.
  - Fix until it says `deploy.env is ready.`

Ask NACK passed its secrets the same way: environment variables, never in an image, a build upload
or git. Secret Manager would also hide them from anyone who can read the service's configuration;
that is a possible follow-up, not set up here.

## 3. Atlas network access for Cloud Run

Cloud Run has no fixed outgoing IP address. ARCHITECTURE.md Section 6 therefore opens both clusters
to `0.0.0.0/0`, protected by strong passwords and per-database users. A fixed IP would need a VPC
connector and Cloud NAT, which cost money; it wasn't chosen.

- [ ] **Network access, in each cluster's own Atlas account:** cluster A (project catalog, live data)
      and cluster B (extended range) each list `0.0.0.0/0`.
- [ ] **The API users exist with their scoped roles:** `adsp-api-project` on A, `adsp-api` on B
      (Section 6). Their passwords are the ones in `deploy.env`'s URIs.
- [ ] **Neither cluster is paused.** Free clusters pause after 30 days with no connections
      (Section 6). A paused cluster A stops the API at startup.

## 4. The first deploy

- [ ] **4.1 Preview:** `make deploy-api DRY_RUN=1`. It lists any problem a real deploy would stop
      on, then prints the gcloud commands. Values it would look up show as placeholders, such as
      `<PROJECT_NUMBER>`.
- [ ] **4.2 The API:** `make deploy-api`. It fetches `origin/main`, refuses anything but a clean
      `main` equal to it (step 0), then runs two steps:
  - It builds `us-central1-docker.pkg.dev/PROJECT/flow/api:<commit>` with Cloud Build (a few
    minutes).
  - It deploys `flow-api` with the settings in the table at the end, its environment from
    `deploy.env`, and `CORS_ORIGINS` set to the web service's URL.

  The API refuses to start if cluster A's catalog can't serve. The revision then fails and the
  previous one keeps serving; the log names the reason (step 5).
- [ ] **4.3 Its health:** `curl -s https://flow-api-PROJECT_NUMBER.us-central1.run.app/api/health`
      (the deploy prints the URL). Step 5 says what it must show.
- [ ] **4.4 The web UI:** `make deploy-web`. It builds the web image with that API URL baked in and
      deploys `flow-web`. It then compares the URLs Cloud Run serves the web service on, before and
      after the deploy.
  - Only if they differ, it updates the API's `CORS_ORIGINS` (to `deploy.env`'s entries plus
    every one of those URLs), which makes a new API revision with the same image. Otherwise it
    prints `CORS unchanged: the API is not touched` and leaves the API alone: a web-only change
    normally leaves it alone.
  - `make deploy-web CORS=1` forces the update. Use it after changing `CORS_ORIGINS` in
    `deploy.env` (or run `make deploy-api`, which always applies it).
  - It prints the web URL.
- [ ] **4.4a The film:** the web image also serves Flow's one-minute film, "A minute with Flow", at
      `/film/`, and the Start page offers it on laptops, desktops and iPads (ARCHITECTURE.md Section
      8, F101).
  - The film is a separate, private project, kept out of this repo. The deploy builds it with Vite
    from the sibling folder `../presentation` (override with `FLOW_FILM_REPO`), run with
    `VITE_FILM_HOST=flow` and relative URLs, into a temporary folder outside both repositories. It
    checks the result (its page and music are there, no path starts at the site's root, no path has
    an `ad` segment, which ad blockers hide). It records the film's tag in `film/BUILT-FROM.txt`,
    adds the build to the image as `film/`, and sets `VITE_FILM=1`.
  - It needs that folder with its `node_modules` (`npm ci` in it). Without them the deploy says so
    loudly and builds Flow without the film: no line on the Start page, and `/film/` goes to
    Flow's front page. The film's checkout should be at its lock tag, `ad-lock-2026-12-11-flow`
    (named in `docker/film.py`); a film at any other tag is built anyway, with a warning.
  - **Try the exact image first:** `make web-local` (`DRY_RUN=1` previews) builds the same image
    with docker, film included, and runs it at http://localhost:8088/ until Ctrl-C, reachable from
    this machine only. The film's direct link there is http://localhost:8088/?film. It needs docker
    and gcloud (the latter only to look up the API's address).
  - **Chat from localhost needs `?api=scripted`** (http://localhost:8088/?api=scripted). The page
    calls the live API, which answers only Flow's own origins (`CORS_ORIGINS`), so a real question
    from localhost is refused. The scripted demo needs no API.
- [ ] **4.5 Order on later deploys:** the API first, whenever both change. A web-only change needs
      only `make deploy-web`; an API-only change needs only `make deploy-api`.
- [ ] **4.6 Optional, partner search** (ARCHITECTURE.md 7.4).
  - The web service hosts our agent profile for Shopify's catalog at `/ucp/agent-profile.json`. It
    is copied from `reports/partners/agent-profile.draft.json`, so review that draft first.
  - Its URL is known before anything deploys:
    `https://flow-web-PROJECT_NUMBER.us-central1.run.app/ucp/agent-profile.json` (the project
    number: `gcloud projects describe PROJECT --format='value(projectNumber)'`). Set it as
    `PARTNER_PROFILE_URL` before step 4.2 to save a second API deploy, or later followed by
    `make deploy-api`. `make deploy-check` tests it with the API's own rule.
  - Once the web service is up, check it serves: `curl -s <that URL>`.
  - Blank, partner search stays off and the Partners press is refused with "Partner search is
    unavailable right now".

## 5. Post-deploy checks

- [ ] **Health:** `/api/health` returns
      `{"status":"ok","retriever":"atlas","catalogs":["project-2020","extended-2023"]}`.
  - `retriever` must be `atlas`. Anything else means the deploy answers from fixtures: roll back
    (step 6).
  - `extended-2023` is missing when `MONGO_URI_EXTENDED` is blank or cluster B can't serve. The
    startup log says why.
- [ ] **The startup log:** `gcloud run services logs read flow-api --region=us-central1 --limit=50 --project=PROJECT`
      shows `retriever: atlas; project-2020 (N products, D dimensions); extended-2023 (...)`, with no
      unexpected warning.
  - A warning about a missing `OPENROUTER_API_KEY` or `STATE_SECRET` means the environment didn't
    arrive.
- [ ] **The environment, by name only:**
      `gcloud run services describe flow-api --region=us-central1 --project=PROJECT --format='value(spec.template.spec.containers[0].env[].name)'`.
      A plain `describe` prints every value, secrets included: never run it without that `--format`.
- [ ] **The web's caching and compression:** a hashed bundle comes back compressed and cached for
      a year, and any path that isn't a file sends you to the front page:
      `curl -sI -H 'Accept-Encoding: gzip' https://flow-web-PROJECT_NUMBER.us-central1.run.app/assets/<a file name from the page's source>.js | grep -i -E 'content-encoding|cache-control'`
      shows `gzip` and `immutable`.
- [ ] **One scripted-demo load** (F40). Open `https://flow-web-PROJECT_NUMBER.us-central1.run.app/?api=scripted`.
  - The "Scripted demo" stamp shows, and the Demo menu lists the scripted tour.
  - A scripted turn plays with no request to the API (the browser's network panel shows none).
  - This is the offline fallback for a presentation.
- [ ] **One real question.** Open the web URL without the parameter and ask a catalog question with
      a photo.
  - Steps stream in, the answer cites products, and their cards show photos.
  - In Atlas, `adsp32027_live` gains entries in `ledger` (the paid calls: chat on OpenRouter, query
    embeddings on Voyage at $0) and one document in `traces`.
- [ ] **CORS.** A preflight from the web origin is allowed; one from elsewhere is refused (400,
      "Disallowed CORS origin"):
      `curl -si -X OPTIONS https://flow-api-PROJECT_NUMBER.us-central1.run.app/api/chat -H 'Origin: https://flow-web-PROJECT_NUMBER.us-central1.run.app' -H 'Access-Control-Request-Method: POST' -H 'Access-Control-Request-Headers: content-type' | grep -i access-control-allow-origin`
- [ ] **The spend caps** (F33), set in `nackshop.config`:
  - **Budgets:** `DAILY_BUDGET_USD` 5, `WEEKLY_BUDGET_USD` 10, `MONTHLY_BUDGET_USD` 15, in
    `TIMEZONE` America/Chicago. They are summed from the ledger and re-read every
    `BUDGET_REFRESH_S` (60 s) and after each turn. Past one, the API answers 503
    `budget_exhausted`.
  - **Rate limits per IP:** `RATE_PER_MINUTE` 20, `RATE_PER_TEN_MINUTES` 100, `RATE_PER_HOUR` 200,
    `RATE_PER_DAY` 600.
  - **Check the deploy kept them:** `make deploy-check` shows no override note for these names.
  - **Check the scaling:** max instances is 1, which keeps the in-memory limiter exact. Read it
    with `gcloud run services describe flow-api --region=us-central1 --project=PROJECT --format='yaml(spec.template.metadata.annotations)'`
    (annotations hold no secrets).
  - **Backstops outside the app:** the billing budget alert (step 1), and a credit limit on the
    OpenRouter key, if your OpenRouter account offers one.
- [ ] **If partner search is on:** one Partners press on a typed question returns a partner report,
      then NACK's short follow-up.

## 6. Rollback

Each deploy makes a new revision, and each revision keeps its own image and environment. Rolling
back the API therefore also restores that revision's settings and CORS origins.

- [ ] **List revisions:** `gcloud run revisions list --service=flow-api --region=us-central1 --project=PROJECT`
- [ ] **Send all traffic to a good one:**
      `gcloud run services update-traffic flow-api --to-revisions=REVISION=100 --region=us-central1 --project=PROJECT`
      (the same for `flow-web`).
- [ ] **Trap: a pinned service ignores new deploys.** While traffic is pinned to a named revision,
      every new revision gets none of it: a `make deploy-api`, and also the CORS update at the end
      of a `make deploy-web` that makes one, so the serving API keeps its old origins. `deploy.py`
      still prints the URLs as if the new revision were live.
- [ ] **After the fix is deployed, unpin:**
      `gcloud run services update-traffic flow-api --to-latest --region=us-central1 --project=PROJECT`
      (the same for `flow-web`). Check with
      `gcloud run services describe flow-api --region=us-central1 --project=PROJECT --format='value(status.traffic)'`.
- [ ] **A failed start needs no rollback.** A revision whose API refused to start never takes
      traffic: the previous revision keeps serving.

## 7. Teardown

- [ ] **The services:** `gcloud run services delete flow-web --region=us-central1 --project=PROJECT`,
      then the same for `flow-api`.
- [ ] **The images:** `gcloud artifacts repositories delete flow --location=us-central1 --project=PROJECT`
      (every tag in it).
- [ ] **The build uploads:** Cloud Build keeps each source upload in the bucket
      `gs://PROJECT_cloudbuild/source/`. Delete them with
      `gcloud storage rm --recursive gs://PROJECT_cloudbuild/source/`.
- [ ] **If created:** the runtime service account,
      `gcloud iam service-accounts delete flow-run@PROJECT.iam.gserviceaccount.com --project=PROJECT`.
- [ ] **Credentials:** rotate the two Atlas API users' passwords and the OpenRouter and Voyage keys
      if the project is over, then delete `deploy.env`.
  - Leave the clusters and their network access: development and the index builds use them too.
- [ ] **A project made only for Flow:** `gcloud projects delete PROJECT` removes everything at once.

## What the deploy sets, and why

| Setting | API | Web | Why |
| --- | --- | --- | --- |
| Region | `us-central1` | `us-central1` | F10: next to the Atlas clusters |
| Instances | 0 to 1 | 0 to 1 | Scale to zero; one instance keeps the API's in-memory rate limiter exact (F33) |
| Request timeout | 600 s | 300 s (default) | A turn streams for up to `TURN_TIMEOUT_S` (180 s) of agent time, plus a forced final answer and a repair round that may run past it. A partner press adds its search before the follow-up. The API ends every turn itself; 600 s is only a backstop |
| Memory, CPU | 1 GiB, 1 CPU, startup boost | 256 MiB, 1 CPU | Measured locally: about 190 MiB with both color tables loaded, about 250 MiB while decoding one 16-megapixel photo (`MAX_PHOTO_PIXELS`); 1 GiB leaves room for several at once |
| Access | Public | Public | The page calls the API directly from the browser, so the per-IP limiter sees each visitor (as in Ask NACK) |
| Environment | `deploy.env`'s settings, plus `CORS_ORIGINS` | None | Settings by environment variable; `--env-vars-file` replaces them all on each API deploy, so none go stale |
| Image tag | The commit's short hash | The same | A tag always names a commit on GitHub |

Cold starts: with no instance warm, the first request waits for a start, including the API's
startup check of the catalogs. Before a presentation you may keep one instance warm with
`gcloud run services update flow-api --min-instances=1 --region=us-central1 --project=PROJECT`, then
set it back to 0 afterwards. An idle warm instance is billed. **Trap:** every `make deploy-api`
passes `--min-instances=0`, so a deploy in between turns the warm instance off again.
