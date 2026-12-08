# MEyeProDB — SQL Server Setup Guide

Database engine: **Microsoft SQL Server 2022 Express** (`DESKTOP-10AUGS1\SQLEXPRESS`, Windows Authentication).

## 1. Create & Seed Database via `sqlcmd`

Run the three scripts in strict order from the repository root (`C:\Users\Muneeb\Projects\mi_eye-pro`).
The `-I` flag enables `QUOTED_IDENTIFIER ON`, which is required by SQL Server for filtered unique indexes and `ISJSON` checks (each script also sets `SET QUOTED_IDENTIFIER ON` explicitly).

```powershell
$SQLCMD = "C:\Program Files\Microsoft SQL Server\Client SDK\ODBC\170\Tools\Binn\SQLCMD.EXE"

& $SQLCMD -S "DESKTOP-10AUGS1\SQLEXPRESS" -E -I -b -i "backend\database\01_schema.sql"
& $SQLCMD -S "DESKTOP-10AUGS1\SQLEXPRESS" -E -I -b -i "backend\database\02_views.sql"
& $SQLCMD -S "DESKTOP-10AUGS1\SQLEXPRESS" -E -I -b -i "backend\database\03_seed.sql"
```

- `01_schema.sql` drops (if present) and recreates `MEyeProDB` with all **25 tables** in Parent -> Child order.
- `02_views.sql` is cleanly re-runnable (`CREATE OR ALTER VIEW`) and creates **5 reporting views** plus **10 covering nonclustered indexes**.
- `03_seed.sql` is idempotent and populates BIIT pilot data (venues, cameras, sections, courses, demo accounts with Argon2id hashes for password `Demo@1234`, timetable, sessions, attendance, dispute, swap, gate log, bunk alert, director remark, and notifications).

---

## 2. Verify Python / SQLAlchemy Connectivity

Create `backend\.env` from `backend\.env.example`, then run with the `bsaigpu` environment:

```powershell
C:\Users\Muneeb\miniconda3\envs\bsaigpu\python.exe backend\api\verify_db.py
```

---

## 3. Open in SSMS 21 & View Database Diagram (ERD)

1. Open **SQL Server Management Studio 21 (SSMS)**.
2. Connect to Server:
   - **Server name:** `DESKTOP-10AUGS1\SQLEXPRESS`
   - **Authentication:** `Windows Authentication`
   - **Trust server certificate:** Checked
3. Expand **Databases → MEyeProDB**.
4. To generate the ERD:
   - Right-click **Database Diagrams** → **Install Diagram Support** (click **Yes** if prompted for `dbo` diagram support).
   - Right-click **Database Diagrams** → **New Database Diagram**.
   - Select all 25 tables (`Ctrl+A`) → click **Add** → **Close**.
   - Right-click the canvas → **Arrange Tables** to auto-layout all foreign-key relationships cleanly.
