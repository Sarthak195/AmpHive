# AmpHive: New Workstation Development Setup Guide

This document provides a step-by-step guide for setting up a new development workstation (Windows/macOS/Linux) to continue coding, building, and deploying the **AmpHive** EV charging platform.

---

> [!WARNING]
> **DEVELOPMENT WORKSTATION ONLY**:
> The local machine is for writing code, compiling firmware, and editing configurations. **Never** run `docker compose up`, database migrations, or the app stack locally. The app runs on the production server, an Oracle Cloud VM (`amphive-micro`, `mqtt.amphive.app`), which you reach through the deploy script or SSH.

---

## 1. Files to Migrate Manually (not in Git)

Cloning the repository does not fetch these. Copy them from your old device:

| What | Where it goes | Needed for |
|------|---------------|------------|
| Server SSH key `oci_amphive` | `~/.ssh/oci_amphive` | every script that talks to the server |
| Deploy kit folder `amphive-deploy-2026-10-20` | your home folder | `deploy.ps1` (step 4) |
| Firmware signing key | `firmware/secure_boot_signing_key.pem` | building firmware only; see [ota_image_publishing.md](ota_image_publishing.md) |

No local `.env` is needed to deploy: the live `.env` stays on the server.

---

## 2. Clone the Repository

**Clone the repository** from GitHub to your workstation.

---

## 3. Install Development Tooling

### 3.1. SSH access to the server
1. Install **Git for Windows** (the deploy script uses its `bash.exe`) and the **OpenSSH Client** (a Windows optional feature, usually already there).
2. Make the key readable by you only, or OpenSSH refuses to use it:
   ```powershell
   # Windows (PowerShell)
   icacls "$HOME\.ssh\oci_amphive" /inheritance:r /grant:r "${env:USERNAME}:(R)"
   ```
   On Linux/macOS: `chmod 600 ~/.ssh/oci_amphive`.
3. From the repo root, check that you can log in:
   ```powershell
   ssh -i $HOME\.ssh\oci_amphive -o IdentitiesOnly=yes `
       -o UserKnownHostsFile=deploy/config/prod_known_hosts `
       -o StrictHostKeyChecking=yes ubuntu@mqtt.amphive.app "sudo docker ps"
   ```
   The server's host keys are pinned in `deploy/config/prod_known_hosts`. A "host key verification failed" error means another machine answered: do not work around it.

The server itself is started, stopped and rebuilt only in the [Oracle console](https://cloud.oracle.com/compute/instances) (region `ap-mumbai-1`).

### 3.2. Python Backend Environment
1. Ensure **Python 3.11** is installed.
2. Create and activate a virtual environment in the repo root (the deploy kit uses `.venv` there when it exists):
   ```powershell
   # Windows (PowerShell)
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1

   # Install dependencies
   pip install -r backend/requirements.txt
   ```

### 3.3. React Frontend Environment
1. Ensure **Node.js 24** is installed (the frontend deploy builds the bundle on this PC).
2. Install packages inside the `/frontend` folder:
   ```bash
   cd frontend
   npm ci
   ```

### 3.4. ESP32 Firmware Compiler (ESP-IDF)
The gateway firmware requires the Espressif IoT Development Framework (ESP-IDF) v5.x.
1. Install [ESP-IDF v5.x](https://docs.espressif.com/projects/esp-idf/en/latest/esp32/get-started/index.html) (recommended: v5.3, the version the released firmware was built with).
2. Set up the terminal toolchain:
   - On Windows: Use the **ESP-IDF 5.x PowerShell** or Command Prompt shortcut created by the installer.
   - On Linux/macOS: Run `source ~/esp/esp-idf/export.sh`.
3. To compile the gateway code:
   ```bash
   cd firmware

   # The target must match the board: esp32 (classic) or esp32c3
   idf.py set-target esp32c3

   # Build the firmware
   idf.py build

   # Flash over USB (replace COM3/usbmodem with your actual port) and launch serial monitor
   idf.py -p COM3 flash monitor
   ```
   Check [docs/FIRMWARE.md](../../docs/FIRMWARE.md) for the board in use before flashing a real unit.

---

## 4. Run Deployments from the New Device

Before running the deployment script in PowerShell on Windows, you must allow scripts to run:

1. Open PowerShell and run:
   ```powershell
   Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope Process
   ```
2. Preview, then deploy what is on `origin/main`:
   ```powershell
   .\deploy\scripts\deploy.ps1 -DryRun
   .\deploy\scripts\deploy.ps1
   ```
   `deploy.ps1` is a wrapper around the deploy kit from step 1, which ships only the changed files as a thin layer on the running image. It reads the commit production runs from the server, and finishes by checking `https://amphive.app/api/status`. A side (backend or frontend) with no change is skipped. See the script header for `-Backend`, `-Frontend`, `-Ref`, `-BaseRef` and `-KitDir`.

Never build images on the server: an on-server build once took the site down for 9.5 hours. A change to the backend's dependencies, its Dockerfile or its database migrations cannot ship through the kit.
