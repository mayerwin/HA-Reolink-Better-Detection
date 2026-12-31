<div align="center">

<img src="assets/hero.png" alt="Better detection for Reolink cameras: the live view in Home Assistant, a visit, and the message on the phone" width="100%">

# HA Reolink Better Detection

**People and driving vehicles, not cats, spider webs and swaying plants. On your own machine, inside Home Assistant.**

[![Release](https://img.shields.io/github/v/release/mayerwin/HA-Reolink-Better-Detection?style=flat-square&color=0b84f3&label=release)](https://github.com/mayerwin/HA-Reolink-Better-Detection/releases)
[![Tests](https://img.shields.io/github/actions/workflow/status/mayerwin/HA-Reolink-Better-Detection/test.yml?style=flat-square&label=tests)](https://github.com/mayerwin/HA-Reolink-Better-Detection/actions/workflows/test.yml)
![Home Assistant 2026.12+](https://img.shields.io/badge/Home%20Assistant-2026.12%2B-18bcf2?style=flat-square&logo=homeassistant&logoColor=white)
![No cloud](https://img.shields.io/badge/cloud-none-2ea44f?style=flat-square)
[![Licence](https://img.shields.io/badge/licence-AGPL--3.0-lightgrey?style=flat-square)](LICENSE)

[![Add the app repository to my Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmayerwin%2FHA-Reolink-Better-Detection)

</div>

Reolink cameras decide by themselves what is a person, with a very small model. That is quick, but it also wakes you for a cat, a spider in front of the lens or a plant in the wind.
This app looks at the same pictures with a **much larger model** on your own machine and tells Home Assistant about **people** and **vehicles that really drive**.
If it ever stops, **the cameras' own detection takes over by itself**.

## What you get

| | |
|---|---|
| ⚡&nbsp;**Fast** | Home Assistant knows about a third of a second after the picture. |
| 🎯&nbsp;**Few&nbsp;false&nbsp;alarms** | A large YOLO26 model at 1376 x 768 (2048 x 768 for two-lens cameras), rules about movement and size, and a second look at anything that could be a cat. A car counts only when it drives, not when somebody opens its boot. |
| 🛟&nbsp;**A&nbsp;failsafe** | When a camera has not been judged for some seconds, its sensor follows the camera's own detection, and you get a message. It goes back by itself after a good minute. |
| 📱&nbsp;**One&nbsp;message&nbsp;per&nbsp;visit** | The text comes at once, the picture is added to the same message, then the name if the face is known. |
| ⚖️&nbsp;**Try&nbsp;it&nbsp;beside&nbsp;Reolink** | Reolink's notifications go on at first, so you can compare. When you trust this one, press *Only ours* in the settings: Reolink's stay quiet, and come back by themselves if this detection fails. |
| 🎨&nbsp;**Painted&nbsp;areas** | Paint on the live picture what should be ignored. You see at once which visits of the last days would no longer have counted. The same area is written to the camera. |
| 🙂&nbsp;**Faces,&nbsp;if&nbsp;you&nbsp;want** | Names for the people you know. Everything stays in your Home Assistant. |
| 🔇&nbsp;**The&nbsp;cameras'&nbsp;sirens** | Optional: quiet while this detection decides, given back when it fails. |
| 🔒&nbsp;**Private** | No cloud, no account, no port to open. No recorder either: clips come from your Reolink recorder. |

## A look around

**Live.** What the detector sees now, with its boxes, and how it has been doing in the last 24 hours.

<img src="assets/live.png" alt="Live view with boxes around a car, people and a cat" width="100%">

<table>
<tr>
<td width="50%"><img src="assets/visits.png" alt="List of visits with pictures"><br><b>Visits.</b> Who came, when, and how fast it was recognised. A click plays the recording.</td>
<td width="50%"><img src="assets/areas.png" alt="Painting the ignored area on the picture"><br><b>Areas.</b> Red is ignored. The dots are earlier visits, so you see what a change would do.</td>
</tr>
<tr>
<td width="50%"><img src="assets/faces.png" alt="Faces grouped by person"><br><b>Faces.</b> The same face over many visits is one card: say once who it is.</td>
<td width="50%"><img src="assets/found.png" alt="Home Assistant has discovered the camera detection"><br><b>Set-up.</b> Home Assistant finds the detection by itself. One click adds it.</td>
</tr>
</table>

<sub>All pictures show a demo house that does not exist: the places and people are computer-made, the boxes are what this detection really found in them. The numbers and the list of visits are examples.</sub>

## Install

You need Home Assistant 2026.12 or newer with the **Reolink** integration, an MQTT broker (the Mosquitto app is fine), and a 64-bit Intel machine. It is quickest with an NPU (Core Ultra) or a graphics chip; the processor alone is enough for a few cameras if it has AVX2 (if Home Assistant runs in a virtual machine, set its processor type to *host*). Battery cameras have no permanent stream and do not work.

### Home Assistant OS: one app, nothing else

1. Press the blue button above, or go to **Settings → Apps → Store → Repositories** and add `https://github.com/mayerwin/HA-Reolink-Better-Detection`.
2. Install **Better detection for Reolink cameras**, enter the address of your recorder (or of each camera) and a camera login, and start it.
3. It puts its integration in place and asks you to **restart Home Assistant once**.
4. Home Assistant then shows **Camera detection** under *Settings → Devices & services*. Press **Add** and choose the phones (later in its *Settings*).

That is all: **Camera detection** is now in the sidebar. Updates of the app bring the matching integration along.

<details>
<summary><b>With Docker</b> (Home Assistant Container, or a machine of its own)</summary>

<br>

1. Copy [`docker-compose.yml`](docker-compose.yml) and [`env.example`](.env.example) (as `.env`), fill in, and run `docker compose up -d`. `docker compose logs` shows which cameras were found.
2. The integration: if Home Assistant's settings folder is on the same machine, take the `#` away before the line `/homeassistant` in `docker-compose.yml` and it is installed by itself. Otherwise copy `custom_components/cctv_detection` to the `custom_components` folder of your Home Assistant.
3. Restart Home Assistant once. It finds the detection over MQTT and offers to add it.

</details>

## Use it in your automations

Every camera has a sensor that is always right to use: it follows this detection, and the camera's own when this one is not there.

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.camera_detection_driveway_person
    to: "on"
actions:
  - action: light.turn_on
    target: {entity_id: light.driveway}
```

| Entity | What it says |
|---|---|
| `binary_sensor.camera_detection_<camera>_person` | Somebody is there. The attribute `source` says whose word it is. |
| `binary_sensor.cctv_trigger_<camera>_vehicle` | A vehicle drives (cameras named under *Vehicles on*). |
| `sensor.camera_detection_in_charge` | Who decides at the moment: `own trigger` (this detection) or `Reolink`. |
| `switch.camera_detection_own_detection` | Off: the cameras' own detection decides. |

## How it works

```mermaid
flowchart LR
  C[Reolink cameras] -- small stream --> W{Something<br>moves?}
  W -- no --> S[Sleep]
  W -- yes --> Y[Large YOLO26 model<br>NPU, graphics chip or processor]
  Y --> R[Rules: painted area,<br>size, movement]
  R --> K[Second look:<br>a cat?]
  K --> M[(MQTT)]
  M --> H[Home Assistant<br>integration]
  H --> P[Phone, page,<br>automations]
  C -. own detection, if ours stops .-> H
```

Every camera is looked at five times a second by a very light movement check. Only when something moves is the large model asked, so a quiet house needs very little power.

## Settings of the house

The app's settings page is enough for most homes. The file `house.json` (in the app's own folder under `app_configs`, or in `data/house` with Docker) can hold more, explained at the top of [`detection/house.py`](detection/house.py) with an example in [`example/house.json`](example/house.json). What is left out is simply not used:

| Setting | What it is good for |
|---|---|
| `clock` | changes of the clock in the picture do not wake the detection |
| `person_height` | how tall a standing person is at each place: rejects things of an impossible size |
| `peek` | looks now and then at places so far away that people there hardly move in the picture |
| `faces_from` | a camera that sees faces badly takes the name from another one |

**Faces** need two model files that may be used for non-commercial research only and are therefore not included: put `det_10g.onnx` and `w600k_r50.onnx` (InsightFace `buffalo_l`) in the folder `face-models` beside `house`, if your use allows it.

## Good to know

> [!IMPORTANT]
> **This project is young.** It has run in one house so far. Every version is installed automatically in a real Home Assistant OS and tried with a simulated camera before it is released, but other camera models, graphics chips and processors have seen little real use. Keep the cameras' own alarms on until you trust it, and please [tell what you see](https://github.com/mayerwin/HA-Reolink-Better-Detection/issues).

- **Cats** seen from above look like people to every detector. Two small models (DINOv2 small and MobileNetV3 small) and a last step trained on about 1,800 pictures of cats and 37,000 of people take a second look. Only its numbers are included, no pictures. On cameras left out of the training, in one house, it stopped 30 of 40 cats that had raised an alarm; 1 of 3,865 people was reported a little late, none was missed. With other cats, places and cameras it may do better or worse.
- **Graphics chips:** Intel's driver sometimes gives the chip an old picture ([intel/compute-runtime#1113](https://github.com/intel/compute-runtime/issues/1113)). This project switches off the shortcut in the driver that has this fault.
- **Recordings** in the page need a Reolink recorder (NVR) in Home Assistant's Reolink integration. Everything else works without one.

## Licences

This project: [AGPL-3.0](LICENSE), like the model it uses (YOLO26 by Ultralytics). The image also contains DINOv2 small (Meta, Apache-2.0) and MobileNetV3 small (torchvision, BSD-3-Clause). `detection/frigate_motion.py` comes from [Frigate](https://github.com/blakeblackshear/frigate) (MIT, see [`NOTICE`](NOTICE)). The demo pictures were made with FLUX.2 klein (Apache-2.0).

Not connected with Reolink, Ultralytics, Frigate or the Open Home Foundation.
