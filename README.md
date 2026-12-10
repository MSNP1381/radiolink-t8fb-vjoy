# RadioLink T8FB as a Windows joystick

This project reads eight transmitter channels from a Windows serial port and sends stick, dial, and switch positions to a virtual joystick. The code targets the **T8FB**. RadioLink distributes a shared Windows setup app for the T8S and T8FB(BLE). Check the model printed on your transmitter before choosing the download.

## Connect the transmitter

1. Download the Windows USB driver and **Parameter Setting Software** for your model. Install the driver and extract the software archive. These are the original RadioLink downloads. [RadioLink Windows software](https://www.radiolink.com/en/t8s_apps) · [Windows driver instructions](https://www.radiolink.com.cn/en/T8FB_and_T8S_parameter_setup_software_driver_installation_for_WIN10)
2. Connect the transmitter with a USB data cable and power it on. In **Device Manager → Ports (COM & LPT)**, unplug the USB cable and watch which COM port disappears. Reconnect it and use the port number that reappears. The examples below use `COM6`.
3. Run RadioLink’s parameter setting app. Connect to that port and read the transmitter settings to confirm communication. Close the app so Python can open the same port.
4. Install the Windows vJoy driver. Open **Configure vJoy**, select device **1**, enable X, Y, Z, Rx, Ry, Rz, Slider and Dial (the second slider), enable at least three buttons, and apply. The Python package communicates with this driver. [vJoy releases](https://github.com/jshafer817/vJoy/releases)

## Run the bridge

Install uv and open PowerShell in the folder containing `pyproject.toml`. Close the RadioLink app and replace `COM6` with your transmitter’s port. [uv installation](https://docs.astral.sh/uv/getting-started/installation/)

```powershell
uv sync --locked
uv run read-ctrlr --port COM6 --device 1
```

This starts [t8fb_vjoy.py](src/read_ctrlr/t8fb_vjoy.py) with joystick output enabled. Keep PowerShell open. Move a stick and look for **LIVE**, a rising frame count, and movement on the corresponding terminal bar. The eight bars display the transmitter channels. Use `--monitor-only` only when testing serial input without vJoy.

## Verify the Windows joystick

Press **Win+R**, enter `joy.cpl`, and open **vJoy Device → Properties → Test**.

- Move the right stick. The X/Y crosshair should follow it.
- Move the left stick vertically to change Z and horizontally to change Rz. Turn the right and left dials to change Slider and Dial respectively.
- Move switch A down to light button 1. Switch B lights button 2 when up and button 3 when down. Both turn off in the middle.

Select vJoy as the input device in your simulator. Press **Ctrl+C** in PowerShell to stop the bridge.

If the terminal stays at **WAITING FOR SYNC**, check **RX**. Zero bytes means the bridge has received no serial data. A rising byte count with zero frames means the data has not matched the expected T8FB frame format.
