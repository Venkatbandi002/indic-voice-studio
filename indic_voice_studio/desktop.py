import winreg


WEBVIEW2_CLIENT = r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


class DesktopUnavailable(RuntimeError):
    pass


def runtime_installed():
    locations = (
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_READ | winreg.KEY_WOW64_32KEY),
        (winreg.HKEY_CURRENT_USER, winreg.KEY_READ),
    )
    for root, access in locations:
        try:
            with winreg.OpenKey(root, WEBVIEW2_CLIENT, 0, access) as key:
                version, _ = winreg.QueryValueEx(key, "pv")
        except OSError:
            continue
        if version and version != "0.0.0.0":
            return True
    return False


def open_window(url, data):
    if not runtime_installed():
        raise DesktopUnavailable("Install the Microsoft Edge WebView2 Runtime to open the desktop window.")

    try:
        import webview
    except ImportError as exc:
        raise DesktopUnavailable(
            "Install the desktop dependency with .venv\\Scripts\\python.exe -m pip install -r requirements-desktop.txt."
        ) from exc

    profile = data / "webview-profile"
    try:
        profile.mkdir(parents=True, exist_ok=True)
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.create_window(
            "Indic Voice Studio", url=url, width=1440, height=900,
            min_size=(860, 620), background_color="#0b0d14",
        )
        webview.start(gui="edgechromium", private_mode=False, storage_path=str(profile))
    except (Exception, SystemExit) as exc:
        raise DesktopUnavailable(f"WebView2 could not open the desktop window ({type(exc).__name__}).") from exc
