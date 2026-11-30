# Direct Local Control of a Tuya v3.5 Smart Bulb with Raspberry Pi Pico W

This project lets a Raspberry Pi Pico W control a Tuya WiFi RGB+CCT Smart LED Bulb directly over a local network using MicroPython. Once you finish the initial setup, the entire system runs completely offline with no cloud dependency, no internet connection, and no laptop or Raspberry Pi acting as a bridge.

Newer Tuya bulbs use Protocol Version 3.5, which requires AES 128 GCM encryption and a three way HMAC SHA256 session handshake. Because MicroPython's built in cryptography library does not support GCM mode out of the box, this repository pairs the main controller script with a lightweight pure Python AES GCM module. Together, they allow the Pico W to negotiate encrypted sessions and send lighting commands entirely on its own.

## Hardware and Software Needed

* **Raspberry Pi Pico W** running MicroPython
* **Tuya WiFi RGB+CCT Smart LED Bulb** (2700K to 6500K tunable white plus 16 million RGB colors, Protocol v3.5)
* **2.4 GHz WiFi Router** (can stay completely offline after initial pairing)
* **Thonny IDE** for uploading files to the Pico W
* **A computer with Python** (used only once during setup to extract the bulb's Local Key)

## Repository Files

* `aes_gcm.py`: A compact pure Python AES 128 GCM module that uses the Pico W's fast built in `cryptolib.aes` for block encryption while computing GHASH in Python.
* `main.py`: Connects to your 2.4 GHz WiFi network, completes the encrypted Tuya v3.5 handshake over TCP port 6668, and sends power, tunable white, and RGB color commands directly to the bulb.

## Connectivity and Setup Guide

### 1. Pairing the Bulb for an Offline Router (Hotspot Clone Trick)

Tuya bulbs need an active internet connection during initial pairing so the Smart Life or Tuya Smart app can register the device and generate its secret Local Key. If you want the bulb to live on an offline router, use this simple workaround:

1. Note the exact 2.4 GHz WiFi name (SSID) and password of your offline router, then power the router off temporarily.
2. Turn on a 2.4 GHz mobile hotspot on a phone using the exact same SSID and password (case sensitive).
3. Put the bulb into pairing mode by toggling its physical power switch ON, OFF, ON, OFF, ON until it blinks rapidly.
4. Connect your phone to the hotspot and pair the bulb in the Smart Life or Tuya Smart app.
5. Leave the hotspot running until you complete Step 2 below. Once you have your Local Key, turn off the mobile hotspot and power your offline router back on. The bulb will automatically join your offline router with the exact same credentials and Local Key.

### 2. Getting Your Device ID and Local Key

To encrypt local commands, you need two values from Tuya: your **Device ID** (listed as Virtual ID in the mobile app) and your 16 character **Local Key**.

1. Create a free developer account at `platform.tuya.com`. Using the same email address as your mobile app will automatically link your paired bulb.
2. Create a new Cloud Project under **Cloud > Development**, select **Smart Home** for both Industry and Development Method, and pick the Data Center for your region (for example, Western America Data Center).
3. Open the **Service API** tab and authorize **IoT Core** and **Authorization Token Management**.
4. Copy your **Access ID** and **Access Secret** from the project's **Overview** tab.
5. On your computer (while connected to the internet), open a terminal or Command Prompt, install `tinytuya`, and run the setup wizard:

```bash
pip install tinytuya
python -m tinytuya wizard