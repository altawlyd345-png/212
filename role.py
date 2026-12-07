"""Role of this device in the single WALIBRA app: 'sender' (controller) or 'receiver' (display screen).
The choice is saved in the app's private folder and can be changed from the Sender settings / the Receiver start panel."""
import os, threading


def _file():
    return os.path.join(os.environ.get("ANDROID_PRIVATE") or os.path.expanduser("~"), "walibra_role.txt")


def get_role():
    try:
        with open(_file(), encoding="utf-8") as f:
            v = f.read().strip()
        return v if v in ("sender", "receiver") else None
    except OSError:
        return None


def set_role(r):
    with open(_file(), "w", encoding="utf-8") as f:
        f.write(r if r in ("sender", "receiver") else "")


def clear_role():
    try:
        os.remove(_file())
    except OSError:
        pass


def restart_app():
    """Start the app again in a fresh process (so the other role is loaded), then end this one."""
    try:
        from jnius import autoclass
        act = autoclass("org.kivy.android.PythonActivity").mActivity
        intent = act.getPackageManager().getLaunchIntentForPackage(act.getPackageName())
        Intent = autoclass("android.content.Intent")
        intent.addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_NEW_TASK)
        act.startActivity(intent)
        threading.Timer(0.4, lambda: os._exit(0)).start()
    except Exception:
        try:
            from kivy.app import App
            App.get_running_app().stop()
        except Exception:
            pass
