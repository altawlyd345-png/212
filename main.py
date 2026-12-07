"""One WALIBRA app, two roles. Launcher: catches startup errors and shows them instead of a blank white screen."""
import os
# Interface font size (Sender only; the Receiver must show text at exactly the size the Sender asked for).
# Kivy reads this variable when it starts, so it is set before anything imports kivy.
try:
    import json
    _base = os.environ.get("ANDROID_PRIVATE") or os.path.expanduser("~")
    with open(os.path.join(_base, "walibra_role.txt"), encoding="utf-8") as _f: _role = _f.read().strip()
    if _role == "sender":
        with open(os.path.join(_base, "walibra_ui.json"), encoding="utf-8") as _f: _sc = float(json.load(_f).get("ui_scale", 1.0))
        if 0.7 <= _sc <= 1.6 and abs(_sc - 1.0) > 0.01: os.environ["KIVY_METRICS_FONTSCALE"] = str(_sc)
except Exception:
    pass
import traceback
import crashguard
crashguard.install()
try:
    import role
    r = role.get_role()
    if r == "sender":
        import sender_app          # runs the app on import
    elif r == "receiver":
        import receiver_app        # runs the app on import
    else:
        import role_picker         # first start: choose the role
except Exception:
    crashguard.show_error("WALIBRA - خطأ عند التشغيل", traceback.format_exc())
