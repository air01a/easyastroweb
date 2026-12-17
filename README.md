# EasyAstro

EasyAstro is a full-featured web application for automating deep-sky astrophotography.  
It combines a **React** frontend and a **Python FastAPI** backend to orchestrate the entire process: from site and equipment management to automated capture and live stacking.

Initially, I developed a fits stacker in python, but it was too slow if used with short exposures, so I switched to Siril. But there are a lot of bugs with siril, and the python client (pysiril) is not stable. And, with siril, it was quite hard to find if the stacking was ok or not, as the client always returned False. So I made a new stacker, using multi process for improving the speed. It always tries to stack the last available image, it is slow but ok for live stacking. [Seiza](https://pypi.org/project/seiza/) can now be used instead, for both live stacking and plate solving.

This project works, but there is still a lot of things to do before releasing the v1... It works very well with the simulator, but I now have to try it in the real world :)

Three hardware drivers are available: a built-in simulator, **Alpaca** (ASCOM devices) and **INDI**. The driver is chosen from the interface, so the application also runs on Linux. The INDI driver has only been tested with the INDI simulators so far, not with real equipment.


Work in progress
![Project Status](https://img.shields.io/badge/status-WIP-yellow)

---

## ✨ Features

- **Site Management**
  - Create observation sites with custom constraints (e.g., azimuth sectors blocked by trees or mountains).
  - Define site-specific configurations.

- **Equipment Management**
  - Manage telescopes, optics, cameras, and filter wheels.
  - Select the active setup for each observation session.
  - Choose the hardware driver (simulator, Alpaca or INDI), list the devices of an INDI server, and test the connection before applying it.

- **Catalog and Visibility**
  - Browse 156 objects (Messier, NGC, IC, planets...), with descriptions in French and English and location maps.
  - Filter by name, object type and visibility.
  - Compute visibility for the coming night, taking site constraints into account.
  - Interactive sky map.

- **Observation Planning**
  - Select target objects, then set one or more series per target: number of exposures, exposure duration, gain, filter and refocus.
  - See the night on a timeline. Drag a block to move a target, or pull the edge of a series to change its number of images.
  - Choose the start time, or let the plan start at dusk.
  - See the minimum altitude of each target and whether the plan ends before dawn.
  - Save plans and load them again later.

- **Automated Execution**
  - Dark library management.
  - Autofocus (if supported by the hardware), with a live focus curve and the images taken during the run.
  - Plate solving for mount synchronization, with [ASTAP](https://www.hnsky.org/astap.htm) or Seiza (no external program needed).
  - Slewing to targets and automated imaging.
  - Polar alignment assistant (**experimental**, only tested with the INDI simulators): three plate-solved photos measure the error, then the page guides the altitude and azimuth screws live. Polaris does not need to be visible. Requires a GoTo equatorial mount.
  - Meridian flip for German equatorial mounts (**experimental**, only tested with the INDI simulator): tracking stops at the meridian, then the mount is slewed again, re-centered, and the same stack goes on. Enable it in the telescope settings. It does not replace the safety limits of your mount.
  - Real-time live stacking, with the Python stacker (Winsorized Sigma Clipping) or Seiza.
  - Night monitoring: stars and FWHM are measured on every frame, and only the good frames count. Repeated rejections trigger a recentering. When the target cannot be found (clouds), the plan pauses and retries every 5 minutes. The plan stops at sunrise, tracking is turned off at the end, and the mount can be parked (option in the telescope settings). Only tested with the INDI simulators so far.
  - Plan history with thumbnails.

- **Interface**
  - French and English, switched from the navigation bar.
  - Red night mode to protect your night vision.

---

## 📸 Screenshots

These screenshots were taken with the INDI simulators, except for the stacking result and the satellite trail examples.

<p align="center">
  <img src="./doc/home.png" alt="Home dashboard: equipment status, Sun, Moon, site and telescope" width="70%">
  <br>
  <em>🔹 Home dashboard: equipment status, Sun, Moon, site and telescope</em>
</p>

<p align="center">
  <img src="./doc/catalog.png" alt="Catalog of deep-sky objects, with visibility information" width="70%">
  <br>
  <em>🔹 Catalog of deep-sky objects, with visibility information</em>
</p>

<p align="center">
  <img src="./doc/object.png" alt="Object details, with its description and altitude during the night" width="70%">
  <br>
  <em>🔹 Object details, with its description and altitude during the night</em>
</p>

<p align="center">
  <img src="./doc/plan.png" alt="Observation planner with its editable timeline" width="70%">
  <br>
  <em>🔹 Observation planner with its editable timeline</em>
</p>

<p align="center">
  <img src="./doc/nightmode.png" alt="Red night mode" width="70%">
  <br>
  <em>🔹 Red night mode</em>
</p>

<p align="center">
  <img src="./doc/runningplan.png" alt="Running plan: last stacked image and last image taken (simulated star field)" width="70%">
  <br>
  <em>🔹 Running plan: last stacked image and last image taken (simulated star field)</em>
</p>

<p align="center">
  <img src="./doc/result.jpg" alt="Live stacking result" width="70%">
  <br>
  <em>🔹 Live stacking result</em>
</p>

<p align="center">
  <img src="./doc/satellitetrail.png" alt="Sigma clipping removes artefacts such as satellite trails" width="70%">
  <br>
  <em>🔹 Sigma clipping removes artefacts such as satellite trails</em>
</p>

<p align="center">
  <img src="./doc/autofocus.png" alt="Autofocus curve" width="60%">
  <br>
  <em>🔹 Autofocus curve</em>
</p>

<p align="center">
  <img src="./doc/darkmanager.png" alt="Dark library manager" width="70%">
  <br>
  <em>🔹 Dark library manager</em>
</p>

<p align="center">
  <img src="./doc/interactiveskymap.png" alt="Interactive sky map" width="70%">
  <br>
  <em>🔹 Interactive sky map</em>
</p>

<p align="center">
  <img src="./doc/config.png" alt="Tools and settings" width="70%">
  <br>
  <em>🔹 Tools and settings</em>
</p>

<p align="center">
  <img src="./doc/driver.png" alt="Hardware driver: simulator, Alpaca or INDI" width="70%">
  <br>
  <em>🔹 Hardware driver: simulator, Alpaca or INDI</em>
</p>

<p align="center">
  <img src="./doc/observatory.png" alt="Site settings, with blocked azimuth sectors" width="70%">
  <br>
  <em>🔹 Site settings, with blocked azimuth sectors</em>
</p>

## 🚀 Technology Stack

- **Frontend:** React
- **Backend:** Python FastAPI
- **Communication:**
  - WebSocket for live updates and streaming.
  - REST API for configuration and scheduling.

---

## 🛠️ Installation

> **Note:** The installation might be a bit tricky if you are not familiar with React and Python. Once this application reaches a good level of reliability, I will create an EXE file to install it.

1. **Clone the repository**
    ```bash
    git clone https://github.com/air01a/easyastroweb
    cd easyastroweb
    ```

2. **Install the frontend dependencies** (first time only)
    ```bash
    cd front
    npm install
    cd ..
    ```

3. **Build the frontend and copy it to the backend**
    ```bash
    mkdir -p back/frontend
    bash build.sh
    ```
    On Windows, run `npm run build` in `front/`, then copy the content of `front/dist` to `back/frontend/`.

4. **Install the backend dependencies**
    ```bash
    cd back
    python -m venv venv
    source venv/bin/activate    # Windows: venv\Scripts\activate
    pip install -r requirements.txt
    cd ..
    ```

5. **Run the backend**
    ```bash
    python back/main.py
    ```

6. **Open the application**

   Go to http://localhost:8000

### First steps

1. In **Tools > Hardware driver**, choose the simulator, Alpaca or INDI. For INDI, start the INDI server first (with KStars/Ekos, for example).
2. In **Tools > Observing sites** and **Tools > Telescopes**, create and select your site, telescope, camera and filter wheel.
3. In **Tools > General settings**, choose the plate solver and the live stacker. Seiza downloads its star catalog (about 22 MB) the first time it is used.

> **Plate solving fails every time?** Check that the focal length, sensor size and pixel size of the selected equipment match the real ones, including with a simulator: they are used to compute the image scale.
