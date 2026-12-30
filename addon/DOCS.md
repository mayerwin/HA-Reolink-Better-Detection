# Better detection for Reolink cameras

1. Set up the MQTT integration in Home Assistant first (the Mosquitto app is fine), and the Reolink integration.
2. Fill in the address of your recorder or cameras and a camera login, then start. The log shows the cameras that were found and their names.
3. A notice asks you to restart Home Assistant once. After that, press **Add** on "Camera detection" in Settings, Devices & services.

The page "Camera detection" is then in the sidebar.

**Vehicles on / Faces on**: names of cameras as the log prints them. You can fill them in later: save, then restart the app.

**Faces** need two model files that are not included (non-commercial research only): put `det_10g.onnx` and `w600k_r50.onnx` in `face-models` in this app's folder under `app_configs`. More settings
of your house are in `house/house.json` there; the project's page explains them.

**If something fails**: when only Home Assistant restarts, this app goes on. When it stops, the sensors follow the cameras' own detection. With "Take care of the cameras' own sirens" the sirens are
given back on a normal stop, and after 10 to 70 minutes at the latest when the whole machine dies.

**Removing it**: remove "Camera detection" in Settings, Devices & services, then this app, then the folder `custom_components/cctv_detection`.
