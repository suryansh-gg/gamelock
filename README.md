# Game Lock

Game Lock is a Windows app that gives one game priority on your PC and shows what limits its frame rate.

You pick a game and press Lock. The game gets a higher CPU priority, the background apps you ticked get a lower one, and Windows switches to a faster power plan if it has one. When you unlock or close the game, everything goes back to how it was. While you play, Game Lock measures frame times, load, temperatures, power and ping, and it records the session so you can look up what caused a stutter afterwards.

It is free, has no account and no ads, and sends no data anywhere.

![Overview page: a live drawing of the PC with load, temperature and traffic, next to the frame rate of the game](docs/overview.png)

*The screenshots use made-up data from the built-in preview.*

## Download

1. Get `GameLock-1.0.0-win64.zip` from the [latest release](https://github.com/suryansh-gg/gamelock/releases/latest).
2. Unpack it to a normal folder, for example `C:\Tools\GameLock`. Avoid `Program Files`, because Game Lock keeps its settings in its own folder.
3. Start `GameLock.exe` and accept the administrator prompt.

You don't need Python or an installer.

To quit, use **Unlock & quit** on the Settings page. If you only close the window, Game Lock stops by itself about three minutes later, unless a lock, the overlay or a recording is still running. To remove it, quit and delete the folder.

### Windows will warn you

The program is not signed, because a signing certificate costs money every year. SmartScreen will probably say "Windows protected your PC". If you trust this page, click **More info**, then **Run anyway**. The release page lists the SHA-256 of the ZIP so you can check your download, and you can also [run it from source](#run-from-source).

### Why it asks for administrator rights

Windows needs them for frame timing, drive health, CPU temperature on Lenovo laptops, cleaning RAM and changing the priority of some apps. If you decline, the app still opens without those parts. The window itself runs with your normal rights.

## Will it raise my FPS?

Often not by much. If the graphics card is the limit, a lock changes almost nothing. It can help when background apps compete with the game for the CPU, and then mostly with stutter and the 1% lows. There is an A/B benchmark in the app that runs your scene with the lock off and on in alternating order, so you can measure it on your own PC.

## What the lock changes

| Part | While locked |
|---|---|
| Game | CPU priority High (never Realtime), and no slowdown when you Alt+Tab |
| Apps you tick | Lower CPU and memory priority, power-saving mode, moved to the efficiency cores if your CPU has them |
| Power plan | High or Ultimate performance, if your PC has one of them |
| New apps (optional) | App lock closes newly opened apps that are not on your allow list |

Game Lock writes down the original values before it changes anything. If it crashes, a small second process puts them back, and the next start checks again.

It does not inject into the game, read the game's memory, install a driver or overclock. Windows processes, security software, anti-cheat, audio and input apps are on a protected list and are left alone.

No program can promise what an anti-cheat will accept. Game Lock works through Windows system functions and Intel's PresentMon, but the rules of your game decide.

## What it shows

- Frame rate, 1% and 0.1% lows, frame times and input latency
- Whether the CPU, the GPU or a frame cap is the limit, with the reason
- Load and clock of every CPU thread, GPU load, clocks, video memory and power
- RAM use, drive traffic and drive health
- Ping to the internet and to your router, with a likely cause for each lag spike
- A checklist before you play: refresh rate, power plan, background load and more
- A small overlay for borderless games

Every value is marked as measured, estimated or unavailable.

![Frames page with a running frame-time graph](docs/frames.png)

![Black box page with the report of a finished session](docs/session.png)

## Hotkeys

| Keys | Action |
|---|---|
| Ctrl+Alt+L | Lock the selected game |
| Ctrl+Alt+U | Unlock |
| Ctrl+Alt+O | Overlay on or off |
| Ctrl+Alt+B | Start or stop the benchmark |

## What works on which PC

You need 64-bit Windows and Edge, Chrome or Brave for the window. Edge comes with Windows.

| Reading | Where it works |
|---|---|
| Frame times, CPU, RAM, drives, ping | Any PC |
| GPU load and video memory | Any graphics card |
| GPU clocks, temperature, power | NVIDIA only |
| Drive wear and temperature | NVMe drives only |
| CPU temperature and fan speed | ASUS laptops, and Lenovo gaming laptops (Legion, LOQ) whose firmware reports it |
| CPU power | PCs that report it to Windows |

Game Lock was developed and tested on one laptop with Windows 11, an Intel CPU and an NVIDIA GPU. On AMD systems, desktops and larger CPUs only the layout was checked, with simulated data. Windows 10 is untested. If something looks wrong on your PC, please [open an issue](https://github.com/suryansh-gg/gamelock/issues) with your CPU, GPU and Windows version.

## Privacy

Game Lock runs a small local server at `127.0.0.1` that other computers cannot reach, and every request needs a key that changes at each start. Settings and recorded sessions stay in the `data` folder next to the program. The only addresses it contacts are `1.1.1.1` and your router, once a second, to measure ping, and only while the window is open or a session is being recorded.

The window uses your installed browser with a separate profile, also stored in `data`.

## Run from source

You need Python 3.13. Older versions are untested. There are no packages to install.

```
git clone https://github.com/suryansh-gg/gamelock
cd gamelock
start.bat
```

`build.bat` creates `dist\GameLock\GameLock.exe` with PyInstaller.

```
python -m unittest discover -s tests       run the tests
python tests\ui_demo.py --pc desktop       open the app with a simulated PC (laptop, desktop, big, office)
```

The backend is Python (`app/`), the pages are plain JavaScript without a framework (`web/`).

## License

[MIT](LICENSE). Frame timing comes from Intel's [PresentMon](https://github.com/GameTechDev/PresentMon) 2.6.0, included unchanged and also under the MIT license. See [THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt).

Game Lock is not affiliated with Intel, NVIDIA, AMD, ASUS, Lenovo or any game or anti-cheat company.
