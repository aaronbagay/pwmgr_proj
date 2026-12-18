# pwmgr

A local, encrypted password manager that runs in the terminal. Everything stays on
your own computer in one encrypted file. Nothing is sent anywhere unless you set up
Git sync yourself.

- [Install on Linux](#install-on-linux)
- [Install on Windows](#install-on-windows)
- [Using pwmgr](#using-pwmgr)
- [Backups and updates](#backups-and-updates)
- [Git sync (optional)](#git-sync-optional)
- [Troubleshooting](#troubleshooting)

You need **Python 3.10 or newer**. Each person creates their own vault with their
own master password. Never share your vault file together with your master password.

---

## Install on Linux

**1. Check Python and install the extras**

```bash
python3 --version          # must be 3.10 or newer
```

Debian / Ubuntu / Mint:

```bash
sudo apt install python3-venv python3-pip xclip
```

Fedora: `sudo dnf install python3-pip xclip`
Arch: `sudo pacman -S python-pip xclip`

`xclip` lets pwmgr copy passwords to the clipboard. On Wayland, install
`wl-clipboard` instead (or as well).

**2. Unzip and install**

```bash
unzip pwmgr_proj.zip
cd pwmgr_proj
python3 -m venv .venv
source .venv/bin/activate
pip install .
```

**3. Run it**

```bash
pwmgr
```

The first run creates your vault at `~/.pwmgr/vault.pwm`.

Next time, open a terminal and run:

```bash
cd pwmgr_proj
source .venv/bin/activate
pwmgr
```

Or skip activating and run `~/path/to/pwmgr_proj/.venv/bin/pwmgr` directly.

---

## Install on Windows

**1. Install Python**

Download Python 3.12 (or newer) from <https://www.python.org/downloads/>. In the
installer, tick **"Add python.exe to PATH"** before clicking Install.

Or, in PowerShell: `winget install Python.Python.3.12`

Use **Windows Terminal** (built into Windows 11, free in the Microsoft Store for
Windows 10). The old console window draws the interface badly.

**2. Unzip and install**

Right-click `pwmgr_proj.zip` and choose **Extract All**. Open Windows Terminal
(PowerShell) in the extracted `pwmgr_proj` folder, then run:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install .
```

If PowerShell says *"running scripts is disabled on this system"*, run this once
and try again:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

(In Command Prompt instead of PowerShell, activate with `.venv\Scripts\activate.bat`.)

**3. Run it**

```powershell
pwmgr
```

The first run creates your vault at `C:\Users\<you>\.pwmgr\vault.pwm`.

Next time, open Windows Terminal and run:

```powershell
cd path\to\pwmgr_proj
.venv\Scripts\Activate.ps1
pwmgr
```

Or skip activating and run `path\to\pwmgr_proj\.venv\Scripts\pwmgr.exe` directly.

---

## Using pwmgr

On first run, choose a master password of at least 12 characters. **It cannot be
recovered if you forget it**, and neither can anything in the vault.

| Key | Action | Key | Action |
|-----|--------|-----|--------|
| `a` | add entry | `c` | copy password (cleared after 30 s) |
| `e` | edit selected | `u` | copy username |
| `d` | delete (asks first) | `v` | reveal / hide password |
| `/` | search (`Esc` to leave) | `s` | Git sync |
| `l` | lock | `q` | quit |

To create a password, press `a`, set the length and the special characters a site
allows, then press **Generate**. Every generated password contains at least one
uppercase letter, lowercase letter, digit and special character.

Each entry is identified by its site and username together, so you can store
several accounts for the same site.

To use a vault somewhere other than the default location:

```
pwmgr path/to/my-vault.pwm
```

---

## Backups and updates

**Backup:** copy your vault file (`~/.pwmgr/vault.pwm`, or
`C:\Users\<you>\.pwmgr\vault.pwm` on Windows) to a USB drive or cloud storage. It is
encrypted, so the copy is safe to store without the master password. Test a backup
now and then with `pwmgr path/to/backup.pwm`.

**Update:** the vault lives outside the program folder, so you can delete the old
`pwmgr_proj` folder, unzip the new version and repeat the install step. Your
entries are not affected.

---

## Git sync (optional)

Sync keeps one vault in step across several computers through a **private** Git
repository. Skip this section if you use pwmgr on one computer.

You need Git installed (Linux: `sudo apt install git`; Windows: Git for Windows from
<https://git-scm.com/download/win>) and a private repository on GitHub or similar.

**Set up the first computer** (Linux shown; on Windows use the same commands in
PowerShell with `$HOME\.pwmgr`):

```bash
cd ~/.pwmgr
git init -b main
git config user.name "Your Name"
git config user.email "you@example.com"
git remote add origin git@github.com:YOU/my-vault.git
git add vault.pwm
git commit -m "Initial vault"
git push -u origin main
```

**On each other computer**, clone instead of creating a new vault:

```bash
git clone git@github.com:YOU/my-vault.git ~/.pwmgr
```

Then press `s` in pwmgr to sync. Run one `git push` or `git pull` by hand first, so
your login (SSH key, or Git Credential Manager on Windows) is saved: pwmgr will not
stop to ask for a password.

The vault is a single encrypted file and cannot be merged. If you changed it on two
computers without syncing in between, pwmgr reports a conflict and overwrites
nothing. Decide which copy to keep, then on the other computer run
`git fetch` and `git reset --hard origin/main` in the vault folder.

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `pwmgr: command not found` / `'pwmgr' is not recognized` | Activate the virtual environment first (step 3), or run the full path to `pwmgr` inside `.venv`. |
| `No module named venv` (Linux) | `sudo apt install python3-venv` |
| `python` / `py` not found (Windows) | Reinstall Python with "Add python.exe to PATH" ticked, then open a new terminal. |
| Copy does nothing (Linux) | Install `xclip` (X11) or `wl-clipboard` (Wayland). |
| Interface looks garbled (Windows) | Use Windows Terminal, not the old console. |
| "Wrong master password, or the file was modified" | Check Caps Lock and keyboard layout. If it persists, restore your backup. |
| Sync failed: authentication | Run `git pull` in the vault folder by hand once to save your login. |

---

## For developers

```bash
pip install -e ".[dev]"
python -m pytest           # 232 tests
```

| Module | Role |
|--------|------|
| `generator.py` | Random passwords from `secrets`; four fixed rules + your specials |
| `crypto.py` | Argon2id key derivation + AES-256-GCM; header is authenticated |
| `vault.py` | Entries keyed by unique (site, username); atomic saves, mode 0600 on Linux |
| `clipboard.py` | Copy and timed clear, without clobbering newer clipboard content |
| `sync.py` | Git commit, fast-forward pull, push; only the vault file is committed |
| `tui.py` | Textual interface |

The whole vault, including site names, is one encrypted blob, so the file reveals
nothing but its size.

## Limits

- A forgotten master password cannot be recovered.
- While unlocked, decrypted data is in the program's memory, and Python cannot
  reliably wipe it. Lock (`l`) or quit when you step away.
- There is no automatic lock after inactivity yet.
- On Windows, the vault file is protected by your user account's folder
  permissions rather than Linux-style `0600` permissions.