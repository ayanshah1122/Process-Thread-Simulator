// Electron shell: starts the Python backend, waits until it is healthy, then shows the UI.
const { app, BrowserWindow, dialog, shell } = require('electron')
const { spawn, execFile } = require('child_process')
const http = require('http')
const fs = require('fs')
const path = require('path')

const PORT = process.env.PTSIM_PORT || '8765'
const URL = `http://127.0.0.1:${PORT}/`
// Installed app: backend and UI are in resources. From source: the project folder.
const ROOT = app.isPackaged ? process.resourcesPath : path.resolve(__dirname, '..')
const ICON = path.join(__dirname, 'build', 'icon.ico')
const BACKEND = path.join(ROOT, 'backend')
const isWin = process.platform === 'win32'
// Program Files is read-only, so the installed app keeps Python packages in the user's data folder.
const VENV = app.isPackaged ? path.join(app.getPath('userData'), 'venv') : path.join(BACKEND, '.venv')
const venvPython = path.join(VENV, isWin ? 'Scripts/python.exe' : 'bin/python')

let backend = null
let win = null
let quitting = false

function healthy() {
  return new Promise((resolve) => {
    const req = http.get(URL + 'api/health', (res) => { res.resume(); resolve(res.statusCode === 200) })
    req.on('error', () => resolve(false))
    req.setTimeout(1500, () => { req.destroy(); resolve(false) })
  })
}

async function waitForBackend(timeoutMs) {
  const end = Date.now() + timeoutMs
  while (Date.now() < end) {
    if (await healthy()) return true
    if (backend && backend.exitCode !== null) return false
    await new Promise((r) => setTimeout(r, 400))
  }
  return false
}

// Runs a command and waits; rejects with its error text.
const run = (cmd, args) => new Promise((resolve, reject) =>
  execFile(cmd, args, { windowsHide: true, maxBuffer: 1e7 }, (e, out, err) => e ? reject(new Error(err || e.message)) : resolve()))

// First launch of the installed app: check Python, then install the backend packages.
async function preparePython() {
  const ready = path.join(VENV, 'ready.txt')
  const needed = fs.readFileSync(path.join(BACKEND, 'requirements.txt'), 'utf8')
  if (fs.existsSync(ready) && fs.readFileSync(ready, 'utf8') === needed) return
  await run('python', ['-c', 'import sys; sys.exit(sys.version_info < (3, 10))'])
  await dialog.showMessageBox({ message: 'First-time setup: Python packages will be installed. Keep the internet connected; the window opens when setup finishes.' })
  await run('python', ['-m', 'venv', VENV])
  await run(venvPython, ['-m', 'pip', 'install', '-r', path.join(BACKEND, 'requirements.txt')])
  fs.writeFileSync(ready, needed)
}

function startBackend() {
  const python = fs.existsSync(venvPython) ? venvPython : (isWin ? 'python' : 'python3')
  backend = spawn(python, ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', PORT, '--log-level', 'warning'],
    { cwd: BACKEND, env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' }, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
  let log = ''
  const keep = (d) => { log = (log + d.toString()).slice(-4000) }
  backend.stdout.on('data', keep)
  backend.stderr.on('data', keep)
  backend.on('error', (e) => { log += '\n' + e.message })
  backend.getLog = () => log
}

function stopBackend() {
  if (!backend || backend.exitCode !== null) return
  const pid = backend.pid
  if (isWin) execFile('taskkill', ['/pid', String(pid), '/T', '/F'], () => {})
  else backend.kill('SIGTERM')
}

async function createWindow() {
  win = new BrowserWindow({
    icon: ICON, width: 1680, height: 980, minWidth: 1180, minHeight: 700, backgroundColor: '#090d14',
    title: 'Process and Thread Management Simulator', autoHideMenuBar: true,
    webPreferences: { contextIsolation: true, nodeIntegration: false },
  })
  win.setMenuBarVisibility(false)
  win.webContents.setWindowOpenHandler(({ url }) => { shell.openExternal(url); return { action: 'deny' } })
  await win.loadURL(URL)
}

app.whenReady().then(async () => {
  if (!(await healthy())) {
    if (app.isPackaged) {
      try { await preparePython() } catch (e) {
        dialog.showErrorBox('Setup needed', 'Install Python 3.10+ (tick "Add python.exe to PATH"), connect to the internet and open the app again.\n\n' + e.message)
        return app.quit()
      }
    }
    startBackend()
    const ok = await waitForBackend(60000)
    if (!ok) {
      dialog.showErrorBox('Backend did not start',
        'The Python backend could not be started. Check that Python 3.10+ and the packages are installed.\n\n' + (backend && backend.getLog ? backend.getLog() : ''))
      app.quit()
      return
    }
  }
  await createWindow()
})

app.on('before-quit', () => { quitting = true; stopBackend() })
app.on('window-all-closed', () => { stopBackend(); app.quit() })
process.on('exit', () => { if (!quitting) stopBackend() })
