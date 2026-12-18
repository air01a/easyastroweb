# Installing EasyAstroWeb from the release zip

This guide installs EasyAstroWeb on Windows or Linux from the zip file attached to a GitHub release (for example `easyastroweb-v0.1.0.zip`).

The web interface is already built and included in the zip: you do **not** need Node.js. You only need Python.

## What you need

- **Python 3.13 or newer** (tested with Python 3.13 on Windows and Python 3.14 on Linux).
- About **2 GB of free disk space**: the zip is 184 MB, and the Python dependencies take about 1.5 GB once installed.
- An internet connection during installation, to download the dependencies, and for the first plate solving, which downloads a star catalog.
- An **INDI** server (usually on Linux) or an **Alpaca** server (ASCOM devices, usually on Windows). The default configuration uses the INDI simulators: see [Trying the application with the INDI simulators](#trying-the-application-with-the-indi-simulators).

## Windows

### 1. Install Python

Download Python from <https://www.python.org/downloads/windows/> and run the installer. On the first screen, tick **"Add python.exe to PATH"**.

Check it in a PowerShell window:

```powershell
python --version
```

It should print `Python 3.13.x` or newer.

### 2. Unzip the release

Download `easyastroweb-vX.Y.Z.zip` from the [releases page](https://github.com/air01a/easyastroweb/releases) and extract it, for example into `C:\EasyAstroWeb`. You get a `back` folder.

### 3. Install the dependencies

Open PowerShell in the `back` folder and run:

```powershell
cd C:\EasyAstroWeb\back
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
```

This takes a few minutes.

### 4. Create the configuration folder (v0.1.0 only)

The v0.1.0 zip does not contain the `config` folder, and the application stops at startup without it. Create it once:

```powershell
mkdir config
Set-Content config\default.json '{}'
```

### 5. Start the application

```powershell
venv\Scripts\python.exe main.py
```

Wait for the line `Uvicorn running on http://127.0.0.1:8000`, then open <http://127.0.0.1:8000> in your browser.

To stop the application, press `Ctrl+C` in the PowerShell window.

> Do not use the `startup.bat` file included in the zip: it expects a different folder layout and does not work with these steps.

## Linux

### 1. Install Python

Most distributions already ship Python 3. Check the version:

```bash
python3 --version
```

You also need the `venv` module. On Debian, Ubuntu or Raspberry Pi OS:

```bash
sudo apt install python3-venv
```

### 2. Unzip the release

```bash
mkdir -p ~/easyastroweb
cd ~/easyastroweb
unzip ~/Downloads/easyastroweb-vX.Y.Z.zip
```

### 3. Install the dependencies

```bash
cd ~/easyastroweb/back
python3 -m venv venv
venv/bin/python -m pip install -r requirements.txt
```

This takes a few minutes.

### 4. Create the configuration folder (v0.1.0 only)

The v0.1.0 zip does not contain the `config` folder, and the application stops at startup without it. Create it once:

```bash
mkdir -p config
echo '{}' > config/default.json
```

### 5. Start the application

```bash
venv/bin/python main.py
```

Wait for the line `Uvicorn running on http://127.0.0.1:8000`, then open <http://127.0.0.1:8000> in your browser.

To stop the application, press `Ctrl+C`.

## First steps

On first start, the application creates a `config` folder with a basic configuration: the INDI driver connected to the INDI simulators on `localhost:7624`, the matching telescope, camera and filter wheel, an observatory in Paris, and the built-in plate solver (seiza). (The v0.1.0 zip predates this: with it, step 4 above creates an empty configuration instead.) Lines such as `Erreur de connexion camera: Connection refused` in the console mean that no INDI or Alpaca server answers yet.

1. In **Tools > Hardware driver**, keep INDI to use the simulators, or choose Alpaca for ASCOM devices. For INDI, start the INDI server first (with KStars/Ekos, for example). For Alpaca, the default server address is `127.0.0.1:11111`.
2. Replace the Paris observatory with your own location, and create your telescope, camera and filter wheel in the settings.

See the [README](../README.md) for a description of each feature.

## Trying the application with the INDI simulators

The INDI simulators provide a mount, a camera that draws a star field matching where the mount points, a focuser and a filter wheel. They let you try every feature, plate solving included, without any equipment.

INDI runs on Linux (and macOS). On Debian, Ubuntu or Raspberry Pi OS:

```bash
sudo apt install indi-bin
```

Start the simulators before the application, in a separate terminal:

```bash
indiserver indi_simulator_telescope indi_simulator_ccd indi_simulator_focus indi_simulator_wheel
```

Then start EasyAstroWeb: it connects to them with the default configuration.

On Windows, INDI is not available. Use Alpaca instead: the ASCOM Platform includes simulated devices (OmniSim), which you select in **Tools > Hardware driver**.

## Using the application from another device

By default, the application only accepts connections from the computer it runs on (`127.0.0.1`). To use it from a tablet or another computer on the same network:

1. In the application settings, set **server IP** to `0.0.0.0`, then restart the application.
2. On the other device, open `http://<address-of-the-computer>:8000`.

Only do this on a network you trust: the application has no login.

## Updating to a new release

Your settings and dark frames are stored in the `config` and `dark` folders inside `back`. To update:

1. Stop the application.
2. Copy the `config` and `dark` folders somewhere safe.
3. Extract the new zip into a new folder, then follow steps 3 and 5 again (step 4 is replaced by copying your `config` folder back).
4. Copy the `config` and `dark` folders back into the new `back` folder.

## Uninstalling

Delete the installation folder. Nothing is installed outside it, apart from Python itself.
