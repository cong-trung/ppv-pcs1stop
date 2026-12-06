# PCS 1-Stop (v2)

The PCS pcs_die_file editor (NiceGUI) with PyUber TP-bin lookups.  Workflow paths are not checked on PC1 itself: the page
submits a batch task to the **WorkerHub**, a WorkerHub worker runs `scripts/check_paths.py` against the file shares, and
the answer comes back into the Check column.

```
   PC1 (this app)                    WorkerHub (task service)              WorkerHub worker
+---------------------------+     +---------------------------+     +-----------------------------+
| NiceGUI pcs_die_file page | --> | task queue + app API      | --> | scripts/check_paths.py      |
| PyUber  TP-bin lookups    | <-- | polls until terminal      |     | maps M: by product, looks   |
| /api/health, /pcs/*       |     | bearer app token          |     | the paths up, prints JSON   |
+---------------------------+     +---------------------------+     +-----------------------------+
```

PC1 has no task queue and no database of its own: tasks live in the WorkerHub.  PC1 keeps its settings in `config.json`,
the TP-bin CSVs in its temp folder and its log in `data/pcs1stop.log`.

## Run PC1

```powershell
uv sync
uv run app.py                    # or: uv run app.py --config other.json
```

Open <http://localhost:8007> on that PC, or the site's public address (as shipped,
<http://ppv-pcs1stop-ss.intel.com>).  The app never opens a browser by itself.  Everything is configured in `config.json`
(see the top of `config.py` for every key); every path in it is relative to the folder of `config.json`:

| key | meaning |
| --- | --- |
| `paths.alarm_map` | the `AlarmIdMapping.xml` that `pcs_die_file_checker` uses. The copy that ships with the app is `DpcConfig/V1.00/AlarmIdMapping.xml` - nothing outside this folder (no `C:\DpcConfig`) is needed. For another version put the file there and change the path |
| `checker.bin_digit_exceptions` | Bin numbers allowed although they break the digit rule (`FB` needs 4 digits, `IB` 2, `DB` 8); default `IB: [1, 5, 6, 7, 8, 9]`, `FB: [100, 500, 600, 700, 800]`, `DB: [1000000, 5000000, 6000000, 7000000, 8000000]`. The defaults only fill in what `config.json` lacks: a list in `config.json` replaces the default list of that kind, so change the lists **in `config.json`** (the next check uses them, no restart) - editing the defaults in `config.py` does nothing for a `config.json` that already has them |
| `checker.skip_workflow_check` | `true` = `pcs_die_file_checker` does not require the Workflow files to exist on PC1 (a WorkerHub worker checks them, see *WorkerHub path checks*) |
| `server.host` / `server.port` | where the app listens (restart needed). Shipped: `0.0.0.0:8007` - `0.0.0.0` is what the Docker container needs (the published host port is `APP_PORT` in `.env`; keep `docker-compose.yml` in sync if you change it). `127.0.0.1` = this PC only, right behind a local reverse proxy |
| `server.public_url` | the address the users reach the app at: the site, `http://ppv-pcs1stop-ss.intel.com` (scheme + host + optional port, no folder after it; empty = unset). The app itself serves at `/` - the reverse proxy owns the outside address |
| `server.websocket` | how the browsers stay connected. `false` (default, as shipped) = plain HTTP polling, which works behind every reverse proxy at once. `true` = WebSocket first, polling as the fallback: lighter, but IIS + ARR often cannot relay it - the browser then waits about 20 s before it falls back, or keeps retrying the WebSocket - and the page stays empty meanwhile |
| `server.compression` | `false` (default, as shipped) = the app compresses nothing: NiceGUI gzips its pages and the socket.io engine gzips every polling response of 1 KB or more, and behind IIS, which compresses by itself, that makes two layers. The browser undoes only one, the NiceGUI connection receives binary garbage, drops the session and reconnects for ever - small updates get through, every big one (a pcs_die_file's tables) is lost. `true` = the app compresses (a direct connection without a proxy) |
| `ui.product` | `SST` or `HST` - the Product box (remembered here): which share the WorkerHub script maps `M:` to (see *WorkerHub path checks*), and what the Action / Alarm Config Key pickers of the rule grid offer (see *Action and Alarm Config Key pickers*) |
| `program_bins.datasources` | ordered PyUber source names (restart needed), default `["VN_PROD_ARIES", "SVC_PROD_ARIES"]`; each lookup queries every source and deduplicates results |
| `program_bins.cleanup_at` | the time of day (`HH:MM`, 24 hours, on the app's clock; restart needed), default `00:00`: every day at that time the app deletes every file in the `pcs1stop_bins` folder of its temp directory, where the TP lookups save their CSVs (see *TP bins*). `""` = never delete |
| `workerhub.url` | the WorkerHub base URL the app calls. Shipped: `http://workerhub-api-1:8000`, the API container on the shared `workerhub_default` Docker network; for a run outside Docker set this or the `WORKERHUB_URL` environment variable (the variable wins). Empty + no variable = path checks are off (restart needed) |
| `workerhub.script_id` / `workerhub.script_version` | the registered WorkerHub script that checks the paths (`scripts/check_paths.py`) |
| `workerhub.worker_group` | the WorkerHub worker group that may take the check tasks; a worker in another group never sees them |
| `workerhub.poll_interval_s` | seconds between task status polls (2.0) |
| `workerhub.timeout_s` | how long PC1 waits for one batch task before the Check cells say `Timeout` (60.0) |
| `WORKERHUB_APP_TOKEN` | environment variable only, never in `config.json`: the WorkerHub app token PC1 sends on every WorkerHub call (`Authorization: Bearer ...`). Empty = path checks are off. Set it in `.env` for Docker |
| `oracle.portable_dir` | legacy Oracle service setting; does not affect active PyUber lookups |
| `oracle.alias` | legacy Oracle service setting; does not affect active PyUber lookups |

Pages: `/` pcs_die_file editor (with the *TP Name* box, see *TP bins* below); `/api/health` is the liveness check.
Logs go to the console and `data/pcs1stop.log`; at start-up the log says which alarm map is in use, that the TP-bin backend
is PyUber, whether WorkerHub path checks are enabled (and which script / group), and when the next CSV cleanup is due.
Settings are read once at start-up, except `paths.*` and `checker.*`, which are picked up by the next validation.
Changing the Product box saves `config.json` again, but reads it first and changes only `ui.product`: a hand edit is kept.
(A `config.json` that is broken at that moment is left alone, and the page says so.)

## Deploy with Docker

`Dockerfile`, `docker-compose.yml` and `docker-entrypoint.sh` run the app as a container on PC1.  The compose file

* publishes `${APP_PORT:-8007}` on the host to port 8007 in the container,
* mounts the host's Kerberos ticket cache (`${KRB5_CCACHE_DIR}:/krb5`) and sets `KRB5CCNAME` - the TP lookups need the
  ticket `auto_auth.sh` keeps fresh on the host,
* mounts `./data:/app/data`, so `data/pcs1stop.log` stays on the host,
* joins the external `workerhub_default` network, where the WorkerHub API is reachable under its container name
  (`http://workerhub-api-1:8000` in the shipped `config.json`),
* restarts the container unless it was stopped, and health-checks `http://127.0.0.1:8007/api/health`.

```bash
cp .env.example .env     # fill it in: KRB5_CCACHE_DIR (required), KRB5_CCACHE_FILE, APP_PORT, WORKERHUB_APP_TOKEN
docker compose up -d --build
```

`krb5.conf` is copied into the image; at every start `docker-entrypoint.sh` prints the Kerberos ticket state (`klist`) and
warns when there is no valid ticket - PyUber queries fail without one.  The image is built from `Dockerfile` (Python 3.13,
PyUber from Intel's devpi, the packages of `requirements.txt`, and the .NET runtime PyUber needs).

The `workerhub_default` network is external to this compose file: it exists while the WorkerHub stack runs.  Create it with
`docker network create workerhub_default` if it does not exist yet.

**Published through IIS.** IIS (URL Rewrite + ARR) publishes the app at `http://ppv-pcs1stop-ss.intel.com` on port 80, and
that address is what the users use.  The site's `web.config` is `deploy/iis/web.config` (one rewrite rule to
`http://127.0.0.1:8007` - change the port there if you change `APP_PORT` or `server.port`): copy it into the site's folder.
The browsers use plain HTTP polling (`server.websocket` is `false`), so IIS needs no *WebSocket Protocol* feature; a
WebSocket that IIS cannot relay leaves the page empty.  The app sends everything uncompressed (`server.compression` is
`false`): IIS compresses by itself, and a response that is compressed twice cannot be read by the browser.

**After a restart.** Docker brings the container back on its own (`restart: unless-stopped`); when you run the app by hand
(`uv run app.py`), start it again the same way.  Nothing is queued on PC1: open the pcs_die_file again and its paths are
checked fresh.

## WorkerHub path checks (pcs_die_file page -> WorkerHub)

The paths in the *List Workflow* table are **always checked, nobody has to ask**: when a pcs_die_file is uploaded, when a
path is added or changed, and when the Product box changes, every path that has not been checked yet goes to the WorkerHub
as **one batch task**.  PC1 submits it, polls until the WorkerHub is done with it, and writes the per-path answer into the
read-only **Check** column - it never asks the user and never blocks Save.

**What PC1 sends.**  A `POST` to `<workerhub.url>/api/app/tasks` with the app token as `Authorization: Bearer ...`:

```json
{
  "type": "execute_script",
  "script_id": "272b1d1c-af2d-405f-b244-368e352151da",
  "script_version": "1.0.2",
  "worker_group": "ppv-pcs1stop-workers",
  "parameters": {"paths": ["M:\\pcs\\prod\\workflows\\SST_PowerCycle.xml"], "product": "SST"},
  "resource_requirements": {},
  "idempotency_key": "pcs1stop-<uuid>"
}
```

`script_id` / `script_version` / `worker_group` are the `workerhub.*` keys of `config.json`; `paths` are the distinct,
non-empty Paths of the List Workflow table in file order, `product` is the value of the Product box.  PC1 then polls
`GET <workerhub.url>/api/app/tasks/<id>` every `workerhub.poll_interval_s` seconds until the task reaches a terminal status
(`succeeded`, `failed`, `timed_out`, `cancelled`, `unknown`) or `workerhub.timeout_s` runs out - then the Check cells say
`Timeout: ...` and a toast warns.

**The script that runs on the worker.**  `scripts/check_paths.py` (standard library only), the copy registered in the
WorkerHub under `workerhub.script_id` / `workerhub.script_version`.  It reads the parameters from the JSON file named by
the `WORKERHUB_PARAMETERS_FILE` environment variable and maps the drive letter before it looks:

| product | the pcs_die_file says | the worker looks at |
| --- | --- | --- |
| `SST` | `M:\pcs\prod\workflows\SST_PowerCycle.xml` | `\\ssfile2.ss.intel.com\sst_rms\pcs\prod\workflows\SST_PowerCycle.xml` |
| `HST` | `M:\pcs\prod\workflows\HST_PowerCycle.xml` | `\\ssfile2.ss.intel.com\hst_rms\pcs\prod\workflows\HST_PowerCycle.xml` |

Only the drive letter changes (`m:` / `M:/...` count too); a path on another drive, a `\\server\share\...` path and
`M:file` without a slash stay as written.  The worker group that takes these tasks must be able to read the shares.

The script prints a JSON report on stdout:

```json
{"product": "SST", "total": 2, "existing": 1, "missing": 1, "errors": 0, "all_exist": false,
 "results": [{"original_path": "M:\\pcs\\...", "mapped_path": "\\\\ssfile2...", "exists": true, "is_file": true,
              "size": 23456, "modified": "...", "error": null}, ...]}
```

Exit code `0` = every path exists; exit code `1` = at least one path is missing or the look-up errored - **a normal
answer, not a broken check**.  The WorkerHub records a task with exit code 1 as `failed`, but PC1 reads the report from the
last attempt's stdout in both cases and shows one result per path.  Only when there is no readable report (stdout empty or
truncated, the script never ran, HTTP / auth errors, ...) do the Check cells say `Failed: ...`.

**What the Check column shows** (the page colours it by the leading word):

| text | meaning |
| --- | --- |
| `Checking...` | the batch task is on its way |
| `OK` | the worker looked and the file is there |
| `Not found` | the worker looked and the file is not there - a *result*, not a failure |
| `Failed: ...` | the worker could not look (access denied, share unreachable, ...) or the task / script failed |
| `Timeout: ...` | no terminal answer within `workerhub.timeout_s` |

Things to know:

* The answers are information only: they never block Save.
* All waiting paths go as **one batch task**; a path is asked about once however often the pcs_die_file is edited - a new
  path costs one new batch, nothing else is re-sent.  To check everything again, upload the file again (or change the
  product and back).
* If the whole batch failed or timed out (no report), the paths are not marked as checked: the next time the paths are
  scheduled - an edit, a reload, a product change - they are sent again.
* The Product box applies to the checks: after it changes, every path is checked again for the new product.
* While a pcs_die_file is being opened the page ignores edits and a second upload ("A pcs_die_file is being opened - one
  moment"), so the grids can never show one pcs_die_file while the edits go to another.
* WorkerHub is not configured (no `workerhub.url` / `WORKERHUB_URL`, or no `WORKERHUB_APP_TOKEN`): the Check column stays
  empty and the start-up log line says `WorkerHub path checks: disabled`.
* To ship a changed script: register the new version in the WorkerHub, put it into `workerhub.script_version` in
  `config.json` and restart.  The shipped registration: script `272b1d1c-af2d-405f-b244-368e352151da`, version `1.0.2`,
  group `ppv-pcs1stop-workers`.

## TP bins (TP Name box -> PyUber)

The **TP Name** box in the toolbar takes the name of a test program (TP). It never changes the open pcs_die_file; the bins it
looks up are compared with the rules (see *Missing bins* and *Unit level bins* below).
Type or paste it and leave it alone: **10 seconds after the last keystroke** the value is recorded, the app looks the TP's
bins up through PyUber and saves them - and, at the same moment, the bins its units had (see *Unit level bins*). Every keystroke
starts the 10 seconds again; emptying the box cancels the wait. The status bar at the bottom follows it: `TP: query in 12 s ...`,
`TP 'EMRR1X3B13K2634A': querying program bins ...`, then `TP 'EMRR1X3B13K2634A': 13978 bin(s) queried` - or why it failed (a toast says
so too). The CSV's folder is not shown there; it is in the log.

The two TP status labels in the status bar (the TP's bins, and the bins of its units) and their progress bars move together:
every keystroke empties both bars and starts both countdowns (`TP: query in 12 s ...` and `TP Unit: query in 12 s ...`), both
switch to `querying ...` when the 10 seconds are over, and emptying the box puts both back to `TP Status` / `TP Unit Status`.
A lookup of the name before that ends while you type again does not touch them (its bins still go to their CSV and a toast
says how it went), so the bar never shows the outcome for one name next to the countdown for another.

**Datasources.** `program_bins.datasources` lists PyUber/UNIQE datasource names (not TNS aliases); defaults:
`VN_PROD_ARIES` and `SVC_PROD_ARIES`. Both lookups (the TP's own bins and the bins of its units) query every source in
order. A `(PROGRAM_NAME, BIN_NUMBER)` found in more than one source is written once, with the first source's rows first.
If a source cannot be reached or queried, the whole lookup fails and names that source; no partial CSV is written.

The old Oracle service remains in `services/program_bins.py`; the app no longer imports or selects it. The
`pcs_oracle_portable/` files remain untouched. Re-enabling that path requires restoring the old service wiring manually.

**Where the SQL is.** Active lookups read SQL files from the **`queries/`** folder next to `app.py` and execute them through
PyUber; Polars reads the query results. One `.sql` file per query (a comment on top says what it is and which bind
variables it takes):

| file | what | bind variables |
| --- | --- | --- |
| `queries/program_bins.sql` | the Test Program query of the old WinForms app: the bins a TP defines | `programname` |
| `queries/unit_tp_bins.sql` | the unit level query of the old WinForms app, cut down to the bins of its units | `programname`, `min_ww` |
| `queries/who.sql` | how the login was done (`AUTH`) and which `SERVICE` it reached - for the self-test | - |

The files are read at every lookup: edit and save, the next lookup uses the new text - no restart. A `;` at the end (as SQL
Developer writes it) is dropped. A bind variable that is no longer in the text is not passed. The TP name is always a bind
variable, never part of the SQL text. Of the three columns `program_bins.sql` returns (`PROGRAM_NAME`, `BIN_DESCRIPTION`,
`BIN_NUMBER`) the CSV keeps two and deduplicates each pair across all datasources, in configured order:

```
%TEMP%\pcs1stop_bins\bins_EMRR1X3B13K2634A.csv
PROGRAM_NAME,BIN_NUMBER
EMRR1X3B13K2634A,9103
EMRR1X3B13K2634A,91030000
...
```

`%TEMP%` is the temp folder of the process that runs the app: the user's own for `uv run app.py`, `/tmp/pcs1stop_bins`
inside the Docker container (not a host folder unless you mount one). The next lookup of the same TP replaces the file - also when the TP has no bins
(a toast says so; only the header is left). If the file is open in another program (Excel locks it) the bins go to
`bins_<TP>_1.csv` (`_2`, ...) instead and a toast says so: a lookup never fails for that. In the file name every character
other than letters, digits, `.`, `_` and `-` becomes `_`.

**Cleanup.** The CSVs are working files, so the app empties the folder every day at `program_bins.cleanup_at` (default `00:00`
on the app's clock; `""` turns it off): every regular file in `%TEMP%\pcs1stop_bins` is deleted (`bins_<TP>.csv`,
`bins_<TP>_1.csv`, `unit_bins_<TP>.csv`, ...); the folder itself and any subfolder stay. It is a background job of the app,
not a task for the WorkerHub: a WorkerHub worker cannot reach the app's local temp folder. It does not run when the app starts, and a night the app
was down is not made up. A file that another program has open (Excel) cannot be deleted: it stays, `pcs1stop.log` names it
in a warning, and the next cleanup takes it. The log also says at start-up when the next cleanup is due, and after each one
how many files it deleted. A page left open over the night, with a TP looked up, then reports `the file is gone - query the
TP again` in its Missing Bins tabs until the TP is queried again.

PyUber runs through Intel's Uber/UNIQE client and requires its .NET runtime (the Docker image installs it); the user the app
runs as must have access to every configured datasource. `queries/who.sql` remains the dormant Oracle module's self-test
query; it is not part of active TP-bin lookups.

## Unit level bins (second Missing Bins tab)

Next to the **Missing Bins** tab is the tab **Missing bins based unit level data lasted 60 days**. It does the same with
other bins: not the ones the TP *defines*, but the ones its *units had* in the last 60 days, so a bin that no unit ever hits
does not show up. The lookup is part of the TP Name box: the same 10 seconds, then `queries/unit_tp_bins.sql` runs - in a
timer of its own, because it takes far longer than the TP's own bins and must not hold up the countdown. Its status has a
place of its own in the status bar: `TP 'EMRR1X3B13K2634A': querying unit level data ...`, then
`TP 'EMRR1X3B13K2634A': 412 unit level bin(s) in the last 60 days`.

* The SQL is the unit level query of the old WinForms app (`unit_tp_query`) cut down to what the bins need: `SELECT DISTINCT
  program_name, interface_bin, functional_bin, data_bin` over `A_Testing_Session` joined to `A_Device_Testing`, so the database returns
  a few thousand rows however many units the TP has. The join of those two tables and the list of operations are the old
  query's, unchanged. What the old query had besides - the joins to `A_Device_Item` and `A_Device_Item_ULT_Log`, 37 columns
  in an inline view with its own `SELECT DISTINCT` - never reached the bins and is gone, and `program_name` is compared as it
  is (`= UPPER(:programname)`; every TP name is upper case) so that the index `TS_TP_FK_I` is used. A TP with 49 000
  sessions in 30 days went from 171 s to under 1 s, with the same bins; the comment on top of the file says what must stay.
* **60 days**: the old query started at a fixed work week (`lao_start_ww >= 202521`). Here it is the bind variable `min_ww`,
  the Intel work week of *today minus 60 days* (`UNIT_DAYS` and `work_week` in `services/program_bins_common.py`; Sunday to
  Saturday, week 1 holds January 1, written YYYYWW). It is a work week, not a day: the first week is taken whole.
* **A unit counts with its most detailed bin**: `data_bin`, else `functional_bin`, else `interface_bin`, written as a whole
  number (a NUMBER that arrives as `91030000.0` is `91030000`). The bins nest - `91030000` is in `9103`, which is in `91` - so
  a unit whose bin is in a rule is covered at every level.
* The bins are saved as `%TEMP%\pcs1stop_bins\unit_bins_<TP>.csv` (`PROGRAM_NAME,BIN_NUMBER`, like `bins_<TP>.csv`; the same
  rules for a file that is open in Excel) and go through **the same check as the Missing Bins tab** - see below. The tab has
  its own badge, the status bar says `Validation: OK, 120 bin(s) missing, 15 unit level bin(s) missing`, and it never blocks
  Save either.

## Duplicate bins (Warning tab)

Validation has one more step after `pcs_die_file_checker`: it looks for XOFYBIN rules whose bins lie completely inside the
bins of another rule of the **same `Valid Operations`** (`pcs_die_file/duplicates.py`, the logic of `dupilcate.md`). It is
**only a warning**: the pcs_die_file stays valid and **Save stays on**.

* The `Bins` of every rule become ranges of the 8 digits of a DB bin: `DB88050218` = `88050218-88050218`, `FB7006` =
  `70060000-70069999` (padded with `0` for the start and `9` for the end), `IB70` = `70000000-70999999`, `FB8090-8099` =
  `80900000-80999999`, `IB9-99` = `90000000-99999999`.
* What stands in `[ ]` is a deliberate carve-out and is cut out: `IB70,[FB7056]` = `70000000-70559999` and
  `70570000-70999999`. These *effective ranges* - never the text - are what rules are compared by.
* Rules are only compared inside the same `Valid Operations` (the value of their `<RuleGroup>`): two different values -
  and a rule outside any group (`""`) against a rule of a group - never pair up, so the same bins under two operations are
  no duplicates.
* A rule whose effective ranges lie completely inside those of another rule is a duplicate of it (two rules with the same
  ranges are duplicates of each other). **Not** reported: a rule that only overlaps another one, and a rule that sits in a
  carve-out (`FB7056` next to `IB70,[FB7056]`, `DB80905871` next to `FB8090-8099,[DB80905871]`) - that is on purpose.
* Rules with `LowYield` in their name (any case) are skipped, and so is a rule whose Bins cannot be read (the checker
  reports those).

On the page the row of the duplicate turns **yellow** (red when the rule has an error as well), its **Note** cell says
`Duplicate of <RuleName>` (`+N more` after three rules), the **Warning** tab - with a badge that counts them - lists every
duplicate with its bins, its ranges and the rule it lies inside, and the status bar says `Validation: OK, 8 warning(s)`.
The Note is information like Validation Error: it is not part of the file and cannot be edited.

## Missing bins (Missing Bins tab)

When a TP has been looked up (TP Name box) the validation also compares its bins with the rules
(`pcs_die_file/missing_bins.py`): the bins that **no rule has** are listed in the **Missing Bins** tab of the XOFYBIN table,
one bin number per line (a badge counts them, the status bar says `Validation: OK, 120 bin(s) missing`). It is information
only: it never makes the check fail and **Save stays on**. The check runs again whenever the rules change and whenever
another TP is looked up; with no TP the tab says what to do. The tab **Missing bins based unit level data lasted 60 days**
(see *Unit level bins* above) runs exactly this check on the CSV of the bins the TP's units had.

* The bins are read from the CSV the lookup saved (`PROGRAM_NAME` and `BIN_NUMBER`, see above) with Polars: the file is
  scanned lazily (`polars.scan_csv`), only those two columns are read, and a bin counts once however often it is listed.
  Rows whose `BIN_NUMBER` is no number of 1 to 8 digits are left out (the tab says how many).
* A bin number stands for a range of the 8 digits of a DB bin, like the bins of a rule: `91030000` is itself (a DB), `9103`
  is `91030000-91039999` (an FB), `91` is `91000000-91999999` (an IB). It is **in a rule** when that whole range lies inside
  what the rules cover - so a rule with only `DB91030000` has that DB but not the FB `9103`.
* A rule covers its `Bins` **without the `[ ]` parts**: they are not subtracted, so `IB70,[FB7056]` covers IB70 as a whole.
* Rules with `LowYield` in their name (any case) are **not used**: they cover nearly everything and would hide every gap.
  A token of a rule that is no bin is skipped (the checker reports it).
* The list is sorted by bin, an FB before its DBs: `9103`, `91030000`, `91030001`, ..., `9104`, ...

## Quality bin tab (XOFYBIN Rule)

Next to the **Rule** tab of the XOFYBIN table is the tab **Quality bin**: the same table, with the same columns and the
same editing, but only the rules whose **X** and **Y** are both `1`. It is the same data - an edit in either tab changes
the file - and the filter follows the X / Y cells as they are edited (a rule that no longer matches leaves the tab).

## Adding and deleting rows

Every table takes new rows: **Add row** puts one right below the selected row (below the last row when nothing is
selected) and switches Edit mode on. It copies the structure and the settings of that row - same RuleGroup /
ConfigGroup, same alarms - with what identifies the rule emptied: XOFYBIN: RuleName, Bins and the alarms' BinOrToken;
PARAMETRIC: RuleName, ParameterName and the alarms' BinOrToken; workflow: Key and Path. The validation flags the row
until it is filled in; the PARAMETRIC grid has a **Rule Name** column and, like the XOFYBIN grid, a **BinOrToken**
column for exactly that. The trash icon deletes a row, Ctrl+Z puts it back exactly where it was, Ctrl+Y redoes it.

## Action and Alarm Config Key pickers (XOFYBIN Rule grid)

A rule runs its `<Alarm>`s in order, each with an `Action` from `AlarmIdMapping.xml`. The Action `ConfigKey` runs the
workflows of a ConfigGroup of the **List Workflow** table - the one the alarm's `ConfigKey` attribute names - so the keys
belong to the ConfigKey actions, in the same order (`tests/EMR_MCC_Die.xml`: `Socket` -> `ConfigKey` (`Check_DUT_Orientation`)
-> `Escalate`). In **Edit mode** a double click (or Enter, or just typing) on the **Action** or **Alarm Config Key** cell of a
rule opens a picker under the cell instead of a text box:

* **Choose** (top): a search box and the choices - the `Actions` of `AlarmIdMapping.xml`, or the Keys of the List Workflow
  table (read when the picker opens, so a key you have just added is there). Click a choice to add it, click it again to add
  it twice: the real files have `Socket; Socket; Escalate`, and the same key twice in one rule (`SST_ReplaceMB`,
  `SST_ReplaceMB`, `SST_Escalate`). Enter in the search box adds the first match.
* **Order**: what is picked, in order. Drag a row to move it, `x` takes it out.
* **Apply**, Enter in an empty search box, a click outside or Tab (which then goes on to the next cell, as in a text cell)
  apply the list; Esc and **Cancel** drop it. Nothing is sent when the list did not change.

The **Product** box decides what is picked (`pcs_die_file/flow.py`):

| Product | Action cell | Alarm Config Key cell |
| --- | --- | --- |
| HST | the actions of the rule. A ConfigKey action keeps its key when it is dragged to another place, and one that is taken out takes its key with it | only for a rule that has a ConfigKey action: one slot for each of them, in the order of those actions (`x` empties a slot; there cannot be more keys than ConfigKey actions) |
| SST | not edited - it is always `ConfigKey` | the keys: one ConfigKey alarm for each key, and a key may come up again |

The list goes to the server (`pcs_flow`) and the rule gets exactly those alarms - `PcsDieFileDoc.set_flow` - in one undo
step. More alarms are copies of the last one (with the next `Order`), fewer take the last alarms out, and what else an
alarm carries (Order, BinOrToken, Severity ...) stays with its place. The server checks the picked names against the alarm map
and the List Workflow keys; a name the rule has already is always fine, so a pcs_die_file with an odd value can still be edited
(the picker shows it in orange). In SST a rule that has other actions than ConfigKey (an HST rule, or a file opened under the
wrong Product) is only changed after a question, because every one of its actions becomes ConfigKey. Paste, cut and Delete
still work on these cells as text (`a; b; c` = one value per alarm) - except on the SST Action cell, which they leave alone.

## API

PC1 serves the editor at `/` and one endpoint:

| call | answer |
| --- | --- |
| `GET /api/health` | `{"status": "ok", "time": "<ISO timestamp>"}` - the liveness check `docker-compose.yml` uses |

There is no token on it and no other PC1 endpoint; the task traffic runs the other way around, to the WorkerHub (see
*WorkerHub path checks* above).

## Security

* **The web pages have no login.** Whoever can reach the site (`http://ppv-pcs1stop-ss.intel.com`) can upload
  pcs_die_files, look TPs up and make WorkerHub workers contact the shares the pcs_die_file names.  Restrict at the reverse
  proxy (IIS IP restrictions, authentication) if the whole network should not have it.
* `WORKERHUB_APP_TOKEN` is the app token PC1 shows the WorkerHub with; it lives in the environment only (`.env` for
  Docker).  Keep it out of source control, chat and logs - and rotate it in the WorkerHub and `.env` if it ever leaks.  It
  protects the WorkerHub calls, not the pages.
* A pcs_die_file can name any path, including `\\any-server\share\...` - a check makes a WorkerHub worker contact that
  server.  The script only rewrites `M:` (per product); keep the workers' access to the shares in mind.
* The TP Name box makes the app query its configured datasources (PyUber/UNIQE, with the Kerberos login of the user it runs
  as).  Queries are read-only and the TP name is a bind variable.  The 10 seconds are a convenience, not a rate limit.  The
  unit-level query is the heavy one, so mind who may reach the site.

## Layout

```
app.py                  start-up: config, services, NiceGUI pages, scheduler (log to data/pcs1stop.log)
config.py, config.json  every knob (paths are relative to config.json); workerhub.url / script / group / timeouts
Dockerfile, docker-compose.yml, docker-entrypoint.sh, krb5.conf, .env.example
                        the PC1 deployment (Kerberos ticket cache + the shared WorkerHub network)
deploy/iis/web.config   the IIS rewrite rule that publishes the app
pyproject.toml, uv.lock dependencies (uv), the dev group and the pytest settings; requirements.txt for the image
DpcConfig/V1.00/        AlarmIdMapping.xml for the pcs_die_file checker
pcs_die_file/           model.py (editable tables, undo, export), validation.py, duplicates.py (the duplicate-bins step),
                        missing_bins.py (the missing-bins step, reads the TP's CSVs with Polars), flow.py (what the Action /
                        Alarm Config Key pickers send -> the alarms of a rule), pcs_die_file_checker.py
services/               workerhub_paths.py (the WorkerHub client: submit, poll, parse the report; the page checks through it),
                        program_bins_pyuber.py (active TP lookups), program_bins.py (dormant Oracle implementation),
                        program_bins_common.py (SQL files, CSV output, cleanup), clock.py, container.py
scripts/check_paths.py  the WorkerHub script: checks a batch of paths (drive map by product) and prints the JSON report
scheduler/daily.py      runs a job once a day at a fixed time (the TP-bin CSV cleanup)
queries/                SQL for the TP lookups (program_bins.sql, unit_tp_bins.sql); who.sql for the dormant Oracle self-test
ui/                     pcs_die_file_page.py (the editor), common.py (static assets, toast messages)
static/                 pcs_grid.js (keyboard / clipboard layer + the pickers' cell editor), pcs.css
pcs_oracle_portable/    unchanged dormant Oracle module, client and TNS files
tests/                  uv run pytest   (Python 3.10+)
```

`pcs_die_file/pcs_die_file_checker.py` is imported unchanged - replace the file to update the checker (its own command-line
default `C:\DpcConfig\...` is not used by the app).

**Working on the UI.** A change to the pages (`ui/`, `static/`) needs no tests - do not write or run any for it, the page is
checked by eye in the browser.  The rest (services, `pcs_die_file/`) keeps its tests.
