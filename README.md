# Process and Thread Management Simulator (v2.5)

Operating Systems course project demonstrating real process management, thread management, and combined process-and-thread execution on **Ubuntu (WSL)** and **Windows**.

## Technology Stack

- **Desktop Window**: Electron.js
- **Frontend**: React.js, CSS, React Flow (process tree), Xterm.js (dual terminals)
- **Backend**: Python, FastAPI, WebSockets, `psutil`, `pywinpty` (ConPTY)
- **OS Operations**:
  - **Linux (Ubuntu WSL)**: `os.fork()` for processes, `threading.Thread` for threads, `psutil` or `/proc` for monitoring
  - **Windows**: `multiprocessing` (`spawn`) for processes, `threading.Thread` for threads, `psutil` for monitoring
- **Scenarios**: JSON configuration files in `backend/scenarios/`

## Management Modes and Predefined Scenarios

1. **Process Management**
   - *University Management System* (Student, Examination, and Fee Management Processes)
   - *Library Management System* (Book, Member, and Issue and Return Management Processes)
2. **Thread Management**
   - *Online Examination System* (Examination Process with Question Loading, Answer Processing, Timer, and Result Calculation Threads)
3. **Combined Process and Thread Management**
   - *Multimedia Processing System* (Video Upload, Video Processing, and Video Storage Processes with worker threads)
   - *E-Commerce Order Processing System* (Product, Order, and Payment Management Processes with worker threads)

## Features

- Interactive React Flow process tree showing parent–child relationships and threads nested inside their owning processes.
- Live process and thread monitor (PID, PPID, OS state, thread count, real TIDs).
- Dynamic creation of parent/child processes, dynamic thread creation, and process termination.
- **Dual Terminal System**: Ubuntu (WSL Bash) and Windows PowerShell displayed side-by-side simultaneously.

## Install and Run (Windows 10/11)

Requirements (install once):
1. **Python 3.10+** from python.org (tick "Add python.exe to PATH").
2. **WSL with Ubuntu** (e.g., `Ubuntu` or `Ubuntu-24.04`): in PowerShell (Administrator) run `wsl --install -d Ubuntu`, restart, open Ubuntu once and create a user. Ubuntu already includes `python3`.
3. **Node.js LTS** from nodejs.org (for Electron and building the frontend).

Then:
1. Keep the project on a normal drive, e.g. `C:\Projects\process-thread-simulator`.
2. Double-click **`setup.bat`** (once) to create the Python virtual environment and install dependencies.
3. Double-click **`run.bat`** to launch the Electron desktop application.
4. Optional: **`selftest.bat`** tests all 5 scenarios against both Linux (WSL) and Windows.

## Windows installer

In `electron`: `npm install`, then `npm run dist`. The installer is written to `electron/dist`.
The target PC needs Python 3.10+ and Ubuntu WSL (not bundled). The first launch needs internet to install Python packages.

## Troubleshooting

- **Ubuntu button disabled**: Check WSL with `wsl -l -q` and `wsl -d Ubuntu-24.04 -e python3 --version` (or set `PTSIM_WSL_DISTRO=<DistroName>`).
- **Port 8765 busy**: Close any other running simulator instance, or set `PTSIM_PORT`.
- **Stuck worker processes**: Run `wsl pkill -f agent.py` or end them in Task Manager.
