# Beta-AMP novelty filter

A small web app that takes your list of **candidate** beta-AMP peptides, compares
it against a list of **known** beta-AMPs, and tells you which candidates are
genuinely novel and which are too similar to something already published.

It runs entirely on your own computer. Nothing is uploaded to the internet.

You do **not** need to know how to program to use it. This guide walks through
every step, including the parts a developer would normally take for granted.

---

## What the app actually does

1. You give it two spreadsheets: known beta-AMPs and your candidates.
2. It runs a standard bioinformatics tool called **CD-HIT** (specifically
   `cd-hit-2d`) to throw out candidates that are too similar to a known peptide.
3. Optionally, it also does a slower but more careful pairwise comparison
   ("cross-check") that catches near-duplicates CD-HIT can miss on very short
   peptides.
4. It shows you a table of **KEEP** / **REMOVE** decisions, with the closest
   known match and the % identity for each candidate.
5. You can download the results as an Excel file, including a sheet recording
   exactly which settings were used for that run.

---

## Before you start: install two things

You need two pieces of software installed before the app will run. Both are
free.

### 1. Python (version 3.10 or newer)

Check if you already have it. Open a terminal and type:

```
python3 --version
```

If it prints something like `Python 3.10.12` or higher, you are done.

If not:

- **Windows** — see the Windows note at the bottom of this file.
- **macOS** — install from <https://www.python.org/downloads/> (click the big
  yellow download button and run the installer).
- **Ubuntu / Debian Linux** — run `sudo apt install python3 python3-venv`

### 2. CD-HIT (the `cd-hit-2d` program)

The app refuses to start without this, because it is what does the actual
filtering. Check whether you have it:

```
cd-hit-2d -h
```

If you see a wall of help text, you have it. If you see "command not found":

- **Ubuntu / Debian Linux** — `sudo apt install cd-hit`
- **macOS** — see the macOS note below; it is not a one-liner.
- **Windows** — use WSL, see the Windows note at the bottom.

Note that the app needs `cd-hit-2d` specifically, not just `cd-hit`. Every
install route below provides both.

#### Installing CD-HIT on macOS

CD-HIT is not in Homebrew's main catalogue, so a plain `brew install cd-hit`
fails with "No available formula". Use the bioinformatics tap instead:

```
brew install brewsci/bio/cd-hit
```

(If `brew` itself is missing, install Homebrew from <https://brew.sh> first.)

If that fails, the most reliable alternative needs no compiler at all — install
via **conda**, if you have Anaconda or Miniconda:

```
conda install -c bioconda cd-hit
```

As a last resort, build it yourself. The `openmp=no` flag matters: Apple's
compiler does not include OpenMP, and leaving it on is the usual reason a
hand-built CD-HIT fails on a Mac.

```
git clone https://github.com/weizhongli/cdhit.git
cd cdhit
make openmp=no
sudo make PREFIX=/usr/local/bin install
```

Then go back to the project folder and carry on. Check it worked with
`cd-hit-2d -h`.

---

## How to open a terminal

Everything below is typed into a *terminal* (also called a command line). This
is a text window where you type commands and press Enter.

- **Windows** — press Start, type `Ubuntu` (after setting up WSL, see below).
- **macOS** — press Cmd+Space, type `Terminal`, press Enter.
- **Linux** — press Ctrl+Alt+T.

Type each command exactly as written and press Enter after each one. Some
commands take a minute to finish — wait until the prompt comes back before
typing the next one.

### `python3` or `python`?

Different systems name the command differently, and the instructions below use
`python3`. If you get "command not found: python3", use `python` instead —
everywhere, consistently. Check which one your machine has:

```
python3 --version
python --version
```

Use whichever prints **3.10 or higher**. If one prints `Python 2.7`, that is the
wrong one — do not use it.

---

## Step 1 — Download the project

```
git clone https://github.com/hemantachhami19/peptide-cd-hit-cross-checker.git
cd peptide-cd-hit-cross-checker
```

If `git` is not installed, either install it (`sudo apt install git` on Linux,
`brew install git` on macOS) or go to the project page on GitHub, click the
green **Code** button, choose **Download ZIP**, unzip it, and then `cd` into the
unzipped folder instead.

The `cd` command means "go into this folder". Every command after this point
assumes you are inside the project folder.

---

## Step 2 — Create a private space for the project's dependencies

This creates an isolated folder (a "virtual environment") so the app's
requirements don't interfere with anything else on your computer. It is built
fresh on **your** machine, for **your** operating system — which is why it is
not included in the download.

```
python3 -m venv .venv
```

Now **activate** it. This is the one command that genuinely differs by system:

| Your system | Command |
| --- | --- |
| macOS | `source .venv/bin/activate` |
| Linux | `source .venv/bin/activate` |
| Windows (WSL / Ubuntu window) | `source .venv/bin/activate` |
| Windows (PowerShell) | `.venv\Scripts\Activate.ps1` |
| Windows (old Command Prompt) | `.venv\Scripts\activate.bat` |

You will know it worked because your prompt now starts with `(.venv)`.

> **This is the step people skip.** You must run the activate command **every
> time you open a new terminal**. Creating the environment
> (`python3 -m venv .venv`) is only done once, but activating is every time.

If PowerShell refuses with "running scripts is disabled on this system", run
this once and then try activating again:

```
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

---

## Step 3 — Install the app

With `(.venv)` showing in your prompt:

```
pip install -e .
```

This downloads Flask, pandas, openpyxl and Biopython — the correct builds for
your operating system. It takes a minute or two and prints a lot of text. As
long as the last line says something like `Successfully installed ...`, it
worked.

If `pip` is not found, use `python3 -m pip install -e .` instead — this works
everywhere and always targets the environment you have activated.

---

## Step 4 — Run it

```
python app.py
```

You should see something close to this — the path will differ depending on how
you installed CD-HIT, which is fine:

```
cd-hit-2d found at: /usr/bin/cd-hit-2d
Beta-AMP filter UI running at:  http://127.0.0.1:5000
```

Open a web browser and go to **<http://127.0.0.1:5000>**

Leave the terminal window open while you use the app — closing it stops the
app. To stop it deliberately, click on the terminal and press **Ctrl+C**.

---

## Step 5 — Using the app

### 1 · Input files

Upload two files:

- **Known beta-AMPs** — the reference list you are comparing against.
- **Candidate beta-AMPs** — your peptides.

Accepted formats: `.xlsx`, `.xls`, `.csv`, `.fasta`, `.fa`

For spreadsheets, the app tries to guess which column holds the **ID** and which
holds the **sequence**, based on the column headings. If it guesses wrong, or
cannot guess, pick the right columns from the dropdowns.

#### IDs versus names

Matching is always done on the **ID**, because that is what CD-HIT works with.
But IDs are often codes like `DP-457`, which are hard to read in the results.

So there is a third, optional **Name column** picker. Whatever you choose there
is shown next to the ID in the results table and carried into the exported
spreadsheet — it never affects the matching itself, only what you see. If your
spreadsheet has a column called something like `NAME` or `Description`, the app
selects it automatically; set it to "— none —" if you would rather not see it.

For **FASTA files** this happens on its own. A conventional header is split at
the first space:

```
>KN01 Magainin-2 Xenopus laevis
     ^^^^  ^^^^^^^^^^^^^^^^^^^^^^^^^
      ID            name
```

`KN01` becomes the ID and `Magainin-2 Xenopus laevis` becomes the name. This
matches what CD-HIT does internally — it also cuts headers at the first space —
so the two always agree.

> If you used an earlier version and your descriptive FASTA files were rejected
> with "IDs contain whitespace", that is fixed. The whole header used to be
> treated as one ID.

Example files are included in this repository if you want to try it first:
`known_beta_AMPs.xlsx` and `candidate_beta_AMPs.xlsx`.

The app checks your files and warns you about problems before running:

| Warning | What it means |
| --- | --- |
| Duplicate IDs | Two rows share an ID. This must be fixed — results would be attached to the wrong rows. |
| IDs containing spaces | CD-HIT cuts names off at the first space, so these will not match back. Must be fixed. |
| Blank rows skipped | Rows with an empty ID or empty sequence are ignored. Usually harmless. |
| Non-standard residues | The sequence has letters outside the 20 standard amino acids. Check them. |

Red (error) warnings block the run. Yellow (warning) ones do not.

### 2 · Method and cutoffs

- **Identity cutoff %** (default **80**) — a candidate is removed if it is at
  least this similar to a known peptide.
- **Coverage cutoff %** (default **90**) — the match must span at least this
  much of the shorter of the two sequences. This stops a tiny shared fragment
  from counting as a match.
- **Cross-check** — an extra, slower pairwise comparison of every candidate
  against every known peptide. Recommended for short peptides, where CD-HIT's
  fast method can miss things. It also fills in the coverage % column.

Raising the identity cutoff keeps more candidates; lowering it removes more.

Then click **Run filter**.

### 3 · Results

You get a table with one row per candidate:

| Column | Meaning |
| --- | --- |
| `candidate_id` | Your candidate's ID |
| `candidate_name` | Its readable name, if your file had one |
| `sequence` | The peptide sequence |
| `decision` | `KEEP` (novel) or `REMOVE` (too similar to a known) |
| `closest_known` | The ID of the known peptide it most resembles |
| `closest_known_name` | That known peptide's readable name, if available |
| `identity_pct` | How similar, as a percentage |
| `coverage_pct` | How much of the shorter sequence the match spans (cross-check only) |
| `source` | Which method made the call — `cdhit` or `crosscheck` |

The two name columns only appear when there are names to show, so a run from
plain ID-only files looks exactly as it always did.

Use the **All / Keep / Remove** tabs and the search box to narrow the table. The
search box matches names as well as IDs and sequences.

**Download .xlsx** exports *exactly the rows currently shown* — so if you are on
the Keep tab with a search term typed, you get only those rows. The exported
file also contains a `run_params` sheet recording the cutoffs, the exact CD-HIT
command, the counts, and a timestamp — keep it, it is your record of how the
run was done.

---

## Coming back to it later

Once installed, you only need three commands each time. On macOS, Linux or WSL:

```
cd peptide-cd-hit-cross-checker
source .venv/bin/activate
python app.py
```

On Windows PowerShell, the middle line is `.venv\Scripts\Activate.ps1` instead.

Then open <http://127.0.0.1:5000>.

You do **not** repeat Steps 1–3. If you ever move the project folder to a
different location or a different computer, delete the `.venv` folder and redo
Steps 2 and 3 — a virtual environment is tied to the exact path and machine it
was built on and cannot be moved.

---

## Moving to another computer

Do not copy the project folder across machines with a USB stick or Dropbox. The
`.venv` folder contains compiled programs built for one specific operating
system and processor, plus the full path it was created at, so a copied one will
not work on a Mac if it was built on Linux (or vice versa).

Instead, on the new computer: install the prerequisites, `git clone` the project
fresh, and run Steps 2 and 3. That takes two minutes and always works.

If you are using a clone made before this was sorted out and it contains a
`.venv` folder that came down with the download, delete it and rebuild:

```
rm -rf .venv
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

(On Windows PowerShell, the first line is `Remove-Item -Recurse -Force .venv`.)

---

## Troubleshooting

**"ERROR: 'cd-hit-2d' was not found on PATH"**
CD-HIT is not installed, or not visible to the terminal. See "Before you start"
above. The app deliberately refuses to start rather than fail halfway through a
run.

**"command not found: python3"**
Python is not installed, or the installer did not add it to your PATH. Try
`python` instead — see "`python3` or `python`?" above.

**"command not found: pip"**
You forgot to activate the environment. Run the activate command from Step 2 —
your prompt should show `(.venv)`. If it still fails after activating, use
`python3 -m pip` in place of `pip`.

**"ModuleNotFoundError: No module named 'pandas'" (or flask, openpyxl, Bio)**
Almost always one of two things:

1. **The environment is not activated.** Check for `(.venv)` at the start of
   your prompt. If it is missing, run the activate command from Step 2.
2. **You have a stale `.venv` folder** that was copied or downloaded from
   another computer rather than built on this one. Delete it and rebuild — see
   "Moving to another computer" above.

To confirm which Python is actually being used, run:

```
python -c "import sys; print(sys.executable)"
```

The path it prints should be inside your project's `.venv` folder. If it says
`/usr/bin/python3` or similar, the environment is not active.

**PowerShell: "running scripts is disabled on this system"**
Windows blocks the activate script by default. Run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then activate again.

**The browser says the site can't be reached**
The app is not running. Check the terminal window: it should still be showing
"Beta-AMP filter UI running at...". If the terminal shows an error or is back at
a normal prompt, the app stopped — run `python app.py` again.

**Port 5000 is already in use**
Something else is using that address. Stop it, or edit the last line of
`app.py` and change `port=5000` to `port=5001`, then use
<http://127.0.0.1:5001>.

**"Could not read <filename>"**
The file is not one of the supported formats, or it is corrupted. If it is an
Excel file, make sure it is closed in Excel/LibreOffice before uploading.

**Uploaded file "contains no data rows"**
The first sheet of the spreadsheet is empty, or the data is on a different
sheet. The app only reads the first sheet.

**Identity shows as "unresolved"**
CD-HIT removed the candidate but did not report which known peptide it matched.
The app tells you this instead of guessing a number. Turning on **cross-check**
usually gives you the answer.

---

## Windows note

The `cd-hit-2d` program does not have a straightforward Windows build. The
easiest route on Windows is **WSL** (Windows Subsystem for Linux), which gives
you a Linux terminal inside Windows:

1. Open PowerShell **as Administrator** and run:
   ```
   wsl --install
   ```
2. Restart your computer when prompted.
3. Open the **Ubuntu** app from the Start menu and set a username/password.
4. Inside that Ubuntu window, run:
   ```
   sudo apt update
   sudo apt install python3 python3-venv git cd-hit
   ```
5. Then follow Steps 1–5 above in that same Ubuntu window.

The browser part still works normally — open <http://127.0.0.1:5000> in your
usual Windows browser.

---

## Command-line version (optional)

There is also a script that runs the same pipeline without the web UI, using the
hard-coded filenames `known_beta_AMPs.xlsx` and `candidate_beta_AMPs.xlsx` in
the project folder:

```
python filter_candidates.py
```

It writes `candidates_kept.xlsx` and `candidates_removed.xlsx`. The cutoffs are
set near the top of `filter_candidates.py`. Most people should use the web app
instead.
