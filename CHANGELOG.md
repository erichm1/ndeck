# Changelog

All notable changes to NDeck. The project follows [Semantic Versioning](https://semver.org).
New entries are written by the Release workflow (`tools/release.py`) from the commit messages on `main` (see [CONTRIBUTING.md](CONTRIBUTING.md)).
The manager's version tracker shows this file.

## [10.11.1](https://github.com/erichm1/ndeck/compare/v10.11.0...v10.11.1) (2026-12-30)


### Bug Fixes

* the version tracker follows a deck update, and the unlock animation is back ([47c2e12](https://github.com/erichm1/ndeck/commit/47c2e12e76a213d4adb57c720cee69d65371b293))

## [10.11.0](https://github.com/erichm1/ndeck/compare/v10.10.0...v10.11.0) (2026-12-30)


### Features

* **firmware:** the deck connects to NUI.os in seconds and comes back by itself ([b3c1862](https://github.com/erichm1/ndeck/commit/b3c1862babd58ee6a340b99326d0cc78528795a1))

## [10.10.0](https://github.com/erichm1/ndeck/compare/v10.9.1...v10.10.0) (2026-12-26)


### Features

* **firmware:** a key in the deck's top bar makes a random password ([3b27b60](https://github.com/erichm1/ndeck/commit/3b27b6016ad898036f602b14caf3df30a53348b9))

## [10.9.1](https://github.com/erichm1/ndeck/compare/v10.9.0...v10.9.1) (2026-12-26)


### Bug Fixes

* **firmware:** the player shows its music note and the whole hint ([5d4bb72](https://github.com/erichm1/ndeck/commit/5d4bb72fe8d460b0f29e51dfc02fb46cc46e7419))

## [10.9.0](https://github.com/erichm1/ndeck/compare/v10.8.1...v10.9.0) (2026-12-26)


### Features

* **manager:** the Claude tab lists every model used in the last 30 days ([3d14b86](https://github.com/erichm1/ndeck/commit/3d14b860b33ef1f393051066cef62dd674e8dbf1))


### Bug Fixes

* **firmware:** screens that refresh by themselves no longer blink ([412b68c](https://github.com/erichm1/ndeck/commit/412b68cce3959507931f0877c792b4d3418843cd))

## [10.8.1](https://github.com/erichm1/ndeck/compare/v10.8.0...v10.8.1) (2026-12-25)


### Bug Fixes

* Connect the deck here finds the deck's setup network (the WiFi scan was cancelled before it ended) ([e21237c](https://github.com/erichm1/ndeck/commit/e21237ca4974c8a00857e86a9338fca367f77884))

## [10.8.0](https://github.com/erichm1/ndeck/compare/v10.7.0...v10.8.0) (2026-12-25)


### Features

* Choose WiFi on the deck's lock screen, when it can't reach NUI.os ([f1a1baa](https://github.com/erichm1/ndeck/commit/f1a1baa5b4cc8c55f02bf24bc278652db285e107))


### Bug Fixes

* NUI.os finds a deck that moved to another WiFi and unlocks it ([757ead9](https://github.com/erichm1/ndeck/commit/757ead90e96fae355070fb236d2d9f2dd48df8ea))

## [10.7.0](https://github.com/erichm1/ndeck/compare/v10.6.0...v10.7.0) (2026-12-25)


### Features

* Connect the deck here, one button that puts the deck on this PC's WiFi without a cable ([4dcaa68](https://github.com/erichm1/ndeck/commit/4dcaa68d36f5803a2408718f556d94e776fc71ad))


### Bug Fixes

* the deck finds another saved WiFi when its own is out of range, and its setup network stays up ([5a485eb](https://github.com/erichm1/ndeck/commit/5a485eb3abdd2b9a681955ea99f74dadcdb0a336))

## [10.6.0](https://github.com/erichm1/ndeck/compare/v10.5.2...v10.6.0) (2026-12-24)


### Features

* a badge with the system NUI.os runs on, in the Device tab, on the deck and in the Android app ([8453b85](https://github.com/erichm1/ndeck/commit/8453b85f72db74f38b962761a09a2bfdd97a4366))


### Bug Fixes

* NUI.os installs on a Mac again, and CI tests it there ([876c389](https://github.com/erichm1/ndeck/commit/876c3891479040468f94dfd5788ac8685a6d9387))
* a photo changes without its memory copy while a slow download runs, so the deck keeps enough memory ([76b7ba5](https://github.com/erichm1/ndeck/commit/76b7ba5c144d08f89693153811b012049baa9a3b))

## [10.5.2](https://github.com/erichm1/ndeck/compare/v10.5.1...v10.5.2) (2026-12-23)


### Bug Fixes

* a photo change waits for a running download, so the deck keeps enough memory ([ba1a228](https://github.com/erichm1/ndeck/commit/ba1a228fb09dff9783105521cba68b24014352c6))

## [10.5.1](https://github.com/erichm1/ndeck/compare/v10.5.0...v10.5.1) (2026-12-23)


### Bug Fixes

* smooth photo transitions, and the standby screen's turns start with it ([d10a297](https://github.com/erichm1/ndeck/commit/d10a2977748344d1f44fb8d941f625d94c36551d))

## [10.5.0](https://github.com/erichm1/ndeck/compare/v10.4.0...v10.5.0) (2026-12-23)


### Features

* transition effects between the standby screen's photos ([61f6085](https://github.com/erichm1/ndeck/commit/61f608582a941625122717021e503870394dca66))


### Bug Fixes

* the music player no longer draws over the standby screen ([ea704a3](https://github.com/erichm1/ndeck/commit/ea704a340038aeb0654ed5085c003cbd275bb003))
* **android:** expo 58.1.5, the patch version expo-doctor now expects (CI failed on 58.1.4) ([2f2afb3](https://github.com/erichm1/ndeck/commit/2f2afb394992f78713814e775ab2f7d4e46da1fc))

## [10.4.0](https://github.com/erichm1/ndeck/compare/v10.3.0...v10.4.0) (2026-12-22)


### Features

* a photo library for the standby screen, kept small enough for the deck's memory ([52ebdd3](https://github.com/erichm1/ndeck/commit/52ebdd3f4a461d67540090107f3108e70b1e77e3))

## [10.3.0](https://github.com/erichm1/ndeck/compare/v10.2.1...v10.3.0) (2026-12-22)


### Features

* the deck's Monitor charts are laid out like NUI.os's Monitor tab ([b02636c](https://github.com/erichm1/ndeck/commit/b02636ca3453061081a416b0c7b327f3fb948343))

## [10.2.1](https://github.com/erichm1/ndeck/compare/v10.2.0...v10.2.1) (2026-12-20)


### Bug Fixes

* **android:** landscape only, like the deck, and more room between the top bar's icons ([5c0e029](https://github.com/erichm1/ndeck/commit/5c0e029138ef43de76f16755e04a6dccd0a5a5f0))

## [10.2.0](https://github.com/erichm1/ndeck/compare/v10.1.0...v10.2.0) (2026-12-20)


### Features

* **android:** the app shows the deck's own screens and menus, laid out like the device ([9378be2](https://github.com/erichm1/ndeck/commit/9378be2dc5abeba4619a4ddf0cbf7c069d36a66d))

## [10.1.0](https://github.com/erichm1/ndeck/compare/v10.0.1...v10.1.0) (2026-12-17)


### Features

* rotate the deck's screen 180 degrees, from its Settings, from NUI.os or over serial ([698346f](https://github.com/erichm1/ndeck/commit/698346f379359945c1be337fcc106d0a0806b184))


### Bug Fixes

* a bot round running while NUI.os shuts down no longer fails with "cannot schedule new futures after interpreter shutdown" ([ec441d0](https://github.com/erichm1/ndeck/commit/ec441d05019f237ec239a29ddc4fa9a0ed3ff1ab))
* **android:** expo 58.1.4, the patch version expo-doctor now expects (CI failed on 58.1.3) ([f7d5fd2](https://github.com/erichm1/ndeck/commit/f7d5fd2359a1d3dc56301e81fa0bd05e07bd6f1c))

## [10.0.1](https://github.com/erichm1/ndeck/compare/v10.0.0...v10.0.1) (2026-12-15)


### Bug Fixes

* the version report no longer hangs on "Extracting the release from git": git archive writes to a file, never through a pipe ([b4cd27d](https://github.com/erichm1/ndeck/commit/b4cd27d814184f829bc16da51654540f9baad1ea))

## [10.0.0](https://github.com/erichm1/ndeck/compare/v9.0.0...v10.0.0) (2026-12-15)


### ⚠ BREAKING CHANGES

* the Markets layout is saved as v2 (a v1 save is migrated with the timeframe in sync); timeframes in seconds are refused; spreads can't be traded; window.alert opens NUI.os's modal. Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com> ([d0bda52](https://github.com/erichm1/ndeck/commit/d0bda522e522134c98c48fcdbb7948368578beed))


### Features

* Markets like a trading terminal (18 chart types, drawing tools with an eraser, up to 16 charts in sync with the same indicators), and a Weather tab in NUI.os for up to 5 cities ([d0bda52](https://github.com/erichm1/ndeck/commit/d0bda522e522134c98c48fcdbb7948368578beed))

## [9.0.0](https://github.com/erichm1/ndeck/compare/v8.6.1...v9.0.0) (2026-12-15)


### ⚠ BREAKING CHANGES

* the bot's loss limit now compares only its own trades' result since it was turned on with the starting equity, not the whole account: your own losses and deposits no longer turn it off or hide its losses. Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com> ([9447d99](https://github.com/erichm1/ndeck/commit/9447d996acd0d4d72abdf997e08de5bedec4814b))


### Features

* Store tab with add-ons for the deck: ready-made pages of keys and macros from a catalog on GitHub, installed, updated and removed in one click ([dd7124e](https://github.com/erichm1/ndeck/commit/dd7124e10a46efae4367b8f5377be59059a1432a))
* clearer navbar and top bar: a coloured icon tile per section, the deck and account in the profile pill's style, the tools grouped ([72cbd14](https://github.com/erichm1/ndeck/commit/72cbd14a8682917a4c4bcdf27f5f72fdc341b761))
* the Store catalog has a version, raised each time an add-on changes, shown in the README with the add-ons ([84ab176](https://github.com/erichm1/ndeck/commit/84ab1768c5c0603c2f4073acadfda7fbfc50cbb5))
* Monitor view on the deck and a Monitor tab in NUI.os: gauges, indicators and live charts of this PC, the deck and your phone ([53dbd11](https://github.com/erichm1/ndeck/commit/53dbd116054034ac9231c9ded145b4c497596bc6))
* choose the Monitor's source on the deck and in NUI.os: this PC, the deck or the phone, over 5 min, 30 min or 1 h ([66e414d](https://github.com/erichm1/ndeck/commit/66e414d1dc054c5934d32a451dc772832db69339))
* the Monitor shows this PC and the deck only, with the same indicators on both; the assistant acts again on long conversations; Markets fills the window, a candle shows its details on a click, and the bot's closed trades are its history ([6d961dd](https://github.com/erichm1/ndeck/commit/6d961dd4a31c4b7b2cca31cdcd565d1996819b07))
* a notifications bell in NUI.os for the trades of the bot and yours; the bot's loss limit counts its own trades only; the Markets trade panel resizes and the chart follows ([9447d99](https://github.com/erichm1/ndeck/commit/9447d996acd0d4d72abdf997e08de5bedec4814b))
* a Home page in NUI.os with every section as cards or a list; the assistant knows your markets; forecasts calibrated and a bot that learns from its replayed trades ([eb7aab6](https://github.com/erichm1/ndeck/commit/eb7aab61b1eda6677fc06942048199ea6da5cf40))


### Bug Fixes

* sync reaches the deck even when this PC can't find ndeck.local: NUI.os uses the address the deck's lock check comes from ([80d9111](https://github.com/erichm1/ndeck/commit/80d9111f672dd3af9cd2c05d808a362c37ce0e10))

## [8.6.1](https://github.com/erichm1/ndeck/compare/v8.6.0...v8.6.1) (2026-12-14)


### Bug Fixes

* stop the deck's screen blinking: lower the WiFi power cap to 8.5 dBm, and unlock without the fade after a lost contact with the manager ([702ea7a](https://github.com/erichm1/ndeck/commit/702ea7a18062f8d77778b8aaebe09d66a9560bb3))

## [8.6.0](https://github.com/erichm1/ndeck/compare/v8.5.2...v8.6.0) (2026-12-14)


### Features

* drag a key anywhere in the preview: swap with another key (full pages too), move to another page, flip pages while dragging ([575a75b](https://github.com/erichm1/ndeck/commit/575a75b2d6714278183a0c3e7b37cb86ac41b67f))


### Bug Fixes

* cap the deck's WiFi transmit power so weak USB power stops the brownout restarts ([5af7157](https://github.com/erichm1/ndeck/commit/5af71570bc124fcf189e0fb737b5394761437fa7))

## [8.5.2](https://github.com/erichm1/ndeck/compare/v8.5.1...v8.5.2) (2026-12-14)


### Bug Fixes

* network buttons work over the USB cable when the deck lost its WiFi, and warn about 5 GHz-only networks ([f509fa9](https://github.com/erichm1/ndeck/commit/f509fa97f304e75287b280b1570aa4b5f9b19584))

## [8.5.1](https://github.com/erichm1/ndeck/compare/v8.5.0...v8.5.1) (2026-12-12)


### Bug Fixes

* remove vault icon ([d638c9c](https://github.com/erichm1/ndeck/commit/d638c9c566f2d685ac4801cbf23ddbd3c061b06d))

## [8.5.0](https://github.com/erichm1/ndeck/compare/v8.4.0...v8.5.0) (2026-12-12)


### Features

* paper portfolios for investing, by target weights, with monthly money, rebalancing, a benchmark and a backtest ([f64f672](https://github.com/erichm1/ndeck/commit/f64f6724030396602bc4481ae8db9e8b5522d4c9))

## [8.4.0](https://github.com/erichm1/ndeck/compare/v8.3.1...v8.4.0) (2026-12-12)


### Features

* strategies drawn on the Markets chart, traded on the paper account, and automatic chart analysis ([32ee856](https://github.com/erichm1/ndeck/commit/32ee856e65adac6ea57d961ea469241b042026b2))

## [8.3.1](https://github.com/erichm1/ndeck/compare/v8.3.0...v8.3.1) (2026-12-12)


### Bug Fixes

* the forecast's build shows a progress bar with the real time left on this PC, the scenarios stop reloading ([05535d9](https://github.com/erichm1/ndeck/commit/05535d9c466c3578403f7a42ae40b703956e9932))


### Documentation

* the version badge is written by the release, like firmware and NUI.os ([5704b55](https://github.com/erichm1/ndeck/commit/5704b55e716a8edce236546a41a61ed130c6a1e5))

## [8.3.0](https://github.com/erichm1/ndeck/compare/v8.2.0...v8.3.0) (2026-12-12)


### Features

* Device tab shows the phone remote's version, remote presses never draw over the deck's screen ([670c577](https://github.com/erichm1/ndeck/commit/670c57733a32c29c74ba28c21f6d2495c39ac6c0))

## [8.2.0](https://github.com/erichm1/ndeck/compare/v8.1.1...v8.2.0) (2026-12-12)


### Features

* NUI.os Remote, a native Android app (React Native + Expo) ([de9cd7b](https://github.com/erichm1/ndeck/commit/de9cd7b7d93b49a658aacde90246a9f3e177c7d6))


### Documentation

* README calls the web UI NUI.os (badge, stack table, settings) ([5ac4605](https://github.com/erichm1/ndeck/commit/5ac46056739abd36a60e7997220f6d758ff09170))

## [8.1.1](https://github.com/erichm1/ndeck/compare/v8.1.0...v8.1.1) (2026-12-12)


### Bug Fixes

* phone remote header fits, key labels never cut, smaller README pictures ([ea895a3](https://github.com/erichm1/ndeck/commit/ea895a392ddb0fd40565f095a1dad9537e7da85e))

## [8.1.0](https://github.com/erichm1/ndeck/compare/v8.0.1...v8.1.0) (2026-12-12)


### Features

* report after each deck update, README pictures of the latest release ([db8d8a0](https://github.com/erichm1/ndeck/commit/db8d8a0763a52d1f4cb6d095dea230141699c217))

## [8.0.1](https://github.com/erichm1/ndeck/compare/v8.0.0...v8.0.1) (2026-12-12)


### Bug Fixes

* firmware fits the update slot again ([2d0b4a6](https://github.com/erichm1/ndeck/commit/2d0b4a6b3778afdc6c8355e05dba3e5cff966238))

## [8.0.0](https://github.com/erichm1/ndeck/compare/v7.0.2...v8.0.0) (2026-12-12)


### ⚠ BREAKING CHANGES

* the Prompts tab and its API need an unlock code from the deck, and the deck needs this firmware for the new lock, network and map messages. Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com> ([1d44fda](https://github.com/erichm1/ndeck/commit/1d44fda699e0a8a8c00445cc203cd85b471edd06))


### Features

* prompt memory, Prompts lock, quick network change ([1d44fda](https://github.com/erichm1/ndeck/commit/1d44fda699e0a8a8c00445cc203cd85b471edd06))
* NUI.os name, one code for all premium tools, Position log ([cdd8cd0](https://github.com/erichm1/ndeck/commit/cdd8cd02c3863e76e18de2e8214d8023bfd7c8e5))
* prompts can act, with Confirm for every change ([fa5cdc5](https://github.com/erichm1/ndeck/commit/fa5cdc5fa9b60bf3e6f6aa7c2cb534607cc64482))

## [7.0.2](https://github.com/erichm1/ndeck/compare/v7.0.1...v7.0.2) (2026-12-11)


### Bug Fixes

* stop the local model from looping in prompt answers ([88fbeef](https://github.com/erichm1/ndeck/commit/88fbeef2e45dc7c9677465d6b1558422c461211f))

## [7.0.1](https://github.com/erichm1/ndeck/compare/v7.0.0...v7.0.1) (2026-12-11)


### Bug Fixes

* sync the deck before a firmware update when this PC's address changed ([12271d6](https://github.com/erichm1/ndeck/commit/12271d6231867504abf7de72980d9a1083ac2643))

## [7.0.0](https://github.com/erichm1/ndeck/compare/v6.5.0...v7.0.0) (2026-12-11)


### ⚠ BREAKING CHANGES

* the deck firmware and the manager must be updated together. The deck's config and lock state carry new fields (prompt action, position, minimap), migration 0039 must run, and the manager needs the new requirements (vosk, sounddevice, winrt Speech and Geolocation). Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com> ([33cd582](https://github.com/erichm1/ndeck/commit/33cd582e7db9a48ccbf706dfcf17351706261b2b))


### Features

* prompts to a local AI from the deck, and the PC's position on the clock ([33cd582](https://github.com/erichm1/ndeck/commit/33cd582e7db9a48ccbf706dfcf17351706261b2b))

## [6.5.0](https://github.com/erichm1/ndeck/compare/v6.4.0...v6.5.0) (2026-12-11)


### Features

* the bot holds up to 30 positions by default ([5cdecad](https://github.com/erichm1/ndeck/commit/5cdecadb2565fb91e46def4021c11c59196e83dd))

## [6.4.0](https://github.com/erichm1/ndeck/compare/v6.3.0...v6.4.0) (2026-12-11)


### Features

* trading bot in Markets and a catalog of 650 symbols ([400b39d](https://github.com/erichm1/ndeck/commit/400b39db7831f3d4ddb6764517b6a36cdef510b1))

## [6.3.0](https://github.com/erichm1/ndeck/compare/v6.2.0...v6.3.0) (2026-12-10)


### Features

* more candle and chart patterns in Markets ([26b16a8](https://github.com/erichm1/ndeck/commit/26b16a87aabf44a0d70d6272300ed7f39eac5bf1))

## [6.2.0](https://github.com/erichm1/ndeck/compare/v6.1.1...v6.2.0) (2026-12-10)


### Features

* Markets forecasts, news feed, wallet and price alerts ([dc133a3](https://github.com/erichm1/ndeck/commit/dc133a3a9abf34529f5ce8414c0df270d26c9f72))

## [6.1.1](https://github.com/erichm1/ndeck/compare/v6.1.0...v6.1.1) (2026-12-10)


### Bug Fixes

* Markets tab shows only while the deck is online, like the Vault ([8c65103](https://github.com/erichm1/ndeck/commit/8c6510363ca5a9e93286eeba9322044facfee64b))

## [6.1.0](https://github.com/erichm1/ndeck/compare/v6.0.0...v6.1.0) (2026-12-10)


### Features

* paper trading account, Markets on the deck, SD card support ([5102cf2](https://github.com/erichm1/ndeck/commit/5102cf256203367fe23464a8367f5fa998ae06cf))

## [6.0.0](https://github.com/erichm1/ndeck/compare/v5.9.0...v6.0.0) (2026-12-10)


### ⚠ BREAKING CHANGES

* /api/stocks/candles/ and /api/stocks/watch/ answer only the web panel (X-NDeck-Panel: 1) of an admin on this PC with Trading open; otherwise 403 or 423. The Markets tab shows only for admins. Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com> ([d7e4786](https://github.com/erichm1/ndeck/commit/d7e4786b37d05354c1af9b35a2569a98a629dc0b))


### Features

* Markets with trading simulator behind a Trading lock, media source badges ([d7e4786](https://github.com/erichm1/ndeck/commit/d7e4786b37d05354c1af9b35a2569a98a629dc0b))

## [5.9.0](https://github.com/erichm1/ndeck/compare/v5.8.0...v5.9.0) (2026-12-10)


### Features

* Russian and Arabic web panel, version report in the panel's language ([38af0c1](https://github.com/erichm1/ndeck/commit/38af0c1919c88089bd60fe41583f72d0ca63979c))

## [5.8.0](https://github.com/erichm1/ndeck/compare/v5.7.0...v5.8.0) (2026-12-10)


### Features

* smooth deck drawing, icon helper, profile photo, logo export ([4bd9440](https://github.com/erichm1/ndeck/commit/4bd9440e4bc46f3ca3b194fd369356b306563051))

## [5.7.0](https://github.com/erichm1/ndeck/compare/v5.6.1...v5.7.0) (2026-12-09)


### Features

* version & UI report, deck sync tile, app icons, steadier deck pushes ([8c5caeb](https://github.com/erichm1/ndeck/commit/8c5caebbdc63edffaa6fece0b92cdb85a915f87d))

## [5.6.1](https://github.com/erichm1/ndeck/compare/v5.6.0...v5.6.1) (2026-12-09)


### Bug Fixes

* logging out locks the deck even with another tab logged in ([30c4cb9](https://github.com/erichm1/ndeck/commit/30c4cb946865cec01e24edcd63fbfc2ac8602025))

## [5.6.0](https://github.com/erichm1/ndeck/compare/v5.5.0...v5.6.0) (2026-12-09)


### Features

* web panel on the phone, Roboto, panel dialogs, neon macro tile ([a927114](https://github.com/erichm1/ndeck/commit/a9271147a53ffbd003aef187482c4d91707a9163))

## [5.5.0](https://github.com/erichm1/ndeck/compare/v5.4.0...v5.5.0) (2026-12-09)


### Features

* Vault Launch, wallpaper presets, profile, Matrix time, music badge ([e31444b](https://github.com/erichm1/ndeck/commit/e31444b6aade29ba6d3cd00d862807fa8060d9c6))

## [5.4.0](https://github.com/erichm1/ndeck/compare/v5.3.0...v5.4.0) (2026-12-09)


### Features

* **logs:** show API calls with an orange CPU tag ([63daf81](https://github.com/erichm1/ndeck/commit/63daf815c1c5e69f8abe0c1259ddee8948c938f0))

## [5.3.0](https://github.com/erichm1/ndeck/compare/v5.2.0...v5.3.0) (2026-12-09)


### Features

* password generator and some fixes ([d5a0819](https://github.com/erichm1/ndeck/commit/d5a0819f28fb0f7b34e39c9dadb0cc4e5887ff70))

## [5.2.0](https://github.com/erichm1/ndeck/compare/v5.1.2...v5.2.0) (2026-12-09)


### Features

* **translation:** system translated - exclusive ndeck - 003 ([3c55c79](https://github.com/erichm1/ndeck/commit/3c55c7944dd455f882ae605648e32bdff577181c))

## [5.1.2](https://github.com/erichm1/ndeck/compare/v5.1.1...v5.1.2) (2026-12-09)


### Bug Fixes

* **vault:** tell the deck at once when the vault opens or locks from the PC ([d4d9502](https://github.com/erichm1/ndeck/commit/d4d9502b0cf7e1ecd769aa8bdba576d70267ad29))

## [5.1.1](https://github.com/erichm1/ndeck/compare/v5.1.0...v5.1.1) (2026-12-08)


### Bug Fixes

* vault open on ndeck ([4474a9e](https://github.com/erichm1/ndeck/commit/4474a9e22638551ffdbc66ffa52da520163032c3))

## [5.1.0](https://github.com/erichm1/ndeck/compare/v5.0.0...v5.1.0) (2026-12-08)


### Features

* **vault:** unlock both ways, keypad on the deck, lock-screen look ([5ccea82](https://github.com/erichm1/ndeck/commit/5ccea82124c45d6d749e39c4887e347350c0c6cc))

## [5.0.0](https://github.com/erichm1/ndeck/compare/v4.0.0...v5.0.0) (2026-12-08)


### ⚠ BREAKING CHANGES

* **vault:** new vault mode - exclusive ndeck - 002 ([31393b7](https://github.com/erichm1/ndeck/commit/31393b7083b3337fe0653b93ef057e86cb97c268))


### Features

* **vault:** new vault mode - exclusive ndeck - 002 ([31393b7](https://github.com/erichm1/ndeck/commit/31393b7083b3337fe0653b93ef057e86cb97c268))

## [4.0.0](https://github.com/erichm1/ndeck/compare/v3.7.2...v4.0.0) (2026-12-08)


### ⚠ BREAKING CHANGES

* **optimize:** new optimize mode - exclusive ndeck - 001 ([6dc9206](https://github.com/erichm1/ndeck/commit/6dc9206bdfb169ee10e9a6f0b496876d13d03cbf))


### Features

* version and readme.md BREAKING CHANGE: version change and deck sync ([48c1093](https://github.com/erichm1/ndeck/commit/48c10934cf8d1f779bf870ef825b68295a73fb22))
* **optimize:** new optimize mode - exclusive ndeck - 001 ([6dc9206](https://github.com/erichm1/ndeck/commit/6dc9206bdfb169ee10e9a6f0b496876d13d03cbf))

## [3.7.2](https://github.com/erichm1/ndeck/compare/v3.7.1...v3.7.2) (2026-12-08)


### Bug Fixes

* media preview ([4b5290f](https://github.com/erichm1/ndeck/commit/4b5290f6e23ca68f584192d4b74c4853b4b04712))

## [3.7.1](https://github.com/erichm1/ndeck/compare/v3.7.0...v3.7.1) (2026-12-08)


### Bug Fixes

* wifi icon ([4cc8a5c](https://github.com/erichm1/ndeck/commit/4cc8a5c719129eabc51e2ba956d3eb02ec83d101))

## [3.7.0](https://github.com/erichm1/ndeck/compare/v3.6.4...v3.7.0) (2026-12-08)


### Features

* storage granular info ([a0acb70](https://github.com/erichm1/ndeck/commit/a0acb7052b85e1d93faf6b8ae9958e58487c3065))

## [3.6.4](https://github.com/erichm1/ndeck/compare/v3.6.3...v3.6.4) (2026-12-08)


### Bug Fixes

* README.md and ghub actions ([cb89751](https://github.com/erichm1/ndeck/commit/cb89751ec41e91eb1ca8c1e835166de239c166bd))


### Documentation

* restore the version badge ([8f89a78](https://github.com/erichm1/ndeck/commit/8f89a781c9fe76e8328fd4cac5d500bdb78bd2c8))

## [3.6.3](https://github.com/erichm1/ndeck/compare/v3.6.2...v3.6.3) (2026-12-08)


### Bug Fixes

* README.md ([1055733](https://github.com/erichm1/ndeck/commit/1055733fd2512ddceea56f67722e54f2d0b87497))

## [3.6.2](https://github.com/erichm1/ndeck/compare/v3.6.1...v3.6.2) (2026-12-07)


### Bug Fixes

* navbar new position ([164775f](https://github.com/erichm1/ndeck/commit/164775f357c6bb381809eec5f17127cf204c5678))

## [3.6.1](https://github.com/erichm1/ndeck/compare/v3.6.0...v3.6.1) (2026-12-07)


### Bug Fixes

* navbar icons pos ([8cd9fd3](https://github.com/erichm1/ndeck/commit/8cd9fd330278ab7ae8dfecb9bd0334441ec61e5c))

## [3.6.0](https://github.com/erichm1/ndeck/compare/v3.5.0...v3.6.0) (2026-12-07)


### Features

* phone app and more ([0797443](https://github.com/erichm1/ndeck/commit/0797443999c0bc5d5b5efd907120cf1817f918e4))

## [3.5.0](https://github.com/erichm1/ndeck/compare/v3.4.1...v3.5.0) (2026-12-07)


### Features

* auto flash mode ([446b1c6](https://github.com/erichm1/ndeck/commit/446b1c69f5dd0e2047b5b03b211fb80be6261504))

## [3.4.1](https://github.com/erichm1/ndeck/compare/v3.4.0...v3.4.1) (2026-12-07)


### Bug Fixes

* force flash ([877204b](https://github.com/erichm1/ndeck/commit/877204bc3f21fed2549f98200eda8a47d86e5854))

## [3.4.0](https://github.com/erichm1/ndeck/compare/v3.3.3...v3.4.0) (2026-12-07)


### Features

* wallpaper and performance ([e8376a1](https://github.com/erichm1/ndeck/commit/e8376a14f696b9fb56fdb76b1f24330ee1ba3586))


### Documentation

* start the manager on 0.0.0.0 so the deck can reach it ([1b9c5d7](https://github.com/erichm1/ndeck/commit/1b9c5d7e9270a740592c6e9480106652f16b57fb))

## [3.3.3](https://github.com/erichm1/ndeck/compare/v3.3.2...v3.3.3) (2026-12-07)


### Documentation

* flash with python -m platformio (Smart App Control blocks pio.exe) ([1d0f8fb](https://github.com/erichm1/ndeck/commit/1d0f8fb56bafb6cfb48a207d47abd6610107ed7e))

## [3.3.2](https://github.com/erichm1/ndeck/compare/v3.3.1...v3.3.2) (2026-12-07)


### Documentation

* firmware and manager versions in README ([d5d5aec](https://github.com/erichm1/ndeck/commit/d5d5aec6f298dfc27428e28bee88ca60247a2b88))
* firmware and manager versions in README ([64c71fc](https://github.com/erichm1/ndeck/commit/64c71fc45be6b012d6b687fbf118922aea1bf81e))

## [3.3.1](https://github.com/erichm1/ndeck/compare/v3.3.0...v3.3.1) (2026-12-07)


### Documentation

* rich README with features, hardware, stack, API and project layout ([b4e2723](https://github.com/erichm1/ndeck/commit/b4e272347be5eb1ca333995ed10073ed934d5b5e))

## 3.3.0 (2026-12-07)

> Matrix screen saver, steadier syncs

### Features

* **firmware:** Matrix screen saver: green falling characters over the whole clock screen for 20 s after the last card (on / off in the Clock screen tab).
* **manager:** Tokens per day chart: real-width rendering, round scale, average line, 7d / 14d / 30d switch and a tooltip with output and replies.

### Bug Fixes

* **firmware:** A sync arriving while the deck is almost out of RAM waits a moment instead of restarting the deck.
* **firmware:** Downloads (weather, stocks, music, Claude) take turns; the deck reports why it last restarted.
* **manager:** A sync that times out because the deck restarted now says so, with the reason.

## 3.2.0 (2026-12-07)

> HD theme and work templates

### Features

* **firmware:** HD theme: anti-aliased rounded keys, vivid gradients with a sheen and a coloured glow, smooth Noto Sans text.
* **firmware:** The top bar in HD: slate with a fine line and a smooth page name.
* **manager:** Work page templates for Windows and Linux: Coding, Meetings, Desktop, Office & web (Add a page).

## 3.1.0 (2026-12-07)

> Claude Code view

### Features

* **firmware:** Full-screen Claude Code view: tokens today, this week and this month with the change against the same point of the previous period.
* **firmware:** Three gauges counting down to the 5-hour, daily and weekly resets (red when above your busiest).
* **firmware:** Your plan and its status, and the model in use as a coloured badge.
* **manager:** Open it with a 'Claude Code' key or from the manager's new Claude tab.

## 3.0.0 (2026-12-07)

> Claude Code usage on the clock screen

### Features

* **firmware:** New card on the clock screen: Claude Code tokens in the current 5-hour block, when it resets, today's tokens and replies.
* **manager:** Turn it on in the Clock screen tab (the manager reads Claude Code's logs on this PC).

## 2.9.0 (2026-12-07)

> Android-style Settings

### Features

* **firmware:** Settings is a list: Network & internet, Bluetooth, Brightness slider, Theme, Button labels switch, About NDeck.
* **firmware:** Theme and button labels moved from the top bar into the list.
* **firmware:** A running macro's key looks 'on' (light face, red ring) whatever its colour; short macros stay lit 0.4 s.
* **firmware:** The macro M sits beside the logo, same size, and disappears as soon as the macro stops.

## 2.8.0 (2026-12-07)

> Macro play modes

### Features

* **manager:** Play once, repeat N times, toggle, while held, sequence (one step per touch).
* **manager:** Delays: as recorded, fixed, or none (applied by the manager).
* **firmware:** A pulsing red M in the top bar while a macro runs.

## 2.7.0 (2026-12-07)

> Update screens and Network

### Features

* **firmware:** 'Updating firmware' before a USB update and 'Update complete' on the first start of a new version.
* **firmware:** Network screen: setup WiFi from a phone, re-pair Bluetooth, reset network (also from the manager).
* **firmware:** NDeck logo on every screen; naming and capitals made consistent.

## 2.6.0 (2026-12-07)

> NDeck

### Features

* Renamed from CYD Deck to NDeck (Bluetooth name, setup network, ndeck.local).
* WiFi, setup password and API key come from the .env file, not the code.

### Bug Fixes

* **firmware:** Colours fixed on panels that show them inverted; start screen with the logo.

## 2.5.0 (2026-12-07)

> Services report

### Features

* **firmware:** The deck reports what it runs and what WiFi and Bluetooth are used for (/api/services).
* **manager:** Green version badge.

## 2.4.0 (2026-12-07)

> Version badge and E-ink theme

### Features

* Firmware version shown on the deck and in the manager.
* **firmware:** E-ink theme (white and black).
* **firmware:** Clock and weather when nothing plays on the music player.
