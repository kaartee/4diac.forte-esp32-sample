This is an example project that builds without modification for the ESP32 Ethernet kit boards, like WT32-ETH01, LILYGO T-INTERNET-POE, Espressif's ESP32-Ethernet-Kit.
Setup Zephyr, release X (temporarily, use the branch collab-sdk-0.18-dev), or a later release, according to the getting-started guide (https://docs.zephyrproject.org/latest/develop/getting_started/index.html).
Next, clone the example project, such that you have a standard directory layout for applications like this:

```
zephyrproject/
              zephyr/
              forte/    <- the sample application
```

Next:

```
west update
```

The latest 4diac FORTE requires C++ 20 support available in the Zephyr 1.0.1 SDK or later.

## HW modification

The WT32-ETH01, at least until version 1.4, doesn't reset the PHY. This can result in a hanging PHY on occasion, which cannot
be remedied by a reset of the ESP32, but only by a full power cycle. The verified fix proposed here utilized the 50MHz oscillator-enable toggling
performed by the standard IDF implementation to the PHY reset line as well. This makes sure that resetting the ethernet library also
completely initializes the PHY as well.

In order to support full HW reset of the PHY, amend the WT32-ETH01 hardware according to the following steps:

Connect IO16_OSC_EN, hence EN of OSC50MHZ, to nRST of the RTL8720 PHY.

Steps:
- Completely remove R43
- Solder a lead from either pad connected to the trace between C18 and R43 to either pad at the trace between R50 and OSC50MHZ EN

## Building the firmware image

```
west build -p always -b wt32_eth01/esp32/procpu -d build-wt32-eth01 --sysbuild -s forte -- -DBOARD_ROOT=zephyrproject/forte

```
or
```
west build -p always -b esp32_ethernet_kit/esp32/procpu -d build-esp32-ethkit --sysbuild -s forte -- -DBOARD_ROOT=zephyrproject/forte

```
or
```
west build -p always -b esp32c3_devkitm -d build-esp32c3 --sysbuild -s forte -- -DBOARD_ROOT=zephyrproject/forte
```
or
```
west build -p always -b teensy41 -d build-teensy41 -s forte -- -DBOARD_ROOT=zephyrproject/forte
```

To download a 4diac IDE that matches the development branch of FORTE, you can find nightly development builds at:

`https://download.eclipse.org/4diac/updates/nightly/`

It is easiest to use if you download the full application archive and run the contained executable.
