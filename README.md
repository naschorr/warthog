# Warthog
**War Th**under L**og**ger: data acquisition and analysis tool for War Thunder

## Why?

War Thunder's [matchmaking](https://wiki.warthunder.com/mechanics/matchmaking) is frustrating, and I don't think that's an uncommon sentiment. I primarily play Ground Realistic Battles, and it feels as though I'm very frequently uptiered (being inserted at or near the bottom of the match's battle rating bracket, and thus competing against more powerful enemies), regardless of squad size. However I didn't have any data to back this up, thus Warthog was created to help process local replay data to quantify these results.

However, since War Thunder replays expose a decent amount of data, it's also possible to look into more than just uptiers and downtiers. On the more innocuous side of things, there's player performance graphs available that chart your own performance at different battle ratings, score distribution, heatmapped performance for battle ratings and countries, battle rating deltas, etc. However, since War Thunder also offers some absurdly expensive (and shockingly powerful) vehicles that can be purchased with real-life money, I've also been cooking up some graphs that explore the performance of players with premium vehicles in their lineup.

Raw data anlysis is performed in the Jupyter notebook located at `src/replay_data_explorer/replay_data_explorer.ipynb`. Open it up and run through the cells on your own data, or take a look at the [graphs generated on my data](https://github.com/naschorr/warthog/tree/main/output/graphs).

More detailed analysis is a work in progress, and is best viewed in the [repository on GitHub](https://github.com/naschorr/warthog/blob/main/analysis.md), or locally at `src/analysis.md`.

## Setup

### Prerequisites
- Python 3.12 or greater installed

### Installation
- `git clone https://github.com/naschorr/warthog`
- `cd warthog`
- `python -m venv venv`
- Activate your virtual environment: `.\venv\Scripts\activate`
- `pip install -r .\requirements.txt`

#### VSCode
- Set the interpreter:
    - Open command palette: `Ctrl+P`
    - Select the interpreter: `Python: Select Interpreter`
    - Select the virtual environment's interpreter from the dropdown (it should have `venv` in it)
- Make sure the "Python" and "Jupyter" extensions are installed:
    - Open the extensions panel: `Ctrl+Shift+X`
    - Search for the extension names (they should be published by Microsoft)
    - Hit the install button

### Configuration
Things mostly have sensible defaults, though there are a couple things that you should set in your configuration file (at `src/config.json`).

- The War Thunder replay folder location (`replay_data_grabber_config.replay_manager_service_config.raw_replay_dir`) should be set to the absolute path of the folder on your system, something like: `"D:/Steam/steamapps/common/War Thunder/Replays"` if you installed it via Steam.
- Your War Thunder username (`replay_data_explorer_config.player_name`) should be set to the name of your player profile in game, this should be visible at the top of your service record.

You can also check out the raw configuration schema at `src/common/configuration/configuration_models.py`, feel free to tweak things as necessary.

## Running It
Warthog has a few different options, and they can be easily run inside VSCode:

- Open the project in VSCode
- Navigate to the "Run and Debug" panel (Ctrl+Shift+D)
- Pick the launch option that corresponds to what you'd like to do (more info below).
- Click "Start Debugging" (F5)

When running it for the first time, I'd recommend running the [`DataGrabber`](#datagrabber) launch option, then the [`ReplayDataGrabber - War Thunder`](#replaydatagrabber---war-thunder) launch option. This first populates the versioned vehicle and map metadata, then converts your replay data into a more usable JSON replay.

### Launch Options

#### `ReplayDataGrabber - War Thunder - All Replays`
Iterates over the War Thunder replay directory, translating them into JSON replays for future usage. This one will overwrite existing JSON replays, if encountered. Make sure to set the War Thunder replay directory in the `src/config.json`!

#### `ReplayDataGrabber - War Thunder - New Replays`
Iterates over replays in the War Thunder replay directory that haven't already been processed, translating them into JSON replays for future usage. Make sure to set the War Thunder replay directory in the `src/config.json`!

#### `DataGrabber`
Retrieves versioned vehicle and map metadata from War Thunder Datamine for game releases represented by your replays. Complete cached Datamine inputs and tag-date indexes are reused; a sparse clone refreshes tag dates when needed or supplies missing/incomplete version inputs. Already-processed release versions are skipped. This data powers the [analysis](https://github.com/naschorr/warthog/blob/main/src/replay_data_explorer/analysis.md).

### Development Specific Launch Options

#### `Dev - ReplayDataGrabber - All Replays`
Iterates over the local copied replay store, translating them into JSON replays for future usage. This is handy to mass update JSON replays if the schema ever changes.

#### `Dev - ReplayDataGrabber - New Replays`
Iterates over replays in the local copied replay store that haven't already been processed, translating them into JSON replays for future usage.

#### `Dev - ReplayDataGrabber - Single File`
Processes a single raw replay file, and places it in the provided output directory.

#### `Dev - ReplayDataCopier`
Copies the raw replay data from War Thunder into your local replay store. This will ignore preexisting files, and only copy over newly found replays.

#### `Dev - BoosterBuddy`
Simple helper that appends a new booster entry to `src/config.dev.json`. The launch option prompts for booster type (`research`, or `silver_lions`), audience (`self` or `public`), booster percentage, and match duration, and the script records the current local timestamp. Audience defaults to `self`; the `audience` field is only written when set to `public`.

## Contributing
Make sure that the notebook's outputs are cleared, so that things can stay clean. There's a git filter set up to run the `jupyter nbconvert` script to clean the outputs automatically, though it does need some first time setup. Simply run this command from the project root to register the `.gitconfig` that contains the filter to the local git config and it'll start working!

```shell
git config --local include.path ../.gitconfig
```
