// ---------------- WiFi, setup network and API key ----------------
// None of these values are written in the code: they come from the .env file at the project
// root (copy .env.example to .env), passed in at build time by tools/pio_dotenv.py.
//
//  1. On first boot the deck creates its own WiFi network: AP_SSID / AP_PASSWORD from .env.
//  2. Join it with your phone/PC -> a setup page opens (or browse to http://192.168.4.1)
//  3. Pick your home WiFi (2.4 GHz) and enter its password. The deck saves it and reboots.
//  4. Afterwards it's reachable at http://<DECK_HOSTNAME>.local (or the IP shown in Settings).
//
// WIFI_SSID / WIFI_PASSWORD in .env are optional: a network used only if none was saved via
// the setup page. DECK_API_KEY is the key the manager must send (header X-Api-Key) to change
// the deck: use the same value in the manager's Device settings.
#pragma once

#if !defined(AP_SSID) || !defined(AP_PASSWORD) || !defined(DECK_HOSTNAME) || !defined(DECK_API_KEY)
#error "Settings missing: copy .env.example to .env at the project root and fill it in (see tools/pio_dotenv.py)"
#endif
#ifndef WIFI_SSID
#define WIFI_SSID     ""
#endif
#ifndef WIFI_PASSWORD
#define WIFI_PASSWORD ""
#endif
