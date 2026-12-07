# TTRPG Card Generator

A fully local tool for generating custom, printable reference cards for TTRPGs. It includes the free SRD 5.2.1 library and supports compatible custom JSON datasets.

Whether you need spell cards, item cards, class features, or many others, this generator automatically formats your dataset into clean, readable cards ready for the table (allegedly).

[Privacy policy](PRIVACY.md) · [Included SRD library](docs/SRD-DOWNLOAD.md)

##  Features

* **Smart Prioritization:** Built with various rulesets in mind. If a specific source is prioritized (like a newer core book), the generator will intelligently select the most relevant version while filtering out redundant duplicates.
* **Interactive Web UI:** Provides a sleek local web interface to easily select your desired datasets and apply specific subset filters like spell level, item rarity, or requirements.
* **Custom Visual Overrides:** Easily swap out card backgrounds, watermarks, and card backs. The UI automatically scans your `icons` folder for available SVGs to choose from, or you can upload your own custom `.svg` files directly through the web interface.
* **Printable Card Backs:** Generate perfectly sized, 3x3 grid pages of card backs with a single click, ready to be printed on the reverse side of your decks.
* **Dynamic Formatting:** Don't worry about long text walls. The engine intelligently calculates text length and table sizes, automatically splitting massive class features or complex spell descriptions across multiple consecutive cards.
* **Direct PDF Export:** Export one compact PDF from the same fitted HTML, with searchable vector text and shared graphics. Cards retain their 2.5" × 3.5" size on Letter paper. Physical sheets render in isolated background jobs to avoid Chromium's multi-sheet mask artifacts. The exporter checks layout, text, symbols, page dimensions, and drawing commands throughout assembly.
* **Large Deck Previews:** HTML previews load at most 20 sheets and provide links between batches. Distinct mechanical item variants retain their own cards.
* **Compact Source Labels:** The controller uses the data's supplied source abbreviations (for example `XUA22CRS`) and shows full source titles/IDs on hover. This formatting pass leaves the card engine's sizing, splitting, and fitting logic unchanged.
* **Zero Dependencies Required:** You don't need Python or Git installed on your system. The installer automatically downloads a portable, isolated Python 3.14 environment specifically for this tool.
* **Always Up to Date:** The installer sets up the environment, and the launcher allows you to pull the latest data from your chosen source.

##  Installation

This tool is designed to run on **Windows** and requires an active internet connection for the initial setup.

1. Download **`install.bat`** and run it.
2. The installer will set up a portable Python environment, PDF dependencies, and a pinned Chromium renderer in `pdf-browser/`. Existing user Python packages are excluded. Initial setup requires additional download space for Chromium.
3. Once finished, it will launch the **TTRPG Card Generator Setup**.
4. Choose **Use included SRD 5.2.1** for the included default library, or provide a custom Git URL or ZIP archive of a compatible JSON library. Existing installed libraries are kept unless you choose to replace them. See [Included SRD details](docs/SRD-DOWNLOAD.md).
5. Use **`launch.bat`** anytime to start the generator.

##  Data libraries

The included library is the [SRD 5.2.1 repository](https://github.com/bankenichi/srd-5.2.1): the System Reference Document 5.2.1 (2024 rules) as structured JSON under CC BY 4.0. Its [release](https://github.com/bankenichi/srd-5.2.1/releases/tag/srd-5.2.1-r1) also offers the data as a standalone ZIP.

Any other JSON library with the same layout works too: a `data/` folder with `class/` and `spells/` subfolders, plus the other category files you want cards for. Use the SRD repository as the reference for file names and record fields. Homebrew you write yourself, or a library you have the rights to use, can be imported the same way through a Git URL or ZIP archive.

**Added libraries.** Homebrew, a spellbook or other extra content can also sit *beside* the main library instead of replacing it. Open **Data setup** and use **Added libraries** to add a JSON file, a ZIP of JSON files, or an HTTPS address (a GitHub repository or a file on GitHub). Each added library becomes a **Source material** choice in the workbench next to Official, and each one has its own **Remove** button. Only the data is read: the arrays the generator knows (`spell`, `item`, `monster` and so on) plus `_meta.sources`, never any script. Spellbooks follow [docs/spellbook-format.md](docs/spellbook-format.md).

##  How to Use

1. Double-click **`launch.bat`**. This will start the local server and automatically open the Controller UI in your default web browser.
2. **Select Datasets:** Check the boxes for the datasets you want to include.
3. **Apply Filters:** When you select a dataset, subset filters will appear. Use these to narrow down your deck (e.g., only generate Level 1-3 spells, or only items with a certain rarity and requirements).
4. **Customize Visuals (Optional):** Use the Visual Options panel to select different backgrounds, watermarks, or card backs from your `icons` folder, or upload your own custom `.svg` files to override the defaults.
5. Click **Generate Deck** to create your cards.
6. Once complete, click the **Open Custom Deck** button. Your cards will open in a new tab as `Custom_Deck_Cards.html`.
7. **Generate Card Backs (Optional):** Need backs for your printed cards? Click **Generate Backs** to create a printable 3x3 grid of your selected card back design.
8. **Export PDF:** Click **Export PDF** beside the generated deck or backs. Progress appears in the controller, followed by a download link for the complete PDF. The exporter takes a snapshot, so generating another deck cannot change an export already running.

##  Printing Instructions
For large decks, use **Export PDF** and print the downloaded PDF at **Actual size / 100%**, on Letter paper, without fitting or shrinking. The complete PDF shares repeated backgrounds, masks, and fonts instead of storing a screenshot of every sheet. Text remains searchable and sharp when zoomed.

The output HTML is also optimized for standard US Letter (8.5" x 11") printing. Browser printing prints the currently loaded batch.
* Press `Ctrl + P` in your browser.
* Set Paper Size to **Letter**.
* Set Margins to **None**.
* Make sure **Background graphics** are enabled so the card borders and icons print correctly.
* Save to PDF (might take a long time or timeout, depending on how many cards are being generated and printed at once) or print directly to cardstock!

Export reports an error if content overflows a card, printing changes the fitted layout, physical sheet/card dimensions change, or text/symbols/drawing commands change during assembly. Native PDF glyph rasterization can differ slightly from browser screenshot antialiasing; layout verification is separate from pixel equality.

For unattended setup/testing, set `TTRPG_INSTALL_HEADLESS=1` before running `install.bat`. Set `TTRPG_NO_BROWSER=1` to start servers without opening browser windows. Normal launches require no environment settings.

##  Troubleshooting

**Data source not detected / dataset files 404:**
The launcher looks under `generators/` for a compatible tree (`data/class` and `data/spells`), not a specific folder name. `generators/data` is preferred when that tree is ready; otherwise the first alphabetically named ready child (for example `generators/my-library`) is used. Git/ZIP installs still land in `generators/data` by default.

**"ModuleNotFoundError" when launching:**
Make sure you ran `install.bat` completely. If you are updating from an older version, delete the `python-env` folder and run `install.bat` again to pull the correct environment.

**Cards are clipping or overflowing:**
The engine attempts to auto-scale fonts, but very dense tables might still push limits. Check the generated HTML to see how the engine chunked the data.

##  Tips, if you feel like it

**ko-fi.com/bankenichi**
