# Providing the Spider SQLite Databases

This repository does **not** include the Spider SQLite databases (`*.sqlite`), and this guide does not invent download URLs. Obtain Spider from the official Spider dataset distribution and place the SQLite database directory either on Google Drive or in a local folder.

## Expected Directory Layout

`select_databases.py` supports either of the following layouts under `spider_root` (configured in `natural_errors/config.yaml`):

1. **Standard Spider layout:**
   ```text
   <spider_root>/
     <db_name>/
       <db_name>.sqlite
   ```
2. **Flat layout:**
   ```text
   <spider_root>/
     <db_name>.sqlite
   ```

## Setting `spider_root` in Colab

1. Upload Spider's `database/` folder to Google Drive (e.g., `MyDrive/spider/database/`).
2. Mount Drive in Colab (`drive.mount('/content/drive')`).
3. Update `spider_root` in `natural_errors/config.yaml` (or pass `--spider-root /content/drive/MyDrive/spider/database` on the CLI).

## Overlap Safety

All `40` databases listed in `natural_errors/exclusion_dbs.txt` (the `13` held-out test databases + every database used in `dev_v2`, `dev_extended`, and archived dev splits) are **strictly excluded**. `select_databases.py` fails immediately if any chosen database collides with `exclusion_dbs.txt`.
