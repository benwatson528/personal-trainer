# Storage backends

`config/config.yaml` selects the backend:

- `local`: filesystem under `data/`, mirroring the Drive folder structure. Only for local development and the one-off seeding step below; the committed repo ships no `data/` (it is gitignored), so nothing here is public.
- `drive`: Google Drive, authenticated as your own account. Set `storage.root_folder_id` and either `storage.oauth_token_file` (recommended) or `storage.credentials_file`.

## Set up Drive once

1. Create an OAuth client (Desktop app) in the Google Cloud Console and download its JSON — exact steps are in the `scripts/gdrive_auth.py` docstring. Never commit the JSON.
2. Run the one-time login to write a token:

   ```bash
   PYTHONPATH=src .venv/bin/python scripts/gdrive_auth.py \
     --client-secrets config/gdrive_client_secret.json \
     --token config/gdrive_token.json
   ```

3. In Drive, create a folder named `Personal Trainer` and copy its ID from the address bar (`.../folders/<FOLDER_ID>`) into `storage.root_folder_id`.
4. Confirm `storage.backend: drive` and point `storage.oauth_token_file` at the token file. (The `root_folder_id` committed in `config/config.yaml` is the maintainer's — replace it with your own from step 3.)
5. If you have an existing local `data/` mirror to upload, seed Drive from it (idempotent — safe to re-run). A fresh clone has no local `data/`: the live files already live in Drive, and the test suite uses `tests/fixtures/`.

   ```bash
   PYTHONPATH=src .venv/bin/python scripts/gdrive_migrate.py
   ```

6. Restart the server.

## Why OAuth rather than a service account?

Service accounts have **no Drive storage quota and cannot own files**, so they only work on Workspace shared drives. On a personal Gmail (read: your Drive) uploads fail with `storageQuotaExceeded` — noted in Google's own Drive API docs. Running OAuth as yourself means files are yours and count against your normal quota.
