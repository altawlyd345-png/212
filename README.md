# WALIBRA

Kivy / Android app (sender + receiver roles, BLE + Wi-Fi).

## Run tests
    python -m unittest discover -s tests -v

## Build APK
Automatic: GitHub → Actions → "Build APK" → Run workflow. The APK appears under "Artifacts".
Local (Linux): `pip install buildozer cython==0.29.36 && buildozer android debug`
